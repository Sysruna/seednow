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

INDEX_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SeedNow — Active Startup Grants, Credits &amp; Visas</title>
<meta name="description" content="Find active startup grants, cloud credits, accelerators, tenders, and visas with country flags and recommended submission guides (PSST, IR, EU Part A/B, SF-424).">
<style>
  :root{
    --bg:#060b14; --surface:#0e1726; --card:#121e33; --card-h:#172742;
    --border:#263959; --border-h:#476596; --text:#f3f7fc; --muted:#b8c6db; --soft:#93a7c4;
    --green:#22c58b; --green-bg:rgba(34,197,139,.14); --amber:#f5b041; --amber-bg:rgba(245,176,65,.15);
    --blue:#67b0ff; --blue-bg:rgba(88,166,255,.14); --purple:#b49bfa; --purple-bg:rgba(167,139,250,.15);
    --red:#fb7e7e; --red-bg:rgba(248,113,113,.14); --cyan:#2dd4bf; --cyan-bg:rgba(45,212,191,.14);
    --r:15px;
  }
  *{box-sizing:border-box}
  html,body{margin:0;padding:0;background:radial-gradient(1200px 560px at 10% -10%,rgba(34,197,139,.12),transparent 60%),radial-gradient(900px 500px at 90% -5%,rgba(88,166,255,.10),transparent 60%),var(--bg);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,"Pretendard","Segoe UI",Roboto,"Noto Sans KR",sans-serif;font-size:16px;line-height:1.55;-webkit-font-smoothing:antialiased;overflow-x:hidden;word-break:keep-all}
  a{color:var(--blue);text-decoration:none} a:hover{text-decoration:underline}
  button,select,input,textarea{font-family:inherit}
  .wrap{max-width:1360px;margin:0 auto;padding:0 20px 68px}
  /* Header */
  header{position:sticky;top:0;z-index:40;background:rgba(6,11,20,.9);backdrop-filter:blur(12px);border-bottom:1px solid var(--border)}
  .hdr{max-width:1360px;margin:0 auto;padding:11px 20px;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
  .brand{display:flex;align-items:center;gap:10px;color:var(--text);font-weight:800;font-size:20px;letter-spacing:-.02em}
  .brand:hover{text-decoration:none}
  .logo{width:34px;height:34px;border-radius:9px;background:linear-gradient(135deg,#22c58b,#0ea5e9);display:grid;place-items:center;color:#04121d;font-weight:900;font-size:19px;flex-shrink:0}
  .hdr-right{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .nav-link{font-size:14.5px;color:var(--muted);padding:8px 12px;border-radius:10px;min-height:42px;display:inline-flex;align-items:center;gap:5px;border:1px solid transparent;background:transparent;cursor:pointer;font-weight:600}
  .nav-link:hover{color:var(--text);background:rgba(255,255,255,.07);text-decoration:none}
  .nav-guide{color:#e0eeff;background:rgba(88,166,255,.16);border-color:rgba(88,166,255,.4);font-weight:700}
  .nav-guide:hover{background:rgba(88,166,255,.25)}
  .nav-large{color:var(--text);background:rgba(255,255,255,.06);border-color:var(--border-h);font-weight:700;white-space:nowrap}
  .nav-large:hover{background:rgba(255,255,255,.12)}
  .nav-large.on{background:var(--amber-bg);border-color:var(--amber);color:#ffebb0}
  .lang-switch{display:inline-flex;background:var(--surface);border:1px solid var(--border);border-radius:999px;padding:3px}
  .lang-switch button{border:0;background:transparent;color:var(--muted);font-size:14px;font-weight:700;padding:8px 14px;min-height:38px;border-radius:999px;cursor:pointer;transition:.15s}
  .lang-switch button.on{background:var(--green);color:#04131c}
  /* Hero */
  .hero{padding:28px 0 16px}
  .hero h1{margin:0;font-size:clamp(28px,4.2vw,42px);letter-spacing:-.03em;line-height:1.2}
  .hero p{margin:10px 0 0;color:var(--muted);font-size:clamp(16px,1.8vw,18px);max-width:880px;line-height:1.6}
  .live-row{display:flex;align-items:center;gap:10px;margin-top:14px;flex-wrap:wrap}
  .live-dot{display:inline-flex;align-items:center;gap:8px;font-size:14.5px;color:var(--muted)}
  .dot{width:9px;height:9px;border-radius:50%;background:var(--green);box-shadow:0 0 0 4px rgba(34,197,139,.18)}
  .scope-note{font-size:14px;color:#d0ddf0;background:rgba(88,166,255,.1);border:1px solid rgba(88,166,255,.28);border-radius:10px;padding:7px 13px;line-height:1.5}
  /* KPI */
  .kpis{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:11px;margin:18px 0 20px}
  .kpi{background:var(--surface);border:1px solid var(--border);border-radius:var(--r);padding:14px 16px;cursor:pointer;transition:.15s;text-align:left;color:var(--text);min-height:84px}
  .kpi:hover{border-color:var(--border-h);transform:translateY(-1px)}
  .kpi.on{border-color:var(--green);background:linear-gradient(180deg,rgba(34,197,139,.14),var(--surface))}
  .kpi.due-urgent.on{border-color:var(--red);background:linear-gradient(180deg,rgba(248,113,113,.16),var(--surface))}
  .kpi .k-lbl{font-size:14px;color:var(--muted);font-weight:700;line-height:1.35}
  .kpi .k-val{font-size:29px;font-weight:800;margin-top:5px;letter-spacing:-.02em}
  .kpi.warn .k-val{color:var(--amber)} .kpi.red .k-val{color:var(--red)} .kpi.good .k-val{color:var(--green)} .kpi.blue .k-val{color:var(--blue)} .kpi.purp .k-val{color:var(--purple)}
  /* Filters */
  .panel{background:var(--surface);border:1px solid var(--border);border-radius:var(--r);padding:18px;display:flex;flex-direction:column;gap:16px}
  .search-wrap{position:relative}
  .search-wrap input{width:100%;height:52px;background:var(--bg);border:1px solid var(--border);border-radius:12px;padding:0 48px 0 44px;color:var(--text);font-size:16.5px;outline:none;transition:.15s;-webkit-appearance:none;appearance:none}
  .search-wrap input:focus{border-color:var(--blue);box-shadow:0 0 0 3px rgba(88,166,255,.15)}
  .search-wrap input::-webkit-search-cancel-button,.search-wrap input::-webkit-search-decoration,.search-wrap input::-webkit-search-results-button,.search-wrap input::-webkit-search-results-decoration{display:none;-webkit-appearance:none;appearance:none}
  .search-ic{position:absolute;left:15px;top:50%;transform:translateY(-50%);color:var(--soft);font-size:18px;pointer-events:none}
  .clear-x{position:absolute;right:4px;top:50%;transform:translateY(-50%);border:0;background:transparent;color:var(--muted);font-size:22px;cursor:pointer;display:none;width:44px;height:44px;border-radius:9px;align-items:center;justify-content:center}
  .clear-x:hover{background:rgba(255,255,255,.08);color:var(--text)}
  .grp-lbl{font-size:13.5px;font-weight:700;color:var(--soft);letter-spacing:.02em;margin-bottom:8px}
  .pills{display:flex;gap:8px;flex-wrap:wrap}
  .pill{border:1px solid var(--border);background:var(--bg);color:var(--muted);border-radius:999px;padding:8px 14px;min-height:42px;font-size:14.5px;font-weight:600;cursor:pointer;transition:.15s;display:inline-flex;align-items:center;gap:7px;line-height:1.25}
  .pill:hover{border-color:var(--border-h);color:var(--text)}
  .pill.on{background:var(--green-bg);border-color:var(--green);color:#d7fff0}
  .pill.type.on{background:var(--blue-bg);border-color:var(--blue);color:#dbeeff}
  .pill.scope.on{background:var(--cyan-bg);border-color:var(--cyan);color:#ccfbf1}
  .pill.quick-foreign.on{background:var(--purple-bg);border-color:var(--purple);color:#ede9fe}
  .pill .cnt{font-size:13px;opacity:.92;background:rgba(255,255,255,.1);padding:2px 7px;border-radius:999px}
  .selects{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}
  .fld{display:flex;flex-direction:column;gap:6px;min-width:0}
  .fld label{font-size:13.5px;color:var(--soft);font-weight:700}
  .fld select{width:100%;max-width:100%;min-width:0;height:48px;background:var(--bg);border:1px solid var(--border);border-radius:10px;color:var(--text);padding:0 12px;font-size:15px;outline:none;box-sizing:border-box}
  .fld select:focus{border-color:var(--blue)}
  .sort-hint{font-size:13px;color:var(--amber);margin-top:3px;display:none}
  /* Inline SVG Flag */
  .flag-chip{display:inline-flex;align-items:center;gap:6px;padding:4px 9px;border-radius:8px;background:rgba(255,255,255,.07);border:1px solid rgba(255,255,255,.16);font-size:13.5px;font-weight:700;color:#eef4fc;line-height:1.15;white-space:nowrap}
  .flag-svg{width:21px;height:14px;border-radius:3px;flex-shrink:0;display:inline-block;vertical-align:middle;box-shadow:0 0 0 1px rgba(255,255,255,.18)}
  /* Toolbar */
  .bar{display:flex;align-items:center;justify-content:space-between;gap:10px;margin:20px 0 14px;flex-wrap:wrap}
  .bar-cnt{font-size:16px;color:var(--muted)} .bar-cnt strong{color:var(--text);font-size:17px}
  .reset-btn{border:1px solid var(--border);background:transparent;color:var(--muted);padding:9px 15px;min-height:42px;border-radius:10px;font-size:14.5px;font-weight:700;cursor:pointer}
  .reset-btn:hover{border-color:var(--border-h);color:var(--text)}
  /* Cards */
  .grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}
  .card{background:var(--card);border:1px solid var(--border);border-radius:var(--r);padding:18px;display:flex;flex-direction:column;gap:12px;transition:.16s;min-width:0}
  .card:hover{border-color:var(--border-h);background:var(--card-h);transform:translateY(-2px)}
  .card-top{display:flex;align-items:flex-start;justify-content:space-between;gap:8px;flex-wrap:wrap}
  .badges{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
  .bd{font-size:13px;font-weight:700;padding:4px 9px;border-radius:8px;white-space:nowrap;line-height:1.25}
  .bd.open{background:var(--green-bg);color:#8af5cb}
  .bd.closing_soon{background:var(--amber-bg);color:#ffd88a}
  .bd.urgent{background:var(--red-bg);color:#ffb0b0}
  .bd.rolling{background:var(--blue-bg);color:#a3ceff}
  .bd.upcoming{background:var(--purple-bg);color:#d0c4ff}
  .bd.type{background:rgba(255,255,255,.08);color:#e2ebf6}
  .bd.foreign{background:rgba(45,212,191,.17);color:#a7f8ec}
  .bd.visa{background:rgba(167,139,250,.19);color:#e4ddff}
  .bd.krorig{background:rgba(245,176,65,.14);color:#ffea9e;border:1px solid rgba(245,176,65,.3)}
  .bd.amt{background:rgba(34,197,139,.12);color:#b0f7d7;border:1px solid rgba(34,197,139,.28)}
  .dday{font-size:14.5px;font-weight:800;color:var(--text);white-space:nowrap;padding-top:3px}
  .dday.hot{color:var(--red)} .dday.warn{color:var(--amber)}
  .card h3{margin:0;font-size:18.5px;line-height:1.42;letter-spacing:-.015em;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
  .card h3 a{color:var(--text)}
  .agency{font-size:15px;color:var(--blue);font-weight:700;line-height:1.4}
  .summary{margin:0;font-size:15.5px;color:var(--muted);line-height:1.58;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
  /* Submission format badge on card */
  .subfmt-btn{border:1px solid rgba(88,166,255,.36);background:rgba(88,166,255,.1);color:#d7e9ff;border-radius:10px;padding:9px 12px;font-size:14.5px;font-weight:700;cursor:pointer;display:flex;align-items:center;justify-content:space-between;gap:8px;text-align:left;transition:.15s;min-height:44px}
  .subfmt-btn:hover{background:rgba(88,166,255,.2);border-color:var(--blue)}
  .subfmt-btn.sf-psst{border-color:rgba(34,197,139,.38);background:rgba(34,197,139,.12);color:#c7fae3}
  .subfmt-btn.sf-ir_deck{border-color:rgba(167,139,250,.4);background:rgba(167,139,250,.12);color:#eae2ff}
  .subfmt-btn.sf-rfp_tender{border-color:rgba(245,176,65,.4);background:rgba(245,176,65,.12);color:#ffebb0}
  .subfmt-btn.sf-visa_plan{border-color:rgba(45,212,191,.4);background:rgba(45,212,191,.12);color:#bcf7ee}
  .subfmt-arrow{opacity:.9;font-size:13.5px;flex-shrink:0}
  .card-meta{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:14.5px;color:var(--soft);margin-top:auto;padding-top:10px;border-top:1px solid rgba(255,255,255,.08);line-height:1.55}
  .card-meta span strong{color:#dae4f2;font-weight:700}
  .card-actions{display:flex;gap:9px}
  .btn{flex:1;height:48px;border-radius:11px;border:1px solid var(--border);background:var(--surface);color:var(--text);font-size:15px;font-weight:700;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:6px;transition:.15s}
  .btn:hover{border-color:var(--border-h);text-decoration:none}
  .btn.pri{background:var(--green);border-color:var(--green);color:#04131c}
  .btn.pri:hover{filter:brightness(1.06)}
  .btn.guide{background:rgba(88,166,255,.16);border-color:rgba(88,166,255,.42);color:#e2f0ff}
  .more-wrap{display:flex;justify-content:center;margin-top:22px}
  .more-btn{border:1px solid var(--border-h);background:var(--surface);color:var(--text);border-radius:12px;padding:13px 26px;min-height:48px;font-size:15.5px;font-weight:700;cursor:pointer}
  .more-btn:hover{background:var(--card-h)}
  /* Empty */
  .empty{grid-column:1/-1;background:var(--surface);border:1px dashed var(--border-h);border-radius:var(--r);padding:44px 20px;text-align:center;color:var(--muted);font-size:16px}
  .empty h3{margin:0 0 8px;color:var(--text);font-size:20px}
  /* Modal */
  .modal-bg{position:fixed;inset:0;z-index:80;background:rgba(2,6,14,.8);backdrop-filter:blur(6px);display:none;align-items:center;justify-content:center;padding:14px}
  .modal-bg.open{display:flex}
  .modal{width:100%;max-width:820px;max-height:92vh;overflow:auto;background:var(--surface);border:1px solid var(--border-h);border-radius:16px;padding:24px}
  .modal.wide{max-width:1020px}
  .modal-hd{display:flex;justify-content:space-between;align-items:flex-start;gap:12px}
  .modal-hd h2{margin:8px 0 0;font-size:23px;line-height:1.38}
  .modal-x{border:0;background:rgba(255,255,255,.1);color:var(--text);width:46px;height:46px;border-radius:11px;font-size:24px;cursor:pointer;flex-shrink:0}
  .modal-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:11px;margin:16px 0}
  .kv{background:var(--bg);border:1px solid var(--border);border-radius:11px;padding:12px 14px}
  .kv .k{font-size:13px;color:var(--soft);font-weight:700}
  .kv .v{font-size:15.5px;color:var(--text);margin-top:4px;line-height:1.48;word-break:break-word}
  .subfmt-box{background:rgba(88,166,255,.1);border:1px solid rgba(88,166,255,.34);border-radius:12px;padding:15px 16px;margin:14px 0;display:flex;flex-direction:column;gap:9px;font-size:15px}
  .subfmt-box.sf-psst{background:rgba(34,197,139,.1);border-color:rgba(34,197,139,.38)}
  .subfmt-box.sf-ir_deck{background:rgba(167,139,250,.11);border-color:rgba(167,139,250,.38)}
  .subfmt-box.sf-rfp_tender{background:rgba(245,176,65,.1);border-color:rgba(245,176,65,.38)}
  .subfmt-box.sf-visa_plan{background:rgba(45,212,191,.1);border-color:rgba(45,212,191,.38)}
  .subfmt-box-hd{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
  .subfmt-box p{margin:0;font-size:14.5px;color:var(--muted);line-height:1.55}
  .sec{margin-top:18px}
  .sec h4{margin:0 0 9px;font-size:16px;color:#e6eef9}
  .sec ul{margin:0;padding-left:20px;color:var(--muted);font-size:15px;line-height:1.65}
  .orig-hint{margin-top:12px;font-size:14px;color:#ffea9e;background:rgba(245,176,65,.1);border:1px solid rgba(245,176,65,.28);border-radius:10px;padding:9px 13px}
  .chips-row{display:flex;flex-wrap:wrap;gap:7px;margin-top:6px}
  .mini-chip{font-size:13.5px;padding:4px 10px;border-radius:8px;background:rgba(255,255,255,.07);border:1px solid var(--border);color:#e2ebf7}
  .mini-chip.ok{background:var(--green-bg);border-color:rgba(34,197,139,.34);color:#a7f8d6}
  .visa-card{background:var(--bg);border:1px solid rgba(167,139,250,.38);border-radius:11px;padding:13px 15px;margin-bottom:9px}
  .visa-card .v-tag{display:inline-block;font-size:13.5px;font-weight:700;color:#e4ddff;background:rgba(167,139,250,.2);padding:3px 9px;border-radius:7px;margin-bottom:6px}
  .visa-card .v-req{font-size:15px;color:var(--text);font-weight:600;line-height:1.5}
  .visa-card .v-rsn{font-size:14px;color:var(--muted);margin-top:5px;line-height:1.5}
  .disq-item{margin-bottom:8px;list-style:none;margin-left:-20px;padding:10px 12px;border-radius:10px;border:1px solid var(--border);background:var(--bg);font-size:14.5px;line-height:1.5}
  .disq-badge{display:inline-block;font-size:12.5px;font-weight:800;padding:2px 8px;border-radius:6px;margin-right:7px;vertical-align:middle}
  .disq-badge.hard{background:var(--red-bg);color:#ffb0b0}
  .disq-badge.check{background:var(--amber-bg);color:#ffd88a}
  /* Guide Modal */
  .guide-ctx{background:var(--bg);border:1px solid var(--border-h);border-radius:12px;padding:14px 16px;margin:14px 0;display:flex;flex-direction:column;gap:8px;font-size:15px}
  .guide-urgency{font-size:14px;font-weight:700;padding:8px 12px;border-radius:9px;background:rgba(248,113,113,.14);color:#ffb0b0;border:1px solid rgba(248,113,113,.32);line-height:1.5}
  .guide-urgency.plan{background:rgba(34,197,139,.12);color:#a7f8d8;border-color:rgba(34,197,139,.32)}
  .gtabs{display:flex;gap:8px;flex-wrap:wrap;margin:16px 0}
  .gtab{border:1px solid var(--border);background:var(--bg);color:var(--muted);border-radius:10px;padding:10px 16px;min-height:44px;font-size:14.5px;font-weight:700;cursor:pointer}
  .gtab.on{background:var(--blue-bg);border-color:var(--blue);color:#e2f0ff}
  .table-wrap{width:100%;overflow-x:auto;-webkit-overflow-scrolling:touch;margin:8px 0 14px}
  .gtable{width:100%;border-collapse:collapse;font-size:14.5px;margin:0;min-width:520px}
  .gtable th,.gtable td{border:1px solid var(--border);padding:10px 12px;text-align:left;vertical-align:top;line-height:1.55}
  .gtable th{background:var(--bg);color:#e6eef9;font-weight:700}
  .gtable tr.hl td{background:rgba(34,197,139,.1)}
  .ex-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:12px 0}
  .ex-box{border-radius:12px;padding:14px;border:1px solid var(--border);background:var(--bg);font-size:14.5px;line-height:1.6}
  .ex-box.bad{border-color:rgba(248,113,113,.38);background:rgba(248,113,113,.07)}
  .ex-box.good{border-color:rgba(34,197,139,.38);background:rgba(34,197,139,.07)}
  .tpl-pre{background:var(--bg);border:1px solid var(--border);border-radius:11px;padding:14px;font-size:14px;line-height:1.6;white-space:pre-wrap;color:#e6eef9;max-height:300px;overflow:auto}
  .copy-row{display:flex;gap:9px;flex-wrap:wrap;margin:10px 0}
  .chk-list{display:flex;flex-direction:column;gap:9px;margin-top:10px}
  .chk-item{display:flex;align-items:flex-start;gap:11px;background:var(--bg);border:1px solid var(--border);border-radius:11px;padding:12px 14px;cursor:pointer;font-size:14.5px;line-height:1.5}
  .chk-item input{width:20px;height:20px;margin-top:2px;accent-color:var(--green);flex-shrink:0}
  .lint-ta{width:100%;min-height:120px;background:var(--bg);border:1px solid var(--border);border-radius:11px;color:var(--text);padding:12px 14px;font-size:15px;line-height:1.55;resize:vertical}
  .lint-out{margin-top:10px;font-size:14px;line-height:1.6;padding:12px 14px;border-radius:11px;background:var(--bg);border:1px solid var(--border)}
  .warn-box{background:rgba(245,176,65,.09);border:1px solid rgba(245,176,65,.3);border-radius:11px;padding:12px 14px;font-size:14px;color:#ffea9e;line-height:1.55;margin-top:12px}
  footer{margin-top:36px;padding-top:20px;border-top:1px solid var(--border);display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;font-size:14px;color:var(--soft)}
  @media (max-width:1180px){.kpis{grid-template-columns:repeat(3,minmax(0,1fr))}.grid{grid-template-columns:repeat(2,minmax(0,1fr))}.selects{grid-template-columns:repeat(2,minmax(0,1fr))}}
  @media (max-width:640px){
    .wrap{padding:0 12px 56px}
    .hdr{padding:10px 12px}
    .nav-link{padding:7px 10px;font-size:13.5px;min-height:44px}
    .lang-switch button{min-height:44px;padding:8px 14px;font-size:14px}
    .kpis{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
    .kpi{padding:12px 13px;min-height:74px}
    .kpi .k-lbl{font-size:13.5px}
    .kpi .k-val{font-size:25px}
    .grid{grid-template-columns:1fr;gap:13px}
    .selects,html.large-mode .selects{grid-template-columns:minmax(0,1fr)}
    .fld select{min-height:48px;font-size:15px}
    .pill{min-height:44px;padding:9px 14px;font-size:14px}
    .clear-x{width:44px;height:44px;right:2px}
    .modal{padding:18px}
    .modal-x{width:46px;height:46px}
    .modal-hd h2{font-size:20px}
    .modal-grid,.ex-grid{grid-template-columns:1fr}
    .card h3{font-size:18px}
    .summary{font-size:15.5px}
    .card-meta{font-size:14px}
    .card-actions{flex-direction:column}
    .card-actions .btn{flex:0 0 auto;width:100%;height:48px}
    .subfmt-btn{min-height:44px}
    .reset-btn{min-height:44px}
    .gtab{min-height:44px}
    #mOpenGuideBtn{min-height:44px !important}
    .scope-note{font-size:13px;padding:6px 10px}
  }
  /* One-tap Large Text ("크게 보기") Mode */
  html.large-mode,html.large-mode body{font-size:18px}
  html.large-mode .hero h1{font-size:clamp(32px,4.8vw,48px)}
  html.large-mode .hero p{font-size:clamp(18px,2.1vw,21px)}
  html.large-mode .live-dot{font-size:16px}
  html.large-mode .scope-note{font-size:15.5px;padding:9px 14px}
  html.large-mode .kpis{grid-template-columns:repeat(3,minmax(0,1fr));gap:13px}
  html.large-mode .kpi{min-height:96px;padding:16px 18px}
  html.large-mode .kpi .k-lbl{font-size:16px}
  html.large-mode .kpi .k-val{font-size:34px}
  html.large-mode .search-wrap input{height:58px;font-size:18.5px;padding-left:48px}
  html.large-mode .grp-lbl{font-size:15.5px}
  html.large-mode .pill{font-size:16.5px;min-height:48px;padding:10px 16px}
  html.large-mode .pill .cnt{font-size:14.5px}
  html.large-mode .fld label{font-size:15.5px}
  html.large-mode .fld select{height:54px;font-size:17px}
  html.large-mode .bar-cnt{font-size:18px}
  html.large-mode .bar-cnt strong{font-size:19.5px}
  html.large-mode .reset-btn{font-size:16px;min-height:48px;padding:10px 18px}
  html.large-mode .grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}
  html.large-mode .card{padding:22px;gap:14px}
  html.large-mode .flag-chip{font-size:15.5px;padding:5px 11px}
  html.large-mode .flag-svg{width:24px;height:16px}
  html.large-mode .bd{font-size:14.5px;padding:5px 10px}
  html.large-mode .dday{font-size:16.5px}
  html.large-mode .card h3{font-size:22px;line-height:1.44;-webkit-line-clamp:3}
  html.large-mode .agency{font-size:17px}
  html.large-mode .summary{font-size:18px;line-height:1.62;-webkit-line-clamp:4}
  html.large-mode .subfmt-btn{font-size:16.5px;min-height:50px;padding:11px 14px}
  html.large-mode .subfmt-arrow{font-size:15px}
  html.large-mode .card-meta{font-size:16.5px;line-height:1.6}
  html.large-mode .btn{height:54px;font-size:17px}
  html.large-mode .more-btn{font-size:17.5px;min-height:54px}
  html.large-mode .modal-hd h2{font-size:26px}
  html.large-mode .kv .k{font-size:15px}
  html.large-mode .kv .v{font-size:17.5px}
  html.large-mode .subfmt-box{font-size:17px}
  html.large-mode .subfmt-box p{font-size:16.5px}
  html.large-mode .sec h4{font-size:18.5px}
  html.large-mode .sec ul,html.large-mode .disq-item{font-size:17.5px}
  html.large-mode .disq-badge{font-size:14px}
  html.large-mode .mini-chip,html.large-mode .visa-card .v-tag{font-size:15px}
  html.large-mode .visa-card .v-req{font-size:17.5px}
  html.large-mode .visa-card .v-rsn,html.large-mode .orig-hint{font-size:16px}
  html.large-mode .gtab{font-size:16.5px;min-height:50px}
  html.large-mode .gtable,html.large-mode .ex-box,html.large-mode .chk-item,html.large-mode .lint-out{font-size:16.5px}
  html.large-mode .tpl-pre{font-size:16px;max-height:360px}
  html.large-mode .lint-ta{font-size:17px}
  html.large-mode .warn-box,html.large-mode footer{font-size:15.5px}
  @media (max-width:900px){html.large-mode .grid{grid-template-columns:1fr}}
  @media (max-width:640px){
    html.large-mode .kpis{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
    html.large-mode .kpi .k-lbl{font-size:14.5px}
    html.large-mode .kpi .k-val{font-size:28px}
    html.large-mode .card{padding:18px}
    html.large-mode .card h3{font-size:20px}
    html.large-mode .summary{font-size:17px}
    html.large-mode .card-meta{font-size:15.5px}
    html.large-mode .pill{font-size:15.5px}
    html.large-mode .scope-note{font-size:14px}
  }
</style>
</head>
<body>
<header>
  <div class="hdr">
    <a class="brand" href="/">
      <span class="logo">S</span>
      <span>SeedNow</span>
    </a>
    <div class="hdr-right">
      <button class="nav-link nav-guide" id="openGuideBtn" type="button">📘 Writing Guide</button>
      <button class="nav-link nav-large" id="btnLarge" type="button" aria-pressed="false">🔍 Large Text</button>
      <a class="nav-link" href="/v1/active.json" target="_blank" rel="noopener">JSON</a>
      <a class="nav-link" href="/v1/upcoming.json" target="_blank" rel="noopener">Upcoming</a>
      <a class="nav-link" href="/v1/feeds/active.xml" target="_blank" rel="noopener">RSS</a>
      <a class="nav-link" href="/v1/feeds/deadlines.ics" target="_blank" rel="noopener">iCal</a>
      <a class="nav-link" href="https://github.com/Sysruna/seednow" target="_blank" rel="noopener">GitHub</a>
      <div class="lang-switch" role="group" aria-label="Language">
        <button id="btnEn" type="button">EN</button>
        <button id="btnKo" type="button">한국어</button>
      </div>
    </div>
  </div>
</header>

<div class="wrap">
  <section class="hero">
    <h1 id="heroTitle">Find active startup support at a glance</h1>
    <p id="heroSub">Startup grants, cloud credits, office spaces, accelerators, tenders, and visas — expired or discontinued items are automatically removed.</p>
    <div class="live-row">
      <div class="live-dot"><span class="dot"></span><span id="metaLine">Loading live verified programs…</span></div>
      <div class="scope-note" id="scopeLine"></div>
    </div>
  </section>

  <section class="kpis" id="kpis">
    <button class="kpi on" data-status="all" type="button"><div class="k-lbl" id="kAllL">Active Total</div><div class="k-val" id="kAll">-</div></button>
    <button class="kpi red due-urgent" data-status="due_48h" type="button"><div class="k-lbl" id="kDueL">Due Today / Tomorrow</div><div class="k-val" id="kDue">-</div></button>
    <button class="kpi warn" data-status="closing_soon" type="button"><div class="k-lbl" id="kSoonL">Closing Soon (D-7)</div><div class="k-val" id="kSoon">-</div></button>
    <button class="kpi good" data-status="open" type="button"><div class="k-lbl" id="kOpenL">Open Now</div><div class="k-val" id="kOpen">-</div></button>
    <button class="kpi blue" data-status="rolling" type="button"><div class="k-lbl" id="kRollL">Always Open / Rolling</div><div class="k-val" id="kRoll">-</div></button>
    <button class="kpi purp" data-status="upcoming" type="button"><div class="k-lbl" id="kUpL">Upcoming</div><div class="k-val" id="kUp">-</div></button>
  </section>

  <section class="panel">
    <div class="search-wrap">
      <span class="search-ic">⌕</span>
      <input id="q" type="search" placeholder="Search by idea, country, PSST, visa, agency, or keyword…">
      <button id="clearQ" class="clear-x" type="button" aria-label="Clear search">×</button>
    </div>

    <div>
      <div class="grp-lbl" id="lblScope">Country / Region</div>
      <div class="pills" id="scopePills"></div>
    </div>

    <div>
      <div class="grp-lbl" id="lblTopic">Topic / Business Field</div>
      <div class="pills" id="topicPills"></div>
    </div>

    <div>
      <div class="grp-lbl" id="lblType">Support Type</div>
      <div class="pills" id="typePills"></div>
    </div>

    <div class="selects">
      <div class="fld">
        <label for="selStage" id="lblStage">Business Stage</label>
        <select id="selStage"></select>
      </div>
      <div class="fld">
        <label for="selRegion" id="lblRegion">Region</label>
        <select id="selRegion"></select>
      </div>
      <div class="fld">
        <label for="selNat" id="lblNat">Applicant Eligibility</label>
        <select id="selNat"></select>
      </div>
      <div class="fld">
        <label for="selSort" id="lblSort">Sort By</label>
        <select id="selSort"></select>
        <div class="sort-hint" id="sortHint"></div>
      </div>
    </div>
  </section>

  <div class="bar">
    <div class="bar-cnt" id="resCnt">Showing <strong>-</strong> programs</div>
    <div style="display:flex;gap:8px;flex-wrap:wrap">
      <button class="pill quick-foreign" id="quickForeignBtn" type="button">🌍 Foreign Eligible</button>
      <button class="reset-btn" id="resetBtn" type="button">Reset Filters</button>
    </div>
  </div>

  <main class="grid" id="grid"></main>
  <div class="more-wrap" id="moreWrap" style="display:none">
    <button class="more-btn" id="moreBtn" type="button"></button>
  </div>

  <footer>
    <div id="footL">SeedNow · Code Apache-2.0 · Data CC BY 4.0 · Periodic automated verification (not legal advice).</div>
    <div><a href="/guide" id="footGuide">Writing Guide (PSST vs IR)</a> · <a href="/v1/active.json">active.json</a> · <a href="/v1/upcoming.json">upcoming.json</a> · <a href="/v1/feeds/deadlines.ics">deadlines.ics</a></div>
  </footer>
</div>

<!-- Program Detail Modal -->
<div class="modal-bg" id="modalBg" role="dialog" aria-modal="true">
  <div class="modal" id="modal">
    <div class="modal-hd">
      <div>
        <div class="badges" id="mBadges"></div>
        <h2 id="mTitle"></h2>
      </div>
      <button class="modal-x" id="mClose" type="button" aria-label="Close">×</button>
    </div>
    <div class="orig-hint" id="mOrigHint" style="display:none"></div>
    <p class="summary" id="mSummary" style="margin-top:12px;-webkit-line-clamp:unset"></p>

    <div class="subfmt-box" id="mSubFmtBox">
      <div class="subfmt-box-hd">
        <strong id="mSubFmtTitle"></strong>
        <button class="btn guide" id="mOpenGuideBtn" type="button" style="flex:0 0 auto;padding:0 14px;height:38px"></button>
      </div>
      <p id="mSubFmtTip"></p>
    </div>

    <div class="modal-grid" id="mGrid"></div>
    <div class="sec" id="mCaveatsSec"><h4 id="mCavH">Important Notes</h4><ul id="mCaveats"></ul></div>
    <div class="sec" id="mDisqSec"><h4 id="mDisqH">Restrictions &amp; Checks</h4><ul id="mDisq"></ul></div>
    <div class="sec" id="mVisaSec" style="display:none"><h4 id="mVisaH">Visa Requirements</h4><div id="mVisa"></div></div>
    <div class="sec"><h4 id="mSrcH">Official Sources</h4><ul id="mSrc"></ul></div>
    <div class="card-actions" style="margin-top:18px">
      <a class="btn pri" id="mApply" target="_blank" rel="noopener">Open Official Notice ↗</a>
      <button class="btn" id="mClose2" type="button">Close</button>
    </div>
  </div>
</div>

<!-- Interactive Writing Guide Modal (PSST vs IR + Draft Linter + Checklist) -->
<div class="modal-bg" id="guideBg" role="dialog" aria-modal="true">
  <div class="modal wide" id="guideModal">
    <div class="modal-hd">
      <div>
        <div class="badges" id="gBadges"></div>
        <h2 id="gTitle">Writing Guide — PSST vs IR &amp; Submission Formats</h2>
      </div>
      <button class="modal-x" id="gClose" type="button" aria-label="Close">×</button>
    </div>
    <div class="guide-ctx" id="gCtx" style="display:none"></div>
    <div class="gtabs" id="gTabs">
      <button class="gtab on" data-gtab="compare" type="button" id="gTab1">1. PSST vs IR · Strategy</button>
      <button class="gtab" data-gtab="template" type="button" id="gTab2">2. Format Formula · Copy</button>
      <button class="gtab" data-gtab="check" type="button" id="gTab3">3. Draft Linter · Checklist</button>
    </div>
    <div id="gBody"></div>
    <div class="warn-box" id="gDisclaimer"></div>
    <div class="card-actions" style="margin-top:14px">
      <button class="btn" id="gClose2" type="button">Close</button>
    </div>
  </div>
</div>

<script>
const FLAG_SVG = {
  KR: '<svg class="flag-svg" viewBox="0 0 24 16" aria-hidden="true"><rect width="24" height="16" fill="#fff"/><g stroke="#111" stroke-width=".9"><path d="M4 3.2l2.6-1.7M4.6 4.1l2.6-1.7M5.2 5l2.6-1.7"/><path d="M16.2 12.7l2.6-1.7M16.8 13.6l2.6-1.7M17.4 14.5l2.6-1.7"/><path d="M16.2 3.3l2.6 1.7M17.4 1.5l2.6 1.7M16.8 2.4l1.1.7M18.3 3.4l1.1.7"/><path d="M4 12.8l2.6 1.7M5.2 11l2.6 1.7M4.6 11.9l1.1.7M6.1 12.9l1.1.7"/></g><circle cx="12" cy="8" r="3.6" fill="#cd2e3a"/><path d="M8.4 8a3.6 3.6 0 007.2 0 1.8 1.8 0 00-3.6 0 1.8 1.8 0 01-3.6 0z" fill="#0047a0"/></svg>',
  US: '<svg class="flag-svg" viewBox="0 0 24 16" aria-hidden="true"><rect width="24" height="16" fill="#fff"/><path fill="#b22234" d="M0 0h24v1.6H0zm0 3.2h24v1.6H0zm0 3.2h24v1.6H0zm0 3.2h24v1.6H0zm0 3.2h24v1.6H0z"/><rect width="10.5" height="8.5" fill="#3c3b6e"/><g fill="#fff"><circle cx="2" cy="2" r=".6"/><circle cx="4.5" cy="2" r=".6"/><circle cx="7" cy="2" r=".6"/><circle cx="9.2" cy="2" r=".6"/><circle cx="3.2" cy="4.2" r=".6"/><circle cx="5.8" cy="4.2" r=".6"/><circle cx="8.2" cy="4.2" r=".6"/><circle cx="2" cy="6.4" r=".6"/><circle cx="4.5" cy="6.4" r=".6"/><circle cx="7" cy="6.4" r=".6"/><circle cx="9.2" cy="6.4" r=".6"/></g></svg>',
  EU: '<svg class="flag-svg" viewBox="0 0 24 16" aria-hidden="true"><rect width="24" height="16" fill="#003399"/><g fill="#ffcc00"><circle cx="12" cy="3.2" r=".75"/><circle cx="14.4" cy="3.8" r=".75"/><circle cx="16.2" cy="5.6" r=".75"/><circle cx="16.8" cy="8" r=".75"/><circle cx="16.2" cy="10.4" r=".75"/><circle cx="14.4" cy="12.2" r=".75"/><circle cx="12" cy="12.8" r=".75"/><circle cx="9.6" cy="12.2" r=".75"/><circle cx="7.8" cy="10.4" r=".75"/><circle cx="7.2" cy="8" r=".75"/><circle cx="7.8" cy="5.6" r=".75"/><circle cx="9.6" cy="3.8" r=".75"/></g></svg>',
  JP: '<svg class="flag-svg" viewBox="0 0 24 16" aria-hidden="true"><rect width="24" height="16" fill="#fff"/><circle cx="12" cy="8" r="4.5" fill="#bc002d"/></svg>',
  SG: '<svg class="flag-svg" viewBox="0 0 24 16" aria-hidden="true"><rect width="24" height="8" fill="#ef3340"/><rect y="8" width="24" height="8" fill="#fff"/><circle cx="6.2" cy="4.1" r="2.7" fill="#fff"/><circle cx="7.3" cy="4.1" r="2.3" fill="#ef3340"/><g fill="#fff"><circle cx="8.6" cy="2.6" r=".42"/><circle cx="9.9" cy="3.7" r=".42"/><circle cx="9.4" cy="5.2" r=".42"/><circle cx="7.8" cy="5.2" r=".42"/><circle cx="7.4" cy="3.7" r=".42"/></g></svg>',
  GLOBAL: '<svg class="flag-svg" viewBox="0 0 24 16" aria-hidden="true"><rect width="24" height="16" fill="#0f3460"/><circle cx="12" cy="8" r="5.5" fill="none" stroke="#38bdf8" stroke-width="1.2"/><ellipse cx="12" cy="8" rx="2.6" ry="5.5" fill="none" stroke="#7dd3fc" stroke-width="1"/><line x1="6.5" y1="8" x2="17.5" y2="8" stroke="#7dd3fc" stroke-width="1"/><line x1="7.6" y1="5.2" x2="16.4" y2="5.2" stroke="#38bdf8" stroke-width=".8"/><line x1="7.6" y1="10.8" x2="16.4" y2="10.8" stroke="#38bdf8" stroke-width=".8"/></svg>'
};

const COUNTRY_META = {
  KR: { code:'KR', ko:'대한민국', en:'South Korea' },
  US: { code:'US', ko:'미국', en:'United States' },
  EU: { code:'EU', ko:'유럽연합', en:'European Union' },
  JP: { code:'JP', ko:'일본', en:'Japan' },
  SG: { code:'SG', ko:'싱가포르', en:'Singapore' },
  GLOBAL: { code:'GLOBAL', ko:'다국적', en:'Worldwide' }
};

const TOPICS = [
  { id: 'all', en: 'All Topics', ko: '전체 분야' },
  { id: 'ai_tech', en: 'AI · Cloud · Deep Tech', ko: 'AI · 클라우드 · 딥테크', domains: ['기술개발(R&D)','R&D'], kw: ['ai','인공지능','클라우드','cloud','gpu','데이터','소프트웨어','iot','sw','반도체','바이오','로봇','r&d','딥테크','quantum','cyber','digital'] },
  { id: 'biz', en: 'Commercialization & Sales', ko: '사업화 · 판로 · 홍보', domains: ['사업화','판로ㆍ해외진출','수출','경영'], kw: ['사업화','마케팅','판로','수출','해외진출','홍보','브랜드','매출','패키지','전시','상담회','경영','export'] },
  { id: 'space', en: 'Office & Incubator', ko: '사무공간 · 입주 · 보육', domains: ['시설ㆍ공간ㆍ보육'], kw: ['입주','공간','센터','보육','사무실','코워킹','incubator','coworking','space'] },
  { id: 'edu', en: 'Education & Mentoring', ko: '교육 · 멘토링 · 행사', domains: ['멘토링ㆍ컨설팅ㆍ교육','행사ㆍ네트워크','인력'], kw: ['교육','멘토링','컨설팅','특강','세미나','경진대회','해커톤','네트워킹','워크숍','캠프','부트캠프','인력','채용'] },
  { id: 'tender', en: 'Public Tenders & RFP', ko: '공공 입찰 · 계약 (RFP)', domains: ['procurement','tender'], kw: ['tender','rfp','contract','procurement','solicitation','입찰','조달','계약','용역'] },
  { id: 'global', en: 'Global & Visa', ko: '글로벌 · 해외 · 비자', domains: ['글로벌'], kw: ['글로벌','비자','visa','해외','global','y combinator','japan','일본','singapore','싱가포르','d-8-4','entrepass'] },
  { id: 'general', en: 'General (Any Field)', ko: '분야 무관 (일반)', domains: ['전 분야'] }
];

const TYPES = [
  { id: 'all', en: 'All Types', ko: '전체 유형' },
  { id: 'grant', en: 'Grants & Programs', ko: '지원금 · 사업' },
  { id: 'subsidy', en: 'Subsidies & Benefits', ko: '보조금 · 혜택' },
  { id: 'other', en: 'Contract / Tender', ko: '입찰 · 계약' },
  { id: 'credit', en: 'Cloud Credits', ko: '클라우드 크레딧' },
  { id: 'accelerator_program', en: 'Accelerators', ko: '액셀러레이터' },
  { id: 'visa_program', en: 'Startup Visas', ko: '스타트업 비자' },
  { id: 'equity_investment', en: 'Equity Investment', ko: '지분 투자' },
  { id: 'in_kind', en: 'In-Kind / Perks', ko: '현물 · 바우처' }
];

const STAGES = [
  { id: 'all', en: 'All Stages', ko: '전체 단계' },
  { id: 'pre_seed', en: 'Pre-Startup / Idea', ko: '예비 창업자' },
  { id: 'seed', en: 'Seed / < 1 yr', ko: '초기 · 1년 미만' },
  { id: 'early_3y', en: 'Early (< 3 yrs)', ko: '창업 3년 미만' },
  { id: 'growth_7y', en: 'Growth (< 7 yrs)', ko: '도약 (7년 미만)' },
  { id: 'sme_all', en: 'All SMEs / Any', ko: '전 기업 · 무관' }
];

const NATS = [
  { id: 'all', en: 'All Applicants', ko: '전체 대상' },
  { id: 'foreign', en: 'Foreign / Global Eligible', ko: '외국인 · 해외 법인 가능' },
  { id: 'kr_entity', en: 'Korea-Registered Only', ko: '국내 법인 · 창업자 전용' }
];

const SYNONYMS = [
  ['비자','visa','d-8-4','entrepass','startup visa','특정활동','特定活動'],
  ['외국인','foreign','foreign_national','foreign_entity','국적 무관'],
  ['크레딧','credit','aws','gcp','azure','cloudflare','nvidia','notion'],
  ['입주','공간','space','office','incubator','보육'],
  ['결격','제한','제외','체납','기선정','기지원','disqualifier'],
  ['입찰','조달','계약','tender','rfp','procurement','sam.gov','sedia'],
  ['psst','사업계획서','개조식']
];

const TYPE_MAP = {
  grant: { en: 'Grant / Program', ko: '지원금·사업' },
  subsidy: { en: 'Subsidy / Benefit', ko: '보조금·혜택' },
  other: { en: 'Contract / Tender', ko: '입찰·계약' },
  credit: { en: 'Cloud Credit', ko: '크레딧' },
  accelerator_program: { en: 'Accelerator', ko: '액셀러레이터' },
  visa_program: { en: 'Startup Visa', ko: '창업 비자' },
  equity_investment: { en: 'Investment', ko: '지분 투자' },
  in_kind: { en: 'In-Kind / Perks', ko: '현물·바우처' }
};

const SUBMIT_FORMATS = {
  psst: {
    ko: 'PSST 개조식 사업계획서', en: 'PSST Structured Plan', icon: '📋',
    tipKo: '정부지원 표준(Problem·Solution·Scale-up·Team) 양식입니다. □→◦→- 개조식 위계, 수치·출처, 예산 표 합계 일치를 중심으로 작성하세요.',
    tipEn: 'Standard Korean gov-grant format (Problem·Solution·Scale-up·Team). Use concise bullet hierarchy, verifiable numbers/sources, and exact budget table totals.'
  },
  kr_form: {
    ko: '온라인 신청서 · 자격증빙', en: 'Online Form & Proof Docs', icon: '🧾',
    tipKo: '장문 사업계획서보다 지원 자격(소득·업력·소재지·증빙서류) 충족 여부와 정확한 접수 기간·온라인 신청 항목 확인이 핵심입니다.',
    tipEn: 'Focus on eligibility verification documents (business registration, location, criteria) and submitting the official online form before cutoff.'
  },
  ir_deck: {
    ko: 'IR 피치덱 · 창업팀 지원서', en: 'IR Pitch Deck & Founder Form', icon: '🚀',
    tipKo: '심사위원용 PSST가 아닌 투자자용 스토리텔링(시장 규모·트랙션·유닛 이코노믹스·팀 경쟁력) 10~15장 피치덱 + 짧은 영문 지원서가 적합합니다.',
    tipEn: 'Use a 10–15 slide investor pitch deck (traction, market, unit economics, team) plus concise founder answers — not a verbose gov-grant doc.'
  },
  cloud_verify: {
    ko: '법인 도메인 · 라이브 제품 인증', en: 'Domain & Live Product Verify', icon: '⚡',
    tipKo: '회사 공식 이메일(도메인), 작동하는 웹사이트/MVP URL, 법인/투자사 추천 코드(해당 시)만 준비하면 빠르게 신청할 수 있습니다.',
    tipEn: 'Prepare a custom company domain email, live product/MVP URL, and affiliation/investor code if applicable.'
  },
  us_sf424: {
    ko: 'SF-424 · 프로젝트 내러티브', en: 'SF-424 & Project Narrative', icon: '📑',
    tipKo: 'SAM.gov/UEI 등록을 선행하고, Grants.gov 표준 SF-424 양식과 Project Narrative(배경·수행계획·예산 정당성)를 영문으로 준비하세요.',
    tipEn: 'Ensure active SAM.gov / UEI registration, then prepare SF-424 forms plus an evidence-backed Project Narrative and budget justification.'
  },
  eu_part_ab: {
    ko: 'EU Part A(폼) · Part B(기술서)', en: 'EU Portal Part A & Part B', icon: '📘',
    tipKo: 'EU Funding & Tenders 포털(PIC 번호)에 Part A(참여기관·예산 폼)와 Part B(Excellence·Impact·Implementation 기술서)를 분리 제출합니다.',
    tipEn: 'Submit via EU Portal (PIC required): Part A structured web forms plus Part B PDF covering Excellence, Impact, and Implementation.'
  },
  rfp_tender: {
    ko: '조달 기술제안서 · 가격입찰(RFP)', en: 'RFP Technical & Price Bid', icon: '🏛️',
    tipKo: '과업지시서(SOW/Terms of Reference)의 필수 요구사항 매트릭스 대응표, 유사 수행실적(레퍼런스), 산출내역서·가격제안서가 핵심입니다.',
    tipEn: 'Map every mandatory Statement of Work requirement in a compliance matrix, backed by past performance references and itemized pricing.'
  },
  visa_plan: {
    ko: '비자 사업계획서 · 요건 증빙', en: 'Visa Plan & Eligibility Docs', icon: '🛂',
    tipKo: '체류자격·자본금·법인 설립·추천기관/지자체 요건 증빙과 함께 현지 고용·매출 실행계획서를 분리 준비하세요.',
    tipEn: 'Prepare legal eligibility proofs (capital, entity, sponsoring agency/municipality) alongside a concrete local execution & hiring plan.'
  }
};

const REGION_EN = {
  '전국':'Korea (Nationwide)','서울':'Seoul','경기':'Gyeonggi','인천':'Incheon','부산':'Busan','대구':'Daegu',
  '광주':'Gwangju','대전':'Daejeon','울산':'Ulsan','세종':'Sejong','강원':'Gangwon','충북':'Chungbuk',
  '충남':'Chungnam','전북':'Jeonbuk','전남':'Jeonnam','경북':'Gyeongbuk','경남':'Gyeongnam','제주':'Jeju',
  '전남광주':'Jeonnam/Gwangju','Global':'Global','Japan':'Japan',
  '전 세계':'Worldwide','미국 (US)':'United States (US)','유럽연합 (EU)':'European Union (EU)',
  '미국':'United States','영국':'United Kingdom','스위스':'Switzerland','싱가포르':'Singapore',
  '인도':'India','멕시코':'Mexico','이스라엘':'Israel','미국 (샌프란시스코)':'US (San Francisco)',
  '미국 (실리콘밸리)':'US (Silicon Valley)','영국 (런던)':'UK (London)','인도 (방갈로르)':'India (Bangalore)',
  '한국 (서울 배치)':'Korea (Seoul)','일본 (METI 인정 지자체·민간 단체별)':'Japan (METI Municipalities)',
  '한국 중심 (글로벌 팀 지원 가능)':'Korea (Global Teams Eligible)'
};

const STAGE_LABEL = {
  pre_seed:{en:'Pre-Startup',ko:'예비 창업'}, seed:{en:'Seed / <1y',ko:'초기(<1년)'},
  early_3y:{en:'Early (<3y)',ko:'3년 미만'}, growth_7y:{en:'Growth (<7y)',ko:'7년 미만'},
  sme_all:{en:'All SMEs',ko:'전 기업·무관'}, any:{en:'Any Stage',ko:'단계 무관'}
};

const UI = {
  en: {
    guideBtn:'📘 Writing Guide',
    largeOff:'🔍 Large Text', largeOn:'✓ Standard Text',
    heroTitle: 'Find active startup support at a glance',
    heroSub: 'Startup grants, cloud credits, office spaces, accelerators, tenders, and visas — expired or discontinued items are automatically removed.',
    loading: 'Loading verified programs…',
    meta: (n, up, ts) => `Periodic check · ${n} active${up ? ` · ${up} upcoming` : ''} · Updated ${ts} · Data CC BY 4.0`,
    scope: (kr, gl) => `Coverage: Korea ${kr} · Global ${gl} — K-Startup · Bizinfo · Gov24 · US Grants.gov/SAM.gov · EU Funding & Tenders · Global Seeds`,
    lblScope:'Country / Region', scopeAll:'All', scopeKr:'Korea', scopeGlobal:'All Global',
    kAll:'Active Total', kDue:'Due Today / Tomorrow', kSoon:'Closing Soon (D-7)', kOpen:'Open Now', kRoll:'Always Open / Rolling', kUp:'Upcoming',
    ph:'Search by idea, country, PSST, visa, agency, or keyword…',
    phShort:'Search country, PSST, visa…',
    lblTopic:'Topic / Business Field', lblType:'Support Type', lblStage:'Business Stage',
    lblRegion:'Region', lblNat:'Applicant Eligibility', lblSort:'Sort By',
    sortOpts:[['deadline','Deadline Soonest'],['newest','Recently Verified'],['title','Title (A–Z)'],['amount','Max Amount (High–Low)']],
    sortAmtHint:'Note: Max funding amounts are currently unstated in upstream APIs — showing deadline order.',
    allRegions:'All Regions',
    showing:(n, isUp) => isUp ? `Showing <strong>${n}</strong> upcoming programs` : `Showing <strong>${n}</strong> active programs`,
    foreignBtn:'Foreign Eligible', reset:'Reset Filters',
    more:(rem) => `Load ${rem} more programs`,
    noResH:'No matching programs found', noResP:'Try relaxing a filter or clearing the search box.',
    noResBtn:'Clear All Filters',
    detail:'Details', openNotice:'Open Official Notice ↗', close:'Close',
    openStart:'Opens', deadline:'Deadline', rolling:'Always open / Rolling', checkNotice:'Check notice',
    noRefund:'No repayment', noEq:'No equity',
    foreignOk:'Foreign Eligible', visaTag:'Visa', krOrig:'KR Original',
    origHint:'Original notice is published in Korean. Verify exact eligibility & forms on the official page.',
    amtLabel:'Max Funding', amtUnknown:'Check official notice',
    amtCard:'See notice',
    mAgency:'Organizing Agency', mExec:'Operating Agency', mRegion:'Region', mNat:'Applicant Eligibility',
    mStage:'Target Stage', mType:'Support Type', mCountry:'Country / Region', mTerms:'Terms', mVerified:'Last Verified',
    mOpenDate:'Application Opens',
    mSubFmtH:'Recommended Submission Format', mOpenGuide:'📘 Open Writing Guide',
    mCav:'Important Notes', mDisq:'Restrictions & Checks', mDisqNone:'No explicit disqualifiers detected — always confirm in the official notice.',
    disqHard:'Disqualifier', disqCheck:'Verify',
    mVisa:'Visa Requirements', mSources:'Official Sources',
    allAges:'All ages eligible (no age cap listed)', allStages:'All business stages eligible (pre-startup to 7+ yrs)',
    pickOneAge:'Age bands (eligible if any applies)', pickOneStage:'Stage bands (eligible if any applies)',
    upBadge:(d) => d === 0 ? 'Opens Today' : (d > 0 ? `Opens D-${d}` : 'Opening'),
    natMap:{kr_entity:'Korea-registered entity/founder', kr_resident:'Korea resident / business', foreign_national:'Foreign national', foreign_entity:'Foreign entity', any:'Any nationality'},
    footL:'SeedNow · Code Apache-2.0 · Data CC BY 4.0 · Periodic automated verification (not legal advice).',
    footGuide:'Writing Guide (PSST vs IR)',
    gTitle:'Writing Guide — PSST vs IR & Submission Formats',
    gTabs:['1. PSST vs IR · Strategy','2. Format Formula · Copy','3. Draft Linter · Checklist'],
    gDisclaimer:'General standard guide based on typical startup program rubrics (updated 2026-12-30). Always prioritize each program’s official attached template and evaluation sheet.',
    lintBtn:'Run Check', lintPh:'Paste 2–5 bullet lines of your draft here (runs 100% locally in your browser — nothing is sent to any server)…'
  },
  ko: {
    guideBtn:'📘 작성 가이드',
    largeOff:'🔍 크게 보기', largeOn:'✓ 기본 크기',
    heroTitle: '내 사업에 맞는 지원사업, 한눈에 찾기',
    heroSub: '창업 지원금·클라우드 크레딧·입주 공간·액셀러레이터·공공 입찰·비자 정보를 모았습니다. 마감되거나 중단된 공고는 자동으로 제외됩니다.',
    loading: '검증된 공고를 불러오는 중…',
    meta: (n, up, ts) => `주기 검증 · 현재 신청 가능 ${n}건${up ? ` · 예정 ${up}건` : ''} · 갱신 ${ts} · 데이터 CC BY 4.0`,
    scope: (kr, gl) => `수집 범위: 국내 ${kr}건 · 글로벌 ${gl}건 — K-Startup · 기업마당 · 보조금24 · 미국 Grants.gov/SAM.gov · EU Funding & Tenders · 글로벌 시드`,
    lblScope:'국가 · 권역', scopeAll:'전체', scopeKr:'국내', scopeGlobal:'글로벌',
    kAll:'전체 신청 가능', kDue:'오늘 · 내일 마감', kSoon:'마감 임박 (D-7)', kOpen:'모집 중', kRoll:'상시 모집', kUp:'모집 예정',
    ph:'검색: 국가, PSST, 비자, 외국인 가능, 기관명, 키워드…',
    phShort:'국가·PSST·비자·키워드 검색…',
    lblTopic:'주제 · 내 사업 분야', lblType:'지원 유형', lblStage:'창업 단계',
    lblRegion:'지역', lblNat:'신청 대상', lblSort:'정렬',
    sortOpts:[['deadline','마감 임박순'],['newest','최근 확인순'],['title','제목 가나다순'],['amount','지원 금액 높은순']],
    sortAmtHint:'※ 현재 원천 API에 지원 금액 수치가 비어 있어 마감 임박순으로 표시됩니다.',
    allRegions:'전체 지역',
    showing:(n, isUp) => isUp ? `모집 예정 공고 <strong>${n}건</strong> 표시 중` : `현재 조건에 맞는 공고 <strong>${n}건</strong>`,
    foreignBtn:'외국인 가능', reset:'필터 초기화',
    more:(rem) => `공고 ${rem}건 더 보기`,
    noResH:'조건에 맞는 공고가 없습니다', noResP:'필터를 하나씩 해제하거나 검색어를 지워 보세요.',
    noResBtn:'전체 필터 초기화',
    detail:'상세 보기', openNotice:'공식 공고 열기 ↗', close:'닫기',
    openStart:'모집 시작', deadline:'마감', rolling:'상시 모집', checkNotice:'원문 확인',
    noRefund:'상환 불필요', noEq:'지분 없음',
    foreignOk:'외국인 가능', visaTag:'비자', krOrig:'원문 한글',
    origHint:'이 공고의 원문은 한국어로 제공됩니다. 정확한 자격·제출 양식은 공식 공고문을 확인하세요.',
    amtLabel:'최대 지원 금액', amtUnknown:'공고문 확인',
    amtCard:'금액 원문 확인',
    mAgency:'주관기관', mExec:'운영·수행기관', mRegion:'대상 지역', mNat:'신청 가능 대상',
    mStage:'창업 단계', mType:'지원 유형', mCountry:'국가 · 권역', mTerms:'지원 성격', mVerified:'최종 확인 시각',
    mOpenDate:'모집 시작일',
    mSubFmtH:'권장 제출 방식 · 준비 포인트', mOpenGuide:'📘 이 공고 맞춤 가이드 열기',
    mCav:'유의사항 · 조건', mDisq:'제한 · 확인 필요 사항', mDisqNone:'별도로 확인된 제한·결격사유 없음(원문 공고문 필수 확인)',
    disqHard:'결격·제한', disqCheck:'확인 필요',
    mVisa:'비자 요건', mSources:'공식 출처',
    allAges:'연령 제한 없음 (전 연령 신청 가능)', allStages:'업력 제한 없음 (예비~7년 이상 전 단계)',
    pickOneAge:'연령 구간 (해당 구간 중 하나면 신청 가능)', pickOneStage:'업력 구간 (해당 구간 중 하나면 신청 가능)',
    upBadge:(d) => d === 0 ? '오늘 오픈' : (d > 0 ? `모집 예정 D-${d}` : '오픈 예정'),
    natMap:{kr_entity:'국내 법인·창업자', kr_resident:'국내 거주자·사업자', foreign_national:'외국인 개인', foreign_entity:'해외 법인', any:'국적 무관'},
    footL:'SeedNow · 코드 Apache-2.0 · 데이터 CC BY 4.0 · 주기 자동 검증(법률·행정 자문 아님).',
    footGuide:'작성 가이드 (PSST vs IR)',
    gTitle:'초보 창업자 작성 가이드 — PSST vs IR · 제출 방식',
    gTabs:['1. PSST vs IR · 단계 전략','2. 개조식 공식 · 템플릿 복사','3. 개조식 자가진단 · 체크리스트'],
    gDisclaimer:'일반 표준(PSST 등) 기준 참고 가이드입니다(기준일 2026-12-30). 반드시 해당 공고에 첨부된 최신 양식·평가표를 최우선 확인하세요.',
    lintBtn:'자가진단 실행', lintPh:'작성 중인 개조식 초안 2~5줄을 붙여 넣어 보세요 (서버 전송 없이 브라우저에서만 검사합니다)…'
  }
};

function detectDefaultLang(){
  const p = new URLSearchParams(location.search).get('lang');
  if (p === 'ko' || p === 'en') return p;
  const saved = localStorage.getItem('seednow_lang');
  if (saved === 'ko' || saved === 'en') return saved;
  const nav = (navigator.language || (navigator.languages && navigator.languages[0]) || '').toLowerCase();
  return nav.startsWith('ko') ? 'ko' : 'en';
}

let lang = detectDefaultLang();
let largeMode = false;
try { largeMode = localStorage.getItem('seednow_large') === '1'; } catch {}
if (largeMode) document.documentElement.classList.add('large-mode');
let allRecords = [], upcomingRecords = [], genAt = '';
let guideCtxRecord = null, guideTab = 'compare';
const PAGE_SIZE = 36;
let visibleLimit = PAGE_SIZE;
const state = { status:'all', scope:'all', topic:'all', type:'all', stage:'all', region:'all', nat:'all', sort:'deadline', q:'' };

const esc = (v) => String(v ?? '').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
const hasHangul = (s) => /[\uac00-\ud7a3]/.test(String(s || ''));

function normRegions(r){
  const rg = (r.eligibility || {}).regions;
  let arr = Array.isArray(rg) ? rg : (typeof rg === 'string' && rg.trim() ? rg.split(',') : ['전국']);
  const out = [];
  for (const x of arr) {
    const s = String(x || '').trim();
    if (!s || s === 'None' || s === 'null') continue;
    out.push(s);
  }
  return out.length ? [...new Set(out)] : ['전국'];
}

function resolveCountry(r){
  const cid = String(r.canonical_id || '').toLowerCase();
  const sc = String(r.country_scope || 'KR').toUpperCase();
  if (cid.startsWith('eu-') || sc === 'MULTI') return COUNTRY_META.EU;
  if (sc === 'US' || cid.startsWith('us-')) return COUNTRY_META.US;
  if (sc === 'JP' || cid.startsWith('jp-')) return COUNTRY_META.JP;
  if (sc === 'SG' || cid.includes('singapore')) return COUNTRY_META.SG;
  if (sc === 'KR' || cid.startsWith('kr-')) return COUNTRY_META.KR;
  return COUNTRY_META.GLOBAL;
}

function isGlobalScope(r){
  return resolveCountry(r).code !== 'KR';
}

function scopeMatches(r, sid){
  const cc = resolveCountry(r).code;
  if (sid === 'all') return true;
  if (sid === 'kr') return cc === 'KR';
  if (sid === 'global') return cc !== 'KR';
  return cc === sid;
}

function resolveSubmissionFormat(r){
  const cid = String(r.canonical_id || '').toLowerCase();
  const fn = String(r.funding_nature || '').toLowerCase();
  const cc = resolveCountry(r).code;
  if (fn === 'visa_program') return 'visa_plan';
  if (fn === 'other' || cid.startsWith('eu-tender-') || cid.startsWith('us-samgov-')) return 'rfp_tender';
  if (fn === 'accelerator_program' || fn === 'equity_investment') return 'ir_deck';
  if (fn === 'credit' || fn === 'in_kind') return 'cloud_verify';
  if (cid.startsWith('eu-funding-')) return 'eu_part_ab';
  if (cid.startsWith('us-grantsgov-')) return 'us_sf424';
  if (cid.startsWith('kr-gov24-') || (cc === 'KR' && fn === 'subsidy')) return 'kr_form';
  return 'psst';
}

function cleanText(s){
  return String(s || '').replace(/\(설계서\s*기준\)/g, '(공식 안내 기준)').replace(/\s*\(data\.go\.kr\s*\d+\)/gi, '');
}

function cleanDisqualifiers(r){
  return ((r.eligibility || {}).disqualifiers || []).filter(d => {
    if (!d) return false;
    const reason = String(d.reason || '');
    if (d.code === 'age_or_stage_mismatch' && reason.includes("공고문에 '") && /만 39세|연령|업력|만 7년/.test(reason)) return false;
    return true;
  });
}

function isSoftCheck(reason){
  return /확인\s*필요|제한될\s*수\s*있|별도\s*확인|제외될\s*수\s*있/.test(String(reason || ''));
}

function isForeignEligible(r){
  const arr = Array.isArray(r.target_nationality) ? r.target_nationality : [r.target_nationality];
  return arr.some(x => x === 'any' || x === 'foreign_national' || x === 'foreign_entity');
}

function isKrOriginal(r){
  if (resolveCountry(r).code !== 'KR') return false;
  const sum = ((r.support_terms || {}).summary || '');
  return hasHangul(r.title) || hasHangul(sum);
}

function kstYmd(ms){
  const parts = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Seoul', year:'numeric', month:'2-digit', day:'2-digit' }).formatToParts(new Date(ms));
  const m = {}; parts.forEach(p => m[p.type] = p.value);
  return Date.UTC(Number(m.year), Number(m.month) - 1, Number(m.day));
}

function kstDaysLeft(iso){
  if (!iso) return null;
  const t = new Date(iso).getTime();
  if (isNaN(t)) return null;
  return Math.round((kstYmd(t) - kstYmd(Date.now())) / 86400000);
}

function fmtDateTime(iso, isUtcOnly){
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d)) return '';
  if (lang === 'ko') {
    const dt = new Intl.DateTimeFormat('ko-KR', { timeZone:'Asia/Seoul', year:'numeric', month:'long', day:'numeric', hour:'2-digit', minute:'2-digit', hour12:false }).format(d);
    return `${dt} KST`;
  }
  const kst = new Intl.DateTimeFormat('en-US', { timeZone:'Asia/Seoul', month:'short', day:'numeric', year:'numeric', hour:'2-digit', minute:'2-digit', hour12:false }).format(d);
  const utc = new Intl.DateTimeFormat('en-US', { timeZone:'UTC', hour:'2-digit', minute:'2-digit', hour12:false }).format(d);
  return isUtcOnly ? `${kst} KST` : `${kst} KST (${utc} UTC)`;
}

function fmtGen(iso){
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d)) return iso;
  if (lang === 'ko') return new Intl.DateTimeFormat('ko-KR', { timeZone:'Asia/Seoul', month:'numeric', day:'numeric', hour:'2-digit', minute:'2-digit', hour12:false }).format(d) + ' KST';
  return new Intl.DateTimeFormat('en-US', { timeZone:'UTC', month:'short', day:'numeric', hour:'2-digit', minute:'2-digit', hour12:false }).format(d) + ' UTC';
}

function fmtAmount(r){
  const st = r.support_terms || {};
  const amt = Number(st.max_amount_krw || 0);
  if (!amt) return '';
  if (lang === 'ko') {
    if (amt >= 100000000) return `최대 ${(amt/100000000).toFixed(amt%100000000?1:0)}억 원`;
    if (amt >= 10000) return `최대 ${Math.round(amt/10000).toLocaleString()}만 원`;
    return `최대 ${amt.toLocaleString()}원`;
  }
  return `Up to ₩${amt.toLocaleString()}`;
}

function regionLabel(rg){
  if (lang === 'en') return REGION_EN[rg] || rg;
  return rg === 'Global' ? '글로벌' : rg === 'Japan' ? '일본' : rg;
}

function parseCaveat(c){
  const s = cleanText(c);
  if (s.startsWith('연령 조건:')) {
    const raw = s.replace('연령 조건:', '').trim();
    const parts = raw.split(',').map(x => x.trim()).filter(Boolean);
    if (parts.length >= 3 && raw.includes('20세 미만') && raw.includes('39세') && raw.includes('40세 이상')) {
      return { kind:'all_ages', text: UI[lang].allAges, boilerplate: true };
    }
    return { kind:'chips', label: lang==='ko'?'연령 조건':'Age Eligibility', sub: UI[lang].pickOneAge, chips: parts, boilerplate: false };
  }
  if (s.startsWith('업력 조건:')) {
    const raw = s.replace('업력 조건:', '').trim();
    const parts = raw.split(',').map(x => x.trim()).filter(Boolean);
    if (parts.length >= 6) {
      return { kind:'all_stages', text: UI[lang].allStages, boilerplate: true };
    }
    return { kind:'chips', label: lang==='ko'?'업력 조건':'Business Stage', sub: UI[lang].pickOneStage, chips: parts, boilerplate: false };
  }
  return { kind:'text', text: s, boilerplate: false };
}

function topicMatches(r, tid){
  if (tid === 'all') return true;
  const tp = TOPICS.find(x => x.id === tid);
  if (!tp) return true;
  const doms = (r.eligibility || {}).domains || [];
  if (tp.domains && doms.some(d => tp.domains.includes(d))) return true;
  if (tid === 'tender' && (r.funding_nature === 'other' || String(r.canonical_id).includes('tender') || String(r.canonical_id).includes('samgov'))) return true;
  if (!tp.kw) return false;
  const hay = (r.title + ' ' + ((r.support_terms||{}).summary||'')).toLowerCase();
  return tp.kw.some(k => hay.includes(k));
}

function natMatches(r, nid){
  if (nid === 'all') return true;
  const f = isForeignEligible(r);
  return nid === 'foreign' ? f : !f;
}

function expandSearchTerms(raw){
  const q = raw.trim().toLowerCase();
  if (!q) return [];
  const terms = new Set([q]);
  for (const grp of SYNONYMS) {
    if (grp.some(w => q.includes(w) || w.includes(q))) {
      grp.forEach(w => terms.add(w));
    }
  }
  return [...terms];
}

function buildSearchHaystack(r){
  const el = r.eligibility || {};
  const cc = resolveCountry(r);
  const sf = SUBMIT_FORMATS[resolveSubmissionFormat(r)] || {};
  const natArr = Array.isArray(r.target_nationality) ? r.target_nationality : [r.target_nationality];
  const natWords = natArr.map(n => `${n||''} ${(UI.ko.natMap||{})[n]||''} ${(UI.en.natMap||{})[n]||''}`).join(' ');
  const visaWords = (el.visa_requirements || []).map(v => typeof v === 'string' ? v : `${v.visa_or_status||''} ${v.requirement||''} ${v.reason||''}`).join(' ');
  const disqWords = cleanDisqualifiers(r).map(d => `${d.code||''} ${d.reason||''}`).join(' ');
  // Omit all-age/all-stage boilerplate from haystack so "39세" only hits real age-targeted notices
  const cavWords = (r.critical_caveats || []).map(c => parseCaveat(c)).filter(p => !p.boilerplate).map(p => p.text || (p.chips||[]).join(' ')).join(' ');
  const regWords = r._regions.map(rg => `${rg} ${REGION_EN[rg]||''}`).join(' ');
  return [
    r.title, r.governing_agency, r.executing_agency,
    cc.code, cc.ko, cc.en,
    sf.ko, sf.en,
    r.funding_nature, (TYPE_MAP[r.funding_nature]||{}).ko, (TYPE_MAP[r.funding_nature]||{}).en,
    (r.support_terms||{}).summary, (el.domains||[]).join(' '), regWords, natWords, visaWords, disqWords, cavWords
  ].filter(Boolean).join(' ').toLowerCase();
}

function isDueTodayOrTomorrow(r){
  if (r.status === 'rolling' || (r.schedule||{}).is_rolling) return false;
  const dl = kstDaysLeft((r.schedule||{}).deadline_at_utc);
  return dl !== null && dl >= 0 && dl <= 1;
}

function poolForCurrentStatus(){
  return state.status === 'upcoming' ? upcomingRecords : allRecords;
}

function getFiltered(ignoreKey){
  const base = poolForCurrentStatus();
  const terms = expandSearchTerms(state.q);
  return base.filter(r => {
    if (ignoreKey !== 'status' && state.status !== 'all' && state.status !== 'upcoming') {
      if (state.status === 'due_48h') { if (!isDueTodayOrTomorrow(r)) return false; }
      else if (r.status !== state.status) return false;
    }
    if (ignoreKey !== 'scope' && !scopeMatches(r, state.scope)) return false;
    if (ignoreKey !== 'topic' && !topicMatches(r, state.topic)) return false;
    if (ignoreKey !== 'type' && state.type !== 'all' && r.funding_nature !== state.type) return false;
    if (ignoreKey !== 'stage' && state.stage !== 'all' && !((r.eligibility||{}).founder_stages||[]).includes(state.stage)) return false;
    if (ignoreKey !== 'region' && state.region !== 'all' && !r._regions.includes(state.region)) return false;
    if (ignoreKey !== 'nat' && !natMatches(r, state.nat)) return false;
    if (terms.length) {
      const hay = r._hay;
      if (!terms.some(t => hay.includes(t))) return false;
    }
    return true;
  });
}

function renderStaticText(){
  const t = UI[lang];
  document.documentElement.lang = lang;
  document.getElementById('btnEn').classList.toggle('on', lang === 'en');
  document.getElementById('btnKo').classList.toggle('on', lang === 'ko');
  document.getElementById('openGuideBtn').textContent = t.guideBtn;
  const bl = document.getElementById('btnLarge');
  if (bl) {
    bl.classList.toggle('on', largeMode);
    bl.setAttribute('aria-pressed', largeMode ? 'true' : 'false');
    bl.textContent = largeMode ? t.largeOn : t.largeOff;
  }
  document.getElementById('heroTitle').textContent = t.heroTitle;
  document.getElementById('heroSub').textContent = t.heroSub;
  document.getElementById('kAllL').textContent = t.kAll;
  document.getElementById('kDueL').textContent = t.kDue;
  document.getElementById('kSoonL').textContent = t.kSoon;
  document.getElementById('kOpenL').textContent = t.kOpen;
  document.getElementById('kRollL').textContent = t.kRoll;
  document.getElementById('kUpL').textContent = t.kUp;
  document.getElementById('q').placeholder = window.innerWidth <= 640 ? t.phShort : t.ph;
  document.getElementById('lblScope').textContent = t.lblScope;
  document.getElementById('lblTopic').textContent = t.lblTopic;
  document.getElementById('lblType').textContent = t.lblType;
  document.getElementById('lblStage').textContent = t.lblStage;
  document.getElementById('lblRegion').textContent = t.lblRegion;
  document.getElementById('lblNat').textContent = t.lblNat;
  document.getElementById('lblSort').textContent = t.lblSort;
  document.getElementById('quickForeignBtn').textContent = (lang==='ko'?'🌍 ':'🌍 ') + t.foreignBtn;
  document.getElementById('quickForeignBtn').classList.toggle('on', state.nat === 'foreign');
  document.getElementById('resetBtn').textContent = t.reset;
  document.getElementById('footL').textContent = t.footL;
  document.getElementById('footGuide').textContent = t.footGuide;
  document.getElementById('metaLine').textContent = allRecords.length ? t.meta(allRecords.length, upcomingRecords.length, fmtGen(genAt)) : t.loading;

  const kr = allRecords.filter(r => !isGlobalScope(r)).length;
  const gl = allRecords.length - kr;
  document.getElementById('scopeLine').textContent = t.scope(kr, gl);

  document.getElementById('selStage').innerHTML = STAGES.map(s => `<option value="${s.id}" ${state.stage===s.id?'selected':''}>${esc(s[lang])}</option>`).join('');
  document.getElementById('selNat').innerHTML = NATS.map(s => `<option value="${s.id}" ${state.nat===s.id?'selected':''}>${esc(s[lang])}</option>`).join('');
  document.getElementById('selSort').innerHTML = t.sortOpts.map(([v,l]) => `<option value="${v}" ${state.sort===v?'selected':''}>${esc(l)}</option>`).join('');

  const rCnt = {};
  poolForCurrentStatus().forEach(r => r._regions.forEach(rg => { rCnt[rg] = (rCnt[rg]||0) + 1; }));
  const rKeys = Object.keys(rCnt).sort((a,b) => (a==='전국'?-1:(b==='전국'?1:rCnt[b]-rCnt[a])));
  document.getElementById('selRegion').innerHTML = `<option value="all">${esc(t.allRegions)}</option>` +
    rKeys.map(k => `<option value="${esc(k)}" ${state.region===k?'selected':''}>${esc(regionLabel(k))} (${rCnt[k]})</option>`).join('');

  const allHaveNoAmt = allRecords.length > 0 && allRecords.every(r => !Number((r.support_terms||{}).max_amount_krw || 0));
  const sh = document.getElementById('sortHint');
  sh.style.display = (state.sort === 'amount' && allHaveNoAmt) ? 'block' : 'none';
  sh.textContent = t.sortAmtHint;
}

function renderPills(){
  const t = UI[lang];
  const scPool = getFiltered('scope');
  const krCnt = scPool.filter(r => resolveCountry(r).code === 'KR').length;
  const glCnt = scPool.length - krCnt;
  const scopes = [
    { id:'all', lbl: t.scopeAll, flag:'', cnt: scPool.length },
    { id:'kr', lbl: t.scopeKr, flag: FLAG_SVG.KR, cnt: krCnt },
    { id:'global', lbl: t.scopeGlobal, flag: FLAG_SVG.GLOBAL, cnt: glCnt }
  ];
  ['EU','US','JP','SG','GLOBAL'].forEach(cc => {
    const c = scPool.filter(r => resolveCountry(r).code === cc).length;
    if (c > 0 || state.scope === cc) scopes.push({ id: cc, lbl: COUNTRY_META[cc][lang], flag: FLAG_SVG[cc], cnt: c });
  });
  document.getElementById('scopePills').innerHTML = scopes.map(s =>
    `<button class="pill scope ${state.scope===s.id?'on':''}" data-scope="${s.id}" type="button">${s.flag}${esc(s.lbl)} <span class="cnt">${s.cnt}</span></button>`
  ).join('');

  const tPool = getFiltered('topic');
  document.getElementById('topicPills').innerHTML = TOPICS.map(tp => {
    const c = tPool.filter(r => topicMatches(r, tp.id)).length;
    if (tp.id !== 'all' && c === 0 && state.topic !== tp.id) return '';
    return `<button class="pill ${state.topic===tp.id?'on':''}" data-topic="${tp.id}" type="button">${esc(tp[lang])} <span class="cnt">${c}</span></button>`;
  }).join('');

  const yPool = getFiltered('type');
  document.getElementById('typePills').innerHTML = TYPES.map(ty => {
    const c = ty.id === 'all' ? yPool.length : yPool.filter(r => r.funding_nature === ty.id).length;
    if (ty.id !== 'all' && c === 0 && state.type !== ty.id) return '';
    return `<button class="pill type ${state.type===ty.id?'on':''}" data-type="${ty.id}" type="button">${esc(ty[lang])} <span class="cnt">${c}</span></button>`;
  }).join('');
}

function render(){
  const t = UI[lang];
  renderStaticText();
  renderPills();

  document.getElementById('kAll').textContent = allRecords.length;
  document.getElementById('kDue').textContent = allRecords.filter(isDueTodayOrTomorrow).length;
  document.getElementById('kSoon').textContent = allRecords.filter(r => r.status === 'closing_soon').length;
  document.getElementById('kOpen').textContent = allRecords.filter(r => r.status === 'open').length;
  document.getElementById('kRoll').textContent = allRecords.filter(r => r.status === 'rolling').length;
  document.getElementById('kUp').textContent = upcomingRecords.length;
  document.querySelectorAll('.kpi').forEach(el => el.classList.toggle('on', el.dataset.status === state.status));

  let list = getFiltered(null).slice();
  if (state.sort === 'deadline') {
    list.sort((a,b) => {
      const ka = state.status === 'upcoming' ? (a.schedule||{}).open_at_utc : (a.schedule||{}).deadline_at_utc;
      const kb = state.status === 'upcoming' ? (b.schedule||{}).open_at_utc : (b.schedule||{}).deadline_at_utc;
      const ta = ka ? new Date(ka).getTime() : 9e15;
      const tb = kb ? new Date(kb).getTime() : 9e15;
      return ta - tb;
    });
  } else if (state.sort === 'title') {
    list.sort((a,b) => String(a.title).localeCompare(String(b.title), lang === 'ko' ? 'ko' : 'en'));
  } else if (state.sort === 'amount') {
    list.sort((a,b) => {
      const aa = Number((a.support_terms||{}).max_amount_krw || 0);
      const ab = Number((b.support_terms||{}).max_amount_krw || 0);
      if (ab !== aa) return ab - aa;
      const ta = (a.schedule||{}).deadline_at_utc ? new Date(a.schedule.deadline_at_utc).getTime() : 9e15;
      const tb = (b.schedule||{}).deadline_at_utc ? new Date(b.schedule.deadline_at_utc).getTime() : 9e15;
      return ta - tb;
    });
  } else {
    list.sort((a,b) => String((b.sources?.[0]?.verified_at_utc)||'').localeCompare(String((a.sources?.[0]?.verified_at_utc)||'')));
  }

  document.getElementById('resCnt').innerHTML = t.showing(list.length, state.status === 'upcoming');
  document.getElementById('clearQ').style.display = state.q ? 'flex' : 'none';

  const grid = document.getElementById('grid');
  const moreWrap = document.getElementById('moreWrap');
  if (!list.length) {
    moreWrap.style.display = 'none';
    grid.innerHTML = `<div class="empty"><h3>${esc(t.noResH)}</h3><p>${esc(t.noResP)}</p><button class="btn pri" style="max-width:220px;margin:10px auto 0;padding:0 16px" onclick="resetAll()">${esc(t.noResBtn)}</button></div>`;
    return;
  }

  const shown = list.slice(0, visibleLimit);
  const rem = list.length - shown.length;
  if (rem > 0) {
    moreWrap.style.display = 'flex';
    document.getElementById('moreBtn').textContent = t.more(rem);
  } else {
    moreWrap.style.display = 'none';
  }

  grid.innerHTML = shown.map(r => {
    const isUp = r.status === 'upcoming';
    const cc = resolveCountry(r);
    const sfKey = resolveSubmissionFormat(r);
    const sf = SUBMIT_FORMATS[sfKey];
    const sch = r.schedule || {};
    const due = isUp ? sch.open_at_utc : sch.deadline_at_utc;
    const dl = kstDaysLeft(due);
    let dLabel = sch.is_rolling ? t.rolling : t.checkNotice, dCls = '';
    if (isUp && dl !== null) { dLabel = t.upBadge(dl); dCls = 'warn'; }
    else if (!sch.is_rolling && dl !== null) {
      dLabel = dl <= 0 ? 'D-DAY' : `D-${dl}`;
      if (dl <= 1) dCls = 'hot'; else if (dl <= 7) dCls = 'warn';
    }
    const stCls = (!isUp && dl !== null && dl <= 1) ? 'urgent' : r.status;
    const stTxt = isUp ? (lang==='ko'?'모집 예정':'Upcoming') : (r.status==='closing_soon'?(lang==='ko'?'마감 임박':'Closing Soon'):r.status==='rolling'?(lang==='ko'?'상시':'Rolling'):(lang==='ko'?'모집 중':'Open'));
    const tp = TYPE_MAP[r.funding_nature] || { en: r.funding_nature, ko: r.funding_nature };
    const regs = r._regions.slice(0,2).map(regionLabel).join(', ') + (r._regions.length > 2 ? ` +${r._regions.length-2}` : '');
    const stages = ((r.eligibility||{}).founder_stages||[]).slice(0,2).map(s => (STAGE_LABEL[s]||{})[lang]||s).join(', ');
    const sum = cleanText((r.support_terms || {}).summary || '');
    const url = (r.compliance || {}).apply_url || '#';
    const amtTxt = fmtAmount(r) || t.amtCard;
    const showTerms = r.funding_nature !== 'visa_program' && r.funding_nature !== 'other';
    const foreignBadge = isForeignEligible(r) ? `<span class="bd foreign">${esc(t.foreignOk)}</span>` : '';
    const visaBadge = ((r.eligibility||{}).visa_requirements||[]).length ? `<span class="bd visa">${esc(t.visaTag)}</span>` : '';
    const krBadge = (lang === 'en' && isKrOriginal(r)) ? `<span class="bd krorig">${esc(t.krOrig)}</span>` : '';
    const dueTxt = isUp
      ? `${t.openStart}: ${fmtDateTime(sch.open_at_utc, true) || cleanText(sch.open_raw || '') || t.checkNotice}`
      : (sch.is_rolling
          ? t.rolling
          : `${t.deadline}: ${fmtDateTime(sch.deadline_at_utc) || cleanText(sch.deadline_raw || '') || t.checkNotice}`);
    const sfTxt = `${sf.icon} ${lang==='ko'?'제출':'Submit'}: ${sf[lang]}`;
    return `<article class="card">
      <div class="card-top">
        <div class="badges">
          <span class="flag-chip">${FLAG_SVG[cc.code]}${esc(cc[lang])}</span>
          <span class="bd ${esc(stCls)}">${esc(stTxt)}</span>
          <span class="bd type">${esc(tp[lang])}</span>
          ${foreignBadge}${visaBadge}${krBadge}
        </div>
        <span class="dday ${dCls}">${esc(dLabel)}</span>
      </div>
      <h3><a href="${esc(url)}" target="_blank" rel="noopener">${esc(cleanText(r.title))}</a></h3>
      <div class="agency">${esc(r.governing_agency || '')}${r.executing_agency && r.executing_agency !== r.governing_agency ? ` · ${esc(r.executing_agency)}` : ''}</div>
      <p class="summary">${esc(sum || (lang==='ko'?'상세 내용은 공식 공고문을 확인하세요.':'See official notice for details.'))}</p>
      <button class="subfmt-btn sf-${esc(sfKey)}" type="button" data-guide-cid="${esc(r.canonical_id)}">
        <span>${esc(sfTxt)}</span>
        <span class="subfmt-arrow">${lang==='ko'?'가이드 ›':'Guide ›'}</span>
      </button>
      <div class="card-meta">
        <span>${esc(dueTxt)}</span>
        <span><strong>${esc(t.mRegion)}:</strong> ${esc(regs)}</span>
        <span><strong>${esc(t.mStage)}:</strong> ${esc(stages || '-')}</span>
        <span><strong>${esc(t.amtLabel)}:</strong> ${esc(amtTxt)}</span>
        ${showTerms && r.repayable === false ? `<span>✓ ${esc(t.noRefund)}</span>` : ''}
        ${showTerms && r.equity_required === false ? `<span>✓ ${esc(t.noEq)}</span>` : ''}
      </div>
      <div class="card-actions">
        <button class="btn" type="button" data-cid="${esc(r.canonical_id)}">${esc(t.detail)}</button>
        <a class="btn pri" href="${esc(url)}" target="_blank" rel="noopener">${esc(t.openNotice)}</a>
      </div>
    </article>`;
  }).join('');
}

function findRecord(cid){
  return allRecords.find(x => x.canonical_id === cid) || upcomingRecords.find(x => x.canonical_id === cid) || null;
}

function openModal(cid){
  const r = findRecord(cid);
  if (!r) return;
  const t = UI[lang];
  const isUp = r.status === 'upcoming';
  const cc = resolveCountry(r);
  const sfKey = resolveSubmissionFormat(r);
  const sf = SUBMIT_FORMATS[sfKey];
  const sch = r.schedule || {};
  const tp = TYPE_MAP[r.funding_nature] || { en:r.funding_nature, ko:r.funding_nature };
  const sum = cleanText((r.support_terms || {}).summary || '');
  const nats = (Array.isArray(r.target_nationality) ? r.target_nationality : [r.target_nationality]).filter(Boolean).map(n => t.natMap[n] || n).join(', ');
  const stages = ((r.eligibility||{}).founder_stages||[]).map(s => (STAGE_LABEL[s]||{})[lang]||s).join(', ');
  const regs = r._regions.map(regionLabel).join(', ');
  const cavs = (r.critical_caveats || []).map(parseCaveat);
  const disqs = cleanDisqualifiers(r);
  const visas = (r.eligibility || {}).visa_requirements || [];
  const srcs = r.sources || [];
  const verifiedAt = (srcs.find(s => s && s.verified_at_utc) || {}).verified_at_utc || genAt;
  const amt = fmtAmount(r) || t.amtUnknown;
  const showTerms = r.funding_nature !== 'visa_program' && r.funding_nature !== 'other';

  document.getElementById('mBadges').innerHTML = `<span class="flag-chip">${FLAG_SVG[cc.code]}${esc(cc[lang])}</span><span class="bd type">${esc(tp[lang])}</span>` +
    (isForeignEligible(r) ? `<span class="bd foreign">${esc(t.foreignOk)}</span>` : '') +
    (visas.length ? `<span class="bd visa">${esc(t.visaTag)}</span>` : '') +
    (lang==='en' && isKrOriginal(r) ? `<span class="bd krorig">${esc(t.krOrig)}</span>` : '');
  document.getElementById('mTitle').textContent = cleanText(r.title);
  const hint = document.getElementById('mOrigHint');
  if (lang === 'en' && isKrOriginal(r)) { hint.style.display = 'block'; hint.textContent = t.origHint; }
  else hint.style.display = 'none';
  document.getElementById('mSummary').textContent = sum;

  const sfBox = document.getElementById('mSubFmtBox');
  sfBox.className = `subfmt-box sf-${sfKey}`;
  document.getElementById('mSubFmtTitle').textContent = `${sf.icon} ${t.mSubFmtH}: ${sf[lang]}`;
  document.getElementById('mSubFmtTip').textContent = lang === 'ko' ? sf.tipKo : sf.tipEn;
  const gbtn = document.getElementById('mOpenGuideBtn');
  gbtn.textContent = t.mOpenGuide;
  gbtn.onclick = () => { document.getElementById('modalBg').classList.remove('open'); openGuide(r); };

  const kvs = [
    [t.mCountry, `${cc[lang]}`],
    [t.mAgency, r.governing_agency || '-'],
    [t.mExec, r.executing_agency || '-'],
    [isUp ? t.mOpenDate : t.deadline, isUp ? (fmtDateTime(sch.open_at_utc, true) || cleanText(sch.open_raw || '') || t.checkNotice) : (sch.is_rolling ? t.rolling : (fmtDateTime(sch.deadline_at_utc) || cleanText(sch.deadline_raw || '') || t.checkNotice))],
    [t.amtLabel, amt],
    [t.mRegion, regs || '-'],
    [t.mNat, nats || '-'],
    [t.mStage, stages || '-'],
    [t.mVerified, fmtDateTime(verifiedAt) || '-']
  ];
  if (showTerms) kvs.push([t.mTerms, [r.repayable===false?t.noRefund:'', r.equity_required===false?t.noEq:''].filter(Boolean).join(' · ') || '-']);
  document.getElementById('mGrid').innerHTML = kvs.map(([k,v]) => `<div class="kv"><div class="k">${esc(k)}</div><div class="v">${esc(v)}</div></div>`).join('');

  document.getElementById('mCavH').textContent = t.mCav;
  document.getElementById('mCaveats').innerHTML = cavs.length ? cavs.map(p => {
    if (p.kind === 'chips') {
      return `<li><strong>${esc(p.label)}</strong> <span style="font-size:12px;color:var(--soft)">(${esc(p.sub)})</span><div class="chips-row">${p.chips.map(ch => `<span class="mini-chip">${esc(ch)}</span>`).join('')}</div></li>`;
    }
    if (p.kind === 'all_ages' || p.kind === 'all_stages') {
      return `<li><span class="mini-chip ok">✓ ${esc(p.text)}</span></li>`;
    }
    return `<li>${esc(p.text)}</li>`;
  }).join('') : `<li>-</li>`;

  document.getElementById('mDisqH').textContent = t.mDisq;
  document.getElementById('mDisq').innerHTML = disqs.length ? disqs.map(d => {
    const rsn = cleanText(d.reason || d.code);
    const soft = isSoftCheck(rsn);
    const bCls = soft ? 'check' : 'hard';
    const bTxt = soft ? t.disqCheck : t.disqHard;
    return `<li class="disq-item"><span class="disq-badge ${bCls}">${esc(bTxt)}</span>${esc(rsn)}</li>`;
  }).join('') : `<li>${esc(t.mDisqNone)}</li>`;

  const vSec = document.getElementById('mVisaSec');
  if (visas.length) {
    vSec.style.display = 'block';
    document.getElementById('mVisaH').textContent = t.mVisa;
    document.getElementById('mVisa').innerHTML = visas.map(v => {
      if (typeof v === 'string') return `<div class="visa-card"><div class="v-req">${esc(v)}</div></div>`;
      const tag = v.visa_or_status || v.code || '';
      const req = v.requirement || v.summary || '';
      const rsn = v.reason || '';
      const su = v.source_url || '';
      return `<div class="visa-card">
        ${tag ? `<div class="v-tag">${esc(tag)}</div>` : ''}
        ${req ? `<div class="v-req">${esc(req)}</div>` : ''}
        ${rsn ? `<div class="v-rsn">${esc(rsn)}</div>` : ''}
        ${su ? `<div class="v-rsn"><a href="${esc(su)}" target="_blank" rel="noopener">${lang==='ko'?'관련 공식 안내 보기 ↗':'Official reference ↗'}</a></div>` : ''}
      </div>`;
    }).join('');
  } else vSec.style.display = 'none';

  document.getElementById('mSrcH').textContent = t.mSources;
  document.getElementById('mSrc').innerHTML = srcs.length ? srcs.map(s => {
    const title = cleanText(s.title || s.url);
    return `<li><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(title)} ↗</a></li>`;
  }).join('') : `<li>-</li>`;

  const apply = document.getElementById('mApply');
  apply.textContent = t.openNotice;
  apply.href = (r.compliance || {}).apply_url || '#';
  document.getElementById('mClose2').textContent = t.close;
  document.getElementById('modalBg').classList.add('open');
}

/* ───────── Interactive Writing Guide (PSST vs IR + Draft Linter + Checklist) ───────── */
const CHECKLIST_ITEMS = [
  { id:'blind', ko:'블라인드 마스킹 확인: 대표자 이름·출신학교·기존 회사명 누락 여부 점검', en:'Blind review masking: remove founder name, school, or prior company name where required.' },
  { id:'fmt', ko:'공식 양식 준수: 지정 HWP/DOCX 페이지 수·폰트·여백을 임의로 바꾸지 않음', en:'Template compliance: keep official page limits, fonts, and margins intact.' },
  { id:'budget', ko:'예산 합계 일치: 요약표 금액 = 본문 사업비 표 합계 = 신청 금액', en:'Budget consistency: summary total = itemized budget table total = requested amount.' },
  { id:'vat', ko:'부가세(VAT)·자부담 구분: 지원금 집행 불가 항목(VAT 등)·현금/현물 자부담 확인', en:'VAT & matching funds: check ineligible VAT items and cash/in-kind co-funding rules.' },
  { id:'pdf', ko:'변환 깨짐 점검: HWP→PDF 변환 후 표·그래프·이미지 잘림/폰트 깨짐 직접 확인', en:'Export check: verify tables, charts, and fonts do not clip after PDF conversion.' },
  { id:'numsrc', ko:'수치·출처 검증: 시장규모·인터뷰 수·견적 단가에 모두 출처와 기준 시점(’26.12) 표기', en:'Numbers & sources: every metric, interview count, and quote includes source & date.' },
  { id:'noabs', ko:'추상어 제거: "혁신적·획기적·다양한·최고·선도" 대신 몇 원/몇 분/% 개선 수치 기재', en:'Remove vague hype words ("revolutionary/best/various"); replace with measurable deltas.' },
  { id:'comp', ko:'경쟁사 정직 기재: "경쟁사 없음" 금지 — 기존 대안(수작업 포함) 대비 차별점 명시', en:'Honest competition: never claim "no competitors"; compare against existing workarounds.' },
  { id:'team', ko:'팀 수행 근거: 학력 나열이 아니라 이 문제를 풀 직접 경험·역할 분담 기재', en:'Team fit: highlight direct problem-solving experience and concrete role split.' },
  { id:'scan', ko:'10초 소제목 스캔 테스트: □ 큰 제목만 위→아래로 읽어도 논리가 한 줄로 연결됨', en:'10-sec heading scan: reading top-level headings alone tells a coherent story.' },
  { id:'evid', ko:'필수 증빙 파일: 사업자등록증·납세증명·견적서·LOI/인터뷰 캡처 첨부 완료', en:'Required attachments: registration, tax certs, quotes, and LOIs/interview proofs attached.' },
  { id:'early', ko:'조기 임시저장: 마감 당일 서버 혼잡 대비 D-1까지 업로드·최종 제출 확인', en:'Submit early: upload & verify draft by D-1 to avoid deadline-day portal congestion.' }
];

const HWP_TEMPLATE = `□ 1. 문제 인식 (Problem)
  ◦ 개발 동기 및 시장 현황
    - [타깃 고객군]의 [핵심 불편] 발생 빈도: 주 [N]회, 건당 평균 [N]분 소요 (출처: [자체 인터뷰 N곳, ’26.12])
    - 기존 대안([대안 A/수작업])의 한계: [비용/시간/정확도 한계 수치 기재]
  ◦ 타깃 시장 검증
    - [직접 고객 인터뷰 N곳 / 설문 N명 / 사전 수요(LOI) N건] 확인 결과 [핵심 수치]%가 지불 의사 응답

□ 2. 실현 가능성 (Solution)
  ◦ 핵심 제품·서비스 및 차별화
    - [핵심 기능 1]: 기존 방식 대비 [소요 시간/비용] [N]% 단축 목표 (산출 근거: [테스트 기준 기재])
    - 경쟁사 대비 차별점: [경쟁사 A] 대비 [기능/가격/접근성 수치 비교]
  ◦ 개발·구현 계획 (협약 기간 내)
    - [1~3개월]: MVP 핵심 모듈 개발 / [4~6개월]: 파일럿 [N]곳 실증 / [7~10개월]: 정식 출시

□ 3. 성장전략 (Scale-up)
  ◦ 목표 시장 진입 및 수익화
    - Bottom-up 목표: 유료 고객 [N]곳 × 월 객단가 [N]만 원 = 협약 종료 시점 월매출 [N]만 원
    - 1차 고객 확보 채널: [구체 채널 1~2개 및 예상 전환율 근거]
  ◦ 사업비 집행 계획 (※ 본문·요약표 합계 일치 확인)
    - 외주용역비: [N]천 원 ([견적서 기준 산출 내역])
    - 재료·클라우드비: [N]천 원 ([월 사용량 × 단가 × 개월 수])
    - 마케팅·홍보비: [N]천 원 ([집행 채널·기간])
    - 합계: [총액]천 원 (정부지원금 [N]천 원 + 자부담 현금 [N]천 원 / 현물 [N]천 원)

□ 4. 팀 구성 (Team)
  ◦ 대표자 및 핵심 팀원 역량
    - 대표자([역할]): [이 문제와 직접 연관된 경력/성과 수치 N년]
    - 팀원 A([개발/영업/기획]): [핵심 보유 기술·실적]
  ◦ 향후 채용·협력 계획
    - 협약 기간 내 [직무] [N]명 채용 및 [외부 멘토/기관] 협력 예정`;

const MD_TEMPLATE = `# 사업계획서 초안 (PSST 개조식 템플릿)

## 1. Problem (문제 인식)
- **핵심 문제**: [타깃 고객군]의 [구체적 비효율] — 회당 [N]분 / 월 [N]만 원 손실 *(출처: [직접 인터뷰 N곳, ’26.12])*
- **기존 대안 한계**: [대안 A / 수작업]은 [한계 수치] 문제로 반복 이탈 발생
- **사전 검증**: 인터뷰 [N]곳 · 대기자/LOI [N]건 · 유료 의사 [N]%

## 2. Solution (실현 가능성)
- **핵심 해결책**: [제품명]의 [핵심 기능]으로 [시간/비용] **[N]% 단축**
- **차별성 표**: 기존 대안 vs [경쟁사 A] vs 자사 (가격·속도·정확도 수치 비교)
- **추진 일정**: 1~3개월(MVP) → 4~6개월(실증 [N]곳) → 7~10개월(유료화)

## 3. Scale-up (성장전략 & 예산)
- **수익 모델(Bottom-up)**: 고객 [N]곳 × 단가 [N]만 원 = 목표 매출 [N]만 원
- **예산 합계 점검**: 외주 [N] + 재료/클라우드 [N] + 마케팅 [N] = **총 [N]만 원** *(견적 기준)*

## 4. Team (팀 구성)
- **대표자 / 팀원**: [직접 관련 경력·성과 수치], [명확한 역할 분담]
- **채용·협력**: [직무] [N]명 추가 채용 계획`;

const HWP_TEMPLATE_EN = `□ 1. Problem
  ◦ Problem & Market Context
    - [Target customer] experiences [core pain point] [N] times/week, wasting [N] min each (Source: [N interviews, Dec ’26])
    - Existing workaround ([Tool A / manual]) fails due to [cost/time/accuracy limit]
  ◦ Validation
    - [N customer interviews / N survey responses / N LOIs] — [X]% expressed willingness to pay

□ 2. Solution
  ◦ Core Product & Differentiation
    - [Feature 1]: cuts [time/cost] by [N]% vs current workflow (Basis: [pilot/test metric])
    - Comparison vs [Competitor A]: [price/speed/accuracy delta]
  ◦ Execution Plan (Grant Period)
    - [M1–M3]: Build MVP / [M4–M6]: Pilot with [N] users / [M7–M10]: Public launch

□ 3. Scale-up & Budget
  ◦ Go-to-Market & Unit Economics
    - Bottom-up target: [N] paid users × $[N]/mo = $[N]/mo revenue by end of period
    - Acquisition channel: [Channel 1–2 with expected conversion rate]
  ◦ Itemized Budget (※ Ensure summary table = itemized total = requested amount)
    - Contracting / R&D: $[N] ([vendor quote basis])
    - Cloud / Materials: $[N] ([monthly usage × unit cost × months])
    - Marketing: $[N] ([channel & duration])
    - Total: $[Total] (Grant $[N] + Co-funding $[N])

□ 4. Team
  ◦ Core Team Fit
    - Founder ([Role]): [N yrs direct experience & measurable result]
    - Member A ([Eng/Sales/Product]): [key shipped work / proof]
  ◦ Hiring & Partners
    - Plan to hire [N] in [role] and collaborate with [partner/advisor]`;

const MD_TEMPLATE_EN = `# Proposal Draft (PSST Structured Template)

## 1. Problem
- **Core Pain**: [Target customer] loses [N] min / $[N] per month *(Source: [N interviews, Dec ’26])*
- **Current Alternative Limits**: [Tool A / manual] causes [churn/error metric]
- **Validation**: [N] interviews · [N] LOIs · [X]% willing to pay

## 2. Solution
- **Product Value**: [Core feature] cuts [time/cost] by **[N]%**
- **Competitive Edge**: vs [Competitor A] on price, speed, accuracy
- **Timeline**: M1–3 (MVP) → M4–6 (Pilot [N]) → M7–10 (Launch)

## 3. Scale-up & Budget
- **Bottom-up Revenue**: [N] customers × $[N]/mo = $[N]/mo target
- **Budget Total Check**: R&D $[N] + Cloud $[N] + Marketing $[N] = **Total $[N]** *(quote basis)*

## 4. Team
- **Core Roles**: [Direct domain track record & metrics]
- **Hiring**: [N] planned in [role]`;

function getChecklistState(){
  try { return JSON.parse(localStorage.getItem('seednow_psst_checks') || '{}'); } catch { return {}; }
}
function saveChecklistState(obj){
  try { localStorage.setItem('seednow_psst_checks', JSON.stringify(obj)); } catch {}
}

function openGuide(record){
  guideCtxRecord = record || null;
  document.getElementById('guideBg').classList.add('open');
  renderGuide();
}

function renderGuide(){
  const t = UI[lang];
  document.getElementById('gTitle').textContent = t.gTitle;
  document.getElementById('gTab1').textContent = t.gTabs[0];
  document.getElementById('gTab2').textContent = t.gTabs[1];
  document.getElementById('gTab3').textContent = t.gTabs[2];
  document.getElementById('gDisclaimer').textContent = t.gDisclaimer;
  document.getElementById('gClose2').textContent = t.close;
  document.querySelectorAll('.gtab').forEach(b => b.classList.toggle('on', b.dataset.gtab === guideTab));

  const ctx = document.getElementById('gCtx');
  const gBadges = document.getElementById('gBadges');
  if (guideCtxRecord) {
    const r = guideCtxRecord;
    const cc = resolveCountry(r);
    const sfKey = resolveSubmissionFormat(r);
    const sf = SUBMIT_FORMATS[sfKey];
    const dl = kstDaysLeft((r.schedule||{}).deadline_at_utc);
    const isUrgent = r.status !== 'rolling' && dl !== null && dl <= 3;
    gBadges.innerHTML = `<span class="flag-chip">${FLAG_SVG[cc.code]}${esc(cc[lang])}</span><span class="bd type">${esc(sf.icon + ' ' + sf[lang])}</span>`;
    ctx.style.display = 'flex';
    const urgHtml = isUrgent
      ? `<div class="guide-urgency">🔥 ${lang==='ko' ? `마감 임박 (D-${Math.max(0,dl)}) 압축 모드: 아래 5가지를 최우선 확인하세요 — ① 사업비 합계 일치 ② 블라인드 마스킹 ③ PDF 깨짐 ④ 필수 증빙 첨부 ⑤ 마감 시각 전 임시저장` : `Urgent (D-${Math.max(0,dl)}) Check: ① Budget totals ② Blind masking ③ PDF layout ④ Required proofs ⑤ Early portal upload`}</div>`
      : `<div class="guide-urgency plan">📅 ${lang==='ko' ? `권장 역산 일정: D-7(인터뷰·견적·증빙 수집) → D-3(표·예산·블라인드 마스킹 점검) → D-1(PDF 변환·임시저장)` : `Suggested timeline: D-7 (Evidence & quotes) → D-3 (Tables, budget, masking) → D-1 (PDF check & upload)`}</div>`;
    ctx.innerHTML = `<div style="font-size:13.5px;font-weight:700">${esc(cleanText(r.title))}</div><div style="font-size:12.5px;color:var(--muted)">${esc(lang==='ko'?sf.tipKo:sf.tipEn)}</div>${urgHtml}`;
  } else {
    gBadges.innerHTML = `<span class="bd type">PSST · IR · EU · US · RFP</span>`;
    ctx.style.display = 'none';
  }

  const body = document.getElementById('gBody');
  const stageArr = guideCtxRecord ? ((guideCtxRecord.eligibility||{}).founder_stages||[]) : [];
  const hlPre = stageArr.includes('pre_seed') ? 'hl' : '';
  const hlEarly = (stageArr.includes('seed') || stageArr.includes('early_3y')) ? 'hl' : '';
  const hlGrowth = stageArr.includes('growth_7y') ? 'hl' : '';

  if (guideTab === 'compare') {
    body.innerHTML = lang === 'ko' ? `
      <h4 style="margin:6px 0">IR 피치덱 vs 정부지원사업 PSST 핵심 비교</h4>
      <div class="table-wrap"><table class="gtable">
        <tr><th>구분</th><th>IR 피치덱 (투자자용)</th><th>PSST 사업계획서 (정부지원용)</th></tr>
        <tr><td><strong>읽는 사람</strong></td><td>VC · 엔젤 투자자 (성장성·Exit)</td><td>심사위원 (공정성·실현가능성·예산 적정성)</td></tr>
        <tr><td><strong>문체 · 형식</strong></td><td>슬라이드 10~15장 · 스토리텔링 · 도표 중심</td><td>표준 양식(HWP/PDF) · <strong>개조식(□→◦→-)</strong> · 표·근거 중심</td></tr>
        <tr><td><strong>IR 재활용 가능?</strong></td><td colspan="2">✅ <strong>가능:</strong> 시장 문제·제품 핵심·팀 경력 / ❌ <strong>새로 써야 함:</strong> 협약 기간 실행 일정, 비목별 사업비 산출 근거, 고용·매출 목표 산출식</td></tr>
      </table></div>
      <h4 style="margin:12px 0 6px">창업 단계별 심사 포인트 (공고 매칭 시 하이라이트)</h4>
      <div class="table-wrap"><table class="gtable">
        <tr><th>단계</th><th>핵심 가중 포인트</th><th>심사위원이 3초 만에 확인하는 질문</th></tr>
        <tr class="${hlPre}"><td><strong>예비 창업</strong></td><td>Problem(문제 실재성) · Team(실행 의지)</td><td>"정말 고객을 직접 만나봤는가? 협약 내 MVP가 나오는가?"</td></tr>
        <tr class="${hlEarly}"><td><strong>초기 (1~3년)</strong></td><td>Solution(완성도·초기 매출) · 예산 집행</td><td>"기존 방식보다 몇 원/몇 분 줄어드나? 외주비 견적 근거는?"</td></tr>
        <tr class="${hlGrowth}"><td><strong>도약 (3~7년)</strong></td><td>Scale-up(반복 매출·채널·해외/B2B)</td><td>"단가·유지율·마진이 검증됐는가? 지원금 투입 후 성장 배수는?"</td></tr>
      </table></div>
      <h4 style="margin:12px 0 6px">PSST 외 주요 공고 유형별 제출 방식</h4>
      <div class="table-wrap"><table class="gtable">
        <tr><th>유형</th><th>제출 방식 · 준비 핵심</th></tr>
        <tr><td>📘 EU Funding &amp; Tenders</td><td>Part A(온라인 참여기관·예산 폼) + Part B(Excellence·Impact·Implementation 기술서)</td></tr>
        <tr><td>📑 US Grants.gov</td><td>SAM.gov/UEI 사전 등록 → SF-424 표준 양식 + Project Narrative + 예산 정당성</td></tr>
        <tr><td>🏛️ 공공 입찰 · 계약 (RFP)</td><td>과업지시서(SOW) 요구사항 대응표 + 유사 수행실적 + 가격 산출내역서</td></tr>
        <tr><td>⚡ 클라우드 크레딧 / 비자</td><td>크레딧: 회사 도메인·라이브 MVP / 비자: 체류자격·자본금·현지 실행계획 증빙</td></tr>
      </table></div>
    ` : `
      <h4 style="margin:6px 0">IR Pitch Deck vs. Korean Gov-Grant PSST Plan</h4>
      <div class="table-wrap"><table class="gtable">
        <tr><th>Dimension</th><th>IR Pitch Deck (Investors)</th><th>PSST Plan (Gov Grants)</th></tr>
        <tr><td><strong>Audience</strong></td><td>VCs / Angels (growth, ROI, exit)</td><td>Reviewers (fairness, feasibility, budget fit)</td></tr>
        <tr><td><strong>Style &amp; Format</strong></td><td>10–15 visual slides, storytelling</td><td>Official form (HWP/PDF), concise bullet hierarchy (□→◦→-), tables &amp; proof</td></tr>
        <tr><td><strong>What to reuse</strong></td><td colspan="2">✅ <strong>Reuse:</strong> Market problem, product core, team bio · ❌ <strong>Rewrite:</strong> Grant-period execution timeline, itemized budget quotes, hiring/revenue math</td></tr>
      </table></div>
      <h4 style="margin:12px 0 6px">Stage Weight Matrix</h4>
      <div class="table-wrap"><table class="gtable">
        <tr><th>Stage</th><th>Primary Focus</th><th>3-Second Reviewer Question</th></tr>
        <tr class="${hlPre}"><td><strong>Pre-Startup</strong></td><td>Problem validation · Team execution</td><td>"Did you talk to real users? Can an MVP ship in the grant period?"</td></tr>
        <tr class="${hlEarly}"><td><strong>Early (1–3 yrs)</strong></td><td>Traction · Solution · Budget discipline</td><td>"How much time/cost is saved? Is every vendor quote justified?"</td></tr>
        <tr class="${hlGrowth}"><td><strong>Growth (3–7 yrs)</strong></td><td>Scale-up · Repeat revenue · Channels</td><td>"Are unit economics &amp; retention proven? What is the post-grant multiplier?"</td></tr>
      </table></div>
      <h4 style="margin:12px 0 6px">Non-PSST Submission Playbooks</h4>
      <div class="table-wrap"><table class="gtable">
        <tr><th>Type</th><th>Key Submission Requirements</th></tr>
        <tr><td>📘 EU Funding &amp; Tenders</td><td>Part A (portal forms &amp; budget) + Part B (Excellence, Impact, Implementation PDF)</td></tr>
        <tr><td>📑 US Grants.gov</td><td>Active SAM.gov/UEI + SF-424 forms + evidence-backed Project Narrative</td></tr>
        <tr><td>🏛️ Public Tenders (RFP)</td><td>Statement of Work compliance matrix + past references + itemized price bid</td></tr>
        <tr><td>⚡ Cloud Credits / Visas</td><td>Credits: custom domain + live MVP · Visas: capital, entity &amp; local execution proofs</td></tr>
      </table></div>
    `;
  } else if (guideTab === 'template') {
    const tplPlain = lang === 'ko' ? HWP_TEMPLATE : HWP_TEMPLATE_EN;
    const tplMd = lang === 'ko' ? MD_TEMPLATE : MD_TEMPLATE_EN;
    body.innerHTML = `
      <div class="ex-grid">
        <div class="ex-box bad"><strong>❌ ${lang==='ko'?'나쁜 예 (서술형 · 추상어)':'Bad (Vague prose)'}</strong><br>${lang==='ko'
          ? '"최근 많은 소상공인들이 발주 때문에 어려움을 겪고 있으며, 혁신적인 AI 기술로 이를 해결해 시장을 선도하고자 합니다."'
          : '"Many small businesses struggle with ordering, and our innovative AI will revolutionize the market."'}</div>
        <div class="ex-box good"><strong>✅ ${lang==='ko'?'좋은 예 (개조식 · 수치·출처)':'Good (Structured + metrics)'}</strong><br>${lang==='ko'
          ? '◦ <strong>발주 업무 비효율</strong>: 매장당 일 평균 40분 수작업 소요 <em>(자체 인터뷰 12곳, ’26.12)</em> → 자동화 시 <strong>8분(80% 단축)</strong> 목표'
          : '◦ <strong>Manual Ordering Cost</strong>: 40 min/day wasted per store <em>(12 interviews, Dec ’26)</em> → target <strong>8 min (80% cut)</strong>'}</div>
      </div>
      <p style="font-size:12.5px;color:var(--muted);margin:6px 0">${lang==='ko'
        ? '※ <strong>주장-근거-증빙 1줄 원칙</strong>: [핵심 주장] / [수치·출처·시점] / [첨부 증빙 위치]를 맞추세요. AI 초안을 그대로 복붙하지 않도록 <code>[직접 인터뷰 N곳]</code>·<code>[출처]</code> 빈칸을 남겨 두었습니다.'
        : '※ Keep a 1-line <strong>Claim → Metric/Source/Date → Proof attachment</strong> ledger. Bracketed placeholders prevent ungrounded AI-fabricated numbers.'}</p>
      <div class="copy-row">
        <button class="btn pri" id="copyHwpBtn" type="button" style="flex:0 0 auto;padding:0 16px">${lang==='ko'?'📋 HWP용 평문 복사 (□/◦/-)':'📋 Copy Plain Text (□/◦/-)'}</button>
        <button class="btn guide" id="copyMdBtn" type="button" style="flex:0 0 auto;padding:0 16px">${lang==='ko'?'📝 Markdown 복사':'📝 Copy Markdown'}</button>
        <span id="copyMsg" style="font-size:12.5px;color:var(--green);align-self:center"></span>
      </div>
      <pre class="tpl-pre" id="tplPre">${esc(tplPlain)}</pre>
    `;
    document.getElementById('copyHwpBtn').onclick = () => { document.getElementById('tplPre').textContent = tplPlain; copyTpl(tplPlain, lang==='ko'?'HWP용 평문 복사 완료!':'Copied plain text!'); };
    document.getElementById('copyMdBtn').onclick = () => { document.getElementById('tplPre').textContent = tplMd; copyTpl(tplMd, lang==='ko'?'Markdown 복사 완료!':'Copied Markdown!'); };
  } else {
    const saved = getChecklistState();
    const doneCnt = CHECKLIST_ITEMS.filter(it => saved[it.id]).length;
    body.innerHTML = `
      <h4 style="margin:6px 0">${lang==='ko'?'무서버 개조식 자가진단 (브라우저 내 로컬 실행 · API 0원)':'Zero-Server Draft Linter (Runs 100% locally)'}</h4>
      <textarea class="lint-ta" id="lintInput" placeholder="${esc(t.lintPh)}"></textarea>
      <div class="copy-row">
        <button class="btn pri" id="runLintBtn" type="button" style="flex:0 0 auto;padding:0 16px">${esc(t.lintBtn)}</button>
      </div>
      <div class="lint-out" id="lintOut" style="display:none"></div>
      <h4 style="margin:16px 0 6px">${lang==='ko'?`제출 직전 실격 방지 체크리스트 (${doneCnt}/${CHECKLIST_ITEMS.length})`:`Pre-Submit Disqualification Checklist (${doneCnt}/${CHECKLIST_ITEMS.length})`}</h4>
      <div class="chk-list">${CHECKLIST_ITEMS.map(it => `
        <label class="chk-item">
          <input type="checkbox" data-chk="${it.id}" ${saved[it.id]?'checked':''}>
          <span>${esc(it[lang])}</span>
        </label>`).join('')}
      </div>
    `;
    document.getElementById('runLintBtn').onclick = () => {
      const txt = (document.getElementById('lintInput').value || '').trim();
      const out = document.getElementById('lintOut');
      out.style.display = 'block';
      if (!txt) { out.textContent = lang==='ko'?'검사할 초안을 1줄 이상 입력해 주세요.':'Please enter at least one line to check.'; return; }
      const absWords = ['혁신적','획기적','다양한','최고','선도','많은','압도적','완벽한','revolutionary','innovative','best','leading','many'];
      const foundAbs = absWords.filter(w => txt.toLowerCase().includes(w));
      const longLines = txt.split('\n').filter(l => l.trim().length > 65).length;
      const hasNum = /\d+/.test(txt);
      const hasSrc = /출처|인터뷰|통계|견적|source|interview|dec|’2[4-7]|202[4-7]/i.test(txt);
      const msgs = [];
      msgs.push(foundAbs.length
        ? `⚠️ ${lang==='ko'?'추상어 감지':'Vague words'}: <strong>${esc(foundAbs.join(', '))}</strong>`
        : `✅ ${lang==='ko'?'추상어 없음':'No vague hype words'}`);
      msgs.push(longLines
        ? `⚠️ ${lang==='ko'?`65자 초과 긴 줄 ${longLines}개 — 1줄 1메시지로 분리 권장`:`${longLines} line(s) over 65 chars — split into concise bullets`}`
        : `✅ ${lang==='ko'?'문장 길이 양호':'Line lengths concise'}`);
      msgs.push(hasNum
        ? `✅ ${lang==='ko'?'수치 포함됨':'Contains numeric metrics'}`
        : `⚠️ ${lang==='ko'?'수치 없음 — 몇 원/몇 분/% 근거 추가 권장':'No numbers found — add measurable metrics'}`);
      msgs.push(hasSrc
        ? `✅ ${lang==='ko'?'출처/시점 표현 포함':'Source/date marker found'}`
        : `⚠️ ${lang==='ko'?'출처·기준 시점 없음 — (출처: OO, ’26.12) 추가 권장':'No source/date marker found'}`);
      out.innerHTML = msgs.join('<br>');
    };
    body.querySelectorAll('input[data-chk]').forEach(cb => {
      cb.onchange = () => {
        const cur = getChecklistState();
        cur[cb.dataset.chk] = cb.checked;
        saveChecklistState(cur);
        renderGuide();
      };
    });
  }
}

function copyTpl(text, okMsg){
  const el = document.getElementById('copyMsg');
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(() => { if (el) el.textContent = okMsg; }).catch(() => { if (el) el.textContent = okMsg; });
  } else if (el) el.textContent = okMsg;
}

function resetAll(){
  Object.assign(state, { status:'all', scope:'all', topic:'all', type:'all', stage:'all', region:'all', nat:'all', sort:'deadline', q:'' });
  visibleLimit = PAGE_SIZE;
  document.getElementById('q').value = '';
  render();
}

function setLang(l){
  lang = l;
  localStorage.setItem('seednow_lang', l);
  const url = new URL(location.href);
  url.searchParams.set('lang', l);
  history.replaceState({}, '', url);
  render();
  if (document.getElementById('guideBg').classList.contains('open')) renderGuide();
}

document.getElementById('btnEn').onclick = () => setLang('en');
document.getElementById('btnKo').onclick = () => setLang('ko');
document.getElementById('btnLarge').onclick = () => {
  largeMode = !largeMode;
  document.documentElement.classList.toggle('large-mode', largeMode);
  try { localStorage.setItem('seednow_large', largeMode ? '1' : '0'); } catch {}
  renderStaticText();
};
document.getElementById('openGuideBtn').onclick = () => openGuide(null);
document.getElementById('footGuide').onclick = (e) => { e.preventDefault(); openGuide(null); };
document.getElementById('q').addEventListener('input', e => { state.q = e.target.value; visibleLimit = PAGE_SIZE; render(); });
document.getElementById('clearQ').onclick = () => { state.q = ''; document.getElementById('q').value = ''; visibleLimit = PAGE_SIZE; render(); };
document.getElementById('resetBtn').onclick = resetAll;
document.getElementById('quickForeignBtn').onclick = () => { state.nat = state.nat === 'foreign' ? 'all' : 'foreign'; visibleLimit = PAGE_SIZE; render(); };
document.getElementById('moreBtn').onclick = () => { visibleLimit += PAGE_SIZE; render(); };
document.getElementById('selStage').onchange = e => { state.stage = e.target.value; visibleLimit = PAGE_SIZE; render(); };
document.getElementById('selRegion').onchange = e => { state.region = e.target.value; visibleLimit = PAGE_SIZE; render(); };
document.getElementById('selNat').onchange = e => { state.nat = e.target.value; visibleLimit = PAGE_SIZE; render(); };
document.getElementById('selSort').onchange = e => { state.sort = e.target.value; render(); };
document.getElementById('kpis').addEventListener('click', e => {
  const b = e.target.closest('.kpi'); if (!b) return;
  state.status = b.dataset.status; visibleLimit = PAGE_SIZE; render();
});
document.getElementById('scopePills').addEventListener('click', e => {
  const b = e.target.closest('.pill'); if (!b) return;
  state.scope = b.dataset.scope; visibleLimit = PAGE_SIZE; render();
});
document.getElementById('topicPills').addEventListener('click', e => {
  const b = e.target.closest('.pill'); if (!b) return;
  state.topic = b.dataset.topic; visibleLimit = PAGE_SIZE; render();
});
document.getElementById('typePills').addEventListener('click', e => {
  const b = e.target.closest('.pill'); if (!b) return;
  state.type = b.dataset.type; visibleLimit = PAGE_SIZE; render();
});
document.getElementById('grid').addEventListener('click', e => {
  const gb = e.target.closest('button[data-guide-cid]');
  if (gb) { openGuide(findRecord(gb.dataset.guideCid)); return; }
  const b = e.target.closest('button[data-cid]');
  if (b) openModal(b.dataset.cid);
});
document.getElementById('gTabs').addEventListener('click', e => {
  const b = e.target.closest('.gtab'); if (!b) return;
  guideTab = b.dataset.gtab; renderGuide();
});
document.getElementById('mClose').onclick = () => document.getElementById('modalBg').classList.remove('open');
document.getElementById('mClose2').onclick = () => document.getElementById('modalBg').classList.remove('open');
document.getElementById('modalBg').addEventListener('click', e => { if (e.target.id === 'modalBg') e.target.classList.remove('open'); });
document.getElementById('gClose').onclick = () => document.getElementById('guideBg').classList.remove('open');
document.getElementById('gClose2').onclick = () => document.getElementById('guideBg').classList.remove('open');
document.getElementById('guideBg').addEventListener('click', e => { if (e.target.id === 'guideBg') e.target.classList.remove('open'); });
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') {
    document.getElementById('modalBg').classList.remove('open');
    document.getElementById('guideBg').classList.remove('open');
  }
});

function hydrate(r){
  r._regions = normRegions(r);
  r._hay = buildSearchHaystack(r);
  return r;
}

Promise.all([
  fetch('/v1/active.json').then(r => r.json()),
  fetch('/v1/upcoming.json').then(r => r.ok ? r.json() : { records: [] }).catch(() => ({ records: [] }))
]).then(([act, up]) => {
  allRecords = (act.records || []).map(hydrate);
  upcomingRecords = (up.records || []).map(hydrate);
  genAt = act.generated_at_utc || '';
  render();
  const qs = new URLSearchParams(location.search);
  if (location.pathname === '/guide' || qs.get('guide') === '1') openGuide(null);
}).catch(e => {
  document.getElementById('grid').innerHTML = `<div class="empty"><h3>${esc(String(e))}</h3></div>`;
});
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
                    "effective_coverage": manifest.get("effective_coverage", "unknown"),
                    "counts": manifest.get("counts", {}),
                    "sources": manifest.get("sources", {}),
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

        if path == "/v1/upcoming.json":
            p = d / "upcoming_watchlist.jsonl"
            recs = []
            if p.is_file():
                for line in p.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        recs.append(json.loads(line))
                    except Exception:
                        pass
            self._json(200, {"count": len(recs), "records": recs})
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

        if path in ("/", "/index.html", "/guide"):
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
