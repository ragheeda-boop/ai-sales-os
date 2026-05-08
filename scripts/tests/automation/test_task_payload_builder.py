import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "scripts"
AUTOMATION = SCRIPTS / "automation"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(AUTOMATION))

from core.constants import (  # noqa: E402
    FIELD_OWNER_SOURCE,
    FIELD_TASK_AUTO_CREATED,
    FIELD_TASK_COMPANY,
    FIELD_TASK_CONTACT,
    FIELD_TASK_CONTEXT,
    FIELD_TASK_DESCRIPTION,
    FIELD_TASK_DUE_DATE,
    FIELD_TASK_EXPECTED_OUTCOME,
    FIELD_TASK_OWNER,
    FIELD_TASK_PRIORITY,
    FIELD_TASK_STATUS,
    FIELD_TASK_TITLE,
    FIELD_TASK_TRIGGER_RULE,
    FIELD_TASK_TYPE,
)
from automation._deprecated import task_payload_builder  # noqa: E402 — archived module
from automation._deprecated.task_payload_builder import (  # noqa: E402
    add_description_and_context, build_base_task_props,
)


class FixedDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 5, 5, 10, 30, tzinfo=timezone.utc)


def test_base_payload_preserves_notion_field_shapes(monkeypatch):
    monkeypatch.setattr(task_payload_builder, "datetime", FixedDateTime)

    props = build_base_task_props(
        title="P1 CALL: Acme — Sara",
        priority="Critical",
        task_type="Urgent Call",
        sla_hours=24,
        expected_outcome="Schedule a meeting",
        automation_type="Lead Scoring",
        trigger_rule="CPS P1 default",
        contact_page_id="contact-1",
        company_ids=["company-1"],
        task_owner="Ibrahim",
        owner_source="Company Primary",
    )

    assert props[FIELD_TASK_TITLE] == {"title": [{"text": {"content": "P1 CALL: Acme — Sara"}}]}
    assert props[FIELD_TASK_PRIORITY] == {"select": {"name": "Critical"}}
    assert props[FIELD_TASK_STATUS] == {"status": {"name": "Not Started"}}
    assert props[FIELD_TASK_TYPE] == {"select": {"name": "Urgent Call"}}
    assert props[FIELD_TASK_AUTO_CREATED] == {"checkbox": True}
    assert props[FIELD_TASK_EXPECTED_OUTCOME] == {"rich_text": [{"text": {"content": "Schedule a meeting"}}]}
    assert props[FIELD_TASK_TRIGGER_RULE] == {"rich_text": [{"text": {"content": "CPS P1 default"}}]}
    assert props[FIELD_TASK_CONTACT] == {"relation": [{"id": "contact-1"}]}
    assert props[FIELD_TASK_COMPANY] == {"relation": [{"id": "company-1"}]}
    assert props[FIELD_TASK_OWNER] == {"select": {"name": "Ibrahim"}}
    assert props[FIELD_OWNER_SOURCE] == {"select": {"name": "Company Primary"}}


def test_base_payload_due_date_uses_sla_hours(monkeypatch):
    monkeypatch.setattr(task_payload_builder, "datetime", FixedDateTime)

    props = build_base_task_props(
        title="Follow-up: Acme — Sara",
        priority="High",
        task_type="Follow-up",
        sla_hours=48,
        expected_outcome="Get a reply",
        automation_type="Lead Scoring",
        trigger_rule="CPS P2 default",
        contact_page_id="contact-1",
    )

    assert props[FIELD_TASK_DUE_DATE] == {"date": {"start": "2026-05-07"}}
    assert FIELD_TASK_COMPANY not in props
    assert FIELD_TASK_OWNER not in props


def test_add_description_and_context_preserves_fields():
    props = {}

    result = add_description_and_context(
        props,
        description="Call the CFO about ECL risk.",
        context="Score 91 | P1 | CFO",
    )

    assert result is props
    assert props[FIELD_TASK_DESCRIPTION] == {"rich_text": [{"text": {"content": "Call the CFO about ECL risk."}}]}
    assert props[FIELD_TASK_CONTEXT] == {"rich_text": [{"text": {"content": "Score 91 | P1 | CFO"}}]}
