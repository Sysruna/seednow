"""L1 adapter — SAM.gov Contract Opportunities API v2 (U.S. federal, free personal API key, optional).

Endpoint: GET https://api.sam.gov/opportunities/v2/search
  - free "Public API Key" from SAM.gov Account Details; env SAM_GOV_API_KEY
  - required params: api_key, postedFrom / postedTo (MM/dd/yyyy, max 1-year range)
  - ptype = procurement notice type: p Presolicitation, o Solicitation,
    k Combined Synopsis/Solicitation (the live parameter is ``ptype``, repeated
    per value per the GSA OpenAPI spec)
  - optional rdlfrom / rdlto restrict response deadlines to a 1-year window
  - limit max 1000 per call, offset = page index

Design (a personal key without a SAM.gov role is capped at ~10 requests/day):
  - Without SAM_GOV_API_KEY the adapter returns coverage_status="skipped" so an
    optional source never lowers effective_coverage or triggers retention.
  - One call per sweep (limit=1000, posted within the last 120 days, response
    deadline in the future). Responses are cached by seednow.httpcache for 24h
    (api.sam.gov uses the long "detail" TTL; api_key is redacted from the cache
    key and stored URL), so the 6-hourly collect run makes at most one real
    call per day.
  - When totalRecords exceeds the returned page the sweep is a sample ->
    coverage_status="partial" (fail-closed retention keeps previously collected
    SAM.gov records until their own deadline passes).
  - Only active notices with a future responseDeadLine whose title is startup /
    IT / software / AI / data / innovation relevant are kept. Point-of-contact
    names, e-mails and phones are never copied into records.
"""

from __future__ import annotations

import html
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

from .base import (
    AdapterResult,
    default_fetcher,
    make_record,
    now_iso,
    parse_json,
)
from ..util import sha256_hex, slugify

ADAPTER = "l1_samgov"
LAYER = "L1_GOV_API"
SEARCH_URL = "https://api.sam.gov/opportunities/v2/search"
OPP_PAGE = "https://sam.gov/opp/{notice_id}/view"
API_KEY_ENV = "SAM_GOV_API_KEY"

# p=Presolicitation, o=Solicitation, k=Combined Synopsis/Solicitation
NOTICE_TYPES = ("p", "o", "k")
DEFAULT_LIMIT = 1000
DEFAULT_MAX_CALLS = 1
DEFAULT_POSTED_DAYS = 120
DEFAULT_DEADLINE_DAYS = 364  # rdlto range must stay within 1 year of rdlfrom

RELEVANCE_RE = re.compile(
    r"start[\s-]?up|entrepreneur|small business|SBIR|STTR|incubator|accelerator|"
    r"commercializ|scale[\s-]?up|venture|\bseed\b|proof of concept|technology transfer|tech transfer|"
    r"software|SaaS|\bICT\b|information technology|"
    r"(?<![A-Za-z])IT(?![A-Za-z])(?=\s*(?:services?|support|hardware|software|infrastructure|systems?|"
    r"consult|portfolio|modernization|equipment|solutions?|security|contract|staffing|program|project|"
    r"management|\b))|"
    r"artificial intelligence|(?<![,./-])\bAI\b(?!\s*[,./-])|machine learning|data analytics|data science|"
    r"big data|data management|cloud|cyber|innovation|R&D|application development|automation|robotics|"
    r"programming|\bdeveloper|computing|analytics|database|consulting|consultant|digital transformation|"
    r"digital services|digital platform|data platform|DevSecOps|DevOps",
    re.I,
)
EXCLUDE_RE = re.compile(
    r"option period for existing award recipients|limited competition|single source|sole source|"
    r"intent to bundle",
    re.I,
)

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SMALL_BUSINESS_RE = re.compile(r"small business", re.I)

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


def _us_date(dt: datetime) -> str:
    """MM/dd/yyyy in US Eastern (the format the SAM.gov API expects)."""
    return dt.astimezone(EASTERN).strftime("%m/%d/%Y")


def _iconv(value: datetime | None) -> str | None:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if value else None


def _posted_dt(value: Any) -> datetime | None:
    """postedDate arrives as YYYY-MM-DD (or YYYY-MM-DD HH:MM:SS), US Eastern."""
    if not value:
        return None
    s = str(value).strip()
    if not s:
        return None
    try:
        if _DATE_ONLY_RE.match(s):
            y, m, d = (int(x) for x in s.split("-"))
            return datetime(y, m, d, tzinfo=EASTERN).astimezone(timezone.utc)
        dt = datetime.fromisoformat(s.replace(" ", "T"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=EASTERN)
    return dt.astimezone(timezone.utc)


def _deadline_dt(value: Any) -> tuple[datetime | None, bool]:
    """Parse responseDeadLine -> (utc datetime, clock_time_known).

    Observed forms (live 2026-12-30):
      2027-01-12                         bare date (older notices)
      2027-01-11T00:00:00-05:00          midnight placeholder (time not given)
      2027-01-13T16:00:00-05:00          explicit deadline time

    A bare date or midnight placeholder carries no real clock time: the date is
    taken from the first 10 characters (before any timezone conversion) and the
    deadline is set to 23:59:59 US Eastern on that day so an open notice is not
    treated as expired at 00:00.
    """
    if not value:
        return None, False
    s = str(value).strip()
    if not s:
        return None, False
    date_part = s[:10]
    if _DATE_ONLY_RE.match(date_part):
        time_part = s[11:19] if len(s) >= 19 else ""
        if not time_part or time_part == "00:00:00":
            try:
                y, m, d = (int(x) for x in date_part.split("-"))
                end = datetime(y, m, d, 23, 59, 59, tzinfo=EASTERN)
            except ValueError:
                return None, False
            return end.astimezone(timezone.utc), False
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        try:
            dt = datetime.fromisoformat(s.replace(" ", "T"))
        except ValueError:
            return None, False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=EASTERN)
    dt = dt.astimezone(timezone.utc)
    return dt, True


def _agency(hit: dict[str, Any]) -> str:
    path = _clean_text(hit.get("fullParentPathName"))
    if path:
        parts = [p.strip() for p in path.split(".") if p.strip()]
        if parts:
            return " · ".join(parts)[:200]
    parts = [_clean_text(hit.get(k)) for k in ("department", "subtier", "office")]
    joined = " · ".join(p for p in parts if p)
    return joined[:200] or "U.S. Federal Government"


def _domains(title: str, summary: str) -> list[str]:
    text = f"{title} {summary}"
    out: list[str] = ["전 분야"]
    if re.search(r"\bAI\b|artificial intelligence|machine learning", text, re.I):
        out.append("AI")
    if re.search(r"software|SaaS|cloud|data|computing|ICT|information technology|cyber|digital", text, re.I):
        out.append("클라우드")
    if re.search(r"cyber|security", text, re.I):
        out.append("보안")
    if re.search(r"start[\s-]?up|entrepreneur|small business|incubator|accelerator|innovation|SBIR|STTR", text, re.I):
        out.append("기술창업")
    if re.search(r"quantum|robot|semiconductor|biotech|deep tech|nanotech|advanced materials|robotics", text, re.I):
        out.append("딥테크")
    return list(dict.fromkeys(out))


def _canonical_id(hit: dict[str, Any]) -> str:
    nid = str(hit.get("noticeId") or "").strip()
    slug = slugify(nid)
    if slug:
        return f"us-samgov-{slug}"[:120].rstrip("-")
    return "us-samgov-" + sha256_hex(nid)[:16]


def build_url(
    api_key: str,
    posted_from: str,
    posted_to: str,
    *,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
    ptypes: tuple[str, ...] = NOTICE_TYPES,
    deadline_from: str | None = None,
    deadline_to: str | None = None,
) -> str:
    params: list[tuple[str, str]] = [
        ("api_key", api_key),
        ("postedFrom", posted_from),
        ("postedTo", posted_to),
        ("limit", str(limit)),
        ("offset", str(offset)),
    ]
    for t in ptypes:
        params.append(("ptype", t))
    if deadline_from:
        params.append(("rdlfrom", deadline_from))
    if deadline_to:
        params.append(("rdlto", deadline_to))
    # keep MM/dd/yyyy slashes literal (some gateways expect the documented form)
    return f"{SEARCH_URL}?{urlencode(params, safe='/')}"


def parse_search_payload(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    items = payload.get("opportunitiesData")
    if not isinstance(items, list):
        return []
    return [x for x in items if isinstance(x, dict) and x.get("noticeId")]


def select_opportunities(items: list[dict[str, Any]], now: datetime | None = None) -> list[dict[str, Any]]:
    """Keep active, future-deadline, startup/IT-relevant opportunity notices."""
    now_dt = _now_dt(now)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for h in items:
        if not isinstance(h, dict):
            continue
        nid = str(h.get("noticeId") or "").strip()
        if not nid or nid in seen:
            continue
        if str(h.get("active") or "Yes").strip().lower() == "no":
            continue
        title = _clean_text(h.get("title"))
        if not title or EXCLUDE_RE.search(title) or not RELEVANCE_RE.search(title):
            continue
        deadline, _ = _deadline_dt(h.get("responseDeadLine"))
        if deadline is None or deadline <= now_dt:
            continue
        seen.add(nid)
        out.append(h)
    out.sort(key=lambda h: str(h.get("responseDeadLine") or ""))
    return out


def parse_opportunity(hit: dict[str, Any], *, now: datetime | None = None) -> dict[str, Any] | None:
    title = _clean_text(hit.get("title"))
    if not title:
        return None
    notice_id = str(hit.get("noticeId") or "").strip()
    solnum = str(hit.get("solicitationNumber") or "").strip() or None
    notice_type = _clean_text(hit.get("type")) or _clean_text(hit.get("baseType")) or "Contract Opportunity"
    verified = now_iso(now)

    deadline_dt, time_known = _deadline_dt(hit.get("responseDeadLine"))
    open_dt = _posted_dt(hit.get("postedDate"))
    apply_url = str(hit.get("uiLink") or "").strip()
    if not apply_url.startswith("https://"):
        apply_url = OPP_PAGE.format(notice_id=notice_id)

    desc = hit.get("description")
    summary = ""
    if isinstance(desc, str) and desc.strip() and not desc.strip().lower().startswith("http"):
        summary = _clean_text(desc, 400)
    if not summary:
        summary = (
            f"미국 연방정부 조달(계약) 공고 — {notice_type}. "
            "상세 요건·낙찰 조건은 SAM.gov 원문 공고에서 확인하세요."
        )

    set_aside = _clean_text(
        hit.get("typeOfSetAsideDescription")
        or hit.get("setAside")
        or hit.get("typeOfSetAsideCode")
        or hit.get("typeOfSetAside")
        or ""
    )
    naics = str(hit.get("naicsCode") or "").strip()
    agency = _agency(hit)

    caveats = [
        "미국 연방정부 조달 공고(SAM.gov) — 지원금(grant)이 아닌 계약(procurement) 공고입니다.",
        "미국 연방정부 계약 — SAM.gov 등록(UEI)·미국 내 사업 자격 등 참가 요건을 원문 공고에서 확인하세요.",
        "마감 시각은 미국 동부시간(ET) 기준 표기를 변환한 값입니다.",
    ]
    if not time_known:
        caveats.append(
            "마감일이 날짜만 표기(시각 미기재) — 해당일 23:59(미국 동부)로 보수적으로 처리했으니 정확한 시각은 원문에서 확인하세요."
        )
    if solnum:
        caveats.append(f"공고번호(Solicitation): {solnum}")
    caveats.append(f"공고 유형: {notice_type}")
    if set_aside:
        caveats.append(f"Set-aside: {set_aside}")
    if naics:
        caveats.append(f"NAICS 코드: {naics}")

    disqualifiers: list[dict[str, str]] = [
        {
            "code": "missing_local_entity",
            "reason": "미국 연방정부 조달 공고 — 미국 내 등록 법인·SAM.gov UEI 등 요건 및 공고별 참가 자격 제한 가능(원문 공고 확인)",
            "source_url": apply_url,
        }
    ]
    if set_aside and _SMALL_BUSINESS_RE.search(set_aside):
        disqualifiers.append(
            {
                "code": "other",
                "reason": f"Set-aside 제한: {set_aside} — 미국 소기업(SBA 기준) 등 제한 경쟁",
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
            funding_nature="other",
            governing_agency=agency,
            executing_agency=_clean_text(hit.get("office")) or None,
            official_notice_no=solnum or notice_id,
            repayable=False,
            equity_required=False,
            status="open",
            open_at_utc=_iconv(open_dt),
            deadline_at_utc=_iconv(deadline_dt),
            deadline_raw=str(hit.get("responseDeadLine") or "").strip() or None,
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
                    "title": "SAM.gov Get Opportunities Public API v2",
                    "verified_at_utc": verified,
                },
                {
                    "url": apply_url,
                    "kind": "official_page",
                    "title": "SAM.gov 공고 상세",
                    "verified_at_utc": verified,
                },
            ],
            authority_verified=True,
        )
    except Exception:
        return None


def fetch(
    now=None,
    *,
    fetcher=default_fetcher,
    key: str | None = None,
    limit: int = DEFAULT_LIMIT,
    max_calls: int = DEFAULT_MAX_CALLS,
    posted_days: int = DEFAULT_POSTED_DAYS,
    deadline_days: int = DEFAULT_DEADLINE_DAYS,
) -> AdapterResult:
    """Optional adapter: skipped when SAM_GOV_API_KEY is not configured."""
    attempts: list[str] = []
    api_key = (key if key is not None else os.environ.get(API_KEY_ENV, "")).strip()
    if not api_key:
        return AdapterResult(
            ADAPTER,
            LAYER,
            "skipped",
            [],
            "missing_key: SAM_GOV_API_KEY not set (optional adapter skipped)",
            ["missing_key:SAM_GOV_API_KEY"],
        )

    now_dt = _now_dt(now)
    posted_from = _us_date(now_dt - timedelta(days=max(1, posted_days)))
    posted_to = _us_date(now_dt)
    deadline_from = _us_date(now_dt)
    deadline_to = _us_date(now_dt + timedelta(days=min(364, max(1, deadline_days))))

    raw_items: list[dict[str, Any]] = []
    calls_ok = 0
    total: int | None = None
    offset = 0
    exhausted = False
    limit = max(1, min(1000, int(limit)))
    calls_planned = max(1, min(2, int(max_calls)))

    for _ in range(calls_planned):
        url = build_url(
            api_key,
            posted_from,
            posted_to,
            limit=limit,
            offset=offset,
            deadline_from=deadline_from,
            deadline_to=deadline_to,
        )
        status, text = fetcher(url, 30)
        if status != 200 or not text:
            attempts.append(f"search offset {offset}: http {status or 'network'}")
            if status in (401, 403):
                attempts.append("auth: check SAM_GOV_API_KEY (or daily quota)")
            break
        payload = parse_json(text)
        items = payload.get("opportunitiesData") if isinstance(payload, dict) else None
        if not isinstance(payload, dict) or not isinstance(items, list):
            attempts.append(f"search offset {offset}: unexpected response shape")
            break
        calls_ok += 1
        if total is None and isinstance(payload.get("totalRecords"), int):
            total = int(payload["totalRecords"])
        raw_items.extend(x for x in items if isinstance(x, dict))
        offset += len(items)
        attempts.append(f"search offset {offset - len(items)}: ok ({len(items)} items, totalRecords={total})")
        if not items or len(items) < limit:
            exhausted = True
            break
        if total is not None and offset >= total:
            exhausted = True
            break

    if calls_ok == 0:
        return AdapterResult(ADAPTER, LAYER, "failed", [], "SAM.gov opportunities search failed", attempts)

    selected = select_opportunities(raw_items, now)
    attempts.append(f"selected: {len(selected)} active relevant of {len(raw_items)} fetched item(s)")

    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for hit in selected:
        rec = parse_opportunity(hit, now=now)
        if rec is None:
            continue
        cid = rec["canonical_id"]
        if cid in seen:
            continue
        seen.add(cid)
        records.append(rec)

    if not records:
        coverage = "empty" if exhausted else "partial"
    else:
        coverage = "complete" if exhausted else "partial"
    message = (
        f"SAM.gov search ok ({calls_ok} call(s), totalRecords={total}, fetched {len(raw_items)}), "
        f"{len(records)} active relevant opportunity(ies)"
    )
    return AdapterResult(ADAPTER, LAYER, coverage, records, message, attempts)
