#!/usr/bin/env python3
"""
Escalation Config (v1.0)

Central configuration for the HOT Lead Escalation Layer.

This module sits ABOVE scripts/prospecting/ and ABOVE scripts/automation/.
It reacts to high-intent signals (replies, opens, job postings, job change)
and routes qualified HOT leads through one of three execution paths within
strict Service-Level-Agreement windows.

                 ┌────────────────────────────┐
 signals ───────►│   hot_lead_detector.py     │── H1 / H2 / H3 / none
                 └────────────────────────────┘
                           │
                           ▼
                 ┌────────────────────────────┐
                 │   escalation_policy.py     │── pause/stop/keep sequence
                 └────────────────────────────┘
                           │
                           ▼
                 ┌────────────────────────────┐
                 │   escalation_router.py     │── Path 1 / 2 / 3
                 └────────────────────────────┘
                           │
                           ▼
                 ┌────────────────────────────┐
                 │   escalation_queue.py      │── queue JSON/CSV for ops
                 └────────────────────────────┘

Single-writer principle:
    - Escalation NEVER writes to the Notion Contacts DB directly.
    - It creates Tasks (Path 1), writes to queue JSON (Path 2), or triggers
      meeting/opportunity acceleration flags (Path 3). All Notion writes
      are delegated to existing CRM writers (auto_tasks, meeting_tracker,
      opportunity_manager) so we keep one writer per field.

All tunables live here. Downstream modules import from this file only.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Set

# ─── Re-exports from prospecting config (single source of truth) ─────────────
# We import rather than redefine so the two modules can never drift.
try:
    from apollo_prospecting_config import (
        HOT_SCORE_H1_MIN,
        HOT_SCORE_H2_MIN,
        HOT_SCORE_H3_MIN,
        HOT_SLA_MINUTES,
        INTENT_BUYING_SIGNAL,
        INTENT_DEMO_REQ,
        INTENT_MEETING_REQ,
        INTENT_NEGATIVE,
        INTENT_OBJECTION,
        INTENT_OOF,
        INTENT_POSITIVE,
        INTENT_PRICING_REQ,
    )
except ImportError:
    # Fallback for when prospecting isn't on sys.path yet (e.g. dev contexts).
    HOT_SCORE_H1_MIN = 80
    HOT_SCORE_H2_MIN = 60
    HOT_SCORE_H3_MIN = 40
    HOT_SLA_MINUTES = {"H1": 15, "H2": 60, "H3": 480}
    INTENT_POSITIVE = "positive"
    INTENT_MEETING_REQ = "meeting_request"
    INTENT_PRICING_REQ = "pricing_request"
    INTENT_DEMO_REQ = "demo_request"
    INTENT_BUYING_SIGNAL = "buying_signal"
    INTENT_OBJECTION = "objection"
    INTENT_NEGATIVE = "negative"
    INTENT_OOF = "out_of_office"


# ─── Tier labels ─────────────────────────────────────────────────────────────

TIER_H1 = "H1"
TIER_H2 = "H2"
TIER_H3 = "H3"
TIER_NONE = None

ALL_TIERS: List[str] = [TIER_H1, TIER_H2, TIER_H3]


# ─── Execution Paths ─────────────────────────────────────────────────────────

PATH_PRIORITY_TASK       = "priority_task"       # Path 1: Notion task, Critical, SLA-bound
PATH_MANUAL_OUTREACH     = "manual_outreach"     # Path 2: WhatsApp/phone/email queue
PATH_MEETING_ACCELERATE  = "meeting_accelerate"  # Path 3: Meeting Booked → Opportunity

ALL_PATHS: List[str] = [
    PATH_PRIORITY_TASK,
    PATH_MANUAL_OUTREACH,
    PATH_MEETING_ACCELERATE,
]


# ─── HOT Lead Scoring Weights ────────────────────────────────────────────────
# The HOT score is computed from five signal buckets and must sum to 1.0.
# This is independent of the lead_score / CPS engines — HOT scoring is
# specifically about **how urgently a human needs to act NOW**.
#
# Reply Intent (40%): direct high-intent reply trumps everything
# Engagement   (25%): recent opens / clicks / forwards
# Seniority    (15%): C-Suite > VP > Director > Manager
# Role Fit     (10%): bought role category (CFO/CEO/SalesOps)
# Firmographic (10%): target industry × company size
#
# See hot_lead_detector.py for the scoring functions.
HOT_SCORING_WEIGHTS: Dict[str, float] = {
    "reply_intent":   0.40,
    "engagement":     0.25,
    "seniority":      0.15,
    "role_fit":       0.10,
    "firmographic":   0.10,
}
assert abs(sum(HOT_SCORING_WEIGHTS.values()) - 1.0) < 1e-6, \
    f"HOT_SCORING_WEIGHTS must sum to 1.0, got {sum(HOT_SCORING_WEIGHTS.values())}"


# ─── Reply Intent Scoring Map ───────────────────────────────────────────────
# Maps intent_classifier output to 0-100 urgency points.
# Note: OOF and NEGATIVE are intentionally excluded — OOF is not a HOT
# trigger (person isn't available), NEGATIVE means the sequence must stop,
# not escalate.
REPLY_INTENT_SCORE: Dict[str, int] = {
    INTENT_MEETING_REQ:   100,  # strongest — they asked for the meeting
    INTENT_PRICING_REQ:    95,
    INTENT_DEMO_REQ:       90,
    INTENT_BUYING_SIGNAL:  75,
    INTENT_POSITIVE:       55,  # soft positive — needs followup
    INTENT_OBJECTION:      35,  # handleable — escalate to a human
}


# ─── Engagement Scoring ──────────────────────────────────────────────────────
# The engagement score rewards recent, repeated, multi-party touch.
ENGAGEMENT_SCORING: Dict[str, int] = {
    "replied":                      100,
    "meeting_booked":               100,
    "internal_forward_detected":     90,
    "repeated_engagement_detected":  80,  # ≥ 3 opens or clicks
    "clicked_link":                  70,
    "opened_multiple":               50,  # email_open_count ≥ 2
    "opened_once":                   25,
    "sent_only":                      0,
}

# Engagement recency decay (hours → multiplier).
# Signals older than 7 days are half-weighted. Older than 30 days = zeroed
# upstream by the detector (they're not HOT anymore, they're archives).
ENGAGEMENT_RECENCY_HOURS_FULL    = 72    # 3 days: full weight
ENGAGEMENT_RECENCY_HOURS_PARTIAL = 168   # 7 days: 0.5x
ENGAGEMENT_RECENCY_HOURS_MAX     = 720   # 30 days: drop


# ─── Seniority Scoring ───────────────────────────────────────────────────────
SENIORITY_SCORE: Dict[str, int] = {
    "c_suite":         100,
    "c-suite":         100,
    "owner":           100,
    "founder":         100,
    "partner":          90,
    "vp":               80,
    "head":             75,
    "director":         70,
    "senior":           55,
    "manager":          50,
    "intern":            0,
    "entry":            10,
}


# ─── Role Fit Scoring ────────────────────────────────────────────────────────
# Seeded from MUHIDE prospecting ROLE_FIT_SCORES (construction/finance/
# operations/procurement/ceo) and extended with broader role aliases we
# expect to see from generic Apollo Contacts data (cfo, head_sales, cto, ...).
try:
    from apollo_prospecting_config import ROLE_FIT_SCORES as _RFS
    ROLE_FIT_SCORE: Dict[str, int] = dict(_RFS)
except ImportError:
    ROLE_FIT_SCORE = {}

# Broader aliases — only ADD, never overwrite ICP values.
_ROLE_ALIASES: Dict[str, int] = {
    "cfo":          100,
    "ceo":           95,
    "head_sales":    85,
    "head_ops":      70,
    "head_risk":     70,
    "cto":           60,
    "coo":           85,
    "vp_sales":      80,
    "vp_finance":    85,
    "director":      55,
    "manager":       40,
}
for _k, _v in _ROLE_ALIASES.items():
    ROLE_FIT_SCORE.setdefault(_k, _v)

# Map common title variants → canonical role key so the detector can normalize
# whatever the upstream signal bundle contains.
ROLE_ALIASES: Dict[str, str] = {
    "chief financial officer": "cfo",
    "vp of finance":           "vp_finance",
    "head of finance":         "finance",
    "chief executive officer": "ceo",
    "chief operating officer": "coo",
    "head of sales":           "head_sales",
    "vp of sales":             "vp_sales",
    "chief technology officer": "cto",
}


# ─── Firmographic Scoring ────────────────────────────────────────────────────
# Seeded from MUHIDE prospecting INDUSTRY_FIT_SCORES and extended with wider
# industry aliases used across Apollo Contacts data.
try:
    from apollo_prospecting_config import INDUSTRY_FIT_SCORES as _IFS
    INDUSTRY_FIT_SCORE: Dict[str, int] = dict(_IFS)
except ImportError:
    INDUSTRY_FIT_SCORE = {}

_INDUSTRY_ALIASES: Dict[str, int] = {
    "financial_services":   95,
    "financial services":   95,
    "banking":              90,
    "fintech":              90,
    "insurance":            85,
    "telecommunications":   70,
    "retail":               40,
    "entertainment":        20,
    "ecommerce":            45,
    "saas":                 55,
    "real_estate":          80,
    "real estate":          80,
}
for _k, _v in _INDUSTRY_ALIASES.items():
    INDUSTRY_FIT_SCORE.setdefault(_k, _v)

COMPANY_SIZE_MULTIPLIER: List[Dict[str, Any]] = [
    {"min": 5000, "mult": 1.00},
    {"min": 1000, "mult": 0.95},
    {"min":  500, "mult": 0.90},
    {"min":  200, "mult": 0.80},
    {"min":   50, "mult": 0.60},
    {"min":    0, "mult": 0.40},
]


# ─── Path Selection Rules ────────────────────────────────────────────────────
# Given (tier, reply_intent, sequence_state) → which Path do we take?
# Rules are evaluated TOP-DOWN. First match wins.
#
# Rule shape:
#   {
#     "when": {
#        "tier":    {"H1", "H2"},           # optional, defaults to any
#        "intent":  {"meeting_request"},    # optional, defaults to any
#        "state":   {"in_sequence"},        # optional: in_sequence/out/paused
#     },
#     "path":   PATH_MEETING_ACCELERATE,
#     "reason": "Human-readable explanation",
#   }
PATH_SELECTION_RULES: List[Dict[str, Any]] = [
    # Meeting requested → always accelerate (creates Meeting + pauses sequence)
    {
        "when":   {"intent": {INTENT_MEETING_REQ}},
        "path":   PATH_MEETING_ACCELERATE,
        "reason": "Contact explicitly requested a meeting — create Meeting + pause sequence",
    },
    # Strong commercial intents (pricing/demo/buying signal) → priority_task,
    # regardless of tier — these deserve formal Notion tracking with SLA.
    {
        "when":   {"intent": {INTENT_PRICING_REQ, INTENT_DEMO_REQ, INTENT_BUYING_SIGNAL}},
        "path":   PATH_PRIORITY_TASK,
        "reason": "Strong commercial intent — create Critical task with SLA",
    },
    # H1 tier (engagement-driven) → priority_task (Call/WhatsApp, 15 min SLA)
    {
        "when":   {"tier": {TIER_H1}},
        "path":   PATH_PRIORITY_TASK,
        "reason": "H1 tier — immediate call required",
    },
    # H2 tier (engagement-driven) → manual outreach queue
    {
        "when":   {"tier": {TIER_H2}},
        "path":   PATH_MANUAL_OUTREACH,
        "reason": "H2 tier — needs a human reply within 1 hour",
    },
    # H3 — monitored lane, manual outreach same-day
    {
        "when":   {"tier": {TIER_H3}},
        "path":   PATH_MANUAL_OUTREACH,
        "reason": "H3 tier — same-day followup",
    },
]


# ─── Sequence Policy (interaction with existing Apollo sequences) ────────────
# When escalation fires, what should happen to any active Apollo sequence?
SEQ_POLICY_STOP   = "stop"    # terminate sequence (hard finish)
SEQ_POLICY_PAUSE  = "pause"   # pause pending steps (resumeable)
SEQ_POLICY_KEEP   = "keep"    # do nothing — keep sending

# Intent → sequence policy. Mirrors prospecting config's INTENT_STOP_SEQUENCE
# and INTENT_PAUSE_SEQUENCE but names the behavior explicitly.
INTENT_TO_SEQ_POLICY: Dict[str, str] = {
    INTENT_MEETING_REQ:     SEQ_POLICY_STOP,   # meeting booked, no more emails
    INTENT_PRICING_REQ:     SEQ_POLICY_STOP,
    INTENT_DEMO_REQ:        SEQ_POLICY_STOP,
    INTENT_POSITIVE:        SEQ_POLICY_STOP,
    INTENT_NEGATIVE:        SEQ_POLICY_STOP,   # DNC chain handles downstream
    INTENT_OBJECTION:       SEQ_POLICY_PAUSE,  # human handles objection, then resume
    INTENT_BUYING_SIGNAL:   SEQ_POLICY_PAUSE,
    INTENT_OOF:             SEQ_POLICY_KEEP,   # try again after return date
}


# ─── Task / Queue Configuration ──────────────────────────────────────────────

# Notion Task Priority level for Path 1 (all HOT escalations are Critical)
HOT_TASK_PRIORITY = "Critical"

# Notion Task Types by tier
HOT_TASK_TYPES: Dict[str, str] = {
    TIER_H1: "HOT Call — H1 (15min SLA)",
    TIER_H2: "HOT Reply — H2 (1hr SLA)",
    TIER_H3: "HOT Follow-up — H3 (same day)",
}

# Preferred channels by tier (resolved against contact availability)
TIER_PREFERRED_CHANNELS: Dict[str, List[str]] = {
    TIER_H1: ["whatsapp", "phone", "email"],
    TIER_H2: ["email", "whatsapp", "phone"],
    TIER_H3: ["email"],
}


# ─── Dedup / Idempotency ─────────────────────────────────────────────────────

# Don't re-escalate the same contact within this window. Prevents double-tasks
# when the same lead fires multiple signals in quick succession.
ESCALATION_DEDUP_HOURS = 24

# Escalations expire if not actioned — they downgrade to regular auto_tasks.
# H1 expires fastest (not actioned in 2h = expired), H3 is patient.
ESCALATION_EXPIRY_HOURS: Dict[str, int] = {
    TIER_H1: 2,
    TIER_H2: 6,
    TIER_H3: 24,
}


# ─── File paths ──────────────────────────────────────────────────────────────

_BASE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
STATS_DIR = os.path.join(_BASE, "data", "stats", "escalation")
LOG_DIR   = os.path.join(_BASE, "data", "logs", "escalation")
QUEUE_DIR = os.path.join(_BASE, "data", "queues", "escalation")

# Escalation event log (append-only JSONL — one line per decision).
ESCALATION_EVENTS_FILE = os.path.join(LOG_DIR, "escalation_events.jsonl")

# Current outbound queues (re-generated per run)
WHATSAPP_QUEUE_FILE = os.path.join(QUEUE_DIR, "whatsapp_queue.json")
PHONE_QUEUE_FILE    = os.path.join(QUEUE_DIR, "phone_queue.json")
EMAIL_QUEUE_FILE    = os.path.join(QUEUE_DIR, "email_queue.json")

# Webhook inbox (append-only JSONL written by webhook_server.py,
# drained by escalation_live.drain_webhook_inbox).
WEBHOOK_INBOX_FILE            = os.path.join(QUEUE_DIR, "webhook_inbox.jsonl")
WEBHOOK_INBOX_PROCESSED_FILE  = os.path.join(QUEUE_DIR, "webhook_inbox_processed.jsonl")

# Persistent state (for dedup + stats + rolling reports)
ESCALATION_STATE_FILE = os.path.join(STATS_DIR, "escalation_state.json")
ESCALATION_STATS_FILE = os.path.join(STATS_DIR, "last_escalation_stats.json")


# ─── Live mode tunables ──────────────────────────────────────────────────────
# Default lookback window for --live. Matches H1 SLA (15 min) plus buffer
# so that a H1 signal fired at minute 0 is still escalated even if live
# runs at minute 29. Upstream cron is expected at 5-10 min cadence.
LIVE_DEFAULT_LOOKBACK_MINUTES = 30

# Hard cap on how many Notion candidate pages we'll pull per live run.
# Live mode is for hot real-time signals, not a full rescore — if you need
# the whole book, use the daily scoring pipeline.
LIVE_NOTION_FETCH_LIMIT = 200

# Notion field names that live mode reads to compose signal bundles. Kept
# local to avoid a circular import on core/constants.py.
LIVE_NOTION_FIELDS = {
    "apollo_contact_id":   "Apollo Contact Id",
    "apollo_account_id":   "Apollo Account Id",
    "full_name":           "Full Name",
    "email":               "Email",
    "title":               "Title",
    "seniority":           "Seniority",
    "company":             "Company",
    "contact_owner":       "Contact Owner",
    "replied":             "Replied",
    "meeting_booked":      "Meeting Booked",
    "email_open_count":    "Email Open Count",
    "last_contacted":      "Last Contacted",
    # Optional AI reply-intelligence fields (present if reply_intelligence has run)
    "ai_reply_status":     "AI Reply Status",
    "ai_reply_action":     "AI Reply Action",
}


# ─── Runtime guards ──────────────────────────────────────────────────────────

def validate_config() -> None:
    """Called on module import to enforce invariants."""
    assert HOT_SCORE_H1_MIN > HOT_SCORE_H2_MIN > HOT_SCORE_H3_MIN, \
        "HOT tier thresholds must be strictly decreasing"
    assert set(HOT_SLA_MINUTES.keys()) >= set(ALL_TIERS), \
        "HOT_SLA_MINUTES must cover all tiers"
    assert set(HOT_TASK_TYPES.keys()) == set(ALL_TIERS), \
        "HOT_TASK_TYPES must define every tier"
    assert set(TIER_PREFERRED_CHANNELS.keys()) == set(ALL_TIERS), \
        "TIER_PREFERRED_CHANNELS must define every tier"
    assert set(ESCALATION_EXPIRY_HOURS.keys()) == set(ALL_TIERS), \
        "ESCALATION_EXPIRY_HOURS must define every tier"
    for r in PATH_SELECTION_RULES:
        assert r["path"] in ALL_PATHS, f"Unknown path in rule: {r['path']}"


validate_config()


# ─── CLI self-test ───────────────────────────────────────────────────────────

def _self_test():
    print("=== Escalation Config — Self-Test ===\n")
    print(f"  Tiers            : {ALL_TIERS}")
    print(f"  Tier thresholds  : H1>={HOT_SCORE_H1_MIN}  H2>={HOT_SCORE_H2_MIN}  H3>={HOT_SCORE_H3_MIN}")
    print(f"  SLA (minutes)    : {HOT_SLA_MINUTES}")
    print(f"  Expiry (hours)   : {ESCALATION_EXPIRY_HOURS}")
    print(f"  Paths            : {ALL_PATHS}")
    print(f"  Weights sum      : {sum(HOT_SCORING_WEIGHTS.values()):.4f}")
    print(f"  Path rules       : {len(PATH_SELECTION_RULES)}")
    print(f"  Intent→SeqPolicy : {len(INTENT_TO_SEQ_POLICY)} mappings")
    print(f"\n  STATS_DIR : {STATS_DIR}")
    print(f"  LOG_DIR   : {LOG_DIR}")
    print(f"  QUEUE_DIR : {QUEUE_DIR}")

    print("\nAll escalation config invariants hold.")
    return True


if __name__ == "__main__":
    import sys
    ok = _self_test()
    sys.exit(0 if ok else 1)
