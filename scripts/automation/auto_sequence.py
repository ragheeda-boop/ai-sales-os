#!/usr/bin/env python3
"""
AI Sales OS — Auto Sequence Enrollment

Automatically enrolls Action Ready contacts into Apollo Sequences
based on Lead Tier + Role category. Round-robins between senders.

Flow:
  1. Fetch Action Ready contacts NOT already "In Sequence"
  2. Detect role category (Finance, Legal, Sales, General)
  3. Map (Tier, Role) → Apollo Sequence ID
  4. Round-robin sender assignment
  5. Enroll via Apollo API
  6. Update Notion Outreach Status → "In Sequence"

Usage:
    python auto_sequence.py                     # enroll all eligible contacts
    python auto_sequence.py --dry-run           # preview without enrolling
    python auto_sequence.py --limit 10          # limit to first N
    python auto_sequence.py --tier HOT          # only HOT contacts
    python auto_sequence.py --sender ragheed    # force specific sender
"""
import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import sys
import json
import logging
import time
import argparse
import re
from typing import Dict, List, Optional, Tuple
from dotenv import load_dotenv

load_dotenv()

sys.path.insert(0, os.path.dirname(__file__))
from core.notion_helpers import (
    NOTION_DATABASE_ID_CONTACTS,
    update_page,
    rate_limiter,
    notion_request,
    NOTION_BASE_URL,
)
from core.constants import (
    FIELD_LEAD_SCORE, FIELD_LEAD_TIER, FIELD_ACTION_READY,
    FIELD_OUTREACH_STATUS, FIELD_SENIORITY, FIELD_TITLE,
    FIELD_EMAIL, FIELD_FULL_NAME, FIELD_APOLLO_CONTACT_ID,
    FIELD_DO_NOT_CALL,
    TIER_HOT, TIER_WARM,
    SCORE_HOT, SCORE_WARM,
    OUTREACH_BLOCKED,
    # Company fields for composer visibility layer
    FIELD_INDUSTRY, FIELD_EMPLOYEES, FIELD_COUNTRY,
    FIELD_HEADCOUNT_GROWTH_12M, FIELD_COMPANY_NAME,
    FIELD_PRIORITY_TIER,
    # AI Sales Actions
    FIELD_AI_ACTION_TYPE, FIELD_AI_EMAIL_SUBJECT,
    FIELD_AI_QUALIFICATION_STATUS,
    AI_ACTION_CALL, AI_ACTION_EMAIL, AI_ACTION_SEQUENCE, AI_ACTION_NONE,
    # Pipeline Orchestration guards (v1.0)
    FIELD_ROUTING_AUTHORITY, FIELD_PRIMARY_PIPELINE, FIELD_EXECUTION_MODE,
    FIELD_PREFERRED_CHANNEL, FIELD_CONFLICT_STATUS,
    ROUTING_AUTH_APOLLO_AUTO, ROUTING_AUTH_CONFLICT_HOLD,
    PRIMARY_PIPELINE_APOLLO,
    EXEC_MODE_PAUSED, EXEC_MODE_MANUAL,
    CHANNEL_EMAIL, CHANNEL_WHATSAPP,
)

# ─── Message Composer (visibility layer, v0.1 — 2026-04-19) ─────────────────
# Composer is visibility-only here: each enrollment calls compose() in dry-run
# mode, token sources + body + warnings are logged and aggregated into
# last_composer_stats.json. Apollo sequences remain the actual send path.
# Composer failures are non-fatal and never block enrollment.
try:
    from automation.message_composer import (
        compose as composer_compose,
        compute_coverage as composer_compute_coverage,
        write_stats as composer_write_stats,
        _get_proof_library as composer_get_proof_library,
        resolve_language as composer_resolve_language,
    )
    COMPOSER_AVAILABLE = True
except Exception as _e:
    COMPOSER_AVAILABLE = False
    composer_compose = None
    composer_compute_coverage = None
    composer_write_stats = None
    composer_get_proof_library = None
    composer_resolve_language = None

# ─── Composition Ledger (Revenue Feedback Loop v1.0 — 2026-04-19) ──────────
# Append-only JSONL of every composer render. Wholly non-blocking: any failure
# is swallowed inside record_composition() itself, but we also gate on the
# import so that even a missing module never breaks enrollment.
try:
    from learning.composition_ledger import record_composition as ledger_record_composition
    LEDGER_AVAILABLE = True
except Exception:
    LEDGER_AVAILABLE = False
    ledger_record_composition = None

NOTION_DATABASE_ID_COMPANIES = os.getenv("NOTION_DATABASE_ID_COMPANIES")


def preload_company_data(company_ids: set) -> Dict[str, Dict]:
    """Return {company_page_id: {ai_action_type, name, industry, employees, country,
                                   priority_tier, headcount_growth_12m}} for the given set.

    Fetches each company page individually via GET /pages/{id} — avoids
    scanning the full 16K-company DB (Decision #31 pattern).

    Same single GET that previously returned only AI Action Type now also
    extracts the firmographic fields the message composer needs for visibility-
    layer rendering. Zero extra API cost vs. the prior preload_company_ai_actions.
    """
    if not company_ids or not NOTION_DATABASE_ID_COMPANIES:
        return {}
    out: Dict[str, Dict] = {}

    def _select(props, key):
        sel = (props.get(key) or {}).get("select")
        return (sel or {}).get("name") or ""

    def _number(props, key):
        return (props.get(key) or {}).get("number")

    def _title(props, key):
        items = (props.get(key) or {}).get("title") or []
        if not items:
            return ""
        seg = items[0]
        return (seg.get("text") or {}).get("content") or seg.get("plain_text") or ""

    def _rich(props, key):
        items = (props.get(key) or {}).get("rich_text") or []
        if not items:
            return ""
        seg = items[0]
        return (seg.get("text") or {}).get("content") or seg.get("plain_text") or ""

    def _country(props):
        # Some company DBs use a select, others rich_text — try both
        s = _select(props, FIELD_COUNTRY)
        return s or _rich(props, FIELD_COUNTRY)

    for pid in company_ids:
        rate_limiter.wait()
        try:
            resp = notion_request("GET", f"{NOTION_BASE_URL}/pages/{pid}")
            page = resp.json()
        except Exception as e:
            logger.warning(f"Error fetching company {pid}: {e}")
            continue
        props = page.get("properties", {}) or {}
        out[pid] = {
            "ai_action_type":       _select(props, FIELD_AI_ACTION_TYPE),
            "name":                 _title(props, FIELD_COMPANY_NAME),
            "industry":             _select(props, FIELD_INDUSTRY) or _rich(props, FIELD_INDUSTRY),
            "employees":            _number(props, FIELD_EMPLOYEES),
            "country":              _country(props),
            "priority_tier":        _select(props, FIELD_PRIORITY_TIER),
            "headcount_growth_12m": _number(props, FIELD_HEADCOUNT_GROWTH_12M),
            "ai_qualification_status": _select(props, FIELD_AI_QUALIFICATION_STATUS),
            "notion_page_id":       pid,
        }
    ai_count = sum(1 for v in out.values() if v.get("ai_action_type"))
    logger.info(
        f"  Company data loaded for {len(out)}/{len(company_ids)} companies "
        f"({ai_count} with AI Action Type)"
    )
    return out


# Backwards-compat shim — anything else in the codebase that imports the old
# function name still works and gets just the {pid: ai_action_type} mapping.
def preload_company_ai_actions(company_ids: set) -> Dict[str, str]:
    full = preload_company_data(company_ids)
    return {pid: data.get("ai_action_type") or "" for pid, data in full.items()
            if data.get("ai_action_type")}

# ─── Config ──────────────────────────────────────────────────────────────────

APOLLO_API_KEY = os.getenv("APOLLO_API_KEY")
APOLLO_BASE_URL = "https://api.apollo.io/api/v1"

# ─── Email Accounts (round-robin senders) ────────────────────────────────────

EMAIL_ACCOUNTS = {
    "ragheed": [
        {"id": "69ae0b048808c5002115d96e", "email": "ragheed@joinmuhide.com"},
        {"id": "68a5a63d4cef7600114c08f2", "email": "ragheed.a@ratlfintech.com"},
    ],
    "ibrahim": [
        {"id": "69ae0b2d8808c5002115dbfd", "email": "ibrahim@joinmuhide.com"},
        {"id": "67d029c075e828001de8e5cf", "email": "ibrahim.a@muhide.com"},
    ],
    "soha": [
        {"id": "699db1a35b8396000d22b78d", "email": "soha@joinmuhide.com"},
        {"id": "68d923390628b20011d261a9", "email": "soha@ratlfintech.com"},
    ],
}

# Round-robin order for automatic sender assignment
SENDER_ROTATION = ["ragheed", "ibrahim"]
_sender_index = 0

# ─── Sequence Mapping ────────────────────────────────────────────────────────
# v2.0 (Decision #44, 2026-04-23): Canonical naming convention is now
#   SEQ_KSA_{Role}_{Industry}_{Offer}_{Lang}_{Structure}
# matching docs/collateral_governance/08_ready_artifacts/sequence_map.md.
#
# build_sequence_name(role, industry, offer, lang) emits the canonical name.
# SEQUENCE_REGISTRY_V2 is the new (Role, Industry, Offer, Lang) → Apollo ID map.
# Until the 20 canonical sequences in sequence_map.md are physically created in
# Apollo, lookups fall back to LEGACY_SEQUENCE_MAP_BUILDING_MATERIALS so
# enrollment doesn't break in the field. Operator must populate
# SEQUENCE_REGISTRY_V2 as Apollo sequences land.

# Naming-convention constants — the only canonical pattern going forward.
SEQ_PREFIX = "SEQ_KSA"
SEQ_DEFAULT_OFFER = "Core"
SEQ_DEFAULT_LANG = "AR"
SEQ_DEFAULT_STRUCTURE = "3E_5D"

# Canonical industries per Decision #44 ICP (Medical+Construction+Manufacturing+FMCG).
SEQ_CANONICAL_INDUSTRIES = (
    "Construction", "MedicalDevices", "MedicalServices",
    "Manufacturing", "FMCG", "Logistics", "Any",
)

# Canonical roles for sequence routing.
SEQ_CANONICAL_ROLES = (
    "Supplier", "Buyer", "Contractor", "ServiceProvider",
    "REDeveloper", "CFO", "CEO", "Legal",
)

# Canonical offer themes from Marketing Collateral 2026.
SEQ_CANONICAL_OFFERS = (
    "Core", "OnboardingBuyer", "OnboardingDev",
    "FinancingSAB", "FinancingTaajeerInvoice", "FinancingTaajeerFleet",
    "FinancingThimar", "TCI", "InspectionSGS",
)


def build_sequence_name(role: str, industry: str, offer: str = SEQ_DEFAULT_OFFER,
                        lang: str = SEQ_DEFAULT_LANG, structure: str = SEQ_DEFAULT_STRUCTURE) -> str:
    """Emit the canonical sequence name per Decision #44.

    Format: SEQ_KSA_{Role}_{Industry}_{Offer}_{Lang}_{Structure}
    Example: SEQ_KSA_Supplier_Construction_Core_AR_3E_5D
    """
    def _capify(v: str) -> str:
        if not v:
            return "Any"
        return "".join(p[:1].upper() + p[1:] for p in v.replace("-", "_").replace(" ", "_").split("_") if p)

    return (
        f"{SEQ_PREFIX}_{_capify(role)}_{_capify(industry)}_"
        f"{_capify(offer)}_{lang.upper()}_{structure}"
    )


# SEQUENCE_REGISTRY_V2 — populate as Apollo sequences are created per
# docs/collateral_governance/08_ready_artifacts/sequence_map.md (20 canonical).
# Keyed by (role, industry, offer, lang). Empty values mean "not yet created".
SEQUENCE_REGISTRY_V2: Dict[Tuple[str, str, str, str], Optional[str]] = {
    # ─── Core outbound (Phase 1 — 10) ───────────────────────────────
    ("Supplier",         "Construction",     "Core", "AR"): None,
    ("Supplier",         "MedicalDevices",   "Core", "AR"): None,
    ("Supplier",         "Manufacturing",    "Core", "AR"): None,
    ("Supplier",         "FMCG",             "Core", "AR"): None,
    ("CFO",              "Construction",     "Core", "AR"): None,
    ("CFO",              "MedicalServices",  "Core", "AR"): None,
    ("CFO",              "Manufacturing",    "Core", "AR"): None,
    ("CEO",              "Construction",     "Core", "AR"): None,
    ("CEO",              "MedicalServices",  "Core", "AR"): None,
    ("REDeveloper",      "Construction",     "Core", "AR"): None,

    # ─── Onboarding (Phase 1 — 4) ───────────────────────────────────
    ("Buyer",            "Any",              "OnboardingBuyer", "AR"): None,
    ("Contractor",       "Construction",     "OnboardingDev",   "AR"): None,
    ("Supplier",         "Construction",     "OnboardingDev",   "AR"): None,
    ("ServiceProvider",  "Construction",     "OnboardingDev",   "AR"): None,

    # ─── Financing offers (Phase 1 — 3) ─────────────────────────────
    ("CFO",              "Any",              "FinancingSAB",            "AR"): None,
    ("CFO",              "Any",              "FinancingTaajeerInvoice", "AR"): None,
    ("CFO",              "Any",              "FinancingThimar",         "AR"): None,

    # ─── TCI / SGS / Legal (Phase 1 — 3) ────────────────────────────
    ("CFO",              "Any",              "TCI",            "AR"): None,
    ("Supplier",         "Any",              "InspectionSGS",  "AR"): None,
    ("Legal",            "Construction",     "Core",           "AR"): None,
}


def resolve_sequence_v2(role: str, industry: str, offer: str = "Core",
                        lang: str = "AR") -> Optional[str]:
    """Resolve canonical (role, industry, offer, lang) → Apollo sequence ID.
    Returns None when slot has no Apollo ID yet (caller falls back to legacy)."""
    return SEQUENCE_REGISTRY_V2.get((role, industry, offer, lang))


# ─── Legacy mapping (DEPRECATED, kept until SEQUENCE_REGISTRY_V2 populated) ─
# These Apollo sequence IDs are real and functional. They were authored under
# the v1 "Building Materials" naming and predate Decision #44. They WILL be
# retired once SEQUENCE_REGISTRY_V2 has all 20 canonical Apollo IDs.
# DO NOT add new entries here — add to SEQUENCE_REGISTRY_V2 instead.
LEGACY_SEQUENCE_MAP_BUILDING_MATERIALS = {
    ("HOT", "ceo"): "69a887edb72a4a0019a5824b",
    ("HOT", "cfo"): "69a89267c017cd00151e06f7",
    ("HOT", "sales"): "69b9264ece3973001d8b6862",
    ("HOT", "legal"): "699da3276f9437002139b817",
    ("HOT", "general"): "69a88207cccd68000da7d983",
    ("WARM", "ceo"): "69a88207cccd68000da7d983",
    ("WARM", "cfo"): "69a88c8beeae3f00153a42b5",
    ("WARM", "sales"): "69a8960eca0c91000df4f949",
    ("WARM", "legal"): "69a8c0f7024732001900a315",
    ("WARM", "general"): "69a8960eca0c91000df4f949",
}

# Keep the old name as an alias so all downstream call sites still resolve.
SEQUENCE_MAP = LEGACY_SEQUENCE_MAP_BUILDING_MATERIALS

# Fallback sequences if specific mapping not found
FALLBACK_SEQUENCES = {
    "HOT": "69a88207cccd68000da7d983",    # CEOs/Owner - Sales Focussed
    "WARM": "69a8960eca0c91000df4f949",   # Sales Directors/Managers (All)
}

# ─── Arabic Scope Policy (v2.0 — Decision #44, 2026-04-23) ──────────────────
# v0.2 → v2.0: banking/retail cells RETIRED (now Anti-ICP). Arabic-enabled
# cells are now the Medical+Construction+Manufacturing+FMCG cells with the
# new collateral-anchored proof points (PP-MC-001..PP-MC-006) once Ragheed
# clears their pending_operator_signoff flags.
#
# Until pending sign-off clears, these cells are AUTHORED but not live —
# composer renders Arabic preview in dry-run, but live sends fall back to
# English template until proofs are unblocked.
ARABIC_ENABLED_CELLS = frozenset({
    # Medical / Construction / Manufacturing / FMCG — Decision #44 ICP
    ("construction",      "cfo"),       # PP-MC-005 + cfo__construction
    ("construction",      "ceo"),       # PP-MC-002 + PP-MC-003 + cfo__construction
    ("construction",      "legal"),     # legal__construction + legal__*
    ("medical_devices",   "cfo"),       # PP-MC-001 + cfo__medical_devices
    ("medical_practice",  "legal"),     # PP-MC-006
    ("manufacturing",     "cfo"),       # PP-MC-004 + coo__manufacturing
    ("manufacturing",     "coo"),       # coo__manufacturing
    ("consumer_goods",    "ceo"),       # ceo__fmcg
    ("food_&_beverages",  "ceo"),       # ceo__fmcg
})

# Cells that are KNOWN Anti-ICP — Arabic and English both blocked. Used by
# governance validators to short-circuit any sequence enrollment, even via
# legacy fallback paths.
ANTI_ICP_CELLS = frozenset({
    ("banking",            "cfo"),
    ("banking",            "legal"),
    ("banking",            "ceo"),
    ("financial_services", "cfo"),
    ("financial_services", "ceo"),
    ("fintech",            "ceo"),
    ("fintech",            "cfo"),
    ("government_administration", "any"),
})

# Apollo Arabic sequence IDs — placeholder scaffold. EMPTY until real Arabic
# sequences are authored and created in Apollo. When populated, the enrollment
# routing path will prefer the Arabic sequence over the English one for contacts
# whose composer-resolved language == 'ar' AND whose (industry, role) is in
# ARABIC_ENABLED_CELLS. Until then, Arabic-eligible contacts still enroll in the
# default English sequence — composer-rendered Arabic preview is visibility-only.
ARABIC_SEQUENCE_MAP: Dict[Tuple[str, str, str], str] = {
    # ("HOT",  "cfo",   "banking"): "<arabic_sequence_id_pending>",
    # ("HOT",  "legal", "banking"): "<arabic_sequence_id_pending>",
    # ("HOT",  "coo",   "retail"):  "<arabic_sequence_id_pending>",
    # ("WARM", "cfo",   "banking"): "<arabic_sequence_id_pending>",
    # ("WARM", "legal", "banking"): "<arabic_sequence_id_pending>",
    # ("WARM", "coo",   "retail"):  "<arabic_sequence_id_pending>",
}


def _industry_bucket_for_routing(industry: str) -> str:
    """Mirror of message_composer._industry_bucket — keep in sync.
    Maps Notion Industry strings to taxonomy buckets used by ARABIC_ENABLED_CELLS."""
    raw = (industry or "").lower().strip()
    aliases = {
        "financial services": "financial_services",
        "banking & finance":  "banking",
        "banking and finance": "banking",
        "information technology": "technology",
        "it services":        "technology",
    }
    return aliases.get(raw, raw.replace(" ", "_") or "other")


def is_arabic_eligible(industry: str, role: str) -> bool:
    """Returns True ONLY for cells with verified live proof + impact coverage."""
    return (_industry_bucket_for_routing(industry), (role or "").lower()) in ARABIC_ENABLED_CELLS

# ─── Logging ─────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(os.path.dirname(os.path.abspath(__file__)), "auto_sequence.log"), encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)


# ─── Role Detection ─────────────────────────────────────────────────────────

def detect_role_category(seniority: str, title: str) -> str:
    """
    Detect role category from seniority + title.
    Returns: 'ceo', 'cfo', 'coo', 'sales', 'legal', or 'general'

    NOTE: Must stay in sync with message_composer._role_from_contact() — both are
    consulted per contact (enrollment routing here, token resolution in composer).
    """
    title_lower = (title or "").lower()
    seniority_lower = (seniority or "").lower()

    # CFO/Finance detection (check before CEO because "chief financial" could partial-match)
    if any(kw in title_lower for kw in ["cfo", "chief financial", "finance director", "finance manager",
                                         "financial controller", "treasurer", "comptroller", "accounting"]):
        return "cfo"

    # COO/Operations detection (added 2026-04-19 — required for retail:coo live cell)
    if any(kw in title_lower for kw in ["coo", "chief operating", "head of operations",
                                         "vp operations", "vp of operations", "operations director"]):
        return "coo"

    # CEO/Owner/Founder detection
    if any(kw in title_lower for kw in ["ceo", "chief executive", "owner", "founder", "managing director", "president"]):
        return "ceo"
    if seniority_lower in ("owner", "founder"):
        return "ceo"

    # Legal/Compliance detection
    if any(kw in title_lower for kw in ["legal", "compliance", "counsel", "attorney", "lawyer",
                                         "regulatory", "governance"]):
        return "legal"

    # Sales detection
    if any(kw in title_lower for kw in ["sales", "business development", "commercial", "revenue",
                                         "account executive", "account manager", "partnerships"]):
        return "sales"

    # C-Suite that doesn't match above → general
    if seniority_lower in ("c-suite", "c suite"):
        return "ceo"

    return "general"


# ─── Get Next Sender ─────────────────────────────────────────────────────────

def get_next_sender(forced: Optional[str] = None) -> Tuple[str, Dict]:
    """Get next sender in round-robin rotation."""
    global _sender_index

    if forced and forced in EMAIL_ACCOUNTS:
        accounts = EMAIL_ACCOUNTS[forced]
        account = accounts[_sender_index % len(accounts)]
        return forced, account

    sender_name = SENDER_ROTATION[_sender_index % len(SENDER_ROTATION)]
    accounts = EMAIL_ACCOUNTS[sender_name]
    account = accounts[(_sender_index // len(SENDER_ROTATION)) % len(accounts)]
    _sender_index += 1
    return sender_name, account


# ─── Apollo API ──────────────────────────────────────────────────────────────

def apollo_request(method: str, url: str, max_retries: int = 5, **kwargs):
    """Apollo API request with retry.

    Auth: Apollo deprecated api_key in body/query. X-Api-Key header is now required.
    This helper injects the header defensively for every caller, matching the
    pattern in core/daily_sync.py::apollo_headers().
    """
    import requests
    kwargs.setdefault("timeout", 30)

    # Inject X-Api-Key header (required by Apollo — body/query auth deprecated)
    headers = kwargs.pop("headers", {}) or {}
    headers.setdefault("X-Api-Key", APOLLO_API_KEY)
    headers.setdefault("Content-Type", "application/json")
    kwargs["headers"] = headers

    for attempt in range(max_retries):
        try:
            resp = requests.request(method, url, **kwargs)
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            if attempt < max_retries - 1:
                wait = min(2 ** attempt, 30)
                logger.warning(f"Connection error (attempt {attempt + 1}): {e}, retrying in {wait}s")
                time.sleep(wait)
                continue
            raise

        if resp.status_code == 429:
            wait = float(resp.headers.get("Retry-After", min(2 ** attempt, 30)))
            logger.warning(f"Rate limited, waiting {wait}s")
            time.sleep(wait)
            continue

        if resp.status_code >= 500:
            wait = min(2 ** attempt, 30)
            time.sleep(wait)
            continue

        if resp.status_code >= 400:
            logger.error(f"Apollo API error {resp.status_code}: {resp.text[:300]}")

        resp.raise_for_status()
        return resp

    raise Exception(f"Failed after {max_retries} retries")


def enroll_contact_in_sequence(
    apollo_contact_id: str,
    sequence_id: str,
    email_account_id: str,
) -> bool:
    """Add a contact to an Apollo sequence."""
    try:
        resp = apollo_request(
            "POST",
            f"{APOLLO_BASE_URL}/emailer_campaigns/{sequence_id}/add_contact_ids",
            json={
                # api_key removed — Apollo deprecated body auth; X-Api-Key header
                # is injected by apollo_request() above.
                "contact_ids": [apollo_contact_id],
                "emailer_campaign_id": sequence_id,
                "send_email_from_email_account_id": email_account_id,
            },
        )
        return resp.status_code < 400
    except Exception as e:
        logger.error(f"Failed to enroll {apollo_contact_id} in sequence {sequence_id}: {e}")
        return False


# ─── Fetch Eligible Contacts ─────────────────────────────────────────────────

# Known catchall / high-risk email domains (from audit 2026-05-03).
# email_domain_catchall is not yet synced to Notion — this static set is the
# enforcement layer until daily_sync.py maps the Apollo field.
# Add domains as they are discovered during enrollment audits.
_HIGH_RISK_DOMAINS: frozenset = frozenset({
    "sghgroup.net",   # Saudi German Health — catchall confirmed 2026-05-03
})


def fetch_eligible_contacts(tier_filter: Optional[str] = None, limit: Optional[int] = None) -> List[Dict]:
    """
    Fetch contacts that are:
    - Action Ready = True
    - Outreach Status is NOT "In Sequence", not blocked
    - Has email
    - Has Apollo Contact ID
    """
    results = []
    cursor = None

    min_score = SCORE_HOT if tier_filter == "HOT" else SCORE_WARM

    while True:
        body = {
            "page_size": 100,
            "filter": {
                "and": [
                    {"property": FIELD_ACTION_READY, "checkbox": {"equals": True}},
                    {"property": FIELD_LEAD_SCORE, "number": {"greater_than_or_equal_to": min_score}},
                ]
            },
            "sorts": [{"property": FIELD_LEAD_SCORE, "direction": "descending"}],
        }
        if cursor:
            body["start_cursor"] = cursor

        rate_limiter.wait()
        try:
            resp = notion_request("POST", f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_CONTACTS}/query", json=body)
            data = resp.json()
        except Exception as e:
            logger.error(f"Error fetching contacts: {e}")
            break

        for page in data.get("results", []):
            props = page.get("properties", {})

            # Extract fields
            def get_title(p):
                items = props.get(p, {}).get("title", [])
                return items[0]["text"]["content"] if items else ""

            def get_text(p):
                items = props.get(p, {}).get("rich_text", [])
                return items[0]["text"]["content"] if items else ""

            def get_select(p):
                sel = props.get(p, {}).get("select")
                return sel.get("name") if sel else ""

            def get_number(p):
                return props.get(p, {}).get("number", 0) or 0

            def get_email(p):
                return props.get(p, {}).get("email", "")

            def get_checkbox(p):
                return props.get(p, {}).get("checkbox", False)

            outreach = get_select(FIELD_OUTREACH_STATUS)

            # Skip if already in sequence or blocked
            if outreach == "In Sequence":
                continue
            if outreach in OUTREACH_BLOCKED:
                continue
            if get_checkbox(FIELD_DO_NOT_CALL):
                continue

            apollo_id = get_text(FIELD_APOLLO_CONTACT_ID)
            email = get_email(FIELD_EMAIL)

            # Must have Apollo ID and email
            if not apollo_id or not email:
                continue

            # Read Company relation (first link) + AI Email presence for gating
            company_rel = props.get("Company", {}).get("relation") or []
            company_ids = [r["id"] for r in company_rel if r.get("id")]
            ai_email_rt = props.get(FIELD_AI_EMAIL_SUBJECT, {}).get("rich_text") or []
            has_ai_email = any(seg.get("plain_text", "").strip() for seg in ai_email_rt)

            contact = {
                "page_id": page["id"],
                "name": get_title(FIELD_FULL_NAME),
                "email": email,
                "apollo_contact_id": apollo_id,
                "score": get_number(FIELD_LEAD_SCORE),
                "tier": get_select(FIELD_LEAD_TIER),
                "seniority": get_select(FIELD_SENIORITY),
                "title": get_text(FIELD_TITLE) if props.get(FIELD_TITLE, {}).get("type") == "rich_text" else get_select(FIELD_TITLE),
                "outreach_status": outreach,
                "company_ids": company_ids,
                "has_ai_email": has_ai_email,
                "high_risk_domain": (email.split("@")[-1].lower() in _HIGH_RISK_DOMAINS) if email else False,
                # Pipeline Orchestration fields (v1.0 — empty before orchestrator run)
                "routing_authority":  get_select(FIELD_ROUTING_AUTHORITY),
                "primary_pipeline":   get_select(FIELD_PRIMARY_PIPELINE),
                "execution_mode":     get_select(FIELD_EXECUTION_MODE),
                "preferred_channel":  get_select(FIELD_PREFERRED_CHANNEL),
            }
            results.append(contact)

        if limit and len(results) >= limit:
            results = results[:limit]
            break

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info(f"Found {len(results)} eligible contacts for sequence enrollment")
    return results


# ─── Composer Visibility Layer (v0.1 — 2026-04-19) ──────────────────────────

def _compose_visibility(contact: Dict, company_data: Optional[Dict], tier: str) -> Optional[Dict]:
    """Dry-run render for each enrollment. VISIBILITY-ONLY.

    - Never blocks the Apollo enrollment path
    - Applies Arabic Scope Policy (v0.2): Arabic routing allowed ONLY for the
      currently unlocked live cells (see ARABIC_ENABLED_CELLS). All other
      contacts force language_override='en' regardless of name/country heuristics.
      The forced-EN path is tracked in the return dict so callers can report
      Arabic coverage separately from English.
    - Returns a compact summary (status, template_id, token_sources, warnings,
      subject, body, language, plus arabic_* scope fields)
    - Exceptions from the composer are swallowed and logged at DEBUG so a
      broken composer can never break outbound

    company_data is the value from preload_company_data() for the contact's
    first linked company. May be None if the contact has no company link.
    """
    if not COMPOSER_AVAILABLE or composer_compose is None:
        return None
    try:
        # Build composer contact dict from Notion contact fields
        full_name = contact.get("name") or ""
        first_name = full_name.split(" ", 1)[0] if full_name else ""
        composer_contact = {
            "First Name": first_name,
            "Full Name":  full_name,
            "Title":      contact.get("title") or "",
            "Seniority":  contact.get("seniority") or "",
            "Country":    (company_data or {}).get("country") or "",
            "Stage":      "Prospect",
            # Lead Tier passed so _resolve_cta fallback fires when CPS Priority Tier absent
            "Lead Tier":  contact.get("Lead Tier") or contact.get("tier") or "",
            # Language: empty → composer resolves via country + title heuristic
        }

        # Build composer company dict from preloaded company data
        cd = company_data or {}
        composer_company = {
            "Name":                  cd.get("name") or "",
            "Industry":              cd.get("industry") or "",
            "Employee Count":        cd.get("employees") or 0,
            "Country":               cd.get("country") or "",
            "Priority Tier":         cd.get("priority_tier") or tier,  # fallback to lead tier if CPS absent
            "Headcount Growth 12M":  cd.get("headcount_growth_12m"),
            "notion_page_id":        cd.get("notion_page_id") or "",
        }

        # ── Arabic Scope Policy (v0.2) ────────────────────────────────────────
        # The composer would normally auto-detect language (KSA + Arabic name
        # heuristic → 'ar'). For Step 5 controlled rollout, Arabic rendering is
        # permitted ONLY for cells with verified live proof + impact coverage.
        # Outside those cells we force English to preserve the default fallback
        # path and avoid emitting Arabic content that would dead-end on missing
        # proofs / missing impact anchors.
        industry  = composer_company.get("Industry") or ""
        role      = detect_role_category(composer_contact.get("Seniority"), composer_contact.get("Title"))
        ind_bucket = _industry_bucket_for_routing(industry)
        ar_eligible = is_arabic_eligible(industry, role)

        # Probe what the composer's natural heuristic *would* pick, so we can
        # count how many contacts got forced from 'ar' → 'en' by the scope gate.
        try:
            natural_lang = composer_resolve_language(composer_contact, composer_company) if composer_resolve_language else "en"
        except Exception:
            natural_lang = "en"

        language_override = None if ar_eligible else "en"
        forced_to_en = (not ar_eligible) and (natural_lang == "ar")

        result = composer_compose(
            contact=composer_contact,
            company=composer_company,
            channel="email",
            intent="cold_open",
            pain_hypothesis=None,   # composer will try cache on notion_page_id
            dry_run=True,           # visibility layer — placeholders allowed
            language_override=language_override,
        )

        # Compact summary
        token_sources = {
            k: (v or {}).get("source") for k, v in (result.token_report or {}).items()
        }
        return {
            "status":         result.status,
            "template_id":    result.template_id,
            "language":       result.language,
            "subject":        result.subject,
            "body":           result.body,
            "warnings":       list(result.warnings or []),
            "blocked":        result.blocked_reason,
            "token_sources":  token_sources,
            # Arabic scope bookkeeping
            "role":           role,
            "industry":       ind_bucket,
            "cell":           f"{ind_bucket}:{role}",
            "arabic_eligible": ar_eligible,
            "arabic_natural_lang": natural_lang,
            "arabic_forced_to_en": forced_to_en,
        }
    except Exception as e:
        logger.debug(f"[Composer] visibility render failed for {contact.get('name', '?')}: {e}")
        return None


# ─── Pipeline Orchestration Guard (v1.0) ─────────────────────────────────────

def _seq_orchestration_blocked(contact: Dict) -> Tuple[bool, str]:
    """
    Return (blocked: bool, reason: str) for sequence enrollment.

    Guards sequence enrollment specifically (stricter than auto_tasks):
      1. Execution Mode = Paused or Manual-Only → BLOCK
      2. Routing Authority = Conflict-Hold → BLOCK
      3. Primary Pipeline is set but NOT Apollo → BLOCK
         (Engineering Offices and Contractors must NOT receive Apollo email sequences)
      4. Preferred Channel = WhatsApp → BLOCK
         (WhatsApp-first contacts should not be enrolled in cold email sequences)

    SAFE: If all orchestration fields are empty (orchestrator not yet run),
    the contact passes through unchanged. This ensures backwards compatibility.
    """
    exec_mode        = contact.get("execution_mode", "")
    routing_auth     = contact.get("routing_authority", "")
    primary_pipeline = contact.get("primary_pipeline", "")
    preferred_channel = contact.get("preferred_channel", "")

    if exec_mode in (EXEC_MODE_PAUSED, EXEC_MODE_MANUAL):
        return True, f"Execution Mode={exec_mode}"

    if routing_auth == ROUTING_AUTH_CONFLICT_HOLD:
        return True, f"Routing Authority={routing_auth}"

    if primary_pipeline and primary_pipeline != PRIMARY_PIPELINE_APOLLO:
        return True, f"Primary Pipeline={primary_pipeline} (wrong engine — use channel_router)"

    if preferred_channel == CHANNEL_WHATSAPP:
        return True, f"Preferred Channel={preferred_channel} (WhatsApp-first, not email sequence)"

    return False, ""


# ─── Anti-ICP Guard (Decision #44, 2026-04-23) ───────────────────────────────
# Hard-blocks contacts in Anti-ICP industries (banking, fintech, government)
# from sequence enrollment, regardless of CPS / Lead Tier / Action Ready.
# Banks and FinTechs are PARTNERS, not prospects, per Marketing Collateral 2026.

try:
    from core.constants import ANTI_ICP_INDUSTRIES as _CONSTANTS_ANTI_ICP_INDUSTRIES
except ImportError:
    _CONSTANTS_ANTI_ICP_INDUSTRIES = set()


def _is_anti_icp(contact: Dict, company_data: Optional[Dict]) -> Tuple[bool, str]:
    """Return (is_anti_icp: bool, reason: str). Caller must skip enrollment if True."""
    industry = ((company_data or {}).get("industry") or "").lower().strip()
    if not industry:
        return False, ""
    if industry in _CONSTANTS_ANTI_ICP_INDUSTRIES:
        return True, f"industry={industry} is hard-Anti-ICP (Decision #44)"
    role = detect_role_category(contact.get("seniority"), contact.get("title"))
    bucket = _industry_bucket_for_routing(industry)
    if (bucket, role) in ANTI_ICP_CELLS:
        return True, f"({bucket}, {role}) is Anti-ICP cell (Decision #44 — banks/fintechs are partners, not prospects)"
    return False, ""


def _has_live_proof_for_cell(industry: str, role: str) -> bool:
    """Informational: does proof_library have a live (non-pending, non-retired)
    proof for (industry, role)? Used for visibility logging only — composer's
    render-time block enforces the actual gate."""
    if not COMPOSER_AVAILABLE or composer_get_proof_library is None:
        return False
    try:
        lib = composer_get_proof_library() or {}
    except Exception:
        return False
    pps = lib.get("proof_points") or []
    ind = (industry or "").lower().strip()
    rl = (role or "").lower().strip()
    for p in pps:
        if p.get("placeholder") or p.get("pending_operator_signoff") or p.get("retired"):
            continue
        if (p.get("industry") or "").lower() == ind and (p.get("role") or "").lower() == rl:
            return True
    return False


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="AI Sales OS — Auto Sequence Enrollment")
    parser.add_argument("--dry-run", action="store_true", help="Preview without enrolling")
    parser.add_argument("--limit", type=int, default=None, help="Limit to first N contacts")
    parser.add_argument("--tier", choices=["HOT", "WARM"], default=None, help="Only process specific tier")
    parser.add_argument("--sender", choices=list(EMAIL_ACCOUNTS.keys()), default=None, help="Force specific sender")
    args = parser.parse_args()

    logger.info("=" * 70)
    logger.info(f"AUTO SEQUENCE | Dry Run: {args.dry_run} | Limit: {args.limit or 'ALL'} | Tier: {args.tier or 'ALL'}")
    logger.info("=" * 70)

    start_time = time.time()

    # Step 1: Fetch eligible contacts
    logger.info("Step 1: Fetching eligible contacts...")
    contacts = fetch_eligible_contacts(tier_filter=args.tier, limit=args.limit)

    if not contacts:
        logger.info("No eligible contacts found. Done!")
        return

    # Step 1b: Preload company data (AI Action Type + firmographics for composer)
    logger.info("Step 1b: Preloading company data (AI Action Type + firmographics)...")
    unique_company_ids = {cid for c in contacts for cid in c.get("company_ids", [])}
    company_data = preload_company_data(unique_company_ids)
    # Backwards-compat alias for the downstream gating logic
    company_ai_action = {
        pid: d.get("ai_action_type", "") for pid, d in company_data.items()
        if d.get("ai_action_type")
    }
    logger.info(f"  {len(company_ai_action)} companies have an AI Action Type set")

    # Step 2: Enroll contacts
    logger.info(f"Step 2: Processing {len(contacts)} contacts...")
    stats = {
        "enrolled": 0, "no_sequence": 0, "errors": 0, "skipped": 0,
        "skipped_ai_none": 0, "skipped_ai_call_only": 0, "ai_email_drafts": 0,
        "skipped_orchestration_guard": 0,
        "skipped_disqualified":      0,
        "high_risk_domain_flagged":  0,
    }
    # Composer visibility-layer stats (v0.1)
    composer_stats = {
        "calls":             0,
        "rendered":          0,
        "fallback_rendered": 0,
        "blocked":           0,
        "errors":            0,
        "by_status":         {},
        "by_language":       {},
        "by_template":       {},
        "token_sources":     {"trigger": {}, "pain": {}, "impact": {}, "proof": {}, "cta": {}},
        "warnings_tally":    {"impact_missing": 0, "proof_missing": 0, "other": 0},
        "sample_rendered":   [],   # keep first 3 as qualitative sanity-check
        # Arabic Scope Policy bookkeeping (v0.2 — 2026-04-19)
        "arabic_scope": {
            "enabled_cells":         sorted(f"{i}:{r}" for (i, r) in ARABIC_ENABLED_CELLS),
            "eligible_contacts":     0,   # contacts whose (industry, role) is in ARABIC_ENABLED_CELLS
            "eligible_rendered_ar":  0,   # of eligible, how many actually rendered in Arabic
            "eligible_rendered_en":  0,   # of eligible, how many fell back to English (no Arabic detected on contact)
            "forced_to_en":          0,   # contacts outside scope whose natural lang would have been 'ar'
            "out_of_scope_total":    0,   # all contacts outside ARABIC_ENABLED_CELLS
            "by_cell": {              # per-cell roll-up: only the 3 unlocked cells
                f"{i}:{r}": {
                    "contacts": 0,
                    "rendered_ar": 0,
                    "rendered_en": 0,
                    "fallback_rendered": 0,
                    "blocked": 0,
                    "warnings": {"impact_missing": 0, "proof_missing": 0},
                }
                for (i, r) in ARABIC_ENABLED_CELLS
            },
            "ar_warnings_tally":  {"impact_missing": 0, "proof_missing": 0, "other": 0},
            "ar_token_sources":   {"trigger": {}, "pain": {}, "impact": {}, "proof": {}, "cta": {}},
            "sample_arabic_rendered": [],  # first 3 Arabic renders for qualitative review
        },
    }

    for i, contact in enumerate(contacts, 1):
        tier = contact["tier"] or ("HOT" if contact["score"] >= SCORE_HOT else "WARM")
        role = detect_role_category(contact["seniority"], contact["title"])

        # ── Pipeline Orchestration Guard (v1.0) ──────────────────────────────
        # Prevents Engineering Offices (WhatsApp-first) and Contractors (call-first)
        # from being enrolled in Apollo email sequences.
        # Safe: passes through when orchestration fields are empty.
        seq_blocked, seq_reason = _seq_orchestration_blocked(contact)
        if seq_blocked:
            stats["skipped_orchestration_guard"] += 1
            logger.debug(f"  [Orch Guard] {contact['name'][:35]}: {seq_reason}")
            continue

        # ── Anti-ICP Guard (Decision #44, 2026-04-23) ────────────────────────
        # Hard-blocks contacts in banking/fintech/government from sequence
        # enrollment. Banks/FinTechs are partners per Marketing Collateral 2026.
        cd_for_icp = None
        for cid in contact.get("company_ids", []):
            if cid in company_data:
                cd_for_icp = company_data[cid]
                break
        anti_icp, anti_icp_reason = _is_anti_icp(contact, cd_for_icp)
        if anti_icp:
            stats.setdefault("skipped_anti_icp", 0)
            stats["skipped_anti_icp"] += 1
            logger.info(f"  [Anti-ICP Guard] {contact['name'][:35]}: {anti_icp_reason}")
            continue

        # ── Disqualified Guard ─────────────────────────────────────────────
        # Block contacts linked to companies explicitly flagged Disqualified
        # by Apollo's ICP evaluation. Safe: empty field passes through.
        company_is_disqualified = False
        for _cid in contact.get("company_ids", []):
            if company_data.get(_cid, {}).get("ai_qualification_status") == "Disqualified":
                company_is_disqualified = True
                break
        if company_is_disqualified:
            stats["skipped_disqualified"] += 1
            logger.info(
                f"  [Disq Guard] {contact['name'][:35]}: company AI Qualification Status="
                f"Disqualified — skipping enrollment"
            )
            continue

        # ── Catchall Domain Soft-Flag ───────────────────────────────────────
        # email_domain_catchall is not yet synced to Notion. Use a static list
        # of known high-risk domains identified during audits. Soft block only:
        # logs a warning and increments the counter, enrollment continues.
        # Expand _HIGH_RISK_DOMAINS as new catchall domains are discovered.
        if contact.get("high_risk_domain"):
            stats["high_risk_domain_flagged"] += 1
            logger.warning(
                f"  [Catchall Flag] {contact['name'][:35]} <{contact['email']}>: "
                f"email domain is a known catchall — deliverability risk. "
                f"Enrolling but flagged."
            )

        # ── AI Sales Actions gating ──
        # If the company has an explicit AI Action Type, respect it:
        #   None      → skip entirely (Apollo says do not contact)
        #   Call      → skip sequence (auto_tasks handles call follow-up)
        #   Email     → proceed (current behaviour: stock sequence; future: per-contact copy)
        #   Sequence  → proceed
        company_action = ""
        for cid in contact.get("company_ids", []):
            if cid in company_ai_action:
                company_action = company_ai_action[cid]
                break
        if company_action == AI_ACTION_NONE:
            stats["skipped_ai_none"] += 1
            continue
        if company_action == AI_ACTION_CALL:
            stats["skipped_ai_call_only"] += 1
            continue
        if contact.get("has_ai_email"):
            # Contact has an AI-generated email draft propagated by the enricher.
            # We still enroll in a stock sequence today, but log the override opportunity
            # so a future v1.2 can push per-contact copy via a custom campaign.
            stats["ai_email_drafts"] += 1
            logger.info(
                f"  [{i}/{len(contacts)}] AI Email Draft present for {contact['name']} — "
                f"stock sequence will be used (future: override with AI copy)"
            )

        # ── Composer Visibility Layer (v0.1) ────────────────────────────────
        # Render what a 5-token personalized message WOULD look like for this
        # contact. Visibility only — Apollo sequence still owns the actual send.
        # The summary is aggregated across the run and written to
        # last_composer_stats.json. Never blocks enrollment.
        cd = None
        for cid in contact.get("company_ids", []):
            if cid in company_data:
                cd = company_data[cid]
                break
        if COMPOSER_AVAILABLE:
            composer_stats["calls"] += 1
            summary = _compose_visibility(contact, cd, tier)
            if summary is None:
                composer_stats["errors"] += 1
            else:
                # ── Composition Ledger hook (Revenue Feedback Loop v1.0) ─────
                # Record every render event to data/composition_ledger.jsonl so
                # the feedback aggregator can later join against Apollo
                # engagement. record_composition() is failure-tolerant (returns
                # None on error, never raises) — the try/except here is belt+
                # suspenders in case the import itself is flaky.
                if LEDGER_AVAILABLE and ledger_record_composition is not None:
                    try:
                        ledger_record_composition(summary, contact, cd, tier)
                        composer_stats["ledger_written"] = composer_stats.get("ledger_written", 0) + 1
                    except Exception as _ledger_err:
                        logger.debug(f"[Ledger] write failed for {contact.get('name','?')}: {_ledger_err}")
                        composer_stats["ledger_errors"] = composer_stats.get("ledger_errors", 0) + 1

                st = summary.get("status") or "unknown"
                composer_stats["by_status"][st] = composer_stats["by_status"].get(st, 0) + 1
                if st == "rendered":          composer_stats["rendered"] += 1
                elif st == "fallback_rendered": composer_stats["fallback_rendered"] += 1
                elif st == "blocked":         composer_stats["blocked"] += 1
                lang = summary.get("language") or "?"
                composer_stats["by_language"][lang] = composer_stats["by_language"].get(lang, 0) + 1
                tpl = summary.get("template_id") or "?"
                composer_stats["by_template"][tpl] = composer_stats["by_template"].get(tpl, 0) + 1
                # Token source distribution
                for tok, src in (summary.get("token_sources") or {}).items():
                    if tok in composer_stats["token_sources"]:
                        key = src or "<missing>"
                        composer_stats["token_sources"][tok][key] = (
                            composer_stats["token_sources"][tok].get(key, 0) + 1
                        )
                # Warnings
                for w in summary.get("warnings") or []:
                    if w in composer_stats["warnings_tally"]:
                        composer_stats["warnings_tally"][w] += 1
                    else:
                        composer_stats["warnings_tally"]["other"] += 1
                # Keep first 3 rendered samples for qualitative review
                if (st in ("rendered", "fallback_rendered")
                        and len(composer_stats["sample_rendered"]) < 3):
                    composer_stats["sample_rendered"].append({
                        "contact": contact.get("name"),
                        "company": (cd or {}).get("name"),
                        "tier":    tier,
                        "language": summary.get("language"),
                        "template_id": summary.get("template_id"),
                        "subject": summary.get("subject"),
                        "body":    summary.get("body"),
                        "token_sources": summary.get("token_sources"),
                        "warnings": summary.get("warnings"),
                    })

                # ── Arabic Scope Policy — per-contact bookkeeping (v0.2) ─────
                ar_scope = composer_stats["arabic_scope"]
                cell = summary.get("cell") or f"{summary.get('industry')}:{summary.get('role')}"
                is_ar_eligible = bool(summary.get("arabic_eligible"))
                if is_ar_eligible:
                    ar_scope["eligible_contacts"] += 1
                    if lang == "ar":
                        ar_scope["eligible_rendered_ar"] += 1
                    else:
                        ar_scope["eligible_rendered_en"] += 1
                    # Per-cell roll-up (only for cells in ARABIC_ENABLED_CELLS)
                    if cell in ar_scope["by_cell"]:
                        bc = ar_scope["by_cell"][cell]
                        bc["contacts"] += 1
                        if lang == "ar":  bc["rendered_ar"] += 1
                        else:             bc["rendered_en"] += 1
                        if st == "fallback_rendered": bc["fallback_rendered"] += 1
                        if st == "blocked":           bc["blocked"] += 1
                        for w in summary.get("warnings") or []:
                            if w in bc["warnings"]:
                                bc["warnings"][w] += 1
                    # Arabic-only token source + warning roll-ups (so we can
                    # audit proof/impact resolution *in Arabic renders specifically*)
                    if lang == "ar":
                        for tok, src in (summary.get("token_sources") or {}).items():
                            if tok in ar_scope["ar_token_sources"]:
                                key = src or "<missing>"
                                ar_scope["ar_token_sources"][tok][key] = (
                                    ar_scope["ar_token_sources"][tok].get(key, 0) + 1
                                )
                        for w in summary.get("warnings") or []:
                            if w in ar_scope["ar_warnings_tally"]:
                                ar_scope["ar_warnings_tally"][w] += 1
                            else:
                                ar_scope["ar_warnings_tally"]["other"] += 1
                        if len(ar_scope["sample_arabic_rendered"]) < 3:
                            ar_scope["sample_arabic_rendered"].append({
                                "contact":  contact.get("name"),
                                "company":  (cd or {}).get("name"),
                                "cell":     cell,
                                "tier":     tier,
                                "status":   st,
                                "template_id": summary.get("template_id"),
                                "subject":  summary.get("subject"),
                                "body":     summary.get("body"),
                                "token_sources": summary.get("token_sources"),
                                "warnings": summary.get("warnings"),
                            })
                else:
                    ar_scope["out_of_scope_total"] += 1
                    if summary.get("arabic_forced_to_en"):
                        ar_scope["forced_to_en"] += 1

                logger.debug(
                    f"  [Composer] {contact['name'][:30]} | {st} | "
                    f"tpl={tpl} | lang={lang} | cell={cell} | "
                    f"ar_eligible={is_ar_eligible} | warnings={summary.get('warnings')}"
                )

        # Find matching sequence
        sequence_id = SEQUENCE_MAP.get((tier, role))
        if not sequence_id:
            sequence_id = FALLBACK_SEQUENCES.get(tier)

        if not sequence_id:
            stats["no_sequence"] += 1
            logger.warning(f"  No sequence for tier={tier} role={role}: {contact['name']}")
            continue

        # Get sender
        sender_name, sender_account = get_next_sender(forced=args.sender)

        if args.dry_run:
            logger.info(
                f"  [{i}/{len(contacts)}] [DRY RUN] {contact['name']} | "
                f"Score={contact['score']:.0f} | Tier={tier} | Role={role} | "
                f"Sender={sender_name} ({sender_account['email']}) | "
                f"Sequence={sequence_id[:12]}..."
            )
            stats["enrolled"] += 1
            continue

        # Enroll in Apollo
        success = enroll_contact_in_sequence(
            apollo_contact_id=contact["apollo_contact_id"],
            sequence_id=sequence_id,
            email_account_id=sender_account["id"],
        )

        if success:
            # Update Notion outreach status
            try:
                update_page(contact["page_id"], {
                    FIELD_OUTREACH_STATUS: {"select": {"name": "In Sequence"}},
                })
            except Exception as e:
                logger.warning(f"Enrolled but failed to update Notion: {e}")

            stats["enrolled"] += 1
            logger.info(
                f"  [{i}/{len(contacts)}] Enrolled: {contact['name']} | "
                f"Tier={tier} | Role={role} | Sender={sender_name}"
            )
        else:
            stats["errors"] += 1

        # Rate limit
        time.sleep(0.3)

    elapsed = time.time() - start_time

    logger.info("=" * 70)
    logger.info(f"AUTO SEQUENCE COMPLETE")
    logger.info(f"  Enrolled: {stats['enrolled']}")
    logger.info(f"  No matching sequence: {stats['no_sequence']}")
    logger.info(f"  Skipped (AI=None): {stats['skipped_ai_none']}")
    logger.info(f"  Skipped (AI=Call only): {stats['skipped_ai_call_only']}")
    logger.info(f"  Skipped (Disqualified):   {stats['skipped_disqualified']}")
    if stats['high_risk_domain_flagged']:
        logger.info(f"  High-risk domain flagged: {stats['high_risk_domain_flagged']} (enrolled with warning)")
    logger.info(f"  AI email drafts present: {stats['ai_email_drafts']}")
    logger.info(f"  Errors: {stats['errors']}")
    logger.info(f"  Time: {elapsed:.1f}s")

    # ── Composer Visibility Summary (v0.1) ───────────────────────────────────
    if COMPOSER_AVAILABLE:
        logger.info("-" * 70)
        logger.info(f"  [Composer v0.1] visibility-layer summary:")
        logger.info(
            f"    calls={composer_stats['calls']} "
            f"rendered={composer_stats['rendered']} "
            f"fallback={composer_stats['fallback_rendered']} "
            f"blocked={composer_stats['blocked']} "
            f"errors={composer_stats['errors']}"
        )
        if composer_stats["by_language"]:
            lang_str = ", ".join(f"{k}={v}" for k, v in composer_stats["by_language"].items())
            logger.info(f"    languages: {lang_str}")
        if composer_stats["by_template"]:
            top_tpls = sorted(
                composer_stats["by_template"].items(), key=lambda x: -x[1]
            )[:5]
            tpl_str = ", ".join(f"{k}={v}" for k, v in top_tpls)
            logger.info(f"    top templates: {tpl_str}")
        wt = composer_stats["warnings_tally"]
        if wt["impact_missing"] or wt["proof_missing"] or wt["other"]:
            logger.info(
                f"    warnings: impact_missing={wt['impact_missing']} "
                f"proof_missing={wt['proof_missing']} other={wt['other']}"
            )
        # Token source distribution — flag where tokens are falling back / missing
        for tok in ("trigger", "pain", "impact", "proof", "cta"):
            dist = composer_stats["token_sources"].get(tok, {})
            if not dist:
                continue
            missing = dist.get("<missing>", 0)
            total = sum(dist.values())
            if total:
                filled = total - missing
                logger.info(f"    token[{tok}]: {filled}/{total} resolved ({missing} missing)")

        # ── Arabic Scope Policy — separate coverage report (v0.2) ────────────
        ar_scope = composer_stats.get("arabic_scope") or {}
        logger.info("-" * 70)
        logger.info(f"  [Composer v0.2] Arabic Scope Policy — controlled rollout:")
        logger.info(f"    enabled cells: {', '.join(ar_scope.get('enabled_cells') or [])}")
        logger.info(
            f"    eligible_contacts={ar_scope.get('eligible_contacts', 0)}  "
            f"rendered_ar={ar_scope.get('eligible_rendered_ar', 0)}  "
            f"rendered_en={ar_scope.get('eligible_rendered_en', 0)}"
        )
        logger.info(
            f"    out_of_scope={ar_scope.get('out_of_scope_total', 0)}  "
            f"forced_to_en={ar_scope.get('forced_to_en', 0)} "
            f"(contacts where KSA+Arabic-name heuristic would've routed to ar but cell is not unlocked)"
        )
        # Per-cell breakdown — only the 3 unlocked cells
        by_cell = ar_scope.get("by_cell") or {}
        for cell, bc in by_cell.items():
            if bc.get("contacts", 0) == 0:
                logger.info(f"    cell[{cell}]: 0 contacts (no enrollments this run)")
                continue
            logger.info(
                f"    cell[{cell}]: contacts={bc['contacts']} "
                f"rendered_ar={bc['rendered_ar']} rendered_en={bc['rendered_en']} "
                f"fallback={bc['fallback_rendered']} blocked={bc['blocked']} "
                f"warn(impact_missing={bc['warnings']['impact_missing']}, "
                f"proof_missing={bc['warnings']['proof_missing']})"
            )
        # Arabic-specific token resolution
        ar_toks = ar_scope.get("ar_token_sources") or {}
        ar_total = sum(sum(d.values()) for d in ar_toks.values() if d) or 0
        if ar_scope.get("eligible_rendered_ar", 0) > 0:
            for tok in ("trigger", "pain", "impact", "proof", "cta"):
                dist = ar_toks.get(tok, {})
                if not dist:
                    continue
                missing = dist.get("<missing>", 0)
                total = sum(dist.values())
                if total:
                    filled = total - missing
                    logger.info(f"    ar_token[{tok}]: {filled}/{total} resolved ({missing} missing)")
            awt = ar_scope.get("ar_warnings_tally") or {}
            if awt.get("impact_missing") or awt.get("proof_missing") or awt.get("other"):
                logger.info(
                    f"    ar_warnings: impact_missing={awt.get('impact_missing', 0)} "
                    f"proof_missing={awt.get('proof_missing', 0)} other={awt.get('other', 0)}"
                )
    logger.info("=" * 70)

    # ── Save stats (sequence + composer) ─────────────────────────────────────
    merged_stats = dict(stats)
    if COMPOSER_AVAILABLE:
        merged_stats["composer"] = composer_stats

    stats_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "last_sequence_stats.json")
    try:
        with open(stats_file, "w", encoding="utf-8") as f:
            json.dump(merged_stats, f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.warning(f"Failed to write {stats_file}: {e}")

    # Write composer's own stats file (replaces the demo-mode last_composer_stats.json)
    if COMPOSER_AVAILABLE and composer_write_stats is not None:
        try:
            proof_library = composer_get_proof_library() if composer_get_proof_library else {}
            coverage = (
                composer_compute_coverage(proof_library)
                if (composer_compute_coverage and proof_library)
                else {}
            )
            totals = {
                "mode":               "dry_run" if args.dry_run else "live",
                "compose_calls":      composer_stats["calls"],
                "rendered":           composer_stats["rendered"],
                "fallback_rendered":  composer_stats["fallback_rendered"],
                "blocked":            composer_stats["blocked"],
                "errors":             composer_stats["errors"],
                "by_status":          composer_stats["by_status"],
                "by_language":        composer_stats["by_language"],
                "by_template":        composer_stats["by_template"],
                "token_sources":      composer_stats["token_sources"],
                "warnings_tally":     composer_stats["warnings_tally"],
                "sample_rendered":    composer_stats["sample_rendered"],
                "arabic_scope":       composer_stats.get("arabic_scope", {}),
                "demo_mode":          False,
            }
            composer_write_stats(totals, coverage, elapsed)
        except Exception as e:
            logger.warning(f"Failed to write last_composer_stats.json: {e}")


if __name__ == "__main__":
    main()
