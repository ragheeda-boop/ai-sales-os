"""
outcome_tracker.py — AI Sales OS v2.0
========================================
Closes the Task → Contact → Result loop with full outcome intelligence.

v2.0 Changes (2026-04-18):
  - Full 6-outcome logic: Meeting Scheduled, Interested, Follow-up Needed,
    No Response, Not Interested, Wrong Contact
  - Sets Sales Outcome on the task (Won / In Progress / Lost)
  - "Not Interested" → Outreach Status = Do Not Contact (blocks future outreach)
  - "Wrong Contact" → Stage = Archived + Archive Reason = Manual (data issue)
  - "No Response" → sets Last Contacted only (no Contact Responded flag)
  - "Interested" → sets Replied flag + Outreach Status = Replied
  - "Meeting Scheduled" → sets Meeting Booked + Outreach Status = Meeting Booked
  - Legacy Call Outcome values (Connected, No Answer, etc.) handled via fallback map

v1.0: Contact Responded, Last Contacted, Meeting Booked only.

Usage:
    python outcome_tracker.py                    # dry-run (safe, no writes)
    python outcome_tracker.py --execute          # apply changes
    python outcome_tracker.py --execute --force  # re-process already-updated
    python outcome_tracker.py --execute --limit 20
    python outcome_tracker.py --execute --include-auto-closed

Env vars required:
    NOTION_API_KEY
    NOTION_DATABASE_ID_TASKS
    NOTION_DATABASE_ID_CONTACTS
"""

import sys as _sys, os as _os
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from typing import Optional

import requests
from dotenv import load_dotenv

load_dotenv()

# Import shared constants (path set above)
try:
    from core.constants import OUTREACH_BLOCKED as _OUTREACH_BLOCKED
except ImportError:
    _OUTREACH_BLOCKED = {"Do Not Contact", "Bounced", "Bad Data"}


# ── Config ─────────────────────────────────────────────────────────────────

def _require_env(name: str) -> str:
    val = os.getenv(name)
    if not val:
        raise EnvironmentError(
            f"Required env var {name!r} is not set. "
            f"Add it to your .env file or GitHub Secrets."
        )
    return val


NOTION_API_KEY      = _require_env("NOTION_API_KEY")
TASKS_DB_ID         = _require_env("NOTION_DATABASE_ID_TASKS")
CONTACTS_DB_ID      = _require_env("NOTION_DATABASE_ID_CONTACTS")
OPPORTUNITIES_DB_ID = os.getenv("NOTION_DATABASE_ID_OPPORTUNITIES")  # optional — Rule 4
NOTION_VERSION   = "2022-06-28"
RATE_LIMIT_DELAY = 0.35
MAX_RETRIES      = 3

AUTO_CLOSE_MARKER = "auto-closed"

HEADERS = {
    "Authorization": f"Bearer {NOTION_API_KEY}",
    "Content-Type": "application/json",
    "Notion-Version": NOTION_VERSION,
}

# ── Logging ──────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(),
        RotatingFileHandler(
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "outcome_tracker.log"),
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        ),
    ],
)
log = logging.getLogger(__name__)


# ── Outcome Definitions ──────────────────────────────────────────────────────
#
# Call Outcome → business result mapping.
# This is the SINGLE authoritative truth for how each outcome affects the system.

# Legacy values and their canonical replacements (populated during v2.0 migration)
LEGACY_CALL_OUTCOME_MAP = {
    "Connected":          "Interested",
    "No Answer":          "No Response",
    "Left Voicemail":     "No Response",
    "Wrong Number":       "Wrong Contact",
    "Callback Requested": "Follow-up Needed",
}

# Canonical Call Outcome → Sales Outcome (Won / In Progress / Lost)
CALL_OUTCOME_TO_SALES_OUTCOME = {
    "Meeting Scheduled": "In Progress",
    "Interested":         "In Progress",
    "Follow-up Needed":   "In Progress",
    "No Response":        "In Progress",
    "Not Interested":     "Lost",
    "Wrong Contact":      "Lost",
}

# Call Outcome → outcome category (for stats)
OUTCOME_CATEGORY = {
    "Meeting Scheduled": "success",
    "Interested":         "success",
    "Follow-up Needed":   "alive",
    "No Response":        "alive",
    "Not Interested":     "lost",
    "Wrong Contact":      "data_issue",
}

# Outreach status values
OUTREACH_STATUS_MEETING_BOOKED  = "Meeting Booked"
OUTREACH_STATUS_REPLIED          = "Replied"
OUTREACH_STATUS_DO_NOT_CONTACT   = "Do Not Contact"


# ── API Helpers ───────────────────────────────────────────────────────────────

def notion_request(method: str, url: str, **kwargs) -> dict:
    for attempt in range(1, MAX_RETRIES + 1):
        resp = requests.request(method, url, headers=HEADERS, **kwargs)
        if resp.status_code == 429:
            retry_after = int(resp.headers.get("Retry-After", 2))
            log.warning(f"Rate limited — waiting {retry_after}s (attempt {attempt})")
            time.sleep(retry_after)
            continue
        resp.raise_for_status()
        return resp.json()
    raise RuntimeError(f"Failed after {MAX_RETRIES} retries: {url}")


# ── Task Fetching ─────────────────────────────────────────────────────────────

def fetch_completed_tasks(limit=None, include_auto_closed=False) -> list:
    """Fetch completed tasks, filtering out auto-closed bulk tasks by default."""
    url = f"https://api.notion.com/v1/databases/{TASKS_DB_ID}/query"
    payload = {
        "filter": {"property": "Status", "status": {"equals": "Completed"}},
        "page_size": 100,
    }
    all_results = []
    cursor = None
    page_num = 0

    while True:
        page_num += 1
        if cursor:
            payload["start_cursor"] = cursor
        data = notion_request("POST", url, json=payload)
        batch = data.get("results", [])

        if not include_auto_closed:
            real_batch = []
            for t in batch:
                notes = t.get("properties", {}).get("Outcome Notes", {}).get("rich_text", [])
                notes_text = notes[0]["plain_text"] if notes else ""
                if AUTO_CLOSE_MARKER.lower() not in notes_text.lower():
                    real_batch.append(t)
            filtered = len(batch) - len(real_batch)
            if filtered:
                log.info(f"  Page {page_num}: {len(batch)} total, {filtered} auto-closed skipped")
            batch = real_batch
        else:
            log.info(f"  Page {page_num}: {len(batch)} tasks")

        all_results.extend(batch)
        if limit and len(all_results) >= limit:
            all_results = all_results[:limit]
            break
        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    log.info(f"Fetched {len(all_results)} tasks to process")
    return all_results


# ── Task Info Extraction ──────────────────────────────────────────────────────

def extract_task_info(task: dict) -> dict:
    props = task.get("properties", {})

    title_parts = props.get("Task Title", {}).get("title", [])
    title = title_parts[0]["plain_text"] if title_parts else ""

    contacts = props.get("Contact", {}).get("relation", [])
    contact_id = contacts[0]["id"] if contacts else None

    companies = props.get("Company", {}).get("relation", [])
    company_id = companies[0]["id"] if companies else None

    completed_at = props.get("Completed At", {}).get("date") or {}
    completed_date = completed_at.get("start")
    if not completed_date:
        completed_date = task.get("last_edited_time", datetime.now(timezone.utc).isoformat())
    completed_date = completed_date[:10]

    call_outcome_sel = props.get("Call Outcome", {}).get("select") or {}
    raw_call_outcome = call_outcome_sel.get("name", "")

    # Normalize legacy values
    call_outcome = LEGACY_CALL_OUTCOME_MAP.get(raw_call_outcome, raw_call_outcome)

    sales_outcome_sel = props.get("Sales Outcome", {}).get("select") or {}
    current_sales_outcome = sales_outcome_sel.get("name", "")

    return {
        "task_id":              task["id"],
        "title":                title,
        "contact_id":           contact_id,
        "company_id":           company_id,
        "completed_date":       completed_date,
        "call_outcome":         call_outcome,
        "raw_call_outcome":     raw_call_outcome,
        "current_sales_outcome": current_sales_outcome,
    }


# ── Contact Helpers ───────────────────────────────────────────────────────────

def fetch_contact(contact_id: str) -> dict:
    return notion_request("GET", f"https://api.notion.com/v1/pages/{contact_id}")


def get_contact_name(contact: dict) -> str:
    try:
        parts = contact["properties"]["Full Name"]["title"]
        return parts[0]["plain_text"] if parts else contact["id"]
    except Exception:
        return contact.get("id", "unknown")


def get_contact_field(contact: dict, field: str, field_type: str = "checkbox"):
    props = contact.get("properties", {})
    prop = props.get(field, {})
    if field_type == "checkbox":
        return prop.get("checkbox", False)
    elif field_type == "select":
        sel = prop.get("select")
        return sel.get("name") if sel else ""
    elif field_type == "date":
        d = prop.get("date")
        return d.get("start") if d else None
    elif field_type == "rich_text":
        rt = prop.get("rich_text", [])
        return rt[0]["plain_text"] if rt else ""
    return None


def contact_already_processed(contact: dict, call_outcome: str) -> bool:
    """Idempotency check — stricter for No Response (doesn't set Responded flag)."""
    if call_outcome == "No Response":
        # Only skip if Last Contacted is already set
        last_contacted = get_contact_field(contact, "Last Contacted", "date")
        return last_contacted is not None
    else:
        # Skip if Contact Responded = True AND Last Contacted set
        responded = get_contact_field(contact, "Contact Responded", "checkbox")
        last_contacted = get_contact_field(contact, "Last Contacted", "date")
        return responded and last_contacted is not None


# ── Core Outcome Processing Logic ─────────────────────────────────────────────

def compute_contact_updates(call_outcome: str, completed_date: str) -> tuple[dict, str]:
    """
    Return (contact_property_updates, log_summary) for a given Call Outcome.

    Business logic per outcome:
      Meeting Scheduled  → Contact Responded + Last Contacted + Meeting Booked + Outreach Status=Meeting Booked
      Interested         → Contact Responded + Last Contacted + Replied=True + Outreach Status=Replied
      Follow-up Needed   → Contact Responded + Last Contacted (keep current Outreach Status)
      No Response        → Last Contacted only (they didn't respond; don't mark Responded)
      Not Interested     → Contact Responded + Last Contacted + Outreach Status=Do Not Contact (blocks future)
      Wrong Contact      → Last Contacted + Stage=Archived (data issue; don't mark Responded)
    """
    updates = {}
    summary_parts = []

    if call_outcome == "Meeting Scheduled":
        updates["Contact Responded"] = {"checkbox": True}
        updates["Last Contacted"]    = {"date": {"start": completed_date}}
        updates["Meeting Booked"]    = {"checkbox": True}
        updates["Outreach Status"]   = {"select": {"name": OUTREACH_STATUS_MEETING_BOOKED}}
        updates["Replied"]           = {"checkbox": True}
        summary_parts = ["Responded=True", "Meeting Booked=True", f"Outreach=Meeting Booked"]

    elif call_outcome == "Interested":
        updates["Contact Responded"] = {"checkbox": True}
        updates["Last Contacted"]    = {"date": {"start": completed_date}}
        updates["Replied"]           = {"checkbox": True}
        updates["Outreach Status"]   = {"select": {"name": OUTREACH_STATUS_REPLIED}}
        summary_parts = ["Responded=True", "Replied=True", "Outreach=Replied"]

    elif call_outcome == "Follow-up Needed":
        updates["Contact Responded"] = {"checkbox": True}
        updates["Last Contacted"]    = {"date": {"start": completed_date}}
        summary_parts = ["Responded=True", "Last Contacted set"]

    elif call_outcome == "No Response":
        updates["Last Contacted"] = {"date": {"start": completed_date}}
        summary_parts = ["Last Contacted set (no response — contact not marked as Responded)"]

    elif call_outcome == "Not Interested":
        updates["Contact Responded"] = {"checkbox": True}
        updates["Last Contacted"]    = {"date": {"start": completed_date}}
        updates["Outreach Status"]   = {"select": {"name": OUTREACH_STATUS_DO_NOT_CONTACT}}
        summary_parts = ["Responded=True", "Outreach=Do Not Contact (blocks future automation)"]

    elif call_outcome == "Wrong Contact":
        updates["Last Contacted"] = {"date": {"start": completed_date}}
        updates["Stage"]          = {"select": {"name": "Archived"}}
        summary_parts = ["Stage=Archived (data issue: wrong person)"]

    else:
        # Unknown / empty outcome — minimal safe update
        updates["Last Contacted"] = {"date": {"start": completed_date}}
        summary_parts = [f"Last Contacted set (unknown outcome: {call_outcome!r})"]

    return updates, " | ".join(summary_parts)


def apply_contact_update_guards(contact: dict, proposed_updates: dict) -> dict:
    """
    Guard rails — never overwrite stronger existing data with weaker incoming data.

    Rules:
    - Contact Responded: only set True if currently False
    - Meeting Booked: only set True if currently False
    - Replied: only set True if currently False
    - Outreach Status: only update if current status is not in OUTREACH_BLOCKED
      (Do Not Contact, Bounced, Bad Data) — don't downgrade
    - Stage: only set Archived if not already Customer, Churned, Archived
    """
    OUTREACH_BLOCKED = _OUTREACH_BLOCKED
    STAGE_TERMINAL = {"Customer", "Churned", "Archived"}

    guarded = dict(proposed_updates)

    # Contact Responded: only set to True
    if "Contact Responded" in guarded:
        current_responded = get_contact_field(contact, "Contact Responded", "checkbox")
        if current_responded:  # already True, don't need to write again
            del guarded["Contact Responded"]

    # Meeting Booked: only set to True
    if "Meeting Booked" in guarded:
        current_booked = get_contact_field(contact, "Meeting Booked", "checkbox")
        if current_booked:
            del guarded["Meeting Booked"]

    # Replied: only set to True
    if "Replied" in guarded:
        current_replied = get_contact_field(contact, "Replied", "checkbox")
        if current_replied:
            del guarded["Replied"]

    # Outreach Status: don't overwrite blocked statuses with something weaker
    if "Outreach Status" in guarded:
        current_outreach = get_contact_field(contact, "Outreach Status", "select")
        if current_outreach in OUTREACH_BLOCKED and guarded["Outreach Status"]["select"]["name"] not in OUTREACH_BLOCKED:
            del guarded["Outreach Status"]

    # Stage: don't downgrade from terminal stages
    if "Stage" in guarded:
        current_stage = get_contact_field(contact, "Stage", "select")
        if current_stage in STAGE_TERMINAL:
            del guarded["Stage"]

    return guarded


# ── Rule 4: Auto-create Opportunity when Replied ──────────────────────────────

# Outcomes that trigger Opportunity creation (Replied = True scenarios)
REPLIED_OUTCOMES = {"Meeting Scheduled", "Interested"}


def opportunity_exists_for_company(company_id: str) -> bool:
    """Check if an active Opportunity already exists for this company."""
    if not OPPORTUNITIES_DB_ID or not company_id:
        return False
    try:
        data = notion_request(
            "POST",
            f"https://api.notion.com/v1/databases/{OPPORTUNITIES_DB_ID}/query",
            json={
                "page_size": 1,
                "filter": {
                    "and": [
                        {"property": "Company", "relation": {"contains": company_id}},
                        {
                            "or": [
                                {"property": "Stage", "status": {"equals": "Discovery"}},
                                {"property": "Stage", "status": {"equals": "Proposal"}},
                                {"property": "Stage", "status": {"equals": "Negotiation"}},
                            ]
                        },
                    ]
                },
            },
        )
        return len(data.get("results", [])) > 0
    except Exception as e:
        log.warning(f"  Could not check opportunity existence for company {company_id}: {e}")
        return False  # Fail open — let it try to create


def create_opportunity(contact_id: str, company_id: str, contact_name: str, call_outcome: str) -> Optional[str]:
    """
    Rule 4: Auto-create Opportunity in Notion when a contact replies.
    Called when Call Outcome ∈ {Meeting Scheduled, Interested}.

    Returns Notion page ID of created opportunity, or None on failure.
    """
    if not OPPORTUNITIES_DB_ID:
        log.debug("  [Rule 4] NOTION_DATABASE_ID_OPPORTUNITIES not set — skipping auto-opportunity")
        return None

    if not company_id:
        log.debug(f"  [Rule 4] No company linked to {contact_name} — skipping opportunity")
        return None

    # Prevent duplicate opportunities for same company
    if opportunity_exists_for_company(company_id):
        log.info(f"  [Rule 4] Opportunity already exists for company of {contact_name} — skipping")
        return None

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    opp_name = f"Opportunity — {contact_name}"
    stage = "Discovery"
    # Close date: 75 days from today (60-90 day average sales cycle)
    close_date = (datetime.now(timezone.utc) + timedelta(days=75)).strftime("%Y-%m-%d")

    props = {
        "Opportunity Name": {"title": [{"text": {"content": opp_name[:300]}}]},
        "Stage": {"status": {"name": stage}},
        "Expected Close Date": {"date": {"start": close_date}},
        "Record Source": {"rich_text": [{"text": {"content": f"Auto-created by outcome_tracker v2.0 | Trigger: {call_outcome}"}}]},
    }
    if contact_id:
        props["Primary Contact"] = {"relation": [{"id": contact_id}]}
    if company_id:
        props["Company"] = {"relation": [{"id": company_id}]}

    try:
        result = notion_request(
            "POST",
            "https://api.notion.com/v1/pages",
            json={"parent": {"database_id": OPPORTUNITIES_DB_ID}, "properties": props},
        )
        opp_id = result.get("id")
        log.info(f"  [Rule 4] ✅ Opportunity created: '{opp_name}' (stage: {stage}) → {opp_id}")
        return opp_id
    except Exception as e:
        log.error(f"  [Rule 4] ❌ Failed to create opportunity for {contact_name}: {e}")
        return None


# ── Task Sales Outcome Update ─────────────────────────────────────────────────

def update_task_sales_outcome(task_id: str, sales_outcome: str) -> None:
    notion_request(
        "PATCH",
        f"https://api.notion.com/v1/pages/{task_id}",
        json={"properties": {"Sales Outcome": {"select": {"name": sales_outcome}}}},
    )


# ── Main Run ──────────────────────────────────────────────────────────────────

def run(execute: bool, force: bool, limit, include_auto_closed: bool) -> dict:
    log.info("=" * 60)
    log.info("outcome_tracker.py v2.0 — Full Outcome Intelligence")
    log.info(f"Mode:               {'EXECUTE' if execute else 'DRY RUN'}")
    log.info(f"Force:              {force}")
    log.info(f"Limit:              {limit or 'all'}")
    log.info(f"Include auto-closed:{include_auto_closed}")
    log.info(f"Tasks DB:    {TASKS_DB_ID}")
    log.info(f"Contacts DB: {CONTACTS_DB_ID}")
    log.info("=" * 60)

    tasks = fetch_completed_tasks(limit=limit, include_auto_closed=include_auto_closed)

    stats = {
        "tasks_fetched":             len(tasks),
        "tasks_processed":           0,
        "contacts_updated":          0,
        "meetings_flagged":          0,
        "interested_flagged":        0,
        "follow_up_flagged":         0,
        "no_response":               0,
        "lost_not_interested":       0,
        "data_issues_wrong_contact": 0,
        "sales_outcome_set":         0,
        "opportunities_created":     0,  # Rule 4
        "skipped_no_contact":        0,
        "skipped_already_done":      0,
        "errors":                    0,
    }

    for i, task in enumerate(tasks, 1):
        info = extract_task_info(task)
        pfx  = f"[{i}/{stats['tasks_fetched']}]"
        call_outcome = info["call_outcome"]

        # Skip tasks without linked contact
        if not info["contact_id"]:
            log.debug(f"{pfx} SKIP no-contact: {info['title']!r}")
            stats["skipped_no_contact"] += 1
            # Still update task's Sales Outcome if Call Outcome is set
            if execute and call_outcome and not info["current_sales_outcome"]:
                sales_out = CALL_OUTCOME_TO_SALES_OUTCOME.get(call_outcome, "In Progress")
                try:
                    update_task_sales_outcome(info["task_id"], sales_out)
                    stats["sales_outcome_set"] += 1
                except Exception as e:
                    log.warning(f"  Could not set Sales Outcome on task: {e}")
            continue

        log.info(f"{pfx} '{info['title'][:50]}' | outcome={call_outcome!r}")

        # Compute contact updates
        contact_updates, update_summary = compute_contact_updates(call_outcome, info["completed_date"])
        sales_outcome = CALL_OUTCOME_TO_SALES_OUTCOME.get(call_outcome, "In Progress")

        if not execute:
            log.info(f"  [DRY RUN] Contact: {update_summary}")
            log.info(f"  [DRY RUN] Task Sales Outcome → '{sales_outcome}'")
            stats["contacts_updated"] += 1
            stats["tasks_processed"] += 1
            _increment_outcome_stats(stats, call_outcome)
            if not info["current_sales_outcome"]:
                stats["sales_outcome_set"] += 1
            continue

        # Idempotency check
        try:
            contact = fetch_contact(info["contact_id"])
        except Exception as e:
            log.error(f"  ❌ fetch contact failed: {e}")
            stats["errors"] += 1
            continue

        if not force and contact_already_processed(contact, call_outcome):
            log.info(f"  ↩️  already updated: {get_contact_name(contact)}")
            stats["skipped_already_done"] += 1
            # Still update Sales Outcome on task if missing
            if not info["current_sales_outcome"]:
                try:
                    update_task_sales_outcome(info["task_id"], sales_outcome)
                    stats["sales_outcome_set"] += 1
                except Exception as e:
                    log.warning(f"  Sales Outcome update failed: {e}")
                time.sleep(0.1)
            continue

        # Apply guards (prevent data regression)
        guarded_updates = apply_contact_update_guards(contact, contact_updates)

        # Apply contact updates
        if guarded_updates:
            try:
                notion_request(
                    "PATCH",
                    f"https://api.notion.com/v1/pages/{info['contact_id']}",
                    json={"properties": guarded_updates},
                )
                log.info(f"  ✅ Contact {get_contact_name(contact)}: {update_summary}")
                stats["contacts_updated"] += 1
            except Exception as e:
                log.error(f"  ❌ contact update failed: {e}")
                stats["errors"] += 1
                time.sleep(RATE_LIMIT_DELAY)
                continue
        else:
            log.info(f"  ⏭️  All contact updates guarded (no regression): {get_contact_name(contact)}")

        # Update Sales Outcome on task
        if not info["current_sales_outcome"]:
            try:
                update_task_sales_outcome(info["task_id"], sales_outcome)
                log.info(f"  📊 Task Sales Outcome → '{sales_outcome}'")
                stats["sales_outcome_set"] += 1
            except Exception as e:
                log.warning(f"  Task Sales Outcome update failed: {e}")

        # ── Rule 4: Auto-create Opportunity when contact replied ──────────────
        # Triggered for Meeting Scheduled + Interested (both set Replied=True).
        # Creates a Discovery-stage opportunity linked to the contact's company.
        # Idempotent: skips if an active opportunity already exists for that company.
        if call_outcome in REPLIED_OUTCOMES:
            contact_name = get_contact_name(contact)
            opp_id = create_opportunity(
                contact_id=info["contact_id"],
                company_id=info.get("company_id"),
                contact_name=contact_name,
                call_outcome=call_outcome,
            )
            if opp_id:
                stats["opportunities_created"] += 1

        _increment_outcome_stats(stats, call_outcome)
        stats["tasks_processed"] += 1
        time.sleep(RATE_LIMIT_DELAY)

    stats["executed"]  = execute
    stats["timestamp"] = datetime.now(timezone.utc).isoformat()

    log.info("\n" + "=" * 60)
    log.info("OUTCOME TRACKER v2.0 COMPLETE")
    log.info("-" * 40)
    log.info(f"  Tasks fetched:          {stats['tasks_fetched']}")
    log.info(f"  Tasks processed:        {stats['tasks_processed']}")
    log.info(f"  Contacts updated:       {stats['contacts_updated']}")
    log.info(f"  --- Outcome breakdown ---")
    log.info(f"  ✅ Meetings flagged:     {stats['meetings_flagged']}")
    log.info(f"  🟢 Interested:           {stats['interested_flagged']}")
    log.info(f"  🟡 Follow-up needed:     {stats['follow_up_flagged']}")
    log.info(f"  ⏳ No response:          {stats['no_response']}")
    log.info(f"  🔴 Lost (Not Interested):{stats['lost_not_interested']}")
    log.info(f"  ⚠️  Data issues (Wrong):  {stats['data_issues_wrong_contact']}")
    log.info(f"  --- Task + Opportunity updates ---")
    log.info(f"  Sales Outcome set:      {stats['sales_outcome_set']}")
    log.info(f"  Opportunities created:  {stats['opportunities_created']}  (Rule 4 — auto on reply)")
    log.info(f"  Skipped (no contact):   {stats['skipped_no_contact']}")
    log.info(f"  Skipped (already done): {stats['skipped_already_done']}")
    log.info(f"  Errors:                 {stats['errors']}")
    if not execute:
        log.info("  ⚠️  DRY RUN — no writes. Add --execute to apply.")
    log.info("=" * 60)

    stats_path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "last_outcome_stats.json",
    )
    with open(stats_path, "w") as f:
        json.dump(stats, f, indent=2)
    log.info(f"Stats → {stats_path}")

    return stats


def _increment_outcome_stats(stats: dict, call_outcome: str) -> None:
    cat = OUTCOME_CATEGORY.get(call_outcome, "unknown")
    if call_outcome == "Meeting Scheduled":
        stats["meetings_flagged"] += 1
    elif call_outcome == "Interested":
        stats["interested_flagged"] += 1
    elif call_outcome == "Follow-up Needed":
        stats["follow_up_flagged"] += 1
    elif call_outcome == "No Response":
        stats["no_response"] += 1
    elif call_outcome == "Not Interested":
        stats["lost_not_interested"] += 1
    elif call_outcome == "Wrong Contact":
        stats["data_issues_wrong_contact"] += 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Outcome Tracker v2.0 — Full outcome intelligence")
    ap.add_argument("--execute",             action="store_true", help="Apply changes (default: dry-run)")
    ap.add_argument("--force",               action="store_true", help="Re-process already-updated contacts")
    ap.add_argument("--limit",               type=int, default=None)
    ap.add_argument("--include-auto-closed", action="store_true")
    args = ap.parse_args()

    result = run(
        execute=args.execute,
        force=args.force,
        limit=args.limit,
        include_auto_closed=args.include_auto_closed,
    )
    exit(0 if result["errors"] == 0 else 1)
