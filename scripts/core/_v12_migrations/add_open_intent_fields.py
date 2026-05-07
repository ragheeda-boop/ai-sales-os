"""V12 Day 1 — add the 10 Open Intent fields to Notion.

Contacts DB (9 fields) + Companies DB (1 field). All additive — never renames,
never changes types, never deletes.

Dry-run default. --execute required to apply.

Idempotent: fields that already exist are skipped with a note.

Spec source: docs/transformation/03_SIGNAL_HIERARCHY.md §3 (authoritative per
the doc's own self-designation as "the most important file in this transformation").

Writes: add_open_intent_fields_result.json
"""
import os
import sys
import json
import argparse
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

# --- Field definitions (Notion API property schema) -----------------------
# Each entry: (field_name, property_schema_dict)
# Colors chosen for visual hierarchy in Notion UI.

CONTACTS_NEW_FIELDS = [
    ("Open Intent Tier", {
        "select": {
            "options": [
                {"name": "L0", "color": "gray"},       # no signal
                {"name": "L1", "color": "yellow"},     # silent interest
                {"name": "L2", "color": "orange"},     # active interest
                {"name": "L3", "color": "red"},        # urgent
                {"name": "L4", "color": "pink"},       # declared (click)
            ]
        }
    }),
    ("Open Intent Score", {
        "number": {"format": "number"}
    }),
    ("Last Opened At", {
        "date": {}
    }),
    ("Click Signal", {
        "checkbox": {}
    }),
    ("Last Clicked At", {
        "date": {}
    }),
    ("Click Target", {
        "rich_text": {}
    }),
    ("Silent Interest", {
        "checkbox": {}
    }),
    ("Multi-Open Triggered", {
        "checkbox": {}
    }),
    ("Recommended Next Channel", {
        "select": {
            "options": [
                {"name": "Call", "color": "red"},
                {"name": "WhatsApp", "color": "green"},
                {"name": "Email", "color": "blue"},
                {"name": "LinkedIn", "color": "purple"},
            ]
        }
    }),
]

COMPANIES_NEW_FIELDS = [
    ("Account Open Heat", {
        "number": {"format": "number"}
    }),
]


def fetch_db_schema(db_id: str) -> dict:
    url = f"{NOTION_BASE_URL}/databases/{db_id}"
    r = notion_request("GET", url)
    return r.json()


def patch_db_properties(db_id: str, new_props: dict) -> dict:
    """PATCH a Notion DB schema with additional properties. Returns updated schema."""
    url = f"{NOTION_BASE_URL}/databases/{db_id}"
    r = notion_request("PATCH", url, json={"properties": new_props})
    return r.json()


def plan_additions(schema: dict, required: list, db_label: str) -> dict:
    props = schema.get("properties", {})
    plan = {"db": db_label, "to_add": {}, "skipped_exists": [], "type_conflicts": []}
    for name, spec in required:
        expected_type = next(iter(spec.keys()))
        if name in props:
            actual_type = props[name].get("type")
            if actual_type == expected_type:
                plan["skipped_exists"].append({"name": name, "type": actual_type})
            else:
                plan["type_conflicts"].append(
                    {"name": name, "expected": expected_type, "actual": actual_type}
                )
        else:
            plan["to_add"][name] = spec
    return plan


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true",
                        help="Apply changes. Default is dry-run.")
    args = parser.parse_args()

    mode = "EXECUTE" if args.execute else "DRY-RUN"
    print(f"V12 Day 1 — Open Intent schema migration [{mode}]\n")

    # --- Read current schemas ---
    print("Reading current schemas…")
    contacts_schema = fetch_db_schema(CONTACTS_DB)
    companies_schema = fetch_db_schema(COMPANIES_DB)

    # --- Plan additions ---
    contacts_plan = plan_additions(contacts_schema, CONTACTS_NEW_FIELDS, "Contacts")
    companies_plan = plan_additions(companies_schema, COMPANIES_NEW_FIELDS, "Companies")

    print(f"\n=== CONTACTS DB ({CONTACTS_DB}) ===")
    print(f"  To add:        {len(contacts_plan['to_add'])}")
    for name in contacts_plan["to_add"]:
        t = next(iter(contacts_plan["to_add"][name].keys()))
        print(f"    + {name} ({t})")
    print(f"  Skipped (exists): {len(contacts_plan['skipped_exists'])}")
    for e in contacts_plan["skipped_exists"]:
        print(f"    ○ {e['name']} ({e['type']})")
    if contacts_plan["type_conflicts"]:
        print(f"  ⚠ Type conflicts: {len(contacts_plan['type_conflicts'])}")
        for c in contacts_plan["type_conflicts"]:
            print(f"    ! {c['name']} — expected {c['expected']}, got {c['actual']}")

    print(f"\n=== COMPANIES DB ({COMPANIES_DB}) ===")
    print(f"  To add:        {len(companies_plan['to_add'])}")
    for name in companies_plan["to_add"]:
        t = next(iter(companies_plan["to_add"][name].keys()))
        print(f"    + {name} ({t})")
    print(f"  Skipped (exists): {len(companies_plan['skipped_exists'])}")
    for e in companies_plan["skipped_exists"]:
        print(f"    ○ {e['name']} ({e['type']})")

    # Abort if any conflicts
    if contacts_plan["type_conflicts"] or companies_plan["type_conflicts"]:
        print("\n❌ Type conflicts detected. Aborting (manual review required).")
        sys.exit(2)

    # --- Execute or dry-run ---
    result = {
        "step": "V12 D1-B/C — Open Intent schema migration",
        "mode": mode,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "contacts_plan": contacts_plan,
        "companies_plan": companies_plan,
        "applied": {"contacts": 0, "companies": 0},
    }

    if not args.execute:
        print("\n[DRY-RUN] No changes applied. Re-run with --execute to apply.")
    else:
        print("\n--- Applying Contacts DB changes ---")
        if contacts_plan["to_add"]:
            resp = patch_db_properties(CONTACTS_DB, contacts_plan["to_add"])
            # Verify by re-reading schema
            verify = fetch_db_schema(CONTACTS_DB)
            v_props = verify.get("properties", {})
            added = [n for n in contacts_plan["to_add"] if n in v_props]
            result["applied"]["contacts"] = len(added)
            for n in added:
                print(f"  ✓ Added: {n} ({v_props[n].get('type')})")
            missing_after = [n for n in contacts_plan["to_add"] if n not in v_props]
            if missing_after:
                print(f"  ⚠ Failed to persist: {missing_after}")
                result["applied"]["contacts_failed"] = missing_after
        else:
            print("  (nothing to add)")

        print("\n--- Applying Companies DB changes ---")
        if companies_plan["to_add"]:
            resp = patch_db_properties(COMPANIES_DB, companies_plan["to_add"])
            verify = fetch_db_schema(COMPANIES_DB)
            v_props = verify.get("properties", {})
            added = [n for n in companies_plan["to_add"] if n in v_props]
            result["applied"]["companies"] = len(added)
            for n in added:
                print(f"  ✓ Added: {n} ({v_props[n].get('type')})")
            missing_after = [n for n in companies_plan["to_add"] if n not in v_props]
            if missing_after:
                print(f"  ⚠ Failed to persist: {missing_after}")
                result["applied"]["companies_failed"] = missing_after
        else:
            print("  (nothing to add)")

    out = HERE / "add_open_intent_fields_result.json"
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote: {out}")
    print(f"\nMODE: {mode}")
    print(f"Contacts added: {result['applied']['contacts']}/{len(contacts_plan['to_add'])}")
    print(f"Companies added: {result['applied']['companies']}/{len(companies_plan['to_add'])}")


if __name__ == "__main__":
    main()
