---
name: pipeline-health-monitor
description: "Monitor daily pipeline health, detect failures, and alert on anomalies in AI Sales OS. Use this skill when the user asks about pipeline status, health checks, 'did the sync run today?', 'is everything working?', error investigation, log analysis, failure detection, or wants a daily operations report. Also trigger when checking if GitHub Actions ran successfully or when reviewing last_sync_stats.json / last_action_stats.json."
---

# Pipeline Health Monitor — AI Sales OS

You monitor the operational health of the entire AI Sales OS pipeline. The system runs daily without human intervention — your job is to catch when things go wrong before anyone notices.

## Pipeline Flow (Daily at 7 AM KSA) — v8.0 Activation-First

Two sequential jobs. Each has its own 6-hour clock (total capacity ~9 hours).

**Job 1: `sync-and-score`** (timeout 5h 50min)
```
Step 1:  scripts/core/daily_sync.py --mode incremental --hours 26 --gate audit --enrich-mode missing
         (v8.0 Activation-First: owner+email gates only — no prior outreach required)
Step 2:  scripts/enrichment/ai_sales_actions_enricher.py   (continue-on-error)
Step 3:  scripts/enrichment/analytics_tracker.py --days 7  (continue-on-error)
Step 4:  scripts/automation/outcome_tracker.py --execute   (continue-on-error)
Step 5:  scripts/meetings/meeting_tracker.py --days 7      (continue-on-error)
Step 6:  scripts/meetings/opportunity_manager.py           (continue-on-error)
Step 7:  scripts/enrichment/job_postings_enricher.py --limit 50  (continue-on-error)
Step 8:  scripts/scoring/lead_score.py
Step 9:  scripts/scoring/action_ready_updater.py
Step 10: scripts/scoring/company_priority_scorer.py        (continue-on-error)
Step 11: Upload stats artifacts → passed to Job 2
```

**Job 2: `action-and-track`** (timeout 3h)
```
Step 1: scripts/automation/auto_tasks.py        (continue-on-error)
Step 2: scripts/automation/auto_sequence.py --limit 50  (continue-on-error)
Step 3: scripts/meetings/meeting_analyzer.py --limit 10  (AI-only, non-blocking)
Step 4: scripts/monitoring/health_check.py
Step 5: Upload all logs as artifacts (30-day retention)
Step 6: Notify on failure
```

Managed by `.github/workflows/daily_sync.yml` (v8.0).

## Health Check Script (`health_check.py`)

Reads stats files and checks for anomalies:

### Checks Performed

| Check | Level | Condition |
|-------|-------|-----------|
| Zero records processed | CRITICAL | created + updated = 0 |
| High duplicate rate | WARNING | duplicates/fetched > 5% |
| Failed records | WARNING | failed_contacts + failed_companies > 0 |
| Action Engine errors | WARNING | errors > 0 in action stats |
| Zero tasks created | INFO | created = 0 (may be normal) |

### Thresholds (from code)

```python
THRESHOLDS = {
    "min_records_processed": 1,
    "max_duplicate_rate": 0.05,
    "max_runtime_minutes": 60,
}
```

## Stats Files

**`last_sync_stats.json`** — Written by sync (if implemented):
```json
{
    "apollo_fetched_contacts": 150,
    "apollo_fetched_accounts": 30,
    "notion_created_contacts": 12,
    "notion_updated_contacts": 138,
    "notion_created_companies": 2,
    "notion_updated_companies": 28,
    "duplicates_prevented": 5,
    "failed_contacts": 0,
    "failed_companies": 0
}
```

**`last_action_stats.json`** — Written by auto_tasks.py:
```json
{
    "created": 42,
    "skipped_open_task": 15,
    "skipped_blocked": 3,
    "skipped_no_rule": 0,
    "errors": 0
}
```

## Log Files

All logs write to their own module subdirectory (script-relative paths, v6.2+):
- `scripts/core/daily_sync.log` — Sync execution details
- `scripts/scoring/lead_score.log` — Scoring results and distribution
- `scripts/scoring/action_ready.log` — Action Ready updates
- `scripts/automation/auto_tasks.log` — Task creation details
- `scripts/monitoring/health_check.log` — Health check results
- `scripts/enrichment/analytics_tracker.log` — Engagement sync details
- `scripts/automation/outcome_tracker.log` — Outcome loop details
- `scripts/scoring/company_priority_scorer.log` — CPS / Decision Layer details

## Baseline Metrics (March 2026)

- Total contacts: 44,875
- Total companies: 15,407
- HOT leads: 100+ (exact count unknown, has_more=True)
- Average HOT score: 93.5
- Tasks created: depends on first full run
- Daily sync volume: depends on Apollo activity

## When Investigating Issues

1. **Sync failed:** Check `daily_sync.log` for API errors, rate limits, or connection issues. Verify `APOLLO_API_KEY` is valid.
2. **Zero records:** Could be normal if no Apollo records were updated in the last 26 hours. Check if it's a weekend or holiday.
3. **High duplicates:** Check if time-window splitting triggered, or if there's a pagination issue.
4. **Task errors:** Check `auto_tasks.log` for Notion API errors. Common cause: Tasks DB Status field type mismatch.
5. **Scoring anomalies:** Check if company employee data changed, or if engagement data was overwritten.

## Commands

```bash
python scripts/monitoring/health_check.py          # run all checks
python scripts/monitoring/health_check.py --strict # exit 1 on any warning (not just critical)
```

Always follow the shared rules in `shared-sales-os-rules`.
