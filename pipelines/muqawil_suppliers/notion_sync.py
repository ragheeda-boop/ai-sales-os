"""
notion_sync.py — Bulk push Muqawil suppliers to Notion DB
==========================================================
DB: 🏭 موردين - هيئة المقاولين
DB ID:    a4daa26b89ca4ef989e4c24f33e5b765
DS ID:    f50e9a00-b62e-4996-b301-7ff4f5d88095
Parent:   📁 Background (33e69eddf301817e973de7c17bc0c0e8)

Usage:
  python notion_sync.py --dry-run            # preview first 5 records, no writes (DEFAULT — safe)
  python notion_sync.py --dry-run --limit 20 # preview first 20 records
  python notion_sync.py --execute            # actual sync (writes to Notion)
  python notion_sync.py --execute --limit 50 # sync first 50 only
  python notion_sync.py --execute --resume   # resume from checkpoint
  python notion_sync.py --reset              # clear checkpoint, start over
  python notion_sync.py --execute --no-dedup # skip pre-flight dedup query (faster but risk dupes)

Behavior:
  • Default = dry-run (no writes) — for execution safety
  • Loads data from output/data_raw.json
  • Dedups by Supplier ID — queries Notion once at startup, builds in-memory set
  • Skips suppliers already in Notion (resume-friendly)
  • Rate-limited at ~3 req/s (Notion API limit)
  • Checkpoint every 100 records — safe to interrupt
  • Logs all errors per supplier (continues on failure)
"""

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    import requests
except ImportError:
    print("ERROR: requests not installed. Run: pip install requests")
    sys.exit(1)

# ── Paths ─────────────────────────────────────────────────────────────────────
BASE_DIR    = Path(__file__).parent
OUTPUT_DIR  = BASE_DIR / "output"
INPUT_FILE  = OUTPUT_DIR / "data_raw.json"
CHECKPOINT  = OUTPUT_DIR / "notion_sync_checkpoint.json"
LOG_FILE    = OUTPUT_DIR / "notion_sync.log"

# Look for .env in main scripts dir first, then locally
ENV_CANDIDATES = [
    BASE_DIR.parent.parent / "scripts" / ".env",
    BASE_DIR / ".env",
]

# ── Notion DB config — resolved from env at runtime (see main) ────────────────
NOTION_DB_ID = ""
NOTION_DS_ID = ""

# Notion API config
NOTION_API_VERSION = "2022-06-28"
RATE_LIMIT_S       = 0.34   # ~3 req/s
MAX_RETRIES        = 5
BATCH_CHECKPOINT   = 100

# Valid region values (must match Notion select options)
VALID_REGIONS = {
    "المنطقة الشرقية", "منطقة الرياض", "منطقة مكة المكرمة",
    "منطقة المدينة المنورة", "منطقة القصيم", "منطقة عسير",
    "منطقة نجران", "منطقة حائل", "منطقة جيزان", "منطقة تبوك",
    "منطقة الجوف", "منطقة الحدود الشمالية", "منطقة الباحه",
}

# Region normalization (handles minor variations from scraper)
REGION_NORMALIZE = {
    "المنطقة الشرقية":   "المنطقة الشرقية",
    "منطقة الشرقية":     "المنطقة الشرقية",
    "منطقة الرياض":      "منطقة الرياض",
    "الرياض":            "منطقة الرياض",
    "منطقة مكة المكرمة": "منطقة مكة المكرمة",
    "مكة المكرمة":       "منطقة مكة المكرمة",
    "منطقة المدينة المنورة": "منطقة المدينة المنورة",
    "المدينة المنورة":   "منطقة المدينة المنورة",
    "منطقة القصيم":      "منطقة القصيم",
    "القصيم":            "منطقة القصيم",
    "منطقة عسير":        "منطقة عسير",
    "عسير":              "منطقة عسير",
    "منطقة نجران":       "منطقة نجران",
    "نجران":             "منطقة نجران",
    "منطقة حائل":        "منطقة حائل",
    "حائل":              "منطقة حائل",
    "منطقة جيزان":       "منطقة جيزان",
    "جيزان":             "منطقة جيزان",
    "جازان":             "منطقة جيزان",
    "منطقة تبوك":        "منطقة تبوك",
    "تبوك":              "منطقة تبوك",
    "منطقة الجوف":       "منطقة الجوف",
    "الجوف":             "منطقة الجوف",
    "منطقة الحدود الشمالية": "منطقة الحدود الشمالية",
    "الحدود الشمالية":   "منطقة الحدود الشمالية",
    "منطقة الباحه":      "منطقة الباحه",
    "منطقة الباحة":      "منطقة الباحه",
    "الباحة":            "منطقة الباحه",
    "الباحه":            "منطقة الباحه",
}


# ── Logging ───────────────────────────────────────────────────────────────────
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger(__name__)


# ── Env loader ────────────────────────────────────────────────────────────────
def load_env() -> dict:
    env: dict[str, str] = {}
    for path in ENV_CANDIDATES:
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                env[k.strip()] = v.strip().strip('"').strip("'")
        log.info(f"Loaded env from: {path}")
        break
    return env


# ── Property builders ─────────────────────────────────────────────────────────
def title(text: str) -> dict:
    return {"title": [{"text": {"content": str(text)[:2000]}}]}


def rich_text(text: str) -> dict:
    if not text:
        return {"rich_text": []}
    return {"rich_text": [{"text": {"content": str(text)[:2000]}}]}


def number(val) -> dict:
    try:
        return {"number": float(val) if val not in (None, "") else None}
    except (ValueError, TypeError):
        return {"number": None}


def select(name: str) -> dict:
    if not name:
        return {"select": None}
    return {"select": {"name": str(name)}}


def email_prop(email: str) -> dict:
    if not email or "@" not in email:
        return {"email": None}
    return {"email": email.strip().lower()}


def url_prop(u: str) -> dict:
    return {"url": u if u else None}


def date_prop(iso: str) -> dict:
    if not iso:
        return {"date": None}
    return {"date": {"start": iso}}


def checkbox(val: bool) -> dict:
    return {"checkbox": bool(val)}


def normalize_region(region_raw: str) -> str:
    if not region_raw:
        return ""
    r = region_raw.strip()
    return REGION_NORMALIZE.get(r, r if r in VALID_REGIONS else "")


def count_pipe_items(s: str) -> int:
    if not s:
        return 0
    return len([x for x in s.split("|") if x.strip()])


def build_properties(rec: dict) -> dict:
    """Build Notion properties dict from one supplier record."""
    company_name = (rec.get("company_name") or "").strip() or "(بدون اسم)"
    sup_id       = str(rec.get("supplier_id") or "").strip()
    activities   = rec.get("activities") or ""
    products     = rec.get("products")   or ""
    region_norm  = normalize_region(rec.get("region", ""))

    props = {
        "اسم المورد":          title(company_name),
        "Supplier ID":         rich_text(sup_id),
        "Email":               email_prop(rec.get("email", "")),
        "City":                rich_text(rec.get("city", "")),
        "Primary Specialist":  rich_text(rec.get("primary_specialist_name", "")),
        "Specialist ID":       rich_text(rec.get("primary_specialist_id", "")),
        "Activities":          rich_text(activities),
        "Activity Count":      number(count_pipe_items(activities)),
        "Products":            rich_text(products),
        "Product Count":       number(count_pipe_items(products)),
        "Company URL":         url_prop(rec.get("company_url", "")),
        "Source":              select("Muqawil Supplier"),
        "Sync State":          select("Synced"),
        "Scraped At":          date_prop(rec.get("scraped_at", "")),
        "Last Synced At":      date_prop(datetime.now(timezone.utc).isoformat()),
        "Apollo Matched":      checkbox(False),
    }
    if region_norm:
        props["Region"] = select(region_norm)

    return props


# ── HTTP request with retry ───────────────────────────────────────────────────
def notion_request(method: str, url: str, headers: dict, payload: dict | None = None) -> dict | None:
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = requests.request(
                method, url,
                headers=headers,
                json=payload,
                timeout=30,
            )
            if resp.status_code in (200, 201):
                return resp.json()
            if resp.status_code == 429:
                wait = 5 * attempt
                log.warning(f"  429 Rate Limit. Sleeping {wait}s...")
                time.sleep(wait)
                continue
            if 500 <= resp.status_code < 600:
                wait = 3 * attempt
                log.warning(f"  HTTP {resp.status_code} server error. Retry in {wait}s...")
                time.sleep(wait)
                continue
            # Other client error — log and stop retrying
            log.error(f"  HTTP {resp.status_code}: {resp.text[:300]}")
            return None
        except requests.RequestException as e:
            log.warning(f"  Network error: {e} (attempt {attempt}/{MAX_RETRIES})")
            time.sleep(3 * attempt)
    return None


# ── Pre-flight dedup ──────────────────────────────────────────────────────────
def fetch_existing_supplier_ids(headers: dict) -> set[str]:
    """Query the Notion DB and collect all existing Supplier IDs to skip."""
    log.info("🔎 Pre-flight: fetching existing Supplier IDs from Notion...")
    seen: set[str] = set()
    url = f"https://api.notion.com/v1/databases/{NOTION_DB_ID}/query"
    payload = {"page_size": 100}
    cursor = None
    pages_fetched = 0

    while True:
        if cursor:
            payload["start_cursor"] = cursor
        elif "start_cursor" in payload:
            del payload["start_cursor"]

        resp = notion_request("POST", url, headers, payload)
        if not resp:
            log.warning("  Failed to fetch existing pages — assuming none.")
            break

        for page in resp.get("results", []):
            sid_prop = page.get("properties", {}).get("Supplier ID", {})
            rt = sid_prop.get("rich_text", [])
            if rt and rt[0].get("plain_text"):
                seen.add(rt[0]["plain_text"].strip())

        pages_fetched += 1
        if not resp.get("has_more"):
            break
        cursor = resp.get("next_cursor")
        time.sleep(RATE_LIMIT_S)
        if pages_fetched % 10 == 0:
            log.info(f"  ... {len(seen):,} existing IDs found so far")

    log.info(f"✅ Pre-flight complete: {len(seen):,} suppliers already in Notion")
    return seen


# ── Checkpoint ────────────────────────────────────────────────────────────────
def load_checkpoint() -> dict:
    if not CHECKPOINT.exists():
        return {"last_index": 0, "synced": 0, "skipped": 0, "failed": 0}
    with open(CHECKPOINT, "r", encoding="utf-8") as f:
        return json.load(f)


def save_checkpoint(state: dict) -> None:
    state["timestamp"] = datetime.now().isoformat()
    with open(CHECKPOINT, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


# ── Main ──────────────────────────────────────────────────────────────────────
def main() -> int:
    p = argparse.ArgumentParser(description="Notion Sync — Muqawil Suppliers")
    p.add_argument("--dry-run", action="store_true", default=True, help="(default) preview only, no writes")
    p.add_argument("--execute", action="store_true", help="actually write to Notion (overrides --dry-run)")
    p.add_argument("--limit",   type=int, help="stop after N records")
    p.add_argument("--resume",  action="store_true", help="resume from checkpoint")
    p.add_argument("--reset",   action="store_true", help="clear checkpoint, start over")
    p.add_argument("--no-dedup", action="store_true", help="skip pre-flight dedup query")
    args = p.parse_args()

    # Default safety: dry_run unless --execute
    is_dry = not args.execute
    mode_str = "DRY-RUN" if is_dry else "EXECUTE"

    # Load env
    env = load_env()

    # Resolve Notion DB IDs from env vars or .env file
    global NOTION_DB_ID, NOTION_DS_ID
    NOTION_DB_ID = os.environ.get("MUQAWIL_SUPPLIERS_NOTION_DB_ID", "") or env.get("MUQAWIL_SUPPLIERS_NOTION_DB_ID", "")
    NOTION_DS_ID = os.environ.get("MUQAWIL_SUPPLIERS_NOTION_DS_ID", "") or env.get("MUQAWIL_SUPPLIERS_NOTION_DS_ID", "")

    if not NOTION_DB_ID:
        log.error("❌ MUQAWIL_SUPPLIERS_NOTION_DB_ID not set in env or .env file.")
        return 1
    if not NOTION_DS_ID:
        log.error("❌ MUQAWIL_SUPPLIERS_NOTION_DS_ID not set in env or .env file.")
        return 1

    log.info("=" * 60)
    log.info(f"🚀 Notion Sync — Muqawil Suppliers — Mode: {mode_str}")
    log.info(f"   Input    : {INPUT_FILE}")
    log.info(f"   Notion DB: {NOTION_DB_ID[:8]}...{NOTION_DB_ID[-4:]}")
    log.info("=" * 60)

    api_key = env.get("NOTION_API_KEY") or os.environ.get("NOTION_API_KEY", "")
    if not api_key:
        log.error("❌ NOTION_API_KEY not found.")
        log.error(f"   Looked in: {[str(p) for p in ENV_CANDIDATES]}")
        return 1

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type":  "application/json",
        "Notion-Version": NOTION_API_VERSION,
    }

    # Load input
    if not INPUT_FILE.exists():
        log.error(f"❌ Input file not found: {INPUT_FILE}")
        log.error("   Run muqawil_suppliers_scraper.py first.")
        return 1

    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        records: list[dict] = json.load(f)
    log.info(f"📄 Loaded {len(records):,} suppliers from {INPUT_FILE.name}")

    if not records:
        log.warning("⚠️  No records to sync.")
        return 0

    # Reset checkpoint if requested
    if args.reset and CHECKPOINT.exists():
        # Overwrite (Windows perms may block unlink on mounted folders)
        with open(CHECKPOINT, "w", encoding="utf-8") as f:
            json.dump({"last_index": 0, "synced": 0, "skipped": 0, "failed": 0}, f)
        log.info("🔄 Checkpoint cleared.")

    # Resume state
    state = load_checkpoint() if args.resume else {"last_index": 0, "synced": 0, "skipped": 0, "failed": 0}
    start_idx = state.get("last_index", 0)
    if start_idx > 0:
        log.info(f"📂 Resuming from index {start_idx} (synced={state['synced']}, skipped={state['skipped']}, failed={state['failed']})")

    # Pre-flight dedup (only in execute mode)
    existing_ids: set[str] = set()
    if not is_dry and not args.no_dedup:
        existing_ids = fetch_existing_supplier_ids(headers)
    elif is_dry:
        log.info("ℹ️  Dry-run: skipping pre-flight dedup query")

    # Apply limit
    end_idx = len(records)
    if args.limit:
        end_idx = min(start_idx + args.limit, len(records))

    log.info(f"📊 Will process records {start_idx} → {end_idx} ({end_idx - start_idx} total)")
    log.info("")

    # Sync loop
    create_url = "https://api.notion.com/v1/pages"
    t0 = time.time()

    try:
        for i in range(start_idx, end_idx):
            rec = records[i]
            sup_id = str(rec.get("supplier_id", "")).strip()
            company_name = (rec.get("company_name") or "")[:50]

            # Skip if already in Notion
            if sup_id and sup_id in existing_ids:
                state["skipped"] += 1
                log.info(f"  [{i+1}/{end_idx}] ⊘ skipped (exists): #{sup_id} {company_name}")
                continue

            # Build properties
            try:
                props = build_properties(rec)
            except Exception as e:
                state["failed"] += 1
                log.error(f"  [{i+1}/{end_idx}] ❌ build error #{sup_id}: {e}")
                continue

            payload = {
                "parent": {"database_id": NOTION_DB_ID},
                "properties": props,
            }

            if is_dry:
                log.info(f"  [{i+1}/{end_idx}] 🔍 [DRY] would create: #{sup_id} {company_name}")
                if i - start_idx < 3:
                    # Show full payload for first 3 records
                    log.info(f"      Region={props.get('Region',{}).get('select',{}).get('name','—')}, "
                             f"Email={props.get('Email',{}).get('email','—')}, "
                             f"City={(rec.get('city') or '')[:30]}, "
                             f"Products={count_pipe_items(rec.get('products',''))}")
                state["synced"] += 1
            else:
                resp = notion_request("POST", create_url, headers, payload)
                if resp and resp.get("id"):
                    state["synced"] += 1
                    log.info(f"  [{i+1}/{end_idx}] ✅ created: #{sup_id} {company_name}")
                    if sup_id:
                        existing_ids.add(sup_id)
                    time.sleep(RATE_LIMIT_S)
                else:
                    state["failed"] += 1
                    log.error(f"  [{i+1}/{end_idx}] ❌ failed: #{sup_id} {company_name}")

            # Periodic checkpoint
            state["last_index"] = i + 1
            if (i + 1) % BATCH_CHECKPOINT == 0:
                save_checkpoint(state)
                elapsed = time.time() - t0
                rate = (i - start_idx + 1) / elapsed if elapsed > 0 else 0
                eta = (end_idx - i - 1) / rate if rate > 0 else 0
                log.info(
                    f"💾 Checkpoint: synced={state['synced']} "
                    f"skipped={state['skipped']} failed={state['failed']} "
                    f"| Rate: {rate:.1f}/s | ETA: {eta/60:.1f}min"
                )

    except KeyboardInterrupt:
        log.info("\n⛔ Interrupted by user — saving checkpoint...")
    finally:
        save_checkpoint(state)

    elapsed = time.time() - t0
    log.info("")
    log.info("=" * 60)
    log.info(f"🏁 Sync complete in {elapsed/60:.1f}min")
    log.info(f"   Synced  : {state['synced']:,}")
    log.info(f"   Skipped : {state['skipped']:,} (already in Notion)")
    log.info(f"   Failed  : {state['failed']:,}")
    if is_dry:
        log.info("")
        log.info("   ℹ️  DRY-RUN — no records written to Notion.")
        log.info("       Run with --execute to actually sync.")
    log.info("=" * 60)

    return 0 if state["failed"] == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
