"""L1 adapter — U.S. Grants.gov public Search2 + fetchOpportunity API (keyless, free).

Endpoints (official, no API key, no registration fee):
  POST https://api.grants.gov/v1/api/search2           keyword search, oppStatuses=posted
  POST https://api.grants.gov/v1/api/fetchOpportunity  per-opportunity synopsis / eligibility

The adapter runs a small set of high-signal keyword searches (startup, small
business, SBIR/STTR, incubator, accelerator, commercialization), keeps only
active (future close date) opportunities whose title is startup / small-business
relevant, and fetches the official synopsis for each selected opportunity so
deadline, award ceiling and US applicant eligibility can be mapped.

Keyless: nothing is stored except public metadata. Contact names/phones/e-mails
from the synopsis are never copied into records (PII auto-masking still runs).
"""

from __future__ import annotations

import ast
import html
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from .base import (
    AdapterResult,
    default_fetcher,
    make_record,
    now_iso,
    parse_json,
    post_for,
)
from ..util import sha256_hex, slugify

ADAPTER = "l1_grantsgov"
LAYER = "L1_GOV_API"
SEARCH_URL = "https://api.grants.gov/v1/api/search2"
DETAIL_URL = "https://api.grants.gov/v1/api/fetchOpportunity"
DETAIL_PAGE = "https://www.grants.gov/search-results-detail/{id}"
GRANTS_HOME = "https://www.grants.gov/"

# High-signal keyword searches (each is one cached POST, list TTL 6h).
KEYWORDS = (
    "startup",
    "entrepreneur",
    "small business",
    "SBIR",
    "STTR",
    "incubator",
    "accelerator",
    "commercialization",
)
ROWS_PER_QUERY = 100
MAX_DETAIL_FETCH = 30

RELEVANCE_RE = re.compile(
    r"start[\s-]?up|entrepreneur|small business|SBIR|STTR|incubator|accelerator|"
    r"commercializ|scale[\s-]?up|I-Corps|venture|pitch|\bseed\b|"
    r"technology transfer|tech transfer|proof of concept|build to scale|"
    r"translation to practice|early stage innovation",
    re.I,
)
EXCLUDE_RE = re.compile(r"option period for existing award recipients|limited competition|single source", re.I)

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_US_DATE_RE = re.compile(r"^\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*$")
_TIME_RE = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)", re.I)

try:  # Python 3.9+ stdlib; fall back to a fixed EST offset if tzdata is absent
    from zoneinfo import ZoneInfo

    EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - defensive
    EASTERN = timezone(timedelta(hours=-5))


def _now_dt(now: datetime | None) -> datetime:
    dt = now or datetime.now(timezone.utc)
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _clean_text(value: Any, limit: int | None = None) -> str:
    if value is None:
        return ""
    s = html.unescape(str(value))
    s = _TAG_RE.sub(" ", s)
    s = _WS_RE.sub(" ", s).strip()
    if limit is not None:
        s = s[:limit].strip()
    return s


def _us_date(value: Any, *, hour: int = 0, minute: int = 0) -> datetime | None:
    if not value:
        return None
    m = _US_DATE_RE.match(str(value))
    if not m:
        return None
    mo, dy, yr = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return datetime(yr, mo, dy, hour, minute, tzinfo=EASTERN).astimezone(timezone.utc)
    except ValueError:
        return None


def _deadline_utc(close_date: Any, response_desc: Any) -> datetime | None:
    """closeDate (MM/DD/YYYY) at the time stated in responseDateDesc (ET),
    defaulting to 17:00 US Eastern when the description has no clock time."""
    base = _us_date(close_date)
    if base is None:
        return None
    hh, mm = 17, 0
    desc = str(response_desc or "")
    tm = _TIME_RE.search(desc)
    if tm:
        hour12 = int(tm.group(1))
        if 1 <= hour12 <= 12:
            hh = (hour12 % 12) + (12 if tm.group(3).lower().startswith("p") else 0)
            mm = int(tm.group(2) or 0)
    m = _US_DATE_RE.match(str(close_date))
    assert m is not None
    try:
        return datetime(
            int(m.group(3)), int(m.group(1)), int(m.group(2)), hh, mm, tzinfo=EASTERN
        ).astimezone(timezone.utc)
    except ValueError:
        return None


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def _to_number(value: Any) -> float | None:
    if value in (None, "", "none", "None"):
        return None
    s = str(value).replace(",", "").strip()
    try:
        n = float(s)
    except ValueError:
        return None
    return n if n > 0 else None


def _parse_applicant_types(raw: Any) -> list[str]:
    """synopsis.applicantTypes arrives as a Python-repr list of dicts."""
    if not raw:
        return []
    items: list[Any]
    if isinstance(raw, list):
        items = raw
    else:
        try:
            parsed = ast.literal_eval(str(raw))
            items = parsed if isinstance(parsed, list) else []
        except (ValueError, SyntaxError):
            items = re.findall(r"'description'\s*:\s*'([^']+)'", str(raw))
    out: list[str] = []
    for item in items:
        if isinstance(item, dict):
            desc = _clean_text(item.get("description") or "")
        else:
            desc = _clean_text(item)
        if desc and desc not in out:
            out.append(desc)
    return out


def parse_search_payload(payload: Any) -> list[dict[str, Any]]:
    """Return the oppHits list from a search2 response (tolerant of shapes)."""
    if not isinstance(payload, dict):
        return []
    data = payload.get("data")
    if not isinstance(data, dict):
        return []
    hits = data.get("oppHits")
    if not isinstance(hits, list):
        return []
    return [h for h in hits if isinstance(h, dict) and h.get("id") is not None]


def select_hits(hits: list[dict[str, Any]], now: datetime | None = None) -> list[dict[str, Any]]:
    """Keep active (future closeDate), non-excluded, startup/small-business relevant hits."""
    now_dt = _now_dt(now)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for h in hits:
        oid = str(h.get("id") or "").strip()
        if not oid or oid in seen:
            continue
        title = _clean_text(h.get("title"))
        if not title or EXCLUDE_RE.search(title) or not RELEVANCE_RE.search(title):
            continue
        close_dt = _us_date(h.get("closeDate"))
        if close_dt is None or close_dt < now_dt:
            continue
        seen.add(oid)
        out.append(h)
    out.sort(key=lambda h: str(h.get("closeDate") or ""))
    return out


def _domains(title: str, summary: str) -> list[str]:
    text = f"{title} {summary}"
    out: list[str] = ["전 분야"]
    if re.search(r"\bAI\b|artificial intelligence|machine learning", text, re.I):
        out.append("AI")
    if re.search(r"SBIR|STTR|quantum|robot|semiconductor|biotech|engineering|technology|deep tech", text, re.I):
        out.append("딥테크")
    return list(dict.fromkeys(out))


def _canonical_id(hit: dict[str, Any]) -> str:
    number = slugify(str(hit.get("number") or ""))
    if number:
        return f"us-grantsgov-{number}"[:120].rstrip("-")
    return "us-grantsgov-" + sha256_hex(str(hit.get("id")))[:12]


def parse_opportunity(
    hit: dict[str, Any],
    detail: dict[str, Any] | None,
    *,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """Build one SeedNow record from a search hit + optional fetchOpportunity data."""
    title = _clean_text(hit.get("title"))
    if not title:
        return None
    syn = (detail or {}).get("synopsis") if isinstance(detail, dict) else None
    syn = syn if isinstance(syn, dict) else {}

    oid = str(hit.get("id"))
    apply_url = DETAIL_PAGE.format(id=oid)
    verified = now_iso(now)

    agency = _clean_text(hit.get("agency") or "") or "U.S. Federal Government"
    number = str(hit.get("number") or "").strip() or None

    summary = _clean_text(syn.get("synopsisDesc"), 400)
    if not summary:
        summary = f"미국 연방정부 공고(참고: {number or oid}) — 상세 요약은 Grants.gov 원문 공고 확인 필요."

    deadline_dt = _deadline_utc(hit.get("closeDate"), syn.get("responseDateDesc"))
    open_dt = _us_date(hit.get("openDate"))
    ceiling = _to_number(syn.get("awardCeiling"))
    floor = _to_number(syn.get("awardFloor"))
    applicant_types = _parse_applicant_types(syn.get("applicantTypes"))
    elig_desc = _clean_text(syn.get("applicantEligibilityDesc"), 240)

    caveats = [
        "미국 연방정부 공고(공식 Grants.gov) — 신청 자격(Eligible Applicants)과 마감 시각은 원문 공고문에서 확인하세요.",
        "마감일은 미국 동부시간(ET) 기준이며 공고문 표기와 다를 수 있습니다.",
    ]
    if applicant_types:
        caveats.append("공고 표기 신청 자격: " + "; ".join(applicant_types[:3])[:200])
    elif elig_desc:
        caveats.append("신청 자격 요약: " + elig_desc)
    if ceiling:
        caveats.append(f"지원 상한: USD {ceiling:,.0f} (공고 기준).")
    if str(syn.get("costSharing") or "").strip().lower() in ("true", "yes"):
        caveats.append("비용분담(Cost Sharing) 요구 공고 — 원문 조건 확인 필요.")
    if not syn:
        caveats.append("상세 조회(fetchOpportunity) 실패 — 자격·금액은 원문에서 직접 확인하세요.")

    disqualifiers: list[dict[str, str]] = [
        {
            "code": "missing_local_entity",
            "reason": "미국 연방정부 지원금 — 미국 내 등록 법인·기관(US entity) 요건 적용; 외국 법인은 원칙적으로 신청 자격 없음(공고문 Eligible Applicants 확인)",
            "source_url": apply_url,
        }
    ]
    if applicant_types and not any(
        re.search(r"small business|for profit|individual|other", t, re.I) for t in applicant_types
    ):
        disqualifiers.append(
            {
                "code": "other",
                "reason": "공고 표기 신청 자격: " + "; ".join(applicant_types[:3])[:200],
                "source_url": apply_url,
            }
        )
    if re.search(r"SBIR|STTR", title, re.I):
        disqualifiers.append(
            {
                "code": "other",
                "reason": "SBIR/STTR — 미국 소기업(SBC, SBA 기준)·미국인 소유·PI 고용 요건 등 별도 자격 있음",
                "source_url": apply_url,
            }
        )

    try:
        return make_record(
            canonical_id=_canonical_id(hit),
            title=title,
            layer=LAYER,
            country_scope="US",
            target_nationality=["foreign_entity"],
            audience_role="founder_company",
            funding_nature="grant",
            governing_agency=agency,
            executing_agency=None,
            official_notice_no=number,
            repayable=False,
            equity_required=False,
            status="open",
            open_at_utc=_iso(open_dt),
            deadline_at_utc=_iso(deadline_dt),
            deadline_raw=str(hit.get("closeDate") or "") or None,
            deadline_tz="America/New_York",
            is_rolling=False,
            early_close_risk=False,
            max_amount_krw=None,
            max_amount_currency="USD",
            support_summary=summary,
            founder_stages=["any"],
            regions=["미국 (US)"],
            domains=_domains(title, summary),
            disqualifiers=disqualifiers,
            visa_requirements=[],
            critical_caveats=caveats,
            license_kogl="UNSPECIFIED_FACT_ONLY",
            verified_at_utc=verified,
            apply_url=apply_url,
            sources=[
                {
                    "url": SEARCH_URL,
                    "kind": "official_api",
                    "title": "Grants.gov Search2 API (public, keyless)",
                    "verified_at_utc": verified,
                },
                {
                    "url": apply_url,
                    "kind": "official_page",
                    "title": "Grants.gov 공고 상세",
                    "verified_at_utc": verified,
                },
            ],
            authority_verified=True,
        )
    except Exception:
        return None


def build_search_body(keyword: str, rows: int = ROWS_PER_QUERY) -> str:
    return json.dumps(
        {"keyword": keyword, "oppStatuses": "posted", "rows": rows, "startRecordNum": 0},
        separators=(",", ":"),
        sort_keys=True,
    )


def build_detail_body(opportunity_id: Any) -> str:
    oid: Any = int(opportunity_id) if str(opportunity_id).isdigit() else opportunity_id
    return json.dumps({"opportunityId": oid}, separators=(",", ":"), sort_keys=True)


def fetch(
    now=None,
    *,
    fetcher=default_fetcher,
    post=None,
    rows: int = ROWS_PER_QUERY,
    max_details: int = MAX_DETAIL_FETCH,
) -> AdapterResult:
    attempts: list[str] = []
    post_fn = post if post is not None else post_for(fetcher)
    if post_fn is None:
        return AdapterResult(
            ADAPTER, LAYER, "failed", [], "post_unavailable: custom fetcher has no POST transport", attempts
        )

    hits_by_id: dict[str, dict[str, Any]] = {}
    ok_queries = 0
    for kw in KEYWORDS:
        status, text = post_fn(SEARCH_URL, build_search_body(kw, rows), 30)
        if status != 200 or not text:
            attempts.append(f"search2[{kw}]: http {status or 'network'}")
            continue
        payload = parse_json(text)
        hits = parse_search_payload(payload)
        if not isinstance(payload, dict) or not isinstance((payload.get("data") or {}), dict):
            attempts.append(f"search2[{kw}]: unexpected response shape")
            continue
        ok_queries += 1
        for h in hits:
            hits_by_id.setdefault(str(h["id"]), h)
        attempts.append(f"search2[{kw}]: ok ({len(hits)} hits)")

    if ok_queries == 0:
        return AdapterResult(ADAPTER, LAYER, "failed", [], "all Grants.gov search queries failed", attempts)

    selected = select_hits(list(hits_by_id.values()), now)
    attempts.append(f"selected: {len(selected)} active relevant of {len(hits_by_id)} unique hits")

    records: list[dict[str, Any]] = []
    detail_ok = 0
    detail_attempted = 0
    seen_cids: set[str] = set()
    for hit in selected[:max_details]:
        oid = str(hit.get("id"))
        detail: dict[str, Any] | None = None
        detail_attempted += 1
        status, text = post_fn(DETAIL_URL, build_detail_body(oid), 30)
        if status == 200 and text:
            payload = parse_json(text)
            data = payload.get("data") if isinstance(payload, dict) else None
            if isinstance(data, dict) and isinstance(data.get("synopsis"), dict):
                detail = data
                detail_ok += 1
            else:
                attempts.append(f"fetchOpportunity[{oid}]: unexpected response shape")
        else:
            attempts.append(f"fetchOpportunity[{oid}]: http {status or 'network'}")
        rec = parse_opportunity(hit, detail, now=now)
        if rec is None:
            continue
        cid = rec["canonical_id"]
        if cid in seen_cids:
            rec["canonical_id"] = f"{cid}-{sha256_hex(oid)[:6]}"
            from ..schema import with_revision_digest

            rec = with_revision_digest(rec)
        seen_cids.add(rec["canonical_id"])
        records.append(rec)

    if not records:
        coverage = "empty" if ok_queries == len(KEYWORDS) else "failed"
    elif ok_queries == len(KEYWORDS) and detail_ok == detail_attempted:
        coverage = "complete"
    else:
        coverage = "partial"
    message = f"Grants.gov search2 ok ({ok_queries}/{len(KEYWORDS)} queries), details {detail_ok}/{detail_attempted}"
    return AdapterResult(ADAPTER, LAYER, coverage, records, message, attempts)
