# HOT Lead Escalation Layer (v1.0)

Standalone module for detecting HOT buying signals and routing them to the
fastest-possible response path. Lives alongside — and deliberately separate
from — the main scoring/action engines so that urgent buying signals can
bypass normal daily-cycle SLAs.

## Why this exists

`scripts/scoring/lead_score.py` and `scripts/scoring/company_priority_scorer.py`
operate on aggregate signals and run once per day. When a contact sends a
pricing question, a meeting request, or starts opening every email in a
sequence, waiting 24 hours to produce an "Urgent Call" task is too slow.

The Escalation Layer is a **real-time overlay** that watches for these
signals and, within minutes, either:

1. **Creates a HOT Notion task** (priority-task path)
2. **Pushes to a manual outreach queue** (WhatsApp/phone/email)
3. **Queues a meeting acceleration event** (consumed by `meeting_tracker`)

It does NOT replace the daily scoring pipeline — it runs in parallel.

## Flow

```
signal bundles ──► hot_lead_detector ──► escalation_policy ──► escalation_router
                       (tier + score)       (stop/pause/keep)      (path + channel)
                                                                         │
                                                                         ▼
                                                                 escalation_queue
                                                              (dedup + persist + events)
                                                                         │
                       ┌─────────────────────────────────────────────────┼─────────────────────────────────────────────────┐
                       ▼                                                 ▼                                                 ▼
              Path 1: Priority Task                              Path 2: Manual Outreach                          Path 3: Meeting Accelerate
              (escalation_engine creates                          (JSON+CSV queue files in                         (event written; meeting_tracker
               Notion Task)                                        data/queues/escalation/)                         consumes — single-writer for
                                                                                                                    Meeting DB)
```

## Files

| File | Role |
|---|---|
| `escalation_config.py` | All tunables: tier thresholds, SLA minutes, expiry hours, path/channel preferences, Notion task shape, event-log + state paths |
| `hot_lead_detector.py` | Pure scoring + tier classification. Weighted aggregate → H1 (≥80) / H2 (≥60) / H3 (≥40) |
| `escalation_policy.py` | Given (tier, intent, in_sequence), returns {verdict: stop / pause / keep, reason} for the Apollo sequence |
| `escalation_router.py` | Picks the Path (1/2/3) and Channel (email/phone/whatsapp) via first-match rules. Returns a RoutedAction |
| `escalation_queue.py` | Single-writer persistence. Writes channel queues, state file, and appends every action to the event log. Implements 24h dedup |
| `escalation_engine.py` | Orchestrator. Threads detector → policy → router → queue, creates Notion tasks, emits meeting events |
| `escalation_stats.py` | Rolling-window observability. Reads event log + state → volume / tier / path / channel / SLA compliance / dedup report |

## Tier / SLA / expiry

| Tier | HOT score | SLA | Expiry | Meaning |
|---|---|---|---|---|
| **H1** | ≥ 80 | 15 min | 2 h | Buying signal — respond immediately |
| **H2** | ≥ 60 | 60 min | 6 h | Strong interest — respond within hour |
| **H3** | ≥ 40 | 480 min (8h) | 24 h | Early interest — respond today |

Below 40 → not HOT, skipped entirely. Daily scoring still picks these up.

## Path selection (router)

Top-down, first-match-wins:

1. **Path 3 (Meeting Accelerate)** — `reply_intent == "meeting_request"` OR already in Meeting stage
2. **Path 1 (Priority Task)** — tier = H1 or H2 AND a task owner exists
3. **Path 2 (Manual Outreach)** — everything else (tier H3, no owner, or WhatsApp preferred)

Channel within each path resolves: `contact_channels.phone` > `whatsapp` > `email`.

## Sequence policy (policy layer)

Intent + tier → verdict:

| Intent | H1 | H2 | H3 |
|---|---|---|---|
| `meeting_request` | STOP | STOP | PAUSE |
| `pricing_request` | STOP | PAUSE | KEEP |
| `buying_question` | STOP | PAUSE | KEEP |
| `not_interested` | STOP | STOP | STOP |
| `wrong_contact` | STOP | STOP | STOP |
| (other / no intent) | PAUSE | KEEP | KEEP |

**STOP** = remove from Apollo sequence. **PAUSE** = hold 7 days. **KEEP** = no change.
Applied by the caller — the escalation layer only decides; it does not call Apollo.

## Dedup

A single contact cannot be escalated twice within `ESCALATION_DEDUP_HOURS` (24h
default). Dedup is keyed on `contact_id` and checked at two points:

1. `escalation_engine` — before any policy/routing work
2. `escalation_queue.enqueue_actions` — before any write

State stored in `data/stats/escalation/escalation_state.json`. Every decision is
appended to `data/logs/prospecting/prospecting_events.jsonl` — the same
single-writer log used by the net-new prospecting pipeline — so stats,
SLA pairing, and downstream consumers all read from one source of truth.

## Integration points (single-writer rules)

| Writer | Writes to | Reader/consumer |
|---|---|---|
| `escalation_engine` (Path 1) | Notion Tasks DB (new task) | `auto_tasks` never touches these (distinct `Automation Type = "HOT Escalation"`) |
| `escalation_engine` (Path 3) | `meeting_acceleration_queued` event | `meetings/meeting_tracker` consumes; escalation itself **never writes Meetings DB** |
| `escalation_queue` | channel queues + state + event log | `escalation_stats` reads all three for rollup |
| `meeting_tracker` | Meetings DB | remains the single writer for that DB |

## Commands

```bash
# Self-tests (no side effects, isolated tempdir)
python escalation/hot_lead_detector.py --self-test
python escalation/escalation_policy.py --self-test
python escalation/escalation_router.py --self-test
python escalation/escalation_queue.py --self-test
python escalation/escalation_stats.py --self-test
python escalation/escalation_engine.py --self-test

# Dry-run from a bundles JSON file (no Notion writes, no queue persistence)
python escalation/escalation_engine.py --input bundles.json

# Execute (creates Notion tasks, writes queue files, persists state)
python escalation/escalation_engine.py --input bundles.json --execute

# Observability (last 7 days)
python escalation/escalation_stats.py --days 7
python escalation/escalation_stats.py --days 30 --export
```

## Signal bundle shape

The engine ingests a list of "bundles" — one per candidate contact. Minimum
fields for detection:

```json
{
  "contact_id":        "apollo_or_notion_id",
  "contact_name":      "Full Name",
  "contact_page_id":   "notion_page_id (optional)",
  "company_page_id":   "notion_page_id (optional)",
  "title":             "Chief Financial Officer",
  "seniority":         "c_suite | vp | director | head | manager | intern",
  "role":              "cfo | ceo | head_sales | vp_finance | ...",
  "industry":          "banking | fintech | retail | ...",
  "employee_count":    8000,

  "reply_intent":      "meeting_request | pricing_request | buying_question | not_interested | wrong_contact | null",
  "reply_intent_confidence": 0.95,
  "reply_received_at": "ISO 8601",
  "replied":           true,
  "email_open_count":  4,
  "repeated_engagement_detected": true,
  "last_engaged_at":   "ISO 8601",

  "in_sequence":       true,
  "sequence_name":     "SEQ_KSA_...",
  "stop_sequence":     false,
  "pause_sequence":    false,

  "contact_channels":  {
    "email":    "name@company.com",
    "phone":    "+9665...",
    "whatsapp": "+9665..."
  },
  "contact_owner":     "Ragheed",
  "company_owner":     "Ragheed"
}
```

`--live` (fetch bundles directly from Notion) is not yet wired — use
`--input` with a JSON file for now.

## Safety invariants

1. **Dry-run is the default.** No writes without `--execute`.
2. **Dedup is always on.** 24h window per contact, both at engine and queue layers.
3. **Never a second writer.** Meetings DB is always `meeting_tracker`. Escalation emits events only.
4. **Path selection is deterministic.** First-match-wins, no ML / no heuristics requiring training data.
5. **All decisions are logged.** Every detection/skip/route/enqueue/task-creation/meeting-queue emits a JSONL event for stats and audit.
6. **Self-tests run against isolated tempdirs.** Production state is never touched during `--self-test`.

## Status

v1.0 built 2026-04-19. All 7 modules self-test green:

- `hot_lead_detector.py` ✅
- `escalation_policy.py` ✅
- `escalation_router.py` ✅
- `escalation_queue.py` ✅ (7/7)
- `escalation_stats.py` ✅ (5/5)
- `escalation_engine.py` ✅ (6/6)

Not yet wired into GitHub Actions or any scheduled job — manual invocation via
`--input` file for early validation. `--live` mode (query Notion for candidate
contacts) is the next build. No CLAUDE.md Decision entry yet — add when the
layer moves into production use.
