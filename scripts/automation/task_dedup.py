"""
Dedup logic for auto_tasks.py refactor.

Contains:
  - get_companies_with_open_tasks()
"""

import logging
import os
from collections import defaultdict
from typing import Dict, Set

from core.constants import (
    FIELD_TASK_COMPANY,
    FIELD_TASK_TYPE,
    FIELD_TASK_STATUS,
)
from core.notion_helpers import NOTION_BASE_URL, notion_request, rate_limiter

logger = logging.getLogger(__name__)
NOTION_DATABASE_ID_TASKS = os.getenv("NOTION_DATABASE_ID_TASKS")


def get_companies_with_open_tasks() -> Dict[str, Set[str]]:
    """Return mapping of Company page ID → set of open Task Types.

    v2.0: Deduplicates at the COMPANY level, not contact level.
    A company that already has an open "Follow-up" task won't get another one.
    """
    if not NOTION_DATABASE_ID_TASKS:
        logger.warning("NOTION_DATABASE_ID_TASKS not set — skipping duplicate check")
        return {}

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
            resp = notion_request(
                "POST",
                f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_TASKS}/query",
                json=body,
            )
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
