# Auto Tasks Stabilization — May 2026

## Timeline

| Phase | Dates | Focus | Result |
|-------|-------|-------|--------|
| Phase A | May 8 | Reconciliation + SSOT | Duplicate rule dicts unified in `task_types.py`; deprecated modules flagged |
| Phase C1 | May 8 | Rules + guard extraction | `task_orch_guard.py`, `task_rules.py` — 5 rule functions extracted |
| Phase C2 | May 8 | Fetch/dedup extraction | `task_fetcher.py` — 5 fetch functions extracted |
| Phase C2.5 | May 8 | Import normalization | Short-path imports across all helpers; module identity stabilized |
| Phase C3 | May 8 | Write-path extraction | `task_company_task.py`, `task_open_intent_task.py` — 3 write functions extracted |
| P2 Tests | May 8 | Remaining contract locking | 33 new tests for parser, grouping, remaining main() modes |
| Phase C4 | May 8 | Final orchestration extraction | `task_contact_parser.py`, `task_grouping.py`, `task_company_preload.py` — 6 functions extracted |
| Closeout | May 8 | Archive + docs | Deprecated modules archived; stabilization documented; tag created |

## Commits

| Hash | Message |
|------|---------|
| `84ad223` | test(automation): lock P0 auto task business contracts |
| `cf6ba69` | test(automation): lock auto task orchestration and fetch contracts |
| `8cbb783` | refactor(automation): extract auto task rules and orchestration guard |
| `5786ff8` | refactor(automation): extract auto task fetch and dedup helpers |
| `ed2e4ef` | test(automation): normalize task helper imports for stable module identity |
| `cb670be` | refactor(automation): extract auto task write-path helpers |
| `b39e202` | test(automation): lock remaining auto task orchestration contracts |
| `870f7af` | refactor(automation): extract auto task orchestration helpers |

## Test Growth

| Phase | Tests Added | Cumulative |
|-------|-------------|------------|
| Pre-existing automation tests | 15 | 15 |
| P0 — Business contracts | +58 | 73 |
| P1 — Orchestration + fetch | +25 | 98 |
| P2 — Remaining contracts | +33 | **131** |

Total automation-specific tests: **131** (58 + 25 + 33 + 15 pre-existing)

## Module Extraction History

| Phase | Original Lines | Extracted Module | Lines | Functions |
|-------|---------------|-----------------|-------|-----------|
| C1 | 1937 | `task_orch_guard.py` | 55 | `_is_orchestration_blocked()` |
| C1 | 1937 | `task_rules.py` | 120 | `get_rule()`, `select_contact_channel()`, `get_cps_rule()`, `get_open_intent_rule()` |
| C2 | 1937 | `task_fetcher.py` | 195 | `fetch_actionable_contacts()`, `fetch_opened_no_reply_contacts()`, `fetch_open_intent_contacts()`, `get_recent_open_intent_tasks_by_contact()`, `mark_overdue_tasks()` |
| C3 | 1937 | `task_company_task.py` | 178 | `build_company_context()`, `create_company_task()` |
| C3 | 1937 | `task_open_intent_task.py` | 136 | `create_open_intent_task()` |
| C4 | 1937 | `task_contact_parser.py` | 100 | `extract_contact_info()` |
| C4 | 1937 | `task_grouping.py` | 29 | `group_contacts_by_company()` |
| C4 | 1937 | `task_company_preload.py` | 225 | `preload_company_owners()`, `preload_company_ai_fields()`, `preload_company_cps()`, `fetch_company_primary_owner()` |

## Architecture Before/After

### Before
```
auto_tasks.py (1937 lines — monolithic)
├── 19 rule dicts + constants (inline)
├── 21 functions (fetch, parse, group, write, orchestrate)
├── 6 CLI flags
├── 8-step main loop
└── stats + logging
```

### After
```
auto_tasks.py (~540 lines — orchestrator only)
├── Imports from 11 helper modules
├── CLI parsing + step routing
├── Stats aggregation + summary
└── Main orchestration loop

Helpers (11 active + 1 retained):
├── task_types.py          — Rule constants SSOT
├── task_dedup.py          — Company-level dedup
├── task_orch_guard.py     — Pipeline orchestration guard
├── task_rules.py          — Rule selection + channel routing
├── task_fetcher.py        — Notion fetch (Action Ready, OI, overdue)
├── task_company_task.py   — Company task write
├── task_open_intent_task.py  — Open-Intent task write
├── task_contact_parser.py    — Contact page field parsing
├── task_grouping.py          — Company-based contact grouping
├── task_company_preload.py   — Company data preload (batch)
└── task_dedup.py             — Company-level dedup (canonical)

Deprecated (archived to _deprecated/):
├── cps_task_creator.py
├── open_intent_task_creator.py
└── task_payload_builder.py
```

## Remaining Orchestrator Responsibilities

1. **CLI** — argparse with 5 flags: `--dry-run`, `--limit`, `--mark-overdue`, `--skip-open-intent`, `--only-open-intent`
2. **Step 0** — `mark_overdue_tasks()`
3. **Step 1** — `fetch_actionable_contacts()`
4. **Step 2** — `extract_contact_info()` + filter (DNC, orch guard, score gate)
5. **Step 3** — `group_contacts_by_company()`
6. **Step 4** — `get_companies_with_open_tasks()` (dedup)
7. **Step 4b** — Inline per-company preload (owner + AI + CPS) — N+1 pattern
8. **Step 5** — CPS-driven company task creation loop
9. **Step 6** — WhatsApp follow-up for opened-no-reply (Rule 3)
10. **Step 7** — V12 Open Intent per-contact task creation
11. **Stats** — 24-key accumulator + JSON file save
12. **Summary** — Console log of all stat counters

## Legacy Behaviors Intentionally Preserved

- **Call Now escalation**: `task_type` changes to "Urgent Call" but `title` is NOT recomputed (uses original template)
- **Step 4b N+1 preload**: Main() fetches each company individually via GET (batch preload functions exist in `task_company_preload.py` but are unused)
- **Stats file save errors**: Silently swallowed (`except Exception: pass`)
- **Dry-run gating**: Lives in `main()`, not in task creation functions
- **Inline rule dict mutation**: `dict(rule)` shallow copy used; original CPS_RULES unchanged

## Deprecated Modules Status

| Module | Lines | Archived To | Reason |
|--------|-------|-------------|--------|
| `cps_task_creator.py` | 707 | `_deprecated/cps_task_creator.py` | All 14 functions exist in canonical helpers |
| `open_intent_task_creator.py` | 342 | `_deprecated/open_intent_task_creator.py` | All 5 functions exist in canonical helpers |
| `task_payload_builder.py` | 91 | `_deprecated/task_payload_builder.py` | Abstraction incompatible with actual write paths |

All 3 are no longer runtime dependencies. `test_task_rules.py` updated to import from `auto_tasks` re-exports.

## Known Risks

1. **Step 4b N+1 pattern**: Main() fetches each company individually (one GET per company). Batch preload functions exist but are not wired in. Not a bug — performance concern for large batches.
2. **Main() untested at full-run level**: 18 P2 tests cover specific modes but no test runs main() end-to-end with real downstream calls. All mocks are at the function level.
3. **Step 4b inline code**: Duplicated from batch preload functions. If batch preload is adopted, this code becomes dead.
4. **Stats file I/O**: Uncovered by tests. Error handling is silent.

## Future Optimization Opportunities

1. **Wire batch preload**: Replace Step 4b N+1 with `preload_company_owners()` + `preload_company_ai_fields()` + `preload_company_cps()`
2. **Extract main() step functions**: Each Step (0-7) could become a named function for testability
3. **Legacy fallback removal**: Once all companies have CPS data, `LEGACY_RULES` and `get_rule()` can be removed
4. **Deprecated module deletion**: After 30-day audit window, delete `_deprecated/` entirely
