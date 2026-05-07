#!/usr/bin/env python3
"""Meeting analyzer — follow-up task creation module."""

import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import sys
import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, List

sys.path.insert(0, os.path.dirname(__file__))
from core.notion_helpers import (
    create_page,
)
from core.constants import (
    FIELD_TASK_TITLE, FIELD_TASK_PRIORITY, FIELD_TASK_STATUS,
    FIELD_TASK_DUE_DATE, FIELD_TASK_TYPE, FIELD_TASK_CONTEXT,
    FIELD_TASK_EXPECTED_OUTCOME, FIELD_TASK_CONTACT, FIELD_TASK_COMPANY,
    FIELD_TASK_AUTO_CREATED,
)

NOTION_DATABASE_ID_TASKS = os.getenv("NOTION_DATABASE_ID_TASKS")

logger = logging.getLogger(__name__)


def create_follow_up_task(
    analysis: Dict,
    meeting_title: str,
    contact_ids: List[str],
    company_ids: List[str],
    dry_run: bool = False,
) -> bool:
    """Create a follow-up task if the analysis recommends one."""
    task_info = analysis.get("follow_up_task", {})
    if not task_info or not task_info.get("needed"):
        return False

    if not NOTION_DATABASE_ID_TASKS:
        logger.warning("NOTION_DATABASE_ID_TASKS not set — cannot create task")
        return False

    due_days = task_info.get("due_days", 3)
    due_date = (datetime.now(timezone.utc) + timedelta(days=due_days)).strftime("%Y-%m-%d")

    properties = {
        FIELD_TASK_TITLE: {
            "title": [{"text": {"content": task_info.get("title", f"Follow-up: {meeting_title}")[:100]}}]
        },
        FIELD_TASK_PRIORITY: {"select": {"name": task_info.get("priority", "High")}},
        FIELD_TASK_STATUS: {"status": {"name": "Not Started"}},
        FIELD_TASK_DUE_DATE: {"date": {"start": due_date}},
        FIELD_TASK_AUTO_CREATED: {"checkbox": True},
    }

    # Task Type
    task_type = task_info.get("type", "Follow-up")
    if task_type:
        properties[FIELD_TASK_TYPE] = {"select": {"name": task_type}}

    # Context
    context = task_info.get("context", "")
    if context:
        properties[FIELD_TASK_CONTEXT] = {
            "rich_text": [{"text": {"content": context[:2000]}}]
        }

    # Expected Outcome
    expected = task_info.get("expected_outcome", "")
    if expected:
        properties[FIELD_TASK_EXPECTED_OUTCOME] = {
            "rich_text": [{"text": {"content": expected[:2000]}}]
        }

    # Link to contact
    if contact_ids:
        properties[FIELD_TASK_CONTACT] = {
            "relation": [{"id": contact_ids[0]}]
        }

    # Link to company
    if company_ids:
        properties[FIELD_TASK_COMPANY] = {
            "relation": [{"id": company_ids[0]}]
        }

    if dry_run:
        logger.info(f"  [DRY RUN] Would create task: {task_info.get('title', 'follow-up')} "
                     f"| Priority: {task_info.get('priority')} | Due: {due_date}")
        return True

    try:
        page_id = create_page(NOTION_DATABASE_ID_TASKS, properties)
        logger.info(f"  Created follow-up task → {page_id}")
        return True
    except Exception as e:
        logger.error(f"  Failed to create task: {e}")
        return False
