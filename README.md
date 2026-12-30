<p align="center"><img src="assets/banner.svg" alt="SeedNow banner" width="100%"></p>

<p align="center"><strong>English</strong> | <a href="README.ko.md">한국어</a> · <a href="https://www.sysruna.com/oss/seednow">Portal Page</a> · <a href="llms.txt">llms.txt</a></p>

# SeedNow

**Clean-room open-source aggregator for global and Korean startup grants, cloud credits, accelerators, and startup visas — with Active-Only pruning, Fail-Closed Retention, and Zero-API-Key MCP access.**

- Repository: <https://github.com/Sysruna/seednow>
- Portal (EN default / KO toggle): <https://www.sysruna.com/oss/seednow>
- Dual License: **Apache-2.0** code ([LICENSE](LICENSE)) · **CC BY 4.0** data ([DATA-LICENSE.md](DATA-LICENSE.md))
- Clean-room implementation: no external API keys committed, no affiliate links, automated PII stripping.

---

## Why SeedNow?

| Problem | How SeedNow Solves It |
| --- | --- |
| Expired programs linger in search results | 7-stage lifecycle + **Active-Only** feeds (`expired`, `closed_early`, `paused_or_discontinued` immediately excluded and archived in `tombstones.jsonl`) |
| One API error wipes valid records | **Fail-Closed Retention**: upstream errors, empty payloads, or partial fetches never delete existing valid records |
| Duplicate listings across portals | 3-stage deterministic deduplication (ID/canonical URL → agency + deadline ±1d + title Jaccard → primary authority) |
| Personal contact info & affiliate URLs leak | Automatic PII masking (`pii_stripped: true`) and affiliate/shortener URL blocking in CI preflight |
| Nationality, disqualifiers, and visa rules are unstructured | First-class fields: `target_nationality`, `eligibility.disqualifiers[]`, `eligibility.visa_requirements[]` |
| AI agents need keyless read-only access | Static GitHub Releases (`data-latest`) + SQLite FTS5 + zero-API-key MCP server (`seednow-mcp`, no internal LLM) |

---

## 5-Layer Collection Architecture

| Layer | Scope | Strategy |
| --- | --- | --- |
| `L1_GOV_API` | Korea public APIs: K-Startup (`15125364`), Bizinfo (`bizinfoApi.do`), Gov24 (`15113968`) · Global keyless APIs: U.S. Grants.gov (`search2`/`fetchOpportunity`), EU Funding & Tenders Search API (`SEDIA`) | Official API first + web fallback; keys live only in CI Secrets / host `.env` (Grants.gov & EU SEDIA need no key) |
| `L2_RD_AGENCY_PUBCORP` | Public R&D agencies (IRIS, SMETECH, NIPA, KOCCA) | Planned (Phase 2) |
| `L3_REGIONAL_LOCAL` | Municipal & regional startup portals | Planned (Phase 2) |
| `L4_PRIVATE_OPERATOR` | Korean private open-innovation & accelerators (`entities/kr-oi/`) | Curated YAML + change-detection Issues |
| `L5_GLOBAL_MANUAL` | Global credits, accelerators & startup visas (`entities/global/`) | Canonical YAML + weekly automated validation |

### Seed Highlights (verified 2026-12-30)
- **Global Credits**: NVIDIA Inception, AWS Activate, Cloudflare for Startups, Microsoft for Startups Founders Hub, Google for Startups Cloud Program, Notion for Startups
- **Accelerators**: Y Combinator Spring 2027, Techstars, 500 Global Flagship, MassChallenge, Entrepreneur First, Plug and Play, K-Startup Grand Challenge 2027 (upcoming)
- **Startup Visas**: Japan Startup Visa (30M JPY rule & JLPT requirements structured), Startup Korea Special Visa (**D-8-4(S)** / **D-8-4** / **D-10-2** / OASIS), Singapore EntrePass
- **Korea Open Innovation**: NAVER D2SF, Antler Korea
- **Permanent Tombstones**: Discontinued programs (e.g., Canada Start-Up Visa halted 2026-06-30) blocked from community re-submission

---

## Active-Only Lifecycle & Fail-Closed Retention

```text
upcoming -> open -> closing_soon -> expired
                 -> closed_early
rolling (no deadline)
paused_or_discontinued  (permanent tombstone)
```

- `closing_soon`: auto-promoted within **D-7** of `deadline_at_utc`.
- `active_founders.jsonl`: strictly `open` / `closing_soon` / `rolling`.
- `upcoming_watchlist.jsonl`: `upcoming` only.
- `active_operators.jsonl`: `audience_role: operating_agency` isolated from founder feeds.
- `tombstones.jsonl`: expired, closed, and permanently discontinued entries (`entities/tombstones_permanent.yaml`).
- Records older than **14 days** without re-verification are quarantined as `coverage_status: stale_unverified`.

---

## Quick Start

```bash
git clone https://github.com/Sysruna/seednow.git && cd seednow
python3 -m pip install -e ".[dev]"

# Validate, build, test, and leak-check (100% offline)
seednow validate --entities entities
seednow preflight entities --now 2026-12-30T00:00:00Z --max-age-days 7
seednow build --entities entities --out dist --now 2026-12-30T00:00:00Z
python3 -m pytest -q
seednow leakcheck .

# Bilingual HTTP search/status UI (English default, EN / 한국어 toggle) + API
seednow serve --data-dir dist --host 127.0.0.1 --port 8080
curl -fsS http://127.0.0.1:8080/health
```

### Build Outputs (`dist/`)
- `active_founders.jsonl`, `active_operators.jsonl`, `upcoming_watchlist.jsonl`, `tombstones.jsonl`
- `manifest.json` (counts, SHA-256 digests, licenses)
- `grants_active.sqlite` (FTS5 full-text index + `grants` table)
- `active.json`, `feeds/active.xml` (RSS 2.0), `feeds/deadlines.ics` (iCal)

---

## MCP Tools (Zero-API-Key · No-Internal-LLM)

```bash
seednow build --out dist
SEEDNOW_DATA_DIR=dist seednow-mcp
```

| Tool | Purpose |
| --- | --- |
| `search_active_grants` | Active-only search with `stage`, `region`, `funding_nature`, `domain`, `include_global`, `max_days_left`, `nationality`, `exclude_disqualifiers` |
| `get_grant_detail` | Full record detail (`merged_sources`, `apply_url`, `critical_caveats`, `verified_at_utc`, `target_nationality`, `disqualifiers`, `visa_requirements`) |
| `check_stacking_and_conflicts` | Deterministic rule check for `nationality_mismatch`, `disqualifier_hit`, duplicate program IDs, credit ladders, and equity-program overlaps |
| `list_upcoming_roadmap` | Upcoming opportunities filtered by month, stage, and nationality |
| `verify_not_closed` | Cross-check against `tombstones.jsonl` and permanent blocklist |

---

## Self-Hosting (Docker)

```bash
docker build -t sysruna-seednow:latest .
docker run --rm -p 8080:8080 sysruna-seednow:latest
# or
docker compose -f docker-compose.example.yml up -d
```

Endpoints: `/health`, `/v1/active.json`, `/v1/feeds/active.xml`, `/v1/feeds/deadlines.ics`, `/` (bilingual EN/KO UI).

**HTTP response cache**: the collector caches public-API responses under `.cache/http/` (gitignored, restored across runs by `actions/cache@v4` in `collect.yml`) to save API call quota. Keys are `sha256` hashes of the URL with `serviceKey`/`crtfcKey` redacted, so API keys never appear in cache file names, file contents or logs. TTL defaults: list endpoints 6 h, detail endpoints 24 h, with `If-None-Match` / `If-Modified-Since` revalidation on stale entries. Tune with `SEEDNOW_CACHE_TTL_LIST`, `SEEDNOW_CACHE_TTL_DETAIL`, `SEEDNOW_CACHE_DIR`, or disable with `SEEDNOW_CACHE_DISABLED=1`.

---

## Contributing & License

1. Add or update YAML under `entities/global/` or `entities/kr-oi/`.
2. Refresh digests: `python3 scripts/refresh_digests.py entities`.
3. Run `seednow preflight`, `pytest`, and `seednow leakcheck .`.
4. Commit with DCO (`git commit -s`). See [CONTRIBUTING.md](CONTRIBUTING.md).

- **Code** (`src/`, `schemas/`, `scripts/`, `tests/`, `.github/`, `Dockerfile`): **Apache-2.0** ([LICENSE](LICENSE))
- **Data** (`entities/`, `dist/`, Release JSONL/SQLite/RSS/iCal): **CC BY 4.0** ([DATA-LICENSE.md](DATA-LICENSE.md))
- Attribution: `SeedNow (Sysruna) — https://github.com/Sysruna/seednow (CC BY 4.0)`

<!-- sysruna-ecosystem-v022 -->
## Sysruna Agent-Native Control Plane (31 Modular Repositories)

Every module in the **[Sysruna](https://github.com/Sysruna)** ecosystem is **100% standalone**, vendor-neutral, licensed under **Apache-2.0**, and shares **byte-pinned `v0.2.2` Draft 2020-12 JSON Schema contracts**, **RFC 9457 Problem Details**, and **stateless MCP `2026-07-28`**. Compose any subset independently or orchestrate **29 registered downstream services** behind [`Sysruna/ereon`](https://github.com/Sysruna/ereon) (`factscan` incubates Stage-1 inside `siftdex`).

- **Identity & Secrets**: [`ufq-id`](https://github.com/Sysruna/ufq-id) · [`safedok`](https://github.com/Sysruna/safedok) · [`sigpass`](https://github.com/Sysruna/sigpass)
- **Governance, Evaluation, Grants & Discovery**: [`rolemd`](https://github.com/Sysruna/rolemd) · [`vestmd`](https://github.com/Sysruna/vestmd) · [`agentapis`](https://github.com/Sysruna/agentapis) · [`toolskim`](https://github.com/Sysruna/toolskim) · [`gorigate`](https://github.com/Sysruna/gorigate) · [`spanproof`](https://github.com/Sysruna/spanproof) · [`seednow`](https://github.com/Sysruna/seednow) · [`factscan`](https://github.com/Sysruna/factscan)
- **Memory, Kinship & Routing**: [`memseal`](https://github.com/Sysruna/memseal) · [`wayve`](https://github.com/Sysruna/wayve) · [`fromfive`](https://github.com/Sysruna/fromfive) · [`folkdex`](https://github.com/Sysruna/folkdex)
- **Execution, Browser, Voice, KVM, Spatial & Alerts**: [`kaged`](https://github.com/Sysruna/kaged) · [`leowser`](https://github.com/Sysruna/leowser) · [`clearsip`](https://github.com/Sysruna/clearsip) · [`knokup`](https://github.com/Sysruna/knokup) · [`brefin`](https://github.com/Sysruna/brefin) · [`cellvane`](https://github.com/Sysruna/cellvane) · [`siftdex`](https://github.com/Sysruna/siftdex) · [`keyhelm`](https://github.com/Sysruna/keyhelm) · [`tiltmo`](https://github.com/Sysruna/tiltmo)
- **Orchestration, Stage, Intents, Intake & Settlement**: [`ereon`](https://github.com/Sysruna/ereon) · [`syncdok`](https://github.com/Sysruna/syncdok) · [`relaypad`](https://github.com/Sysruna/relaypad) · [`vroker`](https://github.com/Sysruna/vroker) · [`mimeroom`](https://github.com/Sysruna/mimeroom) · [`podtap`](https://github.com/Sysruna/podtap) · [`askbay`](https://github.com/Sysruna/askbay)

Indexes: [Portal (`www.sysruna.com/oss`)](https://www.sysruna.com/oss) · [Org Profile](https://github.com/Sysruna) · [OSS Benchmarks](https://github.com/Sysruna/.github/blob/main/docs/OSS_BENCHMARKS.md) · [`llms.txt`](https://www.sysruna.com/llms.txt) · [`llms-full.txt`](https://www.sysruna.com/llms-full.txt)
<!-- /sysruna-ecosystem-v022 -->
