"""
Apollo Webhook Integration Server
Phase 3: Real-time Sync from Apollo to Notion

This server listens for webhook events from Apollo and automatically
updates your Notion databases with new/updated contacts and companies.

Fixed: Field names aligned with actual Notion schema (matches daily_sync.py
and initial_load_from_csv.py). Uses notion_helpers for rate limiting and retry.
"""

import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import sys
import json
import logging
import hashlib
import hmac
import threading
from datetime import datetime
from typing import Dict, Optional
from dotenv import load_dotenv
from flask import Flask, request, jsonify

# Load environment variables
load_dotenv()

# Import shared helpers (rate limiter, retry, create/update/preload)
sys.path.insert(0, os.path.dirname(__file__))
from core.notion_helpers import (
    NOTION_DATABASE_ID_CONTACTS,
    NOTION_DATABASE_ID_COMPANIES,
    NOTION_BASE_URL,
    preload_companies,
    preload_contacts,
    create_page,
    update_page,
    notion_request,
)
from core.constants import (
    FIELD_EMAIL_OPENED,
    FIELD_EMAIL_OPEN_COUNT,
    FIELD_EMAILS_REPLIED_COUNT,
    FIELD_LAST_OPENED_AT,
    FIELD_CLICK_SIGNAL,
    FIELD_LAST_CLICKED_AT,
    FIELD_CLICK_TARGET,
    FIELD_REPLIED,
    FIELD_CONTACT_RESPONDED,
    FIELD_OUTREACH_STATUS,
)

# ============================================================================
# CONFIGURATION
# ============================================================================

APOLLO_API_KEY = os.getenv("APOLLO_API_KEY")
APOLLO_WEBHOOK_SECRET = os.getenv("APOLLO_WEBHOOK_SECRET", "")
SERVER_PORT = int(os.getenv("SERVER_PORT", 5000))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

# ============================================================================
# LOGGING SETUP
# ============================================================================

os.makedirs("logs", exist_ok=True)

logger = logging.getLogger(__name__)
logger.setLevel(LOG_LEVEL)

# File Handler
_webhook_log_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
os.makedirs(_webhook_log_dir, exist_ok=True)
file_handler = logging.FileHandler(os.path.join(_webhook_log_dir, "webhook_events.log"))
file_handler.setLevel(LOG_LEVEL)

# Console Handler
console_handler = logging.StreamHandler()
console_handler.setLevel(LOG_LEVEL)

# Formatter
formatter = logging.Formatter(
    "%(asctime)s - %(levelname)s - [%(funcName)s] - %(message)s"
)
file_handler.setFormatter(formatter)
console_handler.setFormatter(formatter)

logger.addHandler(file_handler)
logger.addHandler(console_handler)

# ============================================================================
# FLASK APP
# ============================================================================

app = Flask(__name__)

# ============================================================================
# IN-MEMORY LOOKUPS (pre-loaded on startup)
# ============================================================================

company_lookup: Dict[str, str] = {}
contact_lookup: Dict[str, str] = {}

# ============================================================================
# UTILITY FUNCTIONS
# ============================================================================


def verify_webhook_signature(request_body: bytes, signature: str) -> bool:
    """Verify that the webhook request came from Apollo using HMAC-SHA256."""
    if not APOLLO_WEBHOOK_SECRET:
        logger.warning("APOLLO_WEBHOOK_SECRET not set - skipping signature verification")
        return True

    expected_signature = hmac.new(
        APOLLO_WEBHOOK_SECRET.encode(),
        request_body,
        hashlib.sha256
    ).hexdigest()

    return hmac.compare_digest(signature, expected_signature)


def _rt(value: str) -> dict:
    """Helper: build a rich_text property value (matches other sync scripts)."""
    return {"rich_text": [{"text": {"content": str(value)[:2000]}}]}


def _safe_int(val) -> Optional[int]:
    if val is None:
        return None
    try:
        return int(val)
    except (ValueError, TypeError):
        return None


def map_employee_size(count: Optional[int]) -> Optional[str]:
    if not count:
        return None
    if count <= 10:
        return "1-10"
    elif count <= 50:
        return "11-50"
    elif count <= 200:
        return "51-200"
    elif count <= 500:
        return "201-500"
    elif count <= 1000:
        return "501-1000"
    elif count <= 5000:
        return "1001-5000"
    else:
        return "5001+"


# ============================================================================
# LOOKUP HELPERS (use in-memory lookups instead of per-record API queries)
# ============================================================================


def find_contact_by_email(email: str) -> Optional[str]:
    """Find contact page_id from in-memory lookup."""
    return contact_lookup.get(f"email:{email.strip().lower()}")


def find_contact_by_apollo_id(apollo_id: str) -> Optional[str]:
    """Find contact page_id from in-memory lookup."""
    return contact_lookup.get(f"aid:{apollo_id}")


def find_company_by_apollo_id(apollo_id: str) -> Optional[str]:
    """Find company page_id from in-memory lookup."""
    return company_lookup.get(f"aid:{apollo_id}")


def find_company_by_domain(domain: str) -> Optional[str]:
    """Find company page_id from in-memory lookup."""
    return company_lookup.get(f"dom:{domain.strip().lower()}")


# ============================================================================
# FORMAT FUNCTIONS (aligned with daily_sync.py / initial_load_from_csv.py)
# ============================================================================


def format_contact_properties(contact: Dict, company_page_id: Optional[str] = None) -> Dict:
    """
    Format Apollo webhook contact data for Notion.
    Field names match the actual Notion schema used by all other sync scripts.
    """
    props = {}

    first = contact.get("first_name", "")
    last = contact.get("last_name", "")
    full = f"{first} {last}".strip() or "Unknown"

    # Title field: "Full Name" (NOT "Name")
    props["Full Name"] = {"title": [{"text": {"content": full[:300]}}]}

    # Rich text fields
    text_map = {
        "First Name": first,
        "Last Name": last,
        "Title": contact.get("title"),
        "City": contact.get("city"),
        "State": contact.get("state"),
        "Country": contact.get("country"),
        "Apollo Contact Id": contact.get("id"),
        "Apollo Account Id": contact.get("account_id"),
        "Company Name for Emails": contact.get("organization_name"),
    }
    for prop_name, value in text_map.items():
        if value and str(value).strip():
            props[prop_name] = _rt(str(value).strip())

    # Email
    email = contact.get("email")
    if email:
        props["Email"] = {"email": email}

    # LinkedIn URL
    linkedin = contact.get("linkedin_url")
    if linkedin:
        props["Person Linkedin Url"] = {"url": linkedin}

    # Seniority (select)
    seniority = contact.get("seniority")
    if seniority:
        props["Seniority"] = {"select": {"name": seniority.title()}}

    # Email Status (select)
    email_status = contact.get("email_status")
    if email_status:
        props["Email Status"] = {"select": {"name": email_status.title()}}

    # Record Source and Data Status (select)
    props["Record Source"] = {"select": {"name": "Apollo Webhook"}}
    props["Data Status"] = {"select": {"name": "Raw"}}

    # Phone numbers
    for phone_obj in (contact.get("phone_numbers") or []):
        ptype = (phone_obj.get("type") or "").lower()
        number = phone_obj.get("sanitized_number")
        if not number:
            continue
        type_map = {
            "work_hq": "Corporate Phone",
            "work": "Work Direct Phone",
            "direct": "Work Direct Phone",
            "mobile": "Mobile Phone",
            "cell": "Mobile Phone",
            "home": "Home Phone",
        }
        prop_name = type_map.get(ptype, "Other Phone")
        if prop_name not in props:
            props[prop_name] = {"phone_number": number}

    # Fallback: if no typed phones but a direct phone_number field exists
    if not any(k.endswith("Phone") for k in props):
        phone = contact.get("phone_number") or contact.get("phone")
        if phone:
            props["Mobile Phone"] = {"phone_number": phone}

    # Company relation
    if company_page_id:
        props["Company"] = {"relation": [{"id": company_page_id}]}

    return props


def format_company_properties(company: Dict) -> Dict:
    """
    Format Apollo webhook company/account data for Notion.
    Field names match the actual Notion schema used by all other sync scripts.
    """
    props = {}

    name = company.get("name", "Unknown Company")
    props["Company Name"] = {"title": [{"text": {"content": name[:300]}}]}

    # Rich text fields (NOT url, NOT select — matches actual schema)
    text_map = {
        "Domain": company.get("domain"),
        "Company Address": company.get("raw_address"),
        "Company City": company.get("city"),
        "Company State": company.get("state"),
        "Company Country": company.get("country"),
        "Industry": company.get("industry"),
        "Keywords": ", ".join(company.get("keywords") or []),
        "Technologies": ", ".join(company.get("technologies") or []),
        "Apollo Account Id": company.get("id"),
        "Short Description": company.get("short_description"),
        "Record Source": "Apollo Webhook",
        "Data Status": "Raw",
    }
    for prop_name, value in text_map.items():
        if value and str(value).strip():
            props[prop_name] = _rt(str(value).strip())

    # URL fields
    url_map = {
        "Website": company.get("website_url"),
        "Company Linkedin Url": company.get("linkedin_url"),
        "Facebook Url": company.get("facebook_url"),
        "Twitter Url": company.get("twitter_url"),
    }
    for prop_name, value in url_map.items():
        if value:
            props[prop_name] = {"url": value}

    # Phone
    phone = company.get("phone")
    if phone:
        props["Company Phone"] = {"phone_number": phone}

    # Employees (number + size range)
    emp = _safe_int(company.get("num_employees"))
    if emp:
        props["Employees"] = {"number": emp}
        es = map_employee_size(emp)
        if es:
            props["Employee Size"] = _rt(es)

    # Revenue & Funding
    rev = company.get("annual_revenue")
    if rev:
        props["Annual Revenue"] = {"number": rev}

    funding = company.get("total_funding")
    if funding:
        props["Total Funding"] = {"number": funding}

    return props


# ============================================================================
# EVENT HANDLERS
# ============================================================================


def handle_contact_event(event_data: Dict, event_type: str) -> bool:
    """Handle contact.created or contact.updated events."""
    global contact_lookup

    try:
        contact = event_data.get("data", {})

        email = contact.get("email", "")
        apollo_id = contact.get("id", "")

        if not email and not apollo_id:
            logger.warning("Contact event missing both email and apollo_id - skipping")
            return False

        # Look up by Apollo ID first, then email (matches daily_sync logic)
        existing_page_id = None
        if apollo_id:
            existing_page_id = find_contact_by_apollo_id(apollo_id)
        if not existing_page_id and email:
            existing_page_id = find_contact_by_email(email)

        # Find company for relation
        account_id = contact.get("account_id", "")
        company_page_id = find_company_by_apollo_id(account_id) if account_id else None

        props = format_contact_properties(contact, company_page_id)

        if existing_page_id:
            logger.info(f"Updating contact: {contact.get('first_name', '')} {contact.get('last_name', '')} ({email})")
            update_page(existing_page_id, props)
            return True
        else:
            logger.info(f"Creating new contact: {contact.get('first_name', '')} {contact.get('last_name', '')} ({email})")
            page_id = create_page(NOTION_DATABASE_ID_CONTACTS, props)
            if page_id:
                # Update in-memory lookup
                if apollo_id:
                    contact_lookup[f"aid:{apollo_id}"] = page_id
                if email:
                    contact_lookup[f"email:{email.strip().lower()}"] = page_id
            return page_id is not None

    except Exception as e:
        logger.error(f"Error handling contact event: {str(e)}")
        return False


def handle_company_event(event_data: Dict, event_type: str) -> bool:
    """Handle company.created or company.updated events."""
    global company_lookup

    try:
        company = event_data.get("data", {})

        domain = company.get("domain", "")
        name = company.get("name", "")
        apollo_id = company.get("id", "")

        if not name:
            logger.warning("Company event missing name - skipping")
            return False

        # Look up by Apollo ID first, then domain
        existing_page_id = None
        if apollo_id:
            existing_page_id = find_company_by_apollo_id(apollo_id)
        if not existing_page_id and domain:
            existing_page_id = find_company_by_domain(domain)

        props = format_company_properties(company)

        if existing_page_id:
            logger.info(f"Updating company: {name}")
            update_page(existing_page_id, props)
            return True
        else:
            logger.info(f"Creating new company: {name}")
            page_id = create_page(NOTION_DATABASE_ID_COMPANIES, props)
            if page_id:
                # Update in-memory lookup
                if apollo_id:
                    company_lookup[f"aid:{apollo_id}"] = page_id
                if domain:
                    company_lookup[f"dom:{domain.strip().lower()}"] = page_id
            return page_id is not None

    except Exception as e:
        logger.error(f"Error handling company event: {str(e)}")
        return False


# ============================================================================
# ROUTES
# ============================================================================


@app.route("/health", methods=["GET"])
def health_check():
    """Health check endpoint."""
    return jsonify({
        "status": "ok",
        "timestamp": datetime.now().isoformat(),
        "version": "2.0.0",
        "contacts_loaded": len(contact_lookup),
        "companies_loaded": len(company_lookup),
    }), 200


@app.route("/webhook", methods=["POST"])
def webhook_listener():
    """
    Main webhook listener endpoint.
    Receives events from Apollo and syncs to Notion.
    """
    try:
        request_body = request.get_data()
        event_data = request.get_json()

        # Verify signature (optional, but recommended)
        signature = request.headers.get("X-Webhook-Signature", "")
        if signature and not verify_webhook_signature(request_body, signature):
            logger.error("Invalid webhook signature")
            return jsonify({"error": "Invalid signature"}), 401

        event_type = event_data.get("type", "unknown")
        logger.info(f"Webhook received: {event_type}")
        logger.debug(f"Event data: {json.dumps(event_data, indent=2)}")

        # Process based on event type
        success = False

        if event_type in ("contact.created", "contact.updated"):
            success = handle_contact_event(event_data, event_type)

        elif event_type in ("company.created", "company.updated"):
            success = handle_company_event(event_data, event_type)

        elif event_type in _ACCEPTED_OPEN_EVENTS:
            return webhook_open()

        else:
            logger.warning(f"Unknown event type: {event_type}")

        if success:
            return jsonify({
                "status": "processed",
                "event_type": event_type,
                "timestamp": datetime.now().isoformat()
            }), 200
        else:
            return jsonify({
                "status": "error",
                "event_type": event_type,
                "timestamp": datetime.now().isoformat()
            }), 400

    except Exception as e:
        logger.error(f"Webhook handler error: {str(e)}")
        return jsonify({"error": str(e)}), 500


# ============================================================================
# ESCALATION INBOX BRIDGE
# ============================================================================
# Real-time signal feed for the HOT Lead Escalation Layer. Apollo fires an
# event → we append it to the escalation webhook inbox (JSONL) → a scheduled
# `escalation_engine.py --live` run drains + processes. This endpoint is a
# thin shim: it does NOT call Notion, NOT call the engine, and does NOT
# block. Just validates + appends. Appending is O(1) and durable (JSONL).

_ESCALATION_IMPORT_OK: Optional[bool] = None
_ESCALATION_IMPORT_ERR: Optional[str] = None


def _lazy_import_escalation_live():
    """Idempotent import of escalation_live. Caches success / failure."""
    global _ESCALATION_IMPORT_OK, _ESCALATION_IMPORT_ERR
    if _ESCALATION_IMPORT_OK is True:
        import escalation_live  # already on sys.path after first success
        return escalation_live
    if _ESCALATION_IMPORT_OK is False:
        return None
    try:
        esc_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "escalation")
        if esc_dir not in sys.path:
            sys.path.insert(0, esc_dir)
        import escalation_live  # noqa: F401
        _ESCALATION_IMPORT_OK = True
        return escalation_live
    except Exception as e:  # pragma: no cover — defensive
        _ESCALATION_IMPORT_ERR = str(e)
        _ESCALATION_IMPORT_OK = False
        logger.error("Failed to import escalation_live: %s", e)
        return None


# Event types accepted by /webhook/engagement. All others 400.
_ACCEPTED_ENGAGEMENT_EVENTS = {
    "email_reply",
    "email_open",
    "email_bounce",
    "meeting_requested",
    "meeting_request",
    "pricing_request",
    "demo_request",
    "buying_signal",
}


@app.route("/webhook/engagement", methods=["POST"])
def webhook_engagement():
    """Append an Apollo engagement event to the escalation webhook inbox.

    Expected body:
        {
            "event_type": "email_reply" | "meeting_requested" | ...,
            "payload": {
                "contact_id":     "<apollo_contact_id>",   # REQUIRED
                "contact_name":   "Full Name",
                "email":          "...",
                "title":          "...",
                "seniority":      "c_suite | vp | ...",
                "role":           "cfo | ceo | head_sales | ...",
                "industry":       "banking | fintech | ...",
                "employee_count": 8000,
                "company_page_id": "<notion_page_id>",
                "contact_page_id": "<notion_page_id>",
                "reply_intent":   "meeting_request | pricing_request | ...",
                "reply_intent_confidence": 0.95,
                "reply_received_at": "ISO 8601",
                "replied":        true,
                "email_open_count": 4,
                "in_sequence":    true,
                "sequence_name":  "SEQ_...",
                "contact_channels": {"email": "...", "phone": "...", "whatsapp": "..."},
                "contact_owner":  "Ragheed"
            }
        }

    Event types are passed through to escalation_live which maps them to a
    canonical `reply_intent`. `contact_id` is the only required field —
    missing payloads are dropped at drain time.

    Returns 202 on append (queued), 400 on validation failure, 503 if the
    escalation module cannot be imported.
    """
    try:
        request_body = request.get_data()
        signature = request.headers.get("X-Webhook-Signature", "")
        if signature and not verify_webhook_signature(request_body, signature):
            logger.error("Invalid signature on /webhook/engagement")
            return jsonify({"error": "Invalid signature"}), 401

        body = request.get_json(silent=True) or {}
        event_type = (body.get("event_type") or body.get("type") or "").strip()
        payload = body.get("payload") or body.get("data") or {}

        if not event_type:
            return jsonify({"error": "event_type required"}), 400
        if event_type not in _ACCEPTED_ENGAGEMENT_EVENTS:
            return jsonify({
                "error": f"unsupported event_type '{event_type}'",
                "accepted": sorted(_ACCEPTED_ENGAGEMENT_EVENTS),
            }), 400
        if not isinstance(payload, dict):
            return jsonify({"error": "payload must be an object"}), 400
        if not payload.get("contact_id"):
            return jsonify({"error": "payload.contact_id required"}), 400

        esc = _lazy_import_escalation_live()
        if esc is None:
            return jsonify({
                "error": "escalation module not available",
                "detail": _ESCALATION_IMPORT_ERR,
            }), 503

        ok = esc.append_webhook_event(event_type, payload)
        if not ok:
            return jsonify({"error": "failed to append event"}), 500

        logger.info("engagement event queued: %s for contact=%s",
                    event_type, payload.get("contact_id"))
        return jsonify({
            "status": "queued",
            "event_type": event_type,
            "contact_id": payload.get("contact_id"),
            "timestamp": datetime.now().isoformat(),
        }), 202

    except Exception as e:
        logger.error("engagement webhook handler error: %s", e)
        return jsonify({"error": str(e)}), 500


# ============================================================================
# OPEN / CLICK / REPLY WEBHOOK — V12 Signal Hierarchy Day 2-B
# ============================================================================
# Real-time ingress for Apollo/ESP open, click, and reply events. Writes the
# V12 engagement fields on the matching Contact:
#
#   Field                   Notion type   On open   On click
#   ----------------------  ------------  --------  --------
#   Email Open Count        number        +1        +1 (click implies open)
#   Last Opened At          date          set       set
#   Email Opened            checkbox      True      True
#   Click Signal            checkbox      -         True
#   Last Clicked At         date          -         set
#   Click Target            rich_text     -         set (url, truncated)
#   Replied                 checkbox      -         -        True on reply
#   Contact Responded       checkbox      -         -        True on reply
#   Emails Replied Count    number        -         -        +1 on reply
#
# Lookup priority: payload.contact_page_id → payload.contact_id (Apollo) →
# payload.email. If nothing matches, 404 so the ESP stops retrying.
#
# Idempotency note: Email Open Count uses read-modify-write since Notion has
# no atomic counter. Duplicate ESP deliveries will over-count by N. For v1.0
# we accept slight over-count (ESP dedup is usually reliable). Future work:
# event_id dedup via a lightweight seen-set.
#
# After the Notion write, the event is optionally mirrored to the escalation
# webhook inbox so hot_lead_detector sees it too. Mirroring is best-effort —
# failure there does not fail the /webhook/open response.

# Event types accepted by /webhook/open and Apollo's main /webhook. Anything else → 400.
# Accept both our canonical names and Apollo's / common ESP native names.
_ACCEPTED_OPEN_EVENTS = {
    # canonical
    "email_open",
    "open",
    "email_click",
    "click",
    "email_reply",
    "reply",
    # Apollo native (emailer_messages.* + email.*)
    "emailer_messages.opened",
    "emailer_messages.clicked",
    "emailer_messages.replied",
    "email.opened",
    "email.clicked",
    "email.replied",
    "email_message.opened",
    "email_message.clicked",
    "email_message.replied",
}

# Map to canonical action: open vs click
_OPEN_EVENT_ACTION = {
    # canonical
    "email_open":  "open",
    "open":        "open",
    "email_click": "click",
    "click":       "click",
    "email_reply": "reply",
    "reply":       "reply",
    # Apollo native
    "emailer_messages.opened": "open",
    "emailer_messages.clicked": "click",
    "emailer_messages.replied": "reply",
    "email.opened":  "open",
    "email.clicked": "click",
    "email.replied": "reply",
    "email_message.opened":  "open",
    "email_message.clicked": "click",
    "email_message.replied": "reply",
}


def _iso_now() -> str:
    """UTC ISO 8601 with timezone suffix (Notion-compatible)."""
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def _coerce_iso(value) -> Optional[str]:
    """Accept str (ISO 8601) or numeric epoch seconds. Return ISO string or None."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.utcfromtimestamp(float(value)).replace(microsecond=0).isoformat() + "Z"
        except (ValueError, OSError, OverflowError):
            return None
    if isinstance(value, str):
        # Trust the caller — Notion will reject malformed ISO
        return value.strip() or None
    return None


def _resolve_contact_page_id(payload: dict) -> Optional[str]:
    """Resolve a contact's Notion page_id from webhook payload.

    Priority (most → least specific):
        1. payload.contact_page_id (already a Notion page_id)
        2. payload.contact_id (Apollo contact ID → in-memory lookup)
        3. payload.email (→ in-memory lookup, case-insensitive)
    """
    nested_contact = payload.get("contact") or payload.get("person") or payload.get("recipient") or {}
    if not isinstance(nested_contact, dict):
        nested_contact = {}

    page_id = (payload.get("contact_page_id") or payload.get("notion_contact_page_id") or "").strip()
    if page_id:
        return page_id

    apollo_id = (
        payload.get("contact_id")
        or payload.get("apollo_id")
        or payload.get("person_id")
        or nested_contact.get("id")
        or nested_contact.get("contact_id")
        or ""
    ).strip()
    if apollo_id:
        hit = find_contact_by_apollo_id(apollo_id)
        if hit:
            return hit

    email = (
        payload.get("email")
        or payload.get("contact_email")
        or nested_contact.get("email")
        or ""
    ).strip()
    if email:
        hit = find_contact_by_email(email)
        if hit:
            return hit

    return None


def _current_open_count(page_id: str) -> int:
    """Read the current Email Open Count off a Contact page. 0 if missing."""
    try:
        resp = notion_request("GET", f"/pages/{page_id}")
        if not resp:
            return 0
        props = resp.get("properties") or {}
        cell = props.get(FIELD_EMAIL_OPEN_COUNT) or {}
        val = cell.get("number")
        return int(val) if val is not None else 0
    except Exception as e:
        logger.warning(f"Failed to read Email Open Count for {page_id}: {e}")
        return 0


def _current_replied_count(page_id: str) -> int:
    """Read current Emails Replied Count off a Contact page. 0 if missing."""
    try:
        resp = notion_request("GET", f"/pages/{page_id}")
        if not resp:
            return 0
        props = resp.get("properties") or {}
        cell = props.get(FIELD_EMAILS_REPLIED_COUNT) or {}
        val = cell.get("number")
        return int(val) if val is not None else 0
    except Exception as e:
        logger.warning(f"Failed to read Emails Replied Count for {page_id}: {e}")
        return 0


def _mirror_to_escalation_inbox(event_type: str, payload: dict) -> None:
    """Best-effort: append the open/click to the escalation webhook inbox.

    The escalation layer already accepts 'email_open' and 'email_reply' signals — letting
    hot_lead_detector see it keeps both consumers (open_intent_scorer +
    escalation) in sync. Failure is logged but does NOT propagate.
    """
    try:
        esc = _lazy_import_escalation_live()
        if esc is None:
            return
        # escalation_live requires contact_id; if we only have page_id, pass it
        # through as contact_id — escalation's Notion query will match either.
        mirror_payload = dict(payload)
        if not mirror_payload.get("contact_id"):
            mirror_payload["contact_id"] = (
                payload.get("contact_page_id") or payload.get("email") or "unknown"
            )
        # Normalize event_type to escalation's accepted set
        action = _OPEN_EVENT_ACTION.get(event_type, "open")
        mirror_event = "email_reply" if action == "reply" else "email_open"
        esc.append_webhook_event(mirror_event, mirror_payload)
    except Exception as e:
        logger.warning(f"Escalation mirror failed (non-fatal): {e}")


@app.route("/webhook/open", methods=["POST"])
def webhook_open():
    """Apollo/ESP open/click/reply receiver → writes engagement fields to Notion.

    Expected body (either email_open OR email_click):
        {
            "event_type": "email_open" | "email_click" | "email_reply" | "open" | "click" | "reply",
            "payload": {
                "contact_page_id": "<notion_page_id>",   # optional (fastest path)
                "contact_id":      "<apollo_contact_id>", # or this
                "email":           "foo@bar.com",         # or this
                "opened_at":       "2026-04-20T10:30:00Z", # optional for opens
                "clicked_at":      "2026-04-20T10:31:00Z", # optional for clicks
                "url":             "https://muhide.com/...", # click target
                "click_target":    "same as url",           # alias
                "source":          "apollo" | "sendgrid" | "muhide"
            }
        }

    Returns:
        202 — queued + Notion updated
        400 — validation failure
        404 — contact not found (ESP should stop retrying)
        401 — invalid signature
        500 — server error
    """
    try:
        request_body = request.get_data()
        signature = request.headers.get("X-Webhook-Signature", "")
        if signature and not verify_webhook_signature(request_body, signature):
            logger.error("Invalid signature on /webhook/open")
            return jsonify({"error": "Invalid signature"}), 401

        body = request.get_json(silent=True) or {}
        # Accept event under `event_type` (canonical), `type` (Apollo main webhook
        # style), or `event` (some ESPs). Accept payload under `payload`, `data`,
        # or (Apollo-flat) the top-level body itself.
        event_type = (
            body.get("event_type")
            or body.get("type")
            or body.get("event")
            or ""
        ).strip().lower()
        payload = body.get("payload") or body.get("data") or {}
        # Apollo-flat fallback: some Apollo emitters put contact fields on the
        # top-level body (no nested `data`). Detect and lift.
        if not payload and (body.get("contact_id") or body.get("email") or body.get("contact_page_id")):
            payload = {k: v for k, v in body.items() if k not in ("event_type", "type", "event")}

        # ── Validate event ──
        if not event_type:
            return jsonify({"error": "event_type required"}), 400
        if event_type not in _ACCEPTED_OPEN_EVENTS:
            return jsonify({
                "error": f"unsupported event_type '{event_type}'",
                "accepted": sorted(_ACCEPTED_OPEN_EVENTS),
            }), 400
        if not isinstance(payload, dict):
            return jsonify({"error": "payload must be an object"}), 400

        action = _OPEN_EVENT_ACTION[event_type]  # "open" | "click" | "reply"

        # ── Resolve contact ──
        page_id = _resolve_contact_page_id(payload)
        if not page_id:
            logger.warning(f"Open/click event — contact not found: {payload.get('email') or payload.get('contact_id') or '?'}")
            return jsonify({
                "error": "contact not found",
                "hint": "include contact_page_id, contact_id, or email",
            }), 404

        # ── Build properties (read-modify-write for Email Open Count) ──
        props: Dict = {}
        now_iso = _iso_now()

        if action == "open":
            opened_at = _coerce_iso(payload.get("opened_at")) or now_iso
            props[FIELD_LAST_OPENED_AT] = {"date": {"start": opened_at}}
            props[FIELD_EMAIL_OPENED] = {"checkbox": True}
            current = _current_open_count(page_id)
            props[FIELD_EMAIL_OPEN_COUNT] = {"number": current + 1}

        elif action == "click":
            # A click implies an open — bump both counters.
            clicked_at = _coerce_iso(payload.get("clicked_at")) or now_iso
            opened_at = _coerce_iso(payload.get("opened_at")) or clicked_at
            props[FIELD_CLICK_SIGNAL] = {"checkbox": True}
            props[FIELD_LAST_CLICKED_AT] = {"date": {"start": clicked_at}}
            props[FIELD_LAST_OPENED_AT] = {"date": {"start": opened_at}}
            props[FIELD_EMAIL_OPENED] = {"checkbox": True}
            target = (payload.get("url") or payload.get("click_target") or "").strip()
            if target:
                props[FIELD_CLICK_TARGET] = {
                    "rich_text": [{"text": {"content": target[:2000]}}]
                }
            current = _current_open_count(page_id)
            props[FIELD_EMAIL_OPEN_COUNT] = {"number": current + 1}

        elif action == "reply":
            props[FIELD_REPLIED] = {"checkbox": True}
            props[FIELD_CONTACT_RESPONDED] = {"checkbox": True}
            props[FIELD_OUTREACH_STATUS] = {"select": {"name": "Replied"}}
            current = _current_replied_count(page_id)
            props[FIELD_EMAILS_REPLIED_COUNT] = {"number": current + 1}

        # ── Write to Notion ──
        update_page(page_id, props)

        # ── Mirror to escalation inbox (best-effort) ──
        _mirror_to_escalation_inbox(event_type, payload)

        logger.info(
            f"{action} recorded: contact={page_id[:8]}... "
            f"open_count={props.get(FIELD_EMAIL_OPEN_COUNT, {}).get('number')} "
            f"target={(payload.get('url') or '')[:60]}"
        )

        return jsonify({
            "status": "processed",
            "action": action,
            "event_type": event_type,
            "contact_page_id": page_id,
            "timestamp": datetime.now().isoformat(),
        }), 202

    except Exception as e:
        logger.error(f"/webhook/open handler error: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/reload", methods=["POST"])
def reload_lookups():
    """Force reload in-memory lookups from Notion (useful after manual edits)."""
    global company_lookup, contact_lookup
    try:
        logger.info("Reloading lookups from Notion...")
        company_lookup = preload_companies()
        contact_lookup = preload_contacts()
        return jsonify({
            "status": "reloaded",
            "companies": len(company_lookup),
            "contacts": len(contact_lookup),
        }), 200
    except Exception as e:
        logger.error(f"Error reloading lookups: {str(e)}")
        return jsonify({"error": str(e)}), 500


@app.route("/status", methods=["GET"])
def get_status():
    """Get current status and configuration."""
    return jsonify({
        "status": "running",
        "apollo_key_configured": bool(APOLLO_API_KEY),
        "contacts_db": bool(NOTION_DATABASE_ID_CONTACTS),
        "companies_db": bool(NOTION_DATABASE_ID_COMPANIES),
        "contacts_loaded": len(contact_lookup),
        "companies_loaded": len(company_lookup),
        "timestamp": datetime.now().isoformat()
    }), 200


# ============================================================================
# MAIN
# ============================================================================

if __name__ == "__main__":
    logger.info("=" * 60)
    logger.info("Apollo Webhook Server v2.0 Starting...")
    logger.info("=" * 60)

    # Validate configuration
    if not os.getenv("NOTION_API_KEY"):
        logger.error("NOTION_API_KEY not set in .env")
        exit(1)

    if not APOLLO_API_KEY:
        logger.error("APOLLO_API_KEY not set in .env")
        exit(1)

    if not NOTION_DATABASE_ID_CONTACTS:
        logger.error("NOTION_DATABASE_ID_CONTACTS not set in .env")
        exit(1)

    if not NOTION_DATABASE_ID_COMPANIES:
        logger.error("NOTION_DATABASE_ID_COMPANIES not set in .env")
        exit(1)

    # Pre-load in a background thread so the server starts listening immediately.
    # Real Apollo events that arrive before preload finishes will return 404; Apollo
    # retries automatically. Synthetic tests with explicit contact_page_id bypass
    # the lookup and work from second 0.
    def _bg_preload() -> None:
        global company_lookup, contact_lookup
        try:
            logger.info("Pre-loading Notion data into memory (background)...")
            company_lookup = preload_companies()
            logger.info(f"Preload: companies_loaded={len(company_lookup)}")
            contact_lookup = preload_contacts()
            logger.info(f"Preload: contacts_loaded={len(contact_lookup)}")
            logger.info("Pre-load complete — full contact resolution is live.")
        except Exception as e:
            logger.error(f"Background preload failed: {e}")

    threading.Thread(target=_bg_preload, daemon=True, name="preload").start()

    logger.info(f"Configuration validated")
    logger.info(f"Server listening on 0.0.0.0:{SERVER_PORT} (preload running in background)")
    logger.info(f"Webhook endpoint: http://YOUR_IP:{SERVER_PORT}/webhook")
    logger.info(f"Reload endpoint: POST http://YOUR_IP:{SERVER_PORT}/reload")
    logger.info("=" * 60)

    app.run(
        host="0.0.0.0",
        port=SERVER_PORT,
        debug=(LOG_LEVEL == "DEBUG"),
        use_reloader=False
    )
