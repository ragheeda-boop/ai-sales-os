"""Automation task-domain rules and shared labels."""

from core.constants import (
    AI_ACTION_CALL,
    AI_ACTION_EMAIL,
    AI_PRIORITY_P1,
    AI_PRIORITY_P2,
    AI_PRIORITY_P3,
    CHANNEL_CALL,
    CHANNEL_EMAIL,
    CHANNEL_LINKEDIN,
    CHANNEL_PHONE,
    CHANNEL_WHATSAPP,
    OPEN_INTENT_TIER_L2,
    OPEN_INTENT_TIER_L3,
    OPEN_INTENT_TIER_L4,
    PRIORITY_P1,
    PRIORITY_P2,
    SCORE_HOT,
    SCORE_WARM,
    SLA_HOT_HOURS,
    SLA_WARM_HIGH_HOURS,
    TIER_HOT,
    TIER_WARM,
)

# Shared task status labels (Notion status values, not field names).
TASK_STATUS_NOT_STARTED = "Not Started"
TASK_STATUS_IN_PROGRESS = "In Progress"
TASK_STATUS_DONE = "Done"
TASK_STATUS_CANCELLED = "Cancelled"
TASK_STATUS_COMPLETED = "Completed"

# Channel override constants (Rules 1 & 2).
SCORE_CHANNEL_OVERRIDE_THRESHOLD = 70
SAUDI_COUNTRY_VALUES = {"Saudi Arabia", "KSA", "SA", "المملكة العربية السعودية", "المملكة"}

# CPS-driven priority rules (v3.0).
CPS_RULES = {
    PRIORITY_P1: {
        "default": {
            "tier": PRIORITY_P1,
            "priority": "Critical",
            "task_type": "Urgent Call",
            "action": "CALL",
            "channel": "Phone",
            "sla_hours": SLA_HOT_HOURS,
            "title_template": "🔥 P1 CALL: {company} — {name}",
            "expected_outcome": "Schedule a meeting or demo within 24 hours",
        },
        AI_ACTION_EMAIL: {
            "tier": PRIORITY_P1,
            "priority": "Critical",
            "task_type": "Strategic Email",
            "action": "EMAIL",
            "channel": "Email",
            "sla_hours": SLA_HOT_HOURS,
            "title_template": "🔥 P1 STRATEGIC EMAIL: {company} — {name}",
            "expected_outcome": "Send strategic email — aim for reply within 24 hours",
        },
    },
    PRIORITY_P2: {
        "default": {
            "tier": PRIORITY_P2,
            "priority": "High",
            "task_type": "Follow-up",
            "action": "FOLLOW-UP",
            "channel": "Email",
            "sla_hours": SLA_WARM_HIGH_HOURS,
            "title_template": "P2 FOLLOW-UP: {company} — {name}",
            "expected_outcome": "Get a reply or schedule a call within 48 hours",
        },
        AI_ACTION_CALL: {
            "tier": PRIORITY_P2,
            "priority": "High",
            "task_type": "Scheduled Call",
            "action": "CALL",
            "channel": "Phone",
            "sla_hours": SLA_WARM_HIGH_HOURS,
            "title_template": "📞 P2 CALL: {company} — {name}",
            "expected_outcome": "Call contact — schedule meeting within 48 hours",
        },
    },
}

# Legacy score-based rules (fallback when CPS not computed).
LEGACY_RULES = [
    {
        "tier": TIER_HOT,
        "min_score": SCORE_HOT,
        "priority": "Critical",
        "task_type": "Urgent Call",
        "action": "CALL",
        "channel": "Phone",
        "sla_hours": SLA_HOT_HOURS,
        "title_template": "🔥 URGENT CALL: {company} — {name}",
        "expected_outcome": "Schedule a meeting or demo within 24 hours",
    },
    {
        "tier": TIER_WARM,
        "min_score": SCORE_WARM,
        "priority": "High",
        "task_type": "Follow-up",
        "action": "FOLLOW-UP",
        "channel": "Email",
        "sla_hours": SLA_WARM_HIGH_HOURS,
        "title_template": "FOLLOW-UP: {company} — {name}",
        "expected_outcome": "Get a reply or schedule a call within 48 hours",
    },
]

# Rule 3: WhatsApp follow-up task spec for opened-no-reply contacts.
WHATSAPP_FOLLOWUP_RULE = {
    "tier": TIER_WARM,
    "priority": "High",
    "task_type": "WhatsApp Follow-up",
    "action": "WHATSAPP",
    "channel": "WhatsApp",
    "sla_hours": 24,
    "title_template": "💬 WA FOLLOW-UP: {company} — {name}",
    "expected_outcome": "Send WhatsApp — contact opened email but hasn't replied",
}

# V12 Open Intent task rules.
OPEN_INTENT_SLA = {
    OPEN_INTENT_TIER_L4: 2,
    OPEN_INTENT_TIER_L3: 4,
    OPEN_INTENT_TIER_L2: 24,
    "MULTI_OPEN": 8,
}

OPEN_INTENT_PRIORITY = {
    OPEN_INTENT_TIER_L4: "Critical",
    OPEN_INTENT_TIER_L3: "Critical",
    OPEN_INTENT_TIER_L2: "High",
    "MULTI_OPEN": "High",
}

OPEN_INTENT_CHANNEL_MAP = {
    CHANNEL_CALL: ("Open-Intent Call", "CALL", "📞"),
    CHANNEL_WHATSAPP: ("Open-Intent WhatsApp", "WHATSAPP", "💬"),
    CHANNEL_EMAIL: ("Open-Intent Email", "EMAIL", "✉️"),
    CHANNEL_LINKEDIN: ("Open-Intent LinkedIn", "LINKEDIN", "🔗"),
}

OPEN_INTENT_DEFAULT_CHANNEL = CHANNEL_CALL
OPEN_INTENT_DEDUP_HOURS = 72
OPEN_INTENT_TASK_TYPES = {spec[0] for spec in OPEN_INTENT_CHANNEL_MAP.values()}

# AI Priority → Task Priority map (used by create_company_task)
AI_PRIORITY_TO_TASK_PRIORITY = {
    AI_PRIORITY_P1: "Critical",
    AI_PRIORITY_P2: "High",
    AI_PRIORITY_P3: "Medium",
}
