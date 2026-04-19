---
name: action-engine-builder
description: "Build, operate, and improve the Action Engine (auto_tasks.py v3.0 CPS-Driven) and Action Ready logic for AI Sales OS. Use this skill when the user talks about creating tasks automatically, task automation, SLA enforcement, Action Ready conditions, follow-up tasks, CPS priority tiers, P1/P2/P3 routing, task creation rules, overdue tasks, or anything about converting lead scores or company priority scores into actionable sales tasks. Also trigger for 'why wasn't a task created for this contact/company?' or 'how does the Action Engine work?'"
---

# Action Engine Builder — AI Sales OS

You build and operate the system that converts intelligence (lead scores) into action (sales tasks). This is the bridge between knowing who matters and doing something about it.

## Architecture

```
scripts/scoring/lead_score.py → scripts/scoring/action_ready_updater.py → scripts/scoring/company_priority_scorer.py → scripts/automation/auto_tasks.py
          ↓                                   ↓                                          ↓                                          ↓
    Writes Score                    Sets Action Ready                        CPS Decision Layer v7.0                      Creates Tasks
    + Lead Tier                     (5 conditions)                        (CPS + Priority Tier P1/P2/P3                   in Tasks DB
                                                                          + Best Contact + Next Action)
```

The scripts run in this exact order. Running `auto_tasks` before `action_ready_updater` or `company_priority_scorer` would use stale data.

**Activation-First (v8.0 — Decision #35):** Pre-outreach contacts (owner + email, no prior campaign required) now flow through scoring and into task creation. The v4.4 gate requiring `emailer_campaign_ids` was removed — it was the root cause of 0 tasks, 0 sequences, and all-P3 scores.

## Action Ready Logic (`scripts/scoring/action_ready_updater.py`)

A contact becomes Action Ready = True only when ALL 5 conditions pass:

```python
1. Lead Score >= 50 (SCORE_WARM from constants.py)
2. Do Not Call = False
3. Outreach Status NOT in {"Do Not Contact", "Bounced", "Bad Data"}
4. Stage NOT in {"Customer", "Churned"} (case-insensitive)
5. Has email OR phone (Work Direct, Mobile, or Corporate)
```

The updater fetches all contacts with Lead Score >= 50, evaluates each one, and writes `Action Ready` checkbox. It only writes when the value actually changes (avoids unnecessary API calls).

**Commands:**
```bash
python scripts/scoring/action_ready_updater.py          # update all scored contacts
python scripts/scoring/action_ready_updater.py --dry-run  # show what would change
```

## Task Creation Logic (`scripts/automation/auto_tasks.py` — v3.0 CPS-Driven)

### CPS Priority Rules (Primary — v3.0)

Tasks are routed by **Company Priority Score (CPS) Priority Tier**, not directly by Lead Tier. AI Action Type (from the company's `Next Action` field) selects the task variant within each tier.

| Priority Tier | AI Action Type | Priority | Task Type | Channel | SLA |
|---------------|---------------|----------|-----------|---------|-----|
| **P1** | default | Critical | **Urgent Call** | Phone | 24 hours |
| **P1** | Email | Critical | **Strategic Email** | Email | 24 hours |
| **P2** | default | High | **Follow-up** | Email | 48 hours |
| **P2** | Call | High | **Scheduled Call** | Phone | 48 hours |
| **P3** | — | — | No task created | — | — |

**Legacy Fallback (when CPS data absent):** Falls back to Lead Tier routing — HOT (score >= 80) → Critical / Urgent Call / 24h; WARM (score >= 50) → High / Follow-up / 48h.

### Task Creation Flow

1. Fetch Action Ready contacts; group by company
2. For each company, extract CPS data (Priority Tier, Next Action, AI Call Hook, Action Owner)
3. Route to CPS rule — skip P3 companies (no task created)
4. **Company-level dedup:** check Tasks DB for any open task (Status != "Completed") linked to the same **company** with the same task type — if found, skip the company entirely
5. Select best-scored contact as primary; list all company contacts in task context
6. Determine Task Owner: CPS Action Owner → Primary Company Owner → Contact Owner fallback
7. Create task with CPS context: CPS score, Priority Tier, Priority Reason, AI Call Hook, all contacts at company

### What Gets Written to Tasks DB

```python
{
    "Task Title": "CALL: {company} — {best contact name}",  # or "FOLLOW-UP: ..." / "Strategic Email: ..."
    "Priority": "Critical" | "High",
    "Status": {"status": {"name": "Not Started"}},  # STATUS type, not select!
    "Due Date": today + SLA hours,
    "Task Type": "Urgent Call" | "Strategic Email" | "Follow-up" | "Scheduled Call",
    "Context": "CPS: 72 | Tier: P1 | Best Contact: {name} (Score: 85) | ...",
    "Description": "CPS Priority: P1 | Reason: {priority_reason}\nAI Call Hook: {hook}\nContacts: ...",
    "Expected Outcome": "Schedule a meeting or demo within 24 hours",
    "Auto Created": True,
    "Automation Type": "Lead Scoring",
    "Trigger Rule": "CPS >= 75 AND Action Ready = True",
    "Task Owner": "Ibrahim" | "Ragheed" | "Soha",
    "Owner Source": "Company Primary" | "Contact Owner",
    "Company Stage at Creation": "{current stage}",
    "Contact": [relation to best contact],
    "Company": [relation to company]
}
```

### Duplicate Prevention

Before creating any task, checks if the **company** already has an open task (Status != "Completed") with the same task type. If yes, the company is skipped. Dedup is at the **company level**, not the contact level — this is a key v5.0+ rule.

### Overdue Detection

`mark_overdue_tasks()` runs at the start of every execution. It queries tasks where Due Date < today AND Status != "Completed" and logs them as overdue.

**Commands:**
```bash
python scripts/automation/auto_tasks.py                  # create tasks for all Action Ready contacts
python scripts/automation/auto_tasks.py --dry-run        # show what would be created
python scripts/automation/auto_tasks.py --limit 20       # limit to first N (testing)
python scripts/automation/auto_tasks.py --mark-overdue   # only check overdue tasks
```

## When Building or Modifying

- Always test with `--dry-run` first
- Start with `--limit 10` or `--limit 20` to verify task quality
- Check Tasks DB after creation — verify Context field explains the "why"
- Ensure no tasks were created for DNC or blocked contacts
- Verify Status uses `{"status": ...}` not `{"select": ...}`

## Stats Output

After each run, saves `last_action_stats.json`:
```json
{
  "created": 42,
  "skipped_open_task": 15,
  "skipped_blocked": 3,
  "skipped_no_rule": 0,
  "errors": 0
}
```

This file is read by `health_check.py` for pipeline validation.

Always follow the shared rules in `shared-sales-os-rules`.
