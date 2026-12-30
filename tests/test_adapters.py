from __future__ import annotations

import copy
import json
from datetime import datetime, timezone

import pytest

from seednow.adapters import l1_bizinfo, l1_gov24, l1_kstartup, l5_yaml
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
    assert len(records) == 10
    report = l5_yaml.preflight(root / "entities", now=NOW, max_age_days=7)
    assert report["ok"] is True
    assert report["files"] == 10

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
