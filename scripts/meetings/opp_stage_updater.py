#!/usr/bin/env python3
"""
AI Sales OS — Opportunity Stage Updater.

Extracted from opportunity_manager.py v2.0. No business logic changes.
Handles opportunity stage advancement, stakeholder updates, and company stage transitions.
"""
import os
import sys
import logging

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.notion_helpers import notion_request, update_page, NOTION_BASE_URL
from core.constants import (
    FIELD_COMPANY_STAGE,
    FIELD_OPP_STAGE, FIELD_OPP_PROBABILITY,
    FIELD_OPP_BUYING_COMMITTEE_SIZE,
    OPP_STAGE_DISCOVERY, OPP_STAGE_PROPOSAL, OPP_STAGE_NEGOTIATION,
    COMPANY_STAGE_OPPORTUNITY,
    STAGE_ADVANCE_MAP, STAGE_PROBABILITY,
    STAGE_TERMINAL, is_stage_regression,
)

logger = logging.getLogger(__name__)


def update_company_stage_to_opportunity(company_id: str, dry_run: bool = False) -> bool:
    """Set Company Stage = Opportunity when an opportunity is created.
    Conflict Guard: reads current stage first, skips if terminal (Customer/
    Churned/Archived) or if the transition would be a regression.
    """
    current_stage = ""
    try:
        resp = notion_request("GET", f"{NOTION_BASE_URL}/pages/{company_id}")
        cur_props = resp.json().get("properties", {})
        cur_sel = cur_props.get(FIELD_COMPANY_STAGE, {}).get("select")
        if cur_sel:
            current_stage = cur_sel.get("name", "") or ""
    except Exception as e:
        logger.warning(f"[Conflict Guard] Could not read current stage for {company_id}: {e}")

    if current_stage in STAGE_TERMINAL:
        logger.info(
            f"[Conflict Guard] Skipping stage \u2192 Opportunity for {company_id}: "
            f"current '{current_stage}' is terminal"
        )
        return False

    if is_stage_regression(current_stage, COMPANY_STAGE_OPPORTUNITY):
        logger.info(
            f"[Conflict Guard] Prevented stage regression for {company_id}: "
            f"{current_stage} \u2192 {COMPANY_STAGE_OPPORTUNITY}"
        )
        return False

    if current_stage == COMPANY_STAGE_OPPORTUNITY:
        return True

    if dry_run:
        logger.info(
            f"  [DRY RUN] Would update Company Stage \u2192 Opportunity for {company_id} "
            f"(was: {current_stage or 'empty'})"
        )
        return True
    try:
        update_page(company_id, {
            FIELD_COMPANY_STAGE: {"select": {"name": COMPANY_STAGE_OPPORTUNITY}}
        })
        logger.info(
            f"  Updated Company Stage \u2192 Opportunity for {company_id} "
            f"(was: {current_stage or 'empty'})"
        )
        return True
    except Exception as e:
        logger.warning(f"Could not update company stage: {e}")
        return False


def advance_opportunity_stage(
    opp_id: str,
    current_stage: str,
    meeting_type: str,
    dry_run: bool = False,
) -> bool:
    """Advance opportunity stage based on meeting type."""
    target_stage = STAGE_ADVANCE_MAP.get(meeting_type)
    if not target_stage:
        return False

    stage_order = [OPP_STAGE_DISCOVERY, OPP_STAGE_PROPOSAL, OPP_STAGE_NEGOTIATION]
    current_idx = stage_order.index(current_stage) if current_stage in stage_order else -1
    target_idx = stage_order.index(target_stage) if target_stage in stage_order else -1

    if target_idx <= current_idx:
        return False

    probability = STAGE_PROBABILITY.get(target_stage, "50%")

    if dry_run:
        logger.info(f"  [DRY RUN] Would advance opportunity to: {target_stage}")
        return True

    try:
        update_page(opp_id, {
            FIELD_OPP_STAGE: {"status": {"name": target_stage}},
            FIELD_OPP_PROBABILITY: {"select": {"name": probability}},
        })
        logger.info(f"  Advanced opportunity to: {target_stage}")
        return True
    except Exception as e:
        logger.error(f"  Failed to advance opportunity: {e}")
        return False


def update_opportunity_stakeholders(
    opp_id: str,
    new_contact_ids: List[str],
    existing_contact_ids: List[str],
    dry_run: bool = False,
) -> bool:
    """Add new stakeholder contacts to an existing opportunity."""
    all_ids = list(dict.fromkeys(existing_contact_ids + new_contact_ids))
    if set(all_ids) == set(existing_contact_ids):
        return False

    if dry_run:
        logger.info(f"  [DRY RUN] Would update stakeholders: {len(existing_contact_ids)} \u2192 {len(all_ids)}")
        return True

    try:
        update_page(opp_id, {
            FIELD_OPP_BUYING_COMMITTEE_SIZE: {"number": len(all_ids)},
        })
        logger.info(f"  Updated buying committee: {len(existing_contact_ids)} \u2192 {len(all_ids)}")
        return True
    except Exception as e:
        logger.warning(f"Could not update opportunity stakeholders: {e}")
        return False
