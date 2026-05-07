#!/usr/bin/env python3
"""Open-Intent task creation for the Action Engine."""

import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import sys
import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

sys.path.insert(0, os.path.dirname(__file__))
from core.notion_helpers import (
    rate_limiter,
    notion_request,
    NOTION_BASE_URL,
)
from core.constants import (
    FIELD_TASK_TITLE, FIELD_TASK_PRIORITY, FIELD_TASK_STATUS,
    FIELD_TASK_DUE_DATE, FIELD_TASK_TYPE, FIELD_TASK_CONTEXT,
    FIELD_TASK_DESCRIPTION, FIELD_TASK_EXPECTED_OUTCOME,
    FIELD_TASK_AUTO_CREATED, FIELD_TASK_AUTOMATION_TYPE,
    FIELD_TASK_TRIGGER_RULE, FIELD_TASK_CONTACT, FIELD_TASK_COMPANY,
    FIELD_TASK_OWNER, FIELD_OWNER_SOURCE,
)

NOTION_DATABASE_ID_TASKS = os.getenv("NOTION_DATABASE_ID_TASKS")

logger = logging.getLogger(__name__)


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
