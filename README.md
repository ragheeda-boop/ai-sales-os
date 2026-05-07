# AI Sales OS v8.5 — Collateral Governance v1.0

**Apollo + Notion + Python + GitHub Actions** — Autonomous Sales Operating System.

45,086 contacts | 15,407 companies | **66 production scripts** | **12 modules** | Decision Layer v7.0 | Activation-First Mode | Pipeline Orchestration v1.0 | Channel Router v1.0 | Net-New Prospecting v2.0 | HOT Escalation | Revenue Memory | Operator Control Layer | **Collateral Governance v1.0 (Decision #44)** | Self-learning scoring | Live Dashboard

## Commercial Source of Truth

The Marketing Collateral 2026 package is the governing commercial source for all customer-facing messaging. ICP is **Construction + Medical (Devices/Services) + Manufacturing + FMCG = 100**; banking/fintech demoted to 25 (partners, not prospects); government_administration = 0 (Anti-ICP). Industry Fit weight is dominant (40%) in Lead Score. Composer is Arabic-first for KSA contacts. Anti-ICP guard hard-blocks banks/fintechs from sequence enrollment. See `docs/collateral_governance/` (14 files, 2,242 lines) for the full source of truth — registry, messaging architecture, gap analysis, operating model, sequence map, collateral routing map, proof library v2 seed, pain hypothesis seeds, adoption decision + project patch plan.

[![Daily Pipeline](https://github.com/ragheeda-boop/ai-sales-os/actions/workflows/daily_sync.yml/badge.svg)](https://github.com/ragheeda-boop/ai-sales-os/actions/workflows/daily_sync.yml)

## Live Sales Dashboard

**[Open Sales Dashboard](https://ragheeda-boop.github.io/ai-sales-os/dashboards/active/Sales_Dashboard_Accounts.html)** — auto-regenerated daily from live Notion data

## Architecture

```
Apollo.io  ──►  Python Engine (12 modules, 66 scripts)  ──►  Notion  ──►  GitHub Actions  ──►  Odoo (Phase 4)
(Data)          core / scoring / automation /                (CRM Hub)    2-job pipeline       (ERP)
                governance / enrichment / meetings /          7 DBs        + weekly calibration
                monitoring / webhooks                         Company-Centric + Activation-First + Orchestrated

      └──►  Net-New Prospecting (standalone) ──►  Apollo Sequences (no Notion writes)
            scripts/prospecting/ (9 files)        20 KSA segments × 3-step sequences
            v2.0 — true 400 emails/day            134 enrollments/day → 400 sends/day
```

**Autonomous Loop:** Score → Decide (CPS) → Task → Sequence → Track → Meet → Analyze → Opportunity → Calibrate → Better Score

**Design:** No middleware. No n8n, no Make.com, no Zapier. Pure Python + GitHub Actions = full control, zero cost.

## Quick Start

```bash
# 1. Configure credentials
cd scripts
cp .env.example .env
# Edit .env with your API keys

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run full sync (first time — 2-4 hours)
python core/daily_sync.py --mode full

# 4. Enrich AI Sales Actions (Apollo AI directive block → Companies fields)
python enrichment/ai_sales_actions_enricher.py --execute --limit 200

# 5. Engagement + outcome sync
python enrichment/analytics_tracker.py --days 7
python automation/outcome_tracker.py --execute

# 6. Meetings → Opportunities
python meetings/meeting_tracker.py --days 7
python meetings/opportunity_manager.py

# 7. Job postings intent proxy
python enrichment/job_postings_enricher.py --limit 50

# 8. Score → Action Ready → Decision Layer
python scoring/lead_score.py --force
python scoring/action_ready_updater.py
python scoring/company_priority_scorer.py --execute --force

# 9. Pipeline orchestration (source routing, guards)
python governance/pipeline_orchestrator.py --contacts-only --limit 500

# 10. CPS-driven tasks + sequence enrollment
python automation/auto_tasks.py
python automation/auto_sequence.py --limit 50

# 11. AI meeting intelligence (requires ANTHROPIC_API_KEY)
python meetings/meeting_analyzer.py --limit 10

# 12. Health + dashboards
python monitoring/health_check.py
python monitoring/conversion_dashboard.py --days 30
python monitoring/dashboard_generator.py
python monitoring/morning_brief.py --output file

# Optional: EO + Contractor execution engine (4-track classifier)
python automation/channel_router.py --execute

# Daily sync (after setup)
python core/daily_sync.py --mode incremental --hours 26 --gate audit --enrich-mode missing

# ── Apollo Net-New Prospecting Engine v2.0 (standalone, separate from main pipeline) ──
cd prospecting

# Phase 1 — Dry-run validation
python apollo_net_new_engine.py --mode dry-run --pages 2

# Phase 2 — Safe-execute warm-up (25/day, real writes)
python apollo_net_new_engine.py --mode safe-execute

# Phase 4 — Scale-execute (134/day → 400 sends/day at steady state, capacity-gated)
python apollo_net_new_engine.py --mode scale-execute

# Phase 5 — Adaptive-execute (same volume + per-segment performance-based rebalancing)
python apollo_net_new_engine.py --mode adaptive-execute
```

See `scripts/prospecting/README.md` for full v2.0 architecture, rollout phases, safety notes, and outputs.

## Module Architecture (66 Production Scripts)

| Module | Scripts | Purpose |
|--------|---------|---------|
| **core/** (5) | constants.py, notion_helpers.py, daily_sync.py, doc_sync_checker.py, ai_sales_actions_parser.py | Engine fundamentals |
| **scoring/** (4) | lead_score.py, score_calibrator.py, action_ready_updater.py, company_priority_scorer.py | Intelligence + Decision Layer |
| **automation/** (8) | auto_tasks.py, auto_sequence.py, outcome_tracker.py, lead_inbox_mover.py, channel_router.py, message_composer.py, pain_hypothesis_store.py, _arabic_scope_smoke.py | Execution + Composer |
| **governance/** (6) | ingestion_gate.py, data_governor.py, audit_ownership.py, full_reset_notion.py ⚠️, pipeline_orchestrator.py, dedup_resolver.py | Data quality + routing |
| **enrichment/** (5) | job_postings_enricher.py, muhide_strategic_analysis.py, analytics_tracker.py, ai_sales_actions_enricher.py, reply_intelligence.py | Signal collection |
| **meetings/** (3) | meeting_tracker.py, meeting_analyzer.py, opportunity_manager.py | Revenue pipeline |
| **monitoring/** (4) | health_check.py, dashboard_generator.py, morning_brief.py, conversion_dashboard.py | Observability |
| **webhooks/** (2) | webhook_server.py, verify_links.py | Integration |
| **prospecting/** (12) | apollo_prospecting_config.py, apollo_signal_scorer.py, apollo_segment_router.py, apollo_list_manager.py, apollo_sequence_mapper.py, apollo_volume_planner.py, apollo_mailbox_capacity.py, apollo_feedback_tracker.py, apollo_net_new_engine.py, apollo_ab_tester.py, apollo_intent_classifier.py, apollo_message_optimizer.py | **Net-New Acquisition (v2.0 — standalone)** |
| **escalation/** (8) | escalation_config.py, hot_lead_detector.py, escalation_policy.py, escalation_router.py, escalation_queue.py, escalation_stats.py, escalation_live.py, escalation_engine.py | **HOT Lead Escalation Layer v1.0** — H1/H2/H3 SLA (Decision #41) |
| **orchestration/** (4) | daily_ops.py, trigger_pack_generator.py, muhide_pain_hypothesis.py, revenue_memory_builder.py | **Intelligence Layer (Phase 7)** — pain hypothesis + revenue memory (Decision #42) |
| **learning/** (5) | composition_ledger.py, feedback_aggregator.py, feedback_applier.py, feedback_reporter.py, operator_controls.py | **Feedback + Operator Control Layer** (Decision #43) — apply-gated writes, operator overrides |

## Folder Structure

```
AI Sales OS/
├── scripts/                     → 43 production scripts in 9 modules
│   ├── core/                    → Engine: sync, constants, Notion helpers, AI Sales Actions parser, doc validator
│   ├── scoring/                 → Lead Score, Calibrator, Action Ready, Company Priority Scorer (Decision Layer)
│   ├── automation/              → Tasks, Sequences, Outcome Tracker, Lead Inbox Mover, Channel Router
│   ├── governance/              → Ingestion Gate, Data Governor, Audit, Full Reset, Pipeline Orchestrator, Dedup Resolver
│   ├── enrichment/              → Job Postings, MUHIDE Analysis, Analytics, AI Sales Actions, Reply Intelligence
│   ├── meetings/                → Meeting Tracker, Analyzer, Opportunity Manager
│   ├── monitoring/              → Health Check, Dashboard, Morning Brief, Conversion Dashboard
│   ├── webhooks/                → Webhook Server, Verify Links
│   └── prospecting/             → **v2.0 Net-New Engine (standalone)**: Config, Signal Scorer, Segment Router, List Manager, Sequence Mapper, Volume Planner, Mailbox Capacity, Feedback Tracker, Net-New Engine
├── pipelines/                   → Separate data pipelines
│   ├── muqawil/                 → Contractors pipeline (scraper + pipeline + output)
│   ├── engineering_offices/     → Ministry offices pipeline (inactive)
│   └── file_sync/               → Tri-directional sync engine
├── dashboards/                  → HTML dashboards and architecture diagrams
│   ├── active/                  → Sales_Dashboard_Accounts.html, Conversion_Dashboard.html, AI_Sales_OS_MindMap_v8.0.html, Channel_Router_Architecture.html, Pipeline_Orchestration_Architecture.html
│   └── archived/                → Historical dashboards and reports
├── data/                        → CSVs, mappings, snapshots, logs, operator_state.json, scenarios/
├── docs/                        → Architecture, reports, ops, setup, Notion ops, start_here
│   ├── start_here/              → QUICK_START, SYSTEM_OVERVIEW, PROJECT_MAP
│   ├── ops/                     → RUNBOOK, MANUAL, COMMAND_MAP, V2_BLUEPRINT, Gate2_Outreach_Playbook, FOLDER_REORG
│   ├── architecture/            → FIELD_MAPPING_RULES, TECHNICAL_REFERENCE, Meeting_Call_Intelligence_Architecture_Assessment, GITHUB_SETUP_GUIDE
│   ├── reports/                 → v5/v6/v7/v8 docx analyses, deep analysis, operator playbook
│   ├── setup/                   → Phase 1–4 setup guides, API strategy
│   ├── notion-ops/              → Notion workspace page structures (v2)
│   └── muhide/                  → MUHIDE brand + market analysis
├── presentations/               → English, Arabic, CEO Pitch decks
├── assets/                      → Brand logos (Muhide.png + AR/EN variants)
├── commands/                    → CLI command reference (6 shell scripts + 00_README.md)
├── archive/                     → Superseded files (legacy_*, v7_archived_scripts/, module_readmes/)
├── .claude/skills/              → 21 Claude Skills (12 domain + 5 Operating Layer + 4 live + 1 entry (shared-sales-os-rules))
├── .claude/workspace/           → evals/ + experiments/ (isolated from production skills)
└── .github/workflows/           → daily_sync.yml (2-job pipeline + weekly calibration)
```

## GitHub Actions Pipeline (v8.3 — Activation-First + Pipeline Orchestration)

**Schedule:** Daily at 7:00 AM KSA (04:00 UTC) | **Manual trigger:** Available from UI

### Job 1: Sync → Signals → Score → Decide (timeout 5h 50min)
1. `core/daily_sync.py --mode incremental --hours 26 --gate audit --enrich-mode missing` — sync + enrichment (Activation-First: owner+email only)
2. `enrichment/ai_sales_actions_enricher.py --execute --limit 200` — parse Apollo AI directive → Companies DB
3. `enrichment/analytics_tracker.py --days 7` — engagement sync (signals before scoring)
4. `automation/outcome_tracker.py --execute` — close task → contact loop (v2.0 full outcome intelligence)
5. `meetings/meeting_tracker.py --days 7` — sync meetings + Company Stage
6. `meetings/opportunity_manager.py` — meetings → opportunities + Company Stage
7. `enrichment/job_postings_enricher.py --limit 50` — intent enrichment
8. `scoring/lead_score.py` — score + Lead Tier (reads fresh signals from steps 2–7)
9. `scoring/action_ready_updater.py` — evaluate Action Ready
10. `scoring/company_priority_scorer.py --execute --force` — Decision Layer v7.0 (CPS + Priority Tier, sparse-data cap)

### Job 2: Orchestrate → Act → Track → Observe (timeout 3h)
11. `governance/pipeline_orchestrator.py --contacts-only --limit 500` — source routing + guards
12. `automation/auto_tasks.py` — CPS-Driven task creation (P1→Urgent Call/Strategic Email, P2→Follow-up/Scheduled Call, P3→skip)
13. `automation/auto_sequence.py --limit 50` — sequence enrollment (orchestration-gated)
14. `meetings/meeting_analyzer.py --limit 10` — AI meeting intelligence (requires ANTHROPIC_API_KEY, non-blocking)
15. `monitoring/health_check.py` — validate pipeline
16. `monitoring/conversion_dashboard.py --days 30` — full funnel analytics

> `monitoring/morning_brief.py` and `monitoring/dashboard_generator.py` are available as manual scripts (frozen v2.0 Operator-First); they are not part of the automated 2-job run.
>
> `automation/channel_router.py` is manual-only — operator runs it when processing EO + Contractor contacts.

**Weekly (Sundays):** `scoring/score_calibrator.py --days 30 --export` (review-only, no auto-apply)

**Required Secrets:** `APOLLO_API_KEY`, `NOTION_API_KEY`, `NOTION_DATABASE_ID_CONTACTS`, `NOTION_DATABASE_ID_COMPANIES`, `NOTION_DATABASE_ID_TASKS`, `NOTION_DATABASE_ID_MEETINGS`, `NOTION_DATABASE_ID_OPPORTUNITIES`, `NOTION_DATABASE_ID_LEAD_INBOX`, `ANTHROPIC_API_KEY` (optional)

## Execution Status

| Phase | Status | Details |
|-------|--------|---------|
| **Phase 1: ACTIVATE** | COMPLETE | Full sync, scoring, seniority normalization |
| **Phase 2: ACTION** | COMPLETE | Action Engine, Action Ready evaluator |
| **Phase 3: ENRICH** | COMPLETE | Job postings, sequences, analytics, calibration |
| **Phase 3.5: MEET** | COMPLETE | Meeting tracker, AI analyzer, opportunity manager |
| **Phase 3.7: COMPANY-CENTRIC** | COMPLETE | v5.0 — Company as primary entity |
| **Phase 3.8: MODULAR** | COMPLETE | v6.0 → v6.2 — 8-module architecture + safe execution order + governance guards |
| **Phase 3.9: DECISION LAYER** | COMPLETE | v7.0 — Company Priority Scorer + strategic ranking (7 scripts archived) |
| **Phase 4.0: ACTIVATION-FIRST** | COMPLETE | v8.0 — Removed pre-outreach block, gate strict→audit, CPS sparse-data handling |
| **Phase 4.1: OUTCOME INTELLIGENCE** | COMPLETE | v8.1 — Outcome Tracker v2.0 (6-outcome intelligence + Sales Outcome + DNC/Wrong Contact chains) |
| **Phase 4.2: ORCHESTRATION** | COMPLETE | v8.2 — Pipeline Orchestration Layer (10 new fields, source routing, dedup resolver, auto_tasks/auto_sequence guards) |
| **Phase 4.3: CHANNEL ROUTER** | COMPLETE | v8.3 — 4-track classifier for EO + Contractor contacts, WhatsApp/phone queue export |
| **Phase 4.4: NET-NEW PROSPECTING** | COMPLETE | v8.4 — Apollo Net-New Engine v2.0: standalone 9-file module, 20 KSA segments × 3-step sequences, steady-state math (134/day → 400 sends/day), per-mailbox capacity model, adaptive segment reallocation, sequence validation |
| **Phase 5: OPTIMIZE** | Planned | Odoo ERP integration, revenue tracking |

**Claude Skills:** 21 total (12 domain + 5 Operating Layer + 4 live connectors). Core 12 evaluated at 100% pass rate.

**Version:** 8.4 | **Updated:** 19 April 2026 | **Contacts:** 45,086 | **Companies:** 15,407 | **Net-New Engine:** Ready (scripts/prospecting/ v2.0)

**Full documentation:** See `docs/start_here/` for QUICK_START + SYSTEM_OVERVIEW + PROJECT_MAP, or `docs/reports/` for deep analyses.
