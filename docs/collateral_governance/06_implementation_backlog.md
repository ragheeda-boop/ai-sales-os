# DELIVERABLE 6 — Implementation Backlog (Prioritized)

All items are code-ready or content-ready. Each item specifies owner (system component), effort (S/M/L), and prerequisite chain.

Legend: **[S] ≤1 day · [M] 1–3 days · [L] ≥3 days · [ops]** = content/process, no code · **[code]** = requires edit · **[new]** = requires new file/module

---

## IMMEDIATE (today / tomorrow — 24 hours)

| # | Task | Why now | Component | Effort | Prerequisite |
|---|------|---------|-----------|--------|--------------|
| I1 | Rewrite `ICP_INDUSTRY_SCORES` in `scripts/core/constants.py` per `08_ready_artifacts/icp_industry_scores_v2.py` | Fixes the silent-misrouting of lead scores across 45K+ contacts; closes the 3-day-old correction memory | [code] | S | — |
| I2 | Retire PP-001/002/003: set `placeholder: true` + update `operator_notes` with retirement reason | Prevents composer from rendering banking/retail proofs on Medical/Construction prospects | [code] | S | — |
| I3 | Seed 6 new proof points from `08_ready_artifacts/proof_library_v2_seed.json` into `data/proof_library.json` (append to `proof_points`, keep placeholder=true with `pending_operator_signoff=true` until Ragheed clears them) | Unblocks composer `{{proof}}` token for Medical/Construction | [code] | S | — |
| I4 | Commit `docs/collateral_governance/` folder to repo + reference it in CLAUDE.md Decision Log as Decision #44 | Governance anchor; makes this the canonical source | [code] | S | — |
| I5 | Copy the 4 collateral logo files into `assets/` folder (preserve filenames) | Future template generation needs the correct logo | [ops] | S | — |
| I6 | Update `/mnt/.auto-memory/reference_muhide_gtm_doctrine.md` — add "Outbound hierarchy: Trust → Control → Clarity..." line and correct the ICP sector-fit list to match the 2026-04-20 correction | Doctrine and code align | [ops] | S | — |
| I7 | Update `/mnt/.auto-memory/MEMORY.md` with entry: "Collateral v1.0 — MUHIDE Commercial Source of Truth live at /docs/collateral_governance/" | So future sessions know to start there | [ops] | S | — |

**End-of-day-1 status:** ICP scoring is correct; composer will not render anti-ICP proofs; new proofs are staged behind operator sign-off (dry-run rendering only); governance folder is live.

---

## THIS WEEK (days 2–7)

| # | Task | Component | Effort | Prerequisite |
|---|------|-----------|--------|--------------|
| W1 | Add 6 new Notion properties to Companies DB: `Ecosystem Role`, `Offer Theme` (multi-select), `SAB Eligible`, `Ta'ajeer Invoice Eligible`, `Ta'ajeer Fleet Eligible`, `Thimar Eligible`, `TCI Eligible`, `Collateral Pack Sent`, `Onboarding Track`, `Primary Angle`, `Anti-ICP Flag`, `Partner Relationship Type` | [ops] Notion API | M | — |
| W2 | Add 4 new Notion properties to Contacts DB: `Ecosystem Role`, `Preferred Language`, `Preferred Channel`, `Persona Code` | [ops] Notion API | S | W1 |
| W3 | Write `scripts/enrichment/partner_eligibility_checker.py` [new] — computes SAB / Ta'ajeer / Thimar / TCI eligibility per company, writes boolean fields | [new code] | M | W1 |
| W4 | Update `scripts/core/constants.py`: add `OFFER_THEMES` constants, `ECOSYSTEM_ROLES` constants, `PAIN_ANGLES` extend with `trust` + `neutrality`, update `TARGET_INDUSTRIES` to Medical_Devices / Medical_Services / Construction / Manufacturing / FMCG / Logistics, retire `INDUSTRY_FINANCIAL` | [code] | M | I1 |
| W5 | Update `scripts/prospecting/apollo_prospecting_config.py`: swap `INDUSTRY_FINANCIAL` for `INDUSTRY_FMCG`, extend `INDUSTRY_KEYWORDS[construction]` and `[healthcare]`, add `ROLE_COMMERCIAL` + `ROLE_LEGAL`, adjust `SCORING_WEIGHTS` (freshness_fit 5→8, signal_fit 15→12) | [code] | M | W4 |
| W6 | Update `scripts/automation/pain_hypothesis_store.py::VALID_ANGLES` to add `trust` and `neutrality`; replace `SEED_HYPOTHESIS` with collateral-anchored Medical CFO seed | [code] | S | I1, W4 |
| W7 | Seed 6 Pain Hypothesis JSON files (one per canonical segment) from `08_ready_artifacts/pain_hypothesis_seeds/` into `data/cache/pain_hypothesis/` | [ops] | S | W6 |
| W8 | Rewrite `scripts/enrichment/muhide_strategic_analysis.py` system prompt to lead with "Unified Trade Ecosystem / Trust in Every Transaction," use the 6 canonical pains, never mention banking/fintech except as anti-ICP | [code] | M | I1 |
| W9 | Re-run `muhide_strategic_analysis.py --force` over all active companies (15K) so `MUHIDE Fit Score` reflects new prompt | [ops run] | L | W8 |
| W10 | Create `data/collateral_routing.json` per `08_ready_artifacts/collateral_routing_map.md` | [new] | S | — |
| W11 | Write `scripts/automation/collateral_router.py` [new] — helper module used by composer + auto_sequence to resolve `(persona, offer, stage, lang) → collateral_pdf_path` | [new code] | M | W10 |
| W12 | Update `scripts/automation/message_composer.py`: change `DEFAULT_LANGUAGE` to `"ar"` when contact country is SA; add `collateral_trigger` field to `RenderResult` | [code] | M | W10 |

**End-of-week-1 status:** Schema + config + scoring prompts reflect the new commercial model. Partner eligibility computable. Collateral routing registry live. Composer arabic-first for KSA.

---

## THIS MONTH (days 8–30)

| # | Task | Component | Effort | Prerequisite |
|---|------|-----------|--------|--------------|
| M1 | Create 10 new sequence templates in composer `composer_templates/` directory (Core Supplier × 4 industries + Core CFO × 3 industries + Core CEO × 2 industries + Legal Construction) | [new] | L | W1–W12 |
| M2 | Create 4 onboarding sequence templates (Buyer Onboarding + 3 Tarmeem seller onboarding) — bilingual variants of the DOCX email templates from collateral | [new] | M | W10–W12 |
| M3 | Create 4 conditional-offer sequence templates (Financing_SAB, Financing_Taajeer_Invoice, Financing_Thimar, TCI) | [new] | M | W10–W12 |
| M4 | Register 20 Phase 1 sequences in Apollo via `apollo_sequence_mapper.py::ensure_sequence()` for each (persona, industry, offer_theme, lang) combo | [new] | L | M1, M2, M3 |
| M5 | Validate all 20 new sequences with `apollo_sequence_mapper.py::validate_sequence()` — fail-fast on missing steps | [ops] | S | M4 |
| M6 | Retire any `SEQ_KSA_FinancialServices_*` sequences in Apollo (archive, don't delete) | [ops] | S | M4 |
| M7 | Build `scripts/onboarding/` module [new]:<br>• `onboarding_config.py` (templates, eligibility rules)<br>• `supplier_buyer_invite.py` (Buyer Kit motion)<br>• `developer_buyer_invite.py` (Tarmeem Kit motion)<br>• self-tests | [new code] | L | W10, W11 |
| M8 | Update `scripts/automation/auto_tasks.py` Action Engine: add branching on `Offer Theme` — if SAB Eligible + CFO persona + Stage ≥ Proof, create task type "SAB Financing Discussion" | [code] | M | W1, W3 |
| M9 | Update `scripts/automation/auto_sequence.py` to route on `Persona Code × Ecosystem Role × Offer Theme × Language` (new 5-axis enrollment) | [code] | M | W4, M4 |
| M10 | Update `scripts/automation/channel_router.py`: EO contacts with Ecosystem Role = RE_Developer route to Tarmeem invite motion instead of Track B WhatsApp queue | [code] | M | M7 |
| M11 | Once the first 3 Medical/Construction deals close: run `revenue_memory_builder.py --execute`; snapshot them; cross-validate the 6 new proof points; clear `pending_operator_signoff` via `operator_controls.py proof unlock` | [ops] | M | first closed deals |
| M12 | Update CLAUDE.md to reflect Decisions #44 (Collateral Governance) — add module index for `scripts/onboarding/`, add new Notion fields to schema section, add new sequence family naming to Apollo section | [ops] | S | M7, W1 |
| M13 | Add new Claude Skill `/claude-skills/muhide-collateral-steward/` for routing collateral + onboarding motion questions to the right asset; include `SKILL.md` + skill spec | [new] | M | M1–M11 |

**End-of-month-1 status:** Full new sequence taxonomy live. Onboarding module shipping invites. Auto_tasks + auto_sequence branching on all 5 axes. Partner eligibility gating partner flyers. First proof points promoted based on real Revenue Memory.

---

## LATER (30–90 days)

| # | Task | Component | Effort | Prerequisite |
|---|------|-----------|--------|--------------|
| L1 | Customer Success motion scaffold: `scripts/customer_success/` [new] — QBR generator, renewal tracker, expansion-offer router (second-buyer / second-supplier / Core → Pro tier upgrade) | [new] | L | M1–M11 |
| L2 | Produce EN variants for the 4 AR-only financing flyers (Ta'ajeer Invoice, Ta'ajeer Fleet, Thimar) so English-first prospects don't get a dead-end | [content, not code] | L | none (content work) |
| L3 | Port the pricing slide from EN pitch deck into the AR deck so AR-first prospects get pricing inline | [content] | M | — |
| L4 | Build `scripts/prospecting/apollo_list_manager.py` extension: for RE Developer prospecting, auto-build a second Apollo list per developer with their linked contractor/supplier network (pulled from mixed_people_api_search on domain matches) | [code] | L | M7 |
| L5 | Second-wave Apollo sequence families for EN variants (English-first hybrid contacts) — Phase 2 | [new] | L | M1–M6 |
| L6 | Add "Trust" and "Neutrality" pillars to the doctrine memory and to the GTM playbook; run calibration to see if outbound emails anchored on trust/neutrality lift reply rate over control/clarity | [ops + feedback_aggregator] | M | Reached volume; ≥30 sends per segment |
| L7 | Run Channel Router `--execute` once Tarmeem motion is proven on first 3 developers — route remaining RE developer accounts through Tarmeem invitation motion batch | [ops] | M | M7 in production |
| L8 | Add Lead Inbox → Onboarding bridge: any Lead Inbox entry with `Source = Manual` + notes containing "buyer" or "supplier" or "contractor" auto-creates a Buyer-Kit or Tarmeem-Kit onboarding task when qualified | [code] | M | M7 |
| L9 | Customer logo wall for pitch (slide 6 "300+ customers") — request operator to audit slide 6 against `data/revenue_memory/` snapshots; produce a vetted citable customer list | [ops] | L | 10+ closed deals |
| L10 | Integrate collateral governance into `.claude/skills/shared-sales-os-rules/SKILL.md` as a mandatory-load foundation skill, so every AI Sales OS skill session starts with the correct commercial assumptions | [ops] | S | M12 |

---

## Risk flags / sequencing notes

- **Do not do M8–M10 before W1 is complete.** Branching on `Offer Theme` and `Ecosystem Role` requires the fields to exist in Notion first.
- **Do not do W9 (re-run muhide_strategic_analysis) before I1 is committed AND W4 is done.** The prompt rewrite must compile against the corrected constants.
- **I2 + I3 atomic:** retire the old proofs and seed the new ones in the same commit. Leaving proof_library.json without any live proofs even for 5 minutes puts the composer into fallback mode on every render.
- **Operator sign-off on new proof points:** all 6 new proof points must go in with `pending_operator_signoff: true` and 90-day expiry — matches the existing escape-hatch pattern for PP-001/002/003. Ragheed clears individually.
- **Onboarding module test plan:** the Buyer Kit motion and Tarmeem Kit motion must each have a self-test that renders a sample email end-to-end from a synthetic company without hitting Notion/Apollo.
- **Feature flag for new sequence enrollment:** `auto_sequence.py` should read a config flag `USE_NEW_SEQUENCE_TAXONOMY` (default false until M4/M5 complete) — otherwise it will fail validation on new naming.
- **Watch for composer coverage gaps:** after I2/I3, `last_composer_stats.json` will show `coverage_gaps` across non-Medical/non-Construction industries for 24–48 hours. Expected. Clears when operator signs off new proofs.

End of Deliverable 6.
