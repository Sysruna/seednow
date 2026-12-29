"""Compliance guardrails: PII auto-masking, affiliate-link blocking, KOGL policy, robots.txt guard."""

from __future__ import annotations

import copy
import re
from typing import Any
from urllib.parse import parse_qsl, urlparse
from urllib.robotparser import RobotFileParser

# ---------------------------------------------------------------- PII masking

RRN_RE = re.compile(r"(?<!\d)\d{6}[-.\s]?[1-8]\d{6}(?!\d)")
PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?82[-.\s]?)?0?1[016789][-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)"
)
LANDLINE_RE = re.compile(r"(?<!\d)0\d{1,2}[-.\s]\d{3,4}[-.\s]\d{4}(?!\d)")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
NAME_COLON_RE = re.compile(
    r"(담당(?:자)?\s*(?:성명|이름)?\s*[:：]\s*)([가-힣]{2,4})"
)
NAME_TITLE_RE = re.compile(
    r"(담당(?:자)?\s+)([가-힣]{2,4})(?=\s*(?:님|과장|팀장|주무관|사원|매니저|연구원|책임|대리|차장|부장))"
)
NAME_STOPWORDS = {"문의", "안내", "확인", "담당", "부서", "기관", "없음", "관련"}

_PII_KEYS_SKIP = {"canonical_id", "revision_digest", "schema_version"}


def _mask_name(match: re.Match[str], prefix_group: int = 1) -> str:
    name = match.group(2)
    if name in NAME_STOPWORDS:
        return match.group(0)
    return f"{match.group(prefix_group)}[NAME]"


def mask_pii(text: str) -> tuple[str, dict[str, int]]:
    """Mask resident numbers, phone numbers, e-mail addresses and 담당자 names."""
    counts = {"rrn": 0, "phone": 0, "email": 0, "name": 0}
    if not isinstance(text, str) or not text:
        return text, counts

    def _sub(pattern: re.Pattern[str], repl: str, key: str, s: str) -> str:
        out, n = pattern.subn(repl, s)
        counts[key] += n
        return out

    s = _sub(RRN_RE, "[RRN]", "rrn", text)
    s = _sub(PHONE_RE, "[PHONE]", "phone", s)
    s = _sub(LANDLINE_RE, "[PHONE]", "phone", s)
    s = _sub(EMAIL_RE, "[EMAIL]", "email", s)
    s, n = NAME_COLON_RE.subn(_mask_name, s)
    counts["name"] += n
    s, n = NAME_TITLE_RE.subn(_mask_name, s)
    counts["name"] += n
    return s, counts


def contains_pii(text: str) -> bool:
    if not isinstance(text, str) or not text:
        return False
    _, counts = mask_pii(text)
    return sum(counts.values()) > 0


def _walk_strings(node: Any, path: str = ""):
    if isinstance(node, dict):
        for k, v in node.items():
            if not path and k in _PII_KEYS_SKIP:
                continue
            if isinstance(v, str) and k.endswith("_utc"):
                continue
            yield from _walk_strings(v, f"{path}.{k}" if path else k)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk_strings(v, f"{path}[{i}]")
    elif isinstance(node, str):
        yield path, node


def sanitize_record(record: dict[str, Any]) -> tuple[dict[str, Any], dict[str, int]]:
    """Deep-copy a record and mask every PII-like string; marks pii_stripped=true."""
    out = copy.deepcopy(record)
    totals = {"rrn": 0, "phone": 0, "email": 0, "name": 0}

    def _walk(node: Any, top: bool = False) -> Any:
        if isinstance(node, dict):
            for k, v in node.items():
                if top and k in _PII_KEYS_SKIP:
                    continue
                if isinstance(v, str) and k.endswith("_utc"):
                    continue
                node[k] = _walk(v)
            return node
        if isinstance(node, list):
            return [_walk(v) for v in node]
        if isinstance(node, str):
            masked, counts = mask_pii(node)
            for k, n in counts.items():
                totals[k] += n
            return masked
        return node

    _walk(out, top=True)
    comp = out.setdefault("compliance", {})
    comp["pii_stripped"] = True
    return out, totals


def pii_violations(record: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for path, text in _walk_strings(record):
        if contains_pii(text):
            errors.append(f"PII detected at {path}")
    comp = record.get("compliance") or {}
    if comp.get("pii_stripped") is not True:
        errors.append("compliance.pii_stripped must be true")
    return errors


# ---------------------------------------------------------------- affiliate links

AFFILIATE_PARAM_NAMES = {
    "ref",
    "ref_src",
    "ref_url",
    "via",
    "aff",
    "aff_id",
    "affiliate",
    "affiliate_id",
    "aff_code",
    "referral",
    "referral_code",
    "referral_id",
    "partner",
    "partner_id",
    "irclickid",
    "clickid",
    "sub_id",
    "subid",
}
AFFILIATE_UTM_VALUES = {"affiliate", "referral", "partner", "cpa", "paid_affiliate", "influencer"}
AFFILIATE_HOSTS = {
    "bit.ly",
    "tinyurl.com",
    "t.co",
    "goo.gl",
    "link.coupang.com",
    "coupa.ng",
    "bitt.ly",
}


def affiliate_reason(url: str) -> str | None:
    """Return a reason string if the URL looks like an affiliate/referral link."""
    if not isinstance(url, str) or not url:
        return None
    try:
        p = urlparse(url)
    except ValueError:
        return "unparseable url"
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host in AFFILIATE_HOSTS:
        return f"affiliate/shortener host {host}"
    for k, v in parse_qsl(p.query, keep_blank_values=True):
        kl = k.lower()
        if kl in AFFILIATE_PARAM_NAMES:
            return f"affiliate/referral parameter '{k}'"
        if kl == "utm_medium" and v.lower() in AFFILIATE_UTM_VALUES:
            return f"utm_medium={v}"
        if kl == "utm_source" and v.lower() in AFFILIATE_UTM_VALUES:
            return f"utm_source={v}"
    return None


def is_affiliate_url(url: str) -> bool:
    return affiliate_reason(url) is not None


def _walk_urls(node: Any, path: str = ""):
    if isinstance(node, dict):
        for k, v in node.items():
            p = f"{path}.{k}" if path else k
            if isinstance(v, str) and (k == "url" or k.endswith("_url") or k == "merged_sources"):
                yield p, v
            else:
                yield from _walk_urls(v, p)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            p = f"{path}[{i}]"
            if isinstance(v, str) and path.endswith(("merged_sources", "url", "_url")):
                yield p, v
            else:
                yield from _walk_urls(v, p)


def find_affiliate_links(record: dict[str, Any]) -> list[tuple[str, str]]:
    """Return (path, reason) for every affiliate/referral URL in the record."""
    bad: list[tuple[str, str]] = []
    for path, url in _walk_urls(record):
        reason = affiliate_reason(url)
        if reason:
            bad.append((path, reason))
    # merged_sources is a plain list under a non-url key
    for i, url in enumerate(record.get("merged_sources") or []):
        reason = affiliate_reason(url)
        if reason:
            bad.append((f"merged_sources[{i}]", reason))
    # de-duplicate
    seen: set[tuple[str, str]] = set()
    out: list[tuple[str, str]] = []
    for item in bad:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


# ---------------------------------------------------------------- KOGL / license policy

KOGL_POLICIES: dict[str, dict[str, bool]] = {
    # UNSPECIFIED_FACT_ONLY: we keep only factual metadata + deep link, never full text/files.
    "UNSPECIFIED_FACT_ONLY": {
        "attribution": False,
        "commercial_use": False,
        "modification": False,
        "full_text_reuse": False,
        "fact_only": True,
    },
    "KOGL_TYPE_1": {
        "attribution": True,
        "commercial_use": True,
        "modification": True,
        "full_text_reuse": True,
        "fact_only": False,
    },
    "KOGL_TYPE_2": {
        "attribution": True,
        "commercial_use": False,
        "modification": True,
        "full_text_reuse": True,
        "fact_only": False,
    },
    "KOGL_TYPE_3": {
        "attribution": True,
        "commercial_use": True,
        "modification": False,
        "full_text_reuse": True,
        "fact_only": False,
    },
    "KOGL_TYPE_4": {
        "attribution": True,
        "commercial_use": False,
        "modification": False,
        "full_text_reuse": True,
        "fact_only": False,
    },
    "CC_BY_4_0": {
        "attribution": True,
        "commercial_use": True,
        "modification": True,
        "full_text_reuse": True,
        "fact_only": False,
    },
    "CC0_1_0": {
        "attribution": False,
        "commercial_use": True,
        "modification": True,
        "full_text_reuse": True,
        "fact_only": False,
    },
    "PUBLIC_DOMAIN": {
        "attribution": False,
        "commercial_use": True,
        "modification": True,
        "full_text_reuse": True,
        "fact_only": False,
    },
    "OGL_UK_3_0": {
        "attribution": True,
        "commercial_use": True,
        "modification": True,
        "full_text_reuse": True,
        "fact_only": False,
    },
}


def kogl_policy(tag: str) -> dict[str, bool]:
    if tag not in KOGL_POLICIES:
        raise ValueError(f"unknown license_kogl tag: {tag!r}")
    return dict(KOGL_POLICIES[tag])


def license_violations(record: dict[str, Any]) -> list[str]:
    comp = record.get("compliance") or {}
    tag = comp.get("license_kogl")
    if tag not in KOGL_POLICIES:
        return [f"compliance.license_kogl: unknown tag {tag!r}"]
    policy = KOGL_POLICIES[tag]
    errors: list[str] = []
    if policy["fact_only"]:
        for i, att in enumerate(record.get("attachments_meta") or []):
            if isinstance(att, dict) and att.get("parse_status") == "parsed":
                errors.append(
                    f"attachments_meta[{i}]: full text parsed under fact-only license {tag} — "
                    "only extracted_summary_only / deep link is allowed"
                )
    return errors


# ---------------------------------------------------------------- robots.txt guard

ROBOTS_DEFAULT_DISALLOW_PREFIXES = (
    "/afile/",  # K-Startup attachments (robots.txt Disallow)
    "/uploads/",  # bizinfo uploads
    "/atchFile",
    "/fileDown",
    "/download",
)


def robots_disallowed(url: str, robots_txt: str | None = None) -> bool:
    """True when the URL path must not be fetched. Fail-closed if robots.txt given."""
    p = urlparse(url)
    path = p.path or "/"
    if p.query:
        full = f"{path}?{p.query}"
    else:
        full = path
    if robots_txt is not None:
        rp = RobotFileParser()
        rp.parse(robots_txt.splitlines())
        return not rp.can_fetch("SeedNowBot", full)
    for prefix in ROBOTS_DEFAULT_DISALLOW_PREFIXES:
        if path.startswith(prefix) or full.startswith(prefix):
            return True
    return False


# ---------------------------------------------------------------- combined gate


def compliance_gate(record: dict[str, Any]) -> list[str]:
    """Run every compliance check; empty list == record is publishable."""
    errors: list[str] = []
    errors.extend(pii_violations(record))
    for path, reason in find_affiliate_links(record):
        errors.append(f"affiliate/referral link at {path}: {reason}")
    errors.extend(license_violations(record))

    comp = record.get("compliance") or {}
    apply_url = comp.get("apply_url")
    if not isinstance(apply_url, str) or not apply_url.startswith("https://"):
        errors.append("compliance.apply_url must be https://")
    sources = record.get("sources") or []
    if not sources:
        errors.append("sources must contain at least one official source")
    for i, s in enumerate(sources):
        u = (s or {}).get("url", "")
        if not str(u).startswith("https://"):
            errors.append(f"sources[{i}].url must be https://")
    for i, a in enumerate(record.get("attachments_meta") or []):
        if isinstance(a, dict):
            if a.get("robots_allowed") is False and a.get("parse_status") not in (
                "skipped_robots_disallowed",
                "manual_check_required",
            ):
                errors.append(
                    f"attachments_meta[{i}]: robots_allowed=false but parse_status={a.get('parse_status')}"
                )
    return errors
