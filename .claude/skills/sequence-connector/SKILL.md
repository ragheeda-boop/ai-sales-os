---
name: sequence-connector
description: >
  Connect scored leads to the correct Apollo sequence and execute enrollment.
  Uses live Notion data + SEQUENCE_MAP from auto_sequence.py. Handles role detection,
  sender assignment, and Outreach Status update. Use when: "enroll in sequence",
  "start sequence for X", "which sequence for this lead?", "run sequences",
  "add to Apollo", "sequence enrollment", or after a task is created for a lead.
when_to_use: >
  أضف للتسلسل، ابدأ التسلسل، اضف للبريد، enroll sequence, start outreach,
  add to Apollo sequence, which sequence, run sequences, sequence for [role/tier]
disable-model-invocation: true
allowed-tools: Bash(python scripts/automation/auto_sequence.py *) Read Write
---

# Sequence Connector — AI Sales OS Live Execution

## Sequence Map (Production Apollo IDs)

```python
# HOT — Aggressive sequences (24h SLA)
("HOT", "ceo"):     "69a887edb72a4a0019a5824b"   # Building Materials - CEOs - Risk & Control
("HOT", "cfo"):     "69a89267c017cd00151e06f7"   # Building Materials - CFOs - Risk & Control
("HOT", "sales"):   "69b9264ece3973001d8b6862"   # Building Materials - Sales Directors
("HOT", "legal"):   "699da3276f9437002139b817"   # Legal/Compliance
("HOT", "general"): "69a88207cccd68000da7d983"   # CEOs/Owner - Sales Focused (fallback)

# WARM — Nurture sequences (48h SLA)
("WARM", "ceo"):    "69a88207cccd68000da7d983"   # CEOs - Sales Focused
("WARM", "cfo"):    "69a88c8beeae3f00153a42b5"   # CFOs - Sales Focused (Ibrahim)
("WARM", "sales"):  "69a8960eca0c91000df4f949"   # Sales Directors (All)
("WARM", "legal"):  "69a8c0f7024732001900a315"   # Legal/Compliance
("WARM", "general"):"69a8960eca0c91000df4f949"   # Sales Directors (fallback)
```

## Sender Assignment (Round-Robin)

```
Ragheed:  ragheed@joinmuhide.com (69ae0b048808c5002115d96e)
          ragheed.a@ratlfintech.com (68a5a63d4cef7600114c08f2)

Ibrahim:  ibrahim@joinmuhide.com (69ae0b2d8808c5002115dbfd)
          ibrahim.a@muhide.com (67d029c075e828001de8e5cf)

Soha:     soha@joinmuhide.com (699db1a35b8396000d22b78d)
          soha@ratlfintech.com (68d923390628b20011d261a9)
```

Default rotation: Ragheed → Ibrahim (Soha = manual assignment only)

## Enrollment Decision Logic

```
IF Lead Tier = HOT:
  → Check Preferred Channel
  → IF Channel = Email or empty → enroll in HOT sequence by role
  → IF Channel = WhatsApp → DO NOT enroll → create Call task instead
  → IF Routing Authority = Conflict-Hold → SKIP
  → IF Primary Pipeline ≠ Apollo → SKIP (muqawil/engineering offices contacts)

IF Lead Tier = WARM:
  → Check Outreach Status
  → IF status in OUTREACH_BLOCKED → SKIP
  → ELSE → enroll in WARM sequence by role
  → Update Notion Outreach Status → "In Sequence"

IF Lead Tier = COLD → NO enrollment (monitor only)
```

## Execution Commands

```bash
# Dry run — see who would be enrolled
python scripts/automation/auto_sequence.py --dry-run

# Full enrollment (all eligible)
python scripts/automation/auto_sequence.py --limit 50

# HOT only
python scripts/automation/auto_sequence.py --tier HOT --limit 20

# Specific sender
python scripts/automation/auto_sequence.py --sender ragheed --limit 15

# Preview specific role
python scripts/automation/auto_sequence.py --dry-run --tier HOT
```

## Behavior Branch Logic (After Enrollment)

Map Apollo engagement back to Notion via analytics_tracker.py:

| Apollo Signal | Notion Update | Next Action |
|---------------|---------------|-------------|
| Email Opened (1x) | Email Opened = True | Continue sequence |
| Email Opened (2x+) | Repeated Engagement = True | Upgrade to WARM if COLD |
| Replied (positive) | Replied = True, Outreach = Replied | STOP sequence → Create Meeting task |
| Replied (negative) | Outreach = Do Not Contact | DNC chain → Action Ready = False |
| Bounced | Email Bounced = True | Remove from sequence |
| No open after 3 emails | No action (continue) | Step 5 = breakup email |

## Output Required

After enrollment, report:
- N contacts enrolled, by role and tier
- Sender assigned per contact
- Sequence ID used per contact
- Notion Outreach Status updated: "In Sequence"
- Any SKIPs with reason (Pipeline guard / Channel mismatch / Already in sequence)
