#!/usr/bin/env python3
"""
Escalation Router (v1.0)

Given a detector result (from hot_lead_detector) + a policy verdict (from
escalation_policy) + the contact's available channels, pick exactly one
execution path:

    Path 1 — Priority Task         : Create a Critical Notion task with SLA Due Date
    Path 2 — Manual Outreach        : Queue for WhatsApp / phone / email operator outreach
    Path 3 — Meeting Acceleration   : Create Meeting record, pause sequence, tee up Opportunity

No side effects. The router produces a `RoutedAction` decision object; the
downstream escalation_queue + escalation_engine modules are responsible for
persisting the decision + calling the CRM writers.

Input shape:

    decision = {
        "contact_id":       ...,
        "tier":             "H1"|"H2"|"H3",
        "hot_score":        float,
        "reply_intent":     str | None,
        "policy_verdict":   "stop"|"pause"|"keep",
        "sequence_name":    str | None,
        "contact_channels": {
            "email":      "x@y.com" | None,
            "phone":      "+9665..." | None,
            "whatsapp":   "+9665..." | None,
        },
        "expires_at":       "2026-04-19T14:00:00+00:00",
        "sla_minutes":      int,
        "reasons":          [ ... ],    # from detector
    }

Output:

    {
        "contact_id":    ...,
        "path":          "priority_task"|"manual_outreach"|"meeting_accelerate",
        "path_reason":   "Contact explicitly requested a meeting...",
        "channel":       "whatsapp"|"phone"|"email",
        "sla_due_at":    "2026-04-19T00:15:00+00:00",
        "expires_at":    "...",
        "task_type":     "HOT Call — H1 (15min SLA)"  # if Path 1
        "task_priority": "Critical",
        "sequence_action": "stop"|"pause"|"keep",
        "sequence_name": str | None,
        "tier":          "H1",
        "hot_score":     float,
        "reasons":       [ ... ],
    }

Public API:
    route_contact(decision: dict) -> dict | None
    route_batch(decisions: list[dict]) -> list[dict]
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from escalation_config import (
    ALL_PATHS,
    HOT_SLA_MINUTES,
    HOT_TASK_PRIORITY,
    HOT_TASK_TYPES,
    PATH_MANUAL_OUTREACH,
    PATH_MEETING_ACCELERATE,
    PATH_PRIORITY_TASK,
    PATH_SELECTION_RULES,
    TIER_PREFERRED_CHANNELS,
)

# ─── Logging ─────────────────────────────────────────────────────────────────

_LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "escalation_router.log")
logger = logging.getLogger("escalation_router")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    fh = logging.FileHandler(_LOG_FILE)
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
    logger.addHandler(fh)


# ─── Rule matcher ────────────────────────────────────────────────────────────


def _rule_matches(rule: Dict[str, Any], decision: Dict[str, Any]) -> bool:
    """Top-down match: first rule where every condition matches wins."""
    when = rule.get("when") or {}
    tier = decision.get("tier")
    intent = decision.get("reply_intent")

    if "tier" in when:
        if tier not in set(when["tier"]):
            return False
    if "intent" in when:
        if intent not in set(when["intent"]):
            return False
    return True


def _pick_path(decision: Dict[str, Any]) -> Dict[str, Any]:
    for rule in PATH_SELECTION_RULES:
        if _rule_matches(rule, decision):
            return {"path": rule["path"], "reason": rule["reason"]}
    return {"path": None, "reason": "no matching path rule"}


# ─── Channel resolver ────────────────────────────────────────────────────────


def _pick_channel(tier: str, channels: Dict[str, Any], path: str) -> Optional[str]:
    """Pick the highest-priority channel the contact has available.

    Tier-preferred order gets overridden when the chosen path makes a
    specific channel obligatory (e.g. Meeting Acceleration → email for
    calendar invite).
    """
    if path == PATH_MEETING_ACCELERATE:
        # For meeting booking we always resolve to email (calendar invite).
        return "email" if channels.get("email") else None

    if path == PATH_PRIORITY_TASK:
        # H1 wants highest-touch channel available.
        prefs = TIER_PREFERRED_CHANNELS.get(tier, ["email", "phone", "whatsapp"])
        for ch in prefs:
            if channels.get(ch):
                return ch
        return None

    if path == PATH_MANUAL_OUTREACH:
        # Follow tier preferences strictly.
        prefs = TIER_PREFERRED_CHANNELS.get(tier, ["email"])
        for ch in prefs:
            if channels.get(ch):
                return ch
        return None

    return None


# ─── Core router ─────────────────────────────────────────────────────────────


def route_contact(decision: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Produce a RoutedAction for a detector+policy decision, or None."""
    tier = decision.get("tier")
    if not tier:
        return None

    path_choice = _pick_path(decision)
    path = path_choice["path"]
    if path not in ALL_PATHS:
        logger.warning("[Router] No matching path for contact %s tier=%s intent=%s",
                       decision.get("contact_id"), tier, decision.get("reply_intent"))
        return None

    channels = decision.get("contact_channels") or {}
    channel = _pick_channel(tier, channels, path)
    if not channel:
        # No valid channel — downgrade to manual_outreach with email fallback
        # (operator will handle the data repair).
        logger.warning("[Router] No valid channel for contact %s (tier=%s path=%s); "
                       "downgrading to manual_outreach",
                       decision.get("contact_id"), tier, path)
        path = PATH_MANUAL_OUTREACH
        channel = next((c for c in ("email", "whatsapp", "phone") if channels.get(c)), None)
        if not channel:
            logger.warning("[Router] Contact %s has NO channels — skipping",
                           decision.get("contact_id"))
            return None

    sla_minutes = decision.get("sla_minutes") or HOT_SLA_MINUTES.get(tier, 480)
    sla_due_at = (datetime.now(timezone.utc) + timedelta(minutes=sla_minutes)).isoformat()

    out: Dict[str, Any] = {
        "contact_id":       decision.get("contact_id"),
        "path":             path,
        "path_reason":      path_choice["reason"],
        "channel":          channel,
        "sla_due_at":       sla_due_at,
        "sla_minutes":      sla_minutes,
        "expires_at":       decision.get("expires_at"),
        "sequence_action":  decision.get("policy_verdict", "keep"),
        "sequence_name":    decision.get("sequence_name"),
        "tier":             tier,
        "hot_score":        decision.get("hot_score"),
        "reply_intent":     decision.get("reply_intent"),
        "reasons":          list(decision.get("reasons") or []),
    }

    # Annotate path-specific attributes.
    if path == PATH_PRIORITY_TASK:
        out["task_type"] = HOT_TASK_TYPES.get(tier)
        out["task_priority"] = HOT_TASK_PRIORITY
    elif path == PATH_MEETING_ACCELERATE:
        out["meeting_type"] = "Discovery Call"
        out["action_hint"] = "Send calendar invite + log Meeting + pause sequence"
    elif path == PATH_MANUAL_OUTREACH:
        out["action_hint"] = f"Operator outreach via {channel} within {sla_minutes} min"

    return out


def route_batch(decisions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for d in decisions:
        r = route_contact(d)
        if r:
            out.append(r)
    return out


# ─── CLI self-test ───────────────────────────────────────────────────────────


def _self_test():
    print("=== Escalation Router — Self-Test ===\n")
    passed = failed = 0

    def _assert(name, cond, got=None):
        nonlocal passed, failed
        if cond:
            print(f"  [PASS] {name}")
            passed += 1
        else:
            print(f"  [FAIL] {name} | got={got}")
            failed += 1

    # Case 1 — Meeting request with H1 → Path 3 (Meeting Acceleration), email
    d1 = {
        "contact_id":       "c_001",
        "tier":             "H1",
        "hot_score":        95.0,
        "reply_intent":     "meeting_request",
        "policy_verdict":   "stop",
        "sequence_name":    "seq_ceo_financial_A",
        "contact_channels": {"email": "cfo@bank.com", "phone": "+9665..."},
        "expires_at":       "2026-04-19T02:00:00+00:00",
        "sla_minutes":      15,
        "reasons":          ["meeting_request reply", "c_suite"],
    }
    r1 = route_contact(d1)
    _assert("Meeting request → meeting_accelerate", r1["path"] == PATH_MEETING_ACCELERATE, r1)
    _assert("Meeting Acceleration → email channel", r1["channel"] == "email", r1.get("channel"))

    # Case 2 — H1 with engagement only (no reply) → Path 1, preferred whatsapp
    d2 = {
        "contact_id":       "c_002",
        "tier":             "H1",
        "hot_score":        82.0,
        "reply_intent":     None,
        "policy_verdict":   "pause",
        "sequence_name":    "seq_cfo_financial_B",
        "contact_channels": {"email": "a@b.com", "whatsapp": "+9665..."},
        "sla_minutes":      15,
        "reasons":          ["repeated engagement", "vp seniority"],
    }
    r2 = route_contact(d2)
    _assert("H1 engagement-only → priority_task", r2["path"] == PATH_PRIORITY_TASK, r2)
    _assert("H1 → whatsapp preferred", r2["channel"] == "whatsapp", r2.get("channel"))
    _assert("H1 → Critical priority", r2["task_priority"] == "Critical", r2.get("task_priority"))
    _assert("H1 → task_type set", "H1" in r2["task_type"], r2.get("task_type"))

    # Case 3 — H2 reply intent → Path 2 (unless it's meeting_request, which
    # Rule 1 catches). For pricing_request we expect meeting_accelerate since
    # Rule 1 only fires on meeting_request. Let's verify.
    d3 = {
        "contact_id":       "c_003",
        "tier":             "H2",
        "hot_score":        68.0,
        "reply_intent":     "pricing_request",
        "policy_verdict":   "stop",
        "sequence_name":    "seq",
        "contact_channels": {"email": "x@y.com"},
        "sla_minutes":      60,
        "reasons":          ["pricing_request reply"],
    }
    r3 = route_contact(d3)
    _assert("H2 pricing_request → priority_task (H1/H2 rule fires first)",
            r3["path"] == PATH_PRIORITY_TASK, r3)

    # Case 4 — H3 engagement only → Path 2 (manual outreach)
    d4 = {
        "contact_id":       "c_004",
        "tier":             "H3",
        "hot_score":        45.0,
        "reply_intent":     None,
        "policy_verdict":   "keep",
        "sequence_name":    "seq",
        "contact_channels": {"email": "x@y.com"},
        "sla_minutes":      480,
        "reasons":          ["industry fit"],
    }
    r4 = route_contact(d4)
    _assert("H3 → manual_outreach", r4["path"] == PATH_MANUAL_OUTREACH, r4)
    _assert("H3 → email channel", r4["channel"] == "email", r4.get("channel"))

    # Case 5 — Contact has no channels → None
    d5 = {
        "contact_id":       "c_005",
        "tier":             "H1",
        "hot_score":        90.0,
        "reply_intent":     None,
        "policy_verdict":   "pause",
        "contact_channels": {},
        "sla_minutes":      15,
    }
    r5 = route_contact(d5)
    _assert("No channels → None", r5 is None, r5)

    # Case 6 — No tier → None
    d6 = {
        "contact_id":       "c_006",
        "tier":             None,
        "hot_score":        20.0,
        "contact_channels": {"email": "x@y.com"},
    }
    r6 = route_contact(d6)
    _assert("No tier → None", r6 is None, r6)

    # Case 7 — route_batch filters out Nones
    batch = route_batch([d1, d2, d3, d4, d5, d6])
    _assert("route_batch returns only valid routes", len(batch) == 4, f"got {len(batch)}")

    print(f"\n=== {passed} passed, {failed} failed ===")
    return failed == 0


if __name__ == "__main__":
    import sys
    ok = _self_test()
    sys.exit(0 if ok else 1)
