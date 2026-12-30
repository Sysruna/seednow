from __future__ import annotations

import copy
import json
from datetime import datetime, timezone

from seednow import build as builder
from seednow.mcp_server import (
    TOOLS,
    GrantStore,
    check_stacking_and_conflicts,
    get_grant_detail,
    handle_request,
    list_upcoming_roadmap,
    search_active_grants,
    verify_not_closed,
)
from seednow.schema import with_revision_digest

NOW = datetime(2026, 12, 30, 0, 0, 0, tzinfo=timezone.utc)


def test_tools_list_has_five_required_tools(built_dist):
    store = GrantStore(built_dist)
    names = [t["name"] for t in TOOLS]
    assert names == [
        "search_active_grants",
        "get_grant_detail",
        "check_stacking_and_conflicts",
        "list_upcoming_roadmap",
        "verify_not_closed",
    ]
    resp = handle_request(store, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert [t["name"] for t in resp["result"]["tools"]] == names


def test_initialize_and_jsonrpc(built_dist):
    store = GrantStore(built_dist)
    init = handle_request(store, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init["result"]["serverInfo"]["name"] == "seednow"
    assert "tools" in init["result"]["capabilities"]
    assert handle_request(store, {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    call = handle_request(
        store,
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "search_active_grants", "arguments": {"query": "NVIDIA"}},
        },
    )
    assert call["result"]["isError"] is False
    structured = call["result"]["structuredContent"]
    assert len(structured) == 1
    assert structured[0]["canonical_id"] == "global-nvidia-inception"
    # text content mirrors structuredContent
    assert json.loads(call["result"]["content"][0]["text"]) == structured


def test_search_filters_nationality_and_disqualifiers(built_dist):
    store = GrantStore(built_dist)
    all_active = search_active_grants(store)
    assert len(all_active) == 17

    # Naver D2SF targets kr_entity/foreign_entity only -> excluded for foreign_national & kr_citizen
    foreign = search_active_grants(store, nationality="foreign_national")
    assert "kr-naver-d2sf" not in {r["canonical_id"] for r in foreign}
    assert len(foreign) == 16
    citizens = search_active_grants(store, nationality="kr_citizen")
    assert "kr-naver-d2sf" not in {r["canonical_id"] for r in citizens}
    foreign_entity = search_active_grants(store, nationality="foreign_entity")
    assert "kr-naver-d2sf" in {r["canonical_id"] for r in foreign_entity}
    # kr special visa only accepts foreign_national
    assert "kr-startup-korea-special-visa-d8-4-s" not in {r["canonical_id"] for r in foreign_entity}

    # tax delinquency filter drops the special-visa seed (which lists tax_delinquency)
    clean = search_active_grants(store, exclude_disqualifiers=["tax_delinquency"])
    assert "kr-startup-korea-special-visa-d8-4-s" not in {r["canonical_id"] for r in clean}
    assert len(clean) == 16

    visa = search_active_grants(store, funding_nature="visa_program")
    assert {r["canonical_id"] for r in visa} == {
        "jp-startup-visa-30m-yen",
        "kr-startup-korea-special-visa-d8-4-s",
        "global-singapore-entrepass",
    }
    closing = search_active_grants(store, max_days_left=60)
    assert [r["canonical_id"] for r in closing] == ["global-yc-spring-2027"]
    # expired/closed never returned (all active here)
    assert all(r["status"] in ("open", "closing_soon", "rolling") for r in all_active)
    assert all(r["canonical_id"] != "ca-startup-visa" for r in all_active)


def test_get_grant_detail_and_unknown(built_dist):
    store = GrantStore(built_dist)
    detail = get_grant_detail(store, "global-yc-spring-2027")
    assert detail["found"] is True
    assert detail["record"]["canonical_id"] == "global-yc-spring-2027"
    assert detail["apply_url"] == "https://www.ycombinator.com/apply"
    assert detail["critical_caveats"]
    assert detail["verified_at_utc"] == "2026-12-30T00:00:00Z"

    kr = get_grant_detail(store, "kr-startup-korea-special-visa-d8-4-s")
    assert kr["disqualifiers"] and kr["visa_requirements"]
    assert any(v["visa_or_status"].startswith("D-8-4") for v in kr["visa_requirements"])

    missing = get_grant_detail(store, "no-such-id")
    assert missing["found"] is False
    tomb = get_grant_detail(store, "ca-startup-visa")
    assert tomb["found"] is False and tomb["tombstoned"] is True


def test_check_stacking_and_conflicts_rules(built_dist):
    store = GrantStore(built_dist)
    # cloud credit ladder warning
    res = check_stacking_and_conflicts(store, ["global-nvidia-inception", "global-aws-activate"])
    assert res["ok"] is True
    assert {w["code"] for w in res["warnings"]} == {"cloud_credit_ladder"}

    # nationality + disqualifier conflicts with founder_profile
    res = check_stacking_and_conflicts(
        store,
        ["kr-startup-korea-special-visa-d8-4-s", "kr-naver-d2sf"],
        founder_profile={"nationality": "foreign_national", "disqualifiers": ["tax_delinquency"]},
    )
    assert res["ok"] is False
    codes = {c["code"] for c in res["conflicts"]}
    assert "disqualifier_hit" in codes
    assert "nationality_mismatch" in codes  # Naver D2SF doesn't accept foreign_national
    assert any("visa" in h for h in res["hints"])

    # duplicate notice
    res = check_stacking_and_conflicts(store, ["global-yc-spring-2027", "global-yc-spring-2027"])
    assert {c["code"] for c in res["conflicts"]} == {"duplicate_notice"}
    # multiple equity programs warning (yc + naver)
    res = check_stacking_and_conflicts(store, ["global-yc-spring-2027", "kr-naver-d2sf"])
    assert any(w["code"] == "multiple_equity_programs" for w in res["warnings"])
    # unknown id
    res = check_stacking_and_conflicts(store, ["nope"])
    assert res["unknown"] == ["nope"]


def test_verify_not_closed(built_dist):
    store = GrantStore(built_dist)
    dead = verify_not_closed(store, "ca-startup-visa")
    assert dead["closed"] is True and dead["permanent"] is True
    assert dead["status"] == "paused_or_discontinued"

    live = verify_not_closed(store, "global-nvidia-inception")
    assert live["closed"] is False
    assert live["status"] == "rolling"
    assert live["stale_unverified"] is False

    unknown = verify_not_closed(store, "unknown-id")
    assert unknown["closed"] is None and "error" in unknown


def test_list_upcoming_roadmap(tmp_path, sample_record):
    up = copy.deepcopy(sample_record)
    up["canonical_id"] = "test-upcoming-feb"
    up["title"] = "2027년 2월 예정 사업"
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
    out = tmp_path / "dist"
    builder.build("entities", out, now=NOW, extra_records=[up])
    store = GrantStore(out)
    roadmap = list_upcoming_roadmap(store, target_months="2027-02", stage="seed")
    assert [r["canonical_id"] for r in roadmap] == ["test-upcoming-feb"]
    assert roadmap[0]["confidence"] == "official_announced"
    assert list_upcoming_roadmap(store, target_months="2027-05") == []
    assert list_upcoming_roadmap(store, target_months="2027-02", nationality="any") == roadmap
