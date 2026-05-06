#/usr/bin/env python3
"""
Apollo → Notion Sync (v4.0 — Company-Centric + Governed Ingestion)

Three sync modes:
    incremental  – Pull recently updated records (default: last 24h)
    backfill     – Pull a wider historical range with checkpoint logging
    full         – Pull ALL records from Apollo (no date filter), full rebuild

v4.0 changes:
    - Integrated Ingestion Gate: companies must pass gate before sync
    - --gate flag controls gate mode (strict/review/audit/off)
    - Gate runs AFTER Apollo fetch, BEFORE Notion write

Surgical Refactor (2026-05-06):
    - Extracted SyncStats → sync_stats.py
    - Extracted Apollo client → sync_apollo_client.py
    - Extracted Filters → sync_filters.py
    - Extracted Enrichment → sync_enrichment.py
    - Extracted Notion Writer → sync_notion_writer.py
    - Extracted Checkpoint → sync_dedup.py
    - daily_sync.py now contains: CLI + orchestrator only
"""

import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import os
import sys
import json
import logging
import argparse
from typing import Dict, List, Optional
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
load_dotenv()

# ─── Local Imports (extracted modules) ─────────────────────────────

from core.sync_stats import SyncStats
from core.sync_apollo_client import (
    fetch_updated_contacts, fetch_updated_accounts,
    fetch_all_contacts, fetch_all_accounts,
)
from core.sync_filters import filter_qualified_contacts
from core.sync_enrichment import enrich_accounts_from_apollo
from core.sync_notion_writer import (
    sync_companies, sync_contacts,
    compute_company_ownership, compute_company_metrics, compute_company_stage,
)
from core.sync_dedup import load_checkpoint, save_checkpoint, clear_checkpoint, CHECKPOINT_FILE
from core.constants import DEFAULT_ENRICH_LIMIT

# ─── Notion Helpers ──────────────────────────────────────────────
from core.notion_helpers import (
    NOTION_API_KEY,
    NOTION_BASE_URL,
    NOTION_DATABASE_ID_CONTACTS,
    NOTION_DATABASE_ID_COMPANIES,
    preload_companies,
    preload_contacts,
    create_page,
    update_page,
    notion_request,
)

# ─── Logging ──────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(os.path.dirname(os.path.abspath(__file__)), "daily_sync.log"), encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)


# ─── Run Functions (orchestrator) ────────────────────────────────

def run_incremental(since: datetime, stats: SyncStats, gate_mode: str = "off",
                      enrich_mode: str = "missing", enrich_limit: Optional[int] = None,
                      dry_run: bool = False):
    """
    Incremental mode: fetch records updated since `since` and sync to Notion.
    Designed for daily/hourly runs (GitHub Actions, cron).
    """
    logger.info(f"MODE: INCREMENTAL — syncing changes since {since.strftime('%Y-%m-%d %H:%M')} UTC")
    logger.info(f"  Ingestion Gate: {gate_mode.upper()}")
    logger.info(f"  Enrichment: mode={enrich_mode}" + (f", limit={enrich_limit}" if enrich_limit else ""))

    # Pre-load Notion data
    logger.info("Step 1: Pre-loading Notion data...")
    company_lookup = preload_companies()
    contact_lookup = preload_contacts()

    # Fetch from Apollo
    logger.info("Step 2: Fetching updated records from Apollo...")
    accounts = fetch_updated_accounts(since, stats)
    contacts = fetch_updated_contacts(since, stats)

    if not accounts and not contacts:
        logger.info("No updates found in Apollo. Done!")
        return

    # Enrichment Layer
    if accounts and enrich_mode != "skip":
        logger.info(f"Step 2.3: Enriching {len(accounts)} accounts via organizations/enrich...")
        enrich_accounts_from_apollo(accounts, stats, enrich_mode=enrich_mode,
                                    enrich_limit=enrich_limit, dry_run=dry_run)

    # Ingestion Gate
    if gate_mode != "off" and accounts:
        logger.info(f"Step 2.5: Running Ingestion Gate on {len(accounts)} companies...")
        gate_runner = IngestionGateRunner(mode=gate_mode)
        accounts, gate_results = gate_runner.gate_companies(accounts, contacts)
        logger.info(gate_runner.summary())
        gate_runner.save_report(gate_results, "ingestion_gate_report.json")

    # Sync companies first (contacts reference them)
    if accounts:
        logger.info(f"Step 3: Syncing {len(accounts)} companies to Notion...")
        company_lookup = sync_companies(accounts, company_lookup, stats)

    # Filter contacts (Activation-First)
    if contacts:
        logger.info(f"Step 4: Filtering {len(contacts)} contacts...")
        contacts = filter_qualified_contacts(contacts, stats)

    # Sync contacts
    if contacts:
        logger.info(f"Step 5: Syncing {len(contacts)} contacts to Notion...")
        sync_contacts(contacts, company_lookup, contact_lookup, stats)

    # Company-Centric post-sync
    if contacts and company_lookup:
        logger.info("Step 6: Computing Company Ownership...")
        compute_company_ownership(contacts, company_lookup, accounts=accounts)
        logger.info("Step 7: Computing Company Metrics...")
        compute_company_metrics(contacts, company_lookup)
        logger.info("Step 8: Computing Company Stage...")
        compute_company_stage(contacts, company_lookup)

    logger.info("Incremental sync complete!")


def run_backfill(since: datetime, stats: SyncStats, enrich_mode: str = "missing",
                     enrich_limit: Optional[int] = None, dry_run: bool = False):
    """
    Backfill mode: fetch records with checkpoint support for resumability.
    """
    logger.info(f"MODE: BACKFILL — syncing changes since {since.strftime('%Y-%m-%d')} UTC")

    # Load checkpoint if exists
    checkpoint = load_checkpoint()
    if checkpoint:
        logger.info(f"Resuming from checkpoint: {checkpoint}")
        # Resume logic would go here

    # Similar to incremental but with checkpoint saves
    run_incremental(since, stats, gate_mode="off",
                         enrich_mode=enrich_mode, enrich_limit=enrich_limit,
                         dry_run=dry_run)

    # Save checkpoint
    checkpoint_data = {"since": since.isoformat(), "timestamp": datetime.now(timezone.utc).isoformat()}
    save_checkpoint(checkpoint_data)

    # Clear on success
    clear_checkpoint()
    logger.info("Backfill sync complete!")


def run_full(stats: SyncStats, enrich_mode: str = "missing",
                enrich_limit: Optional[int] = None, dry_run: bool = False):
    """
    Full mode: fetch ALL records from Apollo (no date filter).
    WARNING: Can be very large. Use with caution.
    """
    logger.info("MODE: FULL — fetching ALL records from Apollo (no date filter)")

    # Pre-load Notion data
    logger.info("Step 1: Pre-loading Notion data...")
    company_lookup = preload_companies()
    contact_lookup = preload_contacts()

    # Fetch ALL from Apollo
    logger.info("Step 2: Fetching ALL records from Apollo...")
    accounts = fetch_all_accounts(stats)
    contacts = fetch_all_contacts(stats)

    if not accounts and not contacts:
        logger.info("No records found in Apollo. Done!")
        return

    # Enrichment
    if accounts and enrich_mode != "skip":
        logger.info(f"Step 2.3: Enriching {len(accounts)} accounts...")
        enrich_accounts_from_apollo(accounts, stats, enrich_mode=enrich_mode,
                                    enrich_limit=enrich_limit, dry_run=dry_run)

    # Sync companies
    if accounts:
        logger.info(f"Step 3: Syncing {len(accounts)} companies to Notion...")
        company_lookup = sync_companies(accounts, company_lookup, stats)

    # Filter contacts
    if contacts:
        logger.info(f"Step 4: Filtering {len(contacts)} contacts...")
        contacts = filter_qualified_contacts(contacts, stats)

    # Sync contacts
    if contacts:
        logger.info(f"Step 5: Syncing {len(contacts)} contacts to Notion...")
        sync_contacts(contacts, company_lookup, contact_lookup, stats)

    # Company-Centric post-sync
    if contacts and company_lookup:
        logger.info("Step 6: Computing Company Ownership...")
        compute_company_ownership(contacts, company_lookup, accounts=accounts)
        logger.info("Step 7: Computing Company Metrics...")
        compute_company_metrics(contacts, company_lookup)
        logger.info("Step 8: Computing Company Stage...")
        compute_company_stage(contacts, company_lookup)

    logger.info("Full sync complete!")


# ─── Main ─────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Apollo → Notion Sync (v3.0 — Company-Centric)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Modes:
  incremental  Pull recently updated records (default: last 24h)
  backfill     Pull a wider historical range with checkpoint support
  full         Pull ALL records from Apollo (no date filter)

Examples:
  python daily_sync.py --mode incremental --days 7
  python daily_sync.py --mode backfill --days 365
  python daily_sync.py --mode full
  python daily_sync.py                          # defaults to incremental --hours 24
        """,
    )
    parser.add_argument(
        "--mode",
        choices=["incremental", "backfill", "full"],
        default="incremental",
        help="Sync mode (default: incremental)",
    )
    parser.add_argument("--hours", type=int, default=None, help="Sync records updated in the last N hours")
    parser.add_argument("--days", type=int, default=None, help="Sync records updated in the last N days")
    parser.add_argument(
        "--gate",
        choices=["strict", "review", "audit", "off"],
        default="off",
        help="Ingestion gate mode: strict=block, review=flag, audit=log only, off=disabled (default: off)",
    )
    parser.add_argument(
        "--enrich-mode",
        choices=["missing", "all", "force", "skip"],
        default="missing",
        dest="enrich_mode",
        help="Enrichment mode: missing=only empty fields (default), all=all with domain, force=ignore cache, skip=disable",
    )
    parser.add_argument(
        "--enrich-limit",
        type=int,
        default=None,
        dest="enrich_limit",
        help=f"Max accounts to enrich per run (default: {DEFAULT_ENRICH_LIMIT})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        dest="dry_run",
        help="Log enrichment actions without calling API or writing to Notion",
    )
    parser.add_argument(
        "--max-contacts",
        type=int,
        default=None,
        dest="max_contacts",
        help="Cap total contacts pulled per run (for Phase 0 dry-run testing).",
    )
    args = parser.parse_args()

    # Apply default enrichment limit if not explicitly provided
    if args.enrich_limit is None:
        args.enrich_limit = DEFAULT_ENRICH_LIMIT
        logger.info(f"Enrichment limit not specified, using default: {DEFAULT_ENRICH_LIMIT}")

    # Validate args
    if args.mode == "full" and (args.hours or args.days):
        logger.warning("--hours/--days ignored in full mode (fetches everything)")

    if args.mode in ("incremental", "backfill"):
        if args.days:
            since = datetime.now(timezone.utc) - timedelta(days=args.days)
        elif args.hours:
            since = datetime.now(timezone.utc) - timedelta(hours=args.hours)
        else:
            since = datetime.now(timezone.utc) - timedelta(hours=24)

    if not APOLLO_API_KEY:
        logger.error("APOLLO_API_KEY not set")
        sys.exit(1)

    stats = SyncStats()
    stats.mode = args.mode
    stats.started_at = datetime.now(timezone.utc).isoformat()
    start_time = time.time()

    logger.info("=" * 80)
    if args.mode == "full":
        logger.info(f"APOLLO → NOTION SYNC v2.0 | Mode: FULL")
    else:
        logger.info(f"APOLLO → NOTION SYNC v2.0 | Mode: {args.mode.upper()} | Since: {since.strftime('%Y-%m-%d %H:%M')} UTC")
    logger.info("=" * 80)

    try:
        enrich_kwargs = dict(
            enrich_mode=args.enrich_mode,
            enrich_limit=args.enrich_limit,
            dry_run=args.dry_run,
        )
        if args.mode == "incremental":
            run_incremental(since, stats, gate_mode=args.gate, **enrich_kwargs)
        elif args.mode == "backfill":
            run_backfill(since, stats, **enrich_kwargs)
        elif args.mode == "full":
            run_full(stats, **enrich_kwargs)
    except Exception as e:
        logger.error(f"Sync failed: {e}", exc_info=True)
        sys.exit(1)
    finally:
        elapsed = time.time() - start_time
        stats.duration_seconds = round(elapsed, 2)
        stats.completed_at = datetime.now(timezone.utc).isoformat()
        logger.info("=" * 80)
        logger.info(f"Sync finished in {elapsed/60:.1f} min")
        try:
            stats.save()
        except Exception as e:
            logger.warning(f"Could not write last_sync_stats.json: {e}")
        logger.info("=" * 80)


if __name__ == "__main__":
    main()
