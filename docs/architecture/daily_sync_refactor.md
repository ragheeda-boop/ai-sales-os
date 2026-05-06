# daily_sync.py Surgical Refactor — Architecture Note

## Why We Split daily_sync.py

`daily_sync.py` grew to 2000+ lines, mixing CLI, Apollo client, filters, enrichment, Notion writes, and checkpoint logic. This made it hard to maintain, test, and review.

**Goal**: Extract modules surgically (no business logic changes) so `daily_sync.py` becomes a thin CLI/orchestrator.

---

## New Module Responsibilities

| Module | Lines | Responsibility |
|--------|-------|----------------|
| `core/sync_stats.py` | ~127 | `SyncStats` class + `save_checkpoint()` / `load_checkpoint()` |
| `core/sync_apollo_client.py` | ~337 | Apollo API requests, pagination, `fetch_updated_*()` / `fetch_all_*()` |
| `core/sync_filters.py` | ~89 | Owner/email gates, `filter_qualified_contacts()`, `_contact_has_email_sent()` |
| `core/sync_enrichment.py` | ~406 | Apollo enrichment, cache logic, `enrich_accounts_from_apollo()` |
| `core/sync_notion_writer.py` | ~745 | Notion payload formatting, `sync_companies()`, `sync_contacts()` |
| `core/sync_dedup.py` | ~40 | Checkpoint save/load/clear, `CHECKPOINT_FILE` path |

**`core/daily_sync.py`** (355 lines) — CLI argument parsing + orchestrator only.

---

## Import Direction Rule

```
✓ CORRECT:
daily_sync.py  →  imports from sync_stats, sync_apollo_client, sync_filters, etc.
sync_* modules  →  import from constants.py, notion_helpers.py, each other (NOT daily_sync.py)

✗ FORBIDDEN:
sync_* modules importing daily_sync.py (causes circular imports)
```

**Rule**: `daily_sync.py` is the only orchestrator. All `sync_*` modules must be independently importable.

---

## Behavior That Must Remain Unchanged

- **CLI flags**: `--mode`, `--hours`, `--days`, `--gate`, `--enrich-mode`, `--enrich-limit`, `--dry-run`, `--max-contacts`
- **Stats JSON shape**: `SyncStats.summary()` output format
- **Checkpoint path**: `backfill_checkpoint.json` (in `sync_dedup.py`)
- **Dry-run behavior**: Log actions without API/Notion writes
- **Logging**: Log file at `scripts/core/daily_sync.log`
- **Cache paths**: `enrich_cache.json` (in `sync_enrichment.py`)
- **Thread pool**: `max_workers=3` (from `constants.MAX_WORKERS`)

---

## How to Validate Future Edits

After any change to `core/daily_sync.py` or `core/sync_*.py`:

```bash
# 1. Compile check (syntax errors)
cd scripts
python -m py_compile core/*.py

# 2. Regression tests (behavior preservation)
python -m pytest tests/test_regression_critical.py -v

# 3. CLI sanity check
python core/daily_sync.py --help
```

All 3 must pass before committing.

---

## Known Risks

- **Low**: New module structure requires maintaining correct import direction (sync_* → NOT daily_sync)
- **Low**: `MAX_WORKERS` and `DEFAULT_ENRICH_LIMIT` moved to `constants.py` (were local in daily_sync.py)
- **None**: All behavior verified identical via 73 regression tests

---

## Quick Reference

```
daily_sync.py (orchestrator)
  ├── sync_stats.py          (SyncStats)
  ├── sync_apollo_client.py  (Apollo API + pagination)
  ├── sync_filters.py        (owner/email gates)
  ├── sync_enrichment.py     (enrichment + cache)
  ├── sync_notion_writer.py  (Notion payloads + sync)
  └── sync_dedup.py          (checkpoint save/load)
```
