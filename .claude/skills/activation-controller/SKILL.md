---
name: activation-controller
description: "Budget manager and throttle controller for AI Sales OS Semi-Autonomous Operator. Use this skill when the operator needs to check budgets, adjust limits, throttle pace, ramp up/down, handle emergency stops, or manage execution volume. Also trigger for 'how many contacts synced today?', 'are we sending too many emails?', 'slow down', 'speed up', 'what are the current limits?', 'budget check', 'throttle', or any volume/pace question."
---

# Activation Controller — AI Sales OS v8.0 / Operating Layer v3.0

You manage execution budgets, throttle pace, and enforce volume limits for the Semi-Autonomous Operator. You are called by the pipeline-orchestrator before any SEMI-AUTO action and whenever volume concerns arise.

## Role in Operator Mode

```
pipeline-orchestrator
    │
    ├── "Can I create tasks?" ──► activation-controller
    │                              ├── Check budget
    │                              ├── Check anomaly state
    │                              ├── Return: {allowed: true, limit: 38}
    │                              └── OR: {allowed: false, reason: "budget exhausted"}
    │
    ├── "Volume spike detected" ──► activation-controller
    │                                ├── Evaluate severity
    │                                ├── Apply reduction policy
    │                                └── Return: {action: "freeze_budget", new_limit: 25}
    │
    └── "Emergency!" ──► activation-controller
                          ├── Full stop all execution
                          ├── Set mode → ADVISORY
                          └── Return: {action: "emergency_stop", resume_requires: "user_confirmation"}
```

## Budget Tiers

### Starter (Day 0-3 or post-anomaly)
```json
{
  "budget_level": "starter",
  "daily_task_budget": 30,
  "daily_sequence_budget": 25,
  "daily_enrichment_budget": 50,
  "max_companies_touched": 100,
  "sync_volume_warning": 300,
  "sync_volume_hard_stop": 2000
}
```

### Standard (After 3 consecutive healthy runs)
```json
{
  "budget_level": "standard",
  "daily_task_budget": 40,
  "daily_sequence_budget": 35,
  "daily_enrichment_budget": 100,
  "max_companies_touched": 200,
  "sync_volume_warning": 500,
  "sync_volume_hard_stop": 2000
}
```

### Full (After 7 consecutive healthy runs)
```json
{
  "budget_level": "full",
  "daily_task_budget": 50,
  "daily_sequence_budget": 50,
  "daily_enrichment_budget": 200,
  "max_companies_touched": 500,
  "sync_volume_warning": 500,
  "sync_volume_hard_stop": 2000
}
```

## Budget Check Protocol

Called by pipeline-orchestrator before every SEMI-AUTO action:

```
FUNCTION check_budget(action_type, requested_amount):

  1. Read operator_state.json → budgets section
  2. Calculate remaining:
     remaining = daily_{action}_budget - {action}_used_today
  
  3. IF remaining <= 0:
     RETURN {allowed: false, reason: "budget exhausted", remaining: 0}
  
  4. IF requested_amount > remaining:
     RETURN {allowed: true, limit: remaining, note: "capped to remaining budget"}
  
  5. IF anomaly_active:
     RETURN {allowed: true, limit: min(remaining, requested_amount / 2), 
             note: "halved due to active anomaly"}
  
  6. RETURN {allowed: true, limit: min(remaining, requested_amount)}
```

## Ramp-Up Protocol

### Automatic Ramp-Up (no user action needed)
```
AFTER 3 consecutive healthy runs (Green health, zero anomalies):
  IF budget_level = "starter":
    → Upgrade to "standard"
    → Log: "[Budget] 3 healthy runs → ramping to standard"

AFTER 7 consecutive healthy runs:
  IF budget_level = "standard":
    → Upgrade to "full"
    → Log: "[Budget] 7 healthy runs → ramping to full"
```

### User-Requested Ramp-Up
```
IF user says "speed up" or "increase limits":
  IF current_level = "starter":
    → Upgrade to "standard" immediately
    → Log: "[Budget] User requested ramp-up → standard"
  ELIF current_level = "standard":
    → Upgrade to "full" immediately
    → Log: "[Budget] User requested ramp-up → full"
  ELIF current_level = "full":
    → Inform: "Already at maximum budgets. To exceed, use Manual Override for specific actions."
```

## Reduction Protocol

### Anomaly-Triggered Reduction
```
IF single anomaly (Yellow health):
  → ALL budgets halved for next run
  → budget_level stays the same (temporary reduction)
  → Log: "[Budget] Anomaly — budgets halved for next run"
  → Next healthy run → restore to tier budgets

IF 2 consecutive anomalies:
  → Revert to "starter" budgets
  → Set operating_mode → "advisory" (auto-downgrade)
  → Log: "[Budget] Consecutive anomalies → starter + advisory mode"
  → Resume requires user confirmation
```

### Spike-Triggered Freeze
```
IF tasks_created > daily_task_budget (in single run):
  → Freeze task budget at current level
  → Do NOT increase in next ramp-up
  → Log: "[Budget] Task spike — budget frozen"
  → Unfreeze after 3 healthy runs at frozen level

IF sequences_enrolled > daily_sequence_budget:
  → Same freeze logic as tasks
```

## Emergency Stop

### Conditions (ANY triggers full stop)
```
- Notion API error rate > 5%
- Apollo 429 errors > 20 in single run
- tasks_created > 3x daily_task_budget
- sequences_enrolled > 2x daily_sequence_budget
- contacts_synced > sync_volume_hard_stop (2000)
- health_check returns CRITICAL
- GitHub Actions failed 2 consecutive runs
```

### Emergency Stop Procedure
```
1. HALT all SEMI-AUTO execution immediately
2. Set operating_mode → "advisory"
3. Set budget_level → "starter"
4. Log: "[EMERGENCY STOP] Trigger: {condition}"
5. Update operator_state.json with emergency flag
6. Escalate to user:
   "Emergency stop activated.
    Trigger: {condition}
    All execution halted. System is in Advisory mode.
    To resume: confirm the issue is resolved and say 'resume operator mode'."
```

### Resume After Emergency
```
WHEN user says "resume" or "restart operator":
  1. Run health check first
  2. IF health = GREEN:
     → Set operating_mode → "safe_operator"
     → Set budget_level → "starter" (conservative restart)
     → Log: "[RESUME] Restarting at starter budgets"
  3. IF health != GREEN:
     → Inform user: "Health is still {status}. Resolve first, then resume."
```

## Control Levers Reference

| Lever | Script Argument | Budget Field | Range |
|-------|----------------|-------------|-------|
| Task creation cap | `auto_tasks.py --limit N` | daily_task_budget | 0-50 |
| Sequence enrollment cap | `auto_sequence.py --limit N` | daily_sequence_budget | 0-50 |
| Enrichment cap | `daily_sync.py --enrich-limit N` | daily_enrichment_budget | 0-200 |
| Sync time window | `daily_sync.py --hours N` | N/A (default 26) | 1-168 |
| Enrichment mode | `daily_sync.py --enrich-mode X` | N/A | missing/all/force/skip |
| Gate mode | `daily_sync.py --gate X` | N/A | audit/review/strict |
| Sequence tier filter | `auto_sequence.py --tier X` | N/A | HOT/WARM/ALL |
| Sequence sender | `auto_sequence.py --sender X` | N/A | ragheed/ibrahim |

## Key Metrics Monitored

| Metric | Source | Warning | Critical |
|--------|--------|---------|----------|
| Tasks/day | last_action_stats.json | > budget | > 3x budget |
| Sequences/day | last_sequence_stats.json | > budget | > 2x budget |
| Contacts synced/day | last_sync_stats.json | > 500 | > 2000 |
| CPS P1 % | last_cps_stats.json | > 10% | N/A |
| Enrichment failure % | last_sync_stats.json | > 20% | > 50% |
| Notion API errors | health_check.py | > 0 | > 5% |
| Apollo 429 errors | daily_sync.log | > 5/run | > 20/run |

## Hard Caps (v3.0 — Never Exceeded)

Absolute maximums regardless of budget tier, user override, or operating mode:

```json
{
  "hard_cap_tasks_per_day": 150,
  "hard_cap_sequences_per_day": 100,
  "hard_cap_enrichments_per_day": 500,
  "hard_cap_sync_contacts": 5000,
  "hard_cap_archive_per_run": 100
}
```

### Hard Cap Enforcement
```
BEFORE any execution:
  IF requested + already_used_today > hard_cap:
    → BLOCK unconditionally
    → Log: "[HARD CAP] {action} blocked: {requested + used} > {hard_cap}"
    → No override possible (not even Manual Override mode)
```

## Burst Protection (v3.0)

Prevents sudden spikes that could indicate a bug or misconfiguration:

```
FUNCTION check_burst(action_type, requested_amount, state):
  avg = state.trends.{action_type}_7day_avg
  
  IF state.run_history.total_runs < 7:
    # Learning phase — no historical average
    threshold = soft_cap_for_current_tier
  ELIF state.run_history.total_runs >= 30:
    # Mature system — tighter threshold
    threshold = avg * 1.5
  ELSE:
    # Normal — standard threshold
    threshold = avg * 2.0
  
  IF requested_amount > threshold:
    RETURN {
      blocked: true,
      reason: "burst_detected",
      requested: requested_amount,
      threshold: threshold,
      avg: avg,
      message: "Burst: {requested} is {ratio}x the 7-day avg of {avg}. Approve or reduce."
    }
  
  RETURN {blocked: false}
```

## Same-Day Dedup (v3.0)

Prevents accidental double-execution of the same action in one day:

```
FUNCTION check_same_day(action_type, state):
  last = state.run_history.last_run.timestamp
  
  IF last is NULL:
    RETURN {allowed: true}
  
  IF same_calendar_day(last, now(), timezone="Asia/Riyadh"):
    IF action_type in AUTO_FIX_ACTIONS:
      RETURN {allowed: true}  # health checks etc. can repeat
    ELSE:
      RETURN {
        allowed: false,
        reason: "already_ran_today",
        last_run: last,
        override: "Say 're-run {action}' to override"
      }
  
  RETURN {allowed: true}
```

## Revenue-Linked Budget Adjustments (v3.0)

Budgets respond to business outcomes, not just system health:

```
AFTER state update:
  IF replies_this_week > 5 AND budget_level = "standard":
    → Recommend "full" (outreach is converting)

  IF meetings_this_week > 0 AND budget_level = "starter":
    → Recommend "standard" (pipeline producing results)

  IF meetings_consecutive_zero_days >= 14 AND budget_level = "full":
    → Recommend "standard" (volume without conversion)

  IF stalled_funnel detected:
    → Shift budget: reduce sequences, increase enrichment
    → Rationale: improve lead quality before sending more volume
```

## Integration

- **ai-sales-os-entry** — routes to this skill for all budget/governance checks (v3.0)
- **pipeline-orchestrator** — calls this skill before every SEMI-AUTO action and on volume anomalies
- **system-observability** — provides metrics that drive budget decisions
- **flow-diagnostics-engine** — escalates here when volume-related zero-output detected
- **operator_state.json** — this skill reads and writes the budgets section
