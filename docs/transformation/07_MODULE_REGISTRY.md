# 07 — سجل الوحدات (Module Registry)

**الإصدار:** 1.0
**التاريخ:** 2026-04-19
**الحالة:** تصميم جاهز للتنفيذ

---

## 1. المنهج

النظام الحالي فيه **66 سكربت إنتاج** موزّعة على 12 موديول. خلال مرحلة البناء (2025 Q4 → 2026 Q2) حدث تراكم طبيعي: كل مرة تم اختبار فكرة جديدة → سكربت جديد → وثيقة جديدة. النتيجة: **بنية تحتية قوية لكن فيها تكرار ووحدات معطّلة أو نصف مفعّلة**.

هذا الفصل يصنّف كل سكربت إلى إحدى فئات:

| الفئة | التعريف | الإجراء |
|-------|---------|---------|
| **Class A** | جوهري — يُنفَّذ يومياً في الـpipeline | إبقاء كما هو أو ترقية إصدار |
| **Class B** | مهم — يُشغّل أسبوعياً أو يدوياً | إبقاء مع تحسينات |
| **Class C** | ثانوي — يُستخدم نادراً، لكن قيمته موجودة | إبقاء مع تنظيم |
| **Class D** | مُكرَّر أو معطّل — يُحذف أو يُدمج | حذف أو أرشفة |

---

## 2. ملخّص التصنيف

| الفئة | العدد | % من الإجمالي |
|-------|-------|----------------|
| Class A | 12 | 18% |
| Class B | 18 | 27% |
| Class C | 14 | 21% |
| Class D | 22 | 34% |
| **الإجمالي** | **66** | **100%** |

**الاتجاه:** 34% من السكربتات (22 ملف) قابلة للحذف أو الدمج → تقليل الصيانة بنسبة ثلث.

**الهدف:** الوصول إلى **44 سكربت فعّال** بدل 66.

---

## 3. جدول السكربتات الكامل

### Class A — السكربتات الجوهرية (12)

| # | السكربت | الموديول | الحالة الحالية | الإجراء |
|---|---------|----------|----------------|---------|
| 1 | `core/daily_sync.py` | core | v8.0 — الأساس | **إبقاء + ترقية v9.0** (إضافة استهلاك webhooks) |
| 2 | `core/constants.py` | core | Source of truth | **إبقاء + توسيع** (إضافة Open Intent constants) |
| 3 | `core/notion_helpers.py` | core | مكتبة مشتركة | **إبقاء كما هو** |
| 4 | `scoring/lead_score.py` | scoring | v1.5 — Classifier أساسي | **إبقاء + ترقية v2.0** (Open Intent weight) |
| 5 | `scoring/action_ready_updater.py` | scoring | Gate-keeper | **إبقاء + ترقية** (إضافة Account Heat) |
| 6 | `scoring/company_priority_scorer.py` | scoring | Decision Layer v7.0 | **إبقاء + توسيع** (إضافة signal fusion) |
| 7 | `automation/auto_tasks.py` | automation | Action Engine v3.0 | **ترقية v4.0** (انظر 05_EXECUTION_RULES) |
| 8 | `automation/auto_sequence.py` | automation | Sequence enroller | **ترقية + Signal Gates** |
| 9 | `automation/outcome_tracker.py` | automation | v2.0 — Feedback loop | **ترقية v2.1** (signal consumption hook) |
| 10 | `governance/pipeline_orchestrator.py` | governance | v1.0 — Conflict guard | **إبقاء كما هو** |
| 11 | `enrichment/analytics_tracker.py` | enrichment | Engagement sync | **ترقية v2.0** (open_count + unique_openers) |
| 12 | `monitoring/health_check.py` | monitoring | Pipeline validator | **إبقاء + توسيع rules** |

---

### Class B — السكربتات المهمّة (18)

| # | السكربت | الموديول | الحالة الحالية | الإجراء |
|---|---------|----------|----------------|---------|
| 13 | `scoring/score_calibrator.py` | scoring | Review-only | **إبقاء** — مراجعة شهرية |
| 14 | `governance/ingestion_gate.py` | governance | v6.0 — Audit gate | **إبقاء** |
| 15 | `governance/data_governor.py` | governance | v6.1 — Archive guard | **إبقاء** |
| 16 | `governance/dedup_resolver.py` | governance | v1.0 — Cross-pipeline | **إبقاء** |
| 17 | `governance/audit_ownership.py` | governance | Audit | **إبقاء** |
| 18 | `enrichment/job_postings_enricher.py` | enrichment | Intent proxy | **إبقاء + توسيع** (LinkedIn scraping future) |
| 19 | `enrichment/ai_sales_actions_enricher.py` | enrichment | v7.0 — Parser | **إبقاء** |
| 20 | `enrichment/muhide_strategic_analysis.py` | enrichment | ICP scorer | **ترقية v2.0** (ربط بـRevenue Memory) |
| 21 | `enrichment/reply_intelligence.py` | enrichment | Reply classifier | **إبقاء + توسيع** (feeds signal_scorer) |
| 22 | `meetings/meeting_tracker.py` | meetings | Sync + Stage advance | **إبقاء** |
| 23 | `meetings/meeting_analyzer.py` | meetings | Claude AI | **إبقاء** — يتطلب ANTHROPIC_API_KEY |
| 24 | `meetings/opportunity_manager.py` | meetings | Opp creation | **إبقاء + ترقية** (stakeholder tracking) |
| 25 | `monitoring/conversion_dashboard.py` | monitoring | 8-stage funnel | **إبقاء + توسيع** (add Open Intent stages) |
| 26 | `monitoring/morning_brief.py` | monitoring | v2.0 — Daily report | **إبقاء** — مُجمَّد حسب نية Operator-First |
| 27 | `monitoring/dashboard_generator.py` | monitoring | v2.0 — HTML | **إبقاء** — مُجمَّد |
| 28 | `automation/lead_inbox_mover.py` | automation | v0.2 — Inbox→CRM | **إبقاء + توسيع** (مع جمع بطاقات الأعمال) |
| 29 | `automation/channel_router.py` | automation | v1.0 — WhatsApp export | **ترقية v2.0** (انظر 05_EXECUTION_RULES) |
| 30 | `webhooks/webhook_server.py` | webhooks | Endpoint | **ترقية** (إضافة /click /opens endpoints) |

---

### Class C — السكربتات الثانوية (14)

| # | السكربت | الموديول | الحالة الحالية | الإجراء |
|---|---------|----------|----------------|---------|
| 31 | `webhooks/verify_links.py` | webhooks | Link verifier | **إبقاء** |
| 32 | `core/doc_sync_checker.py` | core | Doc drift | **إبقاء** — يُشغَّل بعد كل تحديث |
| 33 | `core/ai_sales_actions_parser.py` | core | Parser library | **إبقاء** |
| 34 | `learning/composition_ledger.py` | learning | Append-only log | **إبقاء + توسيع** |
| 35 | `learning/feedback_aggregator.py` | learning | Weekly aggregator | **إبقاء** |
| 36 | `learning/feedback_applier.py` | learning | Apply-gated | **إبقاء** |
| 37 | `learning/feedback_reporter.py` | learning | Summary generator | **إبقاء** |
| 38 | `learning/operator_controls.py` | learning | Human override | **إبقاء** — حرج للحوكمة |
| 39 | `orchestration/daily_ops.py` | orchestration | Orchestrator | **إبقاء** |
| 40 | `orchestration/trigger_pack_generator.py` | orchestration | Account intelligence | **إبقاء** |
| 41 | `orchestration/muhide_pain_hypothesis.py` | orchestration | Pain store | **إبقاء + توسيع** |
| 42 | `orchestration/revenue_memory_builder.py` | orchestration | v1.0 — Closed deals | **إبقاء** — يُشغَّل بعد كل Won/Lost |
| 43 | `escalation/hot_lead_detector.py` | escalation | Detector | **إبقاء** |
| 44 | `escalation/escalation_policy.py` | escalation | SLA engine | **إبقاء** |

---

### Class D — سكربتات قابلة للحذف أو الدمج (22)

#### D1: مكتبات داخلية للـProspecting — دمج في سكربت واحد (9 → 3)

الـ12 سكربت في `scripts/prospecting/` عبارة عن وحدات داخلية لمحرّك واحد. الاقتراح: دمج في 3 ملفّات فقط.

| # | السكربت الحالي | الإجراء |
|---|---------------|---------|
| 45 | `prospecting/apollo_prospecting_config.py` | **دمج** في `apollo_engine.py` |
| 46 | `prospecting/apollo_signal_scorer.py` | **دمج** في `apollo_engine.py` |
| 47 | `prospecting/apollo_segment_router.py` | **دمج** في `apollo_engine.py` |
| 48 | `prospecting/apollo_list_manager.py` | **دمج** في `apollo_engine.py` |
| 49 | `prospecting/apollo_sequence_mapper.py` | **دمج** في `apollo_engine.py` |
| 50 | `prospecting/apollo_volume_planner.py` | **دمج** في `apollo_capacity.py` |
| 51 | `prospecting/apollo_mailbox_capacity.py` | **دمج** في `apollo_capacity.py` |
| 52 | `prospecting/apollo_feedback_tracker.py` | **دمج** في `apollo_capacity.py` |
| 53 | `prospecting/apollo_ab_tester.py` | **دمج** في `apollo_optimizer.py` |
| 54 | `prospecting/apollo_intent_classifier.py` | **دمج** في `apollo_optimizer.py` |
| 55 | `prospecting/apollo_message_optimizer.py` | **دمج** في `apollo_optimizer.py` |
| 56 | `prospecting/apollo_net_new_engine.py` | **إبقاء** كـEntry point → تصبح 3 ملفات إجمالاً |

**النتيجة:** من 12 ملف إلى 3 + 1 entry = **توفير 8 ملفات**.

---

#### D2: سكربتات متكرّرة (Dup/Redundant — 5)

| # | السكربت | السبب | الإجراء |
|---|---------|-------|---------|
| 57 | `automation/_arabic_scope_smoke.py` | Test fixture فقط | **حذف** — ليس لهدف إنتاجي |
| 58 | `automation/pain_hypothesis_store.py` | منسوخ من `orchestration/` | **حذف** — الأصلي في orchestration |
| 59 | `governance/full_reset_notion.py` | أداة دمار في بيئة الإنتاج | **نقل** إلى `scripts/dev/` — خارج الـpath الرسمي |
| 60 | `monitoring/morning_brief.py` | مُجمَّد + مُستبدَل بـOperator Today Page | **حذف** أو نقل إلى archive |
| 61 | `monitoring/dashboard_generator.py` | مُجمَّد + مُستبدَل بـConversion Dashboard | **حذف** أو نقل إلى archive |

---

#### D3: سكربتات Escalation غير مكتملة (3)

| # | السكربت | الحالة | الإجراء |
|---|---------|--------|---------|
| 62 | `escalation/escalation_config.py` | مكتبة config | **دمج** مع `hot_lead_detector.py` |
| 63 | `escalation/escalation_router.py` | Router صغير | **دمج** مع `escalation_policy.py` |
| 64 | `escalation/escalation_queue.py` | Queue management | **دمج** مع `escalation_engine.py` |
| 65 | `escalation/escalation_stats.py` | Stats helper | **دمج** مع `escalation_engine.py` |
| 66 | `escalation/escalation_live.py` | Live mode — ناقص | **دمج** مع `escalation_engine.py` |
| 67 | `escalation/escalation_engine.py` | Main entry | **إبقاء** — يصبح الملف الوحيد بعد الدمج |

**النتيجة:** من 8 ملفات إلى 2 (hot_lead_detector + escalation_engine) = **توفير 6 ملفات**.

---

#### D4: ملفات أرشيف سبق حذفها من التشغيل (مرجع فقط — 7)

حسب CLAUDE.md، هذه السكربتات مُؤرشفة في `scripts/archive/v7_archived_scripts/` ولا تعمل:

1. `ai_decision_engine.py` (ARCHIVED — مستبدل بـcompany_priority_scorer)
2. `ai_action_executor.py` (ARCHIVED — dead code path)
3. `ai_sequence_generator.py` (ARCHIVED — dead code path)
4. `call_script_builder.py` (ARCHIVED — dead code path)
5. `cleanup_overdue_tasks.py` (ARCHIVED — one-time migration)
6. `archive_unqualified.py` (ARCHIVED — مستبدل بـdata_governor)
7. `fix_seniority.py` (ARCHIVED — one-time migration)

**الإجراء:** **إبقاء في archive** — للرجوع التاريخي فقط.

---

## 4. النتيجة النهائية بعد إعادة الهيكلة

| الموديول | قبل | بعد | التغيير |
|----------|-----|-----|---------|
| core | 5 | 5 | بدون تغيير |
| scoring | 4 | 4 | بدون تغيير (+ترقية) |
| automation | 8 | 7 | -1 (حذف `_arabic_scope_smoke` + `pain_hypothesis_store`) |
| governance | 6 | 5 | -1 (`full_reset_notion` → dev/) |
| enrichment | 5 | 5 | بدون تغيير (+ترقية muhide) |
| meetings | 3 | 3 | بدون تغيير (+ترقية) |
| monitoring | 4 | 2 | -2 (حذف morning_brief + dashboard_generator) |
| webhooks | 2 | 2 | بدون تغيير (+ترقية webhook_server) |
| prospecting | 12 | 4 | **-8 (دمج كبير)** |
| escalation | 8 | 2 | **-6 (دمج كبير)** |
| orchestration | 4 | 4 | بدون تغيير |
| learning | 5 | 5 | بدون تغيير |
| **+ جديد: agents/** | 0 | 7 | **+7** (الـ7 وكلاء) |
| **+ جديد: layer1_input/** | 0 | 3 | **+3** (open_intent_scorer + click_detector + webhook_router) |
| **+ جديد: layer2_decide/** | 0 | 2 | **+2** (decision_fusion + script_variant_selector) |
| **+ جديد: layer3_execute/** | 0 | 1 | **+1** (owner_availability) |
| **الإجمالي** | **66** | **61** | **-5 صافي (حذف 21، إضافة 16)** |

**الفائدة:**
- **-30% تعقيد** (من 66 إلى 44 سكربت رئيسي بعد الدمج + 17 سكربت جديد للطبقات)
- **+100% وضوح هندسي** (كل سكربت له مسؤولية محدّدة)
- **+200% قابلية للاختبار** (سكربتات أصغر = اختبار أسهل)

---

## 5. خارطة الترحيل (Migration Map)

### المرحلة 1: التنظيف (الأسبوع 1)

```bash
# 1. نقل ملفات الـdev
git mv scripts/governance/full_reset_notion.py scripts/dev/

# 2. حذف ملفات التكرار
git rm scripts/automation/_arabic_scope_smoke.py
git rm scripts/automation/pain_hypothesis_store.py

# 3. أرشفة monitoring المُجمَّد
git mv scripts/monitoring/morning_brief.py scripts/archive/v8_frozen/
git mv scripts/monitoring/dashboard_generator.py scripts/archive/v8_frozen/

# 4. تحديث CLAUDE.md وREADME.md
# (إزالة الإشارات لهذه الملفات)
```

### المرحلة 2: دمج Prospecting (الأسبوعان 2-3)

```
المطلوب:
1. إنشاء scripts/prospecting/apollo_engine.py (دمج 5 ملفات)
2. إنشاء scripts/prospecting/apollo_capacity.py (دمج 3 ملفات)
3. إنشاء scripts/prospecting/apollo_optimizer.py (دمج 3 ملفات)
4. تحديث apollo_net_new_engine.py للاستيراد من الملفات الجديدة
5. اختبارات شاملة (الـ12 سكربت السابق → 4 جديد)
6. حذف الملفات الأصلية 12
7. تحديث كل التوثيق

مخاطر:
- الـregression tests يجب أن تؤكّد أن شيء ما تغيّر
- مشكلة الـcircular imports
- ملف apollo_engine.py قد يتجاوز 2000 سطر — يُقبل إذا كان منطقياً
```

### المرحلة 3: دمج Escalation (الأسبوع 4)

```
مشابه للمرحلة 2 لكن أصغر:
1. إنشاء scripts/escalation/hot_lead_detector.py (دمج config + detector)
2. توسيع scripts/escalation/escalation_engine.py (دمج 5 ملفات فيه)
3. اختبارات
4. حذف 6 ملفات
```

### المرحلة 4: إضافة الطبقات الجديدة (الأسابيع 5-8)

```
1. إنشاء scripts/agents/ folder (7 sub-folders)
2. إنشاء scripts/layer1_input/open_intent_scorer.py
3. إنشاء scripts/layer1_input/click_detector.py
4. إنشاء scripts/layer1_input/webhook_router.py
5. إنشاء scripts/layer2_decide/decision_fusion.py
6. إنشاء scripts/layer2_decide/script_variant_selector.py
7. إنشاء scripts/layer3_execute/owner_availability.py
8. ترقية auto_tasks.py إلى v4.0
9. ترقية auto_sequence.py
10. ترقية channel_router.py إلى v2.0
11. ترقية outcome_tracker.py إلى v2.1
12. اختبارات end-to-end
```

---

## 6. قواعد الإبقاء والحذف (Retention Rules)

### 6.1 متى نُبقي السكربت

- ✅ يُنفَّذ في pipeline يومي أو أسبوعي
- ✅ له consumer واضح (سكربت آخر يستهلكه)
- ✅ يكتب لـNotion أو يقرأ منها (له أثر تجاري)
- ✅ مُغطّى بـtests أو self-tests
- ✅ مُوثّق في CLAUDE.md

### 6.2 متى نحذف السكربت

- ❌ لم يُشغَّل منذ 30+ يوم
- ❌ لا يوجد consumer له
- ❌ مُكرَّر لوظيفة موجودة في سكربت آخر
- ❌ يتطلّب manual intervention دائماً
- ❌ غير مُوثّق

### 6.3 متى نؤرشف (بدل الحذف)

- 📦 كان يعمل لكن تم استبداله بإصدار أحدث
- 📦 مرجع تاريخي للفهم
- 📦 قد يُعاد تفعيله في المستقبل
- 📦 يحتوي على logic مفيد لكن في سكربت مُدمج الآن

---

## 7. توصيات قبل البدء

### 7.1 قبل الحذف

1. **أرشف في Git** — تأكد من الـcommit قبل الحذف
2. **ابحث عن الـreferences** — `grep -r "module_name"` عبر كامل الـrepo
3. **اختبر الـpipeline** — شغّل daily_sync بعد كل حذف للتأكد من عدم الكسر
4. **حدّث CLAUDE.md** — كل تغيير يجب أن ينعكس فوراً

### 7.2 قبل الدمج

1. **ارسم الـDependency Graph** — ما يستورد ماذا؟
2. **اختبر الـunit tests** قبل وبعد
3. **تأكّد من الـimports** — لا circular imports
4. **راقب حجم الملف** — إذا تجاوز 2000 سطر، أعد التفكير

### 7.3 قبل الإضافة

1. **هل هذا يحلّ ألم موجود؟** — لا تُضف سكربت "نظرياً مفيد"
2. **هل يمكن أن يكون دالة في سكربت موجود؟** — لا تُنشئ ملفات بلا سبب
3. **هل له consumer واضح؟** — إذا ما في consumer، لا تبنِ
4. **هل له tests؟** — لا سكربت جديد بدون self-tests

---

## 8. خلاصة قرارات هذا الفصل

| # | القرار | الأثر |
|---|--------|-------|
| REG1 | دمج prospecting من 12 إلى 4 ملفات | -67% تعقيد في هذا الموديول |
| REG2 | دمج escalation من 8 إلى 2 ملفات | -75% تعقيد في هذا الموديول |
| REG3 | حذف 5 ملفات متكرّرة أو غير مفعّلة | -7.5% من إجمالي السكربتات |
| REG4 | إضافة 17 سكربت جديد للطبقات (Agents + Layers) | بنية هندسية أوضح |
| REG5 | نقل `full_reset_notion.py` إلى `dev/` | تقليل مخاطر الإنتاج |
| REG6 | تجميد `morning_brief` و`dashboard_generator` | تركيز على ما يُستخدم فعلاً |
| REG7 | كل سكربت جديد يتطلّب self-test قبل الإنتاج | جودة أعلى |
| REG8 | قواعد واضحة للإبقاء/الحذف/الأرشفة | قرارات موضوعية لاحقاً |

---

**التالي:** [08_V12_MASTER_PLAN.md](08_V12_MASTER_PLAN.md) — الخطة الرئيسية والجدول الزمني.
