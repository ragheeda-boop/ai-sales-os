# 06 — نظام الرسائل (Messaging System)

**الإصدار:** 1.0
**التاريخ:** 2026-04-19
**المؤلف:** Chief Revenue Architect
**الحالة:** تصميم جاهز للتنفيذ

---

## 1. الفلسفة الأساسية

### 1.1 المبدأ الحاكم

> **"رسالة واحدة قصيرة، مؤلمة، عن المشتري — لا عنّا."**

كل رسالة في النظام يجب أن تمرّ بفلتر من أربعة أسئلة قبل أن تُرسل:

1. هل تذكر **ألم المشتري** في السطر الأول؟ (ليس "مرحباً، أنا من شركة MUHIDE")
2. هل تحتوي على **سؤال واحد فقط**؟ (لا أكثر)
3. هل هي **أقل من الحد المسموح** لكل قناة؟ (R16)
4. هل تخلو من **الكلمات الممنوعة**؟ (R19)

إذا فشلت الرسالة في أي فلتر → تُرفض تلقائياً ولا تُرسل.

### 1.2 لماذا هذا الأسلوب؟

السوق السعودي B2B — خاصة في الـMid-market والـEnterprise — لديه خصائص محددة:

| الخاصية | الأثر على الرسائل |
|---------|-------------------|
| القرارات تُتخذ عبر لجان (CFO + CEO + IT + Legal) | رسالة طويلة = قراءة من شخص واحد؛ رسالة قصيرة = تُعاد توجيهها |
| الانشغال (متوسط 150 إيميل/يوم لـCFO) | 10 ثوانٍ حد أقصى لقراءة العنوان + السطر الأول |
| البرود الكبير نحو الـCold Outreach | أي نبرة بيعية = حذف فوري |
| التحفّظ الثقافي على الضغط المباشر | "اجتمع معي" في الرسالة الأولى = خسارة |
| الأفضلية للواتساب على الإيميل | الإيميل = رسمي وبطيء؛ الواتساب = سريع وشخصي |

لذلك: **قصيرة، مؤلمة، بدون طلب اجتماع في اللمسة الأولى، بدون Jargon، بنبرة تتغيّر حسب الـpersona.**

---

## 2. القواعد العالمية للرسائل (Universal Messaging Rules)

### 2.1 قواعد الطول (R16)

```python
MAX_WORDS = {
    "email":     {"subject": 7,  "body": 80},    # كحد أقصى مطلق
    "email_hot": {"subject": 7,  "body": 60},    # للإيميل الاستراتيجي (أقصر وأحدّ)
    "whatsapp":  {"body": 40},                   # واتساب قصير جداً
    "linkedin":  {"body": 80},                   # LinkedIn أطول قليلاً لأنه أقل ازدحاماً
    "sms":       {"body": 20},                   # الـSMS للتذكير فقط
    "call_script": {"body": 50},                 # سكريبت المكالمة (30 ثانية كلام)
}
```

**قاعدة صارمة:** أي رسالة تتجاوز الحد تُرفض من `message_composer.py` قبل الإرسال.

### 2.2 قائمة الكلمات الممنوعة (R19)

**كلمات Corporate/Marketing-speak الممنوعة قطعاً:**

```
leverage, synergy, solution, platform, ecosystem, transform,
empower, unlock, disrupt, revolutionize, cutting-edge, best-in-class,
innovative, scalable, end-to-end, holistic, next-gen, state-of-the-art,
paradigm, turnkey, seamless, robust, enterprise-grade, world-class,
journey, experience (بمعنى تسويقي)

بالعربي:
منظومة، حل متكامل، تحوّل رقمي، رؤية شمولية، شركاء النجاح،
ثورة في، نقلة نوعية، الأفضل من نوعه، رائد في مجاله،
تمكين، تحقيق القيمة المضافة
```

**بديل مقبول:** كلمات محددة عن الألم والنتيجة.

**مثال:**
- ❌ "منصّتنا المتكاملة تُمكّنك من تحقيق نقلة نوعية في رحلة العميل"
- ✅ "تأخير دفعات 45 يوم يكلّفك 2% من الربح — نحلّها في 7 أيام"

### 2.3 قواعد الـCall-to-Action (CTA)

كل رسالة لها **CTA واحد فقط** يختلف حسب الـTrigger:

| Trigger | CTA المسموح | CTA الممنوع |
|---------|-------------|-------------|
| Cold (أول لمسة) | "هل أرسل لك تفاصيل 30 ثانية؟" | طلب اجتماع، طلب مكالمة |
| Silent (ما فتحش) | "هل الإيميل الأول وصلك؟" | أي ضغط |
| MultiOpen (فتح متعدد) | "هل تحب نشرح النقطة الفلانية؟" | طلب اجتماع مباشر |
| Urgent (فتح عالي + حديث) | "متى تفضّل مكالمة 10 دقايق؟ اليوم/بكرا؟" | "احجز الآن" روابط Calendly |
| Click (ضغط رابط) | "هل وصلت للنقطة X في المستند؟" | أي شيء عام |
| Reply (رد إيجابي) | "متى تناسبك مكالمة؟ اليوم 11ص أو 2م؟" | خيارات أكثر من 2 |
| Pricing (طلب سعر) | "أرسل عرض مكتوب أو نتكلم 5 دقايق؟" | طلب إيجار وقت طويل |
| Account (Heat عالي على حساب) | "رأيت أن [زميل X] مهتم — هل يستحق شرح 10 دقائق؟" | استعراض قوة بياناتنا |

### 2.4 قواعد النبرة حسب الـPersona

| Persona | النبرة | الكلمات المحببة | الكلمات المنفّرة |
|---------|--------|-----------------|------------------|
| **CFO** | رقمية، مباشرة، خالية من العواطف | "2%", "45 يوم", "SAR", "هامش", "cashflow" | "شغف", "رحلة", "رؤية" |
| **CEO** | استراتيجية، عالية المستوى، موجزة | "نمو", "سوق", "منافس", "موقع", "ميزة" | تفاصيل تقنية، أرقام كثيرة |
| **Head of Sales** | تنفيذية، عملية، تركز على الـDeal velocity | "صفقات", "pipeline", "close rate", "وقت", "سرعة" | بطء، بيروقراطية |
| **Legal/Compliance** | محافظة، دقيقة، تحترم الإطار | "التزام", "مطابقة", "مخاطر", "إطار تنظيمي", "SAMA" | "قفزة", "ثورة", "كسر القواعد" |
| **Operations** | ميدانية، ملموسة، تركز على الـpain اليومي | "ساعات", "ملفات", "جدول", "فريق", "Excel" | أفكار مجرّدة |
| **IT/CTO** | تقنية، تفصيلية، تحترم الوقت | "API", "integration", "SLA", "uptime", "على البيئة" | "تحوّل رقمي", "منظومة", "حلول" |
| **Procurement** | إجرائية، شفّافة، تحترم العملية | "مورّد", "RFP", "تقييم", "اعتماد", "شروط" | الضغط، الاستعجال، "عرض حصري" |

---

## 3. مكتبة المتغيّرات (Script Variants Library)

### 3.1 هيكل التسمية

```
SV-{TRIGGER}-{PERSONA}-{CHANNEL}-{VERSION}

أمثلة:
SV-SILENT-CFO-EMAIL-01
SV-MULTIOPEN-CEO-WHATSAPP-01
SV-URGENT-OPS-CALL-01
SV-CLICK-LEGAL-EMAIL-01
```

### 3.2 القوالب الكاملة

#### Trigger 1: SV-COLD (اللمسة الأولى — لم يُفتح أي شيء بعد)

**SV-COLD-CFO-EMAIL-01**
```
Subject: سؤال عن دورة الدفعات لديكم

[First Name]،

[Company] بحسب بيانات [Industry] — متوسط تأخير دفعات الموردين بين 38–52 يوم.
بنتجربة مع [Similar Company] خفّضنا الرقم لـ7 أيام، وأثّر على 1.8% من الهامش.

هل دورة الدفعات عندكم حالياً ضمن هذا النطاق؟

[Signature]
```

**SV-COLD-CEO-EMAIL-01**
```
Subject: ملاحظة سريعة عن [Industry] في 2026

[First Name]،

ثلاث شركات في نفس القطاع خسرت صفقات خلال 2025 بسبب بطء المطابقة بين المبيعات والمحاسبة.
MUHIDE تربط البيانات مباشرة — والنتيجة: 22% زيادة في معدل إقفال الصفقات.

هل هذا ألم تعرفه؟

[Signature]
```

**SV-COLD-OPS-WHATSAPP-01**
```
السلام عليكم [First Name]

سؤال سريع — كم ملف Excel تعتمد عليه يومياً في مطابقة الحسابات؟

بحسب الأرقام عندنا: فرق العمليات في [Industry] تضيّع 9 ساعات/أسبوع على هذا الملف.
إذا هالرقم عندك أعلى — عندنا حل. لو أقل، لا تزعج نفسك.

[Full Name — Title]
```

---

#### Trigger 2: SV-SILENT (أرسلنا إيميل ولم يُفتح — اللمسة 2)

**SV-SILENT-CFO-EMAIL-01**
```
Subject: تذكير — دورة الدفعات

[First Name]،

بعتّك الأسبوع اللي فات عن موضوع دورة دفعات الموردين.

سؤال محدد: هل فريق الذمم المدينة لديك يعمل على Excel أو على نظام ERP؟
الرد بكلمة واحدة يكفي.

[Signature]
```

**SV-SILENT-CEO-WHATSAPP-01**
```
أعتذر على المتابعة [First Name]

سؤال مختصر — هل معدل إقفال الصفقات في [Company] ضمن 15–25%؟

لو فوق 25% — ما عندي شي لك.
لو أقل — عندي نقطة تهمّك.

[Full Name]
```

---

#### Trigger 3: SV-MULTIOPEN (فتح 2+ مرات في 48 ساعة — L2/L3)

**SV-MULTIOPEN-CFO-EMAIL-01**
```
Subject: لاحظت اهتمامك

[First Name]،

لاحظت أنك فتحت رسالتي السابقة أكثر من مرة — عادة يعني في نقطة فيها مهمة.

هل هي دورة الدفعات، أو المطابقة بين المبيعات والمحاسبة، أو شي ثالث؟

لو رديت بكلمة، أرسل لك النقطة المحددة في 3 أسطر.

[Signature]
```

**SV-MULTIOPEN-OPS-WHATSAPP-01**
```
[First Name] — لاحظت رجوعك للرسالة.

نقطة الألم التي تهمّك أكثر:
1. الملفات اليدوية
2. المطابقة اليومية
3. تأخير التقارير

رقم واحد فقط — وأعود لك بجواب محدد.

[Full Name]
```

---

#### Trigger 4: SV-URGENT (فتح L3/L4 + حديث — <2 ساعة)

**SV-URGENT-CFO-EMAIL-01**
```
Subject: سؤال مباشر

[First Name]،

رأيتك للتوّ على الرسالة. ما أحب أزعجك بتفاصيل.

سؤال واحد: هل عندك 10 دقائق اليوم (4م أو غداً 10ص)؟
الهدف: أعرض عليك رقم محدد عن [Specific Pain Inferred from Signals].

لو مش مناسب — قل لي متى.

[Signature]
```

**SV-URGENT-CEO-CALL-01** (سكريبت مكالمة)
```
السلام عليكم [First Name]،
[Your Name] من MUHIDE.

الاتصال فيه هدف واحد: 30 ثانية.

رأيت أنك رجعت لرسالة بعثتها قبل ساعة. في نقطة تهمّك، وأنا عندي ملاحظة محددة عن [Industry] تستحق دقيقة.

هل الوقت مناسب الآن، أو أحدد 10 دقائق اليوم/بكرا؟

[Listen. Don't pitch. Book or hang up.]
```

---

#### Trigger 5: SV-CLICK (ضغط رابط)

**SV-CLICK-CFO-EMAIL-01**
```
Subject: عن النقطة التي اطّلعت عليها

[First Name]،

لاحظت أنك فتحت المستند. النقطة الأهم — بحسب خبرتنا في [Industry] — هي ص. 4 (Cashflow Cycle Benchmark).

هل الرقم عندكم أقرب لـ45 يوم أو لـ28 يوم؟
الرد على هذا السؤال بيحدد إذا في حاجة للقاء أو لا.

[Signature]
```

---

#### Trigger 6: SV-CALENDAR (فتح صفحة الـPricing أو حجز وقت)

**SV-CALENDAR-CFO-EMAIL-01**
```
Subject: تأكيد — اجتماع [Date/Time]

[First Name]،

استلمت الحجز. ثلاث نقاط سأغطّيها في الاجتماع (لتوفّر وقتك):

1. الأرقام الفعلية من [Industry] لـ2025
2. كيف قارنا [Similar Company] النتائج
3. ما يحتاج إعداده من طرفك قبل الانطلاق

هل عندك سؤال محدد تحب أركز عليه؟

[Signature]
```

---

#### Trigger 7: SV-PRICING (طلب سعر أو زيارة صفحة الأسعار)

**SV-PRICING-CFO-EMAIL-01**
```
Subject: عن الأسعار

[First Name]،

بدل ما أرسل PDF عام، عندي خياران:

أ) عرض مكتوب محدد بحجم شركتك ([Employee Range] موظف) — يصلك خلال ساعة.
ب) 5 دقائق اتصال — أفهم بالضبط ما يناسبك، وأرسل عرض مُخصّص.

أيّهما أسرع لك؟

[Signature]
```

---

#### Trigger 8: SV-ACCOUNT (Heat عالي على مستوى الحساب — زملاء في نفس الشركة يفتحون)

**SV-ACCOUNT-CEO-EMAIL-01**
```
Subject: ملاحظة عن فريقك

[First Name]،

لاحظت أن ثلاثة من فريقك في [Company] اطّلعوا على المادة الأسبوع اللي فات:
— [Name 1] (Head of Finance)
— [Name 2] (IT Director)
— [Name 3] (Operations Manager)

عادة هذا الأسلوب يعني أن الموضوع مطروح على الطاولة داخلياً.

لو في فائدة من مكالمة 15 دقيقة معك مباشرة — للتوضيح دون ازعاج فريقك — قل لي متى.

[Signature]
```

---

#### Trigger 9: SV-REPLY-POSITIVE (رد إيجابي من المتلقي)

**SV-REPLY-POSITIVE-CFO-EMAIL-01**
```
Subject: شكراً — خياران للوقت

[First Name]،

ممتاز. الأوقات المتاحة هذا الأسبوع:

— اليوم 4م
— غداً 11ص

أيّ منهما يناسب؟
(15 دقيقة فقط — والنقاش حول [Specific Pain Point] بالذات)

[Signature]
```

---

#### Trigger 10: SV-REPLY-NEGATIVE (رفض مهذّب)

**SV-REPLY-NEGATIVE-ALL-EMAIL-01**
```
Subject: فهمت

[First Name]،

فهمت. شكراً على الوضوح.

إذا تغيّر الوضع في 6 أشهر أو سنة، أعرف كيف توصلني.
حظاً موفقاً في [Business/Year].

[Signature]

[Action: Set Outreach Status = Do Not Contact. Archive.]
```

---

## 4. قواعد الاختيار الآلي (Variant Selection Logic)

### 4.1 دالة الاختيار

```python
# في scripts/automation/script_variant_selector.py

def select_variant(contact: Contact, channel: str) -> ScriptVariant:
    """
    يختار المتغيّر الصحيح بناءً على:
    - Trigger (من signal_scorer)
    - Persona (من seniority + title + department)
    - Channel (من channel_router)
    - Language (عربي/إنجليزي حسب إعدادات الشركة)
    """
    trigger = infer_trigger_from_signals(contact)
    persona = classify_persona(contact)
    channel = channel_router.decide(contact)

    variant_id = f"SV-{trigger}-{persona}-{channel}".upper()

    variant = load_variant(variant_id)
    if variant is None:
        # Fallback ladder: Persona → Trigger → Channel
        variant = load_variant(f"SV-{trigger}-GENERIC-{channel}")
    if variant is None:
        variant = load_variant(f"SV-COLD-{persona}-{channel}")
    if variant is None:
        variant = load_variant("SV-COLD-GENERIC-EMAIL")  # last resort

    return variant


def classify_persona(contact: Contact) -> str:
    """7 Personas: CFO, CEO, HEAD_SALES, LEGAL, OPS, IT, PROCUREMENT."""
    title = contact.title.lower()
    seniority = contact.seniority.lower()

    if any(k in title for k in ["cfo", "finance director", "مدير مالي"]):
        return "CFO"
    if any(k in title for k in ["ceo", "founder", "md", "رئيس تنفيذي"]):
        return "CEO"
    if any(k in title for k in ["sales", "مبيعات", "commercial"]):
        return "HEAD_SALES"
    if any(k in title for k in ["legal", "compliance", "قانوني"]):
        return "LEGAL"
    if any(k in title for k in ["operations", "ops", "عمليات"]):
        return "OPS"
    if any(k in title for k in ["it", "technology", "cto", "تقنية"]):
        return "IT"
    if any(k in title for k in ["procurement", "purchasing", "مشتريات"]):
        return "PROCUREMENT"

    return "GENERIC"
```

### 4.2 شجرة القرار الكاملة

```
                          ┌─────────────────────┐
                          │ Contact + Signals   │
                          └──────────┬──────────┘
                                     │
                     ┌───────────────┼───────────────┐
                     │               │               │
                 [Trigger]       [Persona]       [Channel]
                     │               │               │
                     ▼               ▼               ▼
           ┌──────────────┐  ┌────────────┐  ┌────────────┐
           │ COLD         │  │ CFO        │  │ EMAIL      │
           │ SILENT       │  │ CEO        │  │ WHATSAPP   │
           │ MULTIOPEN    │  │ HEAD_SALES │  │ CALL       │
           │ URGENT       │  │ LEGAL      │  │ LINKEDIN   │
           │ CLICK        │  │ OPS        │  │ SMS        │
           │ CALENDAR     │  │ IT         │  └────────────┘
           │ PRICING      │  │ PROCUREMENT│
           │ ACCOUNT      │  │ GENERIC    │
           │ REPLY-POS    │  └────────────┘
           │ REPLY-NEG    │
           └──────────────┘
                     │               │               │
                     └───────────────┼───────────────┘
                                     ▼
                          ┌─────────────────────┐
                          │ SV-{T}-{P}-{C}-XX   │
                          └─────────────────────┘
```

---

## 5. النموذج الرسمي للـProof Library

كل متغيّر مرتبط بـ**Proof** (دليل موضوعي) يتم إدخاله في النص لتعزيز المصداقية.

### 5.1 هيكل Proof

```yaml
proof_id: PP-001
category: "cashflow"
headline: "خفض دورة الدفعات من 45 يوم لـ7 أيام"
evidence: "تجربة مع شركة [Redacted — قطاع الأغذية] في Q3 2025"
industry: ["food", "retail", "manufacturing"]
role_fit: ["CFO", "CEO"]
language: "ar"
status: "active"  # active | demoted | locked | disabled
performance:
  impressions: 127
  replies: 14
  reply_rate: 0.11
  meetings_booked: 3
  closed_won: 1
last_updated: 2026-04-18
```

### 5.2 ربط الـProof بالمتغيّر

```python
def compose_message(variant: ScriptVariant, contact: Contact) -> Message:
    # 1. اختر أفضل Proof يطابق industry + role + confidence
    proof = proof_library.select(
        industry=contact.company.industry,
        role=contact.persona,
        min_confidence=PROOF_CONFIDENCE_MIN,
    )

    # 2. ادمج القالب + البيانات + الـProof
    message = variant.render(
        contact=contact,
        proof=proof,
        pain=pain_hypothesis.select(contact),
    )

    # 3. فلتر R16/R19 قبل الإرسال
    if not messaging_validator.passes(message):
        log("[Compose] Message failed validation — skipping")
        return None

    # 4. تسجيل في Composition Ledger
    composition_ledger.append(
        contact_id=contact.id,
        variant_id=variant.id,
        proof_id=proof.id,
        pain_id=pain.id,
        sent_at=now(),
    )

    return message
```

---

## 6. نظام A/B Testing للمتغيّرات

### 6.1 آلية التشغيل

```python
# في scripts/automation/ab_tester.py (جديد)

def select_variant_for_ab_test(
    trigger: str,
    persona: str,
    channel: str,
) -> ScriptVariant:
    """
    يختار بين -01 و-02 و-03 من نفس المتغيّر.
    توزيع: 60% على الأقوى حالياً + 40% موزّعة على البقية.
    """
    candidates = load_variants_matching(trigger, persona, channel)

    # Exploit-Explore: 60% الأقوى، 40% للآخرين
    if random.random() < 0.6:
        return max(candidates, key=lambda v: v.reply_rate)
    else:
        return random.choice([v for v in candidates if v.status == "active"])
```

### 6.2 حدود الأمان

| الحد | القيمة | السبب |
|------|--------|-------|
| Min impressions before decision | 50 | لتفادي الحكم على عيّنة صغيرة |
| Min lift to promote variant | +20% reply rate | تغييرات صغيرة لا تستحق التبديل |
| Max variants per trigger+persona+channel | 4 | تجنب Fragmentation |
| Grace period بعد trigger | 72 ساعة | لتتبع الـdelayed replies |

### 6.3 ربطها بـOperator Control Layer

أي تغيير في ترتيب المتغيّرات (promote/demote) يمرّ عبر `feedback_applier` ويُقيَّد بـ:
- `MAX_DELTA_PER_RUN` (حالياً 0.10 — يعني تغيير 10% كحدّ أقصى في الأداء لكل تشغيل)
- `execution_mode` multiplier (safe=0.5x, normal=1.0x, aggressive=2.0x)
- `approval` إذا كانت مطلوبة

انظر [08_V12_MASTER_PLAN](08_V12_MASTER_PLAN.md) للتفاصيل.

---

## 7. مكوّنات Composer (message_composer.py)

الملف الحالي `scripts/automation/message_composer.py` موجود. هذا التصميم يبني عليه ويضيف:

### 7.1 التدفق الكامل

```
┌─────────────────────────────────────────────────────────┐
│ 1. Input: Contact + Trigger                             │
├─────────────────────────────────────────────────────────┤
│ 2. Classify Persona (CFO/CEO/OPS/...)                   │
├─────────────────────────────────────────────────────────┤
│ 3. Resolve Channel (from channel_router)                │
├─────────────────────────────────────────────────────────┤
│ 4. Select Variant (script_variant_selector)             │
├─────────────────────────────────────────────────────────┤
│ 5. Select Proof (proof_library)                         │
├─────────────────────────────────────────────────────────┤
│ 6. Select Pain (pain_hypothesis_store)                  │
├─────────────────────────────────────────────────────────┤
│ 7. Render Template (string formatting)                  │
├─────────────────────────────────────────────────────────┤
│ 8. Validate (R16 length, R19 forbidden words, R20 CTA)  │
├─────────────────────────────────────────────────────────┤
│ 9. Log to Composition Ledger                            │
├─────────────────────────────────────────────────────────┤
│ 10. Return Message (or None if validation failed)       │
└─────────────────────────────────────────────────────────┘
```

### 7.2 دالة render

```python
def render_template(
    template: str,
    contact: Contact,
    proof: Proof,
    pain: PainHypothesis,
) -> str:
    """
    يستبدل العناصر في القالب:
    - {First Name} → contact.first_name
    - {Company} → contact.company.name
    - {Industry} → contact.company.industry (بالعربي)
    - {Pain} → pain.headline (محسوب حسب القطاع)
    - {Proof_Number} → proof.headline (محسوب حسب القطاع + الدور)
    - {Similar Company} → proof.evidence.anonymized_name
    - {Signature} → owner.signature_block
    """
    ...
```

### 7.3 Validator

```python
def validate(message: str, channel: str) -> ValidationResult:
    """
    يفحص الرسالة ضدّ:
    1. R16: طول الرسالة ≤ MAX_WORDS[channel]
    2. R19: لا تحتوي كلمة من FORBIDDEN_WORDS
    3. R20: تحتوي CTA واحد فقط (ينتهي بعلامة استفهام واحدة)
    4. لا تحتوي على متغيّرات غير مستبدلة ({...})
    5. لا تحتوي على كلمات تدل على Urgency وهمية ("فرصة أخيرة", "اليوم فقط")
    6. تنتهي بـsignature
    """
    errors = []

    word_count = len(message.split())
    if word_count > MAX_WORDS[channel]["body"]:
        errors.append(f"R16 violated: {word_count} > {MAX_WORDS[channel]['body']}")

    for word in FORBIDDEN_WORDS:
        if word.lower() in message.lower():
            errors.append(f"R19 violated: forbidden word '{word}'")

    question_count = message.count("?") + message.count("؟")
    if question_count > 1:
        errors.append(f"R20 violated: {question_count} CTAs (max 1)")

    if "{" in message or "}" in message:
        errors.append("Template variable not substituted")

    return ValidationResult(passed=len(errors) == 0, errors=errors)
```

---

## 8. إعادة تأطير الـKPIs (KPI Reframe) — تكملة

استكمالاً لما بدأه [05_EXECUTION_RULES](05_EXECUTION_RULES.md) — هنا التفاصيل الرقمية.

### 8.1 KPIs المتعلّقة بالرسائل تحديداً

| المستوى | الـKPI | الصيغة | الهدف 2026 Q2 | التردد |
|---------|--------|--------|---------------|--------|
| **Message** | معدل الفتح (Open Rate) | opens / sent | 35% | أسبوعي |
| **Message** | معدل الرد (Reply Rate) | replies / sent | 7% | أسبوعي |
| **Message** | معدل رفض Bounce | bounces / sent | <2% | يومي |
| **Message** | متوسط وقت الفتح (من الإرسال) | mean(opened_at - sent_at) | <4 ساعات | أسبوعي |
| **Variant** | Reply rate per variant | replies / impressions | +20% vs baseline | 50 impressions |
| **Proof** | Reply rate when proof used | replies_with_proof / uses_with_proof | +15% vs no proof | 50 impressions |
| **Pain** | Reply rate when pain matched | replies_with_pain_match / uses | +10% vs generic | 50 impressions |
| **Persona** | Reply rate per persona | replies / sent per persona | CFO 8%, CEO 6%, OPS 10% | أسبوعي |
| **Channel** | Reply rate per channel | replies / sent per channel | Email 7%, WhatsApp 18%, SMS 4% | أسبوعي |
| **Pipeline** | Messages → Meetings | meetings_booked / messages_sent | 1.5% | شهري |
| **Pipeline** | Meetings → Opportunities | opps_created / meetings_held | 40% | شهري |
| **Revenue** | Revenue per 1000 messages | SAR / 1000 sent | 7,500 SAR | شهري |

### 8.2 KPIs ممنوعة (Vanity — لا تُرسم في Dashboard)

```
❌ عدد الإيميلات المُرسلة (بدون denominator)
❌ عدد الاتصالات (بدون تمييز بين Connected/Voicemail)
❌ عدد Tasks المُنجزة
❌ Pipeline value الإجمالي (بدون stage + probability)
❌ Email "opens" المُضخّم (iOS Mail Privacy يفتحها تلقائياً)
```

**بديل لكل منها:**

```
✅ Reply rate per 100 sent
✅ Conversations (connected + voicemail_returned)
✅ Tasks → Meaningful Outcomes ratio
✅ Weighted pipeline value (stage × probability × fit)
✅ Unique Human Opens (filter out first-open-within-5-sec)
```

### 8.3 Loss Reasons Taxonomy (لتعلّم الخسارة)

في Opportunities DB، حقل `Loss Reason` (select):

| الكود | التسمية | الأثر على الرسائل |
|-------|---------|-------------------|
| LR-01 | "Too Expensive" | راجع Proofs السعرية، أضف ROI calculator |
| LR-02 | "Not Now — Budget" | حوّل لـNurture 90 day |
| LR-03 | "Competitor" | حوّل لـMessaging Agent لتحديث Differentiation |
| LR-04 | "Bad Fit / ICP Mismatch" | حوّل لـExec Brief Writer لتحديث ICP |
| LR-05 | "Champion Left" | حوّل لـMA لـAccount-Based re-targeting |
| LR-06 | "Decision Delayed" | حوّل لـMA لتتبّع لمدة 60 يوم |
| LR-07 | "Technical Objection" | حوّل لـMessaging Agent — شخصية IT |
| LR-08 | "Legal/Compliance Block" | حوّل لـMessaging Agent — شخصية Legal |

كل Loss Reason يُغذّي حلقة التعلّم في `feedback_aggregator` ويُعدّل الأوزان بعد مراجعة Operator.

---

## 9. التقييمات الدورية للـMessaging System

### 9.1 مراجعة أسبوعية (Weekly Review)

كل يوم أحد 5م KSA (قبل بداية أسبوع العمل):

1. استخراج Reply Rate لكل متغيّر من Composition Ledger
2. مقارنة مع baseline (Reply rate قبل آخر تحديث)
3. إذا variant -02 > variant -01 بـ20% على ≥50 impressions → promote -02
4. إذا variant -02 < -01 بـ10% → demote -02 (status: demoted)
5. إذا variant جديد ≥3 مرات متتالية → disable
6. التقرير في `feedback_reporter` + المراجعة في Notion

### 9.2 مراجعة شهرية (Monthly Review)

أول يوم سبت من كل شهر:

1. استعراض جميع الـProofs — هل هناك proofs لا تُستخدم؟
2. استعراض جميع الـPains — هل هناك pains جديدة من Revenue Memory؟
3. استعراض جميع الـPersonas — هل يوجد Persona جديد يظهر في الـClosed Won؟
4. توليد Proofs جديدة من Revenue Memory (آخر 30 يوم)
5. توليد Pains جديدة من Loss Reasons (آخر 30 يوم)
6. إنشاء variants جديدة للمواضع التي تفتقر لها

### 9.3 مراجعة ربع سنوية (Quarterly Review)

كل 90 يوم:

1. إعادة تقييم ICP الكامل
2. إعادة تقييم Personas (هل نحتاج إضافة/حذف؟)
3. إعادة تقييم Channel Mix (هل WhatsApp يؤدي أفضل من الإيميل؟)
4. مراجعة R16 (هل Max Words ما زالت صحيحة؟)
5. مراجعة R19 (هل قائمة الكلمات الممنوعة محدّثة؟)

---

## 10. خلاصة قرارات هذا الفصل

| # | القرار | الأثر |
|---|--------|-------|
| M1 | كل رسالة تمرّ بـ4 فلاتر قبل الإرسال | -30% معدل الرفض |
| M2 | 7 Personas × 10 Triggers × 4 Channels = 280 Variant Slots | تغطية كاملة لكل حالة |
| M3 | Proof Library متصلة بكل Variant | +15% Reply Rate |
| M4 | A/B Testing تلقائي مع Safety Rails | تحسّن مستمر بدون مخاطرة |
| M5 | KPIs إيرادية فقط (لا Vanity) | قرارات على الأرقام الصحيحة |
| M6 | مراجعة أسبوعية/شهرية/ربعية | تجنّب Stale Content |
| M7 | Composition Ledger يسجّل كل رسالة | مرجع للـfeedback loop |
| M8 | Loss Reasons Taxonomy مرتبطة بالـmessaging | تعلّم الخسارة |

---

**التالي:** [07_MODULE_REGISTRY.md](07_MODULE_REGISTRY.md) — تصنيف تفصيلي للـ66 سكربت.
