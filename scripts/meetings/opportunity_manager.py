#!/usr/bin/env python3
"""
AI Sales OS — Opportunity Manager v2.0 (Company-Centric)

Orchestrator module — delegates to extracted sub-modules for fetching,
payload building, stage updates, stale deal detection, and stats persistence.

Closes the revenue loop: Meetings → Opportunities → Pipeline Tracking.
v2.0: ONE active Opportunity per Company (not per Contact).

What it does:
  1. Reads Meetings with Outcome="Positive" that have no linked Opportunity
  2. Groups meetings by Company (not Contact)
  3. Checks if Company already has an open Opportunity → update it
  4. If not → creates ONE Opportunity per Company (with all stakeholders)
  5. Advances existing Opportunity stages based on new meeting types
  6. Detects stale deals (no update in 14+ days) → creates follow-up tasks
  7. Updates Contact fields: Opportunity Created=True

Company-Centric Rules:
  - One active Opportunity per Company (enforced)
  - Opportunity named: "Company Name — Stage" (not Contact Name)
  - Stakeholder Contacts = all contacts involved in meetings
  - Task Owner = Primary Company Owner
  - Buying Committee Size = count of unique stakeholder contacts

Usage:
    python opportunity_manager.py                  # run full cycle
    python opportunity_manager.py --dry-run        # preview without writing
    python opportunity_manager.py --limit 20       # limit creations
    python opportunity_manager.py --stale-only     # only check stale deals
"""
import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import sys
import json
import logging
import time
import argparse
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Set, Tuple
from dotenv import load_dotenv

load_dotenv()

sys.path.insert(0, os.path.dirname(__file__))
from core.notion_helpers import (
    NOTION_DATABASE_ID_CONTACTS,
    NOTION_DATABASE_ID_COMPANIES,
    rate_limiter,
    notion_request,
    create_page,
    update_page,
    NOTION_BASE_URL,
)
from core.constants import (
    # Contact fields
    FIELD_FULL_NAME, FIELD_EMAIL, FIELD_LEAD_SCORE, FIELD_LEAD_TIER,
    FIELD_SENIORITY, FIELD_OPPORTUNITY_CREATED, FIELD_COMPANY_RELATION,
    FIELD_CONTACT_OWNER,
    # Reply Intelligence downstream inputs (P1-C patch)
    FIELD_AI_CLOSE_PROBABILITY,
    # Company fields
    FIELD_COMPANY_NAME, FIELD_PRIMARY_COMPANY_OWNER, FIELD_COMPANY_STAGE,
    COMPANY_STAGE_OPPORTUNITY,
    # Meeting fields
    FIELD_MEETING_TITLE, FIELD_MEETING_TYPE, FIELD_MEETING_OUTCOME,
    FIELD_MEETING_CONTACT, FIELD_MEETING_COMPANY, FIELD_MEETING_OPPORTUNITY,
    FIELD_MEETING_NEXT_STEPS, FIELD_MEETING_SCHEDULED_DATE,
    MEETING_OUTCOME_POSITIVE, MEETING_OUTCOME_NEGATIVE, MEETING_OUTCOME_NO_SHOW,
    # Opportunity fields
    FIELD_OPP_NAME, FIELD_OPP_STAGE, FIELD_OPP_DEAL_HEALTH,
    FIELD_OPP_PROBABILITY, FIELD_OPP_NEXT_ACTION, FIELD_OPP_CONTACT,
    FIELD_OPP_COMPANY, FIELD_OPP_RECORD_SOURCE, FIELD_OPP_EXPECTED_CLOSE,
    FIELD_OPP_STAKEHOLDER_CONTACTS,
    FIELD_OPP_COMPANY_OWNER_SNAPSHOT, FIELD_OPP_BUYING_COMMITTEE_SIZE,
    FIELD_OPP_DECISION_MAKER_IDENTIFIED, FIELD_OPP_REVENUE_PRIORITY,
    OPP_STAGE_DISCOVERY, OPP_STAGE_PROPOSAL, OPP_STAGE_NEGOTIATION,
    OPP_STAGE_CLOSED_WON, OPP_STAGE_CLOSED_LOST,
    OPP_HEALTH_GREEN, OPP_HEALTH_YELLOW, OPP_HEALTH_RED,
    STAGE_ADVANCE_MAP, STAGE_PROBABILITY, STALE_DEAL_DAYS,
    # Stage conflict guards
    STAGE_TERMINAL, is_stage_regression,
    # Task fields
    FIELD_TASK_TITLE, FIELD_TASK_PRIORITY, FIELD_TASK_STATUS,
    FIELD_TASK_DUE_DATE, FIELD_TASK_TYPE, FIELD_TASK_CONTACT,
    FIELD_TASK_COMPANY, FIELD_TASK_OPPORTUNITY, FIELD_TASK_CONTEXT,
    FIELD_TASK_EXPECTED_OUTCOME, FIELD_TASK_AUTO_CREATED,
    FIELD_TASK_AUTOMATION_TYPE, FIELD_TASK_OWNER, FIELD_OWNER_SOURCE,
    TASK_STATUS_NOT_STARTED,
    # Score tiers
    TIER_HOT, TIER_WARM,
)

# ─── Imports from extracted modules ───────────────────────────────────────────
from opp_fetcher import (
    fetch_positive_meetings_without_opportunity,
    fetch_company_info,
    fetch_contact_info,
    fetch_existing_opportunities_for_companies,
    fetch_open_opportunities,
)
from opp_payloads import (
    create_opportunity,
    link_meeting_to_opportunity,
    update_contact_opportunity_created,
)
from opp_stage_updater import (
    update_company_stage_to_opportunity,
    advance_opportunity_stage,
    update_opportunity_stakeholders,
)
from opp_stale import detect_stale_deals, create_stale_deal_task
from opp_stats import save_opportunity_stats

# ─── Config ──────────────────────────────────────────────────────────────────

NOTION_DATABASE_ID_MEETINGS = os.getenv("NOTION_DATABASE_ID_MEETINGS")
NOTION_DATABASE_ID_OPPORTUNITIES = os.getenv("NOTION_DATABASE_ID_OPPORTUNITIES")
NOTION_DATABASE_ID_TASKS = os.getenv("NOTION_DATABASE_ID_TASKS")
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# ─── Logging ─────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(os.path.dirname(os.path.abspath(__file__)), "opportunity_manager.log"), encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)


# ─── Grouping ────────────────────────────────────────────────────────────────

def group_meetings_by_company(meetings: List[Dict]) -> Dict[str, List[Dict]]:
    """
    Group meetings by company_id. Meetings without a company
    are grouped under their first contact's company (fetched from Notion).
    v2.0: Company is the primary grouping entity.
    """
    company_meetings: Dict[str, List[Dict]] = {}

    for meeting in meetings:
        company_id = None

        if meeting.get("company_ids"):
            company_id = meeting["company_ids"][0]
        elif meeting.get("contact_ids"):
            contact_id = meeting["contact_ids"][0]
            try:
                resp = notion_request("GET", f"{NOTION_BASE_URL}/pages/{contact_id}")
                props = resp.json().get("properties", {})
                comp_rel = props.get(FIELD_COMPANY_RELATION, {}).get("relation", [])
                if comp_rel:
                    company_id = comp_rel[0]["id"]
            except Exception as e:
                logger.warning(f"Could not resolve company for contact {contact_id}: {e}")

        if not company_id:
            logger.warning(f"Skipping meeting '{meeting['title']}' — no company resolvable")
            continue

        if not meeting.get("company_ids"):
            meeting["company_ids"] = [company_id]

        company_meetings.setdefault(company_id, []).append(meeting)

    return company_meetings


# ─── Main Pipeline ───────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="AI Sales OS — Opportunity Manager v2.0 (Company-Centric)")
    parser.add_argument("--dry-run", action="store_true", help="Preview without writing")
    parser.add_argument("--limit", type=int, default=50, help="Max opportunities to create")
    parser.add_argument("--stale-only", action="store_true", help="Only check for stale deals")
    args = parser.parse_args()

    logger.info("=" * 70)
    logger.info(f"OPPORTUNITY MANAGER v2.0 (Company-Centric) | Dry Run: {args.dry_run}")
    logger.info("=" * 70)

    start_time = time.time()

    if not NOTION_DATABASE_ID_OPPORTUNITIES:
        logger.error("NOTION_DATABASE_ID_OPPORTUNITIES not set. Add to .env.")
        sys.exit(1)

    stats = {
        "meetings_found": 0,
        "companies_with_meetings": 0,
        "opps_created": 0,
        "opps_advanced": 0,
        "contacts_updated": 0,
        "skipped_existing": 0,
        "stakeholders_updated": 0,
        "company_stages_updated": 0,
        "stale_deals": 0,
        "stale_tasks": 0,
        "errors": 0,
    }

    # ── Part 1: Create/Update Opportunities from Positive Meetings ──

    if not args.stale_only:
        logger.info("Part 1: Processing positive meetings → opportunities (Company-Centric)...")

        meetings = fetch_positive_meetings_without_opportunity()
        stats["meetings_found"] = len(meetings)

        if meetings:
            company_meetings = group_meetings_by_company(meetings)
            stats["companies_with_meetings"] = len(company_meetings)
            logger.info(f"  Grouped into {len(company_meetings)} companies")

            company_ids = list(company_meetings.keys())
            existing_opps = fetch_existing_opportunities_for_companies(company_ids)

            processed = 0
            for company_id, comp_meetings in company_meetings.items():
                if processed >= args.limit:
                    break

                all_contact_ids = []
                for m in comp_meetings:
                    for cid in m.get("contact_ids", []):
                        if cid not in all_contact_ids:
                            all_contact_ids.append(cid)

                if not all_contact_ids:
                    logger.warning(f"  Skipping company {company_id} — no contacts in meetings")
                    continue

                stakeholder_infos = []
                for cid in all_contact_ids:
                    info = fetch_contact_info(cid)
                    if info:
                        stakeholder_infos.append(info)

                scored_contacts = sorted(
                    zip(all_contact_ids, stakeholder_infos),
                    key=lambda x: x[1].get("score", 0) if x[1] else 0,
                    reverse=True,
                )
                all_contact_ids = [c[0] for c in scored_contacts]
                stakeholder_infos = [c[1] for c in scored_contacts]

                existing = existing_opps.get(company_id)

                if existing:
                    stats["skipped_existing"] += 1
                    opp_id = existing["opp_id"]
                    current_stage = existing["stage"]

                    logger.info(
                        f"  Company {company_id} already has opportunity {opp_id} "
                        f"(Stage: {current_stage}) — checking advancement"
                    )

                    for m in comp_meetings:
                        mt = m.get("meeting_type", "")
                        if mt:
                            advanced = advance_opportunity_stage(
                                opp_id, current_stage, mt, dry_run=args.dry_run
                            )
                            if advanced:
                                stats["opps_advanced"] += 1
                                target = STAGE_ADVANCE_MAP.get(mt, current_stage)
                                current_stage = target
                                break

                    updated = update_opportunity_stakeholders(
                        opp_id, all_contact_ids, existing.get("contact_ids", []),
                        dry_run=args.dry_run,
                    )
                    if updated:
                        stats["stakeholders_updated"] += 1

                    for m in comp_meetings:
                        link_meeting_to_opportunity(m["page_id"], opp_id, args.dry_run)

                    for cid in all_contact_ids:
                        if update_contact_opportunity_created(cid, args.dry_run):
                            stats["contacts_updated"] += 1

                    continue

                company_info = fetch_company_info(company_id)

                opp_id = create_opportunity(
                    company_id=company_id,
                    company_info=company_info,
                    meetings=comp_meetings,
                    all_contact_ids=all_contact_ids,
                    stakeholder_infos=stakeholder_infos,
                    dry_run=args.dry_run,
                )

                if opp_id:
                    stats["opps_created"] += 1
                    processed += 1

                    for m in comp_meetings:
                        link_meeting_to_opportunity(m["page_id"], opp_id, args.dry_run)

                    for cid in all_contact_ids:
                        if update_contact_opportunity_created(cid, args.dry_run):
                            stats["contacts_updated"] += 1

                    if update_company_stage_to_opportunity(company_id, args.dry_run):
                        stats["company_stages_updated"] += 1
                else:
                    stats["errors"] += 1

    # ── Part 2: Detect Stale Deals ──

    logger.info("Part 2: Checking for stale deals...")
    open_opps = fetch_open_opportunities()
    stale_stats = detect_stale_deals(open_opps, dry_run=args.dry_run)
    stats["stale_deals"] = stale_stats["stale_count"]
    stats["stale_tasks"] = stale_stats["tasks_created"]

    # Save stats
    elapsed = time.time() - start_time
    stats["runtime_seconds"] = round(elapsed, 1)
    stats["timestamp"] = datetime.now(timezone.utc).isoformat()

    save_opportunity_stats(stats, SCRIPT_DIR)

    # Summary
    logger.info("")
    logger.info("=" * 50)
    logger.info("OPPORTUNITY MANAGER v2.0 SUMMARY")
    logger.info(f"  Positive meetings found:   {stats['meetings_found']}")
    logger.info(f"  Companies with meetings:   {stats['companies_with_meetings']}")
    logger.info(f"  Opportunities created:     {stats['opps_created']}")
    logger.info(f"  Opportunities advanced:    {stats['opps_advanced']}")
    logger.info(f"  Skipped (existing opp):    {stats['skipped_existing']}")
    logger.info(f"  Stakeholders updated:      {stats['stakeholders_updated']}")
    logger.info(f"  Company stages updated:    {stats['company_stages_updated']}")
    logger.info(f"  Contacts updated:          {stats['contacts_updated']}")
    logger.info(f"  Stale deals detected:      {stats['stale_deals']}")
    logger.info(f"  Stale deal tasks:          {stats['stale_tasks']}")
    logger.info(f"  Errors:                    {stats['errors']}")
    logger.info(f"  Runtime:                   {elapsed:.1f}s")
    logger.info("=" * 50)


if __name__ == "__main__":
    main()
