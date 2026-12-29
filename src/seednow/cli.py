"""SeedNow command line interface (`seednow`)."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from . import __version__
from . import build as builder
from . import collect as collector
from . import leakcheck
from .adapters import l5_yaml
from .server import main as server_main
from .util import parse_dt, utcnow


def _parse_now(value: str | None) -> datetime:
    if not value:
        return utcnow()
    dt = parse_dt(value)
    if dt is None:
        raise SystemExit(f"invalid --now timestamp: {value}")
    return dt


def cmd_validate(ns: argparse.Namespace) -> int:
    records, errors = l5_yaml.load_entities(ns.entities, now=_parse_now(ns.now), tombstones_path=ns.tombstones)
    print(json.dumps({"ok": not errors, "records": len(records), "errors": errors}, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


def cmd_preflight(ns: argparse.Namespace) -> int:
    report = l5_yaml.preflight(
        ns.path,
        now=_parse_now(ns.now),
        max_age_days=ns.max_age_days,
        entities_root=ns.entities,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


def cmd_build(ns: argparse.Namespace) -> int:
    manifest = builder.build(
        ns.entities,
        ns.out,
        now=_parse_now(ns.now),
        tombstones_path=ns.tombstones,
        feed_base_url=ns.feed_base_url,
    )
    print(json.dumps({"ok": True, "out": str(Path(ns.out)), "counts": manifest["counts"]}, ensure_ascii=False))
    return 0


def cmd_collect(ns: argparse.Namespace) -> int:
    manifest = collector.collect(
        ns.entities,
        ns.out,
        now=_parse_now(ns.now),
        run_api=not ns.skip_api,
        feed_base_url=ns.feed_base_url,
    )
    print(json.dumps({"ok": True, "out": str(Path(ns.out)), "counts": manifest["counts"], "collection": manifest.get("collection", {}).get("effective_coverage")}, ensure_ascii=False))
    return 0


def cmd_search(ns: argparse.Namespace) -> int:
    db = Path(ns.data_dir) / "grants_active.sqlite"
    rows = builder.search_grants(db, ns.query, limit=ns.limit)
    for r in rows:
        print(f"{r.get('status'):<13} {r.get('canonical_id'):<40} {r.get('title')}")
    return 0


def cmd_leakcheck(ns: argparse.Namespace) -> int:
    findings = leakcheck.scan(ns.paths or ["."])
    print(json.dumps({"ok": not findings, "findings": findings}, ensure_ascii=False, indent=2))
    return 0 if not findings else 1


def cmd_serve(ns: argparse.Namespace) -> int:
    argv = ["--data-dir", ns.data_dir, "--host", ns.host, "--port", str(ns.port)]
    return server_main(argv)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="seednow", description=f"SeedNow CLI v{__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("validate", help="validate curated YAML entities")
    v.add_argument("--entities", default="entities")
    v.add_argument("--tombstones", default=None)
    v.add_argument("--now", default=None)
    v.set_defaults(func=cmd_validate)

    pf = sub.add_parser("preflight", help="preflight gate for community YAML PRs")
    pf.add_argument("path", nargs="?", default="entities")
    pf.add_argument("--entities", default="entities", help="entities root (for tombstones_permanent.yaml)")
    pf.add_argument("--now", default=None)
    pf.add_argument("--max-age-days", type=int, default=None)
    pf.set_defaults(func=cmd_preflight)

    b = sub.add_parser("build", help="build JSONL / manifest / SQLite(FTS5) / RSS / iCal")
    b.add_argument("--entities", default="entities")
    b.add_argument("--out", default="dist")
    b.add_argument("--now", default=None)
    b.add_argument("--tombstones", default=None)
    b.add_argument("--feed-base-url", default=builder.DEFAULT_FEED_BASE)
    b.set_defaults(func=cmd_build)

    c = sub.add_parser("collect", help="run L1 adapters (if keys present) + YAML and rebuild")
    c.add_argument("--entities", default="entities")
    c.add_argument("--out", default="dist")
    c.add_argument("--now", default=None)
    c.add_argument("--skip-api", action="store_true")
    c.add_argument("--feed-base-url", default=builder.DEFAULT_FEED_BASE)
    c.set_defaults(func=cmd_collect)

    s = sub.add_parser("search", help="FTS5 search over dist/grants_active.sqlite")
    s.add_argument("query")
    s.add_argument("--data-dir", default="dist")
    s.add_argument("--limit", type=int, default=10)
    s.set_defaults(func=cmd_search)

    lc = sub.add_parser("leakcheck", help="scan for secrets / private hosts")
    lc.add_argument("paths", nargs="*")
    lc.set_defaults(func=cmd_leakcheck)

    sv = sub.add_parser("serve", help="run the HTTP status/search server")
    sv.add_argument("--data-dir", default="dist")
    sv.add_argument("--host", default="0.0.0.0")
    sv.add_argument("--port", type=int, default=8080)
    sv.set_defaults(func=cmd_serve)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    ns = parser.parse_args(argv)
    return int(ns.func(ns) or 0)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
