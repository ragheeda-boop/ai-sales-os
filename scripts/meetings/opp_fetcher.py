#!/usr/bin/env python3
"""
AI Sales OS — Opportunity Fetcher.

Extracted from opportunity_manager.py v2.0. No business logic changes.
Handles all Notion data fetching for opportunities.
"""
import os
import sys
import logging
from typing import Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.notion_helpers import (
    NOTION_BASE_URL,
    rate_limiter,
    notion_request,
)
from core.constants import (
    FIELD_MEETING_TITLE, FIELD_MEETING_TYPE, FIELD_MEETING_OUTCOME,
    FIELD_MEETING_CONTACT, FIELD_MEETING_COMPANY, FIELD_MEETING_OPPORTUNITY,
    FIELD_MEETING_NEXT_STEPS, FIELD_MEETING_SCHEDULED_DATE,
    MEETING_OUTCOME_POSITIVE,
    FIELD_COMPANY_NAME, FIELD_PRIMARY_COMPANY_OWNER,
    FIELD_FULL_NAME, FIELD_LEAD_TIER, FIELD_LEAD_SCORE, FIELD_SENIORITY,
    FIELD_AI_CLOSE_PROBABILITY,
    FIELD_OPP_STAGE, FIELD_OPP_CONTACT, FIELD_OPP_COMPANY,
    FIELD_OPP_NAME, FIELD_OPP_DEAL_HEALTH,
    OPP_STAGE_DISCOVERY, OPP_STAGE_PROPOSAL, OPP_STAGE_NEGOTIATION,
    OPP_STAGE_CLOSED_WON, OPP_STAGE_CLOSED_LOST,
    FIELD_COMPANY_RELATION,
)

logger = logging.getLogger(__name__)

NOTION_DATABASE_ID_MEETINGS = os.getenv("NOTION_DATABASE_ID_MEETINGS")
NOTION_DATABASE_ID_OPPORTUNITIES = os.getenv("NOTION_DATABASE_ID_OPPORTUNITIES")


def fetch_positive_meetings_without_opportunity() -> List[Dict]:
    """Fetch meetings with Outcome=Positive that have no linked Opportunity."""
    if not NOTION_DATABASE_ID_MEETINGS:
        return []

    results = []
    cursor = None

    while True:
        body = {
            "page_size": 100,
            "filter": {
                "and": [
                    {"property": FIELD_MEETING_OUTCOME, "select": {"equals": MEETING_OUTCOME_POSITIVE}},
                    {"property": FIELD_MEETING_OPPORTUNITY, "relation": {"is_empty": True}},
                ]
            },
        }
        if cursor:
            body["start_cursor"] = cursor

        try:
            resp = notion_request(
                "POST",
                f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_MEETINGS}/query",
                json=body,
            )
            data = resp.json()
        except Exception as e:
            logger.error(f"Error fetching meetings: {e}")
            break

        for page in data.get("results", []):
            pid = page["id"]
            props = page.get("properties", {})

            title_items = props.get(FIELD_MEETING_TITLE, {}).get("title", [])
            title = title_items[0]["text"]["content"] if title_items else "Unknown"

            meeting_type_sel = props.get(FIELD_MEETING_TYPE, {}).get("select")
            meeting_type = meeting_type_sel.get("name", "") if meeting_type_sel else ""

            contact_rel = props.get(FIELD_MEETING_CONTACT, {}).get("relation", [])
            contact_ids = [r["id"] for r in contact_rel] if contact_rel else []

            company_rel = props.get(FIELD_MEETING_COMPANY, {}).get("relation", [])
            company_ids = [r["id"] for r in company_rel] if company_rel else []

            next_steps_rt = props.get(FIELD_MEETING_NEXT_STEPS, {}).get("rich_text", [])
            next_steps = next_steps_rt[0].get("plain_text", "") if next_steps_rt else ""

            sched = props.get(FIELD_MEETING_SCHEDULED_DATE, {}).get("date")
            scheduled_date = sched.get("start", "") if sched else ""

            results.append({
                "page_id": pid,
                "title": title,
                "meeting_type": meeting_type,
                "contact_ids": contact_ids,
                "company_ids": company_ids,
                "next_steps": next_steps,
                "scheduled_date": scheduled_date,
            })

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info(f"Found {len(results)} positive meetings without opportunities")
    return results


def fetch_company_info(company_id: str) -> Optional[Dict]:
    """Fetch company name and primary owner for opportunity naming."""
    try:
        resp = notion_request("GET", f"{NOTION_BASE_URL}/pages/{company_id}")
        props = resp.json().get("properties", {})

        name_items = props.get(FIELD_COMPANY_NAME, {}).get("title", [])
        name = name_items[0]["text"]["content"] if name_items else "Unknown"

        primary_owner_sel = props.get(FIELD_PRIMARY_COMPANY_OWNER, {}).get("select")
        primary_owner = primary_owner_sel.get("name", "") if primary_owner_sel else ""

        return {"name": name, "primary_owner": primary_owner}
    except Exception as e:
        logger.warning(f"Could not fetch company {company_id}: {e}")
        return None


def fetch_contact_info(contact_id: str) -> Optional[Dict]:
    """Fetch contact name, tier, score, seniority for stakeholder tracking."""
    try:
        resp = notion_request("GET", f"{NOTION_BASE_URL}/pages/{contact_id}")
        props = resp.json().get("properties", {})

        name_items = props.get(FIELD_FULL_NAME, {}).get("title", [])
        name = name_items[0]["text"]["content"] if name_items else "Unknown"

        tier_sel = props.get(FIELD_LEAD_TIER, {}).get("select")
        tier = tier_sel.get("name", "") if tier_sel else ""

        score = props.get(FIELD_LEAD_SCORE, {}).get("number", 0) or 0

        seniority_sel = props.get(FIELD_SENIORITY, {}).get("select")
        seniority = seniority_sel.get("name", "") if seniority_sel else ""

        ai_close_prob = props.get(FIELD_AI_CLOSE_PROBABILITY, {}).get("number", 0) or 0

        return {"name": name, "tier": tier, "score": score, "seniority": seniority,
                "ai_close_probability": ai_close_prob}
    except Exception as e:
        logger.warning(f"Could not fetch contact {contact_id}: {e}")
        return None


def fetch_existing_opportunities_for_companies(company_ids: List[str]) -> Dict[str, Dict]:
    """Check if any of the given company IDs already have an open Opportunity.
    v2.0: Company-Centric — ONE opportunity per company.
    Returns: { company_page_id: {"opp_id": str, "stage": str, "contact_ids": list} }
    """
    if not NOTION_DATABASE_ID_OPPORTUNITIES or not company_ids:
        return {}

    existing = {}

    for company_id in company_ids:
        cursor = None
        while True:
            body = {
                "page_size": 10,
                "filter": {
                    "and": [
                        {"property": FIELD_OPP_COMPANY, "relation": {"contains": company_id}},
                        {
                            "or": [
                                {"property": FIELD_OPP_STAGE, "status": {"equals": OPP_STAGE_DISCOVERY}},
                                {"property": FIELD_OPP_STAGE, "status": {"equals": OPP_STAGE_PROPOSAL}},
                                {"property": FIELD_OPP_STAGE, "status": {"equals": OPP_STAGE_NEGOTIATION}},
                            ]
                        },
                    ]
                },
            }
            if cursor:
                body["start_cursor"] = cursor

            try:
                resp = notion_request(
                    "POST",
                    f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_OPPORTUNITIES}/query",
                    json=body,
                )
                data = resp.json()
            except Exception as e:
                logger.warning(f"Error checking opportunities for company {company_id}: {e}")
                break

            for page in data.get("results", []):
                props = page.get("properties", {})
                stage_prop = props.get(FIELD_OPP_STAGE, {}).get("status")
                stage = stage_prop.get("name", "") if stage_prop else ""

                contact_rel = props.get(FIELD_OPP_CONTACT, {}).get("relation", [])
                opp_contact_ids = [r["id"] for r in contact_rel]

                if company_id not in existing:
                    existing[company_id] = {
                        "opp_id": page["id"],
                        "stage": stage,
                        "contact_ids": opp_contact_ids,
                    }

            if not data.get("has_more"):
                break
            cursor = data.get("next_cursor")

    return existing


def fetch_open_opportunities() -> List[Dict]:
    """Fetch all open (non-closed) opportunities for stale deal detection."""
    if not NOTION_DATABASE_ID_OPPORTUNITIES:
        return []

    results = []
    cursor = None

    while True:
        body = {
            "page_size": 100,
            "filter": {
                "and": [
                    {"property": FIELD_OPP_STAGE, "status": {"does_not_equal": OPP_STAGE_CLOSED_WON}},
                    {"property": FIELD_OPP_STAGE, "status": {"does_not_equal": OPP_STAGE_CLOSED_LOST}},
                ]
            },
        }
        if cursor:
            body["start_cursor"] = cursor

        try:
            resp = notion_request(
                "POST",
                f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_OPPORTUNITIES}/query",
                json=body,
            )
            data = resp.json()
        except Exception as e:
            logger.error(f"Error fetching opportunities: {e}")
            break

        for page in data.get("results", []):
            pid = page["id"]
            props = page.get("properties", {})
            last_edited = page.get("last_edited_time", "")

            title_items = props.get(FIELD_OPP_NAME, {}).get("title", [])
            title = title_items[0]["text"]["content"] if title_items else "Unknown"

            stage_prop = props.get(FIELD_OPP_STAGE, {}).get("status")
            stage = stage_prop.get("name", "") if stage_prop else ""

            contact_rel = props.get(FIELD_OPP_CONTACT, {}).get("relation", [])
            contact_ids = [r["id"] for r in contact_rel]

            company_rel = props.get(FIELD_OPP_COMPANY, {}).get("relation", [])
            company_ids = [r["id"] for r in company_rel]

            health_sel = props.get(FIELD_OPP_DEAL_HEALTH, {}).get("select")
            health = health_sel.get("name", "") if health_sel else ""

            results.append({
                "page_id": pid,
                "title": title,
                "stage": stage,
                "last_edited": last_edited,
                "contact_ids": contact_ids,
                "company_ids": company_ids,
                "health": health,
            })

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info(f"Found {len(results)} open opportunities")
    return results
