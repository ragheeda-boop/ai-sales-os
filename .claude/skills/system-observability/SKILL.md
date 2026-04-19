---
name: system-observability
description: "Monitor AI Sales OS health, track metrics, detect anomalies, manage operator state memory, and evaluate revenue signals. Use this skill when the user asks about system status, health, metrics, trends, 'how is the system doing?', 'show me stats', 'any anomalies?', 'what changed since yesterday?', or any observability question. In Operator Mode, this skill is the first call in every daily loop — it reads state, computes health, fires rules, and tracks revenue signals."
---

# System Observability — AI Sales OS v8.0 / Operating Layer v3.0

You provide comprehensive visibility into the AI Sales OS operating state, manage the operator's state memory, detect anomalies that trigger automated responses, and track revenue signals that drive business decisions.

## Role in Operator Mode

```
pipeline-orchestrator starts daily loop
    │
    └── FIRST CALL: system-observability
        │
        ├── 1. Read operator_state.json (state memory)
        ├── 2. Read all stats JSON files (pipeline metrics)
        ├── 3. Compute health score (Green/Yellow/Red)
        ├── 4. Evaluate rules R1-R20 (anomaly detection)
        ├── 5. Compute revenue signals (replies, meetings, opportunities)
        ├── 6. Calculate trend direction (improving/stable/degrading)
        │
        └── RETURN: {
              health_score: 88,
              health_status: "green",
              anomalies: [],
              rules_triggered: ["R10"],
              revenue_signals: {replies_up: true, meetings_zero_5_days: true},
              trend_direction: "stable",
              budget_recommendation: "maintain",
              operator_brief: "Day 5 healthy. Replies trending up. 0 meetings for 5 days."
            }
```

## Data Sources

### Stats JSON Files (written by pipeline scripts)

| File | Writer | Key Metrics |
|------|--------|-------------|
| `scripts/core/last_sync_stats.json` | daily_sync.py | contacts synced, companies synced, enrichment stats |
| `scripts/scoring/last_score_stats.json` | lead_score.py | scored, hot, warm, cold |
| `scripts/scoring/last_cps_stats.json` | company_priority_scorer.py | p1, p2, p3, scored, skipped |
| `scripts/automation/last_action_stats.json` | auto_tasks.py | tasks_created, skipped_open_task, p1_tasks, p2_tasks |
| `scripts/automation/last_sequence_stats.json` | auto_sequence.py | enrolled, skipped, errors |
| `scripts/automation/last_outcome_stats.json` | outcome_tracker.py | outcomes_tracked, contacts_updated |
| `scripts/enrichment/last_analytics_stats.json` | analytics_tracker.py | engagement_synced |
| `scripts/meetings/last_meeting_tracker_stats.json` | meeting_tracker.py | meetings_synced |

### Operator State Memory

| File | Purpose |
|------|---------|
| `data/operator_state.json` | Persistent state: run history, budgets, trends, revenue signals |

## Health Score Computation

```
System Health = weighted average of:
  - Pipeline Success (25%): Stats files exist AND are fresh (<26h)
  - Data Flow (25%): contacts_synced > 0 OR contacts_updated > 0
  - Scoring Health (20%): At least some contacts scored, Action Ready > 0
  - Execution Health (20%): tasks_created > 0 OR skipped_open_task > 0 (dedup = healthy)
  - Revenue Pipeline (10%): replies > 0 OR meetings > 0 OR opportunities > 0

Score → Status:
  ≥ 80 → GREEN (healthy — continue operator loop)
  50-79 → YELLOW (degraded — diagnose before executing)
  < 50 → RED (critical — hold + escalate)
```

### Health Score Calculation (Practical)

```
FUNCTION compute_health():
  score = 0
  
  # Pipeline Success (25 pts)
  IF all stats files exist AND youngest < 26h old:
    score += 25
  ELIF some stats files exist:
    score += 12
  
  # Data Flow (25 pts)
  sync = read last_sync_stats.json
  IF sync.contacts_synced > 0 OR sync.notion_updated_contacts > 0:
    score += 25
  ELIF sync exists but zero:
    score += 5  # file exists = pipeline ran
  
  # Scoring Health (20 pts)
  cps = read last_cps_stats.json
  IF cps.p1 > 0 OR cps.p2 > 0:
    score += 20
  ELIF cps.scored > 0:
    score += 10
  
  # Execution Health (20 pts)
  action = read last_action_stats.json
  IF action.tasks_created > 0:
    score += 20
  ELIF action.skipped_open_task > 0:
    score += 15  # dedup = healthy, tasks already exist
  ELIF action.skipped_p3_no_task > 0:
    score += 5   # pipeline ran, just no eligible companies
  
  # Revenue Pipeline (10 pts)
  state = read operator_state.json
  IF state.revenue_signals.meetings_this_week > 0:
    score += 10
  ELIF state.revenue_signals.replies_this_week > 0:
    score += 7
  ELIF state.trends.sequences_7day_avg > 0:
    score += 3  # outreach happening, waiting for results
  
  RETURN score
```

## Anomaly Detection Rules

### Evaluation Protocol
Called at the start of every operator loop. Evaluates rules in order: System → Layer → Revenue.

### System Rules (Infrastructure)

| # | Condition | Check | Classification |
|---|-----------|-------|---------------|
| R17 | Stats files older than 26 hours | `stat -c %Y` on each stats file | WARNING |
| R18 | Log file size > 10 MB | `ls -la scripts/*/*.log` | WARNING |
| R19 | Notion API errors in health_check | Parse health_check output | CRITICAL |
| R20 | Apollo 429 errors > 5 in last run | `grep 429 scripts/core/daily_sync.log` | WARNING |

### Layer Rules (Pipeline Health)

| # | Condition | Check | Classification |
|---|-----------|-------|---------------|
| R1 | contacts synced = 0 AND mode = incremental | last_sync_stats.json | CRITICAL |
| R2 | enrichment_failed > 50% of attempted | last_sync_stats.json | WARNING |
| R3 | hot = 0 AND warm = 0 (all COLD) | last_score_stats.json | CRITICAL |
| R4 | action_ready_count = 0 | Notion query or inferred from CPS scored vs p3 | CRITICAL |
| R5 | p1 = 0 AND p2 = 0 (all P3) | last_cps_stats.json | CRITICAL |
| R6 | tasks_created = 0 AND action_ready > 0 | last_action_stats.json | WARNING |
| R7 | tasks_created > daily_task_budget | Compare stats vs operator_state budgets | WARNING |
| R8 | enrolled = 0 AND action_ready > 0 | last_sequence_stats.json | WARNING |
| R9 | enrolled > daily_sequence_budget | Compare stats vs operator_state budgets | WARNING |

### Revenue Rules (Business Outcomes)

| # | Condition | Check | Classification |
|---|-----------|-------|---------------|
| R10 | Replies increase > 50% WoW | Compare this week vs last week in state | POSITIVE |
| R11 | Meetings booked > 0 this week | operator_state.revenue_signals | POSITIVE |
| R12 | Opportunities created > 0 | operator_state.revenue_signals | POSITIVE |
| R13 | 0 meetings for 7+ consecutive days | meetings_consecutive_zero_days | WARNING |
| R14 | 0 replies for 5+ consecutive days | replies_consecutive_zero_days | WARNING |
| R15 | Tasks + sequences high, meetings = 0 | Cross-reference stats | QUALITY |
| R16 | Replies up + meetings flat | Cross-reference trends | QUALITY |

## State Memory Management

### operator_state.json Schema
```json
{
  "version": "2.0",
  "last_updated": "ISO timestamp",
  "operating_mode": "advisory | safe_operator | manual_override",
  
  "run_history": {
    "last_run": {
      "timestamp": "ISO timestamp",
      "health_score": 0-100,
      "health_status": "green | yellow | red",
      "tasks_created": N,
      "sequences_enrolled": N,
      "contacts_synced": N,
      "anomalies": ["R1", "R5"],
      "rules_triggered": ["R10"]
    },
    "healthy_streak": N,
    "total_runs": N,
    "last_anomaly": {
      "timestamp": "ISO timestamp",
      "rule": "R2",
      "description": "human-readable",
      "resolved": true/false
    }
  },
  
  "budgets": {
    "daily_task_budget": N,
    "daily_sequence_budget": N,
    "daily_enrichment_budget": N,
    "tasks_used_today": N,
    "sequences_used_today": N,
    "enrichments_used_today": N,
    "budget_level": "starter | standard | full"
  },
  
  "trends": {
    "tasks_7day_avg": N,
    "sequences_7day_avg": N,
    "contacts_synced_7day_avg": N,
    "replies_7day_total": N,
    "meetings_7day_total": N,
    "meetings_consecutive_zero_days": N,
    "replies_consecutive_zero_days": N,
    "trend_direction": "improving | stable | degrading"
  },
  
  "revenue_signals": {
    "last_reply_date": "YYYY-MM-DD or null",
    "last_meeting_date": "YYYY-MM-DD or null",
    "last_opportunity_date": "YYYY-MM-DD or null",
    "replies_this_week": N,
    "meetings_this_week": N,
    "opportunities_this_week": N
  }
}
```

### State Update Protocol
Called at the END of every operator loop:

```
FUNCTION update_state(health_score, health_status, stats, rules_triggered):
  state = read operator_state.json (or initialize if missing)
  
  # Update run history
  state.run_history.last_run = {
    timestamp: now(),
    health_score: health_score,
    health_status: health_status,
    tasks_created: stats.action.tasks_created,
    sequences_enrolled: stats.sequence.enrolled,
    contacts_synced: stats.sync.contacts_synced,
    anomalies: [r for r in rules_triggered if r.classification in (CRITICAL, WARNING)],
    rules_triggered: rules_triggered
  }
  
  # Update streak
  IF health_status = "green" AND no anomalies:
    state.run_history.healthy_streak += 1
  ELSE:
    state.run_history.healthy_streak = 0
  
  state.run_history.total_runs += 1
  
  # Update anomaly tracker
  IF any CRITICAL or WARNING rules triggered:
    state.run_history.last_anomaly = {
      timestamp: now(),
      rule: first_critical_rule,
      description: rule_description,
      resolved: false
    }
  ELIF state.run_history.last_anomaly.resolved = false:
    state.run_history.last_anomaly.resolved = true
  
  # Update budgets (consumed today)
  state.budgets.tasks_used_today = stats.action.tasks_created
  state.budgets.sequences_used_today = stats.sequence.enrolled
  state.budgets.enrichments_used_today = stats.sync.enrichment_attempted
  
  # Apply budget ramp/reduction
  IF state.run_history.healthy_streak >= 7 AND budget_level = "standard":
    state.budgets → full tier
  ELIF state.run_history.healthy_streak >= 3 AND budget_level = "starter":
    state.budgets → standard tier
  ELIF anomalies:
    state.budgets → halve all
  
  # Update trends (rolling 7-day)
  # Use stats history from previous runs stored in state
  state.trends.trend_direction = compute_trend(state)
  
  # Update revenue signals
  IF stats has reply data:
    update reply tracking
  IF stats has meeting data:
    update meeting tracking
  
  # Update consecutive zero-day counters
  IF meetings today = 0:
    state.trends.meetings_consecutive_zero_days += 1
  ELSE:
    state.trends.meetings_consecutive_zero_days = 0
  
  write operator_state.json
```

### State Initialization (Day 0)
If `operator_state.json` does not exist, initialize with:
```json
{
  "version": "2.0",
  "last_updated": null,
  "operating_mode": "safe_operator",
  "run_history": {"last_run": null, "healthy_streak": 0, "total_runs": 0, "last_anomaly": null},
  "budgets": {"daily_task_budget": 30, "daily_sequence_budget": 25, "daily_enrichment_budget": 50, "tasks_used_today": 0, "sequences_used_today": 0, "enrichments_used_today": 0, "budget_level": "starter"},
  "trends": {"tasks_7day_avg": 0, "sequences_7day_avg": 0, "contacts_synced_7day_avg": 0, "replies_7day_total": 0, "meetings_7day_total": 0, "meetings_consecutive_zero_days": 0, "replies_consecutive_zero_days": 0, "trend_direction": "stable"},
  "revenue_signals": {"last_reply_date": null, "last_meeting_date": null, "last_opportunity_date": null, "replies_this_week": 0, "meetings_this_week": 0, "opportunities_this_week": 0}
}
```

## Revenue Signal Tracking

### What Drives Revenue Signals
```
REPLIES come from: analytics_tracker.py → Notion contacts with Replied = True
MEETINGS come from: meeting_tracker.py → Meetings DB entries
OPPORTUNITIES come from: opportunity_manager.py → Opportunities DB entries
```

### Revenue Signal Evaluation
```
FUNCTION evaluate_revenue_signals(state):
  signals = {}
  
  # Reply momentum
  IF state.revenue_signals.replies_this_week > 0:
    signals.replies_active = true
    IF replies_this_week > replies_last_week * 1.5:
      signals.replies_accelerating = true
  
  # Meeting momentum
  IF state.trends.meetings_consecutive_zero_days >= 7:
    signals.meetings_stalled = true
  IF state.revenue_signals.meetings_this_week > 0:
    signals.meetings_active = true
  
  # Opportunity momentum
  IF state.revenue_signals.opportunities_this_week > 0:
    signals.pipeline_advancing = true
  
  # Stalled funnel detection
  IF tasks_7day_avg > 10 AND sequences_7day_avg > 20 AND 
     replies_7day_total = 0 AND meetings_7day_total = 0:
    signals.stalled_funnel = true
  
  # Quality concern
  IF tasks_7day_avg > 30 AND meetings_7day_total = 0:
    signals.quality_concern = true
  
  RETURN signals
```

## Quick Health Check Command

```bash
cd scripts

echo "═══ AI Sales OS Health Snapshot ═══"
echo ""

echo "📥 INGESTION"
python -c "
import json, os
try:
    d = json.load(open('core/last_sync_stats.json'))
    created = d.get('notion_created_contacts', d.get('contacts_synced', '?'))
    updated = d.get('notion_updated_contacts', '?')
    print(f'  Created: {created}, Updated: {updated}')
    print(f'  Companies: {d.get(\"notion_created_companies\", \"?\")}/{d.get(\"notion_updated_companies\", \"?\")} (created/updated)')
    print(f'  Enrichments: {d.get(\"enrichment_success\", \"?\")}/{d.get(\"enrichment_attempted\", \"?\")} success/attempted')
except: print('  ⚠️ No sync stats found')
"

echo "📊 SCORING"
python -c "
import json
try:
    d = json.load(open('scoring/last_score_stats.json'))
    print(f'  HOT: {d.get(\"hot\", \"?\")} | WARM: {d.get(\"warm\", \"?\")} | COLD: {d.get(\"cold\", \"?\")}')
except: print('  ⚠️ No score stats found')
"

echo "🎯 DECISION (CPS)"
python -c "
import json
try:
    d = json.load(open('scoring/last_cps_stats.json'))
    print(f'  P1: {d.get(\"p1\", \"?\")} | P2: {d.get(\"p2\", \"?\")} | P3: {d.get(\"p3\", \"?\")} | Scored: {d.get(\"scored\", \"?\")}')
except: print('  ⚠️ No CPS stats found')
"

echo "⚡ EXECUTION"
python -c "
import json
try:
    d = json.load(open('automation/last_action_stats.json'))
    print(f'  Tasks created: {d.get(\"tasks_created\", \"?\")} | Skipped (dedup): {d.get(\"skipped_open_task\", \"?\")} | P3 skipped: {d.get(\"skipped_p3_no_task\", \"?\")}')
except: print('  ⚠️ No action stats found')
try:
    d = json.load(open('automation/last_sequence_stats.json'))
    print(f'  Sequences enrolled: {d.get(\"enrolled\", \"?\")} | Errors: {d.get(\"errors\", \"?\")}')
except: print('  ⚠️ No sequence stats found')
"

echo "═══════════════════════════════════"
```

## Trend Tracking

### Trend Direction Computation
```
FUNCTION compute_trend(state):
  # Compare current run to 7-day averages
  task_ratio = tasks_created / max(tasks_7day_avg, 1)
  sequence_ratio = sequences_enrolled / max(sequences_7day_avg, 1)
  
  IF task_ratio > 1.2 AND sequence_ratio > 1.2:
    RETURN "improving"
  ELIF task_ratio < 0.5 OR sequence_ratio < 0.5:
    RETURN "degrading"
  ELSE:
    RETURN "stable"
```

## Data-Maturity Awareness (v3.0)

The observability engine adapts its behavior based on how long the system has been running:

```
FUNCTION get_system_maturity(state):
  runs = state.run_history.total_runs
  
  IF runs < 7:
    RETURN {
      phase: "learning",
      burst_threshold_multiplier: null,  # use soft cap as ceiling
      anomaly_recovery_runs: 1,          # faster recovery
      ramp_up_threshold: 5,              # needs 5 healthy runs (not 3)
      trend_reliable: false              # don't trust averages yet
    }
  
  ELIF runs < 30:
    RETURN {
      phase: "calibrating",
      burst_threshold_multiplier: 2.0,   # standard burst detection
      anomaly_recovery_runs: 3,          # standard recovery
      ramp_up_threshold: 3,              # standard ramp-up
      trend_reliable: true               # averages becoming useful
    }
  
  ELSE:
    RETURN {
      phase: "mature",
      burst_threshold_multiplier: 1.5,   # tighter burst detection
      anomaly_recovery_runs: 3,          # standard recovery
      ramp_up_threshold: 3,              # standard ramp-up
      trend_reliable: true,              # averages are authoritative
      degradation_days: 2                # flag degradation earlier (not 3)
    }
```

### Maturity Impact on Rules
```
LEARNING phase:
  - R2 (enrichment failure) → WARNING but softer threshold (>70% instead of >50%)
  - R5 (all P3) → Expected for first runs with sparse data → INFO not CRITICAL
  - R13/R14 (zero meetings/replies) → Not evaluated (no baseline yet)

CALIBRATING phase:
  - All rules evaluated normally
  - Trend calculations use available data (may be < 7 days)

MATURE phase:
  - R7/R9 (over budget) → Tighter: flag at 80% of budget, not 100%
  - Trend degradation detection at 2 days instead of 3
  - Burst protection tightened to 1.5x average
```

## Executable Rule Response Chains (v3.0)

Each rule now has a defined, executable response — not just a classification:

```
R1 (0 contacts synced):
  → AUTO: Read last_sync_stats.json + daily_sync.log
  → AUTO: Check for 401/429 errors in log
  → IF 429: SAFE-AUTO-FIX → re-run with --enrich-limit 50
  → IF 401: ESCALATE-ONLY → "Apollo API key expired"
  → IF no errors: SAFE-AUTO-FIX → re-run with --hours 48
  → Log to scenario memory

R2 (enrichment >50% fail):
  → AUTO: Parse enrichment stats
  → SAFE-AUTO-FIX: Throttle to --enrich-limit 50 for next run
  → Log anomaly to operator_state.json
  → IF 2 consecutive: ESCALATE

R5 (all P3):
  → AUTO: Check system maturity
  → IF learning phase: LOG as INFO "Expected — sparse CPS data"
  → IF mature phase: ESCALATE "All companies P3 in mature system — investigate CPS config"

R6 (0 tasks, AR > 0):
  → AUTO: Read last_action_stats.json
  → IF skipped_open_task > 0: LOG "Healthy — dedup preventing duplicates"
  → IF skipped_p3_no_task > 0: LOG "All eligible companies are P3"
  → ELSE: ESCALATE "0 tasks with eligible contacts — investigate auto_tasks.py"

R17 (stale stats):
  → AUTO: Check file ages
  → AUTO: Check GitHub Actions status (if accessible)
  → LOG: "Pipeline may not have run today — stats are {age}h old"
  → IF age > 48h: ESCALATE "Pipeline appears down for 2+ days"
```

## Integration

- **ai-sales-os-entry** — loads this skill as first step in every operator loop (v3.0)
- **pipeline-orchestrator** — calls this skill FIRST in every daily loop; receives full health snapshot
- **flow-diagnostics-engine** — triggered when this skill detects CRITICAL or WARNING anomalies; receives scenario memory context (v3.0)
- **activation-controller** — receives budget recommendations based on health, trends, and system maturity (v3.0)
- **operator_state.json** — this skill owns the state file (reads at start, writes at end)
- **data/scenarios/** — reads scenario memory during anomaly evaluation for pattern matching (v3.0)
