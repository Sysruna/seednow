from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

from seednow.server import make_server


def _get(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read().decode("utf-8", errors="replace")


def test_http_server_endpoints(built_dist):
    httpd = make_server(built_dist, "127.0.0.1", 0)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"
    try:
        code, ctype, body = _get(base + "/health")
        assert code == 200
        data = json.loads(body)
        assert data["ok"] is True and data["service"] == "seednow"
        assert data["counts"]["active_founders"] == 17

        code, ctype, body = _get(base + "/v1/active.json")
        assert code == 200 and "application/json" in ctype
        feed = json.loads(body)
        assert len(feed["records"]) == 17

        code, ctype, body = _get(base + "/v1/feeds/active.xml")
        assert code == 200 and "xml" in ctype
        assert body.startswith("<?xml")

        code, ctype, body = _get(base + "/v1/feeds/deadlines.ics")
        assert code == 200 and "calendar" in ctype
        assert "BEGIN:VCALENDAR" in body

        code, ctype, body = _get(base + "/v1/grants/global-nvidia-inception.json")
        assert code == 200
        assert json.loads(body)["record"]["canonical_id"] == "global-nvidia-inception"

        code, ctype, body = _get(base + "/v1/grants/nope.json")
        assert code == 404

        code, ctype, body = _get(base + "/")
        assert code == 200 and "text/html" in ctype
        assert "SeedNow" in body
        # quick Korea / Global scope filter present (KO + EN labels)
        assert 'id="scopePills"' in body
        assert "scopeKr" in body and "scopeGlobal" in body
        assert "국내" in body and "글로벌" in body
        assert "FLAG_SVG" in body and "resolveSubmissionFormat" in body and "PSST" in body

        code, ctype, body = _get(base + "/guide")
        assert code == 200 and "text/html" in ctype and "HWP_TEMPLATE" in body

        code, ctype, body = _get(base + "/v1/upcoming.json")
        assert code == 200 and "application/json" in ctype

        code, ctype, body = _get(base + "/does-not-exist")
        assert code == 404
    finally:
        httpd.shutdown()
        httpd.server_close()
