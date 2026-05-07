# 05 — قواعد التنفيذ + إعادة تصميم محرك الـ Execution

> لكي تعمل الـ Agents بانضباط، نحتاج **قواعد تنفيذ صارمة** + إعادة تصميم كل script تنفيذي ليصبح **signal-aware / channel-aware / revenue-driven**.

---

## 1. قواعد التنفيذ العامة (20 قاعدة)

### فئة A — قواعد الـ Timing & SLA

**R1 — SLA بتوقيت السعودية (UTC+3)**
كل SLA يُحسب بوقت KSA. إذا task أُنشئت 4 AM KSA، الـ SLA clock يبدأ 9 AM KSA (أول ساعة عمل).

**R2 — لا تنفيذ خارج ساعات العمل**
Call/WhatsApp: 9 AM – 5 PM KSA.
Email: أي وقت.
LinkedIn: 11 AM – 3 PM KSA.
الـ tasks التي تنتهك تُؤجّل لبداية اليوم التالي.

**R3 — SLA Hierarchy**
| Signal Type | SLA |
|------------|-----|
| Explicit Buying Signal (meeting request, pricing click) | 30 min |
| Click on hot link | 1 hour |
| Open Intent L4 | 2 hours |
| Open Intent L3 | 4 hours |
| CPS P1 | 24 hours |
| CPS P2 | 48 hours |
| Stale deal revival | 48 hours |

**R4 — SLA Breach Actions**
- 50% SLA passed → reminder to owner.
- 100% SLA passed → reassign to round-robin.
- 150% SLA passed → operator alert.
- 200% SLA passed → task auto-closed, contact flagged `Missed_SLA` for review.

### فئة B — قواعد الـ Dedup

**R5 — Task Dedup per Company per Task Type**
لا task_type واحد per company مرة ثانية في 7 أيام إلا إذا:
- السابق completed.
- السابق له reason لإعادة إنشاء (new signal, new outcome).

**R6 — Task Dedup per Contact per Trigger**
نفس (contact, trigger) لا يُنشئ task جديدة في 24 ساعة.
- Open L3 → task. ساعة بعدها open L4 → يُرفع SLA لا يُنشئ ثاني.

**R7 — Webhook Event Idempotency**
```
event_hash = sha256(contact_id + event_type + source_ms)
```
إذا تمت معالجة الـ hash → skip.

**R8 — Daily Signal Dedup**
Open في نفس اليوم على نفس contact لا يُنشئ أكثر من task واحدة مهما كان العدد.

### فئة C — قواعد الملكية

**R9 — Primary Owner First**
Primary Company Owner هو المستفيد الأول. fallback فقط عند عدم توفره.

**R10 — Owner Availability Check**
قبل إنشاء task، التحقق من:
- عدد open tasks للمالك.
- حد أقصى: 10 HOT tasks + 15 WARM tasks per owner per day.
- إذا تجاوز → round-robin على الـ backup list.

**R11 — Owner Unavailable = Skip not Overflow**
إذا كل الـ owners overloaded:
- L4 / Click → SMS alert لعمليات.
- L3 → تأجيل 2 ساعة.
- L1/L2 → تأجيل للغد.

**R12 — New Contact Inheritance**
contact جديد يدخل company موجودة → يرث Primary Company Owner تلقائياً.

### فئة D — قواعد القناة

**R13 — Channel Safety Net**
إذا القناة المُختارة غير ممكنة (لا phone → لا WA → لا email):
- fallback_chain = [WhatsApp, Call, Email, LinkedIn]
- إذا كل السلسلة مستنفدة → archive contact + operator alert.

**R14 — Channel History Respect**
إذا last contact = Call → next contact لا يكون Call آخر في < 48h (حماية من annoyance).

**R15 — Persona Channel Preference**
| Persona | Preferred | Avoid |
|---------|-----------|-------|
| CFO | WhatsApp > Call > LI | Email (secondary) |
| CEO | LinkedIn > Call > WA | Email (last) |
| Ops | WhatsApp > Email > Call | LI (rare) |
| Legal | Email > LI > Call | WA (private) |
| IT | LI > Email > WA | Call (cold) |
| Procurement | Email > Call > WA | LI |

### فئة E — قواعد الرسائل

**R16 — Max Words**
| Channel | Max Words | Max Chars |
|---------|-----------|-----------|
| Email first touch | 60 | 400 |
| Email follow-up | 80 | 500 |
| WhatsApp | 40 | 250 |
| LinkedIn | 80 | 500 |
| SMS | 20 | 160 |

**R17 — One Question, One Action**
كل رسالة = CTA واحد. أسوأ خطأ: "هل تحب اجتماع أو المكالمة أو الإيميل؟".
المطلوب: "هل أرسل لك نظرة سريعة؟" (نعم/لا).

**R18 — No Meeting in First Touch**
الرسالة الأولى لا تطلب اجتماع. تطلب:
- إذن لمشاركة معلومة قصيرة.
- سؤال عن pain point.
- موافقة على إرسال محتوى.

**R19 — Forbidden Jargon**
الكلمات المحظورة في السوق السعودي B2B:
- "synergy" / "تكامل استراتيجي"
- "leverage" / "استثمار القيمة"
- "revolutionize" / "ثورة"
- "best-in-class" / "الأفضل في فئته"
- "paradigm shift" / "تحول نموذجي"

**R20 — Greeting Rules**
- الرسالة الأولى: "أستاذ {first_name}" أو "سعادة {first_name}" للـ senior.
- بعد الـ meeting: "أخي {first_name}" للـ familiarity.
- لا تبدأ بـ "Hope this email finds you well" / "أتمنى أن تكون بخير" — مصطنع في السوق السعودي.

---

## 2. إعادة تصميم الـ Scripts التنفيذية

### 2.1 auto_tasks.py v4.0 — Revenue Execution Agent Core

#### التغيير الجذري
من: "company-centric dedup + CPS routing"
إلى: "signal-first + context-rich + channel-aware"

#### ترتيب القرار الجديد (Priority)
```python
def create_task_for_contact(contact, company):
    # Priority 1: Click Signal (1h SLA)
    if contact.click_signal and contact.last_clicked_at < 24h:
        return create_critical_click_task(contact, company)
    
    # Priority 2: Open Intent L4 + Meeting Request Reply (30min SLA)
    if contact.reply_intent == "Meeting Request":
        return create_calendar_task(contact, company)
    
    # Priority 3: Open Intent L4 (2h SLA)
    if contact.open_intent_tier == "L4":
        return create_critical_call_task(contact, company)
    
    # Priority 4: Open Intent L3 (4h SLA)
    if contact.open_intent_tier == "L3":
        return create_hot_call_task(contact, company)
    
    # Priority 5: Reply Intent non-Meeting
    if contact.reply_intent in ["Pricing Inquiry", "Question"]:
        return create_reply_response_task(contact, company)
    
    # Priority 6: CPS P1 (24h SLA)
    if company.priority_tier == "P1":
        return create_urgent_task_cps_driven(contact, company)
    
    # Priority 7: CPS P2 (48h SLA)
    if company.priority_tier == "P2":
        return create_followup_task_cps_driven(contact, company)
    
    # Priority 8: Lead Tier Fallback (legacy)
    if contact.lead_tier == "HOT":
        return create_hot_call_task_legacy(contact, company)
    if contact.lead_tier == "WARM":
        return create_followup_task_legacy(contact, company)
    
    return None  # No task
```

#### كل task تحمل
```python
Task {
    "Task Title": f"{Task Type} — {Company Name}",
    "Priority": "Critical / High / Medium / Low",
    "Status": "Not Started",
    "Due Date": now + SLA (KSA-adjusted),
    "Task Type": "Urgent Call / Follow-up / Strategic Email / Scheduled Call",
    
    # NEW in v4.0
    "Trigger Signal": "Open Intent L3 / Click / CPS P1 / ...",
    "Trigger Source": "OTA Agent / CPS / Reply Intel / Escalation",
    "Expected Outcome": "Connected / Meeting Booked / Follow-up Scheduled",
    "Script Variant": "SV-URGENT-CFO-02",
    "Primary Channel": "Call / WhatsApp / Email",
    "Fallback Channel": "WhatsApp / Email",
    "Phone": contact.phone,
    "WhatsApp": contact.whatsapp_number (derived or same as phone),
    
    "Context": rendered_markdown_with:
        - Contact signals (opens, clicks, recency)
        - Company CPS + Priority Reason
        - AI Call Hook (if exists)
        - Best script variant preview
        - Last 3 touches timeline
}
```

### 2.2 auto_sequence.py — Respects Orchestration + Signals

#### التغيير
- ❌ لا تسجيل في sequence إذا Open Intent Tier ≥ L3 (هذا يحتاج human contact).
- ❌ لا تسجيل إذا Click Signal = True.
- ✅ التسجيل فقط للـ L0/L1/L2 (cold/warm flow).
- ✅ التسجيل يحترم `Recommended Next Channel`:
  - إذا RNC = Email → تسجيل عادي.
  - إذا RNC = WhatsApp → export to WhatsApp queue (manual for now).
  - إذا RNC = Call → لا تسجيل، فقط إنشاء task.

#### Logic
```python
def should_enroll_in_sequence(contact):
    # Gate 1: orchestration
    if contact.pipeline_source != "Apollo":
        return False
    if contact.routing_authority == "Conflict-Hold":
        return False
    if contact.execution_mode in ("Paused", "Manual-Only"):
        return False
    
    # Gate 2: signal-based
    if contact.open_intent_tier in ("L3", "L4"):
        return False  # needs human contact
    if contact.click_signal:
        return False
    
    # Gate 3: channel preference
    if contact.recommended_next_channel != "Email":
        return False  # not an email-first contact
    
    # Gate 4: standard
    return contact.action_ready and contact.outreach_status != "In Sequence"
```

### 2.3 channel_router.py v2.0 — Universal Channel Decider

#### التغيير الجذري
من: 4-track classifier للـ EO + Contractor فقط
إلى: Universal channel picker لكل contact مع signal awareness

#### الوظيفة الجديدة
```python
def decide_channel(contact, task_type, signal_context):
    """
    Returns: (primary_channel, fallback_channel, reason)
    """
    # Step 1: Check signal strength
    if signal_context.get("click"): 
        return ("call", "whatsapp", "click on hot link")
    
    if signal_context.get("open_intent_tier") == "L4":
        return channel_for_L4(contact)
    
    if signal_context.get("open_intent_tier") == "L3":
        return channel_for_L3(contact)
    
    # Step 2: Check persona
    persona = classify_persona(contact)
    persona_pref = PERSONA_CHANNEL_PREFS[persona]
    
    # Step 3: Check available methods
    available = []
    if contact.phone: available.append("call")
    if contact.whatsapp_number or contact.phone: available.append("whatsapp")
    if contact.email: available.append("email")
    if contact.linkedin_url: available.append("linkedin")
    
    # Step 4: Intersect preference with available + time filter
    current_time = now_ksa()
    for ch in persona_pref:
        if ch in available and is_channel_window_open(ch, current_time):
            return (ch, fallback_for(ch, available), f"{persona} preference")
    
    # Step 5: Last resort
    return ("email", None, "no other channel available")
```

#### Mode A — Task Creation (for Apollo contacts now too)
- Create Notion task with channel embedded.
- Task Owner = Primary Company Owner.
- Script Variant = SV-{trigger}-{persona}-best.

#### Mode B — Queue Export (unchanged for EO + Contractor + new WhatsApp queue for Apollo L2+)
- WhatsApp queue (JSON + CSV) if batch > 5.
- Call queue if phone-heavy.

### 2.4 outcome_tracker.py v2.1 — Enhanced Signal Capture

#### الإضافة
بعد تسجيل Sales Outcome، يجب أيضاً:
- تحديث Open Intent Tier (إذا كان signal الذي أنشأ الـ task قديم):
  - إذا Outcome = Meeting Booked → reset Open Intent Tier = L0 (consumed).
  - إذا Outcome = Not Interested → Open Intent Tier locked at L0.
- تغذية Revenue Memory Agent (مباشرة أو queued).
- تحديث Composition Ledger:
  - Variant ID used → +1 send, +/- 1 reply based on outcome.

#### Hook جديد
```python
def after_outcome_write(task, contact, sales_outcome):
    # Existing: Contact updates
    update_contact_from_outcome(contact, sales_outcome)
    
    # NEW: Signal consumption
    if sales_outcome == "Won" or "Meeting Booked":
        consume_open_intent(contact)
    
    # NEW: Learning feed
    if task.get("Script Variant"):
        composition_ledger.record(
            variant_id=task["Script Variant"],
            contact_id=contact.id,
            outcome=sales_outcome,
            task_id=task.id
        )
```

### 2.5 meeting_tracker.py — Integrates with Conversion Agent

#### التغيير
- يصبح part من Conversion Agent.
- بعد meeting detected:
  - Propagate stage (existing).
  - Schedule follow-up task (NEW).
  - Notify RMA if outcome = Won (NEW).
  - Call Revenue Memory Agent (NEW on close).

### 2.6 opportunity_manager.py — Full Lifecycle Owner

#### الإضافات
- Stale deal detection → auto-trigger Escalation Agent.
- Close Won → auto-trigger Revenue Memory Agent.
- Stage advancement validation (no skipping stages).

---

## 3. New Support Scripts (يجب بناؤها)

### 3.1 `scripts/scoring/open_intent_scorer.py` (جديد)

```python
"""
Open Intent Scorer — scores Apollo email engagement as a live buying signal.

Input: Notion Contacts with engagement updates in last 24h.
Output: Open Intent Tier (L0-L4), Open Intent Score, related fields.
"""

def compute_open_intent(contact):
    opens = contact.get("Email Open Count", 0)
    last_opened = parse_date(contact.get("Last Opened At"))
    clicks = contact.get("Click Signal", False)
    unique_openers = contact.get("Unique Openers Count", 1)
    internal_forward = contact.get("Internal Forward Detected", False)
    
    # Recency multiplier
    recency_multiplier = compute_recency_multiplier(last_opened)
    
    # Unique multiplier
    unique_multiplier = 2.0 if internal_forward or unique_openers >= 2 else 1.0
    
    # Base score
    base = opens * 10 * recency_multiplier * unique_multiplier
    
    # Click bonus
    click_bonus = 40 if clicks else 0
    
    # Total
    score = min(100, base + click_bonus)
    
    # Tier
    tier = assign_tier(score, clicks)
    
    return {
        "Open Intent Score": score,
        "Open Intent Tier": tier,
        "Recommended Next Channel": derive_channel(tier, contact),
        "Silent Interest": opens >= 2 and not contact.get("Replied"),
        "Multi-Open Triggered": False,  # set by RevExec when task created
    }
```

### 3.2 `scripts/execution/decision_fusion.py` (جديد)

```python
"""
Decision Fusion — combines CPS + Open Intent + Reply Intent into single Next Action.

Input: Contact + Company with all signals computed.
Output: Next Action + Channel + Urgency + Script Variant ID + Owner recommendation.
"""

def fuse_decision(contact, company):
    # Input signals
    open_tier = contact.open_intent_tier
    cps = company.cps
    priority_tier = company.priority_tier
    reply_intent = contact.reply_intent
    click = contact.click_signal
    
    # Decision tree (priority-ordered)
    if click:
        return Decision(
            action="Urgent Call",
            urgency="CRITICAL",
            sla_hours=1,
            channel="call",
            reason="Click on hot link"
        )
    
    if reply_intent == "Meeting Request":
        return Decision(
            action="Send Calendar Link",
            urgency="CRITICAL",
            sla_hours=0.5,
            channel="email",
            reason="Explicit meeting request"
        )
    
    if open_tier == "L4":
        return Decision(
            action="Urgent Call",
            urgency="CRITICAL",
            sla_hours=2,
            channel="call",
            reason=f"Open Intent L4 (score={contact.open_intent_score})"
        )
    
    if open_tier == "L3":
        return Decision(
            action="Hot Call",
            urgency="HIGH",
            sla_hours=4,
            channel=pick_channel_for_L3(contact),
            reason="Open Intent L3 — active interest"
        )
    
    if reply_intent == "Pricing Inquiry":
        return Decision(
            action="Pricing Response",
            urgency="HIGH",
            sla_hours=2,
            channel="email",
            reason="Pricing inquiry reply"
        )
    
    if priority_tier == "P1":
        return Decision(
            action="Urgent Call (CPS)",
            urgency="HIGH",
            sla_hours=24,
            channel="call",
            reason=f"CPS P1 (score={cps})"
        )
    
    if priority_tier == "P2":
        return Decision(
            action="Follow-up (CPS)",
            urgency="MEDIUM",
            sla_hours=48,
            channel="email",
            reason=f"CPS P2 (score={cps})"
        )
    
    if contact.lead_tier == "HOT":
        return Decision(
            action="Legacy Hot Call",
            urgency="HIGH",
            sla_hours=24,
            channel="call",
            reason="Lead Tier HOT (fallback)"
        )
    
    return None  # No action
```

### 3.3 `scripts/execution/script_variant_selector.py` (جديد)

```python
"""
Script Variant Selector — picks the right message template for each (trigger, persona, channel).

Input: Trigger + Persona + Channel.
Output: Script Variant ID + rendered message.
"""

def select_variant(trigger, persona, channel, language="ar"):
    # Find candidates
    candidates = glob(f"data/script_variants/SV-{trigger}-{persona}-*.json")
    candidates = [v for v in candidates if v.channel == channel and v.language == language]
    
    # Rank by performance_score
    candidates.sort(key=lambda v: v.performance_score, reverse=True)
    
    # Return top
    if candidates:
        return candidates[0]
    
    # Fallback: GENERIC persona
    fallback = glob(f"data/script_variants/SV-{trigger}-GENERIC-*.json")
    return fallback[0] if fallback else None
```

### 3.4 `scripts/execution/owner_availability.py` (جديد)

```python
"""
Owner Availability — checks if owner can take more tasks, returns alternate.

Input: Owner name + proposed task type.
Output: (can_take, alternate_owner_if_not).
"""

DAILY_CAPS = {
    "Urgent Call": 10,
    "Hot Call": 10,
    "Scheduled Call": 8,
    "Follow-up": 15,
    "Strategic Email": 20,
    "Calendar": 5,  # very high priority
}

def check_availability(owner, task_type):
    today_tasks = query_notion_tasks(
        owner=owner,
        task_type=task_type,
        due_date=today_ksa(),
        status_not="Completed"
    )
    
    cap = DAILY_CAPS.get(task_type, 10)
    if len(today_tasks) >= cap:
        return False, find_alternate_owner(owner, task_type)
    return True, None
```

---

## 4. KPIs الجديدة (الـ KPI Reframe)

### 4.1 الـ Vanity Metrics التي نُلغيها
- ❌ Total contacts synced.
- ❌ Total tasks created.
- ❌ Total sequences enrolled.

### 4.2 الـ Execution Metrics (التي تُستبدل بها)

#### Level 1 — Signal to Action
| Metric | الهدف | Source |
|--------|-------|--------|
| Open → Task (conversion) | > 15% (opens تصبح tasks) | OTA Agent |
| Multi-Open → Conversation | > 20% | OTA + RevExec |
| Click → Meeting booked | > 25% | OTA + CA |

#### Level 2 — Action to Response
| Metric | الهدف | Source |
|--------|-------|--------|
| Task → Conversation (answered/replied) | > 30% | RevExec + outcome_tracker |
| Conversation → Meeting | > 25% | outcome_tracker + CA |

#### Level 3 — Meeting to Deal
| Metric | الهدف | Source |
|--------|-------|--------|
| Meeting → Opportunity | > 80% | CA |
| Opportunity → Closed Won | > 20% (mature pipeline) | CA + RMA |
| Closed Won → Revenue (SAR) | tracking target | RMA |

#### Level 4 — Speed Metrics
| Metric | الهدف |
|--------|-------|
| L3+ signal detection latency | < 5 min |
| L3+ signal → task creation | < 30 sec |
| L4 signal → call attempted | < 2 hours |
| Click → call attempted | < 1 hour |
| Reply = Meeting Request → calendar sent | < 30 min |
| Meeting held → Opportunity created | < 24 hours |

#### Level 5 — Quality Metrics
| Metric | الهدف |
|--------|-------|
| Task dedup rate (no over-creation) | > 95% no-dup |
| Script Variant A/B test delta | ≥ 10% between best/worst |
| Call outcome captured within 24h of task | > 90% |
| Channel match rate (channel chose = channel that worked) | > 60% |

### 4.3 الـ Dashboard Layout الجديد

```
┌───────────────────────────────────────────────┐
│ Today's Live Feed                              │
├───────────────────────────────────────────────┤
│ 🔴 L4 Signals (last 4h):  3                    │
│ 🟠 L3 Signals (last 24h): 12                   │
│ 🟡 Clicks (last 24h):     2                    │
│ 🟢 Replies (today):       5                    │
└───────────────────────────────────────────────┘

┌───────────────────────────────────────────────┐
│ SLA Health                                     │
├───────────────────────────────────────────────┤
│ Critical tasks overdue: 0   ✓                  │
│ Urgent tasks overdue:   2   ⚠                  │
│ HOT Follow-ups aging:   1   ⚠                  │
└───────────────────────────────────────────────┘

┌───────────────────────────────────────────────┐
│ Conversion Funnel (last 7 days)                │
├───────────────────────────────────────────────┤
│ Opens detected: 420                            │
│ → Tasks created: 68 (16%)                      │
│ → Actions taken: 52 (76%)                      │
│ → Replies/Convos: 18 (35%)                     │
│ → Meetings: 6 (33%)                            │
│ → Opportunities: 5 (83%)                       │
│ → Closed Won: — (awaiting)                     │
└───────────────────────────────────────────────┘

┌───────────────────────────────────────────────┐
│ Best Performing Script Variants                │
├───────────────────────────────────────────────┤
│ 🥇 SV-URGENT-CFO-03      Reply 12%  (18 sent)  │
│ 🥈 SV-MULTIOPEN-CEO-02   Reply 9%   (35 sent)  │
│ 🥉 SV-CLICK-PRICING-01   Reply 22%  (9 sent)   │
└───────────────────────────────────────────────┘
```

---

## 5. Agent Coordination Rules

### Coordination Rule 1 — Single Action Per Contact Per Hour
لا يُنشئ أكثر من Agent واحد task على نفس الـ contact خلال ساعة.
Resolver: الـ higher-priority Agent يفوز (Escalation > OTA-L4 > OTA-L3 > CPS).

### Coordination Rule 2 — Stop The Sequence for HOT
إذا Escalation أو OTA-L4 أنشأ task لـ contact في sequence active:
- Apollo sequence paused لهذا contact.
- Notion `Outreach Status` = "HOT - Manual Follow-up".
- بعد 7 أيام بدون outcome → الـ sequence يُستأنف تلقائياً.

### Coordination Rule 3 — Respect Silence After Action
بعد action بشرية:
- 24h هدوء لا email/WA cold.
- Reply = استئناف.
- No reply → الـ sequence القديم يستأنف بعد 48h.

### Coordination Rule 4 — Close the Loop
كل task يجب أن ينتهي بـ:
- `Status = Completed`
- `Call Outcome` or `Outcome Notes`
- `Sales Outcome` computed
إذا بعد 7 أيام بدون close → auto-close + flag for review.

---

## 6. Burst Protection

### Scenario: Apollo webhook glitches → 200 open events in 2 minutes
**Response:**
- Detect burst via rate check (`> 50 events/min from same source`).
- Pause webhook consumption for 5 min.
- Process batched: group by contact, take most recent timestamp only.
- Alert operator.
- Resume after verification.

### Scenario: Bulk send creates 5000 opens in 1 hour
**Response:**
- Don't create 5000 tasks.
- Bucket by company (heat score).
- Create tasks only for:
  - Top 20 accounts by heat.
  - Contacts with L3+ individual score.
- Generate summary dashboard for the rest.

---

## 7. Failure Modes & Recovery

### FM1 — Webhook service down
**Impact:** Live signals delayed.
**Recovery:**
- `open_intent_scorer.py --batch` cron every 15 min.
- Latency degrades from seconds to 15 min (still better than batch).

### FM2 — Notion rate-limited
**Impact:** Updates queue up.
**Recovery:**
- `notion_helpers` already handles exponential backoff.
- Critical path (L4/Click tasks) goes to override queue with priority.

### FM3 — Apollo API down
**Impact:** No new contacts, no analytics sync.
**Recovery:**
- Retry with backoff.
- System continues operating on existing data.
- Alert if down > 1 hour.

### FM4 — Agent deployed but has bug
**Impact:** Wrong actions or no actions.
**Recovery:**
- Operator sets `execution_mode = "safe"` (only L4 processed).
- Rollback via `operator_controls disable_agent <name>`.
- Run diagnostic agent.

### FM5 — Decision Fusion gives wrong priority
**Impact:** Wrong urgency assigned.
**Recovery:**
- Manual override via Notion (operator changes Priority field).
- Lock via `operator_controls` on contact.
- Feed back to learning loop.

---

## 8. الخلاصة

### ما أنجزناه هنا
1. ✅ 20 قاعدة تنفيذ مُوثقة ومُصنفة.
2. ✅ إعادة تصميم 5 scripts جوهرية (auto_tasks, auto_sequence, channel_router, outcome_tracker, meeting_tracker, opportunity_manager).
3. ✅ تعريف 4 scripts جديدة (open_intent_scorer, decision_fusion, script_variant_selector, owner_availability).
4. ✅ KPI reframe شامل (من vanity إلى execution).
5. ✅ Dashboard layout جديد.
6. ✅ Coordination rules بين Agents.
7. ✅ Burst protection.
8. ✅ Failure recovery.

### القواعد الذهبية
1. **السرعة > الذكاء:** L4 task في 2 ساعة أفضل من L4 task مع analytics كاملة في 24 ساعة.
2. **السياق > العدد:** task واحدة غنية بالسياق > 10 tasks فارغة.
3. **القناة > الكتابة:** اختيار WhatsApp > كتابة إيميل مثالي.
4. **الإنسان > النظام:** النظام يُمهّد، الإنسان يُغلق.

**التالي:** `06_MESSAGING_SYSTEM.md` — قوالب الرسائل بالتفصيل.
