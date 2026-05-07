"""
P0 critical business contract tests for auto_tasks.py.

Protects:
- _is_orchestration_blocked: 5 block rules + ordering sensitivity
- select_contact_channel: Saudi escalation, no-phone fallback, threshold boundaries
- get_cps_rule: P1/P2/P3 variants, AI action overrides
- get_open_intent_rule: tier priority, multi-open, SLA, channel mapping
- create_company_task: payload shape, Reply Intel escalation, AI/CPS blocks, owner
- create_open_intent_task: payload structure, dedup fields, owner/company linking

NO real Notion/Claude/API calls. All mocks.
"""

import sys
from pathlib import Path
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "scripts"
AUTOMATION = SCRIPTS / "automation"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(AUTOMATION))

import pytest
from core.constants import (
    CHANNEL_CALL, CHANNEL_EMAIL, CHANNEL_LINKEDIN, CHANNEL_PHONE, CHANNEL_WHATSAPP,
    EXEC_MODE_PAUSED, EXEC_MODE_MANUAL,
    ROUTING_AUTH_CONFLICT_HOLD,
    PRIMARY_PIPELINE_APOLLO,
    OPEN_INTENT_TIER_L2, OPEN_INTENT_TIER_L3, OPEN_INTENT_TIER_L4,
    AI_ACTION_CALL, AI_ACTION_EMAIL,
    PRIORITY_P1, PRIORITY_P2, PRIORITY_P3,
    FIELD_TASK_TITLE, FIELD_TASK_PRIORITY, FIELD_TASK_STATUS,
    FIELD_TASK_DUE_DATE, FIELD_TASK_TYPE, FIELD_TASK_CONTEXT,
    FIELD_TASK_DESCRIPTION, FIELD_TASK_EXPECTED_OUTCOME,
    FIELD_TASK_AUTO_CREATED, FIELD_TASK_AUTOMATION_TYPE,
    FIELD_TASK_TRIGGER_RULE, FIELD_TASK_CONTACT, FIELD_TASK_COMPANY,
    FIELD_TASK_OWNER, FIELD_OWNER_SOURCE,
    AI_PRIORITY_P1, AI_PRIORITY_P2,
)
from automation import auto_tasks
from automation.auto_tasks import (
    _is_orchestration_blocked,
    select_contact_channel,
    get_cps_rule,
    get_open_intent_rule,
    create_company_task,
    create_open_intent_task,
)
import task_company_task
import task_open_intent_task


# ─── Helpers ─────────────────────────────────────────────────────────────

class DummyRateLimiter:
    def wait(self):
        return None


class FixedDateTime(datetime):
    """Freeze datetime to 2026-05-05T10:30:00 UTC."""
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 5, 5, 10, 30, tzinfo=timezone.utc)


def mock_notion_response(page_id="task-new-id"):
    """Return a mock Notion API response that returns page_id."""
    return SimpleNamespace(json=lambda: {"id": page_id})


def setup_task_mocks(monkeypatch):
    """Common mock setup for task creation tests."""
    # Patch task_company_task globals for create_company_task tests
    g1 = create_company_task.__globals__
    monkeypatch.setitem(g1, "NOTION_DATABASE_ID_TASKS", "tasks-db")
    monkeypatch.setitem(g1, "rate_limiter", DummyRateLimiter())
    monkeypatch.setitem(g1, "datetime", FixedDateTime)
    # Patch task_open_intent_task globals for create_open_intent_task tests
    g2 = create_open_intent_task.__globals__
    monkeypatch.setitem(g2, "NOTION_DATABASE_ID_TASKS", "tasks-db")
    monkeypatch.setitem(g2, "rate_limiter", DummyRateLimiter())
    monkeypatch.setitem(g2, "datetime", FixedDateTime)


def capture_task_payload(monkeypatch, captured):
    """Mock notion_request to capture the task payload."""
    def fake_notion_request(method, url, json=None):
        captured["method"] = method
        captured["url"] = url
        captured["payload"] = json
        return mock_notion_response("task-created-id")
    g1 = create_company_task.__globals__
    monkeypatch.setitem(g1, "notion_request", fake_notion_request)
    g2 = create_open_intent_task.__globals__
    monkeypatch.setitem(g2, "notion_request", fake_notion_request)


# ─── Test: _is_orchestration_blocked ────────────────────────────────────

class TestOrchestrationGuard:
    """CRITICAL: 5 block rules in priority order. Wrong order = wrong pipeline gating."""

    def test_block_paused(self):
        blocked, reason = _is_orchestration_blocked({"execution_mode": EXEC_MODE_PAUSED})
        assert blocked is True
        assert "Paused" in reason

    def test_block_manual_only(self):
        blocked, reason = _is_orchestration_blocked({"execution_mode": EXEC_MODE_MANUAL})
        assert blocked is True
        assert "manual" in reason.lower()

    def test_block_conflict_hold(self):
        blocked, reason = _is_orchestration_blocked({"routing_authority": ROUTING_AUTH_CONFLICT_HOLD})
        assert blocked is True
        assert "conflict" in reason.lower()

    def test_block_non_apollo_pipeline(self):
        blocked, reason = _is_orchestration_blocked({"primary_pipeline": "Engineering Offices"})
        assert blocked is True
        assert "not Apollo" in reason

    def test_block_whatsapp_preferred(self):
        blocked, reason = _is_orchestration_blocked({"preferred_channel": CHANNEL_WHATSAPP})
        assert blocked is True
        assert "WhatsApp" in reason

    def test_block_ordering_paused_wins_over_conflict(self):
        """Rule 1 (Paused) must be checked before Rule 3 (Conflict-Hold)."""
        info = {
            "execution_mode": EXEC_MODE_PAUSED,
            "routing_authority": ROUTING_AUTH_CONFLICT_HOLD,
        }
        blocked, reason = _is_orchestration_blocked(info)
        assert blocked is True
        assert "Paused" in reason

    def test_block_ordering_manual_wins_over_pipeline(self):
        """Rule 2 (Manual) must be checked before Rule 4 (Pipeline)."""
        info = {
            "execution_mode": EXEC_MODE_MANUAL,
            "primary_pipeline": "Engineering Offices",
        }
        blocked, reason = _is_orchestration_blocked(info)
        assert blocked is True
        assert "manual" in reason.lower()

    def test_block_ordering_conflict_wins_over_pipeline(self):
        """Rule 3 (Conflict-Hold) must be checked before Rule 4 (Pipeline)."""
        info = {
            "routing_authority": ROUTING_AUTH_CONFLICT_HOLD,
            "primary_pipeline": "Engineering Offices",
        }
        blocked, reason = _is_orchestration_blocked(info)
        assert blocked is True
        assert "conflict" in reason.lower()

    def test_allow_empty_orchestration_fields(self):
        """All empty fields → pass through (safety for pre-orchestrator records)."""
        blocked, reason = _is_orchestration_blocked({})
        assert blocked is False
        assert reason == ""

    def test_allow_apollo_pipeline_with_empty_mode(self):
        """Apollo pipeline + no execution mode → allow (orchestrator not yet run)."""
        info = {
            "primary_pipeline": PRIMARY_PIPELINE_APOLLO,
        }
        blocked, reason = _is_orchestration_blocked(info)
        assert blocked is False

    def test_allow_full_apollo_setup(self):
        """Apollo pipeline + no block triggers → allow."""
        info = {
            "execution_mode": "",
            "routing_authority": "",
            "primary_pipeline": PRIMARY_PIPELINE_APOLLO,
            "preferred_channel": CHANNEL_EMAIL,
        }
        blocked, reason = _is_orchestration_blocked(info)
        assert blocked is False


# ─── Test: select_contact_channel ──────────────────────────────────────

class TestSelectContactChannel:
    """CRITICAL: Channel override rules with order sensitivity."""

    def test_saudi_with_phone_high_score_returns_phone(self):
        result = select_contact_channel({
            "country": "Saudi Arabia", "has_phone": True,
            "has_email": True, "score": 85,
        })
        assert result == CHANNEL_PHONE

    def test_saudi_with_phone_score_just_at_threshold(self):
        result = select_contact_channel({
            "country": "KSA", "has_phone": True,
            "has_email": True, "score": 70,
        })
        assert result == CHANNEL_PHONE

    def test_saudi_with_phone_below_threshold_returns_none(self):
        """Score=69 should NOT trigger Rule 1 even if Saudi+phone."""
        result = select_contact_channel({
            "country": "Saudi Arabia", "has_phone": True,
            "has_email": True, "score": 69,
        })
        assert result is None

    def test_saudi_no_phone_has_email_returns_email(self):
        """Saudi but no phone + has email → Rule 2 (email-only), not Rule 1."""
        result = select_contact_channel({
            "country": "Saudi Arabia", "has_phone": False,
            "has_email": True, "score": 85,
        })
        assert result == CHANNEL_EMAIL

    def test_no_phone_has_email_returns_email(self):
        result = select_contact_channel({
            "country": "US", "has_phone": False,
            "has_email": True, "score": 50,
        })
        assert result == CHANNEL_EMAIL

    def test_has_phone_no_email_returns_none(self):
        result = select_contact_channel({
            "country": "US", "has_phone": True,
            "has_email": False, "score": 50,
        })
        assert result is None

    def test_no_phone_no_email_returns_none(self):
        result = select_contact_channel({
            "country": "US", "has_phone": False,
            "has_email": False, "score": 50,
        })
        assert result is None

    def test_saudi_alternate_spellings(self):
        """All Saudi country variants must trigger Rule 1."""
        for country in ["SA", "KSA", "saudi arabia"]:
            result = select_contact_channel({
                "country": country, "has_phone": True,
                "has_email": True, "score": 80,
            })
            assert result == CHANNEL_PHONE, f"Failed for country='{country}'"

    def test_score_none_treated_as_zero(self):
        """score=None should not trigger Rule 1 threshold."""
        result = select_contact_channel({
            "country": "Saudi Arabia", "has_phone": True,
            "has_email": True, "score": None,
        })
        assert result is None


# ─── Test: get_cps_rule ────────────────────────────────────────────────

class TestGetCpsRule:
    """CRITICAL: CPS rule selection with AI action variant matching."""

    def test_p1_default_urgent_call(self):
        rule = get_cps_rule(PRIORITY_P1, "")
        assert rule["task_type"] == "Urgent Call"
        assert rule["priority"] == "Critical"
        assert rule["sla_hours"] == 24
        assert rule["action"] == "CALL"

    def test_p1_email_variant(self):
        rule = get_cps_rule(PRIORITY_P1, AI_ACTION_EMAIL)
        assert rule["task_type"] == "Strategic Email"
        assert rule["action"] == "EMAIL"

    def test_p2_default_follow_up(self):
        rule = get_cps_rule(PRIORITY_P2, "")
        assert rule["task_type"] == "Follow-up"
        assert rule["priority"] == "High"
        assert rule["sla_hours"] == 48

    def test_p2_call_variant(self):
        rule = get_cps_rule(PRIORITY_P2, AI_ACTION_CALL)
        assert rule["task_type"] == "Scheduled Call"
        assert rule["action"] == "CALL"

    def test_p3_returns_none(self):
        rule = get_cps_rule(PRIORITY_P3, "")
        assert rule is None

    def test_unknown_tier_returns_none(self):
        rule = get_cps_rule("UNKNOWN", "")
        assert rule is None

    def test_unknown_ai_action_falls_to_default(self):
        rule = get_cps_rule(PRIORITY_P1, "UnknownAction")
        assert rule["task_type"] == "Urgent Call"


# ─── Test: get_open_intent_rule ────────────────────────────────────────

class TestGetOpenIntentRule:
    """CRITICAL: Open Intent tier → SLA mapping + channel resolution."""

    def test_l4_returns_2h_critical(self):
        rule = get_open_intent_rule(OPEN_INTENT_TIER_L4, False, "Call")
        assert rule["sla_hours"] == 2
        assert rule["priority"] == "Critical"

    def test_l3_returns_4h_critical(self):
        rule = get_open_intent_rule(OPEN_INTENT_TIER_L3, False, "Call")
        assert rule["sla_hours"] == 4
        assert rule["priority"] == "Critical"

    def test_l2_returns_24h_high(self):
        rule = get_open_intent_rule(OPEN_INTENT_TIER_L2, False, "Email")
        assert rule["sla_hours"] == 24
        assert rule["priority"] == "High"

    def test_l0_plus_multi_open_returns_8h(self):
        """L0 with multi_open_triggered → Multi-Open 8h SLA."""
        rule = get_open_intent_rule("L0", True, "Call")
        assert rule["tier"] == "MO"
        assert rule["sla_hours"] == 8
        assert rule["priority"] == "High"

    def test_l1_without_multi_open_returns_none(self):
        rule = get_open_intent_rule("L1", False, "Call")
        assert rule is None

    def test_l2_without_channel_defaults_to_call(self):
        """Empty recommended_channel → default to Call."""
        rule = get_open_intent_rule(OPEN_INTENT_TIER_L2, False, "")
        assert rule["channel"] == CHANNEL_CALL
        assert rule["task_type"] == "Open-Intent Call"

    def test_channel_linkedin_resolves_correctly(self):
        rule = get_open_intent_rule(OPEN_INTENT_TIER_L2, False, CHANNEL_LINKEDIN)
        assert rule["channel"] == CHANNEL_LINKEDIN
        assert rule["task_type"] == "Open-Intent LinkedIn"

    def test_channel_whatsapp_resolves_correctly(self):
        rule = get_open_intent_rule(OPEN_INTENT_TIER_L2, False, CHANNEL_WHATSAPP)
        assert rule["channel"] == CHANNEL_WHATSAPP
        assert rule["task_type"] == "Open-Intent WhatsApp"

    def test_unknown_channel_falls_back_to_call(self):
        rule = get_open_intent_rule(OPEN_INTENT_TIER_L2, False, "Fax")
        assert rule["channel"] == CHANNEL_CALL
        assert rule["task_type"] == "Open-Intent Call"


# ─── Test: create_company_task ─────────────────────────────────────────

class TestCreateCompanyTask:
    """CRITICAL: Task payload structure, priority overrides, context blocks."""

    SAMPLE_RULE = {
        "tier": "P1", "priority": "Critical",
        "task_type": "Urgent Call", "action": "CALL",
        "channel": "Phone", "sla_hours": 24,
        "title_template": "🔥 P1 CALL: {company} — {name}",
        "expected_outcome": "Schedule a meeting or demo within 24 hours",
    }
    BEST = {
        "page_id": "contact-best",
        "name": "Sara Ahmed",
        "score": 91.0, "tier": "HOT",
        "seniority": "CFO", "company_name": "Acme Corp",
        "company_ids": ["company-1"],
        "contact_owner": "",
    }
    ALL_CONTACTS = [
        BEST,
        {"name": "John", "score": 70.0},
        {"name": "Ali", "score": 65.0},
    ]

    def test_missing_tasks_db_returns_none(self, monkeypatch):
        monkeypatch.setattr(auto_tasks, "NOTION_DATABASE_ID_TASKS", None)
        result = create_company_task("c1", self.BEST, self.ALL_CONTACTS, self.SAMPLE_RULE, None)
        assert result is None

    def test_basic_payload_shape(self, monkeypatch):
        setup_task_mocks(monkeypatch)
        captured = {}
        capture_task_payload(monkeypatch, captured)

        result = create_company_task("company-1", self.BEST, self.ALL_CONTACTS, self.SAMPLE_RULE, None)

        assert result == "task-created-id"
        props = captured["payload"]["properties"]
        assert props[FIELD_TASK_TITLE]["title"][0]["text"]["content"] == "🔥 P1 CALL: Acme Corp — Sara Ahmed"
        assert props[FIELD_TASK_PRIORITY] == {"select": {"name": "Critical"}}
        assert props[FIELD_TASK_STATUS] == {"status": {"name": "Not Started"}}
        assert props[FIELD_TASK_TYPE] == {"select": {"name": "Urgent Call"}}
        assert props[FIELD_TASK_AUTO_CREATED] == {"checkbox": True}
        assert props[FIELD_TASK_AUTOMATION_TYPE] == {"select": {"name": "Lead Scoring"}}
        assert props[FIELD_TASK_CONTACT] == {"relation": [{"id": "contact-best"}]}
        assert props[FIELD_TASK_COMPANY] == {"relation": [{"id": "company-1"}]}

    def test_ai_priority_overrides_task_priority(self, monkeypatch):
        setup_task_mocks(monkeypatch)
        captured = {}
        capture_task_payload(monkeypatch, captured)
        ai_data = {"ai_priority": AI_PRIORITY_P2, "ai_action_type": AI_ACTION_CALL}

        create_company_task("company-1", self.BEST, self.ALL_CONTACTS, self.SAMPLE_RULE, None, ai_data=ai_data)

        props = captured["payload"]["properties"]
        assert props[FIELD_TASK_PRIORITY] == {"select": {"name": "High"}}
        assert props[FIELD_TASK_AUTOMATION_TYPE] == {"select": {"name": "AI Sales Actions"}}

    def test_ai_context_block_in_description(self, monkeypatch):
        setup_task_mocks(monkeypatch)
        captured = {}
        capture_task_payload(monkeypatch, captured)
        ai_data = {
            "ai_priority": AI_PRIORITY_P1,
            "ai_action_type": "Call",
            "ai_urgency": "HIGH",
            "ai_target_role": "CFO",
            "ai_signal": "Budget approved",
            "ai_pain": "ECL compliance",
            "ai_call_hook": "Ask about Q3 timeline",
        }

        create_company_task("company-1", self.BEST, self.ALL_CONTACTS, self.SAMPLE_RULE, None, ai_data=ai_data)

        desc = captured["payload"]["properties"][FIELD_TASK_DESCRIPTION]["rich_text"][0]["text"]["content"]
        assert "── Apollo AI Sales Actions ──" in desc
        assert "Apollo Action: Call" in desc
        assert "Apollo Priority: P1" in desc
        assert "Urgency: HIGH" in desc
        assert "Target Role: CFO" in desc
        assert "Budget approved" in desc
        assert "ECL compliance" in desc
        assert "Call Hooks:" in desc and "Q3 timeline" in desc

    def test_cps_context_block_in_description(self, monkeypatch):
        setup_task_mocks(monkeypatch)
        captured = {}
        capture_task_payload(monkeypatch, captured)
        cps_data = {"cps": 85.5, "priority_tier": "P1", "priority_reason": "High fit + intent", "next_action": "Call"}

        create_company_task("company-1", self.BEST, self.ALL_CONTACTS, self.SAMPLE_RULE, None, cps_data=cps_data)

        desc = captured["payload"]["properties"][FIELD_TASK_DESCRIPTION]["rich_text"][0]["text"]["content"]
        assert "── Decision Layer (CPS v7.0) ──" in desc
        assert "CPS: 85.5 (P1)" in desc
        assert "Reason: High fit + intent" in desc
        assert "CPS Action: Call" in desc

    def test_reply_intel_close_probability_boosts_priority(self, monkeypatch):
        """Close Probability ≥60 when priority is High/Medium → boost to Critical."""
        setup_task_mocks(monkeypatch)
        captured = {}
        capture_task_payload(monkeypatch, captured)
        warm_rule = dict(self.SAMPLE_RULE)
        warm_rule["priority"] = "High"
        contact = dict(self.BEST)
        contact["ai_close_probability"] = 75

        create_company_task("company-1", contact, [contact], warm_rule, None)

        props = captured["payload"]["properties"]
        assert props[FIELD_TASK_PRIORITY] == {"select": {"name": "Critical"}}

    def test_reply_intel_call_now_escalates_follow_up(self, monkeypatch):
        """AI Next Action = 'Call Now' + task_type Follow-up → escalate to Urgent Call."""
        setup_task_mocks(monkeypatch)
        captured = {}
        capture_task_payload(monkeypatch, captured)
        followup_rule = dict(self.SAMPLE_RULE)
        followup_rule["task_type"] = "Follow-up"
        followup_rule["title_template"] = "P2 FOLLOW-UP: {company} — {name}"
        followup_rule["expected_outcome"] = "Get a reply"
        contact = dict(self.BEST)
        contact["ai_next_action"] = "Call Now"

        create_company_task("company-1", contact, [contact], followup_rule, None)

        props = captured["payload"]["properties"]
        assert props[FIELD_TASK_TYPE] == {"select": {"name": "Urgent Call"}}
        # Task type and attributes are updated after escalation.
        # Note: title is NOT recomputed (computed before escalation at line 725).

    def test_no_company_id_skips_company_relation(self, monkeypatch):
        setup_task_mocks(monkeypatch)
        captured = {}
        capture_task_payload(monkeypatch, captured)

        create_company_task("NO_COMPANY", self.BEST, [self.BEST], self.SAMPLE_RULE, None)

        props = captured["payload"]["properties"]
        assert FIELD_TASK_COMPANY not in props

    def test_owner_from_company_owner(self, monkeypatch):
        setup_task_mocks(monkeypatch)
        captured = {}
        capture_task_payload(monkeypatch, captured)

        create_company_task("company-1", self.BEST, [self.BEST], self.SAMPLE_RULE, "Ibrahim")

        props = captured["payload"]["properties"]
        assert props[FIELD_TASK_OWNER] == {"select": {"name": "Ibrahim"}}
        assert props[FIELD_OWNER_SOURCE] == {"select": {"name": "Company Primary"}}

    def test_owner_from_contact_when_no_company_owner(self, monkeypatch):
        setup_task_mocks(monkeypatch)
        captured = {}
        capture_task_payload(monkeypatch, captured)
        b = dict(self.BEST)
        b["contact_owner"] = "Soha"

        create_company_task("company-1", b, [b], self.SAMPLE_RULE, None)

        props = captured["payload"]["properties"]
        assert props[FIELD_TASK_OWNER] == {"select": {"name": "Soha"}}
        assert props[FIELD_OWNER_SOURCE] == {"select": {"name": "Contact Owner"}}

    def test_due_date_from_sla_hours(self, monkeypatch):
        setup_task_mocks(monkeypatch)
        captured = {}
        capture_task_payload(monkeypatch, captured)

        create_company_task("company-1", self.BEST, [self.BEST], self.SAMPLE_RULE, None)

        props = captured["payload"]["properties"]
        # FixedDateTime is 2026-05-05 + 24h SLA = 2026-05-06
        assert props[FIELD_TASK_DUE_DATE] == {"date": {"start": "2026-05-06"}}

    def test_api_failure_returns_none(self, monkeypatch):
        setup_task_mocks(monkeypatch)

        def fail(*a, **k):
            raise Exception("API error")
        monkeypatch.setattr(auto_tasks, "notion_request", fail)

        result = create_company_task("company-1", self.BEST, [self.BEST], self.SAMPLE_RULE, None)
        assert result is None


# ─── Test: create_open_intent_task ─────────────────────────────────────

class TestCreateOpenIntentTask:
    """CRITICAL: Open Intent task payload, dedup-sensitive fields, SLA."""

    SAMPLE_RULE = {
        "tier": "L4", "priority": "Critical",
        "task_type": "Open-Intent Call", "action": "CALL",
        "channel": "Phone", "sla_hours": 2,
        "title_template": "📞 OPEN L4: {company} — {name}",
        "expected_outcome": "Reach out within 2h",
    }
    CONTACT = {
        "page_id": "contact-oi-1",
        "name": "Khaled",
        "score": 85.0, "tier": "HOT",
        "company_name": "Beta Co",
        "company_ids": ["company-oi"],
        "contact_owner": "",
        "seniority": "Director",
        "open_intent_tier": "L4",
        "open_intent_score": 92,
        "email_open_count": 5,
        "multi_open_triggered": True,
        "silent_interest": False,
        "recommended_next_channel": "Call",
        "last_opened_at": "2026-05-05T08:00:00Z",
    }

    def test_missing_tasks_db_returns_none(self, monkeypatch):
        monkeypatch.setattr(auto_tasks, "NOTION_DATABASE_ID_TASKS", None)
        result = create_open_intent_task(self.CONTACT, self.SAMPLE_RULE, None)
        assert result is None

    def test_basic_payload_shape(self, monkeypatch):
        setup_task_mocks(monkeypatch)
        captured = {}
        capture_task_payload(monkeypatch, captured)

        result = create_open_intent_task(self.CONTACT, self.SAMPLE_RULE, "Ibrahim")

        assert result == "task-created-id"
        props = captured["payload"]["properties"]
        assert props[FIELD_TASK_TITLE]["title"][0]["text"]["content"] == "📞 OPEN L4: Beta Co — Khaled"
        assert props[FIELD_TASK_PRIORITY] == {"select": {"name": "Critical"}}
        assert props[FIELD_TASK_STATUS] == {"status": {"name": "Not Started"}}
        assert props[FIELD_TASK_TYPE] == {"select": {"name": "Open-Intent Call"}}
        assert props[FIELD_TASK_AUTO_CREATED] == {"checkbox": True}
        assert props[FIELD_TASK_AUTOMATION_TYPE] == {"select": {"name": "Open Intent"}}
        assert props[FIELD_TASK_CONTACT] == {"relation": [{"id": "contact-oi-1"}]}
        assert props[FIELD_TASK_COMPANY] == {"relation": [{"id": "company-oi"}]}
        assert props[FIELD_TASK_OWNER] == {"select": {"name": "Ibrahim"}}

    def test_context_contains_open_intent_signals(self, monkeypatch):
        setup_task_mocks(monkeypatch)
        captured = {}
        capture_task_payload(monkeypatch, captured)

        create_open_intent_task(self.CONTACT, self.SAMPLE_RULE, None)

        context = captured["payload"]["properties"][FIELD_TASK_CONTEXT]["rich_text"][0]["text"]["content"]
        assert "V12 Open Intent Signal" in context
        assert "Tier: L4" in context
        assert "Score: 92" in context
        assert "Opens: 5" in context
        assert "Multi-Open: Yes" in context
        assert "SLA: 2h" in context
        assert "Last Opened: 2026-05-05T08:00:00Z" in context
        assert "Lead Score: 85" in context

    def test_description_mentions_signal_hierarchy(self, monkeypatch):
        setup_task_mocks(monkeypatch)
        captured = {}
        capture_task_payload(monkeypatch, captured)

        create_open_intent_task(self.CONTACT, self.SAMPLE_RULE, None)

        desc = captured["payload"]["properties"][FIELD_TASK_DESCRIPTION]["rich_text"][0]["text"]["content"]
        assert "V12 Signal Hierarchy" in desc
        assert "Open Intent fired for Khaled" in desc
        assert "Phone" in desc

    def test_trigger_rule_mentions_v12_version(self, monkeypatch):
        setup_task_mocks(monkeypatch)
        captured = {}
        capture_task_payload(monkeypatch, captured)

        create_open_intent_task(self.CONTACT, self.SAMPLE_RULE, None)

        trigger = captured["payload"]["properties"][FIELD_TASK_TRIGGER_RULE]["rich_text"][0]["text"]["content"]
        assert "V12 Open Intent v4.0" in trigger
        assert "L4" in trigger
        assert "Phone" in trigger

    def test_owner_from_company_owner(self, monkeypatch):
        setup_task_mocks(monkeypatch)
        captured = {}
        capture_task_payload(monkeypatch, captured)

        create_open_intent_task(self.CONTACT, self.SAMPLE_RULE, "Ragheed")

        props = captured["payload"]["properties"]
        assert props[FIELD_TASK_OWNER] == {"select": {"name": "Ragheed"}}
        assert props[FIELD_OWNER_SOURCE] == {"select": {"name": "Company Primary"}}

    def test_owner_from_contact_when_no_company_owner(self, monkeypatch):
        setup_task_mocks(monkeypatch)
        captured = {}
        capture_task_payload(monkeypatch, captured)
        c = dict(self.CONTACT)
        c["contact_owner"] = "Soha"

        create_open_intent_task(c, self.SAMPLE_RULE, None)

        props = captured["payload"]["properties"]
        assert props[FIELD_TASK_OWNER] == {"select": {"name": "Soha"}}
        assert props[FIELD_OWNER_SOURCE] == {"select": {"name": "Contact Owner"}}

    def test_no_company_ids_skips_company_relation(self, monkeypatch):
        setup_task_mocks(monkeypatch)
        captured = {}
        capture_task_payload(monkeypatch, captured)
        c = dict(self.CONTACT)
        c["company_ids"] = []

        create_open_intent_task(c, self.SAMPLE_RULE, None)

        props = captured["payload"]["properties"]
        assert FIELD_TASK_COMPANY not in props

    def test_due_date_from_sla_hours(self, monkeypatch):
        setup_task_mocks(monkeypatch)
        captured = {}
        capture_task_payload(monkeypatch, captured)

        create_open_intent_task(self.CONTACT, self.SAMPLE_RULE, None)

        props = captured["payload"]["properties"]
        # FixedDateTime 2026-05-05 + 2h SLA = 2026-05-05
        assert props[FIELD_TASK_DUE_DATE] == {"date": {"start": "2026-05-05"}}

    def test_api_failure_returns_none(self, monkeypatch):
        setup_task_mocks(monkeypatch)

        def fail(*a, **k):
            raise Exception("API error")
        monkeypatch.setattr(auto_tasks, "notion_request", fail)

        result = create_open_intent_task(self.CONTACT, self.SAMPLE_RULE, None)
        assert result is None
