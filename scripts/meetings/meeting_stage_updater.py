#!/usr/bin/env python3
"""
AI Sales OS — Meeting Stage Updater.

Extracted from meeting_tracker.py v2.0. No business logic changes.
Handles company/contact stage propagation for meetings.
"""
import os
import sys
import logging

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.notion_helpers import update_page
from core.constants import (
    FIELD_MEETING_COMPANY,
    FIELD_COMPANY_STAGE, FIELD_MEETING_OWNER,
    COMPANY_STAGE_MEETING, COMPANY_STAGE_OPPORTUNITY,
    COMPANY_STAGE_CUSTOMER, COMPANY_STAGE_CHURNED,
)
from meeting_fetcher import (
    resolve_company_from_contact,
    fetch_company_primary_owner,
    fetch_company_current_stage,
)

logger = logging.getLogger(__name__)


# Company stages that should NOT be overwritten by "Meeting"
HIGHER_PRIORITY_STAGES = {
    COMPANY_STAGE_OPPORTUNITY,
    COMPANY_STAGE_CUSTOMER,
    COMPANY_STAGE_CHURNED,
}


def auto_link_company_on_meeting(meeting: dict, dry_run: bool = False) -> str | None:
    """
    v2.0: If a meeting has Contact(s) but no Company, resolve the Company
    from the first Contact's company relation and write it back to the meeting.
    Returns the company_id if linked (or already linked).
    """
    if meeting.get("company_ids"):
        return meeting["company_ids"][0]

    if not meeting.get("contact_ids"):
        return None

    company_id = resolve_company_from_contact(meeting["contact_ids"][0])
    if not company_id:
        return None

    if not dry_run:
        try:
            update_page(meeting["page_id"], {
                FIELD_MEETING_COMPANY: {"relation": [{"id": company_id}]}
            })
            logger.info(f"  Auto-linked Company {company_id} to meeting '{meeting['title']}'")
        except Exception as e:
            logger.warning(f"  Could not auto-link company to meeting: {e}")
            return None

    meeting["company_ids"] = [company_id]
    return company_id


def update_company_stage_to_meeting(company_id: str, dry_run: bool = False) -> bool:
    """
    v2.0: Set Company Stage \u2192 "Meeting" if current stage is lower priority.
    Does NOT overwrite Opportunity, Customer, or Churned.
    """
    current_stage = fetch_company_current_stage(company_id)
    if current_stage in HIGHER_PRIORITY_STAGES:
        logger.debug(f"  Company {company_id} stage '{current_stage}' is higher priority — not overwriting")
        return False

    if current_stage == COMPANY_STAGE_MEETING:
        return False

    if dry_run:
        logger.info(f"  [DRY RUN] Would set Company Stage \u2192 Meeting for {company_id}")
        return True

    try:
        update_page(company_id, {
            FIELD_COMPANY_STAGE: {"select": {"name": COMPANY_STAGE_MEETING}}
        })
        logger.info(f"  Updated Company Stage \u2192 Meeting for {company_id}")
        return True
    except Exception as e:
        logger.warning(f"  Could not update company stage: {e}")
        return False


def assign_meeting_owner(meeting: dict, company_id: str, dry_run: bool = False) -> bool:
    """
    v2.0: Set Meeting Owner from Primary Company Owner.
    """
    primary_owner = fetch_company_primary_owner(company_id)
    if not primary_owner:
        return False

    if dry_run:
        logger.info(f"  [DRY RUN] Would set Meeting Owner \u2192 {primary_owner} for '{meeting['title']}'")
        return True

    try:
        update_page(meeting["page_id"], {
            FIELD_MEETING_OWNER: {"select": {"name": primary_owner}}
        })
        logger.info(f"  Set Meeting Owner \u2192 {primary_owner} for '{meeting['title']}'")
        return True
    except Exception as e:
        logger.warning(f"  Could not set meeting owner: {e}")
        return False
