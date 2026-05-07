#!/usr/bin/env python3
"""Company data preload module for the Action Engine."""

import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import sys
import logging
from typing import Dict, List, Optional, Set

sys.path.insert(0, os.path.dirname(__file__))
from core.notion_helpers import (
    rate_limiter,
    notion_request,
    NOTION_BASE_URL,
)
from core.constants import (
    FIELD_PRIMARY_COMPANY_OWNER,
    FIELD_AI_ACTION_TYPE, FIELD_AI_PRIORITY, FIELD_AI_URGENCY,
    FIELD_AI_SIGNAL, FIELD_AI_PAIN_SUMMARY, FIELD_AI_TARGET_ROLE,
    FIELD_AI_CALL_HOOK,
    FIELD_COMPANY_PRIORITY_SCORE, FIELD_PRIORITY_TIER, FIELD_BEST_CONTACT,
    FIELD_NEXT_ACTION as CPS_FIELD_NEXT_ACTION, FIELD_PRIORITY_REASON,
    FIELD_ACTION_OWNER, FIELD_ACTION_SLA,
)

NOTION_DATABASE_ID_COMPANIES = os.getenv("NOTION_DATABASE_ID_COMPANIES")

logger = logging.getLogger(__name__)


def preload_company_owners(company_ids: Set[str]) -> Dict[str, Optional[str]]:
    """Preload Primary Company Owner for all relevant companies in ONE query pass.

    FIX L-01: Previously this was called per-company (N+1 pattern).
    Now we query the Companies DB once and build a lookup dict.

    Returns: { company_page_id: owner_name_or_None }
    """
    if not NOTION_DATABASE_ID_COMPANIES:
        logger.warning("NOTION_DATABASE_ID_COMPANIES not set — cannot preload owners")
        return {}

    owner_map: Dict[str, Optional[str]] = {}
    cursor = None
    loaded = 0

    logger.info("Preloading company owners from Notion Companies DB...")

    while True:
        body = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor

        rate_limiter.wait()
        try:
            resp = notion_request(
                "POST",
                f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_COMPANIES}/query",
                json=body,
            )
            data = resp.json()
        except Exception as e:
            logger.error(f"Error preloading company owners: {e}")
            break

        for page in data.get("results", []):
            page_id = page["id"]
            props = page.get("properties", {})
            owner_sel = props.get(FIELD_PRIMARY_COMPANY_OWNER, {}).get("select")
            owner_map[page_id] = owner_sel.get("name") if owner_sel else None
            loaded += 1

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info(f"  Preloaded {loaded} company owner records")
    return owner_map


def preload_company_ai_fields(company_ids: Set[str]) -> Dict[str, Dict]:
    """Preload parsed AI Sales Actions fields for all relevant companies.

    Returns { company_page_id: {
        "ai_action_type": str,   # Call/Email/Sequence/None/""
        "ai_priority":    str,   # P1/P2/P3/""
        "ai_urgency":     str,
        "ai_signal":      str,
        "ai_pain":        str,
        "ai_target_role": str,
        "ai_call_hook":   str,
    } }

    Only includes companies that have at least one AI field populated.
    Bulk-queries the Companies DB once. Safe to call with an empty set.
    """
    ai_map: Dict[str, Dict] = {}
    if not company_ids or not NOTION_DATABASE_ID_COMPANIES:
        return ai_map

    def _select_val(props: Dict, field: str) -> str:
        sel = props.get(field, {}).get("select")
        return sel.get("name") if sel else ""

    def _rt_val(props: Dict, field: str) -> str:
        rt = props.get(field, {}).get("rich_text") or []
        return "".join(seg.get("plain_text", "") for seg in rt).strip()

    cursor = None
    loaded = 0
    logger.info("Preloading AI Sales Actions fields from Companies DB...")

    while True:
        body = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor
        rate_limiter.wait()
        try:
            resp = notion_request(
                "POST",
                f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_COMPANIES}/query",
                json=body,
            )
            data = resp.json()
        except Exception as e:
            logger.error(f"Error preloading AI fields: {e}")
            break

        for page in data.get("results", []):
            pid = page["id"]
            if pid not in company_ids:
                continue
            props = page.get("properties", {})
            entry = {
                "ai_action_type": _select_val(props, FIELD_AI_ACTION_TYPE),
                "ai_priority":    _select_val(props, FIELD_AI_PRIORITY),
                "ai_urgency":     _select_val(props, FIELD_AI_URGENCY),
                "ai_signal":      _rt_val(props, FIELD_AI_SIGNAL),
                "ai_pain":        _rt_val(props, FIELD_AI_PAIN_SUMMARY),
                "ai_target_role": _rt_val(props, FIELD_AI_TARGET_ROLE),
                "ai_call_hook":   _rt_val(props, FIELD_AI_CALL_HOOK),
            }
            if any(entry.values()):
                ai_map[pid] = entry
                loaded += 1

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info(f"  Preloaded AI fields for {loaded} companies")
    return ai_map


def preload_company_cps(company_ids: Set[str]) -> Dict[str, Dict]:
    """Preload CPS fields for all relevant companies.

    Returns { company_page_id: {
        "cps": float,
        "priority_tier": str (P1/P2/P3/""),
        "best_contact": str,
        "next_action": str,
        "priority_reason": str,
        "action_owner": str,
        "action_sla": str,
    } }
    """
    cps_map: Dict[str, Dict] = {}
    if not company_ids or not NOTION_DATABASE_ID_COMPANIES:
        return cps_map

    def _select_val(props: Dict, field: str) -> str:
        sel = props.get(field, {}).get("select")
        return sel.get("name") if sel else ""

    def _rt_val(props: Dict, field: str) -> str:
        rt = props.get(field, {}).get("rich_text") or []
        return "".join(seg.get("plain_text", "") for seg in rt).strip()

    def _num_val(props: Dict, field: str) -> float:
        return props.get(field, {}).get("number") or 0.0

    cursor = None
    loaded = 0
    logger.info("Preloading CPS fields from Companies DB...")

    while True:
        body = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor
        rate_limiter.wait()
        try:
            resp = notion_request(
                "POST",
                f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_COMPANIES}/query",
                json=body,
            )
            data = resp.json()
        except Exception as e:
            logger.error(f"Error preloading CPS fields: {e}")
            break

        for page in data.get("results", []):
            pid = page["id"]
            if pid not in company_ids:
                continue
            props = page.get("properties", {})
            tier = _select_val(props, FIELD_PRIORITY_TIER)
            if not tier:
                continue  # CPS not computed yet for this company
            cps_map[pid] = {
                "cps": _num_val(props, FIELD_COMPANY_PRIORITY_SCORE),
                "priority_tier": tier,
                "best_contact": _rt_val(props, FIELD_BEST_CONTACT),
                "next_action": _select_val(props, CPS_FIELD_NEXT_ACTION),
                "priority_reason": _rt_val(props, FIELD_PRIORITY_REASON),
                "action_owner": _select_val(props, FIELD_ACTION_OWNER),
                "action_sla": _select_val(props, FIELD_ACTION_SLA),
            }
            loaded += 1

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info(f"  Preloaded CPS for {loaded} companies")
    return cps_map


def fetch_company_primary_owner(company_page_id: str) -> Optional[str]:
    """Fetch Primary Company Owner from a Company page in Notion.

    NOTE: This is the per-page fallback. Prefer preload_company_owners()
    in batch operations to avoid N+1 API calls.
    """
    if company_page_id == "NO_COMPANY":
        return None

    rate_limiter.wait()
    try:
        resp = notion_request("GET", f"{NOTION_BASE_URL}/pages/{company_page_id}")
        props = resp.json().get("properties", {})
        owner_sel = props.get(FIELD_PRIMARY_COMPANY_OWNER, {}).get("select")
        return owner_sel.get("name") if owner_sel else None
    except Exception as e:
        logger.warning(f"Could not fetch company owner for {company_page_id}: {e}")
        return None
