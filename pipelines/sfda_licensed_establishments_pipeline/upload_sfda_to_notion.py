"""
upload_sfda_to_notion.py
Upload SFDA scored/clean data to a Notion database with batch processing,
rate-limit handling, retry, checkpoint/resume, and dedup by License Number.

Usage:
    python upload_sfda_to_notion.py --limit 25 --dry-run
    python upload_sfda_to_notion.py --limit 25
    python upload_sfda_to_notion.py --resume
    python upload_sfda_to_notion.py --database-id <id>
    python upload_sfda_to_notion.py --create-database
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv

# ── Paths ──────────────────────────────────────────────────────────────────
PIPELINE_DIR = Path(__file__).parent
OUTPUT_DIR = PIPELINE_DIR / "output"
CHECKPOINT_FILE = PIPELINE_DIR / "notion_upload_checkpoint.json"
LOG_FILE = PIPELINE_DIR / "notion_upload.log"
SCRIPTS_ENV = Path(__file__).parent.parent.parent / "scripts" / ".env"

# ── Notion API ─────────────────────────────────────────────────────────────
NOTION_API_BASE = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"

# Rate limiting: Notion allows ~3 req/s burst, ~90 req/min sustained
BATCH_SIZE = 10
INTER_REQUEST_DELAY = 0.35  # seconds (~2.85 req/s)
MAX_RETRIES = 5
RETRY_BASE_DELAY = 1  # seconds

# ── Logging ────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(LOG_FILE, encoding="utf-8")],
)
log = logging.getLogger(__name__)

# ── Column Mapping: Notion column → (CSV column, Notion property type) ────
COLUMN_MAP: list[tuple[str, str, str]] = [
    ("Company Name",            "company_name_ar",             "title"),
    ("Commercial Registration", "commercial_registration_number", "rich_text"),
    ("License Number",          "sfda_license_number",         "rich_text"),
    ("License Type",            "license_type",                "rich_text"),
    ("Activity Type",           "activities_ar",               "rich_text"),
    ("City",                    "city_ar",                     "rich_text"),
    ("Phone",                   "phone",                       "rich_text"),
    ("Email",                   "email",                       "rich_text"),
    ("License Expiry Date",     "expiry_date",                 "date"),
    ("Sector",                  "sector",                      "rich_text"),
    ("Score",                   "sfda_fit_score",              "number"),
    ("Priority",                "priority",                    "select"),
    ("Ready For Outreach",      "ready_for_outreach",          "checkbox"),
    ("Food Field",              "food_scope_ar",               "rich_text"),
    ("Drug Field",              "drugs_scope_ar",              "rich_text"),
    ("Medical Devices Field",   "medical_devices_scope_ar",    "rich_text"),
    ("Cosmetics Field",         "cosmetics_scope_ar",          "rich_text"),
    ("Feed Field",              "feed_scope_ar",               "rich_text"),
    ("Pesticides Field",        "pesticide_scope_ar",          "rich_text"),
    ("Source",                  "source_url",                  "url"),
    ("Last Updated",            None,                           "date"),  # computed
]


# ── Helpers ────────────────────────────────────────────────────────────────

def load_env() -> None:
    if SCRIPTS_ENV.exists():
        load_dotenv(SCRIPTS_ENV, override=False)
        log.info("Loaded env from %s", SCRIPTS_ENV)
    else:
        load_dotenv(override=False)


def require_env(key: str) -> str:
    val = os.getenv(key)
    if not val:
        log.error("Missing required env var: %s", key)
        sys.exit(1)
    return val.strip()


def notion_headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {require_env('NOTION_API_KEY')}",
        "Content-Type": "application/json",
        "Notion-Version": NOTION_VERSION,
    }


def safe_str(val) -> str:
    if val is None:
        return ""
    if isinstance(val, float) and (pd.isna(val) or val != val):
        return ""
    s = str(val).strip()
    return s


def safe_float(val) -> float:
    try:
        v = float(val) if val is not None else 0.0
        if v != v:  # NaN check
            return 0.0
        return v
    except (ValueError, TypeError):
        return 0.0


def safe_bool(val) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.lower() in ("true", "1", "yes")
    try:
        return bool(int(val))
    except (ValueError, TypeError):
        return False


# ── Notion API call ────────────────────────────────────────────────────────

def api_call(
    method: str,
    endpoint: str,
    json_data: dict | None = None,
    retries: int = MAX_RETRIES,
) -> dict | None:
    url = f"{NOTION_API_BASE}{endpoint}"
    headers = notion_headers()

    for attempt in range(1, retries + 1):
        try:
            resp = requests.request(method, url, headers=headers, json=json_data, timeout=30)

            if resp.status_code == 429:
                retry_after = int(resp.headers.get("Retry-After", min(2 ** attempt, 30)))
                log.warning("Rate limited (429). Waiting %ss...", retry_after)
                time.sleep(retry_after)
                continue

            if resp.status_code in (200, 201):
                return resp.json()

            if resp.status_code == 409:  # conflict – retry
                log.warning("Conflict (409), retrying in %ss...", RETRY_BASE_DELAY * attempt)
                time.sleep(RETRY_BASE_DELAY * attempt)
                continue

            if resp.status_code == 404:
                log.error("Not found (404): %s — %s", endpoint, resp.text[:200])
                return None

            if resp.status_code == 400:
                log.error("Bad request (400): %s — %s", endpoint, resp.text[:300])
                return None

            log.warning("HTTP %s on %s (attempt %s/%s)", resp.status_code, endpoint, attempt, retries)
            if attempt < retries:
                time.sleep(RETRY_BASE_DELAY * (2 ** (attempt - 1)))

        except (requests.ConnectionError, requests.Timeout) as exc:
            log.warning("Request error (attempt %s/%s): %s", attempt, retries, exc)
            if attempt < retries:
                time.sleep(RETRY_BASE_DELAY * (2 ** (attempt - 1)))
            else:
                return None

    log.error("All %s retries exhausted for %s %s", retries, method, endpoint)
    return None


# ── Database operations ────────────────────────────────────────────────────

def build_database_schema() -> dict[str, dict]:
    """Build the Notion property schema from COLUMN_MAP."""
    TYPE_MAP = {
        "title": {"title": {}},
        "rich_text": {"rich_text": {}},
        "number": {"number": {"format": "number"}},
        "checkbox": {"checkbox": {}},
        "select": {"select": {}},
        "date": {"date": {}},
        "url": {"url": {}},
    }
    schema = {}
    for notion_col, _, ptype in COLUMN_MAP:
        schema[notion_col] = TYPE_MAP.get(ptype, {"rich_text": {}})
    return schema


def create_database(parent_page_id: str) -> str:
    """Create the SFDA database in Notion under the parent page."""
    log.info("Creating SFDA database under parent page %s ...", parent_page_id)

    payload = {
        "parent": {"type": "page_id", "page_id": parent_page_id},
        "title": [{"type": "text", "text": {"content": "SFDA Licensed Establishments"}}],
        "properties": build_database_schema(),
    }

    result = api_call("POST", "/databases", payload)
    if not result:
        log.error("Failed to create database. Aborting.")
        sys.exit(1)

    db_id = result["id"].replace("-", "")
    url = result.get("url", f"https://notion.so/{db_id}")
    log.info("Database created: %s", url)
    return db_id


# ── Build Notion properties from row ──────────────────────────────────────

def build_notion_properties(row: dict) -> dict[str, dict]:
    props: dict[str, dict] = {}
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    for notion_col, csv_col, ptype in COLUMN_MAP:
        if ptype == "title":
            val = safe_str(row.get(csv_col))
            if not val:
                val = safe_str(row.get("company_name_en", ""))
            if not val:
                val = safe_str(row.get("normalized_name", ""))
            if not val:
                val = "Untitled"
            props[notion_col] = {"title": [{"type": "text", "text": {"content": val[:2000]}}]}

        elif ptype == "rich_text":
            raw = row.get(csv_col) if csv_col else None
            val = safe_str(raw)
            props[notion_col] = {"rich_text": [{"type": "text", "text": {"content": val[:2000]}}]} if val else {"rich_text": []}

        elif ptype == "number":
            props[notion_col] = {"number": safe_float(row.get(csv_col))}

        elif ptype == "checkbox":
            props[notion_col] = {"checkbox": safe_bool(row.get(csv_col))}

        elif ptype == "select":
            val = safe_str(row.get(csv_col))
            if val:
                props[notion_col] = {"select": {"name": val[:100]}}
            else:
                props[notion_col] = {"select": None}

        elif ptype == "date":
            if csv_col is None:
                props[notion_col] = {"date": {"start": today}}
            else:
                val = safe_str(row.get(csv_col))
                date_str = val[:10] if val else None
                props[notion_col] = {"date": {"start": date_str}} if date_str else {"date": None}

        elif ptype == "url":
            val = safe_str(row.get(csv_col))
            props[notion_col] = {"url": val[:2000]} if val else {"url": None}

    return props


# ── Load existing pages for dedup ─────────────────────────────────────────

def load_existing_pages(database_id: str) -> dict[str, str]:
    """Return {license_number_or_fallback_key: page_id} from the Notion DB."""
    log.info("Loading existing pages from database %s ...", database_id)
    lookup: dict[str, str] = {}
    total = 0
    start_cursor = None

    while True:
        payload: dict = {"page_size": 100}
        if start_cursor:
            payload["start_cursor"] = start_cursor

        result = api_call("POST", f"/databases/{database_id}/query", payload)
        if not result:
            log.warning("Failed to query database at cursor %s", start_cursor)
            break

        pages = result.get("results", [])
        for page in pages:
            page_id = page["id"]
            props = page.get("properties", {})

            lic = _extract_rich_text(props.get("License Number", {}))

            if lic:
                lookup[lic] = page_id

        total += len(pages)
        if not result.get("has_more"):
            break
        start_cursor = result.get("next_cursor")
        time.sleep(0.1)

    log.info("Loaded %s existing pages into dedup lookup", total)
    return lookup


def _extract_rich_text(prop: dict) -> str:
    parts = []
    for rt in prop.get("rich_text", []):
        parts.append(rt.get("plain_text", ""))
    return "".join(parts).strip()


# ── Checkpoint ─────────────────────────────────────────────────────────────

def load_checkpoint() -> dict:
    if not CHECKPOINT_FILE.exists():
        return {"processed_indices": [], "created": 0, "updated": 0, "skipped": 0, "failed": 0, "errors": []}
    try:
        return json.loads(CHECKPOINT_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, IOError):
        return {"processed_indices": [], "created": 0, "updated": 0, "skipped": 0, "failed": 0, "errors": []}


def save_checkpoint(state: dict) -> None:
    CHECKPOINT_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


# ── Main ───────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Upload SFDA scored data to Notion")
    parser.add_argument("--limit", type=int, default=0, help="Process only first N records")
    parser.add_argument("--resume", action="store_true", help="Resume from checkpoint")
    parser.add_argument("--dry-run", action="store_true", help="Validate without writing")
    parser.add_argument("--database-id", type=str, default="", help="Existing Notion database ID")
    parser.add_argument("--create-database", action="store_true", help="Force-create new database")
    args = parser.parse_args()

    load_env()

    # ── 1. Resolve database ────────────────────────────────────────
    parent_page_id = os.getenv("NOTION_PARENT_PAGE_ID", "")
    db_id = args.database_id or os.getenv("NOTION_DATABASE_ID", "")

    if args.create_database or not db_id:
        if not parent_page_id:
            log.error("NOTION_PARENT_PAGE_ID required to create database. Set in .env or pass --database-id.")
            sys.exit(1)
        if args.dry_run:
            log.info("[DRY-RUN] Would create database under parent %s", parent_page_id)
        else:
            db_id = create_database(parent_page_id)
    else:
        log.info("Using database ID: %s", db_id)

    db_url = f"https://notion.so/{db_id.replace('-', '')}" if db_id else "(none yet)"

    if args.dry_run:
        log.info("[DRY-RUN] Target database: %s", db_url)

    # ── 2. Read scored CSV ─────────────────────────────────────────
    csv_path = OUTPUT_DIR / "sfda_licensed_establishments_scored.csv"
    if not csv_path.exists():
        log.error("Scored CSV not found: %s", csv_path)
        sys.exit(1)

    log.info("Reading scored data from %s", csv_path)
    df = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    total_rows = len(df)
    log.info("Loaded %s rows", total_rows)

    if args.limit > 0:
        df = df.head(args.limit)
        log.info("Limited to %s rows", len(df))

    records = df.to_dict("records")

    # ── 3. Load existing pages for dedup ────────────────────────────
    existing: dict[str, str] = {}
    if not args.dry_run:
        existing = load_existing_pages(db_id)

    # ── 4. Load checkpoint ─────────────────────────────────────────
    checkpoint = load_checkpoint()
    processed_indices: set[int] = set(checkpoint.get("processed_indices", []))
    if args.resume:
        log.info("Resuming – %s already processed", len(processed_indices))
    else:
        processed_indices = set()
        checkpoint = {"processed_indices": [], "created": 0, "updated": 0, "skipped": 0, "failed": 0, "errors": []}

    created = checkpoint.get("created", 0)
    updated = checkpoint.get("updated", 0)
    skipped = checkpoint.get("skipped", 0)
    failed = checkpoint.get("failed", 0)
    errors: list[str] = list(checkpoint.get("errors", []))

    # ── 5. Process ─────────────────────────────────────────────────
    batch: list[dict] = []
    n = len(records)

    for idx, row in enumerate(records):
        if args.resume and idx in processed_indices:
            continue

        license_number = safe_str(row.get("sfda_license_number"))
        props = build_notion_properties(row)

        page_id = existing.get(license_number) if license_number else None

        batch.append({
            "idx": idx,
            "props": props,
            "page_id": page_id,
            "license_number": license_number,
            "company": safe_str(row.get("company_name_ar")) or safe_str(row.get("company_name_en")),
        })

        if len(batch) < BATCH_SIZE and idx < n - 1:
            continue

        # --- Process batch ---
        for item in batch:
            if args.dry_run:
                action = "UPDATE" if item["page_id"] else "CREATE"
                log.info("[DRY-RUN] %s idx=%s | %s | License=%s",
                         action, item["idx"], item["company"][:40], item["license_number"])
                if item["page_id"]:
                    updated += 1
                else:
                    created += 1
                processed_indices.add(item["idx"])
                continue

            # LIVE mode
            if item["page_id"]:
                result = api_call("PATCH", f"/pages/{item['page_id']}", {"properties": item["props"]})
                if result:
                    updated += 1
                    log.info("UPDATE OK idx=%s | %s | License=%s",
                             item["idx"], item["company"][:40], item["license_number"])
                else:
                    failed += 1
                    errors.append(f"UPDATE_FAIL idx={item['idx']} License={item['license_number']}")
                    log.error("UPDATE FAIL idx=%s | License=%s", item["idx"], item["license_number"])
            else:
                payload = {
                    "parent": {"database_id": db_id},
                    "properties": item["props"],
                }
                result = api_call("POST", "/pages", payload)
                if result:
                    created += 1
                    log.info("CREATE OK idx=%s | %s | License=%s",
                             item["idx"], item["company"][:40], item["license_number"])
                    existing[item["license_number"]] = result["id"]
                else:
                    failed += 1
                    errors.append(f"CREATE_FAIL idx={item['idx']} License={item['license_number']}")
                    log.error("CREATE FAIL idx=%s | License=%s", item["idx"], item["license_number"])

            processed_indices.add(item["idx"])

            # Checkpoint after every record
            save_checkpoint({
                "processed_indices": sorted(processed_indices),
                "created": created,
                "updated": updated,
                "skipped": skipped,
                "failed": failed,
                "errors": errors[-100:],
                "last_updated": datetime.now(timezone.utc).isoformat(),
                "total_rows": total_rows,
                "database_url": db_url,
            })

            # Rate limit delay
            time.sleep(INTER_REQUEST_DELAY)

        batch = []

    # ── 6. Report ──────────────────────────────────────────────────
    log.info("")
    log.info("=" * 60)
    log.info("  UPLOAD COMPLETE")
    log.info("=" * 60)
    log.info("  Database:     %s", db_url)
    log.info("  Rows read:    %s", total_rows)
    log.info("  Created:      %s", created)
    log.info("  Updated:      %s", updated)
    log.info("  Skipped:      %s", skipped)
    log.info("  Failed:       %s", failed)
    log.info("  Checkpoint:   %s", CHECKPOINT_FILE)
    if errors:
        log.info("  Errors (%s total):", len(errors))
        for e in errors[-5:]:
            log.info("    - %s", e)
    log.info("=" * 60)

    # Final checkpoint
    save_checkpoint({
        "processed_indices": sorted(processed_indices),
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "failed": failed,
        "errors": errors[-100:],
        "completed": True,
        "last_updated": datetime.now(timezone.utc).isoformat(),
        "total_rows": total_rows,
        "database_url": db_url,
    })


if __name__ == "__main__":
    main()
