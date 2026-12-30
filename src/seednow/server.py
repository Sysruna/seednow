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
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SeedNow — Active Startup Grants</title>
<style>
  body{font-family:system-ui,-apple-system,"Noto Sans KR",sans-serif;margin:0;background:#0b1220;color:#e5e7eb}
  header{padding:18px 24px;border-bottom:1px solid #1f2937;display:flex;gap:14px;align-items:center;justify-content:space-between;flex-wrap:wrap}
  .hd-l{display:flex;gap:14px;align-items:baseline;flex-wrap:wrap}
  h1{margin:0;font-size:20px}
  .sub{color:#94a3b8;font-size:13px}
  .lang-sw{display:inline-flex;border:1px solid #334155;border-radius:999px;overflow:hidden;background:#0f172a}
  .lang-sw button{border:0;background:transparent;color:#94a3b8;padding:5px 12px;font-size:12px;font-weight:700;cursor:pointer}
  .lang-sw button.on{background:#10b981;color:#052e16}
  main{padding:18px 24px;max-width:1100px}
  input{width:100%;box-sizing:border-box;padding:10px 12px;border-radius:8px;border:1px solid #334155;background:#0f172a;color:#e5e7eb;font-size:14px;margin-bottom:14px}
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
  <div class="hd-l">
    <h1>SeedNow</h1>
    <span class="sub" id="subtitle">Active-only startup grants, credits, accelerators &amp; visas · <a href="/v1/active.json">JSON</a> · <a href="/v1/feeds/active.xml">RSS</a> · <a href="/v1/feeds/deadlines.ics">iCal</a> · <a href="/health">Health</a></span>
  </div>
  <div class="lang-sw" role="group" aria-label="Language">
    <button type="button" id="btnEn">EN</button>
    <button type="button" id="btnKo">한국어</button>
  </div>
</header>
<main>
  <div class="sub" id="meta">Loading…</div>
  <input id="q" placeholder="Search: title, agency, summary (e.g., NVIDIA, visa, AI)">
  <table>
    <thead><tr><th id="thStatus">Status</th><th id="thProg">Program</th><th id="thAgency">Agency</th><th id="thNat">Type</th><th id="thDue">Deadline</th><th id="thLoc">Nationality</th></tr></thead>
    <tbody id="rows"></tbody>
  </table>
</main>
<script>
const I18N = {
  en: {
    sub: 'Active-only startup grants, credits, accelerators &amp; visas · <a href="/v1/active.json">JSON</a> · <a href="/v1/feeds/active.xml">RSS</a> · <a href="/v1/feeds/deadlines.ics">iCal</a> · <a href="/health">Health</a>',
    loading: 'Loading…',
    ph: 'Search: title, agency, summary (e.g., NVIDIA, visa, AI)',
    th: ['Status','Program','Agency','Type','Deadline','Nationality'],
    rolling: 'Rolling',
    meta: (n, ts) => `${n} active records · generated ${ts} · Data license CC BY 4.0`,
    err: (e) => 'Failed to load: ' + e,
    locale: 'en-US',
  },
  ko: {
    sub: 'Active-only 창업지원·크레딧·액셀러레이터·비자 · <a href="/v1/active.json">JSON</a> · <a href="/v1/feeds/active.xml">RSS</a> · <a href="/v1/feeds/deadlines.ics">iCal</a> · <a href="/health">상태</a>',
    loading: '불러오는 중…',
    ph: '검색: 제목·기관·요약 (예: NVIDIA, 비자, AI)',
    th: ['상태','프로그램','기관','지원 성격','마감','대상 국적'],
    rolling: '상시',
    meta: (n, ts) => `활성 ${n}건 · 생성 ${ts} · 데이터 라이선스 CC BY 4.0`,
    err: (e) => '불러오기 실패: ' + e,
    locale: 'ko-KR',
  }
};
const urlLang = new URLSearchParams(location.search).get('lang');
let lang = (urlLang === 'ko' || urlLang === 'en') ? urlLang : (localStorage.getItem('seednow_lang') === 'ko' ? 'ko' : 'en');
let data = [], genAt = '';
function setLang(l){
  lang = l === 'ko' ? 'ko' : 'en';
  try { localStorage.setItem('seednow_lang', lang); } catch {}
  document.documentElement.lang = lang;
  document.getElementById('btnEn').classList.toggle('on', lang === 'en');
  document.getElementById('btnKo').classList.toggle('on', lang === 'ko');
  const t = I18N[lang];
  document.getElementById('subtitle').innerHTML = t.sub;
  document.getElementById('q').placeholder = t.ph;
  ['thStatus','thProg','thAgency','thNat','thDue','thLoc'].forEach((id,i)=>{ document.getElementById(id).textContent = t.th[i]; });
  if (data.length || genAt) document.getElementById('meta').textContent = t.meta(data.length, genAt);
  else document.getElementById('meta').textContent = t.loading;
  render();
}
const esc = (v) => String(v||'').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
const fmt = (s) => { if(!s) return I18N[lang].rolling; try{return new Date(s).toLocaleString(I18N[lang].locale,{timeZone:lang==='ko'?'Asia/Seoul':'UTC'}) + (lang==='ko'?'':' UTC');}catch(e){return s;} };
function render(){
  const q=document.getElementById('q').value.trim().toLowerCase();
  const rows=data.filter(r=>!q || (r.title+' '+r.governing_agency+' '+JSON.stringify(r.support_terms||{})).toLowerCase().includes(q));
  document.getElementById('rows').innerHTML=rows.map(r=>{
    const tn=Array.isArray(r.target_nationality)?r.target_nationality.join(', '):r.target_nationality;
    const url=(r.compliance||{}).apply_url||'#';
    return `<tr><td><span class="tag">${esc(r.status)}</span></td>
      <td><a href="${esc(url)}" target="_blank" rel="noopener">${esc(r.title)}</a></td>
      <td>${esc(r.governing_agency)}</td><td>${esc(r.funding_nature)}</td>
      <td class="deadline">${esc(fmt((r.schedule||{}).deadline_at_utc))}</td><td>${esc(tn)}</td></tr>`;
  }).join('');
}
document.getElementById('btnEn').onclick = () => setLang('en');
document.getElementById('btnKo').onclick = () => setLang('ko');
document.getElementById('q').addEventListener('input', render);
setLang(lang);
fetch('/v1/active.json').then(r=>r.json()).then(j=>{
  data=j.records||[]; genAt=j.generated_at_utc||'';
  document.getElementById('meta').textContent=I18N[lang].meta(data.length, genAt);
  render();
}).catch(e=>{document.getElementById('meta').textContent=I18N[lang].err(e);});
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
