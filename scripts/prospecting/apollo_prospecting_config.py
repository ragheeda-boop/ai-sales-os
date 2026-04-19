#!/usr/bin/env python3
"""
Apollo Net-New Prospecting Engine — Central Configuration

Single source of truth for:
    - Market / geography filters (Saudi Arabia only)
    - ICP industries + role definitions
    - Scoring weights (ICP + signals + quality + intent)
    - Acceptance thresholds + tier cutoffs
    - Dedup / saturation rules
    - Daily capacity model (400 emails/day, 3 mailboxes)
    - Industry × role quota allocation
    - List + sequence naming conventions
    - Verified-email requirement + owner assignment
    - Signal weighting + hard filters vs boosters

Any knob you want to tune lives here. Do NOT scatter these values across
scorer / router / engine — import them from this module.

Environment variables consumed:
    APOLLO_API_KEY              — Apollo API key (required at runtime)
    PROSPECT_OWNER_APOLLO_ID    — Apollo user_id for Ragheed (contact owner)
    PROSPECT_OWNER_NAME         — Display name (default: "Ragheed")
    PROSPECT_DAILY_EMAIL_CAP    — Override default 400/day cap
"""
from __future__ import annotations

import os
from typing import Dict, List, Set

# ─── Module version ──────────────────────────────────────────────────────────

PROSPECTING_VERSION = "2.0.0"  # v2.0 — scale hardening + adaptive intelligence layer

# ─── Paths (module-relative) ─────────────────────────────────────────────────

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS_DIR = os.path.dirname(_THIS_DIR)
_PROJECT_ROOT = os.path.dirname(_SCRIPTS_DIR)

LOG_DIR = os.path.join(_PROJECT_ROOT, "data", "logs", "prospecting")
STATS_DIR = os.path.join(_PROJECT_ROOT, "data", "stats", "prospecting")
CACHE_DIR = os.path.join(_THIS_DIR, "_cache")
QUEUE_DIR = os.path.join(_PROJECT_ROOT, "data", "queues", "prospecting")  # escalation queues
DEDUP_MEMORY_FILE = os.path.join(CACHE_DIR, "dedup_memory.json")
LIST_REGISTRY_FILE = os.path.join(CACHE_DIR, "list_registry.json")
SEQUENCE_REGISTRY_FILE = os.path.join(CACHE_DIR, "sequence_registry.json")
MAILBOX_COUNTER_FILE = os.path.join(CACHE_DIR, "mailbox_counter.json")

# ─── Intelligence-layer persistence (v2.0) ───────────────────────────────────
MAILBOX_USAGE_FILE       = os.path.join(CACHE_DIR, "mailbox_usage.json")
SEGMENT_PERFORMANCE_FILE = os.path.join(STATS_DIR, "segment_performance.json")
SEQUENCE_PERFORMANCE_FILE= os.path.join(STATS_DIR, "sequence_performance.json")
MAILBOX_HEALTH_FILE      = os.path.join(STATS_DIR, "mailbox_health.json")
AB_TEST_RESULTS_FILE     = os.path.join(STATS_DIR, "ab_test_results.json")
HIGH_INTENT_QUEUE_FILE   = os.path.join(QUEUE_DIR, "high_intent_queue.json")
HIGH_INTENT_QUEUE_CSV    = os.path.join(QUEUE_DIR, "high_intent_queue.csv")
MESSAGE_INSIGHTS_FILE    = os.path.join(STATS_DIR, "message_insights.json")

# Make sure runtime dirs exist the first time the module is imported.
for _d in (LOG_DIR, STATS_DIR, CACHE_DIR, QUEUE_DIR):
    try:
        os.makedirs(_d, exist_ok=True)
    except OSError:
        pass

# ─── Apollo API ──────────────────────────────────────────────────────────────

APOLLO_API_KEY = os.getenv("APOLLO_API_KEY")
APOLLO_BASE_URL = "https://api.apollo.io/api/v1"
APOLLO_V1_BASE_URL = "https://api.apollo.io/v1"  # older endpoints some APIs still use
APOLLO_PAGE_SIZE = 100
APOLLO_MAX_PAGES_PER_QUERY = 50  # net-new discovery rarely needs the full 500
APOLLO_REQUEST_TIMEOUT = 30

# ─── Market filter ───────────────────────────────────────────────────────────

MARKET_COUNTRY = "Saudi Arabia"
MARKET_COUNTRY_CODES = ["SA"]
MARKET_COUNTRY_ALIASES = ["saudi arabia", "kingdom of saudi arabia", "ksa", "saudi"]
SAUDI_PHONE_PREFIX = "+966"

# ─── Owner assignment ────────────────────────────────────────────────────────

PROSPECT_OWNER_NAME = os.getenv("PROSPECT_OWNER_NAME", "Ragheed")
PROSPECT_OWNER_APOLLO_ID = os.getenv("PROSPECT_OWNER_APOLLO_ID")  # Apollo user_id

# ─── Email quality rule ──────────────────────────────────────────────────────

# Apollo exposes the email status on each contact/person. We accept ONLY the
# explicit verified status — every other value is rejected pre-creation.
EMAIL_STATUS_VERIFIED = "verified"
EMAIL_STATUS_REJECTED: Set[str] = {
    "unverified",
    "catch_all",
    "catchall",
    "estimated",
    "guessed",
    "user_managed",
    "likely_to_engage",  # still not verified
    "invalid",
    "bounced",
    "",
}

# ─── Generic / personal email domains (never count for dedup or creation) ────

GENERIC_EMAIL_DOMAINS: Set[str] = {
    "gmail.com", "googlemail.com", "yahoo.com", "ymail.com", "hotmail.com",
    "outlook.com", "live.com", "icloud.com", "me.com", "aol.com",
    "protonmail.com", "proton.me", "mail.com", "msn.com", "gmx.com",
    "zoho.com",
}

# ─── Target industries (ICP) + fit scores ────────────────────────────────────
#
# Scores are on 0-100 and represent how well the industry aligns with MUHIDE's
# value proposition. A contact's Industry Fit input to the composite score
# is INDUSTRY_FIT_SCORES[matched_industry] if matched, else INDUSTRY_UNKNOWN_FIT.

INDUSTRY_CONSTRUCTION = "construction"
INDUSTRY_HEALTHCARE = "healthcare"
INDUSTRY_INDUSTRIAL = "industrial"  # industrial / manufacturing
INDUSTRY_LOGISTICS = "logistics"    # logistics / supply chain
INDUSTRY_FINANCIAL = "financial_services"

TARGET_INDUSTRIES: List[str] = [
    INDUSTRY_CONSTRUCTION,
    INDUSTRY_HEALTHCARE,
    INDUSTRY_INDUSTRIAL,
    INDUSTRY_LOGISTICS,
    INDUSTRY_FINANCIAL,
]

INDUSTRY_FIT_SCORES: Dict[str, int] = {
    INDUSTRY_CONSTRUCTION: 95,
    INDUSTRY_HEALTHCARE:   85,
    INDUSTRY_INDUSTRIAL:   90,
    INDUSTRY_LOGISTICS:    88,
    INDUSTRY_FINANCIAL:    80,
}
INDUSTRY_UNKNOWN_FIT = 25

# Keyword map — Apollo's `industry` and `keywords` strings don't always match
# our canonical buckets, so we classify on lowercase substring match.
INDUSTRY_KEYWORDS: Dict[str, List[str]] = {
    INDUSTRY_CONSTRUCTION: [
        "construction", "building materials", "civil engineering", "contracting",
        "real estate development", "infrastructure", "building products",
        "engineering services", "architecture", "cement", "steel", "concrete",
    ],
    INDUSTRY_HEALTHCARE: [
        "healthcare", "hospital", "medical", "pharmaceuticals", "pharmacy",
        "clinic", "medtech", "biotech", "health services", "medical devices",
    ],
    INDUSTRY_INDUSTRIAL: [
        "manufacturing", "industrial", "factory", "production", "chemicals",
        "petrochemicals", "mining", "metals", "automotive", "machinery",
        "oil & gas", "energy", "utilities", "fabrication",
    ],
    INDUSTRY_LOGISTICS: [
        "logistics", "supply chain", "transportation", "freight", "shipping",
        "warehousing", "distribution", "trucking", "maritime", "import",
        "export", "fulfillment", "3pl",
    ],
    INDUSTRY_FINANCIAL: [
        "financial services", "banking", "insurance", "fintech", "investment",
        "asset management", "capital markets", "lending", "microfinance",
        "islamic banking", "wealth management",
    ],
}

# Apollo industry strings we want to send as hard filters in people search.
# Kept conservative — anything else falls through to keyword classification.
APOLLO_INDUSTRY_QUERY_TERMS: Dict[str, List[str]] = {
    INDUSTRY_CONSTRUCTION: ["construction", "building materials", "civil engineering", "architecture & planning"],
    INDUSTRY_HEALTHCARE: ["hospital & health care", "medical practice", "pharmaceuticals", "medical devices", "health, wellness & fitness"],
    INDUSTRY_INDUSTRIAL: ["mechanical or industrial engineering", "industrial automation", "oil & energy", "chemicals", "mining & metals", "machinery"],
    INDUSTRY_LOGISTICS: ["logistics & supply chain", "transportation/trucking/railroad", "warehousing", "maritime", "package/freight delivery"],
    INDUSTRY_FINANCIAL: ["financial services", "banking", "insurance", "investment management", "capital markets"],
}

# ─── Target roles ────────────────────────────────────────────────────────────

ROLE_CEO = "CEO"           # CEO / Owner / Founder / MD / President
ROLE_FINANCE = "Finance"    # CFO / Finance Director / Controller / Treasurer
ROLE_OPERATIONS = "Operations"  # COO / VP Ops / Ops Director
ROLE_PROCUREMENT = "Procurement"  # Procurement / Supply Chain / Purchasing

TARGET_ROLES: List[str] = [ROLE_CEO, ROLE_FINANCE, ROLE_OPERATIONS, ROLE_PROCUREMENT]

ROLE_KEYWORDS: Dict[str, List[str]] = {
    ROLE_CEO: [
        "ceo", "chief executive", "owner", "founder", "co-founder",
        "managing director", "president", "general manager", "group ceo",
        "board member", "chairman",
    ],
    ROLE_FINANCE: [
        "cfo", "chief financial", "finance director", "finance manager",
        "financial controller", "controller", "treasurer", "head of finance",
        "vp finance", "vp of finance", "comptroller", "accounting director",
        "head of accounting", "group cfo",
    ],
    ROLE_OPERATIONS: [
        "coo", "chief operating", "head of operations", "operations director",
        "vp operations", "vp of operations", "operations manager",
        "director of operations", "ops director", "ops manager",
        "operations lead",
    ],
    ROLE_PROCUREMENT: [
        "procurement", "purchasing", "supply chain", "sourcing",
        "chief procurement", "cpo", "head of procurement",
        "supply chain director", "supply chain manager", "buyer",
        "head of sourcing", "category manager",
    ],
}

# Role fit scores — decision-maker weight. Matches the hierarchy:
# CFO/Finance and CEO are hottest buyers for MUHIDE; Procurement and Ops follow.
ROLE_FIT_SCORES: Dict[str, int] = {
    ROLE_FINANCE:     95,
    ROLE_CEO:         90,
    ROLE_PROCUREMENT: 80,
    ROLE_OPERATIONS:  75,
}
ROLE_UNKNOWN_FIT = 20

# ─── Seniority ───────────────────────────────────────────────────────────────

TARGET_SENIORITIES: List[str] = [
    "c_suite", "vp", "head", "director", "owner", "founder", "partner",
]

# Apollo seniority enum → fit score (0-100)
SENIORITY_FIT_SCORES: Dict[str, int] = {
    "c_suite":     100,
    "owner":       100,
    "founder":     100,
    "partner":      90,
    "vp":           85,
    "head":         80,
    "director":     75,
    "senior":       50,  # borderline — usually rejected unless signal is strong
    "manager":      40,
    "entry":        10,
    "intern":        0,
}
SENIORITY_UNKNOWN_FIT = 30

# ─── Company size (employee count) → fit score ───────────────────────────────
#
# For MUHIDE (trade governance + receivables), mid-market and large companies
# are ideal. Very small companies often lack the receivables scale that makes
# the product relevant.

def company_size_fit_score(num_employees: int | None) -> int:
    if not num_employees or num_employees <= 0:
        return 25  # unknown
    if num_employees < 10:
        return 15
    if num_employees < 50:
        return 45
    if num_employees < 200:
        return 75
    if num_employees < 1000:
        return 95
    if num_employees < 5000:
        return 100
    return 90  # enterprise giants still qualify but slightly lower (harder to sell)


# ─── Revenue fit (string-range from Apollo, e.g. "$1M–$10M") ─────────────────

REVENUE_BAND_SCORES: Dict[str, int] = {
    "$0-$1M":      20,
    "$1M-$10M":    60,
    "$10M-$50M":   85,
    "$50M-$100M":  95,
    "$100M-$250M": 100,
    "$250M-$500M": 95,
    "$500M-$1B":   90,
    "$1B-$10B":    85,
    "$10B+":       80,
}
REVENUE_UNKNOWN_FIT = 30

# ─── Scoring weights (composite Prospecting Score, must sum to 1.0) ──────────
#
# Increase signal weight once data density grows; the default sums to 1.0 and
# emphasizes ICP + role fit because cold net-new data has sparse intent signal
# on day one (same rationale as lead_score v1.5 in the main pipeline).

SCORING_WEIGHTS: Dict[str, float] = {
    "industry_fit":  0.18,
    "company_fit":   0.17,  # size + revenue composite
    "role_fit":      0.20,
    "seniority_fit": 0.15,
    "signal_fit":    0.15,  # intent + job postings + growth + AI qualification
    "quality_fit":   0.10,  # verified email + phone + Saudi phone bonus
    "freshness_fit": 0.05,  # recent activity / updated_at
}

# ─── Signal weighting (inside the signal_fit sub-score, 0-100) ───────────────
#
# Each signal awards points; total capped at 100. This lets us add more
# signals later without breaking the outer composite.

SIGNAL_POINTS: Dict[str, int] = {
    "intent_strength_high":      30,  # Apollo intent strength = "high"
    "intent_strength_medium":    15,
    "intent_strength_low":        5,
    "job_postings_active":       20,  # 1+ open jobs in last 30d
    "job_postings_relevant":     10,  # job title matches role keywords
    "headcount_growth_positive": 15,  # 6m/12m growth > 0
    "headcount_growth_strong":   10,  # 12m growth > 10%
    "job_change_recent":         15,  # contact changed jobs <90d
    "ai_qualified":              20,  # Apollo AI qualification status = qualified
    "ai_possible_fit":            8,
    "engagement_any":             5,  # email_open_count > 0 if we see it
    "technology_match":           8,  # tech stack keyword overlap
    "recent_funding":            10,  # organization raised capital in last 12m
}

# ─── Quality signal weighting (inside quality_fit sub-score) ────────────────

QUALITY_POINTS: Dict[str, int] = {
    "email_verified":       50,  # mandatory — without this, contact rejected anyway
    "phone_present":        15,
    "saudi_phone":          15,  # strong positive — local dial
    "mobile_phone":          5,
    "linkedin_present":      5,
    "multiple_emails":       5,  # indicates richer Apollo record
    "company_has_domain":    5,  # dedup anchor + credibility
}

# ─── Freshness signal weighting ──────────────────────────────────────────────

FRESHNESS_MAX_SCORE = 100  # scaled inside the scorer using recency days.
FRESHNESS_WINDOW_DAYS = 90  # linear decay; 0d → 100, 90d → 0

# ─── Acceptance thresholds ───────────────────────────────────────────────────

SCORE_P1_MIN = 75   # P1 — auto-create, high-priority sequence
SCORE_P2_MIN = 55   # P2 — auto-create, standard sequence
SCORE_P3_MIN = 40   # P3 — review bucket (manual release to execute)
SCORE_REJECT_BELOW = 40

ACCEPTANCE_ACCEPT = "accept"
ACCEPTANCE_REVIEW = "review"
ACCEPTANCE_REJECT = "reject"

# ─── Dedup rules ─────────────────────────────────────────────────────────────

# Hard dedup anchors (any match = skip)
DEDUP_KEYS: List[str] = ["email_lower", "apollo_contact_id", "apollo_person_id"]

# Saturation rule — don't over-pull from the same company in one run.
MAX_CONTACTS_PER_COMPANY_PER_RUN = 3
MAX_CONTACTS_PER_DOMAIN_30D = 5

# How many runs of dedup memory to retain.
DEDUP_MEMORY_RETAIN_DAYS = 60

# ─── Daily capacity model (email-send throughput) ────────────────────────────
#
# MAX daily emails across all 3 mailboxes. Each new prospect typically consumes
# 3 email sends (3-email sequence), so effective daily new-enrollment capacity
# ≈ DAILY_EMAIL_CAP / 3 prospects per day (assuming sequences run concurrently).
# For initial rollout, we size the new-prospect *intake* per day, not per send,
# since sequences queue sends over time.

DAILY_EMAIL_CAP = int(os.getenv("PROSPECT_DAILY_EMAIL_CAP", "400"))
DAILY_EMAIL_CAP_SAFE = 150         # safe-execute mode
DAILY_NEW_PROSPECTS_TARGET = 80    # at steady state, 80 new prospects/day
DAILY_NEW_PROSPECTS_TARGET_SAFE = 25

# Per-mailbox daily cap (for sender rotation safety)
MAILBOX_DAILY_CAP = DAILY_EMAIL_CAP // 3  # ~133/day per mailbox at full tilt

# ─── Mailboxes (3 sending accounts — owned by Ragheed) ───────────────────────

MAILBOXES: List[Dict[str, str]] = [
    {"label": "ragheed_muhide",   "email": "Ragheed.a@muhide.com",      "apollo_id_env": "APOLLO_EMAIL_ACCOUNT_RAGHEED_A_MUHIDE"},
    {"label": "ragheed_ratl",     "email": "Ragheed.a@ratlfintech.com", "apollo_id_env": "APOLLO_EMAIL_ACCOUNT_RAGHEED_A_RATL"},
    {"label": "ragheed_joinmuhide","email": "Ragheed@joinmuhide.com",   "apollo_id_env": "APOLLO_EMAIL_ACCOUNT_RAGHEED_JOINMUHIDE"},
]


def resolve_mailbox_apollo_id(mailbox: Dict[str, str]) -> str | None:
    """Resolve a mailbox's Apollo email_account_id from environment."""
    env_key = mailbox.get("apollo_id_env")
    return os.getenv(env_key) if env_key else None


# ─── Quota allocation (role × industry) ──────────────────────────────────────
#
# These add up to 100% inside their own dimension. Combined quota for a
# segment (Industry × Role) = role_share × industry_share × daily_target.

ROLE_DAILY_SHARE: Dict[str, float] = {
    ROLE_FINANCE:     0.40,
    ROLE_CEO:         0.25,
    ROLE_OPERATIONS:  0.20,
    ROLE_PROCUREMENT: 0.15,
}

INDUSTRY_DAILY_SHARE: Dict[str, float] = {
    INDUSTRY_CONSTRUCTION: 0.30,
    INDUSTRY_HEALTHCARE:   0.25,
    INDUSTRY_INDUSTRIAL:   0.20,
    INDUSTRY_LOGISTICS:    0.15,
    INDUSTRY_FINANCIAL:    0.10,
}

# ─── List + sequence naming ──────────────────────────────────────────────────

LIST_NAME_PREFIX = "LIST_KSA"
SEQUENCE_NAME_PREFIX = "SEQ_KSA"
SEQUENCE_STRUCTURE_SUFFIX = "3E_5D"  # 3 emails, 5-day delay
SEQUENCE_EMAIL_STEPS = 3
SEQUENCE_STEP_DELAY_DAYS = 5

# Build deterministic names so the router + engine agree.
def list_name(industry: str, role: str) -> str:
    return f"{LIST_NAME_PREFIX}_{_slug(industry)}_{_slug(role)}"


def sequence_name(industry: str, role: str) -> str:
    return f"{SEQUENCE_NAME_PREFIX}_{_slug(industry)}_{_slug(role)}_{SEQUENCE_STRUCTURE_SUFFIX}"


def segment_key(industry: str, role: str) -> str:
    return f"KSA_{_slug(industry)}_{_slug(role)}"


def _slug(value: str) -> str:
    """Normalize a value for use in deterministic names.

    'financial_services' -> 'FinancialServices'
    'Finance'            -> 'Finance'
    """
    if not value:
        return "Unknown"
    parts = value.replace("-", "_").replace(" ", "_").split("_")
    return "".join(p[:1].upper() + p[1:] for p in parts if p)


# ─── Apollo search defaults ──────────────────────────────────────────────────

DEFAULT_PERSON_SEARCH_PAGES = 5    # per (industry, role) combo — 5 × 100 = 500 people
DEFAULT_SORT_BY = "person_last_email_activity_date"

# ─── Runtime safety ──────────────────────────────────────────────────────────

SAFE_EXECUTE_DAILY_LIMIT = 25      # absolute cap on contact creations in safe mode
EXECUTE_DAILY_LIMIT = 150          # absolute cap in execute mode (above which operator review triggered)

DRY_RUN_OUTPUT_SAMPLE = 20         # how many accept/review/reject rows to show in stdout summary

# Used by logger setup.
LOG_FILENAME = "apollo_net_new_engine.log"
STATS_FILENAME = "last_prospecting_stats.json"
RUN_STATS_PREFIX = "run"  # data/stats/prospecting/run_<timestamp>.json

# ─── Mode identifiers ────────────────────────────────────────────────────────

MODE_DRY_RUN        = "dry-run"
MODE_REVIEW         = "review"
MODE_EXECUTE        = "execute"
MODE_SAFE_EXECUTE   = "safe-execute"
MODE_SCALE_EXECUTE  = "scale-execute"      # v2.0 — 400/day steady-state
MODE_ADAPTIVE_EXECUTE = "adaptive-execute" # v2.0 — dynamic reallocation + A/B + health throttle

ALL_MODES: List[str] = [
    MODE_DRY_RUN, MODE_REVIEW, MODE_EXECUTE, MODE_SAFE_EXECUTE,
    MODE_SCALE_EXECUTE, MODE_ADAPTIVE_EXECUTE,
]

# Modes that perform real Apollo writes.
MODES_WITH_WRITES: Set[str] = {MODE_EXECUTE, MODE_SAFE_EXECUTE, MODE_SCALE_EXECUTE, MODE_ADAPTIVE_EXECUTE}
# Modes that activate intelligence layer (adaptive reallocation, A/B, health throttle).
MODES_ADAPTIVE: Set[str] = {MODE_ADAPTIVE_EXECUTE}


# ─── Scale execution model (v2.0) ────────────────────────────────────────────
#
# Steady-state math for a 3-email sequence with 5-day cadence:
#   Day 0:  step1 fires for today's cohort           → N sends
#   Day 5:  step1 fires for today's cohort (new)
#           step2 fires for cohort enrolled 5d ago   → 2N sends
#   Day 10+ (steady state):
#           step1 (today) + step2 (-5d) + step3 (-10d) → 3N sends
#
# So to achieve DAILY_SENDS target at steady state:
#   enrollments_per_day = DAILY_SENDS_TARGET / SEQUENCE_EMAIL_STEPS
# And ramp-up takes roughly (SEQUENCE_EMAIL_STEPS - 1) × SEQUENCE_STEP_DELAY_DAYS days.

SCALE_TARGET_SENDS_PER_DAY = 400           # design target for scale-execute
SCALE_TARGET_SENDS_PER_DAY_FLOOR = 200     # when adaptive throttles down
SCALE_TARGET_SENDS_PER_DAY_CEILING = 600   # hard cap even if adaptive scales up

SCALE_RAMP_DAYS_THEORETICAL = (SEQUENCE_EMAIL_STEPS - 1) * SEQUENCE_STEP_DELAY_DAYS  # 10 days

# Daily caps per mode (intake of NEW PROSPECTS, not sends).
INTAKE_PER_MODE: Dict[str, int] = {
    MODE_DRY_RUN:           99999,   # unlimited simulation
    MODE_REVIEW:            99999,   # unlimited simulation
    MODE_SAFE_EXECUTE:      DAILY_NEW_PROSPECTS_TARGET_SAFE,  # 25/day
    MODE_EXECUTE:           EXECUTE_DAILY_LIMIT,              # 150/day
    MODE_SCALE_EXECUTE:     SCALE_TARGET_SENDS_PER_DAY // SEQUENCE_EMAIL_STEPS,  # ~134/day
    MODE_ADAPTIVE_EXECUTE:  SCALE_TARGET_SENDS_PER_DAY // SEQUENCE_EMAIL_STEPS,  # adaptive = same baseline
}

# ─── Per-mailbox capacity (v2.0) ─────────────────────────────────────────────
#
# Standard deliverability limits. Apollo itself respects these too; we enforce
# client-side to fail fast before Apollo even accepts the enrollment.

MAILBOX_CAPACITY_DEFAULT: Dict[str, int] = {
    "max_per_day":  150,   # hard per-mailbox daily ceiling
    "max_per_hour": 25,    # prevents burst patterns that look botty
    "warmup_day1":  30,    # if mailbox is brand new
    "warmup_step":  10,    # add per day until max_per_day reached
    "warmup_days":  14,    # days to reach full capacity
}

# Per-mailbox overrides (keyed by mailbox label). If absent, defaults apply.
MAILBOX_CAPACITY_OVERRIDES: Dict[str, Dict[str, int]] = {
    # Example:
    # "ragheed_muhide": {"max_per_day": 200, "max_per_hour": 30},
}

# ─── Mailbox health thresholds (v2.0) ────────────────────────────────────────
#
# Auto-throttle triggers. Reads from mailbox_health.json which is written by
# apollo_feedback_tracker.record_event(). Bounce/reply windows are rolling 7d.

MAILBOX_HEALTH_BOUNCE_WARN    = 0.02   # 2% bounce → log warning
MAILBOX_HEALTH_BOUNCE_THROTTLE = 0.03  # 3% bounce → cap at 50% capacity
MAILBOX_HEALTH_BOUNCE_PAUSE    = 0.06  # 6% bounce → pause mailbox entirely

MAILBOX_HEALTH_REPLY_GOOD      = 0.05  # 5% reply → healthy
MAILBOX_HEALTH_REPLY_STRONG    = 0.08  # 8% reply → allow +20% capacity boost
MAILBOX_HEALTH_MIN_SAMPLE      = 50    # need at least 50 sends before judging health

MAILBOX_HEALTH_WINDOW_DAYS     = 7

# ─── Adaptive volume reallocation (v2.0) ─────────────────────────────────────
#
# In adaptive-execute mode, the volume_planner reads segment_performance.json
# and reallocates daily quota based on segment performance score.

ADAPTIVE_TOP_SEGMENT_BOOST    = 0.30   # top 20% segments get +30% quota
ADAPTIVE_BOTTOM_SEGMENT_CUT   = 0.50   # bottom 20% segments lose 50% quota
ADAPTIVE_MAX_CHANGE_PER_RUN   = 2.0    # smoothing: no segment can change by >2x in one run
ADAPTIVE_SEGMENT_FLOOR        = 1      # no segment goes below 1 contact/day
ADAPTIVE_MIN_ENROLLMENTS_FOR_JUDGMENT = 30  # segment needs 30 enrollments before being reallocated
ADAPTIVE_LOOKBACK_DAYS        = 14     # adaptive uses last 14 days of data

# ─── A/B Testing (v2.0) ──────────────────────────────────────────────────────
#
# Each segment gets a sequence with two variants. Traffic split at enrollment.
# Winner is promoted once confidence + min-sample reached.

AB_TEST_ENABLED_BY_DEFAULT    = True
AB_VARIANT_A                  = "A"
AB_VARIANT_B                  = "B"
AB_TRAFFIC_SPLIT              = 0.50    # 50/50 split
AB_MIN_SAMPLE_PER_VARIANT     = 50      # need 50 enrollments/variant before judging
AB_MIN_REPLY_SAMPLE           = 5       # need 5 replies to call a winner
AB_WINNER_LIFT_THRESHOLD      = 0.20    # winner must beat loser by 20%+ on reply rate
AB_CONFIDENCE_THRESHOLD       = 0.90    # rough z-proxy threshold (see ab_tester.py)

# Sequence name with A/B suffix
def sequence_name_variant(industry: str, role: str, variant: str) -> str:
    return f"{sequence_name(industry, role)}_{variant}"


# ─── Reply intent classification (v2.0) ──────────────────────────────────────
#
# Keyword heuristics feed apollo_intent_classifier. These intentionally do NOT
# require an LLM call — the classifier falls back to heuristics when no
# ANTHROPIC_API_KEY is available.

INTENT_POSITIVE_PATTERNS: List[str] = [
    "interested", "yes", "sure", "let's talk", "lets talk", "book a call",
    "schedule", "meeting", "demo", "available", "works for me", "send me",
    "happy to", "sounds good", "تهمني", "مهتم", "مهتمة", "فلنتحدث",
    "اجتماع", "نعم",
]

INTENT_MEETING_REQUEST_PATTERNS: List[str] = [
    "schedule a meeting", "set up a call", "book a demo", "calendar link",
    "calendly", "available next week", "available this week", "when can we",
    "اجتماع", "موعد", "مكالمة",
]

INTENT_PRICING_PATTERNS: List[str] = [
    "pricing", "price", "cost", "quote", "proposal", "rate card",
    "سعر", "تكلفة", "عرض سعر",
]

INTENT_DEMO_PATTERNS: List[str] = [
    "demo", "demonstration", "show me", "walkthrough", "trial",
    "عرض تجريبي",
]

INTENT_NEGATIVE_PATTERNS: List[str] = [
    "not interested", "unsubscribe", "remove me", "stop emailing", "no thanks",
    "don't contact", "do not contact", "لست مهتم", "الغي اشتراكي", "لا شكرا",
]

INTENT_OBJECTION_PATTERNS: List[str] = [
    "too expensive", "budget", "not now", "next quarter", "busy", "timing",
    "later", "circle back", "already have", "using", "already working with",
]

INTENT_BUYING_SIGNAL_PATTERNS: List[str] = [
    "decision maker", "approve", "budget allocated", "looking for", "evaluating",
    "rfp", "rfq", "procurement process",
]

INTENT_OOF_PATTERNS: List[str] = [
    "out of office", "auto-reply", "automatic reply", "on vacation", "annual leave",
    "خارج المكتب", "إجازة",
]

INTENT_BOUNCE_PATTERNS: List[str] = [
    "mailer-daemon", "undeliverable", "delivery has failed", "delivery status notification",
    "returned mail", "rejected your message",
]

# Intent labels
INTENT_POSITIVE       = "positive"
INTENT_NEGATIVE       = "negative"
INTENT_MEETING_REQ    = "meeting_request"
INTENT_PRICING_REQ    = "pricing_request"
INTENT_DEMO_REQ       = "demo_request"
INTENT_OBJECTION      = "objection"
INTENT_BUYING_SIGNAL  = "buying_signal"
INTENT_OOF            = "out_of_office"
INTENT_BOUNCE         = "bounce"
INTENT_NEUTRAL        = "neutral"

# Labels that STOP the sequence immediately.
INTENT_STOP_SEQUENCE: Set[str] = {INTENT_POSITIVE, INTENT_MEETING_REQ, INTENT_PRICING_REQ, INTENT_DEMO_REQ, INTENT_NEGATIVE}
# Labels that PAUSE (hold for human decision).
INTENT_PAUSE_SEQUENCE: Set[str] = {INTENT_OBJECTION, INTENT_BUYING_SIGNAL}
# Labels that CONTINUE sequence but FLAG for monitoring.
INTENT_CONTINUE_FLAG: Set[str] = {INTENT_OOF}
# Labels that trigger escalation to HOT queue (feeds scripts/escalation/).
INTENT_ESCALATE: Set[str] = {INTENT_POSITIVE, INTENT_MEETING_REQ, INTENT_PRICING_REQ, INTENT_DEMO_REQ, INTENT_BUYING_SIGNAL}


# ─── Feedback / performance tracker (v2.0) ───────────────────────────────────
#
# segment_performance.json structure (per-segment stats, 14-day rolling window):
#   { "KSA_Construction_CEO": {
#       "enrollments": 120, "sends": 360, "opens": 180, "replies": 18,
#       "positive_replies": 6, "bounces": 4, "meetings": 2, "unsubscribes": 1,
#       "reply_rate": 0.05, "positive_reply_rate": 0.017,
#       "bounce_rate": 0.011, "performance_score": 62.3,
#       "last_updated": "2026-04-19T07:11:00"
#   } }

PERFORMANCE_WINDOW_DAYS = 14

# Segment performance score weights (sum to 1.0).
PERFORMANCE_WEIGHTS: Dict[str, float] = {
    "reply_rate":          0.35,
    "positive_reply_rate": 0.35,
    "meeting_rate":        0.15,
    "bounce_rate":         -0.10,  # penalty (applied as positive in score formula)
    "open_rate":           0.05,
}

PERFORMANCE_SCORE_FLOOR = 0
PERFORMANCE_SCORE_CEILING = 100


# ─── HOT / High-intent thresholds (used by scripts/escalation/) ──────────────

# Below thresholds feed scripts/escalation/hot_lead_detector.py via import —
# they live HERE so the whole system has one source of truth.

HOT_SCORE_H1_MIN   = 80   # H1 — immediate, SLA 15 min
HOT_SCORE_H2_MIN   = 60   # H2 — urgent, SLA 1 hour
HOT_SCORE_H3_MIN   = 40   # H3 — monitored, SLA same-day

# Response SLA per tier (minutes).
HOT_SLA_MINUTES: Dict[str, int] = {
    "H1": 15,
    "H2": 60,
    "H3": 480,  # 8 hours / same-day
}


# ─── Quota helper ────────────────────────────────────────────────────────────

def segment_daily_quota(industry: str, role: str, daily_target: int = DAILY_NEW_PROSPECTS_TARGET) -> int:
    """Return the target number of new prospects per day for one segment."""
    i_share = INDUSTRY_DAILY_SHARE.get(industry, 0.0)
    r_share = ROLE_DAILY_SHARE.get(role, 0.0)
    return max(1, int(round(daily_target * i_share * r_share)))


def all_segments() -> List[Dict[str, str]]:
    """Return every (industry, role) segment we target, in deterministic order."""
    out = []
    for industry in TARGET_INDUSTRIES:
        for role in TARGET_ROLES:
            out.append({
                "industry": industry,
                "role": role,
                "segment": segment_key(industry, role),
                "list_name": list_name(industry, role),
                "sequence_name": sequence_name(industry, role),
                "daily_quota": segment_daily_quota(industry, role),
            })
    return out


# ─── Self-check ──────────────────────────────────────────────────────────────

def _validate_config():
    """Runtime sanity checks. Called once at import."""
    assert abs(sum(SCORING_WEIGHTS.values()) - 1.0) < 0.001, \
        f"SCORING_WEIGHTS must sum to 1.0, got {sum(SCORING_WEIGHTS.values()):.4f}"
    assert abs(sum(ROLE_DAILY_SHARE.values()) - 1.0) < 0.001, \
        "ROLE_DAILY_SHARE must sum to 1.0"
    assert abs(sum(INDUSTRY_DAILY_SHARE.values()) - 1.0) < 0.001, \
        "INDUSTRY_DAILY_SHARE must sum to 1.0"
    assert SCORE_P1_MIN > SCORE_P2_MIN > SCORE_P3_MIN, \
        "Tier thresholds must be strictly decreasing"
    assert set(ROLE_FIT_SCORES.keys()) == set(TARGET_ROLES), \
        "ROLE_FIT_SCORES keys must match TARGET_ROLES"
    assert set(INDUSTRY_FIT_SCORES.keys()) == set(TARGET_INDUSTRIES), \
        "INDUSTRY_FIT_SCORES keys must match TARGET_INDUSTRIES"
    # v2.0 invariants
    assert HOT_SCORE_H1_MIN > HOT_SCORE_H2_MIN > HOT_SCORE_H3_MIN, \
        "HOT tier thresholds must be strictly decreasing"
    assert SCALE_TARGET_SENDS_PER_DAY_FLOOR <= SCALE_TARGET_SENDS_PER_DAY <= SCALE_TARGET_SENDS_PER_DAY_CEILING, \
        "Scale target must be within floor/ceiling"
    assert 0.0 < AB_TRAFFIC_SPLIT < 1.0, "AB_TRAFFIC_SPLIT must be (0,1)"
    perf_sum = sum(abs(w) for w in PERFORMANCE_WEIGHTS.values())
    assert 0.9 < perf_sum < 1.1, f"PERFORMANCE_WEIGHTS |abs-sum| should be ~1.0, got {perf_sum}"


_validate_config()
