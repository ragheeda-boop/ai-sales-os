"""
Phase 0 STEP 6 — audit Outcome Loop completeness.

For every Completed task (Status = Completed), check whether Call Outcome is
populated. Gate: >= 90% of completed tasks have a non-empty Call Outcome.

This is a read-only audit; it writes nothing to Notion.
"""
import os
import sys
import json
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent.parent
sys.path.insert(0, str(SCRIPTS))

from dotenv import load_dotenv
load_dotenv(SCRIPTS / ".env")

from core.notion_helpers import notion_request, NOTION_BASE_URL  # noqa: E402

TASKS_DB = os.environ["NOTION_DATABASE_ID_TASKS"]


def query_all_completed():
    url = f"{NOTION_BASE_URL}/databases/{TASKS_DB}/query"
    body = {
        "filter": {
            "property": "Status",
            "status": {"equals": "Completed"}
        },
        "page_size": 100,
    }
    all_pages = []
    cursor = None
    has_more = True
    while has_more:
        payload = dict(body)
        if cursor:
            payload["start_cursor"] = cursor
        r = notion_request("POST", url, json=payload)
        data = r.json()
        all_pages.extend(data.get("results", []))
        has_more = data.get("has_more", False)
        cursor = data.get("next_cursor")
    return all_pages


def get_select(page, field):
    p = page["properties"].get(field) or {}
    v = p.get("select")
    return v.get("name") if v else None


def get_rich_text(page, field):
    p = page["properties"].get(field) or {}
    arr = p.get("rich_text", [])
    return "".join(x.get("plain_text", "") for x in arr) or None


def get_checkbox(page, field):
    p = page["properties"].get(field) or {}
    return p.get("checkbox", False)


def get_title(page, field):
    p = page["properties"].get(field) or {}
    arr = p.get("title", [])
    return "".join(x.get("plain_text", "") for x in arr) or None


def main():
    print("Querying Completed tasks in Tasks DB...")
    pages = query_all_completed()
    print(f"Total Completed tasks: {len(pages)}")

    results = {
        "total_completed": len(pages),
        "with_call_outcome": 0,
        "with_sales_outcome": 0,
        "with_outcome_notes": 0,
        "auto_created_completed": 0,
        "auto_created_with_outcome": 0,
        "manual_completed": 0,
        "manual_with_outcome": 0,
        "missing_outcome_examples": [],
        "call_outcome_distribution": {},
        "sales_outcome_distribution": {},
    }

    for page in pages:
        call_outcome = get_select(page, "Call Outcome")
        sales_outcome = get_select(page, "Sales Outcome")
        outcome_notes = get_rich_text(page, "Outcome Notes")
        auto_created = get_checkbox(page, "Auto Created")
        title = get_title(page, "Task Title")

        if call_outcome:
            results["with_call_outcome"] += 1
            results["call_outcome_distribution"][call_outcome] = (
                results["call_outcome_distribution"].get(call_outcome, 0) + 1
            )
        else:
            if len(results["missing_outcome_examples"]) < 10:
                results["missing_outcome_examples"].append({
                    "title": title,
                    "auto_created": auto_created,
                    "outcome_notes": outcome_notes,
                })

        if sales_outcome:
            results["with_sales_outcome"] += 1
            results["sales_outcome_distribution"][sales_outcome] = (
                results["sales_outcome_distribution"].get(sales_outcome, 0) + 1
            )

        if outcome_notes:
            results["with_outcome_notes"] += 1

        if auto_created:
            results["auto_created_completed"] += 1
            if call_outcome:
                results["auto_created_with_outcome"] += 1
        else:
            results["manual_completed"] += 1
            if call_outcome:
                results["manual_with_outcome"] += 1

    total = results["total_completed"]
    if total > 0:
        results["outcome_coverage_pct"] = round(100 * results["with_call_outcome"] / total, 2)
        results["auto_outcome_coverage_pct"] = (
            round(100 * results["auto_created_with_outcome"] / results["auto_created_completed"], 2)
            if results["auto_created_completed"] else None
        )
        results["manual_outcome_coverage_pct"] = (
            round(100 * results["manual_with_outcome"] / results["manual_completed"], 2)
            if results["manual_completed"] else None
        )
    else:
        results["outcome_coverage_pct"] = None

    results["gate_threshold_pct"] = 90
    results["pass"] = (results.get("outcome_coverage_pct") or 0) >= 90
    results["timestamp"] = datetime.now(timezone.utc).isoformat()

    print(json.dumps(results, indent=2, ensure_ascii=False))
    out = HERE / "step6_outcome_audit.json"
    out.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote: {out}")
    print(f"\nVERDICT: {'PASS' if results['pass'] else 'FAIL'} — {results.get('outcome_coverage_pct')}% / 90%")


if __name__ == "__main__":
    main()
