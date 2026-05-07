#!/usr/bin/env python3
"""
AI Sales OS — Stale Deal Detection.

Extracted from opportunity_manager.py v2.0. No business logic changes.
Detects deals not updated in STALE_DEAL_DAYS and creates follow-up tasks.
"""
import os
import sys
import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, List

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.notion_helpers import update_page, create_page
from core.constants import (
    FIELD_OPP_DEAL_HEALTH,
    OPP_HEALTH_GREEN, OPP_HEALTH_YELLOW,
    STALE_DEAL_DAYS,
    FIELD_TASK_TITLE, FIELD_TASK_PRIORITY, FIELD_TASK_STATUS,
    FIELD_TASK_DUE_DATE, FIELD_TASK_TYPE, FIELD_TASK_CONTACT,
    FIELD_TASK_COMPANY, FIELD_TASK_OPPORTUNITY, FIELD_TASK_CONTEXT,
    FIELD_TASK_EXPECTED_OUTCOME, FIELD_TASK_AUTO_CREATED,
    FIELD_TASK_AUTOMATION_TYPE, FIELD_TASK_OWNER, FIELD_OWNER_SOURCE,
    TASK_STATUS_NOT_STARTED,
)
from opp_fetcher import fetch_company_info

logger = logging.getLogger(__name__)

NOTION_DATABASE_ID_TASKS = os.getenv("NOTION_DATABASE_ID_TASKS")


def detect_stale_deals(opportunities: List[Dict], dry_run: bool = False) -> Dict:
    """Find deals that haven't been updated in STALE_DEAL_DAYS days."""
    stale_stats = {"stale_count": 0, "tasks_created": 0, "health_updated": 0}
    cutoff = datetime.now(timezone.utc) - timedelta(days=STALE_DEAL_DAYS)

    for opp in opportunities:
        if not opp.get("last_edited"):
            continue

        try:
            last_edit = datetime.fromisoformat(opp["last_edited"].replace("Z", "+00:00"))
        except Exception:
            continue

        if last_edit > cutoff:
            continue

        stale_stats["stale_count"] += 1
        logger.warning(
            f"  STALE DEAL: {opp['title']} | Stage: {opp['stage']} "
            f"| Last updated: {opp['last_edited'][:10]}"
        )

        if opp.get("health") == OPP_HEALTH_GREEN:
            if not dry_run:
                try:
                    update_page(opp["page_id"], {
                        FIELD_OPP_DEAL_HEALTH: {"select": {"name": OPP_HEALTH_YELLOW}},
                    })
                    stale_stats["health_updated"] += 1
                except Exception as e:
                    logger.error(f"  Failed to update deal health: {e}")
            else:
                logger.info(f"  [DRY RUN] Would set deal health to Yellow")
                stale_stats["health_updated"] += 1

        if NOTION_DATABASE_ID_TASKS and opp.get("company_ids"):
            task_created = create_stale_deal_task(opp, dry_run)
            if task_created:
                stale_stats["tasks_created"] += 1

    return stale_stats


def create_stale_deal_task(opp: Dict, dry_run: bool = False) -> bool:
    """Create a follow-up task for a stale deal.
    v2.0: Task Owner from Primary Company Owner, linked to Company.
    """
    title = f"STALE DEAL: Follow up on {opp['title']}"
    due = (datetime.now(timezone.utc) + timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%S.000+00:00")
    context = (
        f"This deal ({opp['stage']}) has not been updated in {STALE_DEAL_DAYS}+ days. "
        f"Follow up with the company to check status and update the opportunity."
    )

    properties = {
        FIELD_TASK_TITLE: {"title": [{"text": {"content": title[:100]}}]},
        FIELD_TASK_PRIORITY: {"select": {"name": "High"}},
        FIELD_TASK_STATUS: {"status": {"name": TASK_STATUS_NOT_STARTED}},
        FIELD_TASK_DUE_DATE: {"date": {"start": due}},
        FIELD_TASK_TYPE: {"select": {"name": "Follow-up"}},
        FIELD_TASK_CONTEXT: {"rich_text": [{"text": {"content": context}}]},
        FIELD_TASK_EXPECTED_OUTCOME: {
            "rich_text": [{"text": {"content": "Update opportunity status and next steps"}}]
        },
        FIELD_TASK_AUTO_CREATED: {"checkbox": True},
        FIELD_TASK_AUTOMATION_TYPE: {"select": {"name": "Stale Deal Alert"}},
    }

    if opp.get("company_ids"):
        properties[FIELD_TASK_COMPANY] = {"relation": [{"id": opp["company_ids"][0]}]}

        company_info = fetch_company_info(opp["company_ids"][0])
        if company_info and company_info.get("primary_owner"):
            properties[FIELD_TASK_OWNER] = {"select": {"name": company_info["primary_owner"]}}
            properties[FIELD_OWNER_SOURCE] = {"select": {"name": "Company Primary"}}

    if opp.get("contact_ids"):
        properties[FIELD_TASK_CONTACT] = {"relation": [{"id": opp["contact_ids"][0]}]}

    properties[FIELD_TASK_OPPORTUNITY] = {"relation": [{"id": opp["page_id"]}]}

    if dry_run:
        logger.info(f"  [DRY RUN] Would create stale deal task: {title}")
        return True

    try:
        create_page(NOTION_DATABASE_ID_TASKS, properties)
        logger.info(f"  Created stale deal task: {title}")
        return True
    except Exception as e:
        logger.error(f"  Failed to create stale deal task: {e}")
        return False
