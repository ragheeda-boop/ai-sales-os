#!/usr/bin/env python3
"""
AI Sales OS — Meeting Analyzer v1.0

AI-powered meeting analysis engine. Reads meetings with notes but no Outcome,
analyzes them via Claude API, and writes structured intelligence back to Notion.

Two modes:
  1. Auto mode (default): Scans Notion Meetings DB for unanalyzed meetings,
     sends notes to Claude API, writes structured output back.
  2. Interactive mode (--text): Analyze text directly from CLI input.

Data Flow:
  Notion Meeting (with notes) → Claude API analysis → Structured JSON output
  → Update Meeting (Outcome, Key Takeaways, Next Steps, Decision Made)
  → Update Contact (Stage, Last Contacted, Contact Responded)
  → Create Task (if follow-up needed)
  → Flag Opportunity (if buying signals detected)

Usage:
    python meeting_analyzer.py                # analyze all unprocessed meetings
    python meeting_analyzer.py --dry-run      # preview without writing
    python meeting_analyzer.py --limit 5      # max meetings to process
    python meeting_analyzer.py --days 7       # scan last N days (default: 7)

Requires: ANTHROPIC_API_KEY in .env (Claude API)
"""
import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import sys
import json
import logging
import time
import argparse
from datetime import datetime, timezone
from typing import Dict, List
from dotenv import load_dotenv

load_dotenv()

sys.path.insert(0, os.path.dirname(__file__))

# ─── Logging (MUST be before sub-module imports) ────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(os.path.dirname(os.path.abspath(__file__)), "meeting_analyzer.log"), encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)

# ─── Config ──────────────────────────────────────────────────────────────────

NOTION_DATABASE_ID_MEETINGS = os.getenv("NOTION_DATABASE_ID_MEETINGS")
NOTION_DATABASE_ID_TASKS = os.getenv("NOTION_DATABASE_ID_TASKS")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# ─── Sub-module imports ──────────────────────────────────────────────────────

from analyzer_claude import (
    ANALYSIS_PROMPT,
    CLAUDE_MODEL,
    CLAUDE_MAX_TOKENS,
    analyze_meeting_with_claude,
)
from analyzer_fetcher import (
    fetch_unanalyzed_meetings,
)
from analyzer_payloads import (
    update_meeting_with_analysis,
    update_contact_from_analysis,
)
from analyzer_tasks import (
    create_follow_up_task,
)
from analyzer_stats import (
    save_analyzer_stats,
)


# ─── Main Pipeline ───────────────────────────────────────────────────────────

def process_meeting(meeting: Dict, dry_run: bool = False) -> Dict:
    """Full pipeline for one meeting: analyze → update meeting → update contact → create task."""
    result = {
        "analyzed": False,
        "meeting_updated": False,
        "contacts_updated": 0,
        "task_created": False,
        "opportunity_flagged": False,
    }

    logger.info(f"Analyzing: '{meeting['title']}' ({meeting['scheduled']})")

    # Step 1: AI Analysis
    analysis = analyze_meeting_with_claude(meeting)
    if not analysis:
        logger.warning(f"  Could not analyze meeting '{meeting['title']}'")
        return result

    result["analyzed"] = True

    # Step 2: Update Meeting record
    success = update_meeting_with_analysis(meeting["page_id"], analysis, dry_run)
    result["meeting_updated"] = success

    # Step 3: Update linked contacts
    for contact_id in meeting.get("contact_ids", []):
        if update_contact_from_analysis(contact_id, analysis, dry_run):
            result["contacts_updated"] += 1

    # Step 4: Create follow-up task
    result["task_created"] = create_follow_up_task(
        analysis, meeting["title"],
        meeting.get("contact_ids", []),
        meeting.get("company_ids", []),
        dry_run,
    )

    # Step 5: Flag opportunity signal
    if analysis.get("opportunity_signal"):
        result["opportunity_flagged"] = True
        deal_value = analysis.get("estimated_deal_value")
        logger.info(f"  💰 OPPORTUNITY SIGNAL detected"
                     f"{f' — est. ${deal_value:,.0f}' if deal_value else ''}")

    return result


# ─── Main ────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="AI Sales OS — Meeting Analyzer v1.0")
    parser.add_argument("--dry-run", action="store_true", help="Preview without writing")
    parser.add_argument("--days", type=int, default=7, help="Scan last N days (default: 7)")
    parser.add_argument("--limit", type=int, default=10, help="Max meetings to analyze")
    args = parser.parse_args()

    logger.info("=" * 70)
    logger.info(f"MEETING ANALYZER v1.0 | Days: {args.days} | Dry Run: {args.dry_run}")
    logger.info("=" * 70)

    start_time = time.time()

    if not NOTION_DATABASE_ID_MEETINGS:
        logger.error("NOTION_DATABASE_ID_MEETINGS not set. Add to .env.")
        sys.exit(1)

    if not ANTHROPIC_API_KEY:
        logger.error("ANTHROPIC_API_KEY not set. Add to .env for AI analysis.")
        sys.exit(1)

    # Fetch unanalyzed meetings
    meetings = fetch_unanalyzed_meetings(days=args.days)

    if not meetings:
        logger.info("No unanalyzed meetings found.")
        stats = {
            "meetings_found": 0, "analyzed": 0, "meetings_updated": 0,
            "contacts_updated": 0, "tasks_created": 0, "opportunities_flagged": 0,
            "errors": 0, "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    else:
        # Process each meeting
        stats = {
            "meetings_found": len(meetings),
            "analyzed": 0,
            "meetings_updated": 0,
            "contacts_updated": 0,
            "tasks_created": 0,
            "opportunities_flagged": 0,
            "errors": 0,
        }

        for i, meeting in enumerate(meetings[:args.limit]):
            logger.info(f"\n--- Meeting {i+1}/{min(len(meetings), args.limit)} ---")
            result = process_meeting(meeting, dry_run=args.dry_run)

            if result["analyzed"]:
                stats["analyzed"] += 1
            else:
                stats["errors"] += 1

            if result["meeting_updated"]:
                stats["meetings_updated"] += 1
            stats["contacts_updated"] += result["contacts_updated"]
            if result["task_created"]:
                stats["tasks_created"] += 1
            if result["opportunity_flagged"]:
                stats["opportunities_flagged"] += 1

            # Rate limit between API calls
            time.sleep(1)

        stats["timestamp"] = datetime.now(timezone.utc).isoformat()

    # Save stats
    elapsed = time.time() - start_time
    stats["runtime_seconds"] = round(elapsed, 1)
    save_analyzer_stats(stats, SCRIPT_DIR)

    # Summary
    logger.info("")
    logger.info("=" * 50)
    logger.info("MEETING ANALYZER SUMMARY")
    logger.info(f"  Meetings found:       {stats['meetings_found']}")
    logger.info(f"  Successfully analyzed: {stats['analyzed']}")
    logger.info(f"  Meetings updated:      {stats['meetings_updated']}")
    logger.info(f"  Contacts updated:      {stats['contacts_updated']}")
    logger.info(f"  Tasks created:         {stats['tasks_created']}")
    logger.info(f"  Opportunities flagged: {stats['opportunities_flagged']}")
    logger.info(f"  Errors:                {stats['errors']}")
    logger.info(f"  Runtime:               {elapsed:.1f}s")
    logger.info("=" * 50)


if __name__ == "__main__":
    main()
