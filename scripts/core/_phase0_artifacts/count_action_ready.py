"""
Phase 0 G4 validator — counts contacts with Action Ready = True in Notion.
Gate: >= 50.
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

CONTACTS_DB = os.environ["NOTION_DATABASE_ID_CONTACTS"]


def count_action_ready():
    url = f"{NOTION_BASE_URL}/databases/{CONTACTS_DB}/query"
    body = {
        "filter": {
            "property": "Action Ready",
            "checkbox": {"equals": True}
        },
        "page_size": 100,
    }
    count = 0
    cursor = None
    has_more = True
    tier_counts = {}
    while has_more:
        payload = dict(body)
        if cursor:
            payload["start_cursor"] = cursor
        r = notion_request("POST", url, json=payload)
        data = r.json()
        results = data.get("results", [])
        count += len(results)
        for p in results:
            tier_prop = p["properties"].get("Lead Tier") or {}
            tier_sel = tier_prop.get("select")
            tier_name = tier_sel.get("name") if tier_sel else "unknown"
            tier_counts[tier_name] = tier_counts.get(tier_name, 0) + 1
        has_more = data.get("has_more", False)
        cursor = data.get("next_cursor")
    return count, tier_counts


def main():
    print("Counting contacts with Action Ready = True...")
    count, tier_counts = count_action_ready()
    result = {
        "action_ready_count": count,
        "gate_threshold": 50,
        "pass": count >= 50,
        "tier_breakdown": tier_counts,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    print(json.dumps(result, indent=2, ensure_ascii=False))
    out = HERE / "g4_action_ready_count.json"
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote: {out}")
    print(f"\nVERDICT: {'PASS' if result['pass'] else 'FAIL'} — {count} / 50")


if __name__ == "__main__":
    main()
