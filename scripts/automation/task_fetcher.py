#!/usr/bin/env python3
"""Task fetch and read-only helpers for the Action Engine."""

import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import sys
import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Set
from collections import defaultdict

sys.path.insert(0, os.path.dirname(__file__))
from core.notion_helpers import (
    rate_limiter,
    notion_request,
    NOTION_BASE_URL,
    NOTION_DATABASE_ID_CONTACTS,
)
from core.constants import (
    FIELD_ACTION_READY, FIELD_LEAD_SCORE, SCORE_WARM,
    FIELD_EMAIL_OPEN_COUNT, FIELD_REPLIED,
    FIELD_OPEN_INTENT_TIER, FIELD_MULTI_OPEN_TRIGGERED,
    FIELD_OPEN_INTENT_SCORE,
    OPEN_INTENT_TIER_L2, OPEN_INTENT_TIER_L3, OPEN_INTENT_TIER_L4,
    FIELD_TASK_CONTACT, FIELD_TASK_TYPE,
    FIELD_TASK_STATUS, FIELD_TASK_DUE_DATE,
)
from task_types import (
    OPEN_INTENT_TASK_TYPES,
    OPEN_INTENT_DEDUP_HOURS,
)

NOTION_DATABASE_ID_TASKS = os.getenv("NOTION_DATABASE_ID_TASKS")

logger = logging.getLogger(__name__)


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


def fetch_opened_no_reply_contacts() -> List[Dict]:
    """
    Rule 3: Find contacts who opened an email (Email Open Count >= 1) but never replied.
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


def fetch_open_intent_contacts() -> List[Dict]:
    """
    V12 Signal Hierarchy — fetch contacts whose engagement has fired Open Intent.

    Qualifies when ANY of:
      - Open Intent Tier in {L2, L3, L4}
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
