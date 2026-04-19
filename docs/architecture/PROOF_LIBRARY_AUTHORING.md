# Proof Library — Authoring Guide

**File:** `data/proof_library.json`
**Schema:** v1.0
**Last updated:** 2026-04-19
**Audience:** Ragheed (sole authoring authority at v1)
**Related:** `APOLLO_PERSONALIZATION_TOKENS.md`, `MESSAGE_COMPOSER_SPEC.md`

---

## What this file is

The Proof Library is the only source the message_composer reads for the `{{proof}}` and `{{impact}}` tokens. Every line of social proof and every quantified consequence statement that goes out in MUHIDE messaging is pulled from here.

It is **manually authored**. No LLM writes into this file. No automation appends to it without operator review.

## What's in the seed today

`data/proof_library.json` currently holds:

- 2 placeholder `proof_points` (banking CFO / retail COO) — structurally complete, marked `placeholder: true`. **Not safe for live messaging.**
- 3 placeholder `impact_anchors` (cfo banking / cfo retail / legal generic) — same.
- Full taxonomies for industry / role / pain_category / size_band.
- Resolution rules and ban list.

Composer's `--self-test` will pass against this seed; live runs will warn with `proof_missing` for any `(industry, role, pain)` combination not yet authored.

## To add a real proof_point — step by step

1. **Source the data.** Pull from a closed-won deal already snapshotted in `data/revenue_memory/<opp_id>.json`. The fields you need: `company.industry`, `company.country`, `company.employees` (→ size_band), `primary_contact.role`, `outcome_analysis.muhide_angle` (→ pain_category), `outcome_analysis.win_reason`, plus the actual outcome metric.

   If the deal is not yet in Revenue Memory, run `python scripts/orchestration/revenue_memory_builder.py --single <page_id> --execute` first.

2. **Anonymize.** Strip company name, founder name, brand. Replace with descriptors:
   - `"Saudi Arabia"` → keep (country is allowed)
   - Industry → keep, use the taxonomy value (e.g. `"banking"`, not "First Bank of Riyadh")
   - Size → use the size_band taxonomy (e.g. `"tier_1"`)
   - Role → use the role taxonomy (e.g. `"cfo"`)

3. **Write the metric.** Required: one number, one unit, both `before` and `after` OR `delta_value`. Example:
   ```json
   "metric": {
     "unit": "days",
     "before": 11,
     "after": 4,
     "delta_pct": -64,
     "timeframe_months": 3
   }
   ```
   Round to significant figures. If the underlying number is `10.7 days`, write `11`. Honesty over precision.

4. **Author the bilingual pair.** Both `en` and `ar` strings, hand-written. Each should:
   - Lead with the descriptor (industry + size + role + country) — never with a name
   - State the outcome with the metric
   - Stay under 200 characters
   - Avoid the `phrase_ban_list` (see proof_library.json `ban_list`)

5. **Pick an ID.** Format: `PP-{NNN}` zero-padded, sequential. Check existing IDs to find the next free number.

6. **Set provenance.**
   ```json
   "source": "revenue_memory:OPP-014",   // or "manual:approved_by_customer", etc.
   "captured_at": "2026-04-19",
   "reviewed_by": "ragheed",
   "expires_at": "2027-10-19"            // captured_at + 18 months
   ```

7. **Set `placeholder: false`** (or remove the key entirely — composer treats absent as false).

8. **Validate.** Run:
   ```bash
   python -c "import json; json.load(open('data/proof_library.json'))"
   ```
   Then once the composer ships:
   ```bash
   python scripts/automation/message_composer.py --self-test
   ```
   The self-test asserts the new proof_point passes schema, falls into the right resolution buckets, and doesn't trip the ban list.

## To add a real impact_anchor

`impact_anchors` are not customer-specific — they're industry/role-level statements of the cost of NOT solving a pain. They feed `{{impact}}`.

Key format: `"{role}__{industry}"` (use `*` for wildcard, e.g. `"legal__*"`).

Same authoring rules as proof_points: bilingual pair, contains a number, anonymized, under 200 chars.

```json
"cfo__banking": {
  "en": "Month-end close drag costs KSA Tier-1 bank finance teams SAR 1.5–3M annually in working-capital opportunity cost.",
  "ar": "تأخر إقفال نهاية الشهر يكلّف فرق المالية في البنوك السعودية من الفئة الأولى بين 1.5 و3 ملايين ريال سنوياً كتكلفة فرصة على رأس المال العامل.",
  "source_note": "validated against 4 banking CFO wins in Revenue Memory; SAR figure is the median",
  "placeholder": false
}
```

## Quarterly review process

Every quarter (calendar Q1/Q2/Q3/Q4), do a sweep:

1. **Stale removal.** Any proof_point whose `expires_at` is in the past → either re-validate (extend `expires_at` by 12 months and update `reviewed_by` + `captured_at`) or remove.
2. **Coverage check.** Run composer self-test and read `coverage_gaps` from its output. For each `(industry, role)` pair that has zero proof_points but is in active sequences (per `auto_sequence.py SEQUENCE_MAP` and prospecting segments), prioritize authoring at least one.
3. **Veracity refresh.** For top-3 most-used proof_points (composer stats `token_source_distribution.proof.exact_match` ranks them), confirm the underlying metric still holds. Update if not.
4. **Anti-ICP cleanup.** Remove proof_points for industries the ICP no longer targets (per current MUHIDE GTM doctrine).

Log the sweep result with one line in this file's header `last_updated` field plus a short note in `data/proof_library_review_log.md` (create on first sweep).

## Don'ts

- Don't write proof_points based on hopes or projections. Closed-won outcomes only, or verified reference customers.
- Don't translate one direction to the other. Author both languages from scratch — the rhetorical structure differs.
- Don't reuse a metric across multiple proof_points to puff the library size. One metric per proof_point.
- Don't set `placeholder: false` on a proof_point until at least one of: it's traceable to a Revenue Memory snapshot, OR it's traceable to a public case study URL, OR a reference customer has explicitly approved the anonymized text.
- Don't let any proof_point sit with `expires_at` more than 30 days past — composer will start filtering it out and silently degrade message quality.

## What the composer does with this file

At module load, `message_composer.py` reads `data/proof_library.json`, validates the schema, builds in-memory indexes by `(industry, role, pain_category)`, and computes `coverage_gaps` against the active ICP segment matrix. The `proof_points` list is the canonical source for `{{proof}}`; `impact_anchors` is the canonical source for `{{impact}}`. Anything else is a bug in the composer.

## Operator escape hatch

If a deal is closing this week and you need a proof_point that doesn't exist yet:

1. Add it to `proof_library.json` with `placeholder: false`, `source: "operator_immediate:<reason>"`, `reviewed_by: "ragheed"`, `captured_at: "<today>"`, `expires_at: "<+90 days>"`.
2. The 90-day expiry forces a follow-up review — either retire it or upgrade source to `revenue_memory:<opp_id>` once the supporting deal is snapshotted.

This pattern is allowed and expected. It's the difference between "Proof Library blocks live messaging" and "Proof Library is honest about its sources." Both must be true.
