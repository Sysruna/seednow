"""Tiny dependency-free HTTP status/search server for the built dist/ (190 stack)."""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import __version__
from .util import to_utc_iso

INDEX_HTML = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SeedNow — Active Startup Grants</title>
<style>
  body{font-family:system-ui,-apple-system,"Noto Sans KR",sans-serif;margin:0;background:#0b1220;color:#e5e7eb}
  header{padding:20px 24px;border-bottom:1px solid #1f2937;display:flex;gap:16px;align-items:baseline;flex-wrap:wrap}
  h1{margin:0;font-size:20px}
  .sub{color:#94a3b8;font-size:13px}
  main{padding:18px 24px;max-width:1100px}
  input{width:100%;padding:10px 12px;border-radius:8px;border:1px solid #334155;background:#0f172a;color:#e5e7eb;font-size:14px;margin-bottom:14px}
  table{width:100%;border-collapse:collapse;font-size:13px}
  th,td{border-bottom:1px solid #1f2937;padding:8px 6px;text-align:left;vertical-align:top}
  th{color:#94a3b8;font-weight:600}
  a{color:#38bdf8;text-decoration:none}
  .tag{display:inline-block;padding:1px 6px;border-radius:6px;background:#1e293b;color:#cbd5e1;font-size:11px;margin-right:4px}
  .deadline{white-space:nowrap}
</style>
</head>
<body>
<header>
  <h1>🌱 SeedNow</h1>
  <span class="sub">Active-only 창업지원·크레딧·액셀러레이터·비자 · <a href="/v1/active.json">JSON</a> · <a href="/v1/feeds/active.xml">RSS</a> · <a href="/v1/feeds/deadlines.ics">iCal</a></span>
</header>
<main>
  <div class="sub" id="meta">불러오는 중…</div>
  <input id="q" placeholder="검색: 제목·기관·요약 (예: NVIDIA, 비자, AI)">
  <table>
    <thead><tr><th>상태</th><th>프로그램</th><th>기관</th><th>지원 성격</th><th>마감</th><th>대상 국적</th></tr></thead>
    <tbody id="rows"></tbody>
  </table>
</main>
<script>
let data=[];
const fmt=(s)=>{ if(!s) return '상시'; try{return new Date(s).toLocaleString('ko-KR',{timeZone:'Asia/Seoul'});}catch(e){return s;} };
function render(){
  const q=document.getElementById('q').value.trim().toLowerCase();
  const rows=data.filter(r=>!q || (r.title+' '+r.governing_agency+' '+JSON.stringify(r.support_terms||{})).toLowerCase().includes(q));
  document.getElementById('rows').innerHTML=rows.map(r=>{
    const tn=Array.isArray(r.target_nationality)?r.target_nationality.join(', '):r.target_nationality;
    const url=(r.compliance||{}).apply_url||'#';
    return `<tr><td><span class="tag">${r.status}</span></td>
      <td><a href="${url}" target="_blank" rel="noopener">${r.title}</a></td>
      <td>${r.governing_agency||''}</td><td>${r.funding_nature||''}</td>
      <td class="deadline">${fmt((r.schedule||{}).deadline_at_utc)}</td><td>${tn||''}</td></tr>`;
  }).join('');
}
fetch('/v1/active.json').then(r=>r.json()).then(j=>{
  data=j.records||[];
  document.getElementById('meta').textContent=`활성 ${data.length}건 · 생성 ${j.generated_at_utc||''} · 데이터 라이선스 CC BY 4.0`;
  render();
}).catch(e=>{document.getElementById('meta').textContent='불러오기 실패: '+e;});
document.getElementById('q').addEventListener('input',render);
</script>
</body>
</html>
"""


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


class SeedNowHandler(BaseHTTPRequestHandler):
    server_version = "SeedNow/" + __version__
    data_dir: Path = Path("dist")

    def log_message(self, fmt: str, *args: Any) -> None:  # keep logs quiet & structured
        return

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, obj: Any) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path.rstrip("/") or "/"
        d = self.data_dir

        if path == "/health":
            manifest = _read_json(d / "manifest.json") or {}
            self._json(
                200,
                {
                    "ok": (d / "active.json").is_file(),
                    "service": "seednow",
                    "version": __version__,
                    "generated_at_utc": manifest.get("generated_at_utc"),
                    "counts": manifest.get("counts", {}),
                    "time_utc": to_utc_iso(datetime.now(timezone.utc)),
                },
            )
            return

        if path == "/v1/active.json":
            p = d / "active.json"
            if not p.is_file():
                self._json(503, {"ok": False, "error": "not built"})
                return
            self._send(200, p.read_bytes(), "application/json; charset=utf-8")
            return

        if path == "/v1/feeds/active.xml":
            p = d / "feeds" / "active.xml"
            if not p.is_file():
                self._json(503, {"ok": False, "error": "not built"})
                return
            self._send(200, p.read_bytes(), "application/rss+xml; charset=utf-8")
            return

        if path == "/v1/feeds/deadlines.ics":
            p = d / "feeds" / "deadlines.ics"
            if not p.is_file():
                self._json(503, {"ok": False, "error": "not built"})
                return
            self._send(200, p.read_bytes(), "text/calendar; charset=utf-8")
            return

        if path.startswith("/v1/grants/") and path.endswith(".json"):
            cid = path[len("/v1/grants/"):-len(".json")]
            feed = _read_json(d / "active.json") or {}
            for r in feed.get("records", []):
                if r.get("canonical_id") == cid:
                    self._json(200, {"found": True, "record": r})
                    return
            self._json(404, {"found": False, "error": "unknown canonical_id"})
            return

        if path == "/":
            self._send(200, INDEX_HTML.encode("utf-8"), "text/html; charset=utf-8")
            return

        self._json(404, {"ok": False, "error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        self._json(405, {"ok": False, "error": "read-only server"})


def make_server(data_dir: str | Path, host: str = "0.0.0.0", port: int = 8080) -> ThreadingHTTPServer:
    class Handler(SeedNowHandler):
        pass

    Handler.data_dir = Path(data_dir)
    return ThreadingHTTPServer((host, int(port)), Handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="seednow", description="SeedNow static search/API server")
    parser.add_argument("--data-dir", default=os.environ.get("SEEDNOW_DATA_DIR", "dist"))
    parser.add_argument("--host", default=os.environ.get("SEEDNOW_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("SEEDNOW_PORT", "8080")))
    ns = parser.parse_args(argv)
    httpd = make_server(ns.data_dir, ns.host, ns.port)
    print(f"seednow server on http://{ns.host}:{ns.port} (data {ns.data_dir})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
