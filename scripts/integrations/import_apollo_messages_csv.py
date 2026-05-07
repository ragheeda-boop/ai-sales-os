#!/usr/bin/env python3
"""
CSV/Excel Signal Layer — Apollo Messages Export Importer

Reads Apollo Messages Export CSV and converts opens/clicks/replies
into Notion fields that feed V12 Open Intent Scoring.

Usage:
    python integrations/import_apollo_messages_csv.py                 # dry-run
    python integrations/import_apollo_messages_csv.py --execute       # write to Notion
    python integrations/import_apollo_messages_csv.py --limit 20      # test batch
    python integrations/import_apollo_messages_csv.py --execute --limit 50
"""

import os
import sys
import csv
import json
import argparse
import logging
import time
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from collections import defaultdict

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SCRIPTS_ROOT = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, SCRIPTS_ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(SCRIPTS_ROOT, ".env"))

from core.constants import (
    FIELD_EMAIL, FIELD_APOLLO_CONTACT_ID,
    FIELD_EMAIL_OPEN_COUNT, FIELD_CLICK_SIGNAL, FIELD_REPLIED,
    FIELD_OPEN_INTENT_SCORE, FIELD_OPEN_INTENT_TIER,
    FIELD_LAST_OPENED_AT, FIELD_LAST_CLICKED_AT,
)
from core.notion_helpers import (
    notion_request, NOTION_BASE_URL, notion_headers,
    preload_contacts, RateLimiter,
)

# ── Logging ─────────────────────────────────────────────────────────────────────
LOG_DIR = os.path.join(SCRIPT_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_FILE = os.path.join(LOG_DIR, "import_apollo_messages_csv.log")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

rate_limiter = RateLimiter(max_per_second=3.0)

# ── Intent Score Logic ──────────────────────────────────────────────────────────
def compute_intent_score(total_replies: int, total_clicks: int, total_opens: int) -> int:
    if total_replies > 0:
        return 100
    elif total_clicks > 0:
        return 75
    elif total_opens >= 4:
        return 45
    elif total_opens >= 2:
        return 35
    elif total_opens == 1:
        return 20
    else:
        return 0


def compute_intent_tier(score: int) -> str:
    if score >= 80:
        return "Hot"
    elif score >= 40:
        return "Warm"
    elif score >= 1:
        return "Low"
    else:
        return "Cold"


def compute_recommended_action(replied_any: bool, clicked_any: bool,
                               opened_4_plus: bool, opened_multiple: bool) -> str:
    if replied_any:
        return "Reply manually now"
    elif clicked_any:
        return "Send personalized follow-up"
    elif opened_4_plus:
        return "Send proof/case-study follow-up"
    elif opened_multiple:
        return "Light personalized follow-up"
    else:
        return "Keep in nurture"


# ── CSV Loading & Normalization ────────────────────────────────────────────────
def normalize_email(email: str) -> Optional[str]:
    if not email or not isinstance(email, str):
        return None
    email = email.strip().lower()
    if "@" not in email:
        return None
    return email


def parse_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"true", "yes", "y", "1", "t", "checked"}
    return False


def load_and_normalize_csv(csv_path: str) -> List[dict]:
    rows = []
    skipped = 0
    with open(csv_path, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader, start=2):
            email = normalize_email(row.get("To Email", ""))
            if not email:
                logger.warning(f"Row {i}: invalid or missing email, skipping")
                skipped += 1
                continue
            row["_email"] = email
            row["_name"] = row.get("To Name", "").strip()
            row["_company"] = row.get("To Company", "").strip()
            row["_open"] = parse_bool(row.get("Open", False))
            row["_click"] = parse_bool(row.get("Click", False))
            row["_replied"] = parse_bool(row.get("Replied", False))
            row["_bounce"] = parse_bool(row.get("Bounce", False))
            rows.append(row)
    logger.info(f"Loaded {len(rows)} rows from CSV ({skipped} skipped)")
    return rows


# ── Aggregation ────────────────────────────────────────────────────────────────
def aggregate_by_contact(rows: List[dict]) -> Dict[str, dict]:
    agg = defaultdict(lambda: {
        "total_emails_sent": 0,
        "total_opens": 0,
        "total_clicks": 0,
        "total_replies": 0,
        "sequences": set(),
        "first_sent_at": None,
        "last_sent_at": None,
        "last_subject": "",
        "contact_stage": "",
        "company": "",
        "name": "",
        "rows": [],
    })
    for row in rows:
        email = row["_email"]
        d = agg[email]
        d["total_emails_sent"] += 1
        if row["_open"]:
            d["total_opens"] += 1
        if row["_click"]:
            d["total_clicks"] += 1
        if row["_replied"]:
            d["total_replies"] += 1
        seq = row.get("Sequence", "").strip()
        if seq:
            d["sequences"].add(seq)
        sent_at = row.get("Sent At (PST)", "").strip()
        if sent_at:
            if not d["first_sent_at"] or sent_at < d["first_sent_at"]:
                d["first_sent_at"] = sent_at
            if not d["last_sent_at"] or sent_at > d["last_sent_at"]:
                d["last_sent_at"] = sent_at
        if row.get("Subject", "").strip():
            d["last_subject"] = row["Subject"].strip()
        if row.get("Contact Stage", "").strip():
            d["contact_stage"] = row["Contact Stage"].strip()
        if row["_company"]:
            d["company"] = row["_company"]
        if row["_name"]:
            d["name"] = row["_name"]
        d["rows"].append(row)
    return agg


# ── Build Contact Summaries ───────────────────────────────────────────────────
def build_summaries(agg: Dict[str, dict]) -> List[dict]:
    summaries = []
    for email, d in agg.items():
        total_opens = d["total_opens"]
        total_clicks = d["total_clicks"]
        total_replies = d["total_replies"]
        intent_score = compute_intent_score(total_replies, total_clicks, total_opens)
        intent_tier = compute_intent_tier(intent_score)
        replied_any = total_replies > 0
        clicked_any = total_clicks > 0
        opened_multiple = total_opens >= 2
        opened_4_plus = total_opens >= 4
        recommended_action = compute_recommended_action(
            replied_any, clicked_any, opened_4_plus, opened_multiple
        )
        summaries.append({
            "email": email,
            "name": d["name"],
            "company": d["company"],
            "total_emails_sent": d["total_emails_sent"],
            "total_opens": total_opens,
            "total_clicks": total_clicks,
            "total_replies": total_replies,
            "sequences_count": len(d["sequences"]),
            "first_sent_at": d["first_sent_at"],
            "last_sent_at": d["last_sent_at"],
            "last_subject": d["last_subject"],
            "contact_stage": d["contact_stage"],
            "intent_score": intent_score,
            "intent_tier": intent_tier,
            "replied_any": replied_any,
            "clicked_any": clicked_any,
            "opened_multiple_emails": opened_multiple,
            "opened_4_plus": opened_4_plus,
            "recommended_action": recommended_action,
        })
    summaries.sort(key=lambda x: x["intent_score"], reverse=True)
    return summaries


# ── Notion Update ──────────────────────────────────────────────────────────────
def build_notion_properties(summary: dict) -> dict:
    props = {}
    props[FIELD_EMAIL_OPEN_COUNT] = {"number": summary["total_opens"]}
    props[FIELD_CLICK_SIGNAL] = {"checkbox": summary["clicked_any"]}
    props[FIELD_REPLIED] = {"checkbox": summary["replied_any"]}
    props[FIELD_OPEN_INTENT_SCORE] = {"number": summary["intent_score"]}
    props[FIELD_OPEN_INTENT_TIER] = {"select": {"name": summary["intent_tier"]}}
    if summary.get("last_sent_at"):
        props[FIELD_LAST_OPENED_AT] = {"date": {"start": summary["last_sent_at"]}}
    if summary.get("clicked_any") and summary.get("last_sent_at"):
        props[FIELD_LAST_CLICKED_AT] = {"date": {"start": summary["last_sent_at"]}}
    return props


def match_contact(email: str, contact_lookup: Dict[str, str]) -> Optional[str]:
    page_id = contact_lookup.get(f"email:{email}")
    if page_id:
        return page_id
    return None


def update_notion_contact(page_id: str, properties: dict) -> bool:
    rate_limiter.wait()
    try:
        notion_request(
            "PATCH",
            f"{NOTION_BASE_URL}/pages/{page_id}",
            json={"properties": properties},
        )
        return True
    except Exception as e:
        logger.error(f"Failed to update page {page_id}: {e}")
        return False


# ── Export Summary CSV ─────────────────────────────────────────────────────────
def export_summary_csv(summaries: List[dict], output_path: str):
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    fieldnames = [
        "email", "name", "company",
        "total_emails_sent", "total_opens", "total_clicks", "total_replies",
        "intent_score", "intent_tier", "recommended_action",
    ]
    with open(output_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for s in summaries:
            writer.writerow(s)
    logger.info(f"Exported summary CSV to {output_path}")


# ── Dry-Run Summary ────────────────────────────────────────────────────────────
def print_dry_run_summary(summaries: List[dict]):
    total = len(summaries)
    hot = sum(1 for s in summaries if s["intent_tier"] == "Hot")
    warm = sum(1 for s in summaries if s["intent_tier"] == "Warm")
    low = sum(1 for s in summaries if s["intent_tier"] == "Low")
    cold = sum(1 for s in summaries if s["intent_tier"] == "Cold")
    replied = sum(1 for s in summaries if s["replied_any"])
    clicked = sum(1 for s in summaries if s["clicked_any"])
    print("\n" + "="*60)
    print("DRY-RUN SUMMARY")
    print("="*60)
    print(f"Total contacts:    {total}")
    print(f"  Hot  (80-100):  {hot}")
    print(f"  Warm (40-79):   {warm}")
    print(f"  Low  (1-39):    {low}")
    print(f"  Cold (0):       {cold}")
    print(f"Replied:          {replied}")
    print(f"Clicked:          {clicked}")
    print("\nTOP 20 CONTACTS BY SCORE:")
    print("-"*60)
    for i, s in enumerate(summaries[:20], 1):
        print(f"{i:2d}. {s['email']:35s} | Score: {s['intent_score']:3d} | {s['intent_tier']:5s} | {s['recommended_action']}")
    print("="*60 + "\n")


# ── Main ────────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="Import Apollo Messages Export CSV")
    parser.add_argument("--execute", action="store_true", help="Write updates to Notion (default: dry-run)")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of contacts to process")
    args = parser.parse_args()

    csv_path = os.path.join(SCRIPTS_ROOT, "..", "data", "input", "apollo-messages-export.csv")
    csv_path = os.path.abspath(csv_path)
    if not os.path.exists(csv_path):
        logger.error(f"CSV file not found: {csv_path}")
        sys.exit(1)

    output_csv = os.path.join(SCRIPTS_ROOT, "..", "data", "output", "apollo_signal_summary.csv")
    output_csv = os.path.abspath(output_csv)

    logger.info(f"Loading CSV: {csv_path}")
    rows = load_and_normalize_csv(csv_path)
    if not rows:
        logger.error("No valid rows found in CSV")
        sys.exit(1)

    logger.info("Aggregating by contact...")
    agg = aggregate_by_contact(rows)
    summaries = build_summaries(agg)

    if args.limit:
        summaries = summaries[:args.limit]
        logger.info(f"Limited to {len(summaries)} contacts")

    print_dry_run_summary(summaries)
    export_summary_csv(summaries, output_csv)
    print(f"Output CSV: {output_csv}\n")

    if not args.execute:
        print("DRY-RUN complete. Use --execute to write to Notion.\n")
        return

    logger.info("EXECUTE mode: loading Notion contacts...")
    contact_lookup = preload_contacts()
    logger.info(f"Loaded {len(contact_lookup)} contact lookup keys")

    updated = 0
    skipped = 0
    for s in summaries:
        page_id = match_contact(s["email"], contact_lookup)
        if not page_id:
            logger.warning(f"Skipping {s['email']}: no Notion match")
            skipped += 1
            continue
        props = build_notion_properties(s)
        success = update_notion_contact(page_id, props)
        if success:
            logger.info(f"Updated {s['email']} (score={s['intent_score']}, tier={s['intent_tier']})")
            updated += 1
        else:
            skipped += 1

    print("\n" + "="*60)
    print("EXECUTION COMPLETE")
    print("="*60)
    print(f"Updated:  {updated}")
    print(f"Skipped:  {skipped}")
    print("="*60 + "\n")


if __name__ == "__main__":
    main()
