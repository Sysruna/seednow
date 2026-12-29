"""7-state lifecycle machine, Fail-Closed Retention gate and permanent tombstones.

States (Active-Only pruning):
    upcoming -> open -> closing_soon -> closed_early | expired
    rolling (no deadline) ; paused_or_discontinued (tombstoned / permanently ended)

Fail-Closed Retention rules (strict):
    A record may be removed from the active feed ONLY when
      1. now (UTC) passed its explicit deadline_at_utc, OR
      2. the source adapter proved a complete sweep (coverage_status == "complete")
         and the record is absent from that sweep, OR
      3. the pipeline / contributor explicitly marked it closed_early or
         paused_or_discontinued (including permanent tombstones).
    An error, empty or partial response NEVER deletes existing valid data.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

import yaml

from .util import parse_dt, to_utc_iso, utcnow

STATUSES = (
    "upcoming",
    "open",
    "closing_soon",
    "rolling",
    "closed_early",
    "expired",
    "paused_or_discontinued",
)
ACTIVE_STATUSES = ("open", "closing_soon", "rolling")
FINAL_STATUSES = ("closed_early", "expired", "paused_or_discontinued")
UPCOMING_STATUS = "upcoming"

CLOSING_SOON_DAYS = 7
STALE_DAYS = 14


def _now(now: datetime | None) -> datetime:
    return (now or utcnow()).astimezone(timezone.utc)


class TombstoneRegistry:
    """Permanent block list loaded from entities/tombstones_permanent.yaml."""

    def __init__(self, entries: Iterable[dict[str, Any]] | None = None):
        self.entries: list[dict[str, Any]] = list(entries or [])

    @classmethod
    def from_file(cls, path: str | Path | None) -> "TombstoneRegistry":
        if not path:
            return cls([])
        p = Path(path)
        if not p.is_file():
            return cls([])
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        entries = data.get("tombstones") or []
        if not isinstance(entries, list):
            raise ValueError(f"{p}: 'tombstones' must be a list")
        seen: set[str] = set()
        for e in entries:
            cid = str(e.get("canonical_id") or "").strip()
            if not cid:
                raise ValueError(f"{p}: tombstone entry without canonical_id")
            if cid in seen:
                raise ValueError(f"{p}: duplicate tombstone canonical_id {cid}")
            seen.add(cid)
        return cls(entries)

    def match(self, record: dict[str, Any]) -> dict[str, Any] | None:
        cid = str(record.get("canonical_id") or "").strip().lower()
        notice = str(record.get("official_notice_no") or "").strip().lower()
        title = str(record.get("title") or "").strip().lower()
        country = str(record.get("country_scope") or "").upper()
        for e in self.entries:
            ecid = str(e.get("canonical_id") or "").strip().lower()
            if cid and cid == ecid:
                return e
            aliases = [str(a) for a in (e.get("aliases") or e.get("match_aliases") or [])]
            for alias in aliases:
                a = alias.strip().lower()
                if not a:
                    continue
                if notice and a == notice:
                    return e
                if len(a) >= 4 and a in title:
                    ec = str(e.get("country_scope") or "").upper()
                    if ec in ("", "GLOBAL", "MULTI") or country in ("", "GLOBAL", "MULTI") or ec == country:
                        return e
        return None

    def get(self, canonical_id: str) -> dict[str, Any] | None:
        cid = str(canonical_id or "").strip().lower()
        for e in self.entries:
            if str(e.get("canonical_id") or "").strip().lower() == cid:
                return e
        return None

    def is_tombstoned(self, record: dict[str, Any]) -> bool:
        return self.match(record) is not None


def load_tombstones(path: str | Path | None) -> TombstoneRegistry:
    return TombstoneRegistry.from_file(path)


class LifecycleEngine:
    def __init__(
        self,
        tombstones: TombstoneRegistry | None = None,
        closing_soon_days: int = CLOSING_SOON_DAYS,
        stale_days: int = STALE_DAYS,
    ):
        self.tombstones = tombstones or TombstoneRegistry([])
        self.closing_soon_days = closing_soon_days
        self.stale_days = stale_days

    def evaluate(
        self,
        record: dict[str, Any],
        now: datetime | None = None,
        *,
        force_closed_early: bool = False,
    ) -> dict[str, Any]:
        """Return a copy of the record with its lifecycle status resolved."""
        now = _now(now)
        rec = copy.deepcopy(record)
        original = rec.get("status")

        # 1) Permanent tombstones always win (community PR cannot re-open).
        if self.tombstones.is_tombstoned(rec):
            rec["status"] = "paused_or_discontinued"
            return self._apply_staleness(rec, now)

        # 2) Explicit terminal states are never auto-reopened.
        if original in ("paused_or_discontinued", "closed_early"):
            return self._apply_staleness(rec, now)
        if force_closed_early:
            rec["status"] = "closed_early"
            return self._apply_staleness(rec, now)

        schedule = rec.get("schedule") or {}
        deadline = parse_dt(schedule.get("deadline_at_utc"))
        opened = parse_dt(schedule.get("open_at_utc"))
        is_rolling = bool(schedule.get("is_rolling"))

        if deadline is not None:
            if now >= deadline:
                rec["status"] = "expired"
            elif opened is not None and now < opened:
                rec["status"] = "upcoming"
            elif (deadline - now) <= timedelta(days=self.closing_soon_days):
                rec["status"] = "closing_soon"
            else:
                rec["status"] = "open"
        elif is_rolling:
            rec["status"] = "rolling"
        else:
            # No explicit deadline and not rolling: keep a valid non-terminal status.
            if original not in ("upcoming", "open", "closing_soon"):
                rec["status"] = "upcoming"

        return self._apply_staleness(rec, now)

    def _apply_staleness(self, rec: dict[str, Any], now: datetime) -> dict[str, Any]:
        comp = rec.get("compliance") or {}
        verified = parse_dt(comp.get("verified_at_utc"))
        if verified is not None and (now - verified) > timedelta(days=self.stale_days):
            rec["coverage_status"] = "stale_unverified"
        return rec

    def is_stale(self, record: dict[str, Any], now: datetime | None = None) -> bool:
        now = _now(now)
        verified = parse_dt((record.get("compliance") or {}).get("verified_at_utc"))
        if verified is None:
            return True
        return (now - verified) > timedelta(days=self.stale_days)


def removal_allowed(
    record: dict[str, Any],
    now: datetime | None,
    coverage_status: str | None = None,
    seen: bool = True,
    engine: LifecycleEngine | None = None,
) -> bool:
    """Fail-Closed Retention: may this record be dropped from the active feed?

    Only three conditions permit removal:
      1. explicit deadline passed (status expired)
      2. coverage_status == complete and the record was absent from the sweep
      3. explicitly closed_early / paused_or_discontinued / tombstoned
    """
    eng = engine or LifecycleEngine()
    evaluated = eng.evaluate(record, now)
    status = evaluated.get("status")

    if eng.tombstones.is_tombstoned(evaluated):
        return True
    if status in ("expired", "closed_early", "paused_or_discontinued"):
        return True
    if coverage_status == "complete" and not seen:
        return True
    return False


@dataclass
class RetentionReport:
    kept_unseen: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    quarantined: list[str] = field(default_factory=list)
    effective_coverage: str = "complete"


def apply_retention(
    existing: Iterable[dict[str, Any]],
    incoming: Iterable[dict[str, Any]],
    coverage_status: str = "complete",
    now: datetime | None = None,
    engine: LifecycleEngine | None = None,
) -> tuple[list[dict[str, Any]], RetentionReport]:
    """Merge a new collection sweep with existing valid records, fail-closed.

    coverage_status describes the sweep: complete | partial | empty | failed.
    An empty sweep against a non-empty existing set is treated as 'empty'
    (never as permission to wipe data), even if the adapter said complete.
    """
    eng = engine or LifecycleEngine()
    now = _now(now)
    report = RetentionReport()

    existing_list = list(existing or [])
    incoming_list = list(incoming or [])
    effective = coverage_status or "failed"
    if not incoming_list and existing_list:
        effective = "empty"
    report.effective_coverage = effective

    existing_map = {str(r.get("canonical_id")): r for r in existing_list if r.get("canonical_id")}
    incoming_map = {str(r.get("canonical_id")): r for r in incoming_list if r.get("canonical_id")}

    merged: dict[str, dict[str, Any]] = {}

    for cid, rec in existing_map.items():
        evaluated = eng.evaluate(rec, now)
        seen = cid in incoming_map
        if removal_allowed(evaluated, now, coverage_status=effective, seen=seen, engine=eng):
            report.dropped.append(cid)
            continue
        if not seen:
            report.kept_unseen.append(cid)
        merged[cid] = evaluated
        if evaluated.get("coverage_status") == "stale_unverified":
            report.quarantined.append(cid)

    for cid, rec in incoming_map.items():
        evaluated = eng.evaluate(rec, now)
        merged[cid] = evaluated
        if cid in existing_map:
            report.updated.append(cid)
        else:
            report.added.append(cid)
        if evaluated.get("coverage_status") == "stale_unverified" and cid not in report.quarantined:
            report.quarantined.append(cid)

    report.dropped.sort()
    report.kept_unseen.sort()
    report.added.sort()
    report.updated.sort()
    report.quarantined.sort()
    out = sorted(merged.values(), key=lambda r: str(r.get("canonical_id")))
    return out, report


def state_counts(records: Iterable[dict[str, Any]]) -> dict[str, int]:
    counts = {s: 0 for s in STATUSES}
    for r in records:
        s = r.get("status")
        if s in counts:
            counts[s] += 1
    return counts
