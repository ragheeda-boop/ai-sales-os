#!/usr/bin/env python3
"""
AI Sales OS — Revenue Memory Builder (v1.0, 2026-04-19)

Snapshots every closed opportunity (Closed Won / Closed Lost) from the Notion
Opportunities DB into a per-opportunity JSON file under
`data/revenue_memory/`, then rebuilds the aggregate `index.json`.

Purpose:
  Revenue Memory is the immutable dataset behind win/loss analysis, Pain
  Hypothesis calibration, ICP refinement, and sequence ROI. This script is
  the seed + rebuild layer — it READS Notion, it NEVER WRITES to Notion.

Pipeline:
  1. Query Opportunities DB filtered by Stage IN {Closed Won, Closed Lost}
     (or {Discovery, Proposal, Negotiation} too if --include-active)
  2. For each opportunity:
     - extract all Opportunity fields
     - resolve linked Company via Notion page fetch (caches per run)
     - resolve linked Primary Contact via Notion page fetch (caches)
     - compute cycle_days (Actual Close Date − earliest touch)
     - optionally count linked meetings (unless --no-meetings)
     - synthesize outcome_analysis from notes / blockers / tags
     - write to `data/revenue_memory/{stable_id}.json`
  3. Rebuild `data/revenue_memory/index.json` from all files on disk.

Dry-run is the default. `--execute` required for disk writes.

CLI:
  python orchestration/revenue_memory_builder.py                  # dry-run
  python orchestration/revenue_memory_builder.py --execute        # write snapshots + index
  python orchestration/revenue_memory_builder.py --limit 5        # testing cap
  python orchestration/revenue_memory_builder.py --include-active # also snapshot active deals
  python orchestration/revenue_memory_builder.py --single <page_id>
  python orchestration/revenue_memory_builder.py --no-meetings    # skip meeting count queries
  python orchestration/revenue_memory_builder.py --self-test      # pure-logic tests, no API

Safety invariants:
  - Dry-run is default.
  - No Notion writes. Ever.
  - Index is always rebuilt from scratch on disk — never accumulated in-place,
    so deletions propagate correctly.
  - Per-opportunity failure is logged and counted; run continues.
  - Snapshots are deterministic for a given Notion state.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from typing import Any, Dict, List, Optional, Tuple

# ── Path setup ────────────────────────────────────────────────────────────────
HERE         = os.path.dirname(os.path.abspath(__file__))
SCRIPTS_ROOT = os.path.dirname(HERE)
PROJECT_ROOT = os.path.dirname(SCRIPTS_ROOT)
sys.path.insert(0, SCRIPTS_ROOT)

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(SCRIPTS_ROOT, ".env"))
except Exception:
    pass

from core.constants import (  # noqa: E402
    FIELD_OPP_NAME, FIELD_OPP_STAGE, FIELD_OPP_DEAL_VALUE, FIELD_OPP_ARR,
    FIELD_OPP_PROBABILITY, FIELD_OPP_EXPECTED_CLOSE, FIELD_OPP_ACTUAL_CLOSE,
    FIELD_OPP_DEAL_HEALTH, FIELD_OPP_RISK_LEVEL, FIELD_OPP_BLOCKERS,
    FIELD_OPP_NEXT_ACTION, FIELD_OPP_NOTES, FIELD_OPP_CONTACT, FIELD_OPP_COMPANY,
    FIELD_OPP_OWNER, FIELD_OPP_CURRENCY, FIELD_OPP_CONTRACT_TERM,
    FIELD_OPP_RECORD_SOURCE, FIELD_OPP_ID,
    FIELD_OPP_STAKEHOLDER_CONTACTS, FIELD_OPP_BUYING_COMMITTEE_SIZE,
    FIELD_OPP_DECISION_MAKER_IDENTIFIED, FIELD_OPP_REVENUE_PRIORITY,
    OPP_STAGE_CLOSED_WON, OPP_STAGE_CLOSED_LOST,
    OPP_STAGE_DISCOVERY, OPP_STAGE_PROPOSAL, OPP_STAGE_NEGOTIATION,
    FIELD_COMPANY_NAME, FIELD_DOMAIN, FIELD_INDUSTRY, FIELD_EMPLOYEES,
    FIELD_COMPANY_COUNTRY, FIELD_ANNUAL_REVENUE,
    FIELD_MUHIDE_FIT_SCORE, FIELD_COMPANY_PRIORITY_SCORE, FIELD_PRIORITY_TIER,
)

# ── Constants ─────────────────────────────────────────────────────────────────
NOTION_API_KEY    = os.getenv("NOTION_API_KEY")
OPPORTUNITIES_DB_ID = os.getenv("NOTION_DATABASE_ID_OPPORTUNITIES")
MEETINGS_DB_ID    = os.getenv("NOTION_DATABASE_ID_MEETINGS")

NOTION_BASE_URL   = "https://api.notion.com/v1"
NOTION_VERSION    = "2022-06-28"

SCHEMA_VERSION    = "1.0"
BUILDER_VERSION   = "revenue_memory_builder.py v1.0"

OUT_DIR           = os.path.join(PROJECT_ROOT, "data", "revenue_memory")
INDEX_FILE        = os.path.join(OUT_DIR, "index.json")
STATS_FILE        = os.path.join(HERE, "last_revenue_memory_stats.json")
LOG_FILE          = os.path.join(HERE, "revenue_memory_builder.log")

TERMINAL_STAGES   = {OPP_STAGE_CLOSED_WON, OPP_STAGE_CLOSED_LOST}
ACTIVE_STAGES     = {OPP_STAGE_DISCOVERY, OPP_STAGE_PROPOSAL, OPP_STAGE_NEGOTIATION}


# ── Logging ───────────────────────────────────────────────────────────────────
def _setup_logger() -> logging.Logger:
    lg = logging.getLogger("revenue_memory_builder")
    if lg.handlers:
        return lg
    lg.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
    fh = RotatingFileHandler(LOG_FILE, maxBytes=5_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    lg.addHandler(fh)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    lg.addHandler(sh)
    return lg

logger = _setup_logger()


# ── Notion property helpers ───────────────────────────────────────────────────
def _ptext(prop: Optional[dict]) -> str:
    if not prop:
        return ""
    t = prop.get("type")
    if t == "title":
        return "".join(x.get("plain_text", "") for x in (prop.get("title") or []))
    if t == "rich_text":
        return "".join(x.get("plain_text", "") for x in (prop.get("rich_text") or []))
    if t == "select":
        s = prop.get("select")
        return s.get("name", "") if s else ""
    if t == "status":
        s = prop.get("status")
        return s.get("name", "") if s else ""
    if t == "multi_select":
        return ", ".join(x.get("name", "") for x in (prop.get("multi_select") or []))
    if t == "url":
        return prop.get("url") or ""
    if t == "email":
        return prop.get("email") or ""
    if t == "phone_number":
        return prop.get("phone_number") or ""
    return ""


def _pnumber(prop: Optional[dict]) -> Optional[float]:
    if not prop:
        return None
    if prop.get("type") == "number":
        return prop.get("number")
    return None


def _pcheckbox(prop: Optional[dict]) -> bool:
    if not prop:
        return False
    if prop.get("type") == "checkbox":
        return bool(prop.get("checkbox"))
    return False


def _pdate_start(prop: Optional[dict]) -> Optional[str]:
    if not prop:
        return None
    if prop.get("type") == "date":
        d = prop.get("date")
        return d.get("start") if d else None
    return None


def _prelation_ids(prop: Optional[dict]) -> List[str]:
    if not prop:
        return []
    if prop.get("type") == "relation":
        return [r.get("id") for r in (prop.get("relation") or []) if r.get("id")]
    return []


def _pselect_name(prop: Optional[dict]) -> str:
    if not prop:
        return ""
    if prop.get("type") == "select":
        s = prop.get("select")
        return s.get("name", "") if s else ""
    return ""


# ── HTTP layer ────────────────────────────────────────────────────────────────
def _notion_headers() -> Dict[str, str]:
    return {
        "Authorization":  f"Bearer {NOTION_API_KEY}",
        "Content-Type":   "application/json",
        "Notion-Version": NOTION_VERSION,
    }


def _notion_request(method: str, url: str, *, json_body: Optional[dict] = None,
                    max_retries: int = 5) -> Optional[dict]:
    """Notion request with 429/5xx backoff. Returns parsed JSON or None."""
    import requests
    for attempt in range(max_retries):
        try:
            resp = requests.request(method, url, headers=_notion_headers(),
                                    json=json_body, timeout=60)
        except requests.RequestException as e:
            wait = min(2 ** attempt, 30)
            logger.warning("Notion %s error (attempt %d): %s — wait %ds",
                           method, attempt + 1, e, wait)
            time.sleep(wait); continue
        if resp.status_code == 429:
            wait = float(resp.headers.get("Retry-After", min(2 ** attempt, 30)))
            logger.warning("Notion 429, wait %.1fs", wait)
            time.sleep(wait); continue
        if resp.status_code >= 500:
            wait = min(2 ** attempt, 30)
            logger.warning("Notion %d, retry %ds", resp.status_code, wait)
            time.sleep(wait); continue
        if resp.status_code >= 400:
            logger.error("Notion %d on %s: %s",
                         resp.status_code, url[-80:], resp.text[:300])
            return None
        try:
            return resp.json()
        except Exception:
            return None
    return None


# ── Notion queries ────────────────────────────────────────────────────────────
def query_opportunities(stages: List[str], limit: Optional[int] = None,
                         single_page_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Query Opportunities DB for pages with Stage IN `stages`.

    If `single_page_id` is set, fetch just that page and return [page] if it
    matches a stage in `stages`, else [].
    """
    if not NOTION_API_KEY or not OPPORTUNITIES_DB_ID:
        logger.error("NOTION_API_KEY / NOTION_DATABASE_ID_OPPORTUNITIES not set")
        return []

    if single_page_id:
        pg = _notion_request("GET", f"{NOTION_BASE_URL}/pages/{single_page_id}")
        if not pg:
            return []
        stage = _ptext(pg.get("properties", {}).get(FIELD_OPP_STAGE))
        if stage in stages:
            return [pg]
        logger.warning("Page %s has stage '%s' not in %s — skipping",
                       single_page_id, stage, stages)
        return []

    results: List[Dict[str, Any]] = []
    cursor: Optional[str] = None
    # Stage is a status-type field — filter uses `status.equals`. Notion does
    # not support OR across multiple `status.equals` in a single filter easily;
    # we do one query per stage and union.
    for stage in stages:
        while True:
            body: Dict[str, Any] = {
                "page_size": 100,
                "filter": {
                    "property": FIELD_OPP_STAGE,
                    "status": {"equals": stage},
                },
            }
            if cursor:
                body["start_cursor"] = cursor
            resp = _notion_request(
                "POST",
                f"{NOTION_BASE_URL}/databases/{OPPORTUNITIES_DB_ID}/query",
                json_body=body,
            )
            if not resp:
                break
            results.extend(resp.get("results") or [])
            if limit and len(results) >= limit:
                return results[:limit]
            if not resp.get("has_more"):
                cursor = None
                break
            cursor = resp.get("next_cursor")
        cursor = None
    return results


def fetch_page(page_id: str, cache: Dict[str, Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Fetch a Notion page by id, cached per run."""
    if not page_id:
        return None
    if page_id in cache:
        return cache[page_id]
    pg = _notion_request("GET", f"{NOTION_BASE_URL}/pages/{page_id}")
    if pg:
        cache[page_id] = pg
    return pg


def count_meetings_for_company(company_page_id: str) -> int:
    """Count meetings linked to this company. Returns 0 if MEETINGS_DB_ID unset."""
    if not company_page_id or not MEETINGS_DB_ID:
        return 0
    count = 0
    cursor: Optional[str] = None
    while True:
        body: Dict[str, Any] = {
            "page_size": 100,
            "filter": {
                "property": "Company",
                "relation": {"contains": company_page_id},
            },
        }
        if cursor:
            body["start_cursor"] = cursor
        resp = _notion_request(
            "POST",
            f"{NOTION_BASE_URL}/databases/{MEETINGS_DB_ID}/query",
            json_body=body,
        )
        if not resp:
            break
        count += len(resp.get("results") or [])
        if not resp.get("has_more"):
            break
        cursor = resp.get("next_cursor")
    return count


# ── Snapshot builder (pure) ───────────────────────────────────────────────────
def _iso_z(dt: Optional[datetime] = None) -> str:
    dt = dt or datetime.now(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe_filename(raw: str) -> str:
    """Sanitize a string into a filesystem-safe id. Length-capped at 120."""
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw or "")
    cleaned = cleaned.strip("_.") or "unnamed"
    return cleaned[:120]


def _parse_iso(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    s = raw.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def _cycle_days(first_touch_iso: Optional[str], close_iso: Optional[str]) -> Optional[int]:
    ft = _parse_iso(first_touch_iso)
    cl = _parse_iso(close_iso)
    if not ft or not cl:
        return None
    # Normalize: drop tz to avoid naive/aware subtraction errors. Day-granularity
    # is all we report anyway.
    if ft.tzinfo is not None:
        ft = ft.replace(tzinfo=None)
    if cl.tzinfo is not None:
        cl = cl.replace(tzinfo=None)
    delta = cl - ft
    return max(0, delta.days)


def _normalize_outcome(stage: str) -> str:
    if stage == OPP_STAGE_CLOSED_WON:
        return "won"
    if stage == OPP_STAGE_CLOSED_LOST:
        return "lost"
    return "active"


def _infer_role(title: str, seniority: str) -> str:
    """Heuristic role code from title + seniority. Matches segment router names."""
    title_l = (title or "").lower()
    if any(k in title_l for k in ("cfo", "chief financial")):
        return "cfo"
    if any(k in title_l for k in ("ceo", "chief exec", "managing director")):
        return "ceo"
    if any(k in title_l for k in ("head of sales", "vp sales", "sales director",
                                    "commercial director")):
        return "head_sales"
    if any(k in title_l for k in ("legal", "general counsel", "compliance")):
        return "legal"
    if "vp finance" in title_l or "vp of finance" in title_l:
        return "vp_finance"
    if (seniority or "").lower() in ("c_suite", "c-suite"):
        return "c_suite"
    return "other"


def build_snapshot(opp_page: Dict[str, Any],
                    *,
                    company_page: Optional[Dict[str, Any]] = None,
                    contact_page: Optional[Dict[str, Any]] = None,
                    meetings_count: int = 0,
                    snapshot_at: Optional[str] = None) -> Dict[str, Any]:
    """Build the per-opportunity snapshot dict. PURE — no network calls."""
    props = opp_page.get("properties") or {}
    page_id = opp_page.get("id", "")
    stage   = _ptext(props.get(FIELD_OPP_STAGE))
    outcome = _normalize_outcome(stage)

    opp_id         = _ptext(props.get(FIELD_OPP_ID)) or ""
    opp_name       = _ptext(props.get(FIELD_OPP_NAME))
    deal_value     = _pnumber(props.get(FIELD_OPP_DEAL_VALUE))
    arr            = _pnumber(props.get(FIELD_OPP_ARR))
    probability    = _ptext(props.get(FIELD_OPP_PROBABILITY))
    expected_close = _pdate_start(props.get(FIELD_OPP_EXPECTED_CLOSE))
    actual_close   = _pdate_start(props.get(FIELD_OPP_ACTUAL_CLOSE))
    currency       = _ptext(props.get(FIELD_OPP_CURRENCY)) or "SAR"
    contract_term  = _ptext(props.get(FIELD_OPP_CONTRACT_TERM))
    record_source  = _ptext(props.get(FIELD_OPP_RECORD_SOURCE))
    deal_health    = _pselect_name(props.get(FIELD_OPP_DEAL_HEALTH))
    risk_level     = _pselect_name(props.get(FIELD_OPP_RISK_LEVEL))
    blockers       = _ptext(props.get(FIELD_OPP_BLOCKERS))
    notes          = _ptext(props.get(FIELD_OPP_NOTES))
    owner          = _pselect_name(props.get(FIELD_OPP_OWNER))

    committee_size = _pnumber(props.get(FIELD_OPP_BUYING_COMMITTEE_SIZE))
    dm_identified  = _pcheckbox(props.get(FIELD_OPP_DECISION_MAKER_IDENTIFIED))
    revenue_priority = _pselect_name(props.get(FIELD_OPP_REVENUE_PRIORITY))
    stakeholder_txt = _ptext(props.get(FIELD_OPP_STAKEHOLDER_CONTACTS))

    # Created_time on the page as first_touch proxy; opp-creation approximates
    # first_touch if the opp was created on first qualified meeting.
    first_touch = opp_page.get("created_time")

    # Cycle days: prefer actual_close over expected_close
    cycle = _cycle_days(first_touch, actual_close or expected_close)

    # Company block
    company: Dict[str, Any] = {}
    if company_page:
        cprops = company_page.get("properties") or {}
        company = {
            "notion_page_id":       company_page.get("id"),
            "name":                 _ptext(cprops.get(FIELD_COMPANY_NAME)),
            "domain":               _ptext(cprops.get(FIELD_DOMAIN)),
            "industry":             _ptext(cprops.get(FIELD_INDUSTRY)),
            "employees":            _pnumber(cprops.get(FIELD_EMPLOYEES)),
            "country":              _ptext(cprops.get(FIELD_COMPANY_COUNTRY)),
            "annual_revenue":       _pnumber(cprops.get(FIELD_ANNUAL_REVENUE)),
            "muhide_fit_score":     _pnumber(cprops.get(FIELD_MUHIDE_FIT_SCORE)),
            "cps_at_open":          _pnumber(cprops.get(FIELD_COMPANY_PRIORITY_SCORE)),
            "priority_tier_at_open": _pselect_name(cprops.get(FIELD_PRIORITY_TIER)),
        }

    # Primary contact block
    primary_contact: Dict[str, Any] = {}
    if contact_page:
        kprops = contact_page.get("properties") or {}
        # Try Full Name first, then fall back to constructing from parts
        p_name = _ptext(kprops.get("Full Name")) or _ptext(kprops.get("Name"))
        p_title = _ptext(kprops.get("Title"))
        p_seniority = _ptext(kprops.get("Seniority"))
        primary_contact = {
            "notion_page_id": contact_page.get("id"),
            "name":           p_name,
            "title":          p_title,
            "seniority":      p_seniority,
            "role":           _infer_role(p_title, p_seniority),
        }

    # Stakeholder block — we expose the free-text; tight relation resolution
    # would require resolving each relation id, which is expensive for little
    # value here.
    stakeholders = {
        "buying_committee_size":    int(committee_size) if committee_size else 0,
        "decision_maker_identified": dm_identified,
        "contact_names":            [n.strip() for n in stakeholder_txt.split(",") if n.strip()],
    }

    outcome_analysis = {
        "outcome":               outcome,
        "win_reason":            notes if outcome == "won" else "",
        "loss_reason":           blockers if outcome == "lost" else "",
        "muhide_angle":          "",   # populated by a later Pain Hypothesis cross-ref
        "deal_health_at_close":  deal_health,
        "risk_level":            risk_level,
        "tags":                  [t.strip() for t in (record_source or "").split("|") if t.strip()],
        "revenue_priority":      revenue_priority,
    }

    return {
        "schema_version": SCHEMA_VERSION,
        "snapshot_at":    snapshot_at or _iso_z(),
        "opportunity": {
            "notion_page_id":  page_id,
            "opportunity_id":  opp_id,
            "name":            opp_name,
            "stage":           stage,
            "outcome":         outcome,
            "outcome_at":      actual_close,
            "expected_close":  expected_close,
            "actual_close":    actual_close,
            "cycle_days":      cycle,
            "record_source":   record_source,
            "owner":           owner,
        },
        "financial": {
            "deal_value":           deal_value,
            "currency":             currency,
            "annual_recurring_rev": arr,
            "contract_term":        contract_term,
            "probability_at_close": probability,
        },
        "company":         company,
        "primary_contact": primary_contact,
        "stakeholders":    stakeholders,
        "journey": {
            "meetings_count":    meetings_count,
            "first_touch_at":    first_touch,
            "sequence_used":     "",
            "trigger_event":     "",
            "blockers_at_close": blockers,
            "notes":             notes,
        },
        "outcome_analysis": outcome_analysis,
    }


def stable_id_for(snapshot: Dict[str, Any]) -> str:
    """Stable filename stem. Uses Opportunity ID if set, else Notion page_id."""
    opp = snapshot.get("opportunity") or {}
    opp_id = (opp.get("opportunity_id") or "").strip()
    if opp_id:
        return _safe_filename(opp_id)
    page_id = (opp.get("notion_page_id") or "").replace("-", "")
    return _safe_filename(page_id)


# ── Index builder ─────────────────────────────────────────────────────────────
def build_index(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute aggregate stats from a list of snapshot dicts. PURE."""
    won = [r for r in records if r.get("opportunity", {}).get("outcome") == "won"]
    lost = [r for r in records if r.get("opportunity", {}).get("outcome") == "lost"]

    total_won_value = sum(
        (r.get("financial", {}).get("deal_value") or 0) for r in won
    )
    avg_won_value = (total_won_value / len(won)) if won else 0
    avg_cycle_won = (
        sum((r.get("opportunity", {}).get("cycle_days") or 0) for r in won) / len(won)
    ) if won else 0
    avg_cycle_lost = (
        sum((r.get("opportunity", {}).get("cycle_days") or 0) for r in lost) / len(lost)
    ) if lost else 0

    by_industry: Dict[str, Dict[str, Any]] = {}
    by_role: Dict[str, Dict[str, int]] = {}
    loss_reasons_top: Dict[str, int] = {}
    win_angles_top: Dict[str, int] = {}

    for r in records:
        outcome = r.get("opportunity", {}).get("outcome")
        value = r.get("financial", {}).get("deal_value") or 0
        industry = (r.get("company", {}).get("industry") or "unknown").lower()
        role = (r.get("primary_contact", {}).get("role") or "unknown").lower()

        by_industry.setdefault(industry, {"won": 0, "lost": 0, "value": 0})
        if outcome == "won":
            by_industry[industry]["won"] += 1
            by_industry[industry]["value"] += value
        elif outcome == "lost":
            by_industry[industry]["lost"] += 1

        by_role.setdefault(role, {"won": 0, "lost": 0})
        if outcome == "won":
            by_role[role]["won"] += 1
        elif outcome == "lost":
            by_role[role]["lost"] += 1

        if outcome == "lost":
            reason = (r.get("outcome_analysis", {}).get("loss_reason") or "").strip()
            if reason:
                key = reason[:80]
                loss_reasons_top[key] = loss_reasons_top.get(key, 0) + 1
        if outcome == "won":
            angle = (r.get("outcome_analysis", {}).get("muhide_angle") or "").strip()
            if angle:
                win_angles_top[angle] = win_angles_top.get(angle, 0) + 1

    # Sort and cap dicts for readability
    loss_reasons_top = dict(sorted(loss_reasons_top.items(),
                                    key=lambda kv: -kv[1])[:20])
    win_angles_top = dict(sorted(win_angles_top.items(),
                                  key=lambda kv: -kv[1])[:20])

    currency = next(
        (r.get("financial", {}).get("currency") for r in records
         if r.get("financial", {}).get("currency")),
        "SAR",
    )

    opportunities_index = []
    for r in records:
        opp = r.get("opportunity", {}) or {}
        fin = r.get("financial", {}) or {}
        comp = r.get("company", {}) or {}
        opportunities_index.append({
            "file":       f"{stable_id_for(r)}.json",
            "opp_id":     opp.get("opportunity_id") or "",
            "name":       opp.get("name") or "",
            "outcome":    opp.get("outcome"),
            "value":      fin.get("deal_value") or 0,
            "industry":   comp.get("industry") or "",
            "outcome_at": opp.get("outcome_at"),
        })
    # Sort by outcome_at descending (most recent first)
    opportunities_index.sort(key=lambda o: o.get("outcome_at") or "", reverse=True)

    return {
        "schema_version":   SCHEMA_VERSION,
        "generated_at":     _iso_z(),
        "builder_version":  BUILDER_VERSION,
        "stats": {
            "total_records":              len(records),
            "won_count":                  len(won),
            "lost_count":                 len(lost),
            "total_won_value":            total_won_value,
            "total_won_value_currency":   currency,
            "avg_deal_value_won":         round(avg_won_value, 2),
            "avg_cycle_days_won":         round(avg_cycle_won, 1),
            "avg_cycle_days_lost":        round(avg_cycle_lost, 1),
            "by_industry":                by_industry,
            "by_role":                    by_role,
            "loss_reasons_top":           loss_reasons_top,
            "win_angles_top":             win_angles_top,
        },
        "opportunities": opportunities_index,
    }


# ── I/O ───────────────────────────────────────────────────────────────────────
def write_snapshot(snapshot: Dict[str, Any], out_dir: str,
                    dry_run: bool = True) -> Optional[str]:
    """Write snapshot to {out_dir}/{stable_id}.json. Returns path or None."""
    fname = f"{stable_id_for(snapshot)}.json"
    path = os.path.join(out_dir, fname)
    if dry_run:
        return path
    os.makedirs(out_dir, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, indent=2, default=str)
    os.replace(tmp, path)
    return path


def write_index(index: Dict[str, Any], index_path: str,
                dry_run: bool = True) -> None:
    if dry_run:
        return
    os.makedirs(os.path.dirname(index_path), exist_ok=True)
    tmp = index_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(index, f, indent=2, default=str)
    os.replace(tmp, index_path)


def load_all_records_from_disk(out_dir: str) -> List[Dict[str, Any]]:
    """Load every per-opp snapshot from disk (excluding index.json)."""
    records: List[Dict[str, Any]] = []
    if not os.path.isdir(out_dir):
        return records
    for fname in sorted(os.listdir(out_dir)):
        if not fname.endswith(".json") or fname == "index.json":
            continue
        fpath = os.path.join(out_dir, fname)
        try:
            with open(fpath, encoding="utf-8") as f:
                records.append(json.load(f))
        except Exception as e:
            logger.warning("Skip malformed snapshot %s: %s", fname, e)
    return records


# ── Run orchestrator ──────────────────────────────────────────────────────────
def run(*, stages: List[str], limit: Optional[int] = None,
         single_page_id: Optional[str] = None,
         skip_meetings: bool = False,
         dry_run: bool = True,
         out_dir: str = OUT_DIR) -> Dict[str, Any]:
    """Full run: query → snapshot → write per-opp files → rebuild index."""
    logger.info("[RevMem] Starting run (stages=%s, limit=%s, single=%s, dry_run=%s)",
                stages, limit, single_page_id, dry_run)

    opportunities = query_opportunities(stages=stages, limit=limit,
                                         single_page_id=single_page_id)
    logger.info("[RevMem] Fetched %d opportunities", len(opportunities))

    page_cache: Dict[str, Dict[str, Any]] = {}
    snapshots: List[Dict[str, Any]] = []
    written: List[str] = []
    failures: List[Tuple[str, str]] = []

    for opp in opportunities:
        try:
            props = opp.get("properties") or {}
            comp_ids = _prelation_ids(props.get(FIELD_OPP_COMPANY))
            cont_ids = _prelation_ids(props.get(FIELD_OPP_CONTACT))

            comp_page = fetch_page(comp_ids[0], page_cache) if comp_ids else None
            cont_page = fetch_page(cont_ids[0], page_cache) if cont_ids else None

            meetings = 0
            if not skip_meetings and comp_page:
                meetings = count_meetings_for_company(comp_page.get("id"))

            snap = build_snapshot(
                opp,
                company_page=comp_page,
                contact_page=cont_page,
                meetings_count=meetings,
            )
            path = write_snapshot(snap, out_dir, dry_run=dry_run)
            snapshots.append(snap)
            if path:
                written.append(path)
        except Exception as e:
            opp_id = opp.get("id", "?")
            logger.error("[RevMem] Failed to snapshot %s: %s", opp_id, e)
            failures.append((opp_id, str(e)))

    # Rebuild index from disk (in execute) OR from in-memory snapshots (dry-run).
    if dry_run:
        all_records = snapshots
    else:
        all_records = load_all_records_from_disk(out_dir)

    index = build_index(all_records)
    write_index(index, os.path.join(out_dir, "index.json"), dry_run=dry_run)

    stats = {
        "dry_run":          dry_run,
        "opportunities_in": len(opportunities),
        "snapshots_built":  len(snapshots),
        "files_written":    0 if dry_run else len(written),
        "failures":         len(failures),
        "index_totals": {
            "total_records": index["stats"]["total_records"],
            "won_count":     index["stats"]["won_count"],
            "lost_count":    index["stats"]["lost_count"],
            "total_won_value": index["stats"]["total_won_value"],
        },
    }
    logger.info("[RevMem] Done. %s", json.dumps(stats))

    # Persist run stats (always — small file, safe)
    try:
        os.makedirs(os.path.dirname(STATS_FILE), exist_ok=True)
        with open(STATS_FILE, "w", encoding="utf-8") as f:
            json.dump({"generated_at": _iso_z(), **stats}, f, indent=2, default=str)
    except Exception as e:
        logger.warning("Failed to write stats file: %s", e)

    return stats


# ── CLI ───────────────────────────────────────────────────────────────────────
def main() -> int:
    parser = argparse.ArgumentParser(description="Revenue Memory Builder")
    parser.add_argument("--execute", action="store_true",
                        help="Apply writes. Default is dry-run.")
    parser.add_argument("--limit", type=int,
                        help="Cap number of opportunities processed.")
    parser.add_argument("--single", dest="single", type=str,
                        help="Snapshot only this Notion page id.")
    parser.add_argument("--include-active", action="store_true",
                        help="Also snapshot Discovery/Proposal/Negotiation deals "
                             "(not just Closed Won/Lost).")
    parser.add_argument("--no-meetings", action="store_true",
                        help="Skip meeting-count queries (faster, less complete).")
    parser.add_argument("--self-test", action="store_true",
                        help="Run pure-logic tests and exit.")
    args = parser.parse_args()

    if args.self_test:
        return _self_test()

    stages = list(TERMINAL_STAGES)
    if args.include_active:
        stages = list(TERMINAL_STAGES | ACTIVE_STAGES)

    dry_run = not args.execute
    stats = run(
        stages=stages,
        limit=args.limit,
        single_page_id=args.single,
        skip_meetings=args.no_meetings,
        dry_run=dry_run,
    )
    print(json.dumps(stats, indent=2, default=str))
    return 0


# ── Self-test ─────────────────────────────────────────────────────────────────
def _synthetic_opp(page_id: str, stage: str, *, deal_value: float = 50000,
                    industry: str = "banking", role_title: str = "Chief Financial Officer",
                    opp_id: str = "") -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    """Build synthetic Notion-shaped opp/company/contact pages for tests."""
    opp = {
        "id": page_id,
        "created_time": "2026-01-15T00:00:00.000Z",
        "properties": {
            FIELD_OPP_NAME:  {"type": "title", "title": [{"plain_text": f"MUHIDE — {industry.title()}"}]},
            FIELD_OPP_STAGE: {"type": "status", "status": {"name": stage}},
            FIELD_OPP_DEAL_VALUE:  {"type": "number", "number": deal_value},
            FIELD_OPP_ARR:         {"type": "number", "number": deal_value},
            FIELD_OPP_PROBABILITY: {"type": "select", "select": {"name": "100%"}},
            FIELD_OPP_EXPECTED_CLOSE: {"type": "date", "date": {"start": "2026-03-01"}},
            FIELD_OPP_ACTUAL_CLOSE:   {"type": "date", "date": {"start": "2026-03-15"}},
            FIELD_OPP_DEAL_HEALTH:    {"type": "select", "select": {"name": "Green"}},
            FIELD_OPP_RISK_LEVEL:     {"type": "select", "select": {"name": "Low"}},
            FIELD_OPP_BLOCKERS:       {"type": "rich_text", "rich_text": [{"plain_text": "Budget slipped to Q3"}]} if stage == OPP_STAGE_CLOSED_LOST else {"type": "rich_text", "rich_text": []},
            FIELD_OPP_NOTES:          {"type": "rich_text", "rich_text": [{"plain_text": "Won on control narrative"}]} if stage == OPP_STAGE_CLOSED_WON else {"type": "rich_text", "rich_text": []},
            FIELD_OPP_CONTACT:        {"type": "relation", "relation": [{"id": f"{page_id}_ctc"}]},
            FIELD_OPP_COMPANY:        {"type": "relation", "relation": [{"id": f"{page_id}_co"}]},
            FIELD_OPP_OWNER:          {"type": "select", "select": {"name": "Ragheed"}},
            FIELD_OPP_CURRENCY:       {"type": "rich_text", "rich_text": [{"plain_text": "SAR"}]},
            FIELD_OPP_CONTRACT_TERM:  {"type": "rich_text", "rich_text": [{"plain_text": "12 months"}]},
            FIELD_OPP_RECORD_SOURCE:  {"type": "select", "select": {"name": "Referral"}},
            FIELD_OPP_ID:             {"type": "rich_text", "rich_text": [{"plain_text": opp_id}]} if opp_id else {"type": "rich_text", "rich_text": []},
            FIELD_OPP_BUYING_COMMITTEE_SIZE:     {"type": "number", "number": 4},
            FIELD_OPP_DECISION_MAKER_IDENTIFIED: {"type": "checkbox", "checkbox": True},
            FIELD_OPP_STAKEHOLDER_CONTACTS:      {"type": "rich_text", "rich_text": [{"plain_text": "Khalid, Aisha, Omar"}]},
            FIELD_OPP_REVENUE_PRIORITY:          {"type": "select", "select": {"name": "Tier 1"}},
        },
    }
    company = {
        "id": f"{page_id}_co",
        "properties": {
            FIELD_COMPANY_NAME:        {"type": "title", "title": [{"plain_text": f"{industry.title()} Corp"}]},
            FIELD_DOMAIN:              {"type": "rich_text", "rich_text": [{"plain_text": f"{industry}.sa"}]},
            FIELD_INDUSTRY:            {"type": "select", "select": {"name": industry}},
            FIELD_EMPLOYEES:           {"type": "number", "number": 2500},
            FIELD_COMPANY_COUNTRY:     {"type": "select", "select": {"name": "Saudi Arabia"}},
            FIELD_ANNUAL_REVENUE:      {"type": "number", "number": 500000000},
            FIELD_MUHIDE_FIT_SCORE:    {"type": "number", "number": 85},
            FIELD_COMPANY_PRIORITY_SCORE: {"type": "number", "number": 78},
            FIELD_PRIORITY_TIER:       {"type": "select", "select": {"name": "P1"}},
        },
    }
    contact = {
        "id": f"{page_id}_ctc",
        "properties": {
            "Full Name": {"type": "title", "title": [{"plain_text": "Khalid Al-X"}]},
            "Title":     {"type": "rich_text", "rich_text": [{"plain_text": role_title}]},
            "Seniority": {"type": "select", "select": {"name": "c_suite"}},
        },
    }
    return opp, company, contact


def _self_test() -> int:
    print("=== Revenue Memory Builder — Self-Test ===\n")
    passed = failed = 0

    # Test 1: build_snapshot on a Won deal
    opp_w, co_w, ct_w = _synthetic_opp("opp_won_1", OPP_STAGE_CLOSED_WON,
                                         deal_value=50000, opp_id="OPP-001")
    snap_w = build_snapshot(opp_w, company_page=co_w, contact_page=ct_w,
                             meetings_count=3)
    if (snap_w["opportunity"]["outcome"] == "won"
        and snap_w["financial"]["deal_value"] == 50000
        and snap_w["company"]["industry"] == "banking"
        and snap_w["primary_contact"]["role"] == "cfo"
        and snap_w["journey"]["meetings_count"] == 3):
        print("  [PASS] Won snapshot built correctly"); passed += 1
    else:
        print(f"  [FAIL] Won snapshot malformed: {json.dumps(snap_w, indent=2)[:500]}"); failed += 1

    # Test 2: build_snapshot on a Lost deal
    opp_l, co_l, ct_l = _synthetic_opp("opp_lost_1", OPP_STAGE_CLOSED_LOST,
                                         deal_value=20000, industry="fintech",
                                         role_title="CEO", opp_id="OPP-002")
    snap_l = build_snapshot(opp_l, company_page=co_l, contact_page=ct_l,
                             meetings_count=2)
    if (snap_l["opportunity"]["outcome"] == "lost"
        and snap_l["primary_contact"]["role"] == "ceo"
        and snap_l["outcome_analysis"]["loss_reason"] == "Budget slipped to Q3"
        and snap_l["outcome_analysis"]["win_reason"] == ""):
        print("  [PASS] Lost snapshot built correctly"); passed += 1
    else:
        print(f"  [FAIL] Lost snapshot malformed: outcome={snap_l['opportunity']['outcome']} "
              f"role={snap_l['primary_contact']['role']} "
              f"loss={snap_l['outcome_analysis']['loss_reason']}"); failed += 1

    # Test 3: stable_id_for prefers opp_id over page_id
    if stable_id_for(snap_w) == "OPP-001":
        print("  [PASS] stable_id uses Opportunity ID"); passed += 1
    else:
        print(f"  [FAIL] stable_id={stable_id_for(snap_w)}"); failed += 1

    # Test 4: stable_id_for falls back to page_id if opp_id absent
    opp_noop, co_noop, ct_noop = _synthetic_opp("abc-def-123", OPP_STAGE_CLOSED_WON,
                                                  deal_value=10000, opp_id="")
    snap_noop = build_snapshot(opp_noop, company_page=co_noop, contact_page=ct_noop)
    if stable_id_for(snap_noop) == "abcdef123":
        print("  [PASS] stable_id falls back to page_id"); passed += 1
    else:
        print(f"  [FAIL] fallback stable_id={stable_id_for(snap_noop)}"); failed += 1

    # Test 5: build_index aggregates
    records = [snap_w, snap_l]
    idx = build_index(records)
    if (idx["stats"]["total_records"] == 2
        and idx["stats"]["won_count"] == 1
        and idx["stats"]["lost_count"] == 1
        and idx["stats"]["total_won_value"] == 50000
        and idx["stats"]["avg_deal_value_won"] == 50000.0
        and idx["stats"]["by_industry"]["banking"]["won"] == 1
        and idx["stats"]["by_industry"]["fintech"]["lost"] == 1
        and idx["stats"]["by_role"]["cfo"]["won"] == 1
        and idx["stats"]["by_role"]["ceo"]["lost"] == 1):
        print("  [PASS] Index aggregation correct"); passed += 1
    else:
        print(f"  [FAIL] Index wrong: {json.dumps(idx['stats'], indent=2)}"); failed += 1

    # Test 6: Loss reason top list populated
    if idx["stats"]["loss_reasons_top"].get("Budget slipped to Q3") == 1:
        print("  [PASS] Loss reasons tallied"); passed += 1
    else:
        print(f"  [FAIL] loss_reasons: {idx['stats']['loss_reasons_top']}"); failed += 1

    # Test 7: opportunities list sorted by outcome_at desc
    # Both deals have same actual_close, but outcome_at sort should be stable.
    if len(idx["opportunities"]) == 2:
        print("  [PASS] Index lists both opportunities"); passed += 1
    else:
        print(f"  [FAIL] Index had {len(idx['opportunities'])} opps"); failed += 1

    # Test 8: _cycle_days math
    cd = _cycle_days("2026-01-15T00:00:00Z", "2026-03-15")
    if cd == 59:
        print("  [PASS] cycle_days = 59"); passed += 1
    else:
        print(f"  [FAIL] cycle_days = {cd} (expected 59)"); failed += 1

    # Test 9: _infer_role edge cases
    cases = [
        ("Chief Financial Officer", "c_suite", "cfo"),
        ("Head of Sales",           "vp",       "head_sales"),
        ("General Counsel",         "vp",       "legal"),
        ("VP of Finance",           "vp",       "vp_finance"),
        ("Random Associate",        "manager",  "other"),
    ]
    ok = all(_infer_role(title, sen) == exp for title, sen, exp in cases)
    if ok:
        print("  [PASS] _infer_role 5/5"); passed += 1
    else:
        fails = [(t, s, _infer_role(t, s), e) for t, s, e in cases
                  if _infer_role(t, s) != e]
        print(f"  [FAIL] _infer_role misses: {fails}"); failed += 1

    # Test 10: Roundtrip write + load from tempdir
    tmp = tempfile.mkdtemp(prefix="revmem_test_")
    try:
        write_snapshot(snap_w, tmp, dry_run=False)
        write_snapshot(snap_l, tmp, dry_run=False)
        write_index(build_index([snap_w, snap_l]),
                     os.path.join(tmp, "index.json"), dry_run=False)
        loaded = load_all_records_from_disk(tmp)
        if len(loaded) == 2:
            print(f"  [PASS] Roundtrip wrote + loaded 2 records from {tmp}"); passed += 1
        else:
            print(f"  [FAIL] Roundtrip loaded {len(loaded)}"); failed += 1
        # Check index file exists and has correct shape
        with open(os.path.join(tmp, "index.json")) as f:
            idx_disk = json.load(f)
        if idx_disk["stats"]["total_records"] == 2:
            print("  [PASS] Index file persisted correctly"); passed += 1
        else:
            print(f"  [FAIL] Persisted index wrong: {idx_disk['stats']}"); failed += 1
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    # Test 11: Empty records produces valid empty index (seed state)
    empty_idx = build_index([])
    if (empty_idx["stats"]["total_records"] == 0
        and empty_idx["stats"]["won_count"] == 0
        and empty_idx["opportunities"] == []):
        print("  [PASS] Empty index is valid"); passed += 1
    else:
        print(f"  [FAIL] Empty index wrong: {empty_idx['stats']}"); failed += 1

    # Test 12: _safe_filename sanitization
    tests = [
        ("OPP-001", "OPP-001"),
        ("abc/def*123", "abc_def_123"),
        ("", "unnamed"),
        ("  ..._test.json  ", "test.json"),
    ]
    mis = [(i, _safe_filename(i), e) for i, e in tests if _safe_filename(i) != e]
    if not mis:
        print("  [PASS] _safe_filename 4/4"); passed += 1
    else:
        print(f"  [FAIL] _safe_filename mismatches: {mis}"); failed += 1

    # Test 13: _normalize_outcome
    if (_normalize_outcome(OPP_STAGE_CLOSED_WON) == "won"
        and _normalize_outcome(OPP_STAGE_CLOSED_LOST) == "lost"
        and _normalize_outcome(OPP_STAGE_DISCOVERY) == "active"):
        print("  [PASS] _normalize_outcome 3/3"); passed += 1
    else:
        print("  [FAIL] _normalize_outcome wrong"); failed += 1

    # Test 14: missing company/contact → empty sub-blocks, no crash
    opp_bare, _, _ = _synthetic_opp("opp_bare", OPP_STAGE_CLOSED_WON,
                                      deal_value=1000, opp_id="OPP-BARE")
    snap_bare = build_snapshot(opp_bare, company_page=None, contact_page=None,
                                 meetings_count=0)
    if (snap_bare["company"] == {}
        and snap_bare["primary_contact"] == {}
        and snap_bare["opportunity"]["outcome"] == "won"):
        print("  [PASS] Missing linked pages → empty sub-blocks"); passed += 1
    else:
        print(f"  [FAIL] bare snapshot wrong"); failed += 1

    print(f"\n=== {passed} passed, {failed} failed ===")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
