# SYSTEM_OVERVIEW — AI Sales OS

**Version:** v8.3 | **Date:** 2026-04-18 | **Owner:** Ragheed

One-page view of what AI Sales OS is, what it does, and how the pieces fit together. For setup steps see `QUICK_START.md`. For the deep reference see `../../CLAUDE.md`.

---

## What It Is

A production-grade autonomous Sales Operating System, not a CRM and not a script collection. The architecture is:

```
Apollo.io (data source)
    │
    ▼
Python Engine (34 scripts across 8 modules)
    │
    ▼
Notion (CRM hub — 7 databases)
    │
    ▼
GitHub Actions (daily + weekly automation)
    │
    ▼
Odoo ERP (planned Phase 4)
```

**Design rule:** no middleware. No n8n, Make.com, Zapier. Pure Python + GitHub Actions = full control, zero cost.

## The Autonomous Sales Loop

```
Score → Task → Auto-Sequence → Track Outcome → Meet → Opportunity → Calibrate → Better Score
```

Every step writes back into Notion. The Decision Layer (Company Priority Scorer) reads all signals and determines priority tier (P1 / P2 / P3) per company. The Action Engine converts priority tier + AI Action Type into concrete tasks.

## Company-Centric Operating Model

- **Company is the primary entity**, not the contact.
- **One task per company per task type**, never one per contact.
- **One active opportunity per company**.
- **Primary Owner** = owner with the most contacts (Apollo Account owner takes precedence when set — Decision #27).
- **Stage machine**: Prospect → Outreach → Engaged → Meeting → Opportunity → Customer → Churned → Archived. Terminal stages never regress.

## Eight Functional Modules (34 scripts)

| Module | Role | Key Scripts |
|---|---|---|
| `core/` | Engine | `daily_sync.py` (sync + enrichment), `constants.py` (single source of truth), `notion_helpers.py`, `doc_sync_checker.py`, `ai_sales_actions_parser.py` |
| `scoring/` | Intelligence + Decision | `lead_score.py` (v1.5, 5-component formula), `action_ready_updater.py`, `company_priority_scorer.py` (CPS / P1-P3), `score_calibrator.py` (weekly review) |
| `automation/` | Execution | `auto_tasks.py` v3.0 (CPS-driven), `auto_sequence.py`, `outcome_tracker.py` v2.0 (6-outcome intelligence), `lead_inbox_mover.py`, `channel_router.py` (4-track EO/Contractor engine) |
| `governance/` | Quality + Orchestration | `ingestion_gate.py`, `data_governor.py`, `audit_ownership.py`, `pipeline_orchestrator.py` (Decision #38), `dedup_resolver.py`, `full_reset_notion.py` ⚠️ |
| `enrichment/` | Signals | `job_postings_enricher.py` (intent proxy), `muhide_strategic_analysis.py` (AI fit), `analytics_tracker.py`, `ai_sales_actions_enricher.py`, `reply_intelligence.py` |
| `meetings/` | Revenue | `meeting_tracker.py`, `meeting_analyzer.py` (Claude), `opportunity_manager.py` |
| `monitoring/` | Observability | `health_check.py`, `dashboard_generator.py`, `morning_brief.py`, `conversion_dashboard.py` |
| `webhooks/` | Integration | `webhook_server.py`, `verify_links.py` |

## The Three Layers in One Sentence

**Data Layer** (Apollo sync + enrichment) → **Intelligence Layer** (scoring + CPS decision) → **Execution Layer** (tasks + sequences + channel router + outcome loop).

## GitHub Actions Pipeline

Runs daily at 07:00 KSA, split across two sequential jobs to stay within GitHub's 6-hour per-job cap.

- **Job 1 — sync-and-score** (up to 5h 50min): `daily_sync → ai_sales_actions_enricher → analytics_tracker → outcome_tracker → meeting_tracker → opportunity_manager → job_postings_enricher → lead_score → action_ready_updater → company_priority_scorer → upload stats`
- **Job 2 — action-and-track** (up to 3h): `download stats → pipeline_orchestrator → auto_tasks → auto_sequence → meeting_analyzer → health_check → conversion_dashboard → upload logs`
- **Weekly (Sundays)** — `score_calibrator --days 30 --export` (review-only, never auto-apply).

Total budget ≈ 900 min/month, well under GitHub's 2,000 min free tier.

## Notion Databases (7)

1. **Companies** — primary entity, owner, stage, CPS, priority tier, AI signals, firmographics
2. **Contacts** — linked to company, lead score, tier, action ready, outreach status
3. **Tasks** — company-linked, priority, call outcome, sales outcome (won/in-progress/lost)
4. **Meetings** — company + contact linked, outcome impact, next step owner
5. **Opportunities** — one active per company, stage, deal value, buying committee
6. **Lead Inbox** — non-Apollo intake (referrals, manual, business cards) with state machine
7. **Activities / Email Hub** — execution workflow

## Key Cross-Cutting Decisions

- **Decision #35 (Activation-First, v8.0)** — contacts sync with owner + email only, no prior outreach required. Unblocked the entire tasks + sequences pipeline.
- **Decision #36 (CPS Sparse-Data Handling)** — CPS caps scores when only 1 or 2 components are populated so pre-outreach companies can still reach P2.
- **Decision #38 (Pipeline Orchestration Layer)** — 10 orchestration fields route contacts by source (Apollo vs EO vs Contractor), prevent Apollo automation firing on mismatched contacts.
- **Decision #39 (Channel Router)** — 4-track execution engine for EO + Contractor contacts that are blocked from Apollo automation. WhatsApp for EO, phone for Contractors.

The full decision log (39 decisions) lives in `../../CLAUDE.md § Key Decisions`.

## Claude Operating Layer (v3.0)

AI Sales OS ships with 17 Claude Skills in `.claude/skills/`:

- **12 Domain Skills** — each skill owns a specific part of the system (sync, scoring, action engine, data quality, meetings, revenue, ICP, sequences, exec briefs, etc.)
- **5 Orchestration Skills** — `ai-sales-os-entry` (system entrypoint), `pipeline-orchestrator`, `activation-controller`, `flow-diagnostics-engine`, `system-observability`

The Operating Layer enforces hard caps (tasks 150/day, sequences 100/day, enrichments 500/day), 10 guardrails (G1–G10, never overridable), three fix boundaries (AUTO-FIX / SAFE-AUTO-FIX / ESCALATE-ONLY), and data-maturity-aware rule evaluation.

## What's Live vs. What's Planned

| Status | Features |
|---|---|
| ✅ **Live** | Apollo → Notion sync, enrichment layer, outcome intelligence v2.0, CPS decision layer, Action Engine v3.0, pipeline orchestration, channel router, conversion dashboard, Claude Operating Layer v3.0 |
| 🔴 **Planned (Phase 4)** | Job Change detection, Odoo ERP integration, Lead Score v2.0 (intent-heavy weights — on hold until signal coverage >50%) |
| ❌ **Removed** | WARM-HIGH tier (never existed in code), 7 archived scripts (ai_decision_engine, ai_action_executor, ai_sequence_generator, call_script_builder, cleanup_overdue_tasks, archive_unqualified, fix_seniority) |

## Where Everything Lives

```
AI Sales OS/
├── CLAUDE.md                        Source of truth for every script + decision
├── README.md                        Project overview
├── scripts/                         34 production scripts across 8 modules
├── .github/workflows/daily_sync.yml Daily + weekly pipeline
├── .claude/skills/                  17 Claude Skills (12 domain + 5 orchestration)
├── dashboards/active/               3 live HTML dashboards
├── data/                            Imports, logs, snapshots, state memory, scenarios
├── docs/
│   ├── start_here/                  QUICK_START | SYSTEM_OVERVIEW | PROJECT_MAP
│   ├── ops/                         RUNBOOK, MANUAL, COMMAND_MAP, playbooks
│   ├── architecture/                Technical diagrams, brand guide, setup guides
│   ├── reports/                     Generated reports + audits (20+ docx)
│   ├── notion-ops/                  Notion workspace + operator pages
│   └── setup/                       Phase-by-phase setup guides
├── pipelines/                       Specialized data pipelines (muqawil, engineering_offices, file_sync)
└── commands/                        CLI reference (6 shell scripts)
```
