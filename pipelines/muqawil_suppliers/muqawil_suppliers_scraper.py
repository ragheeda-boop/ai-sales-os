"""
muqawil_suppliers_scraper.py  v1.0
===================================
Production-ready async scraper for muqawil.org/ar/suppliers
يستخرج بيانات جميع الموردين من منصة مقاول السعودية

Architecture (mirrors muqawil_scraper.py v2.0):
    - aiohttp  → HTTP requests (async)
    - BeautifulSoup → HTML parsing
    - Server-Side Rendered (Laravel Livewire) → no JS execution needed

Differences from contractor scraper:
    • URL base = /ar/suppliers (instead of /ar/contractors)
    • Detail URL = /ar/suppliers/{id}  (NO trailing /143 like contractors)
    • Simpler card model — no rating, no classification grade, no membership counts
    • Activities + Products are list sections (not info-box pairs)
    • Listing card exposes a primary "specialist" product ID

Fields extracted:
    Listing : supplier_id, company_name, primary_specialist_id,
              primary_specialist_name, email, company_url
    Detail  : email (override), city, region, activities[], products[]

Features:
    ✓ Iterates all pages (~930 pages × 10 suppliers = ~9,300 records)
    ✓ Scrapes detail page for each supplier
    ✓ Saves to Excel (.xlsx) + CSV
    ✓ Checkpoint/resume from last page
    ✓ Deduplication by supplier_id
    ✓ Cloudflare email decoding
    ✓ Retry with exponential backoff
    ✓ Graceful Ctrl+C shutdown

Usage:
    python muqawil_suppliers_scraper.py                 # Full run (all pages)
    python muqawil_suppliers_scraper.py --test 1        # Test first 1 page (10 suppliers)
    python muqawil_suppliers_scraper.py --limit 5       # Stop after N suppliers
    python muqawil_suppliers_scraper.py --resume        # Resume from checkpoint

Requirements:
    pip install aiohttp beautifulsoup4 lxml openpyxl pandas
"""

import argparse
import asyncio
import json
import logging
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import aiohttp
import pandas as pd
from bs4 import BeautifulSoup

# ─────────────────────────────────────────────────────────────────────────────
# CONFIGURATION
# ─────────────────────────────────────────────────────────────────────────────

BASE_URL = "https://muqawil.org/ar/suppliers"

OUTPUT_DIR      = Path(__file__).parent / "output"
CHECKPOINT_FILE = OUTPUT_DIR / "checkpoint.json"
ERRORS_LOG_FILE = OUTPUT_DIR / "errors.log"
DATA_JSON_FILE  = OUTPUT_DIR / "data_raw.json"
OUTPUT_CSV      = OUTPUT_DIR / "muqawil_suppliers.csv"
OUTPUT_EXCEL    = OUTPUT_DIR / "muqawil_suppliers.xlsx"

# Performance / behaviour
CONCURRENCY         = 3
REQUEST_TIMEOUT_S   = 30
RETRY_ATTEMPTS      = 3
RETRY_DELAY_S       = 3
DELAY_BETWEEN_PAGES = 0.5
PROGRESS_EVERY      = 25
BATCH_SAVE_EVERY    = 5

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ar-SA,ar;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
}

# ─────────────────────────────────────────────────────────────────────────────
# LOGGING
# ─────────────────────────────────────────────────────────────────────────────

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(ERRORS_LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# CHECKPOINT
# ─────────────────────────────────────────────────────────────────────────────

def load_checkpoint() -> dict:
    if CHECKPOINT_FILE.exists():
        with open(CHECKPOINT_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        logger.info(
            f"📂 Checkpoint loaded: page {data.get('last_page', 1)}, "
            f"{data.get('total_scraped', 0)} suppliers collected"
        )
        return data
    return {"last_page": 1, "total_scraped": 0, "seen_ids": []}


def save_checkpoint(last_page: int, total_scraped: int, seen_ids: list) -> None:
    with open(CHECKPOINT_FILE, "w", encoding="utf-8") as f:
        json.dump(
            {
                "last_page": last_page,
                "total_scraped": total_scraped,
                "seen_ids": seen_ids,
                "timestamp": datetime.now().isoformat(),
            },
            f, ensure_ascii=False, indent=2,
        )


# ─────────────────────────────────────────────────────────────────────────────
# DATA PERSISTENCE
# ─────────────────────────────────────────────────────────────────────────────

def append_records(records: list[dict]) -> None:
    existing: list = []
    if DATA_JSON_FILE.exists():
        with open(DATA_JSON_FILE, "r", encoding="utf-8") as f:
            try:
                existing = json.load(f)
            except json.JSONDecodeError:
                existing = []
    existing.extend(records)
    with open(DATA_JSON_FILE, "w", encoding="utf-8") as f:
        json.dump(existing, f, ensure_ascii=False, indent=2)


def export_outputs(records: list[dict]) -> None:
    if not records:
        logger.warning("⚠️  No records to export.")
        return

    df = pd.DataFrame(records)

    order = [
        "supplier_id", "company_name",
        "email", "city", "region",
        "primary_specialist_id", "primary_specialist_name",
        "activities", "products",
        "company_url", "scraped_at",
    ]
    cols = [c for c in order if c in df.columns]
    rest = [c for c in df.columns if c not in cols]
    df = df[cols + rest]

    df.to_csv(OUTPUT_CSV, index=False, encoding="utf-8-sig")
    logger.info(f"✅ CSV  → {OUTPUT_CSV}  ({len(df):,} rows)")

    with pd.ExcelWriter(OUTPUT_EXCEL, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Suppliers")
        ws = writer.sheets["Suppliers"]
        for col in ws.columns:
            max_len = max(
                (len(str(c.value or "")) for c in col), default=10
            )
            ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 55)
    logger.info(f"✅ Excel→ {OUTPUT_EXCEL}  ({len(df):,} rows)")


# ─────────────────────────────────────────────────────────────────────────────
# HTTP FETCHER
# ─────────────────────────────────────────────────────────────────────────────

async def fetch_html(
    session: aiohttp.ClientSession,
    url: str,
    label: str = "",
) -> Optional[str]:
    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            async with session.get(
                url,
                headers=HEADERS,
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_S),
                ssl=False,
            ) as resp:
                if resp.status == 200:
                    return await resp.text(encoding="utf-8", errors="replace")
                elif resp.status == 429:
                    wait = 30 * attempt
                    logger.warning(f"  429 Rate Limit on {label}. Sleeping {wait}s...")
                    await asyncio.sleep(wait)
                else:
                    logger.warning(f"  HTTP {resp.status} on {label} (attempt {attempt})")
        except asyncio.TimeoutError:
            logger.warning(f"  Timeout on {label} (attempt {attempt}/{RETRY_ATTEMPTS})")
        except aiohttp.ClientError as e:
            logger.warning(f"  Network error on {label}: {e} (attempt {attempt})")
        except Exception as e:
            logger.warning(f"  Unexpected error on {label}: {e} (attempt {attempt})")

        if attempt < RETRY_ATTEMPTS:
            await asyncio.sleep(RETRY_DELAY_S * (2 ** (attempt - 1)))

    logger.error(f"❌ Failed to fetch {label} after {RETRY_ATTEMPTS} attempts")
    return None


# ─────────────────────────────────────────────────────────────────────────────
# PARSING HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def clean(text: Optional[str]) -> str:
    if not text:
        return ""
    return " ".join(str(text).split()).strip()


def decode_cloudflare_email(encoded: str) -> str:
    """Decode Cloudflare email protection XOR cipher."""
    try:
        r = int(encoded[:2], 16)
        return "".join(chr(int(encoded[i:i+2], 16) ^ r) for i in range(2, len(encoded), 2))
    except Exception:
        return ""


def extract_emails_from_html(html_or_soup) -> str:
    """Extract emails — handles Cloudflare protection + plain mailto + regex fallback."""
    if isinstance(html_or_soup, str):
        soup = BeautifulSoup(html_or_soup, "lxml")
    else:
        soup = html_or_soup
    emails: list[str] = []

    # 1. Cloudflare-protected
    for el in soup.select("[data-cfemail]"):
        encoded = el.get("data-cfemail", "")
        if encoded:
            decoded = decode_cloudflare_email(encoded)
            if "@" in decoded:
                emails.append(decoded)

    # 2. mailto: links
    if not emails:
        for a in soup.select('a[href^="mailto:"], a[href^="mail:"]'):
            email = a.get("href", "").replace("mailto:", "").replace("mail:", "").strip()
            if "@" in email and email not in emails:
                emails.append(email)

    # 3. Visible-text regex
    if not emails:
        text = soup.get_text() if hasattr(soup, "get_text") else ""
        found = re.findall(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}", text)
        emails.extend(e for e in found if e not in emails)

    return " | ".join(dict.fromkeys(emails))


def parse_total_pages(soup: BeautifulSoup) -> int:
    """Extract maximum page number from pagination."""
    max_page = 1
    for a in soup.select("ul.pagination a, .pagination a, nav a"):
        href = a.get("href", "")
        m = re.search(r"page=(\d+)", href)
        if m:
            max_page = max(max_page, int(m.group(1)))
        txt = clean(a.get_text())
        if txt.isdigit():
            max_page = max(max_page, int(txt))
    return max_page if max_page > 1 else 930  # known fallback


def parse_listing_page(html: str, page_num: int) -> list[dict]:
    """
    Parse all supplier cards from a listing page.
    Returns list of basic dicts.
    """
    soup = BeautifulSoup(html, "lxml")
    suppliers = []

    # Supplier cards: <div class="section-card has-action">
    cards = soup.select("div.section-card.has-action")

    for card in cards:
        # Skip if this is the search form (no /suppliers/ID link)
        link = card.select_one('a[href*="/suppliers/"]')
        if not link:
            continue
        href = link.get("href", "")
        m = re.search(r"/suppliers/(\d+)", href)
        if not m:
            continue
        supplier_id = m.group(1)

        # Company name
        name_tag = card.select_one("h2.card-title, h3.card-title, .card-title")
        company_name = clean(name_tag.get_text()) if name_tag else ""

        # Info boxes — listing card shows: primary specialist + email
        primary_specialist_id = ""
        primary_specialist_name = ""
        for box in card.select(".info-box"):
            icon = box.select_one(".info-icon span")
            icon_class = " ".join(icon.get("class", [])) if icon else ""
            name_el  = box.select_one(".info-name")
            value_el = box.select_one(".info-value")
            if not (name_el and value_el):
                continue
            n = clean(name_el.get_text())
            v = clean(value_el.get_text())
            if "specialist" in icon_class:
                # info-name is the activity NAME, info-value is the activity ID
                primary_specialist_name = n
                primary_specialist_id   = v

        # Email (Cloudflare-protected on listing card)
        email = extract_emails_from_html(card)

        suppliers.append({
            "supplier_id":             supplier_id,
            "company_name":            company_name,
            "primary_specialist_id":   primary_specialist_id,
            "primary_specialist_name": primary_specialist_name,
            "email":                   email,
            "company_url":             href,
            "listing_page":            page_num,
        })

    return suppliers


def parse_detail_page(html: str) -> dict:
    """
    Parse extra fields from supplier detail page.
    Provides: email (override), city, region, activities[], products[]
    """
    soup = BeautifulSoup(html, "lxml")

    # info-box key/value pairs (city, region, email)
    info: dict[str, str] = {}
    for box in soup.select(".info-box"):
        name_el  = box.select_one(".info-name")
        value_el = box.select_one(".info-value")
        if name_el and value_el:
            k = clean(name_el.get_text())
            v = clean(value_el.get_text())
            if k:
                info[k] = v

    # Email — decode Cloudflare from anywhere on the page
    email = extract_emails_from_html(soup)

    # Activities + Products — find h3 sections then collect following <li> items
    # Note: structure on detail page nests products UNDER each activity,
    # but the dedicated "المنتجات" h3 also lists products explicitly.
    def _collect_list_after_header(header_text: str) -> list[str]:
        items: list[str] = []
        for h in soup.find_all(["h3", "h2", "h4"]):
            if header_text in clean(h.get_text()):
                # Find next ul/ol within reasonable distance
                nxt = h.find_next(["ul", "ol"])
                if nxt:
                    for li in nxt.select("li"):
                        t = clean(li.get_text())
                        if t and t not in items:
                            items.append(t)
                break
        return items

    activities = _collect_list_after_header("الأنشطة")
    products   = _collect_list_after_header("المنتجات")

    return {
        "email":      email or info.get("البريد الإلكترونى", "") or info.get("البريد الإلكتروني", ""),
        "city":       info.get("المدينة", ""),
        "region":     info.get("المنطقه", "") or info.get("المنطقة", ""),
        "activities": " | ".join(activities) if activities else "",
        "products":   " | ".join(products)   if products   else "",
        "detail_info_raw": json.dumps(info, ensure_ascii=False) if info else "",
    }


# ─────────────────────────────────────────────────────────────────────────────
# MAIN SCRAPER
# ─────────────────────────────────────────────────────────────────────────────

async def run(
    start_page: int = 1,
    max_pages: Optional[int] = None,
    resume: bool = False,
    limit_records: Optional[int] = None,
) -> None:
    cp = load_checkpoint() if resume else {"last_page": start_page, "total_scraped": 0, "seen_ids": []}
    current_page  = cp["last_page"]
    total_scraped = cp["total_scraped"]
    seen_ids: set = set(cp.get("seen_ids", []))

    batch:  list[dict] = []
    errors: int = 0
    t_start = time.time()

    logger.info("=" * 60)
    logger.info("🚀  Muqawil.org Suppliers Scraper — v1.0")
    logger.info(f"   Start page    : {current_page}")
    logger.info(f"   Max pages     : {max_pages or 'ALL'}")
    logger.info(f"   Limit records : {limit_records or 'NONE'}")
    logger.info(f"   Resume        : {resume}")
    logger.info(f"   Known IDs     : {len(seen_ids):,}")
    logger.info(f"   Output dir    : {OUTPUT_DIR.resolve()}")
    logger.info("=" * 60)

    connector = aiohttp.TCPConnector(
        limit=CONCURRENCY + 2,
        limit_per_host=CONCURRENCY,
        ssl=False,
    )

    async with aiohttp.ClientSession(connector=connector) as session:

        logger.info("📄 Fetching first page to detect total pages...")
        first_html = await fetch_html(session, BASE_URL, "page 1")
        if not first_html:
            logger.error("❌ Could not fetch first page.")
            return

        first_soup = BeautifulSoup(first_html, "lxml")
        total_pages = parse_total_pages(first_soup)
        if max_pages:
            end_page = min(total_pages, current_page + max_pages - 1)
        else:
            end_page = total_pages

        logger.info(f"📊 Total pages detected: {total_pages:,}")
        logger.info(f"📊 Will scrape pages {current_page} → {end_page}")

        try:
            for page_num in range(current_page, end_page + 1):

                if page_num == current_page and first_html:
                    html = first_html
                    first_html = None
                else:
                    await asyncio.sleep(DELAY_BETWEEN_PAGES)
                    url = f"{BASE_URL}?page={page_num}"
                    html = await fetch_html(session, url, f"page {page_num}")

                if not html:
                    logger.error(f"❌ Skipping page {page_num} (fetch failed)")
                    errors += 1
                    continue

                suppliers = parse_listing_page(html, page_num)
                page_new   = 0
                page_dupes = 0

                for supplier in suppliers:
                    sid = supplier.get("supplier_id", "")

                    if sid and sid in seen_ids:
                        page_dupes += 1
                        continue
                    if sid:
                        seen_ids.add(sid)

                    # Fetch detail page
                    detail_url = supplier.get("company_url", "")
                    if detail_url:
                        detail_html = await fetch_html(
                            session, detail_url,
                            f"detail:{supplier.get('company_name','')[:25]}"
                        )
                        if detail_html:
                            extra = parse_detail_page(detail_html)
                            supplier = {**supplier, **{k: v for k, v in extra.items() if v}}

                    supplier["scraped_at"] = datetime.now().isoformat()
                    batch.append(supplier)
                    page_new += 1
                    total_scraped += 1

                    # Hard limit check
                    if limit_records and total_scraped >= limit_records:
                        logger.info(f"🎯 Hit record limit ({limit_records}) — stopping.")
                        if batch:
                            append_records(batch)
                            batch.clear()
                        save_checkpoint(page_num, total_scraped, list(seen_ids))
                        # Jump to export
                        break

                if limit_records and total_scraped >= limit_records:
                    break

                if len(batch) > 0 and (page_num % BATCH_SAVE_EVERY == 0 or page_num == end_page):
                    append_records(batch)
                    batch.clear()

                if page_num % 5 == 0:
                    save_checkpoint(page_num + 1, total_scraped, list(seen_ids))

                if page_num % PROGRESS_EVERY == 0 or page_num == end_page:
                    elapsed   = time.time() - t_start
                    rate_hr   = (total_scraped / elapsed * 3600) if elapsed > 0 else 0
                    pages_done = page_num - current_page + 1
                    pages_left = end_page - page_num
                    eta_s      = (elapsed / pages_done * pages_left) if pages_done > 0 else 0
                    logger.info(
                        f"📈 Page {page_num:,}/{end_page:,} | "
                        f"Suppliers: {total_scraped:,} | "
                        f"+{page_new} (⊘{page_dupes}) | "
                        f"Errors: {errors} | "
                        f"Rate: {rate_hr:,.0f}/hr | "
                        f"ETA: {eta_s/3600:.1f}h"
                    )
                else:
                    logger.info(
                        f"  Page {page_num}/{end_page}: +{page_new} "
                        f"(⊘{page_dupes}) | total={total_scraped:,}"
                    )

        except KeyboardInterrupt:
            logger.info("\n⛔ Interrupted by user — saving progress...")
        finally:
            if batch:
                append_records(batch)
            save_checkpoint(page_num + 1 if 'page_num' in locals() else current_page,
                            total_scraped, list(seen_ids))

    # Final export
    elapsed_total = time.time() - t_start
    logger.info(f"\n🏁 Scraping done: {total_scraped:,} suppliers in {elapsed_total/3600:.2f}h")
    logger.info("📊 Generating Excel and CSV...")

    all_records: list[dict] = []
    if DATA_JSON_FILE.exists():
        with open(DATA_JSON_FILE, "r", encoding="utf-8") as f:
            try:
                all_records = json.load(f)
            except json.JSONDecodeError:
                logger.error("Could not read raw JSON for export.")

    export_outputs(all_records)
    logger.info(f"📁 All files in: {OUTPUT_DIR.resolve()}")


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Muqawil.org Suppliers Scraper v1.0",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python muqawil_suppliers_scraper.py                  # Scrape ALL suppliers
  python muqawil_suppliers_scraper.py --test 1         # Test first 1 page (10 records)
  python muqawil_suppliers_scraper.py --limit 5        # Stop after 5 suppliers
  python muqawil_suppliers_scraper.py --resume         # Resume from checkpoint
  python muqawil_suppliers_scraper.py --start-page 100 # Start from page 100
        """,
    )
    p.add_argument("--test",       type=int, metavar="N", help="Scrape only first N pages")
    p.add_argument("--limit",      type=int, metavar="N", help="Stop after N suppliers")
    p.add_argument("--resume",     action="store_true",   help="Resume from checkpoint")
    p.add_argument("--start-page", type=int, default=1,   help="Start page (default: 1)")
    return p.parse_args()


if __name__ == "__main__":
    args = parse_args()

    start = args.start_page
    if args.resume:
        cp    = load_checkpoint()
        start = cp.get("last_page", 1)

    asyncio.run(
        run(
            start_page=start,
            max_pages=args.test,
            resume=args.resume,
            limit_records=args.limit,
        )
    )
