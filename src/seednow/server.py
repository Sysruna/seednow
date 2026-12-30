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
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SeedNow — Active Startup Grants, Credits &amp; Visas</title>
<meta name="description" content="Browse active startup grants, cloud credits, office spaces, accelerators, and visas in an easy card layout. Expired programs are automatically hidden.">
<style>
  :root{
    --bg:#060a14;--bg2:#0b1222;--card:#0f172a;--card-h:#131f38;--line:#1e293b;--line2:#334155;
    --fg:#f1f5f9;--sub:#94a3b8;--muted:#64748b;
    --em:#10b981;--em-bg:rgba(16,185,129,.14);--em-bd:rgba(16,185,129,.42);
    --am:#f59e0b;--am-bg:rgba(245,158,11,.14);--am-bd:rgba(245,158,11,.45);
    --bl:#38bdf8;--bl-bg:rgba(56,189,248,.13);--bl-bd:rgba(56,189,248,.4);
    --vi:#a78bfa;--vi-bg:rgba(167,139,250,.14);--vi-bd:rgba(167,139,250,.4);
    --r:16px;
  }
  *{box-sizing:border-box}
  html,body{margin:0;padding:0;background:radial-gradient(900px 420px at 12% -6%,rgba(16,185,129,.14),transparent 65%),radial-gradient(800px 380px at 90% 0%,rgba(56,189,248,.10),transparent 60%),var(--bg);color:var(--fg);font-family:system-ui,-apple-system,"Pretendard","Noto Sans KR","Segoe UI",sans-serif;line-height:1.5;-webkit-font-smoothing:antialiased}
  a{color:var(--bl);text-decoration:none}
  button,select,input{font:inherit;color:inherit}
  .wrap{max-width:1240px;margin:0 auto;padding:0 18px 48px}
  header.top{position:sticky;top:0;z-index:20;background:rgba(6,10,20,.84);backdrop-filter:blur(12px);border-bottom:1px solid var(--line)}
  .top-in{max-width:1240px;margin:0 auto;padding:12px 18px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
  .brand{display:flex;align-items:center;gap:10px;font-weight:800;font-size:18px;letter-spacing:-.02em;color:var(--fg)}
  .brand-dot{width:28px;height:28px;border-radius:9px;background:linear-gradient(135deg,#10b981,#38bdf8);display:inline-flex;align-items:center;justify-content:center;color:#052e16;font-size:15px;font-weight:900;box-shadow:0 4px 16px rgba(16,185,129,.28)}
  .top-r{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
  .nav-links{display:flex;align-items:center;gap:8px;font-size:12.5px}
  .nav-links a{color:var(--sub);padding:5px 9px;border-radius:8px;border:1px solid transparent;transition:.15s}
  .nav-links a:hover{color:var(--fg);border-color:var(--line2);background:var(--card)}
  .lang-sw{display:inline-flex;border:1px solid var(--line2);border-radius:999px;overflow:hidden;background:var(--bg2);padding:2px}
  .lang-sw button{border:0;background:transparent;color:var(--sub);padding:4px 12px;font-size:12px;font-weight:700;border-radius:999px;cursor:pointer;transition:.15s}
  .lang-sw button.on{background:var(--em);color:#052e16}
  .hero{padding:24px 0 16px}
  .hero h1{margin:0 0 6px;font-size:clamp(24px,3.6vw,34px);letter-spacing:-.025em;line-height:1.2}
  .hero p{margin:0;color:var(--sub);font-size:clamp(13.5px,1.8vw,15.5px);max-width:760px}
  .updated-line{margin-top:8px;font-size:12px;color:var(--muted);display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .dot-live{width:7px;height:7px;border-radius:50%;background:var(--em);display:inline-block;box-shadow:0 0 0 3px rgba(16,185,129,.22)}
  .kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:14px 0 18px}
  .kpi{text-align:left;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:13px 15px;cursor:pointer;transition:.15s}
  .kpi:hover{border-color:var(--line2);transform:translateY(-1px)}
  .kpi.on{border-color:var(--em);background:linear-gradient(180deg,rgba(16,185,129,.12),var(--card))}
  .kpi.am.on{border-color:var(--am);background:linear-gradient(180deg,rgba(245,158,11,.12),var(--card))}
  .kpi.bl.on{border-color:var(--bl);background:linear-gradient(180deg,rgba(56,189,248,.12),var(--card))}
  .kpi small{display:block;font-size:12px;color:var(--sub);font-weight:600}
  .kpi b{display:block;font-size:clamp(22px,3vw,28px);margin-top:2px;letter-spacing:-.02em}
  .kpi.am b{color:#fbbf24}.kpi.em b{color:#34d399}.kpi.bl b{color:#7dd3fc}
  .panel{background:rgba(15,23,42,.88);border:1px solid var(--line);border-radius:18px;padding:16px;margin-bottom:18px;display:flex;flex-direction:column;gap:13px}
  .search-box{position:relative;flex:1;min-width:0}
  .search-box input{width:100%;height:46px;padding:0 42px 0 42px;border-radius:12px;border:1px solid var(--line2);background:var(--bg2);color:var(--fg);font-size:14.5px;outline:none;transition:.15s}
  .search-box input:focus{border-color:var(--em);box-shadow:0 0 0 3px rgba(16,185,129,.16)}
  .search-ico{position:absolute;left:14px;top:50%;transform:translateY(-50%);color:var(--muted);font-size:16px;pointer-events:none}
  .clear-x{position:absolute;right:8px;top:50%;transform:translateY(-50%);border:0;background:transparent;color:var(--muted);width:32px;height:32px;border-radius:8px;cursor:pointer;font-size:18px;display:none}
  .clear-x:hover{color:var(--fg);background:var(--line)}
  .grp-lbl{font-size:11.5px;font-weight:700;color:var(--muted);text-transform:uppercase;letter-spacing:.05em;margin-bottom:6px}
  .pills{display:flex;flex-wrap:wrap;gap:7px}
  .pill{border:1px solid var(--line2);background:var(--bg2);color:var(--sub);padding:6px 12px;border-radius:999px;font-size:12.5px;font-weight:600;cursor:pointer;transition:.15s;display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
  .pill:hover{border-color:var(--bl);color:var(--fg)}
  .pill.on{background:var(--em-bg);border-color:var(--em-bd);color:#a7f3d0}
  .pill .cnt{font-size:11px;padding:0 6px;border-radius:999px;background:rgba(148,163,184,.16);color:#cbd5e1;font-weight:700}
  .pill.on .cnt{background:rgba(16,185,129,.28);color:#ecfdf5}
  .selects{display:grid;grid-template-columns:repeat(4,minmax(0,1fr)) auto;gap:8px;align-items:end}
  .sel-wrap label{display:block;font-size:11px;font-weight:700;color:var(--muted);margin-bottom:4px;letter-spacing:.03em}
  .sel-wrap select{width:100%;height:38px;border-radius:10px;border:1px solid var(--line2);background:var(--bg2);color:var(--fg);padding:0 10px;font-size:13px;outline:none;cursor:pointer}
  .sel-wrap select:focus{border-color:var(--em)}
  .reset-btn{height:38px;padding:0 14px;border-radius:10px;border:1px solid var(--line2);background:transparent;color:var(--sub);font-size:12.5px;font-weight:700;cursor:pointer;white-space:nowrap}
  .reset-btn:hover{border-color:var(--fg);color:var(--fg)}
  .result-bar{display:flex;align-items:center;justify-content:space-between;gap:10px;margin:0 0 12px;font-size:13px;color:var(--sub);flex-wrap:wrap}
  .result-bar b{color:var(--fg)}
  .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:14px}
  .card{background:var(--card);border:1px solid var(--line);border-radius:var(--r);padding:16px;display:flex;flex-direction:column;gap:10px;transition:transform .16s,border-color .16s,background .16s;min-width:0}
  .card:hover{transform:translateY(-2px);border-color:var(--line2);background:var(--card-h)}
  .card-top{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
  .badges{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
  .bd{font-size:11.5px;font-weight:700;padding:3px 9px;border-radius:999px;border:1px solid var(--line2);background:var(--bg2);color:#cbd5e1;white-space:nowrap}
  .bd.closing_soon{background:var(--am-bg);border-color:var(--am-bd);color:#fcd34d}
  .bd.open{background:var(--em-bg);border-color:var(--em-bd);color:#6ee7b7}
  .bd.rolling{background:var(--bl-bg);border-color:var(--bl-bd);color:#7dd3fc}
  .bd.type{background:var(--vi-bg);border-color:var(--vi-bd);color:#ddd6fe}
  .bd.good{background:rgba(16,185,129,.09);border-color:rgba(16,185,129,.28);color:#a7f3d0;font-weight:600}
  .dday{font-size:12px;font-weight:800;color:#fbbf24;white-space:nowrap}
  .dday.safe{color:#34d399}.dday.roll{color:#7dd3fc}
  .card h3{margin:0;font-size:15.5px;line-height:1.4;font-weight:700;color:var(--fg);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
  .card h3 a{color:inherit}.card h3 a:hover{color:#7dd3fc}
  .agency{font-size:12.5px;color:var(--sub);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .summary{margin:0;font-size:13px;color:#cbd5e1;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;min-height:38px}
  .chips{display:flex;flex-wrap:wrap;gap:5px}
  .chip{font-size:11.5px;color:#cbd5e1;background:rgba(30,41,59,.85);border:1px solid var(--line);padding:2px 8px;border-radius:7px;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .card-meta{font-size:12px;color:var(--muted);display:flex;justify-content:space-between;gap:8px;padding-top:6px;border-top:1px dashed var(--line);flex-wrap:wrap}
  .card-foot{display:grid;grid-template-columns:1fr 1.25fr;gap:8px;margin-top:auto;padding-top:2px}
  .btn{height:38px;border-radius:10px;border:1px solid var(--line2);background:var(--bg2);color:var(--fg);font-size:12.5px;font-weight:700;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:5px;transition:.15s;text-align:center}
  .btn:hover{border-color:var(--bl);color:#e0f2fe}
  .btn.prim{background:linear-gradient(135deg,#059669,#0284c7);border-color:transparent;color:#fff}
  .btn.prim:hover{filter:brightness(1.08);color:#fff}
  .empty{grid-column:1/-1;text-align:center;padding:54px 20px;background:var(--card);border:1px dashed var(--line2);border-radius:18px;color:var(--sub)}
  .empty h3{margin:0 0 6px;color:var(--fg)}
  .modal-bg{position:fixed;inset:0;background:rgba(2,6,23,.78);backdrop-filter:blur(6px);z-index:100;display:none;align-items:center;justify-content:center;padding:16px}
  .modal-bg.open{display:flex}
  .modal{width:100%;max-width:680px;max-height:88vh;overflow:auto;background:#0f172a;border:1px solid var(--line2);border-radius:20px;padding:22px;box-shadow:0 24px 64px rgba(0,0,0,.6)}
  .m-head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;margin-bottom:12px}
  .m-head h2{margin:6px 0 0;font-size:19px;line-height:1.35}
  .m-close{border:1px solid var(--line2);background:var(--bg2);color:var(--sub);width:36px;height:36px;border-radius:10px;font-size:18px;cursor:pointer;flex-shrink:0}
  .m-close:hover{color:var(--fg);border-color:var(--fg)}
  .m-sec{margin-top:14px;padding-top:12px;border-top:1px solid var(--line)}
  .m-sec h4{margin:0 0 6px;font-size:12.5px;color:var(--sub);text-transform:uppercase;letter-spacing:.04em}
  .m-kv{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
  .m-box{background:var(--bg2);border:1px solid var(--line);border-radius:10px;padding:9px 11px;font-size:13px}
  .m-box small{display:block;color:var(--muted);font-size:11px;font-weight:700}
  .m-list{margin:0;padding-left:18px;font-size:13px;color:#cbd5e1;display:flex;flex-direction:column;gap:4px}
  .m-foot{display:flex;gap:10px;justify-content:flex-end;margin-top:18px;flex-wrap:wrap}
  footer{margin-top:34px;padding-top:18px;border-top:1px solid var(--line);display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;font-size:12px;color:var(--muted)}
  @media(max-width:900px){
    .kpis{grid-template-columns:repeat(2,minmax(0,1fr))}
    .selects{grid-template-columns:repeat(2,minmax(0,1fr))}
    .reset-btn{grid-column:1/-1}
  }
  @media(max-width:520px){
    .wrap{padding:0 12px 36px}
    .top-in{padding:10px 12px}
    .nav-links{display:none}
    .grid{grid-template-columns:1fr}
    .m-kv{grid-template-columns:1fr}
    .panel{padding:12px}
    .kpi{padding:11px 12px}
  }
</style>
</head>
<body>
<header class="top">
  <div class="top-in">
    <a class="brand" href="/"><span class="brand-dot">S</span><span>SeedNow</span></a>
    <div class="top-r">
      <nav class="nav-links">
        <a href="/v1/active.json" target="_blank" rel="noopener">JSON</a>
        <a href="/v1/feeds/active.xml" target="_blank" rel="noopener">RSS</a>
        <a href="/v1/feeds/deadlines.ics" target="_blank" rel="noopener">iCal</a>
        <a href="https://github.com/Sysruna/seednow" target="_blank" rel="noopener">GitHub</a>
      </nav>
      <div class="lang-sw" role="group" aria-label="Language">
        <button type="button" id="btnEn">EN</button>
        <button type="button" id="btnKo">한국어</button>
      </div>
    </div>
  </div>
</header>

<div class="wrap">
  <section class="hero">
    <h1 id="heroTitle">Find active startup support at a glance</h1>
    <p id="heroSub">Startup grants, cloud credits, office spaces, accelerators, and visas — expired or discontinued items are automatically removed.</p>
    <div class="updated-line"><span class="dot-live"></span><span id="metaLine">Loading live verified programs…</span></div>
  </section>

  <section class="kpis" id="kpis">
    <button type="button" class="kpi on" data-status="all"><small id="kAllL">Active Total</small><b id="kAll">–</b></button>
    <button type="button" class="kpi am" data-status="closing_soon"><small id="kSoonL">Closing Soon (D-7)</small><b id="kSoon">–</b></button>
    <button type="button" class="kpi em" data-status="open"><small id="kOpenL">Open Now</small><b id="kOpen">–</b></button>
    <button type="button" class="kpi bl" data-status="rolling"><small id="kRollL">Always Open / Rolling</small><b id="kRoll">–</b></button>
  </section>

  <section class="panel" aria-label="Filters">
    <div class="search-box">
      <span class="search-ico" aria-hidden="true">⌕</span>
      <input id="q" type="search" autocomplete="off" placeholder="Search by idea, keyword, or agency (e.g. AI, office, Seoul, NVIDIA, visa)">
      <button id="clearQ" class="clear-x" type="button" aria-label="Clear search">×</button>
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
      <div class="sel-wrap">
        <label for="selStage" id="lblStage">Business Stage</label>
        <select id="selStage"></select>
      </div>
      <div class="sel-wrap">
        <label for="selRegion" id="lblRegion">Region</label>
        <select id="selRegion"></select>
      </div>
      <div class="sel-wrap">
        <label for="selNat" id="lblNat">Eligibility / Nationality</label>
        <select id="selNat"></select>
      </div>
      <div class="sel-wrap">
        <label for="selSort" id="lblSort">Sort By</label>
        <select id="selSort"></select>
      </div>
      <button type="button" class="reset-btn" id="resetBtn">Reset Filters</button>
    </div>
  </section>

  <div class="result-bar">
    <span id="resultCount">Loading…</span>
    <span id="activeNote" style="font-size:12px"></span>
  </div>

  <main class="grid" id="grid"></main>

  <footer>
    <span id="footL">SeedNow by Sysruna · Code Apache-2.0 / Data CC BY 4.0</span>
    <span><a href="https://www.sysruna.com/oss/seednow" target="_blank" rel="noopener">Docs</a> · <a href="/v1/active.json" target="_blank" rel="noopener">API</a> · <a href="/health" target="_blank" rel="noopener">Health</a></span>
  </footer>
</div>

<div class="modal-bg" id="modalBg" role="dialog" aria-modal="true">
  <div class="modal" id="modalBody"></div>
</div>

<script>
const TOPIC_DEFS = [
  { id: 'all', en: 'All Topics', ko: '전체 분야', match: () => true },
  { id: 'ai_tech', en: 'AI · Cloud · Deep Tech', ko: 'AI · 클라우드 · 딥테크', domains: ['AI','클라우드','딥테크','로보틱스','데이터사이언스','엣지컴퓨팅','보안','기술창업','신산업'], kw: ['ai','cloud','클라우드','인공지능','딥테크','데이터','보안','gpu','iot'] },
  { id: 'biz', en: 'Commercialization & Sales', ko: '사업화 · 판로 · 홍보', domains: ['사업화','판로ㆍ해외진출','커머스','콘텐츠','인력'], kw: ['사업화','홍보','특허','바우처','마케팅','판로','인증','벤처'] },
  { id: 'space', en: 'Office & Incubator', ko: '사무공간 · 입주 · 보육', domains: ['시설ㆍ공간ㆍ보육'], kw: ['입주','공유오피스','보육센터','창업공간','팩토리'] },
  { id: 'edu', en: 'Education & Mentoring', ko: '교육 · 멘토링 · 행사', domains: ['멘토링ㆍ컨설팅ㆍ교육','창업교육','행사ㆍ네트워크'], kw: ['교육','부트캠프','멘토링','컨설팅','포럼','페스티벌','캠프'] },
  { id: 'global', en: 'Global & Visa', ko: '글로벌 · 해외 · 비자', domains: ['글로벌'], kw: ['글로벌','비자','visa','해외','global','y combinator','japan','일본'] },
  { id: 'any', en: 'All Industries', ko: '전 분야', domains: ['전 분야'], kw: [] },
];

const TYPE_DEFS = [
  { id: 'all', en: 'All Types', ko: '전체 유형' },
  { id: 'grant', en: 'Grants & Support', ko: '지원금 · 프로그램' },
  { id: 'credit', en: 'Cloud Credits', ko: '클라우드 크레딧' },
  { id: 'accelerator_program', en: 'Accelerators', ko: '액셀러레이터' },
  { id: 'visa_program', en: 'Startup Visas', ko: '스타트업 비자' },
  { id: 'equity_investment', en: 'Investment', ko: '지분 투자' },
];

const STAGE_DEFS = [
  { id: 'all', en: 'All Stages', ko: '전체 단계' },
  { id: 'pre_seed', en: 'Pre-seed (Idea)', ko: '예비 창업자' },
  { id: 'seed', en: 'Seed (< 1 yr)', ko: '초기 시드 (1년 미만)' },
  { id: 'early_3y', en: 'Early (< 3 yrs)', ko: '초기 창업 (3년 미만)' },
  { id: 'growth_7y', en: 'Growth (< 7 yrs)', ko: '도약기 (7년 미만)' },
];

const NAT_DEFS = [
  { id: 'all', en: 'All Eligibility', ko: '전체 대상' },
  { id: 'kr_entity', en: 'Korean Entity', ko: '국내 법인·창업자' },
  { id: 'foreign', en: 'Foreign / Global', ko: '외국인 · 해외 법인' },
  { id: 'any', en: 'Open to Any', ko: '국적 무관' },
];

const STATUS_MAP = {
  closing_soon: { en: 'Closing Soon', ko: '마감 임박' },
  open: { en: 'Open', ko: '모집 중' },
  rolling: { en: 'Rolling', ko: '상시 모집' },
  upcoming: { en: 'Upcoming', ko: '모집 예정' },
};

const TYPE_MAP = {
  grant: { en: 'Grant / Support', ko: '정부·기관 지원' },
  credit: { en: 'Cloud Credit', ko: '클라우드 크레딧' },
  accelerator_program: { en: 'Accelerator', ko: '액셀러레이터' },
  visa_program: { en: 'Startup Visa', ko: '창업 비자' },
  equity_investment: { en: 'Equity Invest', ko: '투자 프로그램' },
};

const DOMAIN_EN = {
  '사업화':'Commercialization','시설ㆍ공간ㆍ보육':'Office & Space','멘토링ㆍ컨설팅ㆍ교육':'Mentoring & Edu',
  '전 분야':'All Fields','행사ㆍ네트워크':'Events & Network','딥테크':'Deep Tech','글로벌':'Global',
  '인력':'Talent','창업교육':'Education','판로ㆍ해외진출':'Market Access','보안':'Security',
  '엣지컴퓨팅':'Edge Computing','로보틱스':'Robotics','데이터사이언스':'Data Science',
  '커머스':'Commerce','콘텐츠':'Content','기술창업':'Tech Startup','신산업':'New Industry','클라우드':'Cloud','AI':'AI'
};

const STAGE_LABEL = {
  pre_seed: { en:'Pre-seed', ko:'예비' },
  seed: { en:'Seed', ko:'시드' },
  early_3y: { en:'<3y', ko:'3년미만' },
  growth_7y: { en:'<7y', ko:'7년미만' },
};

const UI = {
  en: {
    heroTitle: 'Find active startup support at a glance',
    heroSub: 'Startup grants, cloud credits, office spaces, accelerators, and visas — expired or discontinued items are automatically removed.',
    loading: 'Loading live verified programs…',
    meta: (n, ts) => `Live verified · ${n} active programs · Updated ${ts} · Data CC BY 4.0`,
    kAll:'Active Total', kSoon:'Closing Soon (D-7)', kOpen:'Open Now', kRoll:'Always Open / Rolling',
    ph:'Search by idea, keyword, or agency (e.g. AI, office, Seoul, NVIDIA, visa)',
    lblTopic:'Topic / Business Field', lblType:'Support Type', lblStage:'Business Stage',
    lblRegion:'Region', lblNat:'Eligibility / Nationality', lblSort:'Sort By',
    allRegions:'All Regions', reset:'Reset Filters',
    sorts:[['deadline','Deadline Soonest'],['open','Newest Open'],['title','Title A–Z']],
    showing:(v,t)=>`Showing <b>${v}</b> of <b>${t}</b> active programs`,
    activeNote:'No signup · Direct official links only',
    details:'Details', official:'Official Site →',
    noRepay:'Non-repayable', noEquity:'No equity', equity:'Equity required',
    deadline:'Deadline', rolling:'Always open', unknown:'Check notice',
    emptyH:'No matching programs found', emptyP:'Try a broader keyword or clear one of the filters.',
    footL:'SeedNow by Sysruna · Code Apache-2.0 / Data CC BY 4.0',
    mSummary:'Overview', mAgency:'Agency', mType:'Support Type', mDue:'Deadline', mRegion:'Region',
    mNat:'Target Eligibility', mStage:'Stages', mCaveats:'Important Notes & Requirements',
    mDisq:'Disqualifiers / Limits', mVisa:'Visa Requirements', mSources:'Official Sources',
    mClose:'Close', mGo:'Go to Official Notice →', locale:'en-US',
    natMap:{kr_entity:'Korean Entity', foreign_national:'Foreign National', foreign_entity:'Foreign Entity', any:'Any Nationality'},
    regionGlobal:'Global', regionKr:'Korea (Nationwide)',
  },
  ko: {
    heroTitle: '내 사업에 맞는 지원사업, 한눈에 찾기',
    heroSub: '창업 지원금·클라우드 크레딧·입주 공간·액셀러레이터·비자 정보를 모았습니다. 마감되거나 중단된 공고는 자동으로 제외됩니다.',
    loading: '실시간 검증된 공고를 불러오는 중…',
    meta: (n, ts) => `실시간 검증 · 현재 신청 가능 ${n}건 · 갱신 ${ts} · 데이터 CC BY 4.0`,
    kAll:'전체 신청 가능', kSoon:'마감 임박 (D-7)', kOpen:'모집 중', kRoll:'상시 모집',
    ph:'검색: 사업 분야, 키워드, 기관명 (예: AI, 입주, 서울, NVIDIA, 비자)',
    lblTopic:'주제 · 내 사업 분야', lblType:'지원 유형', lblStage:'창업 단계',
    lblRegion:'지역', lblNat:'신청 대상', lblSort:'정렬',
    allRegions:'전체 지역', reset:'필터 초기화',
    sorts:[['deadline','마감 임박순'],['open','최신 공고순'],['title','이름순']],
    showing:(v,t)=>`전체 <b>${t}</b>건 중 <b>${v}</b>건 표시 중`,
    activeNote:'로그인 불필요 · 공식 원문 링크만 제공',
    details:'상세 보기', official:'공식 공고 →',
    noRepay:'비상환', noEquity:'지분 미요구', equity:'지분 조건 있음',
    deadline:'마감', rolling:'상시 모집', unknown:'원문 확인',
    emptyH:'조건에 맞는 지원사업이 없습니다', emptyP:'검색어를 줄이거나 필터를 초기화해 보세요.',
    footL:'SeedNow (Sysruna) · 코드 Apache-2.0 / 데이터 CC BY 4.0',
    mSummary:'지원 요약', mAgency:'주관 기관', mType:'지원 유형', mDue:'마감 일정', mRegion:'대상 지역',
    mNat:'신청 자격(국적)', mStage:'대상 창업 단계', mCaveats:'핵심 유의사항 · 자격 요건',
    mDisq:'제한 · 결격사유 안내', mVisa:'비자 요건', mSources:'공식 출처',
    mClose:'닫기', mGo:'공식 공고 열기 →', locale:'ko-KR',
    natMap:{kr_entity:'국내 법인·창업자', foreign_national:'외국인 개인', foreign_entity:'해외 법인', any:'국적 무관'},
    regionGlobal:'글로벌', regionKr:'전국',
  }
};

const urlLang = new URLSearchParams(location.search).get('lang');
let lang = (urlLang === 'ko' || urlLang === 'en') ? urlLang : (localStorage.getItem('seednow_lang') === 'ko' ? 'ko' : 'en');
let allRecords = [], genAt = '';
const state = { status:'all', topic:'all', type:'all', stage:'all', region:'all', nat:'all', sort:'deadline', q:'' };

const esc = (v) => String(v ?? '').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));

function normRegions(r){
  const raw = (r.eligibility || {}).regions;
  const out = [];
  if (Array.isArray(raw)) {
    raw.forEach(x => { const s = String(x || '').trim(); if (s.length >= 2) out.push(s); });
  } else if (typeof raw === 'string' && raw.trim().length >= 2) {
    out.push(raw.trim());
  }
  if (!out.length) {
    if (r.country_scope === 'GLOBAL') out.push('Global');
    else if (r.country_scope === 'JP') out.push('Japan');
    else out.push('전국');
  }
  return [...new Set(out)];
}

function daysLeft(iso){
  if (!iso) return null;
  return Math.ceil((new Date(iso).getTime() - Date.now()) / 86400000);
}

function fmtDate(iso){
  if (!iso) return UI[lang].rolling;
  try {
    const d = new Date(iso);
    if (isNaN(d.getTime())) return UI[lang].unknown;
    return d.toLocaleDateString(UI[lang].locale, { year:'numeric', month:'short', day:'numeric', timeZone: lang==='ko'?'Asia/Seoul':'UTC' });
  } catch { return iso; }
}

function fmtGen(iso){
  if (!iso) return '';
  try {
    return new Date(iso).toLocaleString(UI[lang].locale, { month:'short', day:'numeric', hour:'2-digit', minute:'2-digit', timeZone: lang==='ko'?'Asia/Seoul':'UTC' }) + (lang==='ko'?' KST':' UTC');
  } catch { return iso; }
}

function topicMatches(r, tid){
  if (tid === 'all') return true;
  const def = TOPIC_DEFS.find(x => x.id === tid);
  if (!def) return true;
  if (tid === 'global' && (r.country_scope !== 'KR' || r.funding_nature === 'visa_program')) return true;
  const doms = (r.eligibility || {}).domains || [];
  if (def.domains && doms.some(d => def.domains.includes(d))) return true;
  const hay = (r.title + ' ' + ((r.support_terms||{}).summary||'')).toLowerCase();
  return (def.kw || []).some(k => hay.includes(k));
}

function natMatches(r, nid){
  if (nid === 'all') return true;
  const arr = Array.isArray(r.target_nationality) ? r.target_nationality : [r.target_nationality];
  if (nid === 'foreign') return arr.includes('foreign_national') || arr.includes('foreign_entity') || arr.includes('any');
  return arr.includes(nid);
}

function getFiltered(ignoreKey){
  const q = state.q.trim().toLowerCase();
  return allRecords.filter(r => {
    if (ignoreKey !== 'status' && state.status !== 'all' && r.status !== state.status) return false;
    if (ignoreKey !== 'topic' && !topicMatches(r, state.topic)) return false;
    if (ignoreKey !== 'type' && state.type !== 'all' && r.funding_nature !== state.type) return false;
    if (ignoreKey !== 'stage' && state.stage !== 'all' && !((r.eligibility||{}).founder_stages||[]).includes(state.stage)) return false;
    if (ignoreKey !== 'region' && state.region !== 'all' && !r._regions.includes(state.region)) return false;
    if (ignoreKey !== 'nat' && !natMatches(r, state.nat)) return false;
    if (q) {
      const hay = [r.title, r.governing_agency, r.executing_agency, (r.support_terms||{}).summary, ((r.eligibility||{}).domains||[]).join(' '), r._regions.join(' '), (r.funding_nature||''), (r.country_scope||'')].join(' ').toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

function renderStaticText(){
  const t = UI[lang];
  document.documentElement.lang = lang;
  document.getElementById('btnEn').classList.toggle('on', lang==='en');
  document.getElementById('btnKo').classList.toggle('on', lang==='ko');
  document.getElementById('heroTitle').textContent = t.heroTitle;
  document.getElementById('heroSub').textContent = t.heroSub;
  document.getElementById('kAllL').textContent = t.kAll;
  document.getElementById('kSoonL').textContent = t.kSoon;
  document.getElementById('kOpenL').textContent = t.kOpen;
  document.getElementById('kRollL').textContent = t.kRoll;
  document.getElementById('q').placeholder = t.ph;
  document.getElementById('lblTopic').textContent = t.lblTopic;
  document.getElementById('lblType').textContent = t.lblType;
  document.getElementById('lblStage').textContent = t.lblStage;
  document.getElementById('lblRegion').textContent = t.lblRegion;
  document.getElementById('lblNat').textContent = t.lblNat;
  document.getElementById('lblSort').textContent = t.lblSort;
  document.getElementById('resetBtn').textContent = t.reset;
  document.getElementById('activeNote').textContent = t.activeNote;
  document.getElementById('footL').textContent = t.footL;
  document.getElementById('metaLine').textContent = allRecords.length ? t.meta(allRecords.length, fmtGen(genAt)) : t.loading;

  const sStage = document.getElementById('selStage');
  sStage.innerHTML = STAGE_DEFS.map(x => `<option value="${x.id}">${esc(x[lang])}</option>`).join('');
  sStage.value = state.stage;

  const sNat = document.getElementById('selNat');
  sNat.innerHTML = NAT_DEFS.map(x => `<option value="${x.id}">${esc(x[lang])}</option>`).join('');
  sNat.value = state.nat;

  const sSort = document.getElementById('selSort');
  sSort.innerHTML = t.sorts.map(([v,l]) => `<option value="${v}">${esc(l)}</option>`).join('');
  sSort.value = state.sort;

  const rc = {};
  allRecords.forEach(r => r._regions.forEach(rg => { rc[rg] = (rc[rg] || 0) + 1; }));
  const regList = Object.entries(rc).sort((a,b) => b[1] - a[1]);
  const sReg = document.getElementById('selRegion');
  sReg.innerHTML = `<option value="all">${esc(t.allRegions)}</option>` + regList.map(([rg,c]) => {
    const lbl = (rg==='전국') ? t.regionKr : (rg==='Global') ? t.regionGlobal : rg;
    return `<option value="${esc(rg)}">${esc(lbl)} (${c})</option>`;
  }).join('');
  if (state.region !== 'all' && !rc[state.region]) state.region = 'all';
  sReg.value = state.region;
}

function renderPills(){
  const tBase = getFiltered('topic');
  document.getElementById('topicPills').innerHTML = TOPIC_DEFS.map(def => {
    const cnt = tBase.filter(r => topicMatches(r, def.id)).length;
    if (def.id !== 'all' && cnt === 0 && state.topic !== def.id) return '';
    return `<button type="button" class="pill${state.topic===def.id?' on':''}" data-topic="${def.id}">${esc(def[lang])} <span class="cnt">${cnt}</span></button>`;
  }).join('');
  document.querySelectorAll('[data-topic]').forEach(b => b.onclick = () => { state.topic = b.dataset.topic; render(); });

  const tyBase = getFiltered('type');
  document.getElementById('typePills').innerHTML = TYPE_DEFS.map(def => {
    const cnt = def.id === 'all' ? tyBase.length : tyBase.filter(r => r.funding_nature === def.id).length;
    if (def.id !== 'all' && cnt === 0 && state.type !== def.id) return '';
    return `<button type="button" class="pill${state.type===def.id?' on':''}" data-type="${def.id}">${esc(def[lang])} <span class="cnt">${cnt}</span></button>`;
  }).join('');
  document.querySelectorAll('[data-type]').forEach(b => b.onclick = () => { state.type = b.dataset.type; render(); });

  document.querySelectorAll('.kpi').forEach(b => b.classList.toggle('on', b.dataset.status === state.status));
}

function render(){
  const t = UI[lang];
  renderPills();
  const rows = getFiltered();
  rows.sort((a,b) => {
    if (state.sort === 'title') return String(a.title||'').localeCompare(String(b.title||''), lang==='ko'?'ko':'en');
    if (state.sort === 'open') return String((b.schedule||{}).open_at_utc||'').localeCompare(String((a.schedule||{}).open_at_utc||''));
    const da = (a.schedule||{}).deadline_at_utc || '9999-12-31';
    const db = (b.schedule||{}).deadline_at_utc || '9999-12-31';
    return da.localeCompare(db);
  });

  document.getElementById('resultCount').innerHTML = t.showing(rows.length, allRecords.length);
  document.getElementById('clearQ').style.display = state.q ? 'block' : 'none';

  const grid = document.getElementById('grid');
  if (!rows.length) {
    grid.innerHTML = `<div class="empty"><h3>${esc(t.emptyH)}</h3><p>${esc(t.emptyP)}</p><button type="button" class="btn" style="padding:0 18px;margin-top:8px" onclick="resetAll()">${esc(t.reset)}</button></div>`;
    return;
  }

  grid.innerHTML = rows.map(r => {
    const st = STATUS_MAP[r.status] || { en: r.status, ko: r.status };
    const tp = TYPE_MAP[r.funding_nature] || { en: r.funding_nature, ko: r.funding_nature };
    const due = (r.schedule || {}).deadline_at_utc;
    const dl = daysLeft(due);
    let dLabel = t.rolling, dCls = 'roll';
    if (due && dl !== null) {
      dLabel = dl <= 0 ? 'D-DAY' : `D-${dl}`;
      dCls = dl <= 7 ? '' : 'safe';
    }
    const url = (r.compliance || {}).apply_url || '#';
    const sum = ((r.support_terms || {}).summary || '').trim();
    const doms = ((r.eligibility || {}).domains || []).slice(0, 2).map(d => lang==='en' ? (DOMAIN_EN[d] || d) : d);
    const regs = r._regions.slice(0, 2).map(rg => rg==='전국' ? t.regionKr : (rg==='Global' ? t.regionGlobal : rg));
    const chips = [...doms, ...regs].map(x => `<span class="chip">${esc(x)}</span>`).join('');
    const equityTag = r.equity_required ? `<span class="bd">${esc(t.equity)}</span>` : `<span class="bd good">${esc(t.noEquity)}</span>`;
    const repayTag = r.repayable ? '' : `<span class="bd good">${esc(t.noRepay)}</span>`;

    return `<article class="card">
      <div class="card-top">
        <div class="badges">
          <span class="bd ${esc(r.status)}">${esc(st[lang])}</span>
          <span class="bd type">${esc(tp[lang])}</span>
        </div>
        <span class="dday ${dCls}">${esc(dLabel)}</span>
      </div>
      <h3><a href="${esc(url)}" target="_blank" rel="noopener">${esc(r.title)}</a></h3>
      <div class="agency" title="${esc(r.governing_agency)}">▣ ${esc(r.governing_agency || r.country_scope || '')}</div>
      <p class="summary">${esc(sum || r.title)}</p>
      <div class="chips">${chips}${repayTag}${equityTag}</div>
      <div class="card-meta">
        <span>${esc(t.deadline)}: <b style="color:#cbd5e1">${esc(fmtDate(due))}</b></span>
        <span>${esc(((r.eligibility||{}).founder_stages||[]).slice(0,3).map(s => (STAGE_LABEL[s]||{})[lang]||s).join(' · '))}</span>
      </div>
      <div class="card-foot">
        <button type="button" class="btn" data-detail="${esc(r.canonical_id)}">${esc(t.details)}</button>
        <a class="btn prim" href="${esc(url)}" target="_blank" rel="noopener">${esc(t.official)}</a>
      </div>
    </article>`;
  }).join('');

  grid.querySelectorAll('[data-detail]').forEach(btn => {
    btn.onclick = () => openModal(btn.dataset.detail);
  });
}

function openModal(cid){
  const r = allRecords.find(x => x.canonical_id === cid);
  if (!r) return;
  const t = UI[lang];
  const st = STATUS_MAP[r.status] || { en:r.status, ko:r.status };
  const tp = TYPE_MAP[r.funding_nature] || { en:r.funding_nature, ko:r.funding_nature };
  const url = (r.compliance || {}).apply_url || '#';
  const sum = ((r.support_terms || {}).summary || '').trim();
  const nats = (Array.isArray(r.target_nationality) ? r.target_nationality : [r.target_nationality]).filter(Boolean).map(n => t.natMap[n] || n).join(', ');
  const stages = ((r.eligibility || {}).founder_stages || []).map(s => (STAGE_LABEL[s]||{})[lang]||s).join(', ');
  const regs = r._regions.map(rg => rg==='전국' ? t.regionKr : (rg==='Global' ? t.regionGlobal : rg)).join(', ');
  const caveats = (r.critical_caveats || []).filter(Boolean);
  const disq = ((r.eligibility || {}).disqualifiers || []).map(d => d.reason || d.code).filter(Boolean);
  const visas = ((r.eligibility || {}).visa_requirements || []).map(v => typeof v === 'string' ? v : (v.summary || v.code || JSON.stringify(v))).filter(Boolean);
  const srcs = (r.sources || []).filter(s => s && s.url);

  document.getElementById('modalBody').innerHTML = `
    <div class="m-head">
      <div>
        <div class="badges"><span class="bd ${esc(r.status)}">${esc(st[lang])}</span><span class="bd type">${esc(tp[lang])}</span></div>
        <h2>${esc(r.title)}</h2>
      </div>
      <button type="button" class="m-close" id="mClose" aria-label="${esc(t.mClose)}">×</button>
    </div>
    ${sum ? `<div class="m-sec"><h4>${esc(t.mSummary)}</h4><p style="margin:0;font-size:13.5px;color:#e2e8f0">${esc(sum)}</p></div>` : ''}
    <div class="m-sec">
      <div class="m-kv">
        <div class="m-box"><small>${esc(t.mAgency)}</small>${esc(r.governing_agency || '-')}</div>
        <div class="m-box"><small>${esc(t.mDue)}</small>${esc(fmtDate((r.schedule||{}).deadline_at_utc))}</div>
        <div class="m-box"><small>${esc(t.mRegion)}</small>${esc(regs || '-')}</div>
        <div class="m-box"><small>${esc(t.mNat)}</small>${esc(nats || '-')}</div>
        <div class="m-box"><small>${esc(t.mStage)}</small>${esc(stages || '-')}</div>
        <div class="m-box"><small>${esc(t.mType)}</small>${esc(tp[lang])} · ${esc(r.equity_required ? t.equity : t.noEquity)}</div>
      </div>
    </div>
    ${caveats.length ? `<div class="m-sec"><h4>${esc(t.mCaveats)}</h4><ul class="m-list">${caveats.map(x=>`<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}
    ${disq.length ? `<div class="m-sec"><h4>${esc(t.mDisq)}</h4><ul class="m-list">${disq.map(x=>`<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}
    ${visas.length ? `<div class="m-sec"><h4>${esc(t.mVisa)}</h4><ul class="m-list">${visas.map(x=>`<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}
    ${srcs.length ? `<div class="m-sec"><h4>${esc(t.mSources)}</h4><ul class="m-list">${srcs.map(s=>`<li><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title || s.url)}</a></li>`).join('')}</ul></div>` : ''}
    <div class="m-foot">
      <button type="button" class="btn" style="padding:0 18px" id="mClose2">${esc(t.mClose)}</button>
      <a class="btn prim" style="padding:0 20px" href="${esc(url)}" target="_blank" rel="noopener">${esc(t.mGo)}</a>
    </div>`;
  const bg = document.getElementById('modalBg');
  bg.classList.add('open');
  document.getElementById('mClose').onclick = () => bg.classList.remove('open');
  document.getElementById('mClose2').onclick = () => bg.classList.remove('open');
}

function resetAll(){
  state.status='all'; state.topic='all'; state.type='all'; state.stage='all';
  state.region='all'; state.nat='all'; state.sort='deadline'; state.q='';
  document.getElementById('q').value='';
  renderStaticText(); render();
}

function setLang(l){
  lang = l==='ko' ? 'ko' : 'en';
  try { localStorage.setItem('seednow_lang', lang); } catch {}
  renderStaticText(); render();
}

document.getElementById('btnEn').onclick = () => { setLang('en'); const u=new URL(location.href); u.searchParams.set('lang','en'); history.replaceState(null,'',u.pathname+u.search); };
document.getElementById('btnKo').onclick = () => { setLang('ko'); const u=new URL(location.href); u.searchParams.set('lang','ko'); history.replaceState(null,'',u.pathname+u.search); };
document.getElementById('q').addEventListener('input', e => { state.q = e.target.value; render(); });
document.getElementById('clearQ').onclick = () => { state.q=''; document.getElementById('q').value=''; render(); };
document.getElementById('selStage').onchange = e => { state.stage = e.target.value; render(); };
document.getElementById('selRegion').onchange = e => { state.region = e.target.value; render(); };
document.getElementById('selNat').onchange = e => { state.nat = e.target.value; render(); };
document.getElementById('selSort').onchange = e => { state.sort = e.target.value; render(); };
document.getElementById('resetBtn').onclick = resetAll;
document.querySelectorAll('.kpi').forEach(b => b.onclick = () => { state.status = b.dataset.status; render(); });
document.getElementById('modalBg').addEventListener('click', e => { if (e.target.id === 'modalBg') e.target.classList.remove('open'); });
document.addEventListener('keydown', e => { if (e.key === 'Escape') document.getElementById('modalBg').classList.remove('open'); });

renderStaticText();
fetch('/v1/active.json').then(r => r.json()).then(j => {
  allRecords = (j.records || []).map(r => ({ ...r, _regions: normRegions(r) }));
  genAt = j.generated_at_utc || '';
  document.getElementById('kAll').textContent = allRecords.length;
  document.getElementById('kSoon').textContent = allRecords.filter(r => r.status === 'closing_soon').length;
  document.getElementById('kOpen').textContent = allRecords.filter(r => r.status === 'open').length;
  document.getElementById('kRoll').textContent = allRecords.filter(r => r.status === 'rolling').length;
  renderStaticText();
  render();
}).catch(e => {
  document.getElementById('metaLine').textContent = 'Error: ' + e;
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
