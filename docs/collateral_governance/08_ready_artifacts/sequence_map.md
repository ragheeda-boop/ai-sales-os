# Sequence Map — v1.0 (Apollo)

## Naming convention

```
SEQ_KSA_{EcosystemRole}_{Industry}_{OfferTheme}_{Lang}_{Structure}
```

- `EcosystemRole` ∈ {Buyer, Supplier, Contractor, ServiceProvider, REDeveloper, CFO, CEO, Legal}
- `Industry` ∈ {Construction, MedicalDevices, MedicalServices, Manufacturing, FMCG, Logistics, Any}
- `OfferTheme` ∈ {Core, OnboardingBuyer, OnboardingDev, FinancingSAB, FinancingTaajeerInvoice, FinancingTaajeerFleet, FinancingThimar, TCI, InspectionSGS}
- `Lang` ∈ {AR, EN}
- `Structure` ∈ {3E_5D, 2E_7D, 2E_3D, 1E_0D}

## Phase 1 — 20 canonical sequences (to create)

| # | Sequence name | Ecosystem Role | Industry | Offer Theme | Lang | Structure | Purpose |
|---|---------------|-----------------|-----------|---------------|------|------------|---------|
| 1 | `SEQ_KSA_Supplier_Construction_Core_AR_3E_5D` | Supplier | Construction | Core | AR | 3E_5D | Cold outbound to construction suppliers |
| 2 | `SEQ_KSA_Supplier_MedicalDevices_Core_AR_3E_5D` | Supplier | MedicalDevices | Core | AR | 3E_5D | Cold outbound to medical-device importers/distributors |
| 3 | `SEQ_KSA_Supplier_Manufacturing_Core_AR_3E_5D` | Supplier | Manufacturing | Core | AR | 3E_5D | Cold outbound to industrial/factory suppliers |
| 4 | `SEQ_KSA_Supplier_FMCG_Core_AR_3E_5D` | Supplier | FMCG | Core | AR | 3E_5D | Cold outbound to FMCG distributors |
| 5 | `SEQ_KSA_CFO_Construction_Core_AR_3E_5D` | CFO | Construction | Core | AR | 3E_5D | CFO-focused outbound construction |
| 6 | `SEQ_KSA_CFO_MedicalServices_Core_AR_3E_5D` | CFO | MedicalServices | Core | AR | 3E_5D | Private hospital / diagnostic CFO |
| 7 | `SEQ_KSA_CFO_Manufacturing_Core_AR_3E_5D` | CFO | Manufacturing | Core | AR | 3E_5D | Industrial CFO |
| 8 | `SEQ_KSA_CEO_Construction_Core_AR_3E_5D` | CEO | Construction | Core | AR | 3E_5D | CEO/Owner construction |
| 9 | `SEQ_KSA_CEO_MedicalServices_Core_AR_3E_5D` | CEO | MedicalServices | Core | AR | 3E_5D | CEO/Owner hospital chain |
| 10 | `SEQ_KSA_REDeveloper_Construction_Core_AR_3E_5D` | REDeveloper | Construction | Core | AR | 3E_5D | RE developer — Tarmeem-motion target |
| 11 | `SEQ_KSA_Buyer_Any_OnboardingBuyer_AR_2E_3D` | Buyer | Any | OnboardingBuyer | AR | 2E_3D | Supplier→Buyer onboarding (sent from supplier mailbox) |
| 12 | `SEQ_KSA_Contractor_Construction_OnboardingDev_AR_2E_3D` | Contractor | Construction | OnboardingDev | AR | 2E_3D | Developer→Contractor onboarding (sent from developer mailbox) |
| 13 | `SEQ_KSA_Supplier_Construction_OnboardingDev_AR_2E_3D` | Supplier | Construction | OnboardingDev | AR | 2E_3D | Developer→Supplier onboarding |
| 14 | `SEQ_KSA_ServiceProvider_Construction_OnboardingDev_AR_2E_3D` | ServiceProvider | Construction | OnboardingDev | AR | 2E_3D | Developer→Service-Provider onboarding |
| 15 | `SEQ_KSA_CFO_Any_FinancingSAB_AR_2E_7D` | CFO | Any | FinancingSAB | AR | 2E_7D | Post-discovery SAB financing follow-up |
| 16 | `SEQ_KSA_CFO_Any_FinancingTaajeerInvoice_AR_2E_7D` | CFO | Any | FinancingTaajeerInvoice | AR | 2E_7D | Ta'ajeer invoice-financing follow-up |
| 17 | `SEQ_KSA_CFO_Any_FinancingThimar_AR_2E_7D` | CFO | Any | FinancingThimar | AR | 2E_7D | Thimar Sharia-compliant financing follow-up |
| 18 | `SEQ_KSA_CFO_Any_TCI_AR_2E_7D` | CFO | Any | TCI | AR | 2E_7D | Post-discovery TCI follow-up |
| 19 | `SEQ_KSA_Supplier_Any_InspectionSGS_AR_1E_0D` | Supplier | Any | InspectionSGS | AR | 1E_0D | One-touch SGS certification offer |
| 20 | `SEQ_KSA_Legal_Construction_Core_AR_3E_5D` | Legal | Construction | Core | AR | 3E_5D | Legal-persona outbound — enforceability anchored |

## Sequences to retire

| Retire | Reason |
|--------|---------|
| `SEQ_KSA_FinancialServices_*_3E_5D` (if any) | financial_services = anti-ICP |
| `SEQ_KSA_Logistics_Procurement_3E_5D` (if it targets financial clients) | rescope copy first |
| Any v1 English-default sequence that has an Arabic equivalent in Phase 1 | duplicative |

Archive in Apollo (never hard-delete). Tag retired sequences with `retired_2026-04-23` custom field.

## Sender rotation rules

| Sequence pattern | Sender mailbox |
|-------------------|-----------------|
| `*_Core_*` | Ragheed 3-mailbox round-robin |
| `*_OnboardingBuyer_*` | The supplier's mailbox (template; operator-generated) |
| `*_OnboardingDev_*` | The developer's mailbox (template; operator-generated) |
| `*_FinancingSAB_*` / `*_FinancingTaajeer*_*` / `*_FinancingThimar_*` | Mohamed Alharthi when available; else Ragheed + CC Mohamed |
| `*_TCI_*` | Soha Joumaa when available; else Ragheed + CC Soha |
| `*_InspectionSGS_*` | Ragheed |
| `*_Legal_*` | Ragheed |

## Structure templates

### `3E_5D` (3 emails, 5-day cadence) — Core outbound
- Day 0: Step 1 — cold open with hook + pain; no collateral attached
- Day +5: Step 2 — proof + impact + stronger CTA; reference pitch deck link in signature
- Day +10: Step 3 — final; short; optional collateral attached (pitch deck)

### `2E_3D` (2 emails, 3-day cadence) — Onboarding
- Day 0: Step 1 — adoption notice + flyer attached + registration link + support channel
- Day +3: Step 2 — reminder; WhatsApp-style brevity

### `2E_7D` (2 emails, 7-day cadence) — Financing / TCI follow-up
- Day 0: Step 1 — post-discovery tailored offer; attach matching partner flyer
- Day +7: Step 2 — reminder; highlight eligibility fit; partner contact named

### `1E_0D` (1 email) — SGS inspection offer
- Day 0: Single touch; informational; attach SGS flyer

## Enrollment guards

- `apollo_sequence_mapper.validate_sequence()` must pass before first enrollment
- `apollo_sequence_mapper.verify_enrollment()` confirms Apollo accepted
- `Persona Code` + `Preferred Language` + `Ecosystem Role` + `Offer Theme` all present on contact/company (else enrollment skipped with `missing_prereq_fields` reason)
- `Anti-ICP Flag = True` → NEVER enroll
- `Outreach Status = Do Not Contact` → NEVER enroll
- Already-enrolled in any `*_Core_*` or `*_Onboarding*_*` sequence → skip (only 1 active core/onboarding sequence per contact)
- Already-enrolled in financing sequence → new financing sequence enrollment requires operator approval

## Composer → sequence bridge

```python
def resolve_sequence_for_contact(contact, company, offer_theme="Core"):
    persona = contact.persona_code  # Notion field
    ecosystem_role = contact.ecosystem_role or company.ecosystem_role
    industry = company.industry_canonical  # from INDUSTRY_KEYWORDS mapping
    language = contact.preferred_language or default_language_for_contact(contact)

    # Canonicalize
    if industry not in CORE_INDUSTRIES: industry = "Any"

    return f"SEQ_KSA_{CAP(ecosystem_role)}_{CAP(industry)}_{offer_theme}_{language.upper()}_{structure_for(offer_theme)}"
```
