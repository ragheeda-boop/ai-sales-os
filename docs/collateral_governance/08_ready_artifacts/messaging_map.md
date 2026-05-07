# Messaging Map — v1.0

Mapping: `(Persona_Code × Ecosystem_Role × Industry × Stage × Language × Channel) → Template_ID`

The template_id is a composer lookup key. Each row is one template variant in the composer's template pack.

## Quick index of persona codes

- `BUYER` — purchaser/procurement at the buyer-side company
- `SUPPLIER` — seller-side decision maker (CEO, CFO, Commercial Director, Credit Manager)
- `CONTRACTOR` — construction-ecosystem seller (milestone-based)
- `SERVICE_PROVIDER` — consulting / architecture / engineering (scope-based)
- `CFO_IMPORTER` — finance-persona at importer or trade-heavy company
- `LEGAL_COMPLIANCE` — legal / compliance lead
- `RE_DEVELOPER` — real estate developer initiating the Tarmeem motion
- `CEO_OWNER` — CEO/Owner at any ICP vertical

## Messaging matrix

Format: `stage#` abbreviation = `Q` (Qualification), `D` (Diagnosis), `P` (Positioning), `R` (Proof), `A` (Activation), `E` (Expansion).

| Persona | Industry | Stage | Lang | Channel | Template ID | Canonical Hook |
|---------|----------|-------|------|----------|-------------|-----------------|
| SUPPLIER | Construction | Q | ar | email | `seq_supplier_construction_core_ar_step1` | "لا مزيد من الانتظار على المدفوعات. سلّم طلبك. احصل على مستحقاتك بسلاسة." |
| SUPPLIER | Construction | Q | ar | email | `seq_supplier_construction_core_ar_step2` | "77 ألف قضية تجارية في محاكم المملكة العام الماضي. أين مصدر انكشافك؟" |
| SUPPLIER | Construction | Q | ar | email | `seq_supplier_construction_core_ar_step3` | "قبل إغلاق هذا الملف، شئت أن أتأكد…" |
| SUPPLIER | Medical_Devices | Q | ar | email | `seq_supplier_medical_devices_core_ar_step1` | "لا مزيد من الانتظار على المدفوعات. سلّم طلبك. احصل على مستحقاتك بسلاسة." |
| SUPPLIER | Manufacturing | Q | ar | email | `seq_supplier_manufacturing_core_ar_step1` | same |
| SUPPLIER | FMCG | Q | ar | email | `seq_supplier_fmcg_core_ar_step1` | same |
| CFO_IMPORTER | Construction | Q | ar | email | `seq_cfo_construction_core_ar_step1` | "حوّل مستحقاتك إلى أصول مُحوكمة قابلة للاستخدام." |
| CFO_IMPORTER | Medical_Services | Q | ar | email | `seq_cfo_medical_services_core_ar_step1` | same |
| CFO_IMPORTER | Manufacturing | Q | ar | email | `seq_cfo_manufacturing_core_ar_step1` | same |
| CEO_OWNER | Construction | Q | ar | email | `seq_ceo_construction_core_ar_step1` | "77 ألف قضية في محاكم المملكة. كيف تُمَأسس ضمان الدفع من اليوم الأول؟" |
| CEO_OWNER | Medical_Services | Q | ar | email | `seq_ceo_medical_services_core_ar_step1` | same |
| RE_DEVELOPER | Construction | Q | ar | email | `seq_redeveloper_construction_core_ar_step1` | "منصة واحدة، كل مزوّدي مشاريعك: موثّقون، مراحلهم تُعتمد رقمياً، وفواتيرهم تُصدَر بعد الاعتماد." |
| LEGAL_COMPLIANCE | Construction | Q | ar | email | `seq_legal_construction_core_ar_step1` | "استبدل مستندات التجارة المتناثرة بإثبات منظّم وقابل للتنفيذ." |
| BUYER | Any | A | ar | email | `tpl_supplier_invites_buyer_ar` | "مورّدك الآن على منصة محايد — طلباتك رقمية، متتبعة، موثقة." |
| BUYER | Any | A | en | email | `tpl_supplier_invites_buyer_en` | "Your supplier is now on MUHIDE — your orders are tracked, digital, authenticated." |
| CONTRACTOR | Construction | A | ar | email | `tpl_developer_invites_contractor_ar` | "اعتمدنا رسمياً منصة محايد لإدارة تسليم مشاريعنا." |
| CONTRACTOR | Construction | A | en | email | `tpl_developer_invites_contractor_en` | "We have officially adopted MUHIDE as our project management and delivery platform." |
| SUPPLIER | Construction | A | ar | email | `tpl_developer_invites_supplier_ar` | same, supplier framing |
| SERVICE_PROVIDER | Construction | A | ar | email | `tpl_developer_invites_service_provider_ar` | same, service-provider framing |
| CFO_IMPORTER | Any | R | ar | email | `tpl_followup_financing_sab_ar` | "ضمن شريحة مبيعاتك، برنامج SAB يبدأ من 11% سنوياً…" |
| CFO_IMPORTER | Any | R | ar | email | `tpl_followup_financing_taajeer_invoice_ar` | "حتى 90% من قيمة كل فاتورة — عبر تأجير." |
| CFO_IMPORTER | Any | R | ar | email | `tpl_followup_financing_thimar_ar` | "تمويل مشتريات متوافق مع الشريعة، حتى 24 شهراً — عبر ثمار." |
| CFO_IMPORTER | Any | R | ar | email | `tpl_followup_tci_ar` | "بوليصة تحمي مستحقاتك — مع شركاء تأمين رائدين." |
| SUPPLIER | Any | R | ar | email | `tpl_followup_inspection_sgs_ar` | "شهادة SGS الذهبية للمورّدين — تعزّز الثقة قبل التسليم." |

## Pairing matrix — EN parallels (Phase 2)

Every AR row above has an EN counterpart with the same template_id pattern where `_ar_` → `_en_`. Create in Phase 2 only when the contact is confirmed English-first (LinkedIn headline in English AND email domain non-Saudi AND `Preferred Language = en`).

## Channel variants per template

Each template_id above maps to `email` by default. Channel variants:

| Base template_id | WhatsApp variant | Call-script variant |
|------------------|-------------------|----------------------|
| `seq_supplier_construction_core_ar_step1` | `seq_supplier_construction_core_ar_wa_step1` (≤400 chars, warm, CTA=register link) | `seq_supplier_construction_core_ar_call_step1` (≤1200 chars, 30-sec opener + 3 qualifying questions + CTA=book meeting) |
| … | same pattern | same pattern |

Composer falls back to the email variant if the WhatsApp or call variant is missing AND logs a `coverage_gap`.

## Template body contract

Every template body MUST contain all required tokens `{{trigger}}`, `{{pain}}`, `{{cta}}` and SHOULD contain `{{impact}}` and `{{proof}}`.

Specific to collateral-aligned templates:
- `{{trigger}}` resolves to a collateral-drawn trigger (e.g. "AR company's LinkedIn headline mentions [X]", "Industry news trigger from Apollo signal")
- `{{pain}}` resolves to the Pain Hypothesis `personas.{persona_code}.pain` language (AR or EN variant)
- `{{impact}}` resolves to an `impact_anchors[{role}__{industry}]` entry (new set seeded from collateral-anchored ranges)
- `{{proof}}` resolves to a `proof_points` match (new PP-MC-001..006 collateral-anchored set)
- `{{cta}}` resolves to one of the 10 canonical CTAs (Deliverable 3)
