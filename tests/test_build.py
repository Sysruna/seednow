from __future__ import annotations

import json
import sqlite3
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

from seednow import build as builder
from seednow.schema import validate_record, with_revision_digest

NOW = datetime(2026, 12, 30, 0, 0, 0, tzinfo=timezone.utc)


def test_build_outputs_and_counts(built_dist):
    d = built_dist
    for name in (
        "active_founders.jsonl",
        "active_operators.jsonl",
        "upcoming_watchlist.jsonl",
        "tombstones.jsonl",
        "manifest.json",
        "grants_active.sqlite",
        "active.json",
        "feeds/active.xml",
        "feeds/deadlines.ics",
    ):
        assert (d / name).is_file(), name

    manifest = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema_version"] == "kr-startup-grants/v1"
    assert manifest["license"] == {"code": "Apache-2.0", "data": "CC-BY-4.0"}
    assert manifest["counts"]["active_founders"] == 10
    assert manifest["counts"]["active_operators"] == 0
    assert manifest["counts"]["upcoming"] == 0
    assert manifest["counts"]["tombstones"] == 3
    assert manifest["counts"]["quarantined_stale"] == 0

    active = builder.read_jsonl(d / "active_founders.jsonl")
    assert len(active) == 10
    for r in active:
        assert validate_record(r) == [], r["canonical_id"]
        assert r["status"] in ("open", "closing_soon", "rolling")
        assert r["audience_role"] != "operating_agency"
        assert "expired" not in r["status"]

    manifest_digests = manifest["files"]
    for rel, digest in manifest_digests.items():
        import hashlib

        actual = "sha256:" + hashlib.sha256((d / rel).read_bytes()).hexdigest()
        assert actual == digest, rel


def test_tombstones_output(built_dist):
    rows = builder.read_jsonl(built_dist / "tombstones.jsonl")
    ids = {r["canonical_id"] for r in rows}
    assert {"ca-startup-visa", "kr-mss-prebiz-2027", "nl-nlnet-ngi-zero-commons-fund"} <= ids
    for r in rows:
        assert r["status"] == "paused_or_discontinued"
        assert r["sources"]
        assert r["permanent"] is True


def test_sqlite_fts5_search(built_dist):
    db = built_dist / "grants_active.sqlite"
    conn = sqlite3.connect(str(db))
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
    conn.close()
    assert "grants" in tables
    assert "grants_fts" in tables

    nvidia = builder.search_grants(db, "NVIDIA")
    assert any(r["canonical_id"] == "global-nvidia-inception" for r in nvidia)
    visa = builder.search_grants(db, "비자")
    assert visa, "FTS5 must find Korean visa records"
    assert all(r["canonical_id"] for r in visa)
    korean = builder.search_grants(db, "창업")
    assert korean


def test_rss_and_ical(built_dist):
    rss_text = (built_dist / "feeds" / "active.xml").read_text(encoding="utf-8")
    root = ET.fromstring(rss_text)
    items = root.findall("./channel/item")
    assert len(items) == 10
    titles = [i.findtext("title") for i in items]
    assert any("NVIDIA" in (t or "") for t in titles)

    ics = (built_dist / "feeds" / "deadlines.ics").read_text(encoding="utf-8")
    assert "BEGIN:VCALENDAR" in ics
    assert "BEGIN:VEVENT" in ics
    assert "DTSTART:20270223T040000Z" in ics  # YC Spring 2027 deadline


def test_build_is_deterministic(tmp_path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    m1 = builder.build("entities", a, now=NOW)
    m2 = builder.build("entities", b, now=NOW)
    assert m1["files"] == m2["files"]
    assert (a / "active_founders.jsonl").read_bytes() == (b / "active_founders.jsonl").read_bytes()


def test_build_with_upcoming_and_operator_extra_records(tmp_path, sample_record):
    import copy

    up = copy.deepcopy(sample_record)
    up["canonical_id"] = "test-upcoming-2027"
    up["title"] = "2027년 2월 공고 예정 사업"
    up["schedule"].update(
        {
            "open_at_utc": "2027-02-01T00:00:00Z",
            "deadline_at_utc": "2027-03-01T00:00:00Z",
            "is_rolling": False,
        }
    )
    up["status"] = "upcoming"
    up["compliance"]["apply_url"] = "https://example.com/test-upcoming"
    up["sources"] = [{"url": "https://example.com/test-upcoming", "kind": "official_page", "verified_at_utc": "2026-12-30T00:00:00Z"}]
    up = with_revision_digest(up)

    op = copy.deepcopy(sample_record)
    op["canonical_id"] = "test-operator-notice"
    op["title"] = "2027년 창업지원 운영기관 모집"
    op["audience_role"] = "operating_agency"
    op["schedule"].update({"deadline_at_utc": "2027-06-01T00:00:00Z", "is_rolling": False})
    op["compliance"]["apply_url"] = "https://example.com/test-operator"
    op["sources"] = [{"url": "https://example.com/test-operator", "kind": "official_page", "verified_at_utc": "2026-12-30T00:00:00Z"}]
    op = with_revision_digest(op)

    out = tmp_path / "dist"
    manifest = builder.build("entities", out, now=NOW, extra_records=[up, op])
    assert manifest["counts"]["upcoming"] == 1
    assert manifest["counts"]["active_operators"] == 1
    assert manifest["counts"]["active_founders"] == 10
    upcoming = builder.read_jsonl(out / "upcoming_watchlist.jsonl")
    assert upcoming[0]["canonical_id"] == "test-upcoming-2027"
    assert (out / "active_operators.jsonl").read_text(encoding="utf-8").count("test-operator-notice") == 1
