#!/usr/bin/env python3
"""
Escalation Policy (v1.0)

Decides what to do with an active Apollo sequence when a contact escalates
to HOT. Three possible verdicts per sequence:

    STOP   — terminate the sequence cleanly (meeting booked, DNC, etc.)
    PAUSE  — pause pending steps; a human will resume after handling
    KEEP   — do not touch the sequence (e.g. OOF, or no sequence active)

Inputs (all optional except `intent`):
    {
        "contact_id":       str,
        "intent":           "meeting_request"|"pricing_request"|...,
        "tier":             "H1"|"H2"|"H3"|None,
        "in_sequence":      bool,
        "sequence_name":    str | None,
        "last_step_sent_at":str (ISO),     # for safety checks
        "stop_sequence":    bool,          # from intent_classifier.IntentResult
        "pause_sequence":   bool,          # from intent_classifier.IntentResult
    }

Output:
    {
        "contact_id":   ...,
        "verdict":      "stop"|"pause"|"keep",
        "reason":       human-readable text,
        "safety_flags": [ ... ],
    }

No I/O. No Apollo API calls. Caller (escalation_router) is responsible for
issuing the actual Apollo sequence stop/pause actions.

Public API:
    decide_for_contact(payload: dict) -> dict
    decide_batch(payloads: list[dict]) -> list[dict]
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, List

from escalation_config import (
    INTENT_MEETING_REQ,
    INTENT_NEGATIVE,
    INTENT_OBJECTION,
    INTENT_POSITIVE,
    INTENT_OOF,
    INTENT_TO_SEQ_POLICY,
    SEQ_POLICY_KEEP,
    SEQ_POLICY_PAUSE,
    SEQ_POLICY_STOP,
)

# ─── Logging ─────────────────────────────────────────────────────────────────

_LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "escalation_policy.log")
logger = logging.getLogger("escalation_policy")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    fh = logging.FileHandler(_LOG_FILE)
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
    logger.addHandler(fh)


# ─── Core policy ─────────────────────────────────────────────────────────────


def decide_for_contact(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Return a verdict describing what to do with the active sequence."""
    contact_id = payload.get("contact_id")
    intent = (payload.get("intent") or "").lower().strip() or None
    tier = payload.get("tier")
    in_sequence = bool(payload.get("in_sequence", False))

    safety_flags: List[str] = []

    # No sequence running → keep (there's nothing to stop/pause).
    if not in_sequence:
        return _verdict(contact_id, SEQ_POLICY_KEEP,
                        "no active sequence", safety_flags)

    # Hard overrides from intent_classifier (if caller passed them through):
    if payload.get("stop_sequence"):
        return _verdict(contact_id, SEQ_POLICY_STOP,
                        f"intent_classifier flagged stop_sequence (intent={intent})",
                        safety_flags)
    if payload.get("pause_sequence"):
        return _verdict(contact_id, SEQ_POLICY_PAUSE,
                        f"intent_classifier flagged pause_sequence (intent={intent})",
                        safety_flags)

    # Intent → policy lookup.
    if intent and intent in INTENT_TO_SEQ_POLICY:
        verdict = INTENT_TO_SEQ_POLICY[intent]
        return _verdict(contact_id, verdict,
                        f"policy by intent: {intent} → {verdict}",
                        safety_flags)

    # No intent, just tier-based escalation — policy is:
    # H1: pause sequence (human is about to take over)
    # H2: pause sequence (human handles within 1h)
    # H3: keep (monitored lane, sequence continues)
    if tier in ("H1", "H2"):
        return _verdict(contact_id, SEQ_POLICY_PAUSE,
                        f"tier={tier} — human handling, pause sequence",
                        safety_flags)
    if tier == "H3":
        return _verdict(contact_id, SEQ_POLICY_KEEP,
                        "tier=H3 — keep sequence in monitored lane",
                        safety_flags)

    # Default safety: keep unchanged.
    return _verdict(contact_id, SEQ_POLICY_KEEP,
                    "no matching rule — keep sequence unchanged",
                    safety_flags)


def decide_batch(payloads: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [decide_for_contact(p) for p in payloads]


def _verdict(contact_id: Any, verdict: str, reason: str,
             safety_flags: List[str]) -> Dict[str, Any]:
    return {
        "contact_id":    contact_id,
        "verdict":       verdict,
        "reason":        reason,
        "safety_flags":  list(safety_flags),
    }


# ─── CLI self-test ───────────────────────────────────────────────────────────


def _self_test():
    print("=== Escalation Policy — Self-Test ===\n")
    passed = failed = 0

    cases = [
        # (description, payload, expected_verdict)
        ("Meeting request in sequence",
         {"contact_id": "c1", "intent": INTENT_MEETING_REQ, "tier": "H1", "in_sequence": True},
         SEQ_POLICY_STOP),

        ("Positive reply in sequence",
         {"contact_id": "c2", "intent": INTENT_POSITIVE, "tier": "H2", "in_sequence": True},
         SEQ_POLICY_STOP),

        ("Objection in sequence → pause",
         {"contact_id": "c3", "intent": INTENT_OBJECTION, "tier": "H3", "in_sequence": True},
         SEQ_POLICY_PAUSE),

        ("Negative reply → stop (DNC chain handles downstream)",
         {"contact_id": "c4", "intent": INTENT_NEGATIVE, "tier": None, "in_sequence": True},
         SEQ_POLICY_STOP),

        ("OOF → keep (they'll be back)",
         {"contact_id": "c5", "intent": INTENT_OOF, "tier": None, "in_sequence": True},
         SEQ_POLICY_KEEP),

        ("H1 without reply (engagement-only) → pause",
         {"contact_id": "c6", "intent": None, "tier": "H1", "in_sequence": True},
         SEQ_POLICY_PAUSE),

        ("H3 engagement-only → keep",
         {"contact_id": "c7", "intent": None, "tier": "H3", "in_sequence": True},
         SEQ_POLICY_KEEP),

        ("No sequence running → keep",
         {"contact_id": "c8", "intent": INTENT_MEETING_REQ, "tier": "H1", "in_sequence": False},
         SEQ_POLICY_KEEP),

        ("stop_sequence flag set by classifier → stop",
         {"contact_id": "c9", "intent": "neutral", "tier": "H2", "in_sequence": True,
          "stop_sequence": True},
         SEQ_POLICY_STOP),

        ("pause_sequence flag set by classifier → pause",
         {"contact_id": "c10", "intent": "neutral", "tier": "H2", "in_sequence": True,
          "pause_sequence": True},
         SEQ_POLICY_PAUSE),
    ]

    for desc, payload, expected in cases:
        result = decide_for_contact(payload)
        actual = result["verdict"]
        status = "PASS" if actual == expected else "FAIL"
        print(f"  [{status}] {desc}")
        print(f"         → {actual} ({result['reason']})")
        if actual == expected:
            passed += 1
        else:
            print(f"         Expected {expected}")
            failed += 1

    # Batch mode sanity
    batch_out = decide_batch([c[1] for c in cases])
    assert len(batch_out) == len(cases), "batch output length mismatch"
    print(f"\n  [PASS] decide_batch returned {len(batch_out)} verdicts\n")
    passed += 1

    print(f"=== {passed} passed, {failed} failed ===")
    return failed == 0


if __name__ == "__main__":
    import sys
    ok = _self_test()
    sys.exit(0 if ok else 1)
