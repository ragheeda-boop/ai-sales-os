# DELIVERABLE 9 — ADOPTION DECISION + PROJECT PATCH PLAN

This is the final section. It sits on top of Deliverables 1–7 and the operational artifacts in 08. It is intended to be read by an operator (Ragheed or a delegate) and executed.

---

## ADOPTION DECISION

### What should be adopted immediately (no revision needed)

| # | Item | Why | How to adopt |
|---|------|------|--------------|
| 1 | The tagline **"Trust in Every Transaction / ثقة في كل عملية"** | Appears on slide 1 and slide 22 of the pitch deck, and on every flyer footer. Fully consistent across the pack. | Add as canonical sign-off clause in every customer-facing composer template. Add to brand memory. |
| 2 | The category label **"Unified Trade Ecosystem / المنظومة التجارية الموحدة"** | Same — consistent across the pack. | Replace any use of "trade governance platform" / "fintech" in customer-facing copy with this exact label. |
| 3 | The **6 canonical pains** from pitch slide 8 (EN + AR) | Pain list is the only pain list the collateral authorizes. | Make it the only allowed `{{pain}}` token source. Extend `pain_hypothesis_store::VALID_ANGLES` to include `trust` and `neutrality` for collateral fidelity. |
| 4 | The **4-layer architecture** (Authentication / Legal Governance / Ops Governance / Finance & TCI Governance) | Collateral's own mental model. | Use verbatim in pitch delivery, product explanations, and the `muhide_strategic_analysis.py` prompt. |
| 5 | The **10 approved hooks** + **10 approved CTAs** from Deliverable 3 | Drawn directly from hook families across flyers + pitch. | Composer template pack. |
| 6 | The **Brand system** (colors `#F57C1E` / `#151214` / `#FAFAFA`, fonts Viga-Regular EN / Geeza Pro-Regular AR) | Consistent with current memory file. | Use in any template / asset that embeds brand. |
| 7 | The **contact routing** (Mohamed Alharthi for financing, Soha Joumaa for partnerships, 9200-31-651 / WhatsApp 0555096314 / info@muhide.com for general) | Named in multiple flyers; confirmed. | Add to constants.py as canonical contacts; sign-off clauses per offer theme. |
| 8 | The **Buyer Onboarding Kit** (AR + EN flyers + DOCX) | Ready-to-use, token-structured. | Wire into `scripts/onboarding/supplier_buyer_invite.py`. |
| 9 | The **Tarmeem Kit** (3 sellers × 2 languages × flyers + DOCX) | Ready-to-use. | Wire into `scripts/onboarding/developer_buyer_invite.py`. |
| 10 | The **partner offer eligibility criteria** (SAB 3–40M + 2yr + Nitaqat; Ta'ajeer Invoice 3–200M + 1yr + SME; Ta'ajeer Fleet no floor + 1yr; Thimar 1M+ + 2yr + supplier history; TCI 50M WTO / 3.75M single-buyer) | Drawn from partner flyers, explicit. | Implement in `scripts/enrichment/partner_eligibility_checker.py`. |

### What should be adopted after revision

| # | Item | Revision required |
|---|------|-------------------|
| 1 | The financing flyers' **Arabic-only set** (Ta'ajeer Invoice + Ta'ajeer Fleet + Thimar) | Produce EN versions OR confirm AR-only policy. Current state means any English-speaking Medical/Construction importer doesn't see these offers. Medium priority. |
| 2 | The Arabic pitch deck | Port the pricing slide from EN pitch. Operator-level cleanup, not blocking. |
| 3 | The **board** / **customer logos** in pitch | Slide 4 (Board) and Slide 6 (Customers) are image-heavy. Confirm logo-wall can be parsed and that citing specific customers in outbound is operator-approved. Unblocks proof-library upgrades. |
| 4 | The **Seller DOCX** template in Tarmeem Kit | Currently one DOCX template for Contractor + Supplier + Service Provider. Consider separate variants OR confirm one-size-fits-all. Low priority — the flyer attachment differentiates. |
| 5 | The **MUHIDE GTM Doctrine memory** | Revise to (a) reflect ICP correction applied (Medical+Construction canonical), (b) add Trust + Neutrality as top-level angles, (c) distinguish outbound hierarchy (Trust first) from in-meeting positioning hierarchy (Control first — unchanged). Operator to review and sign off. |
| 6 | The **Claude skill set** | Revise `apollo-sequence-builder`, `apollo-icp-strategist`, `exec-brief-writer` to reference the new Commercial Source of Truth. Add new skill `muhide-collateral-steward`. Medium effort. |

### What should NOT be adopted

| # | Item | Why not |
|---|------|----------|
| 1 | **Any claim with a specific customer name** from pitch slide 6's logo wall | Cannot be parsed from the pptx text. Must wait for operator-confirmed list + customer sign-off. |
| 2 | **Any implied financial-services customer** from slide 6 | Banks shown are partners per doctrine, not customers. Risk of misrepresentation. |
| 3 | **Brand Guidelines PDF content** (letterhead template etc.) as customer-facing | Internal-only collateral. |
| 4 | **The 5-tier pricing table (Growth/Essential/Pro/Elite/Enterprise)** as opener content | Pricing is for Stage 4 Proof, never cold open. |
| 5 | Any **Apollo-Banking-customer framing** anywhere in the system | Banks = partners, not prospects. Full stop. |
| 6 | **Pitch slide 21 "Value For Financiers" page** in outbound to non-financier prospects | Financiers are stakeholders, not prospects. Don't repurpose their value-prop as ours to a prospect. |

### What should replace existing project logic right now

| Existing | Replacement | Deadline |
|----------|-------------|----------|
| `scripts/core/constants.py::ICP_INDUSTRY_SCORES` with FinTech/Banking=100 | The new scores in `08_ready_artifacts/icp_industry_scores_v2.py` | **TODAY** (item I1 in backlog) |
| `data/proof_library.json` PP-001/002/003 as live proofs | 6 new PP-MC-001..006 (pending_operator_signoff=true until Ragheed clears) | **TODAY** (items I2 + I3) |
| `data/proof_library.json` impact_anchors `cfo__banking`, `cfo__retail`, `coo__retail` | 6 new anchors: `cfo__construction`, `cfo__medical_devices`, `coo__manufacturing`, `legal__construction`, `ceo__fmcg`, `procurement__healthcare` | **TODAY** (items I2 + I3) |
| `scripts/automation/pain_hypothesis_store.py::SEED_HYPOTHESIS` (banking CFO reconciliation-drag) | `seed-medical-cfo-ksa-001` seed | **This week** (W6 + W7) |
| `muhide_strategic_analysis.py` system prompt leading with "B2B trade governance and financing" | Prompt leading with "Unified Trade Ecosystem — Trust in Every Transaction" | **This week** (W8) |
| `apollo_prospecting_config.py::INDUSTRY_FINANCIAL` targeting | Drop; replace with `INDUSTRY_FMCG` + `INDUSTRY_MEDICAL_DEVICES` + `INDUSTRY_MEDICAL_SERVICES` | **This week** (W5) |
| English-first composer default for KSA contacts | Arabic-first for KSA, English fallback only on explicit indicator | **This week** (W12) |
| 20-segment prospecting grid (5 industries × 4 roles) including financial services | 20-segment grid per `08_ready_artifacts/sequence_map.md` (no financial services) | **This month** (M1–M6) |
| Absent onboarding-communication motion | `scripts/onboarding/` module live | **This month** (M7) |

---

## PROJECT PATCH PLAN

This section is the exhaustive cross-layer patch list. Ordered by blast radius. Every row maps to a concrete file edit, schema change, content update, or process change.

### Patch 1 — Docs (4 changes)

| # | Change | File |
|---|---------|------|
| D1 | Commit the 10 files of `docs/collateral_governance/` (this work) | new |
| D2 | Add Decision #44 "Collateral Governance v1.0" to CLAUDE.md Decision Log | `CLAUDE.md` Decision Log section |
| D3 | Update CLAUDE.md Module Architecture table: add `scripts/onboarding/` (when built); update sequence naming in Apollo section | `CLAUDE.md` |
| D4 | Update `docs/ops/MANUAL.md`, `docs/ops/COMMAND_MAP.md`, `docs/architecture/MESSAGE_COMPOSER_SPEC.md`, `docs/architecture/PAIN_HYPOTHESIS_INTEGRATION.md` with collateral-related additions | existing ops docs |

### Patch 2 — Prompts (2 changes)

| # | Change | File |
|---|---------|------|
| P1 | Rewrite `muhide_strategic_analysis.py` system prompt: lead with "Unified Trade Ecosystem — Trust in Every Transaction"; use 6 canonical pains; 4-layer architecture; treat banking/fintech as anti-ICP | `scripts/enrichment/muhide_strategic_analysis.py` |
| P2 | Add Anti-ICP hard-gate: if the classifier returns banking / government_administration / licensed_trade_finance FinTech, set `Anti-ICP Flag = True` and short-circuit remaining scoring | same file |

### Patch 3 — Sequence content (20 new + N retire)

| # | Change | Artifact |
|---|---------|----------|
| S1 | Create 20 sequences per `08_ready_artifacts/sequence_map.md` via Apollo + `apollo_sequence_mapper.ensure_sequence()` | Apollo |
| S2 | Author 20 sets of composer templates (AR Phase 1; EN Phase 2) | `scripts/automation/composer_templates/` |
| S3 | Retire (archive in Apollo) any `SEQ_KSA_FinancialServices_*` or `SEQ_KSA_Banking_*` if they exist | Apollo |
| S4 | Add validation test: `apollo_sequence_mapper.validate_sequence()` must pass on all 20 before first enrollment | `scripts/prospecting/apollo_sequence_mapper.py` (already supports this) |

### Patch 4 — Workflows (5 changes)

| # | Change | File |
|---|---------|------|
| W1 | `auto_tasks.py`: branch CPS_RULES on Offer Theme — add "SAB Financing Discussion" / "TCI Discussion" / "Tarmeem Invite" task types | `scripts/automation/auto_tasks.py` |
| W2 | `auto_sequence.py`: migrate to (EcosystemRole, Industry, OfferTheme, Language) 5-axis enrollment; feature flag `USE_NEW_SEQUENCE_TAXONOMY` default False until Phase 1 sequences shipped | `scripts/automation/auto_sequence.py` |
| W3 | `channel_router.py`: add Track E — "Tarmeem Motion" for RE_Developer contacts; routes to `developer_buyer_invite.py` | `scripts/automation/channel_router.py` |
| W4 | New GitHub Actions workflow step: `partner_eligibility_checker.py` runs after `daily_sync`, writes eligibility checkboxes | `.github/workflows/daily_sync.yml` |
| W5 | New weekly job: `onboarding_follow_up_sweep.py` runs Mondays — re-pings pending onboarding invites older than 7 days | new |

### Patch 5 — CRM properties (16 changes)

**Companies DB — add 12 properties:**
- `Ecosystem Role` (select)
- `Offer Theme` (multi-select)
- `SAB Eligible` (checkbox)
- `Ta'ajeer Invoice Eligible` (checkbox)
- `Ta'ajeer Fleet Eligible` (checkbox)
- `Thimar Eligible` (checkbox)
- `TCI Eligible` (checkbox)
- `Collateral Pack Sent` (rich_text, append-only log)
- `Onboarding Track` (select)
- `Primary Angle` (select)
- `Anti-ICP Flag` (checkbox)
- `Partner Relationship Type` (select)

**Contacts DB — add 4 properties:**
- `Ecosystem Role` (select)
- `Preferred Language` (select: ar / en)
- `Preferred Channel` (select: email / whatsapp / phone)
- `Persona Code` (select: BUYER / SUPPLIER / CONTRACTOR / SERVICE_PROVIDER / CFO_IMPORTER / LEGAL_COMPLIANCE / RE_DEVELOPER / CEO_OWNER / OTHER)

Add 10 new Notion views (7 Companies, 3 Contacts) per Deliverable 7 §C.3.

### Patch 6 — Enablement usage (6 process changes)

| # | Change | Owner |
|---|---------|-------|
| E1 | Operator reviews and clears `pending_operator_signoff` on new PP-MC-001..006 as they are cross-validated | Ragheed |
| E2 | Sales team briefed on new Do/Don't policy (Deliverable 3 + `08_ready_artifacts/enablement_framework.md`) | Ragheed |
| E3 | Every outbound from `auto_sequence.py` or `channel_router.py` must reference Source of Truth — the SKILL.md for `muhide-collateral-steward` makes this enforceable | Skill owner |
| E4 | Quarterly review of proof library: retire any proof >18mo old OR <5 successful sends; promote any with >8% positive reply rate | Feedback Applier + Operator |
| E5 | Quarterly partner-terms refresh: check SAB rate, Ta'ajeer rate, Thimar rate, TCI minimum — re-verify proof points that cite them | Operator + Partnerships (Soha) |
| E6 | New Claude skill `muhide-collateral-steward` — test via evals before promoting | `.claude/skills/` + workspace evals |

### Patch 7 — Onboarding logic (new module + 4 integrations)

| # | Change | File |
|---|---------|------|
| O1 | Create `scripts/onboarding/` — `onboarding_config.py`, `supplier_buyer_invite.py`, `developer_buyer_invite.py`, `_self_test.py` | new |
| O2 | Integrate with `channel_router.py::Track E` → `developer_buyer_invite.py` | see W3 |
| O3 | Integrate with Lead Inbox: when a manual lead with `Source = Manual + notes contains "my buyer is…"`, auto-create a Buyer Invite task | `scripts/automation/lead_inbox_mover.py` extension |
| O4 | Integrate with `opportunity_manager.py`: mark opportunity stage advance when the onboarding motion lands the first buyer registration | `scripts/meetings/opportunity_manager.py` |

### Patch 8 — Apollo execution (3 changes)

| # | Change | Location |
|---|---------|----------|
| A1 | Rename sequence convention from `SEQ_KSA_{Industry}_{Role}_3E_5D` to `SEQ_KSA_{EcosystemRole}_{Industry}_{OfferTheme}_{Lang}_{Structure}`; update `apollo_prospecting_config.py::sequence_name()` | `scripts/prospecting/apollo_prospecting_config.py` |
| A2 | Extend `apollo_list_manager.py` to build per-developer vendor-network lists (Tarmeem motion) | `scripts/prospecting/apollo_list_manager.py` |
| A3 | Extend `apollo_sequence_mapper.py::map_sequence()` to resolve the new 5-axis sequence name | `scripts/prospecting/apollo_sequence_mapper.py` |

---

## Execution checklist (one page)

```
▢ TODAY  [7 items]
  ▢ I1 — constants.py ICP_INDUSTRY_SCORES rewritten
  ▢ I2 — proof_library.json PP-001/002/003 retired (placeholder:true)
  ▢ I3 — proof_library.json new 6 proofs + 6 impact_anchors added (pending_operator_signoff:true)
  ▢ I4 — docs/collateral_governance/ committed + Decision #44 noted
  ▢ I5 — 4 collateral logos copied into assets/
  ▢ I6 — GTM Doctrine memory revised (Outbound hierarchy line + ICP sectors)
  ▢ I7 — MEMORY.md updated with collateral governance entry

▢ THIS WEEK  [12 items]
  ▢ W1 — 12 Companies properties + 4 Contacts properties added in Notion
  ▢ W2 — 10 Notion views added
  ▢ W3 — partner_eligibility_checker.py written + tested
  ▢ W4 — constants.py new constants (OFFER_THEMES, ECOSYSTEM_ROLES, PAIN_ANGLES extended)
  ▢ W5 — apollo_prospecting_config.py updated (industries/roles/weights)
  ▢ W6 — pain_hypothesis_store.py seed + VALID_ANGLES extended
  ▢ W7 — 6 pain hypothesis seed JSONs seeded to cache
  ▢ W8 — muhide_strategic_analysis.py prompt rewritten
  ▢ W9 — muhide_strategic_analysis.py rerun over all companies (--force)
  ▢ W10 — collateral_routing.json authored
  ▢ W11 — collateral_router.py built + tested
  ▢ W12 — message_composer.py: Arabic-first default + collateral_trigger

▢ THIS MONTH  [13 items]
  ▢ M1-M3 — 18 new composer templates (10 core + 4 onboarding + 4 offer)
  ▢ M4-M6 — 20 Apollo sequences registered + validated; retire old
  ▢ M7 — scripts/onboarding/ module built + tested
  ▢ M8 — auto_tasks.py Offer-Theme branching
  ▢ M9 — auto_sequence.py 5-axis enrollment + feature flag flipped
  ▢ M10 — channel_router.py Track E — Tarmeem Motion
  ▢ M11 — First closed Medical/Construction deal → revenue_memory_builder.py; clear proof sign-off
  ▢ M12 — CLAUDE.md updated with all adds (Decision #44 details)
  ▢ M13 — Claude Skill muhide-collateral-steward written + eval-tested

▢ LATER  [10 items]
  ▢ L1 — Customer Success motion scaffold
  ▢ L2 — EN variants for Ta'ajeer + Thimar flyers
  ▢ L3 — Pricing slide ported to AR pitch deck
  ▢ L4 — Apollo per-developer vendor-network list builder
  ▢ L5 — EN sequence variants (Phase 2)
  ▢ L6 — Trust/Neutrality pillars A/B tested vs Control/Clarity
  ▢ L7 — Channel Router Tarmeem motion at scale
  ▢ L8 — Lead Inbox → Onboarding bridge
  ▢ L9 — Vetted citable customer list (slide 6 audit)
  ▢ L10 — Collateral governance folded into shared-sales-os-rules foundation skill
```

---

## Success criteria

The adoption is complete when:

1. All 45K+ existing contacts have been re-scored under the new ICP and re-classified (Medical / Construction / Manufacturing / FMCG tier-1; banking tier-4 or Anti-ICP).
2. `data/proof_library.json` contains 6 collateral-anchored proof points live (operator-signed) and the 3 old placeholders are set to `placeholder: true`.
3. 20 new Apollo sequences exist and validate; 0 old `SEQ_KSA_FinancialServices_*` sequences are active.
4. `scripts/onboarding/` has sent ≥1 Buyer Invite and ≥1 Tarmeem Invite in production.
5. `muhide_strategic_analysis.py` Fit Scores have been recomputed over all companies using the new prompt.
6. CLAUDE.md Decision #44 is committed.
7. A new outbound email, composed under the new system, contains: (a) the correct tagline, (b) one of the 10 hooks, (c) one of the approved pains, (d) an impact anchor from the new set, (e) a proof from the new set, (f) one of the 10 CTAs — all in Arabic if the contact is KSA.
8. The operator (Ragheed) can, within a week, clear ≥4 of 6 pending_operator_signoff flags on the new proof points against Revenue Memory snapshots or reference customers.

---

End of the Adoption Decision + Project Patch Plan.

End of collateral governance v1.0 deliverables.
