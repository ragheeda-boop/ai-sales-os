#!/usr/bin/env python3
"""Notion contact page parser for the Action Engine."""

import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import sys
import logging
from typing import Dict, List

sys.path.insert(0, os.path.dirname(__file__))
from core.constants import (
    FIELD_FULL_NAME, FIELD_LEAD_SCORE, FIELD_LEAD_TIER, FIELD_SENIORITY,
    FIELD_COUNTRY, FIELD_OUTREACH_STATUS, FIELD_DO_NOT_CALL,
    FIELD_CONTACT_OWNER, FIELD_EMAIL_OPENED, FIELD_EMAIL_OPEN_COUNT,
    FIELD_REPLIED, FIELD_AI_CLOSE_PROBABILITY, FIELD_AI_NEXT_ACTION,
    FIELD_AI_REPLY_STATUS, FIELD_ROUTING_AUTHORITY, FIELD_PRIMARY_PIPELINE,
    FIELD_EXECUTION_MODE, FIELD_PREFERRED_CHANNEL, FIELD_CONFLICT_STATUS,
    FIELD_OPEN_INTENT_TIER, FIELD_OPEN_INTENT_SCORE, FIELD_SILENT_INTEREST,
    FIELD_MULTI_OPEN_TRIGGERED, FIELD_RECOMMENDED_NEXT_CHANNEL,
    FIELD_LAST_OPENED_AT, FIELD_WORK_PHONE, FIELD_MOBILE_PHONE,
    FIELD_HOME_PHONE, FIELD_CORPORATE_PHONE, FIELD_OTHER_PHONE,
    FIELD_EMAIL,
)

logger = logging.getLogger(__name__)


def extract_contact_info(page: Dict) -> Dict:
    """Extract relevant fields from a Notion contact page."""
    props = page.get("properties", {})

    def get_title(p):
        items = props.get(p, {}).get("title", [])
        return items[0]["text"]["content"] if items else ""

    def get_text(p):
        items = props.get(p, {}).get("rich_text", [])
        return items[0]["text"]["content"] if items else ""

    def get_select(p):
        sel = props.get(p, {}).get("select")
        return sel.get("name") if sel else ""

    def get_number(p):
        return props.get(p, {}).get("number", 0) or 0

    def get_checkbox(p):
        return props.get(p, {}).get("checkbox", False)

    def get_relation_ids(p):
        return [r["id"] for r in props.get(p, {}).get("relation", []) if r.get("id")]

    def get_phone(p):
        """Notion phone_number field type → string."""
        return props.get(p, {}).get("phone_number") or ""

    def get_email_field(p):
        """Notion email field type → string."""
        return props.get(p, {}).get("email") or ""

    # Phone availability: any populated phone field = has_phone (Rule 1)
    has_phone = bool(
        get_phone(FIELD_WORK_PHONE) or get_phone(FIELD_MOBILE_PHONE) or
        get_phone(FIELD_HOME_PHONE) or get_phone(FIELD_CORPORATE_PHONE) or
        get_phone(FIELD_OTHER_PHONE)
    )
    # Email availability (Rule 2)
    has_email = bool(get_email_field(FIELD_EMAIL))

    return {
        "page_id": page["id"],
        "name": get_title(FIELD_FULL_NAME),
        "score": get_number(FIELD_LEAD_SCORE),
        "tier": get_select(FIELD_LEAD_TIER),
        "seniority": get_select(FIELD_SENIORITY),
        "country": get_text(FIELD_COUNTRY) if props.get(FIELD_COUNTRY, {}).get("type") == "rich_text" else get_select(FIELD_COUNTRY),
        "outreach_status": get_select(FIELD_OUTREACH_STATUS),
        "dnc": get_checkbox(FIELD_DO_NOT_CALL),
        "company_ids": get_relation_ids("Company"),
        "company_name": get_text("Company Name for Emails"),
        "contact_owner": get_text(FIELD_CONTACT_OWNER),
        "has_phone": has_phone,
        "has_email": has_email,
        "email_opened": get_checkbox(FIELD_EMAIL_OPENED),
        "email_open_count": get_number(FIELD_EMAIL_OPEN_COUNT),
        "replied": get_checkbox(FIELD_REPLIED),
        "ai_close_probability": get_number(FIELD_AI_CLOSE_PROBABILITY),
        "ai_next_action": get_select(FIELD_AI_NEXT_ACTION),
        "ai_reply_status": get_select(FIELD_AI_REPLY_STATUS),
        "routing_authority": get_select(FIELD_ROUTING_AUTHORITY),
        "primary_pipeline":  get_select(FIELD_PRIMARY_PIPELINE),
        "execution_mode":    get_select(FIELD_EXECUTION_MODE),
        "preferred_channel": get_select(FIELD_PREFERRED_CHANNEL),
        "conflict_status":   get_select(FIELD_CONFLICT_STATUS),
        "open_intent_tier":         get_select(FIELD_OPEN_INTENT_TIER),
        "open_intent_score":        get_number(FIELD_OPEN_INTENT_SCORE),
        "silent_interest":          get_checkbox(FIELD_SILENT_INTEREST),
        "multi_open_triggered":     get_checkbox(FIELD_MULTI_OPEN_TRIGGERED),
        "recommended_next_channel": get_select(FIELD_RECOMMENDED_NEXT_CHANNEL),
        "last_opened_at":           (props.get(FIELD_LAST_OPENED_AT, {}).get("date") or {}).get("start", "") if props.get(FIELD_LAST_OPENED_AT) else "",
    }
