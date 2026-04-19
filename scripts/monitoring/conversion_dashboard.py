#!/usr/bin/env python3
"""
AI Sales OS — Conversion Dashboard v1.0
========================================
Full conversion funnel: Task → Outcome → Meeting → Opportunity → Revenue

Queries all 5 Notion databases and computes:
  - 8-stage funnel metrics
      Tasks Created → Tasks Completed → Positive Outcomes → Meetings Booked
      → Meetings Held → Opportunities Created → Active Opportunities → Closed Won
  - Owner performance breakdown (Ibrahim / Ragheed / Soha)
  - Loss analysis — where are we losing and why
  - Bottleneck identification
  - Coverage warnings (Call Outcome, Sales Outcome fill rates)

Usage:
    python conversion_dashboard.py                     # full report + HTML
    python conversion_dashboard.py --days 30           # last 30 days only
    python conversion_dashboard.py --dry-run           # compute only, no file writes
    python conversion_dashboard.py --no-html           # skip HTML generation

Output:
    monitoring/last_conversion_stats.json  — always written (pipeline health check input)
    dashboards/active/Conversion_Dashboard.html        — always regenerated

Required env vars (all mandatory — fails loudly if missing):
    NOTION_API_KEY
    NOTION_DATABASE_ID_CONTACTS
    NOTION_DATABASE_ID_COMPANIES
    NOTION_DATABASE_ID_TASKS
    NOTION_DATABASE_ID_MEETINGS
    NOTION_DATABASE_ID_OPPORTUNITIES
"""
import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))

import os
import sys
import json
import time
import logging
import argparse
from datetime import datetime, timedelta, timezone
from collections import defaultdict, Counter
from typing import Dict, List, Optional, Tuple
from dotenv import load_dotenv

load_dotenv()

# ─── Path setup ──────────────────────────────────────────────────────────────

SCRIPT_DIR  = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT   = os.path.dirname(os.path.dirname(SCRIPT_DIR))  # AI Sales OS/
STATS_FILE  = os.path.join(SCRIPT_DIR, "last_conversion_stats.json")
HTML_OUTPUT = os.path.join(REPO_ROOT, "dashboards", "active", "Conversion_Dashboard.html")

# ─── Logging ─────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(SCRIPT_DIR, "conversion_dashboard.log"), encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)

# ─── Imports ─────────────────────────────────────────────────────────────────

try:
    import requests
except ImportError:
    logger.error("requests not installed. Run: pip install requests")
    sys.exit(1)

from core.notion_helpers import (
    NOTION_DATABASE_ID_CONTACTS,
    NOTION_DATABASE_ID_COMPANIES,
    rate_limiter,
    notion_request,
    NOTION_BASE_URL,
)
from core.constants import (
    # Tasks
    FIELD_TASK_STATUS, FIELD_TASK_TYPE, FIELD_TASK_OWNER,
    FIELD_TASK_COMPANY, FIELD_TASK_CONTACT, FIELD_TASK_COMPLETED_AT,
    FIELD_TASK_PRIORITY, FIELD_TASK_TITLE,
    FIELD_CALL_OUTCOME, FIELD_SALES_OUTCOME, FIELD_OUTCOME_NOTES,
    TASK_STATUS_COMPLETED,
    CALL_OUTCOME_MEETING_SCHEDULED, CALL_OUTCOME_INTERESTED,
    CALL_OUTCOME_FOLLOW_UP_NEEDED, CALL_OUTCOME_NO_RESPONSE,
    CALL_OUTCOME_NOT_INTERESTED, CALL_OUTCOME_WRONG_CONTACT,
    CALL_OUTCOME_CATEGORY,
    SALES_OUTCOME_WON, SALES_OUTCOME_IN_PROGRESS, SALES_OUTCOME_LOST,
    # Contacts
    FIELD_FULL_NAME, FIELD_LEAD_TIER, FIELD_LEAD_SCORE, FIELD_SENIORITY,
    FIELD_OUTREACH_STATUS, FIELD_CONTACT_RESPONDED,
    FIELD_MEETING_BOOKED, FIELD_REPLIED, FIELD_LAST_CONTACTED,
    FIELD_OPPORTUNITY_CREATED,
    TIER_HOT, TIER_WARM,
    # Companies
    FIELD_COMPANY_NAME, FIELD_COMPANY_STAGE, FIELD_PRIMARY_COMPANY_OWNER,
    FIELD_INDUSTRY,
    COMPANY_STAGE_PROSPECT, COMPANY_STAGE_OUTREACH, COMPANY_STAGE_ENGAGED,
    COMPANY_STAGE_MEETING, COMPANY_STAGE_OPPORTUNITY,
    COMPANY_STAGE_CUSTOMER, COMPANY_STAGE_CHURNED, COMPANY_STAGE_ARCHIVED,
    # Meetings
    FIELD_MEETING_TITLE, FIELD_MEETING_OUTCOME, FIELD_MEETING_SCHEDULED_DATE,
    FIELD_MEETING_OWNER, FIELD_MEETING_TYPE,
    MEETING_OUTCOME_POSITIVE, MEETING_OUTCOME_NEGATIVE,
    MEETING_OUTCOME_NEUTRAL, MEETING_OUTCOME_NO_SHOW,
    # Opportunities
    FIELD_OPP_NAME, FIELD_OPP_STAGE, FIELD_OPP_DEAL_VALUE,
    FIELD_OPP_DEAL_HEALTH, FIELD_OPP_PROBABILITY, FIELD_OPP_EXPECTED_CLOSE,
    FIELD_OPP_COMPANY,
    OPP_STAGE_DISCOVERY, OPP_STAGE_PROPOSAL, OPP_STAGE_NEGOTIATION,
    OPP_STAGE_CLOSED_WON, OPP_STAGE_CLOSED_LOST,
)

# ─── DB IDs — fail loudly on missing env vars ────────────────────────────────

def _require_env(name: str) -> str:
    """Return env var value or exit with a clear error message."""
    val = os.getenv(name)
    if not val:
        logger.error(f"Missing required env var: {name} — set it in .env or GitHub Secrets")
        sys.exit(1)
    return val

NOTION_DB_TASKS    = _require_env("NOTION_DATABASE_ID_TASKS")
NOTION_DB_MEETINGS = _require_env("NOTION_DATABASE_ID_MEETINGS")
NOTION_DB_OPPS     = _require_env("NOTION_DATABASE_ID_OPPORTUNITIES")
NOTION_DB_CONTACTS  = NOTION_DATABASE_ID_CONTACTS
NOTION_DB_COMPANIES = NOTION_DATABASE_ID_COMPANIES


# ─── Notion helpers ───────────────────────────────────────────────────────────

def _query_db(db_id: str, filter_body: Optional[dict] = None) -> List[dict]:
    """Paginate through a Notion DB query and return all records."""
    results = []
    cursor = None
    while True:
        body: dict = {"page_size": 100}
        if filter_body:
            body["filter"] = filter_body
        if cursor:
            body["start_cursor"] = cursor
        try:
            rate_limiter.wait()
            resp = notion_request("POST", f"{NOTION_BASE_URL}/databases/{db_id}/query", json=body)
            data = resp.json()
        except Exception as e:
            logger.error(f"  Error querying DB {db_id}: {e}")
            break
        results.extend(data.get("results", []))
        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")
        if len(results) % 500 == 0 and results:
            logger.info(f"    ... {len(results)} records fetched")
    return results


def _prop_text(props: dict, name: str) -> str:
    f = props.get(name, {})
    for key in ("title", "rich_text"):
        items = f.get(key, [])
        if items:
            return items[0].get("plain_text", "").strip()
    return ""


def _prop_select(props: dict, name: str) -> str:
    sel = props.get(name, {}).get("select")
    return sel.get("name", "") if sel else ""


def _prop_status(props: dict, name: str) -> str:
    """Read status-type field (Tasks / Opportunities use this)."""
    st = props.get(name, {}).get("status")
    return st.get("name", "") if st else ""


def _prop_date(props: dict, name: str) -> str:
    dt = props.get(name, {}).get("date")
    return dt.get("start", "")[:10] if dt and dt.get("start") else ""


def _prop_number(props: dict, name: str) -> Optional[float]:
    return props.get(name, {}).get("number")


def _prop_checkbox(props: dict, name: str) -> bool:
    return bool(props.get(name, {}).get("checkbox", False))


def _prop_relation_ids(props: dict, name: str) -> List[str]:
    return [r["id"] for r in props.get(name, {}).get("relation", [])]


def _days_ago(date_str: str, now: datetime) -> Optional[float]:
    """Return how many days ago a date string was, or None if unparseable."""
    if not date_str:
        return None
    try:
        d = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return (now - d).total_seconds() / 86400
    except Exception:
        return None


def _parse_date(date_str: str) -> Optional[datetime]:
    if not date_str:
        return None
    try:
        d = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d
    except Exception:
        return None


# ─── Fetch all data ───────────────────────────────────────────────────────────

def fetch_tasks(since_days: Optional[int] = None) -> List[dict]:
    logger.info("Fetching Tasks DB...")
    pages = _query_db(NOTION_DB_TASKS)
    logger.info(f"  Fetched {len(pages)} tasks")
    return pages


def fetch_meetings(since_days: Optional[int] = None) -> List[dict]:
    logger.info("Fetching Meetings DB...")
    pages = _query_db(NOTION_DB_MEETINGS)
    logger.info(f"  Fetched {len(pages)} meetings")
    return pages


def fetch_opportunities() -> List[dict]:
    logger.info("Fetching Opportunities DB...")
    pages = _query_db(NOTION_DB_OPPS)
    logger.info(f"  Fetched {len(pages)} opportunities")
    return pages


def fetch_contacts_with_outreach() -> List[dict]:
    logger.info("Fetching Contacts (Email Sent or Responded)...")
    pages = _query_db(NOTION_DB_CONTACTS, filter_body={
        "or": [
            {"property": "Email Sent",        "checkbox": {"equals": True}},
            {"property": "Contact Responded",  "checkbox": {"equals": True}},
            {"property": "Meeting Booked",     "checkbox": {"equals": True}},
            {"property": "Opportunity Created","checkbox": {"equals": True}},
        ]
    })
    logger.info(f"  Fetched {len(pages)} outreach contacts")
    return pages


def fetch_companies() -> List[dict]:
    """Fetch only Sales OS Active companies (avoids scanning all 15K records)."""
    logger.info("Fetching Companies (Sales OS Active only)...")
    pages = _query_db(NOTION_DB_COMPANIES, filter_body={
        "property": "Sales OS Active",
        "checkbox": {"equals": True},
    })
    logger.info(f"  Fetched {len(pages)} companies (Sales OS Active)")
    return pages


# ─── Parse records into flat dicts ────────────────────────────────────────────

def parse_task(page: dict) -> dict:
    props = page.get("properties", {})
    return {
        "id": page["id"],
        "title": _prop_text(props, FIELD_TASK_TITLE),
        "status": _prop_status(props, FIELD_TASK_STATUS),
        "task_type": _prop_select(props, FIELD_TASK_TYPE),
        "priority": _prop_select(props, FIELD_TASK_PRIORITY),
        "owner": _prop_select(props, FIELD_TASK_OWNER),
        "call_outcome": _prop_select(props, FIELD_CALL_OUTCOME),
        "sales_outcome": _prop_select(props, FIELD_SALES_OUTCOME),
        "completed_at": _prop_date(props, FIELD_TASK_COMPLETED_AT),
        "due_date": _prop_date(props, "Due Date"),
        "contact_ids": _prop_relation_ids(props, FIELD_TASK_CONTACT),
        "company_ids": _prop_relation_ids(props, FIELD_TASK_COMPANY),
        "last_edited": page.get("last_edited_time", "")[:10],
        "created": page.get("created_time", "")[:10],
    }


def parse_opportunity(page: dict) -> dict:
    props = page.get("properties", {})
    return {
        "id": page["id"],
        "name": _prop_text(props, FIELD_OPP_NAME),
        "stage": _prop_status(props, FIELD_OPP_STAGE),
        "deal_value": _prop_number(props, FIELD_OPP_DEAL_VALUE) or 0,
        "deal_health": _prop_select(props, FIELD_OPP_DEAL_HEALTH),
        "probability": _prop_select(props, FIELD_OPP_PROBABILITY),
        "expected_close": _prop_date(props, FIELD_OPP_EXPECTED_CLOSE),
        "company_ids": _prop_relation_ids(props, FIELD_OPP_COMPANY),
        "owner_snapshot": _prop_text(props, "Company Owner Snapshot"),
        "created": page.get("created_time", "")[:10],
        "last_edited": page.get("last_edited_time", "")[:10],
    }


def parse_contact(page: dict) -> dict:
    props = page.get("properties", {})
    return {
        "id": page["id"],
        "name": _prop_text(props, FIELD_FULL_NAME),
        "lead_tier": _prop_select(props, FIELD_LEAD_TIER),
        "lead_score": _prop_number(props, FIELD_LEAD_SCORE) or 0,
        "seniority": _prop_select(props, FIELD_SENIORITY),
        "outreach_status": _prop_select(props, FIELD_OUTREACH_STATUS),
        "email_sent": _prop_checkbox(props, "Email Sent"),
        "replied": _prop_checkbox(props, FIELD_REPLIED),
        "meeting_booked": _prop_checkbox(props, FIELD_MEETING_BOOKED),
        "contact_responded": _prop_checkbox(props, FIELD_CONTACT_RESPONDED),
        "opportunity_created": _prop_checkbox(props, FIELD_OPPORTUNITY_CREATED),
        "last_contacted": _prop_date(props, FIELD_LAST_CONTACTED),
        "company_ids": _prop_relation_ids(props, "Company"),
    }


def parse_company(page: dict) -> dict:
    props = page.get("properties", {})
    return {
        "id": page["id"],
        "name": _prop_text(props, FIELD_COMPANY_NAME),
        "stage": _prop_select(props, FIELD_COMPANY_STAGE),
        "owner": _prop_select(props, FIELD_PRIMARY_COMPANY_OWNER),
        "industry": _prop_text(props, FIELD_INDUSTRY),
        "employees": _prop_number(props, "Employees") or 0,
        "created": page.get("created_time", "")[:10],
    }


# ─── Meeting company fix (Meeting DB uses "Company" as relation field) ─────────

def parse_meeting_v2(page: dict) -> dict:
    props = page.get("properties", {})
    return {
        "id": page["id"],
        "title": _prop_text(props, FIELD_MEETING_TITLE),
        "outcome": _prop_select(props, FIELD_MEETING_OUTCOME),
        "meeting_type": _prop_select(props, FIELD_MEETING_TYPE),
        "scheduled_date": _prop_date(props, FIELD_MEETING_SCHEDULED_DATE),
        "owner": _prop_select(props, FIELD_MEETING_OWNER),
        "company_ids": _prop_relation_ids(props, "Company"),
        "contact_ids": _prop_relation_ids(props, "Primary Contact"),
        "created": page.get("created_time", "")[:10],
    }


# ─── Compute funnel metrics ────────────────────────────────────────────────────

def compute_funnel(
    tasks: List[dict],
    meetings: List[dict],
    opps: List[dict],
    contacts: List[dict],
    companies: List[dict],
    since_days: Optional[int],
    now: datetime,
) -> dict:
    """Compute the full 8-stage conversion funnel and all sub-metrics."""

    # ── Date cutoff ──
    cutoff = None
    if since_days:
        cutoff = now - timedelta(days=since_days)

    def _in_window(date_str: str) -> bool:
        if not cutoff or not date_str:
            return True
        d = _parse_date(date_str)
        return d is not None and d >= cutoff

    # ─────────────────────────────────────────────────────────────────
    # STAGE 1 & 2: Tasks
    # ─────────────────────────────────────────────────────────────────
    all_tasks = [t for t in tasks if _in_window(t["created"])]
    auto_sales_tasks = [t for t in all_tasks if t["task_type"] in {
        "Urgent Call", "Follow-up", "Strategic Email", "Scheduled Call"
    }]

    completed_tasks = [t for t in auto_sales_tasks if t["status"] == TASK_STATUS_COMPLETED]
    open_tasks = [t for t in auto_sales_tasks if t["status"] != TASK_STATUS_COMPLETED]

    # Task type breakdown
    task_types = Counter(t["task_type"] for t in auto_sales_tasks)
    completed_by_type = Counter(t["task_type"] for t in completed_tasks)

    # Owner breakdown
    tasks_by_owner = Counter(t["owner"] or "Unassigned" for t in auto_sales_tasks)
    completed_by_owner = Counter(t["owner"] or "Unassigned" for t in completed_tasks)

    # Overdue tasks
    overdue_tasks = [
        t for t in open_tasks
        if t["due_date"] and _parse_date(t["due_date"]) and _parse_date(t["due_date"]) < now
    ]

    # ─────────────────────────────────────────────────────────────────
    # STAGE 3: Call Outcomes (from completed tasks)
    # ─────────────────────────────────────────────────────────────────
    tasks_with_outcome = [t for t in completed_tasks if t["call_outcome"]]

    outcome_counts = Counter(t["call_outcome"] for t in tasks_with_outcome)
    sales_outcome_counts = Counter(t["sales_outcome"] for t in completed_tasks if t["sales_outcome"])

    # Category rollup
    category_counts: Dict[str, int] = defaultdict(int)
    for t in tasks_with_outcome:
        cat = CALL_OUTCOME_CATEGORY.get(t["call_outcome"], "unknown")
        category_counts[cat] += 1

    positive_outcomes = (
        outcome_counts.get(CALL_OUTCOME_MEETING_SCHEDULED, 0)
        + outcome_counts.get(CALL_OUTCOME_INTERESTED, 0)
    )
    alive_outcomes = (
        outcome_counts.get(CALL_OUTCOME_FOLLOW_UP_NEEDED, 0)
        + outcome_counts.get(CALL_OUTCOME_NO_RESPONSE, 0)
    )
    lost_outcomes = (
        outcome_counts.get(CALL_OUTCOME_NOT_INTERESTED, 0)
        + outcome_counts.get(CALL_OUTCOME_WRONG_CONTACT, 0)
    )

    # Loss reasons from Not Interested + Wrong Contact
    not_interested_count = outcome_counts.get(CALL_OUTCOME_NOT_INTERESTED, 0)
    wrong_contact_count  = outcome_counts.get(CALL_OUTCOME_WRONG_CONTACT, 0)

    # Outcomes by owner
    outcome_by_owner: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for t in tasks_with_outcome:
        owner = t["owner"] or "Unassigned"
        cat = CALL_OUTCOME_CATEGORY.get(t["call_outcome"], "unknown")
        outcome_by_owner[owner][cat] += 1
        outcome_by_owner[owner]["total"] += 1

    # ─────────────────────────────────────────────────────────────────
    # STAGE 4 & 5: Meetings
    # ─────────────────────────────────────────────────────────────────
    all_meetings = [m for m in meetings if _in_window(m["created"])]
    meetings_held = [m for m in all_meetings if m["outcome"] != MEETING_OUTCOME_NO_SHOW]
    meetings_positive = [m for m in all_meetings if m["outcome"] == MEETING_OUTCOME_POSITIVE]
    meetings_no_show  = [m for m in all_meetings if m["outcome"] == MEETING_OUTCOME_NO_SHOW]
    meetings_negative = [m for m in all_meetings if m["outcome"] == MEETING_OUTCOME_NEGATIVE]
    meetings_neutral  = [m for m in all_meetings if m["outcome"] == MEETING_OUTCOME_NEUTRAL]

    meetings_by_owner = Counter(m["owner"] or "Unassigned" for m in all_meetings)
    meetings_by_type  = Counter(m["meeting_type"] or "Unknown" for m in all_meetings)

    positive_by_owner = Counter(
        m["owner"] or "Unassigned" for m in meetings_positive
    )

    # ─────────────────────────────────────────────────────────────────
    # STAGE 6 & 7 & 8: Opportunities
    # ─────────────────────────────────────────────────────────────────
    all_opps = [o for o in opps if _in_window(o["created"])]

    opps_by_stage = Counter(o["stage"] for o in all_opps)
    active_opps   = [o for o in all_opps if o["stage"] in {
        OPP_STAGE_DISCOVERY, OPP_STAGE_PROPOSAL, OPP_STAGE_NEGOTIATION
    }]
    closed_won  = [o for o in all_opps if o["stage"] == OPP_STAGE_CLOSED_WON]
    closed_lost = [o for o in all_opps if o["stage"] == OPP_STAGE_CLOSED_LOST]

    total_pipeline_value = sum(o["deal_value"] for o in active_opps)
    total_won_value      = sum(o["deal_value"] for o in closed_won)

    # Deals by health
    health_counts = Counter(o["deal_health"] for o in active_opps if o["deal_health"])

    # Stale detection (no edit in 14 days)
    stale_opps = [
        o for o in active_opps
        if o["last_edited"] and _days_ago(o["last_edited"], now) and _days_ago(o["last_edited"], now) > 14
    ]

    # Opps by owner snapshot
    opps_by_owner = Counter(
        (o["owner_snapshot"] or "Unassigned").strip() for o in all_opps
    )

    # ─────────────────────────────────────────────────────────────────
    # Contacts: pipeline-level signals
    # ─────────────────────────────────────────────────────────────────
    contacts_emailed   = [c for c in contacts if c["email_sent"]]
    contacts_replied   = [c for c in contacts if c["replied"]]
    contacts_mtg_booked = [c for c in contacts if c["meeting_booked"]]
    contacts_responded = [c for c in contacts if c["contact_responded"]]

    # Outreach status distribution
    outreach_dist = Counter(c["outreach_status"] or "Empty" for c in contacts)

    # ─────────────────────────────────────────────────────────────────
    # Company pipeline stage distribution
    # ─────────────────────────────────────────────────────────────────
    company_stages = Counter(c["stage"] or "Empty" for c in companies)
    stage_order = [
        COMPANY_STAGE_PROSPECT, COMPANY_STAGE_OUTREACH, COMPANY_STAGE_ENGAGED,
        COMPANY_STAGE_MEETING, COMPANY_STAGE_OPPORTUNITY,
        COMPANY_STAGE_CUSTOMER, COMPANY_STAGE_CHURNED, COMPANY_STAGE_ARCHIVED,
    ]
    company_stages_ordered = {s: company_stages.get(s, 0) for s in stage_order}
    company_stages_ordered["Empty"] = company_stages.get("Empty", 0)

    # Companies with owner
    companies_by_owner = Counter(
        (c["owner"] or "Unassigned") for c in companies if c["stage"] not in {"Archived", "Churned"}
    )

    # ─────────────────────────────────────────────────────────────────
    # Conversion rates
    # ─────────────────────────────────────────────────────────────────

    def _rate(num: int, denom: int) -> float:
        return round(100.0 * num / denom, 1) if denom > 0 else 0.0

    total_tasks_created   = len(auto_sales_tasks)
    total_completed       = len(completed_tasks)
    total_with_outcome    = len(tasks_with_outcome)
    total_meetings_booked = len(contacts_mtg_booked)  # from contacts
    total_meetings_all    = len(all_meetings)
    total_meetings_held   = len(meetings_held)
    total_opps_all        = len(all_opps)
    total_active_opps     = len(active_opps)
    total_closed_won      = len(closed_won)

    # ── Coverage warnings ──
    warnings: List[str] = []
    outcome_capture_rate = _rate(total_with_outcome, total_completed)
    if total_completed > 0 and outcome_capture_rate < 80:
        missing = total_completed - total_with_outcome
        warnings.append(
            f"Low Call Outcome capture: {outcome_capture_rate}% ({missing}/{total_completed} "
            f"completed tasks have no outcome) — target ≥80%"
        )
    if total_completed > 0 and not sales_outcome_counts:
        warnings.append(
            "Sales Outcome field is empty on all completed tasks — "
            "outcome_tracker.py may not have run with --execute"
        )

    funnel = {
        # Stage 1
        "tasks_created":              total_tasks_created,
        # Stage 2
        "tasks_completed":            total_completed,
        "task_completion_rate":       _rate(total_completed, total_tasks_created),
        "tasks_open":                 len(open_tasks),
        "tasks_overdue":              len(overdue_tasks),
        # Stage 3: outcomes
        "tasks_with_outcome":         total_with_outcome,
        "outcome_capture_rate":       _rate(total_with_outcome, total_completed),
        "positive_outcomes":          positive_outcomes,
        "alive_outcomes":             alive_outcomes,
        "lost_outcomes":              lost_outcomes,
        "positive_outcome_rate":      _rate(positive_outcomes, total_with_outcome),
        "outcome_counts":             dict(outcome_counts),
        "category_counts":            dict(category_counts),
        "sales_outcome_counts":       dict(sales_outcome_counts),
        "not_interested_count":       not_interested_count,
        "wrong_contact_count":        wrong_contact_count,
        # Stage 4: meetings booked (from Contacts)
        "contacts_email_sent":        len(contacts_emailed),
        "contacts_replied":           len(contacts_replied),
        "contacts_meeting_booked":    total_meetings_booked,
        "contacts_responded":         len(contacts_responded),
        "reply_rate":                 _rate(len(contacts_replied), len(contacts_emailed)),
        "meeting_book_rate_from_sent": _rate(total_meetings_booked, len(contacts_emailed)),
        # Stage 5: meetings held
        "meetings_total":             total_meetings_all,
        "meetings_held":              total_meetings_held,
        "meetings_positive":          len(meetings_positive),
        "meetings_no_show":           len(meetings_no_show),
        "meetings_negative":          len(meetings_negative),
        "meetings_neutral":           len(meetings_neutral),
        "meeting_held_rate":          _rate(total_meetings_held, total_meetings_all),
        "meeting_positive_rate":      _rate(len(meetings_positive), total_meetings_held),
        "meetings_by_owner":          dict(meetings_by_owner),
        "meetings_by_type":           dict(meetings_by_type),
        # Stage 6-8: opportunities
        "opps_total":                 total_opps_all,
        "opps_active":                total_active_opps,
        "opps_closed_won":            total_closed_won,
        "opps_closed_lost":           len(closed_lost),
        "opps_by_stage":              dict(opps_by_stage),
        "win_rate":                   _rate(total_closed_won, total_closed_won + len(closed_lost)),
        "pipeline_value":             total_pipeline_value,
        "won_value":                  total_won_value,
        "stale_opps":                 len(stale_opps),
        "health_counts":              dict(health_counts),
        "opps_by_owner":              dict(opps_by_owner),
        # Company stages
        "company_stages":             company_stages_ordered,
        "companies_total":            len(companies),
        "companies_by_owner":         dict(companies_by_owner),
        # Owner performance
        "tasks_by_owner":             dict(tasks_by_owner),
        "completed_by_owner":         dict(completed_by_owner),
        "outcome_by_owner":           {k: dict(v) for k, v in outcome_by_owner.items()},
        "positive_meetings_by_owner": dict(positive_by_owner),
        # Breakdown
        "task_types":                 dict(task_types),
        "completed_by_type":          dict(completed_by_type),
        "outreach_distribution":      dict(outreach_dist.most_common(10)),
        # Coverage warnings
        "warnings":                   warnings,
        # Meta-funnel conversion chain
        "conversion_chain": {
            "tasks_created":        total_tasks_created,
            "completed":            total_completed,
            "positive_outcome":     positive_outcomes,
            "meetings_scheduled":   total_meetings_booked,
            "meetings_held":        total_meetings_held,
            "opportunities_created": total_opps_all,
            "active_opps":          total_active_opps,
            "closed_won":           total_closed_won,
        },
    }

    return funnel


# ─── Owner performance table ──────────────────────────────────────────────────

def build_owner_table(funnel: dict) -> List[dict]:
    """Build per-owner conversion row for the report."""
    owners = set()
    owners.update(funnel["tasks_by_owner"].keys())
    owners.update(funnel["completed_by_owner"].keys())
    owners.update(funnel["outcome_by_owner"].keys())
    owners.update(funnel["meetings_by_owner"].keys())
    owners.discard("Unassigned")
    owners.discard("")

    rows = []
    for owner in sorted(owners):
        created    = funnel["tasks_by_owner"].get(owner, 0)
        completed  = funnel["completed_by_owner"].get(owner, 0)
        outcome_d  = funnel["outcome_by_owner"].get(owner, {})
        success    = outcome_d.get("success", 0)
        alive      = outcome_d.get("alive", 0)
        lost       = outcome_d.get("lost", 0)
        data_issue = outcome_d.get("data_issue", 0)
        total_out  = outcome_d.get("total", 0)
        meetings   = funnel["meetings_by_owner"].get(owner, 0)
        pos_mtg    = funnel["positive_meetings_by_owner"].get(owner, 0)

        rows.append({
            "owner":        owner,
            "tasks_created": created,
            "completed":    completed,
            "completion_rate": round(100 * completed / created, 1) if created else 0,
            "success":      success,
            "alive":        alive,
            "lost":         lost,
            "data_issue":   data_issue,
            "positive_rate": round(100 * success / total_out, 1) if total_out else 0,
            "meetings":     meetings,
            "positive_mtg": pos_mtg,
        })

    return rows


# ─── Bottleneck identification ─────────────────────────────────────────────────

def identify_bottleneck(funnel: dict) -> Tuple[str, str]:
    """Identify the single biggest drop in the funnel and suggest action."""
    chain = funnel["conversion_chain"]
    stages = [
        ("tasks_created",        "completed",             "Task Completion",    "Tasks being created but not completed — check overdue tasks and owner workload"),
        ("completed",            "positive_outcome",      "Outcome Quality",    "Low positive outcome rate — review call scripts and ICP targeting"),
        ("positive_outcome",     "meetings_scheduled",    "Meeting Conversion", "Contacts interested but not booking meetings — push harder on scheduling"),
        ("meetings_scheduled",   "meetings_held",         "Meeting Show Rate",  "Meetings being booked but not held — improve reminder workflow"),
        ("meetings_held",        "opportunities_created", "Opp Creation",       "Positive meetings not converting to opportunities — review opportunity_manager.py and pipeline qualification"),
        ("opportunities_created","active_opps",           "Opp Activation",     "Opportunities created but not active — check Opportunities DB for stage = empty"),
        ("active_opps",          "closed_won",            "Deal Closing",       "Active pipeline not closing — review deal health and stale deals"),
    ]

    worst_rate = 101.0
    worst_label = "None identified"
    worst_action = "Pipeline appears healthy"

    for prev_key, curr_key, label, action in stages:
        prev_val = chain.get(prev_key, 0)
        curr_val = chain.get(curr_key, 0)
        if prev_val == 0:
            continue
        rate = 100.0 * curr_val / prev_val
        if rate < worst_rate:
            worst_rate = rate
            worst_label = f"{label} ({rate:.0f}% pass-through: {curr_val}/{prev_val})"
            worst_action = action

    return worst_label, worst_action


# ─── Print report ─────────────────────────────────────────────────────────────

def print_report(funnel: dict, owner_table: List[dict], bottleneck: Tuple[str, str],
                 since_days: Optional[int], elapsed: float):
    """Print a human-readable conversion report to stdout."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    window  = f"Last {since_days} days" if since_days else "All time"

    sep = "=" * 70
    print(f"\n{sep}")
    print(f"  AI SALES OS — CONVERSION DASHBOARD v1.0  |  {now_str}")
    print(f"  Window: {window}")
    print(sep)

    # ── Section 1: Top Funnel ──
    print("\n📊 TOP FUNNEL — Task Execution")
    print(f"  Tasks Created (auto):   {funnel['tasks_created']:,}")
    print(f"  Tasks Completed:        {funnel['tasks_completed']:,}   ({funnel['task_completion_rate']}% completion rate)")
    print(f"  Tasks Open:             {funnel['tasks_open']:,}")
    print(f"  Tasks Overdue:          {funnel['tasks_overdue']:,}")
    print(f"\n  Task Types Created:")
    for ttype, cnt in sorted(funnel["task_types"].items(), key=lambda x: -x[1]):
        done = funnel["completed_by_type"].get(ttype, 0)
        rate = round(100 * done / cnt, 0) if cnt else 0
        print(f"    {ttype:<22} {cnt:>4} created  |  {done:>4} done  ({rate}%)")

    # ── Section 2: Mid Funnel ──
    print("\n📞 MID FUNNEL — Outcomes & Meetings")
    print(f"  Outcome Capture Rate:   {funnel['outcome_capture_rate']}%  ({funnel['tasks_with_outcome']} / {funnel['tasks_completed']} completed tasks have outcome)")
    print(f"  Positive Outcomes:      {funnel['positive_outcomes']:,}   ({funnel['positive_outcome_rate']}% of outcomes)")
    print(f"  Alive (follow-up):      {funnel['alive_outcomes']:,}")
    print(f"  Lost:                   {funnel['lost_outcomes']:,}   (Not Interested: {funnel['not_interested_count']} | Wrong Contact: {funnel['wrong_contact_count']})")
    print(f"\n  Outcome Breakdown:")
    for outcome, cnt in sorted(funnel["outcome_counts"].items(), key=lambda x: -x[1]):
        print(f"    {outcome:<26} {cnt:>4}")
    print(f"\n  Contacts Emailed:       {funnel['contacts_email_sent']:,}")
    print(f"  Reply Rate:             {funnel['reply_rate']}%  ({funnel['contacts_replied']:,} replied)")
    print(f"  Meetings Booked:        {funnel['contacts_meeting_booked']:,}   ({funnel['meeting_book_rate_from_sent']}% of emailed)")
    print(f"\n  Meetings Total:         {funnel['meetings_total']:,}")
    print(f"  Meetings Held:          {funnel['meetings_held']:,}   ({funnel['meeting_held_rate']}% show rate)")
    print(f"  Meetings Positive:      {funnel['meetings_positive']:,}   ({funnel['meeting_positive_rate']}% of held)")
    print(f"  No-Shows:               {funnel['meetings_no_show']:,}")

    # ── Section 3: Bottom Funnel ──
    print("\n💰 BOTTOM FUNNEL — Opportunities & Revenue")
    print(f"  Opportunities Total:    {funnel['opps_total']:,}")
    print(f"  Active Pipeline:        {funnel['opps_active']:,}")
    print(f"  Closed Won:             {funnel['opps_closed_won']:,}")
    print(f"  Closed Lost:            {funnel['opps_closed_lost']:,}")
    print(f"  Win Rate:               {funnel['win_rate']}%")
    print(f"  Stale Deals (>14d):     {funnel['stale_opps']:,}")
    print(f"  Pipeline Value:         {funnel['pipeline_value']:,.0f}")
    print(f"  Won Value:              {funnel['won_value']:,.0f}")
    print(f"\n  Opportunities by Stage:")
    for stage in [OPP_STAGE_DISCOVERY, OPP_STAGE_PROPOSAL, OPP_STAGE_NEGOTIATION,
                  OPP_STAGE_CLOSED_WON, OPP_STAGE_CLOSED_LOST]:
        cnt = funnel["opps_by_stage"].get(stage, 0)
        print(f"    {stage:<18} {cnt:>4}")

    # ── Section 4: Company Pipeline ──
    print("\n🏢 COMPANY PIPELINE STAGES")
    for stage, cnt in funnel["company_stages"].items():
        bar = "█" * min(cnt // 5 + (1 if cnt > 0 else 0), 30)
        print(f"  {stage:<12} {cnt:>5}  {bar}")

    # ── Section 5: Owner Performance ──
    print("\n👤 OWNER PERFORMANCE")
    print(f"  {'Owner':<12} {'Created':>8} {'Done':>6} {'Done%':>7} {'Success':>9} {'S-Rate':>7} {'Meetings':>9}")
    print(f"  {'-'*12} {'-'*8} {'-'*6} {'-'*7} {'-'*9} {'-'*7} {'-'*9}")
    for row in owner_table:
        print(
            f"  {row['owner']:<12} {row['tasks_created']:>8} {row['completed']:>6} "
            f"{row['completion_rate']:>6.1f}% {row['success']:>9} "
            f"{row['positive_rate']:>6.1f}% {row['meetings']:>9}"
        )

    # ── Section 6: Coverage Warnings ──
    warnings = funnel.get("warnings", [])
    if warnings:
        print(f"\n🚨 COVERAGE WARNINGS ({len(warnings)})")
        for w in warnings:
            print(f"  ⚠  {w}")

    # ── Section 7: Bottleneck ──
    print("\n⚠️  BIGGEST BOTTLENECK")
    print(f"  {bottleneck[0]}")
    print(f"  → {bottleneck[1]}")

    print(f"\n  Runtime: {elapsed:.1f}s")
    print(sep + "\n")


# ─── HTML generation ──────────────────────────────────────────────────────────

def generate_html(funnel: dict, owner_table: List[dict],
                  bottleneck: Tuple[str, str], since_days: Optional[int]) -> str:
    """Generate a standalone HTML conversion dashboard with Chart.js."""

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    window  = f"Last {since_days} days" if since_days else "All time"
    chain   = funnel["conversion_chain"]

    # Funnel data for chart
    funnel_labels = [
        "Tasks Created", "Completed", "Positive Outcome",
        "Mtg Booked", "Mtg Held", "Opp Created",
        "Active Opp", "Closed Won"
    ]
    funnel_values = [
        chain["tasks_created"], chain["completed"], chain["positive_outcome"],
        chain["meetings_scheduled"], chain["meetings_held"],
        chain["opportunities_created"], chain["active_opps"], chain["closed_won"]
    ]

    # Outcome donut data
    outcome_labels = list(funnel["outcome_counts"].keys())
    outcome_values = list(funnel["outcome_counts"].values())

    # Company stage bar data
    stage_labels = list(funnel["company_stages"].keys())
    stage_values = list(funnel["company_stages"].values())

    # Owner table HTML
    owner_rows_html = ""
    for row in owner_table:
        color = "#22c55e" if row["positive_rate"] >= 30 else "#f59e0b" if row["positive_rate"] >= 15 else "#ef4444"
        owner_rows_html += f"""
        <tr>
          <td><strong>{row['owner']}</strong></td>
          <td>{row['tasks_created']}</td>
          <td>{row['completed']}</td>
          <td>{row['completion_rate']:.1f}%</td>
          <td>{row['success']}</td>
          <td style="color:{color};font-weight:600">{row['positive_rate']:.1f}%</td>
          <td>{row['meetings']}</td>
          <td>{row['positive_mtg']}</td>
        </tr>"""

    html = f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>AI Sales OS — Conversion Dashboard</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.0/chart.umd.min.js"></script>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: 'Segoe UI', Tahoma, sans-serif; background: #0f172a; color: #e2e8f0; min-height: 100vh; }}
  .header {{ background: linear-gradient(135deg, #1e293b 0%, #0f172a 100%);
             border-bottom: 2px solid #f57c1e; padding: 24px 32px; }}
  .header h1 {{ font-size: 1.6rem; color: #f57c1e; font-weight: 700; }}
  .header .meta {{ color: #94a3b8; font-size: 0.85rem; margin-top: 4px; }}
  .main {{ padding: 24px 32px; max-width: 1400px; margin: 0 auto; }}
  .grid-2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 20px; margin-bottom: 20px; }}
  .grid-3 {{ display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 20px; margin-bottom: 20px; }}
  .grid-4 {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; margin-bottom: 20px; }}
  .card {{ background: #1e293b; border-radius: 12px; padding: 20px; border: 1px solid #334155; }}
  .card h3 {{ font-size: 0.8rem; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 12px; }}
  .kpi {{ text-align: center; }}
  .kpi .value {{ font-size: 2.4rem; font-weight: 700; color: #f8fafc; line-height: 1; }}
  .kpi .label {{ font-size: 0.75rem; color: #64748b; margin-top: 6px; }}
  .kpi .sub {{ font-size: 0.9rem; color: #94a3b8; margin-top: 4px; }}
  .kpi .hot {{ color: #f57c1e; }}
  .kpi .good {{ color: #22c55e; }}
  .kpi .warn {{ color: #f59e0b; }}
  .kpi .bad {{ color: #ef4444; }}
  .section-title {{ font-size: 1rem; color: #f57c1e; font-weight: 600;
                    margin: 28px 0 12px; border-bottom: 1px solid #334155; padding-bottom: 8px; }}
  .funnel-bar {{ display: flex; align-items: center; gap: 12px; margin: 8px 0; }}
  .funnel-bar .stage-name {{ width: 140px; font-size: 0.8rem; color: #94a3b8; text-align: right; }}
  .funnel-bar .bar-wrap {{ flex: 1; background: #0f172a; border-radius: 4px; height: 24px; overflow: hidden; }}
  .funnel-bar .bar-fill {{ height: 100%; background: linear-gradient(90deg, #f57c1e, #fb923c);
                           border-radius: 4px; transition: width 0.5s; display: flex;
                           align-items: center; justify-content: flex-end; padding-right: 8px;
                           font-size: 0.75rem; font-weight: 600; color: #0f172a; }}
  .funnel-bar .count {{ width: 60px; text-align: left; font-size: 0.85rem; color: #e2e8f0; font-weight: 600; }}
  .funnel-bar .rate {{ width: 55px; text-align: right; font-size: 0.75rem; color: #64748b; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.85rem; }}
  th {{ background: #0f172a; color: #94a3b8; padding: 10px 12px; text-align: right;
        font-weight: 600; font-size: 0.75rem; text-transform: uppercase; }}
  td {{ padding: 10px 12px; border-bottom: 1px solid #1e293b; color: #e2e8f0; }}
  tr:hover td {{ background: #334155; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 99px; font-size: 0.7rem; font-weight: 600; }}
  .badge-green {{ background: #14532d; color: #22c55e; }}
  .badge-orange {{ background: #431407; color: #f97316; }}
  .badge-red {{ background: #450a0a; color: #ef4444; }}
  .badge-gray {{ background: #1e293b; color: #64748b; }}
  .bottleneck-card {{ background: #1e293b; border: 2px solid #f59e0b; border-radius: 12px;
                      padding: 20px; margin-bottom: 20px; }}
  .bottleneck-card h3 {{ color: #f59e0b; font-size: 0.9rem; margin-bottom: 8px; }}
  .bottleneck-card .problem {{ font-size: 1rem; color: #f8fafc; font-weight: 600; }}
  .bottleneck-card .action {{ font-size: 0.85rem; color: #94a3b8; margin-top: 6px; }}
  .chart-wrap {{ position: relative; height: 260px; }}
</style>
</head>
<body>

<div class="header">
  <h1>📊 AI Sales OS — Conversion Dashboard</h1>
  <div class="meta">Generated: {now_str} | Window: {window} | v1.0</div>
</div>

<div class="main">

<!-- KPI Row -->
<div class="section-title">⚡ Pipeline Snapshot</div>
<div class="grid-4">
  <div class="card kpi">
    <h3>Tasks Completed</h3>
    <div class="value">{chain['completed']}</div>
    <div class="sub">{funnel['task_completion_rate']}% completion rate</div>
  </div>
  <div class="card kpi">
    <h3>Positive Outcomes</h3>
    <div class="value hot">{funnel['positive_outcomes']}</div>
    <div class="sub">{funnel['positive_outcome_rate']}% of tracked outcomes</div>
  </div>
  <div class="card kpi">
    <h3>Meetings Held</h3>
    <div class="value">{chain['meetings_held']}</div>
    <div class="sub">{funnel['meeting_positive_rate']}% positive</div>
  </div>
  <div class="card kpi">
    <h3>Closed Won</h3>
    <div class="value good">{chain['closed_won']}</div>
    <div class="sub">Win rate: {funnel['win_rate']}%</div>
  </div>
</div>
<div class="grid-4">
  <div class="card kpi">
    <h3>Tasks Overdue</h3>
    <div class="value {'warn' if funnel['tasks_overdue'] > 0 else 'good'}">{funnel['tasks_overdue']}</div>
    <div class="sub">{funnel['tasks_open']} open total</div>
  </div>
  <div class="card kpi">
    <h3>Reply Rate</h3>
    <div class="value">{funnel['reply_rate']}%</div>
    <div class="sub">{funnel['contacts_replied']} of {funnel['contacts_email_sent']} emailed</div>
  </div>
  <div class="card kpi">
    <h3>Active Opportunities</h3>
    <div class="value hot">{chain['active_opps']}</div>
    <div class="sub">{funnel['stale_opps']} stale (>14d)</div>
  </div>
  <div class="card kpi">
    <h3>Lost Outcomes</h3>
    <div class="value {'bad' if funnel['lost_outcomes'] > funnel['positive_outcomes'] else 'warn'}">{funnel['lost_outcomes']}</div>
    <div class="sub">Not Interested: {funnel['not_interested_count']} | Wrong: {funnel['wrong_contact_count']}</div>
  </div>
</div>

<!-- Bottleneck Alert -->
<div class="bottleneck-card">
  <h3>⚠️ Biggest Bottleneck</h3>
  <div class="problem">{bottleneck[0]}</div>
  <div class="action">→ {bottleneck[1]}</div>
</div>

<!-- Funnel -->
<div class="section-title">🔻 Conversion Funnel</div>
<div class="card">
"""
    max_val = max(funnel_values) if any(funnel_values) else 1
    prev_val = None
    for label, val in zip(funnel_labels, funnel_values):
        pct = int(100 * val / max_val) if max_val else 0
        rate_str = ""
        if prev_val is not None and prev_val > 0:
            r = 100 * val / prev_val
            rate_str = f"↓{r:.0f}%"
        elif prev_val == 0:
            rate_str = "—"
        html += f"""
  <div class="funnel-bar">
    <div class="stage-name">{label}</div>
    <div class="bar-wrap">
      <div class="bar-fill" style="width:{pct}%">{val if val else ''}</div>
    </div>
    <div class="count">{val:,}</div>
    <div class="rate">{rate_str}</div>
  </div>"""
        prev_val = val

    html += f"""
</div>

<!-- Charts row -->
<div class="grid-2">
  <div class="card">
    <h3>📞 Call Outcome Distribution</h3>
    <div class="chart-wrap">
      <canvas id="outcomeChart"></canvas>
    </div>
  </div>
  <div class="card">
    <h3>🏢 Company Pipeline Stages</h3>
    <div class="chart-wrap">
      <canvas id="stageChart"></canvas>
    </div>
  </div>
</div>

<!-- Owner Performance -->
<div class="section-title">👤 Owner Performance</div>
<div class="card">
  <table>
    <thead>
      <tr>
        <th>Owner</th>
        <th>Tasks Created</th>
        <th>Completed</th>
        <th>Completion %</th>
        <th>Success Outcomes</th>
        <th>Success Rate %</th>
        <th>Meetings</th>
        <th>Positive Mtg</th>
      </tr>
    </thead>
    <tbody>
      {owner_rows_html}
    </tbody>
  </table>
</div>

<!-- Mid funnel detail -->
<div class="section-title">📊 Mid-Funnel Detail</div>
<div class="grid-3">
  <div class="card">
    <h3>Outreach Metrics</h3>
    <table>
      <tr><td>Contacts Emailed</td><td><strong>{funnel['contacts_email_sent']:,}</strong></td></tr>
      <tr><td>Replied</td><td><strong>{funnel['contacts_replied']:,}</strong></td></tr>
      <tr><td>Reply Rate</td><td><strong>{funnel['reply_rate']}%</strong></td></tr>
      <tr><td>Meeting Booked</td><td><strong>{funnel['contacts_meeting_booked']:,}</strong></td></tr>
      <tr><td>Opportunity Created</td><td><strong>{funnel['contacts_responded']:,}</strong></td></tr>
    </table>
  </div>
  <div class="card">
    <h3>Meeting Breakdown</h3>
    <table>
      <tr><td>Total Meetings</td><td><strong>{funnel['meetings_total']:,}</strong></td></tr>
      <tr><td>Held (not no-show)</td><td><strong>{funnel['meetings_held']:,}</strong></td></tr>
      <tr><td>Positive Outcome</td><td><strong>{funnel['meetings_positive']:,}</strong></td></tr>
      <tr><td>No-Show</td><td><strong>{funnel['meetings_no_show']:,}</strong></td></tr>
      <tr><td>Negative</td><td><strong>{funnel['meetings_negative']:,}</strong></td></tr>
    </table>
  </div>
  <div class="card">
    <h3>Loss Analysis</h3>
    <table>
      <tr><td>Not Interested</td><td><strong style="color:#ef4444">{funnel['not_interested_count']:,}</strong></td></tr>
      <tr><td>Wrong Contact</td><td><strong style="color:#f59e0b">{funnel['wrong_contact_count']:,}</strong></td></tr>
      <tr><td>No Response</td><td><strong>{funnel['outcome_counts'].get('No Response', 0):,}</strong></td></tr>
      <tr><td>Stale Deals</td><td><strong style="color:#f59e0b">{funnel['stale_opps']:,}</strong></td></tr>
      <tr><td>Closed Lost</td><td><strong style="color:#ef4444">{funnel['opps_closed_lost']:,}</strong></td></tr>
    </table>
  </div>
</div>

<!-- Opportunity pipeline -->
<div class="section-title">💼 Opportunity Pipeline</div>
<div class="grid-3">
  <div class="card">
    <h3>Pipeline Stages</h3>
    <table>"""

    for stage in [OPP_STAGE_DISCOVERY, OPP_STAGE_PROPOSAL, OPP_STAGE_NEGOTIATION,
                  OPP_STAGE_CLOSED_WON, OPP_STAGE_CLOSED_LOST]:
        cnt = funnel["opps_by_stage"].get(stage, 0)
        color = "#22c55e" if stage == OPP_STAGE_CLOSED_WON else "#ef4444" if stage == OPP_STAGE_CLOSED_LOST else "#e2e8f0"
        html += f"<tr><td>{stage}</td><td><strong style='color:{color}'>{cnt}</strong></td></tr>"

    html += f"""
    </table>
  </div>
  <div class="card">
    <h3>Deal Health</h3>
    <table>"""

    for health_label, cnt in funnel["health_counts"].items():
        html += f"<tr><td>{health_label}</td><td><strong>{cnt}</strong></td></tr>"

    html += f"""
    </table>
  </div>
  <div class="card kpi">
    <h3>Pipeline Value</h3>
    <div class="value" style="font-size:1.8rem">{funnel['pipeline_value']:,.0f}</div>
    <div class="sub">Active pipeline (SAR/USD)</div>
    <div class="label" style="margin-top:16px">Won Value</div>
    <div class="value good" style="font-size:1.4rem">{funnel['won_value']:,.0f}</div>
  </div>
</div>

</div><!-- /main -->

<script>
// Outcome donut chart
new Chart(document.getElementById('outcomeChart'), {{
  type: 'doughnut',
  data: {{
    labels: {json.dumps(outcome_labels)},
    datasets: [{{
      data: {json.dumps(outcome_values)},
      backgroundColor: ['#22c55e','#3b82f6','#f59e0b','#94a3b8','#ef4444','#f97316'],
      borderWidth: 2,
      borderColor: '#1e293b',
    }}]
  }},
  options: {{
    responsive: true, maintainAspectRatio: false,
    plugins: {{
      legend: {{ position: 'right', labels: {{ color: '#94a3b8', font: {{ size: 11 }} }} }}
    }}
  }}
}});

// Company stage bar chart
new Chart(document.getElementById('stageChart'), {{
  type: 'bar',
  data: {{
    labels: {json.dumps(stage_labels)},
    datasets: [{{
      label: 'Companies',
      data: {json.dumps(stage_values)},
      backgroundColor: '#f57c1e',
      borderRadius: 4,
    }}]
  }},
  options: {{
    responsive: true, maintainAspectRatio: false,
    plugins: {{ legend: {{ display: false }} }},
    scales: {{
      x: {{ ticks: {{ color: '#64748b', font: {{ size: 10 }} }}, grid: {{ color: '#1e293b' }} }},
      y: {{ ticks: {{ color: '#64748b' }}, grid: {{ color: '#334155' }} }},
    }}
  }}
}});
</script>
</body>
</html>"""

    return html


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="AI Sales OS — Conversion Dashboard v1.0")
    parser.add_argument("--days",     type=int, default=None, help="Limit to last N days (default: all time)")
    parser.add_argument("--dry-run",  action="store_true",    help="Compute but do not write files")
    parser.add_argument("--no-html",  action="store_true",    help="Skip HTML generation")
    args = parser.parse_args()

    logger.info("=" * 70)
    logger.info(f"CONVERSION DASHBOARD v1.0 | Dry Run: {args.dry_run} | Days: {args.days or 'all'}")
    logger.info("=" * 70)

    start = time.time()
    now   = datetime.now(timezone.utc)

    # 1. Fetch all data
    task_pages     = fetch_tasks(args.days)
    meeting_pages  = fetch_meetings(args.days)
    opp_pages      = fetch_opportunities()
    contact_pages  = fetch_contacts_with_outreach()
    company_pages  = fetch_companies()

    # 2. Parse
    tasks     = [parse_task(p)         for p in task_pages]
    meetings  = [parse_meeting_v2(p)   for p in meeting_pages]
    opps      = [parse_opportunity(p)  for p in opp_pages]
    contacts  = [parse_contact(p)      for p in contact_pages]
    companies = [parse_company(p)      for p in company_pages]

    logger.info(f"Parsed: {len(tasks)} tasks | {len(meetings)} meetings | {len(opps)} opps | "
                f"{len(contacts)} contacts | {len(companies)} companies")

    # 3. Compute funnel
    funnel = compute_funnel(tasks, meetings, opps, contacts, companies, args.days, now)

    # 4. Build derived outputs
    owner_table = build_owner_table(funnel)
    bottleneck  = identify_bottleneck(funnel)

    elapsed = time.time() - start

    # 5. Print report
    print_report(funnel, owner_table, bottleneck, args.days, elapsed)

    if args.dry_run:
        logger.info("Dry run — skipping file writes")
        return

    # 6. Save stats JSON
    warnings = funnel.get("warnings", [])
    stats_out = {
        "generated_at":    now.isoformat(),
        "window_days":     args.days,
        "elapsed_seconds": round(elapsed, 1),
        # ── Flat health_summary for health_check.py integration ──────────
        "health_summary": {
            "tasks_created":          funnel["tasks_created"],
            "tasks_completed":        funnel["tasks_completed"],
            "task_completion_rate":   funnel["task_completion_rate"],
            "outcome_capture_rate":   funnel["outcome_capture_rate"],
            "positive_outcomes":      funnel["positive_outcomes"],
            "meetings_total":         funnel["meetings_total"],
            "opps_total":             funnel["opps_total"],
            "opps_active":            funnel["opps_active"],
            "closed_won":             funnel["opps_closed_won"],
            "pipeline_value":         funnel["pipeline_value"],
            "stale_opps":             funnel["stale_opps"],
            "warnings_count":         len(warnings),
            "critical_warnings":      [w for w in warnings if "Low" in w or "empty" in w],
            "bottleneck":             bottleneck[0],
        },
        "funnel":          funnel,
        "owner_table":     owner_table,
        "bottleneck":      {"label": bottleneck[0], "action": bottleneck[1]},
    }
    try:
        with open(STATS_FILE, "w", encoding="utf-8") as f:
            json.dump(stats_out, f, ensure_ascii=False, indent=2)
        logger.info(f"Stats written: {STATS_FILE}")
    except Exception as e:
        logger.error(f"Could not write stats: {e}")

    # 7. Generate HTML
    if not args.no_html:
        try:
            html = generate_html(funnel, owner_table, bottleneck, args.days)
            os.makedirs(os.path.dirname(HTML_OUTPUT), exist_ok=True)
            with open(HTML_OUTPUT, "w", encoding="utf-8") as f:
                f.write(html)
            logger.info(f"HTML written: {HTML_OUTPUT}")
        except Exception as e:
            logger.error(f"Could not write HTML: {e}")

    logger.info(f"Total runtime: {elapsed:.1f}s")


if __name__ == "__main__":
    main()
