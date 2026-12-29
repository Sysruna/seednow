# Contributing to SeedNow

SeedNow is a clean-room, community-curated registry of active startup grants, credits,
accelerators and visas. Contributions of curated YAML records, schema improvements, tests and
adapters are welcome.

## 0. Licence of contributions

| You edit | Licence | Header |
| --- | --- | --- |
| `src/**`, `schemas/**`, `scripts/**`, `tests/**`, `.github/**` | Apache-2.0 | `SPDX-License-Identifier: Apache-2.0` on line 1 |
| `entities/**`, `dist/**`, release data | CC BY 4.0 | no per-file header (see `DATA-LICENSE.md`) |
| root Markdown, `docs/**` | CC BY 4.0 | — |

By submitting a pull request you agree that your contribution is licensed under the above.

## 1. Developer Certificate of Origin (DCO)

Every commit MUST carry a `Signed-off-by` trailer matching its author address:

```bash
git commit -s -m "feat(entities): add <canonical-id>"
```

The DCO workflow fails on a missing or mismatched trailer. There is no CLA.

## 2. Adding or updating a YAML record

Create `entities/global/<canonical-id>.yaml` (global) or `entities/kr-oi/<canonical-id>.yaml`
(Korean private / open-innovation). Start from an existing seed file.

### Hard requirements (enforced by `seednow preflight`)

1. **Schema** — validates against `schemas/grant-record.v1.schema.json` (Draft 2020-12).
2. **`revision_digest`** — run `python3 scripts/refresh_digests.py entities` after editing.
3. **Official sources** — `sources[]` has at least one official URL (HTTPS) and
   `verified_at_utc`. For community PRs, re-verify the official page and set
   `verified_at_utc` within the last **7 days** (`seednow preflight entities --max-age-days 7`).
4. **No affiliate / referral links** — `ref=`, `via=`, `aff`, `utm_medium=affiliate`,
   URL shorteners (`bit.ly` etc.) are rejected.
5. **No PII** — 담당자 성명·휴대폰·이메일·주민번호 금지. `compliance.pii_stripped: true`.
6. **No attachments** — never attach or copy source binaries; `attachments_meta[]` holds only
   `{filename, url, robots_allowed, parse_status}`. If robots.txt disallows a path, set
   `robots_allowed: false` and `parse_status: skipped_robots_disallowed`.
7. **Tombstones** — records matching `entities/tombstones_permanent.yaml` (canonical id, notice
   number, or title alias) cannot be re-added. A maintainer must remove/amend the tombstone with
   an official source.
8. **Structured eligibility** — fill `target_nationality` (내국인/외국인/법인), and both
   `eligibility.disqualifiers[]` and `eligibility.visa_requirements[]` (empty arrays allowed when
   not applicable). Each item carries `reason` and an https `source_url`.
9. **No secrets / private hosts** — `seednow leakcheck .` must report 0 findings.

### Commands

```bash
python3 -m pip install -e ".[dev]"
python3 scripts/refresh_digests.py entities
seednow preflight entities --now 2026-12-30T00:00:00Z --max-age-days 7
seednow validate --entities entities
seednow build --entities entities --out dist
python3 -m pytest -q
seednow leakcheck .
```

## 3. Code contributions

- Keep the Python package dependency-light (`PyYAML`, `jsonschema` only; tests use `pytest`).
- Every new behaviour needs an offline unit test under `tests/`.
- Determinism matters: builds must produce byte-identical artifacts for the same `--now`.
- Never log API keys (`serviceKey`, `crtfcKey`) — adapters must strip them from messages.

## 4. Reporting data errors

Open an issue with the `data-correction` template: include the `canonical_id`, the official
source URL, and what changed (deadline, eligibility, disqualifier, visa requirement, closure).
