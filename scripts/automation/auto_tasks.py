#!/usr/bin/env python3
"""
AI Sales OS — Action Engine v4.0 (V12 Open Intent Gated)

Creates tasks in Notion at the COMPANY level using CPS Priority Tier,
plus CONTACT-level "Open-Intent" tasks driven by the V12 Signal Hierarchy.

v4.0 Changes (V12 Signal Hierarchy — Day 3, 2026-04-20):
- New Step 7: Open Intent Engine — picks up contacts whose open/click
  engagement has fired Open Intent Tier L2/L3/L4 or Multi-Open Triggered,
  and creates a per-contact task within 2h/4h/24h SLA.
- Channel derives from `Recommended Next Channel` (Call/WhatsApp/Email/LinkedIn)
  so a hot opener routes to the right channel automatically.
- Per-contact dedup with a 72h window — one Open-Intent task per contact
  per 3-day rolling window, regardless of whether other tasks exist.
- All existing v3.0 paths (CPS, Legacy Fallback, Channel Rules 1/2/3) unchanged.

v3.0 Changes (CPS-Driven — retained):
- Task routing driven by Company Priority Score (CPS) Priority Tier
- P1 → Urgent Call / Strategic Email (based on AI Action Type)
- P2 → Follow-up / Scheduled Call (based on AI Action Type)
- P3 → No task created
- AI Call Hook + Priority Reason + CPS included in task description
- Fallback to Lead Score-based rules when CPS not yet computed

Usage:
    python auto_tasks.py                    # create tasks for all eligible companies + open-intent
    python auto_tasks.py --dry-run          # show what would be created without writing
    python auto_tasks.py --limit 20         # limit to first N companies (for testing)
    python auto_tasks.py --mark-overdue     # only check and log overdue tasks
    python auto_tasks.py --skip-open-intent # run v3.0 only (no Step 7)
    python auto_tasks.py --only-open-intent # run Step 7 only (skip CPS + Rule 3)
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
    rate_limiter,
    notion_request,
    NOTION_BASE_URL,
)
from core.constants import (
    FIELD_LEAD_SCORE, FIELD_LEAD_TIER, FIELD_ACTION_READY,
    FIELD_DO_NOT_CALL, FIELD_OUTREACH_STATUS, FIELD_SENIORITY,
    FIELD_COUNTRY, FIELD_FULL_NAME, FIELD_APOLLO_CONTACT_ID,
    FIELD_CONTACT_OWNER,
    # Phone + email fields (Rules 1 & 2 — channel selection)
    FIELD_EMAIL, FIELD_WORK_PHONE, FIELD_MOBILE_PHONE, FIELD_HOME_PHONE,
    FIELD_CORPORATE_PHONE, FIELD_OTHER_PHONE,
    # Engagement signals (Rule 3 — opened-no-reply detection)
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
    SLA_HOT_HOURS, SLA_WARM_HIGH_HOURS, SLA_WARM_HOURS,
    OUTREACH_BLOCKED,
    # AI Sales Actions (Apollo-driven overrides)
    FIELD_AI_ACTION_TYPE, FIELD_AI_PRIORITY, FIELD_AI_URGENCY,
    FIELD_AI_SIGNAL, FIELD_AI_PAIN_SUMMARY, FIELD_AI_TARGET_ROLE,
    FIELD_AI_CALL_HOOK,
    AI_ACTION_CALL, AI_ACTION_EMAIL, AI_ACTION_SEQUENCE, AI_ACTION_NONE,
    AI_PRIORITY_P1, AI_PRIORITY_P2, AI_PRIORITY_P3,
    # Reply Intelligence downstream inputs (P1-C patch)
    FIELD_AI_CLOSE_PROBABILITY, FIELD_AI_NEXT_ACTION, FIELD_AI_REPLY_STATUS,
    # CPS Decision Layer fields (v3.0)
    FIELD_COMPANY_PRIORITY_SCORE, FIELD_PRIORITY_TIER, FIELD_BEST_CONTACT,
    FIELD_NEXT_ACTION as CPS_FIELD_NEXT_ACTION, FIELD_PRIORITY_REASON,
    FIELD_ACTION_OWNER, FIELD_ACTION_SLA,
    PRIORITY_P1, PRIORITY_P2, PRIORITY_P3,
    CPS_TIER_P1, CPS_TIER_P2,
    # Pipeline Orchestration guards (v1.0)
    FIELD_ROUTING_AUTHORITY, FIELD_PRIMARY_PIPELINE, FIELD_EXECUTION_MODE,
    FIELD_PREFERRED_CHANNEL, FIELD_CONFLICT_STATUS,
    ROUTING_AUTH_APOLLO_AUTO, ROUTING_AUTH_CONFLICT_HOLD,
    PRIMARY_PIPELINE_APOLLO,
    EXEC_MODE_PAUSED, EXEC_MODE_MANUAL,
    CHANNEL_EMAIL, CHANNEL_WHATSAPP, CHANNEL_PHONE,
    CONFLICT_STATUS_MULTI_SRC, CONFLICT_STATUS_UNDER_REVIEW,
    # V12 Signal Hierarchy — Open-to-Action Engine (v4.0)
    FIELD_LAST_OPENED_AT, FIELD_CLICK_SIGNAL, FIELD_LAST_CLICKED_AT,
    FIELD_CLICK_TARGET,
    FIELD_OPEN_INTENT_TIER, FIELD_OPEN_INTENT_SCORE,
    FIELD_SILENT_INTEREST, FIELD_MULTI_OPEN_TRIGGERED,
    FIELD_RECOMMENDED_NEXT_CHANNEL,
    OPEN_INTENT_TIER_L0, OPEN_INTENT_TIER_L1, OPEN_INTENT_TIER_L2,
    OPEN_INTENT_TIER_L3, OPEN_INTENT_TIER_L4,
    CHANNEL_CALL, CHANNEL_LINKEDIN,
)

# ── AI Priority → Task Priority map ──
AI_PRIORITY_TO_TASK_PRIORITY = {
    AI_PRIORITY_P1: "Critical",
    AI_PRIORITY_P2: "High",
    AI_PRIORITY_P3: "Medium",
}

# ─── Config ──────────────────────────────────────────────────────────────────

NOTION_DATABASE_ID_TASKS = os.getenv("NOTION_DATABASE_ID_TASKS")
NOTION_DATABASE_ID_COMPANIES = os.getenv("NOTION_DATABASE_ID_COMPANIES")
MAX_WORKERS = 3

# ─── Logging ─────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(os.path.dirname(os.path.abspath(__file__)), "auto_tasks.log"), encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)

# ─── Priority Rules ──────────────────────────────────────────────────────────

# ── CPS-Driven Priority Rules (v3.0) ──
# P1 has two variants: Call (default) and Strategic Email (when AI Action Type = Email)
# P2 has two variants: Follow-up (default) and Scheduled Call (when AI Action Type = Call)
CPS_RULES = {
    PRIORITY_P1: {
        "default": {
            "tier": PRIORITY_P1,
            "priority": "Critical",
            "task_type": "Urgent Call",
            "action": "CALL",
            "channel": "Phone",
            "sla_hours": SLA_HOT_HOURS,
            "title_template": "🔥 P1 CALL: {company} — {name}",
            "expected_outcome": "Schedule a meeting or demo within 24 hours",
        },
        "Email": {
            "tier": PRIORITY_P1,
            "priority": "Critical",
            "task_type": "Strategic Email",
            "action": "EMAIL",
            "channel": "Email",
            "sla_hours": SLA_HOT_HOURS,
            "title_template": "🔥 P1 STRATEGIC EMAIL: {company} — {name}",
            "expected_outcome": "Send strategic email — aim for reply within 24 hours",
        },
    },
    PRIORITY_P2: {
        "default": {
            "tier": PRIORITY_P2,
            "priority": "High",
            "task_type": "Follow-up",
            "action": "FOLLOW-UP",
            "channel": "Email",
            "sla_hours": SLA_WARM_HIGH_HOURS,
            "title_template": "P2 FOLLOW-UP: {company} — {name}",
            "expected_outcome": "Get a reply or schedule a call within 48 hours",
        },
        "Call": {
            "tier": PRIORITY_P2,
            "priority": "High",
            "task_type": "Scheduled Call",
            "action": "CALL",
            "channel": "Phone",
            "sla_hours": SLA_WARM_HIGH_HOURS,
            "title_template": "📞 P2 CALL: {company} — {name}",
            "expected_outcome": "Call contact — schedule meeting within 48 hours",
        },
    },
}

# Legacy score-based rules (fallback when CPS not computed)
LEGACY_RULES = [
    {
        "tier": TIER_HOT,
        "min_score": SCORE_HOT,
        "priority": "Critical",
        "task_type": "Urgent Call",
        "action": "CALL",
        "channel": "Phone",
        "sla_hours": SLA_HOT_HOURS,
        "title_template": "🔥 URGENT CALL: {company} — {name}",
        "expected_outcome": "Schedule a meeting or demo within 24 hours",
    },
    {
        "tier": TIER_WARM,
        "min_score": SCORE_WARM,
        "priority": "High",
        "task_type": "Follow-up",
        "action": "FOLLOW-UP",
        "channel": "Email",
        "sla_hours": SLA_WARM_HIGH_HOURS,
        "title_template": "FOLLOW-UP: {company} — {name}",
        "expected_outcome": "Get a reply or schedule a call within 48 hours",
    },
]


def get_rule(score: float) -> Optional[Dict]:
    """Legacy fallback: score-based rule matching."""
    for rule in LEGACY_RULES:
        if score >= rule["min_score"]:
            return rule
    return None


# ─── Channel Override Constants (Rules 1 & 2) ────────────────────────────────

# Rule 1 threshold: Saudi contacts with phone + score ≥ this → Call/WhatsApp first
SCORE_CHANNEL_OVERRIDE_THRESHOLD = 70

# Saudi country values (any match triggers Rule 1)
SAUDI_COUNTRY_VALUES = {"Saudi Arabia", "KSA", "SA", "المملكة العربية السعودية", "المملكة"}

# Rule 3: WhatsApp follow-up task spec for opened-no-reply contacts
WHATSAPP_FOLLOWUP_RULE = {
    "tier": TIER_WARM,
    "priority": "High",
    "task_type": "WhatsApp Follow-up",
    "action": "WHATSAPP",
    "channel": "WhatsApp",
    "sla_hours": 24,
    "title_template": "💬 WA FOLLOW-UP: {company} — {name}",
    "expected_outcome": "Send WhatsApp — contact opened email but hasn't replied",
}

# ─── V12 Open Intent Rules (v4.0 — Signal Hierarchy Day 3) ───────────────────
# Triggered by open_intent_scorer.py outputs. Routes per-contact tasks with
# SLA driven by Open Intent Tier and channel driven by Recommended Next Channel.
#
# Tier → SLA + Priority:
#   L4 (declared / click)     → Critical, 2h
#   L3 (urgent signal)        → Critical, 4h
#   L2 (active interest)      → High,     24h
#   Multi-Open Triggered only → High,     8h  (flag fires at opens>=3 even if tier < L2)
#
# Task Type derives from Recommended Next Channel:
#   Call     → "Open-Intent Call"
#   WhatsApp → "Open-Intent WhatsApp"
#   Email    → "Open-Intent Email"
#   LinkedIn → "Open-Intent LinkedIn"
#   (missing) → "Open-Intent Call" (default)

OPEN_INTENT_SLA = {
    OPEN_INTENT_TIER_L4: 2,
    OPEN_INTENT_TIER_L3: 4,
    OPEN_INTENT_TIER_L2: 24,
    "MULTI_OPEN": 8,   # Multi-Open Triggered but tier < L2
}

OPEN_INTENT_PRIORITY = {
    OPEN_INTENT_TIER_L4: "Critical",
    OPEN_INTENT_TIER_L3: "Critical",
    OPEN_INTENT_TIER_L2: "High",
    "MULTI_OPEN": "High",
}

# Channel → (task_type, action, icon) for Open-Intent tasks
OPEN_INTENT_CHANNEL_MAP = {
    CHANNEL_CALL:     ("Open-Intent Call",     "CALL",     "📞"),
    CHANNEL_WHATSAPP: ("Open-Intent WhatsApp", "WHATSAPP", "💬"),
    CHANNEL_EMAIL:    ("Open-Intent Email",    "EMAIL",    "✉️"),
    CHANNEL_LINKEDIN: ("Open-Intent LinkedIn", "LINKEDIN", "🔗"),
}

# Default channel when Recommended Next Channel is empty
OPEN_INTENT_DEFAULT_CHANNEL = CHANNEL_CALL

# Dedup window — one Open-Intent task per contact per 72 hours
OPEN_INTENT_DEDUP_HOURS = 72

# All task_types that count as "Open-Intent" for dedup purposes
OPEN_INTENT_TASK_TYPES = {spec[0] for spec in OPEN_INTENT_CHANNEL_MAP.values()}


def get_open_intent_rule(tier: str, multi_open_triggered: bool,
                         recommended_channel: str) -> Optional[Dict]:
    """Build an Open-Intent task rule from V12 signal fields.

    Gate: tier ∈ {L2, L3, L4} OR multi_open_triggered=True.
    Returns None if the contact doesn't qualify (L0/L1 and no multi-open flag).
    """
    tier = (tier or "").strip()
    recommended_channel = (recommended_channel or "").strip()

    # Decide which SLA bucket to use
    if tier in OPEN_INTENT_SLA:
        sla_key = tier
    elif multi_open_triggered:
        sla_key = "MULTI_OPEN"
    else:
        return None  # L0/L1 without multi-open → no Open-Intent task

    sla_hours = OPEN_INTENT_SLA[sla_key]
    priority = OPEN_INTENT_PRIORITY[sla_key]

    # Resolve channel from Recommended Next Channel (scorer output)
    channel = recommended_channel if recommended_channel in OPEN_INTENT_CHANNEL_MAP \
        else OPEN_INTENT_DEFAULT_CHANNEL
    task_type, action, icon = OPEN_INTENT_CHANNEL_MAP[channel]

    # Tier label used in title (L4 / L3 / L2 / MO for multi-open fallback)
    tier_label = tier if tier in OPEN_INTENT_SLA else "MO"

    return {
        "tier": tier_label,
        "priority": priority,
        "task_type": task_type,
        "action": action,
        "channel": channel,
        "sla_hours": sla_hours,
        "title_template": icon + " OPEN " + tier_label + ": {company} — {name}",
        "expected_outcome": (
            "Reach out within " + str(sla_hours) + "h — contact is actively engaging "
            "(Open Intent " + tier_label + " via " + channel + ")"
        ),
    }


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

    v2.0: Deduplicates at the COMPANY level, not contact level.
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

    Safety note: If orchestration fields are all empty (orchestrator not yet run),
    ALL contacts pass through. The guard only fires once tags are written.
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


# ─── Group Contacts by Company ──────────────────────────────────────────────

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


# ─── Preload Company Owners (FIX L-01: eliminates N+1 API calls) ────────────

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
                "ai_priority": _select_val(props, FIELD_AI_PRIORITY),
                "ai_urgency": _select_val(props, FIELD_AI_URGENCY),
                "ai_signal": _rt_val(props, FIELD_AI_SIGNAL),
                "ai_pain": _rt_val(props, FIELD_AI_PAIN_SUMMARY),
                "ai_target_role": _rt_val(props, FIELD_AI_TARGET_ROLE),
                "ai_call_hook": _rt_val(props, FIELD_AI_CALL_HOOK),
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


# ─── Build Task Context ──────────────────────────────────────────────────────

def build_company_context(best_contact: Dict, all_contacts: List[Dict], rule: Dict) -> str:
    """Build context showing company-level information."""
    parts = [
        f"Best Contact: {best_contact['name']} (Score: {best_contact['score']:.0f})",
        f"Tier: {best_contact['tier'] or rule['tier']}",
        f"Total Contacts at Company: {len(all_contacts)}",
    ]
    if best_contact["seniority"]:
        parts.append(f"Seniority: {best_contact['seniority']}")
    parts.append(f"Action: {rule['action']} via {rule['channel']}")

    # List other contacts at same company
    if len(all_contacts) > 1:
        others = [f"{c['name']} ({c['score']:.0f})" for c in all_contacts[1:4]]
        parts.append(f"Other contacts: {', '.join(others)}")
        if len(all_contacts) > 4:
            parts.append(f"  (+{len(all_contacts) - 4} more)")

    return " | ".join(parts)


# ─── Create Task (Company-Centric) ──────────────────────────────────────────

def create_company_task(
    company_id: str,
    best_contact: Dict,
    all_contacts: List[Dict],
    rule: Dict,
    company_owner: Optional[str],
    ai_data: Optional[Dict] = None,
    cps_data: Optional[Dict] = None,
) -> Optional[str]:
    """Create a single task for a company, linked to the best contact.

    v3.0: CPS-driven. Task type from Priority Tier + AI Action Type.
    Includes CPS, AI Call Hook, and Priority Reason in description.
    """
    if not NOTION_DATABASE_ID_TASKS:
        logger.error("NOTION_DATABASE_ID_TASKS not set!")
        return None

    due_date = (datetime.now(timezone.utc) + timedelta(hours=rule["sla_hours"])).strftime("%Y-%m-%d")
    company_name = best_contact["company_name"] or "Unknown"
    title = rule["title_template"].format(name=best_contact["name"], company=company_name)
    context = build_company_context(best_contact, all_contacts, rule)

    # Determine task owner: Primary Company Owner → Contact Owner → fallback
    task_owner = company_owner or best_contact.get("contact_owner") or None
    owner_source = "Company Primary" if company_owner else "Contact Owner"

    # ── AI Sales Actions override ──
    # AI Priority wins over score-based priority when present.
    # AI Call Hook / Signal / Pain / Target Role are appended to the task description
    # so the rep sees Apollo's reasoning alongside the scoring context.
    task_priority = rule["priority"]
    ai_desc_block = ""
    automation_type_value = "Lead Scoring"

    if ai_data:
        ai_priority = (ai_data.get("ai_priority") or "").strip()
        if ai_priority in AI_PRIORITY_TO_TASK_PRIORITY:
            task_priority = AI_PRIORITY_TO_TASK_PRIORITY[ai_priority]
            automation_type_value = "AI Sales Actions"

        # Build Apollo AI addendum for the description
        ai_lines: List[str] = []
        if ai_data.get("ai_action_type"):
            ai_lines.append(f"Apollo Action: {ai_data['ai_action_type']}")
        if ai_priority:
            ai_lines.append(f"Apollo Priority: {ai_priority}")
        if ai_data.get("ai_urgency"):
            ai_lines.append(f"Urgency: {ai_data['ai_urgency']}")
        if ai_data.get("ai_target_role"):
            ai_lines.append(f"Target Role: {ai_data['ai_target_role']}")
        if ai_data.get("ai_signal"):
            ai_lines.append(f"Signal: {ai_data['ai_signal']}")
        if ai_data.get("ai_pain"):
            ai_lines.append(f"Pain: {ai_data['ai_pain']}")
        if ai_data.get("ai_call_hook"):
            ai_lines.append("Call Hooks:\n" + ai_data["ai_call_hook"])
        if ai_lines:
            ai_desc_block = "\n\n── Apollo AI Sales Actions ──\n" + "\n".join(ai_lines)

    # ── Reply Intelligence override (P1-C patch) ──
    # Three downstream inputs from reply_intelligence.py:
    #   1. AI Close Probability ≥ 60 → boost WARM priority to Critical (high-intent signal)
    #   2. AI Next Action = "Call Now" → escalate WARM task type to "Urgent Call"
    #   3. AI Reply Status → appended to description for rep context
    reply_desc_lines: List[str] = []
    close_prob = best_contact.get("ai_close_probability", 0) or 0
    ai_next_action = (best_contact.get("ai_next_action") or "").strip()
    ai_reply_status = (best_contact.get("ai_reply_status") or "").strip()

    if close_prob >= 60 and task_priority in ("High", "Medium"):
        task_priority = "Critical"
        logger.info(
            f"  [Reply Intel] {best_contact['name']}: Close Probability {close_prob}% "
            f"→ priority boosted to Critical"
        )
    if close_prob > 0:
        reply_desc_lines.append(f"Close Probability: {close_prob}%")

    if ai_next_action == "Call Now" and rule["task_type"] == "Follow-up":
        # Escalate WARM follow-up to urgent call when AI says "Call Now"
        rule = dict(rule)  # shallow copy to avoid mutating the shared PRIORITY_RULES
        rule["task_type"] = "Urgent Call"
        rule["action"] = "CALL"
        rule["channel"] = "Phone"
        rule["title_template"] = "🔥 AI ESCALATION: {company} — {name}"
        rule["expected_outcome"] = "AI recommends immediate call — schedule meeting within 24h"
        logger.info(
            f"  [Reply Intel] {best_contact['name']}: AI Next Action = 'Call Now' "
            f"→ escalated Follow-up to Urgent Call"
        )
    if ai_next_action:
        reply_desc_lines.append(f"AI Recommended Action: {ai_next_action}")
    if ai_reply_status:
        reply_desc_lines.append(f"Reply Status: {ai_reply_status}")

    if reply_desc_lines:
        ai_desc_block += "\n\n── Reply Intelligence ──\n" + "\n".join(reply_desc_lines)

    # ── CPS context block (v3.0) ──
    cps_desc_block = ""
    if cps_data:
        cps_lines = []
        if cps_data.get("cps"):
            cps_lines.append(f"CPS: {cps_data['cps']:.1f} ({cps_data.get('priority_tier', '')})")
        if cps_data.get("priority_reason"):
            cps_lines.append(f"Reason: {cps_data['priority_reason']}")
        if cps_data.get("next_action"):
            cps_lines.append(f"CPS Action: {cps_data['next_action']}")
        if cps_lines:
            cps_desc_block = "\n\n── Decision Layer (CPS v7.0) ──\n" + "\n".join(cps_lines)

    description_body = (
        f"Company-level task for {company_name}. "
        f"{len(all_contacts)} contact(s) qualify. "
        f"Best contact: {best_contact['name']} (Score: {best_contact['score']:.0f}, "
        f"Tier: {best_contact['tier'] or rule['tier']}). "
        f"Action: {rule['action']} via {rule['channel']}."
        f"{cps_desc_block}"
        f"{ai_desc_block}"
    )[:1990]

    props = {
        FIELD_TASK_TITLE: {"title": [{"text": {"content": title[:300]}}]},
        FIELD_TASK_PRIORITY: {"select": {"name": task_priority}},
        FIELD_TASK_STATUS: {"status": {"name": "Not Started"}},
        FIELD_TASK_DUE_DATE: {"date": {"start": due_date}},
        FIELD_TASK_TYPE: {"select": {"name": rule["task_type"]}},
        FIELD_TASK_CONTEXT: {"rich_text": [{"text": {"content": context[:2000]}}]},
        FIELD_TASK_DESCRIPTION: {"rich_text": [{"text": {"content": description_body}}]},
        FIELD_TASK_EXPECTED_OUTCOME: {"rich_text": [{"text": {"content": rule["expected_outcome"]}}]},
        FIELD_TASK_AUTO_CREATED: {"checkbox": True},
        FIELD_TASK_AUTOMATION_TYPE: {"select": {"name": automation_type_value}},
        FIELD_TASK_TRIGGER_RULE: {"rich_text": [{"text": {"content":
            f"Company-Centric v3.0: {rule.get('tier', 'N/A')} — {rule['task_type']} — Action Ready = True"
        }}]},
        # Link to BEST contact (representative, not sole target)
        FIELD_TASK_CONTACT: {"relation": [{"id": best_contact["page_id"]}]},
    }

    # REQUIRED: Link to company
    if company_id and company_id != "NO_COMPANY":
        props[FIELD_TASK_COMPANY] = {"relation": [{"id": company_id}]}

    # Task Owner (v5.0)
    if task_owner:
        props[FIELD_TASK_OWNER] = {"select": {"name": task_owner}}
    if owner_source:
        props[FIELD_OWNER_SOURCE] = {"select": {"name": owner_source}}

    rate_limiter.wait()
    try:
        resp = notion_request(
            "POST",
            f"{NOTION_BASE_URL}/pages",
            json={"parent": {"database_id": NOTION_DATABASE_ID_TASKS}, "properties": props},
        )
        result = resp.json()
        return result.get("id")
    except Exception as e:
        logger.error(f"Error creating task for company {company_name}: {e}")
        return None


# ─── Rule 3: Opened-No-Reply WhatsApp Follow-up ─────────────────────────────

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


# ─── V12 Open Intent Engine (v4.0) ──────────────────────────────────────────

def fetch_open_intent_contacts() -> List[Dict]:
    """
    V12 Signal Hierarchy — fetch contacts whose engagement has fired Open Intent.

    Qualifies when ANY of:
      - Open Intent Tier ∈ {L2, L3, L4}
      - Multi-Open Triggered = True

    Must also be Action Ready (so scoring has already vetted them) and not replied
    yet (replies are handled by Reply Intelligence, not by Open Intent).
    """
    results = []
    cursor = None

    while True:
        body = {
            "page_size": 100,
            "filter": {
                "and": [
                    {"property": FIELD_ACTION_READY, "checkbox": {"equals": True}},
                    {"property": FIELD_REPLIED, "checkbox": {"equals": False}},
                    {
                        "or": [
                            {"property": FIELD_OPEN_INTENT_TIER, "select":
                                {"equals": OPEN_INTENT_TIER_L4}},
                            {"property": FIELD_OPEN_INTENT_TIER, "select":
                                {"equals": OPEN_INTENT_TIER_L3}},
                            {"property": FIELD_OPEN_INTENT_TIER, "select":
                                {"equals": OPEN_INTENT_TIER_L2}},
                            {"property": FIELD_MULTI_OPEN_TRIGGERED, "checkbox":
                                {"equals": True}},
                        ]
                    },
                ]
            },
            "sorts": [{"property": FIELD_OPEN_INTENT_SCORE, "direction": "descending"}],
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
            logger.error(f"Error fetching Open Intent contacts: {e}")
            break

        results.extend(data.get("results", []))
        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info(f"Found {len(results)} contacts with active Open Intent (V12 Step 7)")
    return results


def get_recent_open_intent_tasks_by_contact() -> Dict[str, Set[str]]:
    """
    72h contact-level dedup for Open-Intent tasks.

    Returns: { contact_page_id: set(task_types_open_or_recent) }

    Includes BOTH currently-open tasks AND tasks created in the last OPEN_INTENT_DEDUP_HOURS
    even if they've already been completed — so a freshly-closed task doesn't immediately
    re-fire from the same multi-open engagement window.
    """
    if not NOTION_DATABASE_ID_TASKS:
        logger.warning("NOTION_DATABASE_ID_TASKS not set — skipping Open Intent dedup")
        return {}

    cutoff = datetime.now(timezone.utc) - timedelta(hours=OPEN_INTENT_DEDUP_HOURS)
    cutoff_iso = cutoff.isoformat()

    contact_tasks: Dict[str, Set[str]] = defaultdict(set)
    cursor = None

    # Only pull tasks whose task_type is one of the Open-Intent task types.
    # We cannot filter on created_time via the select property, so we use the built-in
    # "created_time" (not a user property — use `timestamp` filter).
    task_type_or = [
        {"property": FIELD_TASK_TYPE, "select": {"equals": tt}}
        for tt in OPEN_INTENT_TASK_TYPES
    ]

    while True:
        body = {
            "page_size": 100,
            "filter": {
                "and": [
                    {"or": task_type_or},
                    {
                        "timestamp": "created_time",
                        "created_time": {"on_or_after": cutoff_iso},
                    },
                ]
            },
        }
        if cursor:
            body["start_cursor"] = cursor

        rate_limiter.wait()
        try:
            resp = notion_request(
                "POST",
                f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_TASKS}/query",
                json=body,
            )
            data = resp.json()
        except Exception as e:
            logger.error(f"Error fetching recent Open-Intent tasks: {e}")
            break

        for page in data.get("results", []):
            props = page.get("properties", {})
            contact_rel = props.get(FIELD_TASK_CONTACT, {}).get("relation", [])
            task_type_sel = props.get(FIELD_TASK_TYPE, {}).get("select")
            task_type = task_type_sel.get("name") if task_type_sel else None
            if not task_type:
                continue
            for rel in contact_rel:
                cid = rel.get("id")
                if cid:
                    contact_tasks[cid].add(task_type)

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info(
        f"  Open-Intent dedup: {len(contact_tasks)} contacts with tasks in last "
        f"{OPEN_INTENT_DEDUP_HOURS}h"
    )
    return dict(contact_tasks)


def create_open_intent_task(
    contact_info: Dict,
    rule: Dict,
    company_owner: Optional[str],
) -> Optional[str]:
    """
    Create a per-contact Open-Intent task.

    Distinct from create_company_task: Open-Intent is CONTACT-level (one contact's
    engagement is the trigger), not COMPANY-level. Dedup is per-contact per task-type
    over a 72h window.
    """
    if not NOTION_DATABASE_ID_TASKS:
        logger.error("NOTION_DATABASE_ID_TASKS not set!")
        return None

    due_date = (datetime.now(timezone.utc) + timedelta(hours=rule["sla_hours"])).strftime("%Y-%m-%d")
    company_name = contact_info.get("company_name") or "Unknown"
    title = rule["title_template"].format(
        name=contact_info["name"], company=company_name
    )

    # Build Open-Intent context block
    tier = contact_info.get("open_intent_tier", "") or "—"
    score = contact_info.get("open_intent_score", 0) or 0
    opens = contact_info.get("email_open_count", 0) or 0
    multi = contact_info.get("multi_open_triggered", False)
    silent = contact_info.get("silent_interest", False)
    recommended = contact_info.get("recommended_next_channel", "") or rule["channel"]
    last_opened = contact_info.get("last_opened_at", "") or "—"

    context_lines = [
        f"V12 Open Intent Signal — Contact: {contact_info['name']} @ {company_name}",
        f"Tier: {tier} | Score: {score:.0f} | Opens: {opens} | "
        f"Multi-Open: {'Yes' if multi else 'No'} | Silent Interest: {'Yes' if silent else 'No'}",
        f"Recommended Channel: {recommended} | SLA: {rule['sla_hours']}h | "
        f"Last Opened: {last_opened}",
        "",
        f"Lead Score: {contact_info.get('score', 0):.0f} | "
        f"Tier: {contact_info.get('tier') or '—'} | "
        f"Seniority: {contact_info.get('seniority') or '—'}",
    ]
    context = "\n".join(context_lines)[:2000]

    description_body = (
        f"V12 Signal Hierarchy — Open Intent fired for {contact_info['name']}. "
        f"Engagement window shows the contact is actively reading emails. "
        f"Reach out via {rule['channel']} within {rule['sla_hours']}h. "
        f"Tier={tier}, Score={score:.0f}, Opens={opens}, Multi-Open={multi}."
    )[:1990]

    task_owner = company_owner or contact_info.get("contact_owner") or None
    owner_source = "Company Primary" if company_owner else "Contact Owner"

    props = {
        FIELD_TASK_TITLE: {"title": [{"text": {"content": title[:300]}}]},
        FIELD_TASK_PRIORITY: {"select": {"name": rule["priority"]}},
        FIELD_TASK_STATUS: {"status": {"name": "Not Started"}},
        FIELD_TASK_DUE_DATE: {"date": {"start": due_date}},
        FIELD_TASK_TYPE: {"select": {"name": rule["task_type"]}},
        FIELD_TASK_CONTEXT: {"rich_text": [{"text": {"content": context}}]},
        FIELD_TASK_DESCRIPTION: {"rich_text": [{"text": {"content": description_body}}]},
        FIELD_TASK_EXPECTED_OUTCOME: {"rich_text": [{"text": {"content": rule["expected_outcome"]}}]},
        FIELD_TASK_AUTO_CREATED: {"checkbox": True},
        FIELD_TASK_AUTOMATION_TYPE: {"select": {"name": "Open Intent"}},
        FIELD_TASK_TRIGGER_RULE: {"rich_text": [{"text": {"content":
            f"V12 Open Intent v4.0: {rule.get('tier', 'N/A')} — "
            f"{rule['task_type']} — channel={rule['channel']}"
        }}]},
        FIELD_TASK_CONTACT: {"relation": [{"id": contact_info["page_id"]}]},
    }

    # Link to company when available
    company_ids = contact_info.get("company_ids") or []
    if company_ids:
        props[FIELD_TASK_COMPANY] = {"relation": [{"id": company_ids[0]}]}

    if task_owner:
        props[FIELD_TASK_OWNER] = {"select": {"name": task_owner}}
    if owner_source:
        props[FIELD_OWNER_SOURCE] = {"select": {"name": owner_source}}

    rate_limiter.wait()
    try:
        resp = notion_request(
            "POST",
            f"{NOTION_BASE_URL}/pages",
            json={"parent": {"database_id": NOTION_DATABASE_ID_TASKS}, "properties": props},
        )
        result = resp.json()
        return result.get("id")
    except Exception as e:
        logger.error(f"Error creating Open-Intent task for {contact_info['name']}: {e}")
        return None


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


# ─── Main ────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="AI Sales OS — Action Engine v4.0 (V12 Open Intent Gated)"
    )
    parser.add_argument("--dry-run", action="store_true", help="Show what would be created without writing")
    parser.add_argument("--limit", type=int, default=None, help="Limit to first N companies")
    parser.add_argument("--mark-overdue", action="store_true", help="Only check and mark overdue tasks")
    parser.add_argument("--skip-open-intent", action="store_true",
                        help="Skip Step 7 (V12 Open Intent) — run v3.0 paths only")
    parser.add_argument("--only-open-intent", action="store_true",
                        help="Run Step 7 only (skip CPS + Rule 3) — surgical Open-Intent backfill")
    args = parser.parse_args()

    if args.skip_open_intent and args.only_open_intent:
        parser.error("--skip-open-intent and --only-open-intent are mutually exclusive")

    logger.info("=" * 70)
    logger.info(
        f"ACTION ENGINE v4.0 (V12 Open Intent Gated) | "
        f"Dry Run: {args.dry_run} | Limit: {args.limit or 'ALL'} | "
        f"Open-Intent: {'only' if args.only_open_intent else ('skip' if args.skip_open_intent else 'yes')}"
    )
    logger.info("=" * 70)

    start_time = time.time()

    # Step 0: Mark overdue tasks
    logger.info("Step 0: Checking overdue tasks...")
    mark_overdue_tasks()

    if args.mark_overdue:
        logger.info("--mark-overdue flag set, done.")
        return

    # Unified stats dict — initialized up-front so summary always works,
    # even when Steps 1-6 are skipped (--only-open-intent).
    stats = {
        # v3.0 counters
        "companies_processed": 0,
        "tasks_created": 0,
        "skipped_open_task": 0,
        "skipped_no_company": 0,
        "skipped_p3_no_task": 0,
        "skipped_ai_action_none": 0,
        "skipped_orchestration_guard": 0,
        "cps_driven": 0,
        "legacy_fallback": 0,
        "ai_overrides_applied": 0,
        "errors": 0,
        "contacts_covered": 0,
        "p1_tasks": 0,
        "p2_tasks": 0,
        # v4.0 Open Intent counters (Step 7)
        "open_intent_tasks_created": 0,
        "open_intent_skipped_dedup": 0,
        "open_intent_skipped_no_rule": 0,
        "open_intent_skipped_orch": 0,
        "open_intent_errors": 0,
        "open_intent_l4": 0,
        "open_intent_l3": 0,
        "open_intent_l2": 0,
        "open_intent_multi_open": 0,
    }

    # Caches used by Step 7 when Steps 1-6 have run; otherwise built on-demand in Step 7
    company_owner_cache: Dict[str, Optional[str]] = {}

    if args.only_open_intent:
        logger.info("--only-open-intent flag set, skipping Steps 1-6 (CPS + Rule 3).")
        raw_contacts = []
    else:
        # Step 1: Fetch ALL actionable contacts
        logger.info("Step 1: Fetching Action Ready contacts...")
        raw_contacts = fetch_actionable_contacts()

    # Gate Steps 2-6: only run if we actually have v3.0 contacts to process.
    # Step 7 (Open Intent) runs independently and has its own fetch.
    run_v3_steps = bool(raw_contacts) and not args.only_open_intent

    if not run_v3_steps and not args.only_open_intent:
        logger.info("No Action Ready contacts found. Skipping Steps 2-6.")

    # Step 2: Extract info and filter
    logger.info("Step 2: Extracting contact info and filtering...")
    contacts_info = []
    filtered_blocked = 0

    filtered_orch = 0
    for page in raw_contacts:
        info = extract_contact_info(page)

        # Skip DNC or blocked outreach
        if info["dnc"] or info["outreach_status"] in OUTREACH_BLOCKED:
            filtered_blocked += 1
            continue

        # ── Pipeline Orchestration Guard (v1.0) ──────────────────────────────
        # Skip contacts that belong to non-Apollo pipelines or have conflicts.
        # This prevents email-sequence automation from firing on Engineering Offices
        # (WhatsApp-first) or Contractors (call-first) contacts.
        # SAFE: passes through ALL contacts when orchestration fields are empty
        # (i.e., orchestrator has not yet been run — backwards-compatible).
        blocked, block_reason = _is_orchestration_blocked(info)
        if blocked:
            filtered_orch += 1
            logger.debug(f"  [Orch Guard] Skipping {info['name'][:35]}: {block_reason}")
            continue

        # Skip if no scoring rule applies
        rule = get_rule(info["score"])
        if not rule:
            continue

        contacts_info.append(info)

    logger.info(f"  {len(contacts_info)} contacts eligible "
                f"({filtered_blocked} blocked, {filtered_orch} orchestration-guarded)")

    # Step 3: Group by company
    logger.info("Step 3: Grouping contacts by company...")
    company_groups = group_contacts_by_company(contacts_info)
    logger.info(f"  {len(company_groups)} unique companies")

    # Step 4: Get companies with existing open tasks (company-level dedup)
    # Gated: skip the expensive tasks-DB scan when --only-open-intent
    if run_v3_steps:
        logger.info("Step 4: Checking existing open tasks (company-level dedup)...")
        open_company_tasks = get_companies_with_open_tasks()
    else:
        open_company_tasks = {}

    # Step 4b: Preload ALL company data in ONE PASS (owners + AI + CPS)
    logger.info("Step 4b: Preloading company data (single-pass: owners + AI + CPS)...")
    all_company_ids = {cid for cid in company_groups.keys() if cid != "NO_COMPANY"}
    # company_owner_cache was declared up-front in main() — just populate it here
    company_ai_cache: Dict[str, Dict] = {}
    company_cps_cache: Dict[str, Dict] = {}

    if all_company_ids:
        # Targeted preload: fetch only the companies we need (by page ID)
        # Much faster than scanning all 16K companies
        import requests as _requests
        loaded = 0
        for company_id in all_company_ids:
            rate_limiter.wait()
            try:
                resp = notion_request("GET", f"{NOTION_BASE_URL}/pages/{company_id}")
                page = resp.json()
            except Exception as e:
                logger.warning(f"Could not fetch company {company_id}: {e}")
                continue

            if True:
                pid = page["id"]
                props = page.get("properties", {})
                loaded += 1

                # ── Owner ──
                owner_sel = props.get(FIELD_PRIMARY_COMPANY_OWNER, {}).get("select")
                company_owner_cache[pid] = owner_sel.get("name") if owner_sel else None

                # ── AI Sales Actions ──
                def _select_val(field: str) -> str:
                    sel = props.get(field, {}).get("select")
                    return sel.get("name") if sel else ""

                def _rt_val(field: str) -> str:
                    rt = props.get(field, {}).get("rich_text") or []
                    return "".join(seg.get("plain_text", "") for seg in rt).strip()

                ai_entry = {
                    "ai_action_type": _select_val(FIELD_AI_ACTION_TYPE),
                    "ai_priority": _select_val(FIELD_AI_PRIORITY),
                    "ai_urgency": _select_val(FIELD_AI_URGENCY),
                    "ai_signal": _rt_val(FIELD_AI_SIGNAL),
                    "ai_pain": _rt_val(FIELD_AI_PAIN_SUMMARY),
                    "ai_target_role": _rt_val(FIELD_AI_TARGET_ROLE),
                    "ai_call_hook": _rt_val(FIELD_AI_CALL_HOOK),
                }
                if any(ai_entry.values()):
                    company_ai_cache[pid] = ai_entry

                # ── CPS ──
                tier = _select_val(FIELD_PRIORITY_TIER)
                if tier:
                    cps_val = props.get(FIELD_COMPANY_PRIORITY_SCORE, {}).get("number") or 0.0
                    company_cps_cache[pid] = {
                        "cps": cps_val,
                        "priority_tier": tier,
                        "best_contact": _rt_val(FIELD_BEST_CONTACT),
                        "next_action": _select_val(CPS_FIELD_NEXT_ACTION),
                        "priority_reason": _rt_val(FIELD_PRIORITY_REASON),
                        "action_owner": _select_val(FIELD_ACTION_OWNER),
                        "action_sla": _select_val(FIELD_ACTION_SLA),
                    }

        owners_assigned = sum(1 for v in company_owner_cache.values() if v)
        logger.info(f"  Loaded {loaded} companies (targeted fetch)")
        logger.info(f"  Owners: {owners_assigned} assigned | AI: {len(company_ai_cache)} | CPS: {len(company_cps_cache)}")

    # Step 5: Create ONE task per company (CPS-driven v3.0)
    logger.info("Step 5: Creating company-level tasks (CPS-driven v3.0)...")
    # stats was initialized up-front in main() — just carry over orchestration guard count
    stats["skipped_orchestration_guard"] = filtered_orch

    companies_processed = 0
    for company_id, company_contacts in company_groups.items():
        if args.limit and companies_processed >= args.limit:
            break

        # Best contact = highest score in this company (already sorted)
        best = company_contacts[0]

        # Skip contacts with no company link
        if company_id == "NO_COMPANY":
            stats["skipped_no_company"] += len(company_contacts)
            continue

        # ── CPS-driven rule selection (v3.0) ──
        cps_data = company_cps_cache.get(company_id)
        ai_data = company_ai_cache.get(company_id)
        ai_action_type = (ai_data.get("ai_action_type") or "").strip() if ai_data else ""
        rule = None
        rule_source = "legacy"

        if cps_data and cps_data.get("priority_tier"):
            priority_tier = cps_data["priority_tier"]
            if priority_tier == PRIORITY_P3:
                stats["skipped_p3_no_task"] += 1
                continue  # P3 → no task
            rule = get_cps_rule(priority_tier, ai_action_type)
            if rule:
                rule_source = "cps"
                stats["cps_driven"] += 1

        # Fallback to legacy score-based rules if no CPS
        if not rule:
            rule = get_rule(best["score"])
            if rule:
                rule_source = "legacy"
                stats["legacy_fallback"] += 1

        if not rule:
            continue

        # ── Channel Override: Rules 1 & 2 ────────────────────────────────────
        # Rule 1: Saudi + phone + score ≥ 70 → force Call/WhatsApp (not email)
        # Rule 2: No phone + has email → force Email (even for P1 contacts)
        rule = dict(rule)  # shallow copy — never mutate the shared CPS_RULES dict
        channel_override = select_contact_channel(best)
        if channel_override == CHANNEL_PHONE and rule.get("channel") != "Phone":
            # Escalate to phone/WhatsApp regardless of CPS default channel
            original_type = rule.get("task_type", "")
            rule["channel"] = "Phone"
            rule["action"] = "CALL"
            if rule.get("priority") == "Critical":
                rule["task_type"] = "Urgent Call"
                rule["title_template"] = "🔥📞 P1 CALL: {company} — {name}"
            else:
                rule["task_type"] = "Scheduled Call"
                rule["title_template"] = "📞 P2 CALL: {company} — {name}"
            rule["expected_outcome"] = "Call + WhatsApp — Saudi decision maker with phone, score ≥ 70"
            logger.info(
                f"  [Rule 1] {best['name']}: Saudi+phone+score≥70 → "
                f"Phone/WhatsApp (was {original_type})"
            )
            stats.setdefault("channel_rule1_applied", 0)
            stats["channel_rule1_applied"] += 1

        elif channel_override == CHANNEL_EMAIL and rule.get("channel") == "Phone":
            # Downgrade to email — contact has no phone but has email
            original_type = rule.get("task_type", "")
            rule["channel"] = "Email"
            rule["action"] = "EMAIL"
            if rule.get("priority") == "Critical":
                rule["task_type"] = "Strategic Email"
                rule["title_template"] = "🔥 P1 STRATEGIC EMAIL: {company} — {name}"
                rule["expected_outcome"] = "Send strategic email — no phone available"
            else:
                rule["task_type"] = "Follow-up"
                rule["title_template"] = "P2 FOLLOW-UP: {company} — {name}"
                rule["expected_outcome"] = "Send follow-up email — no phone available"
            logger.info(
                f"  [Rule 2] {best['name']}: no phone, has email → "
                f"Email (was {original_type})"
            )
            stats.setdefault("channel_rule2_applied", 0)
            stats["channel_rule2_applied"] += 1

        # Company-level dedup: check if company already has open task of this type
        if company_id in open_company_tasks:
            existing_types = open_company_tasks[company_id]
            if rule["task_type"] in existing_types:
                stats["skipped_open_task"] += 1
                continue

        # ── AI Sales Actions gating ──
        if ai_data:
            ai_action = (ai_data.get("ai_action_type") or "").strip()
            if ai_action == AI_ACTION_NONE:
                stats["skipped_ai_action_none"] += 1
                continue
            if ai_data.get("ai_priority"):
                stats["ai_overrides_applied"] += 1

        companies_processed += 1
        stats["companies_processed"] += 1
        stats["contacts_covered"] += len(company_contacts)

        # Track P1/P2 counts
        if cps_data and cps_data.get("priority_tier") == PRIORITY_P1:
            stats["p1_tasks"] += 1
        elif cps_data and cps_data.get("priority_tier") == PRIORITY_P2:
            stats["p2_tasks"] += 1

        # Resolve Primary Company Owner from preloaded cache
        company_owner = company_owner_cache.get(company_id)

        if args.dry_run:
            company_name = best["company_name"] or "Unknown"
            title = rule["title_template"].format(name=best["name"], company=company_name)
            cps_str = f" CPS={cps_data['cps']:.1f}" if cps_data else ""
            logger.info(
                f"  [DRY RUN] Would create: {title} | "
                f"Score: {best['score']:.0f}{cps_str} | Priority: {rule['priority']} | "
                f"Type: {rule['task_type']} ({rule_source}) | "
                f"Contacts: {len(company_contacts)}"
            )
            stats["tasks_created"] += 1
            continue

        page_id = create_company_task(
            company_id, best, company_contacts, rule, company_owner,
            ai_data=ai_data,
            cps_data=cps_data,
        )
        if page_id:
            stats["tasks_created"] += 1
            tier_label = cps_data["priority_tier"] if cps_data else rule["tier"]
            logger.info(
                f"  Task created: {best['company_name'] or 'Unknown'} | "
                f"Best: {best['name']} ({best['score']:.0f}) | "
                f"{tier_label} {rule['task_type']} | {len(company_contacts)} contacts"
            )
        else:
            stats["errors"] += 1

    # ── Step 6: WhatsApp Follow-up for opened-no-reply contacts (Rule 3) ──────
    wa_created = 0
    wa_skipped_task = 0
    wa_skipped_no_phone = 0
    wa_errors = 0

    if args.only_open_intent:
        logger.info("Step 6: SKIPPED (--only-open-intent).")
        opened_no_reply_pages = []
    else:
        logger.info("Step 6: WhatsApp follow-up for opened-no-reply contacts (Rule 3)...")
        opened_no_reply_pages = fetch_opened_no_reply_contacts()

    for page in opened_no_reply_pages:
        info = extract_contact_info(page)

        # Must have a company
        if not info["company_ids"]:
            continue
        company_id = info["company_ids"][0]

        # Skip orchestration-blocked contacts (EO / Contractor / Conflict-Hold)
        blocked, _ = _is_orchestration_blocked(info)
        if blocked:
            continue

        # Must have phone — WhatsApp requires a phone number
        if not info.get("has_phone"):
            wa_skipped_no_phone += 1
            continue

        # Company-level dedup: skip if open WhatsApp Follow-up task already exists
        if company_id in open_company_tasks and "WhatsApp Follow-up" in open_company_tasks[company_id]:
            wa_skipped_task += 1
            continue

        company_owner = company_owner_cache.get(company_id) or info.get("contact_owner")
        company_name = info["company_name"] or "Unknown"
        title = WHATSAPP_FOLLOWUP_RULE["title_template"].format(
            name=info["name"], company=company_name
        )

        if args.dry_run:
            open_count = info.get("email_open_count", 0)
            logger.info(
                f"  [DRY RUN] WA Follow-up: {title} | Opens: {open_count}"
            )
            wa_created += 1
            continue

        page_id = create_company_task(
            company_id, info, [info], WHATSAPP_FOLLOWUP_RULE, company_owner
        )
        if page_id:
            wa_created += 1
            logger.info(f"  💬 WA Follow-up created: {company_name} — {info['name']}")
        else:
            wa_errors += 1

    logger.info(
        f"  WhatsApp Follow-ups: {wa_created} created | "
        f"{wa_skipped_task} skipped (task exists) | "
        f"{wa_skipped_no_phone} skipped (no phone)"
    )
    stats["whatsapp_followups_created"] = wa_created
    stats["tasks_created"] += wa_created  # include in total

    # ── Step 7: V12 Open Intent Engine (v4.0 — additive, per-contact) ─────────
    # Fires Open-Intent tasks for contacts whose engagement has crossed the
    # Signal Hierarchy thresholds (Tier L2/L3/L4 or Multi-Open Triggered).
    # Purely additive — v3.0 paths above are untouched.
    if args.skip_open_intent:
        logger.info("Step 7: SKIPPED (--skip-open-intent).")
    else:
        logger.info("Step 7: V12 Open Intent — fetching signal-hierarchy contacts...")
        oi_raw = fetch_open_intent_contacts()

        if not oi_raw:
            logger.info("  No contacts with active Open Intent — Step 7 done.")
        else:
            # 72h per-contact dedup across Open-Intent task types
            oi_dedup = get_recent_open_intent_tasks_by_contact()

            oi_created = 0
            for page in oi_raw:
                try:
                    info = extract_contact_info(page)
                except Exception as e:
                    logger.error(f"  [OI] extract_contact_info failed: {e}")
                    stats["open_intent_errors"] += 1
                    continue

                # Never fire on DNC / blocked outreach (belt-and-suspenders —
                # fetch filter already excludes replied).
                if info["dnc"] or info["outreach_status"] in OUTREACH_BLOCKED:
                    continue

                # Pipeline Orchestration Guard — skip non-Apollo-owned pipelines
                blocked, block_reason = _is_orchestration_blocked(info)
                if blocked:
                    stats["open_intent_skipped_orch"] += 1
                    logger.debug(
                        f"  [OI Orch Guard] Skipping {info['name'][:35]}: {block_reason}"
                    )
                    continue

                # Resolve rule from Tier + Multi-Open + Recommended Channel
                rule = get_open_intent_rule(
                    tier=info.get("open_intent_tier") or "",
                    multi_open_triggered=bool(info.get("multi_open_triggered")),
                    recommended_channel=info.get("recommended_next_channel") or "",
                )
                if not rule:
                    stats["open_intent_skipped_no_rule"] += 1
                    continue

                # Contact-level dedup: one Open-Intent task per contact per
                # task_type per OPEN_INTENT_DEDUP_HOURS window
                contact_pid = info["page_id"]
                already = oi_dedup.get(contact_pid, set())
                if rule["task_type"] in already:
                    stats["open_intent_skipped_dedup"] += 1
                    logger.debug(
                        f"  [OI Dedup] {info['name'][:35]} already has "
                        f"{rule['task_type']} in last {OPEN_INTENT_DEDUP_HOURS}h"
                    )
                    continue

                # Resolve company owner — prefer preloaded cache (Steps 4b/5),
                # fall back to contact_owner when --only-open-intent ran
                company_owner: Optional[str] = None
                company_ids = info.get("company_ids") or []
                if company_ids:
                    cid = company_ids[0]
                    company_owner = company_owner_cache.get(cid)

                tier_key = rule.get("tier", "")
                if args.dry_run:
                    logger.info(
                        f"  [DRY RUN] OI {tier_key:<10} | {rule['task_type']:<22} | "
                        f"SLA {rule['sla_hours']:>2}h | {info['name'][:30]:<30} "
                        f"@ {(info.get('company_name') or '—')[:25]}"
                    )
                    oi_created += 1
                else:
                    task_id = create_open_intent_task(info, rule, company_owner)
                    if task_id:
                        oi_created += 1
                        logger.info(
                            f"  [OI ✓] {tier_key:<10} | {rule['task_type']:<22} | "
                            f"{info['name'][:30]:<30} @ "
                            f"{(info.get('company_name') or '—')[:25]} "
                            f"(task={task_id[:8]})"
                        )
                        # Update in-memory dedup so a second engagement in the
                        # same run doesn't create a duplicate
                        oi_dedup.setdefault(contact_pid, set()).add(rule["task_type"])
                    else:
                        stats["open_intent_errors"] += 1

                # Per-tier counters (fire even in dry-run so summary reflects intent)
                if tier_key == OPEN_INTENT_TIER_L4:
                    stats["open_intent_l4"] += 1
                elif tier_key == OPEN_INTENT_TIER_L3:
                    stats["open_intent_l3"] += 1
                elif tier_key == OPEN_INTENT_TIER_L2:
                    stats["open_intent_l2"] += 1
                elif tier_key == "MULTI_OPEN":
                    stats["open_intent_multi_open"] += 1

            stats["open_intent_tasks_created"] = oi_created
            stats["tasks_created"] += oi_created  # include in overall total

            logger.info(
                f"  Open Intent: {oi_created} tasks created | "
                f"{stats['open_intent_skipped_dedup']} skipped (dedup) | "
                f"{stats['open_intent_skipped_orch']} skipped (orch) | "
                f"{stats['open_intent_skipped_no_rule']} skipped (no rule) | "
                f"{stats['open_intent_errors']} errors"
            )

    elapsed = time.time() - start_time

    logger.info("=" * 70)
    logger.info(f"ACTION ENGINE v4.0 COMPLETE (V12 Open Intent Gated + CPS-Driven)")
    logger.info(f"  Companies processed:   {stats['companies_processed']}")
    logger.info(f"  Tasks created:         {stats['tasks_created']}")
    logger.info(f"    P1 tasks:            {stats['p1_tasks']}")
    logger.info(f"    P2 tasks:            {stats['p2_tasks']}")
    logger.info(f"  CPS-driven:            {stats['cps_driven']}")
    logger.info(f"  Legacy fallback:       {stats['legacy_fallback']}")
    logger.info(f"  Contacts covered:      {stats['contacts_covered']}")
    logger.info(f"  Skipped (open task):   {stats['skipped_open_task']}")
    logger.info(f"  Skipped (no company):  {stats['skipped_no_company']}")
    logger.info(f"  Skipped (P3, no task): {stats['skipped_p3_no_task']}")
    logger.info(f"  Skipped (AI=None):     {stats['skipped_ai_action_none']}")
    logger.info(f"  AI priority overrides: {stats['ai_overrides_applied']}")
    logger.info(f"  Channel Rule 1 (Saudi+phone→Call): {stats.get('channel_rule1_applied', 0)}")
    logger.info(f"  Channel Rule 2 (no phone→Email):   {stats.get('channel_rule2_applied', 0)}")
    logger.info(f"  WhatsApp Follow-ups (Rule 3):      {stats.get('whatsapp_followups_created', 0)}")
    logger.info(f"  ─── V12 Open Intent (Step 7) ──────────────────")
    logger.info(f"  Open-Intent tasks:     {stats['open_intent_tasks_created']}")
    logger.info(f"    L4 (2h Critical):    {stats['open_intent_l4']}")
    logger.info(f"    L3 (4h Critical):    {stats['open_intent_l3']}")
    logger.info(f"    L2 (24h High):       {stats['open_intent_l2']}")
    logger.info(f"    Multi-Open (8h):     {stats['open_intent_multi_open']}")
    logger.info(f"  OI skipped (dedup):    {stats['open_intent_skipped_dedup']}")
    logger.info(f"  OI skipped (orch):     {stats['open_intent_skipped_orch']}")
    logger.info(f"  OI skipped (no rule):  {stats['open_intent_skipped_no_rule']}")
    logger.info(f"  OI errors:             {stats['open_intent_errors']}")
    logger.info(f"  ───────────────────────────────────────────────")
    logger.info(f"  Errors:                {stats['errors']}")
    logger.info(f"  Time:                  {elapsed:.1f}s")
    logger.info("=" * 70)

    # Save stats for health_check
    stats_file = os.path.join(os.path.dirname(__file__), "last_action_stats.json")
    try:
        with open(stats_file, "w") as f:
            json.dump(stats, f, indent=2)
    except Exception:
        pass


if __name__ == "__main__":
    main()
