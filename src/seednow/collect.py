"""Collection orchestrator: run L1 adapters + L5 YAML, apply per-source Fail-Closed Retention, rebuild."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from . import build as builder
from .adapters import l1_bizinfo, l1_eu_funding, l1_gov24, l1_grantsgov, l1_kstartup, l1_samgov, l5_yaml
from .adapters.base import AdapterResult, default_fetcher
from .httpcache import CachedFetcher
from .lifecycle import ACTIVE_STATUSES, LifecycleEngine, apply_retention, load_tombstones
from .util import to_utc_iso, utcnow

ADAPTER_ORDER = ("l1_kstartup", "l1_bizinfo", "l1_gov24", "l1_grantsgov", "l1_eu_funding", "l1_samgov")
FALLBACK_DROP_RATIO = 0.70


def infer_adapter(record: dict[str, Any]) -> str:
    """Best-effort mapping from a stored record back to its source adapter."""
    cid = str(record.get("canonical_id") or "").lower()
    if cid.startswith("kr-bizinfo"):
        return "l1_bizinfo"
    if cid.startswith("kr-kstartup"):
        return "l1_kstartup"
    if cid.startswith("kr-gov24"):
        return "l1_gov24"
    if cid.startswith("us-grants"):
        return "l1_grantsgov"
    if cid.startswith("us-samgov"):
        return "l1_samgov"
    if cid.startswith("eu-funding") or cid.startswith("eu-tender") or cid.startswith("eu-"):
        return "l1_eu_funding"
    # fallback inspection of source URL
    for s in record.get("sources") or []:
        u = str(s.get("url") or "").lower()
        if "bizinfo.go.kr" in u:
            return "l1_bizinfo"
        if "k-startup.go.kr" in u or "kisedkstartup" in u:
            return "l1_kstartup"
        if "gov.kr" in u or "odcloud.kr" in u:
            return "l1_gov24"
        if "grants.gov" in u:
            return "l1_grantsgov"
        if "sam.gov" in u:
            return "l1_samgov"
        if "ec.europa.eu" in u:
            return "l1_eu_funding"
    return "l5_yaml"


def _previous_records(out_dir: Path) -> list[dict[str, Any]]:
    if not (out_dir / "active.json").is_file() and not (out_dir / "upcoming_watchlist.jsonl").is_file():
        return []
    dist = builder.load_dist(out_dir)
    out: list[dict[str, Any]] = []
    for r in dist["active"] + dist["operators"] + dist["upcoming"]:
        out.append(r)
    return out


def _previous_manifest(out_dir: Path) -> dict[str, Any]:
    mp = out_dir / "manifest.json"
    if not mp.is_file():
        return {}
    try:
        return json.loads(mp.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _valid_active(records: list[dict[str, Any]], engine: LifecycleEngine, now: datetime) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for rec in records:
        ev = engine.evaluate(rec, now)
        if ev.get("status") in ACTIVE_STATUSES or ev.get("status") == "upcoming":
            out.append(ev)
    return out


def collect(
    entities_dir: str | Path,
    out_dir: str | Path,
    *,
    now: datetime | None = None,
    fetcher=default_fetcher,
    run_api: bool = True,
    feed_base_url: str = builder.DEFAULT_FEED_BASE,
) -> dict[str, Any]:
    """Run collection with per-source fail-closed retention and rebuild dist/.

    Adapters that fail, time out, return empty, or drop >= 30% below still-valid
    previous records keep their non-expired previous records as fallback (`fallback_kept`).
    """
    out = Path(out_dir)
    entities_path = Path(entities_dir)
    now_dt = now or utcnow()
    now_iso = to_utc_iso(now_dt)
    tpath = entities_path / "tombstones_permanent.yaml"
    registry = load_tombstones(tpath if tpath.is_file() else None)
    engine = LifecycleEngine(tombstones=registry)

    prev_manifest = _previous_manifest(out)
    prev_sources = prev_manifest.get("sources") or {}
    previous = _previous_records(out)
    prev_by_adapter: dict[str, list[dict[str, Any]]] = {}
    for rec in previous:
        prev_by_adapter.setdefault(infer_adapter(rec), []).append(rec)

    results: list[AdapterResult] = []
    cache: CachedFetcher | None = None
    active_fetcher = fetcher
    if run_api and fetcher is default_fetcher:
        candidate = CachedFetcher.from_env()
        if candidate.enabled:
            cache = candidate
            active_fetcher = candidate
    if run_api:
        for mod in (l1_kstartup, l1_bizinfo, l1_gov24, l1_grantsgov, l1_eu_funding, l1_samgov):
            try:
                results.append(mod.fetch(now=now_dt, fetcher=active_fetcher))
            except Exception as e:  # fail-closed: an adapter crash is a failed sweep
                results.append(
                    AdapterResult(mod.ADAPTER, getattr(mod, "LAYER", ""), "failed", [], f"exception: {type(e).__name__}")
                )

    yaml_result = l5_yaml.load_result(entities_path, now=now_dt)
    incoming: list[dict[str, Any]] = list(yaml_result.records)
    sources_health: dict[str, dict[str, Any]] = {}
    fallback_used = False

    for r in results:
        prev_valid = _valid_active(prev_by_adapter.get(r.adapter, []), engine, now_dt)
        new_recs = list(r.records) if r.coverage_status in ("complete", "partial", "empty") else []
        new_valid = _valid_active(new_recs, engine, now_dt)
        prev_last_ok = (prev_sources.get(r.adapter) or {}).get("last_success_at_utc")

        # Per-source fail-closed fallback: keep still-valid previous records whenever
        # coverage is non-complete or count suddenly drops >= 30%.
        sudden_drop = len(prev_valid) >= 5 and len(new_valid) < len(prev_valid) * FALLBACK_DROP_RATIO
        need_fallback = bool(prev_valid) and (r.coverage_status in ("failed", "empty", "partial") or sudden_drop)

        kept_count = 0
        if need_fallback:
            seen_ids = {str(x.get("canonical_id")) for x in new_recs if x.get("canonical_id")}
            combined = list(new_recs)
            for p_rec in prev_valid:
                cid = str(p_rec.get("canonical_id") or "")
                if cid and cid not in seen_ids:
                    combined.append(p_rec)
                    kept_count += 1
            incoming.extend(combined)
            status_label = "fallback_kept" if kept_count > 0 else ("ok" if r.coverage_status == "complete" else r.coverage_status)
            if kept_count > 0:
                fallback_used = True
            sources_health[r.adapter] = {
                "status": status_label,
                "coverage_status": r.coverage_status,
                "count": len(combined),
                "fresh_count": len(new_recs),
                "previous_valid_count": len(prev_valid),
                "kept_fallback_count": kept_count,
                "last_success_at_utc": now_iso if (r.coverage_status == "complete" and not sudden_drop) else prev_last_ok,
                "message": r.message,
            }
        else:
            incoming.extend(new_recs)
            if r.coverage_status == "complete":
                st = "ok"
                last_ok = now_iso
            elif r.coverage_status == "skipped":
                st = "skipped"
                last_ok = prev_last_ok
            elif r.coverage_status == "partial":
                st = "partial"
                last_ok = now_iso if new_recs else prev_last_ok
            else:
                st = "failed"
                last_ok = prev_last_ok
            sources_health[r.adapter] = {
                "status": st,
                "coverage_status": r.coverage_status,
                "count": len(new_recs),
                "fresh_count": len(new_recs),
                "previous_valid_count": len(prev_valid),
                "kept_fallback_count": 0,
                "last_success_at_utc": last_ok,
                "message": r.message,
            }

    sources_health["l5_yaml"] = {
        "status": "ok" if yaml_result.coverage_status == "complete" else yaml_result.coverage_status,
        "coverage_status": yaml_result.coverage_status,
        "count": len(yaml_result.records),
        "fresh_count": len(yaml_result.records),
        "previous_valid_count": len(prev_by_adapter.get("l5_yaml", [])),
        "kept_fallback_count": 0,
        "last_success_at_utc": now_iso,
        "message": yaml_result.message,
    }

    api_results = [r for r in results if r.coverage_status != "skipped"]
    if not api_results:
        effective = "partial"
    elif all(r.coverage_status == "complete" for r in api_results) and yaml_result.coverage_status == "complete" and not fallback_used:
        effective = "complete"
    elif any(r.coverage_status in ("complete", "partial") for r in api_results) or fallback_used:
        effective = "partial"
    else:
        effective = "partial" if previous else "complete"

    merged = incoming
    retention = None
    if previous:
        merged, retention = apply_retention(previous, incoming, effective, now=now_dt, engine=engine)

    manifest = builder.build(
        entities_path,
        out,
        now=now_dt,
        extra_records=merged,
        tombstones_path=tpath if tpath.is_file() else None,
        feed_base_url=feed_base_url,
    )

    manifest["effective_coverage"] = effective
    manifest["sources"] = sources_health
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )

    report = {
        "generated_at_utc": now_iso,
        "effective_coverage": effective,
        "adapters": [r.summary() for r in results] + [yaml_result.summary()],
        "sources": sources_health,
        "http_cache": dict(cache.stats) if cache is not None else {"enabled": False},
        "retention": {
            "kept_unseen": retention.kept_unseen if retention else [],
            "dropped": retention.dropped if retention else [],
            "added": retention.added if retention else [],
            "updated": retention.updated if retention else [],
            "quarantined": retention.quarantined if retention else [],
        },
    }
    (out / "collect_report.json").write_text(
        json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    manifest["collection"] = report
    return manifest
