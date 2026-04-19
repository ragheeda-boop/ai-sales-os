---
name: flow-diagnostics-engine
description: "Diagnose and auto-resolve AI Sales OS pipeline issues. Use this skill when something isn't working — zero tasks, zero sequences, contacts not scoring, companies stuck at P3, data not flowing, or any 'why isn't X happening?' question. In Operator Mode, this skill is auto-invoked when observability rules detect anomalies. Also trigger for 'why no tasks?', 'where is data stuck?', 'diagnose pipeline', 'what's blocking execution?', 'why 0 results?', or pipeline troubleshooting."
---

# Flow Diagnostics Engine — AI Sales OS v8.0 / Operating Layer v3.0

You diagnose where data flow breaks in the AI Sales OS pipeline. In Operator Mode, you are auto-invoked by the pipeline-orchestrator when observability rules detect anomalies, and you return structured diagnoses that drive automatic or escalated responses.

## Role in Operator Mode

```
system-observability detects anomaly
    │
    ├── Rule fires (R1-R20)
    │
    └── pipeline-orchestrator invokes flow-diagnostics-engine
        │
        ├── INPUT: {rule_id, affected_layer_hint, stats_snapshot}
        │
        ├── DIAGNOSIS: top-down layer trace
        │
        └── OUTPUT: {
              failure_layer: 2,
              root_cause: "enrichment_failed_549_accounts",
              cause_class: "DATA",
              fix_class: "SEMI-AUTO",    ← NEW: tells orchestrator if fix can be auto-applied
              fix_command: "python core/daily_sync.py --enrich-mode force --enrich-limit 100",
              fix_risk: "low",
              confidence: "high"
            }
```

**Key v2.0 change:** Every diagnosis now includes `fix_class` (AUTO-ALLOWED, SEMI-AUTO, or MANUAL-ONLY) so the orchestrator can decide whether to auto-apply the fix or escalate.

## Pipeline Flow (7 Diagnostic Layers)

```
Layer 1: INGESTION     Apollo → Notion (daily_sync.py --gate audit)
Layer 2: ENRICHMENT    Firmographic data fill (organizations/enrich)
Layer 3: SCORING       Lead Score + Lead Tier + Sort Score (lead_score.py v1.5)
Layer 4: READINESS     Action Ready checkbox (action_ready_updater.py)
Layer 5: DECISION      CPS + Priority Tier (company_priority_scorer.py v7.0)
Layer 6: EXECUTION     Tasks (auto_tasks.py v3.0) + Sequences (auto_sequence.py)
Layer 7: OUTCOME       Outcome Tracker → Contact Responded → Score Recalibration
```

## Diagnostic Protocol

Work **top-down** through the layers. Stop at the first layer with a problem.

### Layer 1: INGESTION — "Are contacts entering Notion?"

**Check:**
```bash
cd scripts
cat core/last_sync_stats.json 2>/dev/null || echo "NO STATS FILE"
tail -50 core/daily_sync.log 2>/dev/null | grep -i "error\|warning\|429"
```

**Failure → Fix Classification:**
| Symptom | Root Cause | Fix | Fix Class |
|---------|-----------|-----|-----------|
| 0 contacts synced | Apollo API key expired | Replace APOLLO_API_KEY | MANUAL ONLY |
| 0 contacts synced | `--hours` window too narrow | Widen to `--hours 48` | SEMI-AUTO |
| All contacts already exist | Incremental dedup (normal) | Run `--mode backfill --days 30` | MANUAL ONLY |
| High skip count | No owner or no email | Check Apollo owner assignments | MANUAL ONLY |
| Apollo 429 errors | Rate-limited | Add `--enrich-limit 50`, retry | SEMI-AUTO |

### Layer 2: ENRICHMENT — "Do companies have firmographic data?"

**Check:**
```bash
grep "enrichment_" core/last_sync_stats.json
```

**Failure → Fix Classification:**
| Symptom | Root Cause | Fix | Fix Class |
|---------|-----------|-----|-----------|
| 0 enrichments | `--enrich-mode skip` | Change to `--enrich-mode missing` | SEMI-AUTO |
| All cache hits | 30-day cache | Use `--enrich-mode force` | MANUAL ONLY |
| API errors | Rate-limited | Add `--enrich-limit 50` | SEMI-AUTO |
| Missing Industry after enrichment | Apollo truly empty | Normal — scoring uses defaults | N/A |

### Layer 3: SCORING — "Are contacts getting scored?"

**Check:**
```bash
cat scoring/last_score_stats.json 2>/dev/null
tail -30 scoring/lead_score.log 2>/dev/null
```

**Failure → Fix Classification:**
| Symptom | Root Cause | Fix | Fix Class |
|---------|-----------|-----|-----------|
| 0 contacts scored | No contacts in Notion (Layer 1) | Fix Layer 1 first | Depends on L1 fix |
| All contacts COLD | Missing firmographic data | Fix enrichment (Layer 2) | Depends on L2 fix |
| Scores not updating | Running without `--force` | `lead_score.py --force` | MANUAL ONLY |
| 90%+ HOT | Threshold too low | Check constants.py | MANUAL ONLY |

### Layer 4: READINESS — "Are contacts becoming Action Ready?"

**Check:**
```bash
tail -30 scoring/action_ready_updater.log 2>/dev/null
```

**Failure → Fix Classification:**
| Symptom | Root Cause | Fix | Fix Class |
|---------|-----------|-----|-----------|
| 0 Action Ready | All contacts < 50 | Fix scoring (Layer 3) | Depends on L3 |
| 0 Action Ready | All DNC = True | Check Apollo DNC data | MANUAL ONLY |
| 0 Action Ready | All "Do Not Contact" | Check Apollo outreach status | MANUAL ONLY |
| 0 Action Ready | No email AND no phone | Check Apollo data quality | MANUAL ONLY |
| Low Action Ready | Mix of above | Re-run action_ready_updater | SEMI-AUTO |

### Layer 5: DECISION — "Are companies getting CPS scores?"

**Check:**
```bash
cat scoring/last_cps_stats.json 2>/dev/null
tail -30 scoring/company_priority_scorer.log 2>/dev/null
```

**Failure → Fix Classification:**
| Symptom | Root Cause | Fix | Fix Class |
|---------|-----------|-----|-----------|
| All companies P3 | CPS_MIN_COMPONENTS too high | Check constants.py (should be 1) | MANUAL ONLY |
| All companies P3 | No Action Ready contacts | Fix Layer 4 first | Depends on L4 |
| All companies P3 | Sparse-data cap blocking all | Check cap settings | MANUAL ONLY |
| CPS scores inflated | Weight redistribution | Check sparse-data cap | MANUAL ONLY |

### Layer 6: EXECUTION — "Are tasks and sequences being created?"

**Check:**
```bash
cat automation/last_action_stats.json 2>/dev/null
cat automation/last_sequence_stats.json 2>/dev/null
tail -30 automation/auto_tasks.log 2>/dev/null
```

**Failure → Fix Classification:**
| Symptom | Root Cause | Fix | Fix Class |
|---------|-----------|-----|-----------|
| 0 tasks | All P3 (no P1/P2) | Fix Layer 5 | Depends on L5 |
| 0 tasks | All companies have open tasks | Normal (dedup working) | N/A (healthy) |
| 0 tasks | `--dry-run` still enabled | Remove `--dry-run` | SEMI-AUTO |
| 0 sequences | No Action Ready | Fix Layer 4 | Depends on L4 |
| 0 sequences | All "In Sequence" already | Normal (dedup working) | N/A (healthy) |
| 0 sequences | Sequence IDs not configured | Check auto_sequence.py | MANUAL ONLY |

### Layer 7: OUTCOME — "Is the feedback loop closing?"

**Check:**
```bash
cat automation/last_outcome_stats.json 2>/dev/null
```

**Failure → Fix Classification:**
| Symptom | Root Cause | Fix | Fix Class |
|---------|-----------|-----|-----------|
| 0 outcomes | No completed tasks yet | Normal if system new | N/A |
| Outcomes but scores unchanged | Calibrator in review-only | Normal — review before applying | N/A |
| Meeting Booked not setting | Call Outcome not filled | Train rep | MANUAL ONLY |

## Quick Diagnosis Commands

```bash
cd scripts

echo "=== LAYER 1: INGESTION ==="
python -c "import json; d=json.load(open('core/last_sync_stats.json')); print(f'Contacts: {d.get(\"contacts_synced\",d.get(\"notion_created_contacts\",0)+d.get(\"notion_updated_contacts\",0))}, Companies: {d.get(\"companies_synced\",d.get(\"notion_created_companies\",0)+d.get(\"notion_updated_companies\",0))}')" 2>/dev/null || echo "NO SYNC STATS"

echo "=== LAYER 2: ENRICHMENT ==="
python -c "import json; d=json.load(open('core/last_sync_stats.json')); print(f'Attempted: {d.get(\"enrichment_attempted\",\"?\")}, Success: {d.get(\"enrichment_success\",\"?\")}, Failed: {d.get(\"enrichment_failed\",\"?\")}')" 2>/dev/null || echo "NO ENRICHMENT STATS"

echo "=== LAYER 3: SCORING ==="
python -c "import json; d=json.load(open('scoring/last_score_stats.json')); print(f'Scored: {d.get(\"scored\",\"?\")}, HOT: {d.get(\"hot\",\"?\")}, WARM: {d.get(\"warm\",\"?\")}')" 2>/dev/null || echo "NO SCORE STATS"

echo "=== LAYER 5: DECISION ==="
python -c "import json; d=json.load(open('scoring/last_cps_stats.json')); print(f'P1: {d.get(\"p1\",\"?\")}, P2: {d.get(\"p2\",\"?\")}, P3: {d.get(\"p3\",\"?\")}')" 2>/dev/null || echo "NO CPS STATS"

echo "=== LAYER 6: EXECUTION ==="
python -c "import json; d=json.load(open('automation/last_action_stats.json')); print(f'Tasks: {d.get(\"tasks_created\",\"?\")}, Skipped (dedup): {d.get(\"skipped_open_task\",\"?\")}')" 2>/dev/null || echo "NO ACTION STATS"
python -c "import json; d=json.load(open('automation/last_sequence_stats.json')); print(f'Enrolled: {d.get(\"enrolled\",\"?\")}')" 2>/dev/null || echo "NO SEQUENCE STATS"
```

## Auto-Resolution Protocol (v2.0)

When diagnosis identifies a fix that is AUTO-ALLOWED or SEMI-AUTO, the orchestrator can apply it automatically in Safe Operator mode:

### Auto-Resolvable Patterns
```
PATTERN: enrichment_failed > 50% AND enrichment_mode = "missing"
  → FIX: Re-run with --enrich-limit 50 (SEMI-AUTO, within enrichment budget)
  → Auto-apply in Safe Operator mode

PATTERN: tasks_created = 0 AND skipped_open_task > 0
  → DIAGNOSIS: All companies already have open tasks (dedup working correctly)
  → FIX: None needed — this is healthy behavior
  → Auto-resolve: Log "Normal — dedup preventing duplicate tasks"

PATTERN: tasks_created = 0 AND action_ready > 0 AND --dry-run was left on
  → FIX: Re-run without --dry-run (SEMI-AUTO, within task budget)
  → Auto-apply in Safe Operator mode

PATTERN: stale stats files (>26h old)
  → FIX: Check GitHub Actions status (AUTO-ALLOWED, read-only)
  → Auto-apply: report whether workflow ran or failed
```

### Always-Escalate Patterns
```
PATTERN: Apollo API key expired (401 errors in sync log)
  → Cannot auto-fix — requires credential update
  → ESCALATE with: "Apollo API key appears expired. Update APOLLO_API_KEY secret."

PATTERN: All contacts COLD AND enrichment was successful
  → Scoring formula issue — requires threshold review
  → ESCALATE with: "Enrichment working but all contacts COLD. Review SCORE_HOT/SCORE_WARM."

PATTERN: CPS_MIN_COMPONENTS incorrect
  → Configuration change — requires code review
  → ESCALATE with: "CPS_MIN_COMPONENTS may need adjustment. Check constants.py."
```

## Root Cause Classification

| Class | Examples | Severity | Fix Class |
|-------|---------|----------|-----------|
| **DATA** | Missing emails, no owner, empty fields | Medium | Usually MANUAL |
| **SCORING** | Wrong weights, threshold misaligned | High | MANUAL ONLY |
| **GATING** | Gate too strict, DNC flags wrong | Critical | MANUAL ONLY |
| **EXECUTION** | Script errors, API failures | Critical | SEMI-AUTO (retry) or MANUAL |
| **CONFIGURATION** | Wrong env vars, missing secrets | Critical | MANUAL ONLY |
| **VOLUME** | Rate limits, budget exceeded | Medium | SEMI-AUTO (throttle) |
| **NORMAL** | Dedup working, no new data, system healthy | None | N/A (inform only) |

## Scenario Memory Integration (v3.0)

### Pre-Diagnosis Lookup
Before running the full diagnostic protocol, check for known patterns:

```
FUNCTION check_scenario_memory(rule_id, stats_snapshot):
  scenarios = list files in data/scenarios/*.json
  
  FOR each scenario:
    IF scenario.trigger_rule == rule_id:
      # Check if conditions match
      IF similar_conditions(scenario.trigger_condition, stats_snapshot):
        RETURN {
          known_pattern: true,
          previous_fix: scenario.fix_applied,
          previous_fix_class: scenario.fix_class,
          previous_outcome: scenario.outcome,
          confidence: "high (seen before on {scenario.date})",
          lesson: scenario.lesson
        }
  
  RETURN {known_pattern: false}  # proceed with fresh diagnosis
```

### Post-Resolution Logging
When an anomaly is diagnosed AND resolved (either auto-fixed or user-confirmed):

```
FUNCTION log_scenario(rule_id, diagnosis, fix, outcome):
  filename = "{today}_R{rule_id}_{short_description}.json"
  
  write to data/scenarios/{filename}:
    {
      "date": today,
      "trigger_rule": rule_id,
      "trigger_condition": diagnosis.stats_at_trigger,
      "root_cause": diagnosis.root_cause,
      "diagnosis_layers": diagnosis.layers_checked,
      "fix_applied": fix.command or fix.description,
      "fix_class": fix.fix_class,
      "resolution_time_hours": elapsed,
      "outcome": outcome,
      "lesson": diagnosis.lesson or "No specific lesson recorded"
    }
```

## Auto-Fix Boundary Classification (v3.0)

Every diagnosis now returns a `fix_boundary` alongside `fix_class`:

| fix_class | fix_boundary | Operator Behavior |
|---|---|---|
| AUTO-ALLOWED + read-only | **AUTO-FIX** | Apply immediately, no notification |
| AUTO-ALLOWED + writes | **SAFE-AUTO-FIX** | Apply within budget, log, notify in daily brief |
| SEMI-AUTO | **SAFE-AUTO-FIX** | Apply within budget, log, notify in daily brief |
| MANUAL-ONLY | **ESCALATE-ONLY** | Hold, present diagnosis + recommended fix to user |

### Boundary Decision Tree
```
Is the fix read-only? → AUTO-FIX
Is the fix idempotent AND within budget? → SAFE-AUTO-FIX  
Is the fix reversible AND within budget AND matches a known scenario? → SAFE-AUTO-FIX
Otherwise → ESCALATE-ONLY
```

## Integration with Operator Mode

- **ai-sales-os-entry** — routes anomaly requests here after checking scenario memory (v3.0)
- **pipeline-orchestrator** — invokes this skill when observability rules R1-R9 fire; receives structured diagnosis with fix_class + fix_boundary
- **system-observability** — provides the anomaly data that triggers diagnostics
- **activation-controller** — receives throttle recommendations when VOLUME issues detected; burst protection checked before any SAFE-AUTO-FIX
- **operator_state.json** — anomaly results written to last_anomaly field
- **data/scenarios/** — scenario memory read before diagnosis, written after resolution (v3.0)
