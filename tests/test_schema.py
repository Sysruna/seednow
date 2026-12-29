from __future__ import annotations

import copy

from jsonschema import Draft202012Validator

from seednow.schema import (
    compute_revision_digest,
    load_schema,
    validate_record,
    with_revision_digest,
)


def test_schema_is_valid_draft_2020_12():
    schema = load_schema()
    Draft202012Validator.check_schema(schema)
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"


def test_schema_enums_and_required_fields():
    schema = load_schema()
    props = schema["properties"]
    for field in (
        "canonical_id",
        "revision_digest",
        "layer",
        "country_scope",
        "target_nationality",
        "status",
        "audience_role",
        "funding_nature",
        "repayable",
        "equity_required",
        "schedule",
        "support_terms",
        "eligibility",
        "critical_caveats",
        "attachments_meta",
        "compliance",
    ):
        assert field in props
        assert field in schema["required"]
    assert props["status"]["enum"] == [
        "upcoming",
        "open",
        "closing_soon",
        "rolling",
        "closed_early",
        "expired",
        "paused_or_discontinued",
    ]
    tn = props["target_nationality"]["oneOf"]
    tn_enum = tn[0]["enum"]
    for code in ("kr_citizen", "foreign_national", "kr_entity", "foreign_entity", "any"):
        assert code in tn_enum
    elig = props["eligibility"]
    assert "disqualifiers" in elig["required"]
    assert "visa_requirements" in elig["required"]
    dq_codes = elig["properties"]["disqualifiers"]["items"]["properties"]["code"]["enum"]
    for code in ("tax_delinquency", "credit_default", "duplicate_grant_same_year", "prior_recipient"):
        assert code in dq_codes
    visa_req = elig["properties"]["visa_requirements"]["items"]
    assert set(visa_req["required"]) == {"visa_or_status", "requirement", "reason", "source_url"}


def test_all_seed_entities_validate(entity_records):
    assert len(entity_records) >= 8
    for rec in entity_records:
        assert validate_record(rec) == [], rec["canonical_id"]
        assert (rec["compliance"] or {}).get("pii_stripped") is True
        assert rec["sources"], rec["canonical_id"]
        assert rec["sources"][0]["url"].startswith("https://")
        assert rec["compliance"]["apply_url"].startswith("https://")
        assert isinstance(rec["eligibility"]["disqualifiers"], list)
        assert isinstance(rec["eligibility"]["visa_requirements"], list)
        # every citation URL is https
        for d in rec["eligibility"]["disqualifiers"]:
            assert d["source_url"].startswith("https://")
        for v in rec["eligibility"]["visa_requirements"]:
            assert v["source_url"].startswith("https://")


def test_global_seeds_cover_required_examples(entity_records):
    ids = {r["canonical_id"] for r in entity_records}
    for cid in (
        "global-nvidia-inception",
        "global-aws-activate",
        "global-cloudflare-for-startups",
        "global-yc-spring-2027",
        "jp-startup-visa-30m-yen",
        "kr-startup-korea-special-visa-d8-4-s",
    ):
        assert cid in ids
    jp = next(r for r in entity_records if r["canonical_id"] == "jp-startup-visa-30m-yen")
    assert "foreign_national" in jp["target_nationality"]
    assert jp["eligibility"]["visa_requirements"]
    kr = next(r for r in entity_records if r["canonical_id"] == "kr-startup-korea-special-visa-d8-4-s")
    codes = {d["code"] for d in kr["eligibility"]["disqualifiers"]}
    assert {"tax_delinquency", "credit_default", "excluded_industry"} <= codes
    assert any("D-8-4(S)" in v["visa_or_status"] for v in kr["eligibility"]["visa_requirements"])
    assert any("D-8-4" in v["visa_or_status"] for v in kr["eligibility"]["visa_requirements"])


def test_digest_roundtrip_and_detects_tampering(sample_record):
    rec = with_revision_digest(sample_record)
    assert validate_record(rec) == []
    tampered = copy.deepcopy(rec)
    tampered["title"] = tampered["title"] + " (수정)"
    errors = validate_record(tampered)
    assert any("revision_digest" in e for e in errors)


def test_invalid_records_rejected(sample_record):
    rec = copy.deepcopy(sample_record)
    rec["status"] = "active"  # not in 7-state enum
    assert validate_record(rec)

    rec = copy.deepcopy(sample_record)
    rec["compliance"]["apply_url"] = "http://insecure.example.com"
    rec["revision_digest"] = compute_revision_digest(rec)
    errors = validate_record(rec)
    assert any("apply_url" in e or "https" in e for e in errors)

    rec = copy.deepcopy(sample_record)
    del rec["eligibility"]["disqualifiers"]
    rec["revision_digest"] = compute_revision_digest(rec)
    assert any("disqualifiers" in e for e in validate_record(rec))

    rec = copy.deepcopy(sample_record)
    rec["eligibility"]["disqualifiers"] = [{"code": "made_up", "reason": "x", "source_url": "https://a.example.com"}]
    rec["revision_digest"] = compute_revision_digest(rec)
    assert validate_record(rec)

    rec = copy.deepcopy(sample_record)
    rec["compliance"]["pii_stripped"] = False
    rec["revision_digest"] = compute_revision_digest(rec)
    assert validate_record(rec)
