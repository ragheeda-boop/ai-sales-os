"""
⚠️ DEPRECATED — Do NOT import in new code.

This module is a historical extraction artifact from a previous refactoring attempt.
It is NOT the current runtime source of truth. The payload builder abstraction here
is incompatible with auto_tasks.py's inline write paths (which include AI override,
Reply Intelligence, and CPS context logic that this module cannot express).

Status: Retained temporarily for reconciliation reference only.
Canonical source: auto_tasks.py (create_company_task, create_open_intent_task)
Migration target: Will be deleted after auto_tasks.py refactor completes.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from core.constants import (
    FIELD_TASK_TITLE,
    FIELD_TASK_PRIORITY,
    FIELD_TASK_STATUS,
    FIELD_TASK_DUE_DATE,
    FIELD_TASK_TYPE,
    FIELD_TASK_CONTEXT,
    FIELD_TASK_DESCRIPTION,
    FIELD_TASK_EXPECTED_OUTCOME,
    FIELD_TASK_AUTO_CREATED,
    FIELD_TASK_AUTOMATION_TYPE,
    FIELD_TASK_TRIGGER_RULE,
    FIELD_TASK_CONTACT,
    FIELD_TASK_COMPANY,
    FIELD_TASK_OWNER,
    FIELD_OWNER_SOURCE,
)
from task_types import TASK_STATUS_NOT_STARTED

logger = logging.getLogger(__name__)


def build_base_task_props(
    title: str,
    priority: str,
    task_type: str,
    sla_hours: int,
    expected_outcome: str,
    automation_type: str,
    trigger_rule: str,
    contact_page_id: str,
    company_ids: Optional[List[str]] = None,
    task_owner: Optional[str] = None,
    owner_source: Optional[str] = None,
) -> Dict:
    """Build the base Notion task properties dict.

    Shared by both CPS-driven and Open-Intent task creation.
    """
    due_date = (datetime.now(timezone.utc) + timedelta(hours=sla_hours)).strftime("%Y-%m-%d")

    props = {
        FIELD_TASK_TITLE: {"title": [{"text": {"content": title[:300]}}]},
        FIELD_TASK_PRIORITY: {"select": {"name": priority}},
        FIELD_TASK_STATUS: {"status": {"name": TASK_STATUS_NOT_STARTED}},
        FIELD_TASK_DUE_DATE: {"date": {"start": due_date}},
        FIELD_TASK_TYPE: {"select": {"name": task_type}},
        FIELD_TASK_AUTO_CREATED: {"checkbox": True},
        FIELD_TASK_AUTOMATION_TYPE: {"select": {"name": automation_type}},
        FIELD_TASK_TRIGGER_RULE: {"rich_text": [{"text": {"content": trigger_rule[:2000]}}]},
        FIELD_TASK_CONTACT: {"relation": [{"id": contact_page_id}]},
    }

    if expected_outcome:
        props[FIELD_TASK_EXPECTED_OUTCOME] = {"rich_text": [{"text": {"content": expected_outcome[:2000]}}]}

    if company_ids:
        props[FIELD_TASK_COMPANY] = {"relation": [{"id": company_ids[0]}]}

    if task_owner:
        props[FIELD_TASK_OWNER] = {"select": {"name": task_owner}}

    if owner_source:
        props[FIELD_OWNER_SOURCE] = {"select": {"name": owner_source}}

    return props


def add_description_and_context(
    props: Dict,
    description: str,
    context: str,
) -> Dict:
    """Add description and context fields to an existing props dict."""
    if description:
        props[FIELD_TASK_DESCRIPTION] = {"rich_text": [{"text": {"content": description[:2000]}}]}
    if context:
        props[FIELD_TASK_CONTEXT] = {"rich_text": [{"text": {"content": context[:2000]}}]}
    return props
