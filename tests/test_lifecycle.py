from __future__ import annotations

import copy
from datetime import datetime, timezone

from seednow.lifecycle import (
    ACTIVE_STATUSES,
    FINAL_STATUSES,
    LifecycleEngine,
    TombstoneRegistry,
    apply_retention,
    load_tombstones,
    removal_allowed,
)
from seednow.schema import with_revision_digest
from seednow.util import to_utc_iso

NOW = datetime(2026, 12, 30, 0, 0, 0, tzinfo=timezone.utc)


def _rec(sample_record, **overrides):
    r = copy.deepcopy(sample_record)
    r["canonical_id"] = overrides.pop("canonical_id", "test-rec")
    r["compliance"]["verified_at_utc"] = overrides.pop("verified_at", "2026-12-29T00:00:00Z")
    for k, v in overrides.items():
        if k == "schedule":
            r["schedule"].update(v)
        else:
            r[k] = v
    return with_revision_digest(r)


def test_seven_states_are_defined():
    assert len(ACTIVE_STATUSES) == 3
    assert set(FINAL_STATUSES) == {"closed_early", "expired", "paused_or_discontinued"}


def test_state_transitions(sample_record):
    eng = LifecycleEngine()
    # upcoming: opens in the future
    r = _rec(sample_record, schedule={"open_at_utc": "2027-02-01T00:00:00Z", "deadline_at_utc": "2027-03-01T00:00:00Z", "is_rolling": False})
    assert eng.evaluate(r, NOW)["status"] == "upcoming"

    # open: deadline 30 days away
    r = _rec(sample_record, schedule={"open_at_utc": None, "deadline_at_utc": "2027-01-29T00:00:00Z", "is_rolling": False})
    assert eng.evaluate(r, NOW)["status"] == "open"

    # closing_soon: deadline within 7 days
    r = _rec(sample_record, schedule={"open_at_utc": None, "deadline_at_utc": "2027-01-03T00:00:00Z", "is_rolling": False})
    assert eng.evaluate(r, NOW)["status"] == "closing_soon"

    # expired: now >= deadline
    r = _rec(sample_record, schedule={"open_at_utc": None, "deadline_at_utc": "2026-12-29T23:59:59Z", "is_rolling": False})
    assert eng.evaluate(r, NOW)["status"] == "expired"

    # rolling
    r = _rec(sample_record, schedule={"open_at_utc": None, "deadline_at_utc": None, "is_rolling": True})
    assert eng.evaluate(r, NOW)["status"] == "rolling"

    # explicit closed_early stays closed
    r = _rec(sample_record, status="closed_early", schedule={"deadline_at_utc": "2027-06-01T00:00:00Z", "is_rolling": False})
    assert eng.evaluate(r, NOW)["status"] == "closed_early"


def test_permanent_tombstones_block_readding(sample_record, root):
    reg = load_tombstones(root / "entities" / "tombstones_permanent.yaml")
    assert len(reg.entries) == 3
    eng = LifecycleEngine(tombstones=reg)

    # exact canonical_id
    r = _rec(sample_record, canonical_id="ca-startup-visa", title="캐나다 Start-Up Visa")
    assert eng.evaluate(r, NOW)["status"] == "paused_or_discontinued"

    # alias match on title + country
    r = _rec(sample_record, canonical_id="some-new-id", title="2027 예비창업패키지 모집", country_scope="KR")
    assert eng.evaluate(r, NOW)["status"] == "paused_or_discontinued"

    # alias in different country is not matched
    r = _rec(sample_record, canonical_id="other-id", title="예비창업패키지", country_scope="US")
    assert eng.evaluate(r, NOW)["status"] != "paused_or_discontinued"


def test_fail_closed_retention_never_deletes_on_failure(sample_record):
    eng = LifecycleEngine()
    existing = [
        _rec(sample_record, canonical_id="rec-a", title="A 사업", schedule={"deadline_at_utc": "2027-06-01T00:00:00Z", "is_rolling": False}),
        _rec(sample_record, canonical_id="rec-b", title="B 사업", schedule={"deadline_at_utc": "2027-06-01T00:00:00Z", "is_rolling": False}),
    ]
    # adapter error -> incoming empty, even claiming complete -> effective 'empty' keeps all
    merged, report = apply_retention(existing, [], coverage_status="complete", now=NOW, engine=eng)
    assert {r["canonical_id"] for r in merged} == {"rec-a", "rec-b"}
    assert report.dropped == []
    assert report.kept_unseen == ["rec-a", "rec-b"]
    assert report.effective_coverage == "empty"

    # partial sweep missing rec-b -> rec-b retained
    incoming = [existing[0]]
    merged, report = apply_retention(existing, incoming, coverage_status="partial", now=NOW, engine=eng)
    assert {r["canonical_id"] for r in merged} == {"rec-a", "rec-b"}
    assert report.dropped == []
    assert report.kept_unseen == ["rec-b"]

    # failed sweep -> nothing deleted
    merged, report = apply_retention(existing, [], coverage_status="failed", now=NOW, engine=eng)
    assert len(merged) == 2


def test_complete_sweep_allows_pruning_only_when_complete(sample_record):
    eng = LifecycleEngine()
    existing = [
        _rec(sample_record, canonical_id="rec-a", title="A 사업", schedule={"deadline_at_utc": "2027-06-01T00:00:00Z", "is_rolling": False}),
        _rec(sample_record, canonical_id="rec-b", title="B 사업", schedule={"deadline_at_utc": "2027-06-01T00:00:00Z", "is_rolling": False}),
    ]
    incoming = [existing[0]]
    merged, report = apply_retention(existing, incoming, coverage_status="complete", now=NOW, engine=eng)
    assert {r["canonical_id"] for r in merged} == {"rec-a"}
    assert report.dropped == ["rec-b"]


def test_expired_records_are_pruned_even_without_complete_sweep(sample_record):
    eng = LifecycleEngine()
    existing = [
        _rec(sample_record, canonical_id="dead-call", schedule={"deadline_at_utc": "2026-12-01T00:00:00Z", "is_rolling": False}),
        _rec(sample_record, canonical_id="live-call", schedule={"deadline_at_utc": "2027-06-01T00:00:00Z", "is_rolling": False}),
    ]
    merged, report = apply_retention(existing, [], coverage_status="partial", now=NOW, engine=eng)
    assert [r["canonical_id"] for r in merged] == ["live-call"]
    assert report.dropped == ["dead-call"]
    assert removal_allowed(existing[0], NOW, coverage_status="partial", seen=False, engine=eng) is True
    assert removal_allowed(existing[1], NOW, coverage_status="partial", seen=False, engine=eng) is False


def test_stale_unverified_after_14_days(sample_record):
    eng = LifecycleEngine(stale_days=14)
    r = _rec(sample_record, verified_at="2026-12-01T00:00:00Z")
    out = eng.evaluate(r, NOW)
    assert out["coverage_status"] == "stale_unverified"
    fresh = _rec(sample_record, verified_at="2026-12-20T00:00:00Z")
    assert eng.evaluate(fresh, NOW).get("coverage_status") is None or eng.evaluate(fresh, NOW)["coverage_status"] != "stale_unverified"


def test_tombstone_registry_duplicate_rejected(tmp_path):
    p = tmp_path / "t.yaml"
    p.write_text("tombstones:\n  - canonical_id: a\n    title: A\n  - canonical_id: a\n    title: B\n", encoding="utf-8")
    try:
        TombstoneRegistry.from_file(p)
        assert False, "duplicate tombstone must raise"
    except ValueError:
        pass
