#!/usr/bin/env python3
"""
AI Sales OS — Channel Router v1.0
scripts/automation/channel_router.py

WHAT IT DOES
────────────
Execution engine for EO and Contractor records that were intentionally blocked
from Apollo-native automation by the Pipeline Orchestration Layer (v1.0).

Records reaching this script already have:
  • Next Best Engine = channel_router
  • Routing Authority in {EO-Manual, Contractor-Manual}
  • Execution Mode = Semi-Auto

This script:
  1. Classifies each record into one of 4 tracks (A/B/C/D)
  2. Writes routing decisions back to the Notion contact record
  3. Creates Notion tasks for appropriate tracks (Mode A)
  4. Exports operator queues to JSON + CSV (Mode B)
  5. Writes last_channel_router_stats.json for health_check.py

TRACK CLASSIFICATION
────────────────────
  A — Direct Reply  : contact has responded / replied / meeting booked → same-day
  B — Interested    : positive outreach signal, no direct reply yet → 24h
  C — Stale Re-eng  : tried before, no reply, not bad data → 72h
  D — Bad Data      : bounced / missing valid channel → data recovery first

REQUIRED NOTION FIELDS (must be created manually before first run)
────────────────────────────────────────────────────────────────────
  Contacts DB:
    Follow-up Track    — Select: A / B / C / D
    Next Best Action   — Text (rich_text)
    Next Action Due    — Date
    Automation Eligible — Checkbox

  Tasks DB (select options to add):
    Task Type: Priority Call, WhatsApp Follow-up, Re-engagement, Data Recovery

USAGE
─────
    python automation/channel_router.py               # dry-run (SAFE default)
    python automation/channel_router.py --execute     # write to Notion + export queues
    python automation/channel_router.py --dry-run     # explicit dry-run
    python automation/channel_router.py --limit 100   # cap records processed
    python automation/channel_router.py --track A     # only process Track A
    python automation/channel_router.py --source EO   # only EO contacts
    python automation/channel_router.py --export-only # queues only, no tasks
    python automation/channel_router.py --tasks-only  # tasks only, no queues
    python automation/channel_router.py --queues-only # alias for --export-only

AUTO MODE (unattended scheduled execution from GitHub Actions)
──────────────────────────────────────────────────────────────
    python automation/channel_router.py --auto                # Safe-Auto: dry-run, queues-only, capped at AUTO_DEFAULT_LIMIT
    python automation/channel_router.py --auto --execute      # Safe-Auto write: queues exported, NO task creation
    python automation/channel_router.py --auto --execute --auto-allow-tasks  # Full-Auto: queues + tasks (operator opt-in)
    python automation/channel_router.py --auto --auto-max-limit 100          # Override hard cap (capped at AUTO_RAMP_MAX)

  Safety rails (when --auto is set):
    1. HARD LIMIT CAP — args.limit is clamped to --auto-max-limit (default 50, max AUTO_RAMP_MAX=200)
    2. PRIOR-FAILURE GUARD — if last run's failure rate > --auto-failure-threshold (default 10%),
       --execute is auto-downgraded to dry-run with a logged reason
    3. QUEUES-ONLY DEFAULT — Mode A (task creation) is OFF unless --auto-allow-tasks is passed
    4. STATS WRITEBACK — auto_mode and auto_safety_reason are recorded in last_channel_router_stats.json
"""
import sys as _sys, os as _os
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))

import os
import sys
import csv
import json
import logging
import time
import argparse
from datetime import datetime, timedelta, timezone
from collections import defaultdict
from logging.handlers import RotatingFileHandler
from typing import Dict, List, Optional, Set, Tuple
from dotenv import load_dotenv

load_dotenv()

from core.notion_helpers import (
    NOTION_DATABASE_ID_CONTACTS,
    rate_limiter,
    notion_request,
    NOTION_BASE_URL,
)
from core.constants import (
    # Contact fields
    FIELD_FULL_NAME, FIELD_EMAIL, FIELD_MOBILE_PHONE, FIELD_WORK_PHONE,
    FIELD_CORPORATE_PHONE, FIELD_HOME_PHONE, FIELD_OTHER_PHONE,
    FIELD_REPLIED, FIELD_CONTACT_RESPONDED, FIELD_MEETING_BOOKED,
    FIELD_EMAIL_BOUNCED, FIELD_EMAIL_SENT, FIELD_EMAIL_OPENED,
    FIELD_OUTREACH_STATUS, FIELD_STAGE, FIELD_DO_NOT_CALL,
    FIELD_CONTACT_OWNER, FIELD_LEAD_SCORE, FIELD_LEAD_TIER,
    FIELD_LAST_CONTACTED,
    # Task fields
    FIELD_TASK_TITLE, FIELD_TASK_PRIORITY, FIELD_TASK_STATUS,
    FIELD_TASK_DUE_DATE, FIELD_TASK_TYPE, FIELD_TASK_CONTACT,
    FIELD_TASK_COMPANY, FIELD_TASK_CONTEXT, FIELD_TASK_DESCRIPTION,
    FIELD_TASK_EXPECTED_OUTCOME, FIELD_TASK_AUTO_CREATED,
    FIELD_TASK_AUTOMATION_TYPE, FIELD_TASK_TRIGGER_RULE,
    FIELD_TASK_OWNER, FIELD_OWNER_SOURCE,
    FIELD_PRIMARY_COMPANY_OWNER,
    # Orchestration fields
    FIELD_ROUTING_AUTHORITY, FIELD_PRIMARY_PIPELINE, FIELD_EXECUTION_MODE,
    FIELD_PREFERRED_CHANNEL, FIELD_CONFLICT_STATUS, FIELD_NEXT_BEST_ENGINE,
    FIELD_PIPELINE_SOURCE,
    # Orchestration canonical values
    ROUTING_AUTH_EO_MANUAL, ROUTING_AUTH_MUQAWIL_MANUAL, ROUTING_AUTH_CONFLICT_HOLD,
    PRIMARY_PIPELINE_EO, PRIMARY_PIPELINE_MUQAWIL,
    EXEC_MODE_PAUSED, EXEC_MODE_SEMI_AUTO,
    CONFLICT_STATUS_UNDER_REVIEW,
    ENGINE_CHANNEL_ROUTER,
    PIPELINE_SRC_EO, PIPELINE_SRC_MUQAWIL,
    CHANNEL_WHATSAPP, CHANNEL_PHONE,
    # Outreach statuses
    OUTREACH_BLOCKED, OUTREACH_IN_SEQUENCE, OUTREACH_SENT, OUTREACH_OPENED,
    OUTREACH_REPLIED, OUTREACH_MEETING_BOOKED,
    # Channel Router constants
    FIELD_FOLLOWUP_TRACK, FIELD_NEXT_BEST_ACTION, FIELD_NEXT_ACTION_DUE,
    FIELD_AUTOMATION_ELIGIBLE,
    CR_TRACK_A, CR_TRACK_B, CR_TRACK_C, CR_TRACK_D,
    CR_TRACK_LABELS, CR_TRACK_A_HOURS, CR_TRACK_B_HOURS,
    CR_TRACK_C_HOURS, CR_TRACK_D_HOURS,
    CR_TASK_PRIORITY_CALL, CR_TASK_WA_FOLLOWUP,
    CR_TASK_RE_ENGAGEMENT, CR_TASK_DATA_RECOVERY,
    CR_TASK_PRIORITIES, CR_POSITIVE_STATUSES, CR_ATTEMPTED_STATUSES,
    CR_MESSAGE_TEMPLATES,
)

# ─── Config ──────────────────────────────────────────────────────────────────

NOTION_DATABASE_ID_TASKS = os.getenv("NOTION_DATABASE_ID_TASKS")
NOTION_DATABASE_ID_COMPANIES = os.getenv("NOTION_DATABASE_ID_COMPANIES")

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(os.path.dirname(SCRIPT_DIR), "data")
STATS_FILE = os.path.join(SCRIPT_DIR, "last_channel_router_stats.json")

# ─── Auto Mode Safety Constants ──────────────────────────────────────────────
# Ramped rollout defaults — start conservative, loosen after validation
AUTO_DEFAULT_LIMIT       = 50      # initial hard cap per unattended run
AUTO_RAMP_MAX            = 200     # absolute ceiling — auto-max-limit can't exceed this
AUTO_FAILURE_THRESHOLD   = 0.10    # prior-run failure rate that triggers dry-run downgrade
AUTO_MIN_SAMPLE_FOR_GUARD = 5      # need at least N evaluated contacts before the guard fires

# ─── Logging ─────────────────────────────────────────────────────────────────

_log_path = os.path.join(SCRIPT_DIR, "channel_router.log")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        RotatingFileHandler(_log_path, maxBytes=5_000_000, backupCount=3, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# CONTACT FETCH
# ═══════════════════════════════════════════════════════════════════════════════

def fetch_channel_router_contacts(
    source_filter: Optional[str] = None,
    limit: Optional[int] = None,
    force_under_review: bool = False,
) -> List[Dict]:
    """Fetch all Contacts where Next Best Engine = channel_router.

    Filters:
      - Next Best Engine = "channel_router"
      - Routing Authority in {EO-Manual, Contractor-Manual}
      - Execution Mode != Paused
      - Conflict Status != Under-Review  (unless force_under_review=True)

    source_filter: "EO" → only Engineering-Offices; "Contractor" → only Contractors.
    """
    results = []
    cursor = None

    base_filter: Dict = {
        "and": [
            {
                "property": FIELD_NEXT_BEST_ENGINE,
                "select": {"equals": ENGINE_CHANNEL_ROUTER},
            },
            {
                "or": [
                    {"property": FIELD_ROUTING_AUTHORITY, "select": {"equals": ROUTING_AUTH_EO_MANUAL}},
                    {"property": FIELD_ROUTING_AUTHORITY, "select": {"equals": ROUTING_AUTH_MUQAWIL_MANUAL}},
                ]
            },
            {
                "property": FIELD_EXECUTION_MODE,
                "select": {"does_not_equal": EXEC_MODE_PAUSED},
            },
        ]
    }

    # Skip Under-Review by default
    if not force_under_review:
        base_filter["and"].append({
            "property": FIELD_CONFLICT_STATUS,
            "select": {"does_not_equal": CONFLICT_STATUS_UNDER_REVIEW},
        })

    # Source-specific filter
    if source_filter == "EO":
        base_filter["and"].append({
            "property": FIELD_ROUTING_AUTHORITY,
            "select": {"equals": ROUTING_AUTH_EO_MANUAL},
        })
    elif source_filter in ("Contractor", "Muqawil"):
        base_filter["and"].append({
            "property": FIELD_ROUTING_AUTHORITY,
            "select": {"equals": ROUTING_AUTH_MUQAWIL_MANUAL},
        })

    while True:
        body: Dict = {"page_size": 100, "filter": base_filter}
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
            logger.error(f"Error fetching contacts: {e}")
            break

        results.extend(data.get("results", []))

        if limit and len(results) >= limit:
            results = results[:limit]
            break

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info(f"Fetched {len(results)} channel_router contacts")
    return results


# ═══════════════════════════════════════════════════════════════════════════════
# CONTACT INFO EXTRACTION
# ═══════════════════════════════════════════════════════════════════════════════

def extract_contact_info(page: Dict) -> Dict:
    """Extract all relevant fields from a Notion contact page."""
    props = page.get("properties", {})

    def _title(p: str) -> str:
        items = props.get(p, {}).get("title", [])
        return items[0].get("text", {}).get("content", "") if items else ""

    def _text(p: str) -> str:
        items = props.get(p, {}).get("rich_text", [])
        return items[0].get("text", {}).get("content", "") if items else ""

    def _select(p: str) -> str:
        sel = props.get(p, {}).get("select")
        return sel.get("name", "") if sel else ""

    def _checkbox(p: str) -> bool:
        return bool(props.get(p, {}).get("checkbox", False))

    def _number(p: str) -> float:
        return float(props.get(p, {}).get("number") or 0)

    def _date(p: str) -> str:
        d = props.get(p, {}).get("date")
        return d.get("start", "") if d else ""

    def _relations(p: str) -> List[str]:
        return [r["id"] for r in props.get(p, {}).get("relation", []) if r.get("id")]

    def _email(p: str) -> str:
        return props.get(p, {}).get("email", "") or ""

    def _phone(p: str) -> str:
        return props.get(p, {}).get("phone_number", "") or _text(p)

    # First non-empty phone across all phone fields
    phone = (
        _phone(FIELD_MOBILE_PHONE)
        or _phone(FIELD_WORK_PHONE)
        or _phone(FIELD_CORPORATE_PHONE)
        or _phone(FIELD_HOME_PHONE)
        or _phone(FIELD_OTHER_PHONE)
    )

    return {
        "page_id": page["id"],
        "name": _title(FIELD_FULL_NAME),
        "email": _email(FIELD_EMAIL) or _text(FIELD_EMAIL),
        "phone": phone,
        "mobile": _phone(FIELD_MOBILE_PHONE),
        # Engagement signals
        "replied": _checkbox(FIELD_REPLIED),
        "contact_responded": _checkbox(FIELD_CONTACT_RESPONDED),
        "meeting_booked": _checkbox(FIELD_MEETING_BOOKED),
        "email_bounced": _checkbox(FIELD_EMAIL_BOUNCED),
        "email_sent": _checkbox(FIELD_EMAIL_SENT),
        "email_opened": _checkbox(FIELD_EMAIL_OPENED),
        # Status / Stage
        "outreach_status": _select(FIELD_OUTREACH_STATUS),
        "stage": _select(FIELD_STAGE),
        "dnc": _checkbox(FIELD_DO_NOT_CALL),
        "last_contacted": _date(FIELD_LAST_CONTACTED),
        # Scoring
        "score": _number(FIELD_LEAD_SCORE),
        "tier": _select(FIELD_LEAD_TIER),
        # Ownership
        "contact_owner": _text(FIELD_CONTACT_OWNER),
        # Company relation
        "company_ids": _relations("Company"),
        "company_name": _text("Company Name for Emails"),
        # Orchestration fields
        "routing_authority": _select(FIELD_ROUTING_AUTHORITY),
        "primary_pipeline": _select(FIELD_PRIMARY_PIPELINE),
        "execution_mode": _select(FIELD_EXECUTION_MODE),
        "preferred_channel": _select(FIELD_PREFERRED_CHANNEL),
        "conflict_status": _select(FIELD_CONFLICT_STATUS),
        "pipeline_source": _select(FIELD_PIPELINE_SOURCE),
        # Existing writeback fields (may be empty)
        "followup_track": _select(FIELD_FOLLOWUP_TRACK),
    }


# ═══════════════════════════════════════════════════════════════════════════════
# TRACK CLASSIFICATION
# ═══════════════════════════════════════════════════════════════════════════════

def classify_track(info: Dict) -> Tuple[str, str, str]:
    """
    Classify a contact into track A / B / C / D.

    Returns: (track, reason, next_action_description)
    Evaluation is short-circuit — first matching condition wins.

    Track A — Direct Reply (highest priority):
      replied=True OR contact_responded=True OR meeting_booked=True
      OR outreach_status in {Meeting Booked, Replied}

    Track D — Bad Data / DNC (evaluated BEFORE B/C to catch issues early):
      do_not_call=True OR outreach_status in OUTREACH_BLOCKED {Do Not Contact, Bounced, Bad Data}
      OR email_bounced=True OR (no phone AND no email)

    Track B — Interested / Positive Signal:
      outreach_status in {Meeting Booked, Replied, Interested}
      — but didn't trigger Track A (e.g., status set manually without checkbox)
      OR outreach_status = "Opened" with email_opened=True

    Track C — Stale Re-engage (default for all attempted contacts):
      email_sent=True OR outreach_status in {In Sequence, Sent, Opened}
      — AND not any of the above tracks

    Default → Track C (catch-all for routed contacts with no signal)
    """
    replied          = info.get("replied", False)
    responded        = info.get("contact_responded", False)
    meeting_booked   = info.get("meeting_booked", False)
    email_bounced    = info.get("email_bounced", False)
    email_sent       = info.get("email_sent", False)
    outreach_status  = info.get("outreach_status", "")
    phone            = info.get("phone", "").strip()
    email            = info.get("email", "").strip()

    # ── Track A: Direct Reply ─────────────────────────────────────────────────
    if replied or responded or meeting_booked:
        reason = []
        if replied:        reason.append("Replied=True")
        if responded:      reason.append("Contact Responded=True")
        if meeting_booked: reason.append("Meeting Booked=True")
        return (
            CR_TRACK_A,
            " | ".join(reason),
            "Immediate follow-up — contact has directly engaged",
        )

    if outreach_status in (OUTREACH_REPLIED, OUTREACH_MEETING_BOOKED):
        return (
            CR_TRACK_A,
            f"Outreach Status={outreach_status}",
            "Immediate follow-up — strong engagement signal in outreach status",
        )

    # ── Track D: Bad Data / DNC ───────────────────────────────────────────────
    # Check DNC flags FIRST (before channel checks) — never route DNC contacts.
    # OUTREACH_BLOCKED = {"Do Not Contact", "Bounced", "Bad Data"} from constants.
    dnc = info.get("do_not_call", False)
    if dnc:
        return (
            CR_TRACK_D,
            "Do Not Call flag=True — contact opted out",
            "Remove Do Not Call flag or mark as Data Recovery — no outreach allowed",
        )

    if outreach_status in OUTREACH_BLOCKED:
        reason = f"Outreach Status={outreach_status}"
        return (
            CR_TRACK_D,
            reason,
            "Verify and correct contact details before any outreach",
        )

    if email_bounced:
        return (
            CR_TRACK_D,
            "Email Bounced=True",
            "Verify email address — current one is invalid",
        )

    if not phone and not email:
        return (
            CR_TRACK_D,
            "No phone and no email on record",
            "Add valid contact method before outreach can proceed",
        )

    # ── Track B: Interested / Positive Signal ─────────────────────────────────
    if outreach_status in CR_POSITIVE_STATUSES:
        return (
            CR_TRACK_B,
            f"Outreach Status={outreach_status}",
            "Follow up on positive signal — schedule call or meeting",
        )

    # ── Track C: Stale Re-engage ──────────────────────────────────────────────
    if email_sent or outreach_status in CR_ATTEMPTED_STATUSES:
        reason = "Email Sent=True" if email_sent else f"Outreach Status={outreach_status}"
        return (
            CR_TRACK_C,
            reason,
            "Re-engage — prior outreach attempt with no response yet",
        )

    # ── Default → Track C (catch-all for routed contacts with no signal) ─────
    return (
        CR_TRACK_C,
        "No prior outreach signal — new routed contact",
        "First outreach via preferred channel",
    )


# ═══════════════════════════════════════════════════════════════════════════════
# CHANNEL RESOLUTION
# ═══════════════════════════════════════════════════════════════════════════════

def resolve_channel(info: Dict) -> Tuple[str, str]:
    """
    Determine actual outreach channel and value for queue export.

    Returns: (channel_name, channel_value)
      channel_name: "WhatsApp" | "Phone" | "Email" | "Unknown"
      channel_value: the actual number/address, or "" if unavailable

    Priority:
      EO contacts  → WhatsApp (preferred_channel) → Mobile → Phone → Unknown
      Contractors  → Phone → Mobile → Unknown
    """
    routing_auth = info.get("routing_authority", "")
    preferred    = info.get("preferred_channel", "")
    phone        = info.get("phone", "").strip()
    mobile       = info.get("mobile", "").strip()
    email        = info.get("email", "").strip()

    number = mobile or phone

    if routing_auth == ROUTING_AUTH_EO_MANUAL or preferred == CHANNEL_WHATSAPP:
        # EO: prefer WhatsApp over plain Phone
        if number:
            return "WhatsApp", _whatsapp_link(number)
        if email:
            return "Email", email
        return "Unknown", ""

    # Contractors / default: phone-first
    if number:
        return "Phone", number
    if email:
        return "Email", email
    return "Unknown", ""


def _whatsapp_link(raw_phone: str) -> str:
    """Normalise a Saudi phone number and build a wa.me deep link.

    Handles:
      05xxxxxxxx  → 96605xxxxxxxx
      009665...   → 96665...
      +9665...    → 9665...
      966...      → kept as-is
    """
    p = raw_phone.strip().replace(" ", "").replace("-", "").replace("(", "").replace(")", "")
    if p.startswith("+"):
        p = p[1:]
    if p.startswith("00966"):
        p = "966" + p[5:]
    elif p.startswith("05") and len(p) == 10:
        p = "966" + p[1:]
    elif p.startswith("5") and len(p) == 9:
        p = "966" + p
    return f"https://wa.me/{p}" if p.lstrip("0").isdigit() else raw_phone


# ═══════════════════════════════════════════════════════════════════════════════
# DUE DATE HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

_TRACK_HOURS = {
    CR_TRACK_A: CR_TRACK_A_HOURS,
    CR_TRACK_B: CR_TRACK_B_HOURS,
    CR_TRACK_C: CR_TRACK_C_HOURS,
    CR_TRACK_D: CR_TRACK_D_HOURS,
}


def due_date_for_track(track: str) -> str:
    hours = _TRACK_HOURS.get(track, CR_TRACK_C_HOURS)
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).strftime("%Y-%m-%d")


# ═══════════════════════════════════════════════════════════════════════════════
# TASK TYPE SELECTION
# ═══════════════════════════════════════════════════════════════════════════════

def task_type_for(track: str, routing_auth: str) -> Optional[str]:
    """Determine which Task Type to create, or None if no task warranted."""
    is_eo = routing_auth == ROUTING_AUTH_EO_MANUAL

    if track == CR_TRACK_A:
        return CR_TASK_WA_FOLLOWUP if is_eo else CR_TASK_PRIORITY_CALL
    if track == CR_TRACK_B:
        return CR_TASK_WA_FOLLOWUP if is_eo else CR_TASK_PRIORITY_CALL
    if track == CR_TRACK_C:
        return CR_TASK_RE_ENGAGEMENT
    if track == CR_TRACK_D:
        return CR_TASK_DATA_RECOVERY
    return None


# ═══════════════════════════════════════════════════════════════════════════════
# OPEN TASK DEDUP (per-contact)
# ═══════════════════════════════════════════════════════════════════════════════

def get_contacts_with_open_tasks() -> Dict[str, Set[str]]:
    """Return { contact_page_id: set(task_types) } for all open tasks.

    Used to prevent duplicate task creation (one open task per contact per type).
    """
    if not NOTION_DATABASE_ID_TASKS:
        logger.warning("NOTION_DATABASE_ID_TASKS not set — skipping duplicate check")
        return {}

    contact_tasks: Dict[str, Set[str]] = defaultdict(set)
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
            resp = notion_request(
                "POST",
                f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_TASKS}/query",
                json=body,
            )
            data = resp.json()
        except Exception as e:
            logger.error(f"Error fetching open tasks for dedup: {e}")
            break

        for page in data.get("results", []):
            props = page.get("properties", {})
            contact_rels = props.get(FIELD_TASK_CONTACT, {}).get("relation", [])
            task_type_sel = props.get(FIELD_TASK_TYPE, {}).get("select")
            task_type = task_type_sel.get("name", "") if task_type_sel else ""
            for rel in contact_rels:
                cid = rel.get("id")
                if cid and task_type:
                    contact_tasks[cid].add(task_type)

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info(f"Loaded open tasks for {len(contact_tasks)} contacts (dedup check)")
    return dict(contact_tasks)


# ═══════════════════════════════════════════════════════════════════════════════
# COMPANY OWNER PRELOAD
# ═══════════════════════════════════════════════════════════════════════════════

def preload_company_owners(company_ids: Set[str]) -> Dict[str, Optional[str]]:
    """Preload Primary Company Owner for relevant companies in one scan."""
    if not company_ids or not NOTION_DATABASE_ID_COMPANIES:
        return {}

    owner_map: Dict[str, Optional[str]] = {}
    cursor = None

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
            pid = page["id"]
            if pid not in company_ids:
                continue
            props = page.get("properties", {})
            owner_sel = props.get(FIELD_PRIMARY_COMPANY_OWNER, {}).get("select")
            owner_map[pid] = owner_sel.get("name") if owner_sel else None

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    return owner_map


# ═══════════════════════════════════════════════════════════════════════════════
# NOTION WRITE HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

def _rt(text: str) -> Dict:
    """Rich text property payload helper."""
    return {"rich_text": [{"text": {"content": text[:2000]}}]}


def write_back_contact_fields(
    page_id: str,
    track: str,
    next_action: str,
    due_date: str,
    automation_eligible: bool,
    dry_run: bool,
) -> bool:
    """Write Follow-up Track, Next Best Action, Next Action Due, Automation Eligible."""
    props = {
        FIELD_FOLLOWUP_TRACK:     {"select": {"name": track}},
        FIELD_NEXT_BEST_ACTION:   _rt(next_action),
        FIELD_NEXT_ACTION_DUE:    {"date": {"start": due_date}},
        FIELD_AUTOMATION_ELIGIBLE: {"checkbox": automation_eligible},
    }

    if dry_run:
        logger.debug(f"  [DRY-RUN] Would write back: {page_id} → Track {track}, Due {due_date}")
        return True

    rate_limiter.wait()
    try:
        notion_request(
            "PATCH",
            f"{NOTION_BASE_URL}/pages/{page_id}",
            json={"properties": props},
        )
        return True
    except Exception as e:
        logger.warning(f"  Write-back failed for {page_id}: {e}")
        return False


def create_channel_task(
    info: Dict,
    track: str,
    reason: str,
    next_action: str,
    due_date: str,
    task_type: str,
    company_owner: Optional[str],
    dry_run: bool,
) -> Optional[str]:
    """Create a single channel-router task in the Tasks DB.

    Returns the new page ID, or None on dry-run / error.
    """
    if not NOTION_DATABASE_ID_TASKS:
        logger.error("NOTION_DATABASE_ID_TASKS not set — cannot create tasks")
        return None

    name = info.get("name", "Unknown")
    company = info.get("company_name", "Unknown")
    routing_auth = info.get("routing_authority", "")
    source = info.get("pipeline_source", "") or info.get("primary_pipeline", "")
    channel, channel_val = resolve_channel(info)

    track_label = CR_TRACK_LABELS.get(track, track)
    task_priority = CR_TASK_PRIORITIES.get(track, "Medium")

    # Owner cascade: Company Primary → Contact Owner → None
    task_owner = company_owner or info.get("contact_owner") or None
    owner_source = "Company Primary" if company_owner else "Contact Owner"

    # Title
    emoji = {"A": "🔴", "B": "🟠", "C": "🔵", "D": "⚫"}.get(track, "")
    title = f"{emoji} [{track_label}] {task_type}: {company} — {name}"

    # Context line
    context = (
        f"Source: {source} | Track: {track} ({track_label}) | "
        f"Channel: {channel} | Reason: {reason}"
    )

    # Description with suggested message template
    first_name = name.split()[0] if name else name
    msg = CR_MESSAGE_TEMPLATES.get((track, channel), "")
    msg_filled = msg.format(name=first_name, company=company) if msg else ""

    description = (
        f"Channel Router v1.0 task for {name} at {company}.\n"
        f"Pipeline: {source} | Track {track}: {track_label}\n"
        f"Reason: {reason}\n"
        f"Next Action: {next_action}\n"
    )
    if channel_val:
        description += f"Contact via {channel}: {channel_val}\n"
    if msg_filled:
        description += f"\n── Suggested Message ──\n{msg_filled}"

    expected_outcome = {
        CR_TRACK_A: "Confirm meeting or next step within same day",
        CR_TRACK_B: "Schedule discovery call or demo within 24h",
        CR_TRACK_C: "Re-establish contact — get a reply or meeting scheduled",
        CR_TRACK_D: "Verify and correct contact data — make record actionable",
    }.get(track, "Complete outreach action")

    props: Dict = {
        FIELD_TASK_TITLE: {"title": [{"text": {"content": title[:300]}}]},
        FIELD_TASK_PRIORITY: {"select": {"name": task_priority}},
        FIELD_TASK_STATUS: {"status": {"name": "Not Started"}},
        FIELD_TASK_DUE_DATE: {"date": {"start": due_date}},
        FIELD_TASK_TYPE: {"select": {"name": task_type}},
        FIELD_TASK_CONTEXT: _rt(context),
        FIELD_TASK_DESCRIPTION: _rt(description[:1990]),
        FIELD_TASK_EXPECTED_OUTCOME: _rt(expected_outcome),
        FIELD_TASK_AUTO_CREATED: {"checkbox": True},
        FIELD_TASK_AUTOMATION_TYPE: {"select": {"name": "Channel Router"}},
        FIELD_TASK_TRIGGER_RULE: _rt(
            f"Channel Router v1.0 | {source} | Track {track} | {reason}"
        ),
        FIELD_TASK_CONTACT: {"relation": [{"id": info["page_id"]}]},
    }

    if info.get("company_ids"):
        props[FIELD_TASK_COMPANY] = {"relation": [{"id": info["company_ids"][0]}]}
    if task_owner:
        props[FIELD_TASK_OWNER] = {"select": {"name": task_owner}}
    if owner_source:
        props[FIELD_OWNER_SOURCE] = {"select": {"name": owner_source}}

    if dry_run:
        logger.info(
            f"  [DRY-RUN] Would create task: [{track}] {task_type} for {name} "
            f"at {company} (Due: {due_date})"
        )
        return None

    rate_limiter.wait()
    try:
        resp = notion_request(
            "POST",
            f"{NOTION_BASE_URL}/pages",
            json={"parent": {"database_id": NOTION_DATABASE_ID_TASKS}, "properties": props},
        )
        return resp.json().get("id")
    except Exception as e:
        logger.error(f"  Task creation failed for {name} at {company}: {e}")
        return None


# ═══════════════════════════════════════════════════════════════════════════════
# QUEUE EXPORT
# ═══════════════════════════════════════════════════════════════════════════════

def export_queues(
    eo_queue: List[Dict],
    contractor_queue: List[Dict],
    dry_run: bool,
) -> Dict[str, str]:
    """Export operator queues to JSON and CSV files.

    Files written:
      data/channel_router_whatsapp_queue.json  (EO — WhatsApp)
      data/channel_router_whatsapp_queue.csv
      data/channel_router_call_queue.json      (Contractors — Phone)
      data/channel_router_call_queue.csv

    Returns dict of { filename: row_count } for stats.
    """
    os.makedirs(DATA_DIR, exist_ok=True)

    results: Dict[str, str] = {}
    now_str = datetime.now(timezone.utc).isoformat()

    _FILES = [
        ("channel_router_whatsapp_queue", eo_queue, "EO WhatsApp Queue"),
        ("channel_router_call_queue",     contractor_queue, "Contractor Call Queue"),
    ]

    CSV_HEADERS = [
        "record_id", "contact_name", "company_name", "phone", "whatsapp_link",
        "email", "source_pipeline", "track", "track_label", "next_action",
        "due_date", "owner", "channel", "channel_value", "suggested_message", "reason",
    ]

    for stem, queue, label in _FILES:
        json_path = os.path.join(DATA_DIR, f"{stem}.json")
        csv_path  = os.path.join(DATA_DIR, f"{stem}.csv")

        export_obj = {
            "generated_at": now_str,
            "queue_type": label,
            "count": len(queue),
            "dry_run": dry_run,
            "rows": queue,
        }

        if dry_run:
            logger.info(
                f"  [DRY-RUN] Would export {len(queue)} rows → {json_path}, {csv_path}"
            )
            results[stem + ".json"] = str(len(queue))
            results[stem + ".csv"]  = str(len(queue))
            continue

        # JSON
        try:
            with open(json_path, "w", encoding="utf-8") as fh:
                json.dump(export_obj, fh, ensure_ascii=False, indent=2)
            logger.info(f"  Exported {len(queue)} rows → {json_path}")
        except Exception as e:
            logger.error(f"  JSON export failed ({stem}): {e}")

        # CSV
        try:
            with open(csv_path, "w", newline="", encoding="utf-8-sig") as fh:
                writer = csv.DictWriter(fh, fieldnames=CSV_HEADERS, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(queue)
            logger.info(f"  Exported {len(queue)} rows → {csv_path}")
        except Exception as e:
            logger.error(f"  CSV export failed ({stem}): {e}")

        results[stem + ".json"] = str(len(queue))
        results[stem + ".csv"]  = str(len(queue))

    return results


def _build_queue_row(info: Dict, track: str, reason: str, next_action: str, due_date: str) -> Dict:
    """Build one row for the operator queue export."""
    channel, channel_val = resolve_channel(info)
    name = info.get("name", "")
    company = info.get("company_name", "")
    first_name = name.split()[0] if name else name
    msg = CR_MESSAGE_TEMPLATES.get((track, channel), "")
    msg_filled = msg.format(name=first_name, company=company) if msg else ""

    return {
        "record_id":       info["page_id"],
        "contact_name":    name,
        "company_name":    company,
        "phone":           info.get("phone", ""),
        "whatsapp_link":   _whatsapp_link(info.get("mobile") or info.get("phone") or ""),
        "email":           info.get("email", ""),
        "source_pipeline": info.get("pipeline_source") or info.get("routing_authority", ""),
        "track":           track,
        "track_label":     CR_TRACK_LABELS.get(track, track),
        "next_action":     next_action,
        "due_date":        due_date,
        "owner":           info.get("contact_owner", ""),
        "channel":         channel,
        "channel_value":   channel_val,
        "suggested_message": msg_filled,
        "reason":          reason,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# STATS FILE
# ═══════════════════════════════════════════════════════════════════════════════

def write_stats(stats: Dict) -> None:
    stats["generated_at"] = datetime.now(timezone.utc).isoformat()
    try:
        with open(STATS_FILE, "w", encoding="utf-8") as fh:
            json.dump(stats, fh, indent=2)
        logger.info(f"Stats written → {STATS_FILE}")
    except Exception as e:
        logger.warning(f"Could not write stats file: {e}")


# ═══════════════════════════════════════════════════════════════════════════════
# AUTO MODE SAFETY
# ═══════════════════════════════════════════════════════════════════════════════

def _compute_auto_safety(
    failure_threshold: float,
    requested_dry_run: bool,
) -> Tuple[bool, str]:
    """
    Read prior run stats and decide whether --auto --execute should be downgraded.

    Returns (force_dry_run, reason). force_dry_run=True means auto mode has decided
    that --execute is unsafe right now and should be silently flipped to dry-run.

    Decision rules:
      - If prior stats file is missing → no guard fires (first auto run is allowed)
      - If prior total_evaluated < AUTO_MIN_SAMPLE_FOR_GUARD → no guard fires
        (too small a sample to compute a reliable failure rate)
      - If prior failure_rate >= failure_threshold → force dry-run
      - failure_rate = (writebacks_failed + tasks_errors + errors) / total_evaluated
    """
    if requested_dry_run:
        # Already dry-run by request — guard is moot
        return False, ""

    if not os.path.exists(STATS_FILE):
        return False, "no prior stats file (first auto run)"

    try:
        with open(STATS_FILE, "r", encoding="utf-8") as fh:
            prior = json.load(fh)
    except Exception as e:
        # Can't read prior stats — fail SAFE (downgrade) rather than risk a bad run
        return True, f"could not parse prior stats file: {e}"

    total = int(prior.get("total_evaluated", 0) or 0)
    if total < AUTO_MIN_SAMPLE_FOR_GUARD:
        return False, f"prior run sample too small ({total} < {AUTO_MIN_SAMPLE_FOR_GUARD}); guard not applied"

    wb_failed   = int(prior.get("writebacks_failed", 0) or 0)
    task_errors = int(prior.get("tasks_errors", 0) or 0)
    general_err = int(prior.get("errors", 0) or 0)
    failures    = wb_failed + task_errors + general_err

    rate = failures / max(total, 1)
    if rate >= failure_threshold:
        return True, (
            f"prior run failure rate {rate:.1%} >= threshold {failure_threshold:.1%} "
            f"({failures}/{total} = wb:{wb_failed}+task:{task_errors}+gen:{general_err})"
        )

    return False, f"prior failure rate {rate:.1%} below threshold {failure_threshold:.1%}"


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN ORCHESTRATION
# ═══════════════════════════════════════════════════════════════════════════════

def main() -> None:
    parser = argparse.ArgumentParser(
        description="AI Sales OS — Channel Router v1.0 (EO + Contractor execution engine)"
    )
    parser.add_argument(
        "--execute", action="store_true",
        help="Write to Notion and export queues (default: dry-run)",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Preview without writing (always safe, default if --execute not set)",
    )
    parser.add_argument("--limit", type=int, default=None, help="Cap records processed")
    parser.add_argument(
        "--track", choices=["A", "B", "C", "D"], default=None,
        help="Only process contacts classified into this track",
    )
    parser.add_argument(
        "--source", choices=["EO", "Contractor", "Muqawil"], default=None,
        help="Only process contacts from this pipeline source",
    )
    parser.add_argument(
        "--export-only", action="store_true",
        help="Export queues only — skip task creation and writeback",
    )
    parser.add_argument(
        "--queues-only", action="store_true",
        help="Alias for --export-only",
    )
    parser.add_argument(
        "--tasks-only", action="store_true",
        help="Create tasks only — skip queue export",
    )
    parser.add_argument(
        "--force-under-review", action="store_true",
        help="Also process contacts with Conflict Status = Under-Review",
    )
    # ── Auto Mode (unattended scheduled execution) ───────────────────────────
    parser.add_argument(
        "--auto", action="store_true",
        help="Enable Auto Mode safety wrapper: hard limit cap + prior-failure guard + queues-only default",
    )
    parser.add_argument(
        "--auto-max-limit", type=int, default=AUTO_DEFAULT_LIMIT,
        help=f"Hard cap on records in auto mode (default {AUTO_DEFAULT_LIMIT}, ceiling {AUTO_RAMP_MAX})",
    )
    parser.add_argument(
        "--auto-failure-threshold", type=float, default=AUTO_FAILURE_THRESHOLD,
        help=f"Prior-run failure rate above which --execute is downgraded to dry-run (default {AUTO_FAILURE_THRESHOLD})",
    )
    parser.add_argument(
        "--auto-allow-tasks", action="store_true",
        help="In auto mode, permit Mode A (task creation). Default in auto mode is queues-only.",
    )
    args = parser.parse_args()

    # --dry-run is the default unless --execute is explicitly passed
    dry_run = not args.execute

    do_tasks  = not (args.export_only or args.queues_only)
    do_queues = not args.tasks_only

    # ── Auto Mode Safety Wrapper ─────────────────────────────────────────────
    auto_safety_reason = ""
    auto_limit_capped  = False
    auto_tasks_forced_off = False
    auto_execute_downgraded = False

    if args.auto:
        # 1. Clamp limit to auto_max_limit, bounded above by AUTO_RAMP_MAX
        effective_cap = min(args.auto_max_limit, AUTO_RAMP_MAX)
        original_limit = args.limit
        if args.limit is None or args.limit > effective_cap:
            args.limit = effective_cap
            auto_limit_capped = True
            logger.info(
                f"[Auto] Hard limit cap applied: requested={original_limit or 'ALL'} → "
                f"capped at {effective_cap} (ceiling {AUTO_RAMP_MAX})"
            )

        # 2. Prior-failure guard
        force_dry_run, reason = _compute_auto_safety(
            failure_threshold=args.auto_failure_threshold,
            requested_dry_run=dry_run,
        )
        auto_safety_reason = reason
        if force_dry_run and not dry_run:
            logger.warning(f"[Auto] SAFETY DOWNGRADE — forcing dry-run: {reason}")
            dry_run = True
            auto_execute_downgraded = True
        elif reason:
            logger.info(f"[Auto] Safety check: {reason}")

        # 3. Queues-only default unless operator opted into Mode A
        if do_tasks and not args.auto_allow_tasks:
            logger.info(
                "[Auto] Queues-only mode enforced (Mode A off). "
                "Pass --auto-allow-tasks to enable task creation in auto runs."
            )
            do_tasks = False
            auto_tasks_forced_off = True

    logger.info("=" * 70)
    logger.info(
        f"CHANNEL ROUTER v1.0 | dry_run={dry_run} | auto={args.auto} | "
        f"track={args.track or 'ALL'} | source={args.source or 'ALL'} | "
        f"limit={args.limit or 'ALL'}"
    )
    logger.info(
        f"  Mode: tasks={'ON' if do_tasks else 'OFF'}, "
        f"queues={'ON' if do_queues else 'OFF'}"
    )
    if args.auto:
        logger.info(
            f"  Auto safety: limit_capped={auto_limit_capped}, "
            f"execute_downgraded={auto_execute_downgraded}, "
            f"tasks_forced_off={auto_tasks_forced_off}"
        )
    logger.info("=" * 70)

    start = time.time()

    # ── Step 1: Fetch eligible contacts ──────────────────────────────────────
    logger.info("Step 1: Fetching channel_router contacts...")
    raw_contacts = fetch_channel_router_contacts(
        source_filter=args.source,
        limit=args.limit,
        force_under_review=args.force_under_review,
    )

    if not raw_contacts:
        logger.info("No channel_router contacts found. Is pipeline_orchestrator.py run yet?")
        write_stats({"total_evaluated": 0, "note": "No eligible contacts found"})
        return

    # ── Step 2: Extract info ──────────────────────────────────────────────────
    logger.info("Step 2: Extracting contact fields...")
    contacts = [extract_contact_info(p) for p in raw_contacts]

    # ── Step 3: Preload company owners ────────────────────────────────────────
    logger.info("Step 3: Preloading company owners...")
    all_company_ids: Set[str] = set()
    for c in contacts:
        all_company_ids.update(c.get("company_ids", []))
    owner_map = preload_company_owners(all_company_ids)

    # ── Step 4: Load open tasks for dedup ────────────────────────────────────
    if do_tasks:
        logger.info("Step 4: Loading open tasks for dedup check...")
        open_tasks_by_contact = get_contacts_with_open_tasks()
    else:
        open_tasks_by_contact = {}

    # ── Step 5: Classify, writeback, create tasks, build queues ──────────────
    logger.info("Step 5: Classifying contacts and processing...")

    stats: Dict = {
        "total_evaluated": 0,
        "eo_contacts": 0,
        "contractor_contacts": 0,
        "track_a": 0, "track_b": 0, "track_c": 0, "track_d": 0,
        "tasks_created": 0,
        "tasks_skipped_dedup": 0,
        "tasks_errors": 0,
        "writebacks_ok": 0,
        "writebacks_failed": 0,
        "queue_eo_rows": 0,
        "queue_contractor_rows": 0,
        "skipped_conflict": 0,
        "skipped_missing_channel": 0,
        "errors": 0,
        # Auto mode audit trail
        "auto_mode": bool(args.auto),
        "auto_dry_run": dry_run,
        "auto_limit_capped": auto_limit_capped,
        "auto_execute_downgraded": auto_execute_downgraded,
        "auto_tasks_forced_off": auto_tasks_forced_off,
        "auto_safety_reason": auto_safety_reason,
        "auto_effective_limit": args.limit,
    }

    eo_queue: List[Dict]         = []
    contractor_queue: List[Dict] = []

    for info in contacts:
        stats["total_evaluated"] += 1
        routing_auth = info.get("routing_authority", "")
        is_eo = routing_auth == ROUTING_AUTH_EO_MANUAL

        if is_eo:
            stats["eo_contacts"] += 1
        else:
            stats["contractor_contacts"] += 1

        # ── Classify ──────────────────────────────────────────────────────────
        track, reason, next_action = classify_track(info)

        # Apply --track filter
        if args.track and track != args.track:
            continue

        track_key = f"track_{track.lower()}"
        stats[track_key] = stats.get(track_key, 0) + 1

        due_date          = due_date_for_track(track)
        automation_ok     = track not in (CR_TRACK_D,)
        company_owner     = None
        if info.get("company_ids"):
            company_owner = owner_map.get(info["company_ids"][0])

        logger.info(
            f"  [{track}] {info['name'][:30]} @ {info['company_name'][:25]} "
            f"({'EO' if is_eo else 'Contractor'}) — {reason[:60]}"
        )

        # ── Writeback to Notion ───────────────────────────────────────────────
        ok = write_back_contact_fields(
            info["page_id"], track, next_action, due_date, automation_ok, dry_run
        )
        if ok:
            stats["writebacks_ok"] += 1
        else:
            stats["writebacks_failed"] += 1

        # ── Task Creation (Mode A) ─────────────────────────────────────────────
        if do_tasks:
            task_type = task_type_for(track, routing_auth)
            if task_type:
                # Dedup check: skip if open task of same type already exists
                existing_types = open_tasks_by_contact.get(info["page_id"], set())
                if task_type in existing_types:
                    logger.debug(f"    Skipping task — open '{task_type}' already exists")
                    stats["tasks_skipped_dedup"] += 1
                else:
                    new_id = create_channel_task(
                        info, track, reason, next_action, due_date,
                        task_type, company_owner, dry_run
                    )
                    if new_id or dry_run:
                        stats["tasks_created"] += 1
                        if new_id:
                            open_tasks_by_contact.setdefault(info["page_id"], set()).add(task_type)
                    else:
                        stats["tasks_errors"] += 1

        # ── Queue Row (Mode B) ────────────────────────────────────────────────
        if do_queues:
            channel, channel_val = resolve_channel(info)
            if not channel_val and track != CR_TRACK_D:
                stats["skipped_missing_channel"] += 1
                logger.debug(f"    Skipping queue row — no valid channel for {info['name']}")
                continue

            row = _build_queue_row(info, track, reason, next_action, due_date)
            if is_eo:
                eo_queue.append(row)
                stats["queue_eo_rows"] += 1
            else:
                contractor_queue.append(row)
                stats["queue_contractor_rows"] += 1

    # ── Step 6: Export queues ────────────────────────────────────────────────
    if do_queues:
        logger.info("Step 6: Exporting operator queues...")
        export_results = export_queues(eo_queue, contractor_queue, dry_run)
        stats["queue_files"] = export_results
    else:
        logger.info("Step 6: Skipping queue export (--tasks-only mode)")

    # ── Summary ──────────────────────────────────────────────────────────────
    elapsed = time.time() - start
    stats["elapsed_seconds"] = round(elapsed, 1)

    logger.info("")
    logger.info("=" * 70)
    logger.info(f"CHANNEL ROUTER COMPLETE — {elapsed:.1f}s")
    logger.info(f"  Evaluated : {stats['total_evaluated']} contacts")
    logger.info(f"  EO        : {stats['eo_contacts']}")
    logger.info(f"  Contractors: {stats['contractor_contacts']}")
    logger.info(f"  Track A   : {stats['track_a']} (Direct Reply)")
    logger.info(f"  Track B   : {stats['track_b']} (Interested)")
    logger.info(f"  Track C   : {stats['track_c']} (Stale Re-engage)")
    logger.info(f"  Track D   : {stats['track_d']} (Bad Data)")
    logger.info(f"  Tasks created   : {stats['tasks_created']}")
    logger.info(f"  Tasks skipped (dedup): {stats['tasks_skipped_dedup']}")
    logger.info(f"  WA queue rows   : {stats['queue_eo_rows']}")
    logger.info(f"  Call queue rows : {stats['queue_contractor_rows']}")
    if dry_run:
        logger.info("  [DRY RUN — no writes committed]")
    logger.info("=" * 70)

    write_stats(stats)


if __name__ == "__main__":
    main()
