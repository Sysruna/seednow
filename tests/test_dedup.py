from __future__ import annotations

import copy

from seednow.dedup import (
    authority_tier,
    deduplicate,
    jaccard,
    match_stage1,
    match_stage2,
    title_tokens,
)
from seednow.schema import validate_record, with_revision_digest


def _rec(sample_record, cid, *, title, notice=None, url=None, agency=None, deadline=None, tier_url=None):
    r = copy.deepcopy(sample_record)
    r["canonical_id"] = cid
    r["title"] = title
    r["official_notice_no"] = notice
    r["executing_agency"] = None
    if agency:
        r["governing_agency"] = agency
    if deadline:
        r["schedule"]["deadline_at_utc"] = deadline
        r["schedule"]["is_rolling"] = False
    if url or tier_url:
        u = url or tier_url
        r["compliance"]["apply_url"] = u
        r["sources"] = [{"url": tier_url or u, "kind": "official_page", "verified_at_utc": "2026-12-30T00:00:00Z"}]
    return with_revision_digest(r)


def test_stage1_notice_number_match(sample_record):
    a = _rec(sample_record, "a", title="2027년 창업도약패키지", notice="중소벤처기업부 공고 제2026-693호", url="https://a.example.com/1")
    b = _rec(sample_record, "b", title="다른 제목", notice="중소벤처기업부  공고 제2026-693호", url="https://b.example.com/2")
    assert match_stage1(a, b)


def test_stage1_normalized_url_match_ignores_tracking(sample_record):
    a = _rec(sample_record, "a", title="공고 A", url="https://www.example.com/apply/123/?utm_source=news&utm_medium=email")
    b = _rec(sample_record, "b", title="공고 B", url="http://example.com/apply/123?ref=abc")
    assert match_stage1(a, b)


def test_stage2_agency_deadline_jaccard(sample_record):
    a = _rec(sample_record, "a", title="2027년 창업도약패키지 지원사업 공고", agency="중소벤처기업부", deadline="2027-01-08T09:00:00Z", url="https://www.k-startup.go.kr/a")
    b = _rec(sample_record, "b", title="2027 창업도약패키지 지원사업 모집공고", agency="중소벤처기업부", deadline="2027-01-09T09:00:00Z", url="https://www.bizinfo.go.kr/b")
    assert jaccard(title_tokens(a["title"]), title_tokens(b["title"])) >= 0.82
    assert match_stage2(a, b)
    # 3 days apart → no match
    c = _rec(sample_record, "c", title=b["title"], agency="중소벤처기업부", deadline="2027-01-11T09:00:00Z", url="https://www.bizinfo.go.kr/c")
    assert not match_stage2(a, c)
    # different agency → no match
    d = _rec(sample_record, "d", title=b["title"], agency="다른기관", deadline="2027-01-08T09:00:00Z", url="https://www.bizinfo.go.kr/d")
    assert not match_stage2(a, d)


def test_stage3_authority_primary_and_merged_sources(sample_record):
    kstartup = _rec(
        sample_record, "kr-kstartup-1", title="2027년 창업도약패키지 지원사업 공고", notice="공고 제2026-1호",
        agency="창업진흥원", deadline="2027-01-08T09:00:00Z", url="https://www.k-startup.go.kr/1", tier_url="https://www.k-startup.go.kr/1",
    )
    iris = _rec(
        sample_record, "kr-iris-1", title="2027년 창업도약패키지 지원사업 공고", notice="공고 제2026-1호",
        agency="한국연구재단 IRIS", deadline="2027-01-08T09:00:00Z", url="https://www.iris.go.kr/1", tier_url="https://www.iris.go.kr/1",
    )
    assert authority_tier(iris) > authority_tier(kstartup)
    merged = deduplicate([kstartup, iris])
    assert len(merged) == 1
    m = merged[0]
    assert m["canonical_id"] == "kr-iris-1"
    assert "https://www.k-startup.go.kr/1" in m["merged_sources"]
    assert validate_record(m) == []


def test_dedup_is_deterministic_and_valid(sample_record):
    a = _rec(sample_record, "dedup-a", title="2027년 창업도약패키지 지원사업 공고", notice="공고 제2026-1호", agency="중소벤처기업부", url="https://a.go.kr/1")
    b = _rec(sample_record, "dedup-b", title="2027년 창업도약패키지 지원사업 공고", notice="공고 제2026-1호", agency="중소벤처기업부", url="https://b.go.kr/2")
    one = deduplicate([b, a])
    two = deduplicate([a, b])
    assert [r["canonical_id"] for r in one] == [r["canonical_id"] for r in two]
    assert one[0]["revision_digest"] == two[0]["revision_digest"]
    assert validate_record(one[0]) == []


def test_shared_source_endpoint_is_not_an_identity_url(sample_record):
    a = _rec(sample_record, "rec-aaa", title="2027년 공고 A", notice="1001", url="https://www.k-startup.go.kr/view?pbancSn=1001")
    b = _rec(sample_record, "rec-bbb", title="2027년 공고 B", notice="1002", url="https://www.k-startup.go.kr/view?pbancSn=1002")
    # same provenance API endpoint in sources[]
    a["sources"] = [{"url": "https://apis.data.go.kr/B552735/kisedKstartupService02/getAnnouncementInformation02", "kind": "official_api", "verified_at_utc": "2026-12-30T00:00:00Z"}]
    b["sources"] = list(a["sources"])
    a = with_revision_digest(a); b = with_revision_digest(b)
    assert not match_stage1(a, b)
    assert len(deduplicate([a, b])) == 2


def test_stage2_never_merges_different_explicit_notice_numbers(sample_record):
    # Regression: EU topic titles differing by one grade word (High/Medium/Low Temperature)
    # share agency + deadline and Jaccard >= 0.82, but have distinct official identifiers.
    a = _rec(
        sample_record, "eu-funding-heat-high",
        title="Fixed Premium Auction for Industrial Process Heat Decarbonisation - High Temperature Heat - Above 3 MW",
        notice="INNOVFUND-2026-AUC-HEAT-HIGHTEMP",
        agency="European Commission · Innovation Fund",
        deadline="2027-02-18T16:00:00Z",
        url="https://example.eu/topic/high",
    )
    b = _rec(
        sample_record, "eu-funding-heat-medium",
        title="Fixed Premium Auction for Industrial Process Heat Decarbonisation - Medium Temperature Heat - Above 3 MW",
        notice="INNOVFUND-2026-AUC-HEAT-MEDTEMP",
        agency="European Commission · Innovation Fund",
        deadline="2027-02-18T16:00:00Z",
        url="https://example.eu/topic/medium",
    )
    assert jaccard(title_tokens(a["title"]), title_tokens(b["title"])) >= 0.82
    assert not match_stage2(a, b)
    assert len(deduplicate([a, b])) == 2
