"""Deterministic release builder: JSONL, manifest, SQLite(FTS5), RSS and iCal."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable
from xml.sax.saxutils import escape as xml_escape

from .adapters import l5_yaml
from .dedup import deduplicate
from .lifecycle import (
    ACTIVE_STATUSES,
    FINAL_STATUSES,
    LifecycleEngine,
    TombstoneRegistry,
    load_tombstones,
)
from .schema import SCHEMA_VERSION, SchemaError, with_revision_digest
from .util import parse_dt, sha256_hex, to_utc_iso, utcnow

DEFAULT_FEED_BASE = "https://seednow.sysruna.com"
REPO_URL = "https://github.com/Sysruna/seednow"


def _write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
            f.write("\n")


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    p = Path(path)
    if not p.is_file():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def _deadline_key(rec: dict[str, Any]) -> tuple[int, str, str]:
    dl = parse_dt((rec.get("schedule") or {}).get("deadline_at_utc"))
    if dl is None:
        return (1, "", str(rec.get("canonical_id", "")))
    return (0, to_utc_iso(dl), str(rec.get("canonical_id", "")))


def _open_key(rec: dict[str, Any]) -> tuple[int, str, str]:
    op = parse_dt((rec.get("schedule") or {}).get("open_at_utc"))
    if op is None:
        return (1, "", str(rec.get("canonical_id", "")))
    return (0, to_utc_iso(op), str(rec.get("canonical_id", "")))


def _tombstone_row_from_record(rec: dict[str, Any], now_iso: str) -> dict[str, Any]:
    return {
        "canonical_id": rec.get("canonical_id"),
        "title": rec.get("title"),
        "country_scope": rec.get("country_scope"),
        "status": rec.get("status"),
        "effective_at_utc": (rec.get("schedule") or {}).get("deadline_at_utc") or now_iso,
        "reason": f"record status={rec.get('status')}",
        "permanent": False,
        "sources": [s.get("url") for s in (rec.get("sources") or []) if isinstance(s, dict)],
        "merged_sources": list(rec.get("merged_sources") or []),
    }


def _tombstone_row_from_registry(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "canonical_id": entry.get("canonical_id"),
        "title": entry.get("title"),
        "country_scope": entry.get("country_scope"),
        "status": entry.get("status") or "paused_or_discontinued",
        "effective_at_utc": entry.get("effective_at_utc"),
        "reason": entry.get("reason"),
        "permanent": bool(entry.get("permanent", True)),
        "sources": [
            s.get("url") if isinstance(s, dict) else str(s)
            for s in (entry.get("sources") or [])
        ],
        "merged_sources": [],
    }


def _sqlite_path(out: Path) -> Path:
    return out / "grants_active.sqlite"


def _write_sqlite(path: Path, records: list[dict[str, Any]]) -> None:
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(str(path))
    try:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE grants (
                canonical_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                status TEXT NOT NULL,
                country_scope TEXT,
                layer TEXT,
                funding_nature TEXT,
                audience_role TEXT,
                deadline_at_utc TEXT,
                json TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE VIRTUAL TABLE grants_fts USING fts5(
                canonical_id UNINDEXED,
                title,
                summary,
                domains,
                eligibility,
                tokenize='unicode61'
            )
            """
        )
        for r in records:
            elig = r.get("eligibility") or {}
            summary = (r.get("support_terms") or {}).get("summary", "")
            domains = " ".join(str(d) for d in (elig.get("domains") or []))
            eligibility_text = " ".join(
                [
                    " ".join(str(x) for x in (elig.get("founder_stages") or [])),
                    str(elig.get("regions") or ""),
                    " ".join(
                        str(d.get("code", "")) + " " + str(d.get("reason", ""))
                        for d in (elig.get("disqualifiers") or [])
                        if isinstance(d, dict)
                    ),
                    " ".join(
                        str(v.get("visa_or_status", "")) + " " + str(v.get("requirement", ""))
                        for v in (elig.get("visa_requirements") or [])
                        if isinstance(v, dict)
                    ),
                    " ".join(
                        str(x) for x in (
                            r.get("target_nationality")
                            if isinstance(r.get("target_nationality"), list)
                            else [r.get("target_nationality")]
                        )
                    ),
                ]
            )
            cur.execute(
                "INSERT INTO grants VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    r["canonical_id"],
                    r.get("title", ""),
                    r.get("status", ""),
                    r.get("country_scope"),
                    r.get("layer"),
                    r.get("funding_nature"),
                    r.get("audience_role"),
                    (r.get("schedule") or {}).get("deadline_at_utc"),
                    json.dumps(r, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                ),
            )
            cur.execute(
                "INSERT INTO grants_fts (canonical_id, title, summary, domains, eligibility) VALUES (?,?,?,?,?)",
                (r["canonical_id"], r.get("title", ""), summary, domains, eligibility_text),
            )
        conn.commit()
    finally:
        conn.close()


def search_grants(db_path: str | Path, query: str, limit: int = 20) -> list[dict[str, Any]]:
    """FTS5 search over the built SQLite index. Falls back to LIKE if FTS errors."""
    p = Path(db_path)
    if not p.is_file():
        return []
    conn = sqlite3.connect(str(p))
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.cursor()
        q = (query or "").strip()
        if not q:
            rows = cur.execute(
                "SELECT json FROM grants ORDER BY deadline_at_utc IS NULL, deadline_at_utc LIMIT ?",
                (limit,),
            ).fetchall()
        else:
            try:
                # quote each whitespace token to keep FTS5 syntax safe
                match = " ".join('"' + t.replace('"', '""') + '"' for t in q.split())
                rows = cur.execute(
                    "SELECT g.json AS json FROM grants_fts f JOIN grants g ON g.canonical_id=f.canonical_id "
                    "WHERE grants_fts MATCH ? ORDER BY rank LIMIT ?",
                    (match, limit),
                ).fetchall()
            except sqlite3.OperationalError:
                like = f"%{q}%"
                rows = cur.execute(
                    "SELECT json FROM grants WHERE title LIKE ? OR json LIKE ? LIMIT ?",
                    (like, like, limit),
                ).fetchall()
        return [json.loads(r["json"]) for r in rows]
    finally:
        conn.close()


def _rss(records: list[dict[str, Any]], base_url: str, generated_at: str) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">',
        "<channel>",
        "  <title>SeedNow — Active Startup Grants</title>",
        f"  <link>{xml_escape(base_url)}/</link>",
        "  <description>Active-only startup grants, credits, accelerators and visas (SeedNow, CC BY 4.0 data).</description>",
        "  <language>ko</language>",
        f"  <lastBuildDate>{xml_escape(generated_at)}</lastBuildDate>",
        f'  <atom:link href="{xml_escape(base_url)}/v1/feeds/active.xml" rel="self" type="application/rss+xml"/>',
    ]
    for r in records:
        link = (r.get("compliance") or {}).get("apply_url", base_url)
        summary = (r.get("support_terms") or {}).get("summary", "")
        deadline = (r.get("schedule") or {}).get("deadline_at_utc") or "상시"
        desc = f"[{r.get('status')}] 마감: {deadline} | {summary}"
        lines += [
            "  <item>",
            f"    <title>{xml_escape(str(r.get('title', '')))}</title>",
            f"    <link>{xml_escape(str(link))}</link>",
            f"    <guid isPermaLink=\"false\">{xml_escape(str(r.get('canonical_id', '')))}</guid>",
            f"    <description>{xml_escape(desc)}</description>",
            "  </item>",
        ]
    lines += ["</channel>", "</rss>", ""]
    return "\n".join(lines)


def _ics_dt(value: str | None) -> str | None:
    dt = parse_dt(value)
    if dt is None:
        return None
    return dt.strftime("%Y%m%dT%H%M%SZ")


def _ics(records: list[dict[str, Any]], generated_at: str) -> str:
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Sysruna//SeedNow//KO",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:SeedNow 마감일",
        f"X-WR-CALDESC:SeedNow active startup grant deadlines ({generated_at})",
    ]
    for r in records:
        start = _ics_dt((r.get("schedule") or {}).get("deadline_at_utc"))
        if not start:
            continue
        cid = str(r.get("canonical_id", ""))
        lines += [
            "BEGIN:VEVENT",
            f"UID:{cid}@seednow.sysruna.com",
            f"DTSTAMP:{_ics_dt(generated_at)}",
            f"DTSTART:{start}",
            f"DTEND:{start}",
            f"SUMMARY:{str(r.get('title', '')).replace(',', ' ')}",
            f"URL:{(r.get('compliance') or {}).get('apply_url', '')}",
            f"DESCRIPTION:[{r.get('status')}] {str((r.get('support_terms') or {}).get('summary', '')).replace(chr(10), ' ')}",
            "END:VEVENT",
        ]
    lines += ["END:VCALENDAR", ""]
    return "\r\n".join(lines)


def _counts(records: list[dict[str, Any]]) -> dict[str, int]:
    out = {s: 0 for s in (
        "upcoming", "open", "closing_soon", "rolling", "closed_early", "expired", "paused_or_discontinued"
    )}
    for r in records:
        s = r.get("status")
        if s in out:
            out[s] += 1
    return out


def build(
    entities_dir: str | Path,
    out_dir: str | Path,
    *,
    now: datetime | None = None,
    extra_records: Iterable[dict[str, Any]] | None = None,
    tombstones_path: str | Path | None = None,
    feed_base_url: str = DEFAULT_FEED_BASE,
    repo_url: str = REPO_URL,
) -> dict[str, Any]:
    """Build every release artifact into out_dir and return the manifest."""
    now_dt = (now or utcnow()).astimezone()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    entities_path = Path(entities_dir)

    tpath = Path(tombstones_path) if tombstones_path else entities_path / "tombstones_permanent.yaml"
    registry: TombstoneRegistry = load_tombstones(tpath if tpath.is_file() else None)
    engine = LifecycleEngine(tombstones=registry)

    records, errors = l5_yaml.load_entities(entities_path, now=now_dt, tombstones_path=tpath)
    if errors:
        raise SchemaError("entity validation failed: " + "; ".join(errors[:10]))

    all_incoming = list(records)
    if extra_records:
        all_incoming.extend(extra_records)

    deduped = deduplicate(all_incoming)
    evaluated = [engine.evaluate(r, now_dt) for r in deduped]
    # deduplicate may reorder/book-keep; ensure digests reflect evaluated fields
    evaluated = [with_revision_digest(r) for r in evaluated]

    generated_at = to_utc_iso(now_dt)

    def _fresh(r: dict[str, Any]) -> bool:
        return r.get("coverage_status") != "stale_unverified"

    founder_facing = [r for r in evaluated if r.get("audience_role") != "operating_agency"]
    active = sorted(
        [r for r in founder_facing if r.get("status") in ACTIVE_STATUSES and _fresh(r)],
        key=_deadline_key,
    )
    operators = sorted(
        [
            r
            for r in evaluated
            if r.get("audience_role") == "operating_agency"
            and r.get("status") in ACTIVE_STATUSES
            and _fresh(r)
        ],
        key=_deadline_key,
    )
    upcoming = sorted(
        [r for r in founder_facing if r.get("status") == "upcoming" and _fresh(r)],
        key=_open_key,
    )
    quarantined_stale = [
        r for r in evaluated if r.get("coverage_status") == "stale_unverified"
    ]

    tombstone_rows: dict[str, dict[str, Any]] = {}
    for entry in registry.entries:
        row = _tombstone_row_from_registry(entry)
        if row["canonical_id"]:
            tombstone_rows[str(row["canonical_id"])] = row
    for r in evaluated:
        if r.get("status") in FINAL_STATUSES:
            row = _tombstone_row_from_record(r, generated_at)
            tombstone_rows.setdefault(str(row["canonical_id"]), row)
    tombstones_sorted = sorted(tombstone_rows.values(), key=lambda x: str(x.get("canonical_id", "")))

    # ---- write artifacts
    _write_jsonl(out / "active_founders.jsonl", active)
    _write_jsonl(out / "active_operators.jsonl", operators)
    _write_jsonl(out / "upcoming_watchlist.jsonl", upcoming)
    _write_jsonl(out / "tombstones.jsonl", tombstones_sorted)

    active_feed = {
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": generated_at,
        "counts": {
            "active_founders": len(active),
            "active_operators": len(operators),
            "upcoming": len(upcoming),
            "tombstones": len(tombstones_sorted),
        },
        "license": {"code": "Apache-2.0", "data": "CC-BY-4.0"},
        "records": active,
    }
    (out / "active.json").write_text(
        json.dumps(active_feed, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        encoding="utf-8",
    )

    feeds_dir = out / "feeds"
    feeds_dir.mkdir(parents=True, exist_ok=True)
    (feeds_dir / "active.xml").write_text(_rss(active, feed_base_url, generated_at), encoding="utf-8")
    (feeds_dir / "deadlines.ics").write_text(
        _ics(active + upcoming, generated_at), encoding="utf-8"
    )

    db_records = active + upcoming + operators
    _write_sqlite(_sqlite_path(out), db_records)

    files = [
        "active_founders.jsonl",
        "active_operators.jsonl",
        "upcoming_watchlist.jsonl",
        "tombstones.jsonl",
        "active.json",
        "grants_active.sqlite",
        "feeds/active.xml",
        "feeds/deadlines.ics",
    ]
    digests = {f: "sha256:" + sha256_hex((out / f).read_bytes()) for f in files}

    manifest = {
        "project": "seednow",
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": generated_at,
        "license": {"code": "Apache-2.0", "data": "CC-BY-4.0"},
        "repo_url": repo_url,
        "feed_base_url": feed_base_url,
        "counts": {
            "active_founders": len(active),
            "active_operators": len(operators),
            "upcoming": len(upcoming),
            "tombstones": len(tombstones_sorted),
            "quarantined_stale": len(quarantined_stale),
            "total_evaluated": len(evaluated),
            "by_status": _counts(evaluated),
        },
        "files": digests,
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


def load_dist(dist_dir: str | Path) -> dict[str, Any]:
    d = Path(dist_dir)
    active_feed = {}
    if (d / "active.json").is_file():
        active_feed = json.loads((d / "active.json").read_text(encoding="utf-8"))
    return {
        "active": active_feed.get("records", []),
        "operators": read_jsonl(d / "active_operators.jsonl"),
        "upcoming": read_jsonl(d / "upcoming_watchlist.jsonl"),
        "tombstones": read_jsonl(d / "tombstones.jsonl"),
        "manifest": json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        if (d / "manifest.json").is_file()
        else {},
    }
