# Meetings Domain Architecture

## Overview

The meetings domain (14 modules, 2,768 lines) manages the full meeting lifecycle: creating meeting records from calendar events, processing Notion-native meetings, analyzing meeting notes via AI, and converting positive meetings into pipeline opportunities. It spans three orchestrators — `meeting_tracker.py`, `meeting_analyzer.py`, and `opportunity_manager.py` — each delegating to focused sub-modules.

## Domain Structure

```
scripts/meetings/
├── meeting_tracker.py        (383 lines)  — Orchestrator: Notion + Calendar meeting processing
├── meeting_fetcher.py        (400 lines)  — Notion/Google Calendar data fetching
├── meeting_payloads.py       (123 lines)  — Meeting/contact Notion payload builders
├── meeting_stage_updater.py  (117 lines)  — Company stage propagation, owner assignment
├── meeting_dedup.py          ( 12 lines)  — Calendar meeting dedup key generator
├── meeting_stats.py          ( 21 lines)  — Stats JSON persistence
├── meeting_analyzer.py       (581 lines)  — AI-powered meeting analysis (standalone)
├── opportunity_manager.py    (354 lines)  — Orchestrator: opportunity creation/advancement
├── opp_fetcher.py            (289 lines)  — Meeting/company/contact/opportunity fetching
├── opp_payloads.py           (199 lines)  — Opportunity Notion payload builders
├── opp_stage_updater.py      (140 lines)  — Stage advancement + company propagation
├── opp_stale.py              (128 lines)  — Stale deal detection + task creation
├── opp_stats.py              ( 21 lines)  — Stats JSON persistence
└── __init__.py               (  0 lines)  — Package marker
```

## Module Responsibilities

### Meeting Tracker Sub-domain

| Module | Responsibility | Externally Visible |
|--------|---------------|-------------------|
| `meeting_tracker.py` | CLI entry point, orchestrates Notion-native + Calendar pipelines | `main()`, `process_notion_meetings()`, `process_calendar_events()` |
| `meeting_fetcher.py` | Fetches from Notion (unprocessed meetings, contact status, company info) and Google Calendar (events via API) | 9 fetch/resolve functions |
| `meeting_payloads.py` | Builds Notion create/update payloads for meetings and contacts | `create_meeting_from_event()`, `update_contact_meeting_booked()` |
| `meeting_stage_updater.py` | Auto-links company to meeting, updates Company Stage with priority guard, assigns Meeting Owner | 3 update functions + `HIGHER_PRIORITY_STAGES` |
| `meeting_dedup.py` | Generates dedup key from summary + date | `build_meeting_dedup_key()` |
| `meeting_stats.py` | Persists run stats to `last_meeting_tracker_stats.json` | `save_meeting_stats()` |

### Opportunity Manager Sub-domain

| Module | Responsibility | Externally Visible |
|--------|---------------|-------------------|
| `opportunity_manager.py` | CLI entry point, orchestrates creation/advancement/stale detection | `main()`, `group_meetings_by_company()` |
| `opp_fetcher.py` | Fetches positive meetings without opp, company info, contact info, existing opps, open opps | 5 fetch functions |
| `opp_payloads.py` | Builds Notion create/update payloads for opportunities and links | `create_opportunity()`, `link_meeting_to_opportunity()`, `update_contact_opportunity_created()` |
| `opp_stage_updater.py` | Updates Company Stage with conflict guards, advances opp stage, updates stakeholders | 3 update functions |
| `opp_stale.py` | Detects deals inactive for 14+ days, creates follow-up tasks | `detect_stale_deals()`, `create_stale_deal_task()` |
| `opp_stats.py` | Persists run stats to `last_opportunity_stats.json` | `save_opportunity_stats()` |

### Meeting Analyzer (Standalone)

| Module | Responsibility | Notes |
|--------|---------------|-------|
| `meeting_analyzer.py` | Reads unanalyzed meetings, submits notes to Claude API, writes structured output back | No sub-modules; ~580 lines, candidate for future refactor |

## Execution Flows

### Meeting Tracker (Notion-native)

```
CLI: python meeting_tracker.py [--dry-run] [--days 7] [--limit 50]
  │
  ├── 1. fetch_unprocessed_meetings(days)           [meeting_fetcher]
  │      └── Notion Meetings DB query (last N days)
  │
  └── 2. For each meeting:
         ├── auto_link_company_on_meeting()          [meeting_stage_updater]
         │    └── resolve_company_from_contact()     [meeting_fetcher]
         │    └── update_page (write Company link)   [notion_helpers]
         │
         ├── update_company_stage_to_meeting()       [meeting_stage_updater]
         │    └── fetch_company_current_stage()      [meeting_fetcher]
         │    └── skip if HIGHER_PRIORITY_STAGES
         │    └── update_page (Company Stage)        [notion_helpers]
         │
         ├── assign_meeting_owner()                  [meeting_stage_updater]
         │    └── fetch_company_primary_owner()     [meeting_fetcher]
         │    └── update_page (Meeting Owner)        [notion_helpers]
         │
         └── For each linked contact:
              ├── fetch_contact_meeting_status()     [meeting_fetcher]
              └── update_contact_meeting_booked()    [meeting_payloads]
                   └── update_page (Contact fields)  [notion_helpers]
```

### Meeting Tracker (Calendar)

```
CLI: python meeting_tracker.py --calendar [--days 7] [--limit 50]
  │
  ├── 1. preload_contact_emails()                   [meeting_fetcher]
  │      └── Notion Contacts DB → {email: contact}
  │
  ├── 2. preload_existing_meetings()                [meeting_fetcher]
  │      └── Notion Meetings DB → set(title_lower)
  │
  ├── 3. get_calendar_service()                     [meeting_fetcher]
  │      └── Google Calendar API auth
  │
  ├── 4. fetch_calendar_events(service, days)       [meeting_fetcher]
  │      └── Google Calendar API → events[]
  │
  └── 5. For each event:
         ├── Match attendee emails to contacts
         ├── build_meeting_dedup_key()              [meeting_dedup]
         ├── create_meeting_from_event()            [meeting_payloads]
         │    └── create_page (Meeting record)      [notion_helpers]
         └── update_contact_meeting_booked()        [meeting_payloads]
              └── update_page (Contact fields)      [notion_helpers]
```

### Opportunity Manager

```
CLI: python opportunity_manager.py [--dry-run] [--limit 50] [--stale-only]
  │
  ├── Part 1: Positive Meetings → Opportunities
  │   │
  │   ├── 1. fetch_positive_meetings_without_opportunity()   [opp_fetcher]
  │   │
  │   ├── 2. group_meetings_by_company()                     [orchestrator]
  │   │      └── Resolves company from contact if needed     [notion_request]
  │   │
  │   ├── 3. fetch_existing_opportunities_for_companies()    [opp_fetcher]
  │   │
  │   └── 4. For each company:
  │          ├── fetch_contact_info() per stakeholder        [opp_fetcher]
  │          │
  │          ├── IF existing opp exists:
  │          │   ├── advance_opportunity_stage()             [opp_stage_updater]
  │          │   ├── update_opportunity_stakeholders()       [opp_stage_updater]
  │          │   ├── link_meeting_to_opportunity()           [opp_payloads]
  │          │   └── update_contact_opportunity_created()    [opp_payloads]
  │          │
  │          └── ELSE create new opp:
  │              ├── fetch_company_info()                    [opp_fetcher]
  │              ├── create_opportunity()                    [opp_payloads]
  │              │    └── AI close probability override (Reply Intelligence)
  │              ├── link_meeting_to_opportunity()           [opp_payloads]
  │              ├── update_contact_opportunity_created()    [opp_payloads]
  │              └── update_company_stage_to_opportunity()   [opp_stage_updater]
  │                   └── Conflict guard: terminal stages + regression check
  │
  └── Part 2: Stale Deal Detection
      │
      ├── 1. fetch_open_opportunities()                     [opp_fetcher]
      │
      └── 2. detect_stale_deals(opps, dry_run)              [opp_stale]
           ├── Health: Green → Yellow after 14+ days idle
           └── create_stale_deal_task()                     [opp_stale]
                ├── fetch_company_info()                    [opp_fetcher]
                └── create_page (Task record)               [notion_helpers]
```

### Meeting Analyzer

```
CLI: python meeting_analyzer.py [--dry-run] [--days 7] [--limit 10]
  │
  ├── 1. fetch_unanalyzed_meetings(days)              [in-module]
  │      └── Meetings with notes but no Outcome
  │
  └── 2. For each meeting:
         ├── analyze_meeting_with_claude()             [in-module]
         │    └── POST to Claude API → structured JSON
         ├── update_meeting_with_analysis()            [in-module]
         │    └── Write Outcome, Takeaways, Decision, Next Steps
         ├── update_contact_from_analysis()            [in-module]
         │    └── Stage, Last Contacted, Contact Responded
         └── create_follow_up_task()                   [in-module]
              └── Only if analysis recommends it
```

## Stage Propagation Flow

```
Meeting Booked
  └── Contact: Meeting Booked=True, Outreach Status="Meeting Booked", Stage="Engaged"
  └── Company: Stage → "Meeting" (unless higher priority: Opportunity/Customer/Churned)

Positive Meeting Outcome (no existing opp)
  └── Create Opportunity (Stage from highest meeting type via STAGE_ADVANCE_MAP)
  └── Company: Stage → "Opportunity" (unless terminal or regression)

Positive Meeting Outcome (existing opp)
  └── Advance Opportunity Stage (if meeting type maps to higher stage)
  └── Update stakeholder count
  └── Contact: Opportunity Created=True

Meeting Type → Stage Mapping (STAGE_ADVANCE_MAP):
  "Discovery" → "Discovery"
  "Demo"      → "Proposal"
  "Proposal"  → "Negotiation"
```

## Dependency Graph

```
core.constants  ─────────────────────────────────────────────────┐
core.notion_helpers  ───────────────────────────────────────────┐│
                                                                ▼▼
     ┌──────────────────────────────────────────────────────────────────┐
     │                    opportunity_manager.py                       │
     │                    (orchestrator, 354 lines)                    │
     └──┬──────────┬──────────┬──────────┬──────────┬──────────────────┘
        │          │          │          │          │
        ▼          ▼          ▼          ▼          ▼
   opp_fetcher  opp_payloads  opp_stage  opp_stale  opp_stats
   (289)        (199)         _updater   (128)      (21)
                               (140)        │
                                │           └──> opp_fetcher
                                │
     ┌──────────────────────────────────────────────────────────────────┐
     │                    meeting_tracker.py                            │
     │                    (orchestrator, 383 lines)                    │
     └──┬──────────┬──────────┬──────────┬────────────┬────────────────┘
        │          │          │          │            │
        ▼          ▼          ▼          ▼            ▼
   meeting_     meeting_    meeting_    meeting_     meeting_
   fetcher      payloads    stage_      dedup        stats
   (400)        (123)       updater     (12)         (21)
                             (117)         │
                └──────────────┘           │
                     ▲                     │
                     └── meeting_fetcher   │
                                           │
     ┌──────────────────────────────────────────────────────────────────┐
     │                    meeting_analyzer.py                          │
     │                    (standalone, 581 lines)                     │
     │                    No intra-domain imports                     │
     └──────────────────────────────────────────────────────────────────┘

     ┌──────────────────────────────────────────────────────────────────┐
     │                    tests/                                       │
     │  test_meeting_tracker_regression.py (610 lines, 32 tests)      │
     │  test_opportunity_manager_regression.py (647 lines, 26 tests)  │
     └──────────────────────────────────────────────────────────────────┘
```

## Runtime Artifacts

All artifacts write to `scripts/meetings/` (same directory as the module):

| Artifact | Producer | Format | Preserved in CI |
|----------|----------|--------|-----------------|
| `meeting_tracker.log` | `meeting_tracker.py` | Append log | Yes |
| `opportunity_manager.log` | `opportunity_manager.py` | Append log | Yes |
| `meeting_analyzer.log` | `meeting_analyzer.py` | Append log | Yes |
| `last_meeting_tracker_stats.json` | `meeting_stats.py` | JSON (overwrite) | Yes |
| `last_opportunity_stats.json` | `opp_stats.py` | JSON (overwrite) | Yes |

## Cross-Domain Boundaries

The meetings domain does NOT import from `automation/`, `scoring/`, `governance/`, `enrichment/`, `orchestration/`, or `learning/`. It depends only on `core.constants` and `core.notion_helpers`. External consumption is limited to:

- **CLI execution** via `.github/workflows/daily_sync.yml`
- **Test imports** from `scripts/tests/`
