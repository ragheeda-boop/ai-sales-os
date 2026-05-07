#!/usr/bin/env python3
"""Meeting analyzer — Notion payload builders for meetings and contacts."""

import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import sys
import logging
from datetime import datetime, timezone
from typing import Dict

sys.path.insert(0, os.path.dirname(__file__))
from core.notion_helpers import (
    update_page,
)
from core.constants import (
    FIELD_STAGE, FIELD_LAST_CONTACTED,
    FIELD_CONTACT_RESPONDED, FIELD_MEETING_BOOKED,
    FIELD_MEETING_OUTCOME, FIELD_MEETING_KEY_TAKEAWAYS,
    FIELD_MEETING_DECISION, FIELD_MEETING_NEXT_STEPS,
    MEETING_OUTCOME_POSITIVE, MEETING_OUTCOME_NEUTRAL,
    MEETING_OUTCOME_NEGATIVE, MEETING_OUTCOME_NO_SHOW,
)

logger = logging.getLogger(__name__)


def update_meeting_with_analysis(meeting_page_id: str, analysis: Dict, dry_run: bool = False) -> bool:
    """Write AI analysis results back to the Meeting record in Notion."""
    outcome = analysis.get("outcome", "Neutral")

    # Validate outcome is a valid option
    valid_outcomes = {MEETING_OUTCOME_POSITIVE, MEETING_OUTCOME_NEUTRAL,
                      MEETING_OUTCOME_NEGATIVE, MEETING_OUTCOME_NO_SHOW}
    if outcome not in valid_outcomes:
        outcome = MEETING_OUTCOME_NEUTRAL

    properties = {
        FIELD_MEETING_OUTCOME: {"select": {"name": outcome}},
    }

    # Key Takeaways
    takeaways = analysis.get("key_takeaways", "")
    if takeaways:
        properties[FIELD_MEETING_KEY_TAKEAWAYS] = {
            "rich_text": [{"text": {"content": takeaways[:2000]}}]
        }

    # Decision Made
    decision = analysis.get("decision_made", "")
    if decision:
        properties[FIELD_MEETING_DECISION] = {
            "rich_text": [{"text": {"content": decision[:2000]}}]
        }

    # Next Steps
    next_steps = analysis.get("next_steps", "")
    if next_steps:
        properties[FIELD_MEETING_NEXT_STEPS] = {
            "rich_text": [{"text": {"content": next_steps[:2000]}}]
        }

    if dry_run:
        logger.info(f"  [DRY RUN] Would update meeting with: outcome={outcome}")
        return True

    try:
        update_page(meeting_page_id, properties)
        logger.info(f"  Updated meeting: outcome={outcome}")
        return True
    except Exception as e:
        logger.error(f"  Failed to update meeting: {e}")
        return False


def update_contact_from_analysis(contact_id: str, analysis: Dict, dry_run: bool = False) -> bool:
    """Update contact fields based on meeting analysis."""
    properties = {
        FIELD_CONTACT_RESPONDED: {"checkbox": True},
        FIELD_MEETING_BOOKED: {"checkbox": True},
        FIELD_LAST_CONTACTED: {
            "date": {"start": datetime.now(timezone.utc).strftime("%Y-%m-%d")}
        },
    }

    # Update stage if analysis suggests it
    new_stage = analysis.get("contact_stage")
    if new_stage and new_stage in {"Lead", "Prospect", "Engaged", "Customer"}:
        properties[FIELD_STAGE] = {"select": {"name": new_stage}}

    if dry_run:
        logger.info(f"  [DRY RUN] Would update contact {contact_id}: "
                     f"stage={new_stage or 'no change'}")
        return True

    try:
        update_page(contact_id, properties)
        logger.info(f"  Updated contact {contact_id}")
        return True
    except Exception as e:
        logger.error(f"  Failed to update contact {contact_id}: {e}")
        return False
