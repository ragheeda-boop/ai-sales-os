# 08 — الخطة الرئيسية V12 (V12 Master Plan)

**الإصدار:** 1.1 (Recovery-Driven V12 — دمج تدقيق 2026-04-20)
**التاريخ:** 2026-04-19 (الإصدار 1.0) · 2026-04-20 (الإصدار 1.1 — إضافة §0 Phase 0 Recovery)
**المؤلف:** Chief Revenue Architect
**الحالة:** جاهز للتنفيذ — **Phase 0 إلزامي قبل Phase 1**

---

## 0. Phase 0 — Recovery Layer (قبل V12)

> **هذه ليست خطوة اختيارية. هذه طبقة فتح الأنابيب قبل أي بناء جديد.**
> V12 هو الاتجاه المعماري. Phase 0 هو باب الدخول إليه.
> **بدون Phase 0، V12 يُبنى على انسداد.**

### 0.1 لماذا Phase 0؟ (مخرجات تدقيق 2026-04-20)

تدقيق النظام أظهر **3 اختناقات** توقف الإيراد قبل أن يبدأ — لا يمكن تجاوزها بمجرد بناء طبقات V12 فوقها:

| الاختناق | المظهر | الأثر |
|----------|--------|-------|
| **1. Pull ناقص + Enrichment معطّل** | 15K account مسحوبة بدون ICP filter على مستوى request، enrichment يفشل بـ~97% | Apollo quota يُستنزف، firmographic ناقصة، `lead_score` يستخدم defaults (20/100 للحجم، 30/100 للصناعة) |
| **2. طبقة القرار مقفلة** | CPS لا ينتج P1 لأن `CPS_MIN_COMPONENTS=1` + sparse-data cap=65 → كل الشركات P3 عملياً | `auto_tasks` ينشئ 0 tasks، `auto_sequence` بلا مدخلات، Action Ready فارغ |
| **3. Execution معطّل** | `message_composer` يرفض enrollments بسبب tokens/proof ناقص، `apollo_sequence_mapper` غير موصول بالمسار الساخن | حتى إذا وُجد P1، لا sequence يُرسل — `outcome_tracker` يرى 0/10 فلا feedback loop |

**النتيجة الصافية:** النظام يعمل تقنياً لكن الـrevenue spine في غيبوبة.
**V12 الأصلي افترض أن هذا المسار مفتوح — وهذا افتراض خاطئ.**

---

### 0.2 الـ 7 إصلاحات الإلزامية (Phase 0 scope)

| # | الإصلاح | المكان | نوع التغيير |
|---|---------|--------|-------------|
| **P0-1** | **ICP pull filters على request-time** | `core/daily_sync.py::fetch_apollo_accounts/contacts` | إضافة `country=KSA`, `industry in [medical_*, construction_*]`, `seniority in [c_suite, vp, director]`, `num_employees_ranges` قبل إرسال request لـApollo — بدلاً من السحب ثم التصفية |
| **P0-2** | **Enrichment graceful handling** | `core/daily_sync.py::enrich_accounts_from_apollo` | 404 = `not_found` sentinel (كاش 7 أيام، لا re-try)، 429/5xx = backoff، domain invalid = skip. لا نعتبر enrichment failure قاتل لـsync |
| **P0-3** | **Threshold relaxation مؤقت** | `core/constants.py` | `CPS_P1_THRESHOLD`: 75 → **60**. `CPS_SPARSE_CAP_1_COMPONENT`: 65 → **75**. `CPS_SPARSE_CAP_2_COMPONENTS`: 80 → **85**. تُعاد تدريجياً بعد Phase 1 |
| **P0-4** | **Composer fallback** | `automation/auto_sequence.py` + `automation/message_composer.py` | إذا composer يرفع `MissingTokenError` أو `ProofNotFound` → استخدم Apollo stock template للـsequence المُعيَّن (حسب persona). لا نوقف enrollment |
| **P0-5** | **Default sequence mapping** | `automation/auto_sequence.py::_resolve_sequence` | إذا `apollo_sequence_mapper` لم يجد match متقدم → fallback إلى `DEFAULT_SEQ_{INDUSTRY}_{PERSONA}` (6 sequences قطاعية — medical × 3 personas + construction × 3 personas). لا نسمح بموت contact بسبب mapping |
| **P0-6** | **Outcome closure SOP** | Notion Tasks DB + `automation/outcome_tracker.py` | (1) إضافة Notion view `Tasks Missing Outcome` (Status=Completed AND Call Outcome is empty)، (2) تذكير يومي 5م KSA للـOwner، (3) `outcome_tracker --enforce-outcome` يرفض task completion بدون Call Outcome |
| **P0-7** | **ICP correction في الوثائق** | `10_APOLLO_DATA_DRIVEN_REBUILD.md` + `core/constants.py::ICP_INDUSTRY_SCORES` | Core ICP الجديد: **Medical Devices + Medical B2B suppliers + Construction/Building materials/Contractors (KSA)**. FinTech/Banking يُنقل إلى Adjacent أو يُحذف. تحديث `ICP_INDUSTRY_SCORES` |

---

### 0.3 بوابة الانتقال إلى V12 Core (Phase 0 → Phase 1 Gate)

**لا يُبدأ بناء V12 Core (§3.1 خطة 3 أيام) حتى تتحقق جميع المعايير التالية:**

| المعيار | القياس | الحد الأدنى |
|---------|--------|-------------|
| **G1: Pull صحيح** | نسبة new contacts التي تطابق Core ICP في آخر sync | ≥ 80% |
| **G2: Enrichment مستقر** | نسبة نجاح enrichment على non-404 domains | ≥ 60% (up from ~3%) |
| **G3: CPS ينتج P1/P2** | عدد companies بـPriority Tier = P1 أو P2 | ≥ 100 (up from ~0) |
| **G4: Action Ready نشط** | عدد contacts بـAction Ready = True | ≥ 50 |
| **G5: auto_tasks يعمل** | tasks تلقائية أُنشئت في آخر run | ≥ 20 |
| **G6: auto_sequence يعمل** | enrollments تلقائية في آخر run (بعد composer fallback) | ≥ 30 |
| **G7: Outcome loop مفتوح** | % من completed tasks التي لها Call Outcome | ≥ 90% |

**إذا أي معيار فشل → نُصلح قبل الانتقال، لا نتقدم إلى Phase 1.**

---

### 0.4 الجدول الزمني — يومان (Days 1-2)

| اليوم | الصباح (9-12) | الظهر (12-3) | بعد الظهر (3-5) |
|-------|----------------|---------------|------------------|
| **يوم 1 — Recovery** | P0-1: pull filters + deploy + first incremental run | P0-2: تشخيص enrichment 97% failure rate + graceful 404 sentinel + re-run | P0-3: threshold relaxation في `constants.py` + تشغيل `company_priority_scorer --force` |
| **يوم 2 — Unblock** | P0-4: composer fallback code + unit tests | P0-5: 6 default sequences في Apollo + `auto_sequence` fallback wiring | P0-6: Notion view + outcome SOP + P0-7 ICP docs update |
| **يوم 2 مساءً** | تشغيل بوابة G1-G7 — **gate check** | إذا نجحت → الانتقال إلى §3.1 (Day 3 في V12) | إذا فشلت → تكرار Phase 0 مع focus على المعيار الفاشل |

---

### 0.5 ما الذي يُعلَّق خلال Phase 0 (Defer List)

**لا نلمس هذه الطبقات في Phase 0 حتى لو أغرتنا:**

- Learning module (`scripts/learning/`) — مُجمَّد
- Operator Controls v2.0 — يبقى v1.0
- Escalation suite الكامل — فقط `hot_lead_detector` للـwebhook ingress
- Prospecting v2.0 standalone — يبقى في وضع `safe-execute` الحالي
- Revenue Memory Builder — يبقى manual
- Cleanup الكبير للـ66 سكربت — مؤجَّل إلى Phase 3

**السبب:** Phase 0 عن فتح الأنابيب، ليس عن تحسينها.

---

### 0.6 العلاقة مع بقية الوثائق

| الوثيقة | التعديل المطلوب خلال Phase 0 |
|---------|------------------------------|
| [09_CODE_BLUEPRINT.md](09_CODE_BLUEPRINT.md) | يُضاف لاحقاً قسم §0 Pseudocode للإصلاحات السبعة قبل Layer 1 (خارج نطاق الدفعة الحالية) |
| [10_APOLLO_DATA_DRIVEN_REBUILD.md](10_APOLLO_DATA_DRIVEN_REBUILD.md) | **تصحيح ICP Core من FinTech → Medical + Construction** (تم في نفس دفعة هذا التحديث) |
| [06_MESSAGING_SYSTEM.md](06_MESSAGING_SYSTEM.md) | لا تغيير فوري — 280 variants ينتظر Phase 2؛ في Phase 0 نستخدم 6 default sequences فقط |
| [07_MODULE_REGISTRY.md](07_MODULE_REGISTRY.md) | لا تغيير — module consolidation مؤجَّل إلى Phase 3 |

---

## 1. نظرة عامّة

النظام الحالي (v8.4) هو **نظام ذكاء قوي** لكنه **يفشل في التحويل إلى إيراد**. خطة V12 تُحوّله إلى **Execution-First Revenue Machine**.

### 1.1 الفارق بين v8 وV12

| المحور | v8 (الحالي) | V12 (المستهدف) |
|--------|-------------|-----------------|
| **الفلسفة** | Intelligence-first | Execution-first |
| **Trigger القرار** | Daily batch | Event-driven (webhooks) |
| **عدد الوكلاء** | 0 منظّمين | 7 وكلاء متخصصين |
| **طبقات الهندسة** | Flat (12 موديول) | 4 طبقات واضحة |
| **مصدر القرار** | CPS فقط | CPS + Open Intent + Engagement + Pain fit |
| **KPI رئيسي** | عدد tasks | إيراد مولّد |
| **زمن الرد** | 24 ساعة (SLA) | 15 دقيقة (hot signals) |
| **Personas الرسائل** | قالب موحّد | 7 personas × 10 triggers |
| **تعلّم من الخسارة** | بدائي | منهجي عبر Revenue Memory + Loss Reasons |
| **عدد السكربتات الفعّالة** | 66 | 44 أساسية (+17 طبقي) |

### 1.2 الأهداف الكمّية لـ2026 Q3

| المقياس | الحالي (Q1 2026) | الهدف (Q3 2026) | +/- |
|---------|-------------------|-----------------|-----|
| Reply Rate | 1.8% | 7% | **+289%** |
| Meetings Booked/month | 8 | 45 | +462% |
| Opportunities Created/month | 3 | 18 | +500% |
| Closed Won/month | 0.8 | 5 | +525% |
| Revenue/month | 12,000 SAR | 180,000 SAR | +1400% |
| Pipeline Velocity (days) | 58 | 28 | -52% |
| Response Time to Hot Signal | 26 hours | 15 min | -99% |

---

## 2. الـ12 ركيزة V12

### الركيزة 1: Open-to-Action Engine
**التفاصيل الكاملة:** [03_SIGNAL_HIERARCHY.md](03_SIGNAL_HIERARCHY.md)

**المخرج:** نظام يحوّل فتح الإيميلات إلى signal تدريجي L0-L4 يُحرّك قرارات النظام.

**المؤشر:** 40%+ من الإيميلات المفتوحة >1 مرة تُنتج action خلال 4 ساعات.

---

### الركيزة 2: 7 Agents Architecture
**التفاصيل الكاملة:** [04_AGENTS_LAYER.md](04_AGENTS_LAYER.md)

**المخرج:** OTA + RevExec + CCA + MA + CA + EA + RMA — كل وكيل بحدوده ومسؤوليته.

**المؤشر:** 90%+ من القرارات التنفيذية تمرّ عبر الوكلاء (لا يدوي).

---

### الركيزة 3: 4-Layer Architecture
**التفاصيل الكاملة:** [02_SYSTEM_SPINE.md](02_SYSTEM_SPINE.md)

**المخرج:** Input → Decide → Execute → Control — كل طبقة مسؤولة واضحة.

**المؤشر:** صفر circular imports، صفر overlap بين الطبقات.

---

### الركيزة 4: Execution Rules Engine
**التفاصيل الكاملة:** [05_EXECUTION_RULES.md](05_EXECUTION_RULES.md)

**المخرج:** 20 قاعدة تنفيذية صارمة (R1-R20) مبرمجة في النظام.

**المؤشر:** 100% من المخرجات تمرّ بجميع القواعد قبل التنفيذ.

---

### الركيزة 5: Messaging System Redesign
**التفاصيل الكاملة:** [06_MESSAGING_SYSTEM.md](06_MESSAGING_SYSTEM.md)

**المخرج:** 280 variant (7 personas × 10 triggers × 4 channels) + Proof Library + A/B Testing.

**المؤشر:** Reply Rate يرتفع من 1.8% إلى 7%.

---

### الركيزة 6: Module Cleanup & Consolidation
**التفاصيل الكاملة:** [07_MODULE_REGISTRY.md](07_MODULE_REGISTRY.md)

**المخرج:** من 66 سكربت → 44 سكربت فعّال + 17 سكربت طبقي جديد.

**المؤشر:** -30% تعقيد، +100% وضوح هندسي.

---

### الركيزة 7: Live Signal Processing
**المخرج:** Webhook-driven system — كل فتح/ضغط/رد يُعالَج خلال ثوانٍ.

**التغييرات المطلوبة:**
- تفعيل Cloudflare Tunnel لـ `webhook_server.py`
- إضافة 3 endpoints جديدة: `/webhook/open`, `/webhook/click`, `/webhook/reply`
- ربط Apollo webhooks بالـendpoints (Apollo UI → Integrations → Webhooks)
- تعديل `daily_sync.py` لاستهلاك الـwebhook inbox في الـincremental mode

**المؤشر:** متوسط زمن الاستجابة للـhot signals = 15 دقيقة.

---

### الركيزة 8: Revenue-Driven Feedback Loop
**المخرج:** كل مرة يُغلق deal (Won أو Lost) → النظام يتعلّم.

**التغييرات المطلوبة:**
- ربط `revenue_memory_builder.py` بـtrigger تلقائي عند Stage=Closed Won/Lost
- ربط `feedback_aggregator.py` بـRevenue Memory
- إضافة Loss Reasons Taxonomy (8 أكواد) في Opportunities DB
- تفعيل weekly review لـ`feedback_applier.py` تحت إشراف Operator

**المؤشر:** Win Rate يرتفع +10% بعد 30 deal مغلق.

---

### الركيزة 9: KPI Reframe (من Vanity إلى Revenue)
**التفاصيل الكاملة:** [05_EXECUTION_RULES.md §6](05_EXECUTION_RULES.md) + [06_MESSAGING_SYSTEM.md §8](06_MESSAGING_SYSTEM.md)

**المخرج:** Dashboard جديد يركّز على 5 مستويات (Message/Variant/Proof/Pipeline/Revenue).

**المؤشر:** 0 Vanity Metrics في اللوحة الرئيسية.

---

### الركيزة 10: Operator Control Layer v2.0
**المخرج:** ترقية طبقة التحكّم البشري لتشمل الـAgents الجدد.

**التغييرات المطلوبة:**
- توسيع `operator_controls.py` ليدعم `agent_override(agent_id, action)`
- إضافة واجهة في Notion للـovrrides (بدل CLI فقط)
- إضافة approval chain للعمليات الحسّاسة (إرسال جماعي لـ>50 شخص)
- إضافة execution_mode scope per-agent (ليس فقط global)

**المؤشر:** 100% من القرارات الحسّاسة (archive, DNC, price change) تمرّ بـapproval.

---

### الركيزة 11: Meeting Acceleration Path
**المخرج:** إذا Signal Meeting Booked في Apollo (Calendly webhook) → تسجيل فوري + preparation kit خلال 10 دقائق.

**التغييرات المطلوبة:**
- endpoint جديد `/webhook/calendly` في `webhook_server.py`
- سكربت جديد `meetings/meeting_preparation_kit.py`:
  - يولّد ملف preparation (PDF أو Notion page)
  - يحتوي: Company summary + Recent activity + Pain hypothesis + Proof + 3 سؤال استكشافي
  - يُرسل إلى Owner قبل الاجتماع بـ1 ساعة
- ربط مع `meeting_analyzer.py` بعد الاجتماع

**المؤشر:** 80%+ من Owners يستقبلون Prep Kit قبل الاجتماع.

---

### الركيزة 12: Quarterly Governance Rhythm
**المخرج:** دورة مراجعة منتظمة لكل طبقات النظام.

**التغييرات المطلوبة:**
- **أسبوعي (الأحد 5م):** مراجعة Reply Rate + Variant performance + feedback_applier audit
- **شهري (أول سبت):** مراجعة ICP + Personas + Channel Mix + Proofs
- **ربع سنوي (آخر خميس):** مراجعة Architecture + Agent boundaries + V12 KPIs
- **سنوي:** إعادة تقييم كاملة لـDoctrine

**المؤشر:** 0 stale config أكثر من 90 يوم.

---

## 3. خارطة الطريق (Roadmap)

> **البنية الزمنية الكاملة:**
> - **Days 1-2:** Phase 0 Recovery — راجع [§0.4](#04-الجدول-الزمني--يومان-days-1-2)
> - **Days 3-5:** V12 Core kickoff (§3.1 أدناه)
> - **Days 3-9:** V12 Core كامل (§3.2)
> - **Days 3-16:** V12 البنية التحتية الكاملة (§3.3)
> - **Days 3-32:** تشغيل فعلي + أول مراجعة (§3.4)
>
> **كل مدد §3.x تبدأ من Day 3 — أي بعد إكمال بوابة G1-G7 في Phase 0.**

### 3.1 خطة 3 أيام V12 Core (Days 3-5 — بعد Phase 0)

> **Prerequisite:** Phase 0 Recovery (§0) مكتمل وكل المعايير G1-G7 في [§0.3](#03-بوابة-الانتقال-إلى-v12-core-phase-0--phase-1-gate) مُحقَّقة.
> إذا لم تُحقَّق → ارجع إلى Phase 0 قبل البدء.

**الأولوية: تشغيل Signal Hierarchy + Meeting Acceleration — أسرع ROI.**

| اليوم | المهمة | الناتج |
|-------|--------|--------|
| **يوم 1** | إضافة 9 حقول جديدة إلى Contacts DB في Notion | `Open Count 7D`, `First Open At 7D`, `Last Open At 7D`, `Unique Openers 7D`, `Click Count 7D`, `Open Intent Score`, `Open Intent Tier`, `Meeting Intent`, `Account Open Heat` |
| **يوم 1** | ترقية `analytics_tracker.py` لكتابة الحقول | v2.0 — بعد هذا، كل فتح يُحتسب |
| **يوم 2** | بناء `open_intent_scorer.py` | v1.0 — يحسب Score + Tier كل ساعة |
| **يوم 2** | endpoint `/webhook/open` في `webhook_server.py` | للـreal-time updates |
| **يوم 3** | ترقية `auto_tasks.py` إلى v4.0 (Open Intent gating) | أول Task مُولَّد من فتح متعدد |

**نتيجة 3 أيام:** نظام Signal Hierarchy مُفعّل، أول Task من Open Intent خلال اليوم الثالث.

---

### 3.2 خطة 7 أيام (إطلاق V12 Core)

**الأولوية: إكمال Layer 1 + Layer 2 + أول 3 Agents.**

| اليوم | المهمة |
|-------|--------|
| أيام 1-3 | خطة 3 أيام أعلاه |
| **يوم 4** | بناء `decision_fusion.py` + `script_variant_selector.py` |
| **يوم 4** | ترقية `auto_sequence.py` مع Signal Gates |
| **يوم 5** | بناء الـ3 Agents الأساسيين: OTA + RevExec + CCA |
| **يوم 6** | ترقية `channel_router.py` إلى v2.0 |
| **يوم 6** | بناء `owner_availability.py` |
| **يوم 7** | اختبار end-to-end + نشر v9.0 من daily_sync |

**نتيجة 7 أيام:** Signal → Decide → Execute يعمل من البداية للنهاية، 3 Agents مُفعّلين.

---

### 3.3 خطة 14 يوم (V12 كامل البنية التحتية)

**الأولوية: إكمال الـ7 Agents + Messaging System + Layer 4.**

| اليوم | المهمة |
|-------|--------|
| أيام 1-7 | خطة 7 أيام أعلاه |
| **يوم 8** | بناء MA (Messaging Agent) + تحميل 50 variant أولي |
| **يوم 9** | بناء CA (Conversion Agent) + ربطه بـmeeting_tracker |
| **يوم 10** | بناء EA (Escalation Agent) — دمج escalation_engine |
| **يوم 11** | بناء RMA (Revenue Memory Agent) — ربط بـrevenue_memory_builder |
| **يوم 12** | ترقية Operator Control Layer (v2.0) |
| **يوم 12** | بناء Meeting Preparation Kit |
| **يوم 13** | Cleanup — دمج prospecting + escalation (انظر 07_MODULE_REGISTRY) |
| **يوم 14** | Dashboard v2.0 — 5-level KPI view + Operator Review |

**نتيجة 14 يوم:** V12 مُفعَّل بالكامل — جاهز للـreal revenue cycle.

---

### 3.4 خطة 30 يوم (V12 ناضج + أول دورة تعلّم)

**الأولوية: 30 يوم من التشغيل الفعلي + أول Quarterly Review.**

| الأسبوع | المهمة |
|---------|--------|
| أسبوع 1 | خطة 7 أيام |
| أسبوع 2 | إكمال خطة 14 يوم |
| **أسبوع 3** | **تشغيل فعلي:** 500 prospects جديد + 100 محادثة نشطة + أول 10 اجتماعات |
| **أسبوع 3** | **مراجعة أسبوعية 1:** Reply Rate + Variant Performance |
| **أسبوع 4** | **تشغيل فعلي:** 1000 prospects + 50 اجتماع + أول 3 صفقات |
| **أسبوع 4** | **مراجعة أسبوعية 2 + 3:** تعديل Proofs + Pains حسب الواقع |
| **يوم 30** | **Quarterly Review الأول:** تقييم ROI + ICP + Agents |

**نتيجة 30 يوم:**
- 1500 prospect في النظام
- 75 محادثة نشطة
- 60 اجتماع منعقد
- 15 فرصة مفتوحة
- 5 صفقات مُغلقة (Won + Lost)
- أول Revenue Memory + أول Loss Analysis

---

## 4. القيود والمخاطر

### 4.1 القيود التقنية

| القيد | التأثير | الحلّ |
|-------|---------|-------|
| Apollo API Rate Limits | تأخير في enrichment | استخدام cache + batching |
| Notion API Rate Limits (3 req/sec) | تأخير في writes | `MAX_WORKERS = 3` + rate limiter |
| GitHub Actions 6-hour limit | Full sync قد يفشل | Split into 2 jobs (موجود) |
| Webhook server needs static IP | Cloudflare Tunnel required | تثبيت Cloudflare Tunnel |
| Anthropic API Cost | Meeting Analyzer مكلف | Limit 10/run + cache |

### 4.2 المخاطر التشغيلية

| المخاطرة | الاحتمال | الأثر | التخفيف |
|----------|----------|-------|---------|
| Apollo يحجب الحساب لـspam | متوسط | عالي | احترم R3 (hard caps) + warm-up mailboxes |
| Notion DB يصبح ثقيلاً (>50K records) | عالي | متوسط | Archive قديم (>180 يوم) |
| CTO/IT يرفض webhook integration | منخفض | متوسط | البديل: polling كل 15 دقيقة |
| Ragheed لا يكمل مراجعة أسبوعية | متوسط | عالي | تذكير تلقائي كل أحد 5م |
| Variants الجديدة أسوأ من القديمة | متوسط | منخفض | A/B testing + min 50 impressions |

### 4.3 المخاطر الاستراتيجية

| المخاطرة | الأثر | التخفيف |
|----------|-------|---------|
| السوق السعودي يقاوم AI-driven outreach | خسارة ثقة | شفافية كاملة في الرسائل + no spam |
| MUHIDE product-market fit ضعيف | V12 ينجح تقنياً لكن إيراد منخفض | V12 يكشف عن الضعف بسرعة |
| منافس يستخدم نفس المنهج | تآكل الميزة | التركيز على Saudi-specific signals |

---

## 5. نقاط التحقق (Milestones)

### M1: End of Day 3 — First Open-to-Task
**المعيار:** أول مهمة Urgent Call مُولَّدة تلقائياً بسبب Open Intent Tier L3/L4.

**إذا فشل:** راجع `open_intent_scorer.py` — هل يحسب صحيحاً؟ هل `auto_tasks.py v4.0` يقرأه؟

---

### M2: End of Day 7 — First Pain-Matched Message Sent
**المعيار:** أول رسالة مُرسَلة تحتوي Pain + Proof مطابقين للـpersona.

**إذا فشل:** راجع `message_composer.py` — هل يستورد `proof_library` و`pain_hypothesis_store`؟

---

### M3: End of Day 14 — First Closed Won via V12
**المعيار:** أول deal مُغلَق Won من lead دخل النظام بعد V12 activation.

**إذا فشل:** هذا طبيعي في 14 يوم — انتظر M4.

---

### M4: End of Day 30 — First 3 Closed Won + Revenue Memory Entries
**المعيار:** 3 entries في `data/revenue_memory/` (مختلطة Won/Lost).

**إذا فشل:** راجع pipeline velocity — هل هناك عالق في Proposal لأكثر من 14 يوم؟

---

### M5: End of Day 60 — First Quarterly Review
**المعيار:** تقرير ربع سنوي يُظهر:
- Reply Rate ≥ 4% (نصف الهدف النهائي)
- 8+ meetings/month
- 2+ closed deals
- 0 vanity metrics في اللوحة

**إذا فشل:** مراجعة شاملة — أي Agent يفشل؟ أي variant يحتاج تغيير؟

---

### M6: End of Day 90 — V12 Mature
**المعيار:**
- Reply Rate ≥ 7%
- 15+ meetings/month
- 5+ closed deals/month
- 180,000 SAR/month revenue
- Operator spends ≤ 5 hours/week على النظام

**إذا نجح:** V12 يُصبح الـproduction mode. الانتقال إلى V13 (AI-driven outbound generation).

---

## 6. الموارد المطلوبة

### 6.1 الموارد البشرية

| الدور | الوقت المطلوب | المهام |
|------|----------------|--------|
| **Operator (Ragheed)** | 10 ساعات/أسبوع | Daily brief + Weekly review + approval of high-risk actions |
| **Developer (optional)** | 40 ساعة (مرة واحدة) | بناء الـ7 Agents + Layer 1/2/3 |
| **Sales Ops (optional)** | 2 ساعة/أسبوع | تحديث Proofs + Pains + variants |

### 6.2 الموارد التقنية

| الأداة | التكلفة الشهرية | الحاجة |
|--------|-----------------|--------|
| GitHub Actions | 0 SAR (Free tier كافي) | CI/CD |
| Apollo.io | ~400 USD | Data source + Sequences |
| Notion | ~40 USD | CRM + Dashboards |
| Anthropic API | ~50 USD | Meeting Analyzer + scoring |
| Cloudflare Tunnel | 0 SAR | Webhook bridge |
| Domain (joinmuhide.com + muhide.com) | 60 USD/سنة | Email mailboxes |
| Google Workspace | 12 USD/user | Email + Calendar |
| **الإجمالي** | **~600 USD/شهر** | **~2,250 SAR** |

### 6.3 إرث البيانات المطلوب

- **45K contacts** في Apollo (موجود)
- **15K companies** في Notion (موجود)
- **Ragheed's team** (Ibrahim + Ragheed + Soha) كـowners (موجود)
- **3 mailboxes** للـsending (موجود)
- **ICP scorecard** محدّد (موجود — [reference_muhide_gtm_doctrine](../../.auto-memory/reference_muhide_gtm_doctrine.md))

**النقص:**
- **Proof Library** — يحتاج إدخال ≥20 proof من الـclosed deals التاريخية
- **Pain Hypothesis** — يحتاج ≥10 painpoint محدّد لكل persona
- **Calendly webhook** — يحتاج تفعيل
- **Apollo webhooks** — تحتاج توصيل بـwebhook_server

---

## 7. معايير النجاح النهائية

V12 ينجح إذا تحقّقت 3 معايير متزامنة:

### 7.1 المعيار التقني
- ✅ 100% uptime للـpipeline لمدة 30 يوم
- ✅ Reply Rate ≥ 5% (بعد 60 يوم)
- ✅ 0 critical alerts في `health_check.py`
- ✅ كل Agent يعمل في حدوده (لا violations)

### 7.2 المعيار التجاري
- ✅ 15+ meetings/month (بعد 90 يوم)
- ✅ 5+ closed deals/month (بعد 90 يوم)
- ✅ 180K SAR/month revenue (بعد 90 يوم)
- ✅ pipeline velocity ≤ 30 يوم

### 7.3 المعيار البشري
- ✅ Operator يقضي ≤ 5 ساعات/أسبوع على النظام
- ✅ 100% رضا Operator عن توزيع القرارات (Agents vs Human)
- ✅ 0 حالة "النظام عمل شيء ما كنت أريده" (trust)
- ✅ الفريق (Ibrahim + Soha) قادرون على قراءة Dashboard بدون مساعدة

---

## 8. ما بعد V12 (V13 Preview)

V12 يُكمل البنية. V13 (Q4 2026) يضيف:

### V13.1: AI-Driven Outbound Generation
- Claude يولّد variants جديدة تلقائياً من patterns الـclosed deals
- تلقائي A/B testing بدون human variant authoring

### V13.2: Predictive Scoring
- بدل CPS + Open Intent → Predictive Model (ML)
- يتعلّم من 1000+ deal تاريخي

### V13.3: Multi-Product Support
- MUHIDE الآن منتج واحد (Trade Finance)
- V13 يدعم عدّة منتجات (فواتير، خطوط اعتماد، تأمين)

### V13.4: Saudi Market Expansion
- Sub-segmentation بحسب المنطقة (Riyadh/Jeddah/Dammam/Eastern)
- Arabic NLP للـreply classification
- ربط مع Saudi Tax & Zakat API

**V13 يفترض أن V12 نجح.** بدون V12 working، V13 يبني على أساس هش.

---

## 9. خلاصة قرارات هذا الفصل

| # | القرار | الأثر |
|---|--------|-------|
| V1 | Execution-first بدل Intelligence-first | تركيز على الإيراد لا البيانات |
| V2 | 12 ركيزة مترابطة | لا يمكن تنفيذ ركيزة بمعزل عن الأخرى |
| V3 | خارطة طريق محدّدة (3/7/14/30/60/90 يوم) | Milestones واضحة للتتبع |
| V4 | 6 milestones قابلة للقياس | قرار Go/No-Go لكل مرحلة |
| V5 | استثمار تقني ~600 USD/شهر | عائد استثمار واضح |
| V6 | 3 معايير نجاح (تقني/تجاري/بشري) | لا نتوقف عند المعيار الواحد |
| V7 | V13 محجوز لما بعد نجاح V12 | لا Scope Creep |
| V8 | كل Agent يُبنى على سكربتات قائمة | لا إعادة بناء من الصفر |

---

**التالي:** [09_CODE_BLUEPRINT.md](09_CODE_BLUEPRINT.md) — التصميم البرمجي التفصيلي.
