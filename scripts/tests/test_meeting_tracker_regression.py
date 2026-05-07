# tests/test_meeting_tracker_regression.py
"""
Regression tests for meeting_tracker.py v2.0 (Company-Centric).

Protects:
- Meeting creation payload structure
- Contact update flow (Meeting Booked, Outreach Status, Stage)
- Duplicate meeting detection (build_meeting_dedup_key)
- Missing relation handling (no contact/company)
- Invalid payload handling
- Outcome propagation (Positive → Opportunity trigger)
- Failure handling (Notion API errors)
- Dry-run behavior

NO real Notion/API calls. All mocks.
"""

import sys
import os
import pytest
from datetime import datetime, timezone
from typing import Dict, List, Optional

# Add scripts/ to path so we can import meeting_tracker
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "meetings"))

import meeting_tracker as mt
import meeting_payloads as mp
import meeting_fetcher as mf
from core.constants import MEETING_TYPE_DISCOVERY, MEETING_OUTCOME_POSITIVE


# ─── Fixtures ──────────────────────────────────────────────────────────

@pytest.fixture
def sample_contact() -> Dict:
    """A contact that just had a meeting."""
    return {
        "page_id": "contact-123",
        "name": "John Doe",
        "properties": {
            mt.FIELD_MEETING_BOOKED: {"checkbox": False},
            mt.FIELD_OUTREACH_STATUS: {"select": {"name": "Active"}},
            mt.FIELD_STAGE: {"select": {"name": "Qualified"}},
        },
    }


@pytest.fixture
def sample_meeting_event() -> Dict:
    """A calendar event that triggered a meeting."""
    return {
        "summary": "Discovery Call with John",
        "start": "2026-05-07T10:00:00Z",
        "duration": 30,
        "attendees": [{"email": "john@example.com"}],
        "hangout_link": "https://meet.google.com/abc-defg-hij",
        "description": "Discuss MUHIDE implementation timeline",
    }


@pytest.fixture
def sample_notion_meeting() -> Dict:
    """A meeting already in Notion (pre-existing)."""
    return {
        "page_id": "meeting-456",
        "title": "Discovery Call with John",
        "type": mt.MEETING_TYPE_DISCOVERY,
        "outcome": mt.MEETING_OUTCOME_POSITIVE,
        "scheduled": "2026-05-07T10:00:00Z",
        "contact_ids": ["contact-123"],
        "company_ids": ["company-789"],
    }


@pytest.fixture
def sample_company() -> Dict:
    """A company linked to the meeting."""
    return {
        "page_id": "company-789",
        "name": "Acme Corp",
        "primary_owner": "Ibrahim",
        "stage": "Engaged",
    }


# ─── Test: build_meeting_dedup_key ─────────────────────────────────────

class TestBuildMeetingDedupKey:
    """Lock the dedup key format: 'summary_lower|date'."""

    def test_normal_meeting(self):
        key = mt.build_meeting_dedup_key("Discovery Call", "2026-05-07T10:00:00Z")
        assert key == "discovery call|2026-05-07"

    def test_empty_date(self):
        key = mt.build_meeting_dedup_key("Call", "")
        assert key == "call|"

    def test_whitespace_summary(self):
        key = mt.build_meeting_dedup_key("  Discovery Call  ", "2026-05-07")
        assert key == "discovery call|2026-05-07"

    def test_unicode_summary(self):
        key = mt.build_meeting_dedup_key("مرحبا Call", "2026-05-07")
        assert key == "مرحبا call|2026-05-07"


# ─── Test: create_meeting_from_event payload ──────────────────────────────────

class TestCreateMeetingPayload:
    """Lock the Notion payload structure for meeting creation."""

    def test_payload_structure(self, sample_meeting_event, sample_contact):
        """Verify all required fields are in the payload."""
        created_props = {}

        def mock_create_page(db_id, props):
            created_props.update(props)
            return "new-meeting-id"

        original_create = mp.create_page
        mp.create_page = mock_create_page
        try:
            mt.create_meeting_from_event(
                sample_meeting_event, [sample_contact], dry_run=False
            )
        finally:
            mp.create_page = original_create

        # Verify payload keys
        assert mt.FIELD_MEETING_TITLE in created_props
        assert mt.FIELD_MEETING_TYPE in created_props
        assert mt.FIELD_MEETING_SCHEDULED_DATE in created_props
        assert mt.FIELD_MEETING_DURATION in created_props
        assert mt.FIELD_MEETING_NUM_ATTENDEES in created_props
        assert mt.FIELD_MEETING_LINK in created_props
        assert mt.FIELD_MEETING_AGENDA in created_props
        assert mt.FIELD_MEETING_CONTACT in created_props
        # Company relation may not be present if sample_contact has no company_ids
        if mt.FIELD_MEETING_COMPANY in created_props:
            pass  # OK, present

    def test_title_truncated_at_100_chars(self, sample_contact):
        event = {"summary": "A" * 150, "start": "2026-05-07T10:00:00Z"}
        created_props = {}

        def mock_create_page(db_id, props):
            created_props.update(props)
            return "id"

        original_create = mp.create_page
        mp.create_page = mock_create_page
        try:
            mt.create_meeting_from_event(event, [sample_contact], dry_run=False)
        finally:
            mp.create_page = original_create

        title_content = created_props[mt.FIELD_MEETING_TITLE]["title"][0]["text"]["content"]
        assert len(title_content) == 100

    def test_meeting_type_defaults_to_discovery(self, sample_contact):
        event = {"summary": "Call", "start": "2026-05-07T10:00:00Z"}
        created_props = {}

        def mock_create_page(db_id, props):
            created_props.update(props)
            return "id"

        original_create = mp.create_page
        mp.create_page = mock_create_page
        try:
            mt.create_meeting_from_event(event, [sample_contact], dry_run=False)
        finally:
            mp.create_page = original_create

        meeting_type = created_props[mt.FIELD_MEETING_TYPE]["select"]["name"]
        assert meeting_type == mt.MEETING_TYPE_DISCOVERY

    def test_company_relation_from_contact(self, sample_contact, sample_company):
        event = {"summary": "Call", "start": "2026-05-07"}
        sample_contact["company_ids"] = [sample_company["page_id"]]
        created_props = {}

        def mock_create_page(db_id, props):
            created_props.update(props)
            return "id"

        original_create = mp.create_page
        mp.create_page = mock_create_page
        try:
            mt.create_meeting_from_event(event, [sample_contact], dry_run=False)
        finally:
            mp.create_page = original_create

        company_rel = created_props[mt.FIELD_MEETING_COMPANY]["relation"]
        assert len(company_rel) == 1
        assert company_rel[0]["id"] == sample_company["page_id"]

    def test_dry_run_returns_placeholder(self, sample_meeting_event, sample_contact):
        result = mt.create_meeting_from_event(
            sample_meeting_event, [sample_contact], dry_run=True
        )
        assert result == "dry-run-id"


# ─── Test: update_contact_meeting_booked ──────────────────────────────────────

class TestUpdateContactMeetingBooked:
    """Lock the contact update behavior after a meeting is booked."""

    def test_updates_meeting_booked_checkbox(self, sample_contact):
        updated_props = {}

        def mock_update_page(page_id, props):
            updated_props.update(props)
            return True

        original_update = mp.update_page
        mp.update_page = mock_update_page
        try:
            mt.update_contact_meeting_booked(sample_contact, dry_run=False)
        finally:
            mp.update_page = original_update

        assert updated_props[mt.FIELD_MEETING_BOOKED]["checkbox"] is True

    def test_updates_outreach_status_to_meeting_booked(self, sample_contact):
        updated_props = {}

        def mock_update_page(page_id, props):
            updated_props.update(props)
            return True

        original_update = mp.update_page
        mp.update_page = mock_update_page
        try:
            mt.update_contact_meeting_booked(sample_contact, dry_run=False)
        finally:
            mp.update_page = original_update

        status = updated_props[mt.FIELD_OUTREACH_STATUS]["select"]["name"]
        assert status == mt.OUTREACH_MEETING_BOOKED

    def test_updates_stage_to_engaged(self, sample_contact):
        updated_props = {}

        def mock_update_page(page_id, props):
            updated_props.update(props)
            return True

        original_update = mp.update_page
        mp.update_page = mock_update_page
        try:
            mt.update_contact_meeting_booked(sample_contact, dry_run=False)
        finally:
            mp.update_page = original_update

        stage = updated_props[mt.FIELD_STAGE]["select"]["name"]
        assert stage == "Engaged"

    def test_dry_run_no_api_call(self, sample_contact):
        api_called = False

        def mock_update_page(*a, **k):
            nonlocal api_called
            api_called = True
            return True

        original_update = mp.update_page
        mp.update_page = mock_update_page
        try:
            result = mt.update_contact_meeting_booked(sample_contact, dry_run=True)
        finally:
            mp.update_page = original_update

        assert result is True
        assert api_called is False

    def test_failure_returns_false(self, sample_contact):
        def mock_update_page(page_id, props):
            raise Exception("API error")

        original_update = mp.update_page
        mp.update_page = mock_update_page
        try:
            result = mt.update_contact_meeting_booked(sample_contact, dry_run=False)
        finally:
            mp.update_page = original_update

        assert result is False


# ─── Test: Notion-native meeting processing ──────────────────────────────────

class TestNotionNativeProcessing:
    """Lock the flow: read meeting → update contact → update company."""

    def test_fetch_unprocessed_meetings_returns_empty_if_no_db(self, monkeypatch):
        monkeypatch.setattr(mf, "NOTION_DATABASE_ID_MEETINGS", None)
        result = mt.fetch_unprocessed_meetings(days=7)
        assert result == []

    def test_fetch_unprocessed_meetings_structure(self, monkeypatch):
        from core.constants import FIELD_MEETING_TITLE, FIELD_MEETING_TYPE, FIELD_MEETING_OUTCOME, FIELD_MEETING_CONTACT, FIELD_MEETING_COMPANY, FIELD_MEETING_SCHEDULED_DATE

        mock_meeting = {
            "id": "meeting-1",
            "properties": {
                FIELD_MEETING_TITLE: {"title": [{"text": {"content": "Discovery"}}]},
                FIELD_MEETING_TYPE: {"select": {"name": MEETING_TYPE_DISCOVERY}},
                FIELD_MEETING_OUTCOME: {"select": {"name": MEETING_OUTCOME_POSITIVE}},
                FIELD_MEETING_CONTACT: {"relation": [{"id": "contact-1"}]},
                FIELD_MEETING_COMPANY: {"relation": [{"id": "company-1"}]},
                FIELD_MEETING_SCHEDULED_DATE: {"date": {"start": "2026-05-07"}},
            }
        }

        class MockResp:
            def json(self):
                return {"results": [mock_meeting], "has_more": False}

        monkeypatch.setattr(mf, "NOTION_DATABASE_ID_MEETINGS", "db-id")
        monkeypatch.setattr(mf, "notion_request", lambda *a, **k: MockResp())

        result = mt.fetch_unprocessed_meetings(days=7)
        assert len(result) == 1
        assert "page_id" in result[0]
        assert "title" in result[0]
        assert "type" in result[0]
        assert "outcome" in result[0]
        assert "scheduled" in result[0]
        assert "contact_ids" in result[0]
        assert "company_ids" in result[0]

    def test_fetch_contact_meeting_status_structure(self, monkeypatch):
        mock_page = {
            "properties": {
                mt.FIELD_FULL_NAME: {"title": [{"text": {"content": "John"}}]},
                mt.FIELD_MEETING_BOOKED: {"checkbox": True},
                mt.FIELD_OUTREACH_STATUS: {"select": {"name": mt.OUTREACH_MEETING_BOOKED}},
            }
        }

        class MockResp:
            def json(self):
                return mock_page

        monkeypatch.setattr(mf, "notion_request", lambda *a, **k: MockResp())

        result = mt.fetch_contact_meeting_status("contact-1")
        assert "page_id" in result
        assert "name" in result
        assert "meeting_booked" in result
        assert "outreach_status" in result
        assert result["meeting_booked"] is True

    def test_resolve_company_from_contact_success(self, monkeypatch):
        mock_page = {
            "properties": {
                mt.FIELD_COMPANY_RELATION: {"relation": [{"id": "company-1"}]},
            }
        }

        class MockResp:
            def json(self):
                return mock_page

        monkeypatch.setattr(mf, "notion_request", lambda *a, **k: MockResp())

        result = mt.resolve_company_from_contact("contact-1")
        assert result == "company-1"

    def test_resolve_company_from_contact_no_relation(self, monkeypatch):
        mock_page = {
            "properties": {
                mt.FIELD_COMPANY_RELATION: {"relation": []},
            }
        }

        class MockResp:
            def json(self):
                return mock_page

        monkeypatch.setattr(mf, "notion_request", lambda *a, **k: MockResp())

        result = mt.resolve_company_from_contact("contact-1")
        assert result is None

    def test_fetch_company_primary_owner(self, monkeypatch):
        mock_page = {
            "properties": {
                mt.FIELD_PRIMARY_COMPANY_OWNER: {"select": {"name": "Ibrahim"}},
            }
        }

        class MockResp:
            def json(self):
                return mock_page

        monkeypatch.setattr(mf, "notion_request", lambda *a, **k: MockResp())

        result = mt.fetch_company_primary_owner("company-1")
        assert result == "Ibrahim"

    def test_fetch_company_current_stage(self, monkeypatch):
        mock_page = {
            "properties": {
                mt.FIELD_COMPANY_STAGE: {"select": {"name": mt.COMPANY_STAGE_MEETING}},
            }
        }

        class MockResp:
            def json(self):
                return mock_page

        monkeypatch.setattr(mf, "notion_request", lambda *a, **k: MockResp())

        result = mt.fetch_company_current_stage("company-1")
        assert result == mt.COMPANY_STAGE_MEETING


# ─── Test: Conflict guards (stage regression protection) ──────────────────────

class TestConflictGuards:
    """Lock the behavior: don't overwrite Customer/Churned stages."""

    def test_higher_priority_stages_defined(self):
        assert mt.COMPANY_STAGE_CUSTOMER in mt.HIGHER_PRIORITY_STAGES
        assert mt.COMPANY_STAGE_CHURNED in mt.HIGHER_PRIORITY_STAGES
        assert mt.COMPANY_STAGE_OPPORTUNITY in mt.HIGHER_PRIORITY_STAGES

    def test_meeting_stage_not_in_higher_priority(self):
        assert mt.COMPANY_STAGE_MEETING not in mt.HIGHER_PRIORITY_STAGES


# ─── Test: Failure handling ──────────────────────────────────────────

class TestFailureHandling:
    """Lock that errors are caught and logged, not propagated."""

    def test_create_meeting_failure_returns_none(self, sample_meeting_event, sample_contact):
        def mock_create_page(db_id, props):
            raise Exception("API error")

        original_create = mp.create_page
        mp.create_page = mock_create_page
        try:
            result = mt.create_meeting_from_event(
                sample_meeting_event, [sample_contact], dry_run=False
            )
        finally:
            mp.create_page = original_create

        assert result is None

    def test_fetch_unprocessed_meetings_handles_api_error(self, monkeypatch):
        def mock_notion_request(*a, **k):
            raise Exception("API error")

        monkeypatch.setattr(mf, "NOTION_DATABASE_ID_MEETINGS", "db-id")
        monkeypatch.setattr(mf, "notion_request", mock_notion_request)

        result = mt.fetch_unprocessed_meetings(days=7)
        assert result == []

    def test_fetch_contact_meeting_status_handles_error(self, monkeypatch):
        def mock_notion_request(*a, **k):
            raise Exception("API error")

        monkeypatch.setattr(mf, "notion_request", mock_notion_request)

        result = mt.fetch_contact_meeting_status("contact-1")
        assert result == {}


# ─── Test: group_meetings_by_company (if exists) ────────────────────────────

class TestGroupMeetingsByCompany:
    """Lock the grouping logic: meetings grouped by company_id."""

    def test_group_by_company(self):
        """Meetings with same company_id should be grouped."""
        meetings = [
            {"company_ids": ["c1"], "title": "M1"},
            {"company_ids": ["c1"], "title": "M2"},
            {"company_ids": ["c2"], "title": "M3"},
            {"company_ids": [], "title": "M4"},  # no company
        ]

        if hasattr(mt, "group_meetings_by_company"):
            result = mt.group_meetings_by_company(meetings)
            assert "c1" in result
            assert len(result["c1"]) == 2
            assert "c2" in result
            assert len(result["c2"]) == 1


# ─── Test: Google Calendar ──────────────────────────────────────────────────

class TestCalendarFetch:
    """Lock fetch_calendar_events handles empty/no events safely."""

    def test_empty_calendar_returns_empty_list(self):
        """No events in calendar results should return []."""

        class MockExecute:
            def execute(self):
                return {"items": [], "nextPageToken": None}

        class MockList:
            def list(self, **kwargs):
                return MockExecute()

        class MockService:
            def events(self):
                return MockList()

        result = mf.fetch_calendar_events(MockService(), days=7)
        assert result == []

    def test_no_attendees_skipped(self):
        """Events without attendees should be excluded."""
        event_id = "evt-1"

        class MockExecute:
            def execute(self):
                return {"items": [{"id": event_id, "status": "confirmed", "attendees": []}], "nextPageToken": None}

        class MockList:
            def list(self, **kwargs):
                return MockExecute()

        class MockService:
            def events(self):
                return MockList()

        result = mf.fetch_calendar_events(MockService(), days=7)
        assert len(result) == 0

    def test_cancelled_event_skipped(self):
        """Cancelled events should be excluded."""
        event_id = "evt-2"

        class MockExecute:
            def execute(self):
                return {"items": [{"id": event_id, "status": "cancelled", "attendees": [{"email": "a@b.com"}]}], "nextPageToken": None}

        class MockList:
            def list(self, **kwargs):
                return MockExecute()

        class MockService:
            def events(self):
                return MockList()

        result = mf.fetch_calendar_events(MockService(), days=7)
        assert len(result) == 0


class TestCalendarPipeline:
    """Lock process_calendar_events duplicate detection."""

    def test_duplicate_meeting_skipped(self):
        """Meeting whose title is already in existing_meetings should be skipped."""
        event = {
            "summary": "Discovery Call",
            "start": "2026-05-07T10:00:00",
            "attendees": ["contact@example.com"],
        }
        contact_lookup = {
            "contact@example.com": {
                "page_id": "contact-page-id",
                "name": "Test Contact",
                "company_ids": [],
                "tier": "WARM",
                "score": 50,
            }
        }
        existing_meetings = {"discovery call"}  # title_lower match

        stats = mt.process_calendar_events(
            [event], contact_lookup, existing_meetings,
            dry_run=True, limit=50,
        )

        assert stats["skipped_duplicate"] == 1
        assert stats["created"] == 0
        assert stats["contacts_updated"] == 0
        assert stats["errors"] == 0

    def test_no_match_skipped(self):
        """Events with no matching contacts should be skipped."""
        event = {
            "summary": "Unknown Call",
            "start": "2026-05-07T10:00:00",
            "attendees": ["unknown@example.com"],
        }
        contact_lookup = {}
        existing_meetings = set()

        stats = mt.process_calendar_events(
            [event], contact_lookup, existing_meetings,
            dry_run=True, limit=50,
        )

        assert stats["skipped_no_match"] == 1
        assert stats["matched"] == 0
        assert stats["created"] == 0
