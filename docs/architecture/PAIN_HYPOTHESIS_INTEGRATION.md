# Pain Hypothesis Integration Spec v1.0

**Status:** Spec — generation script exists (`scripts/orchestration/muhide_pain_hypothesis.py`), integration into composer + downstream not yet wired
**Last updated:** 2026-04-19
**Related:** `APOLLO_PERSONALIZATION_TOKENS.md`, `MESSAGE_COMPOSER_SPEC.md`, Decision #42 (Revenue Memory)

---

## Purpose

Define how the **MUHIDE Pain Hypothesis** — a per-account structured object — is generated, persisted, refreshed, validated, and consumed across AI Sales OS. The Pain Hypothesis is the upstream truth source for the `{{pain}}` token (and a fallback for `{{trigger}}`); without it, the message_composer cannot render personalized copy.

Pulling Pain Hypothesis forward to launch position (Option A from the roadmap) means: it must be a first-class object backing live composer calls, not a research artifact sitting in Notion.

## Schema

The canonical schema is enforced by `scripts/orchestration/muhide_pain_hypothesis.py::validate_hypothesis()`. This spec mirrors it and adds the consumer contract.

```python
PainHypothesis = {
    "schema_version": "1.0",
    "generated_at": "2026-04-19T12:00:00Z",
    "generator_version": "muhide_pain_hypothesis.py v1.0",
    "company_notion_id": "<uuid>",
    "company_name": "FinCorp KSA",
    "company_industry": "banking",
    "company_size_band": "1000-5000",        # for fallback proof matching
    "company_country": "Saudi Arabia",

    "account_pain": {
        "summary": "Manual reconciliation of trade and payment data is the dominant operational tax across this account; finance team is hiring auditors and the audit committee flagged real-time reporting gaps in the last board cycle.",
        "primary_angle": "control",          # one of VALID_ANGLES
        "confidence": 0.78                   # 0.0–1.0, generator-assigned
    },

    "pain_pillars": [                        # 2–4 pillars, ordered by salience
        {
            "name": "Reconciliation drag",
            "evidence": "Headcount in finance ops grew 18% over 12 months; job postings show 3 open Senior Auditor roles.",
            "angle": "control"
        },
        {
            "name": "Audit-trail enforceability",
            "evidence": "KSA Q1 2026 real-time trade-reporting rule; audit committee minutes referenced in last earnings call.",
            "angle": "enforceability"
        }
    ],

    "why_now": "New KSA real-time trade-reporting requirement (Q1 2026) + 18% finance headcount growth + 3 open Senior Auditor roles = operational friction window.",

    "personas": {
        "ceo":   { "pain": "...", "language": { "ar": "...", "en": "..." }, "trigger_proxy": "...", "cta_proxy": "..." },
        "cfo":   { "pain": "...", "language": { "ar": "...", "en": "..." }, "trigger_proxy": "...", "cta_proxy": "..." },
        "sales": { "pain": "...", "language": { "ar": "...", "en": "..." }, "trigger_proxy": "...", "cta_proxy": "..." },
        "legal": { "pain": "...", "language": { "ar": "...", "en": "..." }, "trigger_proxy": "...", "cta_proxy": "..." }
    },

    "primary_persona": "cfo",                # the persona we lead with

    "opening_hook": "Saudi auditors tightened real-time trade-reporting requirements in Q1 2026 — and your finance ops team grew 18% in the same window.",  # ≤ 200 chars, used as {{trigger}} fallback

    "anti_icp_risk": {
        "flag": false,
        "reason": null                       # populated when flag=true, e.g. "company is in ride-hailing — outside MUHIDE ICP"
    },

    "disqualify": false,                     # generator hard-veto: do not pursue this account
    "disqualify_reason": null,

    "tags": ["banking", "ksa", "growth-trigger", "audit-trigger"]
}
```

`VALID_ANGLES` (also in muhide_pain_hypothesis.py): `control`, `clarity`, `enforceability`, `risk`, `cash`, `scale`, `compliance`, `governance`. Composer's CTA rules and Proof Library `pain_category` field both pull from this enum.

`PERSONAS = ("ceo", "cfo", "sales", "legal")`. All four must be present in the `personas` object even if a persona is not the primary — composer needs the secondary personas for multi-stakeholder accounts.

## Persistence

| Layer | Where | Format | Refresh |
|---|---|---|---|
| Authoritative source | Notion `Companies DB → MUHIDE Pain Hypothesis` (rich_text) | JSON-encoded `PainHypothesis` object | 30-day cache, regenerated on demand |
| Local cache | `data/cache/pain_hypothesis/<company_notion_id>.json` | Raw JSON | Mirrors Notion field; refreshed on Notion update |
| Stats | `scripts/orchestration/last_pain_hypothesis_stats.json` | Run summary (count generated, count failed validation, angles distribution, anti_icp_flags, disqualify_count) | Per run |

Composer reads the local cache first (cold start: ~5ms vs. ~300ms Notion roundtrip). Cache invalidation triggers: (a) Notion `last_edited_time` newer than cache mtime; (b) explicit `--invalidate-cache` flag.

## Generation lifecycle

```
muhide_pain_hypothesis.py
   ├── fetch_candidates()           → list of companies needing PH
   │     ├── filter: CPS Priority Tier ∈ {P1, P2}        (don't burn LLM tokens on P3)
   │     ├── filter: NOT Stage ∈ {Customer, Churned, Archived}
   │     ├── filter: PH cache age > 30d OR PH absent
   │     └── limit: --limit N (default 50/run to stay under daily LLM budget)
   ├── for each candidate:
   │     ├── build_prompt(company, contacts_at_company, recent_signals, revenue_memory_for_industry)
   │     ├── call_anthropic(prompt) → raw_json
   │     ├── parse_json(raw_json) → PainHypothesis dict
   │     ├── validate_hypothesis(hypothesis) → (is_valid, errors)
   │     │     ├── account_pain.summary non-empty, ≤ 500 chars
   │     │     ├── pain_pillars: 2 ≤ len ≤ 4, each has name+evidence+angle
   │     │     ├── why_now non-empty, contains a temporal anchor
   │     │     ├── all PERSONAS present in personas; each has bilingual language pair
   │     │     ├── primary_angle ∈ VALID_ANGLES
   │     │     ├── primary_persona ∈ PERSONAS
   │     │     ├── opening_hook ≤ 200 chars
   │     │     ├── anti_icp_risk.flag is bool; if true, reason non-empty
   │     │     ├── disqualify is bool; if true, disqualify_reason non-empty
   │     │     └── confidence ∈ [0.0, 1.0]
   │     ├── if valid:
   │     │     ├── write_pain_hypothesis(company_notion_id, hypothesis)  # to Notion + local cache
   │     │     └── stats.generated += 1
   │     └── if invalid:
   │           ├── log error with full validation report
   │           ├── retry once with stricter prompt template
   │           └── stats.failed_validation += 1 if retry also invalid (do NOT write)
   └── write last_pain_hypothesis_stats.json
```

Generation never overwrites a valid existing PH unless cache age > 30d OR `--force` flag passed. Manual edits in Notion (operator overrides the generated PH) are respected: generator detects `last_edited_by` ≠ generator service account → marks PH as `manually_curated: true` (added to schema, defaults absent for generator-written) and skips regeneration.

## Consumer contract

| Consumer | Field(s) used | Required? | Behaviour if PH missing/invalid |
|---|---|---|---|
| `message_composer.compose()` | `personas[role].pain` (primary), `account_pain.summary` (fallback), `opening_hook` (trigger fallback), `primary_angle` (proof matching), `anti_icp_risk.flag` (block check) | YES — composer cannot render `{{pain}}` without it | `RenderResult(status='blocked', reason='missing_pain_hypothesis')` |
| `auto_tasks.py` (Action Engine) | `account_pain.summary` for task description; `disqualify` to skip | NO (degrades to CPS-only context) | Task created with CPS context only; warning logged |
| `auto_sequence.py` | `personas[role].pain`, `account_pain.summary` for stock-vs-override decision (Phase 2) | NO at v1; YES at Phase 2 | Phase 1: stock sequence used. Phase 2: enrolment skipped, warning logged |
| `escalation_engine.py` | `personas[role].pain`, `cta_proxy` for hot-lead reply drafting | YES once escalation routes through composer | Defaults to non-personalized escalation template + warning |
| `revenue_memory_builder.py` | `primary_angle` snapshot at close (informs `outcome_analysis.muhide_angle` correlation) | NO | Snapshot lacks pain-angle context for that deal |
| `data_governor.py` | `disqualify`, `anti_icp_risk.flag` to mark accounts for archival review | NO | Governor uses ingestion-gate criteria only |
| `channel_router.py` | None directly (router operates on contact-level pipeline orchestration, not pain) | N/A | N/A |

## Hard veto: `disqualify` and `anti_icp_risk`

The Pain Hypothesis generator can return two veto signals. They have different semantics:

**`disqualify: true`** — generator concludes after seeing the data that this is not a real prospect (e.g. wrong country, wrong size, defunct, regulator we cannot sell to). All consumers MUST honour this:

- composer: returns `RenderResult(status='blocked', reason='disqualified:<disqualify_reason>')`
- auto_tasks: skips the company entirely (does not create the task)
- auto_sequence: skips enrolment
- escalation: marks the escalation as auto-resolved with reason
- data_governor: flags for archival review (but does NOT auto-archive — operator must confirm)

**`anti_icp_risk.flag: true`** — generator generated a PH but flagged the account as outside the documented MUHIDE ICP. Treated as a soft warning, not a veto:

- composer: still renders, but emits `warning: anti_icp_risk:<reason>` in the result
- auto_tasks: still creates the task, but tags it `[anti-ICP review]`
- auto_sequence: still enrols, but reduces enrolment quota for this account's segment by 1 (signal that the segment may need recalibration)
- data_governor: aggregates anti-ICP flags into the next governance report

The distinction matters: `disqualify` says "do not pursue"; `anti_icp_risk` says "pursue, but you should know this is off-pattern."

## Refresh triggers (when to regenerate a PH)

The 30-day TTL is the floor. Earlier regeneration triggers:

1. **Major firmographic change.** `daily_sync.py` detects: industry change, employee-count change of >25%, country change, ownership change → invalidates PH cache.
2. **Strong new intent signal.** A reply, meeting booked, or `email_open_count` jumping past threshold during the cache window — `analytics_tracker.py` flags the company for PH regeneration.
3. **Stage transition into Opportunity.** Company moves Engaged/Meeting → Opportunity → regenerate PH so we have a current picture for proposal stage.
4. **Operator manual trigger.** Notion property toggle `Refresh Pain Hypothesis` (checkbox) reset to false after generator processes it.
5. **Closed-Won feedback.** `revenue_memory_builder.py` snapshots the PH at close. After close, if PH is older than the close date, regenerate (informs the next account in the same segment).

Trigger 1 + 3 are handled in-pipeline (additive flags written by the detecting script, generator picks up next run). Trigger 2 + 4 + 5 are handled in the generator's `fetch_candidates()` pre-filter.

## Failure modes & recovery

| Failure | Detection | Recovery |
|---|---|---|
| LLM returns invalid JSON | `parse_json()` raises | Retry once with `response_format=json` enforcement; if still bad, log + skip + stats.parse_failed |
| LLM returns valid JSON but fails `validate_hypothesis` | Validation error list | Retry once with stricter prompt; if still bad, log full diff + skip + stats.failed_validation |
| Notion write fails (rate limit / network) | `notion_request` raises | Generator's existing retry/backoff; on permanent failure, write to local cache only and log `notion_write_failed` (operator can re-sync) |
| Anthropic API down | Connection error | Skip remaining candidates with reason `anthropic_unavailable`, exit code 75 (EX_TEMPFAIL). GitHub Actions retries on next scheduled run |
| Cache and Notion out of sync (PH manually edited in Notion) | Cache age check vs Notion `last_edited_time` | Pull from Notion, overwrite local cache, mark `manually_curated: true` |
| PH exists for a company that has been `disqualify=true` for >90 days | `data_governor` audit | Archive the company; PH cache file moved to `data/cache/pain_hypothesis/archived/` |

## Cost budgeting

LLM-bound cost. Approximate per-PH generation: 8K input tokens + 2K output tokens (the prompt includes account profile + recent signals + 2–3 closest Revenue Memory snapshots from the same industry as few-shot grounding).

At 50 PHs/day default limit, ~500K tokens/day. Override via `--limit` for backfill runs (operator-supervised, larger budget).

## Self-tests (`muhide_pain_hypothesis.py --self-test`)

Existing self-test covers `validate_hypothesis()`. Extend to also assert:

1. Every consumer field referenced in this spec exists in the schema returned by a synthetic valid PH.
2. The `disqualify` and `anti_icp_risk` enforcement paths are exercised on synthetic PH inputs and the test verifies the generator's downstream-emit flags propagate correctly.
3. Schema version compatibility: a v0.9 PH (synthetic) is detected and either auto-migrated or rejected with a clear error.

## Open questions

1. **Persona-secondary handling.** When primary_persona is CFO but we identify a high-engagement contact who is the CEO, does the composer pull `personas.ceo.pain` or fall back to `account_pain.summary`? Default proposal: composer prefers the engaged contact's persona pain over the primary; primary_persona only governs the *first* outreach when no contact has engaged yet.

2. **Multi-pillar pain in copy.** Do we surface multiple pain pillars in a single message, or stick to one? Default proposal: one pillar per message — the one matching the composer's selected `intent`. Multiple pillars get rotated across follow-ups.

3. **PH for Lead Inbox companies.** Companies that came through Lead Inbox (manual / referral / business card) often lack the firmographic depth to generate a strong PH. Default proposal: PH generation skipped for companies with `Active Contacts < 1` and no enrichment data; operator can manually trigger.

4. **Operator override format.** When an operator manually edits PH in Notion, are they editing the JSON blob directly or via a UI? Default proposal v1: direct JSON edit (advanced operators only). v2: Notion form + JSON sync.

---

**Implementation pointer:** PH generation already exists. The integration work is (a) cache layer, (b) refresh triggers in `daily_sync.py` + `analytics_tracker.py` + `meeting_tracker.py`, (c) consumer wiring in `message_composer.py` (composer reads PH first), (d) hard-veto enforcement in `auto_tasks.py` + `auto_sequence.py` + `escalation_engine.py`. Nothing here requires a schema change to Notion.
