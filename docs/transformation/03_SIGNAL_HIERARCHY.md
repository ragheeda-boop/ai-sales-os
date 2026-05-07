# 03 — Open-to-Action Engine (قلب التحول)

> **هذا أهم ملف في هذا التحول بأكمله.** إذا طبقت ملف واحد فقط، فليكن هذا.

---

## 1. المبدأ الأساسي

### الحقيقة التجارية في السعودية B2B
- **البريد الإلكتروني ليس قناة إغلاق.** هو **منبه نية**.
- **الصمت ليس رفضاً.** الصمت + الفتح المتكرر = اهتمام مكتوم.
- **الرد هو الاستثناء.** الفعل الحقيقي = **مكالمة / واتساب / اجتماع**.

### القاعدة الحاكمة
> **إشارة الفتح = بذرة فعل. وظيفة النظام = تحويل كل بذرة إلى action خلال نافذة زمنية.**

---

## 2. نموذج نية الفتح (Open Intent Model)

### 2.1 التصنيف الأساسي

| عدد الفتحات | مدة النافذة | التصنيف | المعنى التجاري |
|-------------|-------------|---------|-----------------|
| 1 | أي وقت | **L0 — فضول عابر** | نية صفرية قابلة للمتابعة العادية |
| 2 | 7 أيام | **L1 — اهتمام صامت** | نية متوسطة — بدأ يفكر |
| 3 | 7 أيام | **L2 — اهتمام نشط** | نية عالية — هو يقارن |
| 3+ | 24 ساعة | **L3 — إشارة عاجلة** | نية حرجة — جاهز للحوار |
| أي + click | أي | **L4 — نية مُعلنة** | نية مباشرة — يستكشف العرض |

### 2.2 معامل الحداثة (Recency Multiplier)

Open في آخر 4 ساعات = **ضعف الوزن**. Open قديم من 72 ساعة = **نصف الوزن**.

```
Recency Multiplier:
   < 4h   → 2.0
   < 24h  → 1.5
   < 72h  → 1.0
   < 168h → 0.7 (أسبوع)
   > 168h → 0.3
```

### 2.3 معامل الفريد (Unique Openers)

إذا فتح الإيميل أكثر من شخص داخل نفس الشركة = **Internal Forward Detected** → **multiplier × 2.0**.

### 2.4 معادلة Open Intent Score

```
Open Intent Score =
    (Open Count × Recency Multiplier × Unique Multiplier) × 10

محدود بين [0, 100]

Open Intent Tier:
    Score ≥ 70  → L4 (نية مُعلنة)
    Score ≥ 50  → L3 (عاجلة)
    Score ≥ 30  → L2 (نشطة)
    Score ≥ 10  → L1 (صامتة)
    Score < 10  → L0 (لا إشارة)
```

### 2.5 أمثلة عملية

| السيناريو | Open Count | Recency | Unique | Click | Score | Tier |
|-----------|-----------|---------|--------|-------|-------|------|
| فتح واحد قبل أسبوع | 1 | 0.7 | 1.0 | ❌ | 7 | L0 |
| فتحتين في يومين | 2 | 1.0 | 1.0 | ❌ | 20 | L1 |
| 3 فتحات في 3 أيام | 3 | 1.0 | 1.0 | ❌ | 30 | L2 |
| 4 فتحات اليوم | 4 | 1.5 | 1.0 | ❌ | 60 | L3 |
| 3 فتحات في ساعة + CFO + Procurement | 3 | 2.0 | 2.0 | ❌ | 120→100 | L4 |
| Click على pricing | 1 | 2.0 | 1.0 | ✅ | 20+40=60→L4 | L4 |

**Click Bonus:** +40 نقطة مباشرة. أي click = على الأقل L3.

---

## 3. الحقول الـ 9 المطلوبة في Notion

### جدول Contacts DB — 9 حقول جديدة

| الحقل | النوع | المصدر | الوصف |
|-------|------|--------|------|
| `Open Intent Tier` | select | `open_intent_scorer.py` | L0/L1/L2/L3/L4 |
| `Open Intent Score` | number (0-100) | `open_intent_scorer.py` | النتيجة الرقمية |
| `Last Opened At` | date (with time) | `analytics_tracker.py` | آخر فتح timestamp |
| `Click Signal` | checkbox | `analytics_tracker.py` | هل هناك click سابق |
| `Last Clicked At` | date (with time) | `analytics_tracker.py` | آخر click |
| `Click Target` | rich_text | `analytics_tracker.py` | ما الرابط الذي clicked |
| `Silent Interest` | checkbox | `open_intent_scorer.py` | opens ≥ 2 بدون reply |
| `Multi-Open Triggered` | checkbox | `open_intent_scorer.py` | تم تشغيل escalation |
| `Recommended Next Channel` | select | `channel_router.py v2.0` | Call / WhatsApp / Email / LinkedIn |

### جدول Tasks DB — 4 حقول جديدة

| الحقل | النوع | الوصف |
|-------|------|------|
| `Trigger Signal` | select | Open L2/L3/L4, Click, Reply, Meeting Request, Manual |
| `Trigger Source` | select | Open-to-Action / CPS / Reply Intel / Escalation / Operator |
| `Expected Outcome` | select | Connected / Meeting Booked / Follow-up / No Action |
| `Script Variant` | rich_text | معرّف السكربت المقترح (SV-CFO-01, SV-CEO-02...) |

### جدول Companies DB — حقل واحد جديد

| الحقل | النوع | الوصف |
|-------|------|------|
| `Account Open Heat` | number (0-100) | مجموع Open Intent Scores لأعلى 3 contacts في الشركة |

---

## 4. منطق التشغيل (Trigger Logic)

### القواعد الحاكمة

#### القاعدة الأولى — Open → Task (Silent Interest)
```
IF Open Intent Tier ≥ L1
   AND Outreach Status NOT IN [Do Not Contact, Bounced, Meeting Booked]
   AND Last Contacted < 48 hours ago (لم نتصل حديثاً)
THEN:
   Create WARM Task: "Silent Interest Follow-up"
   Channel: Email (soft)
   SLA: 48h
   Script Variant: SV-SILENT-{persona}
```

#### القاعدة الثانية — Multi-Open → WhatsApp/Call
```
IF Open Intent Tier ≥ L2
   AND Replied = False
   AND Multi-Open Triggered = False (لم نُصعّد بعد)
THEN:
   IF contact has phone:
      Create Task: "Multi-Open Detected — Reach Out"
      Channel: WhatsApp (first) → Call (fallback)
      SLA: 24h
      Script Variant: SV-MULTIOPEN-{persona}
      Set Multi-Open Triggered = True
   ELSE:
      Create WARM Task (email-only)
```

#### القاعدة الثالثة — Urgent Signal → Call (أقوى قاعدة)
```
IF Open Intent Tier ≥ L3
   AND Replied = False
   AND Stage NOT IN [Customer, Churned, Archived]
THEN:
   Create HOT Task: "URGENT — Active Interest Signal"
   Channel: Call (primary)
   SLA: 4 hours (ليس 24)
   Owner: Primary Company Owner OR Round-Robin HOT queue
   Script Variant: SV-URGENT-{persona}
   Send webhook to Slack/Telegram alert
```

#### القاعدة الرابعة — Click → Escalation فورية
```
IF Click Signal = True
   AND Click Target contains keywords [pricing, demo, book, quote, proposal]
THEN:
   Create CRITICAL Task: "Click on {target} — Call NOW"
   Channel: Call
   SLA: 1 hour (أسرع ممكن)
   Auto-assign to AVAILABLE owner (مش فقط Primary)
   Script Variant: SV-CLICK-{target_type}
   Escalate to Operator if no action in 30 min
```

#### القاعدة الخامسة — Reply → Human Direct Follow-Up
```
IF Replied = True
   AND Reply Intent classified
THEN:
   SWITCH Reply Intent:
      CASE "Meeting Request":
         Create CRITICAL Task: "Send Calendar Link"
         SLA: 30 minutes
         Script Variant: SV-CALENDAR-{persona}
         
      CASE "Pricing Inquiry":
         Create HOT Task: "Pricing Response"
         SLA: 2 hours
         Script Variant: SV-PRICING-{persona}
         
      CASE "Not Interested":
         Set Outreach Status = Do Not Contact (DNC chain)
         No task created
         
      CASE "Refer to Colleague":
         Create Task: "Get New Contact"
         SLA: 24 hours
```

#### القاعدة السادسة — Repeated Opens Without Reply → Switch Channel
```
IF Open Count ≥ 3 (في آخر 7 أيام)
   AND Replied = False
   AND Last Email Sent < 3 days ago
THEN:
   DO NOT send another email.
   SWITCH to WhatsApp if phone exists.
   ELSE: Call.
   Template: "Noticed you've been reviewing our email — happy to discuss briefly"
```

#### القاعدة السابعة — Account Heat (Company-Level)
```
IF Account Open Heat ≥ 150
   (أي: شركة فيها 3+ contacts كلهم فتحوا مرتين+)
THEN:
   Create Strategic Task on ACCOUNT owner:
      "Hot Account Detected — {Company Name} — Multiple stakeholders engaging"
   SLA: 24 hours
   Action: Strategic call to highest-seniority contact
   Script Variant: SV-ACCOUNT-HEAT
```

---

## 5. قناة الاختيار الأصلية (Channel Selection Matrix)

### المصفوفة: من Open Intent Tier + Contact Profile → Channel

```
                     │  L0   │  L1   │  L2   │   L3   │   L4   │
─────────────────────┼───────┼───────┼───────┼────────┼────────┤
 No phone, no WA     │ Email │ Email │ Email │ LI msg │ LI msg │
 Has WhatsApp        │ Email │ Email │  WA   │   WA   │  Call  │
 Has phone only      │ Email │ Email │ Email │  Call  │  Call  │
 Has phone + WA      │ Email │ Email │  WA   │  Call  │  Call  │
 CFO/CEO specifically│ Email │ Email │  WA   │  Call  │  Call  │
 (sensitive roles)   │       │       │       │        │        │
 Meeting booked prev │ (skip — use meeting cadence)              │
```

### القواعد الحاكمة للقناة

**CH1 — WhatsApp دائماً قبل Call للـ ≤L2**
السعودية: WhatsApp أقل تطفلاً من الاتصال المفاجئ.

**CH2 — Call لـ L3 وL4 فقط**
لا تتصل على L1/L2 — ستظهر متلهفاً.

**CH3 — LinkedIn Message للـ high-seniority فقط**
CFO/CEO وعنده LinkedIn active = رسالة LI أفضل من WA cold.

**CH4 — Email للصيانة فقط بعد L2**
بعد الوصول لـ L2، الإيميل يُستخدم فقط لإرسال محتوى (PDF, link) طلبه العميل في قناة أخرى.

**CH5 — Time-of-Day Respect**
- WhatsApp / Call: 10 AM – 5 PM KSA فقط.
- Email: أي وقت (async).
- LI Message: 11 AM – 3 PM KSA (peak engagement).

---

## 6. Script Variants — متغيرات الرسائل

### الفكرة
كل combination من (Signal, Channel, Persona) له **variant معرّف**.

### الـ ID Scheme
```
SV-{TRIGGER}-{PERSONA}-{VERSION}

Triggers:
   SILENT     (opens without action)
   MULTIOPEN  (2+ opens)
   URGENT     (3+ opens in 24h)
   CLICK      (click detected)
   CALENDAR   (meeting request reply)
   PRICING    (pricing inquiry reply)
   ACCOUNT    (account-level heat)

Personas:
   CFO, CEO, OPS, LEGAL, IT, PROCUREMENT

Version: 01, 02, 03 (A/B test)
```

### مثال
```
SV-URGENT-CFO-01 = رسالة عاجلة للمدير المالي، نسخة 1
SV-MULTIOPEN-CEO-02 = واتساب للمدير التنفيذي بعد multi-open، نسخة 2
SV-CLICK-PRICING-01 = رد فوري على click على pricing link
```

### مكان التخزين
```
data/script_variants/
├── SV-URGENT-CFO-01.json
├── SV-URGENT-CFO-02.json
├── SV-MULTIOPEN-CEO-01.json
...
```

### هيكل الـ JSON لكل variant
```json
{
  "id": "SV-URGENT-CFO-01",
  "trigger": "URGENT",
  "persona": "CFO",
  "channel": "call",
  "version": "01",
  "language": "ar",
  "subject": null,
  "opening_line": "أستاذ {first_name}، لاحظت اهتمامك بموضوع {pain_source}.",
  "body": "... مختصر، 3 جمل كحد أقصى ...",
  "cta": "هل تفضل 10 دقائق اليوم الساعة 2 ظهراً أو غداً الساعة 10 صباحاً؟",
  "fallback_cta": "أرسل لي 'نعم' وأجهز لك ملخص نصف صفحة.",
  "tone": "professional_direct",
  "max_words": 60,
  "performance_score": 0.0,
  "times_used": 0,
  "times_converted": 0
}
```

---

## 7. Operationalization — ما يجب أن يحدث

### 7.1 التسلسل الزمني الجديد (Event → Action)

```
T=0          Apollo webhook fires: email_open event
T+1s         webhook_server receives event
T+1s         escalation_live.append_webhook_event()
T+5s         open_intent_scorer.py runs on affected contact
T+10s        Open Intent Tier computed + written to Notion
T+12s        decision_fusion.py runs (NEW)
T+15s        IF L3+: channel_router picks channel
T+20s        IF HOT task needed: auto_tasks v4.0 creates task
T+25s        Slack/Telegram alert sent to task owner
T+30min      Task owner sees alert, opens Notion task
T+30min      Task contains: phone number + script variant + context
T+1h         Call made (if SLA=4h, within window)
T+1h+Xm      outcome_tracker captures Call Outcome
T+1h+Xm      Decision feedback to learning loop
```

### 7.2 مقارنة مع الحالي
| المرحلة | النظام الحالي | النظام الجديد |
|---------|--------------|---------------|
| Event detection | Batch يومياً 7 AM | Webhook فوري |
| Signal scoring | Lead Score batch | Open Intent + Fusion فوري |
| Task creation | Job 2 بعد 5 ساعات+ | < 30 ثانية |
| Alert | لا يوجد | Slack/Telegram |
| Script prep | Manual by rep | SV-{ID} جاهز |
| Action | قد يحدث غداً | خلال SLA (ساعة إلى ساعات) |

### 7.3 المسار الكسول (Fallback)
إذا webhook فشل → batch الصباحي في Job 1 يعوّض:
- `open_intent_scorer.py` يعمل بعد `analytics_tracker.py`.
- يُنشئ tasks للعملاء ذوي Open Intent ≥ L3.
- **SLA يبقى يومي** كـ minimum — لكن مع webhook يصبح < 1 ساعة typical.

---

## 8. التكامل مع الأنظمة الحالية

### 8.1 التأثير على Lead Scoring
```
Lead Score v1.5 (الحالي):
   Intent 10% + Engagement 10% + Size 35% + Seniority 30% + Industry 15%

Lead Score v1.6 (مقترح — بعد Open-to-Action):
   Intent 10% + Engagement 10% + Size 30% + Seniority 25% + Industry 10% + Open Intent 15%
```
Open Intent يأخذ 15% مباشرة — **وزن كبير لأنه أقوى live signal**.

### 8.2 التأثير على CPS
```
CPS Components الحالية:
   Best Contact 25% + Engagement 25% + Firmographic 20% + AI Signal 15% + Momentum 15%

CPS v8.0 (مقترح):
   Best Contact 20% + Engagement 20% + Firmographic 20% + AI Signal 10% + Momentum 15% + Open Heat 15%
```
Account Open Heat يدخل مباشرة في CPS.

### 8.3 التأثير على Action Ready
```
Action Ready (حالي) — 5 conditions:
   1. Lead Score ≥ 50
   2. Not DNC
   3. Outreach not blocked
   4. Stage not Customer/Churned
   5. Has contact method

Action Ready (جديد) — 6 conditions:
   6. IF Open Intent Tier ≥ L3 → AUTO Action Ready=True (تجاوز شرط Score)
```
Open Intent L3+ = **override** لشرط الـ Score. منطقياً: شخص يفتح 4 مرات اليوم = action-ready حتى لو score 45.

### 8.4 التأثير على auto_tasks v4.0
الترتيب الجديد للـ decision tree في `auto_tasks`:
1. Check Click Signal → إذا موجود → Critical Call Task (1h SLA).
2. Check Open Intent Tier L4 → Critical Call Task (2h SLA).
3. Check Open Intent Tier L3 → HOT Call Task (4h SLA).
4. Check Reply Intent → Route per reply type.
5. Check CPS Priority Tier → Standard flow (legacy).
6. Check Lead Tier (HOT/WARM) → Fallback.

**النتيجة:** القرار يُبنى على **live signals أولاً**، بياناً قديماً آخراً.

---

## 9. Webhook Strategy — تفعيل المحرك الحي

### 9.1 Apollo Webhooks المطلوبة
| Event | Endpoint | الحقل المُحدّث |
|-------|----------|----------------|
| `email_open` | `/webhook/engagement` | `Email Open Count`, `Last Opened At` |
| `email_click` | `/webhook/engagement` | `Click Signal`, `Last Clicked At`, `Click Target` |
| `email_reply` | `/webhook/engagement` | `Replied`, trigger reply_intelligence |
| `email_bounce` | `/webhook/engagement` | `Email Bounced`, `Outreach Status = Bounced` |
| `meeting_booked` | `/webhook/engagement` | `Meeting Booked`, `Stage = Meeting` |

### 9.2 التسجيل في Apollo
```
Apollo Admin → Integrations → Webhooks →
   URL: https://{your_ngrok_or_cf_tunnel}/webhook/engagement
   Secret: {APOLLO_WEBHOOK_SECRET}
   Events: email_open, email_click, email_reply, email_bounce, meeting_booked
```

### 9.3 Deployment
المقترح: Cloudflare Tunnel مجاني إلى GitHub Codespace / Railway / Render صغير.
**ليس AWS ولا GCP** — المطلب: webhook receiver بسيط متاح 24/7.
**التكلفة المتوقعة:** 5-10 USD شهرياً.

### 9.4 Fallback للـ Webhook
إذا webhook معطل لأكثر من ساعة:
- `open_intent_scorer.py` يعمل كل 15 دقيقة cron.
- يفحص Notion `Email Open Count` diff عن آخر snapshot.
- يُحسب الفرق كـ "opens جدد".
- لا نفقد شيئاً — فقط latency يرتفع من ثوانٍ إلى 15 دقيقة.

---

## 10. Guardrails — ما يجب ألا يحدث

### G1 — لا double-trigger على نفس الـ contact في نفس اليوم
إذا تم إنشاء task من Open Intent اليوم → لا نُنشئ task آخر من نفس trigger heute.

### G2 — لا escalation فوق قدرة الـ owner
إذا Ragheed لديه 5 HOT tasks مفتوحة → لا ننشئ سادس لنفسه. نذهب للتالي في round-robin.

### G3 — لا escalation خارج ساعات العمل
Call Task لا يُنشأ بعد 5 PM KSA. يُؤجّل لصباح الغد.

### G4 — لا escalation على DNC
Outreach Status = Do Not Contact → كل triggers تُتجاهل.

### G5 — Operator Mode respect
إذا execution_mode = "safe" → فقط L4 signals تُشغّل escalation. L3 ينتظر batch الصباح.
إذا execution_mode = "paused" → كل triggers متوقفة، فقط observation.

### G6 — Time Zone Correction
كل الـ timestamps تُخزن UTC في Notion، تُعرض KSA في العمليات، تُقارن KSA في الـ SLA.

### G7 — Idempotency per event
```
event_hash = sha256(contact_id + event_type + source_timestamp_ms)
IF event_hash in processed_events_cache → skip
```

### G8 — Burst Protection
إذا أكثر من 20 event في 5 دقائق على نفس الـ contact = **اعتبر Apollo bug وأرسل alert**، لا تُنشئ 20 task.

---

## 11. Metrics — كيف نعرف أنه يعمل

### KPI Primary
```
Primary KPI:
   "% of L3+ signals that result in a human action within SLA"
   Target: > 90%
```

### KPIs Supporting
```
1. Time from open event → task created:         < 1 min (p50), < 5 min (p95)
2. Time from L3 signal → human contact:         < 4 hours (p50), < 24h (p95)
3. Time from click → call:                       < 1 hour (p50)
4. Conversion: Open Intent L4 → Meeting booked:  > 15% (target)
5. Conversion: Open Intent L3 → Meeting booked:  > 8%
6. Conversion: Open Intent L2 → Reply:           > 5%
7. False positive rate (L3+ but no interest):    < 20%
```

### Dashboard Integration
الـ Open-to-Action dashboard جديد في `dashboards/active/Open_Action_Engine.html`:
- Live feed: آخر 50 signal.
- Funnel: Opens → Tasks → Actions → Outcomes.
- Per-persona heat map.
- Per-mailbox heat (أي mailbox يأتي منها أكثر opens).

---

## 12. Migration Plan (من الحالي إلى الجديد)

### Phase 1 — Foundation (3 أيام)
- [ ] إضافة الـ 14 حقل الجديد في Notion (Contacts × 9 + Tasks × 4 + Companies × 1).
- [ ] إنشاء `scripts/scoring/open_intent_scorer.py` (dry-run only في البداية).
- [ ] تشغيل retroactive على آخر 30 يوم من opens.

### Phase 2 — Integration (7 أيام)
- [ ] إنشاء `scripts/execution/decision_fusion.py` كـ glue layer.
- [ ] تعديل `auto_tasks.py` → v4.0 يقرأ Open Intent أولاً.
- [ ] إنشاء `data/script_variants/` مع 20 variant أولية (5 personas × 4 triggers).
- [ ] تفعيل `channel_router.py v2.0` على Apollo contacts.

### Phase 3 — Live Webhooks (7 أيام)
- [ ] deploy webhook_server على Cloudflare Tunnel / Railway.
- [ ] تسجيل webhooks في Apollo admin.
- [ ] تفعيل `escalation_live --webhooks` كل 5 دقائق.

### Phase 4 — Full Activation (7 أيام)
- [ ] إنشاء `Open_Action_Engine.html` dashboard.
- [ ] ربط Slack/Telegram alerts.
- [ ] A/B test أول 20 script variants.

**Total timeline: 4 أسابيع للمحرك الكامل.**

---

## 13. الخلاصة

### ماذا يحقق هذا المحرك؟

1. **يُفعّل 7 إشارات كانت مُهدرة** (opens, multi-opens, clicks, recency, unique openers, forwards, account heat).
2. **يقلص زمن الاستجابة من 24 ساعة إلى دقائق** للـ L4.
3. **يُزوّد كل مكالمة بـ script جاهز** (لا ارتجال).
4. **يُحوّل القناة من email-only إلى channel-smart** (WA/Call/LI حسب الإشارة).
5. **يُضيف ~15% إلى Lead Score**.
6. **يُضيف ~15% إلى CPS**.
7. **يخلق feedback loop حي** لـ Messaging Agent.

### التقدير الكمّي
- **الوضع الحالي:** ~50 meeting/month من opens متعددة مهدرة.
- **الوضع الجديد (متوقع):** ~250 meeting/month من نفس الـ opens.
- **الفارق:** 200 meeting × 10% close rate × SAR 50K = **SAR 1M/month إضافية**.

### القرار
**لا يوجد investment في هذا النظام بعائد أعلى من هذا المحرك.**

**الملف التالي:** `04_AGENTS_LAYER.md` — كيف يصبح هذا المحرك Agent.
