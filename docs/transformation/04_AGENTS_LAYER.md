# 04 — طبقة الوكلاء (7 Agents)

> تحويل الـ execution من scripts خطية إلى **agents متخصصة** لكل منها purpose واضح، input/output محدد، وحدود صارمة.

---

## 1. فلسفة الـ Agents

### لماذا Agents؟
**Scripts** = أوامر منفذة.
**Agents** = وحدات ذكية لها:
- purpose واضح (goal statement).
- inputs محددة.
- logic قابلة للتعديل دون كسر الباقي.
- outputs قابلة للتتبع.
- triggers واضحة (متى تعمل).
- scripts تُستخدم داخلياً.
- boundaries (ما لا تفعله).

### قاعدة الـ Agents
> **كل Agent يعمل على نوع واحد من القرار. لا يتداخل مع ملكية Agent آخر.**

### الوكلاء السبعة
1. **Open-to-Action Agent** (OTA) — يحوّل opens/clicks إلى actions.
2. **Revenue Execution Agent** (RevExec) — ينشئ ويوجّه المهام.
3. **Channel Command Agent** (CCA) — يختار القناة.
4. **Messaging Agent** (MA) — يُنتج الرسائل.
5. **Conversion Agent** (CA) — يحوّل meetings إلى opportunities.
6. **Escalation Agent** (EA) — يعالج HOT signals and stale deals.
7. **Revenue Memory Agent** (RMA) — يتعلم من الـ closed deals.

---

## 2. Agent 1 — Open-to-Action Agent (OTA)

### الهوية
**Purpose:** تحويل كل إشارة نية (open, multi-open, click) إلى action مناسبة خلال SLA.

### Inputs
- `Email Open Count` (Notion Contacts DB)
- `Email Opened` boolean
- `Last Opened At` timestamp
- `Click Signal` + `Click Target`
- `Internal Forward Detected`
- `Replied` boolean (negative input — إذا replied، skip)

### Logic
```
FOR each contact with signal update in last 24h:
   1. Compute Open Intent Score (0-100)
   2. Assign Open Intent Tier (L0-L4)
   3. Apply Recency Multiplier
   4. Apply Unique Openers Multiplier
   5. Check Click Bonus (+40)
   6. Write to Notion (9 fields)
   7. IF Tier >= L2:
        Trigger Revenue Execution Agent (with context)
   8. IF Tier == L4 OR Click:
        Trigger Escalation Agent (immediate alert)
```

### Triggers
1. **Webhook Event** (preferred): `email_open`, `email_click` → run on single contact.
2. **Batch** (fallback): every 15 min cron on all contacts with `Last Edited > 15 min ago`.
3. **Forced**: manual `--execute --contact-id X`.

### Outputs
- Notion Contacts fields updated (9 fields).
- Call to RevExec Agent (context-rich).
- Call to Escalation Agent (if L4 or click).
- Log entry in `scripts/agents/open_to_action/last_run.jsonl`.

### Scripts Used
- **Primary:** `scripts/scoring/open_intent_scorer.py` (NEW).
- **Support:** `scripts/enrichment/analytics_tracker.py` (feeder).
- **Output:** calls `revenue_execution_agent.create_task()`.

### Integration Points
- Reads from: Notion Contacts + webhook inbox.
- Writes to: Notion Contacts (9 fields) + agent stats.
- Calls: RevExec Agent + Escalation Agent.

### Boundaries
- ❌ لا يُنشئ tasks مباشرة — يُمرّر context لـ RevExec.
- ❌ لا يُعدل Lead Score — يُعدل Open Intent فقط.
- ❌ لا يُرسل رسائل — يُفوّض لـ Messaging Agent.
- ✅ يكتب فقط في الـ 9 حقول المخصصة له.

### Success Metric
`% of L3+ signals with Open Intent Tier computed within 5 min of webhook event`
Target: > 95%.

---

## 3. Agent 2 — Revenue Execution Agent (RevExec)

### الهوية
**Purpose:** إنشاء المهام الصحيحة للأشخاص الصحيحين في الوقت الصحيح مع السياق الصحيح.

### Inputs
- Context من OTA Agent (signal strength + open intent tier).
- Context من Decision Fusion (CPS + priority tier).
- Context من Reply Intelligence (reply intent).
- Ownership data (primary company owner + availability).

### Logic
```
FOR each action trigger received:
   1. Determine task_type:
      - Click signal → Critical Call (1h SLA)
      - L4 signal → Critical Call (2h SLA)
      - L3 signal → HOT Call (4h SLA)
      - Reply=Meeting → Calendar Task (30min SLA)
      - Reply=Pricing → Pricing Response (2h SLA)
      - CPS P1 → Urgent Call (24h SLA)
      - CPS P2 → Follow-up (48h SLA)
      - Fallback → WARM Follow-up (48h SLA)
   
   2. Determine owner:
      - Primary Company Owner if available AND quota not exceeded
      - Round-robin HOT queue if L3+ and primary unavailable
      - Skip (raise alert) if all owners overloaded
   
   3. Select Script Variant:
      - Map (Trigger, Persona) → SV-{TRIGGER}-{PERSONA}-XX
      - Load from data/script_variants/
   
   4. Create Notion Task with:
      - Trigger Signal + Trigger Source
      - Expected Outcome
      - Script Variant ID + inline preview
      - Company context (CPS, Priority Reason, AI Call Hook)
      - Phone/WhatsApp/Email (primary channel)
      - SLA + Due Date (KSA time corrected)
   
   5. Check dedup (company + task_type + same-day)
   
   6. IF created: dispatch alert to owner's channel (Slack/Telegram)
```

### Triggers
1. Called by OTA Agent (per signal).
2. Called by Reply Intelligence (per reply classification).
3. Called by Escalation Agent (per stale deal).
4. Batch: `daily_sync` end → all companies CPS-based.

### Outputs
- Task created in Notion Tasks DB.
- Alert dispatched.
- Log in `scripts/agents/revenue_execution/last_run.jsonl`.
- Stats in `last_revenue_execution_stats.json`.

### Scripts Used
- **Primary:** `scripts/automation/auto_tasks.py v4.0` (rebuilt).
- **Support:**
  - `scripts/execution/decision_fusion.py` (NEW) — لتجميع القرار.
  - `scripts/execution/script_variant_selector.py` (NEW).
  - `scripts/execution/owner_availability.py` (NEW) — round-robin + quota check.

### Integration Points
- Reads from: Notion Contacts + Companies + CPS + Open Intent.
- Writes to: Notion Tasks DB + alerts channel.
- Called by: OTA Agent, Reply Intelligence, Escalation Agent.
- Calls: Channel Command Agent + Messaging Agent.

### Boundaries
- ❌ لا يُرسل إيميلات/رسائل مباشرة — يُفوّض لـ Messaging Agent.
- ❌ لا يُعدل contact scores.
- ❌ لا يتجاوز quotas (hard cap 150 tasks/day).
- ✅ يُنشئ tasks فقط. يُنسّق مع آخرين.

### Success Metric
`% of tasks created with full context (script variant + channel + SLA + phone)`
Target: 100%.

---

## 4. Agent 3 — Channel Command Agent (CCA)

### الهوية
**Purpose:** اختيار القناة المثلى (Email / Call / WhatsApp / LinkedIn) لكل action.

### Inputs
- Open Intent Tier (من OTA).
- Contact profile (has_phone, has_whatsapp, linkedin_url).
- Persona (CFO/CEO/Ops/Legal/IT/Procurement).
- Time-of-day (KSA).
- Contact history (last contacted via X).

### Logic
```
channel_matrix = {
   (L0, any):      "email",
   (L1, any):      "email",
   (L2, has_wa):   "whatsapp",
   (L2, no_wa):    "email",
   (L3, has_wa):   "whatsapp",
   (L3, phone_only): "call",
   (L4, any):      "call",
   (click, any):   "call",
}

persona_override = {
   "CFO":    prefer_whatsapp_over_call_at_L3,
   "CEO":    prefer_linkedin_for_L2,
   "LEGAL":  prefer_email_always,
   "OPS":    prefer_whatsapp_at_L2+,
}

time_filter = {
   "call":     9 AM - 5 PM KSA only,
   "whatsapp": 9 AM - 8 PM KSA,
   "email":    any time,
   "linkedin": 11 AM - 3 PM KSA,
}

FOR each action:
   1. Apply channel_matrix
   2. Apply persona_override
   3. Apply time_filter (if outside window → defer or downgrade)
   4. Apply fallback (if primary channel missing contact data)
   5. Write Recommended Next Channel to Notion
   6. Return channel + fallback to RevExec Agent
```

### Triggers
- Called by RevExec Agent for every new task.
- Batch: يعمل على كل Action Ready contacts لتحديث `Recommended Next Channel`.

### Outputs
- `Recommended Next Channel` (Notion Contacts).
- Return value: (primary_channel, fallback_channel, reason).

### Scripts Used
- **Primary:** `scripts/automation/channel_router.py v2.0` (rebuilt from EO-only to universal).
- **Support:** `scripts/agents/channel_command/channel_matrix.py` (NEW config module).

### Integration Points
- Reads from: Notion Contacts + persona classifier + current time.
- Writes to: Notion Contacts (1 field).
- Called by: RevExec Agent + Escalation Agent.

### Boundaries
- ❌ لا يُرسل رسائل — يُقرر القناة فقط.
- ❌ لا يتجاوز quiet hours (لا WA بعد 8 PM، لا call خارج 9-5).
- ✅ يُقرر channel + fallback فقط.

### Success Metric
`% of tasks where chosen channel matches channel that actually got a response`
Target: > 60% (أي الـ CCA يختار الصح 60%+).

---

## 5. Agent 4 — Messaging Agent (MA)

### الهوية
**Purpose:** إنتاج الرسالة المناسبة (نص الإيميل / WhatsApp / SMS) لكل (persona, trigger, channel).

### Inputs
- Persona (CFO/CEO/Ops/Legal/IT/Procurement).
- Trigger (SILENT/MULTIOPEN/URGENT/CLICK/CALENDAR/PRICING/ACCOUNT).
- Channel (email/whatsapp/linkedin/call).
- Language (ar/en — default ar للسعودية).
- Contact context (name, title, company, pain hypothesis).
- Proof library (case studies, testimonials).
- Script variants (learned from history).

### Logic
```
FOR each message request:
   1. Identify persona:
      - Seniority + Title keywords → persona class
   
   2. Load script variant:
      - SV-{TRIGGER}-{PERSONA}-BEST (highest performance_score)
      - Fallback to SV-{TRIGGER}-GENERIC-01
   
   3. Personalize:
      - Replace {first_name}, {company}, {title}, {pain_source}
      - Apply tone (professional_direct for CFO, warm for CEO)
   
   4. Trim to max_words:
      - Email: 60-80 words
      - WhatsApp: 30-50 words
      - LinkedIn: 80 words
   
   5. Add CTA:
      - Never "book 30-min meeting" in first touch
      - Use soft CTA ("تحب أرسل لك نظرة سريعة؟")
      - Always single question, single action
   
   6. Return message object:
      {
        "subject": "...",
        "body": "...",
        "cta": "...",
        "variant_id": "SV-URGENT-CFO-03",
        "persona": "CFO",
        "language": "ar",
        "word_count": 58
      }
```

### Triggers
- Called by RevExec Agent for every task that needs a message.
- Called manually by operator for custom outreach.

### Outputs
- Message object (dict).
- Logged in `scripts/agents/messaging/composition_log.jsonl`.

### Scripts Used
- **Primary:** `scripts/agents/messaging/message_composer.py` (rebuilt from automation/message_composer).
- **Support:**
  - `scripts/learning/composition_ledger.py` (existing — tracks performance).
  - `scripts/agents/messaging/persona_classifier.py` (NEW).
  - `data/script_variants/` (variant library).
  - `scripts/automation/pain_hypothesis_store.py` (existing — MUHIDE pain sources).

### Integration Points
- Reads from: Notion Contacts/Companies + script_variants/ + pain hypothesis.
- Writes to: composition_log + Apollo sequence (via auto_sequence).
- Called by: RevExec Agent + Escalation Agent + auto_sequence.

### Boundaries
- ❌ لا يُرسل الرسالة — يُنتج النص فقط.
- ❌ لا يتجاوز max_words الخاص بالقناة.
- ❌ لا يستخدم jargon corporate (المحظور: "synergy", "leverage", "solutions").
- ❌ لا يطلب اجتماع في الرسالة الأولى.
- ✅ يُنتج نص قصير + CTA واحد + مُشخصن.

### Success Metric
- Reply rate per variant.
- `% of variants that achieved >5% reply rate within 100 sends`.

---

## 6. Agent 5 — Conversion Agent (CA)

### الهوية
**Purpose:** تحويل الاجتماعات إلى فرص، والفرص إلى صفقات مغلقة.

### Inputs
- Meetings DB (new meetings).
- Contacts with `Meeting Booked = True`.
- Opportunity stage changes.
- Meeting outcomes.

### Logic
```
FOR each new meeting detected:
   1. Verify linked Company + Contact.
   2. Propagate Company Stage → "Meeting" (with conflict guards).
   3. Set Meeting Owner from Primary Company Owner.
   4. Schedule follow-up task (T+24h):
      "Send meeting recap to {contact_name}"
   
FOR each meeting with Outcome != "No Show":
   1. IF no Opportunity exists for Company:
      Create Opportunity (stage=Discovery, owner=meeting_owner)
      Link stakeholders, committee size
   2. ELSE:
      Update existing Opportunity:
      - Add meeting to linked list
      - Advance stage if meeting outcome indicates progression
   
FOR each Opportunity:
   1. IF Stage=Discovery > 14 days AND no meeting since → stale → Escalation Agent
   2. IF Stage=Negotiation > 21 days → Next Action review → operator alert
   3. IF Closed Won → trigger Revenue Memory Agent
```

### Triggers
- Batch: داخل Job 1 بعد `meeting_tracker` + `opportunity_manager`.
- Event-driven: على Meeting created في Notion.
- Manual: `--recalculate-opportunity` لـ reset.

### Outputs
- Opportunity records updated.
- Stage transitions.
- Follow-up tasks created.
- Stale deal alerts.

### Scripts Used
- **Primary:** merging `meetings/meeting_tracker.py` + `meetings/opportunity_manager.py` into Conversion Agent interface.
- **Support:** `meetings/meeting_analyzer.py` (AI summary).

### Integration Points
- Reads from: Meetings DB + Opportunities DB + Contacts.
- Writes to: Opportunities DB + Tasks (follow-ups) + Company Stage.
- Calls: Escalation Agent (for stale) + Revenue Memory Agent (for closed).

### Boundaries
- ❌ لا يُنشئ meetings — يتتبعها فقط.
- ❌ لا يُرسل calendar invites — RevExec does.
- ❌ لا يتجاوز Stage guards (terminal stages, regression).
- ✅ يربط meetings بـ opportunities + يدير lifecycle.

### Success Metric
- `% of meetings → Opportunity within 24h`: Target > 95%.
- `% of opportunities with fresh next-action within 7 days`: Target > 80%.

---

## 7. Agent 6 — Escalation Agent (EA)

### الهوية
**Purpose:** التعامل مع (1) HOT signals تحتاج رد خلال SLA، (2) deals معطلة، (3) leads فقدت الزخم.

### Inputs
- Webhook events (meeting_requested, buying_signal).
- Open Intent L4 signals.
- Click on hot-intent targets (pricing, demo, quote).
- Stale opportunity alerts.
- SLA breaches on tasks.

### Logic
```
FOR each escalation trigger:
   
   Type H1 — Explicit Buying Signal (meeting_requested, pricing_request):
      1. Create Critical Task (30 min SLA)
      2. Alert operator via Slack + SMS
      3. Assign to AVAILABLE owner (not just primary)
      4. Block auto_sequence for this contact (prevent competition)
   
   Type H2 — Implicit Hot Signal (click on pricing, L4 tier):
      1. Create Critical Task (1h SLA)
      2. Alert operator via Slack
      3. Suggest channel: WhatsApp (less intrusive than sudden call)
   
   Type H3 — Stale Deal:
      1. Check stage + last activity
      2. Suggest revival play:
         - Discovery stale > 14d → "value prop resend"
         - Proposal stale > 10d → "obstacle discovery"
         - Negotiation stale > 21d → "executive escalation"
      3. Create task with script variant
   
   Type H4 — SLA Breach:
      1. Notice task overdue > 50% SLA
      2. Alert task owner (reminder)
      3. If > 100% SLA + no action → reassign to backup
```

### Triggers
- Webhook events (via `escalation_live.py`).
- Scheduled: every 15 min check on L4 signals.
- Scheduled: daily check on stale opportunities.
- Scheduled: hourly check on SLA breaches.

### Outputs
- Critical tasks with <1h SLA.
- Operator alerts (Slack/SMS/Telegram).
- Reassignment events.
- Stats in `last_escalation_stats.json`.

### Scripts Used
- **Primary:** wraps existing `scripts/escalation/escalation_engine.py --live`.
- **Merged inside:** hot_lead_detector, escalation_policy, escalation_router, escalation_queue, escalation_stats.
- **Webhook bridge:** `escalation/escalation_live.py`.

### Integration Points
- Reads from: webhook inbox + Notion Contacts + Opportunities + Tasks.
- Writes to: Tasks + alerts + Notion `Escalation Status` field (NEW).
- Calls: RevExec Agent (for task creation) + Messaging Agent (for rescue templates).

### Boundaries
- ❌ لا يعمل بدون approval في `safe` mode إلا على H1.
- ❌ لا يُنشئ أكثر من 1 escalation per contact per 4h.
- ❌ لا يُصعّد خارج ساعات العمل (pushes to next morning 9 AM KSA).
- ✅ يتصرف بسرعة على signals واضحة فقط.

### Success Metric
- `% of H1 signals actioned within 30 min`: Target > 80%.
- `% of H2 signals actioned within 2 hours`: Target > 70%.
- `% of H3 stale deals revived within 7 days`: Target > 40%.

---

## 8. Agent 7 — Revenue Memory Agent (RMA)

### الهوية
**Purpose:** التعلم من كل deal مغلق (Won أو Lost) وتغذية الـ learning loop.

### Inputs
- Closed Won/Lost opportunities.
- Meeting history per opportunity.
- Contact journey per won deal.
- Messaging variants used in winning flow.
- Stakeholder dynamics (who was involved, who decided).

### Logic
```
FOR each newly closed opportunity (Won/Lost):
   
   1. Snapshot the deal:
      - Company fingerprint (size, industry, country, fit_score)
      - Primary contact profile (persona, seniority)
      - Stakeholders involved (committee size)
      - Journey: first_touch → ... → meeting → ... → close
      - Messaging used: which SVs were sent, which got replies
      - Duration (cycle_days)
      - Financial (deal_value, ARR)
      - Close reason (win_angle OR loss_reason)
   
   2. Write to data/revenue_memory/{opp_id}.json
   
   3. Update aggregated index:
      - by_industry
      - by_role
      - win_angles_top (for Won)
      - loss_reasons_top (for Lost)
   
   4. Feed learning loop:
      - Increment performance_score for winning SVs
      - Decrement for losing SVs
      - Update pain_confidence for winning pain_sources
      - Suggest ICP calibration adjustments
   
   5. Generate post-mortem brief (optional --with-brief):
      - "We won X because Y. Replicate by Z."
      - "We lost X because Y. Avoid by Z."
```

### Triggers
- Event: Opportunity Stage → Closed Won / Closed Lost.
- Batch: weekly rebuild of index.
- Manual: `--single <opp_id>` for refresh.

### Outputs
- `data/revenue_memory/{opp_id}.json` (per deal).
- `data/revenue_memory/index.json` (aggregated).
- Feedback writes to `proof_library.performance` + `pain_confidence`.
- Weekly post-mortem brief.

### Scripts Used
- **Primary:** `scripts/orchestration/revenue_memory_builder.py` (existing, wrapped).
- **Support:** `scripts/learning/feedback_aggregator.py` + `feedback_applier.py`.

### Integration Points
- Reads from: Opportunities + Meetings + Tasks + Contacts + composition_log.
- Writes to: `data/revenue_memory/` + `proof_library.performance` + `pain_confidence`.
- Feeds: Messaging Agent (variant weights) + scoring calibrator.

### Boundaries
- ❌ لا يكتب في Notion (read-only consumer).
- ❌ لا يُطبّق learning آلياً — يقترح فقط (feedback_applier gated by operator).
- ❌ لا يعدّل deals المغلقة retroactively.
- ✅ يخزّن + يجمّع + يقترح تحسينات.

### Success Metric
- 100% of closed deals captured in revenue memory within 24h.
- Weekly learning brief delivered to operator.

---

## 9. Agent Interaction Map

### رسم التفاعل بين الـ Agents

```
                  ┌──────────────┐
                  │ WEBHOOK EVENT│
                  │ (Apollo)     │
                  └──────┬───────┘
                         │
                         ▼
┌─────────────────────────────────────────────┐
│   Open-to-Action Agent (OTA)                │
│   Scores signals → updates 9 Notion fields  │
└────┬──────────────────────┬─────────────────┘
     │                      │
     │ L2/L3 signal         │ L4 / Click
     ▼                      ▼
┌───────────────┐    ┌─────────────────┐
│ Rev Execution │    │ Escalation      │
│ Agent (RevEx) │    │ Agent (EA)      │
└──┬────────────┘    └────┬────────────┘
   │                      │
   │                      │ (critical path)
   ▼                      ▼
┌──────────────────────────────────┐
│  Channel Command Agent (CCA)     │
│  Picks channel (call/WA/email/LI)│
└──┬───────────────────────────────┘
   │
   ▼
┌───────────────────────────────────┐
│  Messaging Agent (MA)             │
│  Produces message per persona+    │
│  channel+trigger                  │
└──┬────────────────────────────────┘
   │
   ▼
   Task created in Notion
   Action dispatched (email/call/WA)
   │
   ▼ (human acts)
┌──────────────────────────────────┐
│  Conversion Agent (CA)           │
│  Meeting → Opportunity → Close   │
└──┬───────────────────────────────┘
   │
   ▼ (deal closed)
┌──────────────────────────────────┐
│  Revenue Memory Agent (RMA)      │
│  Snapshot + feed learning loop   │
└──┬───────────────────────────────┘
   │
   ▼ (feedback)
back to Messaging Agent + Scoring
```

---

## 10. Agent Orchestration Rules

### OR1 — لا Agent يعمل دون trigger
لا batch عمياء. كل تشغيل له سبب (webhook / schedule / explicit call).

### OR2 — Agents تكتب في حقول محددة لها فقط
| Agent | Notion DB | Owned Fields |
|-------|-----------|--------------|
| OTA | Contacts | Open Intent Tier/Score, Last Opened At, Click fields, Silent Interest, Multi-Open Triggered, Recommended Next Channel |
| RevExec | Tasks | كل حقول التاسك بما فيها Trigger Signal/Source, Script Variant |
| CCA | Contacts | Recommended Next Channel (مُشترك مع OTA — آخر كاتب يفوز مع timestamp) |
| MA | (no direct Notion writes) | composition_log فقط |
| CA | Opportunities, Meetings | كل حقول الـ Ops والـ Meetings |
| EA | Tasks, alerts | Escalation Status, Tasks (critical) |
| RMA | data/revenue_memory/ | (read-only on Notion) |

### OR3 — Message passing عبر Notion + event queue
Agents تتواصل:
- غير متزامن → عبر Notion fields (polling / webhook).
- متزامن → عبر direct function calls (داخل نفس Python process).

### OR4 — كل Agent له skill
كل agent يُصاحبه `.claude/skills/{agent_slug}/SKILL.md`:
- `open-to-action-agent`
- `revenue-execution-agent`
- `channel-command-agent`
- `messaging-agent`
- `conversion-agent`
- `escalation-agent`
- `revenue-memory-agent`

### OR5 — Each Agent outputs stats
`scripts/agents/{agent_name}/last_run_stats.json`
قابل للـ consume من health_check + dashboard.

### OR6 — Failure isolation
إذا Agent failed → الآخرون يستمرون. لا cascading failure.

### OR7 — Operator override via operator_controls
كل agent يحترم:
- `execution_mode` (safe/normal/aggressive/paused).
- Agent-specific overrides (e.g., `agent_paused_until`).
- Per-contact locks.

---

## 11. Deployment Model

### الترتيب المقترح (نقترح على مستوى Folders):
```
scripts/
└── agents/
    ├── open_to_action/
    │   ├── __init__.py
    │   ├── agent.py
    │   ├── scorer.py         (wraps open_intent_scorer.py)
    │   └── SKILL.md
    ├── revenue_execution/
    │   ├── agent.py
    │   ├── task_creator.py   (wraps auto_tasks.py v4.0)
    │   ├── variant_selector.py
    │   ├── owner_availability.py
    │   └── SKILL.md
    ├── channel_command/
    │   ├── agent.py
    │   ├── channel_matrix.py
    │   ├── persona_override.py
    │   └── SKILL.md
    ├── messaging/
    │   ├── agent.py
    │   ├── composer.py       (wraps message_composer.py)
    │   ├── persona_classifier.py
    │   └── SKILL.md
    ├── conversion/
    │   ├── agent.py
    │   ├── meeting_handler.py (wraps meeting_tracker.py)
    │   ├── opportunity_handler.py (wraps opportunity_manager.py)
    │   └── SKILL.md
    ├── escalation/
    │   ├── agent.py
    │   ├── (merged from 8 escalation/ scripts)
    │   └── SKILL.md
    └── revenue_memory/
        ├── agent.py
        ├── builder.py        (wraps revenue_memory_builder.py)
        └── SKILL.md
```

### المرحلية
- **Phase 1 (Week 1):** OTA + RevExec (الأهم).
- **Phase 2 (Week 2):** CCA + MA.
- **Phase 3 (Week 3):** CA + EA (full webhook).
- **Phase 4 (Week 4):** RMA (when first closed deal exists).

---

## 12. Success Model for Agents

### Per-Agent KPIs

| Agent | Main KPI | Target |
|-------|----------|--------|
| OTA | Signal-to-Score latency | < 1 min |
| RevExec | Task creation time with full context | < 30 sec |
| CCA | Channel match rate | > 60% |
| MA | Reply rate on new variants | > 5% in 100 sends |
| CA | Meeting → Opportunity conversion | > 95% |
| EA | H1 response time | < 30 min |
| RMA | Deal capture rate | 100% within 24h |

### System-Level KPI (Aggregate)
**"End-to-end conversion rate from L3+ signal to Meeting Booked"**
- Current (no Agents): unmeasured, estimated < 1%.
- Target after full Agents deployment: **> 10%**.
- Stretch: **> 15%**.

---

## 13. الخلاصة

### ما حققناه في هذا الملف
1. ✅ عرّفنا 7 Agents بـ purpose, inputs, logic, triggers, outputs.
2. ✅ حددنا scripts كل Agent.
3. ✅ رسمنا الـ interaction map.
4. ✅ وضعنا 7 orchestration rules.
5. ✅ خطّطنا الـ folder structure.
6. ✅ حددنا KPIs لكل Agent.

### الـ 3 أركان الحاسمة
1. **OTA + RevExec + Escalation** = القلب النابض (week 1-2).
2. **CCA + MA** = تحسين الجودة (week 2-3).
3. **CA + RMA** = الإغلاق والتعلم (week 3-4).

### القرار التالي
**ننتقل إلى:** `05_EXECUTION_RULES.md` لتعريف قواعد التنفيذ لكل Agent (KPIs, escalation, dedup, timing).
