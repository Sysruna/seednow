# AGENTS.md — Sysruna/seednow

Machine-readable guide for AI coding & integration agents working with
`Sysruna/seednow` (v0.1.0, Apache-2.0 code / CC BY 4.0 data).

## What this repository is

Active-only registry of startup grants, credits, accelerators and visas.
Facts only — never source attachment binaries, never personal data, never affiliate links.

## Hard Rules

- **Clean room**: do not copy code or data from repositories with unverified licences.
- **Dual licence**: code `Apache-2.0` (`LICENSE`), data `CC BY 4.0` (`DATA-LICENSE.md`).
- **Zero secrets**: never commit API keys, tokens, `.env` values, or private host addresses.
  Keys live in CI Secrets or host `.env` only.
- **No attachment redistribution**: `attachments_meta[]` holds deep links + metadata only.
- **PII auto-masking**: every record must carry `compliance.pii_stripped: true`.
- **Affiliate/referral links blocked**: `ref=`, `via=`, `aff`, `utm_medium=affiliate`,
  URL shorteners — rejected by `seednow preflight`.
- **robots.txt respected** + **Fail-Closed Retention**: errors/empty responses never delete
  existing valid records.
- **DCO 1.1**: commit with `git commit -s` (`Signed-off-by:` matching the author address).
- **Schema first**: never edit `schemas/grant-record.v1.schema.json` without updating tests
  and bumping `schema_version` when breaking.

## Key fields (v1)

- `target_nationality`: `kr_citizen` | `foreign_national` | `kr_entity` | `foreign_entity` |
  `kr_resident` | `any` (string or array)
- `status`: `upcoming` | `open` | `closing_soon` | `rolling` | `closed_early` | `expired` |
  `paused_or_discontinued`
- `eligibility.disqualifiers[]`: `{code, reason, source_url}` —
  `tax_delinquency`, `credit_default`, `duplicate_grant_same_year`, `prior_recipient`,
  `excluded_industry`, `closed_or_suspended`, `age_or_stage_mismatch`, `missing_local_entity`,
  `visa_status_mismatch`, `language_requirement_not_met`, `capital_below_threshold`,
  `criminal_or_sanction_history`, `other`
- `eligibility.visa_requirements[]`: `{visa_or_status, requirement, reason, source_url}`

## Local Verification

```bash
python3 -m pip install -e ".[dev]"
seednow validate --entities entities
seednow preflight entities --max-age-days 7
seednow build --entities entities --out dist
python3 -m pytest -q
seednow leakcheck .
```

## MCP surface (`seednow-mcp`, Zero-API-Key, read-only)

- `search_active_grants(stage, region, funding_nature, domain, include_global, max_days_left, nationality, exclude_disqualifiers, query, limit)`
- `get_grant_detail(canonical_id)`
- `check_stacking_and_conflicts(selected_ids, founder_profile)`
- `list_upcoming_roadmap(target_months, stage, nationality, limit)`
- `verify_not_closed(canonical_id)`
