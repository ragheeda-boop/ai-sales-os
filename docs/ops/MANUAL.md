# AI Sales OS — Operator Manual

**للمستخدم التشغيلي فقط. هذا ليس CLAUDE.md. هذا دليلك اليومي.**

الإصدار: v8.3 — Activation-First + Pipeline Orchestration + Channel Router
آخر تحديث: 2026-04-18

---

## ✅ وضع Activation-First (v8.0)

النظام الآن في وضع **Activation-First**. تم إزالة شرط الحملات البريدية السابقة (emailer_campaign_ids) الذي كان يمنع دخول جهات الاتصال الجديدة.

**ما يعمل الآن:**
- **Apollo Sync** يجلب كل contact لديه owner + email (بدون شرط outreach سابق)
- **Lead Scoring** يُسجّل كل الـ contacts ويصنفهم HOT/WARM/COLD
- **Action Ready** يُقيّم 5 شروط ويفعّل checkbox
- **CPS Decision Layer** يحسب أولوية كل شركة (P1/P2/P3)
- **Action Engine v3.0** ينشئ مهام حسب Priority Tier
- **Auto Sequence** يُسجّل contacts في Apollo Sequences
- **📥 Lead Inbox** لا يزال يعمل للإدخال اليدوي

**الإضافة:** صفحة ⭐ اليوم الآن تعرض Tasks حقيقية (اتصل اليوم + تابع اليوم) بالإضافة إلى Lead Inbox.

---

## القاعدة الذهبية

كل صباح، افتح صفحة واحدة فقط: **⭐ اليوم** في Notion.
كل شيء تحتاجه لليوم موجود في تلك الصفحة.
إذا احتجت شيئًا آخر، افتح Lead Inbox أو هذا الدليل.
لا تفتح أي صفحة أخرى.

---

## 1. من أين أبدأ يومي؟

1. افتح Notion
2. اضغط على ⭐ **اليوم** في sidebar — الرابط المباشر: https://www.notion.so/33e69eddf30181548db3cbe78bfc7a71
3. ابدأ بقسم "📥 Leads جديدة" — افرز كل lead جديد
4. املأ قائمة "🎯 تركيز اليوم" بـ 3-5 أشياء مهمة

هذا كل شيء. لا تفكر. لا تفتح شيئًا آخر.

**الروابط المباشرة (أضفها إلى Favorites):**
- ⭐ اليوم: https://www.notion.so/33e69eddf30181548db3cbe78bfc7a71
- 📥 Lead Inbox: https://www.notion.so/b9ae8e060ca64fc9a7f5d8706e229b59

---

## 2. ماذا أفتح أولًا؟

| الوضع | افتح |
|---|---|
| بداية اليوم | ⭐ اليوم |
| التقيت بشخص جديد | 📥 Lead Inbox → + أضف Lead |
| شيء تعطّل | 🛠️ Runbook |
| نسيت كيف أفعل شيئًا | 📖 Manual (هذا الملف) |
| أي شيء آخر | ⭐ اليوم |

**ما لا تفتحه أبدًا:** Contacts DB، Companies DB، Tasks DB مباشرة. هذه خلفية. Notion يعرضها لك داخل صفحة "اليوم" تلقائيًا.

---

## 3. كيف أضيف lead جديد؟

**الطريقة الوحيدة:** افتح 📥 **Lead Inbox** → اضغط زر "+ أضف Lead جديد" في أعلى الصفحة → اختر template.

### الـ Templates المتاحة:

**➕ Lead يدوي** (للـ lead العام)
- املأ: الاسم، الشركة، الإيميل أو الهاتف
- Source: Manual (تلقائي)
- Status: New (تلقائي)

**🤝 Lead من علاقة شخصية** (للـ warm intro)
- املأ نفس الحقول + ملاحظة سريعة عن السياق
- Source: Referral (تلقائي)
- Warm Signal: ✅ (تلقائي)
- Status: Review (تلقائي — مراجعة فورية)

**💳 بطاقة عمل / مؤتمر**
- املأ الحقول المتاحة على البطاقة
- Source: Other (BusinessCard)
- Status: New

**ممنوع:** لا تضف سجلًا مباشرة في Contacts DB. أبدًا. حتى لو كنت مستعجلًا.

---

## 4. كيف أراجع البريد الوارد (Lead Inbox)؟

**متى:** آخر 10 دقائق من اليوم (16:45-16:55).

**كيف:**
1. افتح 📥 Lead Inbox → view "جديد"
2. لكل سجل، اسأل نفسك سؤالًا واحدًا: **"هل هذا lead حقيقي ومناسب؟"**
3. اختر واحدًا من 4 قرارات:

| القرار | ماذا تفعل |
|---|---|
| ✅ نعم، مناسب | Status = Qualified، اربط بـ Company (أو أنشئ جديدة)، ثم Status = Moved |
| ❌ غير مناسب | Status = Rejected، اكتب السبب (Not ICP / Low Quality / Out of Scope) |
| 👯 مكرر | Status = Duplicate |
| 🤔 غير واضح | Status = Review (ارجع له غدًا) |

**الهدف:** 0 سجلات بـ Status = New في نهاية اليوم.

---

## 5. كيف أفرز الـ Leads الجديدة؟ (Bootstrap)

صفحة "اليوم" → قسم **"📥 Leads جديدة"**.

لكل lead جديد، اسأل نفسك سؤالًا واحدًا: **"هل هذا lead حقيقي ومناسب؟"**

| القرار | ماذا تفعل |
|---|---|
| ✅ مناسب وواضح | Status = Qualified |
| 🤔 يحتاج مراجعة | Status = Review |
| ❌ غير مناسب | Status = Rejected + اكتب السبب |
| 👯 مكرر | Status = Duplicate |

**الهدف:** 0 سجلات بـ Status = New في نهاية اليوم.

---

## 6. كيف أنقل lead إلى CRM الحقيقي؟ (Bootstrap)

صفحة "اليوم" → قسم **"✅ Leads مؤهلة وجاهزة للنقل"**.

لكل lead في هذه القائمة:
1. افتح السجل
2. انسخ البيانات يدويًا إلى Contacts DB (أنشئ Contact + اربطه بـ Company)
3. ارجع إلى Lead Inbox → غيّر Status إلى **Moved**
4. هذا السجل سينتقل تلقائيًا إلى قسم "🚚 Leads نُقلت إلى CRM"

**هذه هي العملية الوحيدة اليوم.** لا تحاول تشغيل auto_tasks أو opportunity_manager. لسنا جاهزين بعد.

---

## 7. ما هو "تركيز اليوم"؟ (Bootstrap)

صفحة "اليوم" → قسم **"🎯 تركيز اليوم"**.

قائمة يدوية (checkboxes). كل صباح، اكتب 3-5 أشياء مهمة لليوم:
- مكالمة مع شخص محدد
- إرسال عرض لشركة محددة
- متابعة lead معين
- أي شيء حقيقي يحتاج فعلًا

**هذه قائمة يدوية، ليست محسوبة من النظام.** النظام لا يعرف أولوياتك بعد. أنت تعرف.

قسم **"💼 الصفقات"** غير موجود في Bootstrap Mode — سيعود في v1.0 عندما تكون هناك Opportunities حقيقية.

---

## 8. ماذا أفعل في نهاية اليوم؟

**16:45-16:55** — راجع Lead Inbox (كما في القسم 4)
**16:55-17:00** — اكتب ملاحظة سطر واحد في toggle "📝 ملاحظات اليوم":
- ما أفضل إنجاز اليوم؟
- ما أكبر عائق؟

**أغلق Notion. انتهى اليوم.**

لا تفتح GitHub Actions. لا تشغّل سكربتات. لا تراجع dashboards.

---

## 9. الأوامر القليلة التي أحتاجها فقط

**كل شيء تقريبًا يعمل تلقائيًا.** لكن هذه 4 أوامر فقط قد تحتاجها يدويًا:

```bash
# 1. استيراد قائمة leads من CSV
python scripts/intake/import_list.py path/to/file.csv --source Import

# 2. فحص جودة البيانات (شهريًا)
python scripts/governance/data_governor.py --dry-run

# 3. إذا فقدت يومًا من البيانات (backfill)
python scripts/core/daily_sync.py --mode backfill --days 3

# 4. تقرير أسبوعي نصي
python scripts/monitoring/morning_brief.py --days 7 --output weekly.md
```

**احفظ هذه الأربعة فقط.** كل شيء آخر تلقائي أو عبر Notion.

---

## 10. ما لا أفعله أبدًا

- ❌ لا تضف سجلًا مباشرة في Contacts DB أو Companies DB
- ❌ لا تعدّل Task Status يدويًا بدون ملء Call Outcome
- ❌ لا تشغّل `daily_sync.py --mode full` إلا في حالة إعادة بناء كاملة (يستغرق 2-4 ساعات)
- ❌ لا تشغّل `muhide_strategic_analysis.py` بدون `--limit`
- ❌ لا تحذف سجلًا من Lead Inbox (استخدم Rejected)
- ❌ لا تفتح أكثر من 3 صفحات Notion في نفس الوقت
- ❌ لا تعدّل قواعد Notion الخلفية (Contacts, Companies, Tasks) يدويًا
- ❌ لا تفتح dashboards القديمة (هي في Archive لسبب)
- ❌ لا تقلق بشأن GitHub Actions — إذا حصل خطأ، صفحة "اليوم" ستعرض 🔴
- ❌ لا تحاول "فهم كل شيء" — افهم فقط ما يخصك اليوم

---

## 11. كيف أعرف أن النظام يعمل؟

صفحة "اليوم" → رأس الصفحة:
- 🟢 Apollo Sync: آخر تشغيل [timestamp قريب] → كل شيء تمام
- 🔴 Apollo Sync: فشل / قديم → افتح Runbook

**لا تفتح GitHub Actions logs يوميًا.** فقط إذا رأيت 🔴.

---

## 12. إذا شيء تعطّل

لا تحاول إصلاح بنفسك قبل قراءة 🛠️ **Runbook** → قسم "Failure Recovery".

إذا لم يساعد Runbook:
- افتح محادثة في Cowork
- اكتب: "النظام معطل — استخدم `pipeline-health-monitor` skill لفحصه"
- اتبع التوجيهات

---

## ملخص اليوم التشغيلي في 10 أسطر (Bootstrap)

1. 9:00 — افتح ⭐ اليوم
2. 9:05 — افرز "📥 Leads جديدة" (New → Review/Qualified/Rejected)
3. 9:30 — اعمل على "🔍 Leads تحت المراجعة" (قرار نهائي لكل واحد)
4. 11:00 — انقل كل ✅ Qualified إلى Contacts DB يدويًا → Status = Moved
5. 12:00 — غداء
6. 14:00 — نفّذ قائمة "🎯 تركيز اليوم" (اتصالات/إيميلات يدوية)
7. 16:00 — جولة ثانية على Lead Inbox
8. 16:45 — تأكد: 0 في Status = New
9. 16:55 — اكتب ملاحظة اليوم
10. 17:00 — أغلق Notion

**انتهى.**
