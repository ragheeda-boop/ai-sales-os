# QUICK_START — AI Sales OS

**Version:** v8.3 | **Date:** 2026-04-18 | **Owner:** Ragheed

The 10-minute path from a clean clone to a working sync. For full context read `SYSTEM_OVERVIEW.md`. For deep detail read `../../CLAUDE.md`.

---

## 1. Prerequisites

- Python 3.11+
- Git
- Apollo.io account with API key
- Notion workspace with 7 databases already provisioned (see `SYSTEM_OVERVIEW.md` §Notion Schema)
- (Optional) Anthropic API key for `meeting_analyzer.py`

## 2. Clone & Install

```bash
git clone <repo-url> "AI Sales OS"
cd "AI Sales OS"
pip install -r scripts/requirements.txt
```

## 3. Configure Credentials

Copy the template and fill in your keys:

```bash
cp scripts/.env.example scripts/.env
```

Required variables:

```
APOLLO_API_KEY
NOTION_API_KEY
NOTION_DATABASE_ID_CONTACTS
NOTION_DATABASE_ID_COMPANIES
NOTION_DATABASE_ID_TASKS
NOTION_DATABASE_ID_MEETINGS
NOTION_DATABASE_ID_OPPORTUNITIES
NOTION_DATABASE_ID_LEAD_INBOX
ANTHROPIC_API_KEY          # optional — only required for meeting_analyzer
```

## 4. First Dry Run

Always dry-run the main sync before pushing writes to Notion:

```bash
cd scripts
python core/daily_sync.py --mode incremental --hours 26 --dry-run
```

You should see Apollo pagination, enrichment decisions, and "would write" messages without any Notion API writes.

## 5. First Live Incremental Sync

```bash
python core/daily_sync.py --mode incremental --hours 26 --gate audit --enrich-mode missing
```

This is the same command the daily GitHub Actions pipeline runs. Expected runtime: a few minutes for an established workspace.

## 6. Score + Action Pipeline (Manual, Step-by-Step)

After the sync completes, run the downstream loop manually to understand each stage:

```bash
python enrichment/ai_sales_actions_enricher.py
python enrichment/analytics_tracker.py --days 7
python automation/outcome_tracker.py --execute
python meetings/meeting_tracker.py --days 7
python meetings/opportunity_manager.py
python enrichment/job_postings_enricher.py --limit 50
python scoring/lead_score.py
python scoring/action_ready_updater.py
python scoring/company_priority_scorer.py
python governance/pipeline_orchestrator.py --execute
python automation/auto_tasks.py --dry-run
python automation/auto_sequence.py --dry-run --limit 50
python monitoring/health_check.py
python monitoring/conversion_dashboard.py
```

Once the dry-runs look correct, drop `--dry-run` on `auto_tasks.py` and `auto_sequence.py` to let the Action Engine write tasks and enroll contacts into sequences.

## 7. Activate the GitHub Actions Pipeline

1. Push the repo to GitHub.
2. Add every variable from `scripts/.env` as a GitHub Secret (`Settings → Secrets and variables → Actions`).
3. The workflow at `.github/workflows/daily_sync.yml` runs daily at **07:00 KSA (04:00 UTC)**.
4. To trigger manually: `Actions → Daily Sync → Run workflow`. You can choose mode, enrichment mode, and toggle individual steps.

## 8. Sanity Checks

| What | How |
|---|---|
| Sync wrote contacts + companies | Check Contacts DB and Companies DB record counts in Notion |
| Scoring ran | A sample of contacts should have `Lead Score`, `Lead Tier`, `Sort Score` populated |
| Decision Layer ran | Companies should have `CPS`, `Priority Tier`, `Best Contact`, `Next Action` populated |
| Action Engine ran | Tasks DB should contain new tasks with `Auto Created = True`, `Priority = Critical/High` |
| Health check | `scripts/monitoring/health_check.py` exits 0 and prints no CRITICAL lines |
| Dashboard refreshed | `dashboards/active/Sales_Dashboard_Accounts.html` modification time is recent |

## 9. What to Open Every Morning

1. The ⭐ اليوم page in Notion (`https://www.notion.so/33e69eddf30181548db3cbe78bfc7a71`) — calls, follow-ups, inbox, notes.
2. `dashboards/active/Sales_Dashboard_Accounts.html` — account-level pipeline view.
3. `dashboards/active/Conversion_Dashboard.html` — funnel + owner performance.

## 10. Where to Go Next

- Full system map → `PROJECT_MAP.md`
- What each module does → `SYSTEM_OVERVIEW.md`
- Source of truth for every script + decision → `../../CLAUDE.md`
- Incident response + runbook → `../ops/RUNBOOK.md`
- Daily commands reference → `../../commands/00_README.md`
