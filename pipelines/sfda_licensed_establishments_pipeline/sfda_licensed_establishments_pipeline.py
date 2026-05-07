"""
sfda_licensed_establishments_pipeline.py
====================================================================
Scrape SFDA licensed establishments, merge listing + detail API data, clean,
deduplicate, score, and export raw/clean/scored outputs.

Usage:
    python sfda_licensed_establishments_pipeline.py --max-pages 3
    python sfda_licensed_establishments_pipeline.py --resume
    python sfda_licensed_establishments_pipeline.py
    python sfda_licensed_establishments_pipeline.py --retry-failed

Outputs:
    output/data_raw.json
    output/data_clean.json
    output/data_scored.json
    output/sfda_licensed_establishments_raw.csv/.xlsx
    output/sfda_licensed_establishments_clean.csv/.xlsx
    output/sfda_licensed_establishments_scored.csv/.xlsx
    output/dedup_report.json
    output/quality_report.json
    output/checkpoint.json
    output/failed_pages.json
    output/errors.log
    output/final/sfda_licensed_establishments_final_raw.json
    output/final/sfda_licensed_establishments_final_clean.json
    output/final/sfda_licensed_establishments_final_scored.json
    output/final/sfda_licensed_establishments_final_raw.csv/.xlsx
    output/final/sfda_licensed_establishments_final_clean.csv/.xlsx
    output/final/sfda_licensed_establishments_final_scored.csv/.xlsx
    output/final/sfda_licensed_establishments_final_quality_report.json
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import pandas as pd
import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

BASE_URL = "https://www.sfda.gov.sa"
API_BASE_URL = "http://www.sfda.gov.sa"
LIST_ENDPOINT = f"{API_BASE_URL}/GetEstablishments.php"
DETAIL_ENDPOINTS = {
    "authorized_representative_factory": f"{API_BASE_URL}/GetEstablishmentMDMainfactory.php",
    "licensed_lab": f"{API_BASE_URL}/GetLicensedEstablishmentsLab.php",
    "certification_body": f"{API_BASE_URL}/GetLicensedEstablishmentsCB.php",
    "consultancy_office": f"{API_BASE_URL}/GetLicensedEstablishmentsCO.php",
}

PIPELINE_DIR = Path(__file__).parent
OUTPUT_DIR = PIPELINE_DIR / "output"
FINAL_DIR = OUTPUT_DIR / "final"
RAW_JSON = OUTPUT_DIR / "data_raw.json"
CLEAN_JSON = OUTPUT_DIR / "data_clean.json"
SCORED_JSON = OUTPUT_DIR / "data_scored.json"
DEDUP_REPORT = OUTPUT_DIR / "dedup_report.json"
QUALITY_REPORT = OUTPUT_DIR / "quality_report.json"
CHECKPOINT_FILE = OUTPUT_DIR / "checkpoint.json"
FAILED_PAGES_FILE = OUTPUT_DIR / "failed_pages.json"
ERRORS_LOG = OUTPUT_DIR / "errors.log"

REQUEST_TIMEOUT_S = 20
RETRY_ATTEMPTS = 3
DETAIL_RETRY_ATTEMPTS = 1
RETRY_DELAY_S = 1
DELAY_BETWEEN_REQUESTS = 0.15
EXPORT_PREFIX = "sfda_licensed_establishments"

# Parallel mode settings
PARALLEL_CONCURRENCY = 5
PARALLEL_MIN_SLEEP = 0.2
PARALLEL_MAX_SLEEP = 0.5

TIER1_CITIES = {"riyadh", "jeddah", "mecca", "makkah", "dammam", "khobar", "الرياض", "جدة", "مكة المكرمة", "الدمام", "الخبر"}
HIGH_VALUE_SECTORS = {"medicaldevices", "medical devices", "food", "drug", "cosmetic"}
HIGH_VALUE_LICENSE_TYPES = {
    "manufacturer",
    "cosmeticmanufacturerlicense",
    "importerdistributor",
    "authorizedrepresentative",
    "warehouse",
    "fullwarehouse",
    "spacewarehouse",
}
SHARED_EMAIL_DOMAINS = {"gmail.com", "hotmail.com", "outlook.com", "yahoo.com", "live.com", "icloud.com"}

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
FINAL_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(ERRORS_LOG, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger(__name__)


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).replace("\u00a0", " ")
    text = re.sub(r"[\u0610-\u061A\u064B-\u065F\u0670]", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def normalize_email(value: Any) -> str:
    email = clean_text(value).lower()
    return email if re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email) else ""


def normalize_phone(country_code: Any, phone: Any) -> str:
    raw = re.sub(r"[^0-9+]", "", clean_text(phone))
    code = re.sub(r"[^0-9]", "", clean_text(country_code))
    if not raw:
        return ""
    if raw.startswith("00"):
        raw = "+" + raw[2:]
    if raw.startswith("+966"):
        return raw
    if raw.startswith("966") and len(raw) >= 12:
        return "+" + raw
    if raw.startswith("0") and len(raw) >= 9:
        return "+966" + raw.lstrip("0")
    if code == "966" and len(raw) >= 8:
        return "+966" + raw.lstrip("0")
    if len(raw) >= 8:
        return raw
    return ""


def normalize_date(value: Any) -> str:
    text = clean_text(value)
    if not text:
        return ""
    return text[:10]


def email_domain(email: str) -> str:
    return email.split("@", 1)[1].lower() if "@" in email else ""


def request_json(
    session: requests.Session,
    url: str,
    params: dict[str, Any] | None = None,
    attempts: int = RETRY_ATTEMPTS,
    silent: bool = False,
) -> dict[str, Any] | None:
    for attempt in range(1, attempts + 1):
        try:
            response = session.get(url, params=params, timeout=REQUEST_TIMEOUT_S, verify=False)
            if response.status_code == 200:
                return response.json()
            if not silent:
                log.warning("HTTP %s for %s params=%s attempt=%s", response.status_code, url, params, attempt)
        except (requests.RequestException, ValueError) as exc:
            if not silent:
                log.warning("Request failed for %s params=%s attempt=%s error=%s", url, params, attempt, exc)
        if attempt < attempts:
            # Exponential backoff with jitter: 1s, 2s, 4s + random jitter
            backoff = RETRY_DELAY_S * (2 ** (attempt - 1))
            jitter = random.uniform(0.8, 1.2)
            time.sleep(backoff * jitter)
    return None


def new_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/122 Safari/537.36",
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Accept-Language": "ar-SA,ar;q=0.9,en-US;q=0.8,en;q=0.7",
            "Referer": "https://www.sfda.gov.sa/ar/licensed-establishments-list",
            "X-Requested-With": "XMLHttpRequest",
            "Connection": "close",
        }
    )
    return session


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return default


def write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def save_checkpoint(page: int, total_scraped: int, page_count: int, row_count: int, processed_pages: list[int] | None = None) -> None:
    data = load_json(CHECKPOINT_FILE, {})
    data.update({
        "last_page": page,
        "total_scraped": total_scraped,
        "page_count": page_count,
        "row_count": row_count,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })
    if processed_pages is not None:
        data["processed_pages"] = sorted(set(processed_pages))
    write_json(CHECKPOINT_FILE, data)


def load_processed_pages() -> set[int]:
    data = load_json(CHECKPOINT_FILE, {})
    return set(data.get("processed_pages") or [])


def save_failed_pages(failed: list[int]) -> None:
    write_json(
        FAILED_PAGES_FILE,
        {
            "failed_pages": failed,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
    )


def load_failed_pages() -> list[int]:
    data = load_json(FAILED_PAGES_FILE, {"failed_pages": []})
    return data.get("failed_pages") or []


def fetch_listing_page(session: requests.Session, page: int, silent: bool = False) -> dict[str, Any]:
    params = {"page": page}
    payload = request_json(session, LIST_ENDPOINT, params=params, silent=silent)
    data = (payload or {}).get("data") or {}
    results = data.get("results") or []
    return {
        "results": results,
        "current_page": int(data.get("currentPage") or page),
        "page_count": int(data.get("pageCount") or 0),
        "page_size": int(data.get("pageSize") or len(results) or 0),
        "row_count": int(data.get("rowCount") or 0),
    }


def detail_requests_for(record: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    license_type = clean_text(record.get("licenseType"))
    license_type_num = clean_text(record.get("licenseTypeNum"))
    license_number = clean_text(record.get("licenseNumber"))
    if not license_number:
        return []

    requests_to_make: list[tuple[str, str, dict[str, Any]]] = []
    if license_type == "AuthorizedRepresentative":
        requests_to_make.append(("authorized_representative_factory", DETAIL_ENDPOINTS["authorized_representative_factory"], {"licenseNumber": license_number}))
    if license_type_num in {"13", "14"}:
        requests_to_make.append(("licensed_lab", DETAIL_ENDPOINTS["licensed_lab"], {"search": license_number}))
    elif license_type == "Certification":
        requests_to_make.append(("certification_body", DETAIL_ENDPOINTS["certification_body"], {"search": license_number}))
    elif license_type == "Consultancy":
        requests_to_make.append(("consultancy_office", DETAIL_ENDPOINTS["consultancy_office"], {"search": license_number}))
    return requests_to_make


def fetch_details(session: requests.Session, listing_record: dict[str, Any]) -> dict[str, Any]:
    details: dict[str, Any] = {"detail_sources": [], "detail_records": {}}
    for source, endpoint, params in detail_requests_for(listing_record):
        payload = request_json(session, endpoint, params=params, attempts=DETAIL_RETRY_ATTEMPTS)
        result = (((payload or {}).get("data") or {}).get("results") or [])
        details["detail_sources"].append({"source": source, "url": f"{endpoint}?{urlencode(params)}"})
        details["detail_records"][source] = result[0] if result else {}
        time.sleep(DELAY_BETWEEN_REQUESTS)
    return details


def scrape_page(session: requests.Session, page: int, listings_only: bool = False) -> dict[str, Any]:
    """Scrape a single page. Returns dict with page, results, page_count, row_count, records, added_count."""
    page_data = fetch_listing_page(session, page, silent=True)
    page_results = page_data["results"]
    page_count = page_data["page_count"] or 0
    row_count = page_data["row_count"] or 0
    if not page_results:
        return {
            "page": page, "results": [], "page_count": page_count, "row_count": row_count,
            "records": [], "added_count": 0, "failed": True,
        }
    records = []
    for index, listing in enumerate(page_results, 1):
        details = {} if listings_only else fetch_details(session, listing)
        records.append({
            "listing": listing,
            "details": details,
            "listing_page": page,
            "listing_index": index,
            "source_url": "https://www.sfda.gov.sa/ar/licensed-establishments-list",
            "scraped_at": datetime.now(timezone.utc).isoformat(),
        })
        time.sleep(random.uniform(PARALLEL_MIN_SLEEP, PARALLEL_MAX_SLEEP))
    return {
        "page": page, "results": page_results, "page_count": page_count,
        "row_count": row_count, "records": records, "added_count": len(records), "failed": False,
    }


def finalize_outputs() -> None:
    """Final dedup, clean, score, quality_report, and export."""
    raw_records = load_json(RAW_JSON, [])
    if not raw_records:
        log.error("No raw records to finalize.")
        return
    log.info("Finalizing outputs: %s raw records", len(raw_records))
    unique, scored = process_outputs(raw_records)
    log.info("Finalize done: clean=%s scored=%s", len(unique), len(scored))
    log.info("Priority counts: %s", {p: sum(1 for r in scored if r.get("priority") == p)
              for p in ["P1 - High", "P2 - Medium", "P3 - Low", "P4 - Monitor"]})
    log.info("Ready for outreach: %s", sum(1 for r in scored if r.get("ready_for_outreach")))


def scrape_parallel(args: argparse.Namespace) -> list[dict[str, Any]]:
    """Parallel scraping mode using ThreadPoolExecutor. Simple and fast."""
    existing = load_json(RAW_JSON, []) if args.resume else []
    checkpoint = load_json(CHECKPOINT_FILE, {}) if args.resume else {}
    processed_pages = load_processed_pages()
    start_page = args.start_page or int(checkpoint.get("last_page", 0) or 0) + 1
    if not args.resume and not args.start_page:
        start_page = 1
    page_count = int(checkpoint.get("page_count") or 0)
    row_count = int(checkpoint.get("row_count") or 0)
    records = list(existing)
    scraped_this_run = 0
    failed_this_run = []
    
    # Metrics
    concurrency = min(args.concurrency or PARALLEL_CONCURRENCY, 8)
    successful_pages = 0
    total_attempts = 0
    start_time = time.time()
    last_summary_time = start_time
    last_summary_page = start_page
    autosave_counter = 0
    
    log.info("Parallel scrape start: start_page=%s concurrency=%s listings_only=%s resume=%s",
             start_page, concurrency, args.listings_only, args.resume)
    
    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        page = start_page
        futures = {}
        # Submit initial batch
        for _ in range(concurrency * 2):
            if args.max_pages and page >= start_page + args.max_pages:
                break
            if args.limit and scraped_this_run >= args.limit:
                break
            if page in processed_pages:
                page += 1
                continue
            session = new_session()
            future = executor.submit(scrape_page, session, page, args.listings_only)
            futures[future] = page
            page += 1
        
        while futures:
            try:
                done = [f for f in as_completed(futures, timeout=600)]
            except TimeoutError:
                done = [f for f in futures if f.done()]
                if not done:
                    time.sleep(10)
                    continue
            
            for future in done:
                p = futures.pop(future)
                total_attempts += 1
                try:
                    result = future.result()
                except Exception:
                    failed_this_run.append(p)
                    result = None
                
                if not result or result.get("failed"):
                    if result and result.get("page_count") and p >= result["page_count"]:
                        log.info("Reached end of data at page %s/%s; stopping.", p, result["page_count"])
                        futures.clear()
                        break
                    failed_this_run.append(p)
                else:
                    page_count = result["page_count"] or page_count
                    row_count = result["row_count"] or row_count
                    records.extend(result["records"])
                    scraped_this_run += result["added_count"]
                    successful_pages += 1
                    autosave_counter += 1
                    processed_pages.add(p)
                
                # Autosave every 25 successful pages
                if autosave_counter >= 25:
                    write_json(RAW_JSON, records)
                    save_checkpoint(p, len(records), page_count, row_count, list(processed_pages))
                    save_failed_pages(failed_this_run)
                    autosave_counter = 0
                
                # Summary every 25 pages
                if successful_pages - (last_summary_page - start_page) >= 25:
                    current_time = time.time()
                    elapsed = current_time - last_summary_time
                    pages_per_min = 25 / (elapsed / 60) if elapsed > 0 else 0
                    total_elapsed = (current_time - start_time) / 60
                    total_pages_per_min = successful_pages / total_elapsed if total_elapsed > 0 else 0
                    success_rate = (successful_pages / total_attempts * 100) if total_attempts > 0 else 0
                    remaining_pages = (page_count - page) if page_count else 0
                    eta_min = remaining_pages / total_pages_per_min if total_pages_per_min > 0 else 0
                    failed_count = len(set(failed_this_run))
                    log.info("[METRICS] pages/min=%.1f total_p/m=%.1f success=%.0f%% failed=%s eta=%.0fmin",
                             pages_per_min, total_pages_per_min, success_rate, failed_count, eta_min)
                    last_summary_time = current_time
                    last_summary_page = start_page + successful_pages
                
                # Submit new page if available
                if not (args.max_pages and page >= start_page + args.max_pages) and not (args.limit and scraped_this_run >= args.limit):
                    skip_count = 0
                    while page in processed_pages or page in set(futures.values()):
                        page += 1
                        skip_count += 1
                        if skip_count > 100:
                            break
                    if page not in processed_pages and page not in set(futures.values()):
                        session = new_session()
                        future_new = executor.submit(scrape_page, session, page, args.listings_only)
                        futures[future_new] = page
                        page += 1
            
            if args.max_pages and page >= start_page + args.max_pages:
                break
            if args.limit and scraped_this_run >= args.limit:
                break
    
    # Final save
    write_json(RAW_JSON, records)
    save_checkpoint(page, len(records), page_count, row_count, list(processed_pages))
    save_failed_pages(failed_this_run)
    
    # Final metrics
    total_elapsed = (time.time() - start_time) / 60
    total_pages_per_min = successful_pages / total_elapsed if total_elapsed > 0 else 0
    success_rate = (successful_pages / total_attempts * 100) if total_attempts > 0 else 0
    log.info("Parallel scrape done: added=%s total_raw=%s row_count=%s failed_pages=%s",
             scraped_this_run, len(records), row_count, len(failed_this_run))
    log.info("[FINAL METRICS] runtime=%.1fmin pages/min=%.1f success=%.0f%% failed=%s",
             total_elapsed, total_pages_per_min, success_rate, len(failed_this_run))
    return records


def scrape_parallel_retry_failed(args: argparse.Namespace) -> list[dict[str, Any]]:
    """Retry failed pages in parallel using ThreadPoolExecutor."""
    existing = load_json(RAW_JSON, [])
    failed_pages = load_failed_pages()
    if not failed_pages:
        log.info("No failed pages to retry.")
        return existing
    checkpoint = load_json(CHECKPOINT_FILE, {})
    page_count = int(checkpoint.get("page_count") or 0)
    row_count = int(checkpoint.get("row_count") or 0)
    records = list(existing)
    concurrency = min(args.concurrency or PARALLEL_CONCURRENCY, 8)
    failed_again = []
    log.info("Parallel retry-failed start: %s pages concurrency=%s", len(failed_pages), concurrency)
    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        futures = {}
        for page in failed_pages:
            session = new_session()
            future = executor.submit(scrape_page, session, page, args.listings_only)
            futures[future] = page
        for future in as_completed(futures):
            p = futures[future]
            try:
                result = future.result()
            except Exception as exc:
                log.warning("Exception on retry page %s: %s; marking failed.", p, exc)
                failed_again.append(p)
                continue
            if not result or result.get("failed"):
                log.warning("Retry page %s failed again; marking failed.", p)
                failed_again.append(p)
            else:
                page_count = result["page_count"] or page_count
                row_count = result["row_count"] or row_count
                records.extend(result["records"])
                log.info("Retry page %s/%s: added %s (total raw=%s)", p, page_count or "?", result["added_count"], len(records))
    save_failed_pages(failed_again)
    write_json(RAW_JSON, records)
    log.info("Parallel retry-failed done: succeeded=%s still_failed=%s total_raw=%s",
             len(failed_pages) - len(failed_again), len(failed_again), len(records))
    return records


def scrape(args: argparse.Namespace) -> list[dict[str, Any]]:
    session = new_session()
    existing = load_json(RAW_JSON, []) if args.resume or args.retry_failed else []
    checkpoint = load_json(CHECKPOINT_FILE, {}) if (args.resume or args.retry_failed) else {}
    failed_pages = load_failed_pages() if args.retry_failed else []

    if args.retry_failed:
        pages_to_scrape = sorted(set(failed_pages))
        log.info("Retry-failed mode: attempting %s failed pages", len(pages_to_scrape))
        start_page = pages_to_scrape[0] if pages_to_scrape else 1
        page_count = int(checkpoint.get("page_count") or 0)
        row_count = int(checkpoint.get("row_count") or 0)
        records = list(existing)
        scraped_this_run = 0
        failed_again = []

        for page in pages_to_scrape:
            page_data = fetch_listing_page(session, page)
            page_results = page_data["results"]
            page_count = page_data["page_count"] or page_count
            row_count = page_data["row_count"] or row_count
            if not page_results:
                log.warning("No results on retry page %s; marking failed.", page)
                failed_again.append(page)
                continue

            page_added = 0
            for index, listing in enumerate(page_results, 1):
                if args.limit and scraped_this_run >= args.limit:
                    break
                details = {} if args.listings_only else fetch_details(session, listing)
                records.append(
                    {
                        "listing": listing,
                        "details": details,
                        "listing_page": page,
                        "listing_index": index,
                        "source_url": "https://www.sfda.gov.sa/ar/licensed-establishments-list",
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
                scraped_this_run += 1
                page_added += 1

            write_json(RAW_JSON, records)
            save_checkpoint(page, len(records), page_count, row_count)
            if page_added > 0:
                log.info("Retry page %s/%s: added %s (total raw=%s)", page, page_count or "?", page_added, len(records))
            else:
                failed_again.append(page)
                log.warning("Retry page %s: no records added, marking failed.", page)

            time.sleep(DELAY_BETWEEN_REQUESTS)

        save_failed_pages(failed_again)
        log.info("Retry-failed done: attempted=%s, succeeded=%s, still_failed=%s, total_raw=%s",
                 len(pages_to_scrape), scraped_this_run, len(failed_again), len(records))
        return records

    # Normal scrape mode
    start_page = args.start_page or int(checkpoint.get("last_page", 0) or 0) + 1
    if not args.resume and not args.start_page:
        start_page = 1

    records = list(existing)
    page = start_page
    page_count = int(checkpoint.get("page_count") or 0)
    row_count = int(checkpoint.get("row_count") or 0)
    scraped_this_run = 0
    failed_this_run = []

    log.info("Scrape start: page=%s max_pages=%s limit=%s resume=%s", page, args.max_pages or "ALL", args.limit or "ALL", args.resume)
    while True:
        if args.max_pages and page >= start_page + args.max_pages:
            break
        if args.limit and scraped_this_run >= args.limit:
            break

        page_data = fetch_listing_page(session, page)
        page_results = page_data["results"]
        page_count = page_data["page_count"] or page_count
        row_count = page_data["row_count"] or row_count
        if not page_results:
            if page_count and page >= page_count:
                log.info("Reached end of data at page %s/%s; stopping.", page, page_count)
                break
            log.warning("No results on page %s (may be connection issue); marking failed and continuing.", page)
            failed_this_run.append(page)
            time.sleep(RETRY_DELAY_S * 2)
            page += 1
            continue

        page_added = 0
        for index, listing in enumerate(page_results, 1):
            if args.limit and scraped_this_run >= args.limit:
                break
            details = fetch_details(session, listing)
            records.append(
                {
                    "listing": listing,
                    "details": details,
                    "listing_page": page,
                    "listing_index": index,
                    "source_url": "https://www.sfda.gov.sa/ar/licensed-establishments-list",
                    "scraped_at": datetime.now(timezone.utc).isoformat(),
                }
            )
            scraped_this_run += 1
            page_added += 1

        write_json(RAW_JSON, records)
        save_checkpoint(page, len(records), page_count, row_count)
        save_failed_pages(failed_this_run)
        if page_added > 0:
            log.info("Page %s/%s: added %s (total raw=%s)", page, page_count or "?", page_added, len(records))
        else:
            failed_this_run.append(page)
            log.warning("Page %s: no records added, marking failed.", page)

        if page_count and page >= page_count:
            break
        page += 1
        time.sleep(DELAY_BETWEEN_REQUESTS)

    save_failed_pages(failed_this_run)
    log.info("Scrape done: added=%s total_raw=%s row_count=%s failed_pages=%s", scraped_this_run, len(records), row_count, len(failed_this_run))
    return records


def enrich(args: argparse.Namespace) -> list[dict[str, Any]]:
    session = new_session()
    records = load_json(RAW_JSON, [])
    if not records:
        log.error("No raw records to enrich.")
        return []
    total = len(records)
    enriched = 0
    failed_detail = 0
    log.info("Enrich start: %s records", total)
    for i, record in enumerate(records):
        details = record.get("details") or {}
        if details and any(detail for detail in (details.get("detail_records") or {}).values()):
            continue  # already enriched
        listing = record.get("listing") or {}
        new_details = fetch_details(session, listing)
        record["details"] = new_details
        enriched += 1
        if i % 10 == 0:
            write_json(RAW_JSON, records)
            log.info("Enrich progress: %s/%s (enriched=%s)", i + 1, total, enriched)
        time.sleep(DELAY_BETWEEN_REQUESTS)
    write_json(RAW_JSON, records)
    log.info("Enrich done: enriched=%s failed_detail=%s", enriched, failed_detail)
    return records


def flatten_detail_values(details: dict[str, Any]) -> dict[str, Any]:
    flattened: dict[str, Any] = {}
    for source, data in (details.get("detail_records") or {}).items():
        if not isinstance(data, dict):
            continue
        for key, value in data.items():
            flattened[f"{source}_{key}"] = value
    return flattened


def clean_record(raw: dict[str, Any]) -> dict[str, Any]:
    listing = raw.get("listing") or {}
    details = raw.get("details") or {}
    flat_details = flatten_detail_values(details)

    company_name_ar = clean_text(listing.get("companyNameAR"))
    company_name_en = clean_text(listing.get("companyNameEN"))
    cr_number = clean_text(listing.get("crNumber"))
    license_type = clean_text(listing.get("licenseType"))
    sector = clean_text(listing.get("typeSector"))
    license_number = clean_text(listing.get("licenseNumber"))
    email = normalize_email(listing.get("email"))
    phone = normalize_phone(listing.get("phoneCountryCode"), listing.get("phoneNumber"))
    city_ar = clean_text(listing.get("city_AR"))
    city_en = clean_text(listing.get("city_EN"))
    expiry_date = normalize_date(listing.get("expiryDate"))

    detail_records = details.get("detail_records") or {}
    detail_source_names = [s for s, v in detail_records.items() if v and isinstance(v, dict)]

    scopes = {
        "food_scope_ar": clean_text(flat_details.get("certification_body_foodScope_AR") or flat_details.get("consultancy_office_foodScope_AR")),
        "cosmetics_scope_ar": clean_text(flat_details.get("certification_body_cosmeticsScope_AR") or flat_details.get("consultancy_office_cosmeticsScope_AR")),
        "medical_devices_scope_ar": clean_text(flat_details.get("certification_body_medicalDevicesScope_AR") or flat_details.get("consultancy_office_medicalDevicesScope_AR")),
        "drugs_scope_ar": clean_text(flat_details.get("consultancy_office_drugsScope_AR")),
        "feed_scope_ar": clean_text(flat_details.get("consultancy_office_feedScope_AR")),
        "pesticide_scope_ar": clean_text(flat_details.get("consultancy_office_pesticideScope_AR")),
        "activities_ar": clean_text(
            flat_details.get("licensed_lab_activities_AR")
            or flat_details.get("certification_body_activities_AR")
            or flat_details.get("consultancy_office_activities_AR")
        ),
        "main_factory": clean_text(flat_details.get("authorized_representative_factory_mainFactory")),
    }

    completeness = 0
    completeness += 20 if company_name_ar or company_name_en else 0
    completeness += 15 if cr_number else 0
    completeness += 15 if license_number else 0
    completeness += 10 if license_type else 0
    completeness += 10 if sector else 0
    completeness += 10 if city_ar or city_en else 0
    completeness += 10 if email else 0
    completeness += 5 if phone else 0
    completeness += 5 if expiry_date else 0

    return {
        "sfda_license_number": license_number,
        "commercial_registration_number": cr_number,
        "company_name_ar": company_name_ar,
        "company_name_en": company_name_en,
        "normalized_name": re.sub(r"\s+", "", (company_name_ar or company_name_en).upper()),
        "license_type": license_type,
        "license_type_num": clean_text(listing.get("licenseTypeNum")),
        "sector": sector,
        "city_ar": city_ar,
        "city_en": city_en,
        "phone": phone,
        "email": email,
        "email_domain": email_domain(email),
        "expiry_date": expiry_date,
        "listing_page": raw.get("listing_page", ""),
        "listing_index": raw.get("listing_index", ""),
        "source_url": raw.get("source_url", ""),
        "detail_sources": ",".join(detail_source_names),
        "detail_info_raw": json.dumps(details, ensure_ascii=False),
        "has_email": bool(email),
        "has_phone": bool(phone),
        "has_detail_api": len(detail_source_names) > 0,
        "data_completeness_score": completeness,
        "duplicate_suspected": False,
        "needs_manual_review": False,
        "scraped_at": raw.get("scraped_at", ""),
        "import_batch": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        **scopes,
    }


def dedupe_key(record: dict[str, Any]) -> str:
    license_number = record.get("sfda_license_number") or ""
    if license_number:
        return f"license:{license_number.upper()}"
    cr_number = record.get("commercial_registration_number") or ""
    license_type = record.get("license_type") or ""
    sector = record.get("sector") or ""
    if cr_number and (license_type or sector):
        return f"cr-license:{cr_number}:{license_type.lower()}:{sector.lower()}"
    email = record.get("email") or ""
    domain = record.get("email_domain") or ""
    if email and domain not in SHARED_EMAIL_DOMAINS:
        return f"email:{email}"
    return f"name:{record.get('normalized_name', '')}:{record.get('city_ar') or record.get('city_en')}"


def deduplicate(records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    by_key: dict[str, dict[str, Any]] = {}
    removed: list[dict[str, Any]] = []
    log_rows: list[dict[str, Any]] = []
    for record in records:
        key = dedupe_key(record)
        existing = by_key.get(key)
        if not existing:
            by_key[key] = record
            continue
        current_score = int(record.get("data_completeness_score") or 0)
        existing_score = int(existing.get("data_completeness_score") or 0)
        if current_score > existing_score:
            existing["duplicate_suspected"] = True
            existing["needs_manual_review"] = True
            removed.append({**existing, "dedupe_key": key, "duplicate_reason": "lower_completeness"})
            by_key[key] = record
            kept = record
        else:
            record["duplicate_suspected"] = True
            record["needs_manual_review"] = True
            removed.append({**record, "dedupe_key": key, "duplicate_reason": "duplicate_key"})
            kept = existing
        log_rows.append(
            {
                "dedupe_key": key,
                "kept_license_number": kept.get("sfda_license_number", ""),
                "kept_company": kept.get("company_name_ar") or kept.get("company_name_en", ""),
            }
        )
    return list(by_key.values()), removed, log_rows


def score_record(record: dict[str, Any]) -> dict[str, Any]:
    sector = clean_text(record.get("sector")).lower()
    license_type = clean_text(record.get("license_type")).lower()
    city = clean_text(record.get("city_ar") or record.get("city_en")).lower()
    has_email = bool(record.get("has_email"))
    has_phone = bool(record.get("has_phone"))
    has_company_name = bool(record.get("company_name_ar") or record.get("company_name_en"))
    has_identifier = bool(record.get("commercial_registration_number") or record.get("sfda_license_number"))
    has_activity_signal = bool(record.get("sector") or record.get("license_type"))

    score = 0
    score += min(int(record.get("data_completeness_score") or 0), 100) * 0.25
    if sector in {"medicaldevices", "medical devices", "drug"}:
        score += 20
    elif sector in {"food", "cosmetic"}:
        score += 15
    elif sector:
        score += 8

    if license_type in {"manufacturer", "cosmeticmanufacturerlicense", "importerdistributor", "authorizedrepresentative"}:
        score += 20
    elif license_type in {"warehouse", "fullwarehouse", "spacewarehouse"}:
        score += 10
    elif license_type:
        score += 8

    score += 10 if city in TIER1_CITIES else 5 if city else 0
    score += 10 if has_email else 5 if has_phone else 0
    score += 5 if record.get("has_detail_api") else 0

    final_score = min(100, round(score, 1))
    if not has_email and not has_phone:
        final_score = min(final_score, 55)
        priority = "P4 - Monitor"
        next_action = "Find Contact / Enrich"
    elif final_score >= 75:
        priority = "P1 - High"
        next_action = "Review for Target Account Outreach"
    elif final_score >= 60:
        priority = "P2 - Medium"
        next_action = "Enrich and Qualify"
    elif final_score >= 40:
        priority = "P3 - Low"
        next_action = "Monitor / Segment Later"
    else:
        priority = "P4 - Monitor"
        next_action = "Monitor"

    readiness_minimum_met = has_company_name and has_identifier and (has_email or has_phone) and has_activity_signal

    return {
        **record,
        "sfda_fit_score": final_score,
        "priority": priority,
        "readiness_minimum_met": readiness_minimum_met,
        "ready_for_outreach": readiness_minimum_met and priority in {"P1 - High", "P2 - Medium"},
        "next_action": next_action,
        "scored_at": datetime.now(timezone.utc).isoformat(),
    }


def score_distribution(records: list[dict[str, Any]]) -> dict[str, int]:
    buckets = {
        "0-39": 0,
        "40-59": 0,
        "60-74": 0,
        "75-89": 0,
        "90-100": 0,
    }
    for record in records:
        score = float(record.get("sfda_fit_score") or 0)
        if score < 40:
            buckets["0-39"] += 1
        elif score < 60:
            buckets["40-59"] += 1
        elif score < 75:
            buckets["60-74"] += 1
        elif score < 90:
            buckets["75-89"] += 1
        else:
            buckets["90-100"] += 1
    return buckets


def coverage_percentage(records: list[dict[str, Any]], fields: list[str]) -> dict[str, float]:
    total = len(records) or 1
    return {
        field: round(sum(1 for row in records if row.get(field) not in (None, "", [], {})) / total * 100, 1)
        for field in fields
    }


def build_quality_report(
    raw_records: list[dict[str, Any]],
    cleaned_records: list[dict[str, Any]],
    scored_records: list[dict[str, Any]],
    duplicate_count: int,
    failed_pages: list[int],
) -> dict[str, Any]:
    top_accounts = sorted(scored_records, key=lambda row: float(row.get("sfda_fit_score") or 0), reverse=True)[:20]
    api_detail_success_count = sum(1 for row in cleaned_records if row.get("has_detail_api"))
    return {
        "run_at": datetime.now(timezone.utc).isoformat(),
        "total_raw": len(raw_records),
        "total_clean": len(cleaned_records),
        "total_scored": len(scored_records),
        "duplicate_count": duplicate_count,
        "missing_email_count": sum(1 for row in cleaned_records if not row.get("email")),
        "missing_phone_count": sum(1 for row in cleaned_records if not row.get("phone")),
        "missing_city_count": sum(1 for row in cleaned_records if not (row.get("city_ar") or row.get("city_en"))),
        "missing_license_expiry_count": sum(1 for row in cleaned_records if not row.get("expiry_date")),
        "api_detail_success_count": api_detail_success_count,
        "api_detail_failed_count": len(cleaned_records) - api_detail_success_count,
        "ready_for_outreach_count": sum(1 for row in scored_records if row.get("ready_for_outreach")),
        "failed_pages_count": len(failed_pages),
        "score_distribution": score_distribution(scored_records),
        "top_20_accounts_by_score": [
            {
                "company_name_ar": row.get("company_name_ar", ""),
                "company_name_en": row.get("company_name_en", ""),
                "commercial_registration_number": row.get("commercial_registration_number", ""),
                "sfda_license_number": row.get("sfda_license_number", ""),
                "sector": row.get("sector", ""),
                "license_type": row.get("license_type", ""),
                "city_ar": row.get("city_ar", ""),
                "email": row.get("email", ""),
                "phone": row.get("phone", ""),
                "sfda_fit_score": row.get("sfda_fit_score", 0),
                "priority": row.get("priority", ""),
                "ready_for_outreach": row.get("ready_for_outreach", False),
            }
            for row in top_accounts
        ],
        "fields_coverage_percentage": coverage_percentage(
            cleaned_records,
            [
                "company_name_ar",
                "company_name_en",
                "commercial_registration_number",
                "sfda_license_number",
                "license_type",
                "sector",
                "city_ar",
                "city_en",
                "email",
                "phone",
                "expiry_date",
                "detail_sources",
            ],
        ),
    }


def writable_export_path(path: Path) -> Path:
    try:
        with path.open("a", encoding="utf-8"):
            pass
        return path
    except PermissionError:
        fallback = FINAL_DIR / f"{path.stem}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}{path.suffix}"
        log.warning("%s is locked; exporting to %s", path.name, fallback.name)
        return fallback


def export_table(records: list[dict[str, Any]], name: str, use_final: bool = False) -> None:
    if not records:
        return
    base_dir = FINAL_DIR if use_final else OUTPUT_DIR
    csv_path = writable_export_path(base_dir / f"{EXPORT_PREFIX}_{name}.csv")
    xlsx_path = writable_export_path(base_dir / f"{EXPORT_PREFIX}_{name}.xlsx")
    df = pd.DataFrame(records)
    df.to_csv(csv_path, index=False, encoding="utf-8-sig")
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=name[:31])
        ws = writer.sheets[name[:31]]
        for col in ws.columns:
            max_len = max((len(str(cell.value or "")) for cell in col), default=10)
            ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 55)
    log.info("Exported %s rows to %s and %s", len(records), csv_path.name, xlsx_path.name)


def process_outputs(raw_records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    cleaned = [clean_record(record) for record in raw_records]
    unique, removed, dedup_log = deduplicate(cleaned)
    scored = [score_record(record) for record in unique]

    write_json(CLEAN_JSON, unique)
    write_json(SCORED_JSON, scored)
    write_json(
        DEDUP_REPORT,
        {
            "run_at": datetime.now(timezone.utc).isoformat(),
            "raw_count": len(raw_records),
            "clean_count": len(cleaned),
            "unique_count": len(unique),
            "removed_duplicates": len(removed),
            "has_email": sum(1 for row in unique if row.get("has_email")),
            "has_phone": sum(1 for row in unique if row.get("has_phone")),
            "ready_for_outreach": sum(1 for row in scored if row.get("ready_for_outreach")),
            "priority_counts": {
                priority: sum(1 for row in scored if row.get("priority") == priority)
                for priority in ["P1 - High", "P2 - Medium", "P3 - Low", "P4 - Monitor"]
            },
            "dedup_log": dedup_log[:500],
        },
    )

    failed_pages = load_failed_pages()
    write_json(QUALITY_REPORT, build_quality_report(raw_records, unique, scored, len(removed), failed_pages))
    export_table(raw_records, "raw")
    export_table(unique, "clean")
    export_table(scored, "scored")
    return unique, scored


def export_final_outputs(raw_records: list[dict[str, Any]], cleaned_records: list[dict[str, Any]], scored_records: list[dict[str, Any]]) -> None:
    """Export final outputs to output/final/ with _final_ prefix."""
    final_raw = FINAL_DIR / f"{EXPORT_PREFIX}_final_raw.json"
    final_clean = FINAL_DIR / f"{EXPORT_PREFIX}_final_clean.json"
    final_scored = FINAL_DIR / f"{EXPORT_PREFIX}_final_scored.json"
    final_quality = FINAL_DIR / f"{EXPORT_PREFIX}_final_quality_report.json"

    write_json(final_raw, raw_records)
    write_json(final_clean, cleaned_records)
    write_json(final_scored, scored_records)

    quality = load_json(QUALITY_REPORT, {})
    write_json(final_quality, quality)

    export_table(raw_records, "raw", use_final=True)
    export_table(cleaned_records, "clean", use_final=True)
    export_table(scored_records, "scored", use_final=True)

    log.info("Final outputs exported to %s", FINAL_DIR)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-pages", type=int, default=0, help="Scrape only the first N pages from the start page.")
    parser.add_argument("--start-page", type=int, default=0, help="Start from a specific SFDA page number.")
    parser.add_argument("--limit", type=int, default=0, help="Stop after N records in this run.")
    parser.add_argument("--resume", action="store_true", help="Resume from checkpoint and append to existing raw output.")
    parser.add_argument("--retry-failed", action="store_true", help="Retry only the pages that failed in previous runs.")
    parser.add_argument("--process-only", action="store_true", help="Skip scraping and rebuild clean/scored outputs from raw JSON.")
    parser.add_argument("--export-final", action="store_true", help="Export final outputs to output/final/ with _final_ prefix.")
    parser.add_argument("--listings-only", action="store_true", help="Scrape listings without detail API calls (fast mode).")
    parser.add_argument("--enrich", action="store_true", help="Enrich existing raw records with detail API data.")
    parser.add_argument("--mode", type=str, default="sequential", choices=["sequential", "parallel"],
                        help="Scraping mode: sequential (default) or parallel.")
    parser.add_argument("--retry-failed-parallel", action="store_true",
                        help="Retry failed pages in parallel (requires --mode=parallel).")
    parser.add_argument("--concurrency", type=int, default=PARALLEL_CONCURRENCY,
                        help=f"Concurrency level for parallel mode (default {PARALLEL_CONCURRENCY}, max 8).")
    parser.add_argument("--finalize", action="store_true",
                        help="Finalize outputs: dedup, clean, score, quality_report, and export final outputs.")
    args = parser.parse_args()

    log.info("=" * 70)
    log.info("SFDA Licensed Establishments Pipeline")
    log.info("=" * 70)

    if args.finalize:
        finalize_outputs()
        return 0

    if args.export_final:
        raw_records = load_json(RAW_JSON, [])
        cleaned = [clean_record({"listing": r.get("listing", {}), "details": r.get("details", {})}) for r in raw_records]
        scored = [score_record(r) for r in cleaned]
        export_final_outputs(raw_records, cleaned, scored)
        log.info("Final export done.")
        return 0

    if args.enrich:
        raw_records = enrich(args)
        if not raw_records:
            log.error("No raw records available for enrichment.")
            return 1
        unique, scored = process_outputs(raw_records)
        log.info("Enrichment + processing done. Scored=%s", len(scored))
        return 0

    if args.process_only:
        raw_records = load_json(RAW_JSON, [])
    elif args.retry_failed_parallel and args.mode == "parallel":
        raw_records = scrape_parallel_retry_failed(args)
    elif args.mode == "parallel":
        raw_records = scrape_parallel(args)
    else:
        raw_records = scrape(args)

    if not raw_records:
        log.error("No raw records available.")
        return 1

    # Skip full processing during parallel scrape (will finalize later)
    if args.mode == "parallel" and not args.finalize:
        log.info("Parallel scrape done. Run --finalize to process outputs.")
        return 0

    unique, scored = process_outputs(raw_records)

    failed_pages = load_failed_pages()
    if failed_pages:
        log.info("Failed pages pending: %s", failed_pages)

    log.info("Final: raw=%s clean_unique=%s scored=%s", len(raw_records), len(unique), len(scored))
    log.info("Priority counts: %s", {p: sum(1 for r in scored if r.get("priority") == p)
              for p in ["P1 - High", "P2 - Medium", "P3 - Low", "P4 - Monitor"]})
    log.info("Ready for outreach: %s", sum(1 for r in scored if r.get("ready_for_outreach")))
    log.info("Failed pages: %s", len(failed_pages))
    log.info("Outputs directory: %s", OUTPUT_DIR)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
