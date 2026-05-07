#!/usr/bin/env python3
"""Task rule selection and channel routing logic."""

import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import sys
import logging
from typing import Dict, Optional

sys.path.insert(0, os.path.dirname(__file__))
from core.constants import (
    CHANNEL_PHONE, CHANNEL_EMAIL,
    CHANNEL_CALL, CHANNEL_LINKEDIN, CHANNEL_WHATSAPP,
    OPEN_INTENT_TIER_L2, OPEN_INTENT_TIER_L3, OPEN_INTENT_TIER_L4,
)
from task_types import (
    CPS_RULES, LEGACY_RULES,
    SAUDI_COUNTRY_VALUES, SCORE_CHANNEL_OVERRIDE_THRESHOLD,
    WHATSAPP_FOLLOWUP_RULE,
    OPEN_INTENT_SLA, OPEN_INTENT_PRIORITY,
    OPEN_INTENT_CHANNEL_MAP, OPEN_INTENT_DEFAULT_CHANNEL,
    OPEN_INTENT_DEDUP_HOURS, OPEN_INTENT_TASK_TYPES,
)

logger = logging.getLogger(__name__)


def get_rule(score: float) -> Optional[Dict]:
    """Legacy fallback: score-based rule matching."""
    for rule in LEGACY_RULES:
        if score >= rule["min_score"]:
            return rule
    return None


def select_contact_channel(contact: Dict) -> Optional[str]:
    """
    Rules 1 & 2: Determine channel override from contact attributes.

    Rule 1: Saudi + has_phone + score >= 70 → CHANNEL_PHONE (Call + WhatsApp first)
    Rule 2: No phone + has_email → CHANNEL_EMAIL (email sequence only)

    Returns CHANNEL_PHONE, CHANNEL_EMAIL, or None (no override — keep CPS default).
    """
    country = (contact.get("country") or "").strip()
    has_phone = contact.get("has_phone", False)
    has_email = contact.get("has_email", False)
    score = contact.get("score", 0) or 0

    # Rule 1: Saudi + phone + score >= 70 → escalate to WhatsApp/Call
    is_saudi = (
        country in SAUDI_COUNTRY_VALUES
        or "saudi" in country.lower()
        or country.upper() in ("SA", "KSA")
    )
    if is_saudi and has_phone and score >= SCORE_CHANNEL_OVERRIDE_THRESHOLD:
        return CHANNEL_PHONE

    # Rule 2: No phone + has email → email-only outreach
    if not has_phone and has_email:
        return CHANNEL_EMAIL

    return None  # No override — use CPS default


def get_cps_rule(priority_tier: str, ai_action_type: str) -> Optional[Dict]:
    """CPS-driven rule selection: Priority Tier + AI Action Type → task rule."""
    tier_rules = CPS_RULES.get(priority_tier)
    if not tier_rules:
        return None  # P3 or unknown → no task
    # Use AI Action Type variant if available, otherwise default
    variant = ai_action_type if ai_action_type in tier_rules else "default"
    return tier_rules[variant]


def get_open_intent_rule(tier: str, multi_open_triggered: bool,
                         recommended_channel: str) -> Optional[Dict]:
    """Build an Open-Intent task rule from V12 signal fields.

    Gate: tier in {L2, L3, L4} OR multi_open_triggered=True.
    Returns None if the contact doesn't qualify (L0/L1 and no multi-open flag).
    """
    tier = (tier or "").strip()
    recommended_channel = (recommended_channel or "").strip()

    # Decide which SLA bucket to use
    if tier in OPEN_INTENT_SLA:
        sla_key = tier
    elif multi_open_triggered:
        sla_key = "MULTI_OPEN"
    else:
        return None  # L0/L1 without multi-open → no Open-Intent task

    sla_hours = OPEN_INTENT_SLA[sla_key]
    priority = OPEN_INTENT_PRIORITY[sla_key]

    # Resolve channel from Recommended Next Channel (scorer output)
    channel = recommended_channel if recommended_channel in OPEN_INTENT_CHANNEL_MAP \
        else OPEN_INTENT_DEFAULT_CHANNEL
    task_type, action, icon = OPEN_INTENT_CHANNEL_MAP[channel]

    # Tier label used in title (L4 / L3 / L2 / MO for multi-open fallback)
    tier_label = tier if tier in OPEN_INTENT_SLA else "MO"

    return {
        "tier": tier_label,
        "priority": priority,
        "task_type": task_type,
        "action": action,
        "channel": channel,
        "sla_hours": sla_hours,
        "title_template": icon + " OPEN " + tier_label + ": {company} — {name}",
        "expected_outcome": (
            "Reach out within " + str(sla_hours) + "h — contact is actively engaging "
            "(Open Intent " + tier_label + " via " + channel + ")"
        ),
    }
