"""
⚠️ DEPRECATED — Do NOT import in new code.

This module is a historical extraction artifact from a previous refactoring attempt.
It is NOT the current runtime source of truth. All functions here exist in
auto_tasks.py, which is the canonical runtime module.

Status: Retained temporarily for reconciliation reference only.
Canonical source: auto_tasks.py
Migration target: Will be deleted after auto_tasks.py refactor completes.
"""

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Set

from core.constants import (
    FIELD_ACTION_READY,
    FIELD_EMAIL_OPEN_COUNT,
    FIELD_MULTI_OPEN_TRIGGERED,
    FIELD_OPEN_INTENT_TIER,
    FIELD_OPEN_INTENT_SCORE,
    FIELD_REPLIED,
    FIELD_TASK_CONTACT,
    FIELD_TASK_TYPE,
    FIELD_TASK_TITLE,
    FIELD_TASK_PRIORITY,
    FIELD_TASK_STATUS,
    FIELD_TASK_DUE_DATE,
    FIELD_TASK_CONTEXT,
    FIELD_TASK_DESCRIPTION,
    FIELD_TASK_EXPECTED_OUTCOME,
    FIELD_TASK_AUTO_CREATED,
    FIELD_TASK_AUTOMATION_TYPE,
    FIELD_TASK_TRIGGER_RULE,
    FIELD_TASK_COMPANY,
    FIELD_TASK_OWNER,
    FIELD_OWNER_SOURCE,
    OPEN_INTENT_TIER_L2,
    OPEN_INTENT_TIER_L3,
    OPEN_INTENT_TIER_L4,
)
from core.notion_helpers import NOTION_BASE_URL, NOTION_DATABASE_ID_CONTACTS, notion_request, rate_limiter
from task_types import (
    OPEN_INTENT_CHANNEL_MAP,
    OPEN_INTENT_DEDUP_HOURS,
    OPEN_INTENT_DEFAULT_CHANNEL,
    OPEN_INTENT_PRIORITY,
    OPEN_INTENT_SLA,
    OPEN_INTENT_TASK_TYPES,
)

logger = logging.getLogger(__name__)
NOTION_DATABASE_ID_TASKS = os.getenv("NOTION_DATABASE_ID_TASKS")


def get_open_intent_rule(tier: str, multi_open_triggered: bool,
                         recommended_channel: str) -> Optional[Dict]:
    """Build an Open-Intent task rule from V12 signal fields."""
    tier = (tier or "").strip()
    recommended_channel = (recommended_channel or "").strip()

    if tier in OPEN_INTENT_SLA:
        sla_key = tier
    elif multi_open_triggered:
        sla_key = "MULTI_OPEN"
    else:
        return None

    sla_hours = OPEN_INTENT_SLA[sla_key]
    priority = OPEN_INTENT_PRIORITY[sla_key]

    channel = recommended_channel if recommended_channel in OPEN_INTENT_CHANNEL_MAP \
        else OPEN_INTENT_DEFAULT_CHANNEL
    task_type, action, icon = OPEN_INTENT_CHANNEL_MAP[channel]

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


def fetch_opened_no_reply_contacts() -> List[Dict]:
    """Rule 3: Find contacts who opened an email but never replied."""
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
    """V12 Signal Hierarchy — fetch contacts whose engagement has fired Open Intent."""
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
    """72h contact-level dedup for Open-Intent tasks."""
    if not NOTION_DATABASE_ID_TASKS:
        logger.warning("NOTION_DATABASE_ID_TASKS not set — skipping Open Intent dedup")
        return {}

    cutoff = datetime.now(timezone.utc) - timedelta(hours=OPEN_INTENT_DEDUP_HOURS)
    cutoff_iso = cutoff.isoformat()

    contact_tasks: Dict[str, Set[str]] = {}
    cursor = None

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
                    if cid not in contact_tasks:
                        contact_tasks[cid] = set()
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
    """Create a per-contact Open-Intent task."""
    if not NOTION_DATABASE_ID_TASKS:
        logger.error("NOTION_DATABASE_ID_TASKS not set!")
        return None

    due_date = (datetime.now(timezone.utc) + timedelta(hours=rule["sla_hours"])).strftime("%Y-%m-%d")
    company_name = contact_info.get("company_name") or "Unknown"
    title = rule["title_template"].format(
        name=contact_info["name"], company=company_name
    )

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
