#!/usr/bin/env python3
"""Company-level task creation for the Action Engine."""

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
from task_types import AI_PRIORITY_TO_TASK_PRIORITY

NOTION_DATABASE_ID_TASKS = os.getenv("NOTION_DATABASE_ID_TASKS")

logger = logging.getLogger(__name__)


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
