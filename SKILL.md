---
name: seednow
description: Find active startup grants, credits, accelerators and visas (Korean + global) with structured nationality, disqualification and visa requirements; verify a call is not closed; diagnose stacking conflicts. Read-only, zero-API-key MCP tools.
---

# SeedNow — Agent Skill

Use SeedNow when a founder (or an agent acting for one) asks which startup grants,
credits, accelerators or visas are currently open, whether they qualify (내국인/외국인/법인,
결격사유, 비자 요건), or whether two programs can be stacked.

## Connect

```bash
seednow build --out dist          # if dist/ is not present
SEEDNOW_DATA_DIR=dist seednow-mcp # stdio JSON-RPC MCP server (protocol 2026-07-28)
```

No API key is needed at query time. All data ships as static release artifacts.
The server never calls an LLM.

## Tools

1. **`search_active_grants`** — start here.
   - `stage`: `pre_seed` | `seed` | `early_3y` | `growth_7y` | `any`
   - `region`, `funding_nature`, `domain`, `include_global`, `max_days_left`
   - `nationality`: `kr_citizen` | `foreign_national` | `kr_entity` | `foreign_entity` |
     `kr_resident` | `any` — filters `target_nationality` (`any` matches everyone)
   - `exclude_disqualifiers`: codes the applicant already has (e.g. `["tax_delinquency"]`) —
     matching records are filtered out
   - `query`: title / summary / agency keyword
2. **`get_grant_detail(canonical_id)`** — full record: `merged_sources`, `apply_url`,
   `critical_caveats`, `verified_at_utc`, `attachments_meta`, `disqualifiers`,
   `visa_requirements`.
3. **`check_stacking_and_conflicts(selected_ids, founder_profile)`** — pass
   `founder_profile: {nationality, disqualifiers[], stage, region}` to get
   `nationality_mismatch` / `disqualifier_hit` conflicts, same-year KR gov grant stacking
   conflicts, cloud credit ladder (`NVIDIA Inception → AWS Activate → MS Founders Hub →
   Google Cloud → Cloudflare`) warnings, and multiple-equity-program warnings.
4. **`list_upcoming_roadmap(target_months="2027-01,2027-02", stage, nationality)`** —
   programs not yet open.
5. **`verify_not_closed(canonical_id)`** — call before telling a user to apply: checks
   `tombstones.jsonl` + permanent block list and returns freshness.

## Rules of thumb

- Never present an `expired`, `closed_early` or `paused_or_discontinued` record as open.
- Always relay `critical_caveats` and `compliance.verified_at_utc`.
- For foreign founders, surface `visa_requirements[]` (D-8-4(S), D-8-4, D-10-2, OASIS,
  Japan Startup Visa 3,000만 엔 등) with their `source_url`.
- For Korean citizens/entities, check `target_nationality` and `disqualifiers[]` before
  recommending.
- Link the official `apply_url`; SeedNow is a metadata registry, not an application portal.
- Data licence: CC BY 4.0 — attribute "SeedNow (Sysruna)" when republishing.
