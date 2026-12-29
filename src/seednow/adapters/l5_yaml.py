"""L5 adapter — canonical YAML registry under entities/ (global + kr-oi)."""

from __future__ import annotations

import copy
from datetime import timedelta
from pathlib import Path
from typing import Any

import yaml

from ..compliance import compliance_gate
from ..lifecycle import TombstoneRegistry
from ..schema import (
    SchemaError,
    compute_revision_digest,
    semantic_errors,
    structural_errors,
    validate_record,
)
from ..util import parse_dt, to_utc_iso, utcnow
from .base import AdapterResult, now_iso

ADAPTER = "l5_yaml"
LAYER = "L5_GLOBAL_MANUAL"


def entity_files(entities_dir: str | Path) -> list[Path]:
    root = Path(entities_dir)
    if not root.exists():
        return []
    if root.is_file():
        return [root]
    files: list[Path] = []
    for p in sorted(root.rglob("*")):
        if p.suffix.lower() not in (".yaml", ".yml"):
            continue
        if p.name.startswith("_"):
            continue
        if p.name.startswith("tombstones"):
            continue
        files.append(p)
    return files


def load_yaml_file(path: str | Path) -> Any:
    p = Path(path)
    return yaml.safe_load(p.read_text(encoding="utf-8"))


def normalize_entity(raw: dict[str, Any]) -> dict[str, Any]:
    """Fill a missing revision_digest; keep an existing one untouched (validated later)."""
    rec = copy.deepcopy(raw)
    if not rec.get("revision_digest"):
        rec["revision_digest"] = compute_revision_digest(rec)
    return rec


def load_entities(
    entities_dir: str | Path,
    *,
    now=None,
    tombstones_path: str | Path | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Load + validate every YAML entity. Returns (records, errors)."""
    root = Path(entities_dir)
    tpath = Path(tombstones_path) if tombstones_path else (
        root / "tombstones_permanent.yaml" if root.is_dir() else None
    )
    registry = TombstoneRegistry.from_file(tpath) if tpath and tpath.is_file() else TombstoneRegistry([])
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    seen: set[str] = set()
    for f in entity_files(entities_dir):
        try:
            raw = load_yaml_file(f)
        except Exception as e:  # pragma: no cover - malformed yaml
            errors.append(f"{f}: YAML parse error: {e}")
            continue
        if not isinstance(raw, dict):
            errors.append(f"{f}: top-level YAML must be a mapping")
            continue
        rec = normalize_entity(raw)
        errs = validate_record(rec)
        errs += compliance_gate(rec)
        if registry.is_tombstoned(rec) and rec.get("status") not in ("paused_or_discontinued", "expired", "closed_early"):
            errs.append("record matches a permanent tombstone but is not paused_or_discontinued")
        cid = str(rec.get("canonical_id", ""))
        if cid in seen:
            errs.append(f"duplicate canonical_id across entity files: {cid}")
        seen.add(cid)
        if errs:
            errors.extend(f"{f.name}: {e}" for e in errs)
        records.append(rec)
    return records, errors


def preflight(
    path: str | Path,
    *,
    now=None,
    max_age_days: int | None = None,
    entities_root: str | Path | None = None,
) -> dict[str, Any]:
    """Preflight validation for curated YAML (used by CI and community PR gates)."""
    now_dt = (now or utcnow()).astimezone()
    root = Path(path)
    files = entity_files(root)
    tombstones_file: Path | None = None
    if root.is_dir():
        cand = root / "tombstones_permanent.yaml"
        if cand.is_file():
            tombstones_file = cand
    elif entities_root:
        cand = Path(entities_root) / "tombstones_permanent.yaml"
        if cand.is_file():
            tombstones_file = cand
    registry = TombstoneRegistry.from_file(tombstones_file) if tombstones_file else TombstoneRegistry([])

    errors: list[str] = []
    records: list[dict[str, Any]] = []
    seen: dict[str, str] = {}
    for f in files:
        try:
            raw = load_yaml_file(f)
        except Exception as e:
            errors.append(f"{f.name}: YAML parse error: {e}")
            continue
        if not isinstance(raw, dict):
            errors.append(f"{f.name}: top-level YAML must be a mapping")
            continue
        rec = copy.deepcopy(raw)
        if rec.get("revision_digest"):
            expected = compute_revision_digest(rec)
            if rec["revision_digest"] != expected:
                errors.append(
                    f"{f.name}: revision_digest mismatch (expected {expected})"
                )
        else:
            rec["revision_digest"] = compute_revision_digest(rec)
        errs = validate_record(rec) + compliance_gate(rec)
        cid = str(rec.get("canonical_id", ""))
        if cid:
            if cid in seen:
                errors.append(f"{f.name}: duplicate canonical_id {cid} (also in {seen[cid]})")
            seen[cid] = f.name
        if registry.is_tombstoned(rec) and rec.get("status") not in (
            "paused_or_discontinued",
            "expired",
            "closed_early",
        ):
            errs.append("matches a permanent tombstone but is not paused_or_discontinued")
        if max_age_days is not None:
            verified = parse_dt((rec.get("compliance") or {}).get("verified_at_utc"))
            if verified is None or (now_dt - verified) > timedelta(days=max_age_days):
                errs.append(
                    f"compliance.verified_at_utc is older than {max_age_days} days (re-verify the official source)"
                )
        for e in errs:
            errors.append(f"{f.name}: {e}")
        records.append(rec)
    return {
        "ok": not errors,
        "files": len(files),
        "records": len(records),
        "errors": errors,
        "ids": sorted(seen),
    }


def load_result(entities_dir: str | Path, *, now=None) -> AdapterResult:
    """Adapter-shaped wrapper so the collector can treat YAML like any source."""
    records, errors = load_entities(entities_dir, now=now)
    verified = now_iso(now)
    if errors:
        return AdapterResult(
            ADAPTER, LAYER, "partial" if records else "failed", records, "; ".join(errors[:5]), errors[:5]
        )
    return AdapterResult(
        ADAPTER,
        LAYER,
        "complete" if records else "empty",
        records,
        f"{len(records)} curated YAML records verified at {verified}",
        [],
    )
