# Changelog

All notable changes to **`Sysruna/seednow`** are documented in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and Semantic Versioning.

## [3.2.1] - 2026-12-30
### Fixed
- Prevented 19px horizontal overflow on `.selects` dropdowns in `360px` mobile viewports with `large-mode` enabled.

## [3.2.0] - 2026-12-30
### Added
- Bilingual EN/KO interface toggle, large-text accessibility toggle, inline SVG country flags, and submission-format badges.

## [3.2.1] - 2026-12-30
### Added
- 7-stage Active-Only lifecycle & Fail-Closed Retention (errors never wipe valid records)
- Structured nationality, disqualifier, and startup-visa fields (D-8-4(S), Japan Startup Visa, global cloud credits)
- Zero-API-Key read-only MCP server (5 tools), SQLite FTS5, JSONL, RSS 2.0 & iCal feeds
- Automated PII masking, affiliate-link blocking, and bilingual English (default) / Korean toggle
- Byte-pinned `v0.2.2` shared contracts (`schemas/contracts/contracts.lock.json`) and CI conformance checks.
- Machine-readable AI discovery files (`AGENTS.md`, `llms.txt`, `llms-full.txt`, `CITATION.cff`, and `README.ko.md`).
- Automated supply-chain hardening (`.github/dependabot.yml` and pinned OpenSSF Scorecard workflow).
