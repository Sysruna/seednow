# Security Policy

[![OpenSSF Scorecard](https://api.securityscorecards.dev/projects/github.com/Sysruna/seednow/badge)](https://securityscorecards.dev/viewer/?uri=github.com/Sysruna/seednow)

## Reporting a vulnerability

Please report security issues privately via GitHub Security Advisories on
`Sysruna/seednow` (Security → Report a vulnerability) or by e-mail to **space@sysruna.com**.
Do not open a public issue for a secret leak or exploit.

## Secrets

- This repository contains **zero secrets**. API keys (`DATA_GO_KR_KEY`, `BIZINFO_API_KEY`)
  live only in GitHub Actions Secrets / host `.env` files.
- If you find a committed secret or private host address, report it immediately; CI runs
  `seednow leakcheck .` on every push and pull request.
- Never paste real keys into issues, pull requests, YAML records or test fixtures.

## Data integrity

- External URLs in records must be `https://`; affiliate/referral links are rejected.
- `attachments_meta[]` stores deep links only — never upload or commit source attachments.
- The MCP server (`seednow-mcp`) and HTTP server (`seednow serve`) are read-only.

## Supported versions

`0.1.x` (Phase 1 MVP) is the current line.
