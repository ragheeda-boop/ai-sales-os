"""
Phase 0 STEP 4 validator — counts total active auto-created sales tasks in Notion
that satisfy all 4 gate fields: Task Type (in sales set), Task Owner, Due Date, Priority.

Gate: >= 20 tasks PASS, else FAIL.
"""
import os
import sys
import json
from datetime import datetime, timezone
from pathlib import Path

# Make core importable regardless of CWD
HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent.parent  # .../scripts
sys.path.insert(0, str(SCRIPTS))

from dotenv import load_dotenv
load_dotenv(SCRIPTS / ".env")

from core.notion_helpers import notion_request, NOTION_BASE_URL  # noqa: E402

TASKS_DB = os.environ["NOTION_DATABASE_ID_TASKS"]

SALES_TASK_TYPES = {
    "Urgent Call",
    "Strategic Email",
    "Follow-up",
    "Scheduled Call",
    "WhatsApp Follow-up",
    "Priority Call",
    "Re-engagement",
    "Data Recovery",
}

OPEN_STATUSES = {"Not Started", "In Progress"}


def query_all_auto_tasks():
    url = f"{NOTION_BASE_URL}/databases/{TASKS_DB}/query"
    payload = {
        "filter": {
            "property": "Auto Created",
            "checkbox": {"equals": True},
        },
        "page_size": 100,
    }
    all_pages = []
    has_more = True
    cursor = None
    while has_more:
        body = dict(payload)
        if cursor:
            body["start_cursor"] = cursor
        r = notion_request("POST", url, json=body)
        data = r.json()
        all_pages.extend(data.get("results", []))
        has_more = data.get("has_more", False)
        cursor = data.get("next_cursor")
    return all_pages


def extract_field(page, name, kind):
    p = page["properties"].get(name)
    if not p:
        return None
    if kind == "select":
        v = p.get("select")
        return v.get("name") if v else None
    if kind == "status":
        v = p.get("status")
        return v.get("name") if v else None
    if kind == "date":
        v = p.get("date")
        return v.get("start") if v else None
    if kind == "title":
        arr = p.get("title", [])
        return "".join(x.get("plain_text", "") for x in arr) or None
    if kind == "rich_text":
        arr = p.get("rich_text", [])
        return "".join(x.get("plain_text", "") for x in arr) or None
    if kind == "checkbox":
        return p.get("checkbox", False)
    return None


def main():
    print("Querying Tasks DB for all Auto Created tasks...")
    pages = query_all_auto_tasks()
    print(f"Total Auto Created tasks in DB: {len(pages)}")

    results = {
        "total_auto_created": len(pages),
        "open_auto_tasks": 0,
        "sales_task_types_open": 0,
        "satisfies_all_4_gates": 0,
        "by_task_type": {},
        "by_priority": {},
        "by_owner": {},
        "missing_fields_breakdown": {
            "missing_task_type": 0,
            "missing_owner": 0,
            "missing_priority": 0,
            "missing_due_date": 0,
        },
        "examples": [],
    }

    for page in pages:
        status = extract_field(page, "Status", "status")
        if status not in OPEN_STATUSES:
            continue
        results["open_auto_tasks"] += 1

        task_type = extract_field(page, "Task Type", "select")
        owner = extract_field(page, "Task Owner", "select")
        priority = extract_field(page, "Priority", "select")
        due = extract_field(page, "Due Date", "date")
        title = extract_field(page, "Task Title", "title")

        if task_type in SALES_TASK_TYPES:
            results["sales_task_types_open"] += 1

        # Track missing fields
        if not task_type:
            results["missing_fields_breakdown"]["missing_task_type"] += 1
        if not owner:
            results["missing_fields_breakdown"]["missing_owner"] += 1
        if not priority:
            results["missing_fields_breakdown"]["missing_priority"] += 1
        if not due:
            results["missing_fields_breakdown"]["missing_due_date"] += 1

        # Gate: all 4 fields populated AND task type is sales
        has_all_4 = (
            task_type in SALES_TASK_TYPES
            and owner is not None
            and priority is not None
            and due is not None
        )

        if has_all_4:
            results["satisfies_all_4_gates"] += 1
            results["by_task_type"][task_type] = results["by_task_type"].get(task_type, 0) + 1
            results["by_priority"][priority] = results["by_priority"].get(priority, 0) + 1
            results["by_owner"][owner] = results["by_owner"].get(owner, 0) + 1

            if len(results["examples"]) < 10:
                results["examples"].append({
                    "title": title,
                    "task_type": task_type,
                    "owner": owner,
                    "priority": priority,
                    "due": due,
                })

    results["timestamp"] = datetime.now(timezone.utc).isoformat()
    results["gate_threshold"] = 20
    results["pass"] = results["satisfies_all_4_gates"] >= 20

    print(json.dumps(results, indent=2, ensure_ascii=False))
    out = HERE / "step4_auto_tasks_validation.json"
    out.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote: {out}")
    print(f"\nVERDICT: {'PASS' if results['pass'] else 'FAIL'} — {results['satisfies_all_4_gates']} / {results['gate_threshold']} tasks with all 4 gate fields")


if __name__ == "__main__":
    main()
