#!/usr/bin/env python3
"""
Unified Decision Engine v2.1 — Core Logic Only

Pure functions, no I/O. All I/O handled by unified_decision_engine.py wrapper.

Design principles:
- Deterministic: same inputs → same outputs
- No parallel execution (ONE action per contact)
- No signal loss (all inputs consumed)
- Highest priority wins (CALL > WHATSAPP > LINKEDIN > EMAIL_SEQUENCE)
- Production safety: dedup, state persistence, kill switch ready
"""

from dataclasses import dataclass, asdict
from typing import List, Tuple, Optional
import json
import os
from datetime import datetime, timezone, timedelta

# Import shared constants (loaded by wrapper via sys.path)
try:
    from core.constants import *
except ImportError:
    # Fallback for direct execution
    import sys
    import os as _os
    sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
    from core.constants import *


@dataclass
class DecisionTrace:
    """Full decision audit trail for every contact."""
    timestamp: str
    contact_id: str
    contact_name: str
    company_name: str

    # Input state
    state: str
    open_intent_tier: str
    lead_score: int
    cps: int
    cps_tier: str
    action_ready: bool
    channel_preference: str

    # Decision path
    rules_evaluated: List[Tuple[str, bool, str]]
    winning_rule: str
    action: str
    sla_hours: int
    priority: str
    reason: str

    # Execution result
    executed: bool
    error: Optional[str]

    # v2.1 additions
    escalation_type: str = ""           # CRITICAL | SOFT | ""
    dedup_check_passed: bool = True
    state_persisted: bool = False
    mode: str = ""                       # shadow | calls-only | execute


# ─── Contact State Machine ────────────────────────────────────────

def get_contact_state(contact: dict, company: dict) -> str:
    """
    State machine: first match wins (priority order).
    States: NEW → IN_SEQUENCE → ENGAGED → HOT → IN_CONVERSATION → MEETING_BOOKED
    """
    # 1. MEETING_BOOKED (terminal state)
    if contact.get("meeting_booked") or company.get("stage") == "Customer":
        return CONTACT_STATE_MEETING_BOOKED

    # 2. IN_CONVERSATION (replied recently, within 7 days)
    if contact.get("replied"):
        last_reply = contact.get("last_replied_at")
        if last_reply:
            try:
                from datetime import datetime
                from zoneinfo import ZoneInfo
                # Handle both string and datetime inputs
                if isinstance(last_reply, str):
                    last_dt = datetime.fromisoformat(last_reply.replace("Z", "+00:00"))
                else:
                    last_dt = last_reply
                hours_ago = (datetime.now(timezone.utc) - last_dt).total_seconds() / 3600
                if hours_ago <= 168:  # 7 days
                    return CONTACT_STATE_IN_CONVERSATION
            except (ValueError, TypeError):
                pass
        return CONTACT_STATE_ENGAGED  # Old reply = engaged, not in conversation

    # 3. HOT (Lead Score >= 80)
    if contact.get("lead_score", 0) >= 80:
        return CONTACT_STATE_HOT

    # 4. IN_SEQUENCE
    out_status = contact.get("outreach_status", "")
    if out_status == "In Sequence" or contact.get("in_sequence"):
        return CONTACT_STATE_IN_SEQUENCE

    # 5. ENGAGED (any engagement signal)
    open_intent = contact.get("open_intent_tier", "L0")
    if (contact.get("email_open_count", 0) > 0 or
        contact.get("click_signal") or
        open_intent in ["L2", "L3", "L4"]):
        return CONTACT_STATE_ENGAGED

    # 6. NEW (default)
    return CONTACT_STATE_NEW


def hours_ago(timestamp_str) -> float:
    """Calculate hours since timestamp. Returns 9999 if unparseable."""
    try:
        if isinstance(timestamp_str, str):
            dt = datetime.fromisoformat(timestamp_str.replace("Z", "+00:00"))
        else:
            dt = timestamp_str
        return (datetime.now(timezone.utc) - dt).total_seconds() / 3600
    except (ValueError, TypeError):
        return 9999.0


# ─── Duplicate Action Prevention ──────────────────────────────────

def check_dedup(contact: dict, action: str) -> Tuple[bool, str]:
    """
    Return (True, "") if action is allowed (no same action within 24h).
    Return (False, reason) if blocked by dedup.
    """
    last_action = contact.get("last_action")
    last_action_at = contact.get("last_action_at")

    if not last_action or not last_action_at:
        return True, ""  # No previous action

    if last_action != action:
        return True, ""  # Different action is OK

    # Same action — check time window
    hrs = hours_ago(last_action_at)
    if hrs < ACTION_DEDUP_HOURS:
        return False, f"Dedup: {action} taken {hrs:.1f}h ago (< {ACTION_DEDUP_HOURS}h)"

    return True, ""


def format_action_log(action: str, trace: DecisionTrace) -> str:
    """Format action string for Last Action field."""
    return f"{action} | {trace.reason} | {trace.timestamp[:19]}"


# ─── Escalation Trigger Detection (v2.1 split) ─────────────────

def is_escalation_trigger(contact: dict, company: dict) -> Tuple[bool, str, str]:
    """
    Return (is_escalation, escalation_type, reason).
    escalation_type: CRITICAL (real escalation) | SOFT (convert to CALL) | ""
    """

    # ── CRITICAL escalation (real escalation, 15min SLA) ──

    # Trigger 1: Meeting requested
    if contact.get("meeting_requested") or \
       "meeting" in str(contact.get("last_reply_body", "")).lower():
        return True, ESCALATION_CRITICAL, "Meeting requested explicitly"

    # Trigger 2: Pricing request
    if contact.get("pricing_request") or \
       "price" in str(contact.get("last_reply_body", "")).lower():
        return True, ESCALATION_CRITICAL, "Pricing request - buying signal"

    # Trigger 3: Buying signal
    if contact.get("buying_signal") or contact.get("intent") == "buying_signal":
        return True, ESCALATION_CRITICAL, "Buying signal detected"

    # Trigger 4: HOT + replied
    if contact.get("lead_score", 0) >= 80 and contact.get("replied"):
        return True, ESCALATION_CRITICAL, "HOT lead replied - immediate attention"

    # Trigger 5: CPS P1 + replied
    if company.get("priority_tier") == "P1" and contact.get("replied"):
        return True, ESCALATION_CRITICAL, "CPS P1 company contact replied"

    # ── SOFT escalation (convert to CALL, not real escalation) ──

    # Trigger 6: Internal forward detected
    if contact.get("internal_forward_detected"):
        return True, ESCALATION_SOFT, "Internal forward detected - high priority CALL"

    # Trigger 7: Multi-open + click
    if contact.get("multi_open_triggered") and contact.get("click_signal"):
        return True, ESCALATION_SOFT, "Multi-open + click - treat as CALL"

    # Trigger 8: Recent reply (<24h) - not HOT, just responsive
    if contact.get("replied"):
        last_reply = contact.get("last_replied_at")
        if last_reply and hours_ago(last_reply) <= 24:
            return True, ESCALATION_SOFT, "Recent reply (<24h) - priority CALL"

    return False, "", ""


# ─── CPS Dynamic SLA and Priority ──────────────────────────────

def get_cps_dynamic_sla(cps_score: int, cps_tier: str) -> Tuple[int, str]:
    """Higher CPS = tighter SLA and higher priority."""
    if cps_tier == "P1":
        if cps_score >= 90:
            return 12, "Critical"
        elif cps_score >= 75:
            return 18, "Critical"
        else:
            return 24, "Critical"
    elif cps_tier == "P2":
        if cps_score >= 75:
            return 36, "High"
        elif cps_score >= 60:
            return 48, "High"
        else:
            return 72, "Normal"
    else:
        return 168, "Normal"


def get_cps_priority_boost(cps_score: int, base_priority: str) -> str:
    """Boost priority if CPS is high relative to tier threshold."""
    if cps_score >= 90:
        return "Critical"
    elif cps_score >= 80:
        if base_priority == "Normal":
            return "High"
    return base_priority


# ─── CPS >= 85 Forces CALL (unless IN_CONVERSATION) ────────────

def check_cps_forced_call(contact: dict, company: dict, state: str) -> Tuple[bool, dict]:
    """
    CPS >= 85 forces CALL unless IN_CONVERSATION.
    Returns (is_forced, detail_dict) where detail_dict has action/sla_hours/priority/reason.
    """
    cps = company.get("company_priority_score", 0)
    cps_tier = company.get("priority_tier", "P3")

    if cps >= 85 and state != CONTACT_STATE_IN_CONVERSATION:
        sla, priority = get_cps_dynamic_sla(cps, cps_tier)
        priority = get_cps_priority_boost(cps, priority)
        return True, {
            "action": "CALL",
            "sla_hours": sla,
            "priority": priority,
            "reason": f"CPS={cps} >= 85 forces CALL (state={state})"
        }

    return False, {}


# ─── Channel vs CALL Priority Matrix ─────────────────────────────

def resolve_channel_vs_call(contact: dict, company: dict, state: str) -> Tuple[str, str]:
    """
    Channel preference vs CALL priority matrix.
    Returns (channel, reason).
    """
    channel_pref = company.get("preferred_channel") or contact.get("preferred_channel")
    cps_tier = company.get("priority_tier", "P3")
    ai_action = company.get("ai_action_type", "None")

    # Rule 1: IN_CONVERSATION → use last reply channel
    if state == CONTACT_STATE_IN_CONVERSATION:
        last_channel = contact.get("last_response_channel", "Email")
        if last_channel == "WhatsApp":
            return "WHATSAPP", f"IN_CONVERSATION: last reply via {last_channel}"
        elif last_channel == "LinkedIn":
            return "LINKEDIN", f"IN_CONVERSATION: last reply via {last_channel}"
        else:
            return "CALL", f"IN_CONVERSATION: voice follow-up"

    # Rule 2: HOT + P1 → CALL always wins
    if contact.get("lead_score", 0) >= 80 and cps_tier == "P1":
        return "CALL", "HOT+P1: CALL overrides channel preference"

    # Rule 3: CPS P1 + ai_action = "Call" → CALL
    if cps_tier == "P1" and ai_action == "Call":
        return "CALL", f"CPS P1 + AI Action = Call"

    # Rule 4: Respect channel preference for non-urgent
    if channel_pref == "WhatsApp":
        return "WHATSAPP", f"Channel preference: WhatsApp"
    elif channel_pref == "LinkedIn":
        return "LINKEDIN", f"Channel preference: LinkedIn"
    elif channel_pref == "Call" or channel_pref == "Phone":
        return "CALL", f"Channel preference: Call/Phone"

    # Rule 5: Default → CALL (most personal)
    return "CALL", "Default: CALL (most personal channel)"


# ─── Action Check Functions ─────────────────────────────────────

def check_call_priority(contact: dict, company: dict, state: str) -> Tuple[bool, dict]:
    """Check if CALL is the winning action."""
    cps = company.get("company_priority_score", 0)
    cps_tier = company.get("priority_tier", "P3")
    ai_action = company.get("ai_action_type", "None")

    if cps_tier == "P1" and ai_action == "Call":
        sla, priority = get_cps_dynamic_sla(cps, cps_tier)
        priority = get_cps_priority_boost(cps, priority)
        return True, {
            "action": "CALL",
            "sla_hours": sla,
            "priority": priority,
            "reason": f"CPS P1 (score={cps}) + AI Action = Call, dynamic SLA={sla}h"
        }

    if cps >= 85 and state != CONTACT_STATE_IN_CONVERSATION:
        return check_cps_forced_call(contact, company, state)

    return False, {}


def check_whatsapp(contact: dict, company: dict, state: str) -> Tuple[bool, dict]:
    """Check if WHATSAPP is the winning action."""
    channel_pref = company.get("preferred_channel") or contact.get("preferred_channel")
    action_ready = contact.get("action_ready", False)
    lead_score = contact.get("lead_score", 0)

    if channel_pref == "WhatsApp" and action_ready and lead_score >= 50:
        return True, {
            "action": "WHATSAPP",
            "sla_hours": 24,
            "priority": "High",
            "reason": f"WhatsApp preferred, AR={action_ready}, LS={lead_score}"
        }
    return False, {}


def check_linkedin(contact: dict, company: dict, state: str) -> Tuple[bool, dict]:
    """Check if LINKEDIN is the winning action."""
    channel_pref = company.get("preferred_channel") or contact.get("preferred_channel")
    action_ready = contact.get("action_ready", False)
    lead_score = contact.get("lead_score", 0)

    if channel_pref == "LinkedIn" and action_ready and lead_score >= 50:
        return True, {
            "action": "LINKEDIN",
            "sla_hours": 24,
            "priority": "High",
            "reason": f"LinkedIn preferred, AR={action_ready}, LS={lead_score}"
        }
    return False, {}


def check_email_sequence(contact: dict, company: dict, state: str) -> Tuple[bool, dict]:
    """Check if EMAIL_SEQUENCE is the winning action. NEW + ENGAGED states (v2.1)."""
    if state in [CONTACT_STATE_NEW, CONTACT_STATE_ENGAGED] and \
       contact.get("action_ready") and contact.get("lead_score", 0) >= 50:

        if not contact.get("in_sequence") and not contact.get("do_not_call"):
            out_status = contact.get("outreach_status", "")
            if out_status not in ["In Sequence", "Do Not Contact", "Bounced", "Bad Data"]:
                lead_score = contact.get("lead_score", 0)
                sla = 24 if lead_score >= 80 else 48
                # ENGAGED contacts get shorter SLA
                if state == CONTACT_STATE_ENGAGED:
                    sla = min(sla, 24)
                priority = "Critical" if lead_score >= 80 else "High"
                return True, {
                    "action": "EMAIL_SEQUENCE",
                    "sla_hours": sla,
                    "priority": priority,
                    "reason": f"AR={contact.get('action_ready')}, LS={lead_score}, state={state}"
                }
    return False, {}


# ─── Main Decision Function ──────────────────────────────────────

def decide_action(contact: dict, company: dict, mode: str = DECISION_MODE_SHADOW) -> DecisionTrace:
    """
    Unified decision engine v2.1

    Input: contact dict, company dict, mode
    Output: DecisionTrace with full decision path

    Modes: shadow | calls-only | execute | kill-switch
    """

    # Kill switch check
    if os.getenv(KILL_SWITCH_ENV_VAR) == "true":
        trace = DecisionTrace(
            timestamp=datetime.now(timezone.utc).isoformat(),
            contact_id=contact.get("id", ""),
            contact_name=contact.get("name", ""),
            company_name=company.get("name", ""),
            state="",
            open_intent_tier=contact.get("open_intent_tier", "L0"),
            lead_score=contact.get("lead_score", 0),
            cps=company.get("company_priority_score", 0),
            cps_tier=company.get("priority_tier", "P3"),
            action_ready=contact.get("action_ready", False),
            channel_preference=company.get("preferred_channel") or contact.get("preferred_channel", "None"),
            rules_evaluated=[],
            winning_rule="",
            action="NO_ACTION",
            sla_hours=0,
            priority="Normal",
            reason="Kill switch enabled",
            executed=False,
            error=None,
            escalation_type="",
            dedup_check_passed=True,
            state_persisted=False,
            mode=mode
        )
        return trace

    # Build trace
    state = get_contact_state(contact, company)
    trace = DecisionTrace(
        timestamp=datetime.now(timezone.utc).isoformat(),
        contact_id=contact.get("id", ""),
        contact_name=contact.get("name", ""),
        company_name=company.get("name", ""),
        state=state,
        open_intent_tier=contact.get("open_intent_tier", "L0"),
        lead_score=contact.get("lead_score", 0),
        cps=company.get("company_priority_score", 0),
        cps_tier=company.get("priority_tier", "P3"),
        action_ready=contact.get("action_ready", False),
        channel_preference=company.get("preferred_channel") or contact.get("preferred_channel", "None"),
        rules_evaluated=[],
        winning_rule="",
        action="NO_ACTION",
        sla_hours=0,
        priority="Normal",
        reason="",
        executed=False,
        error=None,
        escalation_type="",
        dedup_check_passed=True,
        state_persisted=False,
        mode=mode
    )

    # State-based action constraints
    if state == CONTACT_STATE_MEETING_BOOKED:
        trace.reason = "Meeting already booked - move to opportunity"
        return log_and_return(trace)

    # Priority 1: ESCALATION (CRITICAL only — SOFT is handled as CALL)
    if state in [CONTACT_STATE_IN_CONVERSATION, CONTACT_STATE_HOT, CONTACT_STATE_ENGAGED]:
        is_esc, esc_type, esc_reason = is_escalation_trigger(contact, company)
        trace.rules_evaluated.append(("escalation_check", is_esc, f"type={esc_type}, {esc_reason}"))

        if is_esc and esc_type == ESCALATION_CRITICAL:
            trace.winning_rule = "escalation_critical"
            trace.action = "ESCALATION"
            trace.sla_hours = 0.25  # 15 minutes
            trace.priority = "Critical"
            trace.escalation_type = ESCALATION_CRITICAL
            trace.reason = f"CRITICAL Escalation: {esc_reason}"
            return apply_dedup_and_return(trace, contact)

        # SOFT escalation → fall through to CALL logic
        if is_esc and esc_type == ESCALATION_SOFT:
            trace.rules_evaluated.append(("escalation_soft", True, f"Converting to CALL: {esc_reason}"))

    # Priority 1.5: CPS >= 85 forces CALL (unless IN_CONVERSATION)
    if state != CONTACT_STATE_IN_CONVERSATION:
        cps_forced, cps_detail = check_cps_forced_call(contact, company, state)
        trace.rules_evaluated.append(("cps_forced_call", cps_forced, cps_detail.get("reason", "")))

        if cps_forced:
            trace.winning_rule = "cps_forced_call"
            trace.action = cps_detail["action"]
            trace.sla_hours = cps_detail["sla_hours"]
            trace.priority = cps_detail["priority"]
            trace.reason = cps_detail["reason"]
            return apply_dedup_and_return(trace, contact)

    # Priority 2: CALL
    if state in [CONTACT_STATE_HOT, CONTACT_STATE_IN_CONVERSATION, CONTACT_STATE_NEW, CONTACT_STATE_IN_SEQUENCE]:
        channel, call_reason = resolve_channel_vs_call(contact, company, state)

        if channel == "CALL":
            # Check for SOFT escalation override
            soft_reason = ""
            for r in trace.rules_evaluated:
                if r[0] == "escalation_soft" and r[1]:
                    soft_reason = [x[2] for x in trace.rules_evaluated if x[0] == "escalation_soft"][0]

            if soft_reason:
                call_reason = f"SOFT Escalation → {soft_reason}"

            trace.rules_evaluated.append(("call_check", True, call_reason))
            trace.winning_rule = "call"
            trace.action = "CALL"
            cps = company.get("company_priority_score", 0)
            cps_tier = company.get("priority_tier", "P3")
            trace.sla_hours, trace.priority = get_cps_dynamic_sla(cps, cps_tier)
            trace.priority = get_cps_priority_boost(cps, trace.priority)
            trace.reason = call_reason
            return apply_dedup_and_return(trace, contact)
        else:
            trace.rules_evaluated.append(("call_check", False, f"CALL not selected: {call_reason}"))

    # Priority 3: WHATSAPP
    whatsapp_ok, whatsapp_detail = check_whatsapp(contact, company, state)
    trace.rules_evaluated.append(("whatsapp_check", whatsapp_ok, whatsapp_detail.get("reason", "")))

    if whatsapp_ok:
        trace.winning_rule = "whatsapp"
        trace.action = whatsapp_detail["action"]
        trace.sla_hours = whatsapp_detail["sla_hours"]
        trace.priority = whatsapp_detail["priority"]
        trace.reason = whatsapp_detail["reason"]
        return apply_dedup_and_return(trace, contact)

    # Priority 4: LINKEDIN
    linkedin_ok, linkedin_detail = check_linkedin(contact, company, state)
    trace.rules_evaluated.append(("linkedin_check", linkedin_ok, linkedin_detail.get("reason", "")))

    if linkedin_ok:
        trace.winning_rule = "linkedin"
        trace.action = linkedin_detail["action"]
        trace.sla_hours = linkedin_detail["sla_hours"]
        trace.priority = linkedin_detail["priority"]
        trace.reason = linkedin_detail["reason"]
        return apply_dedup_and_return(trace, contact)

    # Priority 5: EMAIL_SEQUENCE (NEW + ENGAGED states, v2.1)
    email_ok, email_detail = check_email_sequence(contact, company, state)
    trace.rules_evaluated.append(("email_sequence_check", email_ok, email_detail.get("reason", "")))

    if email_ok:
        trace.winning_rule = "email_sequence"
        trace.action = email_detail["action"]
        trace.sla_hours = email_detail["sla_hours"]
        trace.priority = email_detail["priority"]
        trace.reason = email_detail["reason"]
        return apply_dedup_and_return(trace, contact)

    # Priority 6: NO_ACTION
    trace.reason = f"No rules matched. State={state}, AR={contact.get('action_ready')}, LS={contact.get('lead_score')}"
    return log_and_return(trace)


# ─── Logging and Persistence Helpers ──────────────────────────

def log_and_return(trace: DecisionTrace) -> DecisionTrace:
    """Write trace to JSONL log."""
    log_path = "data/logs/decision_trace.jsonl"
    try:
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(trace), ensure_ascii=False) + "\n")
    except Exception as e:
        trace.error = f"Log write failed: {e}"
    return trace


def apply_dedup_and_return(trace: DecisionTrace, contact: dict) -> DecisionTrace:
    """Check dedup before allowing action, then log."""
    passed, reason = check_dedup(contact, trace.action)
    trace.dedup_check_passed = passed

    if not passed:
        trace.winning_rule = "dedup_blocked"
        trace.action = "NO_ACTION"
        trace.reason = reason
        trace.sla_hours = 0
        trace.priority = "Normal"

    return log_and_return(trace)


# ─── Notion Persistence (called from wrapper) ──────────────────

def persist_contact_state(contact_id: str, state: str, notion_token: str) -> bool:
    """
    Write Contact State to Notion.
    Returns True on success, False on failure.
    """
    try:
        import requests
        url = f"https://api.notion.com/v1/pages/{contact_id}"
        headers = {
            "Authorization": f"Bearer {notion_token}",
            "Notion-Version": "2022-06-28",
            "Content-Type": "application/json"
        }
        payload = {
            "properties": {
                FIELD_CONTACT_STATE: {"select": {"name": state}}
            }
        }
        resp = requests.patch(url, headers=headers, json=payload, timeout=10)
        return resp.status_code == 200
    except Exception as e:
        print(f"persist_contact_state failed: {e}")
        return False


def persist_last_action(contact_id: str, action: str, trace: DecisionTrace, notion_token: str) -> bool:
    """
    Write Last Action + Last Action At to Notion.
    Returns True on success, False on failure.
    """
    try:
        import requests
        url = f"https://api.notion.com/v1/pages/{contact_id}"
        headers = {
            "Authorization": f"Bearer {notion_token}",
            "Notion-Version": "2022-06-28",
            "Content-Type": "application/json"
        }
        action_log = format_action_log(action, trace)
        payload = {
            "properties": {
                FIELD_LAST_ACTION: {"rich_text": [{"text": {"content": action_log[:2000]}}]},
                FIELD_LAST_ACTION_AT: {"date": {"start": trace.timestamp}}
            }
        }
        resp = requests.patch(url, headers=headers, json=payload, timeout=10)
        return resp.status_code == 200
    except Exception as e:
        print(f"persist_last_action failed: {e}")
        return False


# ─── Execute Action (called from wrapper based on mode) ─────────

def execute_action(contact: dict, company: dict, trace: DecisionTrace, notion_token: str) -> Tuple[bool, str]:
    """
    Execute the decided action.
    Returns (success, error_message).

    NOTE: This is a stub. Real implementation delegates to:
    - auto_tasks.py for CALL/WHATSAPP/LINKEDIN task creation
    - auto_sequence.py for EMAIL_SEQUENCE enrollment
    - escalation engine for ESCALATION
    """
    action = trace.action

    if action == "NO_ACTION":
        return True, "No action needed"

    if action == "ESCALATION":
        # Delegate to escalation engine
        return True, "Escalation: would call escalation_engine"

    if action == "CALL":
        # Delegate to auto_tasks.py (Urgent Call task)
        return True, "CALL: would call auto_tasks.create_call_task()"

    if action == "WHATSAPP":
        # Delegate to auto_tasks.py (WhatsApp task)
        return True, "WHATSAPP: would call auto_tasks.create_whatsapp_task()"

    if action == "LINKEDIN":
        # Delegate to auto_tasks.py (LinkedIn task)
        return True, "LINKEDIN: would call auto_tasks.create_linkedin_task()"

    if action == "EMAIL_SEQUENCE":
        # Delegate to auto_sequence.py
        return True, "EMAIL_SEQUENCE: would call auto_sequence.enroll()"

    return False, f"Unknown action: {action}"


if __name__ == "__main__":
    # Quick compile check
    print("Unified Decision Engine v2.1 loaded successfully")
    print(f"Contact states: {CONTACT_STATE_NEW}, {CONTACT_STATE_IN_SEQUENCE}, {CONTACT_STATE_ENGAGED}, "
          f"{CONTACT_STATE_HOT}, {CONTACT_STATE_IN_CONVERSATION}, {CONTACT_STATE_MEETING_BOOKED}")
    print(f"Decision modes: {DECISION_MODE_SHADOW}, {DECISION_MODE_CALLS_ONLY}, "
          f"{DECISION_MODE_EXECUTE}, {DECISION_MODE_KILL_SWITCH}")
