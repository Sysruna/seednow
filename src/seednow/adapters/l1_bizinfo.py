"""L1 adapter — 기업마당 (bizinfo.go.kr) bizinfoApi.do + public list fallback.

Requires env BIZINFO_API_KEY (crtfcKey). Never logs the key.
"""

from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import quote

from ._dates import looks_rolling, parse_range
from .base import (
    AdapterResult,
    default_fetcher,
    infer_disqualifiers,
    make_record,
    now_iso,
    parse_json,
    robots_disallowed,
)
from ..util import sha256_hex, slugify

ADAPTER = "l1_bizinfo"
LAYER = "L1_GOV_API"
API_URL = "https://www.bizinfo.go.kr/uss/rss/bizinfoApi.do"
WEB_FALLBACK = "https://www.bizinfo.go.kr/web/lay1/bbs/S1T122C128/AS/74/list.do"
BIZINFO_HOME = "https://www.bizinfo.go.kr/"
OPERATOR_HINTS = ("운영기관", "운영사", "수행기관", "주관기관 모집", "운영기관 모집", "모집공고 수행")


def build_url(key: str, per_page: int = 100) -> str:
    return (
        f"{API_URL}?crtfcKey={quote(key, safe='')}"
        f"&dataType=json&searchCnt={per_page}&pageUnit={per_page}&pageIndex=1"
    )


def _pick(item: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for k in keys:
        if k in item and item[k] not in (None, ""):
            return item[k]
    return None


def _items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        # The live bizinfoApi.do JSON puts the rows under "jsonArray" (verified
        # 2026-12-30); keep the other legacy wrapper names for compatibility.
        for k in ("jsonArray", "items", "data", "item", "list"):
            v = payload.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
            if isinstance(v, dict):
                nested = _items(v)
                if nested:
                    return nested
    return []


def _clean_url(value: Any) -> str:
    if not value:
        return BIZINFO_HOME
    s = str(value).strip()
    if s.startswith("//"):
        s = "https:" + s
    elif s.startswith("/"):
        s = "https://www.bizinfo.go.kr" + s
    if not re.match(r"^https?://", s):
        s = "https://" + s
    if s.startswith("http://"):
        s = "https://" + s[len("http://"):]
    return s


def classify_audience(title: str) -> str:
    return "operating_agency" if any(h in title for h in OPERATOR_HINTS) else "founder_company"


def parse_bizinfo_payload(
    payload: Any, *, source_url: str = API_URL, now=None
) -> list[dict[str, Any]]:
    verified = now_iso(now)
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in _items(payload):
        title = _pick(item, ("pblancNm", "title", "공고명"))
        if not title:
            continue
        title = re.sub(r"\s+", " ", str(title)).strip()
        pid = _pick(item, ("pblancId", "pblancSn", "id", "공고번호"))
        agency = _pick(item, ("jrsdInsttNm", "주관기관", "insttNm")) or "기업마당"
        exec_agency = _pick(item, ("excInsttNm", "수행기관"))
        period = _pick(item, ("reqstBeginEndDe", "reqstPeriod", "접수기간", "신청기간"))
        url = _clean_url(_pick(item, ("pblancUrl", "url", "상세URL")))
        summary = str(_pick(item, ("pblancCn", "summary", "공고개요", "supportCn")) or "")
        summary = re.sub(r"\s+", " ", summary).strip()[:280]
        hashtags = str(_pick(item, ("hashtags", "hashtag", "분야")) or "")
        domains = [re.sub(r"#", "", h).strip() for h in hashtags.split() if h.strip()] or ["전 분야"]

        slug = slugify(str(pid)) if pid else ""
        cid = f"kr-bizinfo-{slug}" if slug else "kr-bizinfo-" + sha256_hex(f"{title}|{period}")[:12]
        if cid in seen:
            continue
        seen.add(cid)

        rolling = looks_rolling(str(period or ""))
        start_utc, end_utc = (None, None) if rolling else parse_range(str(period or ""))
        audience = classify_audience(title)

        try:
            rec = make_record(
                canonical_id=cid,
                title=title,
                layer=LAYER,
                country_scope="KR",
                target_nationality="kr_entity",
                audience_role=audience,
                funding_nature="grant",
                governing_agency=str(agency),
                executing_agency=str(exec_agency) if exec_agency else None,
                official_notice_no=str(pid) if pid else None,
                status="rolling" if rolling else "open",
                open_at_utc=start_utc,
                deadline_at_utc=end_utc,
                deadline_raw=str(period) if period else None,
                deadline_tz="Asia/Seoul",
                is_rolling=rolling,
                early_close_risk=True,
                support_summary=summary or "기업마당 공고 요약(원문 공고 확인 필요)",
                founder_stages=["any"],
                regions=["전국"],
                domains=domains,
                disqualifiers=infer_disqualifiers(f"{title} {summary}", url),
                visa_requirements=[],
                critical_caveats=[
                    "원문 공고문의 신청 자격·제출 서류·마감 시각을 확인하세요.",
                    "기업마당 API 응답은 지연·변동될 수 있습니다.",
                ],
                license_kogl="UNSPECIFIED_FACT_ONLY",
                verified_at_utc=verified,
                apply_url=url,
                sources=[
                    {
                        "url": source_url,
                        "kind": "official_api",
                        "title": "기업마당 bizinfoApi.do",
                        "verified_at_utc": verified,
                    }
                ],
                authority_verified=True,
            )
        except Exception:
            continue
        records.append(rec)
    return records


_LINK_RE = re.compile(
    r"""<a[^>]+href=["']([^"']*(?:S1T122C128|pblanc|bbs)[^"']*)["'][^>]*>(.*?)</a>""",
    re.IGNORECASE | re.DOTALL,
)
_TAG_RE = re.compile(r"<[^>]+>")


def parse_bizinfo_web(html: str, *, now=None) -> list[dict[str, Any]]:
    if not html:
        return []
    verified = now_iso(now)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for href, inner in _LINK_RE.findall(html):
        title = re.sub(r"\s+", " ", _TAG_RE.sub(" ", inner)).strip()
        if len(title) < 5:
            continue
        url = _clean_url(href)
        cid = "kr-bizinfo-web-" + sha256_hex(title)[:12]
        if cid in seen:
            continue
        seen.add(cid)
        try:
            rec = make_record(
                canonical_id=cid,
                title=title,
                layer=LAYER,
                country_scope="KR",
                governing_agency="기업마당",
                funding_nature="grant",
                status="open",
                deadline_at_utc=None,
                deadline_raw=None,
                is_rolling=True,
                early_close_risk=True,
                support_summary="기업마당 공개 목록 웹 폴백(상세는 원문 확인).",
                founder_stages=["any"],
                critical_caveats=["웹 폴백 수집으로 마감일·자격은 원문 공고에서 확인해야 합니다."],
                license_kogl="UNSPECIFIED_FACT_ONLY",
                verified_at_utc=verified,
                apply_url=url,
                sources=[
                    {
                        "url": WEB_FALLBACK,
                        "kind": "official_page",
                        "title": "기업마당 지원사업 공고 목록",
                        "verified_at_utc": verified,
                    }
                ],
                coverage_status="manual_check",
            )
        except Exception:
            continue
        out.append(rec)
    return out


def fetch(
    now=None, *, fetcher=default_fetcher, key: str | None = None, per_page: int = 100
) -> AdapterResult:
    attempts: list[str] = []
    api_key = key if key is not None else os.environ.get("BIZINFO_API_KEY", "")
    if not api_key:
        return AdapterResult(
            ADAPTER,
            LAYER,
            "failed",
            [],
            "missing_key: BIZINFO_API_KEY not set (skipped)",
            ["missing_key:BIZINFO_API_KEY"],
        )

    status, body = fetcher(build_url(api_key, per_page), 25)
    if status == 200 and body:
        payload = parse_json(body)
        if payload is not None:
            recs = parse_bizinfo_payload(payload, source_url=API_URL, now=now)
            if recs:
                attempts.append(f"bizinfoApi.do: ok ({len(recs)} records)")
                return AdapterResult(ADAPTER, LAYER, "complete", recs, "bizinfoApi.do ok", attempts)
            attempts.append("bizinfoApi.do: empty items")
        else:
            attempts.append("bizinfoApi.do: non-json response")
    else:
        attempts.append(f"bizinfoApi.do: http {status or 'network'}")

    if robots_disallowed(WEB_FALLBACK):
        attempts.append("web: disallowed by robots.txt")
    else:
        status, body = fetcher(WEB_FALLBACK, 25)
        if status == 200 and body:
            recs = parse_bizinfo_web(body, now=now)
            if recs:
                attempts.append(f"web: ok ({len(recs)} records, metadata-only)")
                return AdapterResult(
                    ADAPTER, LAYER, "partial", recs, "web fallback (partial coverage)", attempts
                )
            attempts.append("web: no rows parsed")
        else:
            attempts.append(f"web: http {status or 'network'}")

    return AdapterResult(ADAPTER, LAYER, "failed", [], "all bizinfo fallbacks failed", attempts)
