#!/usr/bin/env python3
"""Refresh `revision_digest` in entity YAML files in place.

Usage:  python3 scripts/refresh_digests.py [entities]
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from seednow.schema import compute_revision_digest  # noqa: E402

_DIGEST_RE = re.compile(r'revision_digest:\s*"[^"]*"')


def refresh(entities_dir: Path) -> int:
    count = 0
    for p in sorted(entities_dir.rglob("*.yaml")) + sorted(entities_dir.rglob("*.yml")):
        if p.name.startswith("tombstones") or p.name.startswith("_"):
            continue
        text = p.read_text(encoding="utf-8")
        raw = yaml.safe_load(text)
        if not isinstance(raw, dict) or "canonical_id" not in raw:
            continue
        digest = compute_revision_digest(raw)
        new_text, n = _DIGEST_RE.subn(f'revision_digest: "{digest}"', text, count=1)
        if n == 0:
            # insert after canonical_id line
            new_text = re.sub(
                r"(canonical_id:[^\n]*\n)",
                rf'\1revision_digest: "{digest}"\n',
                text,
                count=1,
            )
        if new_text != text:
            p.write_text(new_text, encoding="utf-8")
            count += 1
        print(f"{p}: {digest}")
    return count


def main() -> int:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "entities"
    n = refresh(target)
    print(f"updated {n} file(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
