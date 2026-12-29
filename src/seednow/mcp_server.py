"""SeedNow read-only MCP server (Zero-API-Key, No-Internal-LLM).

Stdio JSON-RPC 2.0 server exposing five deterministic, read-only tools:
  * search_active_grants
  * get_grant_detail
  * check_stacking_and_conflicts
  * list_upcoming_roadmap
  * verify_not_closed

No API key is required at call time (all collection happens in GitHub Actions
and ships as static release artifacts). No LLM is invoked inside the server.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import __version__
from .build import load_dist
from .lifecycle import ACTIVE_STATUSES
from .util import parse_dt, to_utc_iso, utcnow

PROTOCOL_VERSION = "2026-07-28"

NATIONALITY_ALIASES: dict[str, set[str]] = {
    "kr_citizen": {"kr_citizen", "kr_resident", "any"},
    "foreign_national": {"foreign_national", "kr_resident", "any"},
    "kr_resident": {"kr_resident", "kr_citizen", "foreign_national", "any"},
    "kr_entity": {"kr_entity", "any"},
    "foreign_entity": {"foreign_entity", "any"},
    "any": {"any"},
}

CREDIT_LADDER_HINTS = ("nvidia", "aws", "microsoft", "azure", "google cloud", "cloudflare", "founders hub", "activate", "inception")


class GrantStore:
    """In-memory view of the built static release (dist/)."""

    def __init__(self, data_dir: str | Path):
        self.data_dir = Path(data_dir)
        dist = load_dist(self.data_dir)
        self.active: list[dict[str, Any]] = dist["active"]
        self.operators: list[dict[str, Any]] = dist["operators"]
        self.upcoming: list[dict[str, Any]] = dist["upcoming"]
        self.tombstones: list[dict[str, Any]] = dist["tombstones"]
        self.manifest: dict[str, Any] = dist["manifest"]
        self.current: list[dict[str, Any]] = self.active + self.upcoming + self.operators
        self._by_id: dict[str, dict[str, Any]] = {
            str(r.get("canonical_id")): r for r in self.current
        }
        self._tomb_by_id: dict[str, dict[str, Any]] = {
            str(t.get("canonical_id")): t for t in self.tombstones
        }
        self._tomb_list = list(self.tombstones)
        self.generated_at = parse_dt(self.manifest.get("generated_at_utc"))

    def get(self, canonical_id: str) -> dict[str, Any] | None:
        return self._by_id.get(str(canonical_id))

    def is_tombstoned(self, canonical_id: str) -> dict[str, Any] | None:
        cid = str(canonical_id)
        if cid in self._tomb_by_id:
            return self._tomb_by_id[cid]
        for t in self._tomb_list:
            tcid = str(t.get("canonical_id", ""))
            if tcid and (cid == tcid or cid.startswith(tcid + "-")):
                return t
        return None


def _now(store: GrantStore) -> datetime:
    # deterministic clock for roadmap checks: use build time if present
    return store.generated_at or utcnow()


def _target_list(record: dict[str, Any]) -> list[str]:
    t = record.get("target_nationality")
    if isinstance(t, list):
        return [str(x) for x in t]
    if isinstance(t, str) and t:
        return [t]
    return []


def matches_nationality(record: dict[str, Any], nationality: str) -> bool:
    """True when a person with `nationality` may apply (any/alias aware)."""
    if not nationality:
        return True
    wanted = NATIONALITY_ALIASES.get(nationality, {nationality})
    targets = set(_target_list(record))
    return bool(targets & wanted)


def disqualifier_codes(record: dict[str, Any]) -> set[str]:
    elig = record.get("eligibility") or {}
    out: set[str] = set()
    for d in elig.get("disqualifiers") or []:
        if isinstance(d, dict) and d.get("code"):
            out.add(str(d["code"]))
    return out


def _days_left(record: dict[str, Any], now: datetime) -> int | None:
    dl = parse_dt((record.get("schedule") or {}).get("deadline_at_utc"))
    if dl is None:
        return None
    return int((dl - now).total_seconds() // 86400)


def _compact(record: dict[str, Any], now: datetime) -> dict[str, Any]:
    elig = record.get("eligibility") or {}
    return {
        "canonical_id": record.get("canonical_id"),
        "title": record.get("title"),
        "status": record.get("status"),
        "country_scope": record.get("country_scope"),
        "target_nationality": record.get("target_nationality"),
        "funding_nature": record.get("funding_nature"),
        "deadline_at_utc": (record.get("schedule") or {}).get("deadline_at_utc"),
        "days_left": _days_left(record, now),
        "equity_required": record.get("equity_required"),
        "repayable": record.get("repayable"),
        "apply_url": (record.get("compliance") or {}).get("apply_url"),
        "verified_at_utc": (record.get("compliance") or {}).get("verified_at_utc"),
        "disqualifier_codes": sorted(disqualifier_codes(record)),
        "domains": elig.get("domains"),
    }


def _region_match(record: dict[str, Any], region: str) -> bool:
    if not region:
        return True
    regions = (record.get("eligibility") or {}).get("regions")
    text = " ".join(regions) if isinstance(regions, list) else str(regions or "")
    return region.lower() in text.lower()


def _domain_match(record: dict[str, Any], domain: str) -> bool:
    if not domain:
        return True
    domains = (record.get("eligibility") or {}).get("domains") or []
    text = " ".join(str(d) for d in domains).lower()
    return domain.lower() in text or "전 분야" in text


def _stage_match(record: dict[str, Any], stage: str) -> bool:
    if not stage:
        return True
    stages = (record.get("eligibility") or {}).get("founder_stages") or []
    norm = {str(s).lower() for s in stages}
    return stage.lower() in norm or "any" in norm


def search_active_grants(
    store: GrantStore,
    *,
    stage: str = "",
    region: str = "",
    funding_nature: str = "",
    domain: str = "",
    include_global: bool = True,
    max_days_left: int = 0,
    nationality: str = "",
    exclude_disqualifiers: list[str] | None = None,
    query: str = "",
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Search active grants only (expired/closed/tombstoned are never returned).

    Filters:
      stage, region, funding_nature, domain, include_global, max_days_left
      nationality: applicant class — kr_citizen | foreign_national | kr_entity |
                   foreign_entity | kr_resident | any. Records whose
                   target_nationality includes 'any' match everyone.
      exclude_disqualifiers: disqualification codes the applicant already has
                   (e.g. ["tax_delinquency"]) — any record listing that code in
                   eligibility.disqualifiers[] is filtered out for safety.
      query: case-insensitive substring over title / summary / agency.
    """
    now = _now(store)
    excl = {str(x) for x in (exclude_disqualifiers or []) if x}
    q = (query or "").strip().lower()
    out: list[dict[str, Any]] = []
    for r in store.active:
        if r.get("status") not in ACTIVE_STATUSES:
            continue
        if not include_global and r.get("country_scope") != "KR":
            continue
        if funding_nature and r.get("funding_nature") != funding_nature:
            continue
        if not _stage_match(r, stage):
            continue
        if not _region_match(r, region):
            continue
        if not _domain_match(r, domain):
            continue
        if not matches_nationality(r, nationality):
            continue
        if excl and (disqualifier_codes(r) & excl):
            continue
        dl = _days_left(r, now)
        if max_days_left and max_days_left > 0:
            if dl is None or dl > max_days_left:
                continue
        if q:
            blob = " ".join(
                [
                    str(r.get("title", "")),
                    str((r.get("support_terms") or {}).get("summary", "")),
                    str(r.get("governing_agency", "")),
                ]
            ).lower()
            if q not in blob:
                continue
        out.append(_compact(r, now))
    out.sort(key=lambda x: (x["days_left"] is None, x["days_left"] if x["days_left"] is not None else 0, str(x["canonical_id"])))
    return out[: max(1, int(limit or 20))]


def get_grant_detail(store: GrantStore, canonical_id: str) -> dict[str, Any]:
    """Full canonical record: merged_sources, apply_url, caveats, verified_at, attachments."""
    rec = store.get(canonical_id)
    if rec is None:
        tomb = store.is_tombstoned(canonical_id)
        if tomb is not None:
            return {"found": False, "tombstoned": True, "tombstone": tomb}
        return {"found": False, "tombstoned": False, "error": "unknown canonical_id"}
    elig = rec.get("eligibility") or {}
    return {
        "found": True,
        "record": rec,
        "merged_sources": rec.get("merged_sources") or [],
        "apply_url": (rec.get("compliance") or {}).get("apply_url"),
        "critical_caveats": rec.get("critical_caveats") or [],
        "verified_at_utc": (rec.get("compliance") or {}).get("verified_at_utc"),
        "attachments_meta": rec.get("attachments_meta") or [],
        "target_nationality": rec.get("target_nationality"),
        "disqualifiers": elig.get("disqualifiers") or [],
        "visa_requirements": elig.get("visa_requirements") or [],
    }


def check_stacking_and_conflicts(
    store: GrantStore,
    selected_ids: list[str],
    founder_profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Rule-based stacking / conflict diagnosis (no LLM).

    founder_profile (optional):
      {
        "nationality": "foreign_national" | "kr_citizen" | "kr_entity" | "foreign_entity",
        "disqualifiers": ["tax_delinquency", ...],   # known disqualification codes
        "stage": "pre_seed" | "seed" | "early_3y" | ...,
        "region": "서울"
      }

    Returns blocking conflicts + soft warnings + hints, e.g.:
      * nationality_mismatch      — record's target_nationality does not accept applicant
      * disqualifier_hit          — applicant's disqualification code is listed by the record
      * duplicate_notice          — same official_notice_no selected twice
      * duplicate_gov_grant       — two KR government commercialization grants in the same year
      * cloud_credit_ladder       — stacking two cloud credit ladders (NVIDIA→AWS→MS→GCP→Cloudflare)
      * multiple_equity_programs   — two equity-taking accelerators at once
    """
    now = _now(store)
    profile = founder_profile or {}
    nationality = str(profile.get("nationality") or "")
    profile_disq = {str(x) for x in (profile.get("disqualifiers") or []) if x}
    stage = str(profile.get("stage") or "")

    selected: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    unknown: list[str] = []

    seen_ids: set[str] = set()
    for cid in selected_ids or []:
        rec = store.get(cid)
        if rec is None:
            unknown.append(str(cid))
            continue
        if str(cid) in seen_ids:
            conflicts.append(
                {
                    "code": "duplicate_notice",
                    "severity": "error",
                    "canonical_ids": [cid],
                    "message": f"동일 공고({cid})가 중복 선택되었습니다.",
                }
            )
            continue
        seen_ids.add(str(cid))
        selected.append(rec)

    # 1) nationality / stage / disqualifier checks against the profile
    for rec in selected:
        cid = rec.get("canonical_id")
        if nationality and not matches_nationality(rec, nationality):
            conflicts.append(
                {
                    "code": "nationality_mismatch",
                    "severity": "error",
                    "canonical_ids": [cid],
                    "message": f"'{rec.get('title')}' 대상 국적({_target_list(rec)})에 '{nationality}'이(가) 해당하지 않습니다.",
                }
            )
        hit = disqualifier_codes(rec) & profile_disq
        if hit:
            reasons = {
                d.get("code"): d.get("reason")
                for d in ((rec.get("eligibility") or {}).get("disqualifiers") or [])
                if isinstance(d, dict)
            }
            conflicts.append(
                {
                    "code": "disqualifier_hit",
                    "severity": "error",
                    "canonical_ids": [cid],
                    "disqualifiers": sorted(hit),
                    "message": f"'{rec.get('title')}' 결격사유({', '.join(sorted(hit))})에 해당할 수 있습니다: "
                    + "; ".join(str(reasons.get(c, "")) for c in sorted(hit)),
                }
            )
        if stage and not _stage_match(rec, stage):
            warnings.append(
                {
                    "code": "stage_mismatch",
                    "severity": "warning",
                    "canonical_ids": [cid],
                    "message": f"'{rec.get('title')}' 지원 단계({(rec.get('eligibility') or {}).get('founder_stages')})에 '{stage}'이(가) 포함되지 않습니다.",
                }
            )

    # 2) duplicate notice numbers across selected records
    seen_notice: dict[str, str] = {}
    for rec in selected:
        n = str(rec.get("official_notice_no") or "").strip()
        if not n:
            continue
        if n in seen_notice and seen_notice[n] != rec.get("canonical_id"):
            conflicts.append(
                {
                    "code": "duplicate_notice",
                    "severity": "error",
                    "canonical_ids": [seen_notice[n], rec.get("canonical_id")],
                    "message": f"동일 공고번호({n})가 중복 선택되었습니다.",
                }
            )
        seen_notice.setdefault(n, str(rec.get("canonical_id")))

    # 3) same-year Korean government grant stacking restriction
    gov_grants = [
        r
        for r in selected
        if r.get("country_scope") == "KR"
        and r.get("funding_nature") in ("grant", "voucher_grant", "subsidy")
        and str(r.get("layer", "")).startswith(("L1", "L2", "L3"))
    ]
    if len(gov_grants) >= 2:
        conflicts.append(
            {
                "code": "duplicate_gov_grant",
                "severity": "error",
                "canonical_ids": [r.get("canonical_id") for r in gov_grants],
                "message": "정부 창업사업화·바우처·보조금 2건 이상 동시 선택 — 동일 연도 중복 수혜 제한 여부를 주관기관에 확인하세요.",
            }
        )

    # 4) cloud credit ladder (sequential, usually not stackable in parallel)
    credit_progs = [r for r in selected if r.get("funding_nature") == "credit"]
    if len(credit_progs) >= 2:
        warnings.append(
            {
                "code": "cloud_credit_ladder",
                "severity": "warning",
                "canonical_ids": [r.get("canonical_id") for r in credit_progs],
                "message": "민간 클라우드 크레딧은 사다리형(예: NVIDIA Inception → AWS Activate → MS Founders Hub → Google Cloud → Cloudflare)으로 중복·순차 제한이 있습니다. 순차 신청을 권장합니다.",
            }
        )

    # 5) multiple equity programs
    equity_progs = [r for r in selected if r.get("equity_required") is True]
    if len(equity_progs) >= 2:
        warnings.append(
            {
                "code": "multiple_equity_programs",
                "severity": "warning",
                "canonical_ids": [r.get("canonical_id") for r in equity_progs],
                "message": "지분을 요구하는 프로그램을 2건 이상 선택했습니다. 지분 희석·중복 투자 조건을 확인하세요.",
            }
        )

    hints: list[str] = []
    if nationality and nationality.startswith("foreign"):
        foreign_targets = [r for r in selected if "foreign_national" in _target_list(r) or "foreign_entity" in _target_list(r)]
        if foreign_targets:
            hints.append("외국인 창업자 대상 프로그램이 포함되어 있습니다. eligibility.visa_requirements[]의 체류자격·언어·자본금 요건을 확인하세요.")
    if any(rec.get("eligibility", {}).get("visa_requirements") for rec in selected):
        hints.append("비자·체류자격 요건(visa_requirements)이 있는 프로그램이 포함되어 있습니다. 각 요건의 source_url 원문을 확인하세요.")

    return {
        "ok": len(conflicts) == 0,
        "selected": [r.get("canonical_id") for r in selected],
        "unknown": unknown,
        "conflicts": conflicts,
        "warnings": warnings,
        "hints": hints,
        "checked_at_utc": to_utc_iso(now),
    }


def list_upcoming_roadmap(
    store: GrantStore,
    *,
    target_months: str = "",
    stage: str = "",
    nationality: str = "",
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Upcoming watchlist (2027 programs not yet open) filtered by target month."""
    months = [m.strip() for m in str(target_months or "").split(",") if m.strip()]
    out: list[dict[str, Any]] = []
    for r in store.upcoming:
        sched = r.get("schedule") or {}
        open_dt = parse_dt(sched.get("open_at_utc"))
        ym = open_dt.strftime("%Y-%m") if open_dt else None
        if months and (ym is None or ym not in months):
            continue
        if stage and not _stage_match(r, stage):
            continue
        if nationality and not matches_nationality(r, nationality):
            continue
        out.append(
            {
                "canonical_id": r.get("canonical_id"),
                "title": r.get("title"),
                "status": r.get("status"),
                "open_at_utc": sched.get("open_at_utc"),
                "deadline_at_utc": sched.get("deadline_at_utc"),
                "governing_agency": r.get("governing_agency"),
                "target_nationality": r.get("target_nationality"),
                "apply_url": (r.get("compliance") or {}).get("apply_url"),
                "confidence": "official_announced" if sched.get("open_at_utc") else "expected_month",
            }
        )
    out.sort(key=lambda x: (x["open_at_utc"] is None, str(x["open_at_utc"] or ""), str(x["canonical_id"])))
    return out[: max(1, int(limit or 50))]


def verify_not_closed(store: GrantStore, canonical_id: str) -> dict[str, Any]:
    """Check tombstones.jsonl + permanent block list to confirm a call is not dead."""
    now = _now(store)
    cid = str(canonical_id)
    tomb = store.is_tombstoned(cid)
    if tomb is not None:
        return {
            "canonical_id": cid,
            "closed": True,
            "status": tomb.get("status") or "paused_or_discontinued",
            "reason": tomb.get("reason"),
            "effective_at_utc": tomb.get("effective_at_utc"),
            "permanent": bool(tomb.get("permanent")),
            "sources": tomb.get("sources") or [],
            "checked_at_utc": to_utc_iso(now),
        }
    rec = store.get(cid)
    if rec is None:
        return {
            "canonical_id": cid,
            "closed": None,
            "error": "unknown canonical_id",
            "checked_at_utc": to_utc_iso(now),
        }
    status = rec.get("status")
    verified = parse_dt((rec.get("compliance") or {}).get("verified_at_utc"))
    stale = verified is None or (now - verified) > timedelta(days=14)
    return {
        "canonical_id": cid,
        "closed": status not in ACTIVE_STATUSES and status != "upcoming",
        "status": status,
        "deadline_at_utc": (rec.get("schedule") or {}).get("deadline_at_utc"),
        "verified_at_utc": (rec.get("compliance") or {}).get("verified_at_utc"),
        "stale_unverified": stale,
        "apply_url": (rec.get("compliance") or {}).get("apply_url"),
        "checked_at_utc": to_utc_iso(now),
    }


# ---------------------------------------------------------------- MCP JSON-RPC

TOOLS: list[dict[str, Any]] = [
    {
        "name": "search_active_grants",
        "description": "Search active startup grants, credits, accelerators and visas. Expired/closed/tombstoned records are never returned. Supports nationality and disqualification filters.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "stage": {"type": "string", "description": "founder stage: pre_seed, seed, early_3y, growth_7y, any"},
                "region": {"type": "string", "description": "region keyword (e.g. 서울, 전국, 전 세계)"},
                "funding_nature": {"type": "string", "description": "grant|voucher_grant|subsidy|credit|equity_investment|loan|accelerator_program|visa_program|in_kind|prize|other"},
                "domain": {"type": "string", "description": "domain keyword (e.g. AI, 딥테크)"},
                "include_global": {"type": "boolean", "default": True},
                "max_days_left": {"type": "integer", "default": 0, "description": "only grants closing within N days (0 = no limit)"},
                "nationality": {"type": "string", "enum": ["", "kr_citizen", "foreign_national", "kr_entity", "foreign_entity", "kr_resident", "any"], "description": "applicant nationality class — filters target_nationality (any matches everyone)"},
                "exclude_disqualifiers": {"type": "array", "items": {"type": "string"}, "description": "disqualification codes the applicant has (e.g. tax_delinquency) — matching records are filtered out"},
                "query": {"type": "string"},
                "limit": {"type": "integer", "default": 20},
            },
        },
    },
    {
        "name": "get_grant_detail",
        "description": "Get the full canonical record for one grant: merged_sources, apply_url, critical_caveats, verified_at_utc, attachments_meta, disqualifiers and visa_requirements.",
        "inputSchema": {
            "type": "object",
            "properties": {"canonical_id": {"type": "string"}},
            "required": ["canonical_id"],
        },
    },
    {
        "name": "check_stacking_and_conflicts",
        "description": "Rule-based stacking/conflict diagnosis for selected grants, including nationality mismatch, disqualifier hits, duplicate notices, same-year gov grant stacking, cloud credit ladder and equity programs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "selected_ids": {"type": "array", "items": {"type": "string"}},
                "founder_profile": {
                    "type": "object",
                    "properties": {
                        "nationality": {"type": "string"},
                        "disqualifiers": {"type": "array", "items": {"type": "string"}},
                        "stage": {"type": "string"},
                        "region": {"type": "string"},
                    },
                },
            },
            "required": ["selected_ids"],
        },
    },
    {
        "name": "list_upcoming_roadmap",
        "description": "List upcoming (not yet open) programs from the watchlist, optionally filtered by target months (YYYY-MM list) and stage.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_months": {"type": "string", "description": "comma separated YYYY-MM, e.g. 2027-01,2027-02,2027-03"},
                "stage": {"type": "string"},
                "nationality": {"type": "string"},
                "limit": {"type": "integer", "default": 50},
            },
        },
    },
    {
        "name": "verify_not_closed",
        "description": "Confirm a grant is not tombstoned/closed (tombstones.jsonl + permanent block list) and return its freshness metadata.",
        "inputSchema": {
            "type": "object",
            "properties": {"canonical_id": {"type": "string"}},
            "required": ["canonical_id"],
        },
    },
]


def dispatch(store: GrantStore, name: str, args: dict[str, Any]) -> Any:
    args = args or {}
    if name == "search_active_grants":
        return search_active_grants(
            store,
            stage=args.get("stage", ""),
            region=args.get("region", ""),
            funding_nature=args.get("funding_nature", ""),
            domain=args.get("domain", ""),
            include_global=bool(args.get("include_global", True)),
            max_days_left=int(args.get("max_days_left", 0) or 0),
            nationality=str(args.get("nationality", "") or ""),
            exclude_disqualifiers=args.get("exclude_disqualifiers") or [],
            query=str(args.get("query", "") or ""),
            limit=int(args.get("limit", 20) or 20),
        )
    if name == "get_grant_detail":
        return get_grant_detail(store, str(args.get("canonical_id", "")))
    if name == "check_stacking_and_conflicts":
        return check_stacking_and_conflicts(
            store,
            list(args.get("selected_ids") or []),
            founder_profile=args.get("founder_profile") or None,
        )
    if name == "list_upcoming_roadmap":
        return list_upcoming_roadmap(
            store,
            target_months=str(args.get("target_months", "") or ""),
            stage=str(args.get("stage", "") or ""),
            nationality=str(args.get("nationality", "") or ""),
            limit=int(args.get("limit", 50) or 50),
        )
    if name == "verify_not_closed":
        return verify_not_closed(store, str(args.get("canonical_id", "")))
    raise KeyError(f"unknown tool: {name}")


def handle_request(store: GrantStore, req: dict[str, Any]) -> dict[str, Any] | None:
    """Handle one JSON-RPC 2.0 request. Notifications return None."""
    if not isinstance(req, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}}
    method = req.get("method")
    rid = req.get("id")
    if method == "notifications/initialized" or (rid is None and str(method or "").startswith("notifications/")):
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": "seednow", "version": __version__},
                "instructions": "Read-only startup grant registry. Call search_active_grants first; verify_not_closed before applying.",
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = req.get("params") or {}
        name = str(params.get("name", ""))
        args = params.get("arguments") or {}
        try:
            result = dispatch(store, name, args)
        except KeyError as e:
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "error": {"code": -32602, "message": str(e)},
            }
        except Exception as e:  # pragma: no cover - defensive
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "isError": True,
                    "content": [{"type": "text", "text": f"error: {e}"}],
                },
            }
        return {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "isError": False,
                "structuredContent": result,
                "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
            },
        }
    if rid is None:
        return None
    return {
        "jsonrpc": "2.0",
        "id": rid,
        "error": {"code": -32601, "message": f"method not found: {method}"},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="seednow-mcp", description="SeedNow read-only MCP server (stdio JSON-RPC)")
    parser.add_argument(
        "--data-dir",
        default=os.environ.get("SEEDNOW_DATA_DIR", "dist"),
        help="built release directory containing active.json / upcoming_watchlist.jsonl / tombstones.jsonl",
    )
    ns = parser.parse_args(argv)
    store = GrantStore(ns.data_dir)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            if isinstance(req, list):
                resp = [r for r in (handle_request(store, x) for x in req) if r is not None]
            else:
                resp = handle_request(store, req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
