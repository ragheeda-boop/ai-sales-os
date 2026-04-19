# 📋 AI Sales OS — دليل الأوامر

## الملفات

| # | الملف | المحتوى |
|---|-------|---------|
| 01 | `01_project_full_pipeline.sh` | **المشروع الكامل** — Sync → Enrich → Score → Automate → Meetings → Monitor |
| 02 | `02_governance.sh` | **الحوكمة** — Ingestion Gate + Data Governor + Archive + Audit |
| 03 | `03_scoring.sh` | **التسجيل** — Lead Score + Action Ready + Calibrator |
| 04 | `04_cleanup.sh` | **التنظيف** — مهام قديمة + أرشفة + إصلاح بيانات |
| 05 | `05_muqawil_pipeline.sh` | **المقاولين** — Scrape → Clean → Notion → Apollo → Gmail → Rules |
| 06 | `06_engineering_offices.sh` | **المكاتب الهندسية** — Clean → Notion → Apollo → Activity → Rules |

## طريقة الاستخدام

هذه الملفات **مرجعية** — افتح الملف المناسب وانسخ الأمر الذي تحتاجه.

```bash
# مثال: تشغيل المزامنة اليومية
cd scripts/
python core/daily_sync.py --mode incremental --hours 26
```

## القاعدة الذهبية

> **شغّل `--dry-run` دائماً قبل أي أمر يكتب بيانات**

## الترتيب اليومي الموصى به (v8.3 — Safe Execution Order per Decision #29)

**JOB 1 — Sync → Signals → Score**
```
1.  Sync          → python core/daily_sync.py --mode incremental --hours 26 --gate audit --enrich-mode missing
2.  AI Actions    → python enrichment/ai_sales_actions_enricher.py --execute --limit 200
3.  Analytics     → python enrichment/analytics_tracker.py --days 7
4.  Outcomes      → python automation/outcome_tracker.py --execute
5.  Meetings      → python meetings/meeting_tracker.py --days 7
6.  Opportunities → python meetings/opportunity_manager.py
7.  Job Postings  → python enrichment/job_postings_enricher.py --limit 50
8.  Lead Score    → python scoring/lead_score.py
9.  Action Ready  → python scoring/action_ready_updater.py
10. CPS (Decision)→ python scoring/company_priority_scorer.py --execute --force
```

**JOB 2 — Action → Track → Observe**
```
11. Orchestrator  → python governance/pipeline_orchestrator.py --contacts-only --limit 500
12. Tasks         → python automation/auto_tasks.py
13. Sequences     → python automation/auto_sequence.py --limit 50
14. Meeting AI    → python meetings/meeting_analyzer.py --limit 10   # optional (needs ANTHROPIC_API_KEY)
15. Health Check  → python monitoring/health_check.py
16. Conversion    → python monitoring/conversion_dashboard.py --days 30
```

**Manual / on-demand (not in automated pipeline)**
```
- Channel Router  → python automation/channel_router.py --execute       # EO + Contractor contacts
- Reply Intel     → python enrichment/reply_intelligence.py --dry-run
- Dedup           → python governance/dedup_resolver.py
- Morning Brief   → python monitoring/morning_brief.py --output file
- Dashboard       → python monitoring/dashboard_generator.py
- Calibrator      → python scoring/score_calibrator.py --days 30 --export   # weekly (Sundays)
```
