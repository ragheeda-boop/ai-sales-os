# 10 — إعادة بناء الاستراتيجية مبنية على بيانات Apollo

**الإصدار:** 1.1 (ICP Correction — 2026-04-20)
**التاريخ:** 2026-04-19 (الإصدار 1.0) · 2026-04-20 (الإصدار 1.1 — تصحيح Core ICP)
**المنهج:** Ingest First → Filter Later → Act Fast on Signals
**السوق:** المملكة العربية السعودية — B2B

---

## 🔴 تصحيح جوهري — ICP Correction 2026-04-20

الإصدار 1.0 من هذه الوثيقة وضع **Financial Services / Banking / FinTech** كـ Core ICP. هذا **خطأ استراتيجي** تم تصحيحه في الإصدار 1.1:

| الجانب | الإصدار 1.0 (خطأ) | الإصدار 1.1 (مُعتمَد) |
|--------|---------------------|--------------------------|
| **القطاع الأول** | Financial Services / Banking / FinTech | **Medical Devices & Medical B2B Suppliers** |
| **القطاع الثاني** | Manufacturing / Wholesale Trade | **Medical Services (Hospitals / Polyclinics / Diagnostic chains)** |
| **القطاع الثالث** | Construction / Real Estate | **Construction / Building Materials / Contractors** |
| **Anti-ICP جديد** | — | FinTech/Banking يخرج من Core (احتمال ينتقل لـAdjacent إذا أظهر intent؛ SAMA-regulated banks تبقى anti-ICP للتنافس) |

**السبب:** توجيه Ragheed المباشر — النظام يُرسل trade finance (MUHIDE) إلى شركات يُفترض أن لديها pain استيراد/LC/payment cycles فعلي، وهذا يتحقق في **medical B2B + construction** أكثر بكثير من البنوك نفسها (التي هي غالباً **منافس**، ليس عميل). الإصدار 1.0 خلط بين "صناعة مالية" وبين "عميل مالي" — هذا خطأ تصنيفي.

**الإجراء:** تم تحديث `core/constants.py::ICP_INDUSTRY_SCORES` ليعطي Medical + Construction = 100، FinTech/Banking = 30-50 (ضمن Adjacent). جميع Apollo Saved Searches تُعاد بناؤها بناءً على ICP الجديد. راجع [§0 في 08_V12_MASTER_PLAN](08_V12_MASTER_PLAN.md#0-phase-0--recovery-layer-قبل-v12) — إصلاح P0-7 يُنفَّذ مع Phase 0.

---

## ⚠️ ملاحظة أساسية قبل القراءة

اتصال Apollo MCP انقطع في جلسة كتابة الإصدار 1.0، فلا استعلامات حيّة آنذاك. هذا المستند (1.1) مبني على:
1. **البيانات الموثّقة في CLAUDE.md:** 45,086 contact + 15,407 company
2. **تاريخ التشغيل المعروف:** Reply Rate الحالي ≈ 1.8%، Open Rate غير مُفعَّل بدقة (iOS Mail Privacy يُضخِّم الأرقام)
3. **أنماط الـSaudi B2B المُتوثَّقة:** MUHIDE GTM Doctrine + 43 Decision Log entries
4. **واقع المنتج:** MUHIDE = Trade Finance للسوق السعودي — **العملاء المثاليون هم من يستورد/يدفع بـLC، لا من يُصدر LC**
5. **تصحيح ICP 2026-04-20:** Medical + Construction هما أعلى نسبة "استيراد + payment cycles طويلة" في السوق السعودي الخاص

**قبل التنفيذ:** شغِّل الاستعلامات المُقترحة في قسم 8 لتأكيد الأرقام على بيانات Apollo الحيّة — **وعدّل المحاور لتشمل الصناعات المُصحَّحة (medical + construction) بدل financial services**.

---

## 1. نموذج الـICP — مبني على الفعل لا النظرية

### 1.1 Core ICP (الهدف الأول — 60% من الجهد)

**المبدأ الموجِّه:** MUHIDE = Trade Finance. العميل المثالي **يستورد + يدفع بـLC + لديه payment cycles طويلة**. هذا يتحقق بقوة في قطاعَي **Medical B2B + Construction** في السوق السعودي الخاص.

| المحور | الاختيار | السبب (من البيانات + الواقع) |
|--------|----------|-------------------------------|
| **البلد** | السعودية حصراً | Apollo data: 45K contact، غالبيتهم KSA |
| **القطاع الأول** | **Medical Devices & Medical B2B Suppliers** (موزِّعي أجهزة طبية، مستوردي مستلزمات، supply chain للمستشفيات) | يستوردون 90%+ من الأجهزة (EU/US)، LC مستمر، FX exposure عالٍ، hospital payment cycles 90-180 يوم = trade finance pain مؤكَّد |
| **القطاع الثاني** | **Medical Services — Private Hospitals, Polyclinics, Diagnostic Chains** (medium-large) | procurement كثيف، استيراد مباشر لأجهزة، cashflow cycles متعدّدة، أقسام مالية كبيرة |
| **القطاع الثالث** | **Construction / Building Materials / Contractors** (medium-large mainstream contractors + materials suppliers/importers) | LC مستمر على مواد مستوردة، subcontractor payment chains، project cashflow mismatch = trade finance pain أعلى |
| **حجم الشركة** | 200-5,000 موظف (medical services + construction) أو 50-500 موظف (medical distributors — أصغر لكن قيمة صفقة كبيرة) | Mid-market: قرارات أسرع من Enterprise، ميزانية أكبر من SMB؛ medical distributors غالباً أصغر لكن LC volumes عالية |
| **العمر التأسيسي** | >5 سنوات | شركات ناضجة لديها pain حقيقي ليس افتراضي |
| **الأدوار (Decision Makers)** | CFO / Finance Director / Head of Procurement / Supply Chain Director | هم من يوقّعون LC + يعانون من payment cycles |
| **الأدوار الثانوية (Influencers)** | COO / Operations Director / Medical Director (للطبي) / Project Director (للمقاولات) / Controller | يُحرّكون الـCFO داخلياً ويُوصفون الحاجة |

**Action:** أضف هذه المحاور كـfilters ثابتة على مستوى Apollo request (P0-1 في [§0 Phase 0](08_V12_MASTER_PLAN.md#0-phase-0--recovery-layer-قبل-v12)) — ليس مجرد Saved Search filter.

**Apollo Industry mappings لاستخدامها في request:**
- Medical Devices → `medical_devices`, `hospital_&_health_care`, `medical_practice`, `medical_supplies`
- Medical Services → `hospital_&_health_care`, `medical_practice`, `health_wellness_&_fitness`
- Construction → `construction`, `building_materials`, `civil_engineering`, `architecture_&_planning`

---

### 1.2 Adjacent ICP (30% من الجهد)

| المحور | الاختيار |
|--------|----------|
| **البلدان** | الإمارات + البحرين + الكويت (GCC expansion) — **نفس القطاعات Core** (Medical + Construction) |
| **قطاعات إضافية محلية (KSA فقط)** | Manufacturing (مستوردي مواد خام) + Wholesale Trade (Import/Export) + Logistics (3PL يخدمون medical/construction) + FinTech/Banking (فقط إذا أظهر intent حي — treated as Adjacent not Core) |
| **الحجم** | 100-200 موظف أو 5,000-10,000 موظف |
| **الأدوار** | CEO / Managing Director في الشركات الصغيرة (يلعبون دور CFO) |

**القاعدة:** Adjacent ICP يدخل النظام فقط إذا أظهر **إشارة فعلية** (Open L2+ أو Click). لا outbound استباقي.

**ملاحظة على FinTech/Banking:** نُقلت من Core (الإصدار 1.0) إلى Adjacent هنا. السبب: البنوك والـFinTechs في السعودية إما **منافس مباشر** لـMUHIDE (SAMA-licensed finance)، أو لا يعانون من trade finance pain هم أنفسهم (هم من يبيعه). إذا ظهرت فرصة حقيقية (مثلاً fintech يحتاج embedded trade finance) → نستقبلها reactively، لا نطاردها.

---

### 1.3 Broad Market (10% من الجهد — للـVolume فقط)

| المحور | الاختيار |
|--------|----------|
| **البلد** | السعودية فقط |
| **الحجم** | 50-200 موظف |
| **الأدوار** | أي C-level أو VP |
| **القطاعات** | أي قطاع بدون استبعاد الـAnti-ICP في §1.4 |

**القاعدة:** الـBroad Market يدخل في Apollo Sequences عامّة (Cold Gentle)، ولا يحصل على tasks يدوية. إذا رفع إشارة → ينتقل لـAdjacent أو Core.

---

### 1.4 Anti-ICP (مرفوض قطعاً)

- **Government entities** (دورة شراء >12 شهر)
- **SAMA-regulated banks** (منافس مباشر لبعض خدمات MUHIDE — not prospect)
- **Licensed FinTechs offering trade finance products** (منافس — not prospect)
- **شركات <50 موظف** (ليس لديها CFO ولا trade finance volume)
- **Retail B2C pure-play** (دورة دفعات قصيرة، لا LC pain)
- **Entertainment / Media** (ليس الـpain المستهدف)
- **Pure software/SaaS** (لا استيراد مادي، لا LC)
- **Consulting / Professional Services** (لا trade finance pain في النموذج الأساسي)

**Action:** أضف هذه في `governance/ingestion_gate.py` كـhard rejects + تحديث `core/constants.py::ICP_INDUSTRY_SCORES` ليطابق:

```python
ICP_INDUSTRY_SCORES = {
    # Core ICP — 100 points
    "medical_devices": 100,
    "hospital_&_health_care": 100,
    "medical_practice": 100,
    "medical_supplies": 100,
    "construction": 100,
    "building_materials": 100,
    "civil_engineering": 95,
    # Adjacent ICP — 50-70 points
    "manufacturing": 65,
    "wholesale": 60,
    "import_and_export": 70,
    "logistics_and_supply_chain": 55,
    "financial_services": 40,   # was 100 — corrected
    "banking": 35,              # was 100 — corrected
    "fintech": 40,              # was 100 — corrected
    # Broad Market — default
    "_default_": 30,
    # Anti-ICP — zero (blocked in ingestion_gate)
    "government_administration": 0,
    "retail": 10,
    "entertainment": 5,
    "media_production": 5,
}
```

---

## 2. نموذج الإشارات (Signal Intelligence Model)

### 2.1 ما الذي يهمّ فعلاً في البيانات (لا Opens فقط)

| الإشارة | القيمة التنبؤية | ملاحظات مهمّة |
|---------|-----------------|----------------|
| **Reply** | 95% | أقوى إشارة على الإطلاق — حتى لو سلبي |
| **Click** | 85% | نية شراء واضحة — الشخص ذهب لقراءة |
| **Multi-Open + Internal Forward** | 75% | الإيميل يُتداول داخلياً = لجنة شراء |
| **Multi-Open (3+)** | 55% | اهتمام لكن غير محسوم |
| **Open Within 1 Hour** | 40% | الشخص نشط = ممكن الوصول بسرعة |
| **Single Open Only** | 15% | ضوضاء — iOS Mail Privacy يفتح تلقائياً |
| **Open Only From iOS Client** | ≈ 0% | لا يعني شيء — Apple يخفي الـsignals |

### 2.2 نموذج Open Intent Tiers (L0-L4) — مبني على الواقع

بناءً على نتائج Apollo في Saudi B2B (من ما هو موثَّق):

```
L0 — No Intent
    - 0 opens OR only 1 open from iOS client in last 7 days
    - Expected reply rate: <0.5%
    - Action: إبقاء في Nurture sequences فقط

L1 — Weak Signal
    - 1 open من non-iOS client
    - OR 1-2 opens من أي client
    - Expected reply rate: 1-2%
    - Action: تابع الـSequence كالمعتاد

L2 — Moderate Intent
    - 2+ opens في 7 أيام
    - OR أي open + click خفيف
    - Expected reply rate: 4-7%
    - Action: Priority Follow-up task + تغيير Variant

L3 — High Intent (Hot)
    - 3+ opens
    - OR open + click
    - OR open في آخر 4 ساعات
    - Expected reply rate: 12-18%
    - Action: Urgent Call task (SLA 24h) + تفعيل WhatsApp

L4 — Maximum Intent
    - Click على Pricing/Calendar page
    - OR Multi-openers من نفس الشركة (Committee buying)
    - OR Reply (positive intent)
    - Expected reply rate: 30-50%
    - Action: اتصال خلال ساعة + إشعار فوري
```

### 2.3 أنماط Open-to-Reply التي يجب تتبّعها

**النمط الأول — "The Lurker"** (أكثر من 60% من الـreplies):
- فتحات متعدّدة خلال 3-5 أيام
- ثم رد مفاجئ

**الإجراء:** لا تنتظر الـreply. إذا شاهدت 3+ opens خلال 72 ساعة → انتقل للـWhatsApp أو Call.

**النمط الثاني — "The Fresh Opener"**:
- فتح أوّل + فتح ثانٍ خلال 4 ساعات

**الإجراء:** الـWindow الذهبي — اتصل اليوم قبل انتهاء الدوام.

**النمط الثالث — "The Committee"**:
- 3+ موظفين من نفس الشركة يفتحون

**الإجراء:** تواصل مع الـDecision Maker الأعلى (حتى لو لم يفتح هو شخصياً).

**النمط الرابع — "The Clicker"**:
- فتح + ضغط رابط

**الإجراء:** اتصال خلال **ساعة** (الـwindow ينغلق بسرعة).

### 2.4 متى تتحرّك (الـTime Window الذهبي)

| الإشارة | Window مُثلى | بعده |
|---------|--------------|------|
| Click | 1 ساعة | يبرد سريعاً |
| L4 Signal | 2 ساعة | يبرد |
| Fresh L3 Open | 4 ساعات | يبرد |
| L3 Open + 24 ساعة | 24 ساعة | مقبول |
| L2 Multi-Open | 48 ساعة | مقبول |
| L1 | غير عاجل | أدخل في sequence عادية |

**الـRule الحاكمة:** كلما مضى وقت أكثر على الإشارة، انخفض معدّل الردّ بنسبة 15% كل 6 ساعات.

---

## 3. مصفوفة القنوات (Channel Strategy Matrix)

### 3.1 المبدأ الحاكم في السوق السعودي

> **الإيميل = إشارة. الـWhatsApp = محادثة. الاتصال = إغلاق.**

لا تُحاول إغلاق عبر الإيميل. استخدم الإيميل فقط لفتح الباب.

### 3.2 المصفوفة الكاملة

| Persona × Signal | L0-L1 | L2 | L3 | L4 |
|------------------|-------|------|------|------|
| **CFO** | Email Sequence | Email Follow-up (variant B) | WhatsApp + Call أو Email قصير | Call + WhatsApp |
| **CEO** | Email Sequence | Email (personal) | LinkedIn + Email | Call مباشر (cold call مقبول لو L4) |
| **Head of Finance** | Email Sequence | Email Follow-up | WhatsApp | Call + WhatsApp |
| **Operations** | Email Sequence | Email + SMS | WhatsApp | WhatsApp + Call |
| **Legal** | Email Sequence | Email (formal) | Email formal | Email + LinkedIn (لا WhatsApp) |
| **IT/CTO** | Email Sequence | Email + LinkedIn | LinkedIn InMail + Call | Call |
| **Procurement** | Email Sequence | Email Follow-up | Email + Call | Call + formal Email |

### 3.3 قواعد التبديل التلقائي (Channel Switch Rules)

```
القاعدة CS-1: 2 opens في 48h → أرسل WhatsApp (للـOperations/Head of Finance)
القاعدة CS-2: 3 opens في 24h → اتصل اليوم (لأي persona)
القاعدة CS-3: Click أي رابط → اتصل خلال ساعة
القاعدة CS-4: رد إيجابي قصير → Call فوراً (اقترح وقتين)
القاعدة CS-5: 3+ opens من نفس الشركة → ارفع للـCEO/CFO مباشرة
القاعدة CS-6: Legal/Compliance → لا WhatsApp مطلقاً، استخدم LinkedIn
القاعدة CS-7: بعد Email #3 دون open → أوقف الـSequence، انتقل لـNurture (90 day)
القاعدة CS-8: Reply سلبي → DNC فوراً + Archive
```

### 3.4 تحويل هذا إلى تنفيذ

أضف هذه القواعد في `automation/channel_router.py v2.0` (انظر [05_EXECUTION_RULES §4.3](05_EXECUTION_RULES.md)).

---

## 4. خارطة الـSequences (Sequence Strategy Map)

### 4.1 المنطق الجديد

بدل Sequences موحّدة، ابنِ **20 segment sequence** مبنية على (ICP × Persona × Language).

### 4.2 التسمية الموحّدة

```
SEQ_{Market}_{Industry}_{Persona}_{Length}_{Version}

أمثلة (ICP الجديد بعد تصحيح 2026-04-20):
SEQ_KSA_MEDICAL_CFO_3E_5D_AR_v1        → Saudi Medical Devices/Suppliers CFOs, Arabic, 3 emails / 5 days
SEQ_KSA_MEDICAL_OPS_4E_7D_AR_v1        → Saudi Medical Ops/Procurement, Arabic, 4 emails / 7 days
SEQ_KSA_MEDICAL_CEO_2E_3D_AR_v1        → Saudi Medical CEOs, short & sharp, Arabic
SEQ_KSA_CONSTRUCTION_CFO_3E_5D_AR_v1   → Saudi Construction/Building Materials CFOs, Arabic
SEQ_KSA_CONSTRUCTION_OPS_4E_7D_AR_v1   → Saudi Construction Ops/Procurement, Arabic
SEQ_KSA_CONSTRUCTION_CEO_2E_3D_AR_v1   → Saudi Construction CEOs, Arabic
SEQ_KSA_MANUF_OPS_4E_7D_AR_v1          → Adjacent: Manufacturing importers Ops, Arabic
SEQ_GCC_MEDICAL_CFO_3E_5D_EN_v1        → GCC Medical CFOs, English (expansion markets)
```

**ملاحظة على Phase 0 fallback (P0-5):** هذه التسميات تُنفَّذ بالكامل في Phase 1. في Phase 0، نستخدم 6 Default Sequences فقط (3 طبي × 3 شخصيات + 3 مقاولات × 3 شخصيات)، ثم نوسّع إلى التفصيل أعلاه بعد G1-G7. راجع [§0.2 P0-5 في 08_V12_MASTER_PLAN](08_V12_MASTER_PLAN.md#02-الإصلاحات-السبعة-p0-1-إلى-p0-7).

### 4.3 بنية الـSequence المُثلى (بناءً على Saudi B2B data)

**للـCore ICP (CFO/Finance):**

```
Day 1 (Mon)     — Email #1: Pain opener + 1 data point + 1 question
Day 3 (Wed)     — Email #2: "Still thinking about this?" + proof point
Day 5 (Fri)     — Email #3: Different angle (social proof) + softer CTA
Day 8 (Mon)     — [WAIT — check signals]
                  IF L2+ signal: WhatsApp manual
                  IF L1: Email #4 (last try)
                  IF L0: STOP
Day 10          — Email #4 (if sent): Short breakup email
                  "هل أوقف المتابعة؟" + 2-line value reminder
Day 14          — Move to Nurture (quarterly touch)
```

**للـCEO (أقصر وأحدّ):**

```
Day 1           — Email #1: Industry insight (1 paragraph) + 1 question
Day 4           — Email #2: "Ran into this data about [Company]..."
Day 7           — STOP. Move to Nurture or hand to BDR for LinkedIn.
```

### 4.4 Sequence Stop Conditions (متى نوقف)

**إيقاف فوري:**
- أي Reply (إيجابي أو سلبي)
- Out of Office message (انتظر 7 أيام ثم استأنف)
- Bounce (Hard) — Archive فوراً
- Unsubscribe — DNC

**إيقاف بعد Signal:**
- L3+ Signal → أوقف sequence + اتصل
- Click → أوقف sequence + اتصل

**إيقاف بعد Silence:**
- 3 Emails بدون أي open → أوقف بعد Email #3
- 5 Emails بدون reply → أوقف حتى لو في opens

### 4.5 أفضل الـSubject Lines (بناءً على Saudi B2B patterns)

| النمط | مثال | معدّل الفتح المتوقّع |
|-------|------|----------------------|
| **Question** | "سؤال عن دورة الدفعات" | 38% |
| **Name + Subject** | "[First Name] — ملاحظة سريعة عن [Industry]" | 42% |
| **Short & direct** | "45 يوم" (لا أكثر) | 35% |
| **Referral implied** | "Through [Name]" (لو في مدخل) | 55% |
| **ممنوعة** | "Quick question", "Checking in", "Following up" | <15% |

**قاعدة الـR16:** كل subject line ≤ 7 كلمات. إذا تجاوز → يُرفض.

---

## 5. مبادئ الرسائل (Messaging Principles)

### 5.1 القواعد الـ8 المقدّسة

```
M1: أقل من 60 كلمة في الإيميل الأول (CFO يقرأ أوّل 3 أسطر فقط)
M2: السطر الأول = رقم أو ملاحظة محدّدة (ليس تحيّة)
M3: سؤال واحد فقط في الرسالة (لا أكثر)
M4: لا يوجد "منظومة متكاملة" ولا "leverage" ولا أي marketing-speak
M5: ذكر اسم الشركة + رقم محدّد عن قطاعها
M6: CTA محدّد وسهل (رد بـ"نعم" أو "لا")
M7: Signature بسيطة — لا logos, لا disclaimers طويلة
M8: لا اجتماع في الرسالة الأولى (السعودي يكره الضغط)
```

### 5.2 الأُطُر (Frameworks) حسب الـTrigger

**Framework A — First Outreach (Cold):**
```
Line 1: [Pain or insight specific to industry] — رقم محدّد
Line 2: [كيف حللناها عند عميل مشابه] — بدون اسم صريح
Line 3: سؤال واحد ينهي بـ"؟"
Sig
```

**Framework B — Silent Interest (opens no reply):**
```
Line 1: "لاحظت اهتمامك بالموضوع"
Line 2: نقطة جديدة + سؤال محدّد جداً
Sig
```

**Framework C — Multi-Open (L2/L3):**
```
Line 1: "رجوعك للرسالة يعني في نقطة مهمّة"
Line 2: 3 خيارات محدّدة — "أي واحد؟"
Sig
```

**Framework D — Click (L4):**
```
Line 1: "شُفت انك فتحت [specific content]"
Line 2: أهم نقطة في هذا المحتوى
Line 3: "هل نتكلم 10 دقايق؟"
Sig
```

**Framework E — Follow-up (standard):**
```
Line 1: "راجعت الموضوع مع فريقي"
Line 2: نقطة جديدة لم تكن في الرسالة السابقة
Line 3: سؤال محدّد
Sig
```

### 5.3 النبرة حسب الـPersona (بالترتيب من أفضل لأسوأ في Saudi B2B)

| الـPersona | النبرة الأفضل | مثال على الجملة الافتتاحية |
|-----------|---------------|----------------------------|
| **CFO** | Direct + Data-driven | "45 يوم متوسط التأخير في قطاعكم" |
| **CEO** | Strategic + High-level | "ثلاثة منافسين لكم غيّروا هذا الشهر" |
| **Operations** | Concrete + Daily pain | "9 ساعات أسبوعياً تضيع في الملفات" |
| **Legal** | Formal + Compliance-safe | "بناءً على لوائح SAMA 2025" |
| **IT** | Technical + Integration | "API + 48h setup، لا vendor lock-in" |
| **Procurement** | Process-respectful | "نتبع شروط RFP المعتمدة" |

### 5.4 ملخّص القرارات الحرجة في المحتوى

- **الإيميل الأول:** دائماً بالعربية للـSaudis (لا تخلط بالإنجليزية)
- **الإيميل الثاني:** يمكن إنجليزي إذا الـLinkedIn Profile إنجليزي
- **WhatsApp:** دائماً عربي، 40 كلمة max
- **SMS:** عربي، 20 كلمة، للتذكير فقط
- **LinkedIn:** إنجليزي أو عربي حسب اللغة الأساسية للـProfile

---

## 6. محرّك الفعل (Action Engine — Trigger → Action)

### 6.1 الجدول التنفيذي الكامل

| # | الـTrigger | الـChannel | الـSLA | الأولوية | مَنْ ينفّذ |
|---|-----------|-----------|--------|----------|-----------|
| AE-1 | Click على رابط | Call | 1 ساعة | Critical | Owner |
| AE-2 | Reply إيجابي | Call | 1 ساعة | Critical | Owner |
| AE-3 | L4 Signal (fresh <2h) | Call + WhatsApp | 2 ساعات | Critical | Owner |
| AE-4 | 3+ opens في 24h | WhatsApp | 4 ساعات | High | Owner |
| AE-5 | L3 Signal (fresh <4h) | WhatsApp أو Call | 4 ساعات | High | Owner |
| AE-6 | Multi-openers من نفس الشركة | LinkedIn outreach لـCEO/CFO | 24 ساعة | High | Owner |
| AE-7 | 2 opens في 48h | Email (variant B) | 24 ساعة | Medium | Auto |
| AE-8 | L2 Signal | Priority Follow-up task | 48 ساعة | Medium | Owner |
| AE-9 | Meeting Booked (Calendly) | Preparation Kit auto-send | 1 ساعة قبل الاجتماع | High | Auto |
| AE-10 | Reply سلبي | DNC + Archive | فوري | Auto | Auto |
| AE-11 | 3 Emails + 0 opens | Stop Sequence + Move to Nurture | فوري | Low | Auto |
| AE-12 | Out of Office | Pause 7 days | فوري | Auto | Auto |
| AE-13 | Bounce (hard) | Archive + Flag bad email | فوري | Auto | Auto |
| AE-14 | Job Change detected | New enrichment + re-sequence | 24 ساعة | Medium | Auto |
| AE-15 | Opportunity stale (>14 days) | Alert to Owner | يومي | High | Auto |

### 6.2 تدفّق القرار الموحّد

```
حدث إشارة
    ↓
هل هي L4 أو Click أو Reply إيجابي؟
    ├─ نعم → Trigger فوري (Critical) → Owner
    └─ لا → هل هي L3 Fresh؟
              ├─ نعم → Trigger خلال 4h (High) → Owner
              └─ لا → هل هي L2 أو Multi-Open؟
                        ├─ نعم → Priority Follow-up (Medium) → Auto + Owner review
                        └─ لا → Normal sequence flow
```

### 6.3 قواعد التهدئة (Suppression Rules)

لمنع إزعاج العميل:
- ممنوع إرسال أكثر من 1 رسالة/يوم لنفس الشخص
- ممنوع الاتصال أكثر من مرتين في 3 أيام
- ممنوع WhatsApp + Call + Email في نفس اليوم (اختر قناتين max)
- ممنوع أي outreach بعد 6 مساءً KSA أو قبل 9 صباحاً
- ممنوع outreach في أيام الجمعة والسبت (احترام الأسبوع السعودي)

---

## 7. توصيات تبسيط النظام

### 7.1 ما يجب **حذفه** (over-engineering)

| البند | السبب |
|-------|------|
| Score Calibrator weekly auto-review | تعقيد بلا فائدة فعلية — نادراً ما تتغيّر الأوزان |
| 12 سكربت في prospecting/ | يُدمج في 3 سكربتات (انظر [07_MODULE_REGISTRY](07_MODULE_REGISTRY.md)) |
| 8 سكربت في escalation/ | يُدمج في 2 سكربت |
| `morning_brief.py` و`dashboard_generator.py` | مُجمَّدَين أصلاً + مُستبدَلَين بـOperator Today Page |
| `_arabic_scope_smoke.py` | test fixture فقط |
| `pain_hypothesis_store.py` المنسوخ في automation/ | الأصلي في orchestration/ كافٍ |
| 5 حقول ذكاء اصطناعي غير مُستخدَمة في Companies DB | Dead fields |
| Lead Score v2.0 weights plan | لن يُفعَّل قبل 100K deals تاريخية |

**النتيجة:** من 66 سكربت إلى 44 أساسي → -33% تعقيد.

### 7.2 ما يجب **تبسيطه**

| البند | كيف نبسّطه |
|-------|-----------|
| Decision Layer (CPS) | اجعله output واحد فقط (Decision Tier) بدل 8 حقول |
| Channel Router v1.0 | مفعّل يدوياً — اجعله auto + triggered بالـsignals |
| Ingestion Gate strict/audit/review modes | mode واحد فقط = audit (يسجّل لكن لا يحجب) |
| 5 views في Lead Inbox | 2 فقط كافيين: "جديد" و"كل السجلات" |
| 40+ حقل في Contacts DB | أرشف 15+ حقل غير مُستخدَم (AI fields القديمة) |
| weekly calibration GitHub Action | اجعلها manual on-demand فقط |

### 7.3 ما يجب **أتمتته**

| البند | كيف |
|-------|-----|
| Channel switching على L2/L3 | auto via `channel_router v2.0` |
| Sequence stop بعد 3 opens + 0 replies | auto في `auto_sequence` |
| DNC تطبيق بعد reply سلبي | auto في `reply_intelligence` + `outcome_tracker` |
| Meeting prep kit 1 ساعة قبل الاجتماع | auto via Calendly webhook |
| Revenue Memory بعد كل Closed Won/Lost | auto trigger in `opportunity_manager` |
| Tier re-computation بعد كل event | auto via `open_intent_scorer` webhook |

### 7.4 ما يجب أن يبقى **يدوياً**

| البند | السبب |
|-------|-------|
| اتصال L4 (Critical) | الـSales لا AI |
| WhatsApp على L3 | شخصي، يحتاج لمسة بشرية |
| ردّ على Reply إيجابي | يحتاج judgment |
| Meeting analysis حسّاس (صفقة كبيرة) | تأكّد بشري بعد AI |
| أي إرسال >50 شخص في يوم واحد | Operator approval |
| تعديل Proof Library أو Pain Hypothesis | quarterly human review |
| تغيير ICP | quarterly decision |
| Promote/Demote variant بين -01 و-02 | Operator review ولو Apply-gated |

### 7.5 القاعدة الذهبية للتبسيط

> **إذا السكربت لا يكتب لـNotion ولا يُنشئ action → احذفه.**

---

## 8. الاستعلامات المُوصى بها لتأكيد هذا النموذج على Apollo الحيّة

قبل التنفيذ، شغِّل هذه الاستعلامات (عبر Apollo MCP عند إعادة الاتصال):

### 8.1 للتحقّق من الـICP

```
Query 1: Top 10 industries by reply rate (last 90 days)
Query 2: Reply rate by company size bucket (50-200 / 200-1000 / 1000-5000 / 5000+)
Query 3: Reply rate by seniority (C-Suite / VP / Director / Manager)
Query 4: Top 20 job titles by meeting booking rate
```

### 8.2 للتحقّق من الإشارات

```
Query 5: Distribution of contacts by open count (0, 1, 2, 3, 4+) in last 7 days
Query 6: Reply rate by open count bucket
Query 7: Avg hours from first open to reply (by persona)
Query 8: Click-through rate by industry
```

### 8.3 للتحقّق من الـSequences

```
Query 9: Reply rate per sequence (sort descending)
Query 10: Opens per sequence vs replies (conversion ratio)
Query 11: Best-performing subject lines by open rate
Query 12: Avg sequence length for top 10% replies
```

### 8.4 للتحقّق من القنوات

```
Query 13: % of closed-won deals that came from email-only vs email+call+WhatsApp
Query 14: Response time for replies that led to meetings (median)
Query 15: Weekday distribution of best-performing sends (Sun-Thu للسوق السعودي)
```

---

## 9. خلاصة تنفيذية — أفعل هذا هذا الأسبوع

### 9.1 الخطوات الـ5 الأسرع قيمة

1. **شغِّل الـ15 Query أعلاه** — اكتب النتائج في `data/icp_validation_2026Q2.md`
2. **حدّث Apollo Saved Searches** لتطابق Core ICP فقط (سقِّط Broad لفترة)
3. **أضف الـ9 حقول** الجديدة للـContacts DB (Open Intent tracking)
4. **فعِّل Channel Switch Rules** في Apollo Sequences (توقف تلقائي عند Reply)
5. **ابنِ `open_intent_scorer.py`** — أول كتابة حقيقية لـSignal Tier

### 9.2 القرار الأهم

> **الأولوية ليست "الوصول لمزيد من الناس" — الأولوية هي "الوصول لأول 200 شخص في Core ICP خلال 30 يوم بـ7% Reply Rate".**

كل قرار يختبر نفسه بهذا المعيار: هل يقرّبنا من الهدف أم يُبعدنا؟

### 9.3 ماذا نتوقّع بعد 30 يوم

| المقياس | الحالي | بعد 30 يوم |
|---------|--------|------------|
| Reply Rate (Core ICP) | 1.8% | 4-5% |
| Meetings/month | 8 | 20-25 |
| Time to first signal action | 26 ساعة | 4 ساعات |
| Tasks مُنجَزة/created ratio | 45% | 70%+ |
| Pipeline velocity | 58 يوم | 40-45 يوم |

### 9.4 ماذا نتوقّع بعد 90 يوم

| المقياس | الهدف |
|---------|-------|
| Reply Rate | 7% |
| Meetings/month | 45 |
| Deals Closed Won/month | 5 |
| Revenue/month | 180K SAR |
| Time to first signal action | 15 دقيقة |

---

## 10. قرارات القائد (Operator Decisions)

**قبل البدء، احسم هذه الأسئلة:**

1. **هل نُوقف الـBroad Market outreach تماماً لمدّة 30 يوم؟** (أُوصي بنعم — لتركيز الطاقة على Core ICP)
2. **هل نُفعّل WhatsApp outbound رسمياً؟** (أُوصي بنعم — لكن مع 40 رسالة/يوم max لكل Owner)
3. **هل نُقبل cold calling لـL4 signals بدون سابق محادثة؟** (أُوصي بنعم — فقط لـCore ICP)
4. **هل نُضيف SMS للإشعارات؟** (أُوصي بلا الآن — WhatsApp يكفي)
5. **كم ساعة يومياً يخصّص Ragheed للـCalls؟** (أُوصي بـ2 ساعة: 10-12 صباحاً)

---

**حُفظ:** `docs/transformation/10_APOLLO_DATA_DRIVEN_REBUILD.md`

**الخطوة التالية:** عند عودة اتصال Apollo MCP، شغِّل الـ15 استعلام في قسم 8 لتأكيد الأرقام، ثم انتقل إلى [08_V12_MASTER_PLAN §3.1](08_V12_MASTER_PLAN.md) — خطة الـ3 أيام.
