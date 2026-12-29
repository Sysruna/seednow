## Summary

<!-- What does this PR add or change: YAML records, schema, adapter, docs, CI? One concern per PR. -->

## Checklist

- [ ] All commits are signed off for DCO (`git commit -s` / `Signed-off-by:`)
- [ ] `python3 scripts/refresh_digests.py entities` was run (if YAML changed)
- [ ] `seednow preflight entities --max-age-days 7` passes (official URLs re-verified within 7 days)
- [ ] `seednow validate --entities entities` passes
- [ ] `seednow build --entities entities --out dist` succeeds
- [ ] `python3 -m pytest -q` passes
- [ ] `seednow leakcheck .` reports 0 findings
- [ ] Every `sources[].url` / `compliance.apply_url` is `https://` and an official source
- [ ] No affiliate/referral links (`ref=`, `via=`, `utm_medium=affiliate`, shorteners)
- [ ] No personal data (담당자 성명·휴대폰·이메일·주민번호); `compliance.pii_stripped: true`
- [ ] No attachment binaries; `attachments_meta[]` is deep-link metadata only and `robots_allowed` is accurate
- [ ] `target_nationality` and `eligibility.disqualifiers[]` / `visa_requirements[]` are filled (with `reason` + `source_url`)
- [ ] No record matches `entities/tombstones_permanent.yaml` (or a maintainer amended the tombstone)

## AI Disclosure & Human Verification Attestation

- [ ] AI tools were used to draft this PR (leave unchecked if fully human-written)
- [ ] **Human Verification Attestation**: I opened the official source URL(s) on the date recorded in `verified_at_utc` and confirmed the deadline, eligibility, disqualifiers and visa requirements.
