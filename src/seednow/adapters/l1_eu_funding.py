"""L1 adapter — EU Funding & Tenders Portal public Search API (SEDIA, keyless).

Endpoint: POST https://api.tech.ec.europa.eu/search-api/prod/rest/search
  - public portal key apiKey=SEDIA (the portal front-end's own key, not a credential)
  - query string: apiKey, text, pageSize, pageNumber
  - multipart/form-data body parts (all application/json):
      query     -> {"bool":{"must":[{"terms":{"type":["1"]}},{"terms":{"status":["31094502"]}}]}}
      languages -> ["en"]
      sort      -> {"field":"deadlineDate","order":"ASC"}
    type 1 = grant topics, status 31094502 = Open for submission.

The portal leaves hundreds of legacy topics flagged "Open" with past deadlines,
so every result is filtered locally by deadline > now. The adapter keeps the
EU innovation programmes most relevant to startups/SMEs — Horizon Europe
(incl. EIC), Digital Europe Programme and Innovation Fund — identified by the
identifier prefix (HORIZON- / DIGITAL- / INNOVFUND-), and maps deadline,
budget, programme and portal URL from the search metadata (no detail calls).
"""

from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from typing import Any

from .base import (
    AdapterResult,
    default_fetcher,
    make_record,
    now_iso,
    parse_json,
    post_for,
)
from ..util import slugify

ADAPTER = "l1_eu_funding"
LAYER = "L1_GOV_API"
SEARCH_URL = "https://api.tech.ec.europa.eu/search-api/prod/rest/search"
PORTAL_BASE = "https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/topic-details/"
PUBLIC_API_KEY = "SEDIA"  # public portal key, not a secret

PAGE_SIZE = 100
MAX_PAGES = 6

QUERY = {
    "bool": {
        "must": [
            {"terms": {"type": ["1"]}},
            {"terms": {"status": ["31094502"]}},
        ]
    }
}
LANGUAGES = ["en"]
SORT = {"field": "deadlineDate", "order": "ASC"}
BOUNDARY = "seednow-eu-sedia-boundary"

PROGRAMME_PREFIXES = ("HORIZON-", "DIGITAL-", "INNOVFUND-")
PROGRAMMES = {
    "43108390": "Horizon Europe",
    "43298916": "Euratom",
    "43152860": "Digital Europe Programme",
    "43089234": "Innovation Fund",
}
_PREFIX_NAMES = {
    "HORIZON": "Horizon Europe",
    "DIGITAL": "Digital Europe Programme",
    "INNOVFUND": "Innovation Fund",
}

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_OFFSET_RE = re.compile(r"([+-]\d{2})(\d{2})$")

try:
    from zoneinfo import ZoneInfo

    BRUSSELS = ZoneInfo("Europe/Brussels")
except Exception:  # pragma: no cover - defensive
    from datetime import timedelta

    BRUSSELS = timezone(timedelta(hours=1))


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


def _m1(meta: dict[str, Any], key: str) -> str:
    """Every metadata value is a single-element array (or a bare string)."""
    v = meta.get(key)
    if isinstance(v, list):
        return str(v[0]) if v else ""
    return str(v) if v is not None else ""


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    s = str(value).strip()
    s = _OFFSET_RE.sub(r"\1:\2", s)
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _deadline_utc(value: Any) -> datetime | None:
    """EU metadata deadlineDate is midnight UTC for most Horizon topics; the portal
    convention is 17:00 Brussels time on the deadline date. When a real clock time
    is already present (e.g. 17:00:00Z), that exact time is kept."""
    dt = _parse_dt(value)
    if dt is None:
        return None
    if dt.hour == 0 and dt.minute == 0 and dt.second == 0:
        local_date = dt.astimezone(BRUSSELS).date()
        return datetime(local_date.year, local_date.month, local_date.day, 17, 0, tzinfo=BRUSSELS).astimezone(
            timezone.utc
        )
    return dt


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def _num(value: Any) -> float | None:
    if value is None:
        return None
    try:
        n = float(str(value).replace(",", ""))
    except ValueError:
        return None
    return n if n > 0 else None


def _max_contribution(meta: dict[str, Any], identifier: str) -> tuple[float | None, int | None]:
    """Pull maxContribution (EUR) and expectedGrants for this topic from budgetOverview."""
    raw = _m1(meta, "budgetOverview")
    if not raw:
        return None, None
    try:
        overview = json.loads(raw)
    except (ValueError, TypeError):
        return None, None
    if not isinstance(overview, dict):
        return None, None
    mapping = overview.get("budgetTopicActionMap")
    if not isinstance(mapping, dict):
        return None, None
    best: float | None = None
    grants: int | None = None
    for entries in mapping.values():
        if not isinstance(entries, list):
            continue
        for e in entries:
            if not isinstance(e, dict):
                continue
            action = str(e.get("action") or "")
            if identifier and not action.startswith(identifier):
                continue
            mc = _num(e.get("maxContribution"))
            if mc is not None:
                best = mc if best is None else max(best, mc)
            eg = _num(e.get("expectedGrants"))
            if eg is not None:
                grants = int(eg) if grants is None else max(grants, int(eg))
    return best, grants


def build_url(page: int, page_size: int = PAGE_SIZE) -> str:
    return (
        f"{SEARCH_URL}?apiKey={PUBLIC_API_KEY}&text=***"
        f"&pageSize={page_size}&pageNumber={page}"
    )


def build_multipart_body() -> tuple[str, str]:
    """Deterministic multipart body; every part carries Content-Type: application/json."""
    chunks: list[str] = []
    for name, obj in (("query", QUERY), ("languages", LANGUAGES), ("sort", SORT)):
        payload = json.dumps(obj, sort_keys=True, separators=(",", ":"))
        chunks.append(
            f"--{BOUNDARY}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n'
            "Content-Type: application/json\r\n\r\n"
            f"{payload}\r\n"
        )
    chunks.append(f"--{BOUNDARY}--\r\n")
    return "".join(chunks), f"multipart/form-data; boundary={BOUNDARY}"


def _programme(meta: dict[str, Any], identifier: str) -> str:
    fp = _m1(meta, "frameworkProgramme")
    if fp in PROGRAMMES:
        return PROGRAMMES[fp]
    prefix = identifier.split("-")[0].upper()
    return _PREFIX_NAMES.get(prefix, "EU Funding & Tenders")


def _domains(title: str, summary: str, meta: dict[str, Any]) -> list[str]:
    text = " ".join(
        [
            title,
            summary,
            " ".join(str(x) for x in (meta.get("crossCuttingPriorities") or [])),
            " ".join(str(x) for x in (meta.get("keywords") or [])),
        ]
    )
    out: list[str] = ["전 분야"]
    if re.search(r"\bAI\b|artificial intelligence|machine learning", text, re.I):
        out.append("AI")
    if re.search(r"quantum|robot|semiconductor|photonics|biotech|deep tech|nanotech|advanced materials", text, re.I):
        out.append("딥테크")
    if re.search(r"cyber|security", text, re.I):
        out.append("보안")
    if re.search(r"cloud|data|digital|computing|HPC", text, re.I):
        out.append("클라우드")
    if re.search(r"start[\s-]?up|scale[\s-]?up|SME|entrepreneur|innovation", text, re.I):
        out.append("기술창업")
    return list(dict.fromkeys(out))


def parse_eu_payload(
    payload: Any,
    *,
    now: datetime | None = None,
    source_url: str = SEARCH_URL,
) -> list[dict[str, Any]]:
    """Map EU search results to SeedNow records (filters stale/stale-open + other programmes)."""
    if not isinstance(payload, dict):
        return []
    results = payload.get("results")
    if not isinstance(results, list):
        return []
    now_dt = _now_dt(now)
    verified = now_iso(now)
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for r in results:
        if not isinstance(r, dict):
            continue
        meta = r.get("metadata")
        if not isinstance(meta, dict):
            continue
        identifier = _m1(meta, "identifier").strip()
        if not identifier:
            continue
        call_id = _m1(meta, "callIdentifier").strip() or identifier
        fp = _m1(meta, "frameworkProgramme").strip()
        if not (identifier.startswith(PROGRAMME_PREFIXES) or fp in PROGRAMMES):
            continue
        deadline_dt = _deadline_utc(_m1(meta, "deadlineDate"))
        if deadline_dt is None or deadline_dt <= now_dt:
            continue

        slug = slugify(identifier)
        cid = f"eu-funding-{slug}"[:120].rstrip("-") if slug else ""
        if not cid or cid in seen:
            continue
        seen.add(cid)

        title = _clean_text(_m1(meta, "title") or _m1(meta, "callTitle") or identifier)
        if not title:
            continue
        call_title = _clean_text(_m1(meta, "callTitle"))
        summary = _clean_text(_m1(meta, "descriptionByte"), 400)
        if not summary:
            summary = _clean_text(
                f"{title} — {call_title}" if call_title else title, 400
            )
        programme = _programme(meta, identifier)
        types_of_action = _clean_text(_m1(meta, "typesOfAction"))
        is_equity = bool(re.search(r"equity|EIC-EQU|\bEQU\b", types_of_action, re.I))
        max_eur, expected_grants = _max_contribution(meta, identifier)
        open_dt = _parse_dt(_m1(meta, "startDate"))
        portal = _m1(meta, "esST_URL") or _m1(meta, "url")
        if not (portal.startswith("https://") and "/portal/screen/opportunities/topic-details/" in portal):
            portal = PORTAL_BASE + identifier

        caveats = [
            "EU Funding & Tenders 포털 원문 공고문·참가 조건(Conditions)을 확인하세요.",
            "마감 시각은 EU 포털 표기(브뤼셀 시간 17:00) 기준으로 변환한 값입니다.",
            "대부분 EU 회원국·준회원국 소재 법인 또는 국제 컨소시엄 요건이 있습니다.",
        ]
        if call_id:
            caveats.append(f"콜 식별자: {call_id}")
        if types_of_action:
            caveats.append(f"지원 유형(Action): {types_of_action[:120]}")
        if max_eur:
            extra = f", 예상 지원 과제 수 {expected_grants}" if expected_grants else ""
            caveats.append(f"과제당 최대 지원액: EUR {max_eur:,.0f}{extra} (공고 기준).")
        if is_equity:
            caveats.append("EIC 지분 투자(EQU) 트랙 포함 — 지분 조건 확인 필요.")

        disqualifiers = [
            {
                "code": "missing_local_entity",
                "reason": "EU 회원국·준회원국 소재 법인(또는 컨소시엄) 요건 — 한국 법인 단독 신청은 대부분 불가(공고문 확인)",
                "source_url": portal,
            }
        ]

        try:
            rec = make_record(
                canonical_id=cid,
                title=title,
                layer=LAYER,
                country_scope="MULTI",
                target_nationality=["foreign_entity"],
                audience_role="founder_company",
                funding_nature="equity_investment" if is_equity else "grant",
                governing_agency=f"European Commission · {programme}",
                executing_agency=call_title or None,
                official_notice_no=identifier,
                repayable=False,
                equity_required=is_equity,
                status="open",
                open_at_utc=_iso(open_dt),
                deadline_at_utc=_iso(deadline_dt),
                deadline_raw=_m1(meta, "deadlineDate") or None,
                deadline_tz="Europe/Brussels",
                is_rolling=False,
                early_close_risk=False,
                max_amount_krw=None,
                max_amount_currency="EUR",
                support_summary=summary,
                founder_stages=["any"],
                regions=["유럽연합 (EU)", "전 세계"],
                domains=_domains(title, summary, meta),
                disqualifiers=disqualifiers,
                visa_requirements=[],
                critical_caveats=caveats,
                license_kogl="UNSPECIFIED_FACT_ONLY",
                verified_at_utc=verified,
                apply_url=portal,
                sources=[
                    {
                        "url": source_url,
                        "kind": "official_api",
                        "title": "EU Funding & Tenders Search API (SEDIA, public)",
                        "verified_at_utc": verified,
                    },
                    {
                        "url": portal,
                        "kind": "official_page",
                        "title": "EU Funding & Tenders Portal — topic details",
                        "verified_at_utc": verified,
                    },
                ],
                authority_verified=True,
            )
        except Exception:
            continue
        records.append(rec)
    return records


def fetch(
    now=None,
    *,
    fetcher=default_fetcher,
    post=None,
    max_pages: int = MAX_PAGES,
    page_size: int = PAGE_SIZE,
) -> AdapterResult:
    attempts: list[str] = []
    post_fn = post if post is not None else post_for(fetcher)
    if post_fn is None:
        return AdapterResult(
            ADAPTER, LAYER, "failed", [], "post_unavailable: custom fetcher has no POST transport", attempts
        )

    body, content_type = build_multipart_body()
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    pages_ok = 0
    total_results: int | None = None
    exhausted = False
    for page in range(1, max_pages + 1):
        status, text = post_fn(build_url(page, page_size), body, 30, content_type)
        if status != 200 or not text:
            attempts.append(f"search p{page}: http {status or 'network'}")
            break
        payload = parse_json(text)
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            attempts.append(f"search p{page}: unexpected response shape")
            break
        results = payload["results"]
        total = payload.get("totalResults")
        if isinstance(total, int) and total_results is None:
            total_results = total
        pages_ok += 1
        if not results:
            exhausted = True
            break
        page_recs = parse_eu_payload(payload, now=now, source_url=SEARCH_URL)
        new_cnt = 0
        for rec in page_recs:
            cid = rec["canonical_id"]
            if cid in seen:
                continue
            seen.add(cid)
            records.append(rec)
            new_cnt += 1
        attempts.append(f"search p{page}: ok ({len(results)} results, {len(page_recs)} relevant open)")
        if len(results) < page_size:
            exhausted = True
            break
        if total_results is not None and page * page_size >= total_results:
            exhausted = True
            break

    if pages_ok == 0:
        return AdapterResult(ADAPTER, LAYER, "failed", [], "EU Funding & Tenders search failed", attempts)

    complete = exhausted or (total_results is not None and pages_ok * page_size >= total_results)
    if not records:
        coverage = "empty" if complete else "partial"
    else:
        coverage = "complete" if complete else "partial"
    message = (
        f"SEDIA search ok ({pages_ok} page(s), totalResults={total_results}), "
        f"{len(records)} active Horizon/Digital/Innovation Fund topic(s)"
    )
    return AdapterResult(ADAPTER, LAYER, coverage, records, message, attempts)
