# DELIVERABLE 4 — Gap Analysis: Collateral vs Current AI Sales OS

Every finding is anchored to a specific file or claim. This is written to be executable — each row either accepts the current implementation, revises it, or deprecates it.

## Summary verdict

| Bucket | Count | Action |
|--------|-------|--------|
| Already aligned with collateral | 12 items | Preserve |
| Partially aligned, weak | 9 items | Revise (in place) |
| Outdated / inaccurate | 7 items | Replace |
| Missing completely | 6 items | Build |
| Should be deprecated immediately | 4 items | Retire |

---

## 1) What's already aligned (preserve)

| # | Item | Where | Why aligned |
|---|------|-------|-------------|
| 1 | Activation-First contact filter (owner + email only) | `scripts/core/daily_sync.py` v8.0 (Decision #35) | Collateral shows buyer onboarding works on pre-outreach contacts; the filter is correctly permissive. |
| 2 | Operator Control Layer | `scripts/learning/operator_controls.py` (Decision #43) | Allows lock / promote / demote on proof points — we'll need this heavily when swapping in collateral-sourced proofs. |
| 3 | Revenue Memory frozen-snapshot model | `scripts/orchestration/revenue_memory_builder.py` (Decision #42) | Once Medical/Construction deals close, snapshots replace operator-signed proofs as designed. |
| 4 | Pipeline Orchestrator source-routing | `scripts/governance/pipeline_orchestrator.py` (Decision #38) | Correctly gates EO / Contractor / Muqawil pipelines from Apollo automation — critical because Tarmeem contractor outreach uses Channel Router, not auto_sequence. |
| 5 | Channel Router 4-track classifier | `scripts/automation/channel_router.py` (Decision #39) | Collateral validates the approach: contractors get WhatsApp-first, suppliers get phone-first. Tracks A/B/C/D align to collateral CTAs. |
| 6 | Arabic support in composer | `scripts/automation/message_composer.py` | Composer has `LANGUAGES = ("en", "ar")`. Infrastructure is correct; defaults need inversion (see §3 row 4). |
| 7 | Banned phrases list includes Arabic variants | composer `BANNED_PHRASES` | Arabic versions of "let me know if interested" already blocked. Preserve. |
| 8 | Token contract `{{trigger}} {{pain}} {{impact}} {{proof}} {{cta}}` | composer | Maps cleanly to collateral structure. Preserve. |
| 9 | DNC chain via `Not Interested` → Outreach=Do Not Contact | `scripts/automation/outcome_tracker.py` v2.0 | Collateral makes TCI / financing CTAs available; a DNC contact must never receive these — the chain already blocks it correctly. |
| 10 | Sequence validator + repair via `apollo_sequence_mapper.py` v2.0 | prospecting module | We'll add new sequences; the validator/repair prevents broken cutovers. |
| 11 | Company-Centric model (ONE task per company) | `scripts/automation/auto_tasks.py` v3.0 | Collateral frames MUHIDE as a platform the company adopts, not an individual user. Company-centric is correct. |
| 12 | `TEAM_MEMBERS` / `APOLLO_OWNER_MAP` containing Ibrahim/Ragheed/Soha | `scripts/core/constants.py` | Soha Joumaa is the Partnerships Director named in the TCI flyer. Ownership is aligned. |

---

## 2) Partially aligned — weak (revise in place)

| # | Item | Where | Weakness | Revision |
|---|------|-------|----------|----------|
| 1 | MUHIDE positioning in the system prompt of `muhide_strategic_analysis.py` | `scripts/enrichment/muhide_strategic_analysis.py` | Prompt frames MUHIDE as "B2B trade governance and financing" — underweights the "neutral evidentiary" / "trust in every transaction" angle which is the core category from collateral | Update prompt to lead with "Unified Trade Ecosystem / Trust in Every Transaction" + the 4-layer architecture; pain hypotheses must come from the 6 canonical pains in pitch slide 8, not from implied doctrine |
| 2 | ICP target industries in `apollo_prospecting_config.py::TARGET_INDUSTRIES` | prospecting config | Includes `INDUSTRY_FINANCIAL` = `financial_services` with fit score 80 — anti-ICP per collateral (banks are partners, fintechs are competitors) | Replace `INDUSTRY_FINANCIAL` with `INDUSTRY_FMCG` (FMCG = explicit target in Buyer Kit); drop financial_services to fit-score 25 |
| 3 | Industry keyword maps for Construction / Healthcare | `apollo_prospecting_config.py::INDUSTRY_KEYWORDS` | Keyword list for "construction" lacks explicit Tarmeem sub-segments; healthcare lacks "hospital chain / diagnostic / importer" specificity | Extend keywords: add `real estate developer`, `infrastructure`, `MEP`, `fit-out`, `landscaping`, `facilities management` to construction; add `private hospital`, `polyclinic`, `diagnostic`, `medical supplies importer`, `medical devices importer` to healthcare |
| 4 | Role fit mapping | `apollo_prospecting_config.py::ROLE_FIT_SCORES` | Finance = 95, CEO = 90, Procurement = 80, Operations = 75 is OK but missing Commercial / Sales Director (GTM doctrine mentions persona) | Add `ROLE_COMMERCIAL` (Commercial Director, Sales Director, Business Development Director) with fit 85; add `ROLE_LEGAL` (Legal Director, Compliance Head) with fit 70 — both are named personas in the doctrine and implicitly in TCI/financing flyers |
| 5 | ICP scoring weights | `apollo_prospecting_config.py::SCORING_WEIGHTS` | Sum is correct, but freshness_fit at 5% is too low for a market where Apollo data decays fast on Arabic-company contacts | Raise freshness_fit to 8%; reduce signal_fit from 15% to 12% (signal data is still sparse for KSA mid-market importers) |
| 6 | Pain pillar taxonomy | `scripts/automation/pain_hypothesis_store.py::VALID_ANGLES` | Current angles = `{control, clarity, enforceability, risk, cash, scale, compliance, governance}` — right set but missing "**trust**" and "**neutrality**" which are the BRAND pillars | Add `trust` and `neutrality` as valid angles; seed every MUHIDE persona hypothesis with a pain anchored in one of these 10 |
| 7 | Composer default language | `message_composer.py::DEFAULT_LANGUAGE = "en"` | KSA market is Arabic-first; every flyer has Arabic | Change default to `"ar"` for Saudi-phone / Saudi-company contacts; EN fallback only when Arabic template is missing AND contact is non-KSA |
| 8 | GTM Doctrine memory file | `/mnt/.auto-memory/reference_muhide_gtm_doctrine.md` | Correctly captures persona hierarchy and activation rule, but: (a) ICP "sector fit" row mentions "building materials, industrial, medical, FMCG distribution, recurring B2B" — this is aligned; (b) Messaging hierarchy leads with Control which is correct for CFO/Legal but NOT for first-touch — first-touch is Trust / Neutrality | Revise doctrine: add "Outbound hierarchy: Trust → Control → Clarity → Enforceability → Risk → Cash → Scale" and split from "In-meeting positioning hierarchy" (which can stay Control-first) |
| 9 | Existing email playbook sequences (5 persona-tracks) | Referenced in doctrine memory | The doctrine says they exist but names them only in summary; cannot confirm their Arabic versions are governance-aligned without reading the actual sequence copy. If they lead with financing or with banking pain, they are misaligned with collateral | Audit each of the 5 email playbook sequences against collateral hooks in Deliverable 3; rewrite any that lead with financing or banking pain |

---

## 3) Outdated / inaccurate (replace)

| # | Item | Where | Problem | Replacement |
|---|------|-------|---------|-------------|
| 1 | **`ICP_INDUSTRY_SCORES` still has FinTech/Banking = 100, Medical = 45** | `scripts/core/constants.py` lines 1100–1149 | Memory claims correction was applied 2026-04-20; file was never updated. Drives Lead Score → CPS → Action Engine → Sequences for the entire book of business | See `08_ready_artifacts/icp_industry_scores_v2.py` for the replacement dict. Medical / Construction / Manufacturing / FMCG at 100, Financial Services demoted to 35 |
| 2 | **Proof library PP-001 / PP-002 / PP-003** | `data/proof_library.json` | All three live proofs are in `banking:cfo:control`, `retail:coo:cash`, `banking:legal:enforceability` — all now anti-ICP or off-axis | Retire (set `placeholder: true` until revalidated) and replace with 6 new collateral-sourced proofs: see `08_ready_artifacts/proof_library_v2_seed.json` |
| 3 | **`impact_anchors` keyed to banking/retail** | `data/proof_library.json` | `cfo__banking`, `cfo__retail`, `coo__retail` are the live impact anchors | Retire and seed: `cfo__construction`, `cfo__medical_devices`, `coo__manufacturing`, `legal__construction`, `ceo__fmcg`, `procurement__healthcare` |
| 4 | **Pain Hypothesis seed company "seed-banking-cfo-ksa-001"** | `scripts/automation/pain_hypothesis_store.py::SEED_HYPOTHESIS` | Hard-coded banking CFO reconciliation-drag seed — pure doctrine leakage, not collateral | Replace seed with a collateral-anchored seed: Medical Devices Importer CFO, primary pain "payment delay + LC-cycle cash trap," primary_angle `cash`. See `08_ready_artifacts/pain_hypothesis_seeds/medical_devices_cfo.json` |
| 5 | Industry keywords list — `financial_services` match | `apollo_prospecting_config.py::INDUSTRY_KEYWORDS[INDUSTRY_FINANCIAL]` | Keywords include "banking," "fintech," "islamic banking" — these are partners or anti-ICP; matching them is routing contacts into the wrong sequence | Delete `INDUSTRY_FINANCIAL` bucket entirely; any contact scored here today gets routed into `INDUSTRY_UNKNOWN_FIT` (fit 25) which is correct anti-ICP behavior |
| 6 | `MUHIDE Fit Score` field being used as Industry Fit override in `lead_score.py` | lead_score.py | Fine, but `muhide_strategic_analysis.py` scores against an outdated prompt (see §2 row 1), so Fit Score is mechanically wrong until prompt replaced | Rerun muhide_strategic_analysis.py with the new prompt over all companies; keep the override mechanism |
| 7 | Pitch-deck "Financial Services" as named target | Pitch slide 6 "Our Customers" shows industry logos; we can't parse them from text | Assumption risk: we assume financial-services logos there are partners (SAB etc.), not customers | Flag: request operator to confirm by reviewing slide 6 customer-wall content. Do NOT claim "financial services customers" externally until operator confirms |

---

## 4) Missing completely (build)

| # | Missing capability | Why needed | Proposed location |
|---|---------------------|--------------|----------------------|
| 1 | **Onboarding communication layer** — a module that drives the Buyer Kit + Tarmeem Kit motions (generate personalized invite email/WhatsApp from supplier or developer account → attach flyer → track acceptance → update Notion stage) | Collateral ships two full onboarding kits that are currently unused by the system | New module: `scripts/onboarding/` with `developer_buyer_invite.py` (the Tarmeem motion), `supplier_buyer_invite.py` (the Buyer Kit motion), `onboarding_config.py` |
| 2 | **Offer Theme field + branching logic** — Companies/Contacts get a property `Offer Theme` ∈ {Core, Financing_SAB, Financing_Ta'ajeer_Invoice, Financing_Ta'ajeer_Fleet, Financing_Thimar, TCI, Inspection_SGS, Onboarding_Buyer, Onboarding_Tarmeem}; sequences branch on it | Collateral has 8+ distinct offer programs; system today has no way to route them | Notion schema + `core/constants.py::OFFER_THEMES` + Message Composer template_id extended with offer_theme suffix + auto_sequence branching |
| 3 | **Collateral routing registry** — a JSON file mapping `(persona, offer_theme, stage) → [collateral_file_paths]` so auto_tasks and channel_router attach the right PDF | Composer's `{{proof}}` token currently produces text only; collateral is a PDF that should attach | New file: `data/collateral_routing.json` + helper in `automation/collateral_router.py` (new) |
| 4 | **Ecosystem Role field** — Companies/Contacts get `Ecosystem Role` ∈ {Buyer, Supplier, Contractor, Service_Provider, RE_Developer, Financier_Partner, Insurer_Partner, Inspector_Partner} | Collateral defines 6 customer roles + 3 partner roles; system has only (industry × role=CEO/CFO/Ops/Procurement) | Notion schema + constants + scoring weight for ecosystem_role_fit |
| 5 | **Partner-program eligibility checker** — for each account, compute `Financing_Eligible` (SAR turnover / age / Nitaqat / supplier relationship), `TCI_Eligible` (≥SAR 50M for WTO), `Thimar_Eligible` (≥SAR 1M + 2yr + supplier history) | Collateral lists explicit eligibility criteria; sending a SAB flyer to a SAR 2M-turnover company wastes the lead and the slot | New script: `scripts/enrichment/partner_eligibility_checker.py` — runs after `daily_sync` and writes `SAB Eligible`, `Ta'ajeer Eligible`, `Thimar Eligible`, `TCI Eligible` boolean fields to Companies DB |
| 6 | **CS Motion (renewal / expansion / QBR)** — collateral folder is named "Sales & CS Use" but contains no CS assets | Gap in the collateral itself (flagged), BUT system needs to prepare for CS motion: renewal timing, expansion offer (financing added post-Core), TCI upsell, tier upgrade | Future new module `scripts/customer_success/` (scaffold-only this quarter) |

---

## 5) Should be deprecated immediately

| # | Item | Why retire | What replaces it |
|---|------|-------------|-------------------|
| 1 | Treating `financial_services` / `banking` / `fintech` as high-fit industries in any score or prompt | Collateral + ICP correction memory both contradict | Fit-score 25 (unknown-tier) or 0 for licensed trade-finance FinTech (explicit anti-ICP) |
| 2 | Pain Hypothesis seed `seed-banking-cfo-ksa-001` and the `SEED_HYPOTHESIS` constant | Banking is no longer ICP; the seed pollutes the composer's fallback path | New seed `seed-medical-cfo-ksa-001` and `seed-construction-ceo-ksa-001` |
| 3 | Proof points PP-001 / PP-002 / PP-003 as `placeholder: false` | All three are in anti-ICP industries; composer will render them on targeted prospects in Medical/Construction and produce off-axis copy | Set `placeholder: true` + author-signed retirement note in `operator_notes`; swap in 6 new collateral-sourced proofs |
| 4 | Any sequence name containing `Financial` / `Banking` / `FinTech` in the production registry | Sequence name drives Apollo enrollment; we should never enroll a new contact into a "SEQ_KSA_FinancialServices_*" family | Rename via `sequence_mapper.repair_sequence()`; deprecate old sequences via Apollo archive |

---

## Collateral-item-by-item audit

### Audit of every collateral file vs what the system does today

| Collateral file | System's current use of it | Gap | Action |
|-----------------|----------------------------|------|--------|
| `Pitch Decks/MUHIDE Platform (April 2026).pptx` | Not referenced anywhere in scripts/data | Pitch is canonical commercial narrative, currently unused by any automation | Register as canonical pitch; any "send pitch deck" task must reference this file path; composer proof statements must cite slide numbers from this deck |
| `Pitch Decks/Muhide Presentation - AR - 2026.pptx` | Not referenced | Arabic deck missing the pricing slide | Note the gap; use AR deck for AR-first prospects but mention EN pricing slide as supplement until AR version is updated |
| `Onboarding Kits/Buyer Onboarding Kit/MUHIDE_For_Buyers.pdf` | Not referenced | Buyer onboarding motion doesn't exist in system | Wire into new `supplier_buyer_invite.py` script; attach as collateral |
| `Onboarding Kits/Buyer Onboarding Kit/محايد_للمشترين.pdf` | Not referenced | Same | Same |
| `Onboarding Kits/Buyer Onboarding Kit/Onboarding Buyers Emails - Final.docx` | Not referenced | Email template unused | Parse DOCX → composer template_id `supplier_invites_buyer` + bilingual variants; tokens `[Name]`, `[Registration Link]`, `[Company Name]`, `[Phone]` mapped to composer's token contract |
| `Onboarding Kits/RE Developer - Tarmeem Onboarding Kit/Contractor Flyer.pdf` | Not referenced | Tarmeem motion doesn't exist | New `developer_buyer_invite.py` attaches this to contractor invites |
| `Onboarding Kits/.../Supplier Flyer.pdf` | Not referenced | Same | Same — attached to supplier invites |
| `Onboarding Kits/.../Service Provider Flyer.pdf` | Not referenced | Same | Same — attached to service-provider invites |
| `Onboarding Kits/.../فلاير المقاولين.pdf` | Not referenced | Arabic variant unused | Composer auto-selects AR variant when recipient is Arabic-first |
| `Onboarding Kits/.../فلاير الموردين.pdf` | Not referenced | Same | Same |
| `Onboarding Kits/.../فلاير مزودي الخدمات.pdf` | Not referenced | Same | Same |
| `Onboarding Kits/.../Contractor-Supplier - Seller Email.docx` | Not referenced | Bilingual email template unused | Parse → composer template_id `developer_invites_seller` + bilingual variants |
| `Financing Flyers/MUHIDE & SAB financing program.pdf` | Not referenced | Not attached in any post-discovery motion today | Attach via `collateral_routing.json` when `SAB Eligible = True` AND Stage ≥ Proof |
| `Financing Flyers/برنامج التمويل لمنصة محايد والأول.pdf` | Not referenced | AR variant of SAB | Same + Arabic recipient |
| `Financing Flyers/برنامج التمويل لمنصة محايد وتأجير.pdf` | Not referenced | Ta'ajeer Invoice unused | Attach when `Ta'ajeer Invoice Eligible = True` AND cash-flow pain articulated |
| `Financing Flyers/برنامج تمويل الأسطول لمنصة محايد وتأجير.pdf` | Not referenced | Fleet financing unused | Attach when `Ecosystem Role = Contractor` or `Industry = Logistics` AND fleet-expansion signal |
| `Financing Flyers/برنامج محايد وثمار لتمويل المشتريات.pdf` | Not referenced | Thimar unused | Attach when `Thimar Eligible = True` AND pre-shipment purchase financing signal |
| `Partners Flyers/MUHIDE Trade Credit Insurance Program.pdf` | Not referenced | TCI flyer unused | Attach when `Annual Revenue ≥ SAR 50M` AND receivables concentration OR key-account risk articulated |
| `Partners Flyers/برنامج محايد لتأمين الائتمان التجاري.pdf` | Not referenced | AR variant | Same + Arabic recipient |
| `Partners Flyers/MUHIDE Inspection & Certification Services.pdf` | Not referenced | SGS unused | Attach when buyer-seller dispute risk named OR new trade relationship OR cross-border shipment |
| `Partners Flyers/خدمات محايد لفحص البضائع.pdf` | Not referenced | AR variant | Same |
| `MUHIDE Branding/MUHIDE BRAND GUIDELINES.pdf` | Memory file captures colors + fonts | Memory is current; guidelines file itself unused | File is reference; keep in assets but not in automation path |
| `MUHIDE Branding/Billingual-logo.*`, `Muhide Logo (White)-02.png` | `assets/Muhide.png` exists in repo root; collateral logos are newer | Minor: the repo may be running on an older logo asset | Copy collateral logos into `assets/` and update any templates that embed logo |

---

## Explicit answers to the six gap-analysis questions

**1) What in the project is already aligned with the collateral?**
12 items listed in §1 above. The biggest are: Activation-First filter, Operator Control Layer, Revenue Memory, Pipeline Orchestrator, Channel Router, Arabic composer support. The system's architecture is fine; the content it operates on is out of date.

**2) What is partially aligned but weak?**
9 items in §2. Main ones: muhide_strategic_analysis.py prompt, prospecting config industries/roles, GTM doctrine memory, pain pillar taxonomy. These need revision, not replacement.

**3) What is outdated or inaccurate?**
7 items in §3. The big three:
- `ICP_INDUSTRY_SCORES` wrong (financial_services=100, medical=45)
- Proof library in anti-ICP industries
- Pain hypothesis seed in banking

**4) What is missing completely?**
6 items in §4. Onboarding motion, Offer Theme branching, Collateral routing registry, Ecosystem Role field, Partner eligibility checker, CS motion scaffold.

**5) What should be deprecated immediately?**
4 items in §5. Financial-services-as-ICP, banking seed hypothesis, current live proof points (PP-001/2/3), any sequence named for financial-services.

**6) What should become the new default commercial standard?**
- **Positioning:** "Unified Trade Ecosystem — Trust in Every Transaction / ثقة في كل عملية"
- **4-layer architecture** is the mental model for every outbound message
- **6 canonical pains** from pitch slide 8 are the only pains that get used in `{{pain}}` tokens
- **10 proof statements** from Deliverable 3 are the only allowed `{{proof}}` sources until Revenue Memory augments them
- **Arabic-first** for any KSA-resident contact
- **Financing + TCI + SGS only as conditional offers post-discovery**, never as opener
- **Onboarding kits** are the activation motion, not an afterthought
- **Partnership Director = Soha; Financing = Mohamed Alharthi** — contact-named routing in signatures

End of Deliverable 4.
