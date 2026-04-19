# Apollo Net-New Prospecting Engine

Production-grade, signal-driven, segment-routed prospecting engine for AI Sales OS.
Finds net-new Saudi Arabian decision-makers in Apollo, scores them against ICP + intent signals,
rejects weak fits, and enrolls only verified-email, high-confidence contacts into role-specific
Apollo Sequences — with owner = Ragheed and strict daily volume controls.

**Version:** 2.0.0 — Hardened for true 400 emails/day with adaptive intelligence
**Status:** Standalone module — does NOT touch `scripts/core/daily_sync.py` or any existing AI Sales OS pipeline
**Location:** `scripts/prospecting/`

---

## What's new in v2.0

v1.0 ran a pilot-safe pipeline (80 sends/day theoretical, ~25/day in practice) using a simple round-robin mailbox assignment and a single composite scorer. v2.0 hardens the engine for **true 400 emails/day at steady state** with three new intelligence layers and per-mailbox capacity enforcement.

| Layer | New file | Purpose |
|-------|----------|---------|
| Volume planning | `apollo_volume_planner.py` | Steady-state math (`enrollments/day = sends_target / steps`), per-segment quota allocation, adaptive reallocation by performance |
| Mailbox capacity | `apollo_mailbox_capacity.py` | Per-mailbox daily/hourly caps, warm-up curve (30 → 150/day over 14 days), bounce/reply health gates with auto-throttle |
| Feedback tracker | `apollo_feedback_tracker.py` | Append-only event log (`prospecting_events.jsonl`) with on-demand segment + mailbox + variant aggregation; feeds adaptive reallocation |
| Sequence guards | `apollo_sequence_mapper.py` (extended) | `validate_sequence()` + `repair_sequence()` + `verify_enrollment()` — block enrollment on broken sequences |
| Signal scorer refactor | `apollo_signal_scorer.py` (refactored) | 4-layer architecture: HARD FILTERS / QUALITY / INTENT / PRIORITY |
| Two new modes | `apollo_net_new_engine.py` | `scale-execute` (134 enroll/day = 400 sends/day at steady state) + `adaptive-execute` (same baseline + performance-based segment rebalancing) |

**Key v2.0 invariants:**

- Steady-state identity: `sends_per_day = enrollments_per_day × SEQUENCE_EMAIL_STEPS` → at 3 steps × 5-day cadence, 134 enrollments/day produces 134 → 268 → 402 sends across days 1 / 6 / 11.
- No mailbox ever exceeds its daily/hourly cap — the engine enforces capacity *before* enrollment, and stops the run cleanly when no mailbox has free capacity.
- No segment ever loses or gains more than configured (`ADAPTIVE_MAX_CHANGE_PER_RUN = 100%`) in a single adaptive run, with `ADAPTIVE_SEGMENT_FLOOR` keeping every segment alive.
- Sequence validation runs every setup; broken sequences cause the engine to skip enrollment for that segment (not the whole run) and surface a manual repair recommendation.

---

## Why this exists

The main AI Sales OS pipeline (`scripts/core/daily_sync.py`) syncs the **existing** Apollo book of business into Notion. It does not *create* new Apollo contacts. It also does not *search* Apollo for net-new people, score them against ICP, or enroll them into sequences.

This module fills that gap with an architecture-first, signal-exploiting design:

- **Search** Apollo for net-new Saudi decision-makers in 5 target industries × 4 target roles = **20 segments**
- **Score** every result against a 7-component ICP + signal model (industry fit, company fit, role fit, seniority, intent signals, email quality, freshness)
- **Reject** weak fits, unverified emails, junk personal-domain contacts, and stale records
- **Dedup** across runs (persistent 60-day memory) AND within run (per-domain 30-day saturation + per-company run cap)
- **Route** each accepted person to exactly one segment (Industry × Role)
- **Enforce** daily per-segment quotas aligned to role share (Finance 40% / CEO 25% / Ops 20% / Procurement 15%) and industry share (Construction 30% / Healthcare 25% / Industrial 20% / Logistics 15% / Financial 10%)
- **Create** contacts in Apollo with `contact_owner_id = Ragheed`
- **Add** contacts to deterministic per-segment Apollo Lists (`LIST_KSA_{Industry}_{Role}`)
- **Enroll** contacts into per-segment Apollo Sequences (`SEQ_KSA_{Industry}_{Role}_3E_5D` — 3 emails, 5-day cadence)
- **Distribute** send load across 3 mailboxes (Ragheed.a@muhide.com / Ragheed.a@ratlfintech.com / Ragheed@joinmuhide.com) via round-robin
- **Cap** total volume at 400/rolling-24h with a conservative `safe-execute` mode at 25/day
- **Log** every run to `last_prospecting_stats.json` + timestamped archive

---

## Architecture

```
┌────────────────────────────────────────────────────────────────────────────┐
│                     apollo_net_new_engine.py (orchestrator)                │
│                                                                            │
│   ┌──────────┐  ┌──────────┐  ┌────────┐  ┌──────┐  ┌───────┐  ┌────────┐  │
│   │ Discover │→ │  Score   │→ │ Dedup  │→ │Route │→ │ Quota │→ │Persist │  │
│   │ (Apollo) │  │ (Scorer) │  │(Memory)│  │(Seg) │  │ (Seg) │  │(Apollo)│  │
│   └──────────┘  └──────────┘  └────────┘  └──────┘  └───────┘  └────────┘  │
│        │             │                        │         │          │       │
└────────┼─────────────┼────────────────────────┼─────────┼──────────┼──────┘
         │             │                        │         │          │
         ▼             ▼                        ▼         ▼          ▼
  mixed_people/     apollo_signal      apollo_segment_   plan/    apollo_list_
    search          _scorer.py           router.py       enforce  manager.py
  (paginated)       (pure)               (pure)          _quotas  + apollo_
                                                                  sequence_
                                                                  mapper.py
```

**Module split (single-responsibility):**

| File | Role | Pure? |
|------|------|-------|
| `apollo_prospecting_config.py` | All tunables: weights, thresholds, quotas, mailboxes, industry/role maps, naming conventions | Yes |
| `apollo_signal_scorer.py` | ICP + signal scoring → `{decision, tier, score, sub_scores, industry, role, meta}` | Yes |
| `apollo_segment_router.py` | Classify scored person to one segment; plan per-segment quotas; enforce quotas on a batch | Yes |
| `apollo_list_manager.py` | Ensure Apollo Contact Lists exist; add contacts to lists (with registry cache) | No (Apollo I/O) |
| `apollo_sequence_mapper.py` | Generate per-segment email copy; ensure Apollo Sequences exist; map mailboxes round-robin | No (Apollo I/O) |
| `apollo_net_new_engine.py` | Orchestrator — discovery → scoring → dedup → routing → quota → write-path | No (Apollo I/O) |

The pure modules (scorer, router, config) have **no side effects** and are unit-testable in isolation.
The write modules (list_manager, sequence_mapper, engine) are the only ones that call Apollo.

---

## Discovery logic

`apollo_net_new_engine.discover_people(industry, role, pages, stats)` calls Apollo's
`POST /api/v1/mixed_people/search` with a tightly-targeted filter:

```
{
  "person_locations":     ["Saudi Arabia"],
  "person_seniorities":   [<TARGET_SENIORITIES for this role>],
  "person_titles":        [<ROLE_KEYWORDS[role]>],
  "organization_industries": [<APOLLO_INDUSTRY_QUERY_TERMS[industry]>],
  "per_page": 100,
  "page": <1..N>
}
```

- Pagination is explicit — default 5 pages per segment per run (configurable via `--pages`).
- Fallback to `mixed_people_api_search` if Apollo returns 404 on `mixed_people/search`.
- Organizations from the response are merged into each person via `organization_id` join.
- No company-level search is issued — organizations come free on the people response.

Why this shape: discovering at the (industry, role) level gives us **predictable segment-level yield**,
keeps the search surface small, and lets segment quotas be enforced *before* expensive Apollo writes.

---

## Scoring logic

`apollo_signal_scorer.score_person(person, organization)` runs **in two stages**:

### Stage 1 — Hard filters (binary reject)
If any of these fail, `decision = reject`, `hard_fail = True`, and the record is dropped before scoring:

1. Email must exist
2. Email `email_status` must be `"verified"` (rejects `catch_all`, `unverified`, `estimated`, `guessed`, `user_managed`, missing)
3. Country must be `"Saudi Arabia"`
4. Email domain must NOT be in `GENERIC_EMAIL_DOMAINS` (gmail/yahoo/hotmail/icloud etc.)

### Stage 2 — Composite scoring (7 weighted sub-scores, sum = 1.0)

| Sub-score | Weight | What it measures |
|-----------|--------|------------------|
| `industry_fit` | 20% | `INDUSTRY_FIT_SCORES` match against target 5 industries |
| `company_fit` | 15% | Employee band, revenue band, region, KSA domain signals |
| `role_fit` | 20% | `ROLE_FIT_SCORES` for CEO / Finance / Operations / Procurement |
| `seniority_fit` | 15% | `SENIORITY_FIT_SCORES` (C-level > VP > Director > Manager) |
| `signal_fit` | 15% | Intent signals: job change <180d, `intent_strength`, `ai_qualification_status`, headcount growth, active job postings, technology match, recent funding |
| `quality_fit` | 10% | Verified email, Saudi phone (+966), LinkedIn URL present, complete name + title |
| `freshness_fit` | 5% | `updated_at` within 90 days |

**Composite → Tier:**

| Composite | Tier | Decision |
|-----------|------|----------|
| ≥ 75 | **P1** | accept |
| ≥ 55 | **P2** | accept |
| ≥ 40 | **P3** | review |
| < 40 | — | reject |

In `execute` and `safe-execute` modes, only `accept` (P1 + P2) records are written.
In `review` mode, P3 is also threaded through the pipeline but flagged.

### Signal extraction
Signals come from Apollo's `typed_custom_fields` on the person and organization:

- `intent_strength` (contact custom field)
- `ai_qualification_status` (account custom field, Decision #15 IDs)
- `headcount_growth_6m / 12m / 24m` (account custom field)
- `job_change_date` / `job_change_event`
- Organization `job_postings` / `technology_names` / `funding_events`

This is the same surface the main `daily_sync.py` pulls — we reuse it for *selection* instead of *sync*.

---

## Dedup logic

Every write goes through `DedupMemory` in `apollo_net_new_engine.py`, which persists to
`scripts/prospecting/dedup_memory.json` with a 60-day retention window.

**Duplicate checks (any match = skip):**

1. **In-memory (this run)** — already staged within the current run
2. **Email** — normalized lowercase email in historical dedup records
3. **Apollo person_id** — same person already processed
4. **Domain 30-day saturation** — more than `MAX_CONTACTS_PER_DOMAIN_30D` (=5) contacts from the same email domain in the last 30 days
5. **Company per-run cap** — more than `MAX_CONTACTS_PER_COMPANY_PER_RUN` (=3) contacts from the same organization in this single run

**Commit** (`DedupMemory.commit`) is called only *after* successful contact creation so that aborted / failed contacts do not poison the dedup store. Records older than 60 days are pruned on load.

Rationale: this prevents two failure modes — (a) spamming the same company with too many simultaneous reach-outs, and (b) looking like a bot to a single domain by hammering it over time.

---

## Routing + quota enforcement

Every accepted (or review-tier, if enabled) record is routed to exactly one segment:

```
segment_key = "KSA_{industry}_{role}"
  e.g. "KSA_Construction_CEO", "KSA_Healthcare_Finance"
```

Total 5 industries × 4 roles = **20 segments**.

**Per-run quotas:**

```
quota(segment) = daily_target × INDUSTRY_DAILY_SHARE[industry] × ROLE_DAILY_SHARE[role]
```

Where `daily_target` is 80 in full execute mode and 25 in safe-execute mode.

`apollo_segment_router.enforce_quota(accepted, quotas)` then:

- Groups accepted records by segment
- Sorts within segment by composite score DESC (then quality, then freshness)
- Keeps top-N per segment (up to quota)
- **Defers** the rest — they're returned in `deferred` and simply not written this run. They'll resurface on the next run because they're not committed to dedup memory.

Effect: best fits always get the limited daily slots, oversupply segments don't steal quota from undersupply segments.

---

## List + sequence logic

### Lists (`apollo_list_manager.py`)

- One Apollo Contact List per segment: `LIST_KSA_{Industry}_{Role}`
- `ensure_list(industry, role, registry)` is idempotent — checks registry first, then Apollo's `GET /api/v1/labels`, then `POST /api/v1/labels` if missing.
- Registry cached at `scripts/prospecting/list_registry.json` so every subsequent run is one lookup, not 20 API calls.
- `add_contacts_to_list(list_id, contact_ids)` uses Apollo's bulk `/contacts/add_to_lists`.

### Sequences (`apollo_sequence_mapper.py`)

- One Apollo Sequence per segment: `SEQ_KSA_{Industry}_{Role}_3E_5D`
- **Structure:** 3 email steps, 5 days between each, with role+industry-tailored copy:

| Step | Timing | Template axis |
|------|--------|---------------|
| 1 | Day 0 | Hook — industry pain + role-specific angle |
| 2 | Day 5 | Value — concrete ROI / outcome for their role + industry |
| 3 | Day 10 | Break-up CTA — clear single ask, respectful exit |

- Copy comes from `_MESSAGE_AXES[role]` × `_INDUSTRY_HOOK[industry]` → `_render_template(industry, role, step)`.
- `map_sequence()` is idempotent — checks `sequence_registry.json` first, then Apollo `/emailer_campaigns`, then creates via POST if missing.
- **Mailbox assignment:** each sequence is created with a round-robin assigned mailbox from `MAILBOXES` (3 mailboxes → 20 sequences), persisted in `mailbox_counter.json`. Every contact enrolled in that sequence sends through that sequence's default mailbox, with an override via `send_email_from_email_account_id` on enrollment.

**Why deterministic names:** this means if you ever delete `list_registry.json` / `sequence_registry.json`, the next run will reconcile from Apollo's canonical state (list names + campaign names) — registries are caches, not sources of truth.

---

## Mailboxes + send volume

**Mailbox pool:**
- `Ragheed.a@muhide.com`
- `Ragheed.a@ratlfintech.com`
- `Ragheed@joinmuhide.com`

**Volume controls (v2.0):**

| Mode | Daily target new prospects | Steady-state sends/day | Capacity enforcement | Use case |
|------|----------------------------|------------------------|----------------------|----------|
| `dry-run` | 80 (simulated) | 0 | none | Cold validation, no Apollo writes |
| `review` | 80 (with P3 surfaced) | 0 | none | Human review before write |
| `safe-execute` | 25 | ~75 (3 steps) | none (legacy) | Warm-up phase, first 2 weeks, low-risk validation |
| `execute` | 80 | ~240 (3 steps) | none (legacy) | Production cadence at v1.0 baseline |
| `scale-execute` (v2.0) | **134** | **~400** at day 11 (steady) | **per-mailbox caps + warm-up + health gates** | True 400-emails/day production volume |
| `adaptive-execute` (v2.0) | **134** baseline | **~400** at day 11 (steady) | **per-mailbox caps + adaptive segment reallocation** | Same volume as scale-execute, plus performance-based segment rebalancing each run |

**Steady-state math (v2.0):** `sends_per_day = enrollments_per_day × SEQUENCE_EMAIL_STEPS`. With 3 steps × 5-day cadence: Day 1 = 134 sends (step 1 only), Day 6 = 268 (step 1 + 2), Day 11 onward = 402 (steady state).

**Mailbox capacity gating (scale-execute + adaptive-execute):** before each enrollment, the engine asks `apollo_mailbox_capacity.pick_mailbox_with_capacity()` for a mailbox with free daily + hourly headroom. If none has capacity, the run stops cleanly and logs `mailbox_capacity_blocked` in stats. Each mailbox follows a 14-day warm-up curve from 30 → 150/day and is auto-throttled if its bounce or reply rates trip the health thresholds.

**Adaptive reallocation (adaptive-execute only):** after computing the base segment quotas, the engine pulls rolling per-segment performance from `apollo_feedback_tracker.get_segment_stats()` and calls `adaptive_reallocate()`: top 20% segments get +30% quota (capped by `ADAPTIVE_MAX_CHANGE_PER_RUN`), bottom 20% get cut to 50% (floored by `ADAPTIVE_SEGMENT_FLOOR`). Total intake budget is preserved. Segments with < `ADAPTIVE_MIN_ENROLLMENTS_FOR_JUDGMENT` (default 30) are not judged and keep their base quota.

For v1.0 (`execute` / `safe-execute`): 80 new prospects × 3 emails per sequence × staggered 5-day cadence ≈ 240 sends/day at steady state. Remaining headroom reserved for replies, manual sends, and legacy sequences.

---

## Run modes — what actually happens

| Mode | Read Apollo? | Score? | Create Contacts? | Add to Lists? | Enroll in Sequences? | Capacity-gate? | Adaptive? | Dedup write? | Daily cap |
|------|--------------|--------|------------------|---------------|----------------------|----------------|-----------|--------------|-----------|
| `dry-run` | ✅ | ✅ | ❌ (returns `DRY_CONTACT_*` IDs) | ❌ (returns `DRY_LIST_*`) | ❌ (returns `DRY_SEQ_*`) | ❌ | ❌ | ❌ | unlimited |
| `review` | ✅ | ✅ + surfaces P3 | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | unlimited |
| `safe-execute` | ✅ | ✅ (P1 + P2) | ✅ | ✅ | ✅ | ❌ | ❌ | ✅ | **25 contacts/day** |
| `execute` | ✅ | ✅ (P1 + P2) | ✅ | ✅ | ✅ | ❌ | ❌ | ✅ | **150 contacts/day** |
| `scale-execute` (v2.0) | ✅ | ✅ (P1 + P2) | ✅ | ✅ | ✅ | ✅ | ❌ | ✅ | **134 contacts/day** → 400 sends/day |
| `adaptive-execute` (v2.0) | ✅ | ✅ (P1 + P2) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | **134 contacts/day** (± adaptive shift per segment) → 400 sends/day |

The three `DRY_*` ID families are synthetic IDs that thread cleanly through `list_manager` → `sequence_mapper` → `engine` so that the full pipeline code path is exercised in dry-run without any Apollo writes.

**Execution flow differences (v2.0 modes):**

1. Before quota planning — `_compute_volume_plan(mode)` runs: computes `plan_volume(SCALE_TARGET_SENDS_PER_DAY)` + `plan_segment_quotas(mode)`. For `adaptive-execute`, `adaptive_reallocate()` then reshapes quotas using rolling segment performance. `stats.volume_plan` captures the full plan (target sends, enrollments, ramp days, segment quotas, adaptive top/bottom/unjudged segments).
2. After sequence setup — `_validate_sequence_setup(sequence_map)` runs `validate_sequence(sid)` on every segment; segments whose sequence is broken (missing steps, wrong cadence, inactive) are **skipped** (the engine records `sequence_invalid:{segment}` in errors and continues with the rest).
3. Capacity snapshot — `all_mailbox_status()` is captured at the start of enrollment; each mailbox's daily/hourly headroom and health is logged.
4. Per-enrollment — `pick_mailbox_with_capacity(needed=1)` + `try_reserve()` gate each write. If the engine can't find capacity, the run ends cleanly (`mailbox_capacity_blocked += 1`). Each successful send emits `record_event("send", segment, sequence_id, mailbox, contact_id, meta)` into the append-only feedback log.
5. Terminal summary extended — adds `volume_plan`, `sequence_validation`, `per_mailbox_sends`, `mailbox_capacity_blocked` blocks.

---

## Commands

### First-time setup

```bash
# 1. Install deps (if you haven't for the main project)
cd "AI Sales OS"
pip install -r scripts/requirements.txt

# 2. Required env vars (scripts/.env or exported)
APOLLO_API_KEY=...
PROSPECT_OWNER_APOLLO_ID=<Ragheed's Apollo user ID>
PROSPECT_OWNER_NAME=Ragheed

# 3. Verify config loads clean
cd scripts/prospecting
python -c "import apollo_prospecting_config as c; print(c._validate_config())"
```

### Day-to-day commands

```bash
# Dry-run: full simulation, no Apollo writes
python apollo_net_new_engine.py --mode dry-run

# Dry-run one segment only (fastest way to inspect scoring output)
python apollo_net_new_engine.py --mode dry-run --industry Construction --role CEO --limit 20 --pages 2

# Review: fetch + score + surface P3 for human review (no writes)
python apollo_net_new_engine.py --mode review

# Safe execute: 25/day, real writes — use this for first 2 weeks
python apollo_net_new_engine.py --mode safe-execute

# Full execute: 150/day cap, real writes
python apollo_net_new_engine.py --mode execute

# Execute but skip sequence enrollment (useful if sequences aren't ready in Apollo UI)
python apollo_net_new_engine.py --mode execute --no-enroll

# v2.0 — Scale execute: 134/day new prospects → 400 sends/day at steady state
# Enforces per-mailbox daily/hourly capacity + warm-up + health gates
python apollo_net_new_engine.py --mode scale-execute

# v2.0 — Adaptive execute: same 134/day baseline, but rebalances quotas per segment
# from rolling performance (top 20% +30%, bottom 20% -50%) each run
python apollo_net_new_engine.py --mode adaptive-execute
```

### CLI flags

| Flag | Default | Purpose |
|------|---------|---------|
| `--mode` | `dry-run` | One of: `dry-run`, `review`, `execute`, `safe-execute`, **`scale-execute`** (v2.0), **`adaptive-execute`** (v2.0) |
| `--industry` | all | Restrict to one industry (`Construction` / `Healthcare` / `Industrial` / `Logistics` / `Financial_Services`) |
| `--role` | all | Restrict to one role (`CEO` / `Finance` / `Operations` / `Procurement`) |
| `--limit` | unlimited | Max people to score per segment (testing only) |
| `--pages` | 5 | Apollo search pages per segment (100 results/page) |
| `--no-enroll` | false | Create + add-to-list, but don't enroll in sequence |
| `--dry-run` | — | Legacy shortcut — equivalent to `--mode dry-run` |

### Exit codes

- `0` — success (all segments processed)
- `1` — hard failure (bad config, Apollo down, missing env vars)
- `2` — partial success (some segments had errors, stats still saved)

---

## Outputs

Every run produces:

```
scripts/prospecting/
├── last_prospecting_stats.json   # last run (overwritten every run — read by health_check)
├── runs/
│   └── run_2026-04-19T07-02-11.json   # timestamped archive (kept forever)
├── logs/
│   └── prospecting.log          # RotatingFileHandler, 5MB × 3 backups
├── dedup_memory.json            # persistent dedup store (60-day retention)
├── list_registry.json           # cached list_name → apollo_list_id
├── sequence_registry.json       # cached sequence_name → apollo_sequence_id
└── mailbox_counter.json         # round-robin mailbox state (legacy + v2.0 fallback)
```

**v2.0 additional artifacts (adaptive / feedback / capacity):**

```
data/stats/prospecting/
├── prospecting_events.jsonl     # append-only event log (send / reply / bounce / meeting)
├── segment_performance.json     # rolling per-segment aggregates (built on demand from events)
├── mailbox_state.json           # per-mailbox daily/hourly counters + warm-up day + health status
└── mailbox_health.json          # rolling bounce + reply rates per mailbox (throttle / pause state)
```

**`last_prospecting_stats.json` schema (v2.0):**

```
{
  "run_id": "2026-04-19T07-02-11",
  "mode": "adaptive-execute",
  "started_at": "...",
  "finished_at": "...",
  "discovery": { "segments_searched": 20, "apollo_results": 1243, "apollo_pages": 100 },
  "scoring":   { "accepted": 47, "review": 83, "rejected": 1113, "hard_fail_reasons": {...} },
  "dedup":     { "skipped_in_memory": 0, "skipped_by_email": 12, "skipped_domain_saturation": 3, "skipped_company_cap": 8 },
  "routing":   { "routed": 47, "by_segment": {...} },
  "quota":     { "kept": 134, "deferred": 22, "by_segment": {...} },
  "lists":     { "ensured": 20, "reused": 19, "created": 1 },
  "sequences": { "ensured": 20, "reused": 20, "created": 0 },
  "creation":  { "attempted": 134, "created": 132, "existing": 1, "failed": 1 },
  "enrollment": {
     "list_adds": 132,
     "sequence_enrollments": 132,
     "mailbox_capacity_blocked": 0
  },

  // v2.0 intelligence layer
  "volume_plan": {
     "mode": "adaptive-execute",
     "target_sends_per_day": 400,
     "enrollments_per_day": 134,
     "ramp_days": 10,
     "projected_sends_day_1": 134,
     "projected_sends_day_6": 268,
     "projected_sends_day_11": 402,
     "segment_quotas": { "KSA_Construction_CEO": 10, ... },
     "adaptive_applied": true,
     "adaptive_top": ["KSA_Financial_Services_Finance", ...],
     "adaptive_bottom": ["KSA_Logistics_Procurement", ...],
     "adaptive_unjudged": ["KSA_Industrial_Operations", ...]
  },
  "sequence_validation": {
     "checked": 20, "valid": 20, "invalid": 0, "skipped": 0,
     "by_segment": { "KSA_Construction_CEO": { "valid": true, "reasons": [] }, ... }
  },
  "mailbox_status": [
     { "email": "Ragheed.a@muhide.com", "daily_sent": 41, "daily_cap": 150, "hourly_sent": 5, "health": "ok", "warmup_day": 14 },
     ...
  ],
  "per_mailbox_sends": { "Ragheed.a@muhide.com": 45, "Ragheed.a@ratlfintech.com": 44, "Ragheed@joinmuhide.com": 43 },
  "errors":    []
}
```

**Feedback event schema (`prospecting_events.jsonl`, one JSON object per line):**

```
{"ts": "2026-04-19T07:02:12Z", "type": "send",
 "segment": "KSA_Construction_CEO", "sequence_id": "seq_abc",
 "mailbox": "Ragheed.a@muhide.com", "contact_id": "c_123",
 "meta": {"mode": "adaptive-execute", "tier": "P1", "score": 82, "email": "...", "domain": "..."}}
```

Events are consumed by `apollo_feedback_tracker.get_segment_stats(window_days=N)` / `get_mailbox_stats()` on demand — nothing else reads the log, so rotation is simple (truncate after N days of retention).

---

## Rollout plan (v2.0 — 5 phases)

**Phase 1 — Dry-run validation (Day 1)**

```bash
python apollo_net_new_engine.py --mode dry-run --pages 2
```

Verify:
- Scoring distribution is sane (accept rate 3–8%, reject majority)
- No hard_fail_reasons dominated by `country_mismatch` or `generic_domain` (points to bad search filters)
- All 20 segments return ≥ some candidates (any segment returning 0 = search filters off)
- Quota allocation looks right (Finance + Construction should dominate)
- Sequence validation passes for all 20 segments (no `sequence_invalid:*` in errors)

Iterate on config (industry keywords, role titles) until output looks clean. No Apollo writes occur.

**Phase 2 — Safe-execute warm-up (Week 1–2)**

```bash
python apollo_net_new_engine.py --mode safe-execute
```

- 25 contacts/day, real writes, real sequence enrollment
- No per-mailbox capacity enforcement yet (legacy behavior) — operator manually verifies each mailbox stays under its warm-up curve
- Monitor first 100 sends for bounces, spam complaints, reply quality
- If bounce rate > 2% → pause, re-examine `EMAIL_STATUS_VERIFIED` handling and generic-domain filter
- If reply rate < 1% → review segment messaging, tune `_MESSAGE_AXES` / `_INDUSTRY_HOOK`

Run once per day, ideally at 7:00 AM KSA (same cadence as main pipeline).

**Phase 3 — Execute steady (Week 3–4)**

```bash
python apollo_net_new_engine.py --mode execute
```

- 150 contacts/day cap (legacy v1.0 path)
- Continue monitoring `last_prospecting_stats.json` daily via `health_check.py` (integration hook TBD)
- Sequence enrollment → first reply → passes to main CRM pipeline (`daily_sync.py` picks up these contacts once they reply)
- **Gating criteria before Phase 4:** bounce rate < 2% sustained for 7 days, reply rate ≥ 1.5%, no mailbox in `throttled` or `paused` health state, ≥ 30 enrollments recorded per segment in the feedback log

**Phase 4 — Scale-execute (Week 5+, after Phase 3 gating passes)**

```bash
python apollo_net_new_engine.py --mode scale-execute
```

- **134 enrollments/day → 400 sends/day at steady state (day 11)**
- Per-mailbox capacity gating is now enforced: each mailbox caps at its warm-up-adjusted daily target (30 → 150/day over 14 days), with bounce 2%/3%/6% warn/throttle/pause thresholds and reply 5%/8% positive gates. The engine auto-throttles or pauses individual mailboxes as their health degrades, and stops the run cleanly if no mailbox has capacity.
- Sequence validation runs at setup — segments with broken sequences are skipped (not the full run) and surfaced in errors for manual repair.
- Every send emits an event into `prospecting_events.jsonl` for the feedback tracker.
- **Daily review:** ramp day (1 / 6 / 11+), per-mailbox daily_sent / health, any `sequence_invalid` entries, `mailbox_capacity_blocked` counter.

**Phase 5 — Adaptive-execute (Week 8+, after 30+ enrollments per segment accumulated)**

```bash
python apollo_net_new_engine.py --mode adaptive-execute
```

- Same volume as Phase 4 (134/day → 400 sends/day) **plus** adaptive per-segment reallocation each run.
- Top 20% segments (by performance score) get +30% quota; bottom 20% get -50%. Change capped at `ADAPTIVE_MAX_CHANGE_PER_RUN = 100%`, floored at `ADAPTIVE_SEGMENT_FLOOR` so no segment dies. Total intake budget preserved to within rounding.
- Segments with < 30 enrollments are marked `unjudged` and keep their base quota — protects against early noise.
- `volume_plan` block in stats captures the base quotas, the new quotas, and the top / bottom / unjudged segment lists for each run.
- **Weekly review:** review segment trajectories — which industry×role combos are consistently boosted vs. cut. Feed learnings back into `_MESSAGE_AXES` / `_INDUSTRY_HOOK` and discovery filters.

---

## Safety notes

**Hard guardrails (never override without re-reading this section):**

1. **Verified emails only.** Do not widen `EMAIL_STATUS_VERIFIED` to include `catch_all` or `estimated`. Catch-all domains *will* bounce and will burn mailbox reputation. Apollo's `verified` status is the only reliable gate.
2. **Saudi only.** The discovery filter is `person_locations=["Saudi Arabia"]`. Do not remove. The scorer re-checks this as a hard filter; both layers are redundant on purpose.
3. **Ragheed owner only.** `PROSPECT_OWNER_APOLLO_ID` must be set before any execute run. The engine will refuse to run execute mode without it.
4. **One sequence per contact per segment.** The dedup layer prevents the same person being enrolled twice. Do not manually bypass it.
5. **Never disable dedup memory pruning.** 60-day retention is calibrated to Apollo's cooldown best practice. Shorter → risk of re-enrolling bounced contacts. Longer → memory bloat.
6. **Never run `--mode execute` before at least one clean `--mode dry-run`.** The scoring config or industry keyword list can regress silently; dry-run catches it before spend.
7. **`.env` is gitignored.** Do not commit `APOLLO_API_KEY` or `PROSPECT_OWNER_APOLLO_ID`.
8. **This module does NOT write to Notion.** Notion sync happens later via the main `daily_sync.py` pipeline, which will pick up these contacts on its next run (they'll have `contact_owner_id` + prior outreach, passing the Activation-First filter from Decision #35).

**Rate limits observed:**

- Apollo `mixed_people/search`: burst 100 RPM, sustained ~60 RPM — `_apollo_request` applies exponential backoff on 429 with `Retry-After` header support
- Apollo `contacts` create: ~30 RPM safe — engine naturally paces itself via per-contact list-add + sequence-enroll sequential flow
- Mailbox send volume: each mailbox capped at ~100 sends/day by deliverability best practice. The 150/day engine cap distributed across 3 mailboxes = 50/mailbox/day, well within limits

**What to do on incidents:**

- **Apollo 429 storm:** engine retries with backoff; if errors > 10, the run aborts gracefully and saves partial stats. Re-run manually in 15 min.
- **Sequence won't accept contacts:** check `sequence_registry.json` sequence_id is still valid in Apollo UI. If sequence was deleted or re-created in Apollo, delete the relevant entry from the registry and re-run.
- **Unexpected hard_fail reason dominates:** inspect `last_prospecting_stats.json → scoring.hard_fail_reasons`. Top causes:
  - `country_mismatch` → Apollo search filter drifted (very rare) → re-check `person_locations`
  - `email_not_verified` → healthy! Apollo simply has fewer verified Saudi emails than we wanted
  - `generic_domain` → Apollo returned personal-email contacts → usually means role filter too loose, tighten titles

---

## Relationship to main AI Sales OS pipeline

```
┌─────────────────────────────┐              ┌─────────────────────────┐
│ scripts/prospecting/         │              │ scripts/core/daily_sync │
│   apollo_net_new_engine.py   │──creates──▶  │     (existing)          │
│                              │   contacts   │                         │
│  Discovers + scores + enrolls│   in Apollo  │  Syncs Apollo contacts  │
│  NEW contacts into Apollo    │   with owner │  into Notion (one-way)  │
│  Sequences.                  │  = Ragheed   │                         │
└─────────────────────────────┘              └─────────────────────────┘
           │                                              │
           ▼                                              ▼
    Apollo Contact List +                        Notion Contacts +
    Apollo Sequence enrollment                   Companies (Activation-First,
    (net-new prospects)                          picks up prospecting contacts
                                                 on their next sync)
```

- Prospecting **never writes to Notion directly.**
- Once a prospect is created in Apollo with `contact_owner_id = Ragheed`, the existing `daily_sync.py` incremental run picks them up on its next scheduled run (7:00 AM KSA). Post–Decision #35 (Activation-First), this works without prior outreach.
- Scoring and Lead Tier in Notion continues to be driven by `scripts/scoring/lead_score.py` using the normal v1.5 weights — this module's *prospecting* score is a different dimension and lives only in `last_prospecting_stats.json`.

---

## Module file map

```
scripts/prospecting/
├── __init__.py                     # exports PROSPECTING_VERSION (now "2.0.0")
├── apollo_prospecting_config.py    # all tunables, naming, mailboxes, weights
│                                   # v2.0: + SCALE_TARGET_SENDS_PER_DAY, INTAKE_PER_MODE,
│                                   #   ADAPTIVE_* knobs, mailbox health thresholds, warm-up curve
├── apollo_signal_scorer.py         # pure scoring — v2.0 refactored into 4 layers:
│                                   #   HARD FILTERS / QUALITY / INTENT / PRIORITY
├── apollo_segment_router.py        # pure: route(), plan_run_quotas(), enforce_quota()
├── apollo_list_manager.py          # Apollo lists: ensure_list(), add_contacts_to_list()
├── apollo_sequence_mapper.py       # Apollo sequences: map_sequence() + v2.0 guards:
│                                   #   validate_sequence(), repair_sequence(), verify_enrollment()
├── apollo_volume_planner.py        # v2.0 NEW — steady-state math, per-segment quota planning,
│                                   #   adaptive_reallocate() top-20%/bottom-20% rebalancing
├── apollo_mailbox_capacity.py      # v2.0 NEW — per-mailbox daily/hourly caps, warm-up curve,
│                                   #   bounce/reply health gates, pick_mailbox_with_capacity(),
│                                   #   try_reserve(), all_mailbox_status()
├── apollo_feedback_tracker.py      # v2.0 NEW — append-only event log (prospecting_events.jsonl),
│                                   #   on-demand get_segment_stats() / get_mailbox_stats(),
│                                   #   record_event("send" | "reply" | "bounce" | "meeting", ...)
├── apollo_net_new_engine.py        # orchestrator — v2.0 adds scale-execute + adaptive-execute modes,
│                                   #   _compute_volume_plan(), _validate_sequence_setup(),
│                                   #   capacity-gated enrollment, per-mailbox send tracking
└── README.md                       # this file
```

All files are thick-documented at the top; read the module docstring first before editing anything. The pure modules (config, signal_scorer, segment_router, volume_planner, feedback_tracker's aggregation helpers) have no side effects and are unit-testable. The write-path modules (list_manager, sequence_mapper, mailbox_capacity state I/O, feedback_tracker's `record_event`, and the engine itself) are the only ones that touch Apollo or disk.
