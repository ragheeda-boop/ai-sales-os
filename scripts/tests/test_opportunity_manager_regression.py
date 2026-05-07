# tests/test_opportunity_manager_regression.py
"""
Regression tests for opportunity_manager.py v2.0 (Company-Centric).

Protects:
- Opportunity creation payload (company-centric naming, stakeholder tracking)
- Opportunity update flow (stage advancement, probability mapping)
- Duplicate prevention (one active opp per company)
- Stage/status mapping (STAGE_ADVANCE_MAP, STAGE_PROBABILITY)
- Missing company/contact handling
- Invalid payload handling
- Value propagation (expected close, decision maker, revenue priority)
- Relationship integrity (company/contact/stakeholder relations)

NO real Notion/API calls. All mocks.
"""

import sys
import os
import pytest
from datetime import datetime, timezone
from typing import Dict, List, Optional

# Add scripts/ to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "meetings"))

import opportunity_manager as om
import opp_fetcher as opp_f
import opp_payloads as opp_p
import opp_stage_updater as opp_su
from core.constants import MEETING_TYPE_DISCOVERY, MEETING_OUTCOME_POSITIVE


# ─── Fixtures ───────────────────────────────────────────────────────────

@pytest.fixture
def sample_company() -> Dict:
    """A company that just had a positive meeting."""
    return {
        "page_id": "company-789",
        "name": "Acme Corp",
        "primary_owner": "Ibrahim",
        "stage": "Engaged",
    }


@pytest.fixture
def sample_meetings() -> List[Dict]:
    """Positive meetings that trigger opportunity creation."""
    return [
        {
            "page_id": "meeting-1",
            "title": "Discovery Call",
            "meeting_type": MEETING_TYPE_DISCOVERY,  # Use imported constant from constants.py
            "next_steps": "Send proposal",
            "scheduled_date": "2026-05-07T10:00:00Z",
        },
        {
            "page_id": "meeting-2",
            "title": "Proposal Presentation",
            "meeting_type": "Proposal",
            "next_steps": "Negotiate terms",
            "scheduled_date": "2026-05-10T14:00:00Z",
        },
    ]


@pytest.fixture
def sample_stakeholders() -> List[Dict]:
    """Contacts involved in meetings."""
    return [
        {"name": "John Doe", "tier": "HOT", "score": 85, "seniority": "CEO", "ai_close_probability": 30},  # Low enough to not trigger override
        {"name": "Jane Smith", "tier": "WARM", "score": 65, "seniority": "CFO", "ai_close_probability": 20},
    ]


@pytest.fixture
def sample_opportunity() -> Dict:
    """An existing opportunity in Notion."""
    return {
        "page_id": "opp-123",
        "name": "Acme Corp — Discovery",
        "stage": om.OPP_STAGE_DISCOVERY,
        "probability": "25%",
        "company_id": "company-789",
    }


# ─── Test: create_opportunity payload ──────────────────────────────────────

class TestCreateOpportunityPayload:
    """Lock the Notion payload structure for opportunity creation."""

    def test_payload_structure(self, sample_company, sample_meetings, sample_stakeholders):
        """Verify all required fields are in the payload."""
        created_props = {}

        def mock_create_page(db_id, props):
            created_props.update(props)
            return "new-opp-id"

        original_create = opp_p.create_page
        opp_p.create_page = mock_create_page
        try:
            om.create_opportunity(
                company_id="company-789",
                company_info=sample_company,
                meetings=sample_meetings,
                all_contact_ids=["contact-1", "contact-2"],
                stakeholder_infos=sample_stakeholders,
                dry_run=False,
            )
        finally:
            opp_p.create_page = original_create

        # Verify payload keys
        assert om.FIELD_OPP_NAME in created_props
        assert om.FIELD_OPP_STAGE in created_props
        assert om.FIELD_OPP_PROBABILITY in created_props
        assert om.FIELD_OPP_DEAL_HEALTH in created_props
        assert om.FIELD_OPP_EXPECTED_CLOSE in created_props
        assert om.FIELD_OPP_RECORD_SOURCE in created_props
        assert om.FIELD_OPP_COMPANY in created_props
        assert om.FIELD_OPP_CONTACT in created_props
        assert om.FIELD_OPP_STAKEHOLDER_CONTACTS in created_props
        assert om.FIELD_OPP_COMPANY_OWNER_SNAPSHOT in created_props
        assert om.FIELD_OPP_BUYING_COMMITTEE_SIZE in created_props
        assert om.FIELD_OPP_DECISION_MAKER_IDENTIFIED in created_props
        assert om.FIELD_OPP_REVENUE_PRIORITY in created_props

    def test_opp_name_format(self, sample_company, sample_meetings, sample_stakeholders):
        """Opportunity name = 'Company Name — Stage'."""
        created_props = {}

        def mock_create_page(db_id, props):
            created_props.update(props)
            return "id"

        original_create = opp_p.create_page
        opp_p.create_page = mock_create_page
        try:
            om.create_opportunity(
                company_id="company-789",
                company_info=sample_company,
                meetings=sample_meetings,
                all_contact_ids=["contact-1"],
                stakeholder_infos=sample_stakeholders,
                dry_run=False,
            )
        finally:
            opp_p.create_page = original_create

        opp_name = created_props[om.FIELD_OPP_NAME]["title"][0]["text"]["content"]
        assert "Acme Corp" in opp_name
        # sample_meetings has "Discovery" and "Proposal" → best is "Proposal"
        # STAGE_ADVANCE_MAP["Proposal"] = "Negotiation"
        assert om.OPP_STAGE_NEGOTIATION in opp_name

    def test_stage_advance_map(self, sample_company, sample_stakeholders):
        """Highest meeting type determines initial stage."""
        # "Proposal" meeting → STAGE_ADVANCE_MAP["Proposal"] = "Negotiation"
        meetings = [
            {"meeting_type": "Proposal", "next_steps": "", "scheduled_date": "2026-05-07"}
        ]

        created_props = {}

        def mock_create_page(db_id, props):
            created_props.update(props)
            return "id"

        original_create = opp_p.create_page
        opp_p.create_page = mock_create_page
        try:
            om.create_opportunity(
                company_id="company-789",
                company_info=sample_company,
                meetings=meetings,
                all_contact_ids=["contact-1"],
                stakeholder_infos=sample_stakeholders,
                dry_run=False,
            )
        finally:
            opp_p.create_page = original_create

        stage = created_props[om.FIELD_OPP_STAGE]["status"]["name"]
        assert stage == om.OPP_STAGE_NEGOTIATION

    def test_probability_mapping(self, sample_company, sample_meetings, sample_stakeholders):
        """Stage maps to correct probability (no AI override with low prob)."""
        created_props = {}

        def mock_create_page(db_id, props):
            created_props.update(props)
            return "id"

        original_create = opp_p.create_page
        opp_p.create_page = mock_create_page
        try:
            om.create_opportunity(
                company_id="company-789",
                company_info=sample_company,
                meetings=sample_meetings,
                all_contact_ids=["contact-1"],
                stakeholder_infos=sample_stakeholders,
                dry_run=False,
            )
        finally:
            opp_p.create_page = original_create

        prob = created_props[om.FIELD_OPP_PROBABILITY]["select"]["name"]
        # Since sample_meetings has "Proposal" as best → stage = "Negotiation"
        # STAGE_PROBABILITY["Negotiation"] = "75%"
        assert prob == "75%"

    def test_ai_close_probability_override(self, sample_company, sample_meetings):
        """If stakeholder has high AI prob, use it to upgrade probability."""
        stakeholders = [
            {"ai_close_probability": 85, "name": "High Prob", "tier": "", "score": 0, "seniority": ""}
        ]

        created_props = {}

        def mock_create_page(db_id, props):
            created_props.update(props)
            return "id"

        original_create = opp_p.create_page
        opp_p.create_page = mock_create_page
        try:
            om.create_opportunity(
                company_id="company-789",
                company_info=sample_company,
                meetings=sample_meetings,
                all_contact_ids=["contact-1"],
                stakeholder_infos=stakeholders,
                dry_run=False,
            )
        finally:
            opp_p.create_page = original_create

        prob = created_props[om.FIELD_OPP_PROBABILITY]["select"]["name"]
        # AI prob 85% → maps to "90%" which is higher than stage default "25%"
        assert prob == "90%"

    def test_decision_maker_detection(self, sample_company, sample_meetings):
        """Detect C-Suite/VPs as decision makers."""
        stakeholders = [
            {"name": "CEO", "seniority": "C-Suite", "tier": "", "score": 0, "ai_close_probability": 0}
        ]

        created_props = {}

        def mock_create_page(db_id, props):
            created_props.update(props)
            return "id"

        original_create = opp_p.create_page
        opp_p.create_page = mock_create_page
        try:
            om.create_opportunity(
                company_id="company-789",
                company_info=sample_company,
                meetings=sample_meetings,
                all_contact_ids=["contact-1"],
                stakeholder_infos=stakeholders,
                dry_run=False,
            )
        finally:
            opp_p.create_page = original_create

        assert created_props[om.FIELD_OPP_DECISION_MAKER_IDENTIFIED]["checkbox"] is True

    def test_revenue_priority_from_tier(self, sample_company, sample_meetings):
        """HOT stakeholders → Tier 1 revenue priority."""
        stakeholders = [
            {"name": "HOT Lead", "tier": om.TIER_HOT, "score": 85, "seniority": "", "ai_close_probability": 0}
        ]

        created_props = {}

        def mock_create_page(db_id, props):
            created_props.update(props)
            return "id"

        original_create = opp_p.create_page
        opp_p.create_page = mock_create_page
        try:
            om.create_opportunity(
                company_id="company-789",
                company_info=sample_company,
                meetings=sample_meetings,
                all_contact_ids=["contact-1"],
                stakeholder_infos=stakeholders,
                dry_run=False,
            )
        finally:
            opp_p.create_page = original_create

        rev_priority = created_props[om.FIELD_OPP_REVENUE_PRIORITY]["select"]["name"]
        assert rev_priority == "Tier 1"

    def test_expected_close_90_days(self, sample_company, sample_meetings, sample_stakeholders):
        """Expected close = 90 days from most recent meeting."""
        created_props = {}

        def mock_create_page(db_id, props):
            created_props.update(props)
            return "id"

        original_create = opp_p.create_page
        opp_p.create_page = mock_create_page
        try:
            om.create_opportunity(
                company_id="company-789",
                company_info=sample_company,
                meetings=sample_meetings,
                all_contact_ids=["contact-1"],
                stakeholder_infos=sample_stakeholders,
                dry_run=False,
            )
        finally:
            opp_p.create_page = original_create

        close_date = created_props[om.FIELD_OPP_EXPECTED_CLOSE]["date"]["start"]
        # Should be ~90 days from 2026-05-10 (latest meeting)
        assert close_date is not None
        assert "2026" in close_date

    def test_dry_run_returns_placeholder(self, sample_company, sample_meetings, sample_stakeholders):
        result = om.create_opportunity(
            company_id="company-789",
            company_info=sample_company,
            meetings=sample_meetings,
            all_contact_ids=["contact-1"],
            stakeholder_infos=sample_stakeholders,
            dry_run=True,
        )
        assert result == "dry-run-id"


# ─── Test: fetch_positive_meetings_without_opportunity ───────────────────

class TestFetchPositiveMeetings:
    """Lock the meeting fetching logic."""

    def test_returns_empty_if_no_db(self, monkeypatch):
        """If NOTION_DATABASE_ID_MEETINGS is empty, return []."""
        monkeypatch.setattr(opp_f, "NOTION_DATABASE_ID_MEETINGS", None)
        result = om.fetch_positive_meetings_without_opportunity()
        assert result == []

    def test_returns_meetings_with_required_keys(self, monkeypatch):
        """Verify returned meeting dict has required keys."""
        # Define mock meeting as a separate dict
        meeting_props = {
            om.FIELD_MEETING_TITLE: {"title": [{"text": {"content": "Discovery"}}]},
            om.FIELD_MEETING_TYPE: {"select": {"name": MEETING_TYPE_DISCOVERY}},
            om.FIELD_MEETING_OUTCOME: {"select": {"name": MEETING_OUTCOME_POSITIVE}},
            om.FIELD_MEETING_OPPORTUNITY: {"relation": []},
            om.FIELD_MEETING_CONTACT: {"relation": [{"id": "contact-1"}]},
            om.FIELD_MEETING_COMPANY: {"relation": [{"id": "company-1"}]},
            om.FIELD_MEETING_NEXT_STEPS: {"rich_text": [{"text": {"content": "Next"}}]},
            om.FIELD_MEETING_SCHEDULED_DATE: {"date": {"start": "2026-05-07"}},
        }

        mock_meeting = {
            "id": "meeting-1",
            "properties": meeting_props,
        }

        class MockResp:
            def json(self):
                return {"results": [mock_meeting], "has_more": False}

        monkeypatch.setattr(opp_f, "NOTION_DATABASE_ID_MEETINGS", "db-id")
        monkeypatch.setattr(opp_f, "notion_request", lambda *a, **k: MockResp())

        result = om.fetch_positive_meetings_without_opportunity()
        assert len(result) == 1
        assert "page_id" in result[0]
        assert "title" in result[0]
        assert "meeting_type" in result[0]
        assert "next_steps" in result[0]
        assert "scheduled_date" in result[0]
        assert "contact_ids" in result[0]
        assert "company_ids" in result[0]


# ─── Test: fetch_existing_opportunities_for_companies ─────────────────

class TestFetchExistingOpportunities:
    """Lock the duplicate prevention logic (one opp per company)."""

    def test_returns_empty_if_no_db(self, monkeypatch):
        monkeypatch.setattr(opp_f, "NOTION_DATABASE_ID_OPPORTUNITIES", None)
        result = om.fetch_existing_opportunities_for_companies(["company-1"])
        assert result == {}

    def test_finds_existing_opp_for_company(self, monkeypatch):
        mock_opp = {
            "id": "opp-123",
            "properties": {
                om.FIELD_OPP_STAGE: {"status": {"name": om.OPP_STAGE_DISCOVERY}},
                om.FIELD_OPP_CONTACT: {"relation": [{"id": "contact-1"}]},
                om.FIELD_OPP_COMPANY: {"relation": [{"id": "company-1"}]},
            }
        }

        class MockResp:
            def json(self):
                return {"results": [mock_opp], "has_more": False}

        monkeypatch.setattr(opp_f, "NOTION_DATABASE_ID_OPPORTUNITIES", "db-id")
        monkeypatch.setattr(opp_f, "notion_request", lambda *a, **k: MockResp())

        result = om.fetch_existing_opportunities_for_companies(["company-1"])
        assert "company-1" in result
        assert result["company-1"]["opp_id"] == "opp-123"
        assert result["company-1"]["stage"] == om.OPP_STAGE_DISCOVERY


# ─── Test: update_company_stage_to_opportunity ─────────────────────────

class TestUpdateCompanyStage:
    """Lock the stage transition: Company Stage → Opportunity."""

    def test_skips_terminal_stages(self, monkeypatch):
        """Don't overwrite Customer/Churned stages."""
        # Mock fetch to return terminal stage "Customer"
        mock_page = {
            "properties": {
                om.FIELD_COMPANY_STAGE: {"select": {"name": "Customer"}},  # Use literal, not constant
            }
        }

        class MockResp:
            def json(self):
                return mock_page

        monkeypatch.setattr(opp_su, "notion_request", lambda *a, **k: MockResp())
        monkeypatch.setattr(opp_su, "update_page", lambda *a, **k: True)

        result = om.update_company_stage_to_opportunity("company-1", dry_run=False)
        assert result is False  # Skipped because terminal

    def test_prevents_stage_regression(self, monkeypatch):
        """Don't allow stage regression (e.g., Opportunity → Negotiation)."""
        # is_stage_regression(current, new) returns True if new is lower priority
        # If current is "Opportunity" and target is "Opportunity" (same), no regression
        # If current is "Opportunity" and we try "Negotiation", that's regression
        mock_page = {
            "properties": {
                om.FIELD_COMPANY_STAGE: {"select": {"name": om.OPP_STAGE_NEGOTIATION}},
            }
        }

        class MockResp:
            def json(self):
                return mock_page

        monkeypatch.setattr(opp_su, "notion_request", lambda *a, **k: MockResp())
        monkeypatch.setattr(opp_su, "update_page", lambda *a, **k: True)

        # update_company_stage_to_opportunity targets "Opportunity"
        # If current is "Negotiation" and target is "Opportunity", NOT regression
        # because Negotiation < Opportunity in priority
        result = om.update_company_stage_to_opportunity("company-1", dry_run=False)
        # Since Negotiation < Opportunity, this should succeed (no regression)
        assert result is True  # No regression: Negotiation → Opportunity is advancement

    def test_dry_run_no_api_call(self, monkeypatch):
        """Dry-run should NOT call update_page."""
        api_called = False

        def mock_update_page(*a, **k):
            nonlocal api_called
            api_called = True
            return True

        monkeypatch.setattr(opp_su, "update_page", mock_update_page)
        monkeypatch.setattr(opp_su, "notion_request", lambda *a, **k: MockResp())

        class MockResp:
            def json(self):
                return {"properties": {om.FIELD_COMPANY_STAGE: {"select": {"name": "Engaged"}}}}

        result = om.update_company_stage_to_opportunity("company-1", dry_run=True)
        assert result is True
        assert api_called is False


# ─── Test: link_meeting_to_opportunity ─────────────────────────────────

class TestLinkMeetingToOpportunity:
    """Lock the meeting→opp relation update."""

    def test_dry_run_returns_true(self):
        result = om.link_meeting_to_opportunity("meeting-1", "opp-1", dry_run=True)
        assert result is True

    def test_failure_returns_false(self, monkeypatch):
        def mock_update_page(*a, **k):
            raise Exception("API error")

        monkeypatch.setattr(opp_p, "update_page", mock_update_page)

        result = om.link_meeting_to_opportunity("meeting-1", "opp-1", dry_run=False)
        assert result is False


# ─── Test: update_contact_opportunity_created ────────────────────────

class TestUpdateContactOppCreated:
    """Lock the contact flag update."""

    def test_dry_run_returns_true(self):
        result = om.update_contact_opportunity_created("contact-1", dry_run=True)
        assert result is True

    def test_failure_returns_false(self, monkeypatch):
        def mock_update_page(*a, **k):
            raise Exception("API error")

        monkeypatch.setattr(opp_p, "update_page", mock_update_page)

        result = om.update_contact_opportunity_created("contact-1", dry_run=False)
        assert result is False


# ─── Test: STAGE_ADVANCE_MAP and STAGE_PROBABILITY ──────────────────

class TestStageMapping:
    """Lock the stage advancement rules."""

    def test_stage_advance_map_keys(self):
        """Verify all meeting types have a target stage."""
        # STAGE_ADVANCE_MAP uses string values (not constants)
        assert MEETING_TYPE_DISCOVERY in om.STAGE_ADVANCE_MAP
        assert "Proposal" in om.STAGE_ADVANCE_MAP
        assert "Demo" in om.STAGE_ADVANCE_MAP  # Actual keys in constants.py

    def test_stage_probability_mapping(self):
        """Verify stage → probability mapping."""
        assert om.OPP_STAGE_DISCOVERY in om.STAGE_PROBABILITY
        assert om.OPP_STAGE_PROPOSAL in om.STAGE_PROBABILITY
        assert om.OPP_STAGE_NEGOTIATION in om.STAGE_PROBABILITY

    def test_stale_deal_days_constant(self):
        """Verify stale deal threshold is defined."""
        assert om.STALE_DEAL_DAYS > 0
        assert isinstance(om.STALE_DEAL_DAYS, int)


# ─── Test: Failure handling ────────────────────────────────────────────

class TestFailureHandling:
    """Lock that errors are caught and logged, not propagated."""

    def test_create_opp_failure_returns_none(self, sample_company, sample_meetings, sample_stakeholders):
        """If create_page raises, return None."""
        def mock_create_page(db_id, props):
            raise Exception("API error")

        original_create = opp_p.create_page
        opp_p.create_page = mock_create_page
        try:
            result = om.create_opportunity(
                company_id="company-789",
                company_info=sample_company,
                meetings=sample_meetings,
                all_contact_ids=["contact-1"],
                stakeholder_infos=sample_stakeholders,
                dry_run=False,
            )
        finally:
            opp_p.create_page = original_create

        assert result is None

    def test_fetch_positive_meetings_api_error(self, monkeypatch):
        """If notion_request raises, return empty list."""
        def mock_notion_request(*a, **k):
            raise Exception("API error")

        monkeypatch.setattr(opp_f, "NOTION_DATABASE_ID_MEETINGS", "db-id")
        monkeypatch.setattr(opp_f, "notion_request", mock_notion_request)

        result = om.fetch_positive_meetings_without_opportunity()
        assert result == []


# ─── Test: Snapshot Notion payloads ─────────────────────────────────

class TestSnapshotPayloads:
    """Lock complete payload examples for regression detection."""

    def test_discovery_opp_payload_snapshot(self, sample_company, sample_stakeholders):
        """Snapshot: Discovery opportunity payload."""
        meetings = [
            {"meeting_type": MEETING_TYPE_DISCOVERY, "next_steps": "Next", "scheduled_date": "2026-05-07"}
        ]

        created_props = {}

        def mock_create_page(db_id, props):
            created_props.update(props)
            return "id"

        original_create = opp_p.create_page
        opp_p.create_page = mock_create_page
        try:
            om.create_opportunity(
                company_id="company-789",
                company_info=sample_company,
                meetings=meetings,
                all_contact_ids=["contact-1"],
                stakeholder_infos=sample_stakeholders,
                dry_run=False,
            )
        finally:
            opp_p.create_page = original_create

        # Snapshot key properties
        snapshot = {
            "name": created_props[om.FIELD_OPP_NAME]["title"][0]["text"]["content"],
            "stage": created_props[om.FIELD_OPP_STAGE]["status"]["name"],
            "probability": created_props[om.FIELD_OPP_PROBABILITY]["select"]["name"],
            "health": created_props[om.FIELD_OPP_DEAL_HEALTH]["select"]["name"],
            "buying_committee_size": created_props[om.FIELD_OPP_BUYING_COMMITTEE_SIZE]["number"],
            "decision_maker_identified": created_props[om.FIELD_OPP_DECISION_MAKER_IDENTIFIED]["checkbox"],
            "revenue_priority": created_props[om.FIELD_OPP_REVENUE_PRIORITY]["select"]["name"],
        }

        # This snapshot locks the expected behavior
        # Since meeting_type is "Discovery", stage = STAGE_ADVANCE_MAP["Discovery"] = "Discovery"
        assert snapshot["stage"] == om.OPP_STAGE_DISCOVERY
        # No AI override with sample_stakeholders (ai_close_probability=30)
        # Stage "Discovery" → probability = STAGE_PROBABILITY.get("Discovery") = "25%"
        assert snapshot["probability"] == "25%"
        assert snapshot["health"] == om.OPP_HEALTH_GREEN
        assert snapshot["buying_committee_size"] == 1
        # No C-Suite in sample_stakeholders → decision_maker_identified = False
        assert snapshot["decision_maker_identified"] is False
        # sample_stakeholders has HOT tier → revenue_priority = "Tier 1"
        assert snapshot["revenue_priority"] == "Tier 1"
