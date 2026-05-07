# DELIVERABLE 7 — Exact Project Update Plan

This is the exhaustive list of what to change and where. Every row is directly mappable to a file or a Notion property or an Apollo object.

---

## A) Code files — in-place edits

| File | Change | Section / lines | Origin in this work |
|------|--------|-----------------|----------------------|
| `scripts/core/constants.py` | Replace the entire `ICP_INDUSTRY_SCORES` dict with the corrected Medical+Construction+Manufacturing+FMCG-top version | ≈ line 1100–1160 | `08_ready_artifacts/icp_industry_scores_v2.py` |
| `scripts/core/constants.py` | Add new constants: `OFFER_THEMES` set, `ECOSYSTEM_ROLES` set, `PERSONA_CODES` set, `PAIN_ANGLES` = existing set ∪ `{"trust", "neutrality"}` | after existing `STAGE_*` block | Deliverable 5 §D.1 |
| `scripts/core/constants.py` | Add canonical collateral contacts: `CONTACT_PARTNERSHIPS_DIRECTOR = {"name": "Soha Joumaa", "email": "soha@muhide.com", "phone": "0505676412"}`, `CONTACT_FINANCING_DIRECTOR = {"name": "Mohamed Alharthi", ...}` | new constants block | Collateral flyers |
| `scripts/prospecting/apollo_prospecting_config.py` | Delete `INDUSTRY_FINANCIAL` constant and all uses of it. Add `INDUSTRY_MEDICAL_DEVICES = "medical_devices"`, `INDUSTRY_MEDICAL_SERVICES = "medical_services"`, `INDUSTRY_FMCG = "fmcg"`. Update `TARGET_INDUSTRIES` list. Update `INDUSTRY_FIT_SCORES`, `INDUSTRY_KEYWORDS`, `APOLLO_INDUSTRY_QUERY_TERMS`. | lines 121–181 | Deliverable 4 §3 row 5, Deliverable 5 §D.1 |
| `scripts/prospecting/apollo_prospecting_config.py` | Add `ROLE_COMMERCIAL = "Commercial"`, `ROLE_LEGAL = "Legal"` with fit scores 85 and 70. Extend `ROLE_KEYWORDS` and `TARGET_ROLES`. | lines 185–225 | Deliverable 4 §2 row 4 |
| `scripts/prospecting/apollo_prospecting_config.py` | `SCORING_WEIGHTS`: `freshness_fit` 0.05 → 0.08, `signal_fit` 0.15 → 0.12 | lines 293–301 | Deliverable 4 §2 row 5 |
| `scripts/prospecting/apollo_prospecting_config.py` | `INDUSTRY_DAILY_SHARE` updated: drop Financial, raise Construction + Medical | lines 407–413 | Deliverable 5 §B.2 |
| `scripts/automation/pain_hypothesis_store.py` | `VALID_ANGLES` add `"trust"` and `"neutrality"` | line ≈ 74 | Deliverable 4 §2 row 6 |
| `scripts/automation/pain_hypothesis_store.py` | Replace `SEED_COMPANY_ID = "seed-banking-cfo-ksa-001"` and `SEED_HYPOTHESIS` with Medical-CFO seed | lines ≈ 183–240 | `08_ready_artifacts/pain_hypothesis_seeds/medical_devices_cfo.json` |
| `scripts/automation/message_composer.py` | `DEFAULT_LANGUAGE`: add helper `_default_language_for_contact(contact)` that returns `"ar"` if Saudi AND (Arabic indicator) else `"en"`. Update `compose()` to use this helper | around `DEFAULT_LANGUAGE = "en"` | Deliverable 5 §B.5, §L.A.1 |
| `scripts/automation/message_composer.py` | `RenderResult` dataclass: add `collateral_trigger: str \| None = None` field | line ≈ 178 | Deliverable 5 §E.9 |
| `scripts/automation/message_composer.py` | Add canonical-hook resolver for the 10 approved hooks (`RESOLVED_HOOKS[(persona_code, language)] → hook_text`) | new constant + lookup helper | Deliverable 3 |
| `scripts/automation/auto_tasks.py` | Add task-type branching on `Offer Theme` field: if `SAB Eligible = True` and `Stage ≥ Proof` and persona ∈ {CFO, CEO}, create task type `"SAB Financing Discussion"` (Priority High, SLA 48h) instead of generic Follow-up | CPS_RULES block | Deliverable 5 §D.1 |
| `scripts/automation/auto_sequence.py` | Replace (Tier, Role) → sequence map with (EcosystemRole, Industry, OfferTheme, Language) → sequence map. Read `Persona Code`, `Preferred Language`, `Offer Theme` from contact/company. Guard: do not enroll into old-name sequences once `USE_NEW_SEQUENCE_TAXONOMY = True` | sequence-mapping block | Deliverable 5 §B.1, §E |
| `scripts/automation/channel_router.py` | Add Track E — "Tarmeem Motion" — triggers when `Ecosystem Role = RE_Developer` and `Onboarding Track = None`; routes to `scripts/onboarding/developer_buyer_invite.py` | track classifier | Deliverable 5 §E (new) |
| `scripts/enrichment/muhide_strategic_analysis.py` | Rewrite the system prompt. Lead with "Unified Trade Ecosystem / Trust in Every Transaction." Use 6 canonical pains from pitch slide 8. Use the 4-layer architecture. Update output-field semantics: `MUHIDE Priority` output must include one of the 10 canonical hooks as `MUHIDE Outreach Angle`. Treat financial_services / banking / fintech as anti-ICP (fit 0–25) | system prompt | Deliverable 4 §2 row 1 |
| `scripts/scoring/lead_score.py` | No code change, but rerun with `--force` after constants update | — | — |
| `scripts/enrichment/ai_sales_actions_enricher.py` | No change (reads Apollo's AI field); note for operator: Apollo AI Sales Actions are generated against Apollo's own prompt — verify that Apollo's prompt doesn't contradict collateral. If it does, operator overrides Apollo's AI_Priority via AI_Sales_Actions raw block parsing | — | Deliverable 5 §D.3 |

## B) New files (create)

| File | Purpose |
|------|---------|
| `scripts/onboarding/__init__.py` | Module stub |
| `scripts/onboarding/onboarding_config.py` | Eligibility rules + template paths for Buyer Kit / Tarmeem Kit |
| `scripts/onboarding/supplier_buyer_invite.py` | Generates draft email from supplier → their buyer, attaches Buyer Kit flyer, writes Notion task, updates `Onboarding Track` |
| `scripts/onboarding/developer_buyer_invite.py` | Generates draft email from developer → contractor/supplier/service-provider, attaches matching Tarmeem flyer |
| `scripts/onboarding/_self_test.py` | Offline tests — no Notion/Apollo |
| `scripts/automation/collateral_router.py` | Resolves `(persona_code, offer_theme, stage, language) → collateral_pdf_path` using `data/collateral_routing.json` |
| `scripts/enrichment/partner_eligibility_checker.py` | Writes `SAB Eligible`, `Ta'ajeer Invoice Eligible`, `Ta'ajeer Fleet Eligible`, `Thimar Eligible`, `TCI Eligible` checkboxes per company |
| `data/collateral_routing.json` | The routing registry |
| `data/cache/pain_hypothesis/seed-medical-cfo-ksa-001.json` | Replacement seed |
| `data/cache/pain_hypothesis/seed-construction-ceo-ksa-001.json` | New anchor seed |
| `data/cache/pain_hypothesis/seed-manufacturing-cfo-ksa-001.json` | New anchor seed |
| `data/cache/pain_hypothesis/seed-fmcg-ceo-ksa-001.json` | New anchor seed |
| `data/cache/pain_hypothesis/seed-logistics-cfo-ksa-001.json` | New anchor seed |
| `data/cache/pain_hypothesis/seed-re-developer-ceo-ksa-001.json` | New anchor seed |
| `docs/collateral_governance/` | This entire folder (already created) |
| `scripts/automation/composer_templates/` new template_id's | One per sequence template in Deliverable 5 §B.2 |

## C) Notion property schema changes

### C.1 Companies DB — new properties (12)

| Property | Type | Allowed values / computation |
|----------|------|--------------------------------|
| Ecosystem Role | select | Buyer, Supplier, Contractor, Service_Provider, RE_Developer, Financier_Partner, Insurer_Partner, Inspector_Partner, Unknown |
| Offer Theme | multi-select | Core, Financing_SAB, Financing_Taajeer_Invoice, Financing_Taajeer_Fleet, Financing_Thimar, TCI, Inspection_SGS, Onboarding_Buyer, Onboarding_Tarmeem |
| SAB Eligible | checkbox | computed |
| Ta'ajeer Invoice Eligible | checkbox | computed |
| Ta'ajeer Fleet Eligible | checkbox | computed |
| Thimar Eligible | checkbox | computed |
| TCI Eligible | checkbox | computed |
| Collateral Pack Sent | rich_text | append-only log |
| Onboarding Track | select | None, Buyer_Invite_Sent, Buyer_Registered, Tarmeem_Contractor_Invited, Tarmeem_Supplier_Invited, Tarmeem_ServiceProvider_Invited, Active |
| Primary Angle | select | Trust, Control, Clarity, Enforceability, Risk, Cash, Scale, Compliance, Governance, Neutrality |
| Anti-ICP Flag | checkbox | operator OR computed |
| Partner Relationship Type | select | None, Partner_Bank, Partner_NBFI, Partner_Insurer, Partner_Inspector |

### C.2 Contacts DB — new properties (4)

| Property | Type | Allowed values |
|----------|------|-----------------|
| Ecosystem Role | select | same as Companies |
| Preferred Language | select | ar, en |
| Preferred Channel | select | email, whatsapp, phone |
| Persona Code | select | BUYER, SUPPLIER, CONTRACTOR, SERVICE_PROVIDER, CFO_IMPORTER, LEGAL_COMPLIANCE, RE_DEVELOPER, CEO_OWNER, OTHER |

### C.3 Views to add

**Companies DB:**
- "Ecosystem — Suppliers (AR KSA, HOT)"
- "Ecosystem — Buyers awaiting invite"
- "Partner Eligible — SAB"
- "Partner Eligible — Ta'ajeer Invoice"
- "Partner Eligible — TCI"
- "RE Developer — Tarmeem candidates"
- "Anti-ICP — do not contact"

**Contacts DB:**
- "Arabic-first HOT"
- "CFO Importers Pipeline"
- "RE Developer stakeholders"

---

## D) Apollo changes

### D.1 Sequences (to create — 20 new)

See Deliverable 5 §B.2 for full list. Execute via `apollo_sequence_mapper.py::ensure_sequence()`.

### D.2 Sequences (to retire — archive in Apollo)

- Any `SEQ_KSA_FinancialServices_*` sequence
- `SEQ_KSA_Logistics_Procurement_3E_5D` (rescope to `SEQ_KSA_Supplier_Logistics_Core_AR_3E_5D` via repair)
- Any legacy v1 English-default sequences that now have Arabic-first replacements

### D.3 Email accounts

No change. Three existing mailboxes still correct:
- Ragheed.a@muhide.com
- Ragheed.a@ratlfintech.com
- Ragheed@joinmuhide.com

If Soha or Mohamed Alharthi's mailboxes need to be added to Apollo for partner-specific sequences: flag as separate request; not in immediate scope.

### D.4 Contact Lists

For each of the 10 `*_Core_*` sequences: create a matching Apollo Contact List (`LIST_KSA_{EcosystemRole}_{Industry}`). Via `apollo_list_manager.ensure_list()`.

### D.5 Sender rotation

Unchanged from v2.0 prospecting config.

---

## E) Documentation updates

### E.1 CLAUDE.md

Add new Decision #44 (Collateral Governance v1.0) in the Decision Log describing:
- Reflection of `Marketing Collateral – Sales & CS Use (2026)` as governing commercial source
- New module `scripts/onboarding/`
- 12 new Companies DB + 4 new Contacts DB properties
- 20 new sequence families
- ICP corrected: Medical + Construction + Manufacturing + FMCG tier-1; FinTech/Banking anti-ICP
- Link to `/docs/collateral_governance/` folder

Update:
- Active Scripts table: add the new files in §B above
- Folder Structure tree: add `scripts/onboarding/` and `docs/collateral_governance/`
- Notion Schema sections: add the 12+4 new properties
- Apollo section: new sequence naming
- Module Architecture v8.5 label

### E.2 Existing docs to update

| Doc | Change |
|-----|--------|
| `docs/architecture/APOLLO_PERSONALIZATION_TOKENS.md` | Confirm 5-token contract still valid; add note that `{{cta}}` must resolve to one of the 10 approved CTAs |
| `docs/architecture/MESSAGE_COMPOSER_SPEC.md` | Add `collateral_trigger` field; add Arabic-first default logic; extend allowed `intent` list with `onboarding_buyer_invite`, `onboarding_dev_invite`, `financing_sab_followup`, `tci_followup` |
| `docs/architecture/PAIN_HYPOTHESIS_INTEGRATION.md` | Add `trust` and `neutrality` to VALID_ANGLES enumeration |
| `docs/ops/MANUAL.md` | Add new Onboarding Kit workflow — step-by-step for operator |
| `docs/ops/COMMAND_MAP.md` | Add new commands: `python onboarding/supplier_buyer_invite.py --help`, `python onboarding/developer_buyer_invite.py --help`, `python enrichment/partner_eligibility_checker.py --help` |

### E.3 Memory updates

- `/mnt/.auto-memory/reference_muhide_gtm_doctrine.md` — revise as per Deliverable 4 §2 row 8
- `/mnt/.auto-memory/project_icp_correction_medical_construction.md` — add note "Code applied 2026-04-23 as part of Decision #44"
- `/mnt/.auto-memory/MEMORY.md` — add entry "Collateral Governance v1.0 (2026-04-23)"
- New memory `/mnt/.auto-memory/reference_muhide_collateral_governance.md` — one-line pointer to `/docs/collateral_governance/`

---

## F) Data file updates

| File | Change |
|------|--------|
| `data/proof_library.json` | Retire PP-001/002/003 (placeholder: true, update operator_notes). Append 6 new proof points from `08_ready_artifacts/proof_library_v2_seed.json` with `pending_operator_signoff: true`. Retire `cfo__banking`, `cfo__retail`, `coo__retail` impact_anchors and seed 6 new anchors. |
| `data/learning/operator_overrides.json` | No schema change. Operator manually locks any newly promoted proof via `python operator_controls.py proof promote PP-BC-001 --lock` after reviewing collateral evidence. |
| `data/revenue_memory/` | No immediate change. First Medical/Construction closed-won deal triggers `revenue_memory_builder.py --execute` which then seeds a real revenue-derived proof point to replace the collateral-anchored one. |

---

## G) Rollout order (safe)

1. Documentation folder + memory updates (reversible, no runtime risk)
2. `data/proof_library.json` + `data/cache/pain_hypothesis/` seeds (composer gracefully handles)
3. `scripts/core/constants.py` ICP scores (triggers re-scoring on next run; operator should expect CPS re-shuffling)
4. `scripts/prospecting/apollo_prospecting_config.py` updates (prospecting engine picks up on next run)
5. `scripts/enrichment/muhide_strategic_analysis.py` rewrite + rerun (long run — 15K companies)
6. Notion schema adds (additive, safe)
7. `scripts/enrichment/partner_eligibility_checker.py` (new, runs after sync)
8. `scripts/automation/collateral_router.py` + `data/collateral_routing.json` (new helper)
9. `scripts/automation/message_composer.py` updates (feature-flagged where possible)
10. Apollo new sequences (via ensure_sequence; no disruption to existing)
11. `scripts/automation/auto_sequence.py` updates (flag `USE_NEW_SEQUENCE_TAXONOMY = True`)
12. `scripts/automation/auto_tasks.py` offer-theme branching
13. `scripts/onboarding/` new module
14. Retire old sequences in Apollo (archive)
15. Final CLAUDE.md update + Decision #44

Each step has its own rollback:
- Steps 1–2: revert via git.
- Step 3: restore old `ICP_INDUSTRY_SCORES` via git; re-run lead_score.
- Steps 4–5: git revert.
- Step 6: Notion API — no revert, but new properties are optional; Anti-ICP Flag etc. don't break old workflows.
- Steps 7–9: module-new, disable by not importing.
- Steps 10–14: Apollo — archive-only, reversible via Apollo UI.
- Step 15: git.

End of Deliverable 7.
