# DELIVERABLE 5 — New Operating Model: How AI Sales OS Uses the Collateral

This deliverable is the operational blueprint across five layers: Messaging, Sequence, Sales Enablement, CRM/Notion/OS, and Apollo Execution. Each layer specifies the exact rules, fields, routing logic, and governance the system must obey.

---

## Layer A — Messaging Layer

### A.1 Approved core narrative

**Cold open (any persona, any channel):**
- Lead with TRUST (brand promise) or PAIN (collateral-validated) — never with product feature, never with financing, never with "we help companies…"
- First sentence must be one of:
  - A *specific* situational observation (e.g. "77,000 MOJ court cases in 2025…")
  - A *stakeholder-specific* problem statement (from Deliverable 3 persona hooks)
  - A *direct* peer-of-yours framing ("Your supplier is now on MUHIDE…")
- Category label "Unified Trade Ecosystem / المنظومة التجارية الموحدة" can appear in the second sentence or in the sign-off, never as the opener.
- Tagline "Trust in Every Transaction / ثقة في كل عملية" closes or appears in the sign-off.

**Internal guardrail (not customer-facing but used by composer):**
- Hook → Pain → Impact → Proof → CTA is the skeleton.
- Every customer-facing message must resolve to one of the 10 hooks, one of the 6 pains, one of the 10 proofs, and one of the 10 CTAs (see Deliverable 3).

### A.2 Approved persona narratives

Six canonical narratives, one per persona. Each narrative is (a) a hook, (b) a pain, (c) an impact anchor, (d) a proof, (e) a CTA. The composer maps (industry × ecosystem_role × role × stage × channel × language) to exactly one of these narratives.

See Deliverable 3 §"Persona-specific value propositions" for the full text.

| Persona code | Hook family | Pain family | Preferred proof | Preferred CTA |
|---------------|--------------|---------------|------------------|----------------|
| `BUYER` | "Your supplier is now on MUHIDE" | Manual acceptance, dispute risk | Wathq-verified + 300+ customers | Register free |
| `SUPPLIER` | "Stop chasing payments" | Payment delay, receivables trap | 77K MOJ cases + Ta'ajeer 90% + TCI | Register + tier-select |
| `CONTRACTOR` | "Stop chasing signatures" | Milestone sign-off delay, credibility gap | Developer network + DAP + priority-on-next-project | Register via developer invite |
| `SERVICE_PROVIDER` | "Stop chasing sign-offs" | Scope ambiguity, slow invoicing | Verified project history + digital timestamp | Register via developer invite |
| `CFO_IMPORTER` | "Turn receivables into governed, usable assets" | Receivables aging, LC cycle, cash trapped | SAB 11% + Ta'ajeer 90% + TCI 50M WTO | "Send me the partner-program pack" |
| `LEGAL_COMPLIANCE` | "Replace fragmented docs with enforceable proof" | Evidentiary gap, long court cycle | 77K MOJ + Nafath + blockchain + Electronic Transactions Law | "Send me the legal governance brief" |

### A.3 Approved financing narrative

- Never opens. Always conditional, post-discovery.
- Mapping rules (strict): see Deliverable 3 §"Financing narrative (governance)".
- Contact routing: Mohamed Alharthi named in signature when financing is the ask.

### A.4 Approved insurance narrative

- Conditional, post-discovery only.
- Partnership Director: Soha Joumaa named in signature when TCI is the ask.

### A.5 Approved governance / blockchain narrative

- "Blockchain" never in subject line. Body reference only if the prospect has technical seniority OR asks.
- Prefer phrases: "immutable record," "tamper-proof," "timestamped on an impartial record."
- Citable layer: pitch deck slide 13 ("Blockchain" appears in Layer 3 description).

### A.6 Approved onboarding narrative

- **Supplier → Buyer motion:** opener is always third-party framing ("We've joined MUHIDE"), not MUHIDE-speaking-for-the-supplier.
- **Developer → Vendor motion:** opener is always developer-authoritative ("We have officially adopted MUHIDE as our project delivery platform").
- Collateral attachments: the matching PDF flyer, never more than one.
- CTA is always "Register via this link + WhatsApp/call for help."

### A.7 Approved partner narrative

- Partners are named in the body when their specific program is the hook (SAB, Ta'ajeer, Thimar, SGS); otherwise collectively as "leading Saudi banks, NBFIs, insurers and certifiers."
- Never imply exclusivity ("only SAB," "only Ta'ajeer") — the collateral is consistent in allowing optional future additions.

---

## Layer B — Sequence Layer

### B.1 Sequence family architecture

Replace the current flat `SEQ_KSA_{Industry}_{Role}_3E_5D` pattern with a 5-axis taxonomy. This absorbs persona + ecosystem role + offer theme + language + structure.

**New naming convention:**
```
SEQ_KSA_{EcosystemRole}_{Industry}_{OfferTheme}_{Lang}_{Structure}
```

Examples:
- `SEQ_KSA_Supplier_Construction_Core_AR_3E_5D` — core platform pitch to construction supplier in Arabic
- `SEQ_KSA_Buyer_Healthcare_Onboarding_Buyer_AR_2E_3D` — 2-email 3-day buyer-onboarding drop to a hospital-chain buyer
- `SEQ_KSA_CFO_Medical_Devices_Financing_SAB_EN_3E_7D` — follow-up sequence for a CFO interested in SAB financing
- `SEQ_KSA_Contractor_Tarmeem_Onboarding_Dev_AR_2E_3D` — Tarmeem contractor onboarding drop
- `SEQ_KSA_Legal_Construction_Core_AR_3E_5D` — legal-persona outbound anchored on enforceability

### B.2 Canonical sequence families (Phase 1 — 20 sequences total)

Phase 1 is deliberately smaller than today's 5×4 = 20 target grid. Build what the collateral supports first; expand later.

| # | Family | Sequence | Purpose |
|---|--------|----------|---------|
| 1 | Core — Supplier | `SEQ_KSA_Supplier_Construction_Core_AR_3E_5D` | Supplier-side outbound to KSA construction suppliers (steel, concrete, MEP, finishing) |
| 2 | Core — Supplier | `SEQ_KSA_Supplier_Medical_Devices_Core_AR_3E_5D` | Supplier-side outbound to medical-device importers/distributors |
| 3 | Core — Supplier | `SEQ_KSA_Supplier_Manufacturing_Core_AR_3E_5D` | Industrial / factory / petrochem suppliers |
| 4 | Core — Supplier | `SEQ_KSA_Supplier_FMCG_Core_AR_3E_5D` | FMCG / consumer-goods suppliers |
| 5 | Core — CFO | `SEQ_KSA_CFO_Construction_Core_AR_3E_5D` | CFO-focused outbound to construction finance leads |
| 6 | Core — CFO | `SEQ_KSA_CFO_Medical_Services_Core_AR_3E_5D` | Private hospital / diagnostic chain CFO |
| 7 | Core — CFO | `SEQ_KSA_CFO_Manufacturing_Core_AR_3E_5D` | Industrial CFO |
| 8 | Core — CEO | `SEQ_KSA_CEO_Construction_Core_AR_3E_5D` | CEO/Owner construction |
| 9 | Core — CEO | `SEQ_KSA_CEO_Medical_Services_Core_AR_3E_5D` | CEO/Owner hospital chain |
| 10 | Core — RE Developer | `SEQ_KSA_REDeveloper_Construction_Core_AR_3E_5D` | Real-estate developers using Tarmeem-style motion |
| 11 | Onboarding — Buyer | `SEQ_KSA_Buyer_Any_Onboarding_Buyer_AR_2E_3D` | The supplier-to-buyer onboarding drop (DOCX-based) |
| 12 | Onboarding — Contractor | `SEQ_KSA_Contractor_Construction_Onboarding_Dev_AR_2E_3D` | Developer → contractor invite |
| 13 | Onboarding — Supplier | `SEQ_KSA_SupplierSeller_Construction_Onboarding_Dev_AR_2E_3D` | Developer → supplier invite |
| 14 | Onboarding — Service Provider | `SEQ_KSA_ServiceProvider_Construction_Onboarding_Dev_AR_2E_3D` | Developer → service-provider invite |
| 15 | Financing offer — SAB | `SEQ_KSA_CFO_Any_Financing_SAB_AR_2E_7D` | Post-discovery SAB financing follow-up |
| 16 | Financing offer — Ta'ajeer Invoice | `SEQ_KSA_CFO_Any_Financing_Taajeer_Invoice_AR_2E_7D` | Ta'ajeer invoice-financing follow-up |
| 17 | Financing offer — Thimar | `SEQ_KSA_CFO_Any_Financing_Thimar_AR_2E_7D` | Thimar Sharia-compliant purchase financing follow-up |
| 18 | TCI offer | `SEQ_KSA_CFO_Any_TCI_AR_2E_7D` | Post-discovery TCI follow-up |
| 19 | Inspection — SGS | `SEQ_KSA_Supplier_Any_Inspection_SGS_AR_1E_0D` | Single-touch SGS certification offer to new-relationship / cross-border suppliers |
| 20 | Legal persona core | `SEQ_KSA_Legal_Construction_Core_AR_3E_5D` | Legal/Compliance-persona outbound |

**English counterparts:** Phase 2. Spin up `_EN` variants only for sequences where Arabic fallback fails (non-KSA contact, non-Arabic title on LinkedIn).

### B.3 Sequences to retire

| Retire | Why |
|--------|------|
| `SEQ_KSA_FinancialServices_*` (if any exist) | financial_services is anti-ICP |
| `SEQ_KSA_Logistics_Procurement_3E_5D` in its current form | Procurement remains a role; Logistics is still ICP-adjacent per collateral but we should rescope the copy once Medical/Construction cores are producing |
| Any sequence whose template leads with financing pain or banking-close pain | Ship against new opener guidance first |

### B.4 Sender routing

- **Saudi persona → Ragheed mailbox rotation** (Ragheed.a@muhide.com, Ragheed.a@ratlfintech.com, Ragheed@joinmuhide.com) — unchanged from prospecting v2.0
- **Financing-specific follow-up (post-discovery SAB / Ta'ajeer / Thimar)** → Mohamed Alharthi mailbox (when / if MCP account available); otherwise Ragheed + CC Mohamed
- **TCI follow-up** → Soha Joumaa mailbox when available; otherwise Ragheed + CC Soha
- **Onboarding Kit motion** → seq sent FROM the supplier or developer's mailbox (template; the system generates draft, supplier presses send). The system MUST NOT send onboarding invites from Ragheed/Soha directly — the collateral email explicitly positions it as coming FROM the developer/supplier.

### B.5 Arabic-first vs English-first rules

Applied at enrollment time:
```
if contact.country in {'SA', 'Saudi Arabia'}:
    if contact.first_name is in Arabic OR company.name is in Arabic OR contact.title is in Arabic:
        language = 'ar'
    elif contact.linkedin_headline is in English AND email_domain is non-Saudi:
        language = 'en'
    else:
        language = 'ar'  # default for KSA is Arabic-first
else:
    language = 'en'
```

### B.6 WhatsApp vs email vs call — sequence placement

| Sequence step | Channel | Reason |
|---------------|---------|---------|
| Step 1 (initial touch) | Email (composer-rendered body + attached flyer) | Formal introduction; allows flyer attachment |
| Step 2 (reminder, +5d no-reply) | Email | Same sender, shorter body |
| Step 3 (final, +10d no-reply) | Email + optional WhatsApp ping | Last formal attempt; WhatsApp for high-engagement / senior persona |
| Onboarding motion Step 1 | Email + flyer | Developer / supplier sends |
| Onboarding motion Step 2 | WhatsApp ping | "Did you get the invite?" |
| HOT escalation / meeting-requested signal | Call (Urgent Call task) | Bypass sequence; escalation layer owns it |
| Channel Router Track A (direct reply) | Email | reply to existing thread |
| Channel Router Track B (interested signal) | WhatsApp | warm positive signal; WhatsApp is KSA-native |

### B.7 Approved CTA library (per sequence step)

See Deliverable 3 §"Top 10 approved CTA patterns." Composer `{{cta}}` token resolves to the matching CTA by (step_index, channel, offer_theme, language). Each CTA must be from the approved 10.

### B.8 Stop conditions

Sequences stop on any of:
- Reply classified as `positive` / `meeting_request` / `pricing_request` / `demo_request` / `negative` (from `apollo_intent_classifier.py`)
- Bounce
- `Outreach Status = Do Not Contact`
- `Stage = Archived` / `Customer` / `Churned` (terminal stages)
- Manual Operator Override via Operator Control Layer (`--force-stop-sequence`)

---

## Layer C — Sales Enablement Layer

### C.1 Which asset at which stage

| Stage | Default collateral | Conditional add-ons |
|-------|--------------------|----------------------|
| 1. Qualification | — (no collateral in cold open) | — |
| 2. Diagnosis | — (discovery conversation) | Send relevant 1-pager (Buyer Kit or Tarmeem Kit flyer if the prospect is an ecosystem leader) |
| 3. Positioning | Pitch deck (EN or AR) | Partner flyers if the financing / TCI / SGS layer is the hook |
| 4. Proof | Pitch deck + SAB flyer (if financing eligible) OR TCI flyer (if receivables concentration) OR SGS flyer (if dispute risk) | Onboarding kit preview — "here's what the kickoff looks like" |
| 5. Activation | Buyer Kit (supplier-driven) OR Tarmeem Kit (developer-driven) | Individual persona flyers |
| 6. Expansion | — (post-win) | Second-buyer/supplier onboarding — same kit, different recipient; OR add-on partner program flyer |

### C.2 Which asset by rep motion

| Rep motion | Assets the rep should send/use |
|------------|--------------------------------|
| Cold email (Ragheed) | None attached on Step 1; Step 2 attaches pitch deck excerpt on reply; Step 3 optional flyer |
| Discovery call (Ragheed) | Pitch deck (live-walk), note which pain resonated; tag Notion Company `Priority Angle` accordingly |
| Financing conversation (Mohamed) | SAB flyer first-choice; Ta'ajeer if SAB-ineligible; Thimar if Sharia preference or pre-shipment need |
| Partnerships / TCI conversation (Soha) | TCI flyer; SGS if inspection is the fit |
| Onboarding motion (customer-driven) | Buyer Kit OR Tarmeem Kit; customer sends with our templates |
| Objection handling | Specific 1-pager that directly addresses the objection (governance / evidentiary / financier-friendly / KYB) |

### C.3 Which asset after which objection

| Objection | Asset to send |
|-----------|----------------|
| "We can't force our buyer" | Buyer Kit (AR if applicable); highlights "100% free for buyers, <1 min registration" |
| "We already have a bank for financing" | SAB flyer (bank-parity framing) or TCI flyer (additive, not replacement) |
| "We don't do credit sales" (if qualifies as true anti-ICP) | no asset; mark `Anti-ICP = True` and archive |
| "Too complex / not for us" | pitch deck extract — 4-layer architecture one-slide |
| "Is the data safe?" | Brand guidelines PDF + a short Notion page citing Wathq / Nafath / CST / ZATCA compliance |
| "We can't onboard all our contractors" | Tarmeem Kit full pack with template email |
| "Blockchain is overkill" | pitch deck slides 11, 13, 19 extract |

### C.4 Which asset after first reply

| Reply intent (from classifier) | Asset |
|---------------------------------|-------|
| positive / interested | Pitch deck + meeting link; no flyer |
| meeting_request | Calendar link only; pitch deck attached in the confirm |
| pricing_request | Pitch deck pricing slide (EN slide 17) + 2-paragraph custom proposal teaser |
| demo_request | Pitch deck + meeting link; walk through demo in meeting |
| objection | See C.3 |
| buying_signal ("looking for," "RFP," "evaluating") | Route to HOT queue; human drafts tailored response |
| out_of_office | Pause sequence 3d |
| bounce | Mark email invalid; do not resend |

### C.5 Onboarding support

| Asset | Used in |
|-------|---------|
| Buyer Kit PDF (EN + AR) | Supplier's outgoing message to their buyer (supplier presses send; we draft) |
| Buyer DOCX email template | Source of Step 1 draft (with supplier's letterhead injected) |
| Tarmeem Kit 3-flyer pack | Developer's outgoing messages to each of contractor / supplier / service-provider (developer presses send; we draft) |
| Tarmeem DOCX email template | Source of Step 1 draft |
| Brand guidelines | Reference for any custom collateral the system generates |

### C.6 Financing conversations support

| Asset | Used in |
|-------|---------|
| SAB flyer EN + AR | First-choice financing fit (SAR 3M–40M) |
| Ta'ajeer Invoice flyer AR | SAR 3M+ invoice-financing need |
| Ta'ajeer Fleet flyer AR | Contractor / logistics fleet expansion |
| Thimar flyer AR | Pre-shipment purchase financing, Sharia-preference |

### C.7 Trust / credibility conversations

| Asset | Used in |
|-------|---------|
| Pitch slides 4 (board) + 5 (partners) + 6 (300+ customers) | High-stakes positioning with CEO / family office / government-adjacent |
| Pitch slide 20 (Vision 2030 alignment) | CEO / founder pitch in KSA localization conversation |
| SGS flyer | Inspection / QA dispute context |

---

## Layer D — CRM / Notion / AI Sales OS Layer

### D.1 New Notion properties (Companies DB)

| Property name | Type | Values | Source | Purpose |
|---------------|------|--------|---------|---------|
| `Ecosystem Role` | select | Buyer / Supplier / Contractor / Service_Provider / RE_Developer / Financier_Partner / Insurer_Partner / Inspector_Partner / Unknown | Inferred from industry + title + customer flag | Routes to correct onboarding / sequence family |
| `Offer Theme` | multi-select | Core / Financing_SAB / Financing_Taajeer_Invoice / Financing_Taajeer_Fleet / Financing_Thimar / TCI / Inspection_SGS / Onboarding_Buyer / Onboarding_Tarmeem | Computed by partner eligibility checker + account discovery | Drives which sequence family enrolls the contact |
| `SAB Eligible` | checkbox | — | Computed: turnover SAR 3M–40M AND age ≥ 2yr AND Nitaqat Platinum/Green | Gates SAB financing flyer attach |
| `Ta'ajeer Invoice Eligible` | checkbox | — | Computed: turnover SAR 3M–200M AND age ≥ 1yr AND SME classification | Gates Ta'ajeer Invoice attach |
| `Ta'ajeer Fleet Eligible` | checkbox | — | Ecosystem Role = Contractor OR Industry = Logistics AND 1yr+ age | Gates Ta'ajeer Fleet attach |
| `Thimar Eligible` | checkbox | — | Turnover SAR 1M+ AND 2yr+ AND supplier-history AND Sharia-preference (inferred) | Gates Thimar attach |
| `TCI Eligible` | checkbox | — | Annual turnover ≥ SAR 50M (WTO) OR ≥ SAR 3.75M single-buyer opportunity | Gates TCI flyer attach |
| `Collateral Pack Sent` | rich_text (append-only log) | — | Updated every time a flyer is attached | Audit trail; prevents re-sending same flyer |
| `Onboarding Track` | select | None / Buyer_Invite_Sent / Buyer_Registered / Tarmeem_Contractor_Invited / Tarmeem_Supplier_Invited / Tarmeem_ServiceProvider_Invited / Active | Updated by `scripts/onboarding/*` scripts | Tracks the activation motion |
| `Primary Angle` | select | Trust / Control / Clarity / Enforceability / Risk / Cash / Scale / Compliance / Governance / Neutrality | Operator-set after discovery call | Locks the Pain Hypothesis primary_angle for this account |
| `Anti-ICP Flag` | checkbox | — | Set when industry in {banking, fintech, pure government, pure retail, licensed trade-finance} OR disqualifying signal surfaced | Hard veto on all automation; captures ICP correction |
| `Partner Relationship Type` | select | None / Partner_Bank / Partner_NBFI / Partner_Insurer / Partner_Inspector | For accounts that are partners, not prospects | Prevents partner accounts from entering Apollo outbound |

### D.2 New Notion properties (Contacts DB)

| Property name | Type | Values | Purpose |
|---------------|------|--------|---------|
| `Ecosystem Role` | select | Inherits from Company OR contact-specific (e.g. a CFO at a Supplier) | Same as company, with contact-level override |
| `Preferred Language` | select | ar / en | Drives composer language selection |
| `Preferred Channel` | select | email / whatsapp / phone | Channel routing override |
| `Persona Code` | select | BUYER / SUPPLIER / CONTRACTOR / SERVICE_PROVIDER / CFO_IMPORTER / LEGAL_COMPLIANCE / RE_DEVELOPER / OTHER | Drives narrative template selection |

### D.3 Existing Notion properties that need value updates (no schema change)

| Property | Current state | New state |
|----------|---------------|-----------|
| Industry (Companies) | auto-populated from Apollo | Post-sync normalization: map Apollo industry strings through the new `apollo_prospecting_config.py::INDUSTRY_KEYWORDS` (updated map) to canonical buckets |
| Company Stage | 7 values | No change; collateral maps cleanly to existing stages |
| AI Priority / AI Fit / AI Tone / AI Call Hook | From Apollo AI Sales Actions enrichment | No schema change; the underlying `muhide_strategic_analysis.py` prompt is rewritten so these fields reflect the new narrative |

### D.4 Tags / taxonomies / views

**New views in Companies DB:**
- "Ecosystem — Suppliers (AR KSA)" — filter Ecosystem Role = Supplier + Country = SA + Preferred Language = AR; sort by CPS DESC
- "Ecosystem — Buyers awaiting invite" — filter Ecosystem Role = Buyer + Onboarding Track = None
- "Partner Program Eligible — SAB" — SAB Eligible = True
- "Partner Program Eligible — TCI" — TCI Eligible = True
- "RE Developer — Tarmeem motion candidates" — Ecosystem Role = RE_Developer + has contractor/supplier network
- "Anti-ICP — do not contact" — Anti-ICP Flag = True

**New views in Contacts DB:**
- "Arabic-first HOT" — Lead Tier = HOT + Preferred Language = AR
- "CFO Importers" — Persona Code = CFO_IMPORTER + Stage ≥ Engaged
- "RE Developer stakeholders" — Persona Code = RE_DEVELOPER

### D.5 Notion → composer → Apollo data flow

```
Notion Companies DB                      Notion Contacts DB
  Ecosystem Role ────────┐                 Persona Code ───────┐
  Offer Theme ───────────┤                 Preferred Lang ─────┤
  SAB/TCI/... Eligible ──┤                 Preferred Channel ──┤
                         │                                      │
                         ▼                                      ▼
         Message Composer:  resolve (persona, offer, language) → template_id
                                              │
                                              ▼
         Collateral Router:  (persona, offer) → flyer_pdf_path  (append to message)
                                              │
                                              ▼
         Apollo Sequence Mapper:  (persona, industry, offer, lang) → sequence_name
                                              │
                                              ▼
         Apollo Sequence:       enroll(contact, sequence_name)
```

---

## Layer E — Apollo / Sequence Execution Layer

### E.1 Sequence naming convention (final)

```
SEQ_KSA_{EcosystemRole}_{Industry}_{OfferTheme}_{Lang}_{Structure}
```

Sanitized segments use UpperCamelCase. `_` separates fields. `Lang` is `AR` or `EN`. `Structure` is `{N}E_{M}D` (N emails, M days cadence).

### E.2 Sequence families

- **Core (outbound):** `*_Core_*` — used for cold acquisition motions. 3 emails, 5-day cadence.
- **Onboarding:** `*_Onboarding_{Buyer|Dev}_*` — 2 emails, 3-day cadence. Short, action-driven.
- **Financing:** `*_Financing_{SAB|Taajeer_Invoice|Taajeer_Fleet|Thimar}_*` — 2 emails, 7-day cadence. Post-discovery follow-up.
- **TCI / Inspection:** `*_TCI_*` / `*_Inspection_SGS_*` — 1-2 emails, 0-7 day cadence. Information-dense, single-asset attach.
- **Legal persona:** `*_Legal_*_Core_*` — 3 emails, 5-day cadence. Anchored on enforceability.

### E.3 Sender usage

See Layer B §B.4.

### E.4 Arabic / English branching

- Default: Arabic.
- Branch to English only when `Preferred Language = en` on contact, OR when `Country ≠ SA` AND LinkedIn headline is English.
- Never enroll an Arabic contact into an English sequence (composer must hard-block this).

### E.5 Segment-specific enrollment rules

| Segment (Ecosystem Role × Industry) | Enrollment rule |
|--------------------------------------|-----------------|
| Buyer × Healthcare | Only enroll if supplier-side account is already a MUHIDE customer OR Onboarding Track = Buyer_Invite_Sent |
| Buyer × Any | Only via Onboarding motion; never as cold outbound target |
| Supplier × Construction / Medical / Manufacturing / FMCG | Cold outbound via `Core` sequence; standard 3E_5D |
| Contractor × Construction | Cold outbound OK but low-priority; primary motion is via RE Developer invite (Tarmeem), so skip cold-outbound if the same company is linked to an active Tarmeem Dev |
| Service Provider × Construction | Same as Contractor |
| RE Developer × Construction | Cold outbound OK; anchor hook on "onboard your vendor network" |
| CFO × Any (importer/construction/medical/manufacturing) | Cold outbound OK; highest priority |
| Legal × Any | Cold outbound OK; anchor on enforceability |
| Anti-ICP flagged | Never enroll |

### E.6 Follow-up logic

Within a sequence:
- Step 1 → Step 2 after 5 days no-reply (core) / 3 days (onboarding)
- Step 2 → Step 3 after 5 more days no-reply (core) / 3 more days (onboarding); skip for short onboarding sequences
- Any reply → stop sequence immediately; emit `reply_to_positive` / `reply_to_objection` intent to composer
- Bounce → stop immediately; mark email as invalid

### E.7 Stop conditions

See §B.8.

### E.8 Proof insertion logic

Composer's `{{proof}}` token resolves by:
1. Look up `(role, industry, pain_category, country)` in `proof_library.json::proof_points`
2. If no match, fall back to `impact_anchors[{role}__{industry}]`
3. If still no match: in `live` mode, BLOCK render; in `dry-run`, render with "[no proof match — composer gap]" placeholder and log `coverage_gap`
4. After collateral adoption: also check for collateral-anchored proof citation (e.g. "MOJ 2025: 77K cases") — these are always live-eligible
5. Operator Control Layer `proofs.force_status` and `locked` flags respected

### E.9 Collateral trigger logic (new)

- Composer emits a `collateral_trigger` field alongside the rendered message. Collateral Router (new) reads this and appends the correct PDF path to the outbound.
- Collateral is added as Apollo Sequence attachment where possible; when not, as email attachment via composer's template.
- Rate limit: max 1 collateral per message; max 2 different collaterals per contact per 7-day window (prevents spam).

### E.10 Sequence governance (operator-facing)

- All new sequences created via `apollo_sequence_mapper.py::validate_sequence()` before first enrollment
- Any sequence with broken step / missing template → `repair_sequence()` OR segment-skip (never silent-fail)
- Operator Control Layer `segments.force_state` can disable an entire industry-ecosystem segment without touching code
- Operator approval required before retiring an existing sequence with ≥100 historical enrollments

---

End of Deliverable 5.
