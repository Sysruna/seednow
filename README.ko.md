<p align="center"><img src="assets/banner.svg" alt="SeedNow banner" width="100%"></p>

<p align="center"><a href="README.md">English</a> | <strong>한국어</strong> · <a href="https://www.sysruna.com/oss/seednow?lang=ko">포털 페이지</a> · <a href="llms.txt">llms.txt</a></p>

# 🌱 SeedNow

**국내외 창업지원·크레딧·액셀러레이터·비자 정보를 한곳에 모아, 마감·중단된 공고를 자동으로 걸러 내는 오픈소스 Active-Only 로우데이터 플랫폼.**

Clean-room open-source startup grants, credits, accelerators & visas aggregator — with **Active-Only pruning**, **Fail-Closed Retention**, structured **nationality / disqualifier / visa** requirements, **Zero-API-Key MCP** access, and a dual licence (**Apache-2.0 code / CC BY 4.0 data**).

- 저장소: <https://github.com/Sysruna/seednow>
- 데이터 라이선스: **CC BY 4.0** ([DATA-LICENSE.md](DATA-LICENSE.md)) · 코드 라이선스: **Apache-2.0** ([LICENSE](LICENSE))
- 모든 수집은 **클린룸 구현**이며, 타 프로젝트의 코드를 복사하지 않습니다. 외부 API 키는 커밋하지 않습니다.

---

## 1. 무엇을 해 주나요?

| 문제 | SeedNow의 처리 |
| --- | --- |
| 마감된 공고가 검색 결과에 계속 남는다 | 7단계 상태 머신 + **Active-Only** 피드: `expired`, `closed_early`, `paused_or_discontinued`는 `active_*` 피드에서 즉시 제외하고 `tombstones.jsonl`에 기록 |
| API 오류·빈 응답 한 번에 데이터가 사라진다 | **Fail-Closed Retention**: 오류/빈 응답/부분 수집은 기존 유효 레코드를 절대 삭제하지 않음 |
| 같은 공고가 여러 포털에 중복 게시된다 | 3단계 결정론적 중복 제거(공고번호·정규화 URL → 기관+마감±1일+제목 Jaccard → Primary Authority) |
| 담당자 개인정보·제휴 링크가 섞인다 | PII 자동 마스킹(`pii_stripped: true`), 제휴·추천인 링크(`ref=`, `via=`, `utm_medium=affiliate` 등) 차단 |
| 내국인/외국인/법인 자격, 결격사유, 비자 요건이 따로 논다 | `target_nationality`, `eligibility.disqualifiers[]`, `eligibility.visa_requirements[]` 정형 필드로 로우데이터에 그대로 보존 |
| AI 에이전트가 API 키 없이 조회해야 한다 | GitHub Releases + SQLite(FTS5) 정적 배포 + 읽기 전용 MCP 서버(`seednow-mcp`, Zero-API-Key, No-Internal-LLM) |

---

## 2. 5계층 수집 전략

| Layer | 대상 | 수집 방식 |
| --- | --- | --- |
| `L1_GOV_API` | K-Startup(data.go.kr `15125364`), 기업마당(`bizinfoApi.do`), 보조금24(`15113968`) · 글로벌 무키 API: 미국 Grants.gov(`search2`/`fetchOpportunity`), EU Funding & Tenders Search API(`SEDIA`) | 공식 API 우선 + 웹 폴백. 키는 CI Secrets / 호스트 `.env`에만(Grants.gov·EU SEDIA는 키 불필요) |
| `L2_RD_AGENCY_PUBCORP` | IRIS·SMETECH·NIPA·KOCCA 등 공공기관 | 공식 소스 기반 확장 예정 (Phase 2) |
| `L3_REGIONAL_LOCAL` | 지자체·지역 창업지원 | 지역 포털 RSS·오픈API 예정 (Phase 2) |
| `L4_PRIVATE_OPERATOR` | 국내 민간 오픈이노베이션·액셀러레이터 (`entities/kr-oi/`) | 수동 큐레이션 YAML + 변경 감지 Issue |
| `L5_GLOBAL_MANUAL` | 글로벌 크레딧·액셀러레이터·비자 (`entities/global/`) | Canonical YAML + 주간 자동 검증 |

### 초기 수록 예시 (2026-12-30 검증)
- **글로벌 크레딧**: NVIDIA Inception, AWS Activate, Cloudflare for Startups, Microsoft for Startups Founders Hub, Google for Startups Cloud Program, Notion for Startups
- **글로벌 액셀러레이터**: Y Combinator Spring 2027, Techstars, 500 Global Flagship, MassChallenge, Entrepreneur First, Plug and Play, K-Startup Grand Challenge 2027(예정)
- **비자**: 일본 Startup Visa(3,000만 엔 신기준·JLPT 등 요건 구조화), 스타트업 코리아 특별비자 **D-8-4(S)** / **D-8-4** / **D-10-2** / OASIS 경로, 싱가포르 EntrePass
- **국내 오픈이노베이션**: NAVER D2SF, Antler Korea
- **영구 차단 목록(예시)**: 캐나다 Start-Up Visa(2026-06-30 중단), 2027 중기부 예비창업패키지(통합공고 제외), NLnet NGI Zero Commons Fund(2026-06-01 종료)

---

## 3. 데이터 모델 (`schemas/grant-record.v1.schema.json`)

JSON Schema **Draft 2020-12** 기반 Canonical 레코드. 핵심 필드:

| 필드 | 설명 |
| --- | --- |
| `canonical_id` / `revision_digest` | 영구 고유 ID(kebab-case), 정규화 JSON의 `sha256` 다이제스트 |
| `layer`, `country_scope` | 수집 계층, ISO 국가코드(`KR`, `JP`, `GLOBAL`, `MULTI` …) |
| `target_nationality` | **신청 주체 국적/자격**: `kr_citizen`(내국인), `foreign_national`(외국인 개인), `kr_entity`(국내 법인·사업자), `foreign_entity`(해외 법인), `kr_resident`(국내 거주자), `any` — 단일값 또는 배열 |
| `status` | 7단계: `upcoming`, `open`, `closing_soon`, `rolling`, `closed_early`, `expired`, `paused_or_discontinued` |
| `audience_role` | `founder_company`, `individual_founder`, `researcher_team`, `student_team`, `nonprofit_org`, `operating_agency`(운영기관 공고 → `active_operators.jsonl`로 분리) |
| `funding_nature` | `grant`, `voucher_grant`, `subsidy`, `credit`, `equity_investment`, `loan`, `accelerator_program`, `visa_program`, `in_kind`, `prize`, `other` |
| `repayable`, `equity_required` | 상환 여부, 지분 요구 여부 |
| `schedule` | `open_at_utc`, `deadline_at_utc`, `deadline_raw`, `deadline_tz`, `is_rolling`, `early_close_risk` |
| `support_terms` | 한도(`max_amount_krw`, `max_amount_currency`), 자부담률(`self_funding_ratio_pct`), 요약 |
| `eligibility.disqualifiers[]` | **결격사유 정형 배열**: `{code, reason, source_url}`. 코드 예: `tax_delinquency`(국세·지방세 체납), `credit_default`(신용불량·채무불이행), `duplicate_grant_same_year`(동일 연도 중복수혜), `prior_recipient`(기선정 이력), `excluded_industry`(사행성·부동산 등 제외 업종), `closed_or_suspended`(휴·폐업), `age_or_stage_mismatch`(연령·업력), `missing_local_entity`(현지 법인 미설립), `visa_status_mismatch`, `language_requirement_not_met`, `capital_below_threshold`, `criminal_or_sanction_history`, `other` |
| `eligibility.visa_requirements[]` | **비자·체류자격 요건**: `{visa_or_status, requirement, reason, source_url}` (D-8-4(S), D-8-4, D-10-2, OASIS, 特定活動 44호, 経営・管理 3,000만 엔 등) |
| `critical_caveats[]` | 자격·자부담·중복수혜 등 신청 전 함정 |
| `attachments_meta[]` | 첨부는 **딥링크 메타데이터만**(`filename`, `url`, `robots_allowed`, `parse_status`) — 원본 바이너리 재배포 금지 |
| `compliance` | `license_kogl`, `pii_stripped: true`, `verified_at_utc`, `apply_url`, `authority_verified`, `robots_allowed` |
| `sources[]` | 공식 출처 `{url, kind, verified_at_utc}` — 최소 1개, HTTPS 필수 |
| `merged_sources[]`, `coverage_status` | 중복 병합된 타 포털 URL, 수집 커버리지 증명(`complete`/`partial`/`stale_unverified`/`manual_check`) |

---

## 4. Active-Only 수명주기 & Fail-Closed Retention

```
upcoming ─▶ open ─▶ closing_soon ─▶ expired
                  └▶ closed_early
rolling (마감 없음)
paused_or_discontinued  ← 영구 tombstone (커뮤니티 PR로 재등록 불가)
```

- `closing_soon`: 마감 **D-7 이내** 자동 승격.
- `active_founders.jsonl` 에는 `open` / `closing_soon` / `rolling` 만 포함.
- `upcoming_watchlist.jsonl` 에는 `upcoming` 만 포함.
- `active_operators.jsonl` 에는 `audience_role: operating_agency` 만 분리(창업자 피드에서 제외).
- `tombstones.jsonl` 에는 종료·중단·만료 레코드 + `entities/tombstones_permanent.yaml` 영구 차단 목록.
- **삭제가 허용되는 3가지 조건**: ① 명시적 `deadline_at_utc` 경과, ② 어댑터가 `coverage_status: complete`로 전수 수집을 증명한 상태에서 목록에서 사라짐, ③ 개발·완료 시점 패치가 명시적 조기마감/종료를 반환. 오류·빈 응답·부분 수집은 기존 데이터를 보존합니다.
- `verified_at_utc`가 **14일**을 넘으면 `coverage_status: stale_unverified`로 격리해 신규 피드에서 제외합니다.

---

## 5. 빠른 시작

```bash
git clone https://github.com/Sysruna/seednow.git && cd seednow
python3 -m pip install -e ".[dev]"

# 검증 · 빌드 · 테스트 (오프라인에서 전부 동작)
seednow validate --entities entities
seednow preflight entities --now 2026-12-30T00:00:00Z --max-age-days 7
seednow build --entities entities --out dist --now 2026-12-30T00:00:00Z
python3 -m pytest -q
seednow leakcheck .

# 정적 검색/상태 뷰 + API 서버
seednow serve --data-dir dist --host 127.0.0.1 --port 8080
curl localhost:8080/health
```

### 빌드 산출물 (`dist/`)
- `active_founders.jsonl` · `active_operators.jsonl` · `upcoming_watchlist.jsonl` · `tombstones.jsonl`
- `manifest.json` (건수·파일 sha256·라이선스)
- `grants_active.sqlite` (FTS5 전문 검색 + `grants` 테이블)
- `active.json` (집계 피드) · `feeds/active.xml` (RSS 2.0) · `feeds/deadlines.ics` (iCal)

---

## 6. MCP (Zero-API-Key · No-Internal-LLM)

```bash
seednow build --out dist
SEEDNOW_DATA_DIR=dist seednow-mcp
```

| 도구 | 기능 |
| --- | --- |
| `search_active_grants` | 활성 공고만 검색. `stage`, `region`, `funding_nature`, `domain`, `include_global`, `max_days_left`, **`nationality`**(내·외국인/법인), **`exclude_disqualifiers`**(결격사유 코드 필터) 지원 |
| `get_grant_detail` | `merged_sources`, `apply_url`, `critical_caveats`, `verified_at_utc`, `attachments_meta`, `target_nationality`, `disqualifiers`, `visa_requirements` 반환 |
| `check_stacking_and_conflicts` | 규칙 기반 중복·충돌 진단: **국적 불일치(`nationality_mismatch`)**, **결격사유 해당(`disqualifier_hit`)**, 동일 공고번호 중복, 동일 연도 정부사업 중복수혜, 클라우드 크레딧 사다리, 복수 지분 프로그램 경고. `founder_profile: {nationality, disqualifiers[], stage, region}` 지원 |
| `list_upcoming_roadmap` | 아직 열리지 않은 예정 사업 로드맵(월·단계·국적 필터) |
| `verify_not_closed` | `tombstones.jsonl` + 영구 차단 목록 대조로 종료 여부·신선도 확인 |

모든 도구는 결정론적이며 호출 시 API 키가 필요 없고, 내부 LLM을 사용하지 않습니다.

---

## 7. 컴플라이언스 가드레일

- **PII 자동 마스킹**: 주민등록번호·휴대폰·유선전화·이메일·담당자 성명을 저장 전에 자동 마스킹(`compliance.pii_stripped: true`). 담당자 개인정보는 수집하지 않는 것이 원칙.
- **제휴·추천인 링크 차단**: `ref=`, `via=`, `aff`, `utm_medium=affiliate`, 단축 URL(`bit.ly` 등)을 CI 프리플라이트에서 자동 차단.
- **robots.txt 준수**: K-Startup `/afile/*`, 기업마당 `/uploads/`, `/download` 등 첨부 경로는 메타데이터만 기록하고 본문은 내려받지 않습니다(공공누리 제4유형 등 `UNSPECIFIED_FACT_ONLY` 처리).
- **원본 첨부파일 재배포 금지**: 딥링크(`apply_url`)와 `attachments_meta`만 보관.
- **1순위 공식 출처**: `sources[]` 최소 1개는 공식 기관/공식 API 문서여야 하며 `verified_at_utc` 최근 7일(커뮤니티 PR 프리플라이트 기준)을 요구합니다.
- **비밀값 0건**: `.env`·토큰·API 키 커밋 금지, `seednow leakcheck`가 CI에서 검사.

---

## 8. 기여 방법 (커뮤니티 YAML PR)

1. `entities/global/<id>.yaml` 또는 `entities/kr-oi/<id>.yaml`에 레코드 추가.
2. `sources[]`에 공식 URL과 `verified_at_utc`, `apply_url`(HTTPS)을 채우고 `target_nationality`·`disqualifiers[]`·`visa_requirements[]`를 정형화.
3. `python3 scripts/refresh_digests.py entities` 로 `revision_digest` 갱신.
4. `seednow preflight entities --now ... --max-age-days 7` 통과 후 `git commit -s` (DCO 1.1)로 PR.
5. CI가 스키마·프리플라이트·테스트·leakcheck를 자동 검증합니다. 자세한 규칙은 [CONTRIBUTING.md](CONTRIBUTING.md).

---

## 9. 컨테이너 & 자체 호스팅

```bash
docker build -t sysruna-seednow:latest .
docker run --rm -p 8080:8080 sysruna-seednow:latest
# 또는
docker compose -f docker-compose.example.yml up -d
```

- 이미지 빌드 시 `seednow build`로 정적 산출물을 만들고 `seednow serve`(Python 표준 라이브러리 HTTP 서버)로 서빙합니다.
- 엔드포인트: `/health`, `/v1/active.json`, `/v1/feeds/active.xml`, `/v1/feeds/deadlines.ics`, `/`(상태·검색 뷰)
- 외부 수집은 GitHub Actions(`collect.yml`, cron `17 */6 * * *`)가 수행하고 Releases(`data-latest`)로 배포합니다. `DATA_GO_KR_KEY`/`BIZINFO_API_KEY` Secrets가 없으면 YAML 시드 검증·빌드만 안전하게 실행됩니다.
- **HTTP 응답 캐시**: 공공 API 호출 한도를 아끼기 위해 수집기가 응답을 `.cache/http/`에 캐시합니다(gitignore 대상, `collect.yml`의 `actions/cache@v5`로 실행 간 재사용). 캐시 키는 `serviceKey`/`crtfcKey`를 지운 URL의 `sha256` 해시라 API 키가 파일명·파일 내용·로그에 남지 않습니다. TTL 기본값은 목록 6시간·상세 24시간이며, 만료된 항목은 `If-None-Match`/`If-Modified-Since` 조건부 재검증(HTTP 304면 본문 재다운로드 없음)을 씁니다. `SEEDNOW_CACHE_TTL_LIST`, `SEEDNOW_CACHE_TTL_DETAIL`, `SEEDNOW_CACHE_DIR`로 조정하고 `SEEDNOW_CACHE_DISABLED=1`로 끕니다.

---

## 10. 로드맵

- **Phase 1 (이 저장소, 완료)** — 클린룸 모노레포(Apache-2.0 + CC BY 4.0), Canonical JSON Schema v1, 7단계 Active-Only 엔진 + Fail-Closed Retention, L1(K-Startup·기업마당·보조금24) + L5 YAML 어댑터, G5 글로벌 크레딧·비자 시드(일본 3,000만 엔·D-8-4(S) 등), GitHub Actions 6시간 수집 + Releases, MCP 5도구 골격, 정적 검색/API 서버.
- **Phase 2** — L2(IRIS·SMETECH·NIPA·KOCCA), L3(지자체·지역 대학), L4(국내 OI/액셀러레이터) 어댑터 확장, 2027년 1월 통합공고 세부 공고 자동 반영, `upcoming_watchlist` 자동 승격.
- **Phase 3** — 커뮤니티 PR 자동 프리플라이트 강화(공식 도메인 DNS·HTTPS 검증, authority_verified), GitHub Pages 검색 UI, 영문 병기.

---

## 11. 라이선스 및 출처 표기

- **코드** (`src/`, `schemas/`, `scripts/`, `tests/`, `.github/`, `Dockerfile`): **Apache-2.0** — [LICENSE](LICENSE)
- **데이터** (`entities/`, `dist/`, 릴리스 JSONL/SQLite/RSS/iCal): **CC BY 4.0** — [DATA-LICENSE.md](DATA-LICENSE.md)
- 출처 표기(데이터 이용 시): `SeedNow (Sysruna) — https://github.com/Sysruna/seednow (CC BY 4.0)`
- 개별 공고 원문의 권리는 원 기관(K-Startup, 기업마당, 보조금24, 각 부처·지자체·프로그램 운영사)에 있으며, 본 저장소는 사실 메타데이터와 공식 딥링크만 보관합니다.
- 타 프로젝트에서 코드를 복사하지 않은 클린룸 구현입니다. 구조적 참고 및 감사 표기는 [NOTICE](NOTICE)를 참고하세요.
