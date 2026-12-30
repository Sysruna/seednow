"""L1 adapter — K-Startup (data.go.kr service 15125364).

3-tier fallback:
  1. kisedKstartupService02 / getAnnouncementInformation02
  2. kisedKstartupService01 / getAnnouncementInformation01
  3. public web list fallback (robots.txt allowed path only; metadata-only)

Requires env DATA_GO_KR_KEY. The key is never logged or stored in a record.
"""

from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import quote

from ._dates import looks_rolling, parse_kst_datetime, parse_range
from .base import (
    AdapterResult,
    default_fetcher,
    infer_disqualifiers,
    make_record,
    now_iso,
    parse_json,
    robots_disallowed,
    sanitize_record,
)
from ..schema import with_revision_digest
from ..util import sha256_hex, slugify

ADAPTER = "l1_kstartup"
LAYER = "L1_GOV_API"
SERVICE_ID = "15125364"
ENDPOINT_V02 = "https://apis.data.go.kr/B552735/kisedKstartupService02/getAnnouncementInformation02"
ENDPOINT_V01 = "https://apis.data.go.kr/B552735/kisedKstartupService01/getAnnouncementInformation01"
WEB_FALLBACK = "https://www.k-startup.go.kr/web/contents/bizpbanc-ongoing.do"
KSTARTUP_HOME = "https://www.k-startup.go.kr/"


def build_url(endpoint: str, key: str, page: int = 1, per_page: int = 100) -> str:
    return (
        f"{endpoint}?serviceKey={quote(key, safe='')}"
        f"&page={page}&perPage={per_page}&pageNo={page}&numOfRows={per_page}"
        f"&returnType=json&type=json"
    )


def extract_items(payload: Any) -> list[dict[str, Any]]:
    """Find the first list of plain objects inside common Korean open-API shapes."""
    if payload is None:
        return []
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for key in ("data", "items", "item", "list"):
            v = payload.get(key)
            if isinstance(v, list) and any(isinstance(x, dict) for x in v):
                return [x for x in v if isinstance(x, dict)]
            if isinstance(v, dict):
                nested = extract_items(v)
                if nested:
                    return nested
        for key in ("response", "body", "result", "results"):
            v = payload.get(key)
            if isinstance(v, (dict, list)):
                nested = extract_items(v)
                if nested:
                    return nested
    return []


def _pick(item: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for k in keys:
        if k in item and item[k] not in (None, ""):
            return item[k]
    return None


def _clean_url(value: Any, fallback: str = KSTARTUP_HOME) -> str:
    if not value:
        return fallback
    s = str(value).strip()
    if not s:
        return fallback
    if s.startswith("//"):
        s = "https:" + s
    elif s.startswith("/"):
        s = "https://www.k-startup.go.kr" + s
    if not re.match(r"^https?://", s):
        s = "https://" + s
    if s.startswith("http://"):
        s = "https://" + s[len("http://"):]
    return s


def _stages_from_enyy(raw: Any) -> list[str]:
    """Map K-Startup 업력구분(biz_enyy) to canonical founder stages."""
    if not raw:
        return ["any"]
    s = str(raw)
    if "예비" in s:
        stages = ["pre_seed", "seed"]
    else:
        stages = []
    if "3년미만" in s or "3년 이하" in s:
        stages.append("early_3y")
    if "7년미만" in s or "7년 이하" in s:
        stages.append("growth_7y")
    if "10년미만" in s or "10년 이하" in s:
        stages.append("growth_7y")
    if not stages:
        return ["any"]
    # de-dup while keeping order
    out: list[str] = []
    for x in stages:
        if x not in out:
            out.append(x)
    return out


def _fix_detail_url(url: str, notice_no: Any) -> str:
    """The public API returns `pbancSn=1` as a placeholder for every row; restore
    the real announcement number so the deep link works and dedup URLs stay unique."""
    if not notice_no or not url:
        return url
    n = str(notice_no).strip()
    if not n:
        return url
    if re.search(r"([?&]pbancSn=)1(&|$)", url):
        url = re.sub(r"([?&]pbancSn=)1(&|$)", lambda m: f"{m.group(1)}{n}{m.group(2)}", url, count=1)
    return url


def _canonical_id(notice_no: Any, title: str, end_raw: Any) -> str:
    slug = slugify(str(notice_no)) if notice_no else ""
    if slug:
        return f"kr-kstartup-{slug}"[:120].rstrip("-")
    tslug = slugify(f"{title} {end_raw or ''}")
    if tslug:
        return f"kr-kstartup-{tslug}"[:120].rstrip("-")
    return "kr-kstartup-" + sha256_hex(f"{title}|{end_raw}")[:12]


def parse_kstartup_payload(
    payload: Any,
    *,
    source_url: str = ENDPOINT_V02,
    now=None,
) -> list[dict[str, Any]]:
    items = extract_items(payload)
    verified = now_iso(now)
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        title = _pick(
            item,
            ("biz_pbanc_nm", "intg_pbanc_biz_nm", "pbancNm", "intgrtPbancNm", "bizNm", "title", "공고명"),
        )
        if not title:
            continue
        title = re.sub(r"\s+", " ", str(title)).strip()
        notice_no = _pick(
            item, ("pbanc_sn", "pbancSn", "intgrtPbancSn", "pbancNo", "noticeNo", "공고번호")
        )
        agency = (
            _pick(item, ("pbanc_ntrp_nm", "pbancInstNm", "sprv_inst", "sprvInstNm", "insttNm", "주관기관"))
            or "창업진흥원"
        )
        exec_agency = _pick(item, ("sprv_inst", "operInstNm", "excInsttNm", "주최기관"))
        open_raw = _pick(
            item, ("pbanc_rcpt_bgng_dt", "aplyBgngDt", "rcptBgngDt", "reqstBeginDe", "aplyBeginDt")
        )
        end_raw = _pick(
            item, ("pbanc_rcpt_end_dt", "aplyEndDt", "rcptEndDt", "reqstEndDe", "aplyEndDe")
        )
        url = _clean_url(
            _pick(item, ("detl_pg_url", "detlUrl", "biz_aply_url", "url", "link", "pbancUrl", "상세URL")),
            KSTARTUP_HOME,
        )
        url = _fix_detail_url(url, notice_no)
        summary = _pick(item, ("pbanc_ctnt", "support_ctnt", "aply_trgt_ctnt", "pbancCn", "bizCn", "summary", "supportCn")) or ""
        summary = re.sub(r"\s+", " ", str(summary)).strip()[:280]
        domain = _pick(item, ("supt_biz_clsfc", "bizClsfNm", "supportFieldNm", "fieldNm", "hashtags"))
        region_raw = _pick(item, ("supt_regin",))
        exclusion_raw = _pick(item, ("aply_excl_trgt_ctnt",))
        enyy_raw = _pick(item, ("biz_enyy",))
        age_raw = _pick(item, ("biz_trgt_age",))
        prgs_raw = _pick(item, ("rcrt_prgs_yn",))
        closed_flag = str(prgs_raw).strip().upper() == "N" if prgs_raw is not None else False
        if str(exclusion_raw).strip() in ("None", "null", ""):
            exclusion_raw = None
        if str(age_raw).strip() in ("None", "null", ""):
            age_raw = None
        if str(region_raw).strip() in ("None", "null", ""):
            region_raw = None
        disqualifiers = infer_disqualifiers(
            " ".join(str(x) for x in (title, summary, exclusion_raw) if x), url
        )
        if exclusion_raw:
            disqualifiers.append(
                {
                    "code": "other",
                    "reason": "제외대상: " + re.sub(r"\s+", " ", str(exclusion_raw)).strip()[:160],
                    "source_url": url,
                }
            )
        caveats = ["원문 공고문·첨부파일의 신청 자격과 마감 시각을 반드시 확인하세요."]
        if enyy_raw:
            caveats.append("업력 조건: " + re.sub(r"\s+", " ", str(enyy_raw)).strip()[:120])
        if age_raw:
            caveats.append("연령 조건: " + re.sub(r"\s+", " ", str(age_raw)).strip()[:120])
        if exclusion_raw:
            caveats.append("제외대상: " + re.sub(r"\s+", " ", str(exclusion_raw)).strip()[:160])

        cid = _canonical_id(notice_no, title, end_raw)
        if cid in seen:
            cid = f"{cid}-{sha256_hex(str(notice_no) + title)[:6]}"
        seen.add(cid)

        rolling = looks_rolling(str(end_raw or ""))
        open_utc = parse_kst_datetime(open_raw, default_time=(0, 0)) if open_raw else None
        deadline_utc = None if rolling else parse_kst_datetime(end_raw, default_time=(18, 0))

        attachments = []
        file_url = _pick(item, ("atchFileUrl", "fileUrl", "pbancFileUrl"))
        if file_url:
            file_url = _clean_url(file_url, KSTARTUP_HOME)
            disallowed = robots_disallowed(file_url)
            attachments.append(
                {
                    "filename": str(_pick(item, ("atchFileNm", "fileNm")) or "attachment"),
                    "url": file_url,
                    "robots_allowed": not disallowed,
                    "parse_status": "skipped_robots_disallowed"
                    if disallowed
                    else "manual_check_required",
                }
            )

        try:
            rec = make_record(
                canonical_id=cid,
                title=title,
                layer=LAYER,
                country_scope="KR",
                target_nationality="kr_entity",
                audience_role="founder_company",
                funding_nature="grant",
                governing_agency=str(agency),
                executing_agency=str(exec_agency) if exec_agency else None,
                official_notice_no=str(notice_no) if notice_no else None,
                status="closed_early" if closed_flag else ("rolling" if rolling else "open"),
                open_at_utc=open_utc,
                deadline_at_utc=deadline_utc,
                deadline_raw=str(end_raw) if end_raw else None,
                deadline_tz="Asia/Seoul",
                is_rolling=rolling,
                early_close_risk=True,
                support_summary=summary or "K-Startup 공고 요약(원문 공고문 확인 필요)",
                founder_stages=_stages_from_enyy(enyy_raw),
                regions=[r.strip() for r in str(region_raw).split(",") if r.strip()] if region_raw else ["전국"],
                domains=[d.strip() for d in str(domain).split(",") if d.strip()] if domain else ["전 분야"],
                disqualifiers=disqualifiers,
                visa_requirements=[],
                critical_caveats=caveats,
                license_kogl="UNSPECIFIED_FACT_ONLY",
                verified_at_utc=verified,
                apply_url=url,
                sources=[
                    {
                        "url": url,
                        "kind": "official_page",
                        "title": "K-Startup 공고 원문 (data.go.kr 15125364)",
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
    r"""<a[^>]+href=["']([^"']*(?:bizpbanc|pbancSn|bizpbanc-ongoing)[^"']*)["'][^>]*>(.*?)</a>""",
    re.IGNORECASE | re.DOTALL,
)
_TAG_RE = re.compile(r"<[^>]+>")


def parse_kstartup_web(html: str, *, now=None) -> list[dict[str, Any]]:
    """Minimal public-list fallback. Metadata only, never fetches attachments."""
    if not html:
        return []
    verified = now_iso(now)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for href, inner in _LINK_RE.findall(html):
        title = re.sub(r"\s+", " ", _TAG_RE.sub(" ", inner)).strip()
        if len(title) < 4:
            continue
        url = _clean_url(href, KSTARTUP_HOME)
        m = re.search(r"(?:pbancSn|sn)=([0-9A-Za-z]+)", url)
        cid = f"kr-kstartup-web-{slugify(m.group(1)) if m else sha256_hex(title)[:10]}"
        if cid in seen:
            continue
        seen.add(cid)
        try:
            rec = make_record(
                canonical_id=cid,
                title=title,
                layer=LAYER,
                country_scope="KR",
                governing_agency="창업진흥원",
                funding_nature="grant",
                status="open",
                deadline_at_utc=None,
                deadline_raw=None,
                is_rolling=True,
                early_close_risk=True,
                support_summary="K-Startup 공개 목록 웹 폴백(상세는 원문 확인).",
                founder_stages=["any"],
                critical_caveats=["웹 폴백 수집으로 마감일·자격은 원문 공고에서 확인해야 합니다."],
                license_kogl="UNSPECIFIED_FACT_ONLY",
                verified_at_utc=verified,
                apply_url=url,
                sources=[
                    {
                        "url": WEB_FALLBACK,
                        "kind": "official_page",
                        "title": "K-Startup 진행중 공고 목록",
                        "verified_at_utc": verified,
                    }
                ],
                coverage_status="manual_check",
            )
        except Exception:
            continue
        rec["revision_digest"] = with_revision_digest(rec)["revision_digest"]
        out.append(rec)
    return out


def fetch(
    now=None,
    *,
    fetcher=default_fetcher,
    key: str | None = None,
    per_page: int = 100,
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

    max_pages = 5
    for name, endpoint in (("kisedKstartupService02", ENDPOINT_V02), ("kisedKstartupService01", ENDPOINT_V01)):
        all_recs: list[dict[str, Any]] = []
        seen_cids: set[str] = set()
        pages_ok = 0
        for page in range(1, max_pages + 1):
            url = build_url(endpoint, service_key, page=page, per_page=per_page)
            status, body = fetcher(url, 25)
            if status != 200 or not body:
                attempts.append(f"{name if page == 1 else f'{name} p{page}'}: http {status or 'network'}")
                break
            payload = parse_json(body)
            if payload is None:
                attempts.append(f"{name if page == 1 else f'{name} p{page}'}: non-json response")
                break
            raw_rows = extract_items(payload)
            recs = parse_kstartup_payload(payload, source_url=endpoint, now=now)
            pages_ok += 1
            new_cnt = 0
            for r in recs:
                cid = r.get("canonical_id")
                if cid and cid not in seen_cids:
                    seen_cids.add(cid)
                    all_recs.append(r)
                    new_cnt += 1
            if len(raw_rows) < per_page or new_cnt == 0:
                break
        if all_recs:
            attempts.append(f"{name}: ok ({len(all_recs)} records across {pages_ok} page(s))")
            return AdapterResult(
                ADAPTER, LAYER, "complete", all_recs, f"{name} ok", attempts
            )
        if pages_ok == 0:
            continue
        attempts.append(f"{name}: empty items")

    if robots_disallowed(WEB_FALLBACK):
        attempts.append("web: disallowed by robots.txt")
    else:
        status, body = fetcher(WEB_FALLBACK, 25)
        if status == 200 and body:
            recs = parse_kstartup_web(body, now=now)
            if recs:
                attempts.append(f"web: ok ({len(recs)} records, metadata-only)")
                return AdapterResult(
                    ADAPTER,
                    LAYER,
                    "partial",
                    recs,
                    "web fallback (partial coverage)",
                    attempts,
                )
            attempts.append("web: no rows parsed")
        else:
            attempts.append(f"web: http {status or 'network'}")

    return AdapterResult(
        ADAPTER, LAYER, "failed", [], "all K-Startup fallbacks failed", attempts
    )
