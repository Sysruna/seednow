"""Shared adapter plumbing (stdlib HTTP, no keys are ever logged)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable

from ..compliance import robots_disallowed, sanitize_record
from ..schema import SCHEMA_VERSION, with_revision_digest
from ..util import to_utc_iso

USER_AGENT = "SeedNowBot/0.1 (+https://github.com/Sysruna/seednow; open grant metadata collector)"

Fetcher = Callable[[str, int], tuple[int, str]]


@dataclass
class AdapterResult:
    adapter: str
    layer: str
    coverage_status: str  # complete | partial | empty | failed | skipped (optional adapter, no key)
    records: list[dict[str, Any]] = field(default_factory=list)
    message: str = ""
    attempts: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "adapter": self.adapter,
            "layer": self.layer,
            "coverage_status": self.coverage_status,
            "records": len(self.records),
            "message": self.message,
            "attempts": list(self.attempts),
        }


def _validator_headers(headers: Any) -> dict[str, str]:
    """Keep only the conditional-request validators the HTTP cache can reuse."""
    out: dict[str, str] = {}
    try:
        etag = headers.get("ETag") if headers is not None else None
        last_modified = headers.get("Last-Modified") if headers is not None else None
    except Exception:  # pragma: no cover - defensive
        return out
    if etag:
        out["etag"] = str(etag)
    if last_modified:
        out["last_modified"] = str(last_modified)
    return out


def default_request(
    url: str, timeout: int = 20, extra_headers: dict[str, str] | None = None
) -> tuple[int, str, dict[str, str]]:
    """Plain urllib GET that also returns ETag / Last-Modified validators.
    Errors are reduced to a bare code — the URL (which can carry a serviceKey)
    is never echoed back."""
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json, text/xml, text/html;q=0.8, */*;q=0.5",
    }
    if extra_headers:
        headers.update(extra_headers)
    last_status, last_body, last_hdrs = 0, "", {}
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                raw = resp.read()
                return resp.status, raw.decode("utf-8", errors="replace"), _validator_headers(resp.headers)
        except urllib.error.HTTPError as e:
            try:
                body = e.read().decode("utf-8", errors="replace")
            except Exception:  # pragma: no cover - defensive
                body = ""
            code = int(e.code)
            hdrs = _validator_headers(getattr(e, "headers", None))
            if code in (429, 500, 502, 503, 504) and attempt < 2:
                last_status, last_body, last_hdrs = code, body, hdrs
                time.sleep(1.5 * (attempt + 1))
                continue
            return code, body, hdrs
        except Exception:
            last_status, last_body, last_hdrs = 0, "", {}
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
                continue
    return last_status, last_body, last_hdrs


def default_fetcher(url: str, timeout: int = 20) -> tuple[int, str]:
    """Plain urllib GET. Errors are reduced to a bare code — the URL (which can
    carry a serviceKey) is never echoed back."""
    status, body, _ = default_request(url, timeout)
    return status, body


def default_post_request(
    url: str,
    timeout: int = 20,
    extra_headers: dict[str, str] | None = None,
    body: str = "",
    content_type: str = "application/json",
) -> tuple[int, str, dict[str, str]]:
    """Plain urllib POST that also returns ETag / Last-Modified validators.
    Used by the keyless POST-only global APIs (Grants.gov, EU Funding & Tenders).
    Errors are reduced to a bare code — the URL and body are never echoed back."""
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json, text/xml, text/html;q=0.8, */*;q=0.5",
        "Content-Type": content_type,
    }
    if extra_headers:
        headers.update(extra_headers)
    data = (body or "").encode("utf-8")
    try:
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            raw = resp.read()
            return resp.status, raw.decode("utf-8", errors="replace"), _validator_headers(resp.headers)
    except urllib.error.HTTPError as e:
        try:
            text = e.read().decode("utf-8", errors="replace")
        except Exception:  # pragma: no cover - defensive
            text = ""
        return int(e.code), text, _validator_headers(getattr(e, "headers", None))
    except Exception:
        return 0, "", {}


def default_post(url: str, body: str = "", timeout: int = 20, content_type: str = "application/json") -> tuple[int, str]:
    """Plain urllib POST fetcher (url, body, timeout, content_type) -> (status, body)."""
    status, text, _ = default_post_request(url, timeout, None, body, content_type)
    return status, text


def post_for(fetcher: Any) -> Callable[..., tuple[int, str]] | None:
    """Return the POST callable for a fetcher, or None when the fetcher is a
    custom GET-only callable (offline tests): such callers never touch the
    network from a POST-only adapter."""
    post = getattr(fetcher, "post", None)
    if callable(post):
        return post
    if fetcher is default_fetcher or fetcher is None:
        return default_post
    return None


def parse_json(text: str) -> Any | None:
    try:
        return json.loads(text)
    except Exception:
        return None


def infer_disqualifiers(text: str, source_url: str) -> list[dict[str, str]]:
    """Keyword-based disqualification hints from a notice title/summary.
    Conservative: each code is attached only when the notice text names it."""
    t = text or ""
    rules = [
        ("tax_delinquency", ("국세", "지방세", "체납")),
        ("credit_default", ("신용불량", "채무불이행", "회생", "파산")),
        ("duplicate_grant_same_year", ("중복수혜", "중복 지원", "중복지원", "중복 참여")),
        ("prior_recipient", ("기선정", "기 선정", "기지원", "기 지원")),
        ("excluded_industry", ("사행성", "부동산", "유흥", "도박")),
        ("closed_or_suspended", ("휴업", "폐업", "휴·폐업")),
        ("age_or_stage_mismatch", ("연령 초과", "업력 초과", "만 나이 초과", "연령 제한", "업력 제한")),
    ]
    out: list[dict[str, str]] = []
    for code, words in rules:
        hits = [w for w in words if w in t]
        if hits:
            out.append(
                {
                    "code": code,
                    "reason": f"공고문에 '{hits[0]}' 관련 결격·제한 문구가 명시됨(원문 확인)",
                    "source_url": source_url,
                }
            )
    return out


def make_record(
    *,
    canonical_id: str,
    title: str,
    layer: str,
    country_scope: str = "KR",
    target_nationality: str | list[str] = "kr_entity",
    disqualifiers: list[dict[str, str]] | None = None,
    visa_requirements: list[dict[str, str]] | None = None,
    audience_role: str = "founder_company",
    funding_nature: str = "grant",
    governing_agency: str,
    executing_agency: str | None = None,
    official_notice_no: str | None = None,
    repayable: bool = False,
    equity_required: bool = False,
    status: str = "open",
    open_at_utc: str | None = None,
    deadline_at_utc: str | None = None,
    deadline_raw: str | None = None,
    deadline_tz: str = "Asia/Seoul",
    is_rolling: bool = False,
    early_close_risk: bool = False,
    max_amount_krw: float | None = None,
    max_amount_currency: str = "KRW",
    self_funding_ratio_pct: float | None = None,
    support_summary: str,
    founder_stages: list[str] | None = None,
    regions: Any = "전국",
    domains: list[str] | None = None,
    critical_caveats: list[str] | None = None,
    attachments_meta: list[dict[str, Any]] | None = None,
    license_kogl: str = "UNSPECIFIED_FACT_ONLY",
    verified_at_utc: str,
    apply_url: str,
    sources: list[dict[str, Any]],
    authority_verified: bool = False,
    coverage_status: str | None = None,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "canonical_id": canonical_id,
        "revision_digest": "",
        "layer": layer,
        "country_scope": country_scope,
        "target_nationality": target_nationality,
        "status": status,
        "audience_role": audience_role,
        "title": title,
        "official_notice_no": official_notice_no,
        "governing_agency": governing_agency,
        "executing_agency": executing_agency,
        "funding_nature": funding_nature,
        "repayable": repayable,
        "equity_required": equity_required,
        "schedule": {
            "open_at_utc": open_at_utc,
            "deadline_at_utc": deadline_at_utc,
            "deadline_raw": deadline_raw,
            "deadline_tz": deadline_tz,
            "is_rolling": bool(is_rolling),
            "early_close_risk": bool(early_close_risk),
        },
        "support_terms": {
            "max_amount_krw": max_amount_krw,
            "max_amount_currency": max_amount_currency,
            "self_funding_ratio_pct": self_funding_ratio_pct,
            "summary": support_summary,
        },
        "eligibility": {
            "founder_stages": founder_stages or ["any"],
            "regions": regions,
            "domains": domains or ["전 분야"],
            "disqualifiers": disqualifiers or [],
            "visa_requirements": visa_requirements or [],
        },
        "critical_caveats": critical_caveats or [],
        "attachments_meta": attachments_meta or [],
        "compliance": {
            "license_kogl": license_kogl,
            "pii_stripped": True,
            "verified_at_utc": verified_at_utc,
            "apply_url": apply_url,
            "authority_verified": authority_verified,
            "robots_allowed": True,
        },
        "sources": sources,
    }
    if coverage_status:
        record["coverage_status"] = coverage_status
    # PII masking is mandatory on every adapter output, then digest.
    sanitized, _ = sanitize_record(record)
    return with_revision_digest(sanitized)


def now_iso(now=None) -> str:
    from datetime import datetime, timezone

    dt = now or datetime.now(timezone.utc)
    return to_utc_iso(dt)


def is_url_fetchable(url: str) -> bool:
    return not robots_disallowed(url)
