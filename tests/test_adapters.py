from __future__ import annotations

import copy
import json
from datetime import datetime, timezone

import pytest

from seednow.adapters import l1_bizinfo, l1_eu_funding, l1_gov24, l1_grantsgov, l1_kstartup, l5_yaml
from seednow.compliance import pii_violations
from seednow.schema import validate_record

NOW = datetime(2026, 12, 30, 0, 0, 0, tzinfo=timezone.utc)


def _kstartup_payload():
    return {
        "response": {
            "body": {
                "items": [
                    {
                        "pbancSn": "20260101",
                        "pbancNm": "2027년 창업도약패키지 (국세·지방세 체납자 제외)",
                        "pbancInstNm": "중소벤처기업부",
                        "operInstNm": "창업진흥원",
                        "aplyBgngDt": "2026-12-21 09:00:00",
                        "aplyEndDt": "2027-01-08 18:00:00",
                        "detlUrl": "www.k-startup.go.kr/web/contents/bizpbanc-detail.do?pbancSn=20260101",
                        "pbancCn": "4차 산업혁명 분야 창업기업 사업화 자금 지원. 담당자: 홍길동 010-1234-5678",
                        "bizClsfNm": "AI",
                    },
                    {
                        "pbancSn": "20260102",
                        "pbancNm": "2027년 상시 창업 멘토링",
                        "pbancInstNm": "창업진흥원",
                        "aplyBgngDt": "",
                        "aplyEndDt": "상시",
                        "detlUrl": "https://www.k-startup.go.kr/x/2",
                    },
                ]
            }
        }
    }


def test_kstartup_v02_ok_and_utc_deadline(monkeypatch):
    def fetcher(url, timeout=20):
        if "Service02" in url:
            return 200, json.dumps(_kstartup_payload(), ensure_ascii=False)
        raise AssertionError("must not fall back when v02 works")

    res = l1_kstartup.fetch(now=NOW, fetcher=fetcher, key="TEST_KEY_123")
    assert res.coverage_status == "complete"
    assert len(res.records) == 2
    first = res.records[0]
    assert validate_record(first) == []
    assert first["layer"] == "L1_GOV_API"
    assert first["canonical_id"] == "kr-kstartup-20260101"
    assert first["schedule"]["deadline_at_utc"] == "2027-01-08T09:00:00Z"
    assert first["schedule"]["open_at_utc"] == "2026-12-21T00:00:00Z"
    assert first["compliance"]["apply_url"].startswith("https://")
    # PII masked by sanitize inside make_record
    assert "010-1234-5678" not in json.dumps(first, ensure_ascii=False)
    assert "[PHONE]" in json.dumps(first, ensure_ascii=False)
    assert pii_violations(first) == []
    # disqualifier keyword inference
    codes = {d["code"] for d in first["eligibility"]["disqualifiers"]}
    assert "tax_delinquency" in codes
    # rolling second record
    second = res.records[1]
    assert second["schedule"]["is_rolling"] is True
    assert second["schedule"]["deadline_at_utc"] is None
    # key never echoed
    assert "TEST_KEY_123" not in json.dumps(res.summary(), ensure_ascii=False)
    assert "TEST_KEY_123" not in str(res.attempts)


def test_kstartup_fallback_chain_v02_fail_v01_ok():
    calls = []

    def fetcher(url, timeout=20):
        calls.append(url.split("?")[0])
        if "Service02" in url:
            return 500, ""
        if "Service01" in url:
            return 200, json.dumps(_kstartup_payload(), ensure_ascii=False)
        raise AssertionError("should stop at v01")

    res = l1_kstartup.fetch(now=NOW, fetcher=fetcher, key="K")
    assert res.coverage_status == "complete"
    assert any("kisedKstartupService02: http 500" in a for a in res.attempts)
    assert any("kisedKstartupService01: ok" in a for a in res.attempts)
    assert len(res.records) == 2


def test_kstartup_web_fallback_partial():
    html = """
    <ul>
      <li><a href="/web/contents/bizpbanc-detail.do?pbancSn=999">2027년 웹 공고 예시 사업 모집</a></li>
    </ul>
    """

    def fetcher(url, timeout=20):
        if "apis.data.go.kr" in url:
            return 503, ""
        return 200, html

    res = l1_kstartup.fetch(now=NOW, fetcher=fetcher, key="K")
    assert res.coverage_status == "partial"
    assert len(res.records) == 1
    rec = res.records[0]
    assert rec["coverage_status"] == "manual_check"
    assert rec["canonical_id"] == "kr-kstartup-web-999"
    assert validate_record(rec) == []


def test_kstartup_all_failed_and_missing_key(monkeypatch):
    monkeypatch.delenv("DATA_GO_KR_KEY", raising=False)
    res = l1_kstartup.fetch(now=NOW, fetcher=lambda u, t=20: (500, ""))
    assert res.coverage_status == "failed"
    assert "missing_key" in res.message
    assert res.records == []

    res2 = l1_kstartup.fetch(now=NOW, fetcher=lambda u, t=20: (500, ""), key="K")
    assert res2.coverage_status == "failed"
    assert len(res2.attempts) >= 3


def test_bizinfo_parse_and_operator_routing():
    payload = {
        "items": [
            {
                "pblancId": "PBLN_000001",
                "pblancNm": "2027년 창업중심대학 운영기관 모집 공고",
                "jrsdInsttNm": "중소벤처기업부",
                "excInsttNm": "창업진흥원",
                "reqstBeginEndDe": "2026-12-21 ~ 2027-01-08",
                "pblancUrl": "www.bizinfo.go.kr/web/lay1/bbs/S1T122C128/AS/74/1.do",
                "hashtags": "#창업 #운영기관",
                "pblancCn": "운영기관 모집",
            },
            {
                "pblancId": "PBLN_000002",
                "pblancNm": "2027년 AI 스타트업 지원사업",
                "jrsdInsttNm": "과학기술정보통신부",
                "reqstBeginEndDe": "상시",
                "pblancUrl": "https://www.bizinfo.go.kr/web/2.do",
            },
        ]
    }
    res = l1_bizinfo.fetch(now=NOW, fetcher=lambda u, t=20: (200, json.dumps(payload, ensure_ascii=False)), key="BIZKEY")
    assert res.coverage_status == "complete"
    first, second = res.records
    assert first["audience_role"] == "operating_agency"
    assert second["audience_role"] == "founder_company"
    assert first["schedule"]["open_at_utc"] == "2026-12-21T00:00:00Z" or first["schedule"]["open_at_utc"] == "2026-12-20T15:00:00Z"
    assert first["schedule"]["deadline_at_utc"] == "2027-01-08T09:00:00Z"
    assert second["schedule"]["is_rolling"] is True
    assert validate_record(first) == [] and validate_record(second) == []
    assert "BIZKEY" not in json.dumps(res.summary(), ensure_ascii=False)


def test_gov24_parse_masks_phone_and_pii():
    payload = {
        "data": [
            {
                "서비스ID": "SVC-001",
                "서비스명": "2027 청년 창업 지원금",
                "서비스목적요약": "예비창업자 사업화 자금 지원 (국세 체납 시 제외)",
                "신청기간": "2027-01-01 ~ 2027-01-31",
                "접수기관": "서울특별시",
                "부서명": "창업지원과",
                "전화문의": "02-1234-5678",
                "상세조회URL": "https://www.gov.kr/portal/rcvfvrSvc/dtlEx/SVC-001",
                "서비스분야": "창업, 중소기업",
                "사용자구분": "개인",
            }
        ]
    }
    res = l1_gov24.fetch(now=NOW, fetcher=lambda u, t=20: (200, json.dumps(payload, ensure_ascii=False)), key="GOVKEY")
    assert res.coverage_status == "complete"
    rec = res.records[0]
    assert validate_record(rec) == []
    assert rec["canonical_id"] == "kr-gov24-svc-001"
    assert "[PHONE]" in json.dumps(rec, ensure_ascii=False)
    assert "02-1234-5678" not in json.dumps(rec, ensure_ascii=False)
    assert pii_violations(rec) == []
    assert "tax_delinquency" in {d["code"] for d in rec["eligibility"]["disqualifiers"]}
    assert rec["schedule"]["deadline_at_utc"] == "2027-01-31T09:00:00Z"


def test_l5_yaml_load_and_preflight(root, tmp_path):
    records, errors = l5_yaml.load_entities(root / "entities", now=NOW)
    assert errors == []
    assert len(records) == 18
    report = l5_yaml.preflight(root / "entities", now=NOW, max_age_days=7)
    assert report["ok"] is True
    assert report["files"] == 18

    # age check fails when 'now' is far in the future
    later = datetime(2027, 3, 1, tzinfo=timezone.utc)
    report_old = l5_yaml.preflight(root / "entities", now=later, max_age_days=7)
    assert report_old["ok"] is False
    assert any("older than 7 days" in e for e in report_old["errors"])

    # tampered copy: affiliate link, broken digest, missing source
    bad = copy.deepcopy(records[0])
    bad["canonical_id"] = "bad-affiliate"
    bad["compliance"]["apply_url"] = "https://example.com/apply?ref=spam"
    bad["sources"][0]["url"] = "https://example.com/x?via=y"
    d = tmp_path / "bad.yaml"
    import yaml as _yaml
    d.write_text(_yaml.safe_dump(bad, allow_unicode=True), encoding="utf-8")
    rep = l5_yaml.preflight(d, now=NOW)
    assert rep["ok"] is False
    assert any("affiliate" in e for e in rep["errors"])
    assert any("revision_digest mismatch" in e for e in rep["errors"])


def test_kstartup_real_v02_snake_case_payload():
    payload = {
        "currentCount": 1,
        "matchCount": 1,
        "page": 1,
        "perPage": 100,
        "totalCount": 30803,
        "data": [
            {
                "pbanc_sn": "180035",
                "biz_pbanc_nm": "[글로벌네트워킹] UKF New Year Networking 2027 참여 기업 모집",
                "intg_pbanc_biz_nm": "[글로벌네트워킹] UKF New Year Networking 2027 참여 기업 모집",
                "pbanc_ntrp_nm": "주식회사 유나이티드코리안파운더스",
                "sprv_inst": "민간",
                "pbanc_rcpt_bgng_dt": "20261222",
                "pbanc_rcpt_end_dt": "20270109",
                "detl_pg_url": "https://www.k-startup.go.kr/web/contents/bizpbanc-ongoing.do?schM=view&pbancSn=180035",
                "supt_biz_clsfc": "행사ㆍ네트워크",
                "supt_regin": "전국",
                "biz_enyy": "예비창업자,1년미만,2년미만,3년미만,5년미만,7년미만,10년미만",
                "biz_trgt_age": "만 20세 미만,만 20세 이상 ~ 만 39세 이하,만 40세 이상",
                "rcrt_prgs_yn": "Y",
                "aply_excl_trgt_ctnt": "None",
                "aply_trgt_ctnt": "미국 진출을 준비 중인 한국 스타트업 창업자",
                "support_ctnt": "한미 스타트업 네트워킹 및 연사 세션 참여",
            }
        ],
    }
    recs = l1_kstartup.parse_kstartup_payload(payload, now=NOW)
    assert len(recs) == 1
    r = recs[0]
    assert validate_record(r) == []
    assert r["canonical_id"] == "kr-kstartup-180035"
    assert r["official_notice_no"] == "180035"
    assert r["governing_agency"] == "주식회사 유나이티드코리안파운더스"
    assert r["schedule"]["open_at_utc"] == "2026-12-21T15:00:00Z"
    assert r["schedule"]["deadline_at_utc"] == "2027-01-09T09:00:00Z"
    assert r["status"] == "open"
    assert r["eligibility"]["founder_stages"] == ["pre_seed", "seed", "early_3y", "growth_7y"]
    assert r["eligibility"]["domains"] == ["행사ㆍ네트워크"]
    assert any(c.startswith("업력 조건:") for c in r["critical_caveats"])
    assert "age_or_stage_mismatch" not in {d["code"] for d in r["eligibility"]["disqualifiers"]}
    assert r["compliance"]["apply_url"].startswith("https://www.k-startup.go.kr/")


# ---------------------------------------------------------------------------
# Global keyless adapters — U.S. Grants.gov & EU Funding & Tenders (SEDIA)
# ---------------------------------------------------------------------------


def test_grantsgov_select_parse_and_deadline_mapping():
    hits = [
        {
            "id": "364206",
            "number": "EDA-B2S-2027",
            "title": "FY 2027 Build to Scale Notice of Funding Opportunity",
            "agency": "Economic Development Administration",
            "openDate": "11/20/2026",
            "closeDate": "02/26/2027",
            "oppStatus": "posted",
        },
        {
            "id": "1",
            "number": "OLD-1",
            "title": "2026 Startup Grant (expired)",
            "agency": "Test Agency",
            "openDate": "01/01/2026",
            "closeDate": "01/02/2026",
            "oppStatus": "posted",
        },
        {
            "id": "2",
            "number": "APEX-1",
            "title": "APEX Accelerator-Option Period for Existing Award Recipients",
            "agency": "Test Agency",
            "openDate": "12/01/2026",
            "closeDate": "07/12/2027",
            "oppStatus": "posted",
        },
        {
            "id": "3",
            "number": "CLIN-1",
            "title": "Cancer Prevention Clinical Trials Planning Grant",
            "agency": "Test Agency",
            "openDate": "12/01/2026",
            "closeDate": "10/25/2027",
            "oppStatus": "posted",
        },
    ]
    selected = l1_grantsgov.select_hits(hits, now=NOW)
    assert [h["id"] for h in selected] == ["364206"]

    detail = {
        "synopsis": {
            "synopsisDesc": "<p>Build to Scale strengthens innovation-driven industry. <b>HTML</b> tag test.</p>",
            "awardCeiling": "7000000",
            "responseDateDesc": "The application deadline is 4:59pm Eastern Time on February 26, 2027.",
            "applicantTypes": "[{'id': '12', 'description': 'Nonprofits having a 501(c)(3) status'}, {'id': '04', 'description': 'Special district governments'}]",
            "costSharing": "True",
        }
    }
    rec = l1_grantsgov.parse_opportunity(selected[0], detail, now=NOW)
    assert rec is not None
    assert validate_record(rec) == []
    assert rec["canonical_id"] == "us-grantsgov-eda-b2s-2027"
    assert rec["country_scope"] == "US"
    assert rec["target_nationality"] == ["foreign_entity"]
    assert rec["official_notice_no"] == "EDA-B2S-2027"
    assert rec["compliance"]["apply_url"] == "https://www.grants.gov/search-results-detail/364206"
    assert rec["schedule"]["deadline_at_utc"] == "2027-02-26T21:59:00Z"
    assert rec["schedule"]["open_at_utc"] == "2026-11-20T05:00:00Z"
    assert rec["schedule"]["deadline_tz"] == "America/New_York"
    assert "HTML tag test" in rec["support_terms"]["summary"]
    assert "<p>" not in rec["support_terms"]["summary"]
    codes = {d["code"] for d in rec["eligibility"]["disqualifiers"]}
    assert "missing_local_entity" in codes
    assert "other" in codes  # applicant types exclude small business / for-profit


def test_grantsgov_fetch_complete_and_offline_post_unavailable():
    search_payload = {
        "errorcode": 0,
        "data": {
            "oppHits": [
                {
                    "id": "364255",
                    "number": "26-510",
                    "title": "Small Business Innovation Research / Small Business Technology Transfer Phase I",
                    "agency": "U.S. National Science Foundation",
                    "openDate": "11/12/2026",
                    "closeDate": "03/04/2027",
                    "oppStatus": "posted",
                }
            ]
        },
    }
    detail_payload = {
        "errorcode": 0,
        "data": {
            "synopsis": {
                "synopsisDesc": "SBIR/STTR funding for US small businesses.",
                "responseDateDesc": None,
                "awardCeiling": "none",
                "applicantTypes": "[{'id': '23', 'description': 'Small businesses'}]",
            }
        },
    }
    calls = []

    def fake_post(url, body="", timeout=20, content_type="application/json"):
        calls.append((url, body))
        if url == l1_grantsgov.SEARCH_URL:
            return 200, json.dumps(search_payload)
        if url == l1_grantsgov.DETAIL_URL:
            assert '"opportunityId":364255' in body
            return 200, json.dumps(detail_payload)
        raise AssertionError(url)

    res = l1_grantsgov.fetch(now=NOW, post=fake_post)
    assert res.coverage_status == "complete"
    assert len(res.records) == 1
    rec = res.records[0]
    assert rec["canonical_id"] == "us-grantsgov-26-510"
    # no clock time in responseDateDesc -> 17:00 US Eastern (EST = UTC-5)
    assert rec["schedule"]["deadline_at_utc"] == "2027-03-04T22:00:00Z"
    assert validate_record(rec) == []
    assert len(calls) == len(l1_grantsgov.KEYWORDS) + 1
    assert all(c[0] in (l1_grantsgov.SEARCH_URL, l1_grantsgov.DETAIL_URL) for c in calls)

    # A plain GET-only custom fetcher never triggers network: POST adapter fails closed.
    offline = l1_grantsgov.fetch(now=NOW, fetcher=lambda url, timeout=20: (500, ""))
    assert offline.coverage_status == "failed"
    assert offline.records == []
    assert "post_unavailable" in offline.message


def _eu_meta(identifier, title, deadline, *, call=None, programme="43108390", actions="HORIZON Grant", extra=None):
    meta = {
        "identifier": [identifier],
        "title": [title],
        "callIdentifier": [call or identifier],
        "frameworkProgramme": [programme],
        "status": ["31094502"],
        "deadlineDate": [deadline],
        "startDate": ["2026-10-01T00:00:00.000+0000"],
        "typesOfAction": [actions],
        "callTitle": ["Test Call"],
        "descriptionByte": ["<p>Call for <b>startups</b> &amp; SMEs.</p>"],
        "budgetOverview": [
            json.dumps(
                {
                    "budgetTopicActionMap": {
                        "1": [
                            {
                                "action": f"{identifier} - {actions}",
                                "maxContribution": 2500000,
                                "expectedGrants": 8,
                            }
                        ]
                    }
                }
            )
        ],
        "esST_URL": [f"https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/topic-details/{identifier}"],
        "crossCuttingPriorities": ["AI"],
        "keywords": ["Start-up companies"],
    }
    if extra:
        meta.update(extra)
    return meta


def test_eu_funding_parse_filters_stale_and_maps_deadline_budget():
    payload = {
        "totalResults": 4,
        "results": [
            {
                "metadata": _eu_meta(
                    "HORIZON-EIC-2027-TEST",
                    "EIC Accelerator Test Call",
                    "2027-02-02T00:00:00.000+0000",
                )
            },
            {
                # portal leaves legacy topics flagged open with past deadlines -> must be excluded
                "metadata": _eu_meta("HORIZON-OLD-2021", "Old Open Topic", "2021-09-22T17:00:00.000+0000")
            },
            {
                # other programme (Erasmus) -> excluded
                "metadata": _eu_meta(
                    "ERASMUS-SPORT-2027-X",
                    "Sport Event",
                    "2027-03-01T00:00:00.000+0000",
                    programme="43353764",
                )
            },
            {"metadata": {"title": ["No identifier"]}},
        ],
    }
    recs = l1_eu_funding.parse_eu_payload(payload, now=NOW)
    assert len(recs) == 1
    rec = recs[0]
    assert validate_record(rec) == []
    assert rec["canonical_id"] == "eu-funding-horizon-eic-2027-test"
    assert rec["country_scope"] == "MULTI"
    assert rec["funding_nature"] == "grant"
    assert rec["equity_required"] is False
    # date-only deadline (00:00 UTC) -> 17:00 Brussels (CET = UTC+1) = 16:00Z
    assert rec["schedule"]["deadline_at_utc"] == "2027-02-02T16:00:00Z"
    assert rec["governing_agency"] == "European Commission · Horizon Europe"
    assert rec["support_terms"]["max_amount_currency"] == "EUR"
    assert "2,500,000" in " ".join(rec["critical_caveats"])
    assert rec["compliance"]["apply_url"].startswith(
        "https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/topic-details/HORIZON-EIC-2027-TEST"
    )
    assert "AI" in rec["eligibility"]["domains"]
    assert "missing_local_entity" in {d["code"] for d in rec["eligibility"]["disqualifiers"]}


def test_eu_funding_equity_call_and_fetch_multipart():
    payload = {
        "totalResults": 1,
        "results": [
            {
                "metadata": _eu_meta(
                    "HORIZON-EIC-2027-STEP-EQU",
                    "EIC STEP Scale Up",
                    "2027-05-01T00:00:00.000+0000",
                    actions="HORIZON-EIC-EQU HORIZON EIC Equity Only",
                )
            }
        ],
    }
    seen = {}

    def fake_post(url, body="", timeout=20, content_type="application/json"):
        seen["url"] = url
        seen["body"] = body
        seen["content_type"] = content_type
        return 200, json.dumps(payload)

    res = l1_eu_funding.fetch(now=NOW, post=fake_post)
    assert res.coverage_status == "complete"
    assert len(res.records) == 1
    rec = res.records[0]
    assert rec["funding_nature"] == "equity_investment"
    assert rec["equity_required"] is True
    assert validate_record(rec) == []

    assert "apiKey=SEDIA" in seen["url"]
    assert "pageNumber=1" in seen["url"]
    assert seen["content_type"].startswith("multipart/form-data; boundary=")
    assert 'name="query"' in seen["body"]
    assert "31094502" in seen["body"]  # Open for submission
    assert "deadlineDate" in seen["body"]
    assert '"languages"' in seen["body"]

    offline = l1_eu_funding.fetch(now=NOW, fetcher=lambda url, timeout=20: (500, ""))
    assert offline.coverage_status == "failed"
    assert "post_unavailable" in offline.message
