#!/usr/bin/env python3
"""
Apollo Net-New Prospecting Engine — Sequence Mapper

Responsibilities:
    1. Provide configurable 3-email × 5-day content templates for every
       (Industry × Role) segment — so messaging stays role-specific.
    2. Resolve segment → Apollo sequence_id by deterministic name lookup,
       creating the sequence in Apollo if it doesn't exist yet.
    3. Assign a sender mailbox (round-robin across Ragheed's 3 mailboxes).
    4. Compose the Apollo enrollment payload consumed by the engine.

Design notes:
    - Content templates live in a single TEMPLATES dict keyed by
      (industry, role). They're plain strings with `{first_name}` etc. style
      placeholders so Apollo's own variable system renders them at send time.
    - We do NOT own the actual content-editing UX. If a sequence already
      exists in Apollo (same deterministic name), we re-use it — we never
      overwrite existing email step bodies, because operators may have
      refined copy manually.
    - Sequence creation path uses Apollo's `emailer_campaigns` endpoint;
      step creation uses `emailer_steps`. If either endpoint returns 4xx we
      fall back to "created without steps" and the operator fills in bodies
      via Apollo UI.

Public API:
    map_sequence(industry, role, dry_run=False) -> dict
    ensure_all_segment_sequences(segments, dry_run=False) -> dict
    get_next_mailbox() -> dict
    get_email_templates(industry, role) -> list[dict]
    validate_sequence(sequence_id) -> dict
    repair_sequence(sequence_id, industry, role, dry_run=False) -> dict
    verify_enrollment(contact_id, sequence_id) -> dict
"""
from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Dict, List, Optional

import requests

from apollo_prospecting_config import (
    APOLLO_API_KEY,
    APOLLO_BASE_URL,
    APOLLO_REQUEST_TIMEOUT,
    INDUSTRY_CONSTRUCTION,
    INDUSTRY_FINANCIAL,
    INDUSTRY_HEALTHCARE,
    INDUSTRY_INDUSTRIAL,
    INDUSTRY_LOGISTICS,
    MAILBOXES,
    ROLE_CEO,
    ROLE_FINANCE,
    ROLE_OPERATIONS,
    ROLE_PROCUREMENT,
    SEQUENCE_EMAIL_STEPS,
    SEQUENCE_NAME_PREFIX,
    SEQUENCE_REGISTRY_FILE,
    SEQUENCE_STEP_DELAY_DAYS,
    resolve_mailbox_apollo_id,
    sequence_name,
)

logger = logging.getLogger("prospecting.sequence_mapper")


# ─── Content template library (3 emails × 20 segments) ───────────────────────
#
# Structure per template:
#   {
#     "subject": str,
#     "body":    str (plain text or HTML),
#     "delay_days": int,
#   }
# Variables in curly braces use Apollo's native merge-tag syntax at send time.

_MESSAGE_AXES = {
    ROLE_FINANCE: {
        "hook_angle": "cash flow predictability, receivables risk, and financing readiness",
        "pain_points": "delayed receivables, weak trade documentation, manual reconciliation, and capital locked in unpaid invoices",
        "value_prop": "MUHIDE gives Finance a single view of every receivable, the documentation lenders ask for, and governance trails that make year-end audits faster",
        "cta":        "open to a 15-minute call this week to walk through how other KSA Finance leads are closing their DSO gap?",
    },
    ROLE_CEO: {
        "hook_angle": "growth enablement, operational control, and business confidence",
        "pain_points": "dispute-driven cash leaks, fragmented execution visibility, and the manual trust-work that slows deal closing",
        "value_prop": "MUHIDE gives leadership one governed trade layer — proof of delivery, receivables health, and dispute trail — so you scale without scaling the finance team",
        "cta":        "worth a 15-minute call to see if this fits your next growth plan?",
    },
    ROLE_OPERATIONS: {
        "hook_angle": "execution visibility, delivery proof, and workflow control",
        "pain_points": "missing delivery confirmations, fragmented comms with suppliers and clients, and process gaps that surface only at month-end",
        "value_prop": "MUHIDE turns delivery events into structured, shareable proof — so Ops stops chasing evidence and Finance stops chasing Ops",
        "cta":        "open for a 15-minute walk-through of how peers in KSA are cutting process gaps with this?",
    },
    ROLE_PROCUREMENT: {
        "hook_angle": "supplier governance, contract traceability, and multi-party coordination",
        "pain_points": "supplier compliance drift, scattered contract evidence, and execution disputes that hit procurement first",
        "value_prop": "MUHIDE wraps every PO and delivery in a governed trade record — vendor compliance, delivery proof, and dispute defense in one layer",
        "cta":        "open to a short call to see how this fits your supplier governance roadmap?",
    },
}

_INDUSTRY_HOOK = {
    INDUSTRY_CONSTRUCTION: {
        "snippet":  "construction leaders across KSA",
        "reality":  "long payment cycles, retention holds, and dispute-heavy project closeouts",
    },
    INDUSTRY_HEALTHCARE: {
        "snippet":  "healthcare operators in KSA",
        "reality":  "regulated claims, payor disputes, and supplier documentation load",
    },
    INDUSTRY_INDUSTRIAL: {
        "snippet":  "industrial and manufacturing groups in KSA",
        "reality":  "multi-leg supply chains, delivery-dispute risk, and receivables tied up in long projects",
    },
    INDUSTRY_LOGISTICS: {
        "snippet":  "logistics and supply-chain businesses in KSA",
        "reality":  "proof-of-delivery disputes, multi-party documentation, and client-side payment delays",
    },
    INDUSTRY_FINANCIAL: {
        "snippet":  "financial services teams working with Saudi trade flows",
        "reality":  "underwriting blind spots, thin receivables documentation, and weak audit trails",
    },
}


def _render_template(industry: str, role: str, step: int) -> Dict[str, Any]:
    """Produce the email subject + body for a given segment + step number (1-3)."""
    axes = _MESSAGE_AXES.get(role, _MESSAGE_AXES[ROLE_CEO])
    ind = _INDUSTRY_HOOK.get(industry, _INDUSTRY_HOOK[INDUSTRY_CONSTRUCTION])

    if step == 1:
        subject = f"Re: {ind['snippet']} — quick thought for {{company_name}}"
        body = (
            f"Hi {{first_name}},\n\n"
            f"Working with {ind['snippet']} I keep seeing {ind['reality']}. "
            f"Given your focus on {axes['hook_angle']}, I thought {{company_name}} might be navigating similar headwinds.\n\n"
            f"Here's the short version: {axes['value_prop']}.\n\n"
            f"{axes['cta']}\n\n"
            f"— Ragheed\n"
            f"MUHIDE\n"
        )
        delay = 0
    elif step == 2:
        subject = f"A specific angle for {{company_name}}"
        body = (
            f"Hi {{first_name}},\n\n"
            f"Following up on my last note. The angle I usually walk {role}s through at {ind['snippet']} is the cost of {axes['pain_points']}.\n\n"
            f"Most teams don't feel it until quarter-close — and by then it's a finance rescue job. "
            f"MUHIDE closes that gap at the trade layer, not the reporting layer.\n\n"
            f"Would it be useful if I sent over a short walkthrough tailored to {{company_name}}?\n\n"
            f"— Ragheed\n"
        )
        delay = SEQUENCE_STEP_DELAY_DAYS
    else:  # step 3
        subject = f"Last note for now — {{company_name}}"
        body = (
            f"Hi {{first_name}},\n\n"
            f"Closing this thread out for now. If any of this lands at a better moment, feel free to reply here.\n\n"
            f"Quick recap in case it's useful to a colleague:\n"
            f"• {axes['value_prop']}.\n"
            f"• We work specifically with {ind['snippet']} who deal with {ind['reality']}.\n"
            f"• No deck required — a 15-minute call is usually enough to tell if it fits.\n\n"
            f"Thanks for your time.\n\n"
            f"— Ragheed\n"
            f"MUHIDE\n"
        )
        delay = SEQUENCE_STEP_DELAY_DAYS
    return {"step": step, "subject": subject, "body": body, "delay_days": delay}


def get_email_templates(industry: str, role: str) -> List[Dict[str, Any]]:
    """Return the ordered 3-step template for one segment."""
    return [_render_template(industry, role, s) for s in range(1, SEQUENCE_EMAIL_STEPS + 1)]


# ─── Mailbox rotation ────────────────────────────────────────────────────────
#
# We round-robin across the 3 Ragheed mailboxes. The rotation is per-process,
# persisted via a small counter file so repeated invocations of the engine
# don't all pile into the same mailbox.

_MAILBOX_STATE_FILE = os.path.join(os.path.dirname(SEQUENCE_REGISTRY_FILE), "mailbox_counter.json")


def _load_mailbox_counter() -> int:
    if not os.path.exists(_MAILBOX_STATE_FILE):
        return 0
    try:
        with open(_MAILBOX_STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return int(data.get("counter", 0))
    except (json.JSONDecodeError, IOError, ValueError):
        return 0


def _save_mailbox_counter(counter: int) -> None:
    try:
        os.makedirs(os.path.dirname(_MAILBOX_STATE_FILE), exist_ok=True)
        with open(_MAILBOX_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump({"counter": counter}, f)
    except IOError:
        pass


def get_next_mailbox() -> Dict[str, Any]:
    """Return the next mailbox in round-robin order.

    Shape:
        {
          "label":     str,
          "email":     str,
          "apollo_id": str | None,   # email_account_id to use in Apollo API
        }
    """
    counter = _load_mailbox_counter()
    mb = MAILBOXES[counter % len(MAILBOXES)]
    _save_mailbox_counter(counter + 1)
    return {
        "label":     mb["label"],
        "email":     mb["email"],
        "apollo_id": resolve_mailbox_apollo_id(mb),
    }


# ─── Sequence registry ───────────────────────────────────────────────────────


def _load_registry() -> Dict[str, str]:
    if not os.path.exists(SEQUENCE_REGISTRY_FILE):
        return {}
    try:
        with open(SEQUENCE_REGISTRY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError):
        return {}


def _save_registry(registry: Dict[str, str]) -> None:
    tmp = SEQUENCE_REGISTRY_FILE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(registry, f, indent=2, sort_keys=True)
        os.replace(tmp, SEQUENCE_REGISTRY_FILE)
    except IOError as e:
        logger.warning(f"[SeqMap] Could not save registry: {e}")


# ─── Apollo sequence API ─────────────────────────────────────────────────────


def _headers() -> Dict[str, str]:
    return {
        "Content-Type": "application/json",
        "X-Api-Key": APOLLO_API_KEY or "",
    }


def _apollo_request(method: str, url: str, max_retries: int = 4, **kwargs: Any) -> Optional[requests.Response]:
    if not APOLLO_API_KEY:
        logger.error("[SeqMap] APOLLO_API_KEY not set")
        return None
    headers = kwargs.pop("headers", {}) or {}
    headers.setdefault("X-Api-Key", APOLLO_API_KEY)
    headers.setdefault("Content-Type", "application/json")
    kwargs["headers"] = headers
    kwargs.setdefault("timeout", APOLLO_REQUEST_TIMEOUT)
    for attempt in range(max_retries):
        try:
            resp = requests.request(method, url, **kwargs)
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            if attempt < max_retries - 1:
                time.sleep(min(2 ** attempt, 30))
                continue
            logger.error(f"[SeqMap] Connection failed: {e}")
            return None
        if resp.status_code == 429:
            wait = float(resp.headers.get("Retry-After", min(2 ** attempt, 30)))
            logger.warning(f"[SeqMap] Rate limited — waiting {wait}s")
            time.sleep(wait)
            continue
        if resp.status_code >= 500 and attempt < max_retries - 1:
            time.sleep(min(2 ** attempt, 30))
            continue
        return resp
    return None


def _search_existing_sequence(name: str) -> Optional[str]:
    url = f"{APOLLO_BASE_URL}/emailer_campaigns/search"
    resp = _apollo_request("POST", url, json={"q_name": name, "per_page": 25})
    if not resp or resp.status_code >= 400:
        return None
    data = resp.json() or {}
    for seq in data.get("emailer_campaigns", []) or data.get("campaigns", []):
        if (seq.get("name") or "").strip() == name:
            return seq.get("id")
    return None


def _create_sequence_shell(name: str, mailbox_apollo_id: Optional[str]) -> Optional[str]:
    """Create an empty Apollo sequence (no steps yet) with the deterministic name."""
    url = f"{APOLLO_BASE_URL}/emailer_campaigns"
    body: Dict[str, Any] = {
        "name": name,
        "permissions": "team_can_use",
        "active": True,
    }
    if mailbox_apollo_id:
        body["default_sender_email_account_id"] = mailbox_apollo_id
    resp = _apollo_request("POST", url, json=body)
    if not resp or resp.status_code >= 400:
        if resp is not None:
            logger.error(f"[SeqMap] Create sequence shell failed ({resp.status_code}): {resp.text[:300]}")
        return None
    data = resp.json() or {}
    seq = data.get("emailer_campaign") or data.get("campaign") or data
    sid = seq.get("id") if isinstance(seq, dict) else None
    if not sid:
        logger.error(f"[SeqMap] Create sequence returned no id: {data}")
        return None
    logger.info(f"[SeqMap] Created sequence shell '{name}' → {sid}")
    return sid


def _append_sequence_steps(sequence_id: str, industry: str, role: str) -> int:
    """Attempt to append 3 email steps to a freshly-created sequence.

    Best-effort: if Apollo returns 4xx on step creation (endpoint variants
    differ across Apollo plans), we log and move on. The sequence shell
    still exists — operator fills copy in Apollo UI.
    Returns number of steps successfully created.
    """
    created = 0
    for step in get_email_templates(industry, role):
        # Primary path
        url = f"{APOLLO_BASE_URL}/emailer_steps"
        body = {
            "emailer_campaign_id": sequence_id,
            "position": step["step"],
            "type": "auto_email",
            "wait_time": step["delay_days"] * 24 * 60 * 60,  # seconds
            "subject": step["subject"],
            "body_text": step["body"],
            "body_html": step["body"].replace("\n", "<br>"),
        }
        resp = _apollo_request("POST", url, json=body)
        if resp and resp.status_code < 400:
            created += 1
            continue
        # Fallback: `/emailer_campaigns/{id}/steps`
        url2 = f"{APOLLO_BASE_URL}/emailer_campaigns/{sequence_id}/steps"
        resp = _apollo_request("POST", url2, json=body)
        if resp and resp.status_code < 400:
            created += 1
            continue
        logger.warning(
            f"[SeqMap] Could not auto-create step {step['step']} for sequence {sequence_id}; "
            f"operator will need to add copy in Apollo UI"
        )
    return created


# ─── Validation + repair (Directive B GAP 3) ─────────────────────────────────


def _fetch_sequence(sequence_id: str) -> Optional[Dict[str, Any]]:
    """Retrieve an Apollo sequence by ID.

    Tries several endpoint shapes because Apollo's response shape differs
    across plans. Returns the sequence dict (may embed steps) or None.
    """
    # Variant 1: direct GET
    url = f"{APOLLO_BASE_URL}/emailer_campaigns/{sequence_id}"
    resp = _apollo_request("GET", url)
    if resp and resp.status_code < 400:
        data = resp.json() or {}
        seq = data.get("emailer_campaign") or data.get("campaign") or data
        if isinstance(seq, dict) and seq.get("id"):
            return seq

    # Variant 2: search by ID
    url = f"{APOLLO_BASE_URL}/emailer_campaigns/search"
    resp = _apollo_request("POST", url, json={"q_ids": [sequence_id], "per_page": 1})
    if resp and resp.status_code < 400:
        data = resp.json() or {}
        for seq in (data.get("emailer_campaigns") or data.get("campaigns") or []):
            if seq.get("id") == sequence_id:
                return seq
    return None


def _fetch_sequence_steps(sequence_id: str) -> List[Dict[str, Any]]:
    """Retrieve the ordered list of steps for a sequence.

    Checks the sequence object first (many Apollo responses embed steps),
    then falls back to `/emailer_steps/search`. Returns [] on failure.
    """
    seq = _fetch_sequence(sequence_id)
    if seq:
        for key in ("emailer_steps", "steps", "campaign_steps"):
            steps = seq.get(key)
            if isinstance(steps, list) and steps:
                return steps
    # Fallback: listing endpoint
    url = f"{APOLLO_BASE_URL}/emailer_steps/search"
    resp = _apollo_request("POST", url, json={"emailer_campaign_id": sequence_id, "per_page": 50})
    if resp and resp.status_code < 400:
        data = resp.json() or {}
        return data.get("emailer_steps") or []
    return []


def validate_sequence(sequence_id: str) -> Dict[str, Any]:
    """Validate an Apollo sequence against prospecting requirements.

    Checks:
        - Sequence exists and is active
        - Has exactly SEQUENCE_EMAIL_STEPS (3) email steps
        - Each post-first step has wait_time ≈ SEQUENCE_STEP_DELAY_DAYS (5d),
          tolerance ±1 day
        - A default sender mailbox is assigned

    Returns:
        {
          "valid":             bool,
          "issues":            [str],
          "sequence_id":       str,
          "sequence_name":     str | None,
          "sequence_active":   bool,
          "step_count":        int,   # all steps (email + non-email)
          "email_step_count":  int,
          "cadence_ok":        bool,
          "mailbox_assigned":  bool,
        }
    """
    result: Dict[str, Any] = {
        "valid":             False,
        "issues":            [],
        "sequence_id":       sequence_id,
        "sequence_name":     None,
        "sequence_active":   False,
        "step_count":        0,
        "email_step_count":  0,
        "cadence_ok":        False,
        "mailbox_assigned":  False,
    }
    if not sequence_id or str(sequence_id).startswith("DRY_"):
        result["issues"].append("dry_run_or_missing_id")
        return result

    seq = _fetch_sequence(sequence_id)
    if not seq:
        result["issues"].append("sequence_not_found")
        return result

    result["sequence_name"] = seq.get("name")
    result["sequence_active"] = bool(seq.get("active", False))
    if not result["sequence_active"]:
        result["issues"].append("sequence_inactive")

    # Mailbox assignment (Apollo uses several possible field names)
    mb_id = (
        seq.get("default_sender_email_account_id")
        or seq.get("email_account_id")
        or seq.get("sender_email_account_id")
    )
    result["mailbox_assigned"] = bool(mb_id)
    if not mb_id:
        result["issues"].append("no_mailbox_assigned")

    # Steps
    steps = _fetch_sequence_steps(sequence_id)
    result["step_count"] = len(steps)
    email_steps = [
        s for s in steps
        if (s.get("type") or s.get("step_type") or "").lower() in ("auto_email", "manual_email", "email")
    ]
    email_steps.sort(key=lambda s: int(s.get("position") or 0))
    result["email_step_count"] = len(email_steps)

    if result["email_step_count"] != SEQUENCE_EMAIL_STEPS:
        result["issues"].append(
            f"wrong_email_step_count (have {result['email_step_count']}, need {SEQUENCE_EMAIL_STEPS})"
        )

    # Cadence: step 1 fires immediately, subsequent steps wait 5 days.
    expected_delay = SEQUENCE_STEP_DELAY_DAYS * 24 * 60 * 60
    tolerance = 24 * 60 * 60  # ±1 day
    cadence_ok = True
    if result["email_step_count"] >= SEQUENCE_EMAIL_STEPS:
        for idx, s in enumerate(email_steps):
            wait = int(s.get("wait_time") or 0)
            if idx == 0:
                if wait > tolerance:
                    cadence_ok = False
                    result["issues"].append(f"step_1_unexpected_delay ({wait}s)")
            else:
                if abs(wait - expected_delay) > tolerance:
                    cadence_ok = False
                    result["issues"].append(
                        f"step_{idx + 1}_cadence_off (have {wait}s, expected {expected_delay}s)"
                    )
    else:
        cadence_ok = False
    result["cadence_ok"] = cadence_ok

    result["valid"] = (
        result["sequence_active"]
        and result["email_step_count"] == SEQUENCE_EMAIL_STEPS
        and result["cadence_ok"]
        and result["mailbox_assigned"]
    )
    return result


def repair_sequence(
    sequence_id: str,
    industry: str,
    role: str,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Repair a sequence that failed validation.

    Auto-repair scope:
        - Missing email steps → append templates via `_append_sequence_steps`.

    Surfaced but NOT auto-fixed (to avoid destroying operator edits):
        - Inactive sequence → operator must activate in Apollo UI.
        - No mailbox assigned → operator assigns in Apollo UI.
        - Cadence off → would require step delete + recreate; surfaced for review.

    Returns:
        {
          "sequence_id":     str,
          "steps_added":     int,
          "actions_taken":   [str],
          "requires_manual": [str],
          "validation_before": dict,
          "validation_after":  dict | None,  # None if dry_run
        }
    """
    result: Dict[str, Any] = {
        "sequence_id":        sequence_id,
        "steps_added":        0,
        "actions_taken":      [],
        "requires_manual":    [],
        "validation_before":  {},
        "validation_after":   None,
    }

    before = validate_sequence(sequence_id)
    result["validation_before"] = before

    if "sequence_not_found" in before.get("issues", []):
        result["requires_manual"].append("sequence_does_not_exist_create_via_map_sequence")
        return result

    if not before["sequence_active"]:
        result["requires_manual"].append("activate_sequence_in_apollo_ui")
    if not before["mailbox_assigned"]:
        result["requires_manual"].append("assign_default_mailbox_in_apollo_ui")

    # Auto-repair: append missing email steps
    if before["email_step_count"] < SEQUENCE_EMAIL_STEPS:
        missing = SEQUENCE_EMAIL_STEPS - before["email_step_count"]
        if dry_run:
            result["actions_taken"].append(f"[dry-run] would_add_{missing}_email_steps")
        else:
            added = _append_sequence_steps(sequence_id, industry, role)
            result["steps_added"] = added
            result["actions_taken"].append(f"added_{added}_email_steps")

    # Cadence drift surfaced for manual review when step count is already correct
    if (
        before["email_step_count"] >= SEQUENCE_EMAIL_STEPS
        and not before["cadence_ok"]
    ):
        result["requires_manual"].append("fix_step_cadence_in_apollo_ui")

    if not dry_run and result["steps_added"] > 0:
        result["validation_after"] = validate_sequence(sequence_id)

    return result


def verify_enrollment(contact_id: str, sequence_id: str) -> Dict[str, Any]:
    """Confirm a contact is actively enrolled in a sequence.

    Apollo exposes enrollment state on the Contact record under
    `contact_emailer_campaigns` (or `emailer_campaigns` on older plans).

    Returns:
        {
          "enrolled":      bool,
          "status":        str,    # "active" | "completed" | "paused" | ...
          "enrollment_id": str | None,
          "sequence_id":   str,
          "contact_id":    str,
        }
    """
    result: Dict[str, Any] = {
        "enrolled":      False,
        "status":        "unknown",
        "enrollment_id": None,
        "sequence_id":   sequence_id,
        "contact_id":    contact_id,
    }
    if not contact_id or not sequence_id:
        return result

    url = f"{APOLLO_BASE_URL}/contacts/{contact_id}"
    resp = _apollo_request("GET", url)
    if not resp or resp.status_code >= 400:
        return result

    data = resp.json() or {}
    contact = data.get("contact") or data
    if not isinstance(contact, dict):
        return result

    enrollments = (
        contact.get("contact_emailer_campaigns")
        or contact.get("emailer_campaigns")
        or []
    )
    for enr in enrollments:
        enr_seq_id = enr.get("emailer_campaign_id") or enr.get("campaign_id")
        if enr_seq_id == sequence_id:
            status = str(enr.get("status") or enr.get("state") or "active").lower()
            result["enrolled"] = status in ("active", "in_progress", "scheduled", "sending", "ongoing")
            result["status"] = status
            result["enrollment_id"] = enr.get("id")
            return result
    return result


def map_sequence(
    industry: str,
    role: str,
    registry: Optional[Dict[str, str]] = None,
    dry_run: bool = False,
    mailbox_apollo_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolve (industry, role) -> Apollo sequence_id, creating if missing.

    Returns:
        {
          "sequence_name":   str,
          "sequence_id":     str,            # "DRY_*" if dry_run and not found
          "templates":       list[step dicts],  # 3 steps
          "created":         bool,
          "steps_created":   int,             # 0 if sequence already existed
          "mailbox_apollo_id": str | None,
        }
    """
    name = sequence_name(industry, role)
    templates = get_email_templates(industry, role)

    own_registry = registry is None
    if own_registry:
        registry = _load_registry()

    # Fast path: cached
    if name in registry:
        return {
            "sequence_name":      name,
            "sequence_id":        registry[name],
            "templates":          templates,
            "created":            False,
            "steps_created":      0,
            "mailbox_apollo_id":  mailbox_apollo_id,
        }

    if dry_run:
        dry_id = f"DRY_{name}"
        registry[name] = dry_id
        if own_registry:
            _save_registry(registry)
        logger.info(f"[SeqMap] [dry-run] Would ensure sequence '{name}' → {dry_id}")
        return {
            "sequence_name":      name,
            "sequence_id":        dry_id,
            "templates":          templates,
            "created":            True,
            "steps_created":      len(templates),
            "mailbox_apollo_id":  mailbox_apollo_id,
        }

    # Live: search Apollo first (case: created manually), then create shell.
    existing = _search_existing_sequence(name)
    if existing:
        registry[name] = existing
        if own_registry:
            _save_registry(registry)
        logger.info(f"[SeqMap] Found existing sequence '{name}' → {existing}")
        return {
            "sequence_name":      name,
            "sequence_id":        existing,
            "templates":          templates,
            "created":            False,
            "steps_created":      0,
            "mailbox_apollo_id":  mailbox_apollo_id,
        }

    sid = _create_sequence_shell(name, mailbox_apollo_id)
    if not sid:
        logger.error(f"[SeqMap] Failed to create sequence '{name}'")
        return {
            "sequence_name":      name,
            "sequence_id":        "",
            "templates":          templates,
            "created":            False,
            "steps_created":      0,
            "mailbox_apollo_id":  mailbox_apollo_id,
            "error":              "create_sequence_failed",
        }

    steps_created = _append_sequence_steps(sid, industry, role)
    registry[name] = sid
    if own_registry:
        _save_registry(registry)
    return {
        "sequence_name":      name,
        "sequence_id":        sid,
        "templates":          templates,
        "created":            True,
        "steps_created":      steps_created,
        "mailbox_apollo_id":  mailbox_apollo_id,
    }


# ─── Bulk-ensure ─────────────────────────────────────────────────────────────


def ensure_all_segment_sequences(
    segments: List[Dict[str, str]],
    dry_run: bool = False,
) -> Dict[str, Dict[str, Any]]:
    """Guarantee every segment has a sequence. Returns { segment_key: seq_info }.

    Rotates mailbox assignment across segments so load is distributed.
    """
    registry = _load_registry()
    out: Dict[str, Dict[str, Any]] = {}
    for seg in segments:
        industry = seg["industry"]
        role = seg["role"]
        skey = seg.get("segment") or f"KSA_{industry}_{role}"
        mb = get_next_mailbox() if not dry_run else {"apollo_id": None, "email": "dry@run"}
        info = map_sequence(
            industry, role,
            registry=registry,
            dry_run=dry_run,
            mailbox_apollo_id=mb.get("apollo_id"),
        )
        info["mailbox"] = mb
        out[skey] = info
    _save_registry(registry)
    return out


# ─── CLI self-test ───────────────────────────────────────────────────────────


def _self_test():
    import json as _json
    print("Sample template preview (Construction × Finance):")
    for t in get_email_templates(INDUSTRY_CONSTRUCTION, ROLE_FINANCE):
        print(f"\n--- Step {t['step']} (delay: {t['delay_days']}d) ---")
        print(f"Subject: {t['subject']}")
        print(t["body"])
    print("\nNext 3 mailboxes (round-robin):")
    for _ in range(3):
        print(" ", get_next_mailbox())


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    _self_test()
