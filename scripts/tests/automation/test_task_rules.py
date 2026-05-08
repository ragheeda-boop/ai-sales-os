import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "scripts"
AUTOMATION = SCRIPTS / "automation"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(AUTOMATION))

from core.constants import (  # noqa: E402
    AI_ACTION_CALL,
    AI_ACTION_EMAIL,
    OPEN_INTENT_TIER_L2,
    OPEN_INTENT_TIER_L3,
    OPEN_INTENT_TIER_L4,
    PRIORITY_P1,
    PRIORITY_P2,
)
from automation.auto_tasks import get_cps_rule, get_open_intent_rule  # noqa: E402 — canonical re-export


def test_p1_default_selects_urgent_call():
    rule = get_cps_rule(PRIORITY_P1, "")

    assert rule["task_type"] == "Urgent Call"
    assert rule["priority"] == "Critical"
    assert rule["sla_hours"] == 24


def test_p1_email_action_selects_strategic_email():
    rule = get_cps_rule(PRIORITY_P1, AI_ACTION_EMAIL)

    assert rule["task_type"] == "Strategic Email"
    assert rule["action"] == "EMAIL"


def test_p2_default_selects_follow_up():
    rule = get_cps_rule(PRIORITY_P2, "")

    assert rule["task_type"] == "Follow-up"
    assert rule["priority"] == "High"
    assert rule["sla_hours"] == 48


def test_p2_call_action_selects_scheduled_call():
    rule = get_cps_rule(PRIORITY_P2, AI_ACTION_CALL)

    assert rule["task_type"] == "Scheduled Call"
    assert rule["action"] == "CALL"


def test_open_intent_l2_sla():
    rule = get_open_intent_rule(OPEN_INTENT_TIER_L2, False, "Email")
    assert rule["sla_hours"] == 24
    assert rule["priority"] == "High"


def test_open_intent_l3_sla():
    rule = get_open_intent_rule(OPEN_INTENT_TIER_L3, False, "Call")
    assert rule["sla_hours"] == 4
    assert rule["priority"] == "Critical"


def test_open_intent_l4_sla():
    rule = get_open_intent_rule(OPEN_INTENT_TIER_L4, False, "Call")
    assert rule["sla_hours"] == 2
    assert rule["priority"] == "Critical"


def test_open_intent_unknown_tier_falls_back_to_no_rule():
    assert get_open_intent_rule("UNKNOWN", False, "Email") is None


def test_open_intent_unknown_tier_multi_open_falls_back_safely():
    rule = get_open_intent_rule("UNKNOWN", True, "Email")
    assert rule["tier"] == "MO"
    assert rule["sla_hours"] == 8
    assert rule["priority"] == "High"
