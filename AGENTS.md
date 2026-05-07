## AI Execution Rules (CRITICAL)

1. **NEVER** modify or create files without explicit user approval
2. **ALWAYS** start in analysis mode
3. **ALWAYS** propose a plan before execution
4. **NEVER** run destructive scripts (e.g. `governance/full_reset_notion.py`)
5. **NEVER** assume missing context — ask first
6. **LIMIT** changes to the smallest possible scope
7. **DO NOT** generate documentation unless explicitly requested
8. **DO NOT** refactor unrelated code
9. **ALWAYS** explain what you will do before doing it

---

# AGENTS.md — AI Sales OS

## Quick Commands

```bash
cd scripts/               # ALL scripts run from here
pip install -r requirements.txt
python core/daily_sync.py --mode incremental --hours 26 --gate audit --enrich-mode missing
python scoring/lead_score.py                    # score unscored contacts
python scoring/lead_score.py --force            # recalculate ALL
python scoring/action_ready_updater.py          # evaluate Action Ready
python scoring/company_priority_scorer.py --execute --force
python automation/auto_tasks.py                 # create tasks (CPS-driven)
python automation/auto_sequence.py --limit 50   # enroll in Apollo sequences
python monitoring/health_check.py               # validate pipeline run
```

## Critical Execution Order

Signal-writing scripts **MUST** run before scoring. Wrong order = stale scores.

```
daily_sync → ai_sales_actions_enricher → analytics_tracker → open_intent_scorer
  → outcome_tracker → meeting_tracker → opportunity_manager → job_postings_enricher
  → lead_score → action_ready_updater → company_priority_scorer
  → pipeline_orchestrator → auto_tasks → auto_sequence
```

See `.github/workflows/daily_sync.yml` for the full 2-job pipeline. Decision #28 codifies this order.

## Environment & Setup

- **Python 3.11** only. No venv checked in — create your own `.venv/`.
- **All env vars** in `scripts/.env` (copy from `.env.example`). Never commit `.env`.
- **Required secrets:** `APOLLO_API_KEY`, `NOTION_API_KEY`, `NOTION_DATABASE_ID_CONTACTS`, `NOTION_DATABASE_ID_COMPANIES`, `NOTION_DATABASE_ID_TASKS`, `NOTION_DATABASE_ID_MEETINGS`, `NOTION_DATABASE_ID_OPPORTUNITIES`, `NOTION_DATABASE_ID_LEAD_INBOX`.
- **Optional:** `ANTHROPIC_API_KEY` (meeting AI only).
- **Dependencies:** `requests`, `python-dotenv`, `flask`, `notion-client`, `schedule` — no other deps needed.

## Working Directory Gotcha

All scripts use `os.path.dirname(os.path.abspath(__file__))` for log paths. Logs always write to their **module subdirectory** (`scripts/scoring/lead_score.log`, not `scripts/lead_score.log`). This is intentional — GitHub Actions artifact uploads depend on it.

## Architecture in One Line

Apollo.io data → Python scripts (12 modules, 66 files) → Notion CRM (7 databases) → GitHub Actions daily at 7 AM KSA.

**Design principle:** No middleware. No n8n/Make/Zapier. Pure Python + GitHub Actions.

## Module Boundaries

| Directory | Purpose | Run From |
|-----------|---------|----------|
| `scripts/core/` | Sync engine, constants, Notion helpers | `scripts/` |
| `scripts/scoring/` | Lead score, action ready, CPS decision layer | `scripts/` |
| `scripts/automation/` | Tasks, sequences, outcome loop, channel router | `scripts/` |
| `scripts/governance/` | Data quality, pipeline orchestrator, dedup | `scripts/` |
| `scripts/enrichment/` | Job postings, analytics, AI actions, reply intel | `scripts/` |
| `scripts/meetings/` | Meeting tracker, AI analyzer, opportunity mgr | `scripts/` |
| `scripts/monitoring/` | Health check, dashboards, morning brief | `scripts/` |
| `scripts/prospecting/` | Net-new Apollo discovery (standalone) | `scripts/prospecting/` |
| `scripts/escalation/` | HOT lead SLA escalation (standalone) | `scripts/escalation/` |
| `scripts/orchestration/` | Revenue memory, daily ops, pain hypothesis | `scripts/orchestration/` |
| `scripts/learning/` | Feedback loop, operator overrides | `scripts/learning/` |

## Key Conventions

- **`--dry-run` is the default** for scripts that write Notion data. Use `--execute` to apply changes. Always dry-run first.
- **`--limit N`** is available on most scripts for testing. Use it before full runs.
- **`--force`** on `lead_score.py` recalculates ALL contacts (not just unscored). Use after schema/weight changes.
- **`governance/full_reset_notion.py`** ⚠️ DANGER — wipes all Notion data. Dev-only. Never run in production.
- **`prospecting/`** is standalone — it writes to Apollo only, NOT to Notion. The daily sync picks up new contacts on its next run.
- **Learning module** (`scripts/learning/`) is review-gated — `feedback_applier --apply` requires operator approval. Never auto-apply.

## Scoring Formula (v1.5)

```
Score = Industry Fit (40%) + Company Size (25%) + Seniority (20%) + Intent (7.5%) + Engagement (7.5%)
```

Industry is the dominant signal. ICP: Construction/Medical/Manufacturing/FMCG = 100; banking/fintech = 25 (partners); government = 0 (Anti-ICP). Anti-ICP contacts are hard-blocked from sequence enrollment.

See `scripts/core/constants.py` for all field names and thresholds — the single source of truth.

## Notion Field Types

- **Tasks DB Status** is a `status` type field, NOT `select`. Use `{"status": {"name": "Not Started"}}` in API calls, not `{"select": ...}`.
- **Contact Owner** is rich_text (not a person relation). Written as plain text: "Ibrahim", "Ragheed", "Soha".

## Commercial Source of Truth

The Marketing Collateral 2026 package governs all customer-facing messaging. ICP scores, banned phrases, Arabic-first for KSA, Anti-ICP guards — all derived from `docs/collateral_governance/` (14 files). See Decision #44.

## Testing

No test framework. Scripts validate themselves via `--dry-run`, `--self-test` flags (where implemented), and `monitoring/health_check.py` post-pipeline.

## CI Pipeline

`.github/workflows/daily_sync.yml` — 2 sequential jobs to bypass GitHub's 6-hour per-job limit:
- **Job 1** (sync-and-score): 5h 50min timeout — sync, signals, score, decide
- **Job 2** (action-and-track): 3h timeout — tasks, sequences, health check
- Stats passed between jobs via GitHub artifacts
- Weekly calibration on Sundays (review-only, no auto-apply)

Manual trigger available with mode/score/action toggles from GitHub UI.

## Reference Files

- `CLAUDE.md` — Full system documentation, 66 scripts, 44 decisions, schema details
- `scripts/core/constants.py` — All field names, thresholds, stage priority lattice
- `docs/start_here/` — QUICK_START, SYSTEM_OVERVIEW, PROJECT_MAP
- `docs/ops/RUNBOOK.md` — Production runbook and incident response
- `docs/ops/COMMAND_MAP.md` — Quick command reference