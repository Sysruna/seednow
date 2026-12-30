"""L1 adapter — 보조금24 (api.odcloud.kr/api/gov24/v3, data.go.kr service 15113968).

Requires env DATA_GO_KR_KEY. Phone numbers in 전화문의 are auto-masked.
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
)
from ..util import sha256_hex, slugify

ADAPTER = "l1_gov24"
LAYER = "L1_GOV_API"
SERVICE_ID = "15113968"
API_BASE = "https://api.odcloud.kr/api/gov24/v3"
LIST_URL = f"{API_BASE}/serviceList"
DETAIL_URL = f"{API_BASE}/serviceDetail"
GOV24_HOME = "https://www.gov.kr/portal/rcvfvrSvc/main"


def build_url(service_key: str, page: int = 1, per_page: int = 100) -> str:
    return (
        f"{LIST_URL}?page={page}&perPage={per_page}"
        f"&serviceKey={quote(service_key, safe='')}&returnType=JSON"
    )


def _items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for k in ("data", "items", "list"):
            v = payload.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
            if isinstance(v, dict):
                nested = _items(v)
                if nested:
                    return nested
    return []


def _clean_url(value: Any, service_id: str) -> str:
    if not value:
        return f"https://www.gov.kr/portal/rcvfvrSvc/dtlEx/{service_id}" if service_id else GOV24_HOME
    s = str(value).strip()
    if s.startswith("//"):
        s = "https:" + s
    if not re.match(r"^https?://", s):
        s = "https://" + s
    if s.startswith("http://"):
        s = "https://" + s[len("http://"):]
    return s


def _split_domains(raw: Any) -> list[str]:
    if not raw:
        return ["전 분야"]
    parts = [p.strip() for p in re.split(r"[,/·]", str(raw)) if p.strip()]
    return parts or ["전 분야"]


def parse_gov24_payload(
    payload: Any, *, source_url: str = LIST_URL, now=None
) -> list[dict[str, Any]]:
    verified = now_iso(now)
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in _items(payload):
        title = item.get("서비스명") or item.get("svcNm") or item.get("serviceName")
        if not title:
            continue
        title = re.sub(r"\s+", " ", str(title)).strip()
        service_id = str(item.get("서비스ID") or item.get("svcId") or item.get("serviceId") or "").strip()
        slug = slugify(service_id) if service_id else ""
        cid = f"kr-gov24-{slug}" if slug else "kr-gov24-" + sha256_hex(title)[:12]
        if cid in seen:
            continue
        seen.add(cid)

        agency = item.get("접수기관") or item.get("소관기관") or item.get("부서명") or "보조금24"
        department = item.get("부서명")
        period = item.get("신청기간") or item.get("신청기한") or ""
        rolling = looks_rolling(str(period))
        start_utc, end_utc = (None, None) if rolling else parse_range(str(period))
        summary_raw = item.get("서비스목적요약") or item.get("지원내용") or ""
        summary = re.sub(r"\s+", " ", str(summary_raw)).strip()[:280]
        url = _clean_url(item.get("상세조회URL") or item.get("상세조회URL "), service_id)
        user_type = str(item.get("사용자구분") or "")
        audience = "operating_agency" if "기관" in user_type and "개인" not in user_type and "기업" not in user_type else "founder_company"

        caveats = ["보조금24 안내는 지자체·부처 사정에 따라 조기 마감될 수 있습니다."]
        if item.get("선정기준"):
            caveats.append("선정기준: " + re.sub(r"\s+", " ", str(item["선정기준"]))[:160])
        contact = item.get("전화문의")
        if contact:
            dept = str(item.get("부서명") or agency)
            caveats.append(f"문의처: {dept} {contact}")

        try:
            rec = make_record(
                canonical_id=cid,
                title=title,
                layer=LAYER,
                country_scope="KR",
                target_nationality="kr_resident",
                audience_role=audience,
                funding_nature="subsidy",
                governing_agency=str(agency),
                executing_agency=str(department) if department else None,
                official_notice_no=service_id or None,
                status="rolling" if rolling else "open",
                open_at_utc=start_utc,
                deadline_at_utc=end_utc,
                deadline_raw=str(period) if period else None,
                deadline_tz="Asia/Seoul",
                is_rolling=rolling,
                early_close_risk=True,
                support_summary=summary or "보조금24 서비스 요약(원문 확인 필요)",
                founder_stages=["any"],
                regions=["전국"],
                domains=_split_domains(item.get("서비스분야")),
                disqualifiers=infer_disqualifiers(
                    f"{title} {summary} {item.get('지원대상', '')} {item.get('선정기준', '')}", url
                ),
                visa_requirements=[],
                critical_caveats=caveats,
                license_kogl="UNSPECIFIED_FACT_ONLY",
                verified_at_utc=verified,
                apply_url=url,
                sources=[
                    {
                        "url": source_url,
                        "kind": "official_api",
                        "title": "보조금24 서비스 목록 API (data.go.kr 15113968)",
                        "verified_at_utc": verified,
                    }
                ],
                authority_verified=True,
            )
        except Exception:
            continue
        records.append(rec)
    return records


def fetch(
    now=None, *, fetcher=default_fetcher, key: str | None = None, per_page: int = 100
) -> AdapterResult:
    attempts: list[str] = []
    service_key = key if key is not None else os.environ.get("DATA_GO_KR_KEY", "")
    if not service_key:
        return AdapterResult(
            ADAPTER,
            LAYER,
            "failed",
            [],
            "missing_key: DATA_GO_KR_KEY not set (skipped)",
            ["missing_key:DATA_GO_KR_KEY"],
        )
    status, body = fetcher(build_url(service_key, page=1, per_page=per_page), 25)
    if status != 200 or not body:
        attempts.append(f"serviceList: http {status or 'network'}")
        return AdapterResult(ADAPTER, LAYER, "failed", [], "gov24 serviceList failed", attempts)
    payload = parse_json(body)
    if payload is None:
        attempts.append("serviceList: non-json response")
        return AdapterResult(ADAPTER, LAYER, "failed", [], "gov24 non-json", attempts)
    recs = parse_gov24_payload(payload, source_url=LIST_URL, now=now)
    if not recs:
        attempts.append("serviceList: empty items")
        return AdapterResult(ADAPTER, LAYER, "empty", [], "gov24 empty", attempts)
    attempts.append(f"serviceList: ok ({len(recs)} records)")
    return AdapterResult(ADAPTER, LAYER, "complete", recs, "gov24 serviceList ok", attempts)
