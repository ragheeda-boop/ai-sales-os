# GitHub Setup Guide — AI Sales OS v8.3

**Last updated:** 2026-04-18 | **Workflow version:** v8.3 | **Target:** fresh clone → daily pipeline running in GitHub Actions

This guide walks through the full setup from an empty GitHub repo to the daily automated pipeline running at 07:00 KSA. Prior versions referenced the obsolete `💻 CODE/Phase 3 - Sync/` layout — the modular `scripts/` structure has been canonical since v6.0.

---

## 1. Create the GitHub Repository

Create a new private repository on GitHub (e.g., `ragheeda-boop/ai-sales-os`). Do not initialize with README / .gitignore / license — we have our own.

## 2. Initialize Local Git

From the project root (`AI Sales OS/`):

```bash
# Only if starting from scratch; skip if this repo is already a git worktree
git init -b main
git config user.name "Ragheed"
git config user.email "ragheedalmadani@gmail.com"
git remote add origin https://github.com/<YOUR_ORG>/<YOUR_REPO>.git
```

## 3. First Commit

The repo uses a clean modular structure. Add everything except secrets:

```bash
git add CLAUDE.md README.md .gitignore
git add .github/
git add scripts/
git add dashboards/
git add pipelines/
git add docs/
git add commands/
git add presentations/
git add assets/
git add data/mapping/ data/imports/    # structured data, no logs

# DO NOT add:
# - scripts/.env  (secrets)
# - scripts/**/*.log (runtime logs)
# - data/logs/ (runtime logs)
# - data/snapshots/ (large point-in-time JSON)
# - data/checkpoints/ (backfill state)

git commit -m "Initial commit: AI Sales OS v8.3"
git push -u origin main
```

## 4. Configure GitHub Secrets

Go to `Settings → Secrets and variables → Actions → New repository secret` and add:

| Secret | Required | Purpose |
|---|---|---|
| `APOLLO_API_KEY` | ✅ Yes | Apollo.io API authentication |
| `NOTION_API_KEY` | ✅ Yes | Notion integration token |
| `NOTION_DATABASE_ID_CONTACTS` | ✅ Yes | Contacts database |
| `NOTION_DATABASE_ID_COMPANIES` | ✅ Yes | Companies database |
| `NOTION_DATABASE_ID_TASKS` | ✅ Yes | Tasks database (Action Engine target) |
| `NOTION_DATABASE_ID_MEETINGS` | ✅ Yes | Meetings database |
| `NOTION_DATABASE_ID_OPPORTUNITIES` | ✅ Yes | Opportunities database |
| `NOTION_DATABASE_ID_LEAD_INBOX` | Optional | Required only if running `lead_inbox_mover.py` via workflow |
| `ANTHROPIC_API_KEY` | Optional | Required for `meeting_analyzer.py` AI step; step is skipped if absent |

The workflow reads these via `${{ secrets.NAME }}` and passes them as env vars.

## 5. Enable GitHub Actions

Go to `Actions` tab → if disabled, click "I understand my workflows, enable them". The workflow `.github/workflows/daily_sync.yml` will appear as **"🔄 Apollo → Notion Daily Pipeline v8.3"**.

## 6. Manual First Run (Recommended)

Before the cron schedule fires, trigger the workflow manually to verify everything works:

`Actions → 🔄 Apollo → Notion Daily Pipeline v8.3 → Run workflow`

Inputs:

| Input | Recommended first run |
|---|---|
| `sync_mode` | `incremental` |
| `run_lead_score` | `yes` |
| `run_action_engine` | `yes` |
| `run_sequences` | `no` (disable until you're happy with scoring) |
| `enrich_mode` | `missing` |

## 7. Daily Schedule

After the first successful manual run, the workflow runs automatically every day at **07:00 KSA (04:00 UTC)** via cron `0 4 * * *`.

Weekly calibration runs Sundays at the same time via `needs: action-and-track + if: github.event.schedule == '0 4 * * 0'`.

## 8. Pipeline Overview (v8.3)

### Job 1 — sync-and-score (up to 5h 50min)

1. Checkout + Python 3.11 + install deps
2. `core/daily_sync.py` — sync + enrichment (Activation-First, gate=audit)
3. `enrichment/ai_sales_actions_enricher.py` — parse AI Sales Actions → sub-fields
4. `enrichment/analytics_tracker.py --days 7` — engagement sync
5. `automation/outcome_tracker.py --execute` — Task → Contact outcome loop
6. `meetings/meeting_tracker.py --days 7` — meeting sync + Stage propagation
7. `meetings/opportunity_manager.py` — Meeting → Opportunity + stale-deal check
8. `enrichment/job_postings_enricher.py --limit 50` — intent proxy
9. `scoring/lead_score.py` — recalculate scores (reads fresh signals)
10. `scoring/action_ready_updater.py` — evaluate Action Ready
11. `scoring/company_priority_scorer.py --execute --force` — Decision Layer CPS
12. Upload sync stats (artifact for Job 2)

### Job 2 — action-and-track (up to 3h)

1. Checkout + Python 3.11 + install deps
2. Download Job 1 artifacts
3. `governance/pipeline_orchestrator.py --contacts-only --limit 500` — tag contacts with Pipeline Source + Routing
4. `automation/auto_tasks.py` — Action Engine (P1/P2 → tasks)
5. `automation/auto_sequence.py --limit 50` — enroll Action Ready in Apollo sequences
6. `meetings/meeting_analyzer.py --limit 10` — Claude meeting intelligence (skipped if no ANTHROPIC_API_KEY)
7. `monitoring/health_check.py` — post-pipeline validator
8. `monitoring/conversion_dashboard.py --days 30` — funnel + HTML dashboard
9. Upload all logs as 30-day artifacts
10. Notify on failure (tails last 30 lines of each log)

### Weekly — score_calibrator (Sundays only, 30min)

1. `scoring/score_calibrator.py --days 30 --export` — review-only weight analysis
2. Upload calibration report (90-day retention)

Frozen (v2.0 Operator-First): `morning_brief.py` and `dashboard_generator.py` — still exist as scripts, can be run manually, but are not in the daily workflow.

## 9. Verify Success

After the first run completes:

- **Artifacts:** Both `sync-stats-<N>` and `pipeline-logs-<N>` should be present.
- **Health check:** Job 2 step 7 should exit 0 and print no CRITICAL lines.
- **Notion writes:** Contacts DB should have populated `Lead Score` + `Lead Tier`; Companies DB should have `CPS` + `Priority Tier`; Tasks DB should have new `Auto Created = True` tasks.

## 10. Cost

GitHub Actions free tier = 2,000 minutes/month. Daily pipeline ≈ 30 minutes × 30 days = 900 minutes/month. Well under the free tier ceiling.

---

## Troubleshooting

- **Workflow not triggering:** check `Actions` tab is enabled; workflow file must live at `.github/workflows/daily_sync.yml` (not any other path).
- **"Error: Input required" on manual run:** pick values for `sync_mode`, `run_lead_score`, `run_action_engine`, `run_sequences`, `enrich_mode`.
- **Job 2 fails at "Download Sync Stats":** Job 1 did not produce stats. Check Job 1 logs — usually a credentials or Apollo rate-limit issue.
- **All companies P3 / insufficient data:** ensure you're running v8.0+ (`CPS_MIN_COMPONENTS = 1` — Decision #36). Older code with `= 2` will cap all pre-outreach companies at P3.
- **0 tasks created:** contact filter is blocking everything. Ensure `--gate audit` (not `--gate strict`) and that Decision #35 (Activation-First) is applied in `core/daily_sync.py`.

For deeper incident response see `../ops/RUNBOOK.md`. For command-level reference see `../../commands/00_README.md`.
