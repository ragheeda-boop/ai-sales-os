#!/usr/bin/env python3
"""
AI Sales OS — Pipeline Orchestrator v1.0
scripts/governance/pipeline_orchestrator.py

WHAT IT DOES
────────────
Inspects every Company and Contact in the main Notion CRM and assigns 10
new orchestration fields that control which automation engine may act on each
record.

Three pipelines feed the unified CRM:
  • Apollo          – B2B corporate contacts, formal email sequences
  • Engineering-Offices (مكاتب هندسية) – Ministry-licensed engineering offices,
                    75% personal Gmail, WhatsApp-first channel
  • Contractors (Muqawil) – scraped contractors, classification-graded, call-first

HOW SOURCE IS INFERRED
──────────────────────
Step 1  Cross-reference scan — load ALL emails from the EO Notion DB and the
        Contractors Notion DB. Any main-CRM email that appears in these sets
        is immediately tagged as that source.

Step 2  Domain-based inference — government/ministry domain patterns → EO.

Step 3  Personal-email inference — personal email domains (Gmail, Hotmail…)
        combined with no Apollo Account ID and no Apollo sequence engagement
        → tentatively tagged EO or Contractors (ambiguous; marked Mixed if
        both are plausible).

Step 4  Apollo default — everything with an Apollo Contact ID and a corporate
        email that is NOT in steps 1-3 is tagged Apollo.

Step 5  Mixed/conflict detection — records that appear in >1 pipeline DB
        get Conflict Status = Multi-Source and Routing Authority = Conflict-Hold.

ORCHESTRATION FIELDS WRITTEN
─────────────────────────────
  Pipeline Source    select   Apollo / Engineering-Offices / Contractors / Mixed
  Source History     text     append-only: "<source> @ <date>" entries
  ICP Type           select   B2B-Corporate / Ministry-Office / Contractor / Mixed
  Primary Pipeline   select   Apollo / Engineering-Offices / Contractors
  Pipeline Priority  select   P1 / P2 / P3
  Routing Authority  select   Apollo-Auto / EO-Manual / Contractor-Manual / Conflict-Hold
  Conflict Status    select   Clean / Multi-Source / Under-Review / Resolved
  Preferred Channel  select   Email / WhatsApp / Phone / Mixed
  Execution Mode     select   Automated / Semi-Auto / Manual-Only / Paused
  Next Best Engine   select   auto_tasks / auto_sequence / channel_router / manual / none

SAFETY GUARANTEES
─────────────────
• Read-only source detection — never touches the EO or Contractors DBs.
• Does NOT overwrite Conflict Status = Under-Review or Resolved (human set).
• Does NOT overwrite Routing Authority = Conflict-Hold if already set manually.
• Idempotent — same inputs produce same outputs on re-run.
• Dry-run mode (--dry-run) logs all would-be changes without writing.
• Per-page failure is non-fatal — errors logged and skipped.

USAGE
─────
    python governance/pipeline_orchestrator.py                    # run (incremental)
    python governance/pipeline_orchestrator.py --dry-run          # preview only
    python governance/pipeline_orchestrator.py --full             # scan ALL records
    python governance/pipeline_orchestrator.py --limit 200        # cap records
    python governance/pipeline_orchestrator.py --contacts-only    # skip Companies
    python governance/pipeline_orchestrator.py --companies-only   # skip Contacts
"""
import sys as _sys, os as _os
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))

import os
import sys
import json
import csv
import logging
import time
import argparse
from datetime import date, datetime, timezone
from typing import Dict, List, Optional, Set, Tuple
from collections import defaultdict
from dotenv import load_dotenv

load_dotenv()

from core.notion_helpers import (
    rate_limiter,
    notion_request,
    NOTION_BASE_URL,
    NOTION_DATABASE_ID_CONTACTS,
)
from core.constants import (
    # Orchestration fields
    FIELD_PIPELINE_SOURCE, FIELD_SOURCE_HISTORY, FIELD_ICP_TYPE,
    FIELD_PRIMARY_PIPELINE, FIELD_PIPELINE_PRIORITY,
    FIELD_ROUTING_AUTHORITY, FIELD_CONFLICT_STATUS,
    FIELD_PREFERRED_CHANNEL, FIELD_EXECUTION_MODE, FIELD_NEXT_BEST_ENGINE,
    # Source values
    PIPELINE_SRC_APOLLO, PIPELINE_SRC_EO, PIPELINE_SRC_MUQAWIL,
    PIPELINE_SRC_MIXED, PIPELINE_SRC_UNKNOWN,
    # ICP types
    ICP_TYPE_B2B_CORP, ICP_TYPE_MINISTRY, ICP_TYPE_CONTRACTOR,
    ICP_TYPE_MIXED, ICP_TYPE_UNKNOWN,
    # Pipeline
    PRIMARY_PIPELINE_APOLLO, PRIMARY_PIPELINE_EO, PRIMARY_PIPELINE_MUQAWIL,
    PIPELINE_PRIORITY_P1, PIPELINE_PRIORITY_P2, PIPELINE_PRIORITY_P3,
    # Routing
    ROUTING_AUTH_APOLLO_AUTO, ROUTING_AUTH_EO_MANUAL,
    ROUTING_AUTH_MUQAWIL_MANUAL, ROUTING_AUTH_CONFLICT_HOLD,
    # Conflict
    CONFLICT_STATUS_CLEAN, CONFLICT_STATUS_MULTI_SRC,
    CONFLICT_STATUS_UNDER_REVIEW, CONFLICT_STATUS_RESOLVED,
    # Channel
    CHANNEL_EMAIL, CHANNEL_WHATSAPP, CHANNEL_PHONE,
    CHANNEL_MIXED, CHANNEL_UNKNOWN,
    # Execution
    EXEC_MODE_AUTOMATED, EXEC_MODE_SEMI_AUTO, EXEC_MODE_MANUAL, EXEC_MODE_PAUSED,
    # Engine
    ENGINE_AUTO_TASKS, ENGINE_AUTO_SEQ, ENGINE_CHANNEL_ROUTER,
    ENGINE_MANUAL, ENGINE_NONE,
    # Rules map
    PIPELINE_ROUTING_MAP,
    # DB identifiers
    EO_NOTION_DB_ID, MUQAWIL_NOTION_DB_ID,
    EO_EMAIL_FIELD, EO_MOBILE_FIELD, EO_WA_FIELD,
    # Signal helpers
    PERSONAL_EMAIL_DOMAINS, MINISTRY_DOMAIN_PATTERNS,
    # Core contact fields
    FIELD_EMAIL, FIELD_APOLLO_CONTACT_ID,
    FIELD_OUTREACH_STATUS, FIELD_LEAD_SCORE, FIELD_LEAD_TIER,
    OUTREACH_BLOCKED,
    SCORE_HOT, SCORE_WARM,
    TIER_HOT, TIER_WARM,
)

# ─── Env / config ─────────────────────────────────────────────────────────────

NOTION_DATABASE_ID_COMPANIES = os.getenv("NOTION_DATABASE_ID_COMPANIES")

# ─── Logging ──────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "pipeline_orchestrator.log"),
            encoding="utf-8",
        ),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)

TODAY_STR = date.today().isoformat()


# ══════════════════════════════════════════════════════════════════════════════
# STEP 1 — Build cross-pipeline lookup maps from EO + Contractors DBs
# ══════════════════════════════════════════════════════════════════════════════

def _fetch_all_pages(db_id: str, fields_filter: Optional[List[str]] = None) -> List[Dict]:
    """Paginate through a Notion database and return all raw page dicts."""
    pages = []
    cursor = None
    while True:
        body: Dict = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor
        rate_limiter.wait()
        try:
            resp = notion_request("POST", f"{NOTION_BASE_URL}/databases/{db_id}/query", json=body)
            data = resp.json()
        except Exception as e:
            logger.error(f"[CrossRef] DB {db_id} fetch error: {e}")
            break
        pages.extend(data.get("results", []))
        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")
    return pages


def _get_text(props: Dict, field: str) -> str:
    """Extract plain text from a Notion property (rich_text, title, email, phone_number)."""
    p = props.get(field, {})
    ptype = p.get("type", "")
    if ptype == "email":
        return (p.get("email") or "").strip().lower()
    if ptype == "phone_number":
        return (p.get("phone_number") or "").strip()
    if ptype in ("rich_text", "title"):
        parts = p.get(ptype, [])
        return "".join(t.get("plain_text", "") for t in parts).strip()
    return ""


# ─── Cross-ref disk cache (24-hour TTL) ───────────────────────────────────────
_CACHE_DIR  = os.path.dirname(os.path.abspath(__file__))
_CACHE_EO   = os.path.join(_CACHE_DIR, "crossref_cache_eo.json")
_CACHE_MUQ  = os.path.join(_CACHE_DIR, "crossref_cache_muqawil.json")
_CACHE_TTL  = 86_400  # 24 hours

# Local Muqawil CSV path (relative to this script's repo root)
_MUQAWIL_CSV = os.path.join(
    os.path.dirname(_CACHE_DIR),  # scripts/
    os.pardir,                     # repo root
    "pipelines", "muqawil", "output", "muqawil_contractors.csv",
)


def _load_crossref_cache(path: str) -> Optional[Tuple[Dict, Dict]]:
    """Return (email_map, mobile_map) from cache if fresh, else None."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            cached = json.load(f)
        age = time.time() - cached.get("cached_at", 0)
        if age < _CACHE_TTL:
            logger.info(f"[CrossRef] Cache HIT: {path} (age {age/3600:.1f}h)")
            return cached["email_map"], cached["mobile_map"]
        logger.info(f"[CrossRef] Cache STALE: {path} (age {age/3600:.1f}h) — refreshing")
    except (FileNotFoundError, KeyError, json.JSONDecodeError):
        logger.info(f"[CrossRef] Cache MISS: {path}")
    return None


def _save_crossref_cache(path: str, email_map: Dict, mobile_map: Dict) -> None:
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"cached_at": time.time(),
                       "email_map": email_map,
                       "mobile_map": mobile_map}, f)
        logger.info(f"[CrossRef] Cache SAVED: {path} ({len(email_map)} emails, {len(mobile_map)} mobiles)")
    except Exception as e:
        logger.warning(f"[CrossRef] Cache write failed ({path}): {e}")


def build_eo_lookup(no_cache: bool = False) -> Tuple[Dict[str, str], Dict[str, str]]:
    """
    Returns:
        email_to_page_id : {email_lower: eo_page_id}
        mobile_to_page_id: {normalised_mobile: eo_page_id}
    """
    if not no_cache:
        cached = _load_crossref_cache(_CACHE_EO)
        if cached:
            return cached

    logger.info("[CrossRef] Loading Engineering Offices DB…")
    pages = _fetch_all_pages(EO_NOTION_DB_ID)
    email_map: Dict[str, str] = {}
    mobile_map: Dict[str, str] = {}
    for p in pages:
        props = p.get("properties", {})
        page_id = p["id"]
        email = _get_text(props, EO_EMAIL_FIELD)
        if email:
            email_map[email] = page_id
        for mf in (EO_MOBILE_FIELD, EO_WA_FIELD):
            mobile = _get_text(props, mf)
            norm = _normalise_phone(mobile)
            if norm:
                mobile_map[norm] = page_id
    logger.info(f"[CrossRef]   EO: {len(email_map)} emails, {len(mobile_map)} mobiles indexed")
    _save_crossref_cache(_CACHE_EO, email_map, mobile_map)
    return email_map, mobile_map


def _build_muqawil_from_csv() -> Tuple[Dict[str, str], Dict[str, str]]:
    """
    Build Muqawil lookup from local CSV (primary path — instant, no API calls).
    Returns ({email: 'csv:<membership_number>'}, {phone: 'csv:<membership_number>'}).
    The 'page_id' values use the 'csv:' prefix to mark them as CSV-sourced identifiers
    (not real Notion page IDs, but sufficient for cross-reference detection).
    """
    csv_path = os.path.normpath(_MUQAWIL_CSV)
    if not os.path.exists(csv_path):
        logger.warning(f"[CrossRef] Muqawil CSV not found at {csv_path} — falling back to Notion API")
        return {}, {}

    email_map: Dict[str, str] = {}
    mobile_map: Dict[str, str] = {}
    count = 0
    try:
        with open(csv_path, encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                mid = row.get("membership_number", "").strip() or str(count)
                ref = f"csv:{mid}"

                email = (row.get("email") or "").strip().lower()
                if email and "@" in email:
                    email_map[email] = ref

                phone = (row.get("phone") or "").strip()
                norm = _normalise_phone(phone)
                if norm:
                    mobile_map[norm] = ref

                count += 1
    except Exception as e:
        logger.error(f"[CrossRef] Muqawil CSV read error: {e}")
        return {}, {}

    logger.info(f"[CrossRef]   Muqawil CSV: {count} rows → {len(email_map)} emails, {len(mobile_map)} phones indexed")
    return email_map, mobile_map


def build_muqawil_lookup(no_cache: bool = False) -> Tuple[Dict[str, str], Dict[str, str]]:
    """
    Returns:
        email_to_page_id : {email_lower: muqawil_page_id|csv_ref}
        mobile_to_page_id: {normalised_mobile: muqawil_page_id|csv_ref}

    Priority: disk cache → local CSV → Notion API (fallback only).
    Local CSV is preferred over Notion API because the Muqawil DB has 14K+
    records and causes severe Notion rate limiting.
    """
    if not no_cache:
        cached = _load_crossref_cache(_CACHE_MUQ)
        if cached:
            return cached

    # Try local CSV first (fast, no API calls)
    email_map, mobile_map = _build_muqawil_from_csv()
    if email_map or mobile_map:
        _save_crossref_cache(_CACHE_MUQ, email_map, mobile_map)
        return email_map, mobile_map

    # Fallback: Notion API (slow — only if CSV unavailable)
    logger.info("[CrossRef] Loading Contractors (Muqawil) DB via Notion API (CSV unavailable)…")
    pages = _fetch_all_pages(MUQAWIL_NOTION_DB_ID)
    email_map = {}
    mobile_map = {}
    for p in pages:
        props = p.get("properties", {})
        page_id = p["id"]
        email = _get_text(props, "Main Email")
        if email:
            email_map[email] = page_id
        mobile = _get_text(props, "Mobile")
        norm = _normalise_phone(mobile)
        if norm:
            mobile_map[norm] = page_id
    logger.info(f"[CrossRef]   Muqawil Notion: {len(email_map)} emails, {len(mobile_map)} mobiles indexed")
    _save_crossref_cache(_CACHE_MUQ, email_map, mobile_map)
    return email_map, mobile_map


def _normalise_phone(phone: str) -> str:
    """Strip non-digit characters and normalise Saudi numbers."""
    if not phone:
        return ""
    digits = "".join(c for c in phone if c.isdigit())
    if digits.startswith("00966"):
        digits = "966" + digits[5:]
    elif digits.startswith("05") and len(digits) >= 9:
        digits = "966" + digits[1:]
    return digits if len(digits) >= 9 else ""


# ══════════════════════════════════════════════════════════════════════════════
# STEP 2 — Source inference per contact
# ══════════════════════════════════════════════════════════════════════════════

def _is_personal_email(email: str) -> bool:
    domain = email.split("@")[-1].lower() if "@" in email else ""
    return domain in PERSONAL_EMAIL_DOMAINS


def _is_ministry_domain(email: str) -> bool:
    domain = email.split("@")[-1].lower() if "@" in email else ""
    return any(domain.endswith(pat.lstrip(".")) or domain == pat.lstrip(".")
               for pat in MINISTRY_DOMAIN_PATTERNS)


def infer_contact_source(
    page_id: str,
    props: Dict,
    eo_email_map: Dict[str, str],
    eo_mobile_map: Dict[str, str],
    muqawil_email_map: Dict[str, str],
    muqawil_mobile_map: Dict[str, str],
) -> Dict:
    """
    Determine the pipeline source, routing, and channel for a single Contact page.

    Returns a dict with keys matching PIPELINE_ROUTING_MAP output + extras:
        source, primary_pipeline, pipeline_priority, conflict_status, icp_type,
        routing_authority, preferred_channel, execution_mode, next_best_engine,
        source_history_entry, conflict_note
    """
    email_raw = ""
    ep = props.get(FIELD_EMAIL, {})
    if ep.get("type") == "email":
        email_raw = (ep.get("email") or "").strip().lower()

    phone_raw = ""
    for pf in ("Work Direct Phone", "Mobile Phone", "Home Phone"):
        ph = props.get(pf, {})
        if ph.get("type") == "phone_number":
            phone_raw = (ph.get("phone_number") or "").strip()
            if phone_raw:
                break
    phone_norm = _normalise_phone(phone_raw)

    # Apollo Contact ID present?
    apollo_id = ""
    ap = props.get("Apollo Contact Id", {})
    if ap.get("type") == "rich_text":
        apollo_id = "".join(t.get("plain_text", "") for t in ap.get("rich_text", [])).strip()

    # Lead score
    score_val = (props.get("Lead Score", {}).get("number") or 0)

    # Determine source hits
    in_eo      = (email_raw and email_raw in eo_email_map) or \
                 (phone_norm and phone_norm in eo_mobile_map)
    in_muqawil = (email_raw and email_raw in muqawil_email_map) or \
                 (phone_norm and phone_norm in muqawil_mobile_map)

    sources: List[str] = []
    if in_eo:
        sources.append(PIPELINE_SRC_EO)
    if in_muqawil:
        sources.append(PIPELINE_SRC_MUQAWIL)

    # Ministry domain → EO even if not in DB (new match not yet synced)
    if not in_eo and email_raw and _is_ministry_domain(email_raw):
        sources.append(PIPELINE_SRC_EO)

    # If nothing so far, check Apollo signals
    if not sources:
        if apollo_id:
            sources.append(PIPELINE_SRC_APOLLO)
        elif _is_personal_email(email_raw) and not apollo_id:
            # Personal email without Apollo ID — ambiguous; treat as Mixed
            sources.append(PIPELINE_SRC_MIXED)
        else:
            sources.append(PIPELINE_SRC_UNKNOWN)

    # Deduplicate while preserving order
    seen: Set[str] = set()
    sources = [s for s in sources if not (s in seen or seen.add(s))]

    # Determine primary source
    if len(sources) == 1:
        primary_src = sources[0]
        conflict = CONFLICT_STATUS_CLEAN
    elif PIPELINE_SRC_MIXED in sources:
        primary_src = PIPELINE_SRC_MIXED
        conflict = CONFLICT_STATUS_MULTI_SRC
    else:
        # Multiple concrete pipelines → multi-source conflict
        # Tiebreak: live-signal priority (EO > Muqawil > Apollo for personal;
        # Apollo wins for corporate email)
        if not _is_personal_email(email_raw) and PIPELINE_SRC_APOLLO in sources:
            primary_src = PIPELINE_SRC_APOLLO
        elif PIPELINE_SRC_EO in sources:
            primary_src = PIPELINE_SRC_EO
        else:
            primary_src = PIPELINE_SRC_MUQAWIL
        conflict = CONFLICT_STATUS_MULTI_SRC

    # Lookup routing rules for the primary source
    rules = PIPELINE_ROUTING_MAP.get(primary_src, PIPELINE_ROUTING_MAP[PIPELINE_SRC_MIXED])

    # Derive primary pipeline label
    primary_pipeline = {
        PIPELINE_SRC_APOLLO:  PRIMARY_PIPELINE_APOLLO,
        PIPELINE_SRC_EO:      PRIMARY_PIPELINE_EO,
        PIPELINE_SRC_MUQAWIL: PRIMARY_PIPELINE_MUQAWIL,
    }.get(primary_src, PRIMARY_PIPELINE_APOLLO)

    # Pipeline Priority based on Lead Score
    if score_val >= SCORE_HOT:
        priority = PIPELINE_PRIORITY_P1
    elif score_val >= SCORE_WARM:
        priority = PIPELINE_PRIORITY_P2
    else:
        priority = PIPELINE_PRIORITY_P3

    # Override execution mode if outreach is blocked
    outreach_status = ""
    osp = props.get(FIELD_OUTREACH_STATUS, {})
    if osp.get("type") == "select":
        outreach_status = (osp.get("select") or {}).get("name", "")
    if outreach_status in OUTREACH_BLOCKED:
        exec_mode = EXEC_MODE_PAUSED
        routing_auth = ROUTING_AUTH_CONFLICT_HOLD
        next_engine  = ENGINE_NONE
    else:
        exec_mode    = rules["execution_mode"]
        routing_auth = rules["routing_authority"]
        next_engine  = rules["next_best_engine"]

    # Preferred channel: respect WhatsApp availability for EO records
    preferred_channel = rules["preferred_channel"]
    if primary_src == PIPELINE_SRC_EO and not phone_norm:
        # No phone → email is fallback if personal email available
        if email_raw:
            preferred_channel = CHANNEL_EMAIL

    source_history_entry = f"{primary_src} @ {TODAY_STR}"

    return {
        "source":               primary_src,
        "source_sources":       sources,
        "primary_pipeline":     primary_pipeline,
        "icp_type":             rules["icp_type"],
        "pipeline_priority":    priority,
        "routing_authority":    routing_auth,
        "conflict_status":      conflict,
        "preferred_channel":    preferred_channel,
        "execution_mode":       exec_mode,
        "next_best_engine":     next_engine,
        "source_history_entry": source_history_entry,
    }


# ══════════════════════════════════════════════════════════════════════════════
# STEP 3 — Build Notion PATCH payload
# ══════════════════════════════════════════════════════════════════════════════

def _rt(text: str) -> Dict:
    """Notion rich_text helper."""
    return {"rich_text": [{"type": "text", "text": {"content": text[:2000]}}]}


def _sel(name: str) -> Dict:
    """Notion select helper."""
    return {"select": {"name": name}}


def build_patch_payload(
    inferred: Dict,
    existing_props: Dict,
    dry_run: bool = False,
) -> Tuple[Dict, List[str]]:
    """
    Compare inferred values against existing Notion properties.
    Returns (props_to_write, changes_list).

    Safety rules:
    • NEVER overwrite Conflict Status = Under-Review or Resolved (human-set).
    • NEVER overwrite Routing Authority = Conflict-Hold that was set manually
      unless the new inference ALSO concludes Conflict-Hold.
    • Source History is append-only — never truncated.
    """
    props: Dict = {}
    changes: List[str] = []

    def _current_select(field: str) -> str:
        p = existing_props.get(field, {})
        if p.get("type") == "select":
            return (p.get("select") or {}).get("name", "")
        return ""

    def _current_text(field: str) -> str:
        p = existing_props.get(field, {})
        if p.get("type") == "rich_text":
            return "".join(t.get("plain_text", "") for t in p.get("rich_text", [])).strip()
        return ""

    # ── Conflict Status guard ──
    existing_conflict = _current_select(FIELD_CONFLICT_STATUS)
    if existing_conflict in (CONFLICT_STATUS_UNDER_REVIEW, CONFLICT_STATUS_RESOLVED):
        # Human has reviewed — do not overwrite
        new_conflict = existing_conflict
    else:
        new_conflict = inferred["conflict_status"]

    # ── Routing Authority guard ──
    existing_routing = _current_select(FIELD_ROUTING_AUTHORITY)
    if existing_routing == ROUTING_AUTH_CONFLICT_HOLD and inferred["routing_authority"] != ROUTING_AUTH_CONFLICT_HOLD:
        # Manual hold — preserve unless inference also says hold
        new_routing = ROUTING_AUTH_CONFLICT_HOLD
    else:
        new_routing = inferred["routing_authority"]

    # ── Source History (append-only) ──
    existing_history = _current_text(FIELD_SOURCE_HISTORY)
    entry = inferred["source_history_entry"]
    if entry not in existing_history:
        new_history = (existing_history + " | " + entry).strip(" | ")
        props[FIELD_SOURCE_HISTORY] = _rt(new_history)
        changes.append(f"history+={entry}")

    # ── Write new fields if changed ──
    field_map = {
        FIELD_PIPELINE_SOURCE:   (inferred["source"],            _current_select, _sel),
        FIELD_ICP_TYPE:          (inferred["icp_type"],          _current_select, _sel),
        FIELD_PRIMARY_PIPELINE:  (inferred["primary_pipeline"],  _current_select, _sel),
        FIELD_PIPELINE_PRIORITY: (inferred["pipeline_priority"], _current_select, _sel),
        FIELD_ROUTING_AUTHORITY: (new_routing,                   _current_select, _sel),
        FIELD_CONFLICT_STATUS:   (new_conflict,                  _current_select, _sel),
        FIELD_PREFERRED_CHANNEL: (inferred["preferred_channel"], _current_select, _sel),
        FIELD_EXECUTION_MODE:    (inferred["execution_mode"],    _current_select, _sel),
        FIELD_NEXT_BEST_ENGINE:  (inferred["next_best_engine"],  _current_select, _sel),
    }

    for field, (new_val, get_fn, make_fn) in field_map.items():
        existing_val = get_fn(field)
        if existing_val != new_val:
            props[field] = make_fn(new_val)
            changes.append(f"{field}={new_val}")

    return props, changes


# ══════════════════════════════════════════════════════════════════════════════
# STEP 4 — Fetch + write contacts
# ══════════════════════════════════════════════════════════════════════════════

def fetch_contacts(full: bool = False, limit: Optional[int] = None) -> List[Dict]:
    """Fetch Contact pages from main Contacts DB."""
    pages = []
    cursor = None
    while True:
        body: Dict = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor
        # In full mode, no filter. In incremental, only scan un-orchestrated records.
        if not full:
            body["filter"] = {
                "property": FIELD_PIPELINE_SOURCE,
                "select": {"is_empty": True},
            }
        rate_limiter.wait()
        try:
            resp = notion_request(
                "POST",
                f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_CONTACTS}/query",
                json=body,
            )
            data = resp.json()
        except Exception as e:
            logger.error(f"[Contacts] fetch error: {e}")
            break
        pages.extend(data.get("results", []))
        if limit and len(pages) >= limit:
            pages = pages[:limit]
            break
        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")
    return pages


def fetch_companies(full: bool = False, limit: Optional[int] = None) -> List[Dict]:
    """Fetch Company pages from main Companies DB."""
    if not NOTION_DATABASE_ID_COMPANIES:
        logger.warning("[Companies] NOTION_DATABASE_ID_COMPANIES not set — skipping companies")
        return []
    pages = []
    cursor = None
    while True:
        body: Dict = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor
        if not full:
            body["filter"] = {
                "property": FIELD_PIPELINE_SOURCE,
                "select": {"is_empty": True},
            }
        rate_limiter.wait()
        try:
            resp = notion_request(
                "POST",
                f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_COMPANIES}/query",
                json=body,
            )
            data = resp.json()
        except Exception as e:
            logger.error(f"[Companies] fetch error: {e}")
            break
        pages.extend(data.get("results", []))
        if limit and len(pages) >= limit:
            pages = pages[:limit]
            break
        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")
    return pages


def infer_company_source_from_contacts(
    company_page_id: str,
    company_props: Dict,
    contact_source_map: Dict[str, str],  # {company_page_id: [sources]}
) -> Dict:
    """
    A company's primary pipeline is the plurality pipeline of its contacts.
    Falls back to domain-based inference if no contact data is available.
    """
    domain = ""
    dp = company_props.get("Domain", {})
    if dp.get("type") == "url":
        domain = (dp.get("url") or "").lower().strip()

    sources_for_company: List[str] = contact_source_map.get(company_page_id, [])

    if not sources_for_company:
        # Fallback: domain-based
        if domain and any(domain.endswith(p.lstrip(".")) for p in MINISTRY_DOMAIN_PATTERNS):
            primary_src = PIPELINE_SRC_EO
        elif domain:
            primary_src = PIPELINE_SRC_APOLLO
        else:
            primary_src = PIPELINE_SRC_UNKNOWN
        conflict = CONFLICT_STATUS_CLEAN
    else:
        from collections import Counter
        counts = Counter(s for s in sources_for_company if s not in (PIPELINE_SRC_UNKNOWN, PIPELINE_SRC_MIXED))
        if len(counts) == 0:
            primary_src = PIPELINE_SRC_UNKNOWN
            conflict = CONFLICT_STATUS_CLEAN
        elif len(counts) == 1:
            primary_src = list(counts)[0]
            conflict = CONFLICT_STATUS_CLEAN
        else:
            # Multiple pipelines represented → Multi-Source
            primary_src = counts.most_common(1)[0][0]
            conflict = CONFLICT_STATUS_MULTI_SRC

    rules = PIPELINE_ROUTING_MAP.get(primary_src, PIPELINE_ROUTING_MAP[PIPELINE_SRC_MIXED])
    primary_pipeline = {
        PIPELINE_SRC_APOLLO:  PRIMARY_PIPELINE_APOLLO,
        PIPELINE_SRC_EO:      PRIMARY_PIPELINE_EO,
        PIPELINE_SRC_MUQAWIL: PRIMARY_PIPELINE_MUQAWIL,
    }.get(primary_src, PRIMARY_PIPELINE_APOLLO)

    # CPS score → pipeline priority
    cps = (company_props.get("Company Priority Score", {}).get("number") or 0)
    if cps >= 75:
        priority = PIPELINE_PRIORITY_P1
    elif cps >= 50:
        priority = PIPELINE_PRIORITY_P2
    else:
        priority = PIPELINE_PRIORITY_P3

    return {
        "source":               primary_src,
        "primary_pipeline":     primary_pipeline,
        "icp_type":             rules["icp_type"],
        "pipeline_priority":    priority,
        "routing_authority":    rules["routing_authority"],
        "conflict_status":      conflict,
        "preferred_channel":    rules["preferred_channel"],
        "execution_mode":       rules["execution_mode"],
        "next_best_engine":     rules["next_best_engine"],
        "source_history_entry": f"{primary_src} @ {TODAY_STR}",
    }


def _patch_page(page_id: str, props: Dict) -> bool:
    rate_limiter.wait()
    try:
        resp = notion_request(
            "PATCH",
            f"{NOTION_BASE_URL}/pages/{page_id}",
            json={"properties": props},
        )
        return resp.status_code == 200
    except Exception as e:
        logger.error(f"[Patch] {page_id}: {e}")
        return False


# ══════════════════════════════════════════════════════════════════════════════
# MAIN RUNNER
# ══════════════════════════════════════════════════════════════════════════════

def run(args) -> Dict:
    dry_run       = args.dry_run
    full          = args.full
    limit         = args.limit
    skip_contacts = args.companies_only
    skip_companies = args.contacts_only

    stats = {
        "contacts_scanned": 0, "contacts_updated": 0, "contacts_errors": 0,
        "companies_scanned": 0, "companies_updated": 0, "companies_errors": 0,
        "multi_source_contacts": 0, "multi_source_companies": 0,
        "sources": defaultdict(int),
    }

    # ── Build cross-pipeline lookups ──────────────────────────────────────────
    logger.info("=" * 65)
    logger.info("Pipeline Orchestrator v1.0 — starting")
    logger.info(f"  Mode: {'dry-run' if dry_run else 'LIVE'} | full={full} | limit={limit}")
    logger.info("=" * 65)

    no_cache = getattr(args, "no_cache", False)
    eo_email_map,      eo_mobile_map      = build_eo_lookup(no_cache=no_cache)
    muqawil_email_map, muqawil_mobile_map = build_muqawil_lookup(no_cache=no_cache)

    # ── Process Contacts ──────────────────────────────────────────────────────
    company_sources: Dict[str, List[str]] = defaultdict(list)

    if not skip_contacts:
        logger.info(f"\n[Contacts] Fetching {'all' if full else 'un-orchestrated'} contacts…")
        contacts = fetch_contacts(full=full, limit=limit)
        logger.info(f"[Contacts] {len(contacts)} contacts to process")

        for i, page in enumerate(contacts, 1):
            page_id = page["id"]
            props   = page.get("properties", {})

            inferred = infer_contact_source(
                page_id, props,
                eo_email_map, eo_mobile_map,
                muqawil_email_map, muqawil_mobile_map,
            )

            # Track for company inference pass
            company_rel = props.get("Company", {})
            if company_rel.get("type") == "relation":
                for rel in company_rel.get("relation", []):
                    company_sources[rel["id"]].append(inferred["source"])

            patch_props, changes = build_patch_payload(inferred, props, dry_run=dry_run)

            stats["contacts_scanned"] += 1
            stats["sources"][inferred["source"]] += 1
            if inferred["conflict_status"] == CONFLICT_STATUS_MULTI_SRC:
                stats["multi_source_contacts"] += 1

            if not patch_props:
                continue

            name_raw = props.get("Full Name", {})
            name = ""
            if name_raw.get("type") == "title":
                name = "".join(t.get("plain_text", "") for t in name_raw.get("title", [])).strip()

            if dry_run:
                logger.info(f"  [DRY] [{i}] {name[:40]} | {' | '.join(changes[:4])}")
            else:
                ok = _patch_page(page_id, patch_props)
                if ok:
                    stats["contacts_updated"] += 1
                    logger.info(f"  ✓ [{i}] {name[:40]} | {' | '.join(changes[:4])}")
                else:
                    stats["contacts_errors"] += 1
                    logger.warning(f"  ✗ [{i}] {name[:40]} — patch failed")

    # ── Process Companies ─────────────────────────────────────────────────────
    if not skip_companies:
        logger.info(f"\n[Companies] Fetching {'all' if full else 'un-orchestrated'} companies…")
        companies = fetch_companies(full=full, limit=limit)
        logger.info(f"[Companies] {len(companies)} companies to process")

        for i, page in enumerate(companies, 1):
            page_id = page["id"]
            props   = page.get("properties", {})

            inferred = infer_company_source_from_contacts(
                page_id, props, company_sources
            )

            patch_props, changes = build_patch_payload(inferred, props, dry_run=dry_run)

            stats["companies_scanned"] += 1
            if inferred["conflict_status"] == CONFLICT_STATUS_MULTI_SRC:
                stats["multi_source_companies"] += 1

            if not patch_props:
                continue

            cname = ""
            tp = props.get("Company Name", {})
            if tp.get("type") == "title":
                cname = "".join(t.get("plain_text", "") for t in tp.get("title", [])).strip()

            if dry_run:
                logger.info(f"  [DRY] [{i}] {cname[:40]} | {' | '.join(changes[:4])}")
            else:
                ok = _patch_page(page_id, patch_props)
                if ok:
                    stats["companies_updated"] += 1
                    logger.info(f"  ✓ [{i}] {cname[:40]} | {' | '.join(changes[:4])}")
                else:
                    stats["companies_errors"] += 1
                    logger.warning(f"  ✗ [{i}] {cname[:40]} — patch failed")

    # ── Summary ───────────────────────────────────────────────────────────────
    logger.info("\n" + "=" * 65)
    logger.info("PIPELINE ORCHESTRATION COMPLETE")
    logger.info("=" * 65)
    logger.info(f"  Contacts:  scanned={stats['contacts_scanned']}  "
                f"updated={stats['contacts_updated']}  errors={stats['contacts_errors']}")
    logger.info(f"  Companies: scanned={stats['companies_scanned']}  "
                f"updated={stats['companies_updated']}  errors={stats['companies_errors']}")
    logger.info(f"  Multi-source: contacts={stats['multi_source_contacts']}  "
                f"companies={stats['multi_source_companies']}")
    logger.info("  Source distribution:")
    for src, cnt in sorted(stats["sources"].items()):
        logger.info(f"    {src}: {cnt}")

    # Write stats JSON for health_check.py
    stats_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "last_orchestration_stats.json")
    if not dry_run:
        with open(stats_path, "w") as f:
            json.dump({
                **{k: v for k, v in stats.items() if k != "sources"},
                "sources": dict(stats["sources"]),
                "run_at": datetime.now(timezone.utc).isoformat(),
                "dry_run": dry_run,
            }, f, indent=2)
        logger.info(f"  Stats → {stats_path}")

    return stats


# ══════════════════════════════════════════════════════════════════════════════
# CLI
# ══════════════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(description="AI Sales OS — Pipeline Orchestrator v1.0")
    parser.add_argument("--dry-run",        action="store_true", help="Log changes without writing")
    parser.add_argument("--full",           action="store_true", help="Scan ALL records (default: un-orchestrated only)")
    parser.add_argument("--limit",          type=int, default=None, help="Cap total records processed")
    parser.add_argument("--contacts-only",  action="store_true", help="Skip Companies pass")
    parser.add_argument("--companies-only", action="store_true", help="Skip Contacts pass")
    parser.add_argument("--no-cache",       action="store_true", help="Ignore disk cache — re-fetch EO + Muqawil DBs")
    args = parser.parse_args()

    if not NOTION_DATABASE_ID_CONTACTS:
        logger.error("NOTION_DATABASE_ID_CONTACTS env var not set")
        sys.exit(1)

    run(args)


if __name__ == "__main__":
    main()
