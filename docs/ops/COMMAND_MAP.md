# AI Sales OS — Command Map

**كل سكربت، تصنيفه، ومتى يعمل. مرجع واحد فقط.**

الإصدار: v8.3 — Activation-First + Pipeline Orchestration + Channel Router
آخر تحديث: 2026-04-18

---

## دليل التصنيفات

| التصنيف | المعنى |
|---|---|
| **ACTIVE** | يعمل تلقائيًا كل يوم عبر GitHub Actions. لا تلمسه. |
| **BACKGROUND** | موجود ويعمل، لكن لا يُستدعى من المستخدم مباشرة. |
| **MANUAL ONLY** | يُشغَّل يدويًا عند الحاجة. ليس في pipeline التلقائي. |
| **FROZEN** | موجود في الكود لكن متوقف رسميًا. لا تُشغّله. |
| **ONE-TIME** | مهمة هجرة انتهت. لا تُعد تشغيله. |
| **DEPRECATED** | نسخة قديمة، تُؤرشف. |

---

## الجدول الكامل

### Core (المحرك)

| السكربت | التصنيف | متى يعمل | ماذا يفعل | الأمر |
|---|---|---|---|---|
| `core/daily_sync.py` | **ACTIVE** | يوميًا 7:00 AM KSA | Apollo → Notion sync (v8.0 Activation-First: owner+email فقط) | تلقائي في Job 1 (`--gate audit`) |
| `core/notion_helpers.py` | **BACKGROUND** | يُستدعى من سكربتات أخرى | Notion API utilities | — |
| `core/constants.py` | **BACKGROUND** | يُستورد من كل السكربتات | Field names + thresholds | — |
| `core/doc_sync_checker.py` | **MANUAL ONLY** | عند إنهاء جلسة تطوير | يكشف drift بين docs والكود | `python scripts/core/doc_sync_checker.py --strict` |

### Scoring

| السكربت | التصنيف | متى يعمل | ماذا يفعل | الأمر |
|---|---|---|---|---|
| `scoring/lead_score.py` | **ACTIVE** | يوميًا بعد sync | يُسجّل كل جهات الاتصال | تلقائي في Job 1 |
| `scoring/action_ready_updater.py` | **ACTIVE** | يوميًا بعد scoring | يضبط Action Ready checkbox | تلقائي في Job 1 |
| `scoring/company_priority_scorer.py` | **ACTIVE** | يوميًا بعد Action Ready | Decision Layer CPS + Priority Tier (P1/P2/P3) + Best Contact | تلقائي في Job 1 (`--execute --force`) |
| `scoring/score_calibrator.py` | **ACTIVE** (weekly) | الأحد 8:00 AM | يحلل أوزان scoring، review-only | تلقائي |

### Automation

| السكربت | التصنيف | متى يعمل | ماذا يفعل | الأمر |
|---|---|---|---|---|
| `automation/auto_tasks.py` | **ACTIVE** | يوميًا Job 2 | ينشئ مهام CPS-Driven (P1→Urgent Call/Strategic Email, P2→Follow-up/Scheduled Call) | تلقائي |
| `automation/auto_sequence.py` | **ACTIVE** | يوميًا Job 2 | يُدخل contacts في Apollo sequences | تلقائي |
| `automation/outcome_tracker.py` | **ACTIVE** | يوميًا Job 1 | v2.0 — يغلق loop Task → Contact بـ 6 outcomes + Sales Outcome | تلقائي (`--execute`) |
| `automation/lead_inbox_mover.py` | **MANUAL ONLY** | يدوي | ينقل Qualified leads إلى CRM | `python automation/lead_inbox_mover.py --mode forward` |
| `automation/channel_router.py` | **MANUAL ONLY** | يدوي (EO + Contractor) | v1.0 — 4-track classifier، WhatsApp/phone queue | `python automation/channel_router.py --execute` |

### Governance

| السكربت | التصنيف | متى يعمل | ماذا يفعل | الأمر |
|---|---|---|---|---|
| `governance/ingestion_gate.py` | **BACKGROUND** | مدمج في daily_sync | يفلتر بيانات Apollo الواردة | — |
| `governance/data_governor.py` | **MANUAL ONLY** | شهريًا | يدقق ويؤرشف غير المؤهل | `python scripts/governance/data_governor.py --dry-run` |
| `governance/audit_ownership.py` | **MANUAL ONLY** | شهريًا | يدقق فجوات الملكية | `python scripts/governance/audit_ownership.py` |
| `governance/pipeline_orchestrator.py` | **ACTIVE** | يوميًا Job 2 (`--limit 500`) | v1.0 — يضع tags للمصدر + Routing Authority + Next Best Engine | تلقائي |
| `governance/dedup_resolver.py` | **MANUAL ONLY** | عند الشك | v1.0 — يكشف تكرارات cross-pipeline (non-destructive) | `python scripts/governance/dedup_resolver.py` |
| `governance/full_reset_notion.py` | **⚠️ ADMIN ONLY** | أبداً في production | مسح كامل لقواعد البيانات | ⚠️ خطير |

### Enrichment

| السكربت | التصنيف | متى يعمل | ماذا يفعل | الأمر |
|---|---|---|---|---|
| `enrichment/job_postings_enricher.py` | **ACTIVE** | يوميًا Job 1 (`--limit 50`) | Intent proxy من Apollo jobs | تلقائي |
| `enrichment/analytics_tracker.py` | **ACTIVE** | يوميًا Job 1 (`--days 7`) | sync engagement من Apollo | تلقائي |
| `enrichment/ai_sales_actions_enricher.py` | **ACTIVE** | يوميًا Job 1 (`--execute --limit 200`) | يُحلل AI Sales Actions → sub-fields (AI Priority/Fit/Tone/Call Hook) | تلقائي |
| `enrichment/reply_intelligence.py` | **MANUAL ONLY** | يدوي / مجدول | يصنّف الردود (Status/Reason/Probability/Action) | `python enrichment/reply_intelligence.py --dry-run` |
| `enrichment/muhide_strategic_analysis.py` | **FROZEN** (batch) / **MANUAL ONLY** (--limit) | لا batch run | AI scoring شركات ضد ICP | فقط يدويًا مع `--limit ≤ 20` |

### Meetings

| السكربت | التصنيف | متى يعمل | ماذا يفعل | الأمر |
|---|---|---|---|---|
| `meetings/meeting_tracker.py` | **ACTIVE** | يوميًا Job 1 (`--days 7`) | sync الاجتماعات | تلقائي |
| `meetings/meeting_analyzer.py` | **ACTIVE** | يوميًا Job 2 (`--limit 10`) | AI analysis لملاحظات الاجتماع | تلقائي (يتطلب ANTHROPIC_API_KEY) |
| `meetings/opportunity_manager.py` | **ACTIVE** | يوميًا Job 1 | Meetings → Opportunities | تلقائي |

### Monitoring

| السكربت | التصنيف | متى يعمل | ماذا يفعل | الأمر |
|---|---|---|---|---|
| `monitoring/health_check.py` | **ACTIVE** | يوميًا Job 2 | فحص صحة pipeline | تلقائي |
| `monitoring/conversion_dashboard.py` | **ACTIVE** | يوميًا Job 2 (`--days 30`) | v1.0 — 8-stage funnel + owner perf + loss analysis | تلقائي |
| `monitoring/morning_brief.py` | **FROZEN** (daily) / **MANUAL ONLY** (weekly) | لا daily run | تقرير markdown | `python scripts/monitoring/morning_brief.py --days 7 --output file` |
| `monitoring/dashboard_generator.py` | **FROZEN** (daily) / **MANUAL ONLY** (monthly) | لا daily run | يولّد HTML dashboard | يدويًا شهريًا فقط عند الحاجة |

### Webhooks

| السكربت | التصنيف | متى يعمل | ماذا يفعل | الأمر |
|---|---|---|---|---|
| `webhooks/webhook_server.py` | **BACKGROUND** | on demand | Apollo webhook receiver | server mode |
| `webhooks/verify_links.py` | **MANUAL ONLY** | عند الشك | فحص روابط Contact-Company | `python scripts/webhooks/verify_links.py` |

### Pipelines الإضافية

| Pipeline | التصنيف | السبب |
|---|---|---|
| `pipelines/muqawil/` | **MANUAL ONLY** | 14K مقاول، تشغيل شهري |
| `pipelines/engineering_offices/` | **FROZEN** | inactive، all zeros |
| `pipelines/file_sync/` | **MANUAL ONLY** | sync مع Drive/GitHub عند الحاجة |

### Intake (يُبنى في أسبوع 2)

| السكربت | التصنيف | متى يعمل | ماذا يفعل | الأمر |
|---|---|---|---|---|
| `intake/import_list.py` | **MANUAL ONLY** (جديد) | عند استيراد CSV | يكتب في Lead Inbox | `python scripts/intake/import_list.py <file>` |

---

## ما يعمل تلقائيًا يوميًا — الخلاصة (v8.3)

Pipeline واحد، 2 jobs، 16 خطوة — Safe Execution Order (Decision #29):

**Job 1 (Sync → Signals → Score):**
1. `core/daily_sync.py --mode incremental --hours 26 --gate audit --enrich-mode missing`
2. `enrichment/ai_sales_actions_enricher.py --execute --limit 200`
3. `enrichment/analytics_tracker.py --days 7`
4. `automation/outcome_tracker.py --execute`
5. `meetings/meeting_tracker.py --days 7`
6. `meetings/opportunity_manager.py`
7. `enrichment/job_postings_enricher.py --limit 50`
8. `scoring/lead_score.py`
9. `scoring/action_ready_updater.py`
10. `scoring/company_priority_scorer.py --execute --force`

**Job 2 (Action → Track → Observe):**
11. `governance/pipeline_orchestrator.py --contacts-only --limit 500`
12. `automation/auto_tasks.py`
13. `automation/auto_sequence.py --limit 50`
14. `meetings/meeting_analyzer.py --limit 10` (اختياري — يحتاج ANTHROPIC_API_KEY)
15. `monitoring/health_check.py`
16. `monitoring/conversion_dashboard.py --days 30`

**Weekly:**
- `scoring/score_calibrator.py --days 30 --export` (Sundays, review only)

**Frozen (ليس في pipeline التلقائي):** `morning_brief.py`، `dashboard_generator.py`

---

## ما يعمل يدويًا — الخلاصة

فقط 4 أوامر تحتاج حفظها:

```bash
# استيراد قائمة
python scripts/intake/import_list.py <file.csv> --source Import

# فحص جودة شهري
python scripts/governance/data_governor.py --dry-run

# Backfill عند فقدان بيانات
python scripts/core/daily_sync.py --mode backfill --days 3

# تقرير أسبوعي
python scripts/monitoring/morning_brief.py --days 7 --output weekly.md
```

كل شيء آخر: يدوي على أساس "عند الحاجة"، يُراجَع في هذا الملف أولًا.

---

## ما لا يعمل بعد اليوم (Frozen List)

**لا تُشغّل هذه:**

1. `muhide_strategic_analysis.py` بدون `--limit` — يستهلك Claude credits ويلوث البيانات
2. `pipelines/engineering_offices/` — pipeline خامد
3. `dashboard_generator.py` في GitHub Actions اليومي — سيُعلَّق في `.github/workflows/daily_sync.yml`
4. `morning_brief.py` في GitHub Actions اليومي — سيُعلَّق
5. `cleanup_overdue_tasks.py` — one-time انتهى
6. `fix_seniority.py` — one-time انتهى
7. `outcome_tracker_backup.py` — deprecated

**سبب التجميد موثق في CLAUDE.md بعد تحديث v2.0.**
