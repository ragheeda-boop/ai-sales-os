"""
P1 critical business contract tests for auto_tasks.py.

Protects:
- get_recent_open_intent_tasks_by_contact() — dedup window, task type filtering
- fetch_actionable_contacts() — pagination, error handling
- fetch_opened_no_reply_contacts() — pagination, error handling
- fetch_open_intent_contacts() — pagination, error handling
- main() — dry-run, stats, P3 skip, AI_NONE skip, dedup skip, channel override,
           WhatsApp flow (Step 6), Open Intent flow (Step 7)

NO real Notion/Claude/API calls. All mocks.
"""

import sys
from pathlib import Path
from types import SimpleNamespace
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "scripts"
AUTOMATION = SCRIPTS / "automation"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(AUTOMATION))

from typing import Dict, List, Optional
from core.constants import (
    FIELD_TASK_TYPE, FIELD_TASK_CONTACT, FIELD_TASK_COMPANY,
    FIELD_PRIMARY_COMPANY_OWNER, FIELD_PRIORITY_TIER,
    FIELD_COMPANY_PRIORITY_SCORE, FIELD_AI_ACTION_TYPE,
    FIELD_AI_PRIORITY, FIELD_AI_URGENCY, FIELD_AI_SIGNAL,
    FIELD_AI_PAIN_SUMMARY, FIELD_AI_TARGET_ROLE, FIELD_AI_CALL_HOOK,
    FIELD_BEST_CONTACT, FIELD_NEXT_ACTION, FIELD_PRIORITY_REASON,
    FIELD_ACTION_OWNER, FIELD_ACTION_SLA,
    FIELD_LEAD_SCORE, FIELD_ACTION_READY, FIELD_EMAIL_OPEN_COUNT,
    FIELD_REPLIED, FIELD_OPEN_INTENT_TIER, FIELD_MULTI_OPEN_TRIGGERED,
    FIELD_OPEN_INTENT_SCORE,
    PRIORITY_P1, PRIORITY_P3,
    AI_ACTION_NONE,
    CHANNEL_PHONE, CHANNEL_EMAIL,
)
import pytest
from automation import auto_tasks
import task_fetcher as tf  # short path matches auto_tasks.py


# ─── Helpers ─────────────────────────────────────────────────────────────

class DummyRateLimiter:
    def wait(self):
        return None


def make_contact_page(page_id="c-1", score=85):
    """Minimal Notion page dict that extract_contact_info can parse."""
    return {
        "id": page_id,
        "properties": {
            FIELD_LEAD_SCORE: {"number": float(score)},
            FIELD_ACTION_READY: {"checkbox": True},
            FIELD_EMAIL_OPEN_COUNT: {"number": 3.0},
            FIELD_REPLIED: {"checkbox": False},
            FIELD_OPEN_INTENT_TIER: {"select": None},
            FIELD_MULTI_OPEN_TRIGGERED: {"checkbox": False},
            FIELD_OPEN_INTENT_SCORE: {"number": 0.0},
        }
    }


def make_oi_task_page(contact_id="c-1", task_type="Open-Intent Call"):
    """Minimal Notion page with contact relation and task type."""
    return {
        "id": "task-page-id",
        "properties": {
            FIELD_TASK_CONTACT: {"relation": [{"id": contact_id}]},
            FIELD_TASK_TYPE: {"select": {"name": task_type}},
        }
    }


def make_company_page(company_id="comp-1", tier="P1"):
    """Minimal Notion company page for Step 4b preload."""
    props = {
        FIELD_PRIMARY_COMPANY_OWNER: {"select": {"name": "Ibrahim"}},
        FIELD_PRIORITY_TIER: {"select": {"name": tier}},
        FIELD_COMPANY_PRIORITY_SCORE: {"number": 85.0},
        FIELD_AI_ACTION_TYPE: {"select": None},
        FIELD_AI_PRIORITY: {"select": None},
        FIELD_AI_URGENCY: {"select": None},
        FIELD_AI_SIGNAL: {"rich_text": []},
        FIELD_AI_PAIN_SUMMARY: {"rich_text": []},
        FIELD_AI_TARGET_ROLE: {"rich_text": []},
        FIELD_AI_CALL_HOOK: {"rich_text": []},
        FIELD_BEST_CONTACT: {"rich_text": []},
        FIELD_NEXT_ACTION: {"select": None},
        FIELD_PRIORITY_REASON: {"rich_text": []},
        FIELD_ACTION_OWNER: {"select": None},
        FIELD_ACTION_SLA: {"select": None},
    }
    return {"id": company_id, "properties": props}


def make_contact_info(overrides=None):
    """Full contact_info dict expected by main() Step 2 filters."""
    info = {
        "page_id": "c-1", "name": "Sara",
        "score": 85.0, "tier": "HOT", "seniority": "CFO",
        "country": "", "outreach_status": "Active",
        "dnc": False, "company_ids": ["comp-1"],
        "company_name": "Acme Corp", "contact_owner": "",
        "has_phone": True, "has_email": True,
        "email_opened": True, "email_open_count": 3, "replied": False,
        "ai_close_probability": 0.0, "ai_next_action": "", "ai_reply_status": "",
        "routing_authority": "", "primary_pipeline": "",
        "execution_mode": "", "preferred_channel": "", "conflict_status": "",
        "open_intent_tier": "", "open_intent_score": 0,
        "silent_interest": False, "multi_open_triggered": False,
        "recommended_next_channel": "", "last_opened_at": "",
    }
    if overrides:
        info.update(overrides)
    return info


def capture_stats():
    """Return a function that captures the stats passed to json.dump,
    and a dict reference to check after main() runs."""
    captured: Dict = {}

    class CaptureFile:
        def write(self, s):
            pass

    def fake_dump(stats, f, **kw):
        captured.clear()
        captured.update(stats)

    return captured, fake_dump


def run_main(monkeypatch, argv=None, contacts_info=None,
             company_tasks=None, wa_pages=None, oi_pages=None,
             company_page_builder=None, create_task_result="task-id",
             create_oi_result="task-id"):
    """Set up all mocks needed to run main() and return captured stats dict."""
    if argv is None:
        argv = ["auto_tasks.py"]
    if contacts_info is None:
        contacts_info = []
    if company_tasks is None:
        company_tasks = {}
    if wa_pages is None:
        wa_pages = []
    if oi_pages is None:
        oi_pages = []
    if company_page_builder is None:
        company_page_builder = make_company_page

    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(auto_tasks, "mark_overdue_tasks", lambda: None)
    monkeypatch.setattr(auto_tasks, "rate_limiter", DummyRateLimiter())
    monkeypatch.setattr(tf, "rate_limiter", DummyRateLimiter())

    # Build controlled contact_info from Notion pages
    cpages = [make_contact_page() for _ in contacts_info]
    monkeypatch.setattr(auto_tasks, "fetch_actionable_contacts", lambda: cpages)

    # Return controlled info dicts from extract_contact_info
    info_iter = iter(contacts_info)
    monkeypatch.setattr(auto_tasks, "extract_contact_info", lambda page: next(info_iter))

    monkeypatch.setattr(auto_tasks, "get_companies_with_open_tasks", lambda: company_tasks)

    # Step 4b company preload: notion_request GET per company (in auto_tasks.py main())
    def mock_notion_req(method, url, json=None):
        return SimpleNamespace(json=lambda: company_page_builder())
    monkeypatch.setattr(auto_tasks, "notion_request", mock_notion_req)
    monkeypatch.setattr(tf, "notion_request", mock_notion_req)

    monkeypatch.setattr(auto_tasks, "create_company_task",
                        lambda *a, **k: create_task_result)
    monkeypatch.setattr(auto_tasks, "fetch_opened_no_reply_contacts", lambda: wa_pages)
    monkeypatch.setattr(auto_tasks, "fetch_open_intent_contacts", lambda: oi_pages)
    monkeypatch.setattr(auto_tasks, "create_open_intent_task",
                        lambda *a, **k: create_oi_result)

    captured, fake_dump = capture_stats()
    monkeypatch.setattr("json.dump", fake_dump)

    auto_tasks.main()
    return captured


# ─── Test: get_recent_open_intent_tasks_by_contact ──────────────────────

class TestGetRecentOpenIntentTasks:
    """CRITICAL: 72h contact-level dedup for Open-Intent tasks."""

    def test_returns_empty_dict_when_no_tasks_db(self, monkeypatch):
        monkeypatch.setattr(tf, "NOTION_DATABASE_ID_TASKS", None)
        result = auto_tasks.get_recent_open_intent_tasks_by_contact()
        assert result == {}

    def test_returns_empty_when_no_tasks_found(self, monkeypatch):
        monkeypatch.setattr(tf, "NOTION_DATABASE_ID_TASKS", "tasks-db")
        monkeypatch.setattr(tf, "rate_limiter", DummyRateLimiter())

        def fake(method, url, json=None):
            return SimpleNamespace(json=lambda: {"results": [], "has_more": False})
        monkeypatch.setattr(tf, "notion_request", fake)

        result = auto_tasks.get_recent_open_intent_tasks_by_contact()
        assert result == {}

    def test_open_task_blocks_dedup(self, monkeypatch):
        monkeypatch.setattr(tf, "NOTION_DATABASE_ID_TASKS", "tasks-db")
        monkeypatch.setattr(tf, "rate_limiter", DummyRateLimiter())
        calls = []

        def fake(method, url, json=None):
            calls.append(json)
            return SimpleNamespace(json=lambda: {
                "results": [make_oi_task_page("c-1", "Open-Intent Call")],
                "has_more": False,
            })
        monkeypatch.setattr(tf, "notion_request", fake)

        result = auto_tasks.get_recent_open_intent_tasks_by_contact()
        assert result == {"c-1": {"Open-Intent Call"}}

    def test_multiple_task_types_per_contact(self, monkeypatch):
        monkeypatch.setattr(tf, "NOTION_DATABASE_ID_TASKS", "tasks-db")
        monkeypatch.setattr(tf, "rate_limiter", DummyRateLimiter())

        def fake(method, url, json=None):
            return SimpleNamespace(json=lambda: {
                "results": [
                    make_oi_task_page("c-1", "Open-Intent Call"),
                    make_oi_task_page("c-1", "Open-Intent Email"),
                ],
                "has_more": False,
            })
        monkeypatch.setattr(tf, "notion_request", fake)

        result = auto_tasks.get_recent_open_intent_tasks_by_contact()
        assert result == {"c-1": {"Open-Intent Call", "Open-Intent Email"}}

    def test_uses_created_time_filter_for_72h_window(self, monkeypatch):
        monkeypatch.setattr(tf, "NOTION_DATABASE_ID_TASKS", "tasks-db")
        monkeypatch.setattr(tf, "rate_limiter", DummyRateLimiter())
        captured = {}

        def fake(method, url, json=None):
            captured["filter"] = json.get("filter")
            return SimpleNamespace(json=lambda: {"results": [], "has_more": False})
        monkeypatch.setattr(tf, "notion_request", fake)

        auto_tasks.get_recent_open_intent_tasks_by_contact()
        filt = captured["filter"]
        assert "created_time" in str(filt)
        assert "on_or_after" in str(filt)

    def test_handles_api_error_gracefully(self, monkeypatch):
        monkeypatch.setattr(tf, "NOTION_DATABASE_ID_TASKS", "tasks-db")
        monkeypatch.setattr(tf, "rate_limiter", DummyRateLimiter())

        def fail(*a, **k):
            raise Exception("API error")
        monkeypatch.setattr(tf, "notion_request", fail)

        result = auto_tasks.get_recent_open_intent_tasks_by_contact()
        assert result == {}


# ─── Test: fetch functions ──────────────────────────────────────────────

class TestFetchActionableContacts:
    """CRITICAL: Action Ready contact fetch with pagination and error handling."""

    def test_returns_empty_on_api_error(self, monkeypatch):
        monkeypatch.setattr(tf, "rate_limiter", DummyRateLimiter())

        def fail(*a, **k):
            raise Exception("API error")
        monkeypatch.setattr(tf, "notion_request", fail)

        result = auto_tasks.fetch_actionable_contacts()
        assert result == []

    def test_pagination_follows_next_cursor(self, monkeypatch):
        monkeypatch.setattr(tf, "rate_limiter", DummyRateLimiter())
        call_count = [0]

        def fake(method, url, json=None):
            call_count[0] += 1
            if call_count[0] == 1:
                return SimpleNamespace(json=lambda: {
                    "results": [make_contact_page("c-1")],
                    "has_more": True,
                    "next_cursor": "cursor-2",
                })
            return SimpleNamespace(json=lambda: {
                "results": [make_contact_page("c-2")],
                "has_more": False,
            })
        monkeypatch.setattr(tf, "notion_request", fake)

        result = auto_tasks.fetch_actionable_contacts()
        assert len(result) == 2
        assert call_count[0] == 2

    def test_filter_includes_action_ready_and_score(self, monkeypatch):
        monkeypatch.setattr(tf, "rate_limiter", DummyRateLimiter())
        captured = {}

        def fake(method, url, json=None):
            captured["json"] = json
            return SimpleNamespace(json=lambda: {"results": [], "has_more": False})
        monkeypatch.setattr(tf, "notion_request", fake)

        auto_tasks.fetch_actionable_contacts()
        filt = captured["json"]["filter"]["and"]
        assert any(p.get("property") == FIELD_ACTION_READY for p in filt)
        assert any(p.get("property") == FIELD_LEAD_SCORE for p in filt)


class TestFetchOpenedNoReply:
    """CRITICAL: Rule 3 opened-no-reply fetch."""

    def test_returns_empty_on_api_error(self, monkeypatch):
        monkeypatch.setattr(tf, "rate_limiter", DummyRateLimiter())

        def fail(*a, **k):
            raise Exception("API error")
        monkeypatch.setattr(tf, "notion_request", fail)

        result = auto_tasks.fetch_opened_no_reply_contacts()
        assert result == []

    def test_filter_includes_open_count_and_replied(self, monkeypatch):
        monkeypatch.setattr(tf, "rate_limiter", DummyRateLimiter())
        captured = {}

        def fake(method, url, json=None):
            captured["json"] = json
            return SimpleNamespace(json=lambda: {"results": [], "has_more": False})
        monkeypatch.setattr(tf, "notion_request", fake)

        auto_tasks.fetch_opened_no_reply_contacts()
        filt = captured["json"]["filter"]["and"]
        assert any(p.get("property") == FIELD_EMAIL_OPEN_COUNT for p in filt)
        assert any(p.get("property") == FIELD_REPLIED for p in filt)


class TestFetchOpenIntentContacts:
    """CRITICAL: V12 Open Intent contact fetch."""

    def test_returns_empty_on_api_error(self, monkeypatch):
        monkeypatch.setattr(tf, "rate_limiter", DummyRateLimiter())

        def fail(*a, **k):
            raise Exception("API error")
        monkeypatch.setattr(tf, "notion_request", fail)

        result = auto_tasks.fetch_open_intent_contacts()
        assert result == []

    def test_filter_includes_oi_tier_and_multi_open(self, monkeypatch):
        captured = {}

        def fake(method, url, json=None):
            captured["json"] = json
            return SimpleNamespace(json=lambda: {"results": [], "has_more": False})
        func_globals = auto_tasks.fetch_open_intent_contacts.__globals__
        monkeypatch.setitem(func_globals, "notion_request", fake)
        monkeypatch.setitem(func_globals, "rate_limiter", DummyRateLimiter())

        auto_tasks.fetch_open_intent_contacts()
        filt = captured["json"]["filter"]["and"]
        # The tier/multi-open filter is nested inside an OR clause
        or_entries = [c for c in filt if "or" in c]
        assert len(or_entries) == 1
        or_items = or_entries[0]["or"]
        assert any(p.get("property") == FIELD_OPEN_INTENT_TIER for p in or_items)
        assert any(p.get("property") == FIELD_MULTI_OPEN_TRIGGERED for p in or_items)

    def test_filter_excludes_replied(self, monkeypatch):
        captured = {}

        def fake(method, url, json=None):
            captured["json"] = json
            return SimpleNamespace(json=lambda: {"results": [], "has_more": False})
        func_globals = auto_tasks.fetch_open_intent_contacts.__globals__
        monkeypatch.setitem(func_globals, "notion_request", fake)
        monkeypatch.setitem(func_globals, "rate_limiter", DummyRateLimiter())

        auto_tasks.fetch_open_intent_contacts()
        filt = captured["json"]["filter"]["and"]
        assert any(p.get("property") == FIELD_REPLIED for p in filt)


# ─── Test: main() orchestration loop ────────────────────────────────────

class TestMainOrchestration:
    """CRITICAL: main() orchestration loop — stats, routing, branching."""

    def test_dry_run_increments_stats_no_writes(self, monkeypatch):
        """Dry-run mode: stats accumulate but create_company_task is never called."""
        called = []

        def no_create(*a, **k):
            called.append(True)
            return "task-id"
        monkeypatch.setattr(auto_tasks, "create_company_task", no_create)

        info = make_contact_info()
        stats = run_main(monkeypatch, argv=["auto_tasks.py", "--dry-run"],
                         contacts_info=[info])

        assert stats["tasks_created"] == 1
        assert stats["cps_driven"] == 1
        assert stats["companies_processed"] == 1
        assert len(called) == 0  # create_company_task not called in dry-run

    def test_p3_company_skips_no_task_created(self, monkeypatch):
        """P3 priority tier → no task, skipped_p3_no_task incremented."""
        def p3_company_page(cid="comp-1"):
            return make_company_page(cid, tier="P3")

        info = make_contact_info()
        stats = run_main(monkeypatch, contacts_info=[info],
                         company_page_builder=lambda: p3_company_page())

        assert stats["skipped_p3_no_task"] == 1
        assert stats["tasks_created"] == 0
        assert stats["companies_processed"] == 0

    def test_ai_action_none_skips_company(self, monkeypatch):
        """AI Action Type = None → skip, stat incremented."""
        def company_page_with_ai_none(cid="comp-1"):
            page = make_company_page(cid)
            page["properties"][FIELD_AI_ACTION_TYPE] = {"select": {"name": AI_ACTION_NONE}}
            return page

        info = make_contact_info()
        stats = run_main(monkeypatch, contacts_info=[info],
                         company_page_builder=lambda: company_page_with_ai_none())

        assert stats["skipped_ai_action_none"] == 1
        assert stats["tasks_created"] == 0

    def test_company_dedup_skips_duplicate_task_type(self, monkeypatch):
        """Company with existing open task → skip."""
        info = make_contact_info()
        stats = run_main(monkeypatch, contacts_info=[info],
                         company_tasks={"comp-1": {"Urgent Call"}})

        assert stats["skipped_open_task"] == 1
        assert stats["tasks_created"] == 0

    def test_channel_rule1_override_applied_on_copied_rule(self, monkeypatch):
        """Saudi contact triggers Rule 1 → channel=Phone, rule is a copy (no CPS_RULES mutation).
        Rule 1 fires when the CPS-default channel is NOT already Phone (e.g. P2→Email)."""
        def p2_company_page(cid="comp-1"):
            return make_company_page(cid, tier="P2")

        info = make_contact_info({"country": "Saudi Arabia", "has_phone": True, "score": 85})
        stats = run_main(monkeypatch, argv=["auto_tasks.py", "--dry-run"],
                         contacts_info=[info],
                         company_page_builder=lambda: p2_company_page())

        assert stats.get("channel_rule1_applied", 0) == 1
        # rule = dict(rule) copy was made — original CPS_RULES unchanged
        assert auto_tasks.CPS_RULES["P2"]["default"]["channel"] == "Email"

    def test_channel_rule2_email_fallback(self, monkeypatch):
        """No phone + has email → Rule 2, channel=Email."""
        info = make_contact_info({"has_phone": False, "has_email": True})
        stats = run_main(monkeypatch, argv=["auto_tasks.py", "--dry-run"],
                         contacts_info=[info])

        assert stats.get("channel_rule2_applied", 0) == 1

    def test_step6_whatsapp_flow_dry_run(self, monkeypatch):
        """Step 6 WhatsApp follow-ups work under dry-run."""
        wa_info = make_contact_info({"company_ids": ["comp-2"], "has_phone": True})
        wa_page = make_contact_page("c-wa")

        # For Step 6, we need extract_contact_info to return proper info for WA pages
        info = make_contact_info()

        # We'll use the mock extract that alternates returns
        infos = [info, wa_info]
        info_iter = iter(infos)

        monkeypatch.setattr(auto_tasks, "extract_contact_info", lambda page: next(info_iter))
        monkeypatch.setattr(auto_tasks, "mark_overdue_tasks", lambda: None)
        monkeypatch.setattr(tf, "rate_limiter", DummyRateLimiter())
        monkeypatch.setattr(auto_tasks, "fetch_actionable_contacts", lambda: [make_contact_page()])
        monkeypatch.setattr(auto_tasks, "get_companies_with_open_tasks", lambda: {})
        monkeypatch.setattr(auto_tasks, "fetch_opened_no_reply_contacts", lambda: [wa_page])
        monkeypatch.setattr(auto_tasks, "fetch_open_intent_contacts", lambda: [])
        monkeypatch.setattr(sys, "argv", ["auto_tasks.py", "--dry-run"])

        captured, fake_dump = capture_stats()
        monkeypatch.setattr("json.dump", fake_dump)

        auto_tasks.main()
        assert captured["whatsapp_followups_created"] == 1

    def test_step7_open_intent_flow(self, monkeypatch):
        """Step 7 Open Intent tasks are created."""
        oi_info = make_contact_info({
            "open_intent_tier": "L4",
            "multi_open_triggered": True,
            "recommended_next_channel": "Call",
        })
        oi_pages = [make_contact_page("c-oi")]

        # extract needs to handle both Step 2 contacts and Step 7 OI contacts
        base_info = make_contact_info()
        infos = [base_info, oi_info]
        info_iter = iter(infos)

        monkeypatch.setattr(auto_tasks, "extract_contact_info", lambda page: next(info_iter))
        monkeypatch.setattr(auto_tasks, "mark_overdue_tasks", lambda: None)
        monkeypatch.setattr(tf, "rate_limiter", DummyRateLimiter())
        monkeypatch.setattr(auto_tasks, "fetch_actionable_contacts", lambda: [make_contact_page()])
        monkeypatch.setattr(auto_tasks, "get_companies_with_open_tasks", lambda: {})
        monkeypatch.setattr(auto_tasks, "fetch_opened_no_reply_contacts", lambda: [])
        monkeypatch.setattr(auto_tasks, "fetch_open_intent_contacts", lambda: oi_pages)
        monkeypatch.setattr(auto_tasks, "create_company_task",
                            lambda *a, **k: "task-id")
        monkeypatch.setattr(auto_tasks, "create_open_intent_task",
                            lambda *a, **k: "oi-task-id")
        monkeypatch.setattr(sys, "argv", ["auto_tasks.py"])

        captured, fake_dump = capture_stats()
        monkeypatch.setattr("json.dump", fake_dump)

        auto_tasks.main()
        assert captured["open_intent_tasks_created"] == 1
        assert captured["open_intent_l4"] == 1

    def test_create_company_task_api_failure_increments_error(self, monkeypatch):
        """create_company_task returns None → errors stat incremented."""
        info = make_contact_info()
        stats = run_main(monkeypatch, contacts_info=[info],
                         create_task_result=None)

        assert stats["errors"] == 1
        assert stats["tasks_created"] == 0

    def test_no_company_contacts_skipped(self, monkeypatch):
        """Contacts without company relation → skipped."""
        info = make_contact_info({"company_ids": []})
        stats = run_main(monkeypatch, contacts_info=[info])

        assert stats["skipped_no_company"] == 1
        assert stats["tasks_created"] == 0

    def test_mutually_exclusive_flags_error(self, monkeypatch):
        """--skip-open-intent + --only-open-intent → argparse error."""
        monkeypatch.setattr(sys, "argv", ["auto_tasks.py", "--skip-open-intent", "--only-open-intent"])
        monkeypatch.setattr(auto_tasks, "mark_overdue_tasks", lambda: None)
        monkeypatch.setattr(tf, "rate_limiter", DummyRateLimiter())

        import io
        from contextlib import redirect_stderr
        stderr = io.StringIO()
        with pytest.raises(SystemExit):
            with redirect_stderr(stderr):
                auto_tasks.main()
        assert "mutually exclusive" in stderr.getvalue()
