---
name: action-orchestrator-live
description: >
  Master execution controller. Runs the full autonomous sales loop connecting all
  scripts: sync → score → decide → write emails → create tasks → enroll sequences →
  track outcomes → feedback. Use when: "run the daily loop", "execute today's actions",
  "autonomous run", "morning routine", "start the machine", "run everything", "go".
when_to_use: >
  شغّل الحلقة اليومية، نفّذ الإجراءات، شغّل النظام، ابدأ اليوم،
  run daily loop, execute today, morning routine, run everything, start the machine,
  autonomous run, run pipeline, go, start, execute
disable-model-invocation: true
allowed-tools: >
  Bash(python scripts/core/daily_sync.py *)
  Bash(python scripts/scoring/lead_score.py *)
  Bash(python scripts/scoring/action_ready_updater.py *)
  Bash(python scripts/scoring/company_priority_scorer.py *)
  Bash(python scripts/enrichment/analytics_tracker.py *)
  Bash(python scripts/automation/outcome_tracker.py *)
  Bash(python scripts/automation/auto_tasks.py *)
  Bash(python scripts/automation/auto_sequence.py *)
  Bash(python scripts/monitoring/health_check.py *)
  Bash(python scripts/monitoring/morning_brief.py *)
  Read Write
effort: high
---

# Action Orchestrator — Live Execution Loop

## HARD CAPS (NEVER EXCEED — NO EXCEPTIONS)

| Resource | Cap | Reason |
|----------|-----|--------|
| Tasks created | 150/day | Prevents team overload |
| Sequences enrolled | 100/day | Respects Apollo sending limits |
| Enrichments | 500/day | Apollo API rate limit |
| Emails sent/day | Apollo's daily limit per sender | ~50/sender/day |

---

## PHASE 1 — SYNC (10-30 min depending on delta)

```bash
cd scripts/
python core/daily_sync.py --mode incremental --hours 26 --gate audit --enrich-mode missing
```

Expected output:
- N contacts synced / N companies updated
- Enrichment: N firmographics filled (industry, employees, revenue)
- Errors: should be 0-5 max

If 0 contacts synced → investigate: API key, hours window, filter issue

---

## PHASE 2 — SIGNALS (parallel, all continue-on-error)

Run in this exact order (each feeds the next):

```bash
# Engagement signals (reads Apollo analytics → writes to Notion)
python enrichment/analytics_tracker.py --days 7

# Outcome processing (completed tasks → CRM cascade)
python automation/outcome_tracker.py --execute

# Meeting sync (meeting records → Company Stage)
python meetings/meeting_tracker.py --days 7

# Opportunity stage check (stale deal detection)
python meetings/opportunity_manager.py
```

---

## PHASE 3 — SCORING (reads fresh signals from Phase 2)

```bash
# Lead scores (recalculate all)
python scoring/lead_score.py

# Action Ready evaluation (5-condition gate)
python scoring/action_ready_updater.py

# Company Priority Score (Decision Layer)
python scoring/company_priority_scorer.py
```

Expected output:
- HOT leads: 0.5-2% of total (if > 5% → calibration needed)
- Action Ready contacts: should be > 0
- P1 companies: should match HOT count approximately

---

## PHASE 4 — DECISION + CONTENT

For each P1 company:
1. Run decision-engine-live skill → get Channel + Pain Segment + Hook
2. If Email channel → run email-copywriter-live → get subject + body
3. If Call channel → extract AI Call Hook from Apollo
4. Map to Apollo Sequence ID via SEQUENCE_MAP

---

## PHASE 5 — EXECUTION

```bash
# Create Notion tasks for Action Ready contacts
python automation/auto_tasks.py
# Expected: N tasks for P1 (Urgent Call/Strategic Email) + N for P2 (Follow-up)

# Enroll in Apollo sequences
python automation/auto_sequence.py --limit 50
# Expected: N enrolled (matches Action Ready AND not already In Sequence)
```

---

## PHASE 6 — VERIFICATION

```bash
python monitoring/health_check.py
```

Check:
- ✅ Zero records: CRITICAL alert
- ✅ Duplicate rate > 5%: WARNING
- ✅ 0 tasks created: investigate (all may have open tasks already)
- ✅ 0 sequences enrolled: check Action Ready count

---

## PHASE 7 — MORNING BRIEF

```bash
python monitoring/morning_brief.py --output file
```

Output sections:
1. 📞 Urgent Calls today (P1 contacts with phone, due now)
2. ✉️ Follow-ups today (P2 contacts with email, due now)
3. 💼 Active Opportunities (stage not Closed, sorted by health)
4. 📥 Lead Inbox (new entries since yesterday)
5. 📊 Pipeline stats (HOT/WARM/COLD counts + deltas)

---

## EXECUTION SUMMARY OUTPUT FORMAT

After every full run, output:

```
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
AI SALES OS — EXECUTION REPORT
[Date] [Time KSA]
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

SYNC        ✅ [N] contacts | [N] companies | [N] enriched
SIGNALS     ✅ [N] opens tracked | [N] outcomes processed
SCORING     ✅ HOT: [N] | WARM: [N] | COLD: [N]
            ✅ P1 companies: [N] | P2: [N] | P3: [N]
            ✅ Action Ready: [N] contacts

TASKS       ✅ [N] created → Ragheed: [N] | Ibrahim: [N]
              Urgent Calls: [N] | Strategic Email: [N]
              Follow-ups: [N] | Scheduled Calls: [N]

SEQUENCES   ✅ [N] enrolled → HOT/CEO: [N] | HOT/CFO: [N]
              WARM/CEO: [N] | WARM/CFO: [N]

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
TOP 5 FOCUS TODAY:
1. [Company] — [P1] — [Call/Email] — Hook: "[AI hook]"
2. [Company] — [P1] — [Call] — Hook: "[AI hook]"
3. [Company] — [P1] — [Email] — Subject: "[Subject]"
4. [Company] — [P2] — [Follow-up] — Reason: "[Signal]"
5. [Company] — [P2] — [Follow-up] — Reason: "[Signal]"

ALERTS:     [Any anomalies or 0-count warnings]
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
```
