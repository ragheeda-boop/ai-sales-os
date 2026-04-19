# Message Composer Spec v1.0

**Status:** Spec (not yet implemented)
**Target file:** `scripts/automation/message_composer.py`
**Last updated:** 2026-04-19
**Depends on:** `APOLLO_PERSONALIZATION_TOKENS.md`, `PAIN_HYPOTHESIS_INTEGRATION.md`, `data/proof_library.json`

---

## Purpose

Single deterministic engine that turns `(contact, company, channel, intent)` into a complete, send-ready message — body + subject (if email) + language — by assembling fixed templates with the 5 personalization tokens defined in `APOLLO_PERSONALIZATION_TOKENS.md`.

The composer is the **only** module in AI Sales OS allowed to render outbound copy. Channel Router, Auto Sequence, Escalation, and any future engine call into the composer rather than templating their own strings.

## Design principles

1. **Deterministic.** Same input → same output. No randomness, no LLM calls at render time.
2. **Token-bounded.** Templates may reference only the 5 tokens + envelope metadata (first_name, company_name, sender_name). Anything else fails template validation.
3. **Fail-safe — block, don't fake.** If a required token cannot be resolved, the composer returns `RenderResult(status='blocked', reason=...)` instead of emitting half-personalized copy.
4. **Stateless.** Composer holds no state across calls. All inputs are explicit. Persistence happens in the caller.
5. **Bilingual native.** Arabic and English are equal first-class outputs, not translations of each other. Templates are authored as bilingual pairs.
6. **Auditable.** Every render emits a `token_report` showing which source resolved each token (primary / fallback level / fallback type) — written to the composer stats file for QA.

## Public API

```python
def compose(
    contact: dict,                  # Contacts DB page (Notion shape)
    company: dict,                  # Companies DB page
    channel: str,                   # 'email' | 'whatsapp' | 'call_script' | 'linkedin'
    intent: str,                    # 'cold_open' | 'follow_up' | 'meeting_request'
                                    #   | 'reply_to_positive' | 'reply_to_objection'
                                    #   | 'reactivation' | 'channel_router_track_a'
                                    #   | 'channel_router_track_b' | 'channel_router_track_c'
                                    #   | 'channel_router_track_d'
                                    #   | 'escalation_h1' | 'escalation_h2' | 'escalation_h3'
    pain_hypothesis: dict | None,   # parsed JSON from Companies DB → MUHIDE Pain Hypothesis
    proof_library: dict,            # loaded from data/proof_library.json (cached at module load)
    *,
    language_override: str | None = None,    # 'ar' | 'en' | None (auto-detect)
    template_variant: str | None = None,     # for A/B testing — None picks default
) -> RenderResult: ...

@dataclass
class RenderResult:
    status: str                # 'rendered' | 'blocked' | 'fallback_rendered'
    body: str | None           # full message body (None if blocked)
    subject: str | None        # email subject only (None for non-email channels)
    language: str              # 'ar' | 'en'
    token_report: dict         # {token_name: {value, source, fallback_level}}
    template_id: str           # which template was used (for stats + A/B)
    blocked_reason: str | None # set only when status=='blocked'
    warnings: list[str]        # non-blocking issues (impact_missing, proof_missing, etc.)


def resolve_tokens(
    contact: dict,
    company: dict,
    pain_hypothesis: dict | None,
    proof_library: dict,
    intent: str,
    channel: str,
    language: str,
) -> tuple[dict, dict]:
    """Returns ({token_name: value_or_None}, {token_name: source_metadata})."""


def resolve_language(contact: dict, company: dict) -> str:
    """Returns 'ar' or 'en' per APOLLO_PERSONALIZATION_TOKENS.md routing rules."""


def validate_template(template_text: str) -> tuple[bool, list[str]]:
    """Returns (is_valid, errors). Validates token whitelist + structural rules."""
```

## Internal architecture

```
compose(contact, company, channel, intent, ...)
   ├── 1. resolve_language(contact, company) → lang
   ├── 2. resolve_tokens(contact, company, pain_hypothesis, proof_library, intent, channel, lang)
   │      ├── _resolve_trigger(...)   → primary → fallback chain
   │      ├── _resolve_pain(...)      → primary → fallback chain
   │      ├── _resolve_impact(...)    → primary → fallback chain  (optional)
   │      ├── _resolve_proof(...)     → primary → fallback chain  (optional)
   │      └── _resolve_cta(...)       → CPS+stage+channel → fallback
   ├── 3. _check_required_tokens(tokens) → if missing, return RenderResult(blocked)
   ├── 4. _select_template(intent, channel, lang, has_proof, template_variant) → template_id, raw_template
   ├── 5. _validate_template(raw_template) → block if invalid (defensive)
   ├── 6. _render(raw_template, tokens, envelope_metadata) → body
   ├── 7. _render_subject(intent, channel, lang, tokens) → subject  (email only)
   ├── 8. _post_render_checks(body, subject) → length, banned phrases, language consistency
   └── 9. emit token_report + warnings + return RenderResult
```

## Template registry

Templates live in `scripts/automation/composer_templates/` as YAML files, NOT inline Python strings. One file per `(intent, channel)` pair, holding both `ar` and `en` variants and 1+ template variants for A/B.

```yaml
# scripts/automation/composer_templates/cold_open__email.yaml
intent: cold_open
channel: email
variants:
  - id: cold_open__email__v1_with_proof
    requires_tokens: [trigger, pain, proof, cta]
    en:
      subject: "{{first_name}}, on the {{trigger_short}}"
      body: |
        {{first_name}},

        {{trigger}}

        {{pain}} {{impact}}

        {{proof}}

        {{cta}}

        — {{sender_name}}
    ar:
      subject: "{{first_name}}، بخصوص {{trigger_short}}"
      body: |
        {{first_name}}،

        {{trigger}}

        {{pain}} {{impact}}

        {{proof}}

        {{cta}}

        — {{sender_name}}
  - id: cold_open__email__v2_no_proof
    requires_tokens: [trigger, pain, cta]
    en:
      subject: "{{first_name}}, the {{trigger_short}} question"
      body: |
        {{first_name}},

        {{trigger}}

        {{pain}}

        {{cta}}

        — {{sender_name}}
    ar: { ... }
```

Template selection (`_select_template`):

1. Filter variants by `requires_tokens ⊆ resolved_tokens`.
2. If `template_variant` argument passed and matches an eligible variant, use it.
3. Otherwise pick highest-numbered version (`v2` over `v1`) that still satisfies requirements.
4. If no eligible variant exists for the intent+channel, return `RenderResult(status='blocked', reason='no_eligible_template')`.

`{{trigger_short}}` is a derived envelope variable — first 6 words of `{{trigger}}` lowercased and de-punctuated. Used for subject lines so we don't paste the full sentence into a subject.

## Channel-specific render rules

| Channel | Subject? | Length cap (body) | Sign-off | Notes |
|---|---|---|---|---|
| `email` | yes (≤ 60 chars EN, ≤ 50 chars AR) | 800 chars | `— {{sender_name}}` | Plaintext only at v1; HTML rendering deferred |
| `whatsapp` | no | 400 chars | none | Single block, no double newlines >1; deep-link from Channel Router |
| `call_script` | no (header instead) | 1200 chars | none | Format: bullet objection-handling block, not prose |
| `linkedin` | no | 300 chars | `— {{sender_name}}` | Char-counted before send (LinkedIn 300 limit) |

Length caps are enforced in `_post_render_checks`. Over-cap → `RenderResult(status='blocked', reason='length_exceeded:<channel>')`.

## Banned phrases (post-render check)

Hard-fail any rendered body containing (case-insensitive, both languages):

- "let me know if interested" / "أعلمني إذا كنت مهتماً"
- "circle back" / "نعود إليك"
- "touch base"
- "synergy" / "تآزر"
- "leverage our solution"
- "we help companies" / "نحن نساعد الشركات"
- "would love to" / "سأكون سعيداً"
- Any first-person superlative claim ("we are the best", "leading", "world-class") — regex check
- Any company/founder name not in `ALLOWED_BRAND_NAMES = {"MUHIDE", "Ratl"}`

Banned phrase hit → `RenderResult(status='blocked', reason='banned_phrase:<phrase>')`. The intent here is to catch template authors and Pain Hypothesis outputs that drift; a hit means the template or the Pain Hypothesis needs editing, not the contact.

## CTA derivation rules (`_resolve_cta`)

Deterministic table. No LLM. Reads `Company → CPS Priority Tier`, `Contact → Stage`, `channel`, `intent`, `language`.

```python
CTA_RULES = [
    # (priority_tier, stage, channel, intent, lang) → cta_text
    # Primary table — exact match wins
    ("P1", "Prospect",     "email",    "cold_open",         "en", "Worth 15 minutes Tuesday or Wednesday at 10 AM KSA?"),
    ("P1", "Prospect",     "email",    "cold_open",         "ar", "هل يناسبك لقاء 15 دقيقة الثلاثاء أو الأربعاء القادم الساعة 10 صباحاً بتوقيت الرياض؟"),
    ("P1", "Prospect",     "whatsapp", "channel_router_track_b", "en", "Reply 'yes' and I'll send a 15-min slot tomorrow."),
    # ... full table to be authored by Ragheed during composer build
    # Fallback rules — partial match
    ("P2", "*",            "email",    "cold_open",         "en", "Want me to send the 2-page control-framework brief?"),
    ("P3", "*",            "*",        "*",                 "*",  None),  # P3 → no CTA → block
    # Channel-specific overrides win over priority-based defaults
]
```

Resolution order: most-specific match (all 5 dimensions match) → progressively wildcarded → final fallback.

## Token resolver internals

Each `_resolve_*` function returns `(value: str | None, source_metadata: dict)`. Source metadata shape:

```python
{
    "source": "pain_hypothesis_persona" | "pain_hypothesis_account" | "proof_library_exact"
              | "proof_library_industry_only" | "industry_macro" | "tier_default" | None,
    "fallback_level": 0,  # 0 = primary, 1+ = nth fallback
    "raw_field_path": "company.MUHIDE Pain Hypothesis.personas.cfo.pain",
}
```

This metadata flows into `token_report` so QA can see exactly why a particular line of copy showed up in a particular send.

## Stats file

`scripts/automation/last_composer_stats.json` (overwritten per run):

```json
{
  "schema_version": "1.0",
  "generated_at": "2026-04-19T12:00:00Z",
  "totals": {
    "compose_calls": 0,
    "rendered": 0,
    "blocked": 0,
    "fallback_rendered": 0
  },
  "blocked_reasons": {
    "missing_pain_hypothesis": 0,
    "missing_trigger": 0,
    "no_eligible_template": 0,
    "length_exceeded:email": 0,
    "banned_phrase": 0
  },
  "warnings": {
    "impact_missing": 0,
    "proof_missing": 0,
    "language_fallback_to_en": 0
  },
  "token_source_distribution": {
    "trigger":  {"intent_signal": 0, "headcount_growth": 0, "industry_macro": 0},
    "pain":     {"persona_specific": 0, "account_summary": 0, "pillar_default": 0},
    "proof":    {"exact_match": 0, "industry_only": 0, "role_only": 0, "missing": 0},
    "cta":      {"tier_specific": 0, "stage_specific": 0, "channel_specific": 0}
  },
  "by_channel": {"email": 0, "whatsapp": 0, "call_script": 0, "linkedin": 0},
  "by_language": {"ar": 0, "en": 0},
  "by_intent": {}
}
```

`health_check.py` should be extended (separate change) with `check_composer_health()` reading this file:

- ALERT if `blocked / compose_calls > 0.20`.
- ALERT if `proof_missing > 0.50` of compose_calls (Proof Library is under-seeded for live segments).
- WARN if `language_fallback_to_en > 0.10` (Arabic templates incomplete).

## Self-tests (`--self-test`)

`message_composer.py --self-test` runs without Notion/Apollo:

1. Loads template registry, validates every YAML against the token whitelist.
2. Loads `proof_library.json`, validates schema.
3. For each `(intent, channel, language)` triple in the test matrix, builds a synthetic `(contact, company, pain_hypothesis)` and asserts `compose()` returns `status='rendered'` (or the expected blocked reason for negative cases).
4. Asserts CTA rules table is total over `(P1|P2|P3) × all_channels × all_intents` — no resolution path returns `None` unexpectedly.
5. Asserts every banned phrase test triggers a block.
6. Asserts every required token resolver has at least one fallback path that doesn't depend on Pain Hypothesis (so we can degrade gracefully if PH generation is broken for a segment).

Self-test must be CI-ready: no network, fixed RNG seed (none used, but stated for clarity), exits 0 on pass, 1 on fail.

## Wiring into existing engines

| Engine | Current state | Change after composer ships |
|---|---|---|
| `auto_sequence.py` | Enrols contact into a stock Apollo sequence; copy lives in Apollo UI | Phase 1: no change. Phase 2: composer renders email body and `update_sequence_step` API writes per-contact override. Phase 2 deferred until composer is battle-tested. |
| `channel_router.py` Mode A (tasks) | Bilingual templates inline in `CR_MESSAGE_TEMPLATES` dict | Replace inline templates with `compose(intent='channel_router_track_a', ...)` call. Template content moves to composer YAML. |
| `channel_router.py` Mode B (queue export) | WhatsApp deep-link text inline | Same — replace with composer call before queue write. |
| `escalation_engine.py` | Routes intent → action; does NOT yet write copy | Composer plugs in directly — escalation calls `compose(intent='escalation_h1' \| 'h2' \| 'h3', ...)` then enqueues. |
| Apollo Sequences (existing) | Apollo-native vars `{{first_name}}`, `{{company}}` | Stays as-is until Phase 2. Composer-rendered overrides ship per-contact via Apollo API. |

## Build order

1. Build `data/proof_library.json` seed (Task #8) — composer cannot render without at least one proof per active `(industry, role)`.
2. Stub composer with hardcoded English-only `cold_open + email` template, real token resolution, real validation, real stats. Ship `--self-test` first.
3. Fill `composer_templates/` YAML registry — start with the 4 highest-volume `(intent, channel)` pairs.
4. Wire Channel Router Mode A into composer (smallest blast radius, easiest to A/B against the inline templates).
5. Wire Escalation H1/H2/H3 into composer.
6. Fill Arabic templates for the 4 priority pairs.
7. Author full CTA rules table.
8. Phase 2: per-contact Apollo Sequence overrides.

## Out of scope for v1.0

- HTML email rendering.
- Per-contact subject line A/B testing.
- LLM-assisted template authoring (templates are hand-written).
- Reading historical opens/replies to weight template variants.
- Translation of new templates (we author bilingual pairs by hand; no machine translation).

These are explicitly deferred so v1.0 ships small and verifiable.
