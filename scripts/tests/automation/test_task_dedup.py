import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "scripts"
AUTOMATION = SCRIPTS / "automation"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(AUTOMATION))

from core.constants import FIELD_TASK_COMPANY, FIELD_TASK_STATUS, FIELD_TASK_TYPE  # noqa: E402
import task_dedup  # noqa: E402 — short path matches auto_tasks.py
from task_dedup import get_companies_with_open_tasks  # noqa: E402


class DummyRateLimiter:
    def wait(self):
        return None


def task_page(company_id, task_type):
    return {
        "properties": {
            FIELD_TASK_COMPANY: {"relation": [{"id": company_id}]},
            FIELD_TASK_TYPE: {"select": {"name": task_type}},
        }
    }


def test_existing_open_task_prevents_duplicate(monkeypatch):
    calls = []

    def fake_request(method, url, json):
        calls.append((method, url, json))
        return SimpleNamespace(json=lambda: {"results": [task_page("company-1", "Follow-up")], "has_more": False})

    monkeypatch.setattr(task_dedup, "NOTION_DATABASE_ID_TASKS", "tasks-db")
    monkeypatch.setattr(task_dedup, "notion_request", fake_request)
    monkeypatch.setattr(task_dedup, "rate_limiter", DummyRateLimiter())

    result = get_companies_with_open_tasks()

    assert result == {"company-1": {"Follow-up"}}
    assert calls[0][2]["filter"] == {
        "property": FIELD_TASK_STATUS,
        "status": {"does_not_equal": "Completed"},
    }


def test_completed_task_does_not_block_when_notion_filter_excludes_it(monkeypatch):
    def fake_request(method, url, json):
        assert json["filter"] == {
            "property": FIELD_TASK_STATUS,
            "status": {"does_not_equal": "Completed"},
        }
        return SimpleNamespace(json=lambda: {"results": [], "has_more": False})

    monkeypatch.setattr(task_dedup, "NOTION_DATABASE_ID_TASKS", "tasks-db")
    monkeypatch.setattr(task_dedup, "notion_request", fake_request)
    monkeypatch.setattr(task_dedup, "rate_limiter", DummyRateLimiter())

    assert get_companies_with_open_tasks() == {}


def test_missing_tasks_db_skips_api_call(monkeypatch):
    def fail_request(*args, **kwargs):
        raise AssertionError("Notion API should not be called without task DB id")

    monkeypatch.setattr(task_dedup, "NOTION_DATABASE_ID_TASKS", "")
    monkeypatch.setattr(task_dedup, "notion_request", fail_request)

    assert get_companies_with_open_tasks() == {}
