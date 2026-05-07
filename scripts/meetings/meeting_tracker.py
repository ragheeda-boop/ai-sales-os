#!/usr/bin/env python3
"""
AI Sales OS — Meeting Tracker v2.0 (Company-Centric)

Orchestrator module — delegates to extracted sub-modules for fetching,
payload building, stage updates, dedup, and stats persistence.

Two modes:
  1. Notion-native (default): Process meetings already in Notion Meetings DB.
     Finds meetings with linked contacts → updates Contact fields (Meeting Booked, Stage).
     v2.0: Auto-links Company from Contact, propagates Company Stage → "Meeting",
     assigns Meeting Owner from Primary Company Owner.

  2. Google Calendar mode (--calendar): Fetch events from Google Calendar,
     match attendees to Notion contacts, create Meeting records.

Data Flow (Notion-native):
  Manual meeting entry in Notion → script reads meeting → auto-links Company
  → updates Contact (Meeting Booked, Outreach Status, Stage)
  → updates Company Stage → "Meeting" (if not already higher)
  → assigns Meeting Owner from Primary Company Owner

Data Flow (Calendar):
  Google Calendar → match attendees vs Notion contacts → create Meeting records
  → auto-link Company → update Contact → update Company Stage

Usage:
    python meeting_tracker.py                  # Notion-native: process existing meetings
    python meeting_tracker.py --dry-run        # preview without writing
    python meeting_tracker.py --days 7         # scan last N days (default: 2)
    python meeting_tracker.py --limit 20       # max meetings to process
    python meeting_tracker.py --calendar       # enable Google Calendar sync
"""
import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import sys
import json
import logging
import time
import argparse
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set, Tuple
from dotenv import load_dotenv

load_dotenv()

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# ─── Imports from core ────────────────────────────────────────────────────────
from core.constants import (
    FIELD_FULL_NAME, FIELD_EMAIL, FIELD_MEETING_BOOKED,
    FIELD_OUTREACH_STATUS, FIELD_STAGE, FIELD_LEAD_TIER,
    FIELD_LEAD_SCORE, FIELD_COMPANY_RELATION, FIELD_CONTACT_OWNER,
    FIELD_MEETING_TITLE, FIELD_MEETING_TYPE, FIELD_MEETING_SCHEDULED_DATE,
    FIELD_MEETING_DURATION, FIELD_MEETING_OUTCOME, FIELD_MEETING_LINK,
    FIELD_MEETING_NUM_ATTENDEES, FIELD_MEETING_CONTACT, FIELD_MEETING_COMPANY,
    FIELD_MEETING_TIMEZONE, FIELD_MEETING_AGENDA,
    FIELD_MEETING_OWNER, FIELD_MEETING_PARTICIPANTS, FIELD_OUTCOME_IMPACT,
    MEETING_TYPE_DISCOVERY, MEETING_TYPE_OTHER,
    OUTREACH_MEETING_BOOKED, OUTREACH_BLOCKED,
    FIELD_COMPANY_NAME, FIELD_PRIMARY_COMPANY_OWNER, FIELD_COMPANY_STAGE,
    COMPANY_STAGE_MEETING, COMPANY_STAGE_OPPORTUNITY, COMPANY_STAGE_CUSTOMER,
    COMPANY_STAGE_CHURNED,
)
from core.notion_helpers import (
    NOTION_DATABASE_ID_CONTACTS,
    rate_limiter,
    notion_request,
    create_page,
    update_page,
    NOTION_BASE_URL,
)

# ─── Imports from extracted modules ───────────────────────────────────────────
from meeting_dedup import build_meeting_dedup_key
from meeting_fetcher import (
    preload_contact_emails,
    preload_existing_meetings,
    get_calendar_service,
    fetch_calendar_events,
    fetch_unprocessed_meetings,
    fetch_contact_meeting_status,
    resolve_company_from_contact,
    fetch_company_primary_owner,
    fetch_company_current_stage,
)
from meeting_payloads import (
    create_meeting_from_event,
    update_contact_meeting_booked,
)
from meeting_stage_updater import (
    HIGHER_PRIORITY_STAGES,
    auto_link_company_on_meeting,
    update_company_stage_to_meeting,
    assign_meeting_owner,
)
from meeting_stats import save_meeting_stats

# ─── Config ──────────────────────────────────────────────────────────────────

NOTION_DATABASE_ID_MEETINGS = os.getenv("NOTION_DATABASE_ID_MEETINGS")
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# ─── Logging ─────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(SCRIPT_DIR, "meeting_tracker.log"), encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)


# ─── Orchestrator: Notion-native Pipeline ─────────────────────────────────────

def process_notion_meetings(
    meetings: List[Dict],
    dry_run: bool = False,
    limit: int = 50,
) -> Dict:
    """
    Process meetings already in Notion Meetings DB.
    v2.0 Company-Centric:
      - Auto-link Company from Contact if missing
      - Update Company Stage → "Meeting" (respects priority)
      - Assign Meeting Owner from Primary Company Owner
      - Update Contact fields (Meeting Booked, Outreach Status, Stage)
    """
    stats = {
        "meetings_scanned": len(meetings),
        "contacts_updated": 0,
        "already_processed": 0,
        "no_contact_linked": 0,
        "companies_linked": 0,
        "company_stages_updated": 0,
        "meeting_owners_set": 0,
        "errors": 0,
    }

    processed = 0
    companies_updated: Set[str] = set()

    for meeting in meetings:
        if processed >= limit:
            break

        if not meeting["contact_ids"]:
            stats["no_contact_linked"] += 1
            logger.debug(f"  Meeting '{meeting['title']}' has no linked contact \u2014 skipping")
            continue

        # v2.0: Auto-link Company if missing
        company_id = auto_link_company_on_meeting(meeting, dry_run)
        if company_id and not meeting.get("_had_company"):
            if len(meeting.get("company_ids", [])) > 0:
                stats["companies_linked"] += 1

        # v2.0: Update Company Stage → "Meeting" (once per company per run)
        if company_id and company_id not in companies_updated:
            if update_company_stage_to_meeting(company_id, dry_run):
                stats["company_stages_updated"] += 1
                companies_updated.add(company_id)

        # v2.0: Assign Meeting Owner from Primary Company Owner
        if company_id:
            if assign_meeting_owner(meeting, company_id, dry_run):
                stats["meeting_owners_set"] += 1

        # Update each linked contact
        for contact_id in meeting["contact_ids"]:
            contact_info = fetch_contact_meeting_status(contact_id)
            if not contact_info:
                stats["errors"] += 1
                continue

            # Skip if already processed
            if contact_info.get("meeting_booked"):
                stats["already_processed"] += 1
                logger.debug(
                    f"  Contact '{contact_info['name']}' already has Meeting Booked \u2014 skipping"
                )
                continue

            # Check if outreach is in a blocked state
            if contact_info.get("outreach_status") in OUTREACH_BLOCKED:
                logger.debug(
                    f"  Contact '{contact_info['name']}' has blocked outreach status \u2014 skipping"
                )
                stats["already_processed"] += 1
                continue

            # Update contact
            success = update_contact_meeting_booked(contact_info, dry_run)
            if success:
                stats["contacts_updated"] += 1
                processed += 1
            else:
                stats["errors"] += 1

    return stats


# ─── Orchestrator: Calendar Pipeline ──────────────────────────────────────────

def process_calendar_events(
    events: List[Dict],
    contact_lookup: Dict[str, Dict],
    existing_meetings: Set[str],
    dry_run: bool = False,
    limit: int = 50,
) -> Dict:
    """Match calendar events to contacts and create meetings."""
    stats = {
        "events_scanned": len(events),
        "matched": 0,
        "created": 0,
        "skipped_duplicate": 0,
        "skipped_no_match": 0,
        "contacts_updated": 0,
        "errors": 0,
    }

    processed = 0

    for event in events:
        if processed >= limit:
            break

        # Match attendees against contact emails
        matched_contacts = []
        for attendee_email in event.get("attendees", []):
            contact = contact_lookup.get(attendee_email)
            if contact:
                matched_contacts.append(contact)

        if not matched_contacts:
            stats["skipped_no_match"] += 1
            continue

        stats["matched"] += 1

        # Dedup check: summary + date
        title_lower = event["summary"].strip().lower()

        # Check if this meeting title already exists
        if title_lower in existing_meetings:
            stats["skipped_duplicate"] += 1
            logger.debug(f"  Skipping duplicate: {event['summary']}")
            continue

        # Create meeting
        meeting_id = create_meeting_from_event(event, matched_contacts, dry_run)
        if meeting_id:
            stats["created"] += 1
            existing_meetings.add(title_lower)  # prevent within-run duplicates
            processed += 1

            # Update each matched contact
            for contact in matched_contacts:
                success = update_contact_meeting_booked(contact, dry_run)
                if success:
                    stats["contacts_updated"] += 1
                else:
                    stats["errors"] += 1
        else:
            stats["errors"] += 1

    return stats


# ─── Main ────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="AI Sales OS \u2014 Meeting Tracker v2.0 (Company-Centric)")
    parser.add_argument("--dry-run", action="store_true", help="Preview without writing")
    parser.add_argument("--days", type=int, default=7, help="Scan last N days (default: 7)")
    parser.add_argument("--limit", type=int, default=50, help="Max meetings/contacts to process")
    parser.add_argument("--calendar", action="store_true", help="Enable Google Calendar sync (requires credentials)")
    args = parser.parse_args()

    mode = "Calendar + Notion" if args.calendar else "Notion-native"
    logger.info("=" * 70)
    logger.info(f"MEETING TRACKER v2.0 (Company-Centric) | Mode: {mode} | Days: {args.days} | Dry Run: {args.dry_run}")
    logger.info("=" * 70)

    start_time = time.time()

    if not NOTION_DATABASE_ID_MEETINGS:
        logger.error("NOTION_DATABASE_ID_MEETINGS not set. Add to .env.")
        sys.exit(1)

    stats = {
        "meetings_scanned": 0, "contacts_updated": 0,
        "already_processed": 0, "no_contact_linked": 0,
        "companies_linked": 0, "company_stages_updated": 0,
        "meeting_owners_set": 0,
        "errors": 0, "mode": mode,
    }

    # ── Calendar Mode: fetch events from Google Calendar → create in Notion ──
    if args.calendar:
        logger.info("Step 1: Pre-loading contacts for calendar matching...")
        contact_lookup = preload_contact_emails()
        if not contact_lookup:
            logger.warning("No contacts with emails found. Nothing to match.")
        else:
            logger.info("Step 2: Pre-loading existing meetings (dedup)...")
            existing_meetings = preload_existing_meetings()

            logger.info("Step 3: Fetching Google Calendar events...")
            service = get_calendar_service()
            if service:
                events = fetch_calendar_events(service, days=args.days)
                if events:
                    logger.info(f"Step 4: Processing {len(events)} events...")
                    cal_stats = process_calendar_events(
                        events, contact_lookup, existing_meetings,
                        dry_run=args.dry_run, limit=args.limit,
                    )
                    stats["calendar_events_scanned"] = cal_stats.get("events_scanned", 0)
                    stats["calendar_meetings_created"] = cal_stats.get("created", 0)
                    stats["contacts_updated"] += cal_stats.get("contacts_updated", 0)
                    stats["errors"] += cal_stats.get("errors", 0)
                else:
                    logger.info("No calendar events found in time range.")
            else:
                logger.warning(
                    "Calendar service unavailable. "
                    "Set GOOGLE_CALENDAR_CREDENTIALS in .env. "
                    "Falling back to Notion-native mode."
                )

    # ── Notion-Native Mode: process meetings already in Notion ──────────────
    logger.info(f"{'Step 5' if args.calendar else 'Step 1'}: Processing Notion meetings (last {args.days} days)...")
    meetings = fetch_unprocessed_meetings(days=args.days)
    stats["meetings_scanned"] = len(meetings)

    if meetings:
        logger.info(f"{'Step 6' if args.calendar else 'Step 2'}: Updating contacts from {len(meetings)} meetings...")
        notion_stats = process_notion_meetings(
            meetings, dry_run=args.dry_run, limit=args.limit,
        )
        stats["contacts_updated"] += notion_stats.get("contacts_updated", 0)
        stats["already_processed"] = notion_stats.get("already_processed", 0)
        stats["no_contact_linked"] = notion_stats.get("no_contact_linked", 0)
        stats["companies_linked"] = notion_stats.get("companies_linked", 0)
        stats["company_stages_updated"] = notion_stats.get("company_stages_updated", 0)
        stats["meeting_owners_set"] = notion_stats.get("meeting_owners_set", 0)
        stats["errors"] += notion_stats.get("errors", 0)
    else:
        logger.info("No meetings found in Notion for this period.")

    # Save stats
    elapsed = time.time() - start_time
    stats["runtime_seconds"] = round(elapsed, 1)
    stats["timestamp"] = datetime.now(timezone.utc).isoformat()

    save_meeting_stats(stats, SCRIPT_DIR)

    # Summary
    logger.info("")
    logger.info("=" * 50)
    logger.info(f"MEETING TRACKER v2.0 SUMMARY ({mode})")
    logger.info(f"  Meetings scanned:       {stats['meetings_scanned']}")
    if args.calendar:
        logger.info(f"  Calendar events:        {stats.get('calendar_events_scanned', 0)}")
        logger.info(f"  Meetings created:       {stats.get('calendar_meetings_created', 0)}")
    logger.info(f"  Contacts updated:       {stats['contacts_updated']}")
    logger.info(f"  Already processed:      {stats['already_processed']}")
    logger.info(f"  No contact linked:      {stats['no_contact_linked']}")
    logger.info(f"  Companies auto-linked:  {stats['companies_linked']}")
    logger.info(f"  Company stages updated: {stats['company_stages_updated']}")
    logger.info(f"  Meeting owners set:     {stats['meeting_owners_set']}")
    logger.info(f"  Errors:                 {stats['errors']}")
    logger.info(f"  Runtime:                {elapsed:.1f}s")
    logger.info("=" * 50)


if __name__ == "__main__":
    main()
