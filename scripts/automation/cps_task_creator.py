#!/usr/bin/env python3
"""CPS-driven task creator for auto_tasks.py refactor.

Contains:
  - fetch_actionable_contacts()
  - get_rule() (legacy fallback)
  - get_cps_rule()
  - select_contact_channel() (Rules 1 & 2)
  - _is_orchestration_blocked()
  - group_contacts_by_company()
  - preload_company_owners()
  - preload_company_ai_fields()
  - preload_company_cps()
  - fetch_company_primary_owner()
  - fetch_opened_no_reply_contacts()
  - mark_overdue_tasks()
"""

import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))

import os
import sys
import json
import logging
import time
import argparse
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Set, Tuple
from collections import defaultdict
from dotenv import load_dotenv

load_dotenv()

sys.path.insert(0, os.path.dirname(__file__))
from core.notion_helpers import (
    NOTION_DATABASE_ID_CONTACTS,
    NOTION_DATABASE_ID_COMPANIES,
    update_page,
    rate_limiter,
    notion_request,
    NOTION_BASE_URL,
)
from core.constants import (
    FIELD_LEAD_SCORE, FIELD_LEAD_TIER, FIELD_ACTION_READY,
    FIELD_DO_NOT_CALL, FIELD_OUTREACH_STATUS, FIELD_SENIORITY,
    FIELD_COUNTRY, FIELD_FULL_NAME, FIELD_APOLLO_CONTACT_ID,
    FIELD_CONTACT_OWNER,
    FIELD_EMAIL, FIELD_WORK_PHONE, FIELD_MOBILE_PHONE, FIELD_HOME_PHONE,
    FIELD_CORPORATE_PHONE, FIELD_OTHER_PHONE,
    FIELD_EMAIL_OPENED, FIELD_EMAIL_OPEN_COUNT, FIELD_REPLIED,
    FIELD_TASK_TITLE, FIELD_TASK_PRIORITY, FIELD_TASK_STATUS,
    FIELD_TASK_DUE_DATE, FIELD_TASK_TYPE, FIELD_TASK_CONTACT,
    FIELD_TASK_COMPANY, FIELD_TASK_CONTEXT, FIELD_TASK_DESCRIPTION,
    FIELD_TASK_EXPECTED_OUTCOME, FIELD_TASK_AUTO_CREATED,
    FIELD_TASK_AUTOMATION_TYPE, FIELD_TASK_TRIGGER_RULE,
    FIELD_TASK_OWNER, FIELD_OWNER_SOURCE, FIELD_COMPANY_STAGE_AT_CREATION,
    FIELD_PRIMARY_COMPANY_OWNER,
    TIER_HOT, TIER_WARM, TIER_COLD,
    SCORE_HOT, SCORE_WARM,
    OUTREACH_BLOCKED,
    FIELD_AI_ACTION_TYPE, FIELD_AI_PRIORITY, FIELD_AI_URGENCY,
    FIELD_AI_SIGNAL, FIELD_AI_PAIN_SUMMARY, FIELD_AI_TARGET_ROLE,
    FIELD_AI_CALL_HOOK,
    AI_ACTION_CALL, AI_ACTION_EMAIL, AI_ACTION_SEQUENCE, AI_ACTION_NONE,
    AI_PRIORITY_P1, AI_PRIORITY_P2, AI_PRIORITY_P3,
    FIELD_AI_CLOSE_PROBABILITY, FIELD_AI_NEXT_ACTION, FIELD_AI_REPLY_STATUS,
    FIELD_COMPANY_PRIORITY_SCORE, FIELD_PRIORITY_TIER, FIELD_BEST_CONTACT,
    FIELD_NEXT_ACTION as CPS_FIELD_NEXT_ACTION, FIELD_PRIORITY_REASON,
    FIELD_ACTION_OWNER, FIELD_ACTION_SLA,
    PRIORITY_P1, PRIORITY_P2, PRIORITY_P3,
    CPS_TIER_P1, CPS_TIER_P2,
    FIELD_ROUTING_AUTHORITY, FIELD_PRIMARY_PIPELINE, FIELD_EXECUTION_MODE,
    FIELD_PREFERRED_CHANNEL, FIELD_CONFLICT_STATUS,
    ROUTING_AUTH_APOLLO_AUTO, ROUTING_AUTH_CONFLICT_HOLD,
    PRIMARY_PIPELINE_APOLLO,
    EXEC_MODE_PAUSED, EXEC_MODE_MANUAL,
    CHANNEL_EMAIL, CHANNEL_WHATSAPP, CHANNEL_PHONE,
    CONFLICT_STATUS_MULTI_SRC, CONFLICT_STATUS_UNDER_REVIEW,
    FIELD_LAST_OPENED_AT, FIELD_CLICK_SIGNAL, FIELD_LAST_CLICKED_AT,
    FIELD_CLICK_TARGET,
    FIELD_OPEN_INTENT_TIER, FIELD_OPEN_INTENT_SCORE,
    FIELD_SILENT_INTEREST, FIELD_MULTI_OPEN_TRIGGERED,
    FIELD_RECOMMENDED_NEXT_CHANNEL,
    OPEN_INTENT_TIER_L0, OPEN_INTENT_TIER_L1, OPEN_INTENT_TIER_L2,
    OPEN_INTENT_TIER_L3, OPEN_INTENT_TIER_L4,
    CHANNEL_CALL, CHANNEL_LINKEDIN,
)
from task_types import (
    CPS_RULES, LEGACY_RULES,
    SAUDI_COUNTRY_VALUES, WHATSAPP_FOLLOWUP_RULE,
    SCORE_CHANNEL_OVERRIDE_THRESHOLD,
)

AI_PRIORITY_TO_TASK_PRIORITY = {
    AI_PRIORITY_P1: "Critical",
    AI_PRIORITY_P2: "High",
    AI_PRIORITY_P3: "Medium",
}
NOTION_DATABASE_ID_TASKS = os.getenv("NOTION_DATABASE_ID_TASKS")

# ─── Logging ─────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(os.path.dirname(os.path.abspath(__file__)), "auto_tasks.log"), encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)

# ─── Legacy score-based rules (fallback when CPS not computed) ─────────────
def get_rule(score: float) -> Optional[Dict]:
    """Legacy fallback: score-based rule matching."""
    for rule in LEGACY_RULES:
        if score >= rule["min_score"]:
            return rule
    return None

# ─── Channel Override Constants (Rules 1 & 2) ────────────────────────────────

def select_contact_channel(contact: Dict) -> Optional[str]:
    """
    Rules 1 & 2: Determine channel override from contact attributes.

    Rule 1: Saudi + has_phone + score ≥ 70 → CHANNEL_PHONE (Call + WhatsApp first)
    Rule 2: No phone + has_email → CHANNEL_EMAIL (email sequence only)

    Returns CHANNEL_PHONE, CHANNEL_EMAIL, or None (no override — keep CPS default).
    """
    country = (contact.get("country") or "").strip()
    has_phone = contact.get("has_phone", False)
    has_email = contact.get("has_email", False)
    score = contact.get("score", 0) or 0

    # Rule 1: Saudi + phone + score ≥ 70 → escalate to WhatsApp/Call
    is_saudi = (
        country in SAUDI_COUNTRY_VALUES
        or "saudi" in country.lower()
        or country.upper() in ("SA", "KSA")
    )
    if is_saudi and has_phone and score >= SCORE_CHANNEL_OVERRIDE_THRESHOLD:
        return CHANNEL_PHONE

    # Rule 2: No phone + has email → email-only outreach
    if not has_phone and has_email:
        return CHANNEL_EMAIL

    return None  # No override — use CPS default

def get_cps_rule(priority_tier: str, ai_action_type: str) -> Optional[Dict]:
    """CPS-driven rule selection: Priority Tier + AI Action Type → task rule."""
    tier_rules = CPS_RULES.get(priority_tier)
    if not tier_rules:
        return None  # P3 or unknown → no task
    # Use AI Action Type variant if available, otherwise default
    variant = ai_action_type if ai_action_type in tier_rules else "default"
    return tier_rules[variant]

# ─── Pipeline Orchestration Guard (v1.0) ─────────────────────────────────────

def _is_orchestration_blocked(info: Dict) -> Tuple[bool, str]:
    """
    Return (blocked: bool, reason: str) based on Pipeline Orchestration fields.

    Rules (in priority order):
        1. Execution Mode = Paused → BLOCK (DNC / conflict hold)
        2. Execution Mode = Manual-Only → BLOCK (human-only, no automation)
        3. Routing Authority = Conflict-Hold → BLOCK (cross-pipeline conflict)
        4. Primary Pipeline is set but NOT Apollo → BLOCK (wrong engine for this record)
          Exception: if Primary Pipeline is empty (orchestrator not yet run), ALLOW
          so we don't break the pipeline for un-orchestrated records.
        5. Preferred Channel = WhatsApp → BLOCK (not an email-sequence contact)
          Exception: if channel is empty, ALLOW.
    """
    exec_mode       = info.get("execution_mode", "")
    routing_auth    = info.get("routing_authority", "")
    primary_pipeline = info.get("primary_pipeline", "")
    preferred_channel = info.get("preferred_channel", "")
    conflict_status  = info.get("conflict_status", "")

    # Block 1: explicitly paused
    if exec_mode == EXEC_MODE_PAUSED:
        return True, f"Execution Mode={exec_mode}"

    # Block 2: manual-only
    if exec_mode == EXEC_MODE_MANUAL:
        return True, f"Execution Mode={exec_mode} (manual-only pipeline)"

    # Block 3: conflict hold
    if routing_auth == ROUTING_AUTH_CONFLICT_HOLD:
        return True, f"Routing Authority={routing_auth} (conflict pending review)"

    # Block 4: non-Apollo primary pipeline (once tagged)
    if primary_pipeline and primary_pipeline != PRIMARY_PIPELINE_APOLLO:
        return True, f"Primary Pipeline={primary_pipeline} (not Apollo — wrong engine)"

    # Block 5: WhatsApp-preferred contacts (EO / Contractors)
    if preferred_channel == CHANNEL_WHATSAPP:
        return True, f"Preferred Channel={preferred_channel} (use channel_router instead)"

    return False, ""

# ─── Fetch Action Ready Contacts ─────────────────────────────────────────────

def fetch_actionable_contacts() -> List[Dict]:
    """Fetch ALL contacts where Action Ready = True, sorted by Lead Score descending."""
    results = []
    cursor = None

    while True:
        body = {
            "page_size": 100,
            "filter": {
                "and": [
                    {"property": FIELD_ACTION_READY, "checkbox": {"equals": True}},
                    {"property": FIELD_LEAD_SCORE, "number": {"greater_than_or_equal_to": SCORE_WARM}},
                ]
            },
            "sorts": [{"property": FIELD_LEAD_SCORE, "direction": "descending"}],
        }
        if cursor:
            body["start_cursor"] = cursor

        rate_limiter.wait()
        try:
            resp = notion_request("POST", f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_CONTACTS}/query", json=body)
            data = resp.json()
        except Exception as e:
            logger.error(f"Error fetching contacts: {e}")
            break

        results.extend(data.get("results", []))

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info(f"Found {len(results)} Action Ready contacts")
    return results

# ─── Get Companies With Open Tasks (Company-Level Dedup) ─────────────────────

def get_companies_with_open_tasks() -> Dict[str, Set[str]]:
    """Return mapping of Company page ID → set of open Task Types.

    v2.0: Dedupicates at the COMPANY level, not contact level.
    A company that already has an open "Follow-up" task won't get another one.
    """
    if not NOTION_DATABASE_ID_TASKS:
        logger.warning("NOTION_DATABASE_ID_TASKS not set — skipping duplicate check")
        return {}

    # { company_page_id: set(task_type_1, task_type_2, ...) }
    company_tasks: Dict[str, Set[str]] = defaultdict(set)
    cursor = None

    while True:
        body = {
            "page_size": 100,
            "filter": {
                "property": FIELD_TASK_STATUS,
                "status": {"does_not_equal": "Completed"},
            },
        }
        if cursor:
            body["start_cursor"] = cursor

        rate_limiter.wait()
        try:
            resp = notion_request("POST", f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_TASKS}/query", json=body)
            data = resp.json()
        except Exception as e:
            logger.error(f"Error fetching tasks: {e}")
            break

        for page in data.get("results", []):
            props = page.get("properties", {})

            # Get company relation
            company_rel = props.get(FIELD_TASK_COMPANY, {}).get("relation", [])
            for rel in company_rel:
                cid = rel.get("id")
                if cid:
                    # Get task type
                    task_type_sel = props.get(FIELD_TASK_TYPE, {}).get("select")
                    task_type = task_type_sel.get("name", "Unknown") if task_type_sel else "Unknown"
                    company_tasks[cid].add(task_type)

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    total_companies = len(company_tasks)
    logger.info(f"Found {total_companies} companies with open tasks (will skip)")
    return dict(company_tasks)

# ─── Extract Contact Fields ──────────────────────────────────────────────────

def extract_contact_info(page: Dict) -> Dict:
    """Extract relevant fields from a Notion contact page."""
    props = page.get("properties", {})

    def get_title(p):
        items = props.get(p, {}).get("title", [])
        return items[0]["text"]["content"] if items else ""

    def get_text(p):
        items = props.get(p, {}).get("rich_text", [])
        return items[0]["text"]["content"] if items else ""

    def get_select(p):
        sel = props.get(p, {}).get("select")
        return sel.get("name") if sel else ""

    def get_number(p):
        return props.get(p, {}).get("number", 0) or 0

    def get_checkbox(p):
        return props.get(p, {}).get("checkbox", False)

    def get_relation_ids(p):
        return [r["id"] for r in props.get(p, {}).get("relation", []) if r.get("id")]

    def get_phone(p):
        """Notion phone_number field type → string."""
        return props.get(p, {}).get("phone_number") or ""

    def get_email_field(p):
        """Notion email field type → string."""
        return props.get(p, {}).get("email") or ""

    # Phone availability: any populated phone field = has_phone (Rule 1)
    has_phone = bool(
        get_phone(FIELD_WORK_PHONE) or get_phone(FIELD_MOBILE_PHONE) or
        get_phone(FIELD_HOME_PHONE) or get_phone(FIELD_CORPORATE_PHONE) or
        get_phone(FIELD_OTHER_PHONE)
    )
    # Email availability (Rule 2)
    has_email = bool(get_email_field(FIELD_EMAIL))

    return {
        "page_id": page["id"],
        "name": get_title(FIELD_FULL_NAME),
        "score": get_number(FIELD_LEAD_SCORE),
        "tier": get_select(FIELD_LEAD_TIER),
        "seniority": get_select(FIELD_SENIORITY),
        "country": get_text(FIELD_COUNTRY) if props.get(FIELD_COUNTRY, {}).get("type") == "rich_text" else get_select(FIELD_COUNTRY),
        "outreach_status": get_select(FIELD_OUTREACH_STATUS),
        "dnc": get_checkbox(FIELD_DO_NOT_CALL),
        "company_ids": get_relation_ids("Company"),
        "company_name": get_text("Company Name for Emails"),
        "contact_owner": get_text(FIELD_CONTACT_OWNER),
        # Channel routing fields (Rules 1 & 2)
        "has_phone": has_phone,
        "has_email": has_email,
        # Engagement signals (Rule 3 — opened-no-reply detection)
        "email_opened": get_checkbox(FIELD_EMAIL_OPENED),
        "email_open_count": get_number(FIELD_EMAIL_OPEN_COUNT),
        "replied": get_checkbox(FIELD_REPLIED),
        # Reply Intelligence fields (P1-C: downstream inputs)
        "ai_close_probability": get_number(FIELD_AI_CLOSE_PROBABILITY),
        "ai_next_action": get_select(FIELD_AI_NEXT_ACTION),
        "ai_reply_status": get_select(FIELD_AI_REPLY_STATUS),
        # Pipeline Orchestration fields (v1.0 — may be empty before first orchestrator run)
        "routing_authority": get_select(FIELD_ROUTING_AUTHORITY),
        "primary_pipeline":  get_select(FIELD_PRIMARY_PIPELINE),
        "execution_mode":    get_select(FIELD_EXECUTION_MODE),
        "preferred_channel": get_select(FIELD_PREFERRED_CHANNEL),
        "conflict_status":   get_select(FIELD_CONFLICT_STATUS),
        # V12 Open Intent signals (v4.0 — Day 3 Signal Hierarchy)
        "open_intent_tier":         get_select(FIELD_OPEN_INTENT_TIER),
        "open_intent_score":        get_number(FIELD_OPEN_INTENT_SCORE),
        "silent_interest":          get_checkbox(FIELD_SILENT_INTEREST),
        "multi_open_triggered":     get_checkbox(FIELD_MULTI_OPEN_TRIGGERED),
        "recommended_next_channel": get_select(FIELD_RECOMMENDED_NEXT_CHANNEL),
        "last_opened_at":           (props.get(FIELD_LAST_OPENED_AT, {}).get("date") or {}).get("start", "") if props.get(FIELD_LAST_OPENED_AT) else "",
    }

# ─── Group Contacts by Company ─────────────────────────────────────────────────

def group_contacts_by_company(contacts_info: List[Dict]) -> Dict[str, List[Dict]]:
    """Group contacts by their Company page ID.

    v2.0: This is the core of company-centric task creation.
    Returns: { company_page_id: [contact_info_1, contact_info_2, ...] }
    Contacts without a company are grouped under "NO_COMPANY".
    Each group is sorted by score descending (highest first).
    """
    groups: Dict[str, List[Dict]] = defaultdict(list)

    for info in contacts_info:
        company_id = info["company_ids"][0] if info["company_ids"] else "NO_COMPANY"
        groups[company_id].append(info)

    # Sort each group by score descending
    for company_id in groups:
        groups[company_id].sort(key=lambda x: x["score"], reverse=True)

    return dict(groups)

# ─── Preload Company Owners (FIX L-01: eliminates N+1 API calls) ────────

def preload_company_owners(company_ids: Set[str]) -> Dict[str, Optional[str]]:
    """Preload Primary Company Owner for all relevant companies in ONE query pass.

    FIX L-01: Previously this was called per-company (N+1 pattern).
    Now we query the Companies DB once and build a lookup dict.

    Returns: { company_page_id: owner_name_or_None }
    """
    if not NOTION_DATABASE_ID_COMPANIES:
        logger.warning("NOTION_DATABASE_ID_COMPANIES not set — cannot preload owners")
        return {}

    owner_map: Dict[str, Optional[str]] = {}
    cursor = None
    loaded = 0

    logger.info("Preloading company owners from Notion Companies DB...")

    while True:
        body = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor

        rate_limiter.wait()
        try:
            resp = notion_request(
                "POST",
                f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_COMPANIES}/query",
                json=body,
            )
            data = resp.json()
        except Exception as e:
            logger.error(f"Error preloading company owners: {e}")
            break

        for page in data.get("results", []):
            page_id = page["id"]
            props = page.get("properties", {})
            owner_sel = props.get(FIELD_PRIMARY_COMPANY_OWNER, {}).get("select")
            owner_map[page_id] = owner_sel.get("name") if owner_sel else None
            loaded += 1

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info(f"  Preloaded {loaded} company owner records")
    return owner_map

def preload_company_ai_fields(company_ids: Set[str]) -> Dict[str, Dict]:
    """Preload parsed AI Sales Actions fields for all relevant companies.

    Returns { company_page_id: {
        "ai_action_type": str,   # Call/Email/Sequence/None/""
        "ai_priority":    str,   # P1/P2/P3/""
        "ai_urgency":     str,
        "ai_signal":      str,
        "ai_pain":        str,
        "ai_target_role": str,
        "ai_call_hook":   str,
    } }

    Only includes companies that have at least one AI field populated.
    Bulk-queries the Companies DB once. Safe to call with an empty set.
    """
    ai_map: Dict[str, Dict] = {}
    if not company_ids or not NOTION_DATABASE_ID_COMPANIES:
        return ai_map

    def _select_val(props: Dict, field: str) -> str:
        sel = props.get(field, {}).get("select")
        return sel.get("name") if sel else ""

    def _rt_val(props: Dict, field: str) -> str:
        rt = props.get(field, {}).get("rich_text") or []
        return "".join(seg.get("plain_text", "") for seg in rt).strip()

    cursor = None
    loaded = 0
    logger.info("Preloading AI Sales Actions fields from Companies DB...")

    while True:
        body = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor
        rate_limiter.wait()
        try:
            resp = notion_request(
                "POST",
                f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_COMPANIES}/query",
                json=body,
            )
            data = resp.json()
        except Exception as e:
            logger.error(f"Error preloading AI fields: {e}")
            break

        for page in data.get("results", []):
            pid = page["id"]
            if pid not in company_ids:
                continue
            props = page.get("properties", {})
            entry = {
                "ai_action_type": _select_val(props, FIELD_AI_ACTION_TYPE),
                "ai_priority":    _select_val(props, FIELD_AI_PRIORITY),
                "ai_urgency":     _select_val(props, FIELD_AI_URGENCY),
                "ai_signal":      _rt_val(props, FIELD_AI_SIGNAL),
                "ai_pain":        _rt_val(props, FIELD_AI_PAIN_SUMMARY),
                "ai_target_role": _rt_val(props, FIELD_AI_TARGET_ROLE),
                "ai_call_hook":   _rt_val(props, FIELD_AI_CALL_HOOK),
            }
            # Only keep if at least one field is populated
            if any(entry.values()):
                ai_map[pid] = entry
                loaded += 1

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info(f"  Preloaded AI fields for {loaded} companies")
    return ai_map

def preload_company_cps(company_ids: Set[str]) -> Dict[str, Dict]:
    """Preload CPS fields for all relevant companies.

    Returns { company_page_id: {
        "cps": float,
        "priority_tier": str (P1/P2/P3/""),
        "best_contact": str,
        "next_action": str,
        "priority_reason": str,
        "action_owner": str,
        "action_sla": str,
    } }
    """
    cps_map: Dict[str, Dict] = {}
    if not company_ids or not NOTION_DATABASE_ID_COMPANIES:
        return cps_map

    def _select_val(props: Dict, field: str) -> str:
        sel = props.get(field, {}).get("select")
        return sel.get("name") if sel else ""

    def _rt_val(props: Dict, field: str) -> str:
        rt = props.get(field, {}).get("rich_text") or []
        return "".join(seg.get("plain_text", "") for seg in rt).strip()

    def _num_val(props: Dict, field: str) -> float:
        return props.get(field, {}).get("number") or 0.0

    cursor = None
    loaded = 0
    logger.info("Preloading CPS fields from Companies DB...")

    while True:
        body = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor
        rate_limiter.wait()
        try:
            resp = notion_request(
                "POST",
                f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_COMPANIES}/query",
                json=body,
            )
            data = resp.json()
        except Exception as e:
            logger.error(f"Error preloading CPS fields: {e}")
            break

        for page in data.get("results", []):
            pid = page["id"]
            if pid not in company_ids:
                continue
            props = page.get("properties", {})
            tier = _select_val(props, FIELD_PRIORITY_TIER)
            if not tier:
                continue  # CPS not computed yet for this company
            cps_map[pid] = {
                "cps": _num_val(props, FIELD_COMPANY_PRIORITY_SCORE),
                "priority_tier": tier,
                "best_contact": _rt_val(props, FIELD_BEST_CONTACT),
                "next_action": _select_val(props, CPS_FIELD_NEXT_ACTION),
                "priority_reason": _rt_val(props, FIELD_PRIORITY_REASON),
                "action_owner": _select_val(props, FIELD_ACTION_OWNER),
                "action_sla": _select_val(props, FIELD_ACTION_SLA),
            }
            loaded += 1

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info(f"  Preloaded CPS for {loaded} companies")
    return cps_map

def fetch_company_primary_owner(company_page_id: str) -> Optional[str]:
    """Fetch Primary Company Owner from a Company page in Notion.

    NOTE: This is the per-page fallback. Prefer preload_company_owners()
    in batch operations to avoid N+1 API calls.
    """
    if company_page_id == "NO_COMPANY":
        return None

    rate_limiter.wait()
    try:
        resp = notion_request("GET", f"{NOTION_BASE_URL}/pages/{company_page_id}")
        props = resp.json().get("properties", {})
        owner_sel = props.get(FIELD_PRIMARY_COMPANY_OWNER, {}).get("select")
        return owner_sel.get("name") if owner_sel else None
    except Exception as e:
        logger.warning(f"Could not fetch company owner for {company_page_id}: {e}")
        return None

# ─── Fetch Opened-No-Reply Contacts (Rule 3) ─────────────────────────────

def fetch_opened_no_reply_contacts() -> List[Dict]:
    """
    Rule 3: Find contacts who opened an email (Email Open Count ≥ 1) but never replied.
    These are warm prospects who read the message but need a WhatsApp nudge.
    Only returns Action Ready contacts (already scored + not DNC).
    """
    results = []
    cursor = None

    while True:
        body = {
            "page_size": 100,
            "filter": {
                "and": [
                    {"property": FIELD_EMAIL_OPEN_COUNT, "number": {"greater_than_or_equal_to": 1}},
                    {"property": FIELD_REPLIED, "checkbox": {"equals": False}},
                    {"property": FIELD_ACTION_READY, "checkbox": {"equals": True}},
                ]
            },
        }
        if cursor:
            body["start_cursor"] = cursor

        rate_limiter.wait()
        try:
            resp = notion_request(
                "POST",
                f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_CONTACTS}/query",
                json=body,
            )
            data = resp.json()
        except Exception as e:
            logger.error(f"Error fetching opened-no-reply contacts: {e}")
            break

        results.extend(data.get("results", []))

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info(f"Found {len(results)} contacts with opens but no reply (Rule 3)")
    return results

# ─── Mark Overdue Tasks ──────────────────────────────────────────────────────

def mark_overdue_tasks():
    """Find tasks past due date and log them as overdue."""
    if not NOTION_DATABASE_ID_TASKS:
        return

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    cursor = None
    overdue_count = 0

    while True:
        body = {
            "page_size": 100,
            "filter": {
                "and": [
                    {"property": FIELD_TASK_STATUS, "status": {"does_not_equal": "Completed"}},
                    {"property": FIELD_TASK_DUE_DATE, "date": {"before": today}},
                ]
            },
        }
        if cursor:
            body["start_cursor"] = cursor

        rate_limiter.wait()
        try:
            resp = notion_request("POST", f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_TASKS}/query", json=body)
            data = resp.json()
        except Exception as e:
            logger.error(f"Error checking overdue tasks: {e}")
            break

        overdue_count += len(data.get("results", []))

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    if overdue_count > 0:
        logger.warning(f"  {overdue_count} overdue tasks found (past due date, not completed)")
    else:
        logger.info("  No overdue tasks")
