from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from seednow import collect as collector
from seednow import httpcache
from seednow.adapters import l1_bizinfo, l1_gov24, l1_grantsgov, l1_kstartup, l1_samgov
from seednow.httpcache import CachedFetcher, cache_key, cache_key_post, classify, sanitize_url

NOW = datetime(2026, 12, 30, 0, 0, 0, tzinfo=timezone.utc)


class _Clock:
    def __init__(self, start: float = 1_000_000.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


class _Transport:
    def __init__(self, responder):
        self.responder = responder
        self.calls: list[tuple[str, dict | None]] = []

    def __call__(self, url, timeout, headers):
        self.calls.append((url, dict(headers) if headers else None))
        return self.responder(url, headers)


def _kstartup_url(key: str = "SECRET_DATA_KEY_0001") -> str:
    return l1_kstartup.build_url(l1_kstartup.ENDPOINT_V02, key, page=1, per_page=100)


def test_sanitize_url_and_key_never_contain_secret():
    url_a = _kstartup_url("FIRST_SECRET_KEY_VALUE")
    url_b = _kstartup_url("SECOND_SECRET_KEY_VALUE")
    safe_a = sanitize_url(url_a)
    assert "FIRST_SECRET_KEY_VALUE" not in safe_a
    assert "serviceKey=REDACTED" in safe_a
    # Same endpoint with a different key maps to the exact same cache identity.
    assert cache_key(url_a) == cache_key(url_b)
    assert len(cache_key(url_a)) == 64
    assert "FIRST_SECRET_KEY_VALUE" not in cache_key(url_a)

    biz_a = l1_bizinfo.build_url("BIZINFO_SECRET_A")
    biz_b = l1_bizinfo.build_url("BIZINFO_SECRET_B")
    assert cache_key(biz_a) == cache_key(biz_b)
    assert "BIZINFO_SECRET_A" not in sanitize_url(biz_a)
    assert "crtfcKey=REDACTED" in sanitize_url(biz_a)

    gov = l1_gov24.build_url("GOV24_SECRET")
    assert "GOV24_SECRET" not in sanitize_url(gov)
    assert cache_key(gov) == cache_key(l1_gov24.build_url("OTHER_GOV24_SECRET"))

    # Query order does not change the identity.
    assert cache_key("https://apis.data.go.kr/x?a=1&b=2") == cache_key("https://apis.data.go.kr/x?b=2&a=1")
    assert classify(l1_gov24.LIST_URL) == "list"
    assert classify(l1_gov24.DETAIL_URL) == "detail"


def test_fresh_entry_is_served_from_disk_without_network(tmp_path):
    clock = _Clock()
    transport = _Transport(lambda url, h: (200, '{"ok": true}', {"etag": 'W/"v1"'}))
    cache = CachedFetcher(cache_dir=tmp_path / "http", transport=transport, clock=clock)

    url = _kstartup_url("TOP_SECRET_KEY_123")
    assert cache(url, 25) == (200, '{"ok": true}')
    assert len(transport.calls) == 1

    # Inside the 6h list TTL: no network call at all.
    clock.advance(6 * 3600 - 1)
    assert cache(url, 25) == (200, '{"ok": true}')
    assert len(transport.calls) == 1
    assert cache.stats["hits"] == 1
    assert cache.stats["misses"] == 1

    # A second instance (a fresh process / next CI job) reads the same cache.
    cache2 = CachedFetcher(cache_dir=tmp_path / "http", transport=transport, clock=clock)
    assert cache2(url, 25) == (200, '{"ok": true}')
    assert len(transport.calls) == 1
    assert cache2.stats["hits"] == 1

    # On disk: no secret in any file name or file content; URL is stored redacted.
    files = [p for p in (tmp_path / "http").rglob("*") if p.is_file()]
    assert len(files) == 1
    assert "TOP_SECRET_KEY_123" not in str(files[0])
    assert files[0].name == f"{cache_key(url)}.json"
    stored = json.loads(files[0].read_text(encoding="utf-8"))
    assert "TOP_SECRET_KEY_123" not in files[0].read_text(encoding="utf-8")
    assert stored["url"] == sanitize_url(url)
    assert stored["etag"] == 'W/"v1"'


def test_stale_entry_revalidates_with_etag_and_304_refreshes_body(tmp_path):
    clock = _Clock()
    state = {"etag_returned": 'W/"v1"', "status_on_conditional": 304}

    def responder(url, headers):
        if headers and headers.get("If-None-Match") == 'W/"v1"':
            return state["status_on_conditional"], "", {}
        return 200, '{"body": "v1"}', {"etag": 'W/"v1"'}

    transport = _Transport(responder)
    cache = CachedFetcher(cache_dir=tmp_path / "http", transport=transport, clock=clock)
    url = _kstartup_url("ETAG_SECRET")

    assert cache(url) == (200, '{"body": "v1"}')
    clock.advance(6 * 3600 + 1)  # stale
    assert cache(url) == (200, '{"body": "v1"}')
    assert len(transport.calls) == 2
    assert transport.calls[1][1] == {"If-None-Match": 'W/"v1"'}
    assert cache.stats["revalidated"] == 1
    assert cache.stats["misses"] == 1

    # Refresh keeps the entry fresh again (no call right after a 304).
    clock.advance(60)
    assert cache(url) == (200, '{"body": "v1"}')
    assert len(transport.calls) == 2
    assert cache.stats["hits"] == 1
    assert "ETAG_SECRET" not in json.dumps([p.name for p in (tmp_path / "http").rglob("*")])


def test_stale_entry_with_last_modified_and_200_replaces_body(tmp_path):
    clock = _Clock()

    def responder(url, headers):
        if headers and headers.get("If-Modified-Since") == "Tue, 29 Dec 2026 00:00:00 GMT":
            return 200, '{"body": "v2"}', {"last_modified": "Wed, 30 Dec 2026 00:00:00 GMT"}
        return 200, '{"body": "v1"}', {"last_modified": "Tue, 29 Dec 2026 00:00:00 GMT"}

    transport = _Transport(responder)
    cache = CachedFetcher(cache_dir=tmp_path / "http", transport=transport, clock=clock)
    url = l1_bizinfo.build_url("LM_SECRET")

    assert cache(url) == (200, '{"body": "v1"}')
    clock.advance(6 * 3600 + 1)
    assert cache(url) == (200, '{"body": "v2"}')
    assert transport.calls[1][1] == {"If-Modified-Since": "Tue, 29 Dec 2026 00:00:00 GMT"}
    assert cache.stats["misses"] == 2


def test_detail_endpoint_uses_longer_ttl_and_env_overrides(tmp_path, monkeypatch):
    clock = _Clock()
    transport = _Transport(lambda url, h: (200, '{"detail": 1}', {}))
    cache = CachedFetcher(cache_dir=tmp_path / "http", transport=transport, clock=clock)
    detail_url = f"{l1_gov24.DETAIL_URL}?page=1&perPage=10&serviceKey=K&returnType=JSON"

    assert cache(detail_url) == (200, '{"detail": 1}')
    clock.advance(6 * 3600 + 1)  # past list TTL, still inside 24h detail TTL
    assert cache(detail_url) == (200, '{"detail": 1}')
    assert len(transport.calls) == 1
    assert cache.stats["hits"] == 1
    clock.advance(24 * 3600)  # now stale
    assert cache(detail_url) == (200, '{"detail": 1}')
    assert len(transport.calls) == 2

    monkeypatch.setenv("SEEDNOW_CACHE_TTL_LIST", "120")
    monkeypatch.setenv("SEEDNOW_CACHE_TTL_DETAIL", "300")
    monkeypatch.setenv("SEEDNOW_CACHE_DIR", str(tmp_path / "env-cache"))
    from_env = CachedFetcher.from_env()
    assert (from_env.ttl_list, from_env.ttl_detail) == (120, 300)
    assert from_env.cache_dir == tmp_path / "env-cache"
    assert from_env.enabled is True

    monkeypatch.setenv("SEEDNOW_CACHE_DISABLED", "1")
    disabled = CachedFetcher.from_env()
    assert disabled.enabled is False


def test_disabled_cache_bypasses_disk_and_errors_do_not_overwrite(tmp_path):
    clock = _Clock()
    transport = _Transport(lambda url, h: (200, '{"ok": 1}', {}))
    disabled = CachedFetcher(cache_dir=tmp_path / "http", transport=transport, clock=clock, enabled=False)
    assert disabled("https://example.invalid/x?serviceKey=K") == (200, '{"ok": 1}')
    assert list((tmp_path / "http").rglob("*")) == []

    # Upstream failure after expiry: error is returned as-is and the old entry stays.
    clock2 = _Clock()
    responses = [(200, '{"ok": "old"}', {}), (500, "", {})]
    t2 = _Transport(lambda url, h: responses.pop(0))
    cache = CachedFetcher(cache_dir=tmp_path / "http2", transport=t2, clock=clock2)
    url = _kstartup_url("ERR_SECRET")
    assert cache(url) == (200, '{"ok": "old"}')
    clock2.advance(6 * 3600 + 1)
    assert cache(url) == (500, "")
    assert cache.stats["errors"] == 1
    stored = cache._load(cache_key(url))
    assert stored is not None and stored["body"] == '{"ok": "old"}'
    # Next call still retries the network instead of treating the error as fresh.
    responses.append((200, '{"ok": "new"}', {}))
    assert cache(url) == (200, '{"ok": "new"}')
    assert cache._load(cache_key(url))["body"] == '{"ok": "new"}'


def test_collect_uses_disk_cache_for_real_fetcher_only(tmp_path, monkeypatch, root):
    monkeypatch.setenv("SEEDNOW_CACHE_DIR", str(tmp_path / "http"))
    monkeypatch.setenv("DATA_GO_KR_KEY", "DATA_SECRET_COLLECT")
    monkeypatch.setenv("BIZINFO_API_KEY", "BIZ_SECRET_COLLECT")
    monkeypatch.delenv("SAM_GOV_API_KEY", raising=False)  # optional adapter stays skipped

    calls = []

    def fake_request(url, timeout=20, extra_headers=None):
        calls.append(url.split("?")[0])
        if "kisedKstartupService02" in url:
            payload = {
                "response": {
                    "body": {
                        "items": [
                            {
                                "pbancSn": "20260101",
                                "pbancNm": "2027년 캐시 테스트 공고",
                                "aplyEndDt": "2027-01-08 18:00:00",
                                "detlUrl": "https://www.k-startup.go.kr/x/1",
                            }
                        ]
                    }
                }
            }
        elif "bizinfoApi.do" in url:
            payload = {
                "items": [
                    {
                        "pblancId": "P-CACHE-1",
                        "pblancNm": "2027년 기업마당 캐시 테스트",
                        "reqstBeginEndDe": "2026-12-21 ~ 2027-01-08",
                        "pblancUrl": "https://www.bizinfo.go.kr/x/1",
                    }
                ]
            }
        else:
            payload = {
                "data": [
                    {
                        "서비스ID": "SVC-CACHE-1",
                        "서비스명": "2027년 보조금24 캐시 테스트",
                        "신청기간": "2027-01-01 ~ 2027-01-31",
                        "접수기관": "서울특별시",
                    }
                ]
            }
        return 200, json.dumps(payload, ensure_ascii=False), {}

    post_calls: list[str] = []

    def fake_post_request(url, timeout=20, extra_headers=None, body="", content_type="application/json"):
        post_calls.append(url.split("?")[0])
        if "api.grants.gov" in url and url.endswith("/search2"):
            if '"keyword":"startup"' in body:
                payload = {
                    "errorcode": 0,
                    "data": {
                        "oppHits": [
                            {
                                "id": "999001",
                                "number": "TEST-2027-01",
                                "title": "FY 2027 Startup Innovation Research Grant (SBIR)",
                                "agency": "Test Agency",
                                "openDate": "12/01/2026",
                                "closeDate": "02/28/2027",
                                "oppStatus": "posted",
                            }
                        ]
                    },
                }
            else:
                payload = {"errorcode": 0, "data": {"oppHits": []}}
            return 200, json.dumps(payload), {}
        if "api.grants.gov" in url and url.endswith("/fetchOpportunity"):
            payload = {
                "errorcode": 0,
                "data": {
                    "synopsis": {
                        "synopsisDesc": "Support for US small business innovation.",
                        "awardCeiling": "500000",
                        "responseDateDesc": "Deadline 5:00pm ET",
                        "applicantTypes": "[{'id': '23', 'description': 'Small businesses'}]",
                    }
                },
            }
            return 200, json.dumps(payload), {}
        if "api.tech.ec.europa.eu" in url:
            payload = {
                "totalResults": 1,
                "pageSize": 100,
                "pageNumber": 1,
                "results": [
                    {
                        "metadata": {
                            "identifier": ["HORIZON-EIC-2027-TEST"],
                            "title": ["EIC Test Accelerator Call"],
                            "callIdentifier": ["HORIZON-EIC-2027-TEST"],
                            "frameworkProgramme": ["43108390"],
                            "status": ["31094502"],
                            "deadlineDate": ["2027-05-01T00:00:00.000+0000"],
                            "startDate": ["2027-01-01T00:00:00.000+0000"],
                            "typesOfAction": ["HORIZON Grant"],
                            "descriptionByte": ["<p>Test call for startups</p>"],
                        }
                    }
                ],
            }
            return 200, json.dumps(payload), {}
        return 404, "", {}

    monkeypatch.setattr(httpcache, "default_request", fake_request)
    monkeypatch.setattr(httpcache, "default_post_request", fake_post_request)

    out = tmp_path / "dist"
    collector.collect(root / "entities", out, now=NOW)
    first_calls = len(calls)
    assert first_calls == 3
    # 8 Grants.gov searches + 1 detail + 2 EU searches (grants type=1 + tenders type=0)
    assert len(post_calls) == 11
    report1 = json.loads((out / "collect_report.json").read_text(encoding="utf-8"))
    assert report1["http_cache"]["enabled"] is True
    assert report1["http_cache"]["misses"] == 14
    adapters1 = {a["adapter"]: a for a in report1["adapters"]}
    assert adapters1["l1_grantsgov"]["coverage_status"] == "complete"
    assert adapters1["l1_grantsgov"]["records"] == 1
    assert adapters1["l1_eu_funding"]["coverage_status"] == "complete"
    assert adapters1["l1_eu_funding"]["records"] == 1
    assert adapters1["l1_samgov"]["coverage_status"] == "skipped"
    assert all(a["coverage_status"] in ("complete", "skipped") for a in report1["adapters"][:-1])

    # Second run inside the TTL: zero upstream calls, same complete coverage.
    collector.collect(root / "entities", out, now=NOW)
    assert len(calls) == first_calls
    assert len(post_calls) == 11
    report2 = json.loads((out / "collect_report.json").read_text(encoding="utf-8"))
    assert report2["http_cache"]["hits"] == 14
    assert all(a["coverage_status"] in ("complete", "skipped") for a in report2["adapters"][:-1])

    # Nothing secret in cache file names or contents.
    for p in (tmp_path / "http").rglob("*"):
        if p.is_file():
            text = p.read_text(encoding="utf-8")
            assert "DATA_SECRET_COLLECT" not in str(p)
            assert "BIZ_SECRET_COLLECT" not in text
            assert "DATA_SECRET_COLLECT" not in text
            assert "BIZ_SECRET_COLLECT" not in str(p)

    # A custom fetcher (offline tests) is passed through unchanged and never touches the cache.
    custom_calls = []

    def custom_fetcher(url, timeout=20):
        custom_calls.append(url)
        return 500, ""

    out2 = tmp_path / "dist-custom"
    collector.collect(root / "entities", out2, now=NOW, fetcher=custom_fetcher)
    report3 = json.loads((out2 / "collect_report.json").read_text(encoding="utf-8"))
    assert report3["http_cache"] == {"enabled": False}
    assert len(custom_calls) >= 1


def test_post_cache_identity_body_and_no_secret_leak(tmp_path):
    clock = _Clock()

    class _PostTransport:
        def __init__(self, responder):
            self.responder = responder
            self.calls: list[tuple[str, str, str]] = []

        def __call__(self, url, timeout, headers, body, content_type):
            self.calls.append((url, body, content_type))
            return self.responder(url, body)

    transport = _PostTransport(lambda url, body: (200, '{"ok": true}', {"etag": 'W/"p1"'}))
    cache = CachedFetcher(
        cache_dir=tmp_path / "http",
        transport=_Transport(lambda url, h: (200, "{}", {})),
        post_transport=transport,
        clock=clock,
    )
    url = "https://api.example.test/rest/search?apiKey=SECRET_API_KEY&pageNumber=1&text=***"
    body_a = '{"q":"A"}'
    body_b = '{"q":"B"}'

    assert cache.post(url, body_a, 30, "multipart/form-data; boundary=x") == (200, '{"ok": true}')
    assert len(transport.calls) == 1
    assert transport.calls[0][2] == "multipart/form-data; boundary=x"

    # Same URL + body inside TTL: served from disk, zero network calls.
    clock.advance(6 * 3600 - 1)
    assert cache.post(url, body_a, 30) == (200, '{"ok": true}')
    assert len(transport.calls) == 1
    assert cache.stats["hits"] == 1

    # Different body on the same endpoint is a different cache identity.
    assert cache.post(url, body_b, 30) == (200, '{"ok": true}')
    assert len(transport.calls) == 2
    assert cache_key_post(url, body_a) != cache_key_post(url, body_b)

    files = [p for p in (tmp_path / "http").rglob("*") if p.is_file()]
    assert len(files) == 2
    for p in files:
        text = p.read_text(encoding="utf-8")
        assert "SECRET_API_KEY" not in str(p)
        assert "SECRET_API_KEY" not in text
        assert "apiKey=REDACTED" in text
        entry = json.loads(text)
        assert entry["method"] == "POST"
        assert entry["body_sha256"] == __import__("hashlib").sha256(body_a.encode()).hexdigest() or entry[
            "body_sha256"
        ] == __import__("hashlib").sha256(body_b.encode()).hexdigest()
        assert "body" in entry and entry["body"] == '{"ok": true}'

    # Grants.gov fetchOpportunity is a detail endpoint -> 24h TTL.
    assert classify(l1_grantsgov.DETAIL_URL) == "detail"
    assert classify(l1_grantsgov.SEARCH_URL) == "list"


def test_samgov_url_redacts_api_key_and_uses_24h_ttl(tmp_path):
    sam_a = l1_samgov.build_url("SAM_SECRET_A", "12/01/2026", "12/30/2026", limit=100)
    sam_b = l1_samgov.build_url("SAM_SECRET_B", "12/01/2026", "12/30/2026", limit=100)
    assert "SAM_SECRET_A" not in sanitize_url(sam_a)
    assert "api_key=REDACTED" in sanitize_url(sam_a)
    assert cache_key(sam_a) == cache_key(sam_b)
    # 24h TTL: the personal SAM.gov key allows ~10 calls/day, so a 6-hourly
    # collect run must serve the cached response instead of calling again.
    assert classify(sam_a) == "detail"

    body = json.dumps(
        {
            "totalRecords": 1,
            "limit": 100,
            "offset": 0,
            "opportunitiesData": [
                {
                    "noticeId": "aa11bb22cc33dd44ee55ff6600112233",
                    "title": "Commercial Off-The-Shelf Software License Renewal",
                    "solicitationNumber": "W91-2027-009",
                    "fullParentPathName": "DEPT OF DEFENSE.DEFENSE LOGISTICS AGENCY",
                    "postedDate": "2026-12-20",
                    "type": "Solicitation",
                    "active": "Yes",
                    "responseDeadLine": "2027-01-20T14:00:00-05:00",
                    "typeOfSetAsideDescription": "No Set aside used",
                    "naicsCode": "541512",
                }
            ],
        }
    )
    clock = _Clock()
    transport = _Transport(lambda url, headers: (200, body, {"ETag": 'W/"sam-1"'}))
    cache = CachedFetcher(cache_dir=tmp_path, ttl_list=6 * 3600, ttl_detail=24 * 3600, transport=transport, clock=clock)

    first = l1_samgov.fetch(now=NOW, fetcher=cache, key="SAM_SECRET_A", limit=100)
    assert first.coverage_status == "complete"  # 1 fetched of totalRecords=1
    assert len(first.records) == 1
    assert len(transport.calls) == 1

    # 6 hours later (next collect.yml run) -> served from disk cache, no new call
    clock.advance(6 * 3600)
    second = l1_samgov.fetch(now=NOW, fetcher=cache, key="SAM_SECRET_A", limit=100)
    assert len(second.records) == 1
    assert len(transport.calls) == 1

    # past 24h -> revalidated over the network once
    clock.advance(18 * 3600 + 1)
    l1_samgov.fetch(now=NOW, fetcher=cache, key="SAM_SECRET_A", limit=100)
    assert len(transport.calls) == 2

    # the key never lands in any cache file
    for p in tmp_path.rglob("*.json"):
        assert "SAM_SECRET_A" not in p.read_text(encoding="utf-8")


def test_repo_safety_guards_for_cache(root: Path):
    gitignore = (root / ".gitignore").read_text(encoding="utf-8")
    assert ".cache/" in gitignore.splitlines()
    workflow = (root / ".github/workflows/collect.yml").read_text(encoding="utf-8")
    assert "actions/cache@v5" in workflow
    assert ".cache/http" in workflow
    cache_step = workflow.split("Restore HTTP response cache", 1)[1]
    key_block = cache_step.split("Collect + build", 1)[0]
    assert "secrets." not in key_block
    assert "DATA_GO_KR_KEY" not in key_block
    assert "BIZINFO_API_KEY" not in key_block
