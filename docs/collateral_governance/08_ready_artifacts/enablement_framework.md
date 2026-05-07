# MUHIDE Sales Enablement Framework — v1.0

## Purpose

Defines how the AI Sales OS supports a human or agentic sales motion end-to-end using the approved collateral. This is the internal "what-gets-used-when" playbook.

## Enablement pillars

1. **Commercial Source of Truth** — the collateral is the canonical source. All copy, proofs, and offers trace back to a collateral asset.
2. **Messaging Governance** — every outbound message resolves to approved hooks, pains, proofs, CTAs.
3. **Collateral Routing** — every attached PDF is routed by `(persona, offer, stage, language)`.
4. **Onboarding Motion** — customer-driven invites (supplier→buyer, developer→vendor) are first-class, not afterthought.
5. **Partner Program Gating** — financing / TCI / SGS offers gate on explicit eligibility; unfit sends are blocked.
6. **Operator Control** — Ragheed can lock / promote / demote / force-enable any part of this framework via Operator Control Layer.

## Commercial Source of Truth framework

| Layer | Source | Binding rule |
|-------|--------|---------------|
| Category name | Pitch deck slide 1 ("Unified Trade Ecosystem") | Customer-facing. Internal synonyms ("trade governance infrastructure") allowed. |
| Tagline | Pitch deck + every flyer footer | Customer-facing only. Use it. |
| 6 canonical pains | Pitch deck slide 8 | Only these 6 may appear in `{{pain}}` tokens. No 7th. |
| 10 approved hooks | Deliverable 3 + pitch deck | Only these 10 may open an outbound message. |
| 10 approved proof statements | Deliverable 3 | Until Revenue Memory augments, these + the 6 new proof points (PP-MC-001..006) are the only allowed proofs. |
| 10 approved CTAs | Deliverable 3 | Composer + templates. Ban all others. |
| 4-layer architecture | Pitch deck slides 11–15 | Mental model for product explanations. |
| Partner list | Pitch deck slide 5 + flyers | "Leading Saudi banks, NBFIs, insurers, collection companies" — no exclusivity claims. |

## MUHIDE Messaging Governance framework

| Rule | Enforcement |
|------|-------------|
| Every customer-facing message must resolve to approved hook/pain/proof/CTA | Composer `_validate_template` + `BANNED_PHRASES` extended |
| Arabic-first for KSA contacts | Composer `_default_language_for_contact` |
| No financing in cold open | Composer guard: if `intent="cold_open"` and any financing token → BLOCK |
| No banking/fintech positioning | Industry classifier + Anti-ICP Flag |
| Tagline "Trust in Every Transaction / ثقة في كل عملية" in every sign-off of core outbound | Template sign-off clause |
| Brand name: MUHIDE in EN context, محايد in AR context, never hybrid | Composer banned-phrase extensions |
| Partner names: named only when their program is the hook; otherwise collective ("leading Saudi banks…") | Template authorship rule |
| No customer names until vetted | Proof library `placeholder` + `pending_operator_signoff` gates |

## Collateral-to-Workflow Mapping framework

See `08_ready_artifacts/collateral_routing_map.md` for the full stage × persona × offer × language → collateral table.

Key binding: Apollo sequences carry collateral as attachments. Outcome tracking measures "attached-to-reply" rate per `(offer_theme, persona_code)` — feeds `feedback_aggregator` which feeds `feedback_applier` which promotes/demotes proof points.

## Do / Don't — Messaging Policy

### Do

- **Do** lead with trust OR pain. Never with features.
- **Do** use Arabic first for KSA contacts.
- **Do** cite MOJ 2025 (77K / SAR 7B) when pain-sizing is the opener.
- **Do** attach the matching PDF flyer when we're past Stage 3 (Positioning) and have an eligibility match.
- **Do** route financing questions to Mohamed Alharthi, TCI to Soha Joumaa, with name in signature.
- **Do** always include 9200-31-651 and WhatsApp 0555096314 in the sign-off.
- **Do** use the 4-layer architecture as the mental model when explaining the product.
- **Do** reference Wathq / Nafath / ZATCA / CST when trust is the lever.
- **Do** distinguish Buyer motion (free-for-buyer, <1 min registration) from Seller motion (tiered pricing, multi-program).
- **Do** use persona-specific flyers in the Tarmeem kit (Contractor ≠ Supplier ≠ Service Provider).

### Don't

- **Don't** claim MUHIDE is a bank, a fintech (in the trade-finance sense), or a collections platform.
- **Don't** lead with "blockchain." Customer doesn't care.
- **Don't** offer SAB to a company with turnover < SAR 3M. (Eligibility check must pass first.)
- **Don't** offer WTO TCI policy to a company with turnover < SAR 50M. Offer single-buyer policy instead.
- **Don't** use "let me know if interested" / "circle back" / "touch base" — banned.
- **Don't** send onboarding invites from Ragheed's mailbox. Only from the customer's own.
- **Don't** name a specific customer in outbound until proof-library operator sign-off clears it.
- **Don't** treat banks as prospects. They are partners.
- **Don't** treat licensed trade-finance FinTechs as prospects. They are competitors.
- **Don't** push financing / TCI / SGS before the prospect has articulated the matching pain.
- **Don't** default to English copy for KSA contacts. Invert to Arabic-first.
- **Don't** attach more than one collateral per message.

## Sequence Content Governance policy

1. Every sequence step body must resolve composer's 5-token contract.
2. Every sequence must pass `apollo_sequence_mapper.validate_sequence()` before first enrollment.
3. No sequence can be created with `Industry = Financial_Services` or naming containing `Banking`/`FinTech`.
4. A sequence is "frozen" (no edits) after first 100 enrollments; changes require a new variant (`_v2` suffix) + A/B test setup.
5. Retirement rule: sequences with 0 enrollments in 30 days are flagged for archive.
6. Operator can force-disable any sequence via `operator_controls.py segment disable <sequence_id>`.
7. Composer template changes that affect an active sequence trigger `apollo_sequence_mapper.repair_sequence()` on next run.

## Sales Collateral Usage Policy (team-facing)

| Rule | Why |
|------|-----|
| Always attach the Arabic flyer if the recipient's company name is in Arabic | Arabic is the dominant commercial language in KSA |
| Never attach a SAB flyer to a company with turnover outside SAR 3–40M | Wastes the pitch; breaks credibility |
| Pitch deck is never attached as a cold open | Over-asking; noise |
| Tarmeem Kit is never used as cold outreach — only when the developer is onboarding their known vendor network | Adoption motion, not acquisition motion |
| Buyer Kit flyer is never sent to a target who is not already introduced by a supplier | The hook ("your supplier is now on MUHIDE") fails if no supplier is on MUHIDE |
| Financing flyers always cite the partner contact (Mohamed Alharthi) | Follow-through on the offer |
| TCI flyer always cites Soha Joumaa | Partnership Director is the warm handoff |
| SGS flyer is cited with SGS name explicitly; all other inspectors named only if collateral changes | Current partner is SGS per collateral |
| Brand Guidelines PDF is internal-only; never attached to customer comms | Not customer-facing |

## Claude Skill integration

New skill: `.claude/skills/muhide-collateral-steward/SKILL.md`

Purpose: when an operator asks Claude "which flyer for this prospect?", the skill loads this enablement framework + the collateral routing map and returns the correct asset + justification + fallback.

Activation triggers:
- "which flyer should I send to [X]"
- "what collateral for [industry / persona]"
- "is this prospect eligible for SAB / Ta'ajeer / TCI"
- "onboarding invite for [buyer / contractor / supplier / service provider]"
- "pitch deck in Arabic or English?"

Dependencies:
- `shared-sales-os-rules` (foundation)
- `apollo-sequence-builder` (for sequence mapping)

## Feedback loop

| Metric | Source | Consumer |
|---------|---------|-----------|
| Collateral-to-reply rate per `(offer_theme, persona)` | Outcome Tracker + Apollo analytics | Feedback Aggregator → Applier (promote/demote proofs) |
| Onboarding invite acceptance rate per inviter | `supplier_buyer_invite.py` / `developer_buyer_invite.py` logs | Operator brief + Composition Ledger |
| Financing eligibility fit-to-offer rate | `partner_eligibility_checker.py` | Operator brief |
| Anti-ICP flag accuracy (manual audit) | Operator-curated | Muhide Strategic Analysis prompt tuning |
| Template language mix (AR vs EN sends) | Composer stats | Operator brief + translation QA |
