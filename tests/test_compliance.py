from __future__ import annotations

import copy

from seednow.compliance import (
    affiliate_reason,
    compliance_gate,
    contains_pii,
    find_affiliate_links,
    is_affiliate_url,
    kogl_policy,
    license_violations,
    mask_pii,
    pii_violations,
    robots_disallowed,
    sanitize_record,
)
from seednow.schema import with_revision_digest


def test_mask_pii_phone_email_rrn_and_name():
    text = "담당자: 홍길동, 휴대폰 010-1234-5678, 이메일 hong@example.com, 주민번호 900101-1234567"
    masked, counts = mask_pii(text)
    assert "010-1234-5678" not in masked
    assert "hong@example.com" not in masked
    assert "900101-1234567" not in masked
    assert "홍길동" not in masked
    assert "[PHONE]" in masked and "[EMAIL]" in masked and "[RRN]" in masked and "[NAME]" in masked
    assert counts == {"rrn": 1, "phone": 1, "email": 1, "name": 1}
    assert contains_pii(text) is True
    assert contains_pii(masked) is False


def test_mask_pii_keeps_dates_and_amounts():
    text = "접수 2026-12-21 09:00 ~ 2027-01-08 18:00, 지원금 20,000,000원, 사업자번호 123-45-67890"
    masked, counts = mask_pii(text)
    assert masked == text
    assert sum(counts.values()) == 0


def test_sanitize_record_strips_pii_and_sets_flag(sample_record):
    rec = copy.deepcopy(sample_record)
    rec["critical_caveats"] = ["문의: 담당자: 김철수 010-9876-5432 / kim@example.org"]
    rec["revision_digest"] = "sha256:" + "0" * 64
    sanitized, totals = sanitize_record(rec)
    assert totals["phone"] == 1 and totals["email"] == 1 and totals["name"] == 1
    assert sanitized["compliance"]["pii_stripped"] is True
    assert pii_violations(sanitized) == []
    assert "010-9876-5432" not in str(sanitized)


def test_affiliate_links_blocked():
    assert is_affiliate_url("https://example.com/apply?ref=abc123")
    assert is_affiliate_url("https://example.com/apply?via=partner")
    assert is_affiliate_url("https://example.com/apply?utm_medium=affiliate")
    assert is_affiliate_url("https://bit.ly/abc")
    assert not is_affiliate_url("https://www.nvidia.com/en-us/startups/")
    assert not is_affiliate_url("https://www.bizinfo.go.kr/web/lay1/bbs/S1T122C128/AS/74/list.do")
    assert affiliate_reason("https://example.com/?ref=x")


def test_find_affiliate_links_in_record(sample_record):
    rec = copy.deepcopy(sample_record)
    rec["sources"][0]["url"] = "https://example.com/apply?ref=promo"
    rec["compliance"]["apply_url"] = "https://example.com/apply?utm_medium=affiliate"
    rec["merged_sources"] = ["https://example.com/x?via=friend"]
    bad = find_affiliate_links(rec)
    paths = {p for p, _ in bad}
    assert "sources[0].url" in paths
    assert "compliance.apply_url" in paths
    assert "merged_sources[0]" in paths
    rec["revision_digest"] = with_revision_digest(rec)["revision_digest"]
    errors = compliance_gate(rec)
    assert sum("affiliate" in e for e in errors) >= 3


def test_kogl_policy_and_fact_only_license(sample_record):
    assert kogl_policy("KOGL_TYPE_2")["commercial_use"] is False
    assert kogl_policy("KOGL_TYPE_1")["commercial_use"] is True
    assert kogl_policy("UNSPECIFIED_FACT_ONLY")["fact_only"] is True
    rec = copy.deepcopy(sample_record)
    assert license_violations(rec) == []
    rec["attachments_meta"] = [
        {
            "filename": "공고문.hwp",
            "url": "https://example.com/afile/x.hwp",
            "robots_allowed": False,
            "parse_status": "parsed",
        }
    ]
    assert any("fact-only" in e for e in license_violations(rec))


def test_robots_guard():
    assert robots_disallowed("https://www.k-startup.go.kr/afile/fileDownload/abc") is True
    assert robots_disallowed("https://www.bizinfo.go.kr/uploads/file.pdf") is True
    assert robots_disallowed("https://www.k-startup.go.kr/web/contents/bizpbanc-ongoing.do") is False
    robots = "User-agent: *\nDisallow: /secret/\n"
    assert robots_disallowed("https://example.com/secret/a.pdf", robots_txt=robots) is True
    assert robots_disallowed("https://example.com/public/a", robots_txt=robots) is False
