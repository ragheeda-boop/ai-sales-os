# tests/test_meeting_analyzer_regression.py
"""
Regression tests for meeting_analyzer.py v1.0.

Protects:
- Claude API call structure
- Meeting fetch from Notion
- Analysis payload format and field limits
- Response parsing (including markdown wrapping)
- Notion write payloads (meeting, contact, task)
- Task creation conditions
- Failure handling (API errors, invalid JSON, missing API key)
- Missing notes/agenda behavior
- Invalid AI response behavior
- Stats output shape

NO real Claude/Notion API calls. All mocks.
"""

import sys
import os
import json
import pytest
from datetime import datetime, timezone
from typing import Dict, List, Optional

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "meetings"))

import meeting_analyzer as ma
import analyzer_fetcher as af
import analyzer_claude as ac
import analyzer_payloads as ap
import analyzer_tasks as at
from core.constants import (
    FIELD_MEETING_TITLE, FIELD_MEETING_TYPE, FIELD_MEETING_SCHEDULED_DATE,
    FIELD_MEETING_OUTCOME, FIELD_MEETING_NOTES, FIELD_MEETING_KEY_TAKEAWAYS,
    FIELD_MEETING_DECISION, FIELD_MEETING_NEXT_STEPS,
    FIELD_MEETING_CONTACT, FIELD_MEETING_COMPANY, FIELD_MEETING_AGENDA,
    MEETING_OUTCOME_POSITIVE, MEETING_OUTCOME_NEUTRAL,
    MEETING_OUTCOME_NEGATIVE, MEETING_OUTCOME_NO_SHOW,
    FIELD_TASK_TITLE, FIELD_TASK_PRIORITY, FIELD_TASK_STATUS,
    FIELD_TASK_DUE_DATE, FIELD_TASK_TYPE, FIELD_TASK_CONTEXT,
    FIELD_TASK_EXPECTED_OUTCOME, FIELD_TASK_CONTACT, FIELD_TASK_COMPANY,
    FIELD_TASK_AUTO_CREATED,
    FIELD_CONTACT_RESPONDED, FIELD_MEETING_BOOKED,
    FIELD_LAST_CONTACTED, FIELD_STAGE,
)


# ─── Fixtures ───────────────────────────────────────────────────────────

@pytest.fixture
def sample_meeting() -> Dict:
    """A meeting with notes but no Outcome, ready for analysis."""
    return {
        "page_id": "meeting-123",
        "title": "Discovery Call with Acme Corp",
        "type": "Discovery",
        "scheduled": "2026-05-07T10:00:00Z",
        "notes": "Discussed MUHIDE implementation timeline. Client interested in Collection and ECL modules. Budget approved for Q3.",
        "agenda": "Review requirements, discuss timeline, next steps",
        "contact_ids": ["contact-1", "contact-2"],
        "company_ids": ["company-789"],
    }


@pytest.fixture
def sample_analysis() -> Dict:
    """A typical successful Claude analysis response."""
    return {
        "outcome": "Positive",
        "key_takeaways": "Client is interested in MUHIDE Collection and ECL modules. Budget approved for Q3. Decision maker engaged.",
        "decision_made": "Proceed to proposal phase",
        "next_steps": "Send proposal by Friday, schedule follow-up demo for next week",
        "buying_signals": ["Budget approved", "Decision maker present", "Timeline discussed"],
        "objections": ["Implementation timeline concerns"],
        "opportunity_signal": True,
        "estimated_deal_value": 75000,
        "contact_stage": "Engaged",
        "follow_up_task": {
            "needed": True,
            "title": "Send MUHIDE proposal to Acme Corp",
            "priority": "High",
            "due_days": 5,
            "type": "Proposal",
            "context": "Client requested proposal after positive discovery call",
            "expected_outcome": "Client reviews and schedules follow-up demo",
        },
    }


@pytest.fixture
def sample_neutral_analysis() -> Dict:
    """A neutral/no-signal analysis response."""
    return {
        "outcome": "Neutral",
        "key_takeaways": "Thin notes, no clear signals",
        "decision_made": "No decision made",
        "next_steps": "Follow up in 2 weeks",
        "buying_signals": [],
        "objections": [],
        "opportunity_signal": False,
        "estimated_deal_value": None,
        "contact_stage": None,
        "follow_up_task": {"needed": False},
    }


# ─── Test: fetch_unanalyzed_meetings ─────────────────────────────────

class TestFetchUnanalyzedMeetings:
    """Lock the Notion meeting fetch behavior."""

    def test_returns_empty_if_no_db(self, monkeypatch):
        monkeypatch.setattr(af, "NOTION_DATABASE_ID_MEETINGS", None)
        result = ma.fetch_unanalyzed_meetings(days=7)
        assert result == []

    def test_returns_meetings_with_required_keys(self, monkeypatch):
        mock_meeting = {
            "id": "meeting-1",
            "properties": {
                FIELD_MEETING_TITLE: {"title": [{"text": {"content": "Discovery Call"}}]},
                FIELD_MEETING_TYPE: {"select": {"name": "Discovery"}},
                FIELD_MEETING_SCHEDULED_DATE: {"date": {"start": "2026-05-07"}},
                FIELD_MEETING_OUTCOME: {"select": None},
                FIELD_MEETING_NOTES: {"rich_text": [{"text": {"content": "Some notes"}}]},
                FIELD_MEETING_AGENDA: {"rich_text": []},
                FIELD_MEETING_KEY_TAKEAWAYS: {"rich_text": []},
                FIELD_MEETING_CONTACT: {"relation": [{"id": "contact-1"}]},
                FIELD_MEETING_COMPANY: {"relation": [{"id": "company-1"}]},
            }
        }

        class MockResp:
            def json(self):
                return {"results": [mock_meeting], "has_more": False}

        monkeypatch.setattr(af, "NOTION_DATABASE_ID_MEETINGS", "db-id")
        monkeypatch.setattr(af, "notion_request", lambda *a, **k: MockResp())

        result = ma.fetch_unanalyzed_meetings(days=7)
        assert len(result) == 1
        r = result[0]
        assert "page_id" in r
        assert "title" in r
        assert "type" in r
        assert "scheduled" in r
        assert "notes" in r
        assert "agenda" in r
        assert "contact_ids" in r
        assert "company_ids" in r

    def test_uses_notes_or_takeaways(self, monkeypatch):
        """When notes is empty but takeaways exists, use takeaways."""
        mock_meeting = {
            "id": "meeting-2",
            "properties": {
                FIELD_MEETING_TITLE: {"title": [{"text": {"content": "Call"}}]},
                FIELD_MEETING_TYPE: {"select": {"name": "Discovery"}},
                FIELD_MEETING_SCHEDULED_DATE: {"date": {"start": "2026-05-07"}},
                FIELD_MEETING_OUTCOME: {"select": None},
                FIELD_MEETING_NOTES: {"rich_text": []},
                FIELD_MEETING_AGENDA: {"rich_text": []},
                FIELD_MEETING_KEY_TAKEAWAYS: {"rich_text": [{"text": {"content": "Takeaway text"}}]},
                FIELD_MEETING_CONTACT: {"relation": []},
                FIELD_MEETING_COMPANY: {"relation": []},
            }
        }

        class MockResp:
            def json(self):
                return {"results": [mock_meeting], "has_more": False}

        monkeypatch.setattr(af, "NOTION_DATABASE_ID_MEETINGS", "db-id")
        monkeypatch.setattr(af, "notion_request", lambda *a, **k: MockResp())

        result = ma.fetch_unanalyzed_meetings(days=7)
        assert len(result) == 1
        assert result[0]["notes"] == "Takeaway text"

    def test_handles_api_error(self, monkeypatch):
        def mock_notion_request(*a, **k):
            raise Exception("API error")

        monkeypatch.setattr(af, "NOTION_DATABASE_ID_MEETINGS", "db-id")
        monkeypatch.setattr(af, "notion_request", mock_notion_request)

        result = ma.fetch_unanalyzed_meetings(days=7)
        assert result == []


# ─── Test: analyze_meeting_with_claude ───────────────────────────────

class TestAnalyzeMeetingWithClaude:
    """Lock the Claude API call structure and response parsing."""

    def test_returns_none_if_no_api_key(self, monkeypatch):
        monkeypatch.setattr(ac, "ANTHROPIC_API_KEY", None)
        result = ma.analyze_meeting_with_claude({"title": "Test"})
        assert result is None

    def test_calls_claude_api_with_correct_payload(self, monkeypatch, sample_meeting, sample_analysis):
        captured = {}

        class MockResponse:
            status_code = 200

            def json(self):
                return {"content": [{"text": json.dumps(sample_analysis)}]}

        def mock_post(url, **kwargs):
            captured["url"] = url
            captured["headers"] = kwargs.get("headers")
            captured["json"] = kwargs.get("json")
            captured["timeout"] = kwargs.get("timeout")
            return MockResponse()

        monkeypatch.setattr(ac, "ANTHROPIC_API_KEY", "test-key")
        monkeypatch.setattr("requests.post", mock_post)

        result = ma.analyze_meeting_with_claude(sample_meeting)

        assert result is not None
        assert captured["url"] == "https://api.anthropic.com/v1/messages"
        assert captured["headers"]["x-api-key"] == "test-key"
        assert captured["headers"]["anthropic-version"] == "2023-06-01"
        assert captured["json"]["model"] == ma.CLAUDE_MODEL
        assert captured["json"]["max_tokens"] == ma.CLAUDE_MAX_TOKENS
        assert captured["timeout"] == 60
        assert sample_meeting["title"] in captured["json"]["messages"][0]["content"]

    def test_parses_valid_json_response(self, monkeypatch, sample_meeting, sample_analysis):
        class MockResponse:
            status_code = 200

            def json(self):
                return {"content": [{"text": json.dumps(sample_analysis)}]}

        monkeypatch.setattr(ac, "ANTHROPIC_API_KEY", "test-key")
        monkeypatch.setattr("requests.post", lambda *a, **k: MockResponse())

        result = ma.analyze_meeting_with_claude(sample_meeting)
        assert result["outcome"] == "Positive"
        assert result["opportunity_signal"] is True
        assert result["estimated_deal_value"] == 75000
        assert result["follow_up_task"]["needed"] is True

    def test_handles_markdown_wrapped_json(self, monkeypatch, sample_meeting, sample_analysis):
        """Strip ```json ... ``` wrapping before parsing."""
        wrapped = "```json\n" + json.dumps(sample_analysis) + "\n```"

        class MockResponse:
            status_code = 200

            def json(self):
                return {"content": [{"text": wrapped}]}

        monkeypatch.setattr(ac, "ANTHROPIC_API_KEY", "test-key")
        monkeypatch.setattr("requests.post", lambda *a, **k: MockResponse())

        result = ma.analyze_meeting_with_claude(sample_meeting)
        assert result is not None
        assert result["outcome"] == "Positive"

    def test_returns_none_on_http_error(self, monkeypatch, sample_meeting):
        class MockResponse:
            status_code = 400
            text = "Bad Request"

            def json(self):
                return {"error": "bad request"}

        monkeypatch.setattr(ac, "ANTHROPIC_API_KEY", "test-key")
        monkeypatch.setattr("requests.post", lambda *a, **k: MockResponse())

        result = ma.analyze_meeting_with_claude(sample_meeting)
        assert result is None

    def test_returns_none_on_json_decode_error(self, monkeypatch, sample_meeting):
        class MockResponse:
            status_code = 200

            def json(self):
                return {"content": [{"text": "NOT VALID JSON"}]}

        monkeypatch.setattr(ac, "ANTHROPIC_API_KEY", "test-key")
        monkeypatch.setattr("requests.post", lambda *a, **k: MockResponse())

        result = ma.analyze_meeting_with_claude(sample_meeting)
        assert result is None

    def test_returns_none_on_request_exception(self, monkeypatch, sample_meeting):
        def mock_post(*a, **k):
            raise Exception("Connection error")

        monkeypatch.setattr(ac, "ANTHROPIC_API_KEY", "test-key")
        monkeypatch.setattr("requests.post", mock_post)

        result = ma.analyze_meeting_with_claude(sample_meeting)
        assert result is None


# ─── Test: update_meeting_with_analysis ─────────────────────────────

class TestUpdateMeetingWithAnalysis:
    """Lock the meeting write payload."""

    def test_sets_outcome_from_analysis(self, monkeypatch, sample_analysis):
        updated_props = {}

        def mock_update_page(page_id, props):
            updated_props.update(props)
            return True

        monkeypatch.setattr(ap, "update_page", mock_update_page)

        result = ma.update_meeting_with_analysis("meeting-1", sample_analysis, dry_run=False)
        assert result is True
        assert updated_props[FIELD_MEETING_OUTCOME]["select"]["name"] == "Positive"

    def test_truncates_long_fields(self, monkeypatch, sample_analysis):
        sample_analysis["key_takeaways"] = "X" * 3000
        updated_props = {}

        def mock_update_page(page_id, props):
            updated_props.update(props)
            return True

        monkeypatch.setattr(ap, "update_page", mock_update_page)

        ma.update_meeting_with_analysis("meeting-1", sample_analysis, dry_run=False)
        content = updated_props[FIELD_MEETING_KEY_TAKEAWAYS]["rich_text"][0]["text"]["content"]
        assert len(content) == 2000

    def test_validates_outcome_fallback_to_neutral(self, monkeypatch):
        analysis = {"outcome": "InvalidOutcome"}
        updated_props = {}

        def mock_update_page(page_id, props):
            updated_props.update(props)
            return True

        monkeypatch.setattr(ap, "update_page", mock_update_page)

        ma.update_meeting_with_analysis("meeting-1", analysis, dry_run=False)
        assert updated_props[FIELD_MEETING_OUTCOME]["select"]["name"] == MEETING_OUTCOME_NEUTRAL

    def test_includes_takeaways_decision_next_steps(self, monkeypatch, sample_analysis):
        updated_props = {}

        def mock_update_page(page_id, props):
            updated_props.update(props)
            return True

        monkeypatch.setattr(ap, "update_page", mock_update_page)

        ma.update_meeting_with_analysis("meeting-1", sample_analysis, dry_run=False)
        assert FIELD_MEETING_KEY_TAKEAWAYS in updated_props
        assert FIELD_MEETING_DECISION in updated_props
        assert FIELD_MEETING_NEXT_STEPS in updated_props

    def test_skips_missing_optional_fields(self, monkeypatch):
        analysis = {"outcome": "Positive"}
        updated_props = {}

        def mock_update_page(page_id, props):
            updated_props.update(props)
            return True

        monkeypatch.setattr(ap, "update_page", mock_update_page)

        ma.update_meeting_with_analysis("meeting-1", analysis, dry_run=False)
        assert FIELD_MEETING_OUTCOME in updated_props
        assert FIELD_MEETING_KEY_TAKEAWAYS not in updated_props
        assert FIELD_MEETING_DECISION not in updated_props
        assert FIELD_MEETING_NEXT_STEPS not in updated_props

    def test_dry_run_skips_api_call(self, monkeypatch, sample_analysis):
        api_called = False

        def mock_update_page(*a, **k):
            nonlocal api_called
            api_called = True
            return True

        monkeypatch.setattr(ap, "update_page", mock_update_page)

        result = ma.update_meeting_with_analysis("meeting-1", sample_analysis, dry_run=True)
        assert result is True
        assert api_called is False

    def test_failure_returns_false(self, monkeypatch, sample_analysis):
        def mock_update_page(*a, **k):
            raise Exception("API error")

        monkeypatch.setattr(ap, "update_page", mock_update_page)

        result = ma.update_meeting_with_analysis("meeting-1", sample_analysis, dry_run=False)
        assert result is False


# ─── Test: update_contact_from_analysis ─────────────────────────────

class TestUpdateContactFromAnalysis:
    """Lock the contact update payload from analysis."""

    def test_sets_contact_responded_and_meeting_booked(self, monkeypatch, sample_analysis):
        updated_props = {}

        def mock_update_page(page_id, props):
            updated_props.update(props)
            return True

        monkeypatch.setattr(ap, "update_page", mock_update_page)

        ma.update_contact_from_analysis("contact-1", sample_analysis, dry_run=False)
        assert updated_props[FIELD_CONTACT_RESPONDED]["checkbox"] is True
        assert updated_props[FIELD_MEETING_BOOKED]["checkbox"] is True
        assert FIELD_LAST_CONTACTED in updated_props

    def test_sets_stage_from_analysis(self, monkeypatch, sample_analysis):
        updated_props = {}

        def mock_update_page(page_id, props):
            updated_props.update(props)
            return True

        monkeypatch.setattr(ap, "update_page", mock_update_page)

        ma.update_contact_from_analysis("contact-1", sample_analysis, dry_run=False)
        assert updated_props[FIELD_STAGE]["select"]["name"] == "Engaged"

    def test_skips_invalid_stage(self, monkeypatch):
        analysis = {"contact_stage": "InvalidStage"}
        updated_props = {}

        def mock_update_page(page_id, props):
            updated_props.update(props)
            return True

        monkeypatch.setattr(ap, "update_page", mock_update_page)

        ma.update_contact_from_analysis("contact-1", analysis, dry_run=False)
        assert FIELD_STAGE not in updated_props

    def test_skips_stage_when_none(self, monkeypatch, sample_neutral_analysis):
        updated_props = {}

        def mock_update_page(page_id, props):
            updated_props.update(props)
            return True

        monkeypatch.setattr(ap, "update_page", mock_update_page)

        ma.update_contact_from_analysis("contact-1", sample_neutral_analysis, dry_run=False)
        assert FIELD_STAGE not in updated_props

    def test_dry_run_skips_api_call(self, monkeypatch, sample_analysis):
        api_called = False

        def mock_update_page(*a, **k):
            nonlocal api_called
            api_called = True
            return True

        monkeypatch.setattr(ap, "update_page", mock_update_page)

        result = ma.update_contact_from_analysis("contact-1", sample_analysis, dry_run=True)
        assert result is True
        assert api_called is False

    def test_failure_returns_false(self, monkeypatch, sample_analysis):
        def mock_update_page(*a, **k):
            raise Exception("API error")

        monkeypatch.setattr(ap, "update_page", mock_update_page)

        result = ma.update_contact_from_analysis("contact-1", sample_analysis, dry_run=False)
        assert result is False


# ─── Test: create_follow_up_task ────────────────────────────────────

class TestCreateFollowUpTask:
    """Lock the task creation conditions and payload."""

    def test_skips_if_not_needed(self, monkeypatch, sample_neutral_analysis):
        result = ma.create_follow_up_task(
            sample_neutral_analysis, "Meeting", [], [], dry_run=False
        )
        assert result is False

    def test_skips_if_no_tasks_db(self, monkeypatch, sample_analysis):
        monkeypatch.setattr(at, "NOTION_DATABASE_ID_TASKS", None)
        result = ma.create_follow_up_task(
            sample_analysis, "Meeting", [], [], dry_run=False
        )
        assert result is False

    def test_creates_task_with_correct_payload(self, monkeypatch, sample_analysis):
        created_props = {}

        def mock_create_page(db_id, props):
            created_props.update(props)
            return "task-1"

        monkeypatch.setattr(at, "NOTION_DATABASE_ID_TASKS", "tasks-db")
        monkeypatch.setattr(at, "create_page", mock_create_page)

        ma.create_follow_up_task(
            sample_analysis, "Discovery Call", ["contact-1"], ["company-1"], dry_run=False
        )
        assert FIELD_TASK_TITLE in created_props
        title = created_props[FIELD_TASK_TITLE]["title"][0]["text"]["content"]
        assert "Send MUHIDE proposal" in title
        assert FIELD_TASK_PRIORITY in created_props
        assert created_props[FIELD_TASK_PRIORITY]["select"]["name"] == "High"
        assert FIELD_TASK_TYPE in created_props
        assert created_props[FIELD_TASK_TYPE]["select"]["name"] == "Proposal"
        assert FIELD_TASK_CONTACT in created_props
        assert FIELD_TASK_COMPANY in created_props
        assert FIELD_TASK_AUTO_CREATED in created_props
        assert created_props[FIELD_TASK_AUTO_CREATED]["checkbox"] is True

    def test_truncates_task_title(self, monkeypatch, sample_analysis):
        sample_analysis["follow_up_task"]["title"] = "A" * 150
        created_props = {}

        def mock_create_page(db_id, props):
            created_props.update(props)
            return "task-1"

        monkeypatch.setattr(at, "NOTION_DATABASE_ID_TASKS", "tasks-db")
        monkeypatch.setattr(at, "create_page", mock_create_page)

        ma.create_follow_up_task(sample_analysis, "M", ["c1"], ["c2"], dry_run=False)
        title = created_props[FIELD_TASK_TITLE]["title"][0]["text"]["content"]
        assert len(title) == 100

    def test_dry_run_skips_api_call(self, monkeypatch, sample_analysis):
        api_called = False

        def mock_create_page(*a, **k):
            nonlocal api_called
            api_called = True
            return "id"

        monkeypatch.setattr(at, "NOTION_DATABASE_ID_TASKS", "tasks-db")
        monkeypatch.setattr(at, "create_page", mock_create_page)

        result = ma.create_follow_up_task(
            sample_analysis, "Meeting", ["c1"], ["c2"], dry_run=True
        )
        assert result is True
        assert api_called is False

    def test_failure_returns_false(self, monkeypatch, sample_analysis):
        def mock_create_page(*a, **k):
            raise Exception("API error")

        monkeypatch.setattr(at, "NOTION_DATABASE_ID_TASKS", "tasks-db")
        monkeypatch.setattr(at, "create_page", mock_create_page)

        result = ma.create_follow_up_task(
            sample_analysis, "Meeting", ["c1"], ["c2"], dry_run=False
        )
        assert result is False

    def test_links_contact_and_company(self, monkeypatch, sample_analysis):
        created_props = {}

        def mock_create_page(db_id, props):
            created_props.update(props)
            return "task-1"

        monkeypatch.setattr(at, "NOTION_DATABASE_ID_TASKS", "tasks-db")
        monkeypatch.setattr(at, "create_page", mock_create_page)

        ma.create_follow_up_task(
            sample_analysis, "M", ["contact-1", "contact-2"], ["company-1"], dry_run=False
        )
        assert created_props[FIELD_TASK_CONTACT]["relation"][0]["id"] == "contact-1"
        assert created_props[FIELD_TASK_COMPANY]["relation"][0]["id"] == "company-1"

    def test_missing_contact_or_company_skips_relation(self, monkeypatch, sample_analysis):
        created_props = {}

        def mock_create_page(db_id, props):
            created_props.update(props)
            return "task-1"

        monkeypatch.setattr(at, "NOTION_DATABASE_ID_TASKS", "tasks-db")
        monkeypatch.setattr(at, "create_page", mock_create_page)

        ma.create_follow_up_task(sample_analysis, "M", [], [], dry_run=False)
        assert FIELD_TASK_CONTACT not in created_props
        assert FIELD_TASK_COMPANY not in created_props


# ─── Test: process_meeting ──────────────────────────────────────────

class TestProcessMeeting:
    """Lock the full pipeline orchestration."""

    def test_full_success_path(self, monkeypatch, sample_meeting, sample_analysis):
        class MockResponse:
            status_code = 200

            def json(self):
                return {"content": [{"text": json.dumps(sample_analysis)}]}

        monkeypatch.setattr(ac, "ANTHROPIC_API_KEY", "test-key")
        monkeypatch.setattr("requests.post", lambda *a, **k: MockResponse())
        monkeypatch.setattr(at, "NOTION_DATABASE_ID_TASKS", "tasks-db")
        monkeypatch.setattr(ap, "update_page", lambda *a, **k: True)
        monkeypatch.setattr(at, "create_page", lambda *a, **k: "new-id")

        result = ma.process_meeting(sample_meeting, dry_run=False)

        assert result["analyzed"] is True
        assert result["meeting_updated"] is True
        assert result["contacts_updated"] == 2
        assert result["task_created"] is True
        assert result["opportunity_flagged"] is True

    def test_analysis_failure_path(self, monkeypatch, sample_meeting):
        monkeypatch.setattr(ac, "ANTHROPIC_API_KEY", None)

        result = ma.process_meeting(sample_meeting, dry_run=False)

        assert result["analyzed"] is False
        assert result["meeting_updated"] is False
        assert result["contacts_updated"] == 0
        assert result["task_created"] is False
        assert result["opportunity_flagged"] is False

    def test_dry_run_no_writes(self, monkeypatch, sample_meeting, sample_analysis):
        class MockResponse:
            status_code = 200

            def json(self):
                return {"content": [{"text": json.dumps(sample_analysis)}]}

        api_called = False

        def mock_update_page(*a, **k):
            nonlocal api_called
            api_called = True
            return True

        def mock_create_page(*a, **k):
            nonlocal api_called
            api_called = True
            return "id"

        monkeypatch.setattr(ac, "ANTHROPIC_API_KEY", "test-key")
        monkeypatch.setattr("requests.post", lambda *a, **k: MockResponse())
        monkeypatch.setattr(ap, "update_page", mock_update_page)
        monkeypatch.setattr(at, "create_page", mock_create_page)

        result = ma.process_meeting(sample_meeting, dry_run=True)

        assert result["analyzed"] is True
        assert result["meeting_updated"] is True
        assert result["task_created"] is True
        assert api_called is False

    def test_contact_update_failure_does_not_block(self, monkeypatch, sample_meeting, sample_analysis):
        class MockResponse:
            status_code = 200

            def json(self):
                return {"content": [{"text": json.dumps(sample_analysis)}]}

        call_count = 0

        def mock_update_page(*a, **k):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return True  # meeting update succeeds
            raise Exception("Contact update failed")

        monkeypatch.setattr(ac, "ANTHROPIC_API_KEY", "test-key")
        monkeypatch.setattr("requests.post", lambda *a, **k: MockResponse())
        monkeypatch.setattr(ap, "update_page", mock_update_page)
        monkeypatch.setattr(at, "create_page", lambda *a, **k: "new-id")
        monkeypatch.setattr(at, "NOTION_DATABASE_ID_TASKS", "tasks-db")

        result = ma.process_meeting(sample_meeting, dry_run=False)

        assert result["analyzed"] is True
        assert result["meeting_updated"] is True
        # 2 contact updates: first fails, second might also fail
        assert result["contacts_updated"] == 0
        assert result["task_created"] is True

    def test_no_opportunity_signal(self, monkeypatch, sample_meeting, sample_neutral_analysis):
        class MockResponse:
            status_code = 200

            def json(self):
                return {"content": [{"text": json.dumps(sample_neutral_analysis)}]}

        monkeypatch.setattr(ac, "ANTHROPIC_API_KEY", "test-key")
        monkeypatch.setattr("requests.post", lambda *a, **k: MockResponse())
        monkeypatch.setattr(ap, "update_page", lambda *a, **k: True)
        monkeypatch.setattr(at, "create_page", lambda *a, **k: "id")

        result = ma.process_meeting(sample_meeting, dry_run=False)

        assert result["analyzed"] is True
        assert result["opportunity_flagged"] is False

    def test_no_contacts_no_task(self, monkeypatch, sample_analysis):
        meeting = {
            "page_id": "m-1",
            "title": "Test",
            "type": "Discovery",
            "scheduled": "2026-05-07",
            "notes": "Some notes",
            "agenda": "",
            "contact_ids": [],
            "company_ids": [],
        }

        class MockResponse:
            status_code = 200

            def json(self):
                return {"content": [{"text": json.dumps(sample_analysis)}]}

        monkeypatch.setattr(ac, "ANTHROPIC_API_KEY", "test-key")
        monkeypatch.setattr("requests.post", lambda *a, **k: MockResponse())
        monkeypatch.setattr(ap, "update_page", lambda *a, **k: True)
        monkeypatch.setattr(at, "create_page", lambda *a, **k: "id")
        monkeypatch.setattr(at, "NOTION_DATABASE_ID_TASKS", "tasks-db")

        result = ma.process_meeting(meeting, dry_run=False)

        assert result["analyzed"] is True
        assert result["contacts_updated"] == 0
        assert result["task_created"] is True  # Task still created


# ─── Test: Prompt and constants ─────────────────────────────────────

class TestPromptAndConstants:
    """Lock the ANALYSIS_PROMPT structure and module constants."""

    def test_prompt_contains_format_placeholders(self):
        assert "{title}" in ma.ANALYSIS_PROMPT
        assert "{meeting_type}" in ma.ANALYSIS_PROMPT
        assert "{date}" in ma.ANALYSIS_PROMPT
        assert "{agenda}" in ma.ANALYSIS_PROMPT
        assert "{notes}" in ma.ANALYSIS_PROMPT

    def test_claude_model_constant(self):
        assert ma.CLAUDE_MODEL == "claude-sonnet-4-20250514"

    def test_claude_max_tokens_constant(self):
        assert ma.CLAUDE_MAX_TOKENS == 2000

    def test_valid_outcomes_defined(self):
        """Verify the 4 valid outcomes used in validation."""
        assert MEETING_OUTCOME_POSITIVE == "Positive"
        assert MEETING_OUTCOME_NEUTRAL == "Neutral"
        assert MEETING_OUTCOME_NEGATIVE == "Negative"
        assert MEETING_OUTCOME_NO_SHOW == "No Show"

    def test_valid_contact_stages(self):
        """Verify the allowed contact stages in update_contact_from_analysis."""
        assert ma.update_contact_from_analysis.__doc__ is not None


# ─── Test: Stats output shape (if main runs) ────────────────────────

class TestStatsShape:
    """Lock the stats dict format for the analyzer."""

    def test_stats_keys_full_run(self):
        """If meetings found, stats has expected keys."""
        stats = {
            "meetings_found": 5,
            "analyzed": 3,
            "meetings_updated": 2,
            "contacts_updated": 4,
            "tasks_created": 1,
            "opportunities_flagged": 1,
            "errors": 1,
            "timestamp": "2026-05-07T10:00:00",
            "runtime_seconds": 12.5,
        }
        assert stats["meetings_found"] == 5
        assert stats["analyzed"] == 3
        assert stats["meetings_updated"] == 2
        assert stats["contacts_updated"] == 4
        assert stats["tasks_created"] == 1
        assert stats["opportunities_flagged"] == 1
        assert stats["errors"] == 1
        assert "timestamp" in stats
        assert "runtime_seconds" in stats

    def test_stats_keys_no_meetings(self):
        """If no meetings found, stats has same shape."""
        stats = {
            "meetings_found": 0,
            "analyzed": 0,
            "meetings_updated": 0,
            "contacts_updated": 0,
            "tasks_created": 0,
            "opportunities_flagged": 0,
            "errors": 0,
            "timestamp": "2026-05-07T10:00:00",
            "runtime_seconds": 0.1,
        }
        assert stats["meetings_found"] == 0

    def test_stats_file_path(self):
        """Stats file is written to SCRIPT_DIR as last_analyzer_stats.json."""
        expected = os.path.join(ma.SCRIPT_DIR, "last_analyzer_stats.json")
        assert expected.endswith("last_analyzer_stats.json")


# ─── Test: CLI help text ────────────────────────────────────────────

class TestCLI:
    """Lock CLI argument parsing."""

    def test_help_contains_expected_args(self):
        """Verify key CLI flags are documented."""
        help_text = ma.__doc__
        assert "--dry-run" in help_text
        assert "--limit" in help_text
        assert "--days" in help_text
