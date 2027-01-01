# SPDX-License-Identifier: Apache-2.0
"""Offline tests for the sudden-drop deployment guard embedded in collect.yml.

The guard compares the freshly built dist/active.json with the previous
data-latest baseline. A single source may lose up to 30% of its active records
only when the drop is a healthy calendar-expiry rollover: the total active
count stays >= 90%, the source reports coverage_status=complete in
collect_report.json, and the tombstone count does not shrink. Anything larger
than 50% for one source, or any unhealthy drop, still aborts before publish.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = (ROOT / ".github/workflows/collect.yml").read_text(encoding="utf-8")

CANONICAL_PREFIX = {
    "l1_bizinfo": "kr-bizinfo-",
    "l1_kstartup": "kr-kstartup-",
    "l1_gov24": "kr-gov24-",
    "l1_grantsgov": "us-grants-",
    "l1_samgov": "us-samgov-",
    "l1_eu_funding": "eu-",
    "l5_yaml": "global-",
}


def _guard_script() -> str:
    step = WORKFLOW.split("Sudden-drop deployment guard", 1)[1]
    match = re.search(r"python3 - <<'PY'\n(.*?)\n\s*PY\n", step, re.S)
    assert match, "inline drop-guard script not found in collect.yml"
    return textwrap.dedent(match.group(1)) + "\n"


GUARD_SCRIPT = _guard_script()

# Shape of the 2027-01-01 rollover run: l1_kstartup 52 -> 36 (-30.8%),
# l1_bizinfo recovered 80 -> 98, total 427 -> 429.
PREV = {
    "l1_kstartup": 52,
    "l1_bizinfo": 80,
    "l1_samgov": 16,
    "l1_eu_funding": 151,
    "l1_grantsgov": 16,
    "l5_yaml": 17,
    "l1_gov24": 95,
}
ROLLOVER = {
    "l1_kstartup": 36,
    "l1_bizinfo": 98,
    "l1_samgov": 16,
    "l1_eu_funding": 151,
    "l1_grantsgov": 16,
    "l5_yaml": 17,
    "l1_gov24": 95,
}


def _write_active(path: Path, by_source: dict[str, int]) -> None:
    records = []
    for source, count in by_source.items():
        prefix = CANONICAL_PREFIX[source]
        records.extend({"canonical_id": f"{prefix}{i:04d}"} for i in range(count))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"records": records}), encoding="utf-8")


def _write_jsonl(path: Path, lines: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps({"canonical_id": f"t-{i}"}) + "\n" for i in range(lines)), encoding="utf-8")


def _run_guard(
    tmp_path: Path,
    prev: dict[str, int] | None = None,
    new: dict[str, int] | None = None,
    statuses: dict[str, str] | None = None,
    prev_tomb: int = 457,
    new_tomb: int = 473,
    write_prev_tomb: bool = True,
    allow_drop: str = "0",
):
    prev_dir = tmp_path / "prev"
    dist = tmp_path / "dist"
    if prev is not None:
        _write_active(prev_dir / "active.json", prev)
    if write_prev_tomb:
        _write_jsonl(prev_dir / "tombstones.jsonl", prev_tomb)
    _write_active(dist / "active.json", new or ROLLOVER)
    _write_jsonl(dist / "tombstones.jsonl", new_tomb)
    statuses = statuses or {}
    adapters = [
        {"adapter": source, "coverage_status": statuses.get(source, "complete")}
        for source in (new or ROLLOVER)
    ]
    (dist / "collect_report.json").write_text(
        json.dumps({"adapters": adapters, "effective_coverage": "partial"}), encoding="utf-8"
    )
    env = os.environ.copy()
    env["SEEDNOW_PREV_DIR"] = str(prev_dir)
    env["SEEDNOW_ALLOW_DROP"] = allow_drop
    return subprocess.run(
        [sys.executable, "-c", GUARD_SCRIPT],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )


def test_natural_expiry_rollover_warns_instead_of_aborting(tmp_path):
    proc = _run_guard(tmp_path, prev=PREV, new=ROLLOVER)
    assert proc.returncode == 0, proc.stderr
    assert "DROP_GUARD_WARN: natural expiry rollover on l1_kstartup (52 -> 36)" in proc.stdout


def test_partial_coverage_source_aborts_on_30pct_drop(tmp_path):
    proc = _run_guard(tmp_path, prev=PREV, new=ROLLOVER, statuses={"l1_kstartup": "partial"})
    assert proc.returncode != 0
    assert "ABORT: source l1_kstartup dropped >30%" in proc.stderr
    assert "coverage=partial" in proc.stderr


def test_missing_coverage_entry_aborts_on_30pct_drop(tmp_path):
    proc = _run_guard(tmp_path, prev=PREV, new=ROLLOVER, statuses={"l1_kstartup": "unknown"})
    assert proc.returncode != 0
    assert "ABORT: source l1_kstartup dropped >30%" in proc.stderr


def test_shrinking_tombstones_aborts_on_30pct_drop(tmp_path):
    proc = _run_guard(tmp_path, prev=PREV, new=ROLLOVER, prev_tomb=473, new_tomb=457)
    assert proc.returncode != 0
    assert "ABORT: source l1_kstartup dropped >30%" in proc.stderr


def test_missing_tombstone_baseline_aborts_on_30pct_drop(tmp_path):
    proc = _run_guard(tmp_path, prev=PREV, new=ROLLOVER, write_prev_tomb=False)
    assert proc.returncode != 0
    assert "ABORT: source l1_kstartup dropped >30%" in proc.stderr
    assert "baseline=False" in proc.stderr


def test_total_drop_below_90pct_aborts_on_30pct_source_drop(tmp_path):
    new = dict(PREV, l1_eu_funding=98)  # 151 -> 98 (-35%), total 427 -> 374 (< 90% of 427)
    proc = _run_guard(tmp_path, prev=PREV, new=new)
    assert proc.returncode != 0
    assert "ABORT: source l1_eu_funding dropped >30%" in proc.stderr
    assert "total=427->374" in proc.stderr


def test_fifty_percent_source_drop_aborts_even_if_total_holds(tmp_path):
    new = dict(ROLLOVER, l1_kstartup=20)  # 52 -> 20 (-61.5%), total 413 (>= 90% of 427)
    proc = _run_guard(tmp_path, prev=PREV, new=new)
    assert proc.returncode != 0
    assert "ABORT: source l1_kstartup dropped >50%" in proc.stderr


def test_allow_drop_input_bypasses_guard_for_one_run(tmp_path):
    proc = _run_guard(tmp_path, prev=PREV, new=ROLLOVER, statuses={"l1_kstartup": "partial"}, allow_drop="1")
    assert proc.returncode == 0, proc.stderr
    assert "DROP_GUARD_BYPASSED via SEEDNOW_ALLOW_DROP=1" in proc.stdout


def test_no_previous_baseline_skips_guard(tmp_path):
    proc = _run_guard(tmp_path, prev=None, new=ROLLOVER)
    assert proc.returncode == 0, proc.stderr
    assert "DROP_GUARD_SKIP: no previous baseline" in proc.stdout


def test_baseline_step_keeps_tombstones_for_the_guard():
    baseline = WORKFLOW.split("Download previous data-latest baseline", 1)[1].split("Collect + build", 1)[0]
    assert "cp dist/tombstones.jsonl /tmp/seednow-prev/tombstones.jsonl" in baseline
