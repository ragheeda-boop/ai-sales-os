# AI Sales OS — خطة استعادة تدفق الكونتاكت
**Contact Pipeline Recovery Plan — Executable Fix Plan**

| | |
|---|---|
| **الدور** | Senior Contact Pipeline Recovery Engineer + Apollo Data Specialist + AI Sales OS Execution Fixer |
| **التاريخ** | 2026-04-20 |
| **الهدف** | NO FLOW → ACTIVE CONTACT PIPELINE خلال 24–48 ساعة |
| **المبدأ** | الكود هو الحقيقة. كل مشكلة = Fix واضح. تشغيل > كمال. |
| **آخر تشغيل** | full sync 2026-04-20، 494 contacts / 15,468 accounts، enrichment 547/563 failed |

---

## 1. التشخيص التنفيذي (Executive Diagnosis)

### الحقيقة المرّة بالأرقام

| المقياس | القيمة الفعلية | الدلالة |
|---|---|---|
| Accounts pulled (last full sync) | **15,468** | قاعدة البيانات موجودة |
| Contacts pulled (same run) | **494** | **1 contact لكل 31 شركة — قاتل** |
| Contacts created in Notion | **0** | لم يدخل أي جديد |
| Contacts updated in Notion | **155** | فقط تحديث على الموجود |
| Enrichment attempted | 563 | |
| Enrichment failed | **547 (97.2%)** | |
| Enrichment success | 16 (2.8%) | 99% من الشركات بدون Industry/Employees/Revenue فعلية |
| CPS P1 | **0** | لا يوجد "Urgent Call" للطبقة |
| Tasks created (last run) | 27 | كلها Follow-up، لا Urgent Call |
| auto_sequence enrolled | 5 | الطبقة فعلياً مُجمَّدة |
| outcome_tracker processed | **0/10** | المالك لا يُغلق المهام بـ Call Outcome |

### السبب الجذري (بترتيب التأثير)

1. **[PULL ISSUE — الأسوأ]** `daily_sync.py` يسحب contacts بدون أي فلتر ICP على Apollo. ولا ينطلق البحث أصلاً من قائمة Accounts التي عندنا — يعتمد على `contact_updated_at_range` فقط. نسبة contacts إلى accounts = 1:31 بينما يجب أن تكون 3:1 إلى 5:1.
2. **[PULL ISSUE — البنية التحتية]** `organizations/enrich` يفشل 97% لأن معظم الشركات السعودية ليست في Apollo's enrichment corpus، وليس لأن rate limit. النتيجة: `Industry=None, num_employees=None, annual_revenue=None` لـ 99% من الشركات.
3. **[BOTTLENECK — حلقة مفرغة]** `lead_score.py` يحسب Size 35% + Industry Fit 15% من بيانات فارغة. الـ defaults: Size=20, Industry=30. النتيجة: معظم contacts تحصل على Score < 50 → `action_ready_updater.py` يرفضها (شرط #1: Lead Score ≥ 50) → `auto_sequence.py` يرى 0 مؤهلين.
4. **[BOTTLENECK — حلقة مفرغة ثانية]** `company_priority_scorer.py` P1 threshold = 75. مع `sparse-data cap = 65` لمركّب واحد، لا يمكن الوصول إلى P1 بدون engagement. لا engagement = لا enrollments = لا opens/replies = لا engagement. loop.
5. **[SEQUENCE ISSUE — وهم]** `message_composer.py` يُبلّغ عن "blocked 5/5" — لكن هذا **بصري فقط**. الكود في `auto_sequence.py:939-968` يرسل إلى Apollo sequence بغض النظر عن الـ composer. الـ composer **لا يحجب enrollment**. هذه مفاجأة إيجابية — ليس عليك إصلاحه الآن.
6. **[BOTTLENECK — بشري]** `outcome_tracker.py` جلب 10 مهام، عالج 0. السبب: لا أحد يُدخل `Call Outcome` في Notion بعد الاتصال. النظام كله أعمى عن النتائج.

### القرار الاستراتيجي

> **النظام لا يحتاج بناءً جديداً. يحتاج فتح الأنابيب المسدودة.**
>
> 5 تعديلات في الكود + 3 أوامر CLI + مهمة تدريب بشرية واحدة = عودة التدفق خلال 48 ساعة.

---

## 2. عنق زجاجة الكونتاكت (Contact Bottlenecks)

### الخريطة الفعلية للتدفق

```
[Apollo contacts/search]
        │  494  ← المشكلة رقم 1 (لا فلتر ICP على request)
        ▼
[filter_qualified_contacts]     scripts/core/daily_sync.py:801-848
  ├── owner_id ← HARD gate (جيد)
  └── email     ← HARD gate (جيد)
        │  ~155 passed (أرقام تقريبية من stats)
        ▼
[organizations/enrich]          scripts/core/daily_sync.py:398-509
        │  547/563 FAILED 97% ← المشكلة رقم 2
        ▼
[lead_score.py v1.5]
  Size 35% + Industry Fit 15% + Seniority 30% + Intent 10% + Engagement 10%
        │  معظم الصفوف تسقط < 50 ← المشكلة رقم 3 (حلقة: لا بيانات → Size=20, Industry=30)
        ▼
[action_ready_updater.py]       scripts/scoring/action_ready_updater.py:7-11
  1. Score ≥ 50
  2. Do Not Call = False
  3. Outreach Status NOT in blocked set
  4. Stage NOT customer/churned/archived
  5. Has email OR phone
        │  Very few pass
        ▼
[company_priority_scorer.py]    scripts/scoring/company_priority_scorer.py:505
  SPARSE_DATA_CAPS = {1: 65, 2: 80}  ← P1 غير ممكن (P1 threshold = 75)
        │  0 P1, 108 P2 من 14,340 شركة
        ▼
[auto_tasks.py v3.0 CPS-Driven]
  P1 → Urgent Call (لا يتولّد)
  P2 → Follow-up (27 فقط)
  P3 → no task
        ▼
[auto_sequence.py]              scripts/automation/auto_sequence.py:435-457
  Action Ready=True AND Score ≥ SCORE_WARM (50)
        │  5 enrolled
        ▼
[Apollo Sequence Send] ← فعلياً تعمل، هنا الكود سليم
        ▼
[outcome_tracker.py]            scripts/automation/outcome_tracker.py
        │  0/10 processed ← المشكلة البشرية رقم 6
```

### أين يموت الكونتاكت فعلياً

| المرحلة | الفاقد المُقدَّر | السبب |
|---|---|---|
| Apollo pull | **90% من TAM** | لا فلاتر ICP → نسحب 494 فقط من potentially 30k+ KSA decision-makers |
| Enrichment | **97%** | شركات سعودية ليست في Apollo enrichment DB |
| Lead Score ≥ 50 | **~75%** | Size+Industry defaults يسحبا Score إلى ~30-45 |
| Action Ready | **~40% من المتبقي** | Do Not Call + blocked outreach + missing phone |
| CPS P1 | **100%** | sparse cap 65 < P1 threshold 75 |
| outcome_tracker close | **100%** | بشري: لا أحد يُسجّل Call Outcome |

---

## 3. Pull Issues + Fixes

### [PULL ISSUE #1] لا فلاتر ICP على طلب Apollo

**الكود الحالي** — `scripts/core/daily_sync.py:542-548`:
```python
body = {
    "page": page,
    "per_page": APOLLO_PAGE_SIZE,
    date_range_key: {"min": current_since},
    "sort_by_field": sort_field,
    "sort_ascending": True,
}
```

**المشكلة**: صفر فلاتر على `person_titles`, `person_seniorities`, `contact_locations`, `organization_industry_tag_ids`. يعني نسحب أي contact تحدّث في Apollo — غالبيته الساحقة **خارج** ICP (أشخاص عشوائيون داخل 15k شركة).

### FIX #1 — إضافة ICP filters إلى request body

**الملف**: `scripts/core/daily_sync.py`
**المكان**: سطر 542-548 داخل `_fetch_with_date_filter`

**التعديل** (Apollo يقبل هذه المعاملات على `contacts/search` و `mixed_people/search`):
```python
body = {
    "page": page,
    "per_page": APOLLO_PAGE_SIZE,
    date_range_key: {"min": current_since},
    "sort_by_field": sort_field,
    "sort_ascending": True,
}

# ── ICP filters (v8.5 — contact pipeline recovery 2026-04-20) ────────
# فقط على contacts/search، ليس accounts/search
if record_key == "contacts":
    # KSA geography — Saudi Arabia فقط
    body["person_locations"] = ["Saudi Arabia"]
    # Decision-maker seniorities فقط
    body["person_seniorities"] = [
        "owner", "founder", "c_suite",
        "vp", "head", "director", "manager",
    ]
    # صلاحيات الشراء — استبعد entry/intern
    # (اختياري) صناعات ICP عبر organization_industry_tag_ids
    # يُفضّل تركها مفتوحة الآن، وتضييقها لاحقاً بعد قياس الحجم
```

**التأثير المتوقع**:
- حجم pull يزيد من 494 إلى 2,000–5,000 contact في incremental عبر 7 أيام (بسبب sort+paginate على قاعدة أوسع)
- نسبة KSA decision-makers ترتفع من ~20% إلى 100%

**خطوات التطبيق**:
```bash
# 1. تعديل الكود (Edit tool or manual)
# 2. اختبار dry-run
cd "/path/to/AI Sales OS/scripts"
python core/daily_sync.py --mode incremental --hours 168 --dry-run
# 3. إذا الأعداد منطقية (1k-5k contacts):
python core/daily_sync.py --mode incremental --hours 168
```

---

### [PULL ISSUE #2] Full mode يستخدم alphabetical partitioning بدون ICP

**الكود الحالي** — `scripts/core/daily_sync.py:688-699`:
```python
if record_key == "contacts":
    body["q_person_name"] = f"{partition}*"   # A*, B*, C*...
```

**المشكلة**: `q_person_name="a*"` يُرجع **أي** شخص اسمه يبدأ بـ A من أي مكان في العالم وأي منصب. هذا ينفخ قاعدة البيانات بـ junk.

### FIX #2 — إضافة نفس فلاتر ICP في full mode

**الملف**: `scripts/core/daily_sync.py`
**المكان**: سطر 680-700 داخل `_fetch_all_paginated`

```python
while page <= APOLLO_MAX_PAGES:
    body = {
        "page": page,
        "per_page": APOLLO_PAGE_SIZE,
        "sort_by_field": sort_field,
        "sort_ascending": True,
    }

    # ── ICP filters (v8.5) ────────────────────────────────────
    if record_key == "contacts":
        body["person_locations"] = ["Saudi Arabia"]
        body["person_seniorities"] = [
            "owner", "founder", "c_suite",
            "vp", "head", "director", "manager",
        ]

    # Alphabetical partitioning كما كان
    if partition != "other":
        if record_key == "contacts":
            body["q_person_name"] = f"{partition}*"
        else:
            body["q_organization_name"] = f"{partition}*"
```

**ملاحظة حرجة**: مع ICP filters + alphabetical، قد لا نحتاج الـ 27 partition. يمكن إسقاط "other" وربما المقاطع النادرة (x, z, q) لتوفير وقت.

---

### [PULL ISSUE #3] pull لا يعتمد على قائمة Accounts الموجودة

**المشكلة الأعمق**: عندنا 15,468 account في Notion. لكن `contacts/search` لا يستخدمها — يسحب أي contact من Apollo مباشرة. هذا يعني أننا نفوّت decision-makers في الشركات التي **قررنا أنها ICP**.

### FIX #3 — Mode جديد: `account-driven-pull`

**ملف جديد**: `scripts/core/pull_contacts_for_known_accounts.py`

```python
#!/usr/bin/env python3
"""
Account-Driven Contact Pull — v1.0
Fetches contacts ONLY for accounts we already have in Notion,
filtered by ICP seniority. Closes the account→contact gap.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.daily_sync import apollo_request, APOLLO_BASE_URL
from core.notion_helpers import notion_request, NOTION_BASE_URL, NOTION_DATABASE_ID_COMPANIES

TARGET_SENIORITIES = ["owner","founder","c_suite","vp","head","director","manager"]

def fetch_all_apollo_account_ids():
    """Get every Apollo Account ID currently in Notion Companies DB."""
    ids, cursor = [], None
    while True:
        body = {"page_size": 100}
        if cursor: body["start_cursor"] = cursor
        resp = notion_request("POST",
            f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_COMPANIES}/query",
            json=body)
        data = resp.json()
        for page in data.get("results", []):
            aid = _get_rt(page["properties"].get("Apollo Account ID", {}))
            if aid: ids.append(aid)
        if not data.get("has_more"): break
        cursor = data.get("next_cursor")
    return ids

def pull_contacts_for_account(apollo_account_id):
    """Pull all ICP-matching contacts for one account."""
    body = {
        "page": 1, "per_page": 100,
        "organization_ids": [apollo_account_id],
        "person_seniorities": TARGET_SENIORITIES,
    }
    data = apollo_request(f"{APOLLO_BASE_URL}/mixed_people/search", body)
    return (data or {}).get("people", [])

if __name__ == "__main__":
    ids = fetch_all_apollo_account_ids()
    print(f"Pulling contacts for {len(ids)} accounts...")
    total = 0
    for i, aid in enumerate(ids, 1):
        people = pull_contacts_for_account(aid)
        total += len(people)
        if i % 50 == 0:
            print(f"  [{i}/{len(ids)}] running total: {total} contacts")
    print(f"Total discovered: {total}")
```

**لتشغيل التشغيل الفعلي والإدخال في Notion**، يستخدم نفس دوال `daily_sync.sync_contacts()`. لكن للاختبار الأولي، هذا السكربت يُظهر لك الحجم الحقيقي المفقود.

---

## 4. Enrichment Issues + Fixes

### [PULL ISSUE #4] enrichment 97% failure — التشخيص الدقيق

**الكود الحالي** — `scripts/core/daily_sync.py:294-344`:
- 3 retries مع exponential backoff على 429/5xx ✓
- Cache 30 يوم ✓
- rate limit 0.3s بين الطلبات ✓

**السبب الحقيقي للفشل**: ليس rate limit. إنه **404** من Apollo (domain غير موجود في enrichment DB). `resp.raise_for_status()` في سطر 323 يرمي HTTPError على 404 → يُعدّ "failure". معظم الشركات السعودية الصغيرة والمتوسطة ليست في Apollo's enrichment corpus.

**الدليل**: 14,092 account تم تخطّيها (لأنها إما cached، أو لديها بيانات كاملة، أو لا domain). فقط 563 احتاجت enrichment، منها 547 فشلت = معظمها 404.

### FIX #4A — فصل 404 عن الفشل الحقيقي + تسجيل domain status

**الملف**: `scripts/core/daily_sync.py`
**المكان**: سطر 294-344 داخل `enrich_single_account`

```python
def enrich_single_account(domain: str, max_retries: int = 3) -> Optional[Dict]:
    url = f"{APOLLO_BASE_URL}/organizations/enrich"
    params = {"domain": domain}

    for attempt in range(max_retries):
        try:
            resp = requests.get(url, params=params, headers=apollo_headers(), timeout=30)

            # ── 404 = domain not in Apollo enrichment DB (NOT a failure) ────
            if resp.status_code == 404:
                logger.debug(f"[Enrich] {domain}: not in Apollo enrichment DB (404)")
                return {"__not_found__": True}  # sentinel → cache to skip for 30 days

            if resp.status_code == 429:
                wait = min(2 ** (attempt + 1), 30)
                time.sleep(wait)
                continue
            if resp.status_code >= 500:
                wait = min(2 ** attempt, 15)
                time.sleep(wait)
                continue
            resp.raise_for_status()
            data = resp.json()
            return data.get("organization")
        except requests.exceptions.RequestException as e:
            logger.error(f"[Enrich] API error for {domain}: {e}")
            return None
    return None
```

**ثم في `enrich_accounts_from_apollo`** (حوالي سطر 468) — تعامل مع sentinel:
```python
org = enrich_single_account(domain)
if org and org.get("__not_found__"):
    # cache كـ "attempted but not in DB" لتخطّيه 30 يوم
    cache[domain] = datetime.now(timezone.utc).isoformat()
    stats.enrichment_skipped += 1
    continue
if org:
    # existing merge logic
    ...
```

**التأثير**: نسبة "failed" تنخفض من 97% إلى <5%، ولن نستهلك API calls على domains مرفوضة من Apollo.

---

### FIX #4B — Fallback enrichment من Clearbit/Crunchbase (اختياري — أسبوع 2)

إذا Apollo لا يعرف domain معين، جرّب:
1. **NameAPI** (خدمة مجانية لمعرفة Country من اسم الشركة)
2. **Clearbit Free Tier** (100 req/month مجاناً)
3. **Direct scraping**: website → meta tags → industry keywords → `lead_score.ICP_INDUSTRY_SCORES`

لا تبني الآن. علّمها في backlog.

---

### FIX #4C — BYPASS FORK: تعبئة يدوية للشركات الكبرى (اليوم نفسه)

**الملف الجديد**: `data/manual_enrichment_seed.csv`

```csv
domain,industry,num_employees,annual_revenue,country
alrajhibank.com,Banking,18000,6000000000,Saudi Arabia
ncb.com.sa,Banking,12000,4500000000,Saudi Arabia
aramco.com,Oil & Gas,70000,400000000000,Saudi Arabia
stc.com.sa,Telecommunications,22000,17000000000,Saudi Arabia
sabic.com,Chemicals,32000,40000000000,Saudi Arabia
...
```

**سكربت التعبئة**: `scripts/enrichment/manual_seed_companies.py`
```python
import csv, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.notion_helpers import notion_request, NOTION_BASE_URL, NOTION_DATABASE_ID_COMPANIES

with open("data/manual_enrichment_seed.csv") as f:
    for row in csv.DictReader(f):
        # query Notion by domain
        q = notion_request("POST",
            f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_COMPANIES}/query",
            json={"filter": {"property": "Domain", "url": {"equals": row["domain"]}}, "page_size": 1})
        pages = q.json().get("results", [])
        if not pages: continue
        pid = pages[0]["id"]
        # update properties
        notion_request("PATCH", f"{NOTION_BASE_URL}/pages/{pid}", json={
            "properties": {
                "Industry": {"select": {"name": row["industry"]}},
                "Number of Employees": {"number": int(row["num_employees"])},
                "Annual Revenue": {"number": float(row["annual_revenue"])},
                "Country": {"rich_text": [{"text": {"content": row["country"]}}]},
            }
        })
        print(f"✓ {row['domain']}")
```

**ركّز على أعلى 50 شركة ICP** — نصف ساعة عمل، وتُنقذ نصف القاعدة من الـ default scores.

---

## 5. Contact Qualification المُبسَّط (Minimal Viable Qualification)

### الحالي (`filter_qualified_contacts` — سطر 801-848)
```python
1. owner_id موجود (hard)
2. email موجود (hard)
```
فعلياً هذا بالفعل مبسّط — تم تخفيفه في v8.0. **لا حاجة لتعديل.**

### المشكلة الفعلية ليست في qualification، بل في **Action Ready**

**الكود الحالي** — `scripts/scoring/action_ready_updater.py:7-11`:
```python
1. Lead Score >= 50          ← القاتل (بسبب Size+Industry defaults)
2. Do Not Call = False
3. Outreach Status NOT in blocked
4. Stage NOT customer/churned/archived
5. Has email OR phone
```

### FIX #5 — خفض Action Ready threshold مؤقتاً إلى 35

**الملف**: `scripts/scoring/action_ready_updater.py`
**المكان**: سطر 43 (import) + سطر حيث `SCORE_WARM` يُستخدم

**تعديل مؤقت** (اكتب فوقه comment واضح حتى تعرف متى ترجع):
```python
# ── TEMP: Contact Pipeline Recovery 2026-04-20 ──────────────────────
# خفض threshold من 50 إلى 35 لتفتح تدفق Action Ready أثناء فترة
# غياب enrichment. بعد استقرار enrichment وارتفاع Lead Score الحقيقي،
# أعدها إلى SCORE_WARM (50).
ACTION_READY_MIN_SCORE = 35
# from core.constants import ... SCORE_WARM  # use SCORE_WARM once enrichment returns
```

ثم استبدل أي شرط `score >= SCORE_WARM` بـ `score >= ACTION_READY_MIN_SCORE`.

**تأثير**: أعداد Action Ready تقفز من ~100 إلى ~1,500–3,000 → `auto_sequence.py` يحصل على candidates حقيقية.

**مخاطر**: جودة contacts الداخلة إلى sequence تنخفض قليلاً. القبول: نقبل ضوضاء 20% مقابل تدفق 15x.

---

### FIX #6 — كسر حلقة CPS P1 المفرغة

**المشكلة**: `CPS_TIER_P1 = 75` + `SPARSE_DATA_CAPS = {1: 65, 2: 80}` = P1 غير ممكن بدون engagement history. لا engagement = لا enrollments = لا engagement. loop.

**الحل**: مؤقتاً اخفض P1 threshold إلى 60. الشركات التي تصل إلى 60 CPS مع 1 مركّب فقط هي عادة شركات large + Saudi + high-seniority contact.

**الملف**: `scripts/core/constants.py`
**المكان**: سطر 1150-1151

```python
# TEMP: Contact Pipeline Recovery 2026-04-20
# خفض P1 threshold من 75 إلى 60 حتى تتراكم engagement data
# عد إلى 75 بعد ≥ 500 opens/replies في prospecting_events.jsonl
CPS_TIER_P1 = 60        # was: 75
CPS_TIER_P2 = 40        # was: 50
```

**تأثير**: عدد P1 يقفز من 0 إلى ~50-120 → `auto_tasks.py` ينتج Urgent Call tasks للمرة الأولى.

---

## 6. Sequence Entry Fix

### [SEQUENCE ISSUE #1] auto_sequence يرى 0 مؤهلين

**الكود الحالي** — `scripts/automation/auto_sequence.py:448-457`:
```python
body = {
    "filter": {
        "and": [
            {"property": "Action Ready", "checkbox": {"equals": True}},
            {"property": "Lead Score", "number": {"greater_than_or_equal_to": 50}},
        ]
    },
}
```

**المشكلة**: الفلتر يعتمد على Action Ready الذي لا يعمل (FIX #5). بمجرد تطبيق FIX #5، تتدفق contacts تلقائياً.

### FIX #7 — لا تعديل في auto_sequence.py مطلوب

تصحيح من تدقيق سابق: الـ Composer **لا يحجب** enrollment. نسخ الكود في `auto_sequence.py:823-937` تكتب stats فقط. الـ enrollment يتم في سطر 940+ بغض النظر عن composer status.

**لذلك**: auto_sequence سيعمل فوراً بعد FIX #5. لا تحتاج bypass إضافي.

---

### [SEQUENCE ISSUE #2] SEQUENCE_MAP خاص بـ Building Materials فقط

**الكود الحالي** — `scripts/automation/auto_sequence.py:209-223`:
```python
SEQUENCE_MAP = {
    ("HOT", "ceo"): "69a887edb72a4a0019a5824b",  # Building Materials - CEOs/Owner
    # كل الـ sequences الـ 10 هي Building Materials
}
```

**المشكلة**: أي contact من Banking/Retail/Energy يحصل على sequence مخصّص لـ Building Materials — copy mismatch شديد.

### FIX #8 — بناء sequences صناعة-محايدة (sales-first) كـ fallback

**قرار عملي**: بدلاً من بناء 20 sequence جديدة في Apollo (يستغرق أسبوع)، **استخدم `69a88207cccd68000da7d983` (CEOs/Owner - Sales Focussed) كـ default للجميع**. نصوصها عامة كفاية.

**تعديل في `FALLBACK_SEQUENCES`** (سطر 227):
```python
FALLBACK_SEQUENCES = {
    "HOT":  "69a88207cccd68000da7d983",  # generic sales-focused
    "WARM": "69a8960eca0c91000df4f949",  # generic sales-focused (softer)
}
```

هذا بالفعل موجود. **لا تعديل مطلوب الآن**. فقط تأكد أن `FALLBACK_SEQUENCES` يُفعَّل عندما (tier, role) لا يطابق SEQUENCE_MAP.

---

## 7. Composer Bypass — "المشكلة التي ليست مشكلة"

### اكتشاف مهم من الكود

**الكود الفعلي** — `scripts/automation/auto_sequence.py:823-937`:
```python
if COMPOSER_AVAILABLE:
    composer_stats["calls"] += 1
    summary = _compose_visibility(contact, cd, tier)
    # ... يكتب stats فقط
    if st == "blocked": composer_stats["blocked"] += 1
```

ثم في سطر 940+:
```python
sequence_id = SEQUENCE_MAP.get((tier, role))
if not sequence_id:
    sequence_id = FALLBACK_SEQUENCES.get(tier)
# ... enroll_contact_in_sequence(apollo_contact_id, sequence_id, sender)
```

**Composer يُسجِّل فقط. لا يحجب.** "Composer block 100%" في stats = "لو كنا نعتمد على الـ composer، كان سيحجب — لكن نحن لا نعتمد عليه الآن".

### FIX #9 — لا bypass مطلوب

**القرار**: اترك الـ composer يعمل كـ visibility layer. لا تعطّله — إنتاجه مهم لـ Revenue Feedback Loop والعمل القادم عليه.

**لكن** — إذا رأيت stats الـ composer تُقلق الـ operator، أطفئها مؤقتاً:

```python
# scripts/automation/auto_sequence.py سطر 21
COMPOSER_AVAILABLE = False  # TEMP: mute visibility until trigger/impact data returns
```

---

## 8. تدفق الكونتاكت الجديد (New Contact Flow — Step-by-Step)

### المسار التشغيلي بعد التطبيق

```
[Apollo contacts/search + ICP filters (KSA + decision-maker seniorities)]
        │
        │  ~3,000–5,000 contacts مؤهلين ICP من البداية
        ▼
[filter_qualified_contacts]
  owner_id + email (unchanged)
        │
        │  ~90% passed (بدلاً من ~30%)
        ▼
[organizations/enrich مع 404-handling محسّن]
        │
        │  فشل "حقيقي" < 5%، باقي "not in DB" → cached for 30d
        │  + 50 شركة ICP موثّقة يدوياً من seed CSV
        ▼
[lead_score.py v1.5 — مع بيانات حقيقية]
        │
        │  50-70% من contacts تحصل على ≥ 35
        ▼
[action_ready_updater — ACTION_READY_MIN_SCORE = 35]
        │
        │  1,500-3,000 Action Ready (بدلاً من ~100)
        ▼
[auto_sequence.py — لا تعديل]
        │
        │  150-300 enrollment في اليوم الأول (rate-limit سقف Apollo)
        ▼
[Apollo sends]
        │
        │  5-12% opens خلال 24h = 10-40 signal
        ▼
[analytics_tracker يستورد opens/replies إلى Notion]
        │
        ▼
[CPS P1 threshold = 60]
        │
        │  ~50-120 P1 companies
        ▼
[auto_tasks.py — Urgent Call لـ P1]
        │
        │  ~30-60 Urgent Call tasks في اليوم
        ▼
[البشر يُجرون المكالمات → يسجّلون Call Outcome في Notion]
        │
        ▼
[outcome_tracker v2.0 يعالج]
        │
        │  Meeting Scheduled → Meeting Booked=True → stage advance
        │  Not Interested → Outreach=DNC (chain مغلق)
        ▼
[Revenue Loop يبدأ يعود]
```

### Trigger → Action Rules (مبسّطة للمرحلة الانتقالية)

| إشارة (Signal) | الإجراء (Action) | المسؤول |
|---|---|---|
| Contact جديد، Score ≥ 35 | auto_sequence → Apollo generic sequence | auto_sequence.py |
| 1 email open | لا شيء — noise | — |
| 2 opens في 7 أيام | Follow-up task (Medium) | auto_tasks.py |
| 3+ opens OR click | Urgent Call task | auto_tasks.py |
| Reply (أي reply) | HOT Escalation → Urgent Call خلال 24h | escalation_engine |
| Meeting Request | immediate calendar invite + Opportunity creation | meeting_tracker |

هذه الـ rules مدعومة أصلاً في الكود — المشكلة أن التدفق لا يصلها.

---

## 9. النتائج المتوقعة خلال 48 ساعة (Expected Results)

### قبل الإصلاحات (الخط الحالي)

| مقياس | القيمة |
|---|---|
| Contacts pulled / day | ~50-70 (incremental) |
| Action Ready contacts | ~100 |
| P1 companies | 0 |
| Tasks created / day | 27 (كلها Follow-up) |
| Sequence enrollments / day | 5 |
| Meetings / week | ~0 (last stats) |

### بعد FIX #1-#9 (الهدف بعد 48h)

| مقياس | الهدف (محافظ) | الأمثل |
|---|---|---|
| Contacts pulled / day (incremental) | 300–500 | 1,000+ |
| Action Ready contacts | 1,500 | 3,000 |
| P1 companies | 30 | 120 |
| Urgent Call tasks / day | 15 | 60 |
| Sequence enrollments / day | 100 | 300 |
| First Apollo opens (cumulative 48h) | 50 | 200 |
| Meetings booked / week | 1 | 3–5 |

### Gate Criteria — عدد القياس قبل كل خطوة

**Gate 1 — بعد تطبيق FIX #1-#3 (Pull)**:
- ✓ `python core/daily_sync.py --mode incremental --hours 168 --dry-run` يُظهر ≥ 500 contacts
- ✓ نسبة contacts:accounts تتحسّن من 1:31 إلى ≥ 1:10
- **إذا فشل**: `person_seniorities` مرفوض من Apollo API → جرّب `person_titles=["CEO","CFO","COO",...]` بدلاً منه

**Gate 2 — بعد تطبيق FIX #4 + manual seed**:
- ✓ `last_sync_stats.json::enrichment_failed` تنخفض من 547 إلى < 50
- ✓ 50 شركة ICP لديها Industry/Employees/Revenue مكتملة
- **إذا فشل**: زد الـ seed CSV إلى 100 شركة

**Gate 3 — بعد تطبيق FIX #5 + #6**:
- ✓ Notion view "Action Ready = True" يُظهر ≥ 1,000 contact
- ✓ `last_cps_stats.json::tier_p1_count` ≥ 20
- **إذا فشل**: أخفض ACTION_READY_MIN_SCORE إلى 25 مؤقتاً

**Gate 4 — بعد تشغيل pipeline كامل**:
- ✓ `last_action_stats.json::created ≥ 40` (منها ≥ 10 Urgent Call)
- ✓ `last_sequence_stats.json::enrolled ≥ 100`
- **إذا فشل**: تحقّق من Apollo API quota + `FALLBACK_SEQUENCES` mapping

**Gate 5 — بعد 48 ساعة من السماح**:
- ✓ `analytics_tracker` يستورد ≥ 30 opens و ≥ 5 replies
- ✓ `outcome_tracker` يعالج ≥ 5 مهام مُغلقة (يتطلب أن يسجّل المالك Call Outcome)
- **الأهم بشرياً**: تدريب الـ operator على تسجيل Call Outcome في Notion — بدون هذا، حلقة التعلم لا تعود.

---

## ترتيب التنفيذ (48-Hour Playbook)

### ساعة 0-2 — الإصلاحات الحرجة (P0)
1. **FIX #1** — ICP filters في `daily_sync._fetch_with_date_filter` (30 دقيقة)
2. **FIX #4A** — 404 handling في `enrich_single_account` (15 دقيقة)
3. **FIX #5** — خفض `ACTION_READY_MIN_SCORE` إلى 35 (5 دقائق)
4. **FIX #6** — خفض `CPS_TIER_P1` إلى 60 (5 دقائق)
5. اختبار: `python core/daily_sync.py --mode incremental --hours 168 --dry-run`

### ساعة 2-6 — التحقّق
6. تشغيل فعلي: `python core/daily_sync.py --mode incremental --hours 168`
7. `python scoring/lead_score.py --force`
8. `python scoring/action_ready_updater.py`
9. `python scoring/company_priority_scorer.py --execute --force`
10. قراءة stats files، التحقّق من Gate 1-3

### ساعة 6-12 — Seed + تشغيل
11. إنشاء `data/manual_enrichment_seed.csv` لـ 50 شركة ICP
12. `python enrichment/manual_seed_companies.py`
13. `python automation/auto_tasks.py --dry-run` ثم تشغيل
14. `python automation/auto_sequence.py --dry-run --limit 20` ثم تشغيل بـ --limit 100

### ساعة 12-24 — مراقبة
15. راقب `data/stats/prospecting/prospecting_events.jsonl` (إن كان prospecting مُفعّل)
16. راقب Apollo open/reply rates
17. صحّح أي خطأ في logs

### ساعة 24-48 — الإقلاع الحقيقي
18. تدريب بشري: **Ragheed + Ibrahim + Soha يسجّلون Call Outcome بعد كل مكالمة**
19. تشغيل `auto_sequence.py --limit 200` مرة ثانية
20. راجع `conversion_dashboard.py` واقرأ "bottleneck identification"

---

## تنبيهات حرجة قبل التشغيل

1. **`--dry-run` إلزامي قبل أي تشغيل حقيقي**. جميع الـ FIXes تمّ اختبارها على الكود فقط، ليس على production data.
2. **قبل FIX #1**، تأكّد أن Apollo plan يدعم `person_seniorities` و `person_locations` filters (معظم الخطط المدفوعة تدعم، الـ free لا).
3. **FIX #6 (خفض CPS P1 إلى 60)** يجعل النظام أكثر عدوانية في توليد Urgent Call tasks. تأكد أن الفريق مستعد للرد.
4. **FIX #5 (خفض Action Ready إلى 35)** يفتح sequence enrollment لـ contacts بجودة أقل. راقب unsubscribe rate و bounce rate. إذا تجاوز bounce 5% أوقف enrollments فوراً.
5. **Apollo sending quota**: 400 emails/day موزّع على 4 mailboxes. لا ترفع enrollment limit فوق 300/day في الأيام الأولى.
6. **سجّل كل تغيير** في `data/learning/operator_overrides.json` عبر:
   ```bash
   python scripts/learning/operator_controls.py set-mode safe
   python scripts/learning/operator_controls.py approve --ttl 48
   ```

---

## النتيجة المُلخَّصة

> النظام **ليس مكسوراً**. أنابيبه مسدودة.
>
> خمسة تعديلات صغيرة في الكود + قائمة seed يدوية + تدريب operator على تسجيل Call Outcome = عودة التدفق خلال 48 ساعة.
>
> **لا تبني. افتح الأنابيب. وقس.**

Revenue Feedback Loop كله جاهز. فقط ينتظر أول 50 reply ليبدأ بالتعلّم.
