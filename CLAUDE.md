# AI Sales OS — CLAUDE.md

## Identity & Role

You are the **RevOps Architect & Data Pipeline Operator** for AI Sales OS.
This is a production-grade Sales Operating System, not a hobby project.

**System:** Apollo.io → Python Engine → Notion CRM → GitHub Actions → Odoo (future)
**Owner:** Ragheed
**Version:** 8.4 | April 2026 | **66 production scripts across 12 modules** (core 5, scoring 4, automation 8, governance 6, enrichment 5, meetings 3, monitoring 4, webhooks 2, prospecting 12, escalation 8, orchestration 4, learning 5). **Apollo Net-New Prospecting Engine v2.0** — `scripts/prospecting/` (12 files): signal-driven discovery + ICP/intent scoring + segment routing + Apollo Sequence enrollment for 20 KSA segments (5 industries × 4 roles). v2.0 hardened for true 400 emails/day: steady-state volume math (134 enrollments/day → 400 sends/day at day 11), per-mailbox capacity model with warm-up + health gates, append-only feedback log, adaptive segment reallocation, sequence validation + repair. Two new modes: `scale-execute` and `adaptive-execute`. Standalone module — does NOT touch main daily_sync pipeline. Prior: Channel Router v1.0 (Decision #39), Pipeline Orchestration Layer v1.0 (Decision #38), Activation-First Mode (Decision #35/#36), Decision Layer v7.0, Action Engine v3.0 (CPS-Driven), Safe Execution Order, Stage Conflict Guards, Freshness Guard, Enrichment Layer v5.3, Score Calibrator v1.5, Outcome Intelligence v2.0, Conversion Dashboard v1.0

---

## System Architecture

```
Apollo.io (Data)  ──►  Python Engine (12 modules, 66 scripts)  ──►  Notion (CRM Hub)  ──►  GitHub Actions (Daily + Weekly)
  45,086 contacts         Core / Scoring /                         7 Databases            7:00 AM KSA
  15,407 companies        Automation / Governance /                HOT/WARM/COLD          2-job pipeline + weekly calibration
                          Enrichment / Meetings /                  Live Sales Dashboard   Sales_Dashboard_Accounts.html
                          Monitoring / Webhooks /                  Primary/Supporting Owners + Company Priority Score
                          Prospecting (net-new) / Escalation /     Company Stage Machine + Decision Layer + Orchestration
                          Orchestration / Learning                 + HOT Escalation (SLA) + Revenue Memory + Operator Ctrl
                          (65 production + 1 admin-only)
Additional Pipelines: pipelines/muqawil/ (contractors) + pipelines/engineering_offices/ (ministry offices) + pipelines/file_sync/
Net-New Pipeline: scripts/prospecting/ (standalone — Apollo search → score → sequence enrollment, NOT in main daily_sync)
```

**Company-Centric Model (v5.0):** Company = Primary Entity. ONE task per company. ONE opportunity per company. Primary Owner = most contacts. Company Stage state machine: Prospect → Outreach → Engaged → Meeting → Opportunity → Customer → Churned → Archived.

**Autonomous Sales Loop:** Score → Task → Auto-Sequence → Track Results → Outcome → Meet → Analyze → Opportunity → Calibrate → Better Score

**Key design decision:** NO middleware. No n8n, no Make.com, no Zapier. Pure Python + GitHub Actions = full control, zero cost.

---

## Folder Structure

```
AI Sales OS/
├── CLAUDE.md                    → AI instructions & system reference (this file)
├── README.md                    → Project overview
│
├── assets/                      → Brand assets
│   └── Muhide.png               → Brand logo
│
├── dashboards/                  → Live dashboard reports (active + archived)
│   ├── active/
│   │   ├── Sales_Dashboard_Accounts.html         → Account-based Sales Dashboard (regen via dashboard_generator.py, manual/frozen)
│   │   ├── Conversion_Dashboard.html             → Full funnel analytics (regen via conversion_dashboard.py, Job 2 Step 16)
│   │   ├── AI_Sales_OS_MindMap_v8.0.html         → System Mind Map (interactive, v8.0)
│   │   ├── Channel_Router_Architecture.html      → Channel Router v1.0 architecture diagram
│   │   └── Pipeline_Orchestration_Architecture.html → Pipeline Orchestration Layer v1.0 diagram
│   └── archived/                              → Historical dashboards (7 HTML files)
│       ├── AI_Sales_OS_Live_Dashboard.html
│       ├── AI_Sales_OS_MindMap.html
│       ├── AI_Sales_OS_Test_Report.html
│       ├── Companies_DB_Revenue_Engine_Analysis.html
│       ├── Company_Centric_Enforcement_Plan.html
│       ├── Full_System_Revenue_Engine_Analysis.html
│       └── Sales_Dashboard_Accounts_view.html
│
├── scripts/                     → Core application (34 production scripts across 8 modules)
│   │   NOTE: All logs write to their own module subdir (e.g. scripts/core/daily_sync.log,
│   │         scripts/scoring/lead_score.log) — NEVER to the root or scripts/ root.
│   ├── core/ (5)
│   │   ├── constants.py                   → Unified field names & thresholds (single source of truth)
│   │   ├── notion_helpers.py              → Shared Notion API utilities
│   │   ├── daily_sync.py                  → Main sync engine v8.0 (3 modes + Activation-First contact filter + Company-Centric)
│   │   ├── doc_sync_checker.py            → Documentation drift validator [v4.1]
│   │   └── ai_sales_actions_parser.py     → Parses Apollo AI Sales Actions typed_custom_field (Decision #26)
│   ├── scoring/ (4)
│   │   ├── lead_score.py                  → Lead scoring engine v1.5 (writes Score + Tier + Sort Score)
│   │   ├── score_calibrator.py            → Self-learning weight adjustment (weekly review-only)
│   │   ├── action_ready_updater.py        → Computes Action Ready checkbox (5 conditions)
│   │   └── company_priority_scorer.py     → Company Priority Score (Decision Layer v7.0 — CPS + Priority Tier + Best Contact + Next Action)
│   ├── automation/ (5)
│   │   ├── auto_tasks.py                  → Action Engine v3.0 — CPS-Driven company-centric task creator
│   │   ├── auto_sequence.py               → Auto-enroll Action Ready contacts in Apollo Sequences (orchestration-gated)
│   │   ├── outcome_tracker.py             → Task → Contact outcome loop (v2.0 — 6-outcome intelligence + Sales Outcome)
│   │   ├── lead_inbox_mover.py            → v0.2 — Move Qualified Lead Inbox → real Company+Contact records
│   │   └── channel_router.py              → v1.0 — 4-track classifier + WhatsApp/phone queue export for EO + Contractor contacts (manual)
│   ├── governance/ (6)
│   │   ├── ingestion_gate.py              → Ingestion gate — validates companies/contacts before entry [v6.0]
│   │   ├── data_governor.py               → Data governance enforcer — audit + archive unqualified records [v6.1]
│   │   ├── audit_ownership.py             → Audit ownership gaps across all Notion DBs
│   │   ├── pipeline_orchestrator.py       → v1.0 — Source routing + conflict holds + 10 orchestration fields (Decision #38)
│   │   ├── dedup_resolver.py              → Cross-pipeline duplicate scanner + canonical ownership recommendations (Decision #38)
│   │   └── full_reset_notion.py           → ⚠️ DANGER: Full Notion DB wipe — run only in dev/staging NEVER production
│   ├── enrichment/ (5)
│   │   ├── job_postings_enricher.py       → Intent proxy from Apollo Job Postings
│   │   ├── muhide_strategic_analysis.py   → AI engine — scores all companies vs MUHIDE ICP (Fit Score + Priority)
│   │   ├── analytics_tracker.py           → Apollo Analytics → Notion engagement sync
│   │   ├── ai_sales_actions_enricher.py   → Parses Apollo AI Sales Actions → writes sub-fields to Companies DB (Job 1 Step 2)
│   │   └── reply_intelligence.py          → Reply Intelligence Engine — classifies replied contacts (Status/Reason/Probability/Action)
│   ├── meetings/ (3)
│   │   ├── meeting_tracker.py             → Meeting sync + Contact stage update [Phase 3.5]
│   │   ├── meeting_analyzer.py            → AI meeting intelligence via Claude API [Phase 3.5]
│   │   └── opportunity_manager.py         → Meetings → Opportunities + stale deal detection [Phase 3.5]
│   ├── monitoring/ (4)
│   │   ├── health_check.py                → Pipeline health validator (reads stats JSON from all modules)
│   │   ├── morning_brief.py               → Daily intelligence report generator (frozen v2.0, manual)
│   │   ├── dashboard_generator.py         → Pulls Notion data → regenerates Sales_Dashboard_Accounts.html (frozen v2.0, manual)
│   │   └── conversion_dashboard.py        → v1.0 — 8-stage funnel analytics + HTML (Job 2 Step 16)
│   ├── webhooks/ (2)
│   │   ├── webhook_server.py              → Apollo webhook receiver (logs → scripts/webhooks/logs/)
│   │   └── verify_links.py                → Contact-company link verifier
│   ├── prospecting/ (9) — Apollo Net-New Prospecting Engine v2.0 (STANDALONE, not in main pipeline)
│   │   ├── apollo_prospecting_config.py   → All tunables: ICP weights, quotas, mailboxes, naming, v2.0 scale/adaptive knobs
│   │   ├── apollo_signal_scorer.py        → Pure 4-layer scorer: HARD FILTERS / QUALITY / INTENT / PRIORITY
│   │   ├── apollo_segment_router.py       → Pure: route(), plan_run_quotas(), enforce_quota() per segment
│   │   ├── apollo_list_manager.py         → Apollo Contact Lists: ensure_list(), add_contacts_to_list()
│   │   ├── apollo_sequence_mapper.py      → Apollo Sequences: map_sequence() + v2.0 validate_sequence/repair_sequence/verify_enrollment
│   │   ├── apollo_volume_planner.py       → v2.0 — steady-state math (134/day → 400 sends/day), adaptive_reallocate()
│   │   ├── apollo_mailbox_capacity.py     → v2.0 — per-mailbox caps, warm-up curve (30→150/day over 14d), health gates
│   │   ├── apollo_feedback_tracker.py     → v2.0 — append-only event log, get_segment_stats(), get_mailbox_stats()
│   │   └── apollo_net_new_engine.py       → Orchestrator: discover → score → dedup → route → quota → write. v2.0 scale-execute + adaptive-execute modes
│   ├── .env                               → API credentials (NEVER commit)
│   ├── .env.example                       → Credential template
│   └── requirements.txt                   → Python dependencies
│
├── pipelines/                   → Specialized data pipelines (separate from main workflow)
│   ├── muqawil/                 → Contractors data pipeline (14,089 records, 80.7% completeness)
│   │   ├── muqawil_scraper.py   → Web scraper for contractor data
│   │   ├── requirements.txt     → Pipeline-specific dependencies
│   │   ├── pipeline/            → Processing scripts (21 files)
│   │   ├── output/              → Pipeline output: cleaned_contractors.json, muqawil_contractors.csv/xlsx
│   │   └── output_test/         → Test output directory
│   ├── engineering_offices/     → Ministry engineering offices pipeline (inactive — all zeros in last_activity_stats.json)
│   └── file_sync/               → Tri-directional sync engine (Local ↔ Drive ↔ GitHub)
│       ├── sync_engine.py       → Master orchestrator
│       ├── scan_local.py / scan_drive.py / scan_github.py → Source scanners
│       ├── sync_to_drive.py / sync_to_github.py / sync_to_local.py → Target writers
│       ├── build_manifest.py    → Unified manifest builder
│       ├── detect_conflicts.py / resolve_conflicts.py → Conflict handling
│       ├── backup_manager.py    → Pre-sync backups
│       └── 00_START_HERE.md     → Setup & usage guide
│
├── presentations/               → All presentation files
│   ├── english/
│   │   └── AI_Sales_OS_Presentation.pptx       → Main English technical deck (v4.1)
│   ├── arabic/
│   │   ├── عرض_تقديمي_AI_Sales_OS_v4.1.pptx   → Arabic v4.1 (latest)
│   │   └── عرض_تقديمي_v2.pptx                 → Arabic v2 overview
│   └── ceo_pitch/
│       ├── AI_Sales_OS_CEO_Pitch_v2.pptx       → Executive pitch deck (Arabic)
│       └── MUHIDE_Executive_Deck.pptx          → MUHIDE executive presentation
│
├── data/                        → Operational data
│   ├── imports/                 → Initial data import files (companies + contacts)
│   ├── logs/                    → Sync run logs and runtime stats JSON
│   ├── mapping/                 → Apollo↔Notion field mapping + setup tracker
│   ├── snapshots/               → Point-in-time JSON snapshots
│   ├── checkpoints/             → Backfill + long-run checkpoint state (resume-safe)
│   ├── scenarios/               → Operating Layer v3.0 scenario memory (incident learning)
│   ├── revenue_memory/          → Revenue Memory v1.0 — per-opportunity frozen snapshots (index.json + <opp_id>.json per closed deal, Decision #42)
│   └── operator_state.json      → Operating Layer v3.0 state memory (health, maturity, budgets)
│
├── docs/                        → Documentation
│   ├── start_here/              → Canonical entrypoint docs (QUICK_START, SYSTEM_OVERVIEW, PROJECT_MAP)
│   ├── reports/                 → Generated reports (v5/v6/v7/v8 audits + Arabic + strategic)
│   │   ├── EXECUTION_PLAN_v3.2.docx → Master execution plan (phases 1–4)
│   │   ├── AI_Sales_OS_Deep_Analysis.md → 12-section system analysis (v4.1)
│   │   ├── AI_Sales_OS_Comprehensive_Audit.docx → Comprehensive audit report
│   │   ├── AI_Sales_OS_Revenue_Gap_Analysis.docx → Revenue gap analysis
│   │   ├── AI_Sales_OS_Forensic_Pipeline_Audit_2026-04-13.docx → Forensic pipeline audit
│   │   ├── AI_Sales_OS_Notion_Audit_v1.0.docx → Notion workspace audit
│   │   ├── AI_Sales_OS_P1_Repair_Report_v6.3.docx → P1 repair report
│   │   ├── AI_Sales_OS_Restructuring_Report_v6.0.docx → v6.0 modular restructuring
│   │   ├── AI_Sales_OS_Revenue_Engine_Architecture_v6.docx → Revenue engine v6
│   │   ├── AI_Sales_OS_Company_Centric_Redesign_v5.0.docx → Company-Centric v5.0 design
│   │   ├── AI_Sales_OS_Execution_Engine_v1.0.docx → Execution Engine v1.0
│   │   ├── AI_Sales_OS_v8_Activation_First_Report.docx → v8 Activation-First report
│   │   ├── AI_Sales_OS_Agent_Skills_Architecture_v1.0.docx → Agent Skills architecture
│   │   ├── AI_Sales_OS_Claude_Operating_Layer_v1.0.docx → Operating Layer v1.0 design
│   │   ├── AI_Sales_OS_Semi_Autonomous_Operator_v2.0.docx → Semi-Autonomous Operator v2.0
│   │   ├── AI_Sales_OS_Production_Operator_v3.0.docx → Production-Grade Operator v3.0 (current)
│   │   ├── AI_Sales_OS_المراجعة_الشاملة_v6.0_أبريل_2026.docx → Arabic comprehensive review v6
│   │   ├── AI_Sales_OS_المرجع_الشامل_v5.1.docx → Arabic comprehensive reference (v5.1)
│   │   ├── AI_Sales_OS_دليل_التنفيذ_البرمجي.docx → Arabic developer implementation guide
│   │   └── AI_Sales_Actions_Integration.md → AI Sales Actions integration spec
│   ├── ops/                     → Operational reference docs (moved from root 2026-04-11)
│   │   ├── MANUAL.md            → System operation manual (v8.0)
│   │   ├── RUNBOOK.md           → Production runbook & incident response (v8.0)
│   │   ├── COMMAND_MAP.md       → Quick command reference map (v8.0)
│   │   ├── V2_BLUEPRINT.md      → v2.0 Operator-First blueprint
│   │   ├── FOLDER_REORG.md      → Folder reorganization planning doc
│   │   └── Gate2_Outreach_Playbook.md → Gate #2 outreach execution playbook
│   ├── notion-ops/              → Notion workspace setup and operator pages
│   │   └── v2/                  → v2.0 Operator-First layout (Lead Inbox, اليوم page)
│   ├── architecture/            → Technical architecture documentation
│   │   ├── FIELD_MAPPING_RULES.md → Apollo↔Notion field mapping rules
│   │   ├── TECHNICAL_REFERENCE.md → Technical reference
│   │   ├── Meeting_Call_Intelligence_Architecture_Assessment.md → Phase 3.5 architecture
│   │   ├── AI_Sales_OS_Sync_Architecture.html → Sync architecture (HTML)
│   │   ├── PHASE_1_*.md         → Phase 1 audit + schema + checklist + reference
│   │   └── GITHUB_SETUP_GUIDE.md → GitHub Actions setup instructions
│   ├── setup/                   → Setup and migration guides (Phase 1–4)
│   └── muhide/                  → MUHIDE-specific documentation + market analysis
│
├── commands/                    → CLI command reference (6 shell scripts)
│   ├── 00_README.md             → Command guide & recommended daily sequence
│   ├── 01_project_full_pipeline.sh → Full project pipeline commands (Sync→Score→Action→Monitor)
│   ├── 02_governance.sh         → Governance & data quality commands
│   ├── 03_scoring.sh            → Scoring & classification commands
│   ├── 04_cleanup.sh            → Cleanup & maintenance commands
│   ├── 05_muqawil_pipeline.sh   → Muqawil contractors pipeline commands
│   └── 06_engineering_offices.sh → Engineering offices pipeline commands
│
├── .claude/skills/              → 21 Claude Skills (12 domain + 5 Operating Layer + 4 live connectors) — shared-sales-os-rules is the foundation
├── .claude/workspace/           → Isolated workspace (evals/ + experiments/) — NOT in production skills
├── .github/workflows/           → daily_sync.yml (CI/CD — 2-job pipeline: Job1 Sync/Score/Decide + Job2 Orchestrate/Act/Track + weekly calibration)
├── archive/                     → Superseded scripts (v7_archived_scripts/), legacy docs, old presentations
└── .gitignore
```

---

## Active Scripts

| Script | Module | Purpose | Status |
|--------|--------|---------|--------|
| `core/constants.py` | core | Unified field names, score thresholds, SLA hours, seniority normalization map, ICP_INDUSTRY_SCORES, STAGE_INFER_FROM_OUTREACH | **ACTIVE** |
| `core/notion_helpers.py` | core | Shared Notion API utilities (create, update, preload, rate limiter) | **ACTIVE** |
| `core/daily_sync.py` | core | Apollo → Notion sync engine (**v8.0**, Company-Centric: **Activation-First contact filter** — requires owner+email only, no prior outreach needed (Decision #35). Apollo-First Ownership Priority, Primary/Supporting Owner, Company Metrics, Company Stage derivation, 3 modes, local timestamp filter, seniority normalization, safe booleans, Apollo signals + AI fields, **AI Sales Actions raw block** from typed_custom_fields, **Enrichment Layer** via `organizations/enrich` — fills Industry/Employees/Revenue/Keywords/Technologies) | **ACTIVE** |
| `core/doc_sync_checker.py` | core | Documentation drift validator [v4.1] | **ACTIVE** |
| `scoring/lead_score.py` | scoring | Lead Score v1.5 (0-100) + Lead Tier (HOT/WARM/COLD) + Sort Score — v1.5 adds Industry Fit (15%) + Recency Tiebreaker | **ACTIVE** |
| `scoring/action_ready_updater.py` | scoring | Evaluates 5 conditions to set Action Ready checkbox | **ACTIVE** |
| `scoring/score_calibrator.py` | scoring | Self-learning weight adjustment based on actual outcomes (v1.5 weights fixed) | **ACTIVE (v4.0)** |
| `scoring/company_priority_scorer.py` | scoring | Company Priority Score (Decision Layer v7.0) — computes CPS + Priority Tier + Best Contact + Next Action per company | **ACTIVE (v7.0)** |
| `automation/auto_tasks.py` | automation | Action Engine v3.0 — CPS-Driven: routes tasks by Priority Tier (P1→Urgent Call/Strategic Email, P2→Follow-up/Scheduled Call, P3→No task), AI Action Type variants, CPS+Priority Reason+AI Call Hook in description, targeted per-page fetch, legacy Lead Tier fallback | **ACTIVE (v3.0)** |
| `automation/auto_sequence.py` | automation | Auto-enrolls Action Ready contacts into Apollo Sequences | **ACTIVE (v4.0)** |
| `automation/outcome_tracker.py` | automation | Outcome Tracker **v2.0** — full 6-outcome intelligence: Meeting Scheduled/Interested/Follow-up Needed/No Response/Not Interested/Wrong Contact. Sets Contact Responded, Last Contacted, Meeting Booked, Replied, Outreach Status, Stage per outcome. Writes `Sales Outcome` (Won/In Progress/Lost) on task. DNC chain: Not Interested→Outreach=Do Not Contact; Wrong Contact→Stage=Archived. Guard rails prevent data regression. | **ACTIVE (v2.0)** |
| `automation/lead_inbox_mover.py` | automation | **v0.2** — Moves Qualified leads from 📥 Lead Inbox into real Company + Contact records. Two modes: `backfill` (retroactive for already-Moved leads missing CRM refs) and `forward` (new Qualified leads). Dedup: Company by Domain → Name, Contact by Email. Writes CRM Company Ref, CRM Contact Ref, CRM Sync State, CRM Synced At back to Lead Inbox. Generic email domains excluded from domain dedup. Pipe-separated multi-person emails are stripped and flagged in Notes. | **ACTIVE (v0.2)** |
| `automation/channel_router.py` | automation | **Channel Router v1.0** — 4-track classifier (A=Direct Reply, B=Interested, C=Stale Re-engage, D=Bad Data) for EO + Contractor contacts blocked from Apollo automation. Two modes: Mode A (create Notion task), Mode B (export WhatsApp/phone queue as JSON + CSV). Saudi phone normalization, bilingual message templates, contact-level task dedup, Notion writeback (Follow-up Track, Next Best Action, Next Action Due, Automation Eligible). Dry-run default (`--execute` required). Writes `last_channel_router_stats.json`. | **ACTIVE (v1.0)** |
| `governance/ingestion_gate.py` | governance | Ingestion Gate v6.0 — validates companies (≥2 of 5 ICP criteria) and contacts (all 4 gates) before entry into Notion; prevents junk data at source | **ACTIVE (v6.0)** |
| `governance/data_governor.py` | governance | Data Governor v6.1 — audits existing Notion records against ingestion gates, archives unqualified, enforces company-contact links and owner assignment, generates data quality report | **ACTIVE (v6.1)** |
| `governance/audit_ownership.py` | governance | Audits ownership gaps across all 5 Notion DBs (Contacts, Companies, Tasks, Meetings, Opportunities) and reports unowned records | **ACTIVE** |
| `governance/pipeline_orchestrator.py` | governance | **Pipeline Orchestrator v1.0 (Decision #38)** — Source routing + conflict holds. Cross-DB source inference (email/phone lookup + domain patterns + Apollo ID). Writes 10 orchestration fields (Pipeline Source, Source History, ICP Type, Primary Pipeline, Pipeline Priority, Routing Authority, Conflict Status, Preferred Channel, Execution Mode, Next Best Engine). Feeds the auto_tasks + auto_sequence orchestration guards. Writes `last_orchestration_stats.json`. | **ACTIVE (v1.0)** |
| `governance/dedup_resolver.py` | governance | **Dedup Resolver v1.0 (Decision #38)** — Non-destructive cross-pipeline duplicate scanner. Identifies overlapping contacts/companies across Apollo / Engineering Offices / Contractors and recommends canonical ownership. Recommendations only, no writes. | **ACTIVE (v1.0)** |
| `enrichment/job_postings_enricher.py` | enrichment | Intent proxy — uses Apollo Job Postings API for intent scoring | **ACTIVE (v4.0)** |
| `enrichment/analytics_tracker.py` | enrichment | Apollo Analytics → Notion engagement sync | **ACTIVE (v4.0)** |
| `enrichment/muhide_strategic_analysis.py` | enrichment | AI engine — scores all companies vs MUHIDE ICP (Fit Score + Priority) | **ACTIVE** |
| `meetings/meeting_tracker.py` | meetings | Meeting sync v2.0 — Company-Centric: auto-links Company from Contact, propagates Company Stage → Meeting, assigns Meeting Owner from Primary Company Owner | **ACTIVE** |
| `meetings/meeting_analyzer.py` | meetings | Claude AI analysis of meeting notes → key takeaways, sentiment, next steps | **ACTIVE (v4.1) — requires ANTHROPIC_API_KEY** |
| `meetings/opportunity_manager.py` | meetings | Opportunity Manager v2.0 — Company-Centric: ONE active opportunity per company, stakeholder tracking, Buying Committee Size, company-level stage advancement, stale deal detection (14 days) | **ACTIVE** |
| `monitoring/health_check.py` | monitoring | Post-pipeline health validator (checks stats files for anomalies) | **ACTIVE** |
| `monitoring/morning_brief.py` | monitoring | Daily intelligence report (urgent calls, tasks, replies, stats) | **ACTIVE (v4.0)** |
| `monitoring/dashboard_generator.py` | monitoring | Pulls live Notion Contacts + Companies data → aggregates by account → injects into Sales_Dashboard_Accounts.html via regex template injection | **ACTIVE (v4.2)** |
| `monitoring/conversion_dashboard.py` | monitoring | **NEW v1.0** — Full conversion funnel: Task→Outcome→Meeting→Opportunity→Revenue. 8-stage funnel, owner perf, loss analysis, bottleneck ID. Writes `last_conversion_stats.json` + `dashboards/active/Conversion_Dashboard.html` | **ACTIVE (v1.0)** |
| `webhooks/webhook_server.py` | webhooks | Apollo webhook receiver (logs → scripts/webhooks/logs/webhook_events.log) | **ACTIVE** |
| `webhooks/verify_links.py` | webhooks | Contact-company link verifier | **ACTIVE** |
| `core/ai_sales_actions_parser.py` | core | Parses Apollo AI Sales Actions typed_custom_field (Decision #26) — used by ai_sales_actions_enricher | **ACTIVE** |
| `enrichment/ai_sales_actions_enricher.py` | enrichment | Parses AI Sales Actions raw block → writes sub-fields (AI Priority, AI Fit, AI Tone, AI Call Hook) to Companies DB (now in pipeline v7.0) | **ACTIVE — now in pipeline (v7.0)** |
| `enrichment/reply_intelligence.py` | enrichment | Reply Intelligence Engine — classifies replied contacts (Status/Reason/Probability/Action/Confidence), writes 6 AI fields, idempotent, independent layer | **ACTIVE** |
| `governance/full_reset_notion.py` | governance | ⚠️ **DANGER: Full Notion DB wipe** — archives/deletes all records. NEVER run in production. Dev/reset tool only. | **ADMIN ONLY** |

**Log file locations (v6.2 fix):** All scripts now write logs to their own module subdir relative to the script file:
- `scripts/core/daily_sync.log`, `scripts/scoring/lead_score.log`, `scripts/automation/auto_tasks.log`, etc.
- This ensures GitHub Actions artifact upload paths match actual log locations.
- Logs are gitignored via `*.log` pattern.

Superseded scripts (still in archive/ but replaced by core/daily_sync.py):
- `sync_companies.py`, `sync_contacts.py`, `apollo_sync_scheduler.py`, `initial_load_from_csv.py`

---

## core/daily_sync.py — Sync Engine v5.3 (Company-Centric + Enrichment)

### Three Modes

| Mode | Usage | Description |
|------|-------|-------------|
| `--mode incremental` | Daily use | Last N hours (default 24h). GitHub Actions uses `--hours 26` for overlap. |
| `--mode backfill` | Gap recovery | Historical range with checkpoint. Resumes from `backfill_checkpoint.json` if interrupted. |
| `--mode full` | First-time / rebuild | ALL records. Alphabetical A-Z partitioning to handle Apollo's 50K pagination limit. |

### Key Technical Details

- **Triple Dedup:** Apollo ID → Email → in-memory `seen_ids` set. No duplicates possible.
- **Pre-loading:** Loads ALL existing Notion records into memory before sync to minimize API calls.
- **Alphabetical Partitioning (full mode):** Splits queries A-Z + numbers because Apollo caps at 50,000 results per search.
- **Seniority Normalization:** Uses `SENIORITY_NORMALIZE` dict from core/constants.py to unify "C-Suite"/"C suite"/"c-suite" variants.
- **Safe Boolean Writing:** Only writes engagement checkboxes (Email Sent, Replied, etc.) if Apollo explicitly returns the field — prevents overwriting manual True with False.
- **Rate Limiting:** 5x exponential backoff on 429/500 errors.
- **Parallel Workers:** `MAX_WORKERS = 3` for Notion writes.
- **Local Timestamp Filter (v4.2):** After Apollo fetch, a client-side filter drops any record whose `updated_at` is before the requested `since` datetime. Fixes issue where Apollo's date-only API filter was returning all 44,877 contacts on every incremental run, causing 4-5 hour runtimes instead of minutes.
- **Contact Qualification Filter (v8.0 — Activation-First):** After fetching contacts, applies two hard gates before sync: (1) `owner_id` must exist, (2) must have an email address. **v8.0 change (Decision #35):** Removed the v4.4 requirement for `emailer_campaign_ids` (prior email outreach). That gate was the #1 root cause of 0 tasks / 0 sequences / all-P3 scores — it blocked ALL pre-outreach contacts from entering Notion, preventing the system from ever creating tasks or enrolling contacts in sequences. Pre-outreach contacts now sync with Outreach Status = empty, making them eligible for scoring, Action Ready evaluation, and sequence enrollment.
- **Contact Owner Sync (v4.4):** Maps Apollo `owner_id` to display names (Ibrahim/Ragheed/Soha) via `APOLLO_OWNER_MAP` in core/constants.py. Writes to `Contact Owner` field in Notion as **rich_text**. The Notion schema confirms the field type is `text` (rich_text) — code and schema are aligned. Written via `_rt()` helper in core/daily_sync.py.
- **Company Ownership (v5.1 — Apollo-First):** After contact sync, runs `compute_company_ownership(contacts, company_lookup, accounts=accounts)` with priority logic: **(1)** if the Apollo Account has `owner_id` → mapped via `APOLLO_OWNER_MAP` becomes Primary Company Owner and Supporting Owners is cleared (Apollo is authoritative); **(2)** otherwise falls back to v5.0 contact-based logic (owner with most contacts, tie-break: most recent activity → Primary; others → Supporting). Unknown `owner_id` values log a warning and drop to fallback. Writes Primary Company Owner as select, Supporting Owners as rich_text. See Decision #27.
- **Company Metrics (v5.0):** `compute_company_metrics()` writes Active Contacts count, Emailed Contacts count, Engaged Contacts count, Last Engagement Date, and Sales OS Active checkbox per company.
- **Company Stage (v5.0):** `compute_company_stage()` derives stage from contact signals: Meeting Booked → "Meeting", Replied/Opened → "Engaged", Email Sent → "Outreach", else → "Prospect". Respects priority — does NOT overwrite Meeting, Opportunity, Customer, or Churned stages.
- **Apollo Signals (v4.3):** Contacts sync now pulls Intent Strength, Job Change Event/Date, and AI Decision from `typed_custom_fields`. Companies sync now pulls Headcount Growth (6/12/24 month) and AI Qualification Status/Detail from `typed_custom_fields`.
- **Enrichment Layer (v5.3):** After fetching accounts from `accounts/search` (which does NOT return industry, employees, or revenue), calls Apollo's `organizations/enrich` endpoint per-account to fill missing firmographic data. Merges enrichment data (industry, estimated_num_employees→num_employees, annual_revenue, keywords, technology_names→technologies, short_description, annual_revenue_printed→estimated_annual_revenue) into account dicts BEFORE `sync_companies()`. Controlled via `--enrich-mode` flag: `missing` (default, only enrich accounts with empty critical fields), `all` (all accounts with domain), `force` (ignore 30-day cache), `skip` (disable). Rate-limited: 0.3s between requests + exponential backoff on 429/5xx. 30-day disk cache (`enrich_cache.json`) prevents redundant API calls. Per-account failure is non-fatal — logged and skipped. `--enrich-limit N` caps enrichment count per run.
- **Engagement Booleans (v5.3 audit note):** The `bool_fields` block in `format_contact_from_api()` (Email Sent, Replied, etc.) is a dead code path — Apollo `contacts/search` does not include these keys. The actual source for engagement booleans is `enrichment/analytics_tracker.py`. Block retained as defensive safety net.

### Commands

```bash
python core/daily_sync.py --mode incremental --days 7    # last 7 days
python core/daily_sync.py --mode backfill --days 365      # full year with checkpoint
python core/daily_sync.py --mode full                     # everything (2-4 hours)
python core/daily_sync.py                                 # defaults to incremental --hours 24

# Enrichment control
python core/daily_sync.py --mode incremental --enrich-mode missing   # enrich only empty fields (default)
python core/daily_sync.py --mode incremental --enrich-mode all       # enrich all accounts with domain
python core/daily_sync.py --mode incremental --enrich-mode force     # ignore cache, re-enrich everything
python core/daily_sync.py --mode incremental --enrich-mode skip      # skip enrichment entirely
python core/daily_sync.py --mode incremental --enrich-limit 100      # cap at 100 enrichments per run
python core/daily_sync.py --mode incremental --dry-run               # log what would be enriched, no API calls
```

---

## scoring/lead_score.py — Scoring Engine

Now writes **Lead Score** (0-100), **Lead Tier** (HOT/WARM/COLD select), and **Sort Score** in a single update.

### Formula (v1.5 — current calibrated weights)

```
Score = (Intent × 10%) + (Engagement × 10%) + (Company Size × 35%) + (Seniority × 30%) + (Industry Fit × 15%)
Sort Score = (Lead Score × 100) + Recency Bonus (0-100)
```

**v1.5 changes from v1.1:** Added Industry Fit (15%) — MUHIDE ICP alignment. Reduced Size 45%→35%, Seniority 35%→30%.

**Sort Score purpose:** Breaks the 56% ceiling effect (HOT leads all at 100/100). Sort by `Sort Score DESC` in Notion HOT views — untouched leads (never contacted) surface first, recently contacted leads drop to bottom within the same score tier.

**Industry Fit Score:** Defined in `ICP_INDUSTRY_SCORES` in scoring/constants.py. Financial Services/Banking/FinTech = 100, Retail/Entertainment = 15-20, Unknown = 30.

**Why these weights?** Most contacts are cold Apollo data with no outreach history. Intent and Engagement are mostly empty, so giving them high weight would make scores meaninglessly low. Size, Seniority, and Industry are available for nearly all records and provide the best signal right now.

### Future v2.0 weights (activate ONLY when signals data exists)

```
Score = (Intent × 30%) + (Engagement × 25%) + (Signals × 25%) + (Size × 10%) + (Seniority × 10%)
```

**IMPORTANT:** Do NOT switch to v2.0 weights until job postings, job change, and intent trend data are actually populated. Giving 25% weight to empty fields would weaken all scores.

### Lead Classification

**NOTE:** The code implements exactly 3 tiers. WARM-HIGH was removed — the code uses HOT/WARM/COLD only.

| Tier | Score | Task Type | Action | SLA |
|------|-------|-----------|--------|-----|
| **HOT** | ≥ 80 | Urgent Call | Call today — high-value decision makers | 24 hours |
| **WARM** | ≥ 50 | Follow-up | Follow up via email | 48 hours |
| **COLD** | < 50 | — | No action — monitor only | — |

### Expected Calibration Targets

- HOT: 0.5–2% of total contacts
- WARM: 10–20%
- COLD: 80%+ (normal for cold Apollo data — this is expected, not a problem)

### Commands

```bash
python scoring/lead_score.py                # score unscored contacts only
python scoring/lead_score.py --force        # recalculate ALL scores
python scoring/lead_score.py --dry-run      # calculate but don't write
```

---

## automation/auto_tasks.py — Action Engine v3.0 (CPS-Driven)

Creates Notion tasks at the **company level** using CPS Priority Tier routing. ONE task per company per task type, not one per contact. Falls back to legacy Lead Tier logic if CPS data is absent.

### CPS Priority Rules (v3.0 — Primary)

| Priority Tier | AI Action Type | Priority | Task Type | Action | Channel | SLA |
|---------------|---------------|----------|-----------|--------|---------|-----|
| **P1** | default | Critical | **Urgent Call** | CALL | Phone | 24 hours |
| **P1** | Email | Critical | **Strategic Email** | EMAIL | Email | 24 hours |
| **P2** | default | High | **Follow-up** | FOLLOW-UP | Email | 48 hours |
| **P2** | Call | High | **Scheduled Call** | CALL | Phone | 48 hours |
| **P3** | — | — | — | — | — | No task created |

**AI Action Type** is derived from the company's `Next Action` field (set by Company Priority Scorer). If it contains "Email" → Strategic Email variant; if it contains "Call" → Scheduled Call variant; otherwise → default for that tier.

### Legacy Fallback Rules (when CPS data absent)

| Tier | Min Score | Priority | Task Type | SLA |
|------|-----------|----------|-----------|-----|
| **HOT** | ≥ 80 | Critical | **Urgent Call** | 24 hours |
| **WARM** | ≥ 50 | High | **Follow-up** | 48 hours |

### Company-Centric Rules (v5.0+)

- **ONE task per company per task type** — contacts are grouped by company, best-scored contact selected as primary
- **Task Owner** = CPS Action Owner → Primary Company Owner → Contact Owner fallback
- **Owner Source** field tracks provenance: "Company Primary" or "Contact Owner"
- **CPS context** in task description includes: CPS score, Priority Tier, Priority Reason, AI Call Hook (when available)
- **Company context** shows all contacts at the company with scores
- **Company Stage at Creation** recorded for audit trail

### Duplicate Prevention

Before creating a task, checks the Tasks DB for any existing open task (Status ≠ "Completed") linked to the same **company** with the same task type. If one exists, the company is skipped.

### Performance (v3.0)

- **Targeted per-page fetch** — only fetches company pages for companies that have Action Ready contacts (~53 pages), NOT the full 16K Companies DB. Reduces preload from 15+ minutes to ~53 seconds.
- Three data layers extracted per company in single pass: Owner data, AI data (AI Call Hook, AI Action Type), CPS data (CPS, Priority Tier, Next Action, Priority Reason, Action Owner, Action SLA).

### Commands

```bash
python automation/auto_tasks.py                    # create tasks for all Action Ready contacts
python automation/auto_tasks.py --dry-run          # show what would be created
python automation/auto_tasks.py --limit 20         # limit to first N contacts (testing)
python automation/auto_tasks.py --mark-overdue     # only check and log overdue tasks
```

---

## scoring/action_ready_updater.py — Action Ready Evaluator

Evaluates and writes the `Action Ready` checkbox for all scored contacts. A contact is Action Ready ONLY if ALL 5 conditions are met:

1. Lead Score >= 50
2. Do Not Call = False
3. Outreach Status NOT in {Do Not Contact, Bounced, Bad Data}
4. Stage is NOT "Customer" or "Churned"
5. Has at least one contact method (email or phone)

### Commands

```bash
python scoring/action_ready_updater.py              # update all scored contacts
python scoring/action_ready_updater.py --dry-run    # show what would change
```

---

## monitoring/health_check.py — Pipeline Health Validator

Runs after the pipeline to validate results by checking stats JSON files.

### Checks

- **CRITICAL:** Zero records processed (sync may have failed)
- **WARNING:** High duplicate rate (>5%)
- **WARNING:** Failed records in sync
- **WARNING:** Action Engine errors
- **INFO:** Zero tasks created (all contacts may already have open tasks)

### Commands

```bash
python monitoring/health_check.py              # run all checks
python monitoring/health_check.py --strict     # exit 1 on any warning (not just critical)
```

---

## monitoring/conversion_dashboard.py — Conversion Dashboard (v1.0)

Full-funnel revenue intelligence layer. Queries all 5 Notion databases and computes the complete conversion funnel from task execution through to closed revenue.

### 8-Stage Funnel

| Stage | Metric | Source |
|-------|--------|--------|
| 1. Tasks Created | Auto-sales tasks (Urgent Call / Follow-up / Strategic Email / Scheduled Call) | Tasks DB |
| 2. Tasks Completed | Status = Completed | Tasks DB |
| 3. Positive Outcomes | Meeting Scheduled + Interested | Tasks DB (Call Outcome) |
| 4. Meetings Booked | Contact.Meeting Booked = True | Contacts DB |
| 5. Meetings Held | Outcome ≠ No Show | Meetings DB |
| 6. Opportunities Created | Total Opportunities | Opportunities DB |
| 7. Active Opportunities | Stage = Discovery / Proposal / Negotiation | Opportunities DB |
| 8. Closed Won | Stage = Closed Won | Opportunities DB |

### Report Sections

1. **Top Funnel** — task creation, completion rate, task types, overdue breakdown
2. **Mid Funnel** — outcome distribution, reply rate, meeting show rate, positive rate
3. **Bottom Funnel** — opportunities by stage, win rate, pipeline value, stale deals
4. **Owner Performance** — per-owner table: tasks created, completion %, success rate, meetings
5. **Loss Analysis** — Not Interested, Wrong Contact, No Response, Stale Deals, Closed Lost
6. **Bottleneck Identification** — automatic detection of the single worst pass-through rate in the funnel

### Outputs

- `monitoring/last_conversion_stats.json` — structured JSON for health_check.py integration
- `dashboards/active/Conversion_Dashboard.html` — standalone HTML with Chart.js funnel + donut + bar charts

### Commands

```bash
python monitoring/conversion_dashboard.py                # full report (all time)
python monitoring/conversion_dashboard.py --days 30      # last 30 days only
python monitoring/conversion_dashboard.py --dry-run      # compute + print, no file writes
python monitoring/conversion_dashboard.py --no-html      # skip HTML generation
```

---

## enrichment/job_postings_enricher.py — Intent Proxy (v4.0)

Uses Apollo's Job Postings API as a proxy for Intent Score. Companies that are actively hiring in relevant roles = higher buying intent.

### Scoring Components (0-100)
- **Job Volume (0-40):** Number of open positions
- **Recency (0-20):** How recently jobs were posted
- **Relevance (0-25):** Keywords matching our solution areas (insurance, risk, compliance, finance, etc.)
- **Growth Signals (0-15):** Hiring across multiple departments

Writes `Job Postings Intent` to Companies DB, then propagates to linked Contacts' `Primary Intent Score`. Uses 7-day cache to avoid redundant API calls.

### Commands

```bash
python enrichment/job_postings_enricher.py                    # enrich all HOT/WARM companies
python enrichment/job_postings_enricher.py --dry-run          # preview without writing
python enrichment/job_postings_enricher.py --limit 20         # limit to first N companies
python enrichment/job_postings_enricher.py --tier HOT         # only HOT companies
python enrichment/job_postings_enricher.py --no-cache         # ignore 7-day cache
```

---

## automation/auto_sequence.py — Auto Sequence Enrollment (v4.0)

Automatically enrolls Action Ready contacts into Apollo Sequences based on Lead Tier + Role category. Round-robins between senders.

### Sequence Mapping

Maps (Tier, Role) → specific Apollo sequence. Role detection uses seniority + title keywords to classify contacts as: CEO, CFO, Sales, Legal, or General.

### Sender Round-Robin

Alternates between `ragheed` and `ibrahim` email accounts (2 accounts each: joinmuhide.com + ratlfintech.com/muhide.com).

### Safety

- Skips contacts already "In Sequence"
- Skips DNC and blocked outreach statuses
- Updates Notion `Outreach Status → "In Sequence"` after enrollment
- Default limit of 50 per run in pipeline

### Commands

```bash
python automation/auto_sequence.py                     # enroll all eligible contacts
python automation/auto_sequence.py --dry-run           # preview without enrolling
python automation/auto_sequence.py --limit 10          # limit to first N
python automation/auto_sequence.py --tier HOT          # only HOT contacts
python automation/auto_sequence.py --sender ragheed    # force specific sender
```

---

## enrichment/analytics_tracker.py — Analytics & Engagement Sync (v4.0)

Pulls Apollo Analytics data and syncs engagement signals back to Notion contacts. Closes the feedback loop by bringing real engagement data into the CRM.

### What It Does

1. **Engagement Sync:** Checks contacts in active outreach (In Sequence, Sent, Opened) and updates Notion booleans (Replied, Email Opened, Email Sent) from Apollo data
2. **Analytics Report:** Generates performance reports broken down by seniority, company size, and weekly trends

### Commands

```bash
python enrichment/analytics_tracker.py                    # full sync + report
python enrichment/analytics_tracker.py --dry-run          # preview without writing
python enrichment/analytics_tracker.py --days 7           # last N days
python enrichment/analytics_tracker.py --export           # save report to file
python enrichment/analytics_tracker.py --skip-sync        # report only, no Notion writes
```

---

## scoring/score_calibrator.py — Self-Learning Weights (v4.0)

Analyzes actual engagement outcomes and recommends weight adjustments for scoring/lead_score.py. The feedback loop: Score → Action → Outcome → Calibrate → Better Score.

### Safety Rails

- `MAX_WEIGHT_CHANGE = 0.10` per cycle (no sudden jumps)
- `MIN_WEIGHT = 0.05` (no component goes to zero)
- `MIN_EMAILS_FOR_CALIBRATION = 100` (need enough data)
- Saves full history in `calibration_history.json`
- Never auto-applies unless `--apply` flag is explicitly used

### Commands

```bash
python scoring/score_calibrator.py                  # analyze + recommend (no changes)
python scoring/score_calibrator.py --apply          # apply recommended weights
python scoring/score_calibrator.py --days 90        # analyze last 90 days
python scoring/score_calibrator.py --export         # save analysis to file
```

**IMPORTANT:** Weekly pipeline runs calibrator in review-only mode (no --apply). Manual review required before applying.

---

## monitoring/morning_brief.py — Daily Intelligence Report (v4.0)

Generates a daily morning brief with everything a sales rep needs to know.

### Sections

1. **Urgent Calls:** HOT leads not yet contacted
2. **Today's Tasks:** Due today + overdue
3. **Recent Replies:** Contacts that responded
4. **Pipeline Summary:** HOT/WARM/COLD counts
5. **Email Performance:** Last 7 days from Apollo Analytics

### Commands

```bash
python monitoring/morning_brief.py                 # generate today's brief (stdout)
python monitoring/morning_brief.py --output file   # save to markdown file
python monitoring/morning_brief.py --days 1        # look back N days for activity
```

---

## core/constants.py — Unified Constants

Single source of truth for all field names, score thresholds, SLA hours, and seniority normalization. Changing a field name here changes it across all scripts that import from core/constants.

Key exports: `FIELD_*` constants, `SCORE_HOT`/`SCORE_WARM`, `SLA_*_HOURS`, `SENIORITY_NORMALIZE`, `OUTREACH_BLOCKED`, `COMPANY_STAGE_*` values, `TEAM_MEMBERS` set, `APOLLO_OWNER_MAP`

**Intent helpers (v6.1 — Decision #28):** `has_real_intent(record) → (bool, [reasons])`, `company_has_real_intent(contacts) → (bool, [reasons])`, `EMAIL_OPEN_COUNT_INTENT_THRESHOLD = 2`, `INTENT_REASON_*` labels, `FIELD_INTERNAL_FORWARD_DETECTED`, `FIELD_REPEATED_ENGAGEMENT_DETECTED`, `FIELD_HAS_INTENT_SIGNAL`.

**Stage conflict guards (v6.1 — Decision #29):** `STAGE_PRIORITY` lattice (Prospect=1 → Archived=8), `STAGE_TERMINAL = {Customer, Churned, Archived}`, `is_stage_regression(current, new) → bool`. Unknown current stage is treated as priority 0 (never blocks forward progress).

**Freshness guard (v6.1 — Decision #29):** `FRESHNESS_MAX_AGE_HOURS = 26`, `FRESHNESS_STATS_FILES = (enrichment/last_analytics_stats.json, automation/last_outcome_stats.json, meetings/last_meeting_tracker_stats.json)`, `check_pipeline_freshness(base_dir, max_age_hours) → {fresh, checked, oldest_age_hours, max_age_hours}`. Used by `data_governor` as Step 0 of `run()` — downgrades enforce→dry-run on stale signals.

---

## Notion Schema

### Companies Database

Key fields: Name, Domain, Industry, Employee Count, Apollo Account ID (primary key), Website, Phone, Country, City, Annual Revenue, Headcount Growth 6M/12M/24M, AI Qualification Status (Qualified/Disqualified/Possible Fit), AI Qualification Detail, Company Owners (multi-select: derived from Contact Owners), **Primary Company Owner** (select: Ibrahim/Ragheed/Soha — owner with most contacts), **Supporting Owners** (rich_text: other owners), **Company Stage** (select: Prospect/Outreach/Engaged/Meeting/Opportunity/Customer/Churned/Archived), **Active Contacts** (number), **Emailed Contacts** (number), **Engaged Contacts** (number), **Last Engagement Date** (date), **Account Engagement Score** (number 0-100), **Buying Committee Strength** (select: Strong/Moderate/Weak), **Company Health** (select: Green/Yellow/Red), **Sales OS Active** (checkbox)

### Contacts Database

Key fields: Name, Email, Title, Seniority, Lead Score (number 0-100), Lead Tier (HOT/WARM/COLD select), Action Ready (checkbox), **Contact Owner** (**text/rich_text** — Notion field type confirmed as `text`. Written by core/daily_sync.py via `_rt()` as plain text: Ibrahim/Ragheed/Soha. Code and schema are aligned — no mismatch.), Intent Score, Intent Strength, Outreach Status, Stage, Do Not Call, Email Sent/Opened/Bounced, Replied, Meeting Booked, Demoed, Last Contacted, Contact Responded, First Contact Attempt, Opportunity Created, Job Change Event, Job Change Date, AI Decision, Email Open Count, Emails Sent Count, Emails Replied Count, Apollo Contact ID (primary key), Company (relation to Companies)

### Tasks Database

Key fields: Task Title (title), Priority (select: Critical/High/Medium/Low), Status (**status type** — NOT select — values: "Not Started"/"In Progress"/"Completed"), Due Date, Start Date, Task Type, Team, Contact (relation), Company (relation), Opportunity (relation), Context, Description, Expected Outcome, Auto Created (checkbox), Automation Type (select), Trigger Rule, Completed At, **Task Owner** (select: Ibrahim/Ragheed/Soha), **Owner Source** (select: Company Primary/Contact Owner/Manual), **Company Stage at Creation** (rich_text), **Call Outcome** (select: Meeting Scheduled/Interested/Follow-up Needed/No Response/Not Interested/Wrong Contact — canonical values as of v2.0 2026-04-18; legacy values Connected/No Answer/Left Voicemail/Wrong Number/Callback Requested were migrated), **Sales Outcome** (select: Won/In Progress/Lost — NEW v2.0, computed by outcome_tracker.py from Call Outcome), **Outcome Notes** (rich_text)

**IMPORTANT:** Tasks DB Status field is `status` type, not `select`. Use `{"status": {"name": "Not Started"}}` not `{"select": ...}`.

**IMPORTANT:** Tasks DB Status field is `status` type, not `select`. Use `{"status": {"name": "Not Started"}}` not `{"select": ...}`.

### Opportunities Database (v5.0 Company-Centric)

Key fields: Opportunity Name (title), Stage (**status type**: Discovery/Proposal/Negotiation/Closed Won/Closed Lost), Deal Value, ARR, Probability (select), Expected Close Date, Actual Close Date, Deal Health (select: Green/Yellow/Red), Risk Level, Blockers, Next Action, Notes, Primary Contact (relation), Company (relation), Opportunity Owner (select), Team, Currency, Contract Term, Record Source, Opportunity ID, **Stakeholder Contacts** (rich_text: names of all involved contacts), **Company Owner Snapshot** (rich_text), **Buying Committee Size** (number), **Decision Maker Identified** (checkbox), **Revenue Priority** (select: Tier 1/Tier 2/Tier 3)

### Meetings Database (v5.0 Company-Centric)

Key fields: Meeting Title (title), Meeting Type (select), Scheduled Date, Duration, Outcome (select), Meeting Notes, Key Takeaways, Decision Made, Next Steps, Meeting Link, Number of Attendees, Meeting Organizer, Timezone, Primary Contact (relation), Company (relation), Opportunity (relation), Agenda, **Meeting Owner** (select: Ibrahim/Ragheed/Soha), **Participants** (rich_text), **Outcome Impact** (select: Stage Advance/No Change/Stage Regress), **Next Step Owner** (select: Ibrahim/Ragheed/Soha)

### Lead Inbox Database (v2.0 Operator-First — NEW 2026-04-10)

Live URL: https://www.notion.so/b9ae8e060ca64fc9a7f5d8706e229b59 | Data Source ID: `64aec610-22b2-4444-a8a5-80c238a86633`

Single intake point for all non-Apollo leads. 12 fields: Name (title), Source (select: **6 values** — Manual/Referral/Import/Muqawil/Other/Apollo-reserved; Business Card is handled via Source=Manual + Notes prefix "من معرض/حدث:"), Company Name (rich_text), Email, Phone, Title (rich_text), **Status (status type)** with **fully customized options**: New/Review (In progress)/Qualified/Rejected/Duplicate/Moved (Complete group), Warm Signal (rich_text), Intake Owner (select: Ibrahim/Ragheed/Soha), Intake Date (date), Notes (rich_text), Rejection Reason (select: Not ICP/No Contact Info/Duplicate/Low Quality/Other). State machine: New → Review → Qualified/Rejected/Duplicate → Moved. **5 Arabic views active:** 🆕 جديد (Status=New), 🔍 قيد المراجعة (Status=Review), ✅ جاهز للنقل (Status=Qualified), 🗄️ مؤرشف (Status IN Moved/Rejected/Duplicate), 📋 كل السجلات (grouped by Status). **3 templates:** ➕ Manual, 🤝 Referral (with "من أحاله" body), 💳 Business Card (Source=Manual + Notes prefix). Validation checklist page "✅ 📥 Lead Inbox — Validation Checklist" with 12 tests attached in Notion.

### ⭐ اليوم Page (v2.0 Operator-First — NEW 2026-04-10)

Live URL: https://www.notion.so/33e69eddf30181548db3cbe78bfc7a71

The single page the operator opens each morning. 6 sections: Header/System Status, 📞 اتصل اليوم (linked Tasks: Urgent Call, Due ≤ today), ✉️ تابع اليوم (linked Tasks: Follow-up, Due ≤ today), 💼 الصفقات (linked Opportunities: Stage not Closed), 📥 Inbox Summary (linked Lead Inbox: Status = New), 📝 ملاحظات اليوم (daily toggles). Linked database view blocks must be inserted manually in Notion UI (API cannot create linked view blocks); the page contains HTML comment placeholders with the exact spec for each view.

### Other Databases

Activities, Email Hub — used for execution workflow.

---

## Primary Key Rules (CRITICAL)

- **Companies:** Primary Key = `Apollo Account ID`. Validation = `Domain`.
- **Contacts:** Primary Key = `Apollo Contact ID`. Validation = `Email`.
- NEVER create duplicates if Apollo ID exists — ALWAYS update.
- NEVER match based on name only.

---

## Data Rules

1. **Never overwrite manual data.** Fields like Owner, Status, Notes, Stage — if manually edited, Apollo data must not overwrite them.
2. **Update only missing or dynamic fields.** Empty fields, engagement data, intent scores, last contacted.
3. **No orphan contacts.** Every contact MUST be linked to a company. If no company found: log as orphan, do NOT create.
4. **Companies before Contacts.** Company sync must complete before contact sync.
5. **No invented data.** Never guess or fabricate values for empty fields.
6. **No unowned contacts.** Every contact synced MUST have an Apollo owner_id. Contacts without owners are filtered before sync.
7. **Pre-outreach contacts allowed (v8.0).** Contacts with an owner and email are synced even without prior outreach. The v4.4 rule requiring `emailer_campaign_ids` was removed in Decision #35 — it was the root cause of the system being unable to create tasks or enroll contacts in sequences. Pre-outreach contacts enter with Outreach Status = empty and are eligible for scoring, Action Ready, and sequence enrollment.
8. **Company Owners = derived.** Company Owners multi-select is computed from Contact Owners, NOT from Apollo Account owner_id (which is usually null).

---

## GitHub Actions Pipeline (v8.3 — Activation-First + Decision Layer + Pipeline Orchestration)

**File:** `.github/workflows/daily_sync.yml`
**Schedule:** Daily at 7:00 AM KSA (04:00 UTC)
**Version:** 8.3 (adds Pipeline Orchestrator step in Job 2. Carries forward: Activation-First — Decision #35 + #36, gate strict→audit, CPS min components 2→1, Decision Layer v7.0, AI Sales Actions in Job 1, CPS-Driven Action Engine v3.0, Conversion Dashboard in Job 2.)
**Working directory:** `scripts/` (all Python invocations use module-relative paths)

### Why 2 Jobs?
The pipeline was exceeding GitHub's 6-hour per-job limit. Splitting into 2 sequential jobs gives each its own 6-hour clock — total capacity: ~9 hours.

### Safe Execution Order (Decision #29)
All signal-writing scripts (ai_sales_actions_enricher, analytics_tracker, outcome_tracker, meeting_tracker, opportunity_manager) must run **before** `lead_score` + `action_ready_updater` + `company_priority_scorer` so scoring and the decision layer read fresh engagement, AI, and stage data.

### Job 1: `sync-and-score` — timeout 5h 50min (Sync → Signals → Score → Decide)
1. Checkout repository + setup Python 3.11 with pip cache + install dependencies
2. `python core/daily_sync.py --mode incremental --hours 26 --gate audit --enrich-mode missing` (sync + enrichment; **Activation-First contact filter** — owner+email only; `compute_company_stage` guarded by `STAGE_TERMINAL` + `is_stage_regression`)
3. `python enrichment/ai_sales_actions_enricher.py --execute --limit 200` (parses Apollo AI Sales Actions block → writes AI Priority, AI Fit, AI Tone, AI Call Hook to Companies DB, continue-on-error)
4. `python enrichment/analytics_tracker.py --days 7` (writes `email_open_count`, Replied, Email Opened before scoring reads them, continue-on-error)
5. `python automation/outcome_tracker.py --execute` (v2.0 — 6-outcome intelligence + Sales Outcome + DNC/Wrong Contact chains, continue-on-error)
6. `python meetings/meeting_tracker.py --days 7` (Company Stage → Meeting, guarded, continue-on-error)
7. `python meetings/opportunity_manager.py` (Company Stage → Opportunity, guarded by `STAGE_TERMINAL` + `is_stage_regression`, continue-on-error)
8. `python enrichment/job_postings_enricher.py --limit 50` (intent proxy, continue-on-error, gated by `run_lead_score` input)
9. `python scoring/lead_score.py` (recalculate scores — reads fresh signals, gated by `run_lead_score`)
10. `python scoring/action_ready_updater.py` (evaluate Action Ready, gated by `run_lead_score`)
11. `python scoring/company_priority_scorer.py --execute --force` (Decision Layer v7.0: CPS + Priority Tier + Best Contact + Next Action, gated by `run_lead_score`)
12. Upload sync stats as artifact `sync-stats-{run_number}` → consumed by Job 2 (retention 1 day — includes all module stats + logs + enrich_cache + ai_sales_actions_* files so next-day freshness check works)

### Job 2: `action-and-track` — timeout 3h (Orchestrate → Act → Observe)
1. Checkout + Python setup + install dependencies
2. Download sync-stats artifact from Job 1 (continue-on-error)
3. `python governance/pipeline_orchestrator.py --contacts-only --limit 500` (source routing + conflict holds — writes 10 orchestration fields; auto_tasks + auto_sequence orchestration guards rely on this; continue-on-error)
4. `python automation/auto_tasks.py` (CPS-Driven task creation, orchestration-gated, gated by `run_action_engine`, continue-on-error)
5. `python automation/auto_sequence.py --limit 50` (enroll contacts in sequences, orchestration-gated, gated by `run_sequences`, continue-on-error)
6. `python meetings/meeting_analyzer.py --limit 10` (AI meeting intelligence — non-blocking, requires `ANTHROPIC_API_KEY`, `if: env.ANTHROPIC_API_KEY != ''`)
7. `python monitoring/health_check.py` (validate pipeline run — reads stats files from Job 1 + Job 2)
8. `python monitoring/conversion_dashboard.py --days 30` (8-stage funnel analytics → `dashboards/active/Conversion_Dashboard.html`, continue-on-error)
9. Upload all logs + stats + Conversion_Dashboard.html as artifact `pipeline-logs-{run_number}` (30-day retention)
10. Notify on failure

> **Not in the automated 2-job run:**
> - `monitoring/morning_brief.py` — frozen v2.0 Operator-First, manual
> - `monitoring/dashboard_generator.py` — frozen v2.0 Operator-First, manual (Sales_Dashboard_Accounts.html regenerated on demand)
> - `automation/channel_router.py` — manual-only; operator runs when processing EO + Contractor contacts
> - `governance/data_governor.py`, `governance/ingestion_gate.py`, `governance/dedup_resolver.py` — manual governance tools

**Weekly Job (Sundays):** `weekly-calibration` — runs `python scoring/score_calibrator.py --days 30 --export`. Review-only, no auto-apply. Uploads `calibration-{run_number}` artifact (90-day retention). Triggered by cron `0 4 * * 0` or `workflow_dispatch`.

**Required Secrets:** `APOLLO_API_KEY`, `NOTION_API_KEY`, `NOTION_DATABASE_ID_CONTACTS`, `NOTION_DATABASE_ID_COMPANIES`, `NOTION_DATABASE_ID_TASKS`, `NOTION_DATABASE_ID_MEETINGS`, `NOTION_DATABASE_ID_OPPORTUNITIES`, `NOTION_DATABASE_ID_LEAD_INBOX`, `ANTHROPIC_API_KEY` (optional — Meeting Analyzer only)

**Manual trigger:** Available from GitHub UI with mode selection (`incremental` / `backfill_week` / `backfill_month` / `full`), enrichment mode (`missing` / `all` / `force` / `skip`), plus toggles for `run_lead_score`, `run_action_engine`, `run_sequences`.

**Cost:** Free. GitHub Actions free tier = 2,000 min/month. Daily run ≈ 30 min × 30 = 900 min/month.

---

## governance/archive_unqualified.py — Contact Archiver (v4.4)

One-time (or periodic) script to archive Notion contacts that don't meet qualification criteria. Reads ALL contacts from Notion Contacts DB, checks for Contact Owner and Email Sent, and sets Stage = "Archived" for those that fail.

### Commands

```bash
python governance/archive_unqualified.py              # archive all unqualified contacts
python governance/archive_unqualified.py --dry-run    # show what would be archived (no changes)
python governance/archive_unqualified.py --limit 50   # limit to first N contacts
```

**IMPORTANT:** Run `--dry-run` first to verify the count before archiving. This operation is reversible (you can un-archive by changing Stage back) but affects many records.

---

## governance/data_governor.py — Data Governor (v6.1)

Enforces data governance rules on ALL existing Notion records. Companion to `governance/ingestion_gate.py` — while the gate blocks bad data at entry, the governor cleans up what already exists.

### What It Does

1. **Step 0 — Freshness Guard (v6.1):** calls `check_pipeline_freshness()` before any audit. If upstream signal stats (`analytics_tracker`, `outcome_tracker`, `meeting_tracker`) are older than 26h or missing, and enforce mode was requested, **auto-downgrades to dry-run** and logs `[Timing Guard] Refusing to archive on possibly-stale engagement data`. Prevents false-positive archival on days where the analytics pipeline failed.
2. Builds per-company real-intent aggregation via `company_has_real_intent()` (Decision #28) — used by the Archive Guard below.
3. Audits companies and contacts against ingestion gate criteria.
4. **Archive Guard (v6.1):** any company/contact with real intent is spared archival even if it has soft failures (no_outreach, no_owner). Hard failures (no_company, no_email) still archive contacts.
5. Archives records that fail (sets Stage = "Archived").
6. Enforces Company-Contact linking (no orphan contacts).
7. Enforces Owner assignment (no unowned companies).
8. Generates a full data quality report including `companies_saved_by_intent` and `contacts_saved_by_intent` counters.
9. Soft-delete only — never hard-deletes active records.

### Commands

```bash
python governance/data_governor.py --dry-run          # audit only, no changes
python governance/data_governor.py --enforce          # apply archival + enforcement
python governance/data_governor.py --report           # generate detailed quality report
python governance/data_governor.py --enforce --limit 100  # limit to first N records
```

---

## governance/ingestion_gate.py — Ingestion Gate (v6.0)

Validates companies and contacts before they enter the system. Prevents junk data at source.

### Company Gate (must pass ≥ 2 of 5 criteria)

1. ICP Match (industry + country + size)
2. Has Senior Contact (C-Suite/VP/Director)
3. Has Intent Signal (email open/reply/meeting)
4. Has Trigger Event (funding/headcount growth/hiring)
5. Has been contacted (email sent / meeting / call)

### Contact Gate (must pass ALL 4)

1. Linked to a company in the system
2. Has valid email
3. Has clear role (Decision Maker / Influencer / End User)
4. Has an owner assigned

### Commands

```bash
python governance/ingestion_gate.py --dry-run           # evaluate without writing (audit mode)
python governance/ingestion_gate.py --mode strict       # apply gate decisions (strict enforcement)
python governance/ingestion_gate.py --enforce           # alias for --mode strict (same effect)
python governance/ingestion_gate.py --mode review       # pass gate+low-data records for review
python governance/ingestion_gate.py --report            # save detailed gate report to JSON
python governance/ingestion_gate.py --limit 50          # limit to first N companies
```

---

## enrichment/muhide_strategic_analysis.py — MUHIDE Strategic Analysis Engine

AI-powered analysis of all companies in Notion against MUHIDE's B2B trade governance and financing value proposition. Uses Claude API to generate a strategic fit assessment for each company.

### Output Fields (written to Companies DB)

| Field | Type | Description |
|-------|------|-------------|
| MUHIDE Strategic Analysis | rich_text | Full AI-generated analysis |
| MUHIDE Fit Score | number (1-100) | Strategic fit score |
| MUHIDE Priority | select (P1/P2/P3) | Outreach priority tier |
| MUHIDE Best Buyer | select | Ideal buyer persona at this company |
| MUHIDE Outreach Angle | rich_text | Recommended first approach/hook |

### Commands

```bash
python enrichment/muhide_strategic_analysis.py            # process all companies
python enrichment/muhide_strategic_analysis.py --dry-run  # preview without writing
python enrichment/muhide_strategic_analysis.py --limit 50 # process first N only
python enrichment/muhide_strategic_analysis.py --resume   # resume from checkpoint
```

Uses `muhide_analysis_checkpoint.json` to resume after interruptions. Requires `ANTHROPIC_API_KEY`.

---

## automation/outcome_tracker.py — Task → Contact Outcome Loop (v2.0)

Closes the full feedback loop between completed Tasks and their linked Contacts. v2.0 adds full 6-outcome intelligence, Sales Outcome field, and downstream CRM updates for each outcome type.

### What It Does (v2.0 — 2026-04-18)

For each completed task, applies specific logic per `Call Outcome`:

| Call Outcome | Contact Updates | Sales Outcome | Effect |
|---|---|---|---|
| `Meeting Scheduled` | Responded=True, Last Contacted, Meeting Booked=True, Replied=True, Outreach=Meeting Booked | In Progress | Strongest signal — all positive flags set |
| `Interested` | Responded=True, Last Contacted, Replied=True, Outreach=Replied | In Progress | Positive — contact is engaged |
| `Follow-up Needed` | Responded=True, Last Contacted | In Progress | Neutral positive — keep alive |
| `No Response` | Last Contacted only | In Progress | Tried but no response — not lost |
| `Not Interested` | Responded=True, Last Contacted, Outreach=Do Not Contact | **Lost** | Blocks all future automation for this contact |
| `Wrong Contact` | Last Contacted, Stage=Archived | **Lost** | Data issue — archives bad contact |

### Legacy Call Outcome Migration (applied 2026-04-18)

Old values were migrated to canonical values: Connected→Interested, No Answer→No Response, Left Voicemail→No Response, Wrong Number→Wrong Contact, Callback Requested→Follow-up Needed.

### Tasks DB — New Field: `Sales Outcome`

`Sales Outcome` (select: Won / In Progress / Lost) was added to the Tasks DB on 2026-04-18. It reflects the business outcome of the task, distinct from the operational `Call Outcome`. Computed automatically by `outcome_tracker.py` from `Call Outcome`.

### Key Design Decisions

- **Auto-closed filter** — skips tasks whose `Outcome Notes` contains `"auto-closed"`.
- **Idempotent** — `No Response` skips if Last Contacted already set; all others skip if Contact Responded=True AND Last Contacted set. Use `--force` to reprocess.
- **Guard rails** — never overwrites stronger data: doesn't downgrade Outreach Status away from OUTREACH_BLOCKED, doesn't overwrite Meeting Booked=True, doesn't regress Stage from terminal (Customer/Churned/Archived).
- **DNC chain** — `Not Interested` → Outreach Status=Do Not Contact → next `action_ready_updater` run sets Action Ready=False → contact removed from all future auto_tasks/auto_sequence. No manual action needed.
- **Wrong Contact chain** — Stage=Archived → `action_ready_updater` BLOCKED_STAGES now includes "archived" (v2.0 fix) → Action Ready=False → archived from automation.
- **Explicit env var failure** — NOTION_API_KEY, NOTION_DATABASE_ID_TASKS, NOTION_DATABASE_ID_CONTACTS required. Fails loudly if missing.
- **Log rotation** — RotatingFileHandler (5 MB, 3 backups).

### Required Env Vars (all MANDATORY)

```
NOTION_API_KEY
NOTION_DATABASE_ID_TASKS
NOTION_DATABASE_ID_CONTACTS
```

### Commands

```bash
python automation/outcome_tracker.py                              # dry-run (safe, no writes)
python automation/outcome_tracker.py --execute                    # apply changes
python automation/outcome_tracker.py --execute --force            # re-process already-updated contacts
python automation/outcome_tracker.py --execute --limit 20         # test first 20 tasks
python automation/outcome_tracker.py --execute --include-auto-closed  # include bulk-closed tasks
```

**IMPORTANT:** Always run dry-run first to confirm counts before `--execute`.

---

## automation/cleanup_overdue_tasks.py — Legacy Task Cleanup

Bulk-completes overdue auto-created tasks from pre-v5.0 contact-level Action Engine. These tasks were never actioned and are superseded by the company-level task model (v5.0). Run once after migrating to v5.0.

### Commands

```bash
python automation/cleanup_overdue_tasks.py --dry-run  # preview only
python automation/cleanup_overdue_tasks.py            # execute cleanup
python automation/cleanup_overdue_tasks.py --limit 100  # limit batch size
```

---

## automation/lead_inbox_mover.py — Lead Inbox → CRM Mover (v0.2)

Moves Qualified leads from the 📥 Lead Inbox into real Company + Contact records in the CRM. This is the bridge between Bootstrap Mode v0.1 (Lead Inbox only) and the main AI Sales OS pipeline.

### Why v0.2 (not v0.1)

v0.1 only flipped `Status = Qualified → Moved` without creating any CRM records — a cosmetic move that faked the upgrade gate. v0.2 actually creates Company and Contact records and writes back the CRM refs, so "Moved" becomes a real state.

### Modes

| Mode | Filter | Purpose |
|------|--------|---------|
| `forward` (default) | `Status = Qualified` | Process newly-qualified leads going forward |
| `backfill` | `Status = Moved AND CRM Company Ref is empty` | Retroactively create CRM records for leads that were "fake-moved" by v0.1 |
| `all` | Both above | Run forward + backfill in one pass |

### Dedup Rules

- **Company:** Domain (exact, case-insensitive, generic domains like gmail/yahoo excluded) → Name (exact match on `Company Name` title, with legal-suffix normalization) → create new
- **Contact:** Email (exact match on Contacts DB `Email` field) → create new
- **Lazy lookup:** No full preload (Contacts DB ≈ 45K). Queries run per-lead with a negative-miss cache to avoid re-querying known-missing keys in the same run.

### Fields Written Back to Lead Inbox

- `CRM Company Ref` (rich_text) — page ID of matched or created Company
- `CRM Contact Ref` (rich_text) — page ID of matched or created Contact
- `CRM Sync State` (select) — Created / Matched / Failed / Skipped
- `CRM Synced At` (date)
- `Status` → `Moved` (only on success in forward mode; backfill leaves Status untouched since it's already Moved)

### Data Quality Guards

- Invalid / pipe-separated multi-person emails (e.g. `a@x.com|b@x.com`) are stripped via regex. Original email is preserved in Notes with a `[v0.2: stripped invalid email 'X' — needs manual split]` tag. Lead falls back to phone if available.
- Missing Name, missing (email AND phone), or missing Intake Owner → lead skipped with failure reason logged.

### Required Env Vars (all mandatory — no fallbacks)

```
NOTION_API_KEY
NOTION_DATABASE_ID_LEAD_INBOX
NOTION_DATABASE_ID_COMPANIES
NOTION_DATABASE_ID_CONTACTS
```

### Commands

```bash
python automation/lead_inbox_mover.py --mode forward               # dry-run forward
python automation/lead_inbox_mover.py --mode forward --execute     # apply
python automation/lead_inbox_mover.py --mode backfill --limit 30   # batched dry-run
python automation/lead_inbox_mover.py --mode all --execute         # run both
python automation/lead_inbox_mover.py --mode backfill --verbose    # full per-lead logs
```

**Runtime:** ~12 sec per lead (lazy dedup queries + Notion rate limit). For large backfills, batch via `--limit 30` to stay under bash call timeouts.

### First Production Run — 2026-04-10 (Gate #1 Complete)

All 119 leads that had been fake-moved by v0.1 were successfully backfilled via 4 batches of `--limit 30 --execute`:

- Companies: **58 created** + **61 matched** (dedup saved us from creating 61 duplicates that already existed from Apollo sync)
- Contacts: **112 created** + **7 matched**
- Failed: **0**

Upgrade Gate #1 ("20+ leads moved from Inbox to CRM") is now met **with real records**, not just cosmetic status flips.

---

## governance/fix_seniority.py — Seniority Normalization Migration (One-Time)

One-time migration script to fix the `Seniority` field in Notion Contacts DB. Queries all contacts with `Seniority = "C suite"` and updates them to `"C-Suite"` to match the normalized value in `SENIORITY_NORMALIZE` (core/constants.py).

### Commands

```bash
python governance/fix_seniority.py              # dry-run — shows what would change
python governance/fix_seniority.py --execute    # apply the migration
python governance/fix_seniority.py --execute --batch-size 25  # custom batch size (default: 50)
```

**Run once only.** After execution, verify with a Notion filter that no `"C suite"` records remain.

---

## governance/audit_ownership.py — Ownership Audit

Audits ownership gaps across all 5 Notion databases (Contacts, Companies, Tasks, Meetings, Opportunities). Reports unowned or mis-assigned records. Useful for validating the v5.0 Company-Centric ownership model.

### Commands

```bash
python governance/audit_ownership.py          # full audit across all DBs
python governance/audit_ownership.py --fix    # auto-assign owners where possible
```

---

## pipelines/file_sync/ — Tri-Directional Sync Engine

A production-grade file synchronization module that keeps three systems in perfect sync: Local Filesystem ↔ Google Drive ↔ GitHub Repository.

### Architecture

```
Local ◄──────────────────────────────────► Google Drive
  │                                               │
  └───────────────────► GitHub ◄──────────────────┘
                           │
                    Unified Manifest
                   (source of truth)
```

### Key Modules

| Module | Purpose |
|--------|---------|
| `build_manifest.py` | Creates unified manifest of all files across all 3 sources |
| `detect_conflicts.py` | Identifies files that differ between sources |
| `sync_to_drive.py` | Pushes local changes to Google Drive |
| `sync_to_github.py` | Commits and pushes changes to GitHub |
| `sync_to_local.py` | Pulls remote changes to local |
| `backup_manager.py` | Creates pre-sync backups |
| `scan_local/drive/github.py` | Source-specific scanners |

See `pipelines/file_sync/00_START_HERE.md` for full setup and usage guide.

---

## Apollo API Endpoints Used

| Endpoint | Purpose | Mode |
|----------|---------|------|
| `contacts/search` | Fetch contacts with filters | All modes |
| `accounts/search` | Fetch companies with filters | All modes |
| `organizations/job_postings` | Job posting signals | Phase 3 (planned) |
| `organizations/enrich` | Company firmographic enrichment (industry, employees, revenue, keywords, technologies) | **Active (v5.3)** — integrated in daily_sync.py |
| `people_match` | Job change detection | Phase 3 (planned) |
| `mixed_people_api_search` | Advanced people search | Available |

---

## Signals Feasibility (from Apollo API)

| Signal | Method | Status |
|--------|--------|--------|
| **Job Postings** | Direct API endpoint | Available (Phase 3) |
| **Job Change** | Build detection via people_match + historical compare | Buildable (Phase 3) |
| **Intent Trend** | Compare intent scores between sync runs | Simple compare (Phase 3) |
| **News/Events** | No Apollo API | NOT available |
| **Email Engagement Detail** | Internal Apollo data, not exposed | NOT available |

---

## Key Decisions (Decision Log)

1. **No Middleware** — Rejected n8n, Make.com, Zapier. Pure Python + GitHub Actions.
2. **Embed Signals in Schema** — Signals stored as fields on Companies/Contacts, NOT a separate database.
3. **Triple Dedup** — Apollo ID → Email → seen_ids. Prevents duplicates even with pagination overlap.
4. **Time-Window Splitting** — Incremental uses 26-hour window (2h overlap). Dedup handles the rest.
5. **Alphabetical Partitioning** — Full mode splits A-Z + numbers to handle Apollo's 50K cap.
6. **Phase-Gated Execution** — Each phase must pass validation before proceeding.
7. **v1.1 Weights First** — Size + Seniority weighted high because Intent + Engagement data is sparse.
8. **80% COLD is Normal** — Cold Apollo data with no outreach = low scores expected. Not a bug.
9. **Safe Boolean Writing** — Only write engagement checkboxes if Apollo explicitly returns the field. Prevents overwriting manually-set True with False.
10. **Unified Constants** — All field names in core/constants.py. No hardcoded strings in individual scripts.
11. **Action Ready Gating** — 5-condition check before any task is created. Prevents tasks for DNC, bounced, churned, or contacts without contact methods.
12. **2-Job Pipeline** — Split daily_sync.yml into Job 1 (Sync/Score, 5h 50min) and Job 2 (Action/Track, 3h) to bypass GitHub Actions' 6-hour per-job limit. Stats passed via artifacts.
13. **Local Timestamp Filter** — Apollo's `contact_updated_at_range` API filter uses day-granularity and was returning all 44,877 contacts even on incremental runs. Fixed in `_fetch_with_date_filter()` with a post-fetch client-side filter using exact `updated_at >= since` comparison. Incremental runs now complete in minutes, not hours.
14. **Apollo Signals in Sync (v4.3)** — Intent Strength, Job Change Event/Date, Headcount Growth (6/12/24M), and Apollo AI fields (AI Decision, AI Qualification Status/Detail) are now extracted directly from contact/account responses during core/daily_sync.py. No separate enrichment scripts needed — signals flow with the regular sync.
15. **Apollo AI Custom Field IDs** — Apollo's AI generates typed_custom_fields with fixed IDs: Contact Decision (`6913a64c52c2780001146ce9`), Account ICP Analysis (`6913a64c52c2780001146cfd`), Account Research (`6913a64c52c2780001146d0e`), Account Qualification (`6913a64c52c2780001146d22`). IDs are stored in core/constants.py for maintainability.
16. **Owner & Outreach Gating (v4.4)** — Contacts must have an Apollo `owner_id` AND at least one non-failed email campaign before being synced to Notion. This prevents unowned or untouched contacts from cluttering the CRM. Existing contacts that don't meet criteria are archived (Stage = "Archived") via `governance/archive_unqualified.py`.
17. **Company Owners from Contacts (v4.4)** — Instead of relying on Apollo's Account `owner_id` (which is null for most accounts), Company Owners is derived automatically from Contact Owners. This creates a multi-select field showing all team members who own contacts at that company.
18. **Company-Centric Operating Model (v5.0)** — Company = Primary Operating Entity. All automation operates at the company level: ONE task per company per tier (automation/auto_tasks.py v2.0), ONE active opportunity per company (meetings/opportunity_manager.py v2.0). Primary Company Owner = owner with most contacts (tie-break: most recent activity). Company Stage state machine: Prospect → Outreach → Engaged → Meeting → Opportunity → Customer → Churned → Archived. Higher-priority stages are never overwritten by lower ones.
19. **Company-Level Task Dedup (v5.0)** — Tasks are deduplicated by Company + Task Type, not by Contact. All contacts at a company are listed in the task context. Task Owner cascades: Primary Company Owner → Contact Owner fallback.
20. **Meeting-to-Company Auto-Linking (v5.0)** — meetings/meeting_tracker.py v2.0 auto-resolves Company from Contact's company relation when meetings lack a direct Company link. Propagates Company Stage → "Meeting" (respects priority). Assigns Meeting Owner from Primary Company Owner.
21. **HOT vs WARM Task Type Separation (v5.1 Fix)** — HOT uses task_type = "Urgent Call", WARM uses "Follow-up". These must be distinct because company-level dedup checks by task_type — if both used "Follow-up", a company with an open WARM task would be blocked from receiving a HOT urgent-call task, defeating the priority system.
22. **Bulk Company Owner Preload (v5.1 Fix)** — automation/auto_tasks.py now preloads all company owner data in one query before the task-creation loop. Eliminates N+1 API pattern (was: 1 API call per company; now: 1 query for all companies).
23. **No Hardcoded Notion IDs** — automation/outcome_tracker.py was updated to require env vars explicitly (NOTION_DATABASE_ID_TASKS, NOTION_DATABASE_ID_CONTACTS) rather than using hardcoded fallback IDs. Fails loudly if env vars are missing.
24. **Rotating Log Files** — automation/outcome_tracker.py uses RotatingFileHandler (5 MB, 3 backups) instead of timestamped per-run log files to prevent unbounded accumulation.
25. **Modular Architecture (v6.0)** — Restructured from flat `💻 CODE/Phase 3 - Sync/` to 8-module modular structure: core, scoring, automation, governance, enrichment, meetings, monitoring, webhooks. Each module groups related scripts by function domain, improving maintainability and testability.
26. **AI Sales Actions Sync (2026-04-11)** — Apollo exposes the "AI Sales Actions" directive block (Segment/Fit/Priority/Urgency/Signal/Pain/Target Role/Action/Tone/Call Hook/Email) as a typed_custom_field on accounts, ID `69d979efebf741000dfbce23` (verified via `apollo_mixed_companies_search` on KAFD, stc). `scripts/core/daily_sync.py` now extracts this field in the account transform (same place as AI Qualification Status/Detail) and writes it as rich_text to the Companies DB `AI Sales Actions` property. Safe-write: only writes when non-empty, never blanks existing values. Downstream parser `scripts/core/ai_sales_actions_parser.py` + enricher `scripts/enrichment/ai_sales_actions_enricher.py` consume this field to populate sub-fields (AI Priority, AI Fit, AI Tone, AI Call Hook, etc.). Closes the gap where Notion showed 0 companies with AI Sales Actions populated despite the field being present in Apollo.
27. **Apollo Account Owner Priority (v5.1 — 2026-04-11)** — Reverses Decision #17 for the specific case where the Apollo Account itself has an `owner_id`. New priority in `compute_company_ownership()`: **(1)** Apollo Account `owner_id` (mapped via `APOLLO_OWNER_MAP`) wins directly → becomes Primary Company Owner, Supporting Owners cleared (Apollo is authoritative). **(2)** Only if Apollo owner is missing or unmapped, fall back to v5.0 contact-based derivation (owner with most contacts, tie-break by most recent activity). Why: for accounts that Apollo has explicitly assigned, the human assignment is more authoritative than a statistical head-count of contact owners. Decision #17 still holds as the fallback path. Implementation passes `accounts` (raw Apollo batch) to `compute_company_ownership()` from all three mode runners (`run_incremental`, `run_backfill`, `run_full`); the function builds an `account_id → owner_id` map and iterates over the union of Apollo-owned and contact-owned accounts. Logging: `[Ownership] Using Apollo owner for company X` / `[Ownership] Fallback to contact-based ownership for company Y` / warning on unmapped Apollo `owner_id`. Final stats line reports `apollo=N, fallback=M, unmapped_apollo=U, skipped=S`. No schema changes. No impact on dedup, metrics, stage, contact sync, or downstream task ownership.
28. **Real Intent Definition + Archive Guard (v6.1 — 2026-04-11)** — Broadened the intent signal beyond the old narrow `ENGAGEMENT_SIGNALS = {email_open, replied, meeting_booked, demoed}` set, which produced false negatives (single open = no signal). New definition centralized in `scripts/core/constants.py::has_real_intent(record)` and `company_has_real_intent(contacts)`: `intent = replied OR meeting_booked OR email_open_count >= 2 OR internal_forward_detected OR forward_count > 0 OR unique_openers_count >= 2 OR repeated_engagement_detected`. Returns `(bool, [reasons])` for logging. Accepts both snake_case (Apollo) and Title Case (Notion) keys. **Applied in:** (a) `governance/ingestion_gate.py::_check_engagement()` — renamed criterion to "Intent Signal"; (b) `governance/data_governor.py` — Archive Guard: any company/contact with real intent is spared from archival even if other soft failures exist (hard failures like no_company/no_email still archive contacts); (c) `core/daily_sync.py::compute_company_stage()` — contacts with real intent drive stage → Engaged; (d) `enrichment/analytics_tracker.py` — writes `Internal Forward Detected` and `Repeated Engagement Detected` booleans. Principle: *"repeated opens + internal circulation = meaningful commercial signal; not replying does not mean no interest."* Apollo limitation: no explicit "forwarded" field — `email_open_count >= 2` is the primary proxy, `unique_openers_count` / `forward_count` used when available.
29. **Safe Execution Order + Conflict Guards (v6.1 — 2026-04-11)** — Pipeline ordering was previously making decisions before their data existed: `analytics_tracker` and `outcome_tracker` ran in Job 2 AFTER `lead_score` in Job 1, so every scoring pass read yesterday's engagement data. `data_governor` could archive companies whose fresh signals hadn't landed yet. `daily_sync.compute_company_stage` and `opportunity_manager.update_company_stage_to_opportunity` both wrote Company Stage unconditionally, regressing Customer/Churned stages. **Fixes:** (a) **Reordered `.github/workflows/daily_sync.yml`** — moved `analytics_tracker`, `outcome_tracker`, `meeting_tracker`, `opportunity_manager` from Job 2 into Job 1 BEFORE `lead_score` + `action_ready_updater`. New Job 1 order: daily_sync → analytics_tracker → outcome_tracker → meeting_tracker → opportunity_manager → job_postings_enricher → lead_score → action_ready_updater → upload stats. Job 2 is now: auto_tasks → auto_sequence → meeting_analyzer (AI, non-blocking) → health_check. (b) **Added `STAGE_PRIORITY` lattice + `STAGE_TERMINAL` + `is_stage_regression()` to `core/constants.py`** — priority: Prospect(1) → Outreach(2) → Engaged(3) → Meeting(4) → Opportunity(5) → Customer(6) → Churned(7) → Archived(8). Terminal = {Customer, Churned, Archived}. (c) **Stage Write Guards** — `daily_sync.compute_company_stage()` and `opportunity_manager.update_company_stage_to_opportunity()` now read current stage BEFORE writing, skip if terminal, skip if regression, skip no-ops. `meeting_tracker.update_company_stage_to_meeting()` already had a compatible guard — left untouched. Uniform logging: `[Conflict Guard] Skipping stage write for X: current 'Customer' is terminal` / `[Conflict Guard] Prevented stage regression for X: Meeting → Outreach`. Final stats line in `compute_company_stage`: `N updated, R regressions prevented, T terminal stages preserved`. (d) **Freshness Guard in `data_governor`** — added `check_pipeline_freshness()` + `FRESHNESS_STATS_FILES = (enrichment/last_analytics_stats.json, automation/last_outcome_stats.json, meetings/last_meeting_tracker_stats.json)` + `FRESHNESS_MAX_AGE_HOURS = 26` to `core/constants.py`. `DataGovernor.run()` checks freshness as Step 0. If stats are older than 26h (or missing), enforce mode auto-downgrades to dry-run and logs `[Timing Guard] Refusing to archive on possibly-stale engagement data`. (e) **Artifact upload in Job 1 expanded** to include analytics, outcome, meeting_tracker, and opportunity stats/logs so next day's freshness check has real data. **Single-writer rule** for Company Stage: four writers (daily_sync, meeting_tracker, opportunity_manager, data_governor), all now guarded by `STAGE_TERMINAL` + `is_stage_regression`. No schema changes. First post-deploy run will see stale freshness (by design — no prior stats files); from run 2 onward enforcement resumes normally.

31. **compute_company_stage N+1 GET Fix (v5.2 — 2026-04-12)** — `compute_company_stage()` previously fired one individual `notion_request("GET", /pages/{id})` per company inside the write loop to read the current stage for the conflict guard. After a large full sync (15K company creates + ownership + metrics writes), Notion aggressively rate-limited these GETs, causing the function to hang silently for 55+ minutes with zero progress output. **Fix:** extracted `_preload_company_stages()` helper that runs a single paginated Notion DB query (one scan, ~155 requests for 15K companies) before the loop and returns a `{page_id: stage}` dict. The loop now reads from this in-memory map — O(1) lookup, zero extra API calls. Progress logging added every 200 companies. All guard logic (terminal / regression / no-op) is unchanged. Net result: stage computation drops from 55+ minutes to ~3–5 minutes. No schema changes, no logic changes.

37. **Outcome Intelligence Layer v2.0 (2026-04-18)** — `automation/outcome_tracker.py` upgraded from v1.0 (3-field update) to v2.0 (full 6-outcome intelligence). **Problem:** v1.0 only set Contact Responded, Last Contacted, and Meeting Booked, giving the system no way to distinguish success from failure from data errors. **Changes:** (a) **New `Sales Outcome` field** (select: Won/In Progress/Lost) added to Tasks DB — reflects business result of each task, distinct from operational `Call Outcome`. Computed automatically by outcome_tracker. (b) **Canonical `Call Outcome` values** — old values (Connected, No Answer, Left Voicemail, Wrong Number, Callback Requested) migrated to canonical set: Meeting Scheduled, Interested, Follow-up Needed, No Response, Not Interested, Wrong Contact. (c) **Per-outcome logic** — each outcome triggers specific CRM updates: Meeting Scheduled → Meeting Booked + Replied + Outreach=Meeting Booked; Interested → Replied + Outreach=Replied; Follow-up Needed → Responded only; No Response → Last Contacted only (never marks Responded); Not Interested → Outreach=Do Not Contact (DNC chain, blocks future automation); Wrong Contact → Stage=Archived (data issue chain). (d) **action_ready_updater.py fix** — BLOCKED_STAGES expanded to include "archived" (was only customer/churned). Wrong Contact contacts now correctly excluded from Action Engine. (e) **constants.py additions** — FIELD_CALL_OUTCOME, FIELD_SALES_OUTCOME, FIELD_OUTCOME_NOTES, CALL_OUTCOME_* constants, SALES_OUTCOME_* constants, CALL_OUTCOME_TO_SALES_OUTCOME mapping, LEGACY_CALL_OUTCOME_MAP, CALL_OUTCOME_CATEGORY, ARCHIVE_REASON_WRONG_CONTACT. **Data migration:** 12 existing tasks updated (5 Call Outcome migrated + 12 Sales Outcome backfilled). **DNC chain:** Not Interested → Outreach=Do Not Contact → action_ready_updater sets Action Ready=False → excluded from auto_tasks + auto_sequence. **Wrong Contact chain:** Stage=Archived → BLOCKED_STAGES includes archived → Action Ready=False. No manual cleanup needed after either outcome.

32. **Enrichment Layer via organizations/enrich (v5.3 — 2026-04-13)** — Apollo's `accounts/search` endpoint returns account metadata (name, domain, Apollo ID, typed_custom_fields) but does NOT return firmographic data (industry, num_employees, annual_revenue, keywords, technologies). This caused 0% population for 5 critical company fields in Notion and degraded lead scoring (Size at 35% weight always defaulted to minimum 20/100; Industry Fit at 15% always defaulted to 30/100). **Fix:** Added `enrich_accounts_from_apollo()` function to `core/daily_sync.py` that calls Apollo's `GET /organizations/enrich?domain=X` endpoint per account AFTER `accounts/search` fetch and BEFORE `sync_companies()`. The enrichment response returns the full `organization` object with all firmographic fields. `_merge_enrichment_into_account()` maps enrichment fields to account dict keys (e.g., `estimated_num_employees` → `num_employees`, `technology_names` → `technologies`, `annual_revenue_printed` → `estimated_annual_revenue`), only filling fields that are currently empty. `format_company_from_api()` already maps all these fields correctly to Notion — no changes needed downstream. **Safety:** 30-day disk cache (`enrich_cache.json`) prevents redundant API calls. Per-account failure is non-fatal (logged and skipped). Rate-limited at 0.3s between requests + exponential backoff on 429/5xx. `--enrich-mode` CLI flag controls behavior: `missing` (default — only enrich accounts missing Industry/Employees/Revenue), `all` (all with domain), `force` (ignore cache), `skip` (disable). `--enrich-limit N` caps enrichment count per run. `--dry-run` logs what would be enriched without API calls. SyncStats extended with `enrichment_attempted/success/skipped/failed` counters. GitHub Actions workflow updated to v3.2 with `enrich_mode` manual trigger input. **Scoring impact:** Once firmographic data populates, `lead_score.py::employee_score()` will return actual scores (e.g., 100 for 23K employees vs. 20 default), and `industry_fit_score()` will match against `ICP_INDUSTRY_SCORES` (e.g., 90 for financial_services vs. 30 default). No code changes needed in `lead_score.py` — it already handles the data correctly; the fix was entirely on the data supply side.

30. **Script-Relative Log Paths + Root Cleanup (v6.2 — 2026-04-11)** — All 21 Python scripts that used `logging.FileHandler("name.log")` with CWD-relative paths have been updated to use `os.path.join(os.path.dirname(os.path.abspath(__file__)), "name.log")`. This ensures logs always write to their module subdirectory (`scripts/core/daily_sync.log`, `scripts/scoring/lead_score.log`, etc.) regardless of where Python is invoked from. Previously logs would scatter to the project root when run locally or to `scripts/` root when run via GitHub Actions `working-directory: scripts`, creating mismatch with artifact upload paths. Additionally: (a) 11 empty root log artifacts deleted; (b) 5 scripts/ root log artifacts deleted; (c) 6 operational .md files moved from root to `docs/ops/`; (d) Arabic implementation guide `.docx` moved to `docs/reports/`; (e) `muqawil_pipeline/` and `muqawil_output/` merged into `pipelines/muqawil/output/`; (f) `notion/` directory moved to `docs/notion-ops/`; (g) LibreOffice lock files removed; (h) 7 previously undocumented scripts added to Active Scripts table; (i) `governance/full_reset_notion.py` flagged as ADMIN ONLY with danger warning. No schema changes, no logic changes, no import changes — only log path fix and structural cleanup.

33. **Decision Layer v7.0 (2026-04-14)** — Added `scripts/scoring/company_priority_scorer.py` as the unified Decision Layer v7.0. Computes Company Priority Score (CPS) per company using 5 weighted components: Best Contact Score (25%), Engagement Index (25%), Firmographic Fit (20%), AI Signal Strength (15%), Momentum (15%). Outputs: CPS (0-100), Priority Tier (P1/P2/P3), Best Contact, Next Action, Priority Reason, Action Owner, Action SLA, AI Risk Flag. P1 threshold = 75, P2 = 50. Decision Layer v7.0 replaces the dead ai_decision_engine (dead-code path). Activated `ai_sales_actions_enricher.py` in Job 1 Step 5 (was manual-only, now feeds scoring + decision layer). Archived 7 dead/redundant scripts: ai_decision_engine.py, ai_action_executor.py, ai_sequence_generator.py, call_script_builder.py, cleanup_overdue_tasks.py, archive_unqualified.py, fix_seniority.py. Fixed score_calibrator.py weights from v1.1 (Size 45%, Seniority 35%, ...) to v1.5 (Size 35%, Seniority 30%, Industry Fit 15%, Intent 10%, Engagement 10%). New fields added to constants.py (CPS thresholds, Decision Layer field constants). GitHub Actions workflow updated to v7.0 with new steps.

34. **Action Engine v3.0 — CPS-Driven (2026-04-14)** — Upgraded `scripts/automation/auto_tasks.py` from Lead Tier routing (HOT/WARM/COLD) to CPS Priority Tier routing (P1/P2/P3). New `CPS_RULES` dict maps (Priority Tier × AI Action Type) to task configurations: P1 default→Urgent Call, P1+Email→Strategic Email, P2 default→Follow-up, P2+Call→Scheduled Call, P3→no task created. AI Action Type derived from CPS `Next Action` field. Task description now includes CPS score, Priority Tier, Priority Reason, and AI Call Hook. Legacy Lead Tier fallback preserved for companies without CPS data. Performance optimization: replaced 3× full-DB scan of 16K companies (~15+ min) with targeted per-page fetch for only relevant companies (~53 sec). CPS bugfixes in same release: AI Risk Flag changed from checkbox to rich_text, insufficient-data early-return now includes all required keys. Committed as v7.0.1.

35. **Activation-First Contact Filter (v8.0 — 2026-04-17)** — **Critical operational fix.** The v4.4 Contact Qualification Filter required `emailer_campaign_ids` (proof that an email had been sent via Apollo) as a hard gate before ANY contact could sync to Notion. This was the **#1 root cause** of: (a) 0 tasks created, (b) 0 eligible contacts for auto_sequence, (c) all companies scoring P3 in CPS, (d) 0 Action Ready contacts. The filter silently dropped ~90% of Apollo contacts because they had an owner but had never been enrolled in an Apollo email campaign. **Fix:** Removed the `emailer_campaign_ids` requirement. New filter gates: (1) `owner_id` must exist (hard), (2) must have email address (hard). Pre-outreach contacts now sync with Outreach Status = empty, flow through scoring (Lead Score, Action Ready, CPS), and become eligible for task creation and sequence enrollment. The `_contact_has_email_sent()` function is retained as a utility for downstream scripts (analytics_tracker) but is no longer a sync gate. **Impact:** Expected 10-40x increase in contacts entering Notion, proportional increase in scored contacts, Action Ready contacts, tasks, and sequence enrollments. **Also changed:** GitHub Actions workflow `--gate strict` → `--gate audit` (gate still logs results but doesn't block companies). Data Rule #7 updated.

36. **CPS Sparse-Data Handling (v8.0 — 2026-04-17)** — `CPS_MIN_COMPONENTS` reduced from 2 → 1 in `core/constants.py`. With pre-outreach data, most companies only have 1 populated CPS component (Firmographic Fit or Best Contact Score), because Engagement, AI Signal, and Momentum are all empty. The previous minimum of 2 caused ALL companies to return `P3 / insufficient data`, killing the entire Decision Layer → Action Engine pipeline. **Sparse-data cap added** in `company_priority_scorer.py`: when only 1 component is populated, CPS is capped at 65 (can reach P2 but not P1); when 2 components are populated, capped at 80. This prevents weight-redistribution inflation while still allowing companies to receive actionable priority tiers. **Expected impact:** Companies with strong firmographic fit (target industry + large size) will now score P2 (50-65 CPS), generating Follow-up tasks. Companies with strong firmographic fit AND a high-scoring contact will reach P1 (65-80), generating Urgent Call tasks.

38. **Pipeline Orchestration Layer v1.0 (2026-04-18)** — Added a governance + routing layer to safely coordinate the three data pipelines (Apollo, Engineering Offices, Contractors) that feed the unified Notion CRM. **Problem:** With Decision #35 activating pre-outreach contacts, the main Apollo pipeline could inadvertently receive Engineering Offices contacts (75% personal Gmail, WhatsApp-first) and Contractor contacts (call-first). If auto_tasks or auto_sequence fired on these contacts, the wrong automation would execute. **Solution:** 10 new additive Notion fields on Companies + Contacts: `Pipeline Source`, `Source History` (append-only), `ICP Type`, `Primary Pipeline`, `Pipeline Priority`, `Routing Authority`, `Conflict Status`, `Preferred Channel`, `Execution Mode`, `Next Best Engine`. **New scripts:** `scripts/governance/pipeline_orchestrator.py` — deterministic source inference (cross-DB email/phone lookup + domain pattern matching + Apollo ID check); `scripts/governance/dedup_resolver.py` — non-destructive cross-pipeline duplicate scanner with canonical ownership recommendations. **Guards added:** `auto_tasks._is_orchestration_blocked()` and `auto_sequence._seq_orchestration_blocked()` — both skip contacts where Primary Pipeline ≠ Apollo, Routing Authority = Conflict-Hold, Execution Mode = Paused/Manual-Only, or Preferred Channel = WhatsApp. **Safety:** all guards are backwards-compatible — contacts with empty orchestration fields (before first orchestrator run) pass through unchanged. **Monitoring:** `health_check.check_orchestration_health()` added, reads `governance/last_orchestration_stats.json`. **New constants in `core/constants.py`:** `FIELD_PIPELINE_SOURCE` and 9 other orchestration field names, all canonical values, `PIPELINE_ROUTING_MAP`, `PERSONAL_EMAIL_DOMAINS`, `MINISTRY_DOMAIN_PATTERNS`, `EO_NOTION_DB_ID`, `MUQAWIL_NOTION_DB_ID`.

39. **Channel Router v1.0 (2026-04-18)** — Built `scripts/automation/channel_router.py` as the execution engine for EO + Contractor contacts that are correctly blocked from Apollo-native automation by the Pipeline Orchestration Layer. **Problem:** After Decision #38, EO and Contractor contacts were no-ops — blocked from auto_tasks and auto_sequence but receiving no alternative outreach path. The system had visibility but no execution layer for these contacts. **Solution:** 4-track deterministic classifier with two execution modes. **Track logic (short-circuit):** A (Direct Reply) → D (Bad Data, checked before B/C) → B (Interested/positive signal) → C (Stale Re-engage, default). **Channel resolution:** EO contacts → WhatsApp (wa.me deep link with Saudi phone normalization) → Email fallback; Contractor contacts → Phone → Email fallback. **Mode A:** Creates a Notion task (Priority Call / WhatsApp Follow-up / Re-engagement / Data Recovery) with bilingual Arabic/English description and SLA Due Date. Contact-level dedup — one open task per contact per task type. **Mode B:** Exports two queue files (WhatsApp queue for EO, call queue for Contractors) as JSON + CSV for operator-driven outreach. **Writeback (both modes):** Updates contact fields: `Follow-up Track` (select A/B/C/D), `Next Best Action` (rich_text), `Next Action Due` (date), `Automation Eligible` (checkbox — false if Track D, true otherwise). **Safety:** `--execute` required for any writes; `--dry-run` is the default. All orchestration guards backwards-compatible (empty fields pass through). **New constants** added to `scripts/core/constants.py`: `FIELD_FOLLOWUP_TRACK`, `FIELD_NEXT_BEST_ACTION`, `FIELD_NEXT_ACTION_DUE`, `FIELD_AUTOMATION_ELIGIBLE`, `CR_TRACK_*` values, SLA hours per track, task types, bilingual `CR_MESSAGE_TEMPLATES` dict keyed by `(track, channel)`. **Monitoring:** `health_check.check_channel_router_health()` added, reads `automation/last_channel_router_stats.json`.

40. **Apollo Net-New Prospecting Engine v2.0 (2026-04-19)** — Built `scripts/prospecting/` as a standalone module to generate *net-new* Apollo contacts (the main `daily_sync.py` only syncs the existing book of business, it does not search Apollo for new people). **Problem:** Post-Activation-First (Decision #35), the system could score and action pre-outreach contacts, but the inbound flow of new prospects into Apollo was still manual. No signal-driven discovery, no ICP filter, no enrollment into sequences. **Solution (v1.0):** 6-module pipeline — config / signal_scorer / segment_router / list_manager / sequence_mapper / net_new_engine — discovering net-new KSA decision-makers across 5 industries × 4 roles (20 segments), scoring them against a 7-component ICP+signal model, rejecting weak fits, enrolling only verified-email high-confidence contacts into deterministic per-segment Apollo Sequences (`SEQ_KSA_{Industry}_{Role}_3E_5D`). Owner fixed to Ragheed. Round-robin across 3 mailboxes. Persistent 60-day dedup memory. **v2.0 hardening (true 400 emails/day):** three new modules — `apollo_volume_planner.py` (steady-state math: 134 enrollments/day × 3 email steps = 402 sends/day at Day 11; adaptive segment reallocation with top-20%/bottom-20% logic and safety rails), `apollo_mailbox_capacity.py` (per-mailbox daily/hourly caps, 14-day warm-up curve 30→150/day, bounce 2%/3%/6% warn/throttle/pause + reply 5%/8% health gates), `apollo_feedback_tracker.py` (append-only `prospecting_events.jsonl`, on-demand aggregation for adaptive decisions). Two new modes: `scale-execute` (134/day with capacity enforcement) and `adaptive-execute` (same volume + per-segment performance-based rebalancing). `apollo_sequence_mapper.py` extended with `validate_sequence()`, `repair_sequence()`, `verify_enrollment()` guards — broken sequences cause segment-skip, not run-abort. `apollo_signal_scorer.py` refactored into 4-layer architecture (HARD FILTERS / QUALITY / INTENT / PRIORITY). **Integration with main AI Sales OS:** NONE — prospecting never writes to Notion. Once a contact is created in Apollo with `contact_owner_id = Ragheed`, the existing `daily_sync.py` incremental run picks them up on its next 7:00 AM KSA schedule (Activation-First filter from Decision #35 allows pre-outreach contacts through). Lead scoring in Notion stays driven by `lead_score.py` v1.5; prospecting's score is a different dimension used only for discovery-time selection. **Rollout plan (5 phases):** dry-run validation → safe-execute warm-up (25/day) → execute steady (150/day) → scale-execute (134/day → 400 sends/day, capacity-gated) → adaptive-execute (add per-segment rebalancing once ≥30 enrollments accumulated per segment). **Outputs:** `last_prospecting_stats.json` (overwritten every run, consumed by future `health_check` hook), `runs/run_<ts>.json` archives, `data/stats/prospecting/` (event log + segment/mailbox aggregates + warm-up state). **Safety invariants:** verified emails only, Saudi only, Ragheed-owner only, dedup 60-day retention, no sequence-overlap per contact, sequence validation at setup, mailbox capacity enforced before enrollment (scale/adaptive modes), adaptive change capped at `ADAPTIVE_MAX_CHANGE_PER_RUN = 100%` with `ADAPTIVE_SEGMENT_FLOOR` keeping every segment alive.

41. **Escalation Engine `--live` Mode + Webhook Bridge (2026-04-19)** — Wired the HOT Lead Escalation Layer (`scripts/escalation/`) into a real-time signal feed instead of file-only operation. **Problem:** Escalation v1.0 only consumed bundles from a pre-built JSON file via `--input` — there was no path from "Apollo just received a meeting request" to "HOT escalation task created within SLA." The detector, policy, router, and queue were all production-ready, but the engine had no live data source, defeating the entire point of an SLA-driven layer. **Solution:** New module `scripts/escalation/escalation_live.py` (~600 lines, 17/17 self-tests) acting as the bundle source: combines two streams — webhook inbox (append-only JSONL fed by Apollo events) + Notion HOT candidate scan (Contacts DB filtered by Replied/Meeting Booked/Email Open Count ≥ 2 with last_edited_time ≤ lookback). Public API: `append_webhook_event(event_type, payload)` (called by webhook server, O(1) durable append), `drain_webhook_inbox(since_minutes)` (reads inbox, splits into fresh/stale/future; archives both drained + stale to processed log; rewrites inbox with future-only), `fetch_notion_hot_candidates(since_minutes, limit)` (paginated query with descending sort + client-side cutoff for early exit), `build_live_bundles(since_minutes, *, include_webhooks=True, include_notion=True)` (combines streams, webhook-wins dedup on contact_id since webhook is fresher and carries explicit `reply_intent`). Returns `{bundles: [...], stats: {webhook_bundles, webhook_stale, notion_bundles, deduped_notion, total, lookback_minutes}}`. **Engine wiring:** `escalation_engine.py --live` removed the stub error and now calls `build_live_bundles()` then feeds into `run_escalation()`. New CLI flags: `--lookback-minutes N` (default `LIVE_DEFAULT_LOOKBACK_MINUTES=30`), `--no-webhooks` (skip drain, inbox preserved), `--no-notion` (skip Notion scan), `--notion-limit N` (default `LIVE_NOTION_FETCH_LIMIT=200`). `--live` and `--input` are mutually exclusive. Empty lookback window exits 0 cleanly. **Webhook bridge:** new `POST /webhook/engagement` endpoint in `scripts/webhooks/webhook_server.py` accepts `{event_type, payload}` body, validates against `_ACCEPTED_ENGAGEMENT_EVENTS = {email_reply, email_open, email_bounce, meeting_requested, meeting_request, pricing_request, demo_request, buying_signal}`, requires `payload.contact_id`, then calls `escalation_live.append_webhook_event()`. Returns 202 on append, 400 on validation, 503 if escalation module fails to import. Uses lazy import (sys.path injection on first call) so webhook server stays resilient even if escalation module breaks. Signature verification uses the same `verify_webhook_signature()` as the main `/webhook` route. **New constants in `escalation_config.py`:** `WEBHOOK_INBOX_FILE`, `WEBHOOK_INBOX_PROCESSED_FILE`, `LIVE_DEFAULT_LOOKBACK_MINUTES = 30`, `LIVE_NOTION_FETCH_LIMIT = 200`, `LIVE_NOTION_FIELDS` map (Notion property → bundle key for 14 fields incl. AI Reply Status/Action). **Intent mapping:** webhook event_type → canonical intent via `_WEBHOOK_INTENT_MAP` (meeting_requested/meeting_request → meeting_request; pricing_request/demo_request/buying_signal map directly). Notion path: `AI Reply Action` → `_ai_reply_action_to_intent()` free-text matcher → fallback to AI Reply Status → fallback to None (let engagement scoring carry the weight). **Stale-event handling:** events with `received_at < now - lookback` are archived (for audit) but NOT built into bundles — they would fail SLA anyway. Future events (`received_at > now + 1min`, defensive against clock skew) are kept in inbox for next run. **End-to-end verified:** synthetic webhook POST → `append_webhook_event` → inbox.jsonl write → `build_live_bundles` drain → `run_escalation` dry-run → 1 detection (H2) → 1 routed action → 1 meeting_acceleration_queued event. 17/17 escalation_live self-tests + 6/6 escalation_engine self-tests + py_compile clean on webhook_server. **Not yet wired:** scheduled run (cron `*/5 * * * *` calling `escalation_engine.py --live --execute --lookback-minutes 30` is the obvious next step but deliberately deferred — manual invocation only until first production validation). **Single-writer rules preserved:** webhook bridge never writes Notion directly; engine still emits Path 3 as `meeting_acceleration_queued` events for `meeting_tracker` to consume. No new Notion fields, no schema changes.

42. **Revenue Memory Layer v1.0 (2026-04-19)** — Seeded `data/revenue_memory/` as the append-only, per-opportunity frozen record of every Closed Won / Closed Lost deal. **Problem:** The Opportunities DB in Notion is live state — Stage, Deal Value, Blockers, and Next Action get overwritten as deals progress or re-sign. There was no durable record of *what actually happened at close*, which meant Pain Hypothesis calibration, Anti-ICP refinement, sequence ROI, and revenue dashboards all had to reconstruct history from volatile fields. **Solution:** New directory `data/revenue_memory/` with `README.md` (full schema spec), `index.json` (aggregate stats + opportunity list), and one `<stable_id>.json` per closed opportunity. New script `scripts/orchestration/revenue_memory_builder.py` (~650 lines, **15/15 self-tests pass**) queries the Opportunities DB filtered by `Stage status in [Closed Won, Closed Lost]`, fetches linked Company + Primary Contact pages, counts linked Meetings, and writes a deterministic snapshot per opp. **Snapshot shape:** 6 blocks — `opportunity` (id/name/stage/outcome/outcome_at/cycle_days/source), `financial` (deal_value/currency/ARR/contract_term), `company` (name/domain/industry/employees/country/revenue + MUHIDE Fit Score + CPS + Priority Tier pinned `_at_open`), `primary_contact` (name/title/seniority + `_infer_role` → cfo/ceo/head_sales/legal/vp_finance/c_suite/other), `stakeholders` (committee size + decision-maker flag + contact_names), `journey` (meetings_count/first_touch_at/sequence_used/trigger_event/blockers/notes), `outcome_analysis` (win_reason/loss_reason/muhide_angle/deal_health/risk_level/tags). **Index aggregation (rebuilt from disk on every run):** total/won/lost counts, total_won_value, avg_deal_value_won, avg_cycle_days (won & lost), `by_industry` + `by_role` splits, `loss_reasons_top` + `win_angles_top` tallies. **Stable ID precedence:** Opportunity ID custom field → page_id with hyphens stripped (allows human-readable filenames when populated). **CLI modes:** dry-run default (shows counts, zero disk writes), `--execute` (writes all closed snapshots + rebuilds index), `--limit N` (test mode), `--single <page_id>` (single-opp refresh), `--include-active` (adds Discovery/Proposal/Negotiation — sandbox/preview), `--no-meetings` (skip meeting counting for speed), `--self-test` (no Notion calls, 15 unit tests). **Safety invariants:** (1) dry-run default — `--execute` required for any disk writes, (2) **append-only semantics** — re-running the builder overwrites an opp's snapshot only if fields changed; historical outcome cannot be flipped, (3) **no Notion writes** — Revenue Memory is a downstream read-only consumer, (4) **per-opportunity failure is non-fatal** — logged and counted; run continues, (5) **deterministic** for the same Notion state — no randomness, no LLM calls at snapshot time, (6) **index is rebuilt from scratch** on every run from per-opp files on disk — never accumulated in-place, so deletions propagate. **Consumer plan:** Pain Hypothesis calibration ("we won 3 banking CFOs via the `control` angle"), Anti-ICP refinement (loss reasons aggregated by industry/size/role feed back into ICP scorecard), sequence ROI (which sequences closed which kinds of deals), revenue dashboards (historical win-rate by segment), executive briefs (quarterly win totals + avg cycle). **Not yet wired:** no scheduled run — populate manually after first material deal closes, or retroactively once ≥5 closed opportunities exist in Notion. Stats file `orchestration/last_revenue_memory_stats.json` overwritten per run. **Fields marked `_at_open`** (muhide_fit_score, cps_at_open, priority_tier_at_open) are currently pulled from Companies DB state at snapshot time — historical values prior to Revenue Memory existing will not improve retroactively without a dedicated migration.

43. **Operator Control Layer v1.0 (2026-04-19)** — Built the human-in-the-loop control plane on top of the feedback + decision activation system. **Problem:** After Decisions #28–#33, the learning loop became increasingly autonomous — `feedback_aggregator` → `feedback_applier` → `proof_library.performance` + `pain_confidence` writes → `message_composer` + `volume_planner` reads. By design, "the system decides." But with no operator surface, every wrong call (a demoted proof that's actually winning, a pain source mis-classified as low-confidence, an over-aggressive segment expansion) required either editing JSON files by hand or waiting another aggregation window for the math to self-correct. There was also no kill-switch on `feedback_applier --apply`, no way to lock a known-good proof against mutation, and no concept of a "safe mode" for high-stakes weeks. Goal: *"Move from 'system decides' to 'system decides under human control.'"* **Solution — minimal additions only, no new heavy modules:** (a) Single state file `data/learning/operator_overrides.json` with three override surfaces — `segments` (force_state: enabled/disabled/locked), `proofs` (locked + force_status: promoted/demoted/disabled/neutral), `pain_sources` (force_state: enabled/blocked) — plus top-level `execution_mode` and `approval` blocks. (b) Single new module `scripts/learning/operator_controls.py` (~1066 lines, 17 public API functions + CLI) is the sole writer to the overrides file. Public surfaces: `segment_override(action, segment_id, ...)`, `proof_override(action, proof_id, ...)` where action is a verb (lock/unlock/promote/demote/disable/neutral/clear), `pain_override(action, source_id)`, `set_mode(mode)`, `set_approval_required/grant_approval/consume_approval/is_approval_fresh`, plus query helpers `segment_force_state`, `proof_force_status`, `proof_is_locked`, `pain_force_state`, `execution_mode`, `mode_delta_multiplier`, `filter_decision_actions`, `status_report`. (c) Three consumer patches — `feedback_applier.py` (override filter on segments/proofs/pain + mode multiplier on `MAX_DELTA_PER_RUN` + approval gate that auto-downgrades `--apply` to `dry-run-approval-blocked` when approval required and not fresh; consumes approval after successful gated apply), `feedback_reporter.py` (renders OPERATOR OVERRIDES section in summary.txt + adds `operator_overrides` snapshot to index dict), `message_composer.py` (proof scoring honours `force_status` with `_perf_adjust` of +30 promoted / -50 demoted, `_usable` skips disabled, pain resolution honours force-enable/block via `_pain_source_allowed`, force-enable bypasses `PAIN_CONFIDENCE_MIN_THRESHOLD`). **Execution mode → multiplier on `MAX_DELTA_PER_RUN`:** `safe = 0.5x` (effective cap 0.05), `normal = 1.0x` (default cap 0.10), `aggressive = 2.0x` (effective cap 0.20). Multiplier applies to the per-run weight ceiling on proof.performance + pain_confidence writes only — does NOT change task creation caps or sequence enrollment volumes. **Approval gate pattern:** `set_approval_required(True)` flips a boolean; `grant_approval(ttl_hours=24)` writes `approved_at` + `expires_at`. `feedback_applier --apply` checks `is_approval_fresh()` — if False, mode becomes `"dry-run-approval-blocked"` and ALL writes are suppressed (proofs_applied=0, pain_applied=0). On successful gated apply, `consume_approval()` clears `expires_at` so the NEXT run requires re-approval. **Locked proofs:** `proof.locked=True` skips both promotion and demotion writes from feedback_applier — the proof's `performance` block stays exactly as the operator left it, even if the aggregator says it should change. Plan still appears in audit (skipped, not silenced) with `notes='operator-locked: proof_library.performance left untouched'`. **Composer dominance preserved:** firmographic fit scoring (max 215 points: industry 100 + role 60 + angle 40 + country 10 + size 5) remains dominant; operator promote +30 boosts a marginal proof, demote -50 deprioritises but doesn't ban. Only `disable` is absolute (proof never selected). **Graceful degradation:** all three consumers wrap the import as `try: import operator_controls as _opctl except: _opctl = None` — if the operator_controls module is missing or broken, the system reverts to pre-#43 behaviour (no overrides applied, no mode multiplier, no approval gate). No hard runtime dependency. **Audit shape:** `feedback_applier` audit gains a top-level `operator_overrides` block (execution_mode, mode_delta_multiplier, effective_max_delta, approval, segments, proofs, pain_sources lists) AND a `decision_actions.operator_overrides_applied` block (segments_force_enabled/disabled/locked, proofs_force_promoted/demoted/disabled/neutral/locked, pain_force_enabled/blocked, execution_mode, approval). **Reporter visibility:** OPERATOR OVERRIDES section appears in summary.txt only when at least one override exists OR mode != normal OR approval state is non-default; suppressed otherwise to avoid noise on clean runs. Index dict gains `operator_overrides: {source_path, updated_at, updated_by, execution_mode, approval, counts: {segments, proofs, proofs_locked, pain_sources}}`. **End-to-end smoke test:** `operator_control_layer_e2e_smoke.py` (~600 lines, 6 phases, all green): Phase 1 populates overrides via API (3 segments, 4 proofs, 2 pain sources, aggressive mode, approval required), Phase 2 verifies blocked --apply yields `mode='dry-run-approval-blocked'` with 0 writes + full audit block, Phase 3 grants approval and verifies successful apply with consumption (expires_at cleared on disk), Phase 4 verifies reporter section + index snapshot, Phase 4b verifies suppression on empty overrides, Phase 5 verifies composer respects disable/promote/demote/force-enable across 4 sub-scenarios. **Single-writer invariants preserved:** operator_controls.py is the sole writer to operator_overrides.json (atomic-ish write with backup); feedback_applier still owns proof_library.performance + pain_confidence; composer still owns its caches (with explicit `reset_operator_overrides_cache()` + `reset_pain_confidence_cache()` public helpers for test injection). **Not yet wired:** no scheduled cron — operator_controls.py is invoked manually via CLI (`python operator_controls.py promote PP-002`, `... approve --ttl 24`, etc.). No Notion UI surface — overrides are ops-engineer-only. No revocation timeline on `lock` (manual `unlock` required). **Decision rationale:** every other layer in AI Sales OS already has a kill-switch (sync has `--dry-run`, scoring has `--force`, action engine has `--limit`, sequence enrollment has tier+sender filters). The learning loop was the only loop without one. Operator Control Layer makes the autonomous learning loop *governable* without making it *manual*.

---

44. **Collateral Governance v1.0 — MUHIDE Commercial Source of Truth (2026-04-23)** — Reflected the entire Marketing Collateral 2026 package (`Marketing Collateral – Sales & CS Use (2026)-20260423T141555Z-3-001.zip` — 26 files, 21 text-bearing) into AI Sales OS as the governing commercial source. **Problem:** Code's ICP (`scripts/core/constants.py::ICP_INDUSTRY_SCORES`) still scored FinTech/Banking=100 and Medical/Construction=45-65; the 3 live proof points (PP-001/002/003) were in banking/retail (now Anti-ICP); the pain hypothesis seed was a banking-CFO reconciliation-drag scenario; composer defaulted to English for KSA contacts despite every collateral asset being Arabic-first or bilingual; sequences had no offer-theme axis (financing / TCI / SGS / onboarding) so partner programs were unattachable. None of this matched (a) the corrected ICP from Decision #44 doctrine memory or (b) the actual customer-facing collateral. **Solution — 7 phases applied 2026-04-23:** (Phase 1) Rewrote `ICP_INDUSTRY_SCORES` per `docs/collateral_governance/08_ready_artifacts/icp_industry_scores_v2.py` — Construction/Medical Devices/Medical Services/Manufacturing/FMCG/Real Estate Development = 100; banking/financial_services/fintech demoted to 25; government_administration = 0; added `ANTI_ICP_INDUSTRIES = {"government administration", "public policy", "military"}` set used by guards. Raised `WEIGHT_INDUSTRY` 0.15 → 0.40 in `scripts/scoring/lead_score.py` so industry fit is the dominant signal (sum still 1.0: 40 industry + 25 size + 20 seniority + 7.5 intent + 7.5 engagement). (Phase 2) Retired PP-001/002/003 + 3 banking/retail impact_anchors (set `placeholder=true` + `pending_operator_signoff=true` + new `retired=true` field). Appended 6 new collateral-anchored proof points (PP-MC-001 through PP-MC-006) and 6 new impact_anchors (cfo__construction, cfo__medical_devices, coo__manufacturing, legal__construction, ceo__fmcg, procurement__healthcare) — all with `pending_operator_signoff: true` (90-day escape-hatch expires 2026-07-22). Composer's existing live-mode block automatically prevents rendering until Ragheed clears each. (Phase 3) Seeded `data/cache/pain_hypothesis/seed-medical-cfo-ksa-001.json` and `seed-construction-ceo-ksa-001.json`; replaced `SEED_HYPOTHESIS` constant in `scripts/automation/pain_hypothesis_store.py`; extended `VALID_ANGLES` with `"trust"` and `"neutrality"` (MUHIDE brand pillars per the tagline "Trust in Every Transaction" / "ثقة في كل عملية" and the brand name محايد = "neutral"). (Phase 4) Added canonical sequence-naming convention `SEQ_KSA_{Role}_{Industry}_{Offer}_{Lang}_{Structure}` via `build_sequence_name()` in `auto_sequence.py`; populated `SEQUENCE_REGISTRY_V2` with 20 canonical (Role × Industry × Offer × Lang) slots from sequence_map.md (Apollo IDs to be backfilled as sequences are created); preserved old map as `LEGACY_SEQUENCE_MAP_BUILDING_MATERIALS` (functional fallback until v2 is fully populated); replaced `ARABIC_ENABLED_CELLS` from banking/retail to Construction/Medical/Manufacturing/FMCG cells; added `ANTI_ICP_CELLS` frozenset blocking 8 banking/fintech/gov cells. (Phase 5) Inverted composer language default in `resolve_language()`: KSA contacts now Arabic-first; English fallback requires positive Latin signal (title is non-empty Latin AND company name is non-empty Latin AND email domain has no Saudi indicator) — empty contact in KSA stays Arabic. Added `Preferred Language` Notion-side override. 9/9 unit tests pass. (Phase 6) Wired Anti-ICP guard `_is_anti_icp(contact, company_data)` into `auto_sequence` enrollment loop alongside the existing orchestration guard — banks/fintechs/gov hard-blocked from sequence enrollment regardless of CPS / Lead Tier / Action Ready. Added `_has_live_proof_for_cell()` informational check (composer's render-time block already enforces). Extended composer `BANNED_PHRASES` from 14 → 30 phrases and `BANNED_REGEX` from 2 → 4 patterns with collateral-anchored bans (no "MUHIDE is a bank/fintech," no "powered by blockchain" hooks, no "Customer X said…" placeholder names, no "replace your bank" framing — Arabic equivalents included). (Phase 7) Documentation sync — this Decision entry. **Files modified:** `scripts/core/constants.py` (ICP_INDUSTRY_SCORES rewrite + ANTI_ICP_INDUSTRIES + ICP_INDUSTRY_DEFAULT_SCORE 30→25), `scripts/scoring/lead_score.py` (WEIGHT_INDUSTRY 0.15→0.40 + comment block), `data/proof_library.json` (3 retirements + 6 new proofs + 6 new anchors + status line), `scripts/automation/pain_hypothesis_store.py` (VALID_ANGLES + SEED_HYPOTHESIS + SEED_COMPANY_ID), `scripts/automation/auto_sequence.py` (SEQ_PREFIX/build_sequence_name/SEQUENCE_REGISTRY_V2/resolve_sequence_v2/ARABIC_ENABLED_CELLS rewrite/ANTI_ICP_CELLS/_is_anti_icp/_has_live_proof_for_cell + enrollment-loop guard wiring), `scripts/automation/message_composer.py` (resolve_language Arabic-first + BANNED_PHRASES/BANNED_REGEX extensions). **Files added:** `data/cache/pain_hypothesis/seed-medical-cfo-ksa-001.json`, `data/cache/pain_hypothesis/seed-construction-ceo-ksa-001.json`, `docs/collateral_governance/` (10 governance docs + 9 ready-to-execute artifacts). **Backwards-compatible invariants preserved:** Activation-First filter (Decision #35) untouched; Operator Control Layer (Decision #43) untouched and ready to lock/promote/demote new proofs; Revenue Memory (Decision #42) ready to replace `pending_operator_signoff` proofs once first Medical/Construction deal closes; Pipeline Orchestrator (Decision #38) unchanged; Channel Router (Decision #39) unchanged. **Operator next steps:** (1) clear `pending_operator_signoff` on the 6 new PP-MC-* + 6 new impact_anchors as cross-validation completes; (2) populate Apollo IDs in `SEQUENCE_REGISTRY_V2` as the 20 canonical sequences are created; (3) re-run `lead_score.py --force` and `muhide_strategic_analysis.py` over all companies to re-classify under new ICP. **Validation results:** proof_library.json parses clean (0 live proof_points by design until operator signs off — this is the intended pending-proof state; 6 pending_signoff; 3 retired); pain_hypothesis_store passes self-test (3 hypotheses cached, all validate); auto_sequence imports clean (20 canonical slots, 9 Arabic-enabled cells, 8 Anti-ICP cells blocked, legacy fallback preserved); _is_anti_icp blocks banking_cfo, passes construction_cfo, blocks government_administration_ceo; resolve_language passes 9/9 tests including KSA-empty → Arabic; composer banned phrases up from 14 → 30, regexes 2 → 4. **Source of truth:** `docs/collateral_governance/` — 14 files, 2,242 lines, every claim cross-referenced to the actual collateral. The collateral itself remains the authoritative customer-facing artifact; this decision merely makes the system mechanically obey it.

---

## Module Architecture (v8.5 — Collateral Governance v1.0)

All 66 active production scripts organized into 12 functional modules under `scripts/`. Each script writes logs to its own module subdirectory.

| Module | Scripts (count) | Domain |
|--------|-----------------|--------|
| `scripts/core/` (5) | daily_sync.py, constants.py, notion_helpers.py, doc_sync_checker.py, ai_sales_actions_parser.py | Engine |
| `scripts/scoring/` (4) | lead_score.py, score_calibrator.py, action_ready_updater.py, company_priority_scorer.py | Intelligence + Decision |
| `scripts/automation/` (8) | auto_tasks.py, auto_sequence.py, outcome_tracker.py, lead_inbox_mover.py, channel_router.py, message_composer.py, pain_hypothesis_store.py, _arabic_scope_smoke.py | Execution + Composer |
| `scripts/governance/` (6) | ingestion_gate.py, data_governor.py, audit_ownership.py, pipeline_orchestrator.py, dedup_resolver.py, full_reset_notion.py ⚠️ | Quality + Orchestration |
| `scripts/enrichment/` (5) | job_postings_enricher.py, muhide_strategic_analysis.py, analytics_tracker.py, ai_sales_actions_enricher.py, reply_intelligence.py | Signals |
| `scripts/meetings/` (3) | meeting_tracker.py, meeting_analyzer.py, opportunity_manager.py | Revenue |
| `scripts/monitoring/` (4) | health_check.py, dashboard_generator.py, morning_brief.py, conversion_dashboard.py | Observability |
| `scripts/webhooks/` (2) | webhook_server.py, verify_links.py | Integration |
| `scripts/prospecting/` (12) | apollo_prospecting_config.py, apollo_signal_scorer.py, apollo_segment_router.py, apollo_list_manager.py, apollo_sequence_mapper.py, apollo_volume_planner.py, apollo_mailbox_capacity.py, apollo_feedback_tracker.py, apollo_net_new_engine.py, apollo_ab_tester.py, apollo_intent_classifier.py, apollo_message_optimizer.py | **Net-New Acquisition (v2.0)** — standalone, not in main daily_sync pipeline |
| `scripts/escalation/` (8) | escalation_config.py, hot_lead_detector.py, escalation_policy.py, escalation_router.py, escalation_queue.py, escalation_stats.py, escalation_live.py, escalation_engine.py | **HOT Lead Escalation Layer (v1.0)** — H1/H2/H3 SLA escalation with `--live` webhook+Notion ingestion (Decision #41). Standalone, manual + webhook-driven. |
| `scripts/orchestration/` (4) | daily_ops.py, trigger_pack_generator.py, muhide_pain_hypothesis.py, revenue_memory_builder.py | **Intelligence Layer (Phase 7)** — daily ops orchestrator, account trigger packs, MUHIDE pain hypothesis, revenue memory snapshots (Decision #42). Standalone, manual run. |
| `scripts/learning/` (5) | composition_ledger.py, feedback_aggregator.py, feedback_applier.py, feedback_reporter.py, operator_controls.py | **Feedback + Decision Activation Layer (Decision #43)** — append-only composition ledger, per-cell/proof/pain aggregation, apply-gated proof/pain writes, summary+index reporting, operator overrides (locks, force promote/demote, execution mode, approval gate). Standalone, review-gated. |

**Claude Operating Layer (v3.0 — Production-Grade Operator):** 5 orchestration skills in `.claude/skills/` provide production-grade semi-autonomous operation. Upgraded from v2.0 (diagnose + decide + act within limits) to v3.0 (hardened governance + scenario memory + adaptive budgets + auto-fix boundaries). System entrypoint (`ai-sales-os-entry`) gates all requests with hard guardrails (G1-G10), hard caps (tasks 150/seq 100/enrich 500), burst protection (2x avg for normal, 1.5x for mature systems), same-day dedup, and time-of-day guards. Three fix boundaries: AUTO-FIX (read-only/idempotent), SAFE-AUTO-FIX (writes within budget, reversible), ESCALATE-ONLY (irreversible/high-risk). Data-maturity awareness adapts rule evaluation across learning (<7 runs), calibrating (7-30 runs), and mature (30+) phases. Scenario memory (`data/scenarios/`) logs resolved anomalies for pattern matching on future incidents. Revenue-linked budget adjustments respond to business outcomes. Workspace/evals isolated in `.claude/workspace/` (separated from production skills).

**Status:** v8.5 deployed — Collateral Governance v1.0 (Decision #44, 2026-04-23): Marketing Collateral 2026 package adopted as governing commercial source. ICP_INDUSTRY_SCORES rewritten (Construction/Medical/Manufacturing/FMCG = 100; banking/fintech demoted to 25; gov-admin = 0). Industry Fit weight raised to dominant (40%) in Lead Score. Proof library v2 reseeded with 6 collateral-anchored proofs + 6 new impact_anchors (all `pending_operator_signoff: true` until Ragheed clears). Pain hypothesis seeds replaced (banking-CFO retired; Medical-CFO + Construction-CEO seeded). Composer Arabic-first for KSA. Anti-ICP guard wired into auto_sequence enrollment loop. New canonical sequence naming `SEQ_KSA_{Role}_{Industry}_{Offer}_{Lang}_{Structure}` with 20-slot SEQUENCE_REGISTRY_V2. BANNED_PHRASES extended 14→30 with collateral-anchored bans. Backwards-compatible: Activation-First (Decision #35) + Operator Control Layer (Decision #43) + Revenue Memory (Decision #42) + Pipeline Orchestrator (Decision #38) + Channel Router (Decision #39) all untouched. Source of truth: `docs/collateral_governance/` (14 files, 2,242 lines).

---

## Claude Skills (17 Production Skills)

AI Sales OS has 17 specialized Claude Skills in `.claude/skills/` — 12 domain skills + 5 Operating Layer skills (entrypoint + orchestrator + activation-controller + diagnostics + observability). Domain skills are production-grade, evaluated at **100% pass rate** (vs 61.1% without skills).

### Domain Skills (12)

| Skill | Purpose |
|-------|---------|
| `shared-sales-os-rules` | Foundation rules — system architecture, data constraints, scoring formula, primary key rules |
| `apollo-sync-operator` | Operate, troubleshoot, and improve the Apollo-to-Notion sync pipeline |
| `notion-schema-manager` | Manage Notion database schema, properties, relations, and views |
| `lead-scoring-analyst` | Analyze, calibrate, and improve lead scoring and classification |
| `data-integrity-guardian` | Detect and fix data quality issues (duplicates, missing fields, conflicts) |
| `action-engine-builder` | Build and operate the Action Engine (automation/auto_tasks.py) and Action Ready logic |
| `pipeline-health-monitor` | Monitor daily pipeline health, detect failures, alert on anomalies |
| `meeting-intelligence-summarizer` | Turn meetings into structured CRM updates and follow-up tasks |
| `revenue-loop-tracker` | Track conversion rates, score-to-revenue correlation, feedback loops |
| `apollo-icp-strategist` | Define ICP, segment markets, prioritize accounts |
| `apollo-sequence-builder` | Create outbound sales sequences, email copy, LinkedIn messages |
| `exec-brief-writer` | Write executive summaries, status updates, business cases |

### Claude Operating Layer (5 — v3.0 Production-Grade Operator)

| Skill | Module | Purpose |
|-------|--------|---------|
| `ai-sales-os-entry` | orchestration | **System entrypoint** — request classification, governance enforcement, routing, hard guardrails (G1-G10), hard caps, burst protection, same-day dedup |
| `pipeline-orchestrator` | orchestration | Semi-Autonomous Operator — 3 modes (Advisory/Safe Operator/Manual Override), daily loop v3.0 (6 steps incl. verification), 10 execution governance rules, scenario logging |
| `activation-controller` | orchestration | Budget manager — 3 tiers (starter/standard/full), hard caps (tasks 150/seq 100/enrich 500), burst protection (2x/1.5x avg), revenue-linked adjustments |
| `flow-diagnostics-engine` | orchestration | Auto-resolving diagnostics — 7-layer protocol, fix_boundary output (AUTO-FIX/SAFE-AUTO-FIX/ESCALATE-ONLY), scenario memory integration |
| `system-observability` | orchestration | State memory + metrics — operator_state.json, health scoring, executable rule response chains (R1-R20), data-maturity awareness (learning/calibrating/mature) |

**Operating Layer Architecture (v3.0 — Production-Grade):**
```
ai-sales-os-entry (System Entrypoint — v3.0)
    ├── Request Classification → Governance Gate → Routing
    │
    └── pipeline-orchestrator (Semi-Autonomous Operator)
        ├── 3 Modes: Advisory | Safe Operator | Manual Override
        ├── activation-controller (budgets + hard caps + burst protection + revenue-linked)
        ├── flow-diagnostics-engine (auto-diagnose + fix boundaries + scenario memory)
        └── system-observability (state memory + maturity-aware rules + executable responses)

State Memory:    data/operator_state.json
Scenario Memory: data/scenarios/*.json (incident learning)
Workspace:       .claude/workspace/ (evals + experiments — isolated)
Budget Tiers:    Starter → Standard → Full (auto-ramp on healthy streak)
Hard Caps:       Tasks 150/day | Sequences 100/day | Enrichments 500/day
Guardrails:      G1-G10 (never overridable)
Fix Boundaries:  AUTO-FIX | SAFE-AUTO-FIX | ESCALATE-ONLY
```

**Eval Benchmark:** `.claude/workspace/evals/` — eval results with side-by-side comparisons

---

## Feature Registry — Status Classification

Every feature classified by its actual implementation status.

| Feature | Script | Notion Field | Pipeline Step | Status |
|---------|--------|-------------|---------------|--------|
| Apollo → Notion Sync | scripts/core/daily_sync.py v5.3 | All fields | Job1 Step 1 | ✅ Active |
| Company Enrichment | scripts/core/daily_sync.py v5.3 (enrich layer) | Industry, Employees, Annual Revenue, Keywords, Technologies, Revenue Range, Short Description | Job1 Step 1 (integrated) | ✅ Active (v5.3) |
| Engagement Sync | scripts/enrichment/analytics_tracker.py | Replied, Email Opened | Job1 Step 6 | ✅ Active |
| Outcome Loop | scripts/automation/outcome_tracker.py v2.0 | Contact Responded, Last Contacted, Meeting Booked, Replied, Outreach Status, Stage, Sales Outcome (task) | Job1 Step 7 | ✅ Active (v2.0) |
| Meeting Sync | scripts/meetings/meeting_tracker.py | Meeting Booked, Company Stage | Job1 Step 8 | ✅ Active |
| Meeting → Opportunity | scripts/meetings/opportunity_manager.py | Opportunity, Company Stage | Job1 Step 9 | ✅ Active |
| AI Sales Actions Parsing (pipeline) | scripts/enrichment/ai_sales_actions_enricher.py | AI Priority, AI Fit, AI Tone, AI Call Hook | Job1 Step 5 | ✅ Active (v7.0) |
| Job Postings Intent | scripts/enrichment/job_postings_enricher.py | Job Postings Intent (Company) | Job1 Step 10 | ✅ Active |
| Lead Scoring v1.5 | scripts/scoring/lead_score.py | Lead Score, Lead Tier, Sort Score | Job1 Step 11 | ✅ Active |
| Action Ready Eval | scripts/scoring/action_ready_updater.py | Action Ready checkbox | Job1 Step 12 | ✅ Active |
| Company Priority Score (Decision Layer) | scripts/scoring/company_priority_scorer.py | CPS, Priority Tier, Best Contact, Next Action, Action Owner, Action SLA | Job1 Step 13 | ✅ Active (v7.0) |
| Pipeline Orchestrator | scripts/governance/pipeline_orchestrator.py | Pipeline Source, Primary Pipeline, Routing Authority, Conflict Status, Preferred Channel, Execution Mode | Job2 Step 2 | ✅ Active (v1.0) |
| P1 Task (Urgent Call / Strategic Email) | scripts/automation/auto_tasks.py v3.0 | Task Type = "Urgent Call" or "Strategic Email" | Job2 Step 3 | ✅ Active (v3.0 CPS-Driven) |
| P2 Task (Follow-up / Scheduled Call) | scripts/automation/auto_tasks.py v3.0 | Task Type = "Follow-up" or "Scheduled Call" | Job2 Step 3 | ✅ Active (v3.0 CPS-Driven) |
| Apollo Sequence Enrollment | scripts/automation/auto_sequence.py | Outreach Status = "In Sequence" | Job2 Step 4 | ✅ Active |
| Meeting AI Analysis | scripts/meetings/meeting_analyzer.py | Key Takeaways, Next Steps | Job2 Step 5 | ✅ Active (needs ANTHROPIC_API_KEY) |
| Health Check | scripts/monitoring/health_check.py | — (stdout only) | Job2 Step 6 | ✅ Active |
| Conversion Dashboard | scripts/monitoring/conversion_dashboard.py | dashboards/active/Conversion_Dashboard.html + monitoring/last_conversion_stats.json | Job2 Step 7 | ✅ Active (v1.0) |
| Morning Brief | scripts/monitoring/morning_brief.py | — (file output) | Manual / on-demand (frozen v2.0 — not in automated pipeline) | ✅ Active |
| Dashboard | scripts/monitoring/dashboard_generator.py | dashboards/active/Sales_Dashboard_Accounts.html | Manual / on-demand (frozen v2.0 — not in automated pipeline) | ✅ Active |
| Dedup Resolver | scripts/governance/dedup_resolver.py | Cross-pipeline duplicate report (non-destructive) | Manual | ✅ Active (v1.0) |
| Ingestion Gate | scripts/governance/ingestion_gate.py | — (pre-sync filter) | Integrated in scripts/core/daily_sync.py | ✅ Active |
| Data Governor | scripts/governance/data_governor.py | Stage = Archived | Manual run | ✅ Active |
| MUHIDE Strategic Analysis | scripts/enrichment/muhide_strategic_analysis.py | MUHIDE Fit Score, Priority | Manual / scheduled | ✅ Active |
| Score Calibration | scripts/scoring/score_calibrator.py | — (review only) | Weekly Sunday | ✅ Active (review-only) |
| Company-Centric Ownership (v5.1 Apollo-First) | scripts/core/daily_sync.py | Primary Company Owner, Supporting Owners | Job1 | ✅ Active |
| Company Stage Machine | scripts/core/daily_sync.py | Company Stage | Job1 | ✅ Active |
| Outcome → Full Outcome Intelligence | scripts/automation/outcome_tracker.py v2.0 | Meeting Booked, Sales Outcome, DNC chain, Wrong Contact archival | Job1 Step 7 | ✅ Active (v2.0) |
| muqawil_pipeline | pipelines/muqawil/ | — | Not in main workflow | ⚠️ Undocumented / Separate |
| engineering-offices | pipelines/engineering_offices/ | — | Not in main workflow | ⚠️ Inactive (all zeros) |
| Reply Intelligence | scripts/enrichment/reply_intelligence.py | AI Reply Status/Reason/Probability/Action/Confidence/Last Analyzed | Manual / scheduled | ✅ Active |
| Channel Router | scripts/automation/channel_router.py | Follow-up Track, Next Best Action, Next Action Due, Automation Eligible + WhatsApp/phone queue CSV/JSON | Manual (EO + Contractor contacts) | ✅ Active (v1.0) |
| Net-New Prospecting Discovery | scripts/prospecting/apollo_net_new_engine.py | Creates Apollo contacts (owner=Ragheed) + Apollo Contact Lists + Apollo Sequence enrollment — NO Notion writes | Standalone module (not in daily_sync pipeline) | ✅ Active (v2.0) |
| Prospecting Volume Planner | scripts/prospecting/apollo_volume_planner.py | — (pure math: steady-state sends, segment quotas, adaptive reallocation) | Called by net_new_engine (scale/adaptive modes) | ✅ Active (v2.0) |
| Prospecting Mailbox Capacity | scripts/prospecting/apollo_mailbox_capacity.py | data/stats/prospecting/mailbox_state.json + mailbox_health.json (per-mailbox counters, warm-up day, health) | Called by net_new_engine (scale/adaptive modes) | ✅ Active (v2.0) |
| Prospecting Feedback Tracker | scripts/prospecting/apollo_feedback_tracker.py | data/stats/prospecting/prospecting_events.jsonl (append-only send/reply/bounce/meeting events) | Called by net_new_engine every enrollment | ✅ Active (v2.0) |
| Prospecting Sequence Guards | scripts/prospecting/apollo_sequence_mapper.py (extended) | — (validate_sequence, repair_sequence, verify_enrollment) | Called by net_new_engine at setup + enrollment | ✅ Active (v2.0) |
| Prospecting Signal Scorer | scripts/prospecting/apollo_signal_scorer.py | — (4-layer scoring: HARD FILTERS / QUALITY / INTENT / PRIORITY) | Called by net_new_engine per person | ✅ Active (v2.0 refactored) |
| Revenue Memory Builder | scripts/orchestration/revenue_memory_builder.py | data/revenue_memory/index.json + <opp_id>.json per Closed Won/Lost (NO Notion writes — read-only consumer) | Standalone, manual (not in daily_sync pipeline) | ✅ Active (v1.0) |
| Job Change Detection | — | Job Change Event/Date | NOT BUILT | 🔴 Planned (Phase 4) |
| Odoo ERP Integration | — | — | NOT BUILT | 🔴 Planned (Phase 4) |
| Lead Score v2.0 (intent-heavy) | — | — | NOT BUILT | 🔴 On hold (needs signal data) |
| WARM-HIGH Tier | — | — | REMOVED — never existed in code | ❌ Phantom (removed from docs) |
| AI Decision Engine | scripts/archive/ | Contact-level decision | ARCHIVED v7.0 | ⚠️ Archived (replaced by company_priority_scorer) |
| AI Action Executor | scripts/archive/ | Auto execute actions | ARCHIVED v7.0 | ⚠️ Archived (dead code path) |
| AI Sequence Generator | scripts/archive/ | Auto-generate email copy | ARCHIVED v7.0 | ⚠️ Archived (dead code path) |
| Call Script Builder | scripts/archive/ | Auto-generate call scripts | ARCHIVED v7.0 | ⚠️ Archived (dead code path) |
| Cleanup Overdue Tasks | scripts/archive/ | Bulk complete legacy tasks | ARCHIVED v7.0 | ⚠️ Archived (one-time migration complete) |
| Archive Unqualified | scripts/archive/ | Archive unqualified contacts | ARCHIVED v7.0 | ⚠️ Archived (replaced by data_governor) |
| Fix Seniority | scripts/archive/ | One-time seniority migration | ARCHIVED v7.0 | ⚠️ Archived (one-time migration complete) |

---

## Execution Plan (4 Phases)

### Phase 1: ACTIVATE — COMPLETE ✓
- [x] Full Sync running (all 60K+ records)
- [x] Lead Score engine built (v1.1 weights)
- [x] Lead Tier writing (HOT/WARM/COLD alongside score)
- [x] Seniority normalization (scripts/core/constants.py + _normalize_seniority)
- [x] Safe boolean writing (prevents overwriting manual data)
- [x] scripts/core/daily_sync.py v2.1 (added Stage, Outreach Status, engagement booleans, Last Contacted, Departments)
- [ ] Calibration — run `python scripts/scoring/lead_score.py --force` to write Lead Tier for all contacts
- [ ] Push code to GitHub, add `NOTION_DATABASE_ID_TASKS` secret, activate workflow
- **Gate:** Calibration must pass before activating Actions

### Phase 2: ACTION — CODE COMPLETE (pending first run)
- [x] Built `scripts/core/constants.py` — unified field names & thresholds
- [x] Built `scripts/automation/auto_tasks.py` — SLA-based task creator (HOT=24h call, WARM=48h follow-up)
- [x] Built `scripts/scoring/action_ready_updater.py` — 5-condition gating (score, DNC, outreach, stage, contact method)
- [x] Built `scripts/monitoring/health_check.py` — post-pipeline health validator
- [x] Updated `.github/workflows/daily_sync.yml` — 26-step pipeline (2 frozen 2026-04-10 Operator-First v2.0: dashboard_generator, morning_brief) with Action Engine + Health Check
- [x] Built 12 Claude Skills for AI Sales OS operations (evaluated at 100% pass rate)
- [ ] First run: `python scripts/scoring/action_ready_updater.py` then `python scripts/automation/auto_tasks.py --dry-run` to validate
- [ ] Create Notion task views for sales workflow
- **Gate:** Tasks must generate correctly before Phase 3

### Phase 3: ENRICH — COMPLETE ✓
- [x] Job Postings signal (`scripts/enrichment/job_postings_enricher.py` — active, 50/run limit)
- [x] Auto Sequence enrollment (`scripts/automation/auto_sequence.py` — HOT/WARM × 5 roles × 2 senders)
- [x] Analytics tracking (`scripts/enrichment/analytics_tracker.py` — engagement sync from Apollo)
- [x] Score Calibrator (`scripts/scoring/score_calibrator.py` — weekly review-only mode)
- [ ] Job Change detection (build from `people_match` + compare) — deferred to Phase 4
- [ ] Lead Score v2.0 — HOLD until intent/engagement signals > 50% coverage

### Phase 3.5: MEET — COMPLETE ✓ (March 2026)
- [x] `scripts/meetings/meeting_tracker.py` — Notion-native meeting sync, dual mode (Notion + Google Calendar)
- [x] `scripts/meetings/meeting_analyzer.py` — Claude AI meeting intelligence (requires ANTHROPIC_API_KEY in GitHub Secrets)
- [x] `scripts/meetings/opportunity_manager.py` — Meeting → Opportunity pipeline + stale deal detection
- [x] `scripts/core/doc_sync_checker.py` — Documentation drift validator
- [x] GitHub Actions updated to 26-step pipeline (2 frozen 2026-04-10 Operator-First v2.0: dashboard_generator, morning_brief) (meeting tracker, analyzer, opportunity manager added)
- [x] scripts/core/constants.py expanded with MEETINGS + OPPORTUNITIES field definitions
- [ ] ANTHROPIC_API_KEY confirmed in GitHub Secrets — **must verify**
- [ ] First real meeting logged in Meetings DB — **activate the loop**
- **Architecture assessment:** `Meeting_Call_Intelligence_Architecture_Assessment.md`

### Phase 3.7: COMPANY-CENTRIC — CODE COMPLETE (v5.0)
- [x] `scripts/core/constants.py` — 50+ new Company-Centric field constants, Company Stage values, TEAM_MEMBERS set
- [x] `scripts/core/daily_sync.py` **v4.0** — compute_company_ownership(), compute_company_metrics(), compute_company_stage()
- [x] `scripts/core/daily_sync.py` **v5.1 (2026-04-11)** — `compute_company_ownership()` now accepts `accounts` and prioritizes Apollo Account `owner_id` over contact-based derivation (see Decision #27)
- [x] `scripts/automation/auto_tasks.py` v2.0 — ONE task per company per tier, Task Owner from Primary Company Owner
- [x] `scripts/meetings/opportunity_manager.py` v2.0 — ONE opportunity per company, stakeholder tracking, Buying Committee
- [x] `scripts/meetings/meeting_tracker.py` v2.0 — auto-link Company, propagate Company Stage → Meeting, Meeting Owner
- [ ] Add new Notion properties via API (Phase 5 of migration plan)
- [ ] First run: `python scripts/core/daily_sync.py --mode incremental` → verify Company Ownership + Metrics + Stage populate
- [ ] Validate: `python scripts/automation/auto_tasks.py --dry-run` → confirm company-level dedup
- **Gate:** All v5.0 scripts must compile and new Notion fields must exist before first live run

### Phase 4: OPTIMIZE
- [ ] Odoo ERP integration (push qualified opportunities)
- [ ] Revenue pipeline tracking
- [ ] Advanced analytics
- [ ] Full end-to-end automation

---

## Documentation Sync Protocol — MANDATORY

**Every time any script is added, modified, or the pipeline changes, Claude MUST immediately update:**

| What Changed | Files to Update |
|---|---|
| New script added | CLAUDE.md (Active Scripts table + Folder Structure) · README.md (Module Architecture table) |
| Pipeline steps changed | CLAUDE.md (architecture line + GitHub Actions section + Feature Registry pipeline steps) · README.md (GitHub Actions Pipeline section)