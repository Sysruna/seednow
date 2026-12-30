"""3-stage deterministic cross-source deduplication.

Stage 1  Same announcement number (official_notice_no) OR same normalized
         application URL (apply_url domain + identifier) -> merge immediately.
Stage 2  No announcement number: same agency + deadline within ±1 day +
         title token Jaccard >= 0.82 -> merge candidate.
Stage 3  Conflict resolution by Primary Authority hierarchy when a merged group
         has several portal records: IRIS > SMETECH/NIPA/KOCCA >
         K-Startup > bizinfo > local gov / university > other.
         Non-primary portal URLs are preserved in merged_sources[].
"""

from __future__ import annotations

import copy
import re
from datetime import datetime
from typing import Any, Iterable
from urllib.parse import parse_qsl, urlparse

from .schema import compute_revision_digest, with_revision_digest
from .util import TRACKING_PARAMS, normalize_url, parse_dt

JACCARD_THRESHOLD = 0.82
DEADLINE_WINDOW_DAYS = 1

_TITLE_STOPWORDS = {"공고", "모집", "모집공고", "안내", "공지", "알림"}

AUTHORITY_TIERS: list[tuple[str, int]] = [
    ("iris.go.kr", 100),
    ("한국연구재단", 100),
    ("iris", 100),
    ("smetech", 90),
    ("중소기업기술정보진흥원", 90),
    ("nipa", 85),
    ("koCCA".lower(), 85),
    ("한국콘텐츠진흥원", 85),
    ("k-startup.go.kr", 80),
    ("kstartup", 80),
    ("창업진흥원", 80),
    ("bizinfo.go.kr", 70),
    ("기업마당", 70),
    ("지자체", 60),
    ("local", 60),
    ("대학", 55),
    ("university", 55),
]


def title_tokens(title: str) -> set[str]:
    raw = re.sub(r"[^0-9a-zA-Z가-힣]+", " ", (title or "").lower()).strip()
    tokens = []
    for t in raw.split():
        if re.fullmatch(r"\d{4}년", t):
            t = t[:-1]
        if t in _TITLE_STOPWORDS:
            continue
        tokens.append(t)
    if not tokens:
        tokens = [t for t in raw.split() if t]
    return set(tokens)


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def normalized_notice_no(value: Any) -> str:
    if not value:
        return ""
    return re.sub(r"[\s\-_]+", "", str(value)).lower()


def record_urls(record: dict[str, Any]) -> set[str]:
    """Identity URLs for stage-1 dedup: the application/deep-link URL only.

    Provenance URLs in sources[] (e.g. a shared API endpoint or portal homepage)
    are NOT identity keys — every record from the same API shares them.
    """
    urls: set[str] = set()
    comp = record.get("compliance") or {}
    if comp.get("apply_url"):
        urls.add(normalize_url(comp["apply_url"]))
    for u in record.get("merged_sources") or []:
        urls.add(normalize_url(u))
    urls.discard("")
    return urls


def record_agencies(record: dict[str, Any]) -> set[str]:
    out: set[str] = set()
    for key in ("governing_agency", "executing_agency"):
        v = record.get(key)
        if v:
            out.add(re.sub(r"\s+", "", str(v)).lower())
    return out


def _deadline(record: dict[str, Any]) -> datetime | None:
    return parse_dt((record.get("schedule") or {}).get("deadline_at_utc"))


def _clean_display_url(url: str) -> str:
    """Keep the portal URL as published, only stripping tracking/referral params."""
    p = urlparse(url)
    if not p.scheme:
        return url
    kept = [
        (k, v)
        for k, v in parse_qsl(p.query, keep_blank_values=True)
        if k.lower() not in TRACKING_PARAMS
    ]
    query = "&".join(f"{k}={v}" for k, v in sorted(kept))
    return f"{p.scheme}://{p.netloc}{p.path}" + (f"?{query}" if query else "")


def _raw_urls(record: dict[str, Any]) -> list[str]:
    out: list[str] = []
    comp = record.get("compliance") or {}
    if comp.get("apply_url"):
        out.append(str(comp["apply_url"]))
    for s in record.get("sources") or []:
        if isinstance(s, dict) and s.get("url"):
            out.append(str(s["url"]))
    for u in record.get("merged_sources") or []:
        out.append(str(u))
    return out


def match_stage1(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a.get("canonical_id") and a.get("canonical_id") == b.get("canonical_id"):
        return True
    na, nb = normalized_notice_no(a.get("official_notice_no")), normalized_notice_no(
        b.get("official_notice_no")
    )
    if na and nb and na == nb:
        return True
    return bool(record_urls(a) & record_urls(b))


def match_stage2(a: dict[str, Any], b: dict[str, Any]) -> bool:
    na, nb = normalized_notice_no(a.get("official_notice_no")), normalized_notice_no(
        b.get("official_notice_no")
    )
    if na and nb and na != nb:
        # two different explicit announcement numbers are two different calls
        return False
    if not (record_agencies(a) & record_agencies(b)):
        return False
    da, db = _deadline(a), _deadline(b)
    if da is None or db is None:
        return False
    if abs((da - db).total_seconds()) > DEADLINE_WINDOW_DAYS * 86400:
        return False
    sim = jaccard(title_tokens(a.get("title", "")), title_tokens(b.get("title", "")))
    return sim >= JACCARD_THRESHOLD


def authority_tier(record: dict[str, Any]) -> int:
    hay_parts = [
        str(record.get("governing_agency") or ""),
        str(record.get("executing_agency") or ""),
        " ".join(str(s.get("url", "")) for s in (record.get("sources") or []) if isinstance(s, dict)),
    ]
    hay = " ".join(hay_parts).lower()
    for token, tier in AUTHORITY_TIERS:
        if token in hay:
            return tier
    # any other Korean public (.go.kr) source outranks a blog/other source
    for s in record.get("sources") or []:
        host = (urlparse(str((s or {}).get("url", "")).lower()).hostname or "")
        if host.endswith(".go.kr") or host.endswith(".or.kr"):
            return 40
    return 10


def _verified_epoch(record: dict[str, Any]) -> float:
    dt = parse_dt((record.get("compliance") or {}).get("verified_at_utc"))
    return dt.timestamp() if dt else 0.0


def pick_primary(group: list[dict[str, Any]]) -> dict[str, Any]:
    ranked = sorted(
        group,
        key=lambda r: (-authority_tier(r), -_verified_epoch(r), str(r.get("canonical_id", ""))),
    )
    return ranked[0]


def _merge_group(group: list[dict[str, Any]]) -> dict[str, Any]:
    primary = pick_primary(group)
    merged = copy.deepcopy(primary)
    own_urls = record_urls(primary)
    extra_urls: set[str] = set(merged.get("merged_sources") or [])
    caveats: list[str] = list(merged.get("critical_caveats") or [])
    for other in sorted(group, key=lambda r: str(r.get("canonical_id", ""))):
        if other is primary or other.get("canonical_id") == primary.get("canonical_id"):
            continue
        seen_norm = set(own_urls)
        for raw in _raw_urls(other):
            norm = normalize_url(raw)
            if norm and norm not in seen_norm:
                seen_norm.add(norm)
                extra_urls.add(_clean_display_url(raw))
        for c in other.get("critical_caveats") or []:
            if c not in caveats:
                caveats.append(c)
    if extra_urls:
        merged["merged_sources"] = sorted(extra_urls)
    if caveats != (merged.get("critical_caveats") or []):
        merged["critical_caveats"] = caveats
    merged["revision_digest"] = compute_revision_digest(merged)
    return merged


def deduplicate(
    records: Iterable[dict[str, Any]],
    *,
    jaccard_threshold: float = JACCARD_THRESHOLD,
    deadline_window_days: int = DEADLINE_WINDOW_DAYS,
) -> list[dict[str, Any]]:
    recs = sorted(
        [copy.deepcopy(r) for r in records if r.get("canonical_id")],
        key=lambda r: str(r["canonical_id"]),
    )
    n = len(recs)
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            if ri < rj:
                parent[rj] = ri
            else:
                parent[ri] = rj

    for i in range(n):
        for j in range(i + 1, n):
            a, b = recs[i], recs[j]
            if match_stage1(a, b):
                union(i, j)
                continue
            # per-call threshold/window overrides
            da, db = _deadline(a), _deadline(b)
            if not (record_agencies(a) & record_agencies(b)):
                continue
            if da is None or db is None:
                continue
            if abs((da - db).total_seconds()) > deadline_window_days * 86400:
                continue
            sim = jaccard(title_tokens(a.get("title", "")), title_tokens(b.get("title", "")))
            if sim >= jaccard_threshold:
                union(i, j)

    groups: dict[int, list[dict[str, Any]]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(recs[i])

    out = [_merge_group(g) for g in groups.values()]
    out.sort(key=lambda r: str(r.get("canonical_id", "")))
    # final digest pass (no-op for untouched singletons but guarantees consistency)
    return [with_revision_digest(r) if "revision_digest" not in r else r for r in out]
