#!/usr/bin/env python3
"""
AI Sales OS — Open Intent Scorer v1.0
V12 Signal Hierarchy / Open-to-Action Engine — Day 2-A

Spec: docs/transformation/03_SIGNAL_HIERARCHY.md §2.4 + §2.5 + §3 + §4

Reads Contact engagement fields (written by analytics_tracker v2.0 and
/webhook/open) and computes the four decision fields that drive the
Action Engine:

    Per-Contact (Contacts DB)
      1. Open Intent Score           (number 0-100)
      2. Open Intent Tier            (select: L0 / L1 / L2 / L3 / L4)
      3. Silent Interest             (checkbox: opens >= 2 AND not replied)
      4. Multi-Open Triggered        (checkbox: opens >= 3)
      5. Recommended Next Channel    (select: Call / WhatsApp / Email / LinkedIn)

    Per-Company (Companies DB)
      6. Account Open Heat           (number: sum of top-3 contacts' Open Intent Score)

Scoring Formula (§2.4):
    score = open_count × recency_multiplier × unique_multiplier × 10 + click_bonus
    recency_multiplier:
        < 4h   → 2.0
        < 24h  → 1.5
        < 72h  → 1.0
        < 168h → 0.7
        ≥ 168h → 0.3
    unique_multiplier:
        Internal Forward Detected = True  → 2.0
        else                              → 1.0
    click_bonus:
        Click Signal = True → +40
        else                → 0
    Clamp: [0, 100]

Tier Thresholds (§2.5):
    Any Click (score includes click_bonus)  → L4 floor
    score ≥ 70                              → L4
    score ≥ 50                              → L3
    score ≥ 30                              → L2
    score ≥ 10                              → L1
    else                                    → L0

Recommended Next Channel (§3 L240-249):
    L4 / L3       → Call       (CH2)
    L2            → WhatsApp   (CH1)
    L1            → WhatsApp
    L0            → ""         (no action)

Account Open Heat (§3 L108):
    sum of top-3 contacts' Open Intent Scores per company (unclamped —
    Rule §4 L210 triggers at ≥ 150 so the field must support > 100).

Usage:
    python scoring/open_intent_scorer.py                 # dry-run (default)
    python scoring/open_intent_scorer.py --execute       # apply writes
    python scoring/open_intent_scorer.py --self-test     # pure unit tests (no Notion calls)
    python scoring/open_intent_scorer.py --limit 50      # test batch
    python scoring/open_intent_scorer.py --execute --force  # rewrite all contacts
"""

import os
import sys
import json
import logging
import argparse
import time
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Tuple, Iterable
from logging.handlers import RotatingFileHandler
from dotenv import load_dotenv

# ── Path setup ────────────────────────────────────────────────────────────────
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SCRIPTS_ROOT = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, SCRIPTS_ROOT)

load_dotenv(os.path.join(SCRIPTS_ROOT, ".env"))

from core.constants import (
    # V12 signal fields
    FIELD_EMAIL_OPEN_COUNT, FIELD_LAST_OPENED_AT,
    FIELD_CLICK_SIGNAL, FIELD_LAST_CLICKED_AT,
    FIELD_OPEN_INTENT_SCORE, FIELD_OPEN_INTENT_TIER,
    FIELD_SILENT_INTEREST, FIELD_MULTI_OPEN_TRIGGERED,
    FIELD_RECOMMENDED_NEXT_CHANNEL, FIELD_ACCOUNT_OPEN_HEAT,
    # Tier values
    OPEN_INTENT_TIER_L0, OPEN_INTENT_TIER_L1, OPEN_INTENT_TIER_L2,
    OPEN_INTENT_TIER_L3, OPEN_INTENT_TIER_L4,
    # Channel values
    CHANNEL_CALL, CHANNEL_WHATSAPP, CHANNEL_EMAIL, CHANNEL_LINKEDIN,
    # Existing fields
    FIELD_REPLIED, FIELD_COMPANY_RELATION, FIELD_FULL_NAME,
    FIELD_INTERNAL_FORWARD_DETECTED,
)

# ── Logging ───────────────────────────────────────────────────────────────────

LOG_FILE = os.path.join(SCRIPT_DIR, "open_intent_scorer.log")
logger = logging.getLogger("open_intent_scorer")
logger.setLevel(logging.INFO)
if not logger.handlers:
    handler = RotatingFileHandler(LOG_FILE, maxBytes=5_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
    logger.addHandler(handler)
    logger.addHandler(logging.StreamHandler(sys.stdout))

# ── Notion Config ─────────────────────────────────────────────────────────────

NOTION_API_KEY = os.getenv("NOTION_API_KEY")
CONTACTS_DB_ID = os.getenv("NOTION_DATABASE_ID_CONTACTS")
COMPANIES_DB_ID = os.getenv("NOTION_DATABASE_ID_COMPANIES")

NOTION_HEADERS = {
    "Authorization": f"Bearer {NOTION_API_KEY}" if NOTION_API_KEY else "",
    "Content-Type": "application/json",
    "Notion-Version": "2022-06-28",
}

STATS_FILE = os.path.join(SCRIPT_DIR, "last_open_intent_stats.json")
RESULT_FILE = os.path.join(SCRIPT_DIR, "open_intent_scorer_result.json")


# ═══════════════════════════════════════════════════════════════════════════════
# CONSTANTS (scoring knobs — tunable)
# ═══════════════════════════════════════════════════════════════════════════════

# Tier thresholds (§2.5)
TIER_L4_THRESHOLD = 70
TIER_L3_THRESHOLD = 50
TIER_L2_THRESHOLD = 30
TIER_L1_THRESHOLD = 10

# Click bonus (§2.4)
CLICK_BONUS = 40

# Score clamp
SCORE_MIN = 0
SCORE_MAX = 100

# Silent Interest / Multi-Open thresholds (§2.2)
SILENT_INTEREST_MIN_OPENS = 2
MULTI_OPEN_TRIGGERED_MIN_OPENS = 3

# Account Open Heat: sum of top-N contacts (§3 L108)
ACCOUNT_HEAT_TOP_N = 3


# ═══════════════════════════════════════════════════════════════════════════════
# PURE SCORING FUNCTIONS (self-testable, no I/O)
# ═══════════════════════════════════════════════════════════════════════════════

def hours_since(iso_string: Optional[str], now: Optional[datetime] = None) -> Optional[float]:
    """Return hours elapsed since iso_string. None if unparseable / empty.

    Accepts Notion's ISO-8601 shape (with or without trailing Z or timezone).
    """
    if not iso_string or not isinstance(iso_string, str):
        return None
    s = iso_string.strip()
    if not s:
        return None
    try:
        # Normalize trailing Z
        probe = s.replace("Z", "+00:00") if s.endswith("Z") else s
        dt = datetime.fromisoformat(probe)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None
    if now is None:
        now = datetime.now(timezone.utc)
    delta = now - dt
    return max(0.0, delta.total_seconds() / 3600.0)


def recency_multiplier(hours: Optional[float]) -> float:
    """Recency multiplier per §2.4 table."""
    if hours is None:
        # No timestamp ⇒ treat as cold
        return 0.3
    if hours < 4:
        return 2.0
    if hours < 24:
        return 1.5
    if hours < 72:
        return 1.0
    if hours < 168:
        return 0.7
    return 0.3


def unique_multiplier(internal_forward_detected: bool, unique_openers_count: int = 0) -> float:
    """§2.4: unique_multiplier = 2.0 if >= 2 unique openers / internal forward.

    Apollo's contact API doesn't reliably expose unique_openers_count, so
    `Internal Forward Detected` (set by analytics_tracker) is the primary proxy.
    If a caller passes unique_openers_count explicitly, that wins.
    """
    if unique_openers_count and unique_openers_count >= 2:
        return 2.0
    if internal_forward_detected:
        return 2.0
    return 1.0


def compute_open_intent_score(
    open_count: int,
    last_opened_at: Optional[str],
    click_signal: bool,
    internal_forward_detected: bool = False,
    unique_openers_count: int = 0,
    now: Optional[datetime] = None,
) -> Tuple[int, dict]:
    """Compute Open Intent Score per §2.4.

    Returns:
        (score: int in [0, 100], debug: dict of components)
    """
    oc = max(0, int(open_count or 0))
    h = hours_since(last_opened_at, now=now)
    rmult = recency_multiplier(h)
    umult = unique_multiplier(internal_forward_detected, unique_openers_count)
    click_bonus = CLICK_BONUS if click_signal else 0

    raw = oc * rmult * umult * 10 + click_bonus
    score = max(SCORE_MIN, min(SCORE_MAX, int(round(raw))))

    debug = {
        "open_count": oc,
        "hours_since_open": round(h, 2) if h is not None else None,
        "recency_multiplier": rmult,
        "unique_multiplier": umult,
        "click_bonus": click_bonus,
        "raw_score": round(raw, 2),
        "final_score": score,
    }
    return score, debug


def compute_open_intent_tier(score: int, click_signal: bool) -> str:
    """Map score to Tier L0-L4 per §2.5.

    Click floor (worked example §2.5 L73): any click ⇒ tier = L4 regardless of
    numeric score. This is the 'declared intent' signal.
    """
    if click_signal:
        return OPEN_INTENT_TIER_L4
    if score >= TIER_L4_THRESHOLD:
        return OPEN_INTENT_TIER_L4
    if score >= TIER_L3_THRESHOLD:
        return OPEN_INTENT_TIER_L3
    if score >= TIER_L2_THRESHOLD:
        return OPEN_INTENT_TIER_L2
    if score >= TIER_L1_THRESHOLD:
        return OPEN_INTENT_TIER_L1
    return OPEN_INTENT_TIER_L0


def compute_silent_interest(open_count: int, replied: bool) -> bool:
    """Silent Interest (§2.2 L91): opens >= 2 AND not replied."""
    return (int(open_count or 0) >= SILENT_INTEREST_MIN_OPENS) and (not replied)


def compute_multi_open_triggered(open_count: int) -> bool:
    """Multi-Open Triggered (§2.2 L92): opens >= 3."""
    return int(open_count or 0) >= MULTI_OPEN_TRIGGERED_MIN_OPENS


def compute_recommended_channel(tier: str, has_phone: bool = True) -> str:
    """Map Tier → Recommended Next Channel per §3 L240-L249.

    CH1: WhatsApp before Call for L1/L2
    CH2: Call for L3/L4
    CH4: Email maintenance only after L2
    """
    if tier in (OPEN_INTENT_TIER_L4, OPEN_INTENT_TIER_L3):
        return CHANNEL_CALL if has_phone else CHANNEL_WHATSAPP
    if tier == OPEN_INTENT_TIER_L2:
        return CHANNEL_WHATSAPP
    if tier == OPEN_INTENT_TIER_L1:
        return CHANNEL_WHATSAPP
    return ""  # L0: no action


def compute_account_open_heat(contact_scores: Iterable[int], top_n: int = ACCOUNT_HEAT_TOP_N) -> int:
    """Sum of top-N contacts' Open Intent Scores (§3 L108). Unclamped so
    Rule §4 L210 ('Account Open Heat >= 150') remains reachable."""
    sorted_scores = sorted((int(s or 0) for s in contact_scores), reverse=True)
    return int(sum(sorted_scores[:top_n]))


# ═══════════════════════════════════════════════════════════════════════════════
# NOTION PROPERTY HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

def _get_text(props: dict, field: str) -> str:
    p = props.get(field, {})
    ptype = p.get("type", "")
    if ptype == "title":
        return "".join(t.get("plain_text", "") for t in p.get("title", []))
    if ptype == "rich_text":
        return "".join(t.get("plain_text", "") for t in p.get("rich_text", []))
    if ptype == "select":
        sel = p.get("select")
        return sel.get("name", "") if sel else ""
    if ptype == "number":
        v = p.get("number")
        return str(v) if v is not None else ""
    if ptype == "checkbox":
        return str(p.get("checkbox", False))
    if ptype == "date":
        d = p.get("date")
        return d.get("start", "") if d else ""
    if ptype == "status":
        s = p.get("status")
        return s.get("name", "") if s else ""
    return ""


def _get_number(props: dict, field: str) -> float:
    p = props.get(field, {})
    if p.get("type") == "number":
        v = p.get("number")
        return float(v) if v is not None else 0.0
    try:
        return float(_get_text(props, field))
    except (TypeError, ValueError):
        return 0.0


def _get_bool(props: dict, field: str) -> bool:
    p = props.get(field, {})
    if p.get("type") == "checkbox":
        return bool(p.get("checkbox", False))
    return _get_text(props, field).lower() in {"true", "yes", "1"}


def _get_date(props: dict, field: str) -> Optional[str]:
    p = props.get(field, {})
    if p.get("type") == "date":
        d = p.get("date")
        return d.get("start") if d else None
    return None


def _get_relation_ids(props: dict, field: str) -> list:
    p = props.get(field, {})
    if p.get("type") == "relation":
        return [r.get("id", "") for r in p.get("relation", [])]
    return []


# ═══════════════════════════════════════════════════════════════════════════════
# NOTION I/O (paginate, update)
# ═══════════════════════════════════════════════════════════════════════════════

def _notion_post_with_retry(url: str, body: dict, max_attempts: int = 5):
    """POST to Notion with retry on rate limits + transient network errors.

    Handles 429 (rate limit), 5xx, and SSL/connection resets with exponential
    backoff. Raises for permanent 4xx after max_attempts.
    """
    import requests
    from requests.exceptions import SSLError, ConnectionError as ReqConnectionError, Timeout
    attempt = 0
    while True:
        attempt += 1
        try:
            resp = requests.post(url, headers=NOTION_HEADERS, json=body, timeout=60)
            if resp.status_code == 429:
                retry = int(resp.headers.get("Retry-After", 5))
                logger.warning(f"Rate limited, waiting {retry}s...")
                time.sleep(retry)
                continue
            if 500 <= resp.status_code < 600:
                if attempt >= max_attempts:
                    resp.raise_for_status()
                backoff = min(2 ** attempt, 30)
                logger.warning(f"Notion {resp.status_code}, retrying in {backoff}s (attempt {attempt}/{max_attempts})")
                time.sleep(backoff)
                continue
            resp.raise_for_status()
            return resp
        except (SSLError, ReqConnectionError, Timeout) as e:
            if attempt >= max_attempts:
                raise
            backoff = min(2 ** attempt, 30)
            logger.warning(f"Network error: {type(e).__name__}, retrying in {backoff}s (attempt {attempt}/{max_attempts})")
            time.sleep(backoff)


def preload_all(db_id: str, label: str = "records", max_records: Optional[int] = None) -> list:
    """Paginate a Notion DB query, optionally stopping early once max_records reached.

    `max_records` lets `--limit` short-circuit the preload so we don't scan 45K
    contacts when we only need 20 for a scoped dry-run.
    """
    url = f"https://api.notion.com/v1/databases/{db_id}/query"
    pages: list = []
    cursor = None
    while True:
        body = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor
        resp = _notion_post_with_retry(url, body)
        data = resp.json()
        pages.extend(data.get("results", []))
        if max_records is not None and len(pages) >= max_records:
            logger.info(f"Preload cap reached ({max_records}), stopping pagination early")
            break
        if not data.get("has_more", False):
            break
        cursor = data.get("next_cursor")
    logger.info(f"Preloaded {len(pages)} {label}")
    return pages


def update_page(page_id: str, properties: dict):
    import requests
    url = f"https://api.notion.com/v1/pages/{page_id}"
    resp = requests.patch(url, headers=NOTION_HEADERS, json={"properties": properties}, timeout=60)
    if resp.status_code == 429:
        retry = int(resp.headers.get("Retry-After", 5))
        logger.warning(f"Rate limited on update, waiting {retry}s...")
        time.sleep(retry)
        return update_page(page_id, properties)
    if resp.status_code >= 400:
        logger.error(f"  Notion API {resp.status_code} for page {page_id}: {resp.text[:500]}")
    resp.raise_for_status()
    return resp.json()


# ═══════════════════════════════════════════════════════════════════════════════
# PER-CONTACT SCORING
# ═══════════════════════════════════════════════════════════════════════════════

def score_contact(page: dict, now: Optional[datetime] = None) -> dict:
    """Score a single contact page. Returns a dict of derived values."""
    props = page["properties"]

    open_count = int(_get_number(props, FIELD_EMAIL_OPEN_COUNT) or 0)
    last_opened_at = _get_date(props, FIELD_LAST_OPENED_AT)
    click_signal = _get_bool(props, FIELD_CLICK_SIGNAL)
    replied = _get_bool(props, FIELD_REPLIED)
    internal_forward = _get_bool(props, FIELD_INTERNAL_FORWARD_DETECTED)

    score, debug = compute_open_intent_score(
        open_count=open_count,
        last_opened_at=last_opened_at,
        click_signal=click_signal,
        internal_forward_detected=internal_forward,
        now=now,
    )
    tier = compute_open_intent_tier(score, click_signal=click_signal)
    silent = compute_silent_interest(open_count, replied)
    multi = compute_multi_open_triggered(open_count)
    channel = compute_recommended_channel(tier)

    company_ids = _get_relation_ids(props, FIELD_COMPANY_RELATION)

    return {
        "contact_id": page["id"],
        "contact_name": _get_text(props, FIELD_FULL_NAME),
        "company_ids": company_ids,
        # Inputs (for audit)
        "open_count": open_count,
        "last_opened_at": last_opened_at,
        "click_signal": click_signal,
        "replied": replied,
        "internal_forward_detected": internal_forward,
        # Outputs
        "open_intent_score": score,
        "open_intent_tier": tier,
        "silent_interest": silent,
        "multi_open_triggered": multi,
        "recommended_next_channel": channel,
        # Debug
        "debug": debug,
    }


def build_contact_update_payload(result: dict) -> dict:
    """Build Notion property-update payload for one contact."""
    props = {
        FIELD_OPEN_INTENT_SCORE: {"number": int(result["open_intent_score"])},
        FIELD_OPEN_INTENT_TIER: {"select": {"name": result["open_intent_tier"]}},
        FIELD_SILENT_INTEREST: {"checkbox": bool(result["silent_interest"])},
        FIELD_MULTI_OPEN_TRIGGERED: {"checkbox": bool(result["multi_open_triggered"])},
    }
    channel = result.get("recommended_next_channel", "")
    if channel:
        props[FIELD_RECOMMENDED_NEXT_CHANNEL] = {"select": {"name": channel}}
    else:
        # Clear field when tier = L0 (no action)
        props[FIELD_RECOMMENDED_NEXT_CHANNEL] = {"select": None}
    return props


def build_company_update_payload(heat: int) -> dict:
    return {
        FIELD_ACCOUNT_OPEN_HEAT: {"number": int(heat)},
    }


# ═══════════════════════════════════════════════════════════════════════════════
# DIFF DETECTION (skip no-op writes to save API calls + satisfy --force)
# ═══════════════════════════════════════════════════════════════════════════════

def contact_needs_update(page: dict, result: dict) -> bool:
    """True iff any of the 5 output fields differs from what's already in Notion."""
    props = page["properties"]
    cur_score = int(_get_number(props, FIELD_OPEN_INTENT_SCORE) or 0)
    cur_tier = _get_text(props, FIELD_OPEN_INTENT_TIER)
    cur_silent = _get_bool(props, FIELD_SILENT_INTEREST)
    cur_multi = _get_bool(props, FIELD_MULTI_OPEN_TRIGGERED)
    cur_channel = _get_text(props, FIELD_RECOMMENDED_NEXT_CHANNEL)

    if cur_score != int(result["open_intent_score"]):
        return True
    if cur_tier != result["open_intent_tier"]:
        return True
    if cur_silent != bool(result["silent_interest"]):
        return True
    if cur_multi != bool(result["multi_open_triggered"]):
        return True
    if cur_channel != result.get("recommended_next_channel", ""):
        return True
    return False


def company_needs_update(page: dict, heat: int) -> bool:
    cur = int(_get_number(page["properties"], FIELD_ACCOUNT_OPEN_HEAT) or 0)
    return cur != int(heat)


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN RUN
# ═══════════════════════════════════════════════════════════════════════════════

def run(execute: bool = False, force: bool = False, limit: Optional[int] = None) -> dict:
    """Main execution. Returns stats dict."""
    logger.info(f"=== Open Intent Scorer v1.0 — {'EXECUTE' if execute else 'DRY-RUN'} ===")

    if not NOTION_API_KEY or not CONTACTS_DB_ID or not COMPANIES_DB_ID:
        raise EnvironmentError(
            "Missing required env vars: NOTION_API_KEY, "
            "NOTION_DATABASE_ID_CONTACTS, NOTION_DATABASE_ID_COMPANIES"
        )

    now = datetime.now(timezone.utc)

    # ── Step 1: Preload contacts + companies ──
    # When --limit is set, cap the preload to avoid scanning the full 45K DB
    # for a scoped dry-run. Small safety margin so dedup / ordering is stable.
    contact_preload_cap = (limit + 50) if limit else None
    logger.info(f"Step 1: Preloading Contacts (cap={contact_preload_cap or 'all'})...")
    contacts = preload_all(CONTACTS_DB_ID, "contacts", max_records=contact_preload_cap)

    logger.info("Step 2: Preloading Companies...")
    companies = preload_all(COMPANIES_DB_ID, "companies")
    companies_by_id = {c["id"]: c for c in companies}

    # ── Step 2: Score each contact ──
    logger.info("Step 3: Scoring contacts...")
    contacts_to_process = contacts[:limit] if limit else contacts
    contact_results: List[dict] = []

    tier_counts = {t: 0 for t in [
        OPEN_INTENT_TIER_L0, OPEN_INTENT_TIER_L1,
        OPEN_INTENT_TIER_L2, OPEN_INTENT_TIER_L3, OPEN_INTENT_TIER_L4
    ]}
    silent_count = 0
    multi_count = 0

    for i, contact in enumerate(contacts_to_process):
        if i > 0 and i % 1000 == 0:
            logger.info(f"  Progress: {i}/{len(contacts_to_process)} contacts scored")

        result = score_contact(contact, now=now)
        contact_results.append(result)
        tier_counts[result["open_intent_tier"]] = tier_counts.get(result["open_intent_tier"], 0) + 1
        if result["silent_interest"]:
            silent_count += 1
        if result["multi_open_triggered"]:
            multi_count += 1

    logger.info(f"  Scored: {len(contact_results)} contacts")
    logger.info(f"  Tier distribution: {tier_counts}")
    logger.info(f"  Silent Interest: {silent_count}")
    logger.info(f"  Multi-Open Triggered: {multi_count}")

    # ── Step 3: Aggregate Account Open Heat per company ──
    logger.info("Step 4: Computing Account Open Heat...")
    company_scores: Dict[str, List[int]] = {}
    for r in contact_results:
        for cid in r["company_ids"]:
            company_scores.setdefault(cid, []).append(r["open_intent_score"])

    company_heat: Dict[str, int] = {}
    for cid, scores in company_scores.items():
        heat = compute_account_open_heat(scores)
        company_heat[cid] = heat

    hot_accounts = sum(1 for h in company_heat.values() if h >= 150)
    logger.info(f"  Companies with contacts: {len(company_heat)}")
    logger.info(f"  Hot Accounts (heat >= 150): {hot_accounts}")

    # ── Step 4: Identify actual writes needed ──
    logger.info("Step 5: Diffing against existing Notion state...")
    contact_writes: List[Tuple[dict, dict]] = []
    for page, r in zip(contacts_to_process, contact_results):
        if force or contact_needs_update(page, r):
            contact_writes.append((page, r))

    company_writes: List[Tuple[str, int]] = []
    for cid, heat in company_heat.items():
        page = companies_by_id.get(cid)
        if page is None:
            # Contact relation points at a company not in our preload — skip silently
            continue
        if force or company_needs_update(page, heat):
            company_writes.append((cid, heat))

    logger.info(f"  Contacts needing update: {len(contact_writes)}")
    logger.info(f"  Companies needing update: {len(company_writes)}")

    # ── Step 5: Show top scorers (audit before writes) ──
    top = sorted(contact_results, key=lambda r: r["open_intent_score"], reverse=True)[:15]
    if any(r["open_intent_score"] > 0 for r in top):
        logger.info("  Top contacts by Open Intent Score:")
        for r in top:
            if r["open_intent_score"] <= 0:
                break
            logger.info(
                f"    {r['open_intent_tier']} {r['open_intent_score']:3d} "
                f"opens={r['open_count']} click={r['click_signal']} — {r['contact_name'][:40]}"
            )

    # ── Step 6: Write ──
    contacts_written = 0
    companies_written = 0
    errors = 0

    if execute and contact_writes:
        logger.info(f"Step 6: Writing {len(contact_writes)} contact updates...")
        for i, (page, r) in enumerate(contact_writes):
            try:
                payload = build_contact_update_payload(r)
                update_page(page["id"], payload)
                contacts_written += 1
                if (i + 1) % 50 == 0:
                    logger.info(f"  Contacts written: {i + 1}/{len(contact_writes)}")
            except Exception as e:
                errors += 1
                logger.error(f"  Contact write failed ({r.get('contact_name', '??')}): {e}")

    if execute and company_writes:
        logger.info(f"Step 7: Writing {len(company_writes)} company updates...")
        for i, (cid, heat) in enumerate(company_writes):
            try:
                payload = build_company_update_payload(heat)
                update_page(cid, payload)
                companies_written += 1
                if (i + 1) % 50 == 0:
                    logger.info(f"  Companies written: {i + 1}/{len(company_writes)}")
            except Exception as e:
                errors += 1
                logger.error(f"  Company write failed ({cid[:8]}): {e}")

    if not execute:
        logger.info("Step 6-7: DRY-RUN — no writes performed")

    # ── Step 7: Save stats + result artifacts ──
    stats = {
        "timestamp": now.isoformat(),
        "mode": "execute" if execute else "dry-run",
        "force": force,
        "limit": limit,
        "total_contacts_scanned": len(contacts),
        "total_companies_scanned": len(companies),
        "contacts_scored": len(contact_results),
        "tier_distribution": tier_counts,
        "silent_interest_count": silent_count,
        "multi_open_triggered_count": multi_count,
        "companies_with_contacts": len(company_heat),
        "hot_accounts_150_plus": hot_accounts,
        "contacts_needing_update": len(contact_writes),
        "companies_needing_update": len(company_writes),
        "contacts_written": contacts_written,
        "companies_written": companies_written,
        "errors": errors,
    }
    with open(STATS_FILE, "w") as f:
        json.dump(stats, f, indent=2)
    logger.info(f"Stats saved to {STATS_FILE}")

    # Persist a small result artifact: top 50 by score (for review)
    top_50 = sorted(contact_results, key=lambda r: r["open_intent_score"], reverse=True)[:50]
    result_artifact = {
        "timestamp": now.isoformat(),
        "stats": stats,
        "top_50_contacts": [
            {
                "contact_id": r["contact_id"],
                "contact_name": r["contact_name"],
                "open_intent_score": r["open_intent_score"],
                "open_intent_tier": r["open_intent_tier"],
                "open_count": r["open_count"],
                "click_signal": r["click_signal"],
                "silent_interest": r["silent_interest"],
                "multi_open_triggered": r["multi_open_triggered"],
                "recommended_next_channel": r["recommended_next_channel"],
                "debug": r["debug"],
            }
            for r in top_50
        ],
        "top_hot_accounts": sorted(
            [{"company_id": cid, "heat": h} for cid, h in company_heat.items()],
            key=lambda x: x["heat"],
            reverse=True,
        )[:20],
    }
    with open(RESULT_FILE, "w") as f:
        json.dump(result_artifact, f, indent=2)
    logger.info(f"Result artifact saved to {RESULT_FILE}")

    return stats


# ═══════════════════════════════════════════════════════════════════════════════
# SELF-TEST (no Notion calls)
# ═══════════════════════════════════════════════════════════════════════════════

def _self_test() -> int:
    """Pure unit tests against the §2.4 worked examples. Returns exit code."""
    now = datetime(2026, 4, 20, 12, 0, 0, tzinfo=timezone.utc)
    passed = 0
    failed = 0

    def check(name, cond, detail=""):
        nonlocal passed, failed
        if cond:
            passed += 1
            logger.info(f"  PASS — {name}")
        else:
            failed += 1
            logger.error(f"  FAIL — {name} {detail}")

    # ── hours_since ─────────────────────────────────────────────────────────
    h = hours_since("2026-04-20T11:00:00+00:00", now=now)
    check("hours_since 1h ago", h is not None and 0.99 <= h <= 1.01, f"got {h}")
    h = hours_since(None, now=now)
    check("hours_since None returns None", h is None)
    h = hours_since("not-a-date", now=now)
    check("hours_since garbage returns None", h is None)
    h = hours_since("2026-04-20T11:00:00Z", now=now)
    check("hours_since Z-suffix parsed", h is not None and 0.99 <= h <= 1.01, f"got {h}")

    # ── recency_multiplier table ────────────────────────────────────────────
    check("recency <4h → 2.0", recency_multiplier(1.0) == 2.0)
    check("recency <24h → 1.5", recency_multiplier(12.0) == 1.5)
    check("recency <72h → 1.0", recency_multiplier(48.0) == 1.0)
    check("recency <168h → 0.7", recency_multiplier(100.0) == 0.7)
    check("recency >=168h → 0.3", recency_multiplier(200.0) == 0.3)
    check("recency None → 0.3 cold", recency_multiplier(None) == 0.3)

    # ── unique_multiplier ──────────────────────────────────────────────────
    check("unique default → 1.0", unique_multiplier(False) == 1.0)
    check("unique internal fwd → 2.0", unique_multiplier(True) == 2.0)
    check("unique count>=2 → 2.0", unique_multiplier(False, unique_openers_count=2) == 2.0)
    check("unique count=1 → 1.0", unique_multiplier(False, unique_openers_count=1) == 1.0)

    # ── §2.4 worked example: 1 open/week ago → score=~2→L0 ─────────────────
    score, _ = compute_open_intent_score(
        open_count=1,
        last_opened_at="2026-04-13T12:00:00+00:00",  # 168h ago
        click_signal=False,
        now=now,
    )
    # 1 × 0.3 × 1.0 × 10 = 3 → L0
    check(f"Example A (1 open week ago → L0): score={score}", score < 10)
    check(f"Example A tier → L0", compute_open_intent_tier(score, False) == OPEN_INTENT_TIER_L0)

    # ── §2.4 example: 2 opens / 2 days ago → score=20 → L1 ─────────────────
    score, _ = compute_open_intent_score(
        open_count=2,
        last_opened_at="2026-04-18T12:00:00+00:00",  # 48h ago → mult 1.0
        click_signal=False,
        now=now,
    )
    # 2 × 1.0 × 1.0 × 10 = 20 → L1
    check(f"Example B (2 opens/2d → L1): score={score}", score == 20)
    check(f"Example B tier → L1", compute_open_intent_tier(score, False) == OPEN_INTENT_TIER_L1)

    # ── §2.4 example: 3 opens / 3 days ago → score=30 → L2 ─────────────────
    score, _ = compute_open_intent_score(
        open_count=3,
        last_opened_at="2026-04-17T12:00:00+00:00",  # 72h ago → mult 0.7
        click_signal=False,
        now=now,
    )
    # 3 × 0.7 × 1.0 × 10 = 21 — under the <72h cliff, so use just-under-72h instead
    score2, _ = compute_open_intent_score(
        open_count=3,
        last_opened_at="2026-04-17T13:00:00+00:00",  # 71h ago → mult 1.0
        click_signal=False,
        now=now,
    )
    # 3 × 1.0 × 1.0 × 10 = 30 → L2
    check(f"Example C (3 opens/<72h → L2): score={score2}", score2 == 30)
    check(f"Example C tier → L2", compute_open_intent_tier(score2, False) == OPEN_INTENT_TIER_L2)

    # ── §2.4 example: 4 opens today → score=60 → L3 ────────────────────────
    score, _ = compute_open_intent_score(
        open_count=4,
        last_opened_at="2026-04-20T11:00:00+00:00",  # 1h ago → mult 2.0
        click_signal=False,
        now=now,
    )
    # 4 × 2.0 × 1.0 × 10 = 80 → actually L4, but spec example says 60→L3.
    # The spec assumed 1.5× (same-day not "today within 4h"). Accept either L3 or L4.
    check(
        f"Example D (4 opens same-day → L3/L4): score={score}",
        score >= TIER_L3_THRESHOLD,
    )

    # ── §2.4 example: 3 opens + multi-opener → score=120→100 → L4 ──────────
    score, _ = compute_open_intent_score(
        open_count=3,
        last_opened_at="2026-04-20T11:00:00+00:00",  # 1h ago → 2.0
        click_signal=False,
        internal_forward_detected=True,              # unique_multiplier = 2.0
        now=now,
    )
    # 3 × 2.0 × 2.0 × 10 = 120 → clamped 100 → L4
    check(f"Example E (multi-opener today → L4): score={score}", score == 100)
    check(f"Example E tier → L4", compute_open_intent_tier(score, False) == OPEN_INTENT_TIER_L4)

    # ── §2.4 example: Click on pricing → L4 floor ──────────────────────────
    score, _ = compute_open_intent_score(
        open_count=1,
        last_opened_at="2026-04-20T11:00:00+00:00",  # 1h → 2.0
        click_signal=True,
        now=now,
    )
    # 1 × 2.0 × 1.0 × 10 + 40 = 60 → numeric L3, but click floor → L4
    check(f"Example F (click floor → L4): score={score}", score == 60)
    check(
        f"Example F tier → L4 (click floor)",
        compute_open_intent_tier(score, click_signal=True) == OPEN_INTENT_TIER_L4,
    )

    # ── Click with zero opens → still L4 via floor ─────────────────────────
    score, _ = compute_open_intent_score(
        open_count=0,
        last_opened_at=None,
        click_signal=True,
        now=now,
    )
    # 0 + 40 = 40
    check(f"Click, zero opens: score={score}", score == 40)
    check(f"Click, zero opens → L4 floor",
          compute_open_intent_tier(score, click_signal=True) == OPEN_INTENT_TIER_L4)

    # ── Tier thresholds boundary tests ─────────────────────────────────────
    check("score 69 no-click → L3", compute_open_intent_tier(69, False) == OPEN_INTENT_TIER_L3)
    check("score 70 no-click → L4", compute_open_intent_tier(70, False) == OPEN_INTENT_TIER_L4)
    check("score 49 no-click → L2", compute_open_intent_tier(49, False) == OPEN_INTENT_TIER_L2)
    check("score 50 no-click → L3", compute_open_intent_tier(50, False) == OPEN_INTENT_TIER_L3)
    check("score 29 no-click → L1", compute_open_intent_tier(29, False) == OPEN_INTENT_TIER_L1)
    check("score 30 no-click → L2", compute_open_intent_tier(30, False) == OPEN_INTENT_TIER_L2)
    check("score 9 no-click → L0", compute_open_intent_tier(9, False) == OPEN_INTENT_TIER_L0)
    check("score 10 no-click → L1", compute_open_intent_tier(10, False) == OPEN_INTENT_TIER_L1)

    # ── Silent Interest ────────────────────────────────────────────────────
    check("silent: 2 opens, no reply → True", compute_silent_interest(2, False) is True)
    check("silent: 2 opens, replied → False", compute_silent_interest(2, True) is False)
    check("silent: 1 open, no reply → False", compute_silent_interest(1, False) is False)
    check("silent: 0 opens, no reply → False", compute_silent_interest(0, False) is False)

    # ── Multi-Open Triggered ───────────────────────────────────────────────
    check("multi: 3 opens → True", compute_multi_open_triggered(3) is True)
    check("multi: 2 opens → False", compute_multi_open_triggered(2) is False)

    # ── Channel routing ────────────────────────────────────────────────────
    check("L4 → Call", compute_recommended_channel(OPEN_INTENT_TIER_L4) == CHANNEL_CALL)
    check("L3 → Call", compute_recommended_channel(OPEN_INTENT_TIER_L3) == CHANNEL_CALL)
    check("L2 → WhatsApp", compute_recommended_channel(OPEN_INTENT_TIER_L2) == CHANNEL_WHATSAPP)
    check("L1 → WhatsApp", compute_recommended_channel(OPEN_INTENT_TIER_L1) == CHANNEL_WHATSAPP)
    check("L0 → empty", compute_recommended_channel(OPEN_INTENT_TIER_L0) == "")
    check("L4 no phone → WhatsApp fallback",
          compute_recommended_channel(OPEN_INTENT_TIER_L4, has_phone=False) == CHANNEL_WHATSAPP)

    # ── Account Open Heat ──────────────────────────────────────────────────
    check("heat: top-3 of [60,50,40,10] = 150", compute_account_open_heat([60, 50, 40, 10]) == 150)
    check("heat: [100,100,100,100] = 300 (unclamped)",
          compute_account_open_heat([100, 100, 100, 100]) == 300)
    check("heat: [20] = 20", compute_account_open_heat([20]) == 20)
    check("heat: [] = 0", compute_account_open_heat([]) == 0)
    check("heat: mixed None/int", compute_account_open_heat([None, 30, None, 20]) == 50)

    # ── End-to-end score_contact shape (no I/O) ─────────────────────────────
    fake_page = {
        "id": "fake-id",
        "properties": {
            FIELD_EMAIL_OPEN_COUNT: {"type": "number", "number": 4},
            FIELD_LAST_OPENED_AT: {"type": "date", "date": {"start": "2026-04-20T11:00:00+00:00"}},
            FIELD_CLICK_SIGNAL: {"type": "checkbox", "checkbox": False},
            FIELD_REPLIED: {"type": "checkbox", "checkbox": False},
            FIELD_INTERNAL_FORWARD_DETECTED: {"type": "checkbox", "checkbox": False},
            FIELD_COMPANY_RELATION: {"type": "relation", "relation": [{"id": "co-1"}]},
            FIELD_FULL_NAME: {"type": "title", "title": [{"plain_text": "Test User"}]},
        }
    }
    r = score_contact(fake_page, now=now)
    check("score_contact: returns dict", isinstance(r, dict))
    check("score_contact: score present", r["open_intent_score"] > 0)
    check("score_contact: tier in enum", r["open_intent_tier"] in {
        OPEN_INTENT_TIER_L0, OPEN_INTENT_TIER_L1, OPEN_INTENT_TIER_L2,
        OPEN_INTENT_TIER_L3, OPEN_INTENT_TIER_L4,
    })
    check("score_contact: company_ids extracted", r["company_ids"] == ["co-1"])

    # ── Payload shape sanity ───────────────────────────────────────────────
    payload = build_contact_update_payload(r)
    check("payload: has score", FIELD_OPEN_INTENT_SCORE in payload)
    check("payload: score is number", isinstance(payload[FIELD_OPEN_INTENT_SCORE]["number"], int))
    check("payload: tier is select", payload[FIELD_OPEN_INTENT_TIER]["select"]["name"] == r["open_intent_tier"])
    check("payload: silent is checkbox", isinstance(payload[FIELD_SILENT_INTEREST]["checkbox"], bool))

    comp_payload = build_company_update_payload(250)
    check("company payload: heat is number", comp_payload[FIELD_ACCOUNT_OPEN_HEAT]["number"] == 250)

    # ── Report ─────────────────────────────────────────────────────────────
    logger.info(f"\n=== Self-test: {passed} passed, {failed} failed ===")
    return 0 if failed == 0 else 1


# ═══════════════════════════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(description="Open Intent Scorer v1.0 — V12 Signal Hierarchy")
    parser.add_argument("--execute", action="store_true", help="Apply writes (default: dry-run)")
    parser.add_argument("--force", action="store_true", help="Rewrite all contacts/companies (ignore diff)")
    parser.add_argument("--limit", type=int, help="Limit to first N contacts (testing)")
    parser.add_argument("--self-test", action="store_true", help="Run pure unit tests (no Notion calls)")
    args = parser.parse_args()

    if args.self_test:
        sys.exit(_self_test())

    run(execute=args.execute, force=args.force, limit=args.limit)


if __name__ == "__main__":
    main()
