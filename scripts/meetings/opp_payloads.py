#!/usr/bin/env python3
"""
AI Sales OS — Opportunity Payload Builder.

Extracted from opportunity_manager.py v2.0. No business logic changes.
"""
import os
import sys
import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.notion_helpers import create_page, update_page
from core.constants import (
    FIELD_OPP_NAME, FIELD_OPP_STAGE, FIELD_OPP_DEAL_HEALTH,
    FIELD_OPP_PROBABILITY, FIELD_OPP_NEXT_ACTION, FIELD_OPP_CONTACT,
    FIELD_OPP_COMPANY, FIELD_OPP_RECORD_SOURCE, FIELD_OPP_EXPECTED_CLOSE,
    FIELD_OPP_STAKEHOLDER_CONTACTS,
    FIELD_OPP_COMPANY_OWNER_SNAPSHOT, FIELD_OPP_BUYING_COMMITTEE_SIZE,
    FIELD_OPP_DECISION_MAKER_IDENTIFIED, FIELD_OPP_REVENUE_PRIORITY,
    OPP_STAGE_DISCOVERY,
    OPP_HEALTH_GREEN,
    STAGE_ADVANCE_MAP, STAGE_PROBABILITY,
    FIELD_MEETING_OPPORTUNITY,
    FIELD_OPPORTUNITY_CREATED,
    TIER_HOT, TIER_WARM,
)

logger = logging.getLogger(__name__)

NOTION_DATABASE_ID_OPPORTUNITIES = os.getenv("NOTION_DATABASE_ID_OPPORTUNITIES")


def create_opportunity(
    company_id: str,
    company_info: Optional[Dict],
    meetings: List[Dict],
    all_contact_ids: List[str],
    stakeholder_infos: List[Dict],
    dry_run: bool = False,
) -> Optional[str]:
    """Create ONE Opportunity for a Company from its positive meetings.
    v2.0: Company-Centric naming, stakeholder tracking, owner snapshot.
    """
    if not NOTION_DATABASE_ID_OPPORTUNITIES:
        logger.error("NOTION_DATABASE_ID_OPPORTUNITIES not set")
        return None

    company_name = company_info["name"] if company_info else "Unknown"
    primary_owner = company_info.get("primary_owner", "") if company_info else ""

    best_meeting_type = ""
    latest_next_steps = ""
    latest_scheduled = ""
    for m in meetings:
        mt = m.get("meeting_type", "")
        if mt in STAGE_ADVANCE_MAP:
            if not best_meeting_type or \
               list(STAGE_ADVANCE_MAP.keys()).index(mt) > list(STAGE_ADVANCE_MAP.keys()).index(best_meeting_type):
                best_meeting_type = mt
        if m.get("next_steps"):
            latest_next_steps = m["next_steps"]
        sd = m.get("scheduled_date", "")
        if sd > latest_scheduled:
            latest_scheduled = sd

    initial_stage = STAGE_ADVANCE_MAP.get(best_meeting_type, OPP_STAGE_DISCOVERY)
    probability = STAGE_PROBABILITY.get(initial_stage, "25%")

    best_ai_prob = max(
        (s.get("ai_close_probability", 0) or 0 for s in stakeholder_infos if s),
        default=0,
    )
    if best_ai_prob > 0:
        ai_prob_label = (
            "90%" if best_ai_prob >= 80 else
            "75%" if best_ai_prob >= 60 else
            "50%" if best_ai_prob >= 40 else
            "25%" if best_ai_prob >= 20 else
            "10%"
        )
        prob_order = ["10%", "25%", "50%", "75%", "90%"]
        if prob_order.index(ai_prob_label) > prob_order.index(probability):
            logger.info(
                f"  [Reply Intel] AI Close Probability {best_ai_prob}% \u2192 "
                f"upgrading opportunity probability {probability} \u2192 {ai_prob_label}"
            )
            probability = ai_prob_label

    opp_name = f"{company_name} \u2014 {initial_stage}"

    try:
        if latest_scheduled:
            base = datetime.fromisoformat(latest_scheduled[:10])
        else:
            base = datetime.now(timezone.utc)
        expected_close = (base + timedelta(days=90)).strftime("%Y-%m-%d")
    except Exception:
        expected_close = (datetime.now(timezone.utc) + timedelta(days=90)).strftime("%Y-%m-%d")

    stakeholder_names = [s["name"] for s in stakeholder_infos if s]
    stakeholder_summary = ", ".join(stakeholder_names) if stakeholder_names else ""

    decision_maker_found = any(
        s.get("seniority", "") in ("C-Suite", "VP", "Director", "Owner", "Founder", "Partner")
        for s in stakeholder_infos if s
    )

    best_tier = ""
    for s in stakeholder_infos:
        if s and s.get("tier") == TIER_HOT:
            best_tier = TIER_HOT
            break
        if s and s.get("tier") == TIER_WARM and best_tier != TIER_HOT:
            best_tier = TIER_WARM

    revenue_priority = "Tier 1" if best_tier == TIER_HOT else "Tier 2" if best_tier == TIER_WARM else "Tier 3"

    properties = {
        FIELD_OPP_NAME: {"title": [{"text": {"content": opp_name[:100]}}]},
        FIELD_OPP_STAGE: {"status": {"name": initial_stage}},
        FIELD_OPP_PROBABILITY: {"select": {"name": probability}},
        FIELD_OPP_DEAL_HEALTH: {"select": {"name": OPP_HEALTH_GREEN}},
        FIELD_OPP_EXPECTED_CLOSE: {"date": {"start": expected_close}},
        FIELD_OPP_RECORD_SOURCE: {"select": {"name": "Apollo"}},
        FIELD_OPP_BUYING_COMMITTEE_SIZE: {"number": len(all_contact_ids)},
        FIELD_OPP_DECISION_MAKER_IDENTIFIED: {"checkbox": decision_maker_found},
        FIELD_OPP_REVENUE_PRIORITY: {"select": {"name": revenue_priority}},
    }

    if primary_owner:
        properties[FIELD_OPP_COMPANY_OWNER_SNAPSHOT] = {
            "rich_text": [{"text": {"content": primary_owner}}]
        }

    if stakeholder_summary:
        properties[FIELD_OPP_STAKEHOLDER_CONTACTS] = {
            "rich_text": [{"text": {"content": stakeholder_summary[:2000]}}]
        }

    if latest_next_steps:
        properties[FIELD_OPP_NEXT_ACTION] = {
            "rich_text": [{"text": {"content": latest_next_steps[:2000]}}]
        }

    properties[FIELD_OPP_COMPANY] = {"relation": [{"id": company_id}]}

    if all_contact_ids:
        properties[FIELD_OPP_CONTACT] = {"relation": [{"id": all_contact_ids[0]}]}

    if dry_run:
        logger.info(
            f"  [DRY RUN] Would create opportunity: {opp_name} "
            f"| Stage: {initial_stage} | Close: {expected_close} "
            f"| Stakeholders: {len(all_contact_ids)} | Owner: {primary_owner}"
        )
        return "dry-run-id"

    try:
        page_id = create_page(NOTION_DATABASE_ID_OPPORTUNITIES, properties)
        logger.info(
            f"  Created opportunity: {opp_name} \u2192 {page_id} "
            f"| Stakeholders: {len(all_contact_ids)} | Owner: {primary_owner}"
        )
        return page_id
    except Exception as e:
        logger.error(f"  Failed to create opportunity '{opp_name}': {e}")
        return None


def link_meeting_to_opportunity(meeting_id: str, opp_id: str, dry_run: bool = False) -> bool:
    """Link the meeting record to the opportunity."""
    if dry_run:
        return True
    try:
        update_page(meeting_id, {
            FIELD_MEETING_OPPORTUNITY: {"relation": [{"id": opp_id}]}
        })
        return True
    except Exception as e:
        logger.warning(f"Could not link meeting to opportunity: {e}")
        return False


def update_contact_opportunity_created(contact_id: str, dry_run: bool = False) -> bool:
    """Set Opportunity Created = True on the contact."""
    if dry_run:
        return True
    try:
        update_page(contact_id, {
            FIELD_OPPORTUNITY_CREATED: {"checkbox": True}
        })
        return True
    except Exception as e:
        logger.warning(f"Could not update contact opportunity flag: {e}")
        return False
