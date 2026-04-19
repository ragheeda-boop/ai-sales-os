---
name: decision-engine-live
description: >
  Real-time decision engine: reads live Notion/Apollo data and outputs exact next action
  per contact/company. Implements full IF/THEN routing: score + channel + engagement →
  WhatsApp / Call / Email sequence / Opportunity. Use when: "what should I do with X",
  "next action for Y", "decision for company Z", "prioritize today", "routing decision",
  "should I call or email?", "what's the play?"
when_to_use: >
  ما الخطوة التالية، ما الأولوية، قرار للشركة، ما الإجراء، يجب أن أتصل أم أرسل إيميل،
  next action, what should I do, prioritize, routing, call or email, what's the play,
  decision for [company/contact], today's focus, who to contact
allowed-tools: Bash(python scripts/scoring/company_priority_scorer.py *) Bash(python scripts/monitoring/morning_brief.py *) Read
effort: high
---

# Decision Engine — AI Sales OS Real Logic

## THE COMPLETE DECISION TREE

### GATE 0 — Pipeline Guard (runs first, always)
```
IF Primary Pipeline ≠ "Apollo" (muqawil/engineering offices contacts):
  → STOP. Route to specialist pipeline.
  → Output: "This contact belongs to [Pipeline]. Use muqawil/EO workflow."

IF Routing Authority = "Conflict-Hold":
  → STOP. Human review required.
  → Output: "Conflict detected. Manual review before any action."

IF Execution Mode = "Paused" OR "Manual-Only":
  → STOP. No automated actions.
```

### GATE 1 — Action Ready Check
```
IF Action Ready = False:
  → Diagnose why. Check all 5 gates:
    1. Lead Score < 50?        → "Score below threshold. Need better signal."
    2. Do Not Call = True?     → "DNC flag set. No outreach until cleared."
    3. Outreach Status blocked? → "Status: [X]. Blocked until status changes."
    4. Stage = Customer/Churned/Archived? → "Terminal stage. No new outreach."
    5. No email AND no phone?  → "No contact method. Enrich first."
  → Output: specific gate failure + fix recommendation
```

### GATE 2 — Priority Tier Routing
```
IF Priority Tier = P1 (CPS ≥ 75):
  → GOTO: P1 EXECUTION BLOCK

IF Priority Tier = P2 (CPS 50-74):
  → GOTO: P2 EXECUTION BLOCK

IF Priority Tier = P3 (CPS < 50):
  → MONITOR ONLY. No action created.
  → Output: "P3 company. Watch for signal upgrade."
```

---

## P1 EXECUTION BLOCK (CRITICAL — 24h SLA)

```
STEP 1: Check phone availability
  IF has_phone = True AND Do Not Call = False:
    → PRIMARY ACTION: WhatsApp message first, then call
    → WhatsApp script: Use AI Call Hook from Apollo AI Sales Actions
    → Call timing: 9-11 AM or 2-4 PM KSA (Ragheed's hours)
    → Task type: "Urgent Call"
    → Task owner: CPS Action Owner → Primary Company Owner fallback
    → SLA: Today (due in 24h from now)

STEP 2: Check email availability
  IF has_email = True AND NOT in_sequence:
    → SECONDARY ACTION: Strategic Email (HOT sequence)
    → Select sequence by role:
      CEO → "69a887edb72a4a0019a5824b"
      CFO → "69a89267c017cd00151e06f7"
      Sales → "69b9264ece3973001d8b6862"
    → Pain segment: use email-copywriter-live skill
    → Subject: from MUHIDE_Sequences_Top20 — match industry to template

STEP 3: Log decision
  → Output: P1 decision brief (see output format below)
```

---

## P2 EXECUTION BLOCK (HIGH — 48h SLA)

```
STEP 1: Check engagement history
  IF Replied = True OR Contact Responded = True:
    → WARM follow-up: reference previous conversation
    → Create task: "Follow-up" — mention what they said/opened
    → CTA: book a specific meeting, not generic "chat"

  IF Email Opened (count ≥ 2) AND Replied = False:
    → INTENT SIGNAL: multiple opens = reading carefully
    → Action: Call attempt (they're interested but not ready to reply)
    → Task type: "Scheduled Call"
    → Sequence: "69a8960eca0c91000df4f949" (All Sales Directors)

  IF No prior engagement:
    → Start WARM nurture sequence
    → Enroll via auto_sequence.py --tier WARM
    → No task created (sequence handles it)

STEP 2: Log decision
  → Output: P2 decision brief
```

---

## OPPORTUNITY CREATION TRIGGER

```
IF ANY of these are true:
  - Contact Responded = True AND Stage = Engaged
  - Meeting Booked = True
  - Replied with positive signal (Interested / Follow-up Needed outcome)
  - CPS ≥ 75 AND Last Contacted within 7 days AND Replied = True

THEN:
  → Create Opportunity in Notion
  → Stage = Discovery
  → Deal Value: estimate from company revenue range
    - < 100 employees: SAR 50,000-120,000
    - 100-500 employees: SAR 120,000-300,000
    - 500+ employees: SAR 300,000-500,000+
  → Expected Close: 60-90 days from today
  → Flag: Decision Maker Identified (if CEO/CFO confirmed)
  → Update Company Stage → "Opportunity"
  → Assign: Opportunity Owner = Task Owner
```

---

## CHANNEL SELECTION RULES

```python
# Exact logic (mirrors pipeline_orchestrator.py)

def select_channel(contact: dict) -> str:
    has_phone = bool(contact.get("phone"))
    has_email = bool(contact.get("email"))
    pref_channel = contact.get("Preferred Channel", "")
    pipeline = contact.get("Primary Pipeline", "Apollo")
    tier = contact.get("Lead Tier", "COLD")

    # Override: pipeline-specific channel
    if pipeline == "Muqawil":
        return "WhatsApp"  # contractor contacts: WhatsApp first
    if pipeline == "Engineering Offices":
        return "WhatsApp"  # ministry offices: WhatsApp first

    # P1 with phone → WhatsApp + Call
    if tier == "HOT" and has_phone and pref_channel != "Email Only":
        return "WhatsApp + Call"

    # P2 with email → Email sequence
    if tier == "WARM" and has_email:
        return "Email Sequence"

    # Email only contact
    if has_email and not has_phone:
        return "Email Sequence"

    # No contact method
    return "ENRICH FIRST"
```

---

## MUHIDE VALUE PROPOSITION MAP (Use in Email Hook Selection)

| Industry | Primary Pain | MUHIDE Hook | Metric |
|----------|-------------|-------------|--------|
| Construction / Building Materials | DSO 180+ days, delivery disputes | OTP/GPS delivery proof → court-ready receivables | DSO 180→60 days |
| Real Estate | Off-plan buyer obligations, tenant A/R | Milestone authentication → bankable receivables | SAR [X]M receivables financed |
| Food / Distribution | Spoilage disputes, retailer A/R | GPS delivery + OTP = dispute eliminated in 24h | 38% fewer chargebacks |
| Steel / Industrial | Thin margins, construction exposure | Delivery evidence = faster payment = margin preserved | 12-18 day DSO reduction |
| Insurance / Financial Services | Claims documentation, ECL provisions | Authenticated service proof → IFRS 9 ECL reduction | Direct P&L improvement |
| Logistics / Transport | Delivery dispute IS the core problem | MUHIDE = proof of delivery system | Core product fit |
| HR / Staffing | Service completion disputes | Milestone proof of deployment | Faster payment on SLAs |

---

## DECISION OUTPUT FORMAT (Standard)

For every decision, output this exact structure:

```
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
DECISION: [Company Name]
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Priority:    P[1/2/3] | CPS: [score]
Best Contact: [Name] | [Title] | Score: [X]
Channel:     [WhatsApp + Call / Email Sequence / Enrich First]
Action:      [URGENT CALL / STRATEGIC EMAIL / FOLLOW-UP / MONITOR]
SLA:         [Today 24h / Tomorrow 48h / This week]
Owner:       [Ragheed / Ibrahim / Soha]

PAIN SEGMENT: [Collection / ECL / Documentation / Financing]
AI CALL HOOK: "[Exact hook from Apollo AI Sales Actions]"
EMAIL SUBJECT: "[Subject line from matching MUHIDE template]"
SEQUENCE ID: "[Apollo sequence ID if email]"

SCRIPT FOR CRM TASK DESCRIPTION:
[Auto-generated task description for auto_tasks.py format]
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
```
