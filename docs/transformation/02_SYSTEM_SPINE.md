# 02 — العمود الفقري + المعمارية الجديدة (4 طبقات)

> تحويل الـ 12 module الحالية إلى **4 طبقات منطقية**. كل script يُصنّف Class A/B/C/D.

---

## 1. العمود الفقري الرسمي — Revenue Spine

### المعادلة الحاكمة
```
INPUT → SCORE → DECIDE → ROUTE → ACT → TRACK → CONVERT → LEARN
```

كل خطوة لها:
- **Owner script** (من يملك المنطق).
- **Input** (البيانات القادمة).
- **Output** (البيانات الخارجة).
- **Gate** (شروط الانتقال للخطوة التالية).

### الـ Spine بتفاصيل كاملة

```
┌──────────────────────────────────────────────────────────────────┐
│  1. INPUT                                                        │
│     Owner: core/daily_sync.py + webhook_server + lead_inbox      │
│     In:  Apollo API + Notion manual + Webhook events             │
│     Out: Normalized contact/company records in Notion            │
│     Gate: Activation-First filter (owner + email)                │
└──────────────────────────────────────────────────────────────────┘
                                 ↓
┌──────────────────────────────────────────────────────────────────┐
│  2. SCORE                                                        │
│     Owner: lead_score.py + company_priority_scorer + open_intent │
│     In:  Contact/Company records + Signal data                   │
│     Out: Lead Score + Lead Tier + CPS + Open Intent Tier         │
│     Gate: Score computed within last 24h                         │
└──────────────────────────────────────────────────────────────────┘
                                 ↓
┌──────────────────────────────────────────────────────────────────┐
│  3. DECIDE                                                       │
│     Owner: decision_fusion.py (NEW) + pipeline_orchestrator      │
│     In:  Scores + Signals + Orchestration state                  │
│     Out: Next Action + Channel + Urgency + Owner + Script ID     │
│     Gate: Action Ready = True AND Orchestration unblocked        │
└──────────────────────────────────────────────────────────────────┘
                                 ↓
┌──────────────────────────────────────────────────────────────────┐
│  4. ROUTE                                                        │
│     Owner: channel_router.py v2.0 (REBUILT)                      │
│     In:  Decision + Contact signals                              │
│     Out: Task (call/email/whatsapp/linkedin) to specific owner   │
│     Gate: Owner availability + daily quota not exceeded          │
└──────────────────────────────────────────────────────────────────┘
                                 ↓
┌──────────────────────────────────────────────────────────────────┐
│  5. ACT                                                          │
│     Owner: auto_tasks.py v4.0 + auto_sequence.py + human         │
│     In:  Routed tasks + Message templates                        │
│     Out: Email sent / Call made / WhatsApp sent / Meeting booked │
│     Gate: Task status = "In Progress" or "Completed"             │
└──────────────────────────────────────────────────────────────────┘
                                 ↓
┌──────────────────────────────────────────────────────────────────┐
│  6. TRACK                                                        │
│     Owner: analytics_tracker + outcome_tracker + meeting_tracker │
│     In:  Apollo analytics + Task completions + Meetings          │
│     Out: Call Outcome + Sales Outcome + Reply signals            │
│     Gate: Outcome captured within 24h of action                  │
└──────────────────────────────────────────────────────────────────┘
                                 ↓
┌──────────────────────────────────────────────────────────────────┐
│  7. CONVERT                                                      │
│     Owner: opportunity_manager.py + meeting_analyzer             │
│     In:  Meetings + Positive outcomes                            │
│     Out: Opportunity created + Stage advanced + Deal value       │
│     Gate: Meeting held → Opportunity within 48h                  │
└──────────────────────────────────────────────────────────────────┘
                                 ↓
┌──────────────────────────────────────────────────────────────────┐
│  8. LEARN                                                        │
│     Owner: revenue_memory_builder + feedback_aggregator/applier  │
│     In:  Closed deals + Aggregated outcomes                      │
│     Out: Updated scoring weights + proof library + pain conf     │
│     Gate: Weekly cycle + operator approval                       │
└──────────────────────────────────────────────────────────────────┘
                                 ↓ (feedback to step 2)
```

### قاعدة حاكمة
**كل script في النظام يجب أن ينتمي إلى خطوة واحدة على الأقل في الـ Spine.** إذا لم ينتمِ → **يُؤرشف**.

---

## 2. المعمارية الجديدة — 4 طبقات فقط

### الفكرة: دمج الـ 12 module في 4 طبقات منطقية

```
╔══════════════════════════════════════════════════════════════════╗
║  LAYER 1: INPUT                                                  ║
║  (كل ما يُدخل بيانات)                                           ║
║                                                                  ║
║  Modules:                                                        ║
║    - core/ (daily_sync, constants, notion_helpers)               ║
║    - webhooks/ (webhook_server, verify_links)                    ║
║    - automation/lead_inbox_mover                                 ║
║    - pipelines/ (muqawil, engineering_offices, file_sync)        ║
║                                                                  ║
║  Scripts: 12                                                     ║
║  Responsibility: Normalize + Validate + Store                    ║
╚══════════════════════════════════════════════════════════════════╝
                              ↓
╔══════════════════════════════════════════════════════════════════╗
║  LAYER 2: DECISION                                               ║
║  (كل ما يُقيّم ويُقرر)                                          ║
║                                                                  ║
║  Modules:                                                        ║
║    - scoring/ (lead_score, action_ready_updater, cps, NEW open   ║
║      intent scorer)                                              ║
║    - enrichment/ (muhide_strategic, reply_intelligence,          ║
║      ai_sales_actions_enricher)                                  ║
║    - governance/ (pipeline_orchestrator, ingestion_gate)         ║
║    - NEW: decision_fusion.py (fuses CPS + Open Intent + Reply)   ║
║                                                                  ║
║  Scripts: 14                                                     ║
║  Responsibility: Score + Classify + Prioritize + Route Decision  ║
╚══════════════════════════════════════════════════════════════════╝
                              ↓
╔══════════════════════════════════════════════════════════════════╗
║  LAYER 3: EXECUTION (Agent-Based)                                ║
║  (كل ما يفعل فعلاً للعميل)                                      ║
║                                                                  ║
║  7 Agents:                                                       ║
║    1. Open-to-Action Agent   (NEW)                               ║
║    2. Revenue Execution Agent (replaces auto_tasks)              ║
║    3. Channel Command Agent  (replaces channel_router)           ║
║    4. Messaging Agent        (NEW — uses message_composer)       ║
║    5. Conversion Agent       (replaces meeting_tracker +         ║
║       opportunity_manager)                                       ║
║    6. Escalation Agent       (wraps escalation_engine --live)    ║
║    7. Revenue Memory Agent   (wraps revenue_memory_builder)      ║
║                                                                  ║
║  Supporting scripts: auto_sequence, outcome_tracker,             ║
║    prospecting/, escalation/                                     ║
║                                                                  ║
║  Scripts: 24                                                     ║
║  Responsibility: Execute channel + template + follow-up          ║
╚══════════════════════════════════════════════════════════════════╝
                              ↓
╔══════════════════════════════════════════════════════════════════╗
║  LAYER 4: CONTROL                                                ║
║  (كل ما يُراقب ويتعلم)                                          ║
║                                                                  ║
║  Modules:                                                        ║
║    - monitoring/ (health_check, conversion_dashboard, morning)   ║
║    - governance/ (data_governor, dedup_resolver, audit_          ║
║      ownership)                                                  ║
║    - learning/ (feedback_aggregator, applier, reporter,          ║
║      operator_controls, composition_ledger)                      ║
║    - orchestration/ (daily_ops, revenue_memory_builder)          ║
║                                                                  ║
║  Scripts: 16                                                     ║
║  Responsibility: Observe + Govern + Learn + Report               ║
╚══════════════════════════════════════════════════════════════════╝
```

**النتيجة:** من 12 module إلى 4 layers منطقية. كل script له مكان واضح.

---

## 3. تصنيف الـ Scripts — Class A/B/C/D

### المبدأ
- **Class A — Core Revenue:** لا يعمل النظام بدونه. الإيراد يتوقف.
- **Class B — Tactical Enhancer:** يُحسّن الأداء. النظام يعمل بدونه لكن أبطأ.
- **Class C — Strategic / Manual:** أدوات مالك/عمليات. ليست يومية.
- **Class D — Archive / Reduce:** مكرر، قديم، أو بديل موجود. **يُحذف**.

### الـ Class A (12 script فقط — هذه القلب النابض)

| Script | الدور | الطبقة | ملاحظة |
|--------|-------|--------|--------|
| `core/daily_sync.py` | سحب Apollo → Notion | Input | العمود الفقري |
| `core/constants.py` | مصدر الحقيقة الوحيد | All | يتوسع |
| `core/notion_helpers.py` | API utilities | All | — |
| `scoring/lead_score.py` | Lead Score + Tier | Decide | v1.5 ثابت |
| `scoring/action_ready_updater.py` | Action Ready gate | Decide | — |
| `scoring/company_priority_scorer.py` | CPS Decision Layer | Decide | — |
| **NEW** `scoring/open_intent_scorer.py` | Open-to-Action Tier | Decide | **يُبنى جديد** |
| **NEW** `execution/decision_fusion.py` | دمج كل القرارات | Decide | **يُبنى جديد** |
| `automation/auto_tasks.py` | إنشاء مهام | Act | يُعاد كتابته v4.0 |
| `automation/auto_sequence.py` | تسجيل في Apollo sequence | Act | يبقى |
| `automation/channel_router.py` | اختيار القناة | Route | يُعاد كتابته v2.0 |
| `automation/outcome_tracker.py` | تتبع النتائج | Track | v2.0 جيد |

### الـ Class B (18 script — تُحسّن الأداء)

| Script | الدور | الحالة |
|--------|-------|--------|
| `enrichment/analytics_tracker.py` | Apollo analytics sync | يبقى |
| `enrichment/reply_intelligence.py` | تصنيف الردود | يبقى |
| `enrichment/ai_sales_actions_enricher.py` | AI actions parsing | يبقى |
| `enrichment/muhide_strategic_analysis.py` | MUHIDE ICP fit | يبقى (weekly) |
| `enrichment/job_postings_enricher.py` | intent proxy | يبقى |
| `meetings/meeting_tracker.py` | sync meetings | يُرتقى → Conversion Agent |
| `meetings/meeting_analyzer.py` | AI meeting summary | يبقى |
| `meetings/opportunity_manager.py` | meetings → opps | يُرتقى → Conversion Agent |
| `governance/pipeline_orchestrator.py` | source routing | يبقى |
| `governance/ingestion_gate.py` | pre-sync gate | يبقى |
| `governance/data_governor.py` | archive unqualified | weekly |
| `governance/dedup_resolver.py` | duplicate scan | monthly |
| `governance/audit_ownership.py` | ownership audit | weekly |
| `monitoring/health_check.py` | post-run validation | يبقى |
| `monitoring/conversion_dashboard.py` | 8-stage funnel | يبقى |
| `escalation/escalation_engine.py` | HOT escalation | يُرتقى → Escalation Agent |
| `escalation/escalation_live.py` | webhook bridge | يُفعّل |
| `webhooks/webhook_server.py` | Apollo events | **يُفعّل أخيراً** |

### الـ Class C (14 script — manual / strategic)

| Script | الدور | التردد |
|--------|-------|--------|
| `core/doc_sync_checker.py` | تحقق من Docs drift | monthly |
| `core/ai_sales_actions_parser.py` | parse AI field | on-demand |
| `scoring/score_calibrator.py` | معايرة weights | weekly review-only |
| `automation/lead_inbox_mover.py` | Inbox → CRM | daily cron |
| `monitoring/morning_brief.py` | daily brief | manual |
| `monitoring/dashboard_generator.py` | regenerate HTML | on-demand |
| `orchestration/daily_ops.py` | daily orchestrator | daily |
| `orchestration/trigger_pack_generator.py` | account packs | weekly |
| `orchestration/muhide_pain_hypothesis.py` | pain learning | weekly |
| `orchestration/revenue_memory_builder.py` | deal snapshots | on close |
| `learning/feedback_aggregator.py` | aggregate outcomes | weekly |
| `learning/feedback_applier.py` | apply adjustments | weekly (gated) |
| `learning/feedback_reporter.py` | summary | weekly |
| `learning/operator_controls.py` | overrides UI | on-demand |

### الـ Class D (22 script — يُؤرشف أو يُدمج)

| Script | السبب | القرار |
|--------|-------|--------|
| `webhooks/verify_links.py` | أداة debug قديمة | 🗑️ archive |
| `automation/_arabic_scope_smoke.py` | test artifact | 🗑️ delete |
| `automation/message_composer.py` | يُدمج في Messaging Agent | 🔀 merge |
| `automation/pain_hypothesis_store.py` | يُدمج في Learning Layer | 🔀 merge |
| `learning/composition_ledger.py` | internal to learning | 🔀 merge into feedback_aggregator |
| `governance/full_reset_notion.py` | dev tool خطير | 🗑️ move to tools/ |
| `escalation/escalation_config.py` | config file ليس script | 🔀 merge into constants |
| `escalation/escalation_policy.py` | يُدمج في Escalation Agent | 🔀 merge |
| `escalation/escalation_router.py` | يُدمج في Escalation Agent | 🔀 merge |
| `escalation/escalation_queue.py` | يُدمج في Escalation Agent | 🔀 merge |
| `escalation/escalation_stats.py` | يُدمج في health_check | 🔀 merge |
| `escalation/hot_lead_detector.py` | يُدمج في Open Intent Scorer | 🔀 merge |
| `prospecting/apollo_ab_tester.py` | لم يُستخدم | 🗑️ archive حتى يُطلب |
| `prospecting/apollo_intent_classifier.py` | تكرار لـ signal_scorer | 🔀 merge |
| `prospecting/apollo_message_optimizer.py` | تكرار لـ Messaging Agent | 🔀 merge |
| `prospecting/apollo_feedback_tracker.py` | tracker خاص | يبقى كما هو |
| `prospecting/apollo_mailbox_capacity.py` | يبقى (B) | ينتقل إلى B |
| `prospecting/apollo_volume_planner.py` | يبقى (B) | ينتقل إلى B |
| `monitoring/morning_brief.py` | تكرار morning dashboard | يبقى كـ C |
| `pipelines/engineering_offices/` | inactive (all zeros) | 🗑️ archive |
| `pipelines/file_sync/` | dev tool، ليس ضمن Sales OS | 🔀 منفصل كـ tool |
| 7 scripts مؤرشفة سلفاً (`archive/v7_archived_scripts/`) | موجودة في archive | ✅ تبقى |

### خلاصة التصنيف
| التصنيف | العدد | النسبة | القرار |
|---------|------|--------|---------|
| Class A | 12 | 18% | ثابتة، تُحسّن فقط |
| Class B | 18 | 27% | نشطة |
| Class C | 14 | 21% | manual/weekly |
| Class D | 22 | 34% | أرشفة/دمج |
| **المجموع** | **66** | **100%** | — |

**بعد التحول:** من 66 إلى ~44 scripts نشطة (-22، أي -33% بلا خسارة وظيفية).

---

## 4. رسم توضيحي — الـ Spine داخل الـ 4 Layers

```
                         ┌──────────────────┐
                         │  LAYER 1 — INPUT │
                         └────────┬─────────┘
                                  │
                    Apollo ──► daily_sync
                    Manual ──► lead_inbox_mover
                    Events ──► webhook_server
                                  │
                                  ▼ (contacts/companies normalized)
                         ┌──────────────────┐
                         │ LAYER 2 — DECIDE │
                         └────────┬─────────┘
                                  │
            ┌─────────────────────┼─────────────────────┐
            │                     │                     │
        lead_score         open_intent_scorer      company_priority_scorer
      (Tier HOT/WARM)    (OpenTier L1/L2/L3/L4)        (CPS P1/P2/P3)
            │                     │                     │
            └─────────────────────┼─────────────────────┘
                                  ▼
                         decision_fusion.py (NEW)
                  ┌───────────────┴───────────────┐
                  │ Priority + Channel +          │
                  │ Urgency + Script ID + Owner   │
                  └───────────────┬───────────────┘
                                  ▼
                         ┌──────────────────┐
                         │ LAYER 3 — EXEC   │
                         └────────┬─────────┘
                                  │
          ┌────────┬────────┬─────┼─────┬────────┬─────────┐
          │        │        │     │     │        │         │
         OTA    RevExec  Channel Msg Convert Escalate Rev Memory
        Agent    Agent    Agent  Agent  Agent   Agent    Agent
          │        │        │     │     │        │         │
          └────────┴────────┴──┬──┴─────┴────────┴─────────┘
                                ▼
                    Actions executed (call/email/WhatsApp/meeting)
                                │
                                ▼
                         ┌──────────────────┐
                         │ LAYER 4 — CONTROL│
                         └────────┬─────────┘
                                  │
         health_check ── conversion_dashboard ── data_governor
                                  │
                         feedback_aggregator → applier → reporter
                                  │
                                  ▼ (feedback loops to Layer 2)
```

---

## 5. القواعد الحاكمة للمعمارية الجديدة

### R1 — No Cross-Layer Writes
script في Layer 1 لا يكتب إلى Layer 3 مباشرة. الرسائل تمر عبر Layer 2 (Decision).

### R2 — Single Writer per Field
كل حقل في Notion له **كاتب واحد فقط** في production:
- `Lead Score` ← `lead_score.py` فقط.
- `CPS` ← `company_priority_scorer.py` فقط.
- `Open Intent Tier` ← `open_intent_scorer.py` فقط (NEW).
- `Follow-up Track` ← `channel_router.py` فقط.

### R3 — Event-Driven > Batch where possible
- Opens, clicks, replies → webhook → live processing.
- Scoring, calibration → batch (daily/weekly).

### R4 — Agent Boundary Respected
Agent واحد لا يكتب في ملكية Agent آخر. يتواصلون عبر الـ Notion fields فقط (أو queue files).

### R5 — Fallback Mechanism
كل Agent يحتاج fallback:
- Open-to-Action Agent fallback → auto_tasks legacy.
- Channel Agent fallback → Email default.

### R6 — Observability أولاً
كل Agent يكتب `last_{agent_name}_stats.json` في module folder + يُقرأ في health_check.

### R7 — Dry-Run Default
كل Agent جديد يبدأ بـ `--dry-run` default. `--execute` مطلوب للكتابة.

### R8 — Idempotency
كل event (webhook, open, reply) يُخزن بـ idempotency key `(contact_id, event_type, source_timestamp)`. لا double processing.

### R9 — Operator Control
`execution_mode` في `operator_controls` يُحكم على كل Agent:
- `safe` → 50% quota.
- `normal` → 100% quota.
- `aggressive` → 200% quota (rare).
- `paused` → كل Agents تتوقف ما عدا Input Layer.

### R10 — Documentation is Code
أي Agent بدون ملف `SKILL.md` + entry في `MODULE_REGISTRY.md` = **لا يعمل في production**.

---

## 6. التحول على مستوى الـ Folder

### البنية الحالية
```
scripts/
├── core/ (5)
├── scoring/ (4)
├── automation/ (8)
├── governance/ (6)
├── enrichment/ (5)
├── meetings/ (3)
├── monitoring/ (4)
├── webhooks/ (2)
├── prospecting/ (12)
├── escalation/ (8)
├── orchestration/ (4)
└── learning/ (5)
```

### البنية بعد التحول (المقترحة)
```
scripts/
├── layer1_input/
│   ├── core/ (daily_sync, constants, notion_helpers)
│   ├── webhooks/ (webhook_server only)
│   ├── inbox/ (lead_inbox_mover)
│   └── external/ (pipelines links — symlinks only)
│
├── layer2_decide/
│   ├── scoring/ (lead_score, action_ready, cps, open_intent_scorer*)
│   ├── fusion/ (decision_fusion*)
│   ├── enrichment/ (ai_sales_actions_enricher, reply_intelligence,
│   │               muhide_strategic, job_postings, analytics_tracker)
│   └── orchestration/ (pipeline_orchestrator, ingestion_gate)
│
├── layer3_execute/
│   ├── agents/
│   │   ├── open_to_action_agent/ *
│   │   ├── revenue_execution_agent/ (wraps auto_tasks)
│   │   ├── channel_command_agent/ (replaces channel_router)
│   │   ├── messaging_agent/ *
│   │   ├── conversion_agent/ (wraps meeting_tracker + opportunity_manager)
│   │   ├── escalation_agent/ (wraps escalation_engine)
│   │   └── revenue_memory_agent/ (wraps revenue_memory_builder)
│   ├── sequences/ (auto_sequence, prospecting/*)
│   └── tracking/ (outcome_tracker)
│
├── layer4_control/
│   ├── monitoring/ (health_check, conversion_dashboard, morning_brief)
│   ├── governance/ (data_governor, dedup_resolver, audit_ownership)
│   ├── learning/ (feedback_*, operator_controls, revenue_memory_builder)
│   └── tools/ (full_reset_notion, doc_sync_checker — dev-only)
│
└── archive/ (everything Class D)
```
(`*` = جديد يُبنى في هذا التحول)

> **ملاحظة:** الترحيل الفعلي للـ folders ممكن تأجيله. الأهم هو **الـ logical layering**. يمكن أن تبقى الـ folders الحالية مع وثيقة واضحة تُحدد الـ layer.

---

## 7. النتيجة النهائية لهذا الملف

### ما أنجزناه هنا
1. ✅ عرّفنا Revenue Spine رسمياً (8 خطوات).
2. ✅ قسّمنا النظام إلى 4 طبقات منطقية.
3. ✅ صنّفنا كل script Class A/B/C/D.
4. ✅ حددنا 22 script للأرشفة/الدمج (-33%).
5. ✅ كتبنا 10 قواعد حاكمة (R1-R10).
6. ✅ اقترحنا بنية folder جديدة.

### ما يتبع في الملفات القادمة
- `03_SIGNAL_HIERARCHY.md`: تفاصيل Open-to-Action Engine (الحقول الجديدة + trigger logic).
- `04_AGENTS_LAYER.md`: كل Agent من الـ 7 بتفاصيل كاملة.
- `07_MODULE_REGISTRY.md`: جدول تفصيلي لكل script مع القرار (keep/merge/archive).

**Spine is defined. Now we build the Engine.**
