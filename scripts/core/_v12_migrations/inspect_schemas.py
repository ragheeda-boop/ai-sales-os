"""V12 Day 1 — read Contacts + Companies schemas, identify which of the 10 new
fields from 03_SIGNAL_HIERARCHY.md §3 already exist.

Writes: inspect_schemas_result.json

No writes. Safe to run anytime.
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
COMPANIES_DB = os.environ["NOTION_DATABASE_ID_COMPANIES"]

# --- Required new fields per 03_SIGNAL_HIERARCHY.md §3 ---------------------
# Each entry: (field_name, notion_type, spec_row_in_doc)
CONTACTS_NEW_FIELDS = [
    ("Open Intent Tier", "select"),           # L0/L1/L2/L3/L4
    ("Open Intent Score", "number"),          # 0-100
    ("Last Opened At", "date"),               # with time
    ("Click Signal", "checkbox"),
    ("Last Clicked At", "date"),              # with time
    ("Click Target", "rich_text"),
    ("Silent Interest", "checkbox"),
    ("Multi-Open Triggered", "checkbox"),
    ("Recommended Next Channel", "select"),   # Call/WhatsApp/Email/LinkedIn
]

COMPANIES_NEW_FIELDS = [
    ("Account Open Heat", "number"),          # 0-100
]


def fetch_db_schema(db_id: str) -> dict:
    url = f"{NOTION_BASE_URL}/databases/{db_id}"
    r = notion_request("GET", url)
    return r.json()


def check_fields(schema: dict, required: list) -> dict:
    props = schema.get("properties", {})
    results = {"exists": [], "missing": [], "type_mismatch": []}
    for name, expected_type in required:
        if name in props:
            actual_type = props[name].get("type")
            if actual_type == expected_type:
                results["exists"].append({"name": name, "type": actual_type})
            else:
                results["type_mismatch"].append(
                    {"name": name, "expected": expected_type, "actual": actual_type}
                )
        else:
            results["missing"].append({"name": name, "expected_type": expected_type})
    return results


def main():
    print("V12 Day 1 — Notion schema inspection")
    print(f"Contacts DB: {CONTACTS_DB}")
    print(f"Companies DB: {COMPANIES_DB}\n")

    contacts_schema = fetch_db_schema(CONTACTS_DB)
    companies_schema = fetch_db_schema(COMPANIES_DB)

    contacts_check = check_fields(contacts_schema, CONTACTS_NEW_FIELDS)
    companies_check = check_fields(companies_schema, COMPANIES_NEW_FIELDS)

    result = {
        "step": "V12 D1-A — schema inspection",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "contacts": {
            "db_id": CONTACTS_DB,
            "total_properties": len(contacts_schema.get("properties", {})),
            "required_count": len(CONTACTS_NEW_FIELDS),
            "existing_count": len(contacts_check["exists"]),
            "missing_count": len(contacts_check["missing"]),
            "mismatch_count": len(contacts_check["type_mismatch"]),
            "details": contacts_check,
        },
        "companies": {
            "db_id": COMPANIES_DB,
            "total_properties": len(companies_schema.get("properties", {})),
            "required_count": len(COMPANIES_NEW_FIELDS),
            "existing_count": len(companies_check["exists"]),
            "missing_count": len(companies_check["missing"]),
            "mismatch_count": len(companies_check["type_mismatch"]),
            "details": companies_check,
        },
    }

    print("=== CONTACTS DB ===")
    print(f"  Total properties: {result['contacts']['total_properties']}")
    print(f"  Existing: {len(contacts_check['exists'])}/{len(CONTACTS_NEW_FIELDS)}")
    for e in contacts_check["exists"]:
        print(f"    ✓ {e['name']} ({e['type']})")
    print(f"  Missing: {len(contacts_check['missing'])}")
    for m in contacts_check["missing"]:
        print(f"    ✗ {m['name']} ({m['expected_type']})")
    for t in contacts_check["type_mismatch"]:
        print(f"    ⚠ {t['name']} — expected {t['expected']}, got {t['actual']}")

    print("\n=== COMPANIES DB ===")
    print(f"  Total properties: {result['companies']['total_properties']}")
    print(f"  Existing: {len(companies_check['exists'])}/{len(COMPANIES_NEW_FIELDS)}")
    for e in companies_check["exists"]:
        print(f"    ✓ {e['name']} ({e['type']})")
    print(f"  Missing: {len(companies_check['missing'])}")
    for m in companies_check["missing"]:
        print(f"    ✗ {m['name']} ({m['expected_type']})")
    for t in companies_check["type_mismatch"]:
        print(f"    ⚠ {t['name']} — expected {t['expected']}, got {t['actual']}")

    out = HERE / "inspect_schemas_result.json"
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote: {out}")


if __name__ == "__main__":
    main()
