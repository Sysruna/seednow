from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from seednow import build as builder
from seednow import cli
from seednow import collect as collector
from seednow import leakcheck
from seednow.util import to_utc_iso

NOW = datetime(2026, 12, 30, 0, 0, 0, tzinfo=timezone.utc)


def test_leakcheck_finds_tokens_and_private_ips(tmp_path):
    leak = tmp_path / "leak.txt"
    # token assembled at runtime so this test file itself never contains a token-like literal
    fake_token = "ghp" + "_" + "A" * 36
    fake_ip = "192." + "168.45.190"
    leak.write_text(f"token={fake_token}\nhost={fake_ip}\n", encoding="utf-8")
    findings = leakcheck.scan([leak])
    rules = {f["rule"] for f in findings}
    assert "github_token" in rules
    assert "private_ip" in rules


def test_repo_has_zero_leak_findings(root):
    findings = leakcheck.scan([root])
    assert findings == [], findings


def test_collect_without_keys_preserves_existing_records(tmp_path, monkeypatch, sample_record):
    for k in ("DATA_GO_KR_KEY", "BIZINFO_API_KEY", "SAM_GOV_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    out = tmp_path / "dist"
    # first build baseline
    builder.build("entities", out, now=NOW)
    baseline = len(builder.read_jsonl(out / "active_founders.jsonl"))
    assert baseline == 17

    # inject a fake previously-collected API record into the existing dist
    active = builder.read_jsonl(out / "active_founders.jsonl")
    active.append(sample_record)
    builder._write_jsonl(out / "active_founders.jsonl", active)
    feed = json.loads((out / "active.json").read_text(encoding="utf-8"))
    feed["records"] = active
    (out / "active.json").write_text(json.dumps(feed, ensure_ascii=False), encoding="utf-8")

    # Offline custom fetcher: keyless POST-only global adapters fail closed (no network).
    manifest = collector.collect(
        "entities", out, now=NOW, run_api=True, fetcher=lambda url, timeout=20: (500, "")
    )
    ids = {r["canonical_id"] for r in builder.read_jsonl(out / "active_founders.jsonl")}
    # existing records + seeds are all retained even though API keys were missing (fail-closed)
    assert "global-nvidia-inception" in ids
    report = json.loads((out / "collect_report.json").read_text(encoding="utf-8"))
    assert report["effective_coverage"] == "partial"
    by_adapter = {a["adapter"]: a for a in report["adapters"]}
    # optional SAM.gov adapter is skipped (no key) and must not lower effective_coverage
    assert by_adapter["l1_samgov"]["coverage_status"] == "skipped"
    assert all(a["coverage_status"] in ("failed", "skipped") for a in report["adapters"][:-1])


def test_cli_validate_preflight_build(root, tmp_path, capsys):
    assert cli.main(["validate", "--entities", str(root / "entities"), "--now", "2026-12-30T00:00:00Z"]) == 0
    out = capsys.readouterr().out
    assert json.loads(out)["records"] == 18

    assert cli.main(["preflight", str(root / "entities"), "--now", "2026-12-30T00:00:00Z", "--max-age-days", "7"]) == 0
    assert cli.main(["preflight", str(root / "entities"), "--now", "2027-06-01T00:00:00Z", "--max-age-days", "7"]) == 1

    dist = tmp_path / "dist"
    assert cli.main(["build", "--entities", str(root / "entities"), "--out", str(dist), "--now", "2026-12-30T00:00:00Z"]) == 0
    assert (dist / "manifest.json").is_file()
    capsys.readouterr()

    assert cli.main(["search", "NVIDIA", "--data-dir", str(dist)]) == 0
    assert "NVIDIA" in capsys.readouterr().out

    assert cli.main(["collect", "--entities", str(root / "entities"), "--out", str(dist), "--now", "2026-12-30T00:00:00Z", "--skip-api"]) == 0
    capsys.readouterr()
