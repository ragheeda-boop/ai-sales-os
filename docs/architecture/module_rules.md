# Module Governance Rules

## 1. Orchestrator Pattern

Every multi-module domain must have ONE orchestrator module that:

- Is the **only** entry point (CLI `main()`, argparse)
- **Re-exports** all moved functions so `import module` access patterns continue working
- **Stays thin** — delegates actual work to sub-modules, keeps only high-level control flow
- Owns `logging.basicConfig()` (called once, not in sub-modules)
- Owns `SCRIPT_DIR` and any module-level config derived from `__file__`

```
✓ CORRECT: orchestrator.py (thin) → delegates → sub_module.py
✗ FORBIDDEN: Two modules both calling logging.basicConfig()
✗ FORBIDDEN: Sub-modules with their own argparse/CLI
```

**Verified in:** `meeting_tracker.py` (326 lines, 5 sub-modules), `opportunity_manager.py` (295 lines, 5 sub-modules), `core/daily_sync.py` (302 lines, 6 sub-modules), `automation/auto_tasks.py` (~540 lines, 11 sub-modules).

## 2. Import Direction Rules

```
                   ┌──────────────────┐
                   │  sub_module_a.py │◄──────┐
                   └──────────────────┘       │
                        │                     │
                        ▼                     │
                   ┌──────────────────┐       │
                   │  sub_module_b.py │───────┤
                   └──────────────────┘       │
                        │                     │
                        ▼                     │
                   ┌──────────────────┐       │
                   │  core.constants  │       │
                   │  core.notion_    │       │
                   │  helpers         │       │
                   └──────────────────┘       │
                                             │
                        ┌──────────────────┐ │
                        │  orchestrator.py │─┘
                        └──────────────────┘
                              │       ▲
                              ▼       │
                        ┌──────────────────┐
                        │  tests/*.py      │
                        └──────────────────┘
```

### Hard Rules

| Rule | Example | Status |
|------|---------|--------|
| Sub-modules may NOT import the orchestrator | `opp_fetcher.py` must NOT `import opportunity_manager` | Enforced |
| Sub-modules may import each other | `opp_stale.py → opp_fetcher.py`, `meeting_stage_updater.py → meeting_fetcher.py` | Allowed |
| Sub-modules import from `core.constants` and `core.notion_helpers` | All do | Required |
| Orchestrator imports from sub-modules | Always | Required |
| Tests import both orchestrator and sub-modules | For monkeypatching | Required |
| No `from sub_module import *` | Only explicit imports | Enforced |

### Cross-Domain Import Rules

| Domain | May Import From | May NOT Import From |
|--------|---------------|-------------------|
| `meetings/` | `core.constants`, `core.notion_helpers` | Any other domain (`automation/`, `scoring/`, etc.) |
| `core/` | Nothing (leaf dependencies) | Any domain |
| `tests/` | Any module | Other test files (no circular test deps) |

## 3. No Circular Imports

**Rule:** The import graph must be a DAG (no cycles). Verified by:

```
# From the domain root, check for cycles:
python -c "
import sys
sys.path.insert(0, 'scripts')
sys.path.insert(0, 'scripts/meetings')
import meeting_tracker, opportunity_manager, meeting_analyzer  # no ImportError
print('No circular imports')
"
```

**Known safe patterns:**
- Sub-module → core (no reverse path)
- Sub-module A → Sub-module B (no reverse path in same domain)
- Orchestrator → Sub-module (no reverse path)

**If you need cross-sub-module access**, import the function directly, not the module:
```
✓ from opp_fetcher import fetch_company_info    # [opp_stale.py]
✗ import opp_fetcher; opp_fetcher.fetch_company_info()  # Avoided in sub-modules
```

## 4. Constants Ownership

- **`core/constants.py`** is the single source of truth for all field names, thresholds, stage mappings, and tier definitions
- Sub-modules **must** import constants from `core.constants`, never redefine them
- The orchestrator re-exports constants to preserve `orchestrator.CONSTANT_NAME` access for tests

**Rule:** A constant should appear in exactly one place (core/constants.py) and be imported everywhere else.

## 5. Payload Builder Rules

Payload builder modules (`*_payloads.py`) may call Notion write functions (`create_page`, `update_page`) directly. However:

- **Dry-run guard**: Check `dry_run` before any write
- **Error wrapping**: Every write must be in try/except with a logged warning
- **Return boolean** for write operations, `Optional[str]` (page_id or None) for creates
- **No CLI logic** in payload builders (nor argparse, nor logging.basicConfig)

## 6. Regression-Test Requirements Before Refactor

Before splitting any module, regression tests must exist that:

- Cover all exported functions
- Use **no real Notion/API calls** (all mocks)
- Cover dry-run behavior (verify no writes happen)
- Cover error paths (API failure → logged error, returned sentinel)
- Cover payload shape (verify Notion field structure)
- Lock CLI argument handling (help text, default values)

**Current coverage:** 131 automation tests across auto_tasks (58 P0 + 25 P1 + 33 P2 + 15 existing), 58 meetings regression tests, 73 critical regression tests across the full system.

## 7. Runtime Artifact Rules

- **Log files** (`*.log`): Written to `scripts/meetings/`. Covered by `*.log` in `.gitignore`. Must use the `logging.FileHandler` pattern with `__file__`-relative path.
- **Stats JSON** (`last_*.json`): Overwritten each run (not appended). Written by dedicated `*_stats.py` modules. Used by CI for artifact uploads.
- **Cache files**: None in meetings domain currently. If added, follow `enrich_cache.json` pattern (dedicated cache module, documented path, `.gitignore` entry).
- **Compiled bytecode** (`__pycache__/`): Always `.gitignore`d. Not committed.

## 8. Logging Rules

- `logging.basicConfig()` called **exactly once** (in the orchestrator)
- Sub-modules create their logger via `logger = logging.getLogger(__name__)`
- Orchestrator log path uses `os.path.join(os.path.dirname(os.path.abspath(__file__)), "module.log")`
- Do NOT set level on individual loggers (let basicConfig control it)
- Use `logger.debug()`, `logger.info()`, `logger.warning()`, `logger.error()` consistently

## 9. Cache/Checkpoint Handling

No caching in the meetings domain currently. If caching is introduced:

- Use a dedicated `*_cache.py` module (not inline in a payload/fetch module)
- Document the cache file path in both the module docstring and this document
- Add the cache file path to `.gitignore`
- Include cache clear/refresh in the module's `--help`

## 10. Monkeypatching in Tests

Tests must monkeypatch **the sub-module where the function actually lives**, not the orchestrator.

```
✓ CORRECT:  monkeypatch.setattr(opp_p, "create_page", mock_fn)
            result = om.create_opportunity(...)

✗ WRONG:   monkeypatch.setattr(om, "create_page", mock_fn)  # om.create_page exists,
            result = om.create_opportunity(...)               # but called function
                                                              # uses opp_p.create_page
```

This is because Python resolves names at the module level — the sub-module has its own reference to `create_page` from `core.notion_helpers`.

## 11. Import Identity Normalization Rule

All modules in the same domain must import helper modules using the **same import path** to prevent duplicate module objects.

```
✓ CORRECT: from task_fetcher import ...      # short path — used by auto_tasks.py
            import task_fetcher as tf          # short path — used by tests

✗ WRONG:   from automation import task_fetcher  # package path — creates DIFFERENT module
            import task_fetcher                  # short path — different module object
```

**Why it matters:** Python treats `sys.modules["task_fetcher"]` and `sys.modules["automation.task_fetcher"]` as separate module objects. Monkeypatching one has no effect on the other. This causes test failures that are hard to debug.

**Rule:** 
- Helpers: import via short path (`from task_fetcher import ...`)
- Orchestrator: import helpers via short path (`from task_fetcher import ...`)
- Tests: import helpers via short path (`import task_fetcher as tf`)
- Orchestrator itself: import via package path (`from automation import auto_tasks`) because it's loaded as a package member
- If a helper is imported via short path in production code, tests must use the same short path

## 12. SSOT Reconciliation Workflow

When duplicate constants or functions exist across modules:

1. **Audit** both copies for drift (byte-for-byte comparison)
2. **Designate** one copy as canonical (SSOT)
3. **Move** the canonical copy to the designated SSOT module
4. **Update** all consumers to import from the SSOT module
5. **Delete** the duplicate from the original module
6. **Verify** all tests still pass

**Example:** `task_types.py` is the SSOT for CPS_RULES, LEGACY_RULES, OPEN_INTENT_* constants. All modules import from it. auto_tasks.py formerly defined them inline but now imports from task_types.

## 13. Phased Regression Locking Protocol

Before extracting any monolithic module:

1. **Phase P0**: Lock critical business contracts — rule functions, guard logic, channel routing
2. **Phase P1**: Lock orchestration + fetch paths — pagination, error handling, main() modes
3. **Phase P2**: Lock remaining surface — parser, grouping, edge cases, helper integrity
4. **Extract**: Only after all P0+P1+P2 tests pass

Each phase adds 25–58 tests. Extraction proceeds only after the full suite is green.

## 14. Write-Path Extraction Protocol

Write paths (functions that call Notion POST/PATCH) require extra caution:

1. **Payload snapshot tests**: Lock the exact Notion payload structure before moving the function
2. **Mock notion_request** at the function's `__globals__` level (not the orchestrator level)
3. **Do NOT change** dry-run gating behavior (keep in orchestrator)
4. **Do NOT change** error handling (log + return None/False)
5. **Do NOT change** the `rule = dict(rule)` copy pattern (prevents shared dict mutation)
6. **Preserve** any documented quirks (e.g., Call Now escalation doesn't recompute title)

## Refactor History

### 1. daily_sync.py Split (see `docs/architecture/daily_sync_refactor.md`)

**When:** Before this document.
**What:** 2000+ line `core/daily_sync.py` → orchestrator (355 lines) + 6 sync_* modules.
**Modules created:** `sync_stats.py`, `sync_apollo_client.py`, `sync_filters.py`, `sync_enrichment.py`, `sync_notion_writer.py`, `sync_dedup.py`.
**Tests:** 73 critical regression tests.
**Lines moved:** ~1650 out of 2000.

### 2. meeting_tracker.py Split

**When:** April 2026.
**What:** ~700 line `meetings/meeting_tracker.py` → orchestrator (383 lines) + 5 sub-modules.
**Modules created:** `meeting_dedup.py`, `meeting_fetcher.py`, `meeting_payloads.py`, `meeting_stage_updater.py`, `meeting_stats.py`.
**Tests:** 32 regression tests (610 lines).
**Lines moved:** ~320 out of 700.

### 3. opportunity_manager.py Split

**When:** May 2026.
**What:** 1019 line `meetings/opportunity_manager.py` → orchestrator (295 lines) + 5 sub-modules.
**Modules created:** `opp_fetcher.py`, `opp_payloads.py`, `opp_stage_updater.py`, `opp_stale.py`, `opp_stats.py`.
**Tests:** 26 regression tests (647 lines).
**Lines moved:** ~724 out of 1019.

### 4. auto_tasks.py Split (see `docs/architecture/auto_tasks_stabilization.md`)

**When:** May 8, 2026.
**What:** 1937 line `automation/auto_tasks.py` → orchestrator (~540 lines) + 11 sub-modules.
**Modules created:** `task_types.py` (constants SSOT), `task_dedup.py`, `task_orch_guard.py`, `task_rules.py`, `task_fetcher.py`, `task_company_task.py`, `task_open_intent_task.py`, `task_contact_parser.py`, `task_grouping.py`, `task_company_preload.py`.
**Tests:** 131 automation tests (58 P0 + 25 P1 + 33 P2 + 15 pre-existing).
**Lines moved:** ~1397 out of 1937.
**Phases:** 7 extraction phases across 1 day.

## Stable Contracts

**When:** May 2026.
**What:** 1019 line `meetings/opportunity_manager.py` → orchestrator (354 lines) + 5 sub-modules.
**Modules created:** `opp_fetcher.py`, `opp_payloads.py`, `opp_stage_updater.py`, `opp_stale.py`, `opp_stats.py`.
**Tests:** 26 regression tests (647 lines).
**Lines moved:** ~665 out of 1019.

## Stable Contracts

The following behaviors are protected by regression tests and must remain unchanged after any refactor:

### Meeting Tracker (32 tests)

| Contract | Test Class | What's Locked |
|----------|-----------|---------------|
| Dedup key format | `TestBuildMeetingDedupKey` | `summary_lower\|YYYY-MM-DD`, handles empty date, whitespace, Unicode |
| Create meeting payload | `TestCreateMeetingPayload` | All required Notion fields present, title truncated at 100, default type = "Discovery", company from contact, dry-run returns placeholder |
| Contact update payload | `TestUpdateContactMeetingBooked` | Fields: Meeting Booked=True, Outreach Status="Meeting Booked", Stage="Engaged"; dry-run skips API; failure returns False |
| Fetch unprocessed meetings | `TestNotionNativeProcessing` | Empty result if no DB ID; returned dict has required keys (page_id, title, type, outcome, scheduled, contact_ids, company_ids) |
| Fetch contact status | `TestNotionNativeProcessing` | Returns page_id, name, meeting_booked, outreach_status |
| Company resolution | `TestNotionNativeProcessing` | Resolves from contact relation; None if no relation |
| Company primary owner | `TestNotionNativeProcessing` | Returns owner name string |
| Company current stage | `TestNotionNativeProcessing` | Returns stage name string |
| Conflict guards | `TestConflictGuards` | Customer/Churned/Opportunity in `HIGHER_PRIORITY_STAGES`; Meeting NOT in it |
| Error handling | `TestFailureHandling` | create_page failure returns None; notion_request failure returns [] |
| Group meetings | `TestGroupMeetingsByCompany` | Grouped by company_id; meetings without company handled |
| Calendar fetch | `TestCalendarFetch` | Empty calendar returns []; no-attendee events skipped; cancelled events skipped |
| Calendar pipeline | `TestCalendarPipeline` | Duplicate detection skips; no-contact-match skips |

### Opportunity Manager (26 tests)

| Contract | Test Class | What's Locked |
|----------|-----------|---------------|
| Create opp payload | `TestCreateOpportunityPayload` | All 12+ required Notion fields present; name format "Company — Stage"; stage from highest meeting type; probability from stage |
| AI prob override | `TestCreateOpportunityPayload` | AI probability overrides stage default when higher; upgrade-only (never downgrade) |
| Decision maker | `TestCreateOpportunityPayload` | Detected from C-Suite/VP/Director/Owner/Founder/Partner seniority |
| Revenue priority | `TestCreateOpportunityPayload` | HOT → Tier 1, WARM → Tier 2, else → Tier 3 |
| Expected close | `TestCreateOpportunityPayload` | 90 days from most recent meeting |
| Dry run | `TestCreateOpportunityPayload` | Returns "dry-run-id" |
| Fetch positive meetings | `TestFetchPositiveMeetings` | Empty if no DB ID; returned dict has required keys |
| Existing opp detection | `TestFetchExistingOpportunities` | Empty if no DB ID; finds by company ID |
| Company stage guard | `TestUpdateCompanyStage` | Terminal stages skipped; regression prevented; dry-run skips API call |
| Link meeting to opp | `TestLinkMeetingToOpportunity` | Dry-run returns True; API failure returns False |
| Update contact flag | `TestUpdateContactOppCreated` | Dry-run returns True; API failure returns False |
| Stage advancement | `TestStageMapping` | All meeting types in STAGE_ADVANCE_MAP; all stages in STAGE_PROBABILITY; STALE_DEAL_DAYS > 0 |
| Failure handling | `TestFailureHandling` | create_opportunity failure returns None; API error during fetch returns [] |
| Payload snapshot | `TestSnapshotPayloads` | Discovery payload: stage=Discovery, prob=25%, health=Green, committee=1, decision_maker=False, revenue=Tier 1 |

## Remaining High-Risk Modules

Ranked by operational risk (estimated lines of untangled code, cross-cutting concerns, lack of tests):

| Rank | Module | Lines | Risk | Reason |
|------|--------|-------|------|--------|
| 1 | `automation/auto_sequence.py` | ~1200 | **High** | Apollo sequence enrollment; sender rotation; anti-ICP guards; Notion status updates; some test coverage |
| 2 | `automation/message_composer.py` | ~1500 | **High** | Email copy generation; ICP/template routing; pain segment adaptation; untested |
| 3 | `automation/channel_router.py` | ~1100 | **Medium** | 4-track channel routing; WhatsApp/phone queue; has some test coverage |
| 4 | `automation/outcome_tracker.py` | ~600 | **Medium** | 6-outcome classification; Sales Outcome tracking; DNC/Wrong Contact chains |
| 5 | `enrichment/job_postings_enricher.py` | ~500 | **Medium** | External API calls; mixed fetch/parse/write; no regression tests |
| 6 | `enrichment/analytics_tracker.py` | ~400 | **Medium** | Mixed signal extraction + Notion writes; no regression tests |
| 7 | `enrichment/ai_sales_actions_enricher.py` | ~450 | **Low-Medium** | Well-structured but untested; depends on AI responses |
| 8 | `orchestration/pipeline_orchestrator.py` | ~800 | **Medium** | Coordinates multi-step execution; moderate test coverage |
| 9 | `monitoring/health_check.py` | ~350 | **Low** | Read-only monitoring; simple structure |

**Recommended next stabilization target:** `meeting_analyzer.py` (rank #1) — it's in the meetings domain we just stabilized, is fully standalone, has no test coverage, and is the last monolithic module in this domain.

## Validation Commands

After any refactor in the meetings domain:

```bash
cd scripts

# 1. Compile check
python -m py_compile meetings/*.py

# 2. Meeting tracker regression tests
python -m pytest tests/test_meeting_tracker_regression.py -v

# 3. Opportunity manager regression tests
python -m pytest tests/test_opportunity_manager_regression.py -v

# 4. CLI sanity check
python meetings/meeting_tracker.py --help
python meetings/opportunity_manager.py --help
python meetings/meeting_analyzer.py --help

# 5. Full regression suite
python -m pytest tests/
```
