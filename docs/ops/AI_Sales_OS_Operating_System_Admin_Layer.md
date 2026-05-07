# AI Sales OS — Operating System (Admin Layer)

**Version:** 1.0 | April 2026
**Owner:** Ragheed (Head of Sales / Founder)
**Scope:** Internal Operator Manual — NOT a client-facing document
**Philosophy:** Execution > Intelligence. The system decides. The operator governs.

---

## 1. Executive Overview

### What this OS Controls
A single control surface for operating AI Sales OS in production. It governs how leads are signalled, scored, actioned, and converted to revenue. It does NOT replace the engine — it is how the operator *drives* the engine.

### Role of the Operator
The operator is a **governor, not a doer**. Daily work is ~20 decisions, not 200 tasks. The system executes; the operator:
- Approves or overrides the system's decisions
- Unblocks anomalies the system flagged
- Protects the learning loop from drift
- Owns the revenue number

### Key Philosophy — Execution > Intelligence
- A mediocre plan *executed today* beats a perfect plan *executed next week*
- Signals decay in hours. SLA violations lose deals
- Intelligence (scoring, AI analysis, calibration) exists to prioritize execution — not to replace it
- If the operator is tuning scoring weights instead of calling HOT leads, the system has failed

### Non-Negotiables
1. SLA on HOT (P1) leads = 24 hours. Violations escalate.
2. Never break the LIVE pipeline to improve the BUILD pipeline.
3. Every outcome is logged — no meeting, call, or reply goes uncaptured.
4. Dry-run before execute. Every time.

---

## 2. System Layers (Simplified View)

The system has four layers. Know which layer a problem lives in before touching anything.

### Input Layer — Data & Signals
**What it does:** Feeds raw truth into the system.
**Sources:** Apollo (45K contacts, 15K companies), Lead Inbox (manual intake), Engineering Offices pipeline, Muqawil contractors pipeline, webhook events (replies, opens, meetings).
**Owner scripts:** `core/daily_sync.py`, `enrichment/analytics_tracker.py`, `enrichment/reply_intelligence.py`.
**Health signal:** Sync ran in last 26h. Enrichment cache fresh. Webhook inbox draining.

### Decision Layer — Scoring & Priorities
**What it does:** Converts data into actionable priority.
**Key outputs:** Lead Score (0–100), Lead Tier (HOT/WARM/COLD), Company Priority Score (CPS), Priority Tier (P1/P2/P3), Action Ready checkbox, Best Contact, Next Action.
**Owner scripts:** `scoring/lead_score.py`, `scoring/action_ready_updater.py`, `scoring/company_priority_scorer.py`.
**Health signal:** CPS distribution has both P1 and P2 companies (not 100% P3).

### Execution Layer — Tasks / Sequences / Calls
**What it does:** Turns priority into action.
**Outputs:** Notion tasks (Urgent Call / Strategic Email / Follow-up / Scheduled Call), Apollo Sequence enrollments, WhatsApp queues (for Engineering Offices + Contractors), HOT escalations.
**Owner scripts:** `automation/auto_tasks.py`, `automation/auto_sequence.py`, `automation/channel_router.py`, `escalation/escalation_engine.py`.
**Health signal:** Tasks created daily > 0. Sequence enrollments > 0. HOT SLA breach count = 0.

### Control Layer — Monitoring & Governance
**What it does:** Keeps the other three layers honest.
**Outputs:** Pipeline health checks, conversion dashboard, data quality reports, operator overrides, orchestration routing.
**Owner scripts:** `monitoring/health_check.py`, `monitoring/conversion_dashboard.py`, `governance/pipeline_orchestrator.py`, `governance/data_governor.py`, `learning/operator_controls.py`.
**Health signal:** No critical alerts in last 24h. `operator_state.json` shows healthy budget tier.

---

## 3. Daily Operating Dashboard — "Today Control Panel"

**Open this every morning before 10:00 KSA.** Opens in Notion → ⭐ اليوم page + `Conversion_Dashboard.html`.

### 🔥 Hot Signals
**What to check:**
- Contacts with Lead Tier = HOT and Meeting Booked = False
- Companies with CPS ≥ 75 (P1) and no open task
- Reply Intelligence flags with AI Reply Status = Interested / Meeting Request / Pricing
- Email Open Count ≥ 2 (repeated engagement = buying committee circulation)
- Webhook inbox drain count (should be non-zero on active days)

**Action to take:**
- Call the HOT contact within 2 hours of signal
- If phone unavailable → Strategic Email from `message_composer` with Priority Reason
- Log Call Outcome the same day — do NOT leave tasks open

**Red flags:**
- HOT signal older than 6 hours with no action → SLA breach building
- Reply Intelligence = Interested but task is "No Response" outcome → data lie, investigate
- Same contact triggering HOT every day → outreach loop not closing

### 📞 Tasks Due Today
**What to check:**
- Notion Tasks DB → Status ≠ Completed, Due Date ≤ today
- Priority = Critical (HOT/P1) must clear first
- Overdue count (Due Date < today, Status ≠ Completed)

**Action to take:**
- Critical first → High → Medium
- Every task closed must have Call Outcome + Sales Outcome set
- If task cannot be actioned today → set new Due Date + reason in Outcome Notes

**Red flags:**
- Overdue count > 20 → Action Engine is generating faster than operator can clear
- Tasks with Owner ≠ you that are overdue → ownership handoff failing
- Tasks created > 3 days ago with no Call Outcome → outcome loop broken

### 📩 Active Sequences
**What to check:**
- Apollo Sequences → step volume per mailbox
- Mailbox health (bounce % / reply %) via `prospecting/apollo_mailbox_capacity.py`
- Contacts with Outreach Status = "In Sequence" and Replied = True (auto-pause should have fired)

**Action to take:**
- Bounce > 3% → throttle mailbox, investigate data quality
- Bounce > 6% → pause mailbox, escalate
- Reply Rate < 2% over 100+ sends → messaging issue, flag to BUILD side

**Red flags:**
- Mailbox warm-up paused mid-curve → delivery reputation damage
- Same sequence running on same contact twice → validation/repair failed
- 0 enrollments in 24h during scale mode → volume planner broken

### 🤝 Meetings Scheduled
**What to check:**
- Meetings DB → Scheduled Date = today/tomorrow
- Meeting notes from yesterday's meetings captured?
- Outcome set on held meetings?

**Action to take:**
- Night before every meeting: open `meetings/meeting_analyzer.py` output (if ANTHROPIC_API_KEY set) + account trigger pack
- After every meeting: log outcome, next steps, stage advancement within 2 hours
- No-show → log Outcome = No Show → auto-regress handled by opportunity_manager guard

**Red flags:**
- Meeting held > 48h ago, no outcome logged → Revenue Memory will be broken
- Next Steps empty after meeting → opportunity will go stale
- Meeting → Opportunity stage not advancing → opportunity_manager guard blocking (check stage lattice)

### 💰 Opportunities in Progress
**What to check:**
- Opportunities DB → Stage NOT IN (Closed Won, Closed Lost)
- Deal Value sum per stage
- Stale deals (no activity 14+ days) flagged by `opportunity_manager.py`
- Revenue Priority Tier 1 deals — who owns what

**Action to take:**
- Stale deals → call decision maker this week, not "soon"
- Proposal stage > 21 days → move to Negotiation or Closed Lost (no middle ground)
- Closed Won today → trigger `revenue_memory_builder.py --single <page_id> --execute`

**Red flags:**
- All opportunities stuck in Discovery → qualification broken
- Closed Lost > Closed Won over 30 days → ICP drift or messaging drift
- Pipeline value flat for 2 weeks → new-business engine stalled

---

## 4. Weekly Operating Rhythm — "Weekly Execution Cycle"

**Run every Sunday, 1 hour, before week starts.** Output: Monday morning direction.

### Pipeline Review
**What to review:**
- CPS distribution: % P1 / P2 / P3 — should be roughly 5% / 20% / 75%
- HOT lead count week-over-week
- Action Ready contact count
- Funnel conversion at each of 8 stages (`Conversion_Dashboard.html`)

**Decisions to make:**
- If P1 count dropped > 20% week-over-week → investigate signal decay or sync failure
- If Action Ready count < 50 → check Activation-First gate, check orchestration blocks
- If HOT → Meeting conversion < 10% → messaging or owner handoff broken

### Conversion Analysis
**What to review:**
- Task Completion % (target: ≥ 80%)
- Positive Outcome Rate = (Meeting Scheduled + Interested) / Completed Tasks (target: ≥ 15%)
- Meeting Show Rate (target: ≥ 70%)
- Reply Rate by sequence (target: ≥ 4%)

**Decisions to make:**
- Bottleneck identified in `conversion_dashboard.py` → assign fix owner, deadline ≤ 1 week
- If task completion low → reduce daily Action Engine budget (lower `--limit`)
- If reply rate low → messaging issue (BUILD side), not execution (LIVE side)

### Sequence Performance
**What to review:**
- `data/stats/prospecting/prospecting_events.jsonl` aggregated by segment
- Reply rate + bounce rate per segment × mailbox
- Adaptive reallocation log (if in `adaptive-execute` mode)

**Decisions to make:**
- Segment with reply rate > 8% → expand quota (within `ADAPTIVE_MAX_CHANGE_PER_RUN` cap)
- Segment with bounce > 5% → shrink quota, check data source
- Dead segment (0 replies in 30 days) → pause or re-ICP

### Messaging Improvement
**What to review:**
- Proof Library performance snapshots (from `feedback_reporter.py` summary.txt)
- Pain Hypothesis confidence trends
- A/B test results if any active

**Decisions to make (operator, not system):**
- Promote winning proofs via `operator_controls.py promote <proof_id>`
- Lock known-good proofs during high-stakes weeks: `operator_controls.py lock <proof_id>`
- If confidence gate blocking too many pains → check if data gap is the cause, not messaging

### ICP Quality Check
**What to review:**
- Revenue Memory `index.json` → `by_industry` + `by_role` splits
- Anti-ICP drift: are we closing the *wrong* kinds of deals?
- Medical Devices + Medical Services + Construction share of pipeline (core ICP per memory)

**Decisions to make:**
- Off-ICP deals closing → expand ICP formally, don't drift silently
- Core ICP deals losing to competitors → pricing or positioning issue
- "عميل مالي" confusion resurfacing → reinforce: target is CFO inside an importing company, NOT a financial-industry company

---

## 5. Monthly Strategic Control — "Monthly Control Layer"

**Run on the 1st of every month.** Takes 2 hours. Produces the monthly exec brief.

### Revenue vs Target
- MRR / ARR vs quarterly target
- Closed Won count, avg deal size (from `revenue_memory/index.json`)
- Pipeline value ÷ target = coverage ratio (target ≥ 3x)
- Decision: if coverage < 3x, increase top-of-funnel volume next month

### Pipeline Velocity
- Avg cycle_days (won) vs avg cycle_days (lost) from Revenue Memory
- Stage duration per stage (where do deals sit longest?)
- Decision: attack the longest stage first — usually Discovery → Proposal handoff

### Win/Loss Analysis
- `loss_reasons_top` + `win_angles_top` from Revenue Memory index
- Which industries won, which lost
- Which roles (CFO / CEO / Head of Sales / Legal) won

**Decision matrix:**
- Top win angle → double down, feature in next month's messaging
- Top loss reason → either fix it (if fixable), or disqualify earlier in funnel
- Role with best close rate → focus prospecting there

### Channel Performance
- Email vs Phone vs WhatsApp (Channel Router queues) — reply/meeting rate per channel
- Sequence ROI: enrollments → meetings → closed won per segment
- Decision: shift budget toward the highest-converting channel for each ICP

### ICP Refinement
- Is the Medical Devices / Medical Services / Construction focus producing?
- Any new patterns emerging in Revenue Memory (e.g., a sub-industry over-performing)?
- Should we expand? Narrow? Re-segment?

**Output artifact:** executive brief in `docs/reports/` — 1-page, pipeline value + velocity + top 3 decisions for next month.

---

## 6. Live vs Build Separation — "System Separation"

**The #1 way to break production is treating the LIVE engine as a playground.** This section is enforced, not advisory.

### 🟢 LIVE SYSTEM — Do NOT Break
These run the business *today*. Changes require: dry-run → staging verification → operator approval → deploy → watch next run.

| Component | Script | Why It's LIVE |
|---|---|---|
| Daily sync | `core/daily_sync.py` | If this breaks, no new data enters. Everything downstream dies. |
| Lead scoring | `scoring/lead_score.py` | Current v1.5 weights are calibrated. Do not touch until Intent/Engagement > 50% coverage. |
| Action Ready gate | `scoring/action_ready_updater.py` | 5-condition gate protects against DNC / bad-data / wrong-stage tasks. |
| Company Priority Score | `scoring/company_priority_scorer.py` | Feeds Action Engine. P3/insufficient-data fallback is load-bearing. |
| Auto-tasks | `automation/auto_tasks.py` v3.0 | CPS-driven task creation. Company-level dedup. |
| Auto-sequence | `automation/auto_sequence.py` | Mailbox round-robin + health gates. Breaking this = delivery damage. |
| Outcome tracker | `automation/outcome_tracker.py` v2.0 | DNC chain + Wrong Contact chain. Breaking = feedback loop dies. |
| GitHub Actions `daily_sync.yml` | 2-job pipeline | Scheduled 07:00 KSA. Protects 6-hour per-job limit. |

### 🟡 BUILD SYSTEM — Can Change (Inside Guardrails)
These improve over time. Changes here should NOT touch LIVE scripts.

| Component | Location | Change Cadence |
|---|---|---|
| Net-new prospecting | `scripts/prospecting/` | Weekly tuning of volume + segments |
| Messaging / proofs | `automation/message_composer.py`, `pain_hypothesis_store.py` | Weekly via `learning/feedback_applier.py` |
| Channel routing | `automation/channel_router.py` | Monthly review of track A/B/C/D distribution |
| Escalation policy | `scripts/escalation/` | Tune SLA/policy based on HOT breach rate |
| Operator overrides | `learning/operator_controls.py` | Daily as needed — that's the point |
| Claude Operating Layer skills | `.claude/skills/` | Versioned, evaluated via `.claude/workspace/evals/` |

### Change Protocol
1. Never edit a LIVE script without dry-run on same data first.
2. BUILD changes that touch LIVE interfaces (e.g., Notion schema, constants) require explicit approval.
3. Weekly learning loop (Decision #43) runs in review-gated mode: `feedback_applier.py` is `dry-run` by default. `--apply` requires fresh approval via `operator_controls.py approve`.
4. Emergency rollback: `git revert` the last commit, re-deploy, watch next run.

---

## 7. Operator Decision Rules

**When the system is ambiguous, these rules break the tie.** Printed and pinned.

### When to Call Immediately (not wait for next task batch)
- Reply Intelligence = "Meeting Request" or "Pricing Request" → call within 2 hours
- CPS ≥ 85 AND contact is CFO/CEO → call same day, bypass sequence
- Email Open Count ≥ 4 in 48h → buying committee circulation, call now
- Contact from Lead Inbox qualified < 24h ago → call before it cools

### When to Switch Channel
- No email reply after 3 touches → move to phone or WhatsApp
- Engineering Offices contact (ministry domain, no Apollo sync possible) → Channel Router Track C/D → WhatsApp
- Contractor (Muqawil) contact → phone first, always
- Bounce rate on mailbox > 3% → re-route that segment to a different mailbox

### When to Stop a Sequence
- Contact replies → auto-paused (verify it fired; if not, manually pause)
- Outreach Status → "Do Not Contact" (set by Outcome Tracker on Not Interested)
- Bounce on that contact → pull from sequence immediately
- Contact becomes a meeting → sequence continues only if company-level Opportunity is unclear

### When to Escalate (HOT path)
- H1 (severe): Deal Value ≥ $50K AND no action in 4h → escalate to founder
- H2 (high): CPS ≥ 85 AND Reply Intelligence = Interested AND SLA breach imminent → escalate to owner
- H3 (monitor): repeated HOT signals on same contact with no conversion → escalate for messaging review
- Escalation path runs via `escalation/escalation_engine.py --live` — don't create ad-hoc slacks

### When to Override the System
**Use sparingly — every override is a training signal the learning loop misses.**
- Demote a proof that's "winning" on metrics but alienating ICP → `operator_controls.py demote <proof_id>`
- Lock a proof before a high-stakes week → `operator_controls.py lock <proof_id>`
- Force-enable a pain source with below-threshold confidence if founder has specific intel → `operator_controls.py pain-enable <source_id>`
- Switch execution mode to `safe` before a holiday/low-attention period → `operator_controls.py mode safe`

---

## 8. Revenue KPIs Dashboard

**The only five numbers worth obsessing over.** Check daily in `Conversion_Dashboard.html`.

| KPI | Target | Red Line | What Good Looks Like |
|---|---|---|---|
| **Reply Rate** (per sequence) | ≥ 4% | < 2% | 6–8% = messaging/ICP aligned. Below 2% = stop sending, fix first. |
| **Meetings Booked** (per week) | 5–8 | < 3 | 8+ = healthy top of funnel. Under 3 = prospecting or response speed issue. |
| **Opportunities Created** (per month) | ≥ 10 | < 5 | Meeting → Opportunity ≥ 60% conversion. Lower means meetings aren't qualifying. |
| **Revenue** (closed won, per month) | Quarter-specific | < 50% of target | Coverage ratio (pipeline / target) ≥ 3x heading into quarter. |
| **Response Time (HOT)** | ≤ 4h | > 24h | Sub-2h on P1 is elite. > 24h = SLA breach, deal likely lost. |

### Operator-Level Metrics (secondary but important)
- **Task Completion Rate:** ≥ 80% (below = generating faster than clearing)
- **Positive Outcome Rate:** ≥ 15% (meetings + interested / completed tasks)
- **Meeting Show Rate:** ≥ 70% (below = qualification broken)
- **Mailbox Bounce Rate:** < 2% (above = data quality or warm-up issue)
- **CPS Distribution:** 5% P1 / 20% P2 / 75% P3 (drift = signal issue)

---

## 9. Operator Daily Checklist

**Morning routine — 25 minutes, in this order. Work hours 9 AM – 5 PM KSA.**

### 09:00 – 09:10 · Check Signals
- [ ] Open ⭐ اليوم Notion page
- [ ] Review 🔥 Hot Signals section (<6h old?)
- [ ] Check Reply Intelligence flags (any "Meeting Request" / "Pricing"?)
- [ ] Drain webhook inbox (`escalation/escalation_engine.py --live` if scheduled run hasn't happened)
- [ ] Note anything off-pattern for the weekly review

### 09:10 – 09:25 · Execute Tasks
- [ ] Tasks DB → Priority = Critical, Status ≠ Completed → clear first
- [ ] For each task: call/email → log Call Outcome → log Sales Outcome → close
- [ ] Any task you can't action today → update Due Date + note reason in Outcome Notes
- [ ] Do NOT leave tasks open without outcome for > 48h

### 09:25 – 09:35 · Review Pipeline
- [ ] Opportunities DB → filter Stage ≠ Closed
- [ ] Stale deals (14+ days no activity) → action or close
- [ ] Any Proposal stage deal > 21 days → push to Negotiation or Lost
- [ ] Check Meetings DB for today's scheduled meetings → open trigger pack

### 09:35 – 09:45 · Fix Blockers
- [ ] Open `monitoring/last_sync_stats.json` → sync ran in last 26h?
- [ ] Open `monitoring/last_conversion_stats.json` → any critical alerts?
- [ ] Mailbox health OK? (bounce < 2%, reply > 3%)
- [ ] If anything is broken → fix boundary first (AUTO-FIX / SAFE-AUTO-FIX / ESCALATE-ONLY)

### 09:45 – 09:50 · Log Outcomes
- [ ] Yesterday's meetings have outcomes logged?
- [ ] Yesterday's calls have Call Outcome + Sales Outcome?
- [ ] Any Closed Won from yesterday → `revenue_memory_builder.py --single <page_id> --execute`

### End of Day (17:00)
- [ ] Clear any overdue tasks or reset Due Date
- [ ] Log any off-pattern observation to weekly review notes
- [ ] Confirm tomorrow's meetings are on calendar with trigger pack prep

---

## 10. System Failure Signals — "System Warnings"

**When you see these, act immediately.** Every failure has a cause and an immediate fix.

### 🚨 No Tasks Generated (Daily count = 0)
- **Cause 1:** `daily_sync.py` failed → no new contacts entered → Action Ready contacts = 0
  **Immediate fix:** Check GitHub Actions → last run status → re-trigger if failed
- **Cause 2:** Activation-First gate too strict → contacts filtered out
  **Immediate fix:** Check `core/daily_sync.py` logs for "Skipped: no owner" or "no email" counts
- **Cause 3:** CPS all returning P3/insufficient-data → no P1/P2 to create tasks for
  **Immediate fix:** Check `scoring/company_priority_scorer.py` output → verify `CPS_MIN_COMPONENTS = 1` + sparse-data cap working (Decision #36)
- **Cause 4:** Orchestration blocking all contacts (Primary Pipeline ≠ Apollo)
  **Immediate fix:** Run `governance/pipeline_orchestrator.py --dry-run` → check blocked count

### 🚨 No Replies (Reply Rate = 0 for 48h)
- **Cause 1:** Mailbox paused (bounce rate triggered health gate)
  **Immediate fix:** Check `prospecting/apollo_mailbox_capacity.py` health state → resume if safe
- **Cause 2:** Sequence validation failed → no sends going out
  **Immediate fix:** Run `prospecting/apollo_sequence_mapper.py` validate/repair
- **Cause 3:** `analytics_tracker.py` not syncing replies back from Apollo
  **Immediate fix:** Check `enrichment/analytics_tracker.py` last run timestamp → force re-run `--days 3`
- **Cause 4:** Messaging broken (all sequences using broken template)
  **Immediate fix:** Sample 5 recent sends manually → verify body renders correctly

### 🚨 CPS Stuck (All companies P3 / insufficient data)
- **Cause 1:** Signals not landing before CPS runs (safe execution order broken, Decision #29)
  **Immediate fix:** Verify pipeline order — `analytics_tracker` → `outcome_tracker` → `meeting_tracker` → `opportunity_manager` → THEN `lead_score` + `company_priority_scorer`
- **Cause 2:** Enrichment failing → firmographic data missing → Firmographic Fit component null
  **Immediate fix:** Run `core/daily_sync.py --enrich-mode force --enrich-limit 200`
- **Cause 3:** AI Sales Actions enricher broken → AI Signal Strength component null
  **Immediate fix:** Run `enrichment/ai_sales_actions_enricher.py --execute --limit 100`

### 🚨 Sequences Not Enrolling
- **Cause 1:** No Action Ready contacts → nothing to enroll
  **Immediate fix:** Chain diagnosis: Lead Score → Action Ready → Sequence. Run `scoring/action_ready_updater.py --dry-run`
- **Cause 2:** Orchestration blocking (contact flagged as EO or Contractor)
  **Immediate fix:** Check `_seq_orchestration_blocked` logs → if mis-classified, re-run orchestrator
- **Cause 3:** Mailbox capacity exhausted (scale-execute mode)
  **Immediate fix:** Check `apollo_mailbox_capacity.py` state → if all mailboxes at cap, normal behavior; if mailbox throttled on bounce, fix data
- **Cause 4:** Sequence invalid (missing steps or broken template)
  **Immediate fix:** `apollo_sequence_mapper.py validate_sequence` + `repair_sequence`

### 🚨 Data Quality Collapse (Many archived records / orphan contacts)
- **Cause 1:** Apollo sync returning bad data (ownership broken)
  **Immediate fix:** Check `APOLLO_OWNER_MAP` in `core/constants.py` — unmapped owners log warnings
- **Cause 2:** Data Governor running in enforce mode on stale data (Freshness Guard should have caught this)
  **Immediate fix:** Verify `check_pipeline_freshness()` — if > 26h, Governor auto-downgrades to dry-run
- **Cause 3:** Lead Inbox mover creating duplicates (dedup broken)
  **Immediate fix:** Run `governance/dedup_resolver.py` → review canonical ownership recommendations

### 🚨 HOT SLA Breaches Spiking
- **Cause 1:** Escalation engine not running scheduled (`*/5 * * * *` cron not wired yet)
  **Immediate fix:** Run `escalation/escalation_engine.py --live --execute --lookback-minutes 30` manually until cron set up
- **Cause 2:** Webhook bridge failing → events not reaching escalation
  **Immediate fix:** Check `scripts/webhooks/webhook_server.py` logs for `/webhook/engagement` errors
- **Cause 3:** Operator not acting within 4h (operator issue, not system issue)
  **Immediate fix:** Reduce Action Engine daily budget so operator can keep up — lower `--limit` temporarily

### 🚨 Opportunities Stuck in Discovery
- **Cause 1:** No qualification criteria being applied → Discovery never closes
  **Immediate fix:** Each Discovery-stage deal > 14 days needs explicit advance-or-kill decision by operator
- **Cause 2:** Meeting outcomes not being logged → stage never advances
  **Immediate fix:** Enforce post-meeting outcome logging (operator habit, section 9 checklist)
- **Cause 3:** `opportunity_manager.py` stage-advance guards blocking valid transitions
  **Immediate fix:** Check `STAGE_PRIORITY` lattice — Discovery(1) → Proposal(2) should always work; investigate if blocked

---

## Appendix A — Quick Commands

```bash
# Daily health check
python scripts/monitoring/health_check.py
python scripts/monitoring/conversion_dashboard.py --days 7

# Manual task creation (dry-run first, always)
python scripts/automation/auto_tasks.py --dry-run
python scripts/automation/auto_tasks.py --limit 50

# HOT escalation live pull
python scripts/escalation/escalation_engine.py --live --lookback-minutes 30

# Revenue Memory snapshot after Closed Won
python scripts/orchestration/revenue_memory_builder.py --single <opportunity_page_id> --execute

# Operator overrides (section 7)
python scripts/learning/operator_controls.py promote <proof_id>
python scripts/learning/operator_controls.py lock <proof_id>
python scripts/learning/operator_controls.py mode safe
python scripts/learning/operator_controls.py approve --ttl 24

# Weekly learning loop (review-gated)
python scripts/learning/feedback_aggregator.py
python scripts/learning/feedback_reporter.py   # review summary.txt
python scripts/learning/feedback_applier.py --apply  # requires fresh approval
```

## Appendix B — Key File Locations

| Purpose | Location |
|---|---|
| Live dashboard | `dashboards/active/Conversion_Dashboard.html` |
| Account dashboard | `dashboards/active/Sales_Dashboard_Accounts.html` |
| Today page (Notion) | ⭐ اليوم — https://www.notion.so/33e69eddf30181548db3cbe78bfc7a71 |
| Lead Inbox (Notion) | https://www.notion.so/b9ae8e060ca64fc9a7f5d8706e229b59 |
| Pipeline stats | `scripts/monitoring/last_sync_stats.json` + `last_conversion_stats.json` |
| Operator state | `data/operator_state.json` |
| Operator overrides | `data/learning/operator_overrides.json` |
| Revenue Memory | `data/revenue_memory/index.json` |
| Scenario memory | `data/scenarios/*.json` |

---

**End of Operating System. Print. Pin. Operate.**
