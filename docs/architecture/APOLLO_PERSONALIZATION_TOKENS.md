# Apollo Personalization Tokens — Foundation Spec v1.0

**Status:** Spec (not yet implemented)
**Owner:** Message Composer (future `scripts/automation/message_composer.py`)
**Last updated:** 2026-04-19
**Related:** Decision #40 (Apollo Net-New Prospecting), Decision #42 (Revenue Memory), `muhide_pain_hypothesis.py`

---

## Purpose

Define the **5 and only 5** variables that personalize every outbound message AI Sales OS generates — across Apollo Sequences, Channel Router tasks, Escalation responses, and future message_composer output. A fixed token set turns message writing into deterministic assembly: Composer pulls tokens → renders template → emits copy. No free-form LLM invention in the critical path.

Not a templating engine spec — a **field contract**. If a sequence or channel uses more than these 5 tokens, it is off-spec.

## Design constraints

1. **Every token must be derivable from an existing Notion field or an explicitly-seeded data file.** No token may require live LLM invention at send time.
2. **Every token must have a fallback chain.** If primary source is null, a degraded but valid value must exist.
3. **Every token must have a validation rule.** A missing or off-spec token blocks the message — we do not send half-personalized copy.
4. **Language-routed.** Every token resolves to both Arabic and English. Routing key: contact country + title hints + explicit Language field if present.
5. **Anonymizable.** Any token that could leak another customer's identity must be generic enough to publish.

## The 5 tokens

### Token 1 — `{{trigger}}`

The concrete, observable event at the account that justifies reaching out now.

| Attribute | Value |
|---|---|
| **Meaning** | The "why now" — a fact about their business that is recent, external, and verifiable. |
| **Primary source** | `Companies DB → Apollo Intent / Headcount Growth 12M / Job Change Event / AI Sales Actions.Signal / MUHIDE Pain Hypothesis.why_now` |
| **Format** | Single sentence, ≤ 140 chars, no first-person. Describes the event, not our opinion of it. |
| **Fallback chain** | Intent signal → Headcount Growth ≥ 10% → Active job posting in target role → Industry-level macro trigger (e.g. "new KSA audit regulation Q1 2026") → Persona-level trigger from Pain Hypothesis |
| **Language** | Must resolve bilingually. Composer picks side by routing key. |
| **Validation** | Non-empty; contains a temporal anchor (date / quarter / "recently" / "this year"); does not name a competitor. |
| **Example (EN)** | "Your headcount in finance ops grew 18% over the last 12 months." |
| **Example (AR)** | "فريق العمليات المالية لديك نما 18٪ خلال آخر 12 شهراً." |
| **Fallback example** | "Saudi auditors tightened real-time trade-reporting requirements in Q1 2026." |

### Token 2 — `{{pain}}`

The specific operational pain this trigger exposes **at this persona's desk**.

| Attribute | Value |
|---|---|
| **Meaning** | The hurt the trigger creates for the persona we're writing to — NOT generic industry pain. |
| **Primary source** | `Companies DB → MUHIDE Pain Hypothesis.personas[{role}].pain` |
| **Format** | One sentence, 15–25 words, first-person-plural acceptable ("teams like yours"), present tense. |
| **Fallback chain** | Persona-specific pain from Pain Hypothesis → `account_pain.summary` (account-level) → Pillar-level pain from `pain_pillars[0]` → role-generic MUHIDE angle default for that role |
| **Language** | Bilingual pair required from Pain Hypothesis at generation time. |
| **Validation** | Present tense; mentions a task or outcome; does not name our product. Pain must reference the persona's domain (CFO → cash/control/reporting; Legal → enforceability/exposure; Sales → cycle/forecast; CEO → scale/risk). |
| **Example (EN, CFO)** | "Teams like yours still reconcile trade and payment data in spreadsheets, so month-end close slips four to six days." |
| **Example (AR, CFO)** | "الفرق المماثلة لفريقك ما زالت تطابق بيانات التجارة والدفع يدوياً، فيؤخر ذلك إقفال الشهر أربعة إلى ستة أيام." |

### Token 3 — `{{impact}}`

The **quantified** consequence of not fixing the pain.

| Attribute | Value |
|---|---|
| **Meaning** | Converts `{{pain}}` into a number the persona actually cares about — SAR, days, headcount hours, penalty exposure, cycle days, lost deals. |
| **Primary source** | `data/proof_library.json → impact_anchors[persona][industry]` (seeded manually; anonymized) |
| **Format** | Contains one number + one unit. Range acceptable ("SAR 2–4M annually"). No fake precision — round to significant figure. |
| **Fallback chain** | Industry-specific anchor → persona-generic anchor ("roughly 40 finance-team hours per month lost to reconciliation") → Pain Hypothesis `account_pain.summary` if it contains a number → token omitted (see validation — impact is optional but preferred) |
| **Language** | Numbers render identically; unit string routes by language ("ساعة" / "hour"). |
| **Validation** | Optional token — message is still sendable without it, but composer logs `impact_missing` stat. If present, must contain a number. |
| **Example (EN)** | "That slippage costs a KSA mid-market finance team around SAR 1.5–3M a year in working-capital drag." |
| **Example (AR)** | "هذا التأخر يكلّف فرق المالية في الشركات السعودية متوسطة الحجم تقريباً 1.5 إلى 3 مليون ريال سنوياً من ضغط رأس المال العامل." |

### Token 4 — `{{proof}}`

Anonymized social proof: a peer outcome with a metric.

| Attribute | Value |
|---|---|
| **Meaning** | One line showing someone structurally similar achieved a concrete outcome with us. Replaces "we help companies" — which is ban-listed. |
| **Primary source** | `data/proof_library.json → proof_points[]` filtered by `{industry, role, pain_category}` from the recipient's Pain Hypothesis |
| **Format** | "`{industry descriptor} {role}` cut / shortened / recovered `{metric}` from `{before}` to `{after}` in `{timeframe}`." No company names. No "our client" — say "a KSA bank CFO" / "a mid-market retailer". |
| **Fallback chain** | Exact `(industry, role)` match → `(industry, *)` match → `(*, role)` match → generic pain-category proof → token omitted (composer logs `proof_missing`, message downgraded to non-proof template) |
| **Language** | Proof points are stored bilingually in `proof_library.json`. |
| **Validation** | Must NOT contain a named company, brand, or founder. Must contain a metric. Must be anonymizable-as-published. Max one proof per message. |
| **Example (EN)** | "A KSA Tier-1 bank CFO cut month-end close from 11 to 4 days after moving reconciliation off spreadsheets." |
| **Example (AR)** | "مدير مالي في بنك سعودي من الفئة الأولى قلّص إقفال نهاية الشهر من 11 يوماً إلى 4 بعد نقل المطابقات من الإكسل." |

### Token 5 — `{{cta}}`

The lowest-friction action we are asking for, calibrated to the stage.

| Attribute | Value |
|---|---|
| **Meaning** | The single, specific next step. No menu of options. Never "let me know if interested" — always a defined micro-commitment. |
| **Primary source** | Derived from `Companies DB → CPS Priority Tier` + `Contacts DB → Stage` + escalation context |
| **Format** | Imperative or interrogative, ≤ 20 words, names the duration / format / channel. |
| **Fallback chain** | Tier-specific CTA (P1 → 15-min call; P2 → share one-pager; P3 → opt-in to quarterly letter) → stage-adjusted CTA (Meeting Booked stage → agenda confirm; Engaged → reference call) → channel-adjusted (WhatsApp → "reply 'yes' for the one-pager"; Call → "worth a 10-min call Tuesday?") |
| **Language** | Bilingual. Arabic CTAs use the polite imperative form, not the plain one. |
| **Validation** | Must name either a time window, a deliverable, or a yes/no ask. Banned phrases: "let me know", "if interested", "whenever works", "circle back", "touch base". |
| **Example (EN, P1 cold)** | "Worth 15 minutes next Tuesday or Wednesday at 10 AM KSA?" |
| **Example (AR, P1 cold)** | "هل يناسبك لقاء 15 دقيقة الثلاثاء أو الأربعاء القادم الساعة 10 صباحاً بتوقيت الرياض؟" |
| **Example (P2 warm)** | "Want me to send the 2-page control-framework brief?" |

---

## Resolution order (every message)

Composer calls `resolve_tokens(contact, company, pain_hypothesis, proof_library, language)` which returns a `{token_name: str | None}` dict plus a `token_report` dict tracking source + fallback_level per token. The resolution order is fixed:

1. `{{trigger}}` — required. Block send if none of primary or fallback chain resolves.
2. `{{pain}}` — required. Block send if Pain Hypothesis is absent or invalid for this company.
3. `{{impact}}` — optional. Log `impact_missing` if absent; do not block.
4. `{{proof}}` — optional but preferred. If absent, composer selects a non-proof template variant.
5. `{{cta}}` — required. Block send if none resolves (should never happen given the fallback chain).

Block conditions emit `send_blocked_reason` into the composer stats; the contact is kept for the next cycle, not silently dropped.

## Language routing

Single routing function: `resolve_language(contact) → 'ar' | 'en'`. Priority:

1. Explicit `Contacts DB → Language` field if populated (`ar` / `en`).
2. Country = Saudi Arabia AND title written in Arabic script (regex test).
3. Country = Saudi Arabia AND no Latin-heavy company name → Arabic.
4. Default → English.

All 5 tokens resolve in the chosen language from the same source record. We never ship a mixed-language message.

## What is explicitly NOT a token

These are deliberately excluded. Any PR that adds them is off-spec.

- `{{first_name}}` — always required, always from Contacts DB → Name; treat as envelope metadata, not a content token.
- `{{company_name}}` — same; envelope metadata.
- `{{sender_name}}` — envelope metadata.
- `{{industry}}`, `{{role}}`, `{{title}}` — these feed token resolution but are NOT directly substituted into copy. If copy reads "as a CFO in banking, …" the template encoded that phrasing; `{{role}}` is not a token.
- Any free-form LLM field — composer never calls an LLM at render time. LLM use is confined to Pain Hypothesis generation (offline, cached) and Proof Library authoring (manual + optional LLM assist, reviewed).

## Data sources summary

| Token | Primary source | Seeded by | Refresh cadence |
|---|---|---|---|
| `{{trigger}}` | Companies DB (live Notion) | daily_sync.py | Daily |
| `{{pain}}` | Companies DB → `MUHIDE Pain Hypothesis` (JSON blob in rich_text) | muhide_pain_hypothesis.py | 30-day cache, LLM-generated |
| `{{impact}}` | `data/proof_library.json → impact_anchors` | Manual (Ragheed) + Revenue Memory (Decision #42) | Quarterly review |
| `{{proof}}` | `data/proof_library.json → proof_points` | Manual (Ragheed) + Revenue Memory | Added on each closed-won deal |
| `{{cta}}` | Derived at composer runtime from CPS + Stage + channel | message_composer.py (deterministic rules) | Stateless — no persistence |

## Validation — programmatic

The composer test suite (to be added in `scripts/automation/test_message_composer.py`) must assert:

1. Every live template referenced in `SEQUENCE_MAP` or Channel Router templates uses ONLY tokens from the 5-token set. Unknown tokens fail the test.
2. For each `(industry, role)` pair in the active ICP matrix, a dry-run resolve against a representative Pain Hypothesis produces non-null for `{{trigger}}`, `{{pain}}`, `{{cta}}` at minimum.
3. Proof Library has at least one `proof_point` per active `(industry, role)` pair. If not, CI warns (does not fail).
4. No template embeds a company name, founder name, or brand name that is not the sender's own.

## Backwards compatibility

Current Apollo Sequences in `SEQUENCE_MAP` (`auto_sequence.py` line 120) use Apollo-native variables (`{{first_name}}`, `{{company}}`). Those remain unchanged until the message_composer cutover. Token layer is additive — old sequences keep working; new composer-generated copy uses the 5-token contract.

## Open questions (to resolve before composer build)

1. **Trigger staleness window.** Do we re-send when `{{trigger}}` turns stale (e.g., headcount data older than 90 days)? Default proposal: yes, composer re-resolves at each send and uses the newest trigger from the fallback chain.
2. **Multi-language accounts.** If a company has contacts in both Arabic and English, do we co-enrol them in the same sequence? Default proposal: no — route at the contact level, not the company level.
3. **Proof point rotation.** If a segment has 5 proof points, do we round-robin per contact or pick the best-matched? Default proposal: best-match first, round-robin as tiebreaker, never repeat within 30 days to the same contact.

---

**Implementation pointer:** the `message_composer.py` spec (separate doc) consumes this token contract. Changes to the token set must land here first and propagate to composer + templates second.
