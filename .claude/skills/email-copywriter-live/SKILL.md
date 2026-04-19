---
name: email-copywriter-live
description: >
  Generate production-ready B2B sales emails for MUHIDE using live Notion data.
  Adapts messaging to 4 pain segments (Collection, ECL, Documentation, Financing)
  and 5 personas (CEO, CFO, Sales Director, Operations, Procurement).
  Use when: "write email to X", "draft outreach for Y company", "email for CFO at Z",
  "sequence email", "cold email", "follow-up draft", "what do I say to this lead?"
when_to_use: >
  اكتب إيميل، رسالة تعريفية، متابعة للعميل، إيميل تعارف، اكتب للمدير المالي،
  write email, draft outreach, email for CEO/CFO, follow-up email, cold email,
  sequence email, what should I say to [name/company]
allowed-tools: Bash(python scripts/monitoring/morning_brief.py *) Read
---

# Email Copywriter — MUHIDE Live Production

You generate emails that are paste-ready into Apollo sequences. Every email must
reference real company pain — not generic messaging.

## Step 1 — Pull Live Context (Always First)

Before writing, extract the lead's Notion data:

```!
cd "/path/to/AI Sales OS/scripts" && python monitoring/morning_brief.py --output file 2>/dev/null | head -50
```

Or ask the user for: Company Name, Role/Title, Industry, Lead Score, Last Activity, Any known pain.

## Step 2 — Identify the Pain Segment

Map the company to ONE of 4 segments based on industry + signals:

| Segment | Industries | Signals | Urgency |
|---------|------------|---------|---------|
| **COLLECTION** | Construction, Building Materials, Industrial B2B | DSO > 90 days, persistent losses, court mentions | CRITICAL |
| **ECL/IFRS-9** | Listed companies, Banking-adjacent, Finance | ECL provisions growing, CFO pain, auditor pressure | HIGH |
| **DOCUMENTATION** | Food distribution, Logistics, Poultry, Chemicals | Delivery disputes, thin margins, B2B supply chain | MEDIUM |
| **FINANCING** | Real estate, Steel, Wholesale trade | High receivables portfolio, credit facilities needed | MEDIUM |

## Step 3 — Select Persona Framework

| Persona | Core Pain | Hook | CTA |
|---------|-----------|------|-----|
| **CEO/Owner** | Survival, revenue leakage, market control | Competitor angle or court risk | 15-min call |
| **CFO** | ECL provisions, DSO, IFRS 9, cash flow | SAR numbers, payback period | ROI briefing |
| **Sales Director** | Contract disputes, win rate, cycle length | Faster cash confirmation | Demo of delivery proof |
| **Operations** | Delivery disputes, spoilage, GPS proof | Process efficiency | Case study |
| **Procurement** | Supplier payment terms, documentation gaps | Compliance + speed | Audit offer |

## Step 4 — Write the Email

### COLLECTION Segment Emails

**CEO Hook:** "Every week of collection delay = ECL charge + court cost. MUHIDE stops the clock."
**CFO Hook:** "DSO from [X] to [Y] days — documented in 4 months for a similar company."
**Subject patterns:**
- Your [Industry] A/R — Closing Disputes Before They Reach Court
- [X] Days DSO → [Y] Days — A [Industry] Sector Case
- Before the Next Court Filing: A 15-Minute Conversation

### ECL/IFRS-9 Segment Emails

**CFO Hook:** "IFRS 9 ECL provisions are a direct P&L drain. MUHIDE's authentication layer reduces them."
**Subject patterns:**
- Your ECL Provisions — One Documentation Layer Could Change the Number
- IFRS 9 and [Company]: The Receivables Gap Your Auditors Will Ask About
- Reducing ECL Provisions in [Industry] — A CFO Conversation

### DOCUMENTATION Segment Emails

**CFO/Ops Hook:** "Every unproven delivery is a potential dispute. We make every delivery court-ready."
**Subject patterns:**
- [X] Delivery Disputes a Month — Closed in 24 Hours
- GPS + OTP Delivery Proof for [Industry] — The [Competitor] Case
- Making Every [Delivery Type] Legally Enforceable

### FINANCING Segment Emails

**CFO/Treasury Hook:** "Your SAR [X]B receivables portfolio can be bankable collateral. MUHIDE makes it so."
**Subject patterns:**
- SAR [X]M in Receivables — Are They Financeable?
- Turning [Industry] Receivables into Working Capital
- Your A/R as Collateral: The Bank Accepts MUHIDE-Authenticated Receivables

## Step 5 — Email Structure (MANDATORY)

```
Subject: [Specific, numbered or question format — never generic]

Dear [First Name],

[OPENING: 1 sentence referencing something real about their company or industry situation]

[PAIN: Name the exact problem without softening it — 1-2 sentences]

[VALUE: One clear outcome in SAR or % terms — link to MUHIDE's mechanism]

[PROOF: Industry reference or specific metric — never fabricated]

[CTA: Single ask, frictionless — 15 min call, reply yes/no, or specific offer]

Best regards,
Ragheed Almadani | VP Sales & BD, MUHIDE
ragheed.a@ratlfintech.com
```

**Length:** 120-180 words for cold email. Max 100 words for follow-up #2+.
**Never use:** "revolutionary", "game-changing", "world-class", "just checking in"
**Always include:** Sender name + title + email (paste from Apollo account)

## Step 6 — Multi-Email Output Format

When building a sequence, generate:
- Email 1 (Day 0): Open the conversation
- Email 2 (Day 3): New angle / value proof
- Email 3 (Day 7): Direct or breakup

For each email provide:
1. Subject line (+ 1 A/B variant)
2. Email body (full, paste-ready)
3. Trigger rule: "Send if [previous email opened/not opened]"
4. Apollo sequence step: Step N, Day N, Channel: Email

## Integration with auto_sequence.py

After writing, map the output to this SEQUENCE_MAP in auto_sequence.py:

```python
# HOT leads
("HOT", "ceo"):   "69a887edb72a4a0019a5824b"  # Risk & Control
("HOT", "cfo"):   "69a89267c017cd00151e06f7"  # CFO Risk & Control
("HOT", "sales"): "69b9264ece3973001d8b6862"  # Sales Directors
("HOT", "legal"): "699da3276f9437002139b817"  # Legal/Compliance

# WARM leads
("WARM", "ceo"):   "69a88207cccd68000da7d983"  # CEOs Sales Focused
("WARM", "cfo"):   "69a88c8beeae3f00153a42b5"  # CFOs Sales Focused
("WARM", "sales"): "69a8960eca0c91000df4f949"  # Sales Directors All
("WARM", "legal"): "69a8c0f7024732001900a315"  # Legal/Compliance
```

Always output: SEQUENCE_ID + SENDER + TIER for the auto_sequence.py enrollment.
