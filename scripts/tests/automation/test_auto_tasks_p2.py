"""
P2 regression tests for auto_tasks.py remaining contracts.

Protects:
- extract_contact_info(): field parsing, missing fields, edge cases
- group_contacts_by_company(): grouping, sorting, edge cases
- main(): --mark-overdue, --only-open-intent, --skip-open-intent, --limit,
         legacy HOT/WARM fallback, score below WARM skip, Step 4b preload,
         stats output shape
- helper integrity: import safety, no deprecated module imports

NO real Notion/API calls. All mocks.
"""

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "scripts"
AUTOMATION = SCRIPTS / "automation"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(AUTOMATION))

import pytest
from core.constants import (
    FIELD_FULL_NAME, FIELD_LEAD_SCORE, FIELD_LEAD_TIER, FIELD_SENIORITY,
    FIELD_COUNTRY, FIELD_OUTREACH_STATUS, FIELD_DO_NOT_CALL,
    FIELD_EMAIL_OPENED, FIELD_EMAIL_OPEN_COUNT, FIELD_REPLIED,
    FIELD_CONTACT_OWNER,
    FIELD_AI_CLOSE_PROBABILITY, FIELD_AI_NEXT_ACTION, FIELD_AI_REPLY_STATUS,
    FIELD_ROUTING_AUTHORITY, FIELD_PRIMARY_PIPELINE, FIELD_EXECUTION_MODE,
    FIELD_PREFERRED_CHANNEL, FIELD_CONFLICT_STATUS,
    FIELD_OPEN_INTENT_TIER, FIELD_OPEN_INTENT_SCORE,
    FIELD_SILENT_INTEREST, FIELD_MULTI_OPEN_TRIGGERED,
    FIELD_RECOMMENDED_NEXT_CHANNEL, FIELD_LAST_OPENED_AT,
    FIELD_WORK_PHONE, FIELD_MOBILE_PHONE, FIELD_CORPORATE_PHONE,
    FIELD_HOME_PHONE, FIELD_OTHER_PHONE,
    FIELD_EMAIL,
    FIELD_ACTION_READY, FIELD_STAGE,
    FIELD_PRIMARY_COMPANY_OWNER, FIELD_PRIORITY_TIER,
    FIELD_COMPANY_PRIORITY_SCORE, FIELD_AI_ACTION_TYPE,
    FIELD_AI_PRIORITY,
)
from automation import auto_tasks


# ─── Helpers ─────────────────────────────────────────────────────────────

class DummyRateLimiter:
    def wait(self):
        return None


def make_full_page(overrides=None):
    """Build a full Notion page dict with all fields populated."""
    props = {
        FIELD_FULL_NAME: {"title": [{"text": {"content": "Sara Ahmed"}}]},
        FIELD_LEAD_SCORE: {"number": 85.0},
        FIELD_LEAD_TIER: {"select": {"name": "HOT"}},
        FIELD_SENIORITY: {"select": {"name": "CFO"}},
        FIELD_COUNTRY: {"type": "rich_text", "rich_text": [{"text": {"content": "Saudi Arabia"}}]},
        FIELD_OUTREACH_STATUS: {"select": {"name": "Active"}},
        FIELD_DO_NOT_CALL: {"checkbox": False},
        FIELD_EMAIL_OPENED: {"checkbox": True},
        FIELD_EMAIL_OPEN_COUNT: {"number": 3.0},
        FIELD_REPLIED: {"checkbox": False},
        FIELD_CONTACT_OWNER: {"rich_text": [{"text": {"content": "Ibrahim"}}]},
        FIELD_AI_CLOSE_PROBABILITY: {"number": 75.0},
        FIELD_AI_NEXT_ACTION: {"select": {"name": "Call Now"}},
        FIELD_AI_REPLY_STATUS: {"select": {"name": "Interested"}},
        FIELD_ROUTING_AUTHORITY: {"select": {"name": "Apollo Auto"}},
        FIELD_PRIMARY_PIPELINE: {"select": {"name": "Apollo"}},
        FIELD_EXECUTION_MODE: {"select": {"name": ""}},
        FIELD_PREFERRED_CHANNEL: {"select": {"name": "Email"}},
        FIELD_CONFLICT_STATUS: {"select": {"name": ""}},
        FIELD_OPEN_INTENT_TIER: {"select": {"name": "L4"}},
        FIELD_OPEN_INTENT_SCORE: {"number": 92.0},
        FIELD_SILENT_INTEREST: {"checkbox": True},
        FIELD_MULTI_OPEN_TRIGGERED: {"checkbox": True},
        FIELD_RECOMMENDED_NEXT_CHANNEL: {"select": {"name": "Call"}},
        FIELD_LAST_OPENED_AT: {"date": {"start": "2026-05-05T08:00:00Z"}},
        FIELD_WORK_PHONE: {"phone_number": "+966501234567"},
        FIELD_EMAIL: {"email": "sara@acme.com"},
        "Company": {"relation": [{"id": "company-1"}, {"id": "company-2"}]},
        "Company Name for Emails": {"rich_text": [{"text": {"content": "Acme Corp"}}]},
    }
    page = {"id": "contact-full", "properties": props}
    if overrides:
        page["properties"].update(overrides)
    return page


def make_minimal_page():
    """Minimal page for testing default fallbacks."""
    return {"id": "minimal", "properties": {}}


def make_contact_info(company_ids=None, score=85, seniority="CFO", tier="HOT"):
    """Build a complete contact_info dict matching extract_contact_info output."""
    return {
        "page_id": f"c-{score}",
        "name": f"Test-{score}",
        "score": float(score),
        "tier": tier,
        "seniority": seniority,
        "country": "",
        "outreach_status": "Active",
        "dnc": False,
        "company_ids": company_ids if company_ids is not None else ["comp-default"],
        "company_name": "Acme Corp",
        "contact_owner": "",
        "has_phone": True,
        "has_email": True,
        "email_opened": False,
        "email_open_count": 0,
        "replied": False,
        "ai_close_probability": 0.0,
        "ai_next_action": "",
        "ai_reply_status": "",
        "routing_authority": "",
        "primary_pipeline": "",
        "execution_mode": "",
        "preferred_channel": "",
        "conflict_status": "",
        "open_intent_tier": "",
        "open_intent_score": 0,
        "silent_interest": False,
        "multi_open_triggered": False,
        "recommended_next_channel": "",
        "last_opened_at": "",
    }


def capture_stats():
    captured = {}
    class CaptureFile:
        def write(self, s): pass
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
        company_page_builder = lambda cid="comp-1": {
            "id": cid, "properties": {
                FIELD_PRIMARY_PIPELINE: {"select": None},
                FIELD_PRIMARY_COMPANY_OWNER: {"select": {"name": "Ibrahim"}},
                FIELD_PRIORITY_TIER: {"select": {"name": "P1"}},
                FIELD_COMPANY_PRIORITY_SCORE: {"number": 85.0},
                FIELD_AI_ACTION_TYPE: {"select": None},
            }
        }

    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(auto_tasks, "mark_overdue_tasks", lambda: None)
    monkeypatch.setattr(auto_tasks, "rate_limiter", DummyRateLimiter())

    cpages = [SimpleNamespace(**{"id": "dummy"}) for _ in contacts_info]
    monkeypatch.setattr(auto_tasks, "fetch_actionable_contacts", lambda: cpages)

    from automation import task_fetcher as tf
    info_iter = iter(contacts_info)
    monkeypatch.setitem(auto_tasks.main.__globals__, "extract_contact_info", lambda page: next(info_iter))

    monkeypatch.setattr(auto_tasks, "get_companies_with_open_tasks", lambda: company_tasks)

    def mock_notion_req(method, url, json=None):
        cid = url.rsplit("/", 1)[-1] if "/pages/" in url else "comp-1"
        def build():
            result = dict(company_page_builder()) if callable(company_page_builder) else dict(company_page_builder)
            result["id"] = cid
            return result
        return SimpleNamespace(json=build)
    monkeypatch.setattr(auto_tasks, "notion_request", mock_notion_req)
    # Also patch task_fetcher if notion_request is used there
    g = auto_tasks.fetch_actionable_contacts.__globals__
    monkeypatch.setitem(g, "notion_request", mock_notion_req)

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


# ─── A. Test: extract_contact_info ─────────────────────────────────────

class TestExtractContactInfo:
    """Lock contact page field parsing — all field types and defaults."""

    def test_full_page_all_fields(self):
        result = auto_tasks.extract_contact_info(make_full_page())
        assert result["page_id"] == "contact-full"
        assert result["name"] == "Sara Ahmed"
        assert result["score"] == 85.0
        assert result["tier"] == "HOT"
        assert result["seniority"] == "CFO"
        assert result["country"] == "Saudi Arabia"
        assert result["outreach_status"] == "Active"
        assert result["dnc"] is False
        assert result["company_ids"] == ["company-1", "company-2"]
        assert result["company_name"] == "Acme Corp"
        assert result["contact_owner"] == "Ibrahim"
        assert result["has_phone"] is True
        assert result["has_email"] is True
        assert result["email_opened"] is True
        assert result["email_open_count"] == 3
        assert result["replied"] is False
        assert result["ai_close_probability"] == 75
        assert result["ai_next_action"] == "Call Now"
        assert result["ai_reply_status"] == "Interested"
        assert result["routing_authority"] == "Apollo Auto"
        assert result["primary_pipeline"] == "Apollo"
        assert result["execution_mode"] == ""
        assert result["preferred_channel"] == "Email"
        assert result["conflict_status"] == ""
        assert result["open_intent_tier"] == "L4"
        assert result["open_intent_score"] == 92
        assert result["silent_interest"] is True
        assert result["multi_open_triggered"] is True
        assert result["recommended_next_channel"] == "Call"
        assert result["last_opened_at"] == "2026-05-05T08:00:00Z"

    def test_minimal_page_defaults(self):
        result = auto_tasks.extract_contact_info(make_minimal_page())
        assert result["page_id"] == "minimal"
        assert result["name"] == ""
        assert result["score"] == 0
        assert result["tier"] == ""
        assert result["seniority"] == ""
        assert result["country"] == ""
        assert result["outreach_status"] == ""
        assert result["dnc"] is False
        assert result["company_ids"] == []
        assert result["company_name"] == ""
        assert result["contact_owner"] == ""
        assert result["has_phone"] is False
        assert result["has_email"] is False
        assert result["email_opened"] is False
        assert result["email_open_count"] == 0
        assert result["replied"] is False
        assert result["ai_close_probability"] == 0
        assert result["ai_next_action"] == ""
        assert result["ai_reply_status"] == ""
        assert result["routing_authority"] == ""
        assert result["primary_pipeline"] == ""
        assert result["execution_mode"] == ""
        assert result["preferred_channel"] == ""
        assert result["conflict_status"] == ""
        assert result["open_intent_tier"] == ""
        assert result["open_intent_score"] == 0
        assert result["silent_interest"] is False
        assert result["multi_open_triggered"] is False
        assert result["recommended_next_channel"] == ""
        assert result["last_opened_at"] == ""

    def test_country_select_fallback(self):
        """Country can be rich_text or select type — must handle both."""
        page = make_full_page({FIELD_COUNTRY: {"select": {"name": "KSA"}}})
        result = auto_tasks.extract_contact_info(page)
        assert result["country"] == "KSA"

    def test_country_rich_text_priority(self):
        """If type is rich_text, use rich_text value even if select exists."""
        page = make_full_page({
            FIELD_COUNTRY: {
                "type": "rich_text",
                "rich_text": [{"text": {"content": "Egypt"}}],
            }
        })
        result = auto_tasks.extract_contact_info(page)
        assert result["country"] == "Egypt"

    def test_no_company_relation(self):
        page = make_full_page({"Company": {"relation": []}})
        result = auto_tasks.extract_contact_info(page)
        assert result["company_ids"] == []

    def test_none_score_defaults_to_zero(self):
        page = make_full_page({FIELD_LEAD_SCORE: {"number": None}})
        result = auto_tasks.extract_contact_info(page)
        assert result["score"] == 0

    def test_empty_phone_fallback(self):
        """No phone fields populated → has_phone=False."""
        page = make_full_page({
            FIELD_WORK_PHONE: {"phone_number": ""},
            FIELD_MOBILE_PHONE: {"phone_number": ""},
            FIELD_CORPORATE_PHONE: {"phone_number": ""},
            FIELD_HOME_PHONE: {"phone_number": None},
            FIELD_OTHER_PHONE: {"phone_number": None},
        })
        result = auto_tasks.extract_contact_info(page)
        assert result["has_phone"] is False

    def test_any_phone_triggers_has_phone(self):
        """Any single populated phone field → has_phone=True."""
        page = make_full_page({
            FIELD_WORK_PHONE: {"phone_number": ""},
            FIELD_MOBILE_PHONE: {"phone_number": "+966501234567"},
        })
        result = auto_tasks.extract_contact_info(page)
        assert result["has_phone"] is True

    def test_email_field(self):
        page = make_full_page({FIELD_EMAIL: {"email": "test@example.com"}})
        result = auto_tasks.extract_contact_info(page)
        assert result["has_email"] is True

    def test_empty_email(self):
        page = make_full_page({FIELD_EMAIL: {"email": ""}})
        result = auto_tasks.extract_contact_info(page)
        assert result["has_email"] is False

    def test_missing_last_opened_at(self):
        """When date property is missing, last_opened_at should be empty string."""
        page = make_full_page({FIELD_LAST_OPENED_AT: {"date": None}})
        result = auto_tasks.extract_contact_info(page)
        assert result["last_opened_at"] == ""

    def test_last_opened_at_not_present(self):
        """When the FIELD_LAST_OPENED_AT property is completely absent."""
        props = make_full_page()["properties"]
        props.pop(FIELD_LAST_OPENED_AT, None)
        page = {"id": "test", "properties": props}
        result = auto_tasks.extract_contact_info(page)
        assert result["last_opened_at"] == ""


# ─── B. Test: group_contacts_by_company ────────────────────────────────

class TestGroupContactsByCompany:
    """Lock company grouping and score sorting."""

    def test_groups_by_company_id(self):
        contacts = [
            make_contact_info(["c1"], score=80, seniority="CEO", tier="HOT"),
            make_contact_info(["c2"], score=60, seniority="CFO", tier="WARM"),
            make_contact_info(["c1"], score=70, seniority="VP", tier="WARM"),
        ]
        groups = auto_tasks.group_contacts_by_company(contacts)
        assert len(groups) == 2
        assert len(groups["c1"]) == 2
        assert len(groups["c2"]) == 1

    def test_sorts_by_score_descending(self):
        contacts = [
            make_contact_info(["c1"], score=50),
            make_contact_info(["c1"], score=90),
            make_contact_info(["c1"], score=70),
        ]
        groups = auto_tasks.group_contacts_by_company(contacts)
        scores = [c["score"] for c in groups["c1"]]
        assert scores == [90, 70, 50]

    def test_no_company_bucket(self):
        contacts = [
            make_contact_info([], score=80),
            make_contact_info([], score=60),
        ]
        groups = auto_tasks.group_contacts_by_company(contacts)
        assert "NO_COMPANY" in groups
        assert len(groups["NO_COMPANY"]) == 2

    def test_empty_input(self):
        groups = auto_tasks.group_contacts_by_company([])
        assert groups == {}

    def test_multiple_companies_no_company_mixed(self):
        contacts = [
            make_contact_info(["c1"], score=80),
            make_contact_info([], score=70),
            make_contact_info(["c2"], score=60),
        ]
        groups = auto_tasks.group_contacts_by_company(contacts)
        assert "c1" in groups
        assert "c2" in groups
        assert "NO_COMPANY" in groups


# ─── C. Test: main() remaining modes ──────────────────────────────────

class TestMainMarkOverdue:
    """CRITICAL: --mark-overdue runs Step 0 then exits."""

    def test_mark_overdue_exits_early(self, monkeypatch):
        called = []
        monkeypatch.setattr(auto_tasks, "mark_overdue_tasks", lambda: called.append(True))
        monkeypatch.setattr(auto_tasks, "rate_limiter", DummyRateLimiter())
        monkeypatch.setattr(sys, "argv", ["auto_tasks.py", "--mark-overdue"])

        auto_tasks.main()
        assert len(called) == 1


class TestMainOnlyOpenIntent:
    """CRITICAL: --only-open-intent skips Steps 1-6, runs Step 7 only."""

    def test_only_open_intent_skips_v3_steps(self, monkeypatch):
        v3_called = []
        monkeypatch.setattr(auto_tasks, "mark_overdue_tasks", lambda: None)
        monkeypatch.setattr(auto_tasks, "rate_limiter", DummyRateLimiter())

        monkeypatch.setattr(auto_tasks, "fetch_actionable_contacts",
                            lambda: (v3_called.append("fetch"), []))
        monkeypatch.setattr(auto_tasks, "get_companies_with_open_tasks",
                            lambda: (v3_called.append("dedup"), {}))
        monkeypatch.setattr(auto_tasks, "create_company_task",
                            lambda *a, **k: (v3_called.append("create"), "id"))
        monkeypatch.setattr(auto_tasks, "fetch_opened_no_reply_contacts",
                            lambda: (v3_called.append("wa"), []))

        oi_called = []
        monkeypatch.setattr(auto_tasks, "fetch_open_intent_contacts",
                            lambda: (oi_called.append("oi"), []))
        monkeypatch.setattr(sys, "argv", ["auto_tasks.py", "--only-open-intent"])

        captured, fake_dump = capture_stats()
        monkeypatch.setattr("json.dump", fake_dump)

        auto_tasks.main()
        assert len(v3_called) == 0
        assert len(oi_called) == 1


class TestMainSkipOpenIntent:
    """CRITICAL: --skip-open-intent skips Step 7."""

    def test_skip_open_intent_skips_step7(self, monkeypatch):
        oi_called = []
        monkeypatch.setattr(auto_tasks, "mark_overdue_tasks", lambda: None)
        monkeypatch.setattr(auto_tasks, "rate_limiter", DummyRateLimiter())
        monkeypatch.setattr(auto_tasks, "fetch_actionable_contacts", lambda: [])
        monkeypatch.setattr(auto_tasks, "fetch_open_intent_contacts",
                            lambda: (oi_called.append("oi"), []))

        monkeypatch.setattr(sys, "argv", ["auto_tasks.py", "--skip-open-intent"])

        captured, fake_dump = capture_stats()
        monkeypatch.setattr("json.dump", fake_dump)

        auto_tasks.main()
        assert len(oi_called) == 0


class TestMainLimit:
    """CRITICAL: --limit stops company task creation at correct boundary."""

    def test_limit_stops_after_n_companies(self, monkeypatch):
        contacts = [make_contact_info(["c1"]), make_contact_info(["c2"]),
                    make_contact_info(["c3"])]
        stats = run_main(monkeypatch, argv=["auto_tasks.py", "--limit", "2"],
                         contacts_info=contacts)
        assert stats["companies_processed"] == 2


class TestMainLegacyFallback:
    """CRITICAL: Legacy HOT/WARM fallback when CPS not computed."""

    def test_legacy_hot_fallback_without_cps(self, monkeypatch):
        def no_cps_page(cid="comp-1"):
            return {
                "id": cid, "properties": {
                    FIELD_PRIMARY_COMPANY_OWNER: {"select": None},
                    FIELD_PRIORITY_TIER: {"select": None},
                }
            }
        info = make_contact_info(score=85, tier="HOT")
        stats = run_main(monkeypatch, contacts_info=[info],
                         company_page_builder=lambda cid="c": no_cps_page(cid))
        assert stats["legacy_fallback"] == 1
        assert stats["cps_driven"] == 0
        assert stats["tasks_created"] == 1

    def test_legacy_warm_fallback(self, monkeypatch):
        def no_cps_page(cid="comp-1"):
            return {
                "id": cid, "properties": {
                    FIELD_PRIMARY_COMPANY_OWNER: {"select": None},
                    FIELD_PRIORITY_TIER: {"select": None},
                }
            }
        info = make_contact_info(score=65, tier="WARM")
        stats = run_main(monkeypatch, contacts_info=[info],
                         company_page_builder=lambda cid="c": no_cps_page(cid))
        assert stats["legacy_fallback"] == 1
        assert stats["tasks_created"] == 1

    def test_score_below_warm_skipped(self, monkeypatch):
        """Score=49 (below SCORE_WARM=50) with no CPS → no task."""
        info = make_contact_info(score=49, tier="COLD")
        stats = run_main(monkeypatch, contacts_info=[info],
                         company_page_builder=lambda: {"id": "comp-default", "properties": {}})
        assert stats["tasks_created"] == 0


class TestMainStatsShape:
    """CRITICAL: Stats output must have all expected keys."""

    def test_stats_keys_present_on_full_run(self, monkeypatch):
        info = make_contact_info()
        stats = run_main(monkeypatch, contacts_info=[info])
        expected_keys = [
            "companies_processed", "tasks_created", "skipped_open_task",
            "skipped_no_company", "skipped_p3_no_task", "skipped_ai_action_none",
            "skipped_orchestration_guard", "cps_driven", "legacy_fallback",
            "ai_overrides_applied", "errors", "contacts_covered",
            "p1_tasks", "p2_tasks",
            "open_intent_tasks_created", "open_intent_skipped_dedup",
            "open_intent_skipped_no_rule", "open_intent_skipped_orch",
            "open_intent_errors", "open_intent_l4", "open_intent_l3",
            "open_intent_l2", "open_intent_multi_open",
        ]
        for key in expected_keys:
            assert key in stats, f"Missing stat key: {key}"

    def test_stats_on_no_contacts(self, monkeypatch):
        """When no actionable contacts, all counters start at 0."""
        stats = run_main(monkeypatch, contacts_info=[])
        expected_keys = [
            "companies_processed", "tasks_created",
            "skipped_open_task", "skipped_no_company",
            "skipped_p3_no_task", "skipped_ai_action_none",
            "skipped_orchestration_guard", "cps_driven", "legacy_fallback",
            "ai_overrides_applied", "errors", "contacts_covered",
            "p1_tasks", "p2_tasks",
            "open_intent_tasks_created", "open_intent_skipped_dedup",
            "open_intent_skipped_no_rule", "open_intent_skipped_orch",
            "open_intent_errors", "open_intent_l4", "open_intent_l3",
            "open_intent_l2", "open_intent_multi_open",
        ]
        for key in expected_keys:
            assert key in stats, f"Missing stat key in no-contacts run: {key}"
            assert stats[key] == 0, f"Non-zero stat: {key}={stats[key]}"


class TestMainOrchestrationEdgeCases:
    """Edge cases for main() orchestration not covered by P1."""

    def test_dry_run_logs_but_no_writes(self, monkeypatch):
        created = []
        monkeypatch.setattr(auto_tasks, "create_company_task",
                            lambda *a, **k: created.append("create") or "id")
        info = make_contact_info()
        stats = run_main(monkeypatch, argv=["auto_tasks.py", "--dry-run"],
                         contacts_info=[info])
        assert stats["tasks_created"] == 1
        assert len(created) == 0

    def test_p3_skip_counts_in_stats(self, monkeypatch):
        def p3_page(cid="comp-1"):
            return {"id": cid, "properties": {
                FIELD_PRIORITY_TIER: {"select": {"name": "P3"}},
                FIELD_PRIMARY_COMPANY_OWNER: {"select": None},
            }}
        info = make_contact_info()
        stats = run_main(monkeypatch, contacts_info=[info],
                         company_page_builder=lambda cid="c": p3_page(cid))
        assert stats["skipped_p3_no_task"] == 1

    def test_step4b_preload_handles_empty_fields(self, monkeypatch):
        """Step 4b should not crash when company has no CPS/AI/owner data."""
        def empty_page(cid="comp-1"):
            return {"id": cid, "properties": {
                FIELD_PRIMARY_COMPANY_OWNER: {"select": None},
                FIELD_PRIORITY_TIER: {"select": None},
                FIELD_AI_ACTION_TYPE: {"select": None},
                FIELD_AI_PRIORITY: {"select": None},
                FIELD_COMPANY_PRIORITY_SCORE: {"number": None},
            }}
        info = make_contact_info()
        stats = run_main(monkeypatch, contacts_info=[info],
                         company_page_builder=lambda cid="c": empty_page(cid))
        # Falls back to legacy scoring since no CPS
        assert stats["legacy_fallback"] == 1
        assert stats["cps_driven"] == 0


# ─── D. Test: helper integrity ──────────────────────────────────────────

class TestHelperIntegrity:
    """Verify import safety and module identity."""

    def test_auto_tasks_does_not_import_deprecated_modules(self):
        import ast
        source = (ROOT / "scripts" / "automation" / "auto_tasks.py").read_text()
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                if node.module and any(d in node.module for d in ["cps_task_creator", "open_intent_task_creator", "task_payload_builder"]):
                    pytest.fail(f"Imports deprecated module: {node.module}")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if any(d in alias.name for d in ["cps_task_creator", "open_intent_task_creator", "task_payload_builder"]):
                        pytest.fail(f"Imports deprecated module: {alias.name}")

    def test_active_helpers_import_without_circular_dependency(self):
        """All canonical helpers must be importable standalone."""
        modules = [
            "task_types", "task_dedup", "task_orch_guard",
            "task_rules", "task_fetcher", "task_company_task",
            "task_open_intent_task",
        ]
        for mod_name in modules:
            __import__(mod_name)
            mod = sys.modules.get(mod_name)
            assert mod is not None, f"{mod_name} not importable"

    def test_deprecated_modules_still_importable(self):
        """Deprecated modules must remain importable (not deleted yet)."""
        from automation._deprecated import cps_task_creator
        from automation._deprecated import open_intent_task_creator
        from automation._deprecated import task_payload_builder
        assert hasattr(cps_task_creator, "_is_orchestration_blocked")
        assert hasattr(open_intent_task_creator, "get_open_intent_rule")

    def test_helper_module_identity_stable(self):
        """auto_tasks functions and test imports share module identity."""
        import task_fetcher as tf
        f1 = auto_tasks.fetch_actionable_contacts
        assert f1 is tf.fetch_actionable_contacts, "fetch_actionable_contacts identity mismatch"
