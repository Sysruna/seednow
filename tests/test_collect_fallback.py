from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from seednow import collect as collector
from seednow.adapters.base import AdapterResult


def _make_rec(cid: str, title: str, deadline: str = "2027-06-30T15:00:00Z") -> dict:
    return {
        "schema_version": "1.0.0",
        "canonical_id": cid,
        "title": title,
        "governing_agency": f"Test Agency {cid}",
        "country_scope": "KR",
        "audience_role": "founder",
        "status": "open",
        "funding_nature": "grant",
        "repayable": False,
        "equity_required": False,
        "schedule": {"deadline_at_utc": deadline, "is_rolling": False},
        "eligibility": {"regions": ["전국"], "disqualifiers": []},
        "compliance": {
            "apply_url": f"https://example.org/apply/{cid}",
            "verified_at_utc": "2026-12-30T00:00:00Z",
        },
        "sources": [{"kind": "official_page", "url": f"https://example.org/notice/{cid}"}],
    }


def test_per_source_fallback_keeps_non_expired_records_on_partial_or_failure(tmp_path: Path, monkeypatch):
    now = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
    entities = tmp_path / "entities"
    entities.mkdir()
    out = tmp_path / "dist"

    # Seed initial sweep with 6 bizinfo records + 1 expired record
    seed_recs = [_make_rec(f"kr-bizinfo-{i}", f"BizInfo #{i}") for i in range(6)]
    seed_recs.append(_make_rec("kr-bizinfo-expired", "Expired", deadline="2026-01-01T00:00:00Z"))

    def fake_bizinfo_ok(now=None, fetcher=None):
        return AdapterResult("l1_bizinfo", "L1_GOV_API", "complete", seed_recs, "ok")

    def fake_empty_ok(mod_name):
        def _f(now=None, fetcher=None):
            return AdapterResult(mod_name, "L1_GOV_API", "skipped", [], "no key")
        return _f

    monkeypatch.setattr(collector.l1_bizinfo, "fetch", fake_bizinfo_ok)
    monkeypatch.setattr(collector.l1_kstartup, "fetch", fake_empty_ok("l1_kstartup"))
    monkeypatch.setattr(collector.l1_gov24, "fetch", fake_empty_ok("l1_gov24"))
    monkeypatch.setattr(collector.l1_grantsgov, "fetch", fake_empty_ok("l1_grantsgov"))
    monkeypatch.setattr(collector.l1_eu_funding, "fetch", fake_empty_ok("l1_eu_funding"))
    monkeypatch.setattr(collector.l1_samgov, "fetch", fake_empty_ok("l1_samgov"))

    collector.collect(entities, out, now=now)
    m1 = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert m1["sources"]["l1_bizinfo"]["status"] == "ok"
    assert m1["counts"]["active_founders"] == 6

    # Second sweep: l1_bizinfo fails (network error); 6 non-expired records must be kept!
    def fake_bizinfo_fail(now=None, fetcher=None):
        return AdapterResult("l1_bizinfo", "L1_GOV_API", "failed", [], "http network")

    monkeypatch.setattr(collector.l1_bizinfo, "fetch", fake_bizinfo_fail)
    collector.collect(entities, out, now=now)
    m2 = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert m2["sources"]["l1_bizinfo"]["status"] == "fallback_kept"
    assert m2["sources"]["l1_bizinfo"]["kept_fallback_count"] == 6
    assert m2["counts"]["active_founders"] == 6
