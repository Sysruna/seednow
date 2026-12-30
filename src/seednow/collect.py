"""Collection orchestrator: run L1 adapters + L5 YAML, apply Fail-Closed Retention, rebuild."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from . import build as builder
from .adapters import l1_bizinfo, l1_eu_funding, l1_gov24, l1_grantsgov, l1_kstartup, l1_samgov, l5_yaml
from .adapters.base import AdapterResult, default_fetcher
from .httpcache import CachedFetcher
from .lifecycle import LifecycleEngine, apply_retention, load_tombstones
from .util import to_utc_iso


def _previous_records(out_dir: Path) -> list[dict[str, Any]]:
    if not (out_dir / "active.json").is_file() and not (out_dir / "upcoming_watchlist.jsonl").is_file():
        return []
    dist = builder.load_dist(out_dir)
    out: list[dict[str, Any]] = []
    for r in dist["active"] + dist["operators"] + dist["upcoming"]:
        out.append(r)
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
    """Run collection with fail-closed retention and rebuild dist/.

    Adapters that lack keys return coverage_status='failed' (or 'skipped' for
    optional keyless-by-default adapters such as SAM.gov) with a 'missing_key'
    message; neither deletes existing valid records, and 'skipped' adapters are
    left out of effective_coverage so an optional source never lowers it.
    """
    out = Path(out_dir)
    entities_path = Path(entities_dir)
    tpath = entities_path / "tombstones_permanent.yaml"
    registry = load_tombstones(tpath if tpath.is_file() else None)
    engine = LifecycleEngine(tombstones=registry)

    results: list[AdapterResult] = []
    cache: CachedFetcher | None = None
    active_fetcher = fetcher
    if run_api and fetcher is default_fetcher:
        # Real network path only: a custom fetcher (tests, custom transports) is
        # used as-is so offline tests never read or write the disk cache.
        candidate = CachedFetcher.from_env()
        if candidate.enabled:
            cache = candidate
            active_fetcher = candidate
    if run_api:
        for mod in (l1_kstartup, l1_bizinfo, l1_gov24, l1_grantsgov, l1_eu_funding, l1_samgov):
            try:
                results.append(mod.fetch(now=now, fetcher=active_fetcher))
            except Exception as e:  # fail-closed: an adapter crash is a failed sweep
                results.append(
                    AdapterResult(mod.ADAPTER, getattr(mod, "LAYER", ""), "failed", [], f"exception: {type(e).__name__}")
                )

    yaml_result = l5_yaml.load_result(entities_path, now=now)
    incoming: list[dict[str, Any]] = list(yaml_result.records)
    for r in results:
        if r.coverage_status in ("complete", "partial", "empty"):
            incoming.extend(r.records)

    # effective coverage for the whole sweep (optional adapters that reported
    # 'skipped' neither help nor hurt coverage)
    api_results = [r for r in results if r.coverage_status != "skipped"]
    if not api_results:
        effective = "partial"
    elif all(r.coverage_status == "complete" for r in api_results) and yaml_result.coverage_status == "complete":
        effective = "complete"
    elif any(r.coverage_status in ("complete", "partial") for r in api_results):
        effective = "partial"
    else:
        # all API adapters unavailable (e.g. missing keys) — keep existing data
        effective = "partial" if _previous_records(out) else "complete"

    previous = _previous_records(out)
    merged = incoming
    retention = None
    if previous:
        merged, retention = apply_retention(previous, incoming, effective, now=now, engine=engine)

    manifest = builder.build(
        entities_path,
        out,
        now=now,
        extra_records=merged,
        tombstones_path=tpath if tpath.is_file() else None,
        feed_base_url=feed_base_url,
    )

    report = {
        "generated_at_utc": to_utc_iso(now) if now else manifest.get("generated_at_utc"),
        "effective_coverage": effective,
        "adapters": [r.summary() for r in results] + [yaml_result.summary()],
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
