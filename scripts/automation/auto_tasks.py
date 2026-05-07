#!/usr/bin/env python3
"""
AI Sales OS — Action Engine v4.0 (V12 Open Intent Gated)

Creates tasks in Notion at the COMPANY level using CPS Priority Tier,
plus CONTACT-level "Open-Intent" tasks driven by the V12 Signal Hierarchy.

v4.0 Changes (V12 Signal Hierarchy — Day 3, 2026-04-20):
- New Step 7: Open Intent Engine — picks up contacts whose open/click
  engagement has fired Open Intent Tier L2/L3/L4 or Multi-Open Triggered,
  and creates a per-contact task within 2h/4h/24h SLA.
- Channel derives from `Recommended Next Channel` (Call/WhatsApp/Email/LinkedIn)
  so a hot opener routes to the right channel automatically.
- Per-contact dedup with a 72h window — one Open-Intent task per contact
  per 3-day rolling window, regardless of whether other tasks exist.
- All existing v3.0 paths (CPS, Legacy Fallback, Channel Rules 1/2/3) unchanged.

v3.0 Changes (CPS-Driven — retained):
- Task routing driven by Company Priority Score (CPS) Priority Tier
- P1 → Urgent Call / Strategic Email (based on AI Action Type)
- P2 → Follow-up / Scheduled Call (based on AI Action Type)
- P3 → No task created
- AI Call Hook + Priority Reason + CPS included in task description
- Fallback to Lead Score-based rules when CPS not yet computed

Usage:
    python auto_tasks.py                    # create tasks for all eligible companies + open-intent
    python auto_tasks.py --dry-run          # show what would be created without writing
    python auto_tasks.py --limit 20         # limit to first N companies (for testing)
    python auto_tasks.py --mark-overdue     # only check and log overdue tasks
    python auto_tasks.py --skip-open-intent # run v3.0 only (no Step 7)
    python auto_tasks.py --only-open-intent # run Step 7 only (skip CPS + Rule 3)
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
from collections import defaultdict
from dotenv import load_dotenv

load_dotenv()

sys.path.insert(0, os.path.dirname(__file__))
from core.notion_helpers import (
    NOTION_DATABASE_ID_CONTACTS,
    rate_limiter,
    notion_request,
    NOTION_BASE_URL,
)
from core.constants import (
    FIELD_LEAD_SCORE, FIELD_LEAD_TIER, FIELD_ACTION_READY,
    FIELD_DO_NOT_CALL, FIELD_OUTREACH_STATUS, FIELD_SENIORITY,
    FIELD_COUNTRY, FIELD_FULL_NAME, FIELD_APOLLO_CONTACT_ID,
    FIELD_CONTACT_OWNER,
    # Phone + email fields (Rules 1 & 2 — channel selection)
    FIELD_EMAIL, FIELD_WORK_PHONE, FIELD_MOBILE_PHONE, FIELD_HOME_PHONE,
    FIELD_CORPORATE_PHONE, FIELD_OTHER_PHONE,
    # Engagement signals (Rule 3 — opened-no-reply detection)
    FIELD_EMAIL_OPENED, FIELD_EMAIL_OPEN_COUNT, FIELD_REPLIED,
    FIELD_TASK_TITLE, FIELD_TASK_PRIORITY, FIELD_TASK_STATUS,
    FIELD_TASK_DUE_DATE, FIELD_TASK_TYPE, FIELD_TASK_CONTACT,
    FIELD_TASK_COMPANY, FIELD_TASK_CONTEXT, FIELD_TASK_DESCRIPTION,
    FIELD_TASK_EXPECTED_OUTCOME, FIELD_TASK_AUTO_CREATED,
    FIELD_TASK_AUTOMATION_TYPE, FIELD_TASK_TRIGGER_RULE,
    FIELD_TASK_OWNER, FIELD_OWNER_SOURCE, FIELD_COMPANY_STAGE_AT_CREATION,
    FIELD_PRIMARY_COMPANY_OWNER,
    TIER_HOT, TIER_WARM, TIER_COLD,
    SCORE_HOT, SCORE_WARM,
    SLA_HOT_HOURS, SLA_WARM_HIGH_HOURS, SLA_WARM_HOURS,
    OUTREACH_BLOCKED,
    # AI Sales Actions (Apollo-driven overrides)
    FIELD_AI_ACTION_TYPE, FIELD_AI_PRIORITY, FIELD_AI_URGENCY,
    FIELD_AI_SIGNAL, FIELD_AI_PAIN_SUMMARY, FIELD_AI_TARGET_ROLE,
    FIELD_AI_CALL_HOOK,
    AI_ACTION_CALL, AI_ACTION_EMAIL, AI_ACTION_SEQUENCE, AI_ACTION_NONE,
    AI_PRIORITY_P1, AI_PRIORITY_P2, AI_PRIORITY_P3,
    # Reply Intelligence downstream inputs (P1-C patch)
    FIELD_AI_CLOSE_PROBABILITY, FIELD_AI_NEXT_ACTION, FIELD_AI_REPLY_STATUS,
    # CPS Decision Layer fields (v3.0)
    FIELD_COMPANY_PRIORITY_SCORE, FIELD_PRIORITY_TIER, FIELD_BEST_CONTACT,
    FIELD_NEXT_ACTION as CPS_FIELD_NEXT_ACTION, FIELD_PRIORITY_REASON,
    FIELD_ACTION_OWNER, FIELD_ACTION_SLA,
    PRIORITY_P1, PRIORITY_P2, PRIORITY_P3,
    CPS_TIER_P1, CPS_TIER_P2,
    # Pipeline Orchestration guards (v1.0)
    FIELD_ROUTING_AUTHORITY, FIELD_PRIMARY_PIPELINE, FIELD_EXECUTION_MODE,
    FIELD_PREFERRED_CHANNEL, FIELD_CONFLICT_STATUS,
    ROUTING_AUTH_APOLLO_AUTO, ROUTING_AUTH_CONFLICT_HOLD,
    PRIMARY_PIPELINE_APOLLO,
    EXEC_MODE_PAUSED, EXEC_MODE_MANUAL,
    CHANNEL_EMAIL, CHANNEL_WHATSAPP, CHANNEL_PHONE,
    CONFLICT_STATUS_MULTI_SRC, CONFLICT_STATUS_UNDER_REVIEW,
    # V12 Signal Hierarchy — Open-to-Action Engine (v4.0)
    FIELD_LAST_OPENED_AT, FIELD_CLICK_SIGNAL, FIELD_LAST_CLICKED_AT,
    FIELD_CLICK_TARGET,
    FIELD_OPEN_INTENT_TIER, FIELD_OPEN_INTENT_SCORE,
    FIELD_SILENT_INTEREST, FIELD_MULTI_OPEN_TRIGGERED,
    FIELD_RECOMMENDED_NEXT_CHANNEL,
    OPEN_INTENT_TIER_L0, OPEN_INTENT_TIER_L1, OPEN_INTENT_TIER_L2,
    OPEN_INTENT_TIER_L3, OPEN_INTENT_TIER_L4,
    CHANNEL_CALL, CHANNEL_LINKEDIN,
)
from task_types import (
    CPS_RULES,
    LEGACY_RULES,
    SCORE_CHANNEL_OVERRIDE_THRESHOLD,
    SAUDI_COUNTRY_VALUES,
    WHATSAPP_FOLLOWUP_RULE,
    OPEN_INTENT_SLA,
    OPEN_INTENT_PRIORITY,
    OPEN_INTENT_CHANNEL_MAP,
    OPEN_INTENT_DEFAULT_CHANNEL,
    OPEN_INTENT_DEDUP_HOURS,
    OPEN_INTENT_TASK_TYPES,
    AI_PRIORITY_TO_TASK_PRIORITY,
)
from task_dedup import get_companies_with_open_tasks
from task_orch_guard import _is_orchestration_blocked
from task_rules import get_rule, select_contact_channel, get_cps_rule, get_open_intent_rule
from task_fetcher import (
    fetch_actionable_contacts,
    fetch_opened_no_reply_contacts,
    fetch_open_intent_contacts,
    get_recent_open_intent_tasks_by_contact,
    mark_overdue_tasks,
)
from task_company_task import build_company_context, create_company_task
from task_open_intent_task import create_open_intent_task
from task_contact_parser import extract_contact_info
from task_grouping import group_contacts_by_company
from task_company_preload import (
    preload_company_owners,
    preload_company_ai_fields,
    preload_company_cps,
    fetch_company_primary_owner,
)

# ─── Config ──────────────────────────────────────────────────────────────────

NOTION_DATABASE_ID_TASKS = os.getenv("NOTION_DATABASE_ID_TASKS")
NOTION_DATABASE_ID_COMPANIES = os.getenv("NOTION_DATABASE_ID_COMPANIES")
MAX_WORKERS = 3

# ─── Logging ─────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(os.path.dirname(os.path.abspath(__file__)), "auto_tasks.log"), encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)

# ─── Rule helpers ────────────────────────────────────────────────────────────


# get_rule imported from task_rules


# Channel rules imported from task_types: SCORE_CHANNEL_OVERRIDE_THRESHOLD,
# SAUDI_COUNTRY_VALUES, WHATSAPP_FOLLOWUP_RULE

# ─── V12 Open Intent Rules (v4.0 — Signal Hierarchy Day 3) ───────────────────
# Triggered by open_intent_scorer.py outputs. Routes per-contact tasks with
# SLA driven by Open Intent Tier and channel driven by Recommended Next Channel.
#
# Tier → SLA + Priority:
#   L4 (declared / click)     → Critical, 2h
#   L3 (urgent signal)        → Critical, 4h
#   L2 (active interest)      → High,     24h
#   Multi-Open Triggered only → High,     8h  (flag fires at opens>=3 even if tier < L2)
#
# Task Type derives from Recommended Next Channel:
#   Call     → "Open-Intent Call"
#   WhatsApp → "Open-Intent WhatsApp"
#   Email    → "Open-Intent Email"
#   LinkedIn → "Open-Intent LinkedIn"
#   (missing) → "Open-Intent Call" (default)

# Open Intent constants imported from task_types: OPEN_INTENT_SLA,
# OPEN_INTENT_PRIORITY, OPEN_INTENT_CHANNEL_MAP, OPEN_INTENT_DEFAULT_CHANNEL,
# OPEN_INTENT_DEDUP_HOURS, OPEN_INTENT_TASK_TYPES


# get_open_intent_rule imported from task_rules


# select_contact_channel, get_cps_rule imported from task_rules


# fetch_actionable_contacts imported from task_fetcher

# ─── Extract Contact Fields ──────────────────────────────────────────────────

# extract_contact_info imported from task_contact_parser


# ─── Pipeline Orchestration Guard (v1.0) ─────────────────────────────────────

# _is_orchestration_blocked imported from task_orch_guard


# ─── Group Contacts by Company ──────────────────────────────────────────────

# group_contacts_by_company imported from task_grouping


# ─── Preload Company Owners (FIX L-01: eliminates N+1 API calls) ────────────

# preload_company_owners, preload_company_ai_fields, preload_company_cps
# fetch_company_primary_owner imported from task_company_preload


# ─── Build Task Context ──────────────────────────────────────────────────────

# build_company_context, create_company_task imported from task_company_task

# ─── Create Task (Company-Centric) ──────────────────────────────────────────


# create_company_task imported from task_company_task

# fetch_opened_no_reply_contacts, fetch_open_intent_contacts imported from task_fetcher

# fetch_opened_no_reply_contacts, fetch_open_intent_contacts imported from task_fetcher

# get_recent_open_intent_tasks_by_contact imported from task_fetcher

# get_recent_open_intent_tasks_by_contact imported from task_fetcher


# create_open_intent_task imported from task_open_intent_task

# mark_overdue_tasks imported from task_fetcher


# mark_overdue_tasks imported from task_fetcher


# ─── Main ────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="AI Sales OS — Action Engine v4.0 (V12 Open Intent Gated)"
    )
    parser.add_argument("--dry-run", action="store_true", help="Show what would be created without writing")
    parser.add_argument("--limit", type=int, default=None, help="Limit to first N companies")
    parser.add_argument("--mark-overdue", action="store_true", help="Only check and mark overdue tasks")
    parser.add_argument("--skip-open-intent", action="store_true",
                        help="Skip Step 7 (V12 Open Intent) — run v3.0 paths only")
    parser.add_argument("--only-open-intent", action="store_true",
                        help="Run Step 7 only (skip CPS + Rule 3) — surgical Open-Intent backfill")
    args = parser.parse_args()

    if args.skip_open_intent and args.only_open_intent:
        parser.error("--skip-open-intent and --only-open-intent are mutually exclusive")

    logger.info("=" * 70)
    logger.info(
        f"ACTION ENGINE v4.0 (V12 Open Intent Gated) | "
        f"Dry Run: {args.dry_run} | Limit: {args.limit or 'ALL'} | "
        f"Open-Intent: {'only' if args.only_open_intent else ('skip' if args.skip_open_intent else 'yes')}"
    )
    logger.info("=" * 70)

    start_time = time.time()

    # Step 0: Mark overdue tasks
    logger.info("Step 0: Checking overdue tasks...")
    mark_overdue_tasks()

    if args.mark_overdue:
        logger.info("--mark-overdue flag set, done.")
        return

    # Unified stats dict — initialized up-front so summary always works,
    # even when Steps 1-6 are skipped (--only-open-intent).
    stats = {
        # v3.0 counters
        "companies_processed": 0,
        "tasks_created": 0,
        "skipped_open_task": 0,
        "skipped_no_company": 0,
        "skipped_p3_no_task": 0,
        "skipped_ai_action_none": 0,
        "skipped_orchestration_guard": 0,
        "cps_driven": 0,
        "legacy_fallback": 0,
        "ai_overrides_applied": 0,
        "errors": 0,
        "contacts_covered": 0,
        "p1_tasks": 0,
        "p2_tasks": 0,
        # v4.0 Open Intent counters (Step 7)
        "open_intent_tasks_created": 0,
        "open_intent_skipped_dedup": 0,
        "open_intent_skipped_no_rule": 0,
        "open_intent_skipped_orch": 0,
        "open_intent_errors": 0,
        "open_intent_l4": 0,
        "open_intent_l3": 0,
        "open_intent_l2": 0,
        "open_intent_multi_open": 0,
    }

    # Caches used by Step 7 when Steps 1-6 have run; otherwise built on-demand in Step 7
    company_owner_cache: Dict[str, Optional[str]] = {}

    if args.only_open_intent:
        logger.info("--only-open-intent flag set, skipping Steps 1-6 (CPS + Rule 3).")
        raw_contacts = []
    else:
        # Step 1: Fetch ALL actionable contacts
        logger.info("Step 1: Fetching Action Ready contacts...")
        raw_contacts = fetch_actionable_contacts()

    # Gate Steps 2-6: only run if we actually have v3.0 contacts to process.
    # Step 7 (Open Intent) runs independently and has its own fetch.
    run_v3_steps = bool(raw_contacts) and not args.only_open_intent

    if not run_v3_steps and not args.only_open_intent:
        logger.info("No Action Ready contacts found. Skipping Steps 2-6.")

    # Step 2: Extract info and filter
    logger.info("Step 2: Extracting contact info and filtering...")
    contacts_info = []
    filtered_blocked = 0

    filtered_orch = 0
    for page in raw_contacts:
        info = extract_contact_info(page)

        # Skip DNC or blocked outreach
        if info["dnc"] or info["outreach_status"] in OUTREACH_BLOCKED:
            filtered_blocked += 1
            continue

        # ── Pipeline Orchestration Guard (v1.0) ──────────────────────────────
        # Skip contacts that belong to non-Apollo pipelines or have conflicts.
        # This prevents email-sequence automation from firing on Engineering Offices
        # (WhatsApp-first) or Contractors (call-first) contacts.
        # SAFE: passes through ALL contacts when orchestration fields are empty
        # (i.e., orchestrator has not yet been run — backwards-compatible).
        blocked, block_reason = _is_orchestration_blocked(info)
        if blocked:
            filtered_orch += 1
            logger.debug(f"  [Orch Guard] Skipping {info['name'][:35]}: {block_reason}")
            continue

        # Skip if no scoring rule applies
        rule = get_rule(info["score"])
        if not rule:
            continue

        contacts_info.append(info)

    logger.info(f"  {len(contacts_info)} contacts eligible "
                f"({filtered_blocked} blocked, {filtered_orch} orchestration-guarded)")

    # Step 3: Group by company
    logger.info("Step 3: Grouping contacts by company...")
    company_groups = group_contacts_by_company(contacts_info)
    logger.info(f"  {len(company_groups)} unique companies")

    # Step 4: Get companies with existing open tasks (company-level dedup)
    # Gated: skip the expensive tasks-DB scan when --only-open-intent
    if run_v3_steps:
        logger.info("Step 4: Checking existing open tasks (company-level dedup)...")
        open_company_tasks = get_companies_with_open_tasks()
    else:
        open_company_tasks = {}

    # Step 4b: Preload ALL company data in ONE PASS (owners + AI + CPS)
    logger.info("Step 4b: Preloading company data (single-pass: owners + AI + CPS)...")
    all_company_ids = {cid for cid in company_groups.keys() if cid != "NO_COMPANY"}
    # company_owner_cache was declared up-front in main() — just populate it here
    company_ai_cache: Dict[str, Dict] = {}
    company_cps_cache: Dict[str, Dict] = {}

    if all_company_ids:
        # Targeted preload: fetch only the companies we need (by page ID)
        # Much faster than scanning all 16K companies
        import requests as _requests
        loaded = 0
        for company_id in all_company_ids:
            rate_limiter.wait()
            try:
                resp = notion_request("GET", f"{NOTION_BASE_URL}/pages/{company_id}")
                page = resp.json()
            except Exception as e:
                logger.warning(f"Could not fetch company {company_id}: {e}")
                continue

            if True:
                pid = page["id"]
                props = page.get("properties", {})
                loaded += 1

                # ── Owner ──
                owner_sel = props.get(FIELD_PRIMARY_COMPANY_OWNER, {}).get("select")
                company_owner_cache[pid] = owner_sel.get("name") if owner_sel else None

                # ── AI Sales Actions ──
                def _select_val(field: str) -> str:
                    sel = props.get(field, {}).get("select")
                    return sel.get("name") if sel else ""

                def _rt_val(field: str) -> str:
                    rt = props.get(field, {}).get("rich_text") or []
                    return "".join(seg.get("plain_text", "") for seg in rt).strip()

                ai_entry = {
                    "ai_action_type": _select_val(FIELD_AI_ACTION_TYPE),
                    "ai_priority": _select_val(FIELD_AI_PRIORITY),
                    "ai_urgency": _select_val(FIELD_AI_URGENCY),
                    "ai_signal": _rt_val(FIELD_AI_SIGNAL),
                    "ai_pain": _rt_val(FIELD_AI_PAIN_SUMMARY),
                    "ai_target_role": _rt_val(FIELD_AI_TARGET_ROLE),
                    "ai_call_hook": _rt_val(FIELD_AI_CALL_HOOK),
                }
                if any(ai_entry.values()):
                    company_ai_cache[pid] = ai_entry

                # ── CPS ──
                tier = _select_val(FIELD_PRIORITY_TIER)
                if tier:
                    cps_val = props.get(FIELD_COMPANY_PRIORITY_SCORE, {}).get("number") or 0.0
                    company_cps_cache[pid] = {
                        "cps": cps_val,
                        "priority_tier": tier,
                        "best_contact": _rt_val(FIELD_BEST_CONTACT),
                        "next_action": _select_val(CPS_FIELD_NEXT_ACTION),
                        "priority_reason": _rt_val(FIELD_PRIORITY_REASON),
                        "action_owner": _select_val(FIELD_ACTION_OWNER),
                        "action_sla": _select_val(FIELD_ACTION_SLA),
                    }

        owners_assigned = sum(1 for v in company_owner_cache.values() if v)
        logger.info(f"  Loaded {loaded} companies (targeted fetch)")
        logger.info(f"  Owners: {owners_assigned} assigned | AI: {len(company_ai_cache)} | CPS: {len(company_cps_cache)}")

    # Step 5: Create ONE task per company (CPS-driven v3.0)
    logger.info("Step 5: Creating company-level tasks (CPS-driven v3.0)...")
    # stats was initialized up-front in main() — just carry over orchestration guard count
    stats["skipped_orchestration_guard"] = filtered_orch

    companies_processed = 0
    for company_id, company_contacts in company_groups.items():
        if args.limit and companies_processed >= args.limit:
            break

        # Best contact = highest score in this company (already sorted)
        best = company_contacts[0]

        # Skip contacts with no company link
        if company_id == "NO_COMPANY":
            stats["skipped_no_company"] += len(company_contacts)
            continue

        # ── CPS-driven rule selection (v3.0) ──
        cps_data = company_cps_cache.get(company_id)
        ai_data = company_ai_cache.get(company_id)
        ai_action_type = (ai_data.get("ai_action_type") or "").strip() if ai_data else ""
        rule = None
        rule_source = "legacy"

        if cps_data and cps_data.get("priority_tier"):
            priority_tier = cps_data["priority_tier"]
            if priority_tier == PRIORITY_P3:
                stats["skipped_p3_no_task"] += 1
                continue  # P3 → no task
            rule = get_cps_rule(priority_tier, ai_action_type)
            if rule:
                rule_source = "cps"
                stats["cps_driven"] += 1

        # Fallback to legacy score-based rules if no CPS
        if not rule:
            rule = get_rule(best["score"])
            if rule:
                rule_source = "legacy"
                stats["legacy_fallback"] += 1

        if not rule:
            continue

        # ── Channel Override: Rules 1 & 2 ────────────────────────────────────
        # Rule 1: Saudi + phone + score ≥ 70 → force Call/WhatsApp (not email)
        # Rule 2: No phone + has email → force Email (even for P1 contacts)
        rule = dict(rule)  # shallow copy — never mutate the shared CPS_RULES dict
        channel_override = select_contact_channel(best)
        if channel_override == CHANNEL_PHONE and rule.get("channel") != "Phone":
            # Escalate to phone/WhatsApp regardless of CPS default channel
            original_type = rule.get("task_type", "")
            rule["channel"] = "Phone"
            rule["action"] = "CALL"
            if rule.get("priority") == "Critical":
                rule["task_type"] = "Urgent Call"
                rule["title_template"] = "🔥📞 P1 CALL: {company} — {name}"
            else:
                rule["task_type"] = "Scheduled Call"
                rule["title_template"] = "📞 P2 CALL: {company} — {name}"
            rule["expected_outcome"] = "Call + WhatsApp — Saudi decision maker with phone, score ≥ 70"
            logger.info(
                f"  [Rule 1] {best['name']}: Saudi+phone+score≥70 → "
                f"Phone/WhatsApp (was {original_type})"
            )
            stats.setdefault("channel_rule1_applied", 0)
            stats["channel_rule1_applied"] += 1

        elif channel_override == CHANNEL_EMAIL and rule.get("channel") == "Phone":
            # Downgrade to email — contact has no phone but has email
            original_type = rule.get("task_type", "")
            rule["channel"] = "Email"
            rule["action"] = "EMAIL"
            if rule.get("priority") == "Critical":
                rule["task_type"] = "Strategic Email"
                rule["title_template"] = "🔥 P1 STRATEGIC EMAIL: {company} — {name}"
                rule["expected_outcome"] = "Send strategic email — no phone available"
            else:
                rule["task_type"] = "Follow-up"
                rule["title_template"] = "P2 FOLLOW-UP: {company} — {name}"
                rule["expected_outcome"] = "Send follow-up email — no phone available"
            logger.info(
                f"  [Rule 2] {best['name']}: no phone, has email → "
                f"Email (was {original_type})"
            )
            stats.setdefault("channel_rule2_applied", 0)
            stats["channel_rule2_applied"] += 1

        # Company-level dedup: check if company already has open task of this type
        if company_id in open_company_tasks:
            existing_types = open_company_tasks[company_id]
            if rule["task_type"] in existing_types:
                stats["skipped_open_task"] += 1
                continue

        # ── AI Sales Actions gating ──
        if ai_data:
            ai_action = (ai_data.get("ai_action_type") or "").strip()
            if ai_action == AI_ACTION_NONE:
                stats["skipped_ai_action_none"] += 1
                continue
            if ai_data.get("ai_priority"):
                stats["ai_overrides_applied"] += 1

        companies_processed += 1
        stats["companies_processed"] += 1
        stats["contacts_covered"] += len(company_contacts)

        # Track P1/P2 counts
        if cps_data and cps_data.get("priority_tier") == PRIORITY_P1:
            stats["p1_tasks"] += 1
        elif cps_data and cps_data.get("priority_tier") == PRIORITY_P2:
            stats["p2_tasks"] += 1

        # Resolve Primary Company Owner from preloaded cache
        company_owner = company_owner_cache.get(company_id)

        if args.dry_run:
            company_name = best["company_name"] or "Unknown"
            title = rule["title_template"].format(name=best["name"], company=company_name)
            cps_str = f" CPS={cps_data['cps']:.1f}" if cps_data else ""
            logger.info(
                f"  [DRY RUN] Would create: {title} | "
                f"Score: {best['score']:.0f}{cps_str} | Priority: {rule['priority']} | "
                f"Type: {rule['task_type']} ({rule_source}) | "
                f"Contacts: {len(company_contacts)}"
            )
            stats["tasks_created"] += 1
            continue

        page_id = create_company_task(
            company_id, best, company_contacts, rule, company_owner,
            ai_data=ai_data,
            cps_data=cps_data,
        )
        if page_id:
            stats["tasks_created"] += 1
            tier_label = cps_data["priority_tier"] if cps_data else rule["tier"]
            logger.info(
                f"  Task created: {best['company_name'] or 'Unknown'} | "
                f"Best: {best['name']} ({best['score']:.0f}) | "
                f"{tier_label} {rule['task_type']} | {len(company_contacts)} contacts"
            )
        else:
            stats["errors"] += 1

    # ── Step 6: WhatsApp Follow-up for opened-no-reply contacts (Rule 3) ──────
    wa_created = 0
    wa_skipped_task = 0
    wa_skipped_no_phone = 0
    wa_errors = 0

    if args.only_open_intent:
        logger.info("Step 6: SKIPPED (--only-open-intent).")
        opened_no_reply_pages = []
    else:
        logger.info("Step 6: WhatsApp follow-up for opened-no-reply contacts (Rule 3)...")
        opened_no_reply_pages = fetch_opened_no_reply_contacts()

    for page in opened_no_reply_pages:
        info = extract_contact_info(page)

        # Must have a company
        if not info["company_ids"]:
            continue
        company_id = info["company_ids"][0]

        # Skip orchestration-blocked contacts (EO / Contractor / Conflict-Hold)
        blocked, _ = _is_orchestration_blocked(info)
        if blocked:
            continue

        # Must have phone — WhatsApp requires a phone number
        if not info.get("has_phone"):
            wa_skipped_no_phone += 1
            continue

        # Company-level dedup: skip if open WhatsApp Follow-up task already exists
        if company_id in open_company_tasks and "WhatsApp Follow-up" in open_company_tasks[company_id]:
            wa_skipped_task += 1
            continue

        company_owner = company_owner_cache.get(company_id) or info.get("contact_owner")
        company_name = info["company_name"] or "Unknown"
        title = WHATSAPP_FOLLOWUP_RULE["title_template"].format(
            name=info["name"], company=company_name
        )

        if args.dry_run:
            open_count = info.get("email_open_count", 0)
            logger.info(
                f"  [DRY RUN] WA Follow-up: {title} | Opens: {open_count}"
            )
            wa_created += 1
            continue

        page_id = create_company_task(
            company_id, info, [info], WHATSAPP_FOLLOWUP_RULE, company_owner
        )
        if page_id:
            wa_created += 1
            logger.info(f"  💬 WA Follow-up created: {company_name} — {info['name']}")
        else:
            wa_errors += 1

    logger.info(
        f"  WhatsApp Follow-ups: {wa_created} created | "
        f"{wa_skipped_task} skipped (task exists) | "
        f"{wa_skipped_no_phone} skipped (no phone)"
    )
    stats["whatsapp_followups_created"] = wa_created
    stats["tasks_created"] += wa_created  # include in total

    # ── Step 7: V12 Open Intent Engine (v4.0 — additive, per-contact) ─────────
    # Fires Open-Intent tasks for contacts whose engagement has crossed the
    # Signal Hierarchy thresholds (Tier L2/L3/L4 or Multi-Open Triggered).
    # Purely additive — v3.0 paths above are untouched.
    if args.skip_open_intent:
        logger.info("Step 7: SKIPPED (--skip-open-intent).")
    else:
        logger.info("Step 7: V12 Open Intent — fetching signal-hierarchy contacts...")
        oi_raw = fetch_open_intent_contacts()

        if not oi_raw:
            logger.info("  No contacts with active Open Intent — Step 7 done.")
        else:
            # 72h per-contact dedup across Open-Intent task types
            oi_dedup = get_recent_open_intent_tasks_by_contact()

            oi_created = 0
            for page in oi_raw:
                try:
                    info = extract_contact_info(page)
                except Exception as e:
                    logger.error(f"  [OI] extract_contact_info failed: {e}")
                    stats["open_intent_errors"] += 1
                    continue

                # Never fire on DNC / blocked outreach (belt-and-suspenders —
                # fetch filter already excludes replied).
                if info["dnc"] or info["outreach_status"] in OUTREACH_BLOCKED:
                    continue

                # Pipeline Orchestration Guard — skip non-Apollo-owned pipelines
                blocked, block_reason = _is_orchestration_blocked(info)
                if blocked:
                    stats["open_intent_skipped_orch"] += 1
                    logger.debug(
                        f"  [OI Orch Guard] Skipping {info['name'][:35]}: {block_reason}"
                    )
                    continue

                # Resolve rule from Tier + Multi-Open + Recommended Channel
                rule = get_open_intent_rule(
                    tier=info.get("open_intent_tier") or "",
                    multi_open_triggered=bool(info.get("multi_open_triggered")),
                    recommended_channel=info.get("recommended_next_channel") or "",
                )
                if not rule:
                    stats["open_intent_skipped_no_rule"] += 1
                    continue

                # Contact-level dedup: one Open-Intent task per contact per
                # task_type per OPEN_INTENT_DEDUP_HOURS window
                contact_pid = info["page_id"]
                already = oi_dedup.get(contact_pid, set())
                if rule["task_type"] in already:
                    stats["open_intent_skipped_dedup"] += 1
                    logger.debug(
                        f"  [OI Dedup] {info['name'][:35]} already has "
                        f"{rule['task_type']} in last {OPEN_INTENT_DEDUP_HOURS}h"
                    )
                    continue

                # Resolve company owner — prefer preloaded cache (Steps 4b/5),
                # fall back to contact_owner when --only-open-intent ran
                company_owner: Optional[str] = None
                company_ids = info.get("company_ids") or []
                if company_ids:
                    cid = company_ids[0]
                    company_owner = company_owner_cache.get(cid)

                tier_key = rule.get("tier", "")
                if args.dry_run:
                    logger.info(
                        f"  [DRY RUN] OI {tier_key:<10} | {rule['task_type']:<22} | "
                        f"SLA {rule['sla_hours']:>2}h | {info['name'][:30]:<30} "
                        f"@ {(info.get('company_name') or '—')[:25]}"
                    )
                    oi_created += 1
                else:
                    task_id = create_open_intent_task(info, rule, company_owner)
                    if task_id:
                        oi_created += 1
                        logger.info(
                            f"  [OI ✓] {tier_key:<10} | {rule['task_type']:<22} | "
                            f"{info['name'][:30]:<30} @ "
                            f"{(info.get('company_name') or '—')[:25]} "
                            f"(task={task_id[:8]})"
                        )
                        # Update in-memory dedup so a second engagement in the
                        # same run doesn't create a duplicate
                        oi_dedup.setdefault(contact_pid, set()).add(rule["task_type"])
                    else:
                        stats["open_intent_errors"] += 1

                # Per-tier counters (fire even in dry-run so summary reflects intent)
                if tier_key == OPEN_INTENT_TIER_L4:
                    stats["open_intent_l4"] += 1
                elif tier_key == OPEN_INTENT_TIER_L3:
                    stats["open_intent_l3"] += 1
                elif tier_key == OPEN_INTENT_TIER_L2:
                    stats["open_intent_l2"] += 1
                elif tier_key == "MULTI_OPEN":
                    stats["open_intent_multi_open"] += 1

            stats["open_intent_tasks_created"] = oi_created
            stats["tasks_created"] += oi_created  # include in overall total

            logger.info(
                f"  Open Intent: {oi_created} tasks created | "
                f"{stats['open_intent_skipped_dedup']} skipped (dedup) | "
                f"{stats['open_intent_skipped_orch']} skipped (orch) | "
                f"{stats['open_intent_skipped_no_rule']} skipped (no rule) | "
                f"{stats['open_intent_errors']} errors"
            )

    elapsed = time.time() - start_time

    logger.info("=" * 70)
    logger.info(f"ACTION ENGINE v4.0 COMPLETE (V12 Open Intent Gated + CPS-Driven)")
    logger.info(f"  Companies processed:   {stats['companies_processed']}")
    logger.info(f"  Tasks created:         {stats['tasks_created']}")
    logger.info(f"    P1 tasks:            {stats['p1_tasks']}")
    logger.info(f"    P2 tasks:            {stats['p2_tasks']}")
    logger.info(f"  CPS-driven:            {stats['cps_driven']}")
    logger.info(f"  Legacy fallback:       {stats['legacy_fallback']}")
    logger.info(f"  Contacts covered:      {stats['contacts_covered']}")
    logger.info(f"  Skipped (open task):   {stats['skipped_open_task']}")
    logger.info(f"  Skipped (no company):  {stats['skipped_no_company']}")
    logger.info(f"  Skipped (P3, no task): {stats['skipped_p3_no_task']}")
    logger.info(f"  Skipped (AI=None):     {stats['skipped_ai_action_none']}")
    logger.info(f"  AI priority overrides: {stats['ai_overrides_applied']}")
    logger.info(f"  Channel Rule 1 (Saudi+phone→Call): {stats.get('channel_rule1_applied', 0)}")
    logger.info(f"  Channel Rule 2 (no phone→Email):   {stats.get('channel_rule2_applied', 0)}")
    logger.info(f"  WhatsApp Follow-ups (Rule 3):      {stats.get('whatsapp_followups_created', 0)}")
    logger.info(f"  ─── V12 Open Intent (Step 7) ──────────────────")
    logger.info(f"  Open-Intent tasks:     {stats['open_intent_tasks_created']}")
    logger.info(f"    L4 (2h Critical):    {stats['open_intent_l4']}")
    logger.info(f"    L3 (4h Critical):    {stats['open_intent_l3']}")
    logger.info(f"    L2 (24h High):       {stats['open_intent_l2']}")
    logger.info(f"    Multi-Open (8h):     {stats['open_intent_multi_open']}")
    logger.info(f"  OI skipped (dedup):    {stats['open_intent_skipped_dedup']}")
    logger.info(f"  OI skipped (orch):     {stats['open_intent_skipped_orch']}")
    logger.info(f"  OI skipped (no rule):  {stats['open_intent_skipped_no_rule']}")
    logger.info(f"  OI errors:             {stats['open_intent_errors']}")
    logger.info(f"  ───────────────────────────────────────────────")
    logger.info(f"  Errors:                {stats['errors']}")
    logger.info(f"  Time:                  {elapsed:.1f}s")
    logger.info("=" * 70)

    # Save stats for health_check
    stats_file = os.path.join(os.path.dirname(__file__), "last_action_stats.json")
    try:
        with open(stats_file, "w") as f:
            json.dump(stats, f, indent=2)
    except Exception:
        pass


if __name__ == "__main__":
    main()
