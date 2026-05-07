# Contact Intelligence System — Senior Architect Audit & Redesign
**Author role**: CRM architect + data engineer + AI sales systems designer
**Scope**: full system-level review of the Saudi contact base powering AI Sales OS
**Date**: 2026-04-23
**Corpus audited**: `google_contacts_master_compact.csv` (3,339 rows)

---

## 1. Executive Summary

The base is cleaner than it looks and less ready than it looks, at the same time.

**What's actually working** — phone normalization is airtight (100% `+9665XXXXXXXX`, zero duplicate phones, only 2 suspicious repeat-digit numbers). Firmographic coverage is strong: 97% Organization Name, 96% Organization Title, 93% CR Number, 91% Region/City. Label compaction dropped per-contact labels from 15.7 → 9.3 with a clean 2–4 char prefix convention.

**What's broken structurally** — this is **not a person-level CRM**. It is a *company registry masquerading as a contact book*. 96% of rows have no Last Name. 90% have company-name tokens in the First Name slot. Only 2.7% carry a Role, 2.7% a Seniority. The "contact" on the other end of each phone is almost entirely unknown. Everything downstream of outreach (personalization, scoring, BANT, account mapping) is currently impossible for most of the book.

**What will bite you at 10K+** — (a) no entity-vs-person distinction, so AI Sales OS will keep treating companies as people; (b) `PRI` has 715 rows with two conflicting priorities (label-layer bug from the merge); (c) 23–28% of rows are missing at least one of REG/SUB/CH layers; (d) `CITY` has 170 unique values with mixed Arabic/English — filter sidebar is already cluttered and doubles every time a new registry imports.

**Verdict** — the foundation is strong enough to skip a rebuild. Ship a Phase 1 hygiene pass this week (fix the `PRI` conflicts, backfill missing layers, introduce a Kind layer), then build the person-enrichment loop in Phase 2. The book reaches sales-machine status only when Apollo-enrichment + WhatsApp queue execution are both wired in.

---

## 2. System Audit Findings

### 2.1 Data Quality — Phone & Dedup

| Check | Result | Verdict |
|---|---|---|
| Phone format (`+9665XXXXXXXX`) | 3,339 / 3,339 | ✅ Perfect |
| Duplicate phones | 0 | ✅ Phone-key dedup is working |
| Suspicious phone patterns (≤2 distinct digits in mobile) | 2 rows | ✅ Negligible |
| Rejections across all 3 imports | 35 total | ✅ ~1.4% rejection — within normal |

**Comment.** Phone as primary key is the right architectural call and has held up. Do not replace it. What it does *not* guarantee is that each phone maps to a distinct human — see Section 6.

### 2.2 Field Completeness

| Field | Coverage | Sales-impact grade |
|---|---|---|
| Organization Name | 97.2% | A |
| Organization Title (role at company) | 96.4% | **F — see note** |
| CR Number (CF1) | 93.6% | A (trust/traceability) |
| Region | 91.4% | B |
| City | 91.7% | B |
| Website | 75.4% | B |
| Email | **75.4%** | B+ (better than expected) |
| Last Name | 3.9% | **F — critical** |
| Role label (`Role:*`) | 2.7% | F |
| Seniority label | 2.7% | F |

**The "Organization Title" coverage is a trap.** That field is populated because the import pipeline put "Contractor" / "Engineering Office" / "Developer" into it — i.e. the *entity type*, not the *person's job title*. The actual "what does this human do" coverage is 2.7%. That's the one that matters for sequencing.

**The Email finding is the surprise positive.** 2,518 emails across 3,339 rows is usable for a secondary-channel sequence. Most originated from the developer registry + EO. Combined with WhatsApp-first, this enables a 2-channel cadence (WA primary, email as fallback / follow-up).

### 2.3 Person vs Entity Ambiguity — the elephant

| Signal | Count | % |
|---|---|---|
| Name contains company suffix (مؤسسة / شركة / مكتب / مقاولات / LLC / Co / Ltd) | 2,992 | 89.6% |
| Missing Last Name | 3,210 | 96.1% |
| Has Role tag | 91 | 2.7% |

The book is 90%+ "company-as-contact." This is not wrong for a Muqawil/EO/developer import — those registries *are* company lists — but it has to be acknowledged in the data model, because every script downstream (scoring, sequencing, BANT) assumes a person.

### 2.4 Label System — coverage gaps & bugs

| Layer | Unique vals | Rows missing | Rows with **multiple** values | Status |
|---|---|---|---|---|
| `IND` (Industry) | 10 | 150 (4.5%) | 13 | ⚠ Minor |
| `SUB` (Sub-industry) | 3 | 215 (6.4%) | 10 | ⚠ Minor |
| `REG` (Region) | 5 | 288 (8.6%) | 17 | ⚠ Minor |
| `CITY` | **170** | 277 (8.3%) | 33 | 🔴 Cardinality + Arabic/English mix |
| `PRI` (Priority) | 3 | 0 | **715 (21.4%)** | 🔴 **Bug — conflicting priorities** |
| `CH` (Channel) | 1 | 923 (27.6%) | 0 | ⚠ Incomplete |
| `SRC` (Source) | 3 | 215 (6.4%) | 10 | ⚠ Pre-existing orphans |
| `TAG` (Smart tags) | 4 | 218 | 546 (expected, multi-tag is fine) | ✅ |
| `SCR` (Script variant) | 3 | 1,636 (49%) | 2 | ⚠ Expected — only Muqawil |

**Critical bug — PRI multi-value.** 715 rows carry two `PRI:*` labels (typically `PRI:Cold` from before a merge + `PRI:Warm` from the merge). When you filter `PRI:Hot` in Google Contacts you'll get contaminated lists. Root cause: the developer + EO merges appended `PRI:Warm` without removing any existing `PRI:*`. Fix: one-shot rewrite enforcing single-value PRI (latest-wins).

### 2.5 What's blocking this from being a real sales engine

Ranked by severity:

1. **No person-level identity.** We have 3,200 companies and 91 named humans. You cannot run a personalized WhatsApp sequence to "Ali" when you have no name and no role. First message has to be generic-to-company tone.
2. **No last-contact / outcome memory at the contact level.** The Google Contacts file is a static snapshot. AI Sales OS has this in Notion, but it's not yet wired back to this base. Running a campaign against this CSV twice will double-contact everyone.
3. **No pipeline stage.** A contact can be `PRI:Hot` *and* have been contacted 6 weeks ago with no reply, and the system doesn't know. Missing layer: `STG:*`.
4. **`CH` is 72% populated and single-value only.** 923 contacts have no channel. The entire developer registry (~708) has no `CH` tag.
5. **No consent / DNC layer.** As you scale to 10K+ and run WhatsApp campaigns, one opt-out complaint to STC/CITC can shut the sender. There is no `CONSENT:*` or `DNC:*` layer today.
6. **City label is 170 unique values with mixed Arabic/English** — `CITY:الرياض` vs `CITY:Riyadh-West`. Filter dropdown is ugly now; at 10K it becomes unusable.
7. **Label hygiene is merge-script dependent.** Every new registry that lands re-pollutes labels unless the merge scripts emit the canonical scheme natively. Currently they do not.
8. **Owner attribution is missing.** 2 rows have `Owner:*`. Outreach can't be round-robined by owner.

### 2.6 Risks at 10K+ scale

- **Label sidebar collapse.** Google Contacts caps comfortable filter-sidebar usability around 100–150 labels. Adding a new industry registry (medical, retail, HoReCa) blows past that.
- **CITY explosion.** 170 → 300+ cities as Northern/Southern registries expand. Mitigation: collapse CITY under REG, keep CITY only for Tier-1 cities.
- **PRI drift.** If you run the monthly re-scoring from Notion and write priority back, you need idempotent rewrite — not append — or you'll accumulate multi-PRI rows.
- **No sync-back protocol.** Currently this is a one-way spreadsheet. To stay live, you need Google Contacts ↔ Notion bidirectional sync (Phase 3).

---

## 3. Label System Redesign — FINAL Version

### 3.1 Design rules (enforced by validator, not by discipline)

1. **Exactly one value per "singleton" layer.** Singleton layers: `KIND`, `PRI`, `STG`, `CH`, `OWN`, `SRC`. Exactly one. Validator rejects multi-value.
2. **Multi-value allowed on:** `IND` (rare — for mixed businesses), `SUB`, `TAG`, `SCR`. Defaults to one.
3. **Canonical values only.** Every layer has a closed-set enum. New value = code change, not a typo.
4. **No multi-level labels.** `A:B:C` is banned. If a concept is hierarchical, split into two layers.
5. **Language per layer.** English values everywhere. CITY is the sole exception during transition (Arabic normalized to English by Phase 2).
6. **Every row carries the 6-layer minimum.** KIND, IND, SRC, REG, PRI, CH. Missing any = quality violation.

### 3.2 The final 12-layer scheme

| Layer | Prefix | Cardinality | Canonical values |
|---|---|---|---|
| **Kind** — person vs entity | `KIND:` | single | `Person` · `Company` · `Shared` |
| **Industry** | `IND:` | single (multi rare) | `Construction` · `Engineering` · `RealEstate` · `Retail` · `Medical` · `Finance` · `Consulting` · `Manufacturing` · `Technology` · `Education` · `Other` |
| **Sub-industry** | `SUB:` | single | `Contractor` · `Engineering-Office` · `Developer` · `Broker` · `Valuer` · `Property-Manager` · `Clinic` · `Hospital` · ... (extensible) |
| **Region** | `REG:` | single | `Central` · `Western` · `Eastern` · `Southern` · `Northern` |
| **City** | `CITY:` | single | Top-20 KSA cities normalized to English only: `Riyadh` · `Jeddah` · `Dammam` · `Khobar` · `Makkah` · `Madinah` · `Taif` · `Abha` · `Tabuk` · `Hail` · `Buraidah` · `Unaizah` · `Jubail` · `Hofuf` · `Jazan` · `Najran` · `Sakaka` · `Arar` · `Khamis-Mushait` · `Al-Ahsa`. Everything else → nothing (REG is enough). |
| **Priority** | `PRI:` | **single — enforced** | `Hot` · `Warm` · `Cold` |
| **Stage** | `STG:` | single | `New` · `Contacted` · `Replied` · `Meeting` · `Opportunity` · `Customer` · `Lost` · `DNC` |
| **Channel** | `CH:` | single | `WA` · `Email` · `Call` · `Mixed` |
| **Script variant** | `SCR:` | single | `HT` · `ST` · `LT` (high/standard/long-tail) |
| **Source** | `SRC:` | single | `Muqawil` · `EO` · `Developers` · `Apollo` · `Manual` · `Referral` · `Event` |
| **Owner** | `OWN:` | single | `Ragheed` · `Ibrahim` · `Soha` |
| **Smart tags** | `TAG:` | multi | `Official` · `Saudi` · `NonSaudi` · `Classified` · `DecisionMaker` · `VerifiedEmail` · `RecentReply` · `DNC` · `DoNotCall` |

### 3.3 What's added vs current

| Added | Why |
|---|---|
| `KIND:` | Tells every downstream script whether to treat this as person or entity. The single most important missing layer. |
| `STG:` | Pipeline progression. Replaces the hack of reading PRI + TAG to infer stage. |
| `OWN:` | Routes to an owner. Enables per-owner queues. |
| `CONSENT:` embedded in `TAG:` (DNC, DoNotCall) | WhatsApp compliance. |

### 3.4 What's dropped vs current

Already dropped in compaction pass — confirmed: `Region:SA`, `Status:New`, `Source:Existing`, `Action:WhatsApp`, `Segment:Industry:*`, `Campaign:*`, `Smart:Muqawil-Pipeline`.

To drop in redesign: long-tail CITY values outside the top-20 list (replace with empty — REG carries the geography signal, CITY is only useful for Tier-1 cities that justify local campaigns).

### 3.5 Target per-contact label budget

```
Minimum (6):   KIND, IND, SRC, REG, PRI, CH
Typical (9):   + SUB, OWN, TAG (× 1-2)
Maximum (12):  + STG, SCR, CITY, additional TAGs
```

Today's average is 9.3. Post-redesign the target is 7–9 with far higher *quality* per label.

---

## 4. Execution Gap Analysis

Where this system stops being data and starts being a sales machine:

### 4.1 Outreach readiness — 3/10

Everything is in place except the execute step. You can segment `PRI:Hot + SUB:Contractor + CH:WA` right now and pull a list. You cannot send to that list — no WhatsApp broadcast tool is wired, no template library, no send-limit governance (5 msgs/min per number is the STC cap before throttling).

**Gap fillers needed:** connect `channel_router.py` Mode B output (CSV queue) to an actual WhatsApp sender (WATI, 360dialog, or Twilio BSP). Build a 3-template library per industry. Enforce send-rate limiter.

### 4.2 Segmentation usability — 7/10

Short labels make filter combos usable. Gap: there's no named "view" concept. Sales has to rebuild the filter each time. Mitigation: a saved-view manifest file (JSON) that Notion/Google Contacts views reference. Nice-to-have, not critical.

### 4.3 Channel routing — 4/10

`CH:WA` exists but 27.6% of rows have no channel. AI Sales OS's `channel_router.py` is Decision #39 but it's manual-run. You need:
- Backfill `CH:*` for all 923 channel-less rows (developer registry is the main culprit).
- Deterministic rule: `SUB:Contractor` + `SUB:Engineering-Office` → `CH:WA`. `SUB:Developer` with Email → `CH:Mixed`. Otherwise `CH:Email` if email present, else `CH:Call`.
- Wire Google Contacts → channel_router CSV export as a weekly job.

### 4.4 Follow-up logic — 1/10

Non-existent at this layer. There is no `last_contacted` column, no `STG`, no reply-detection. Follow-up today means "re-run the same query and hope the list shrinks." At 10K this fails.

**Gap filler:** (a) add `STG:*` to every row on first touch; (b) write a `last_contacted` custom field per row; (c) when AI Sales OS meeting_tracker fires `Replied` in Notion, mirror `STG:Replied` back here via a nightly sync.

### 4.5 Conversion tracking — 0/10

Nothing here at all. No meeting booked flag. No opportunity link. No win/loss. This entire layer lives in Notion's Opportunities DB right now, and there is no back-reference from Google Contacts → Opportunity. If you asked today "how many Muqawil P1-Hot converted to meetings?" you could not answer it from this file.

**Gap filler:** a stable `Opportunity ID` custom field written back from Notion when an Opp is created. Enables closing the revenue-loop on the source CSV.

---

## 5. Upgrade Plan — 3 Phases

Each task lists: **action** · **expected impact** · **effort**.

### PHASE 1 — Immediate (0–7 days) · "Stop the bleeding, enable campaigns"

| # | Action | Expected impact | Effort |
|---|---|---|---|
| 1.1 | Fix `PRI` multi-value bug: rewrite to single-value, latest-source wins | Filter `PRI:Hot` returns clean 211 contacts, not contaminated set | 2 hrs |
| 1.2 | Normalize `CITY` to English for top-20 cities; drop all non-top-20 CITY labels | Filter sidebar drops from 170 → 20 city labels | 3 hrs |
| 1.3 | Introduce `KIND:` layer. Rule: if `name_looks_like_company` OR `Last Name` empty → `KIND:Company`, else `KIND:Person` | Every downstream script can now branch person vs entity | 2 hrs |
| 1.4 | Backfill `CH:` on 923 missing rows (developer registry) using deterministic rule from §4.3 | Channel Router can now process 100% of the book | 1 hr |
| 1.5 | Backfill `STG:New` on all 3,339 rows as initial state | Enables follow-up logic starting tomorrow | 30 min |
| 1.6 | Add `OWN:` assignment by round-robin or by `SUB:` → owner map | Queues become owner-specific | 1 hr |
| 1.7 | Update `merge_developers.py` + `merge_eo_contractors.py` to emit the FINAL scheme | Future imports stay clean | 4 hrs |
| 1.8 | Write `validate_labels.py` — fails if any row has multi-value singleton, missing minimum-6, unknown value | Quality is enforced, not hoped for | 3 hrs |

**End-of-Phase-1 gate**: 0 multi-singleton-value rows · 0 rows missing the 6 minimums · `validate_labels.py` passes in CI.

### PHASE 2 — Short term (2–4 weeks) · "Turn data into a sales machine"

| # | Action | Expected impact | Effort |
|---|---|---|---|
| 2.1 | Apollo enrichment loop: for every `KIND:Company` with Organization Name, run `organizations/enrich` to pull decision-maker names + emails. Create net-new `KIND:Person` rows linked to the entity | **Per-company: +2–4 real humans with role + email. At 3,339 entities → potentially 7K–12K new person contacts.** | 3 days |
| 2.2 | Wire Google Contacts → WhatsApp sender (WATI/360dialog). Use `channel_router.py --mode B` CSV queue as the input | First actual WhatsApp campaign goes out against `PRI:Hot + SUB:Contractor` | 4 days |
| 2.3 | Build template library: 3 templates per `SUB:*` × 2 languages (AR/EN). Stored in a YAML config, referenced by `SCR:*` label | Personalization by sub-industry without hand-writing each send | 2 days |
| 2.4 | Mirror `STG:*` transitions from Notion: when `meeting_tracker.py` fires Replied/Meeting, nightly job updates this CSV | Follow-up logic works. No double-contacts. | 3 days |
| 2.5 | Add `TAG:VerifiedEmail` via an email-validation vendor (ZeroBounce / Hunter verify) on all 2,518 email rows | Email deliverability goes from ~60% (guessed) to 95%+. Protects sender domain | 1 day + vendor cost |
| 2.6 | Consent layer: add `TAG:DNC` / `TAG:DoNotCall` writable via a 1-click Notion button. Nightly reconciliation to Google Contacts | WhatsApp compliance. Mandatory before scale. | 2 days |
| 2.7 | Ingestion gate v2 for new registries: any future import must pass the validator. No exceptions | Stops the label-drift reflex | 1 day |

**End-of-Phase-2 gate**: first 100 WhatsApp sends executed · first reply mirrored to `STG:Replied` · 0 DNC violations · email deliverability ≥ 90% on validated set.

### PHASE 3 — Scale (1–3 months) · "10K+ with auto-governance"

| # | Action | Expected impact | Effort |
|---|---|---|---|
| 3.1 | Bidirectional Google Contacts ↔ Notion sync. Google Contacts People API for read/write | Single source of truth. No CSV re-imports | 2 weeks |
| 3.2 | Nightly reconciliation: dedup + validation + label-drift detection, with exception report | System self-heals. Drift is caught within 24h | 1 week |
| 3.3 | Person-level enrichment loop from Apollo webhooks: new job change / new role → `TAG:JobChange`, `STG` reset | Warm signals captured as they happen | 1 week |
| 3.4 | Learning loop: reply rate by `(SUB, SCR, CH)` tuple feeds a weekly optimizer that reassigns `SCR:` labels | Self-improving messaging mix | 2 weeks |
| 3.5 | Opportunity back-reference: closed-won from Notion writes `TAG:Customer` + `STG:Customer` + Opp ID custom field back to the contact | Revenue loop is closed. Can finally answer "what's the ROI of the Muqawil list?" | 1 week |
| 3.6 | Add two new industry registries (Medical + Retail) to hit 10K+ | Proves the pipeline at 3x scale | depends |

**End-of-Phase-3 gate**: ≥10K contacts · ≥1 closed-won deal traceable end-to-end from registry → Opportunity · 0 schema drift for 30 days.

---

## 6. Intelligence Layer Design — Phone ≠ Person

### 6.1 Problem

Phone-key dedup assumes each phone is a person. In KSA B2B:
- A contractor's mobile is often the **owner/founder** → 1 phone = 1 person (clean).
- An engineering office phone is often the **office reception** → 1 phone = N people.
- A developer sales hotline is often **shared sales line** → 1 phone = a team.
- A CR-registered contact phone can be the **company-of-record number** → 1 phone = the legal entity itself.

Treating all of these as "a person named Contractor Engineering" gives a broken book.

### 6.2 Model

Every row gets **exactly one `KIND:*`** value:

| KIND | Meaning | Detection rule (auto) | Behavior |
|---|---|---|---|
| `KIND:Person` | Real human | Last Name present AND name has no company suffix AND has Role/Seniority OR came from a people-source | Personalized messaging, use first name |
| `KIND:Company` | Legal entity, phone is company number | Name has company suffix OR last name empty OR came from a registry (Muqawil/EO/Developers) | Generic-to-company messaging, ask "who's the right person" |
| `KIND:Shared` | Known shared number (reception/hotline) | Explicit tag OR same phone appears in 2+ distinct company rows OR name contains "Reception"/"Info"/"Sales" OR has generic email (info@, sales@, contact@) | Do **not** auto-send. Operator-triaged only |

### 6.3 Detection logic (runs nightly)

```
for each row:
  if phone shared across ≥2 companies OR email starts with {info, sales, contact, office, hr}@:
    KIND = Shared
  elif name has company suffix OR Last Name empty:
    KIND = Company
  else:
    KIND = Person
```

Current classification of the book under this rule:
- `KIND:Company` — ~2,992 (89.6%)
- `KIND:Person` — ~237 (7.1%)
- `KIND:Shared` — ~110 (est. 3.3%)

### 6.4 Targeting rules

| `KIND` | Auto-campaign eligible? | Message tone | AI Sales OS pipeline routing |
|---|---|---|---|
| Person | Yes | Personalized, first-name | Standard Apollo/Channel Router |
| Company | Yes with generic template | "As a [SUB:*] in [REG:*]…" | Channel Router Mode B queue (operator review before send) |
| Shared | **No** | n/a | Flagged for manual triage. Never batch-send. |

This single distinction prevents 90% of wrong-targeting embarrassment at scale.

---

## 7. KPI Framework

### 7.1 Data quality metrics

| KPI | Formula | Current | Target (3 mo) |
|---|---|---|---|
| Phone validity | % `+9665\d{8}` | 100% | ≥99% |
| Dedup integrity | unique phones / total rows | 100% | 100% (invariant) |
| Firmographic coverage | % with Org Name + Region + IND | ~90% | ≥95% |
| Person identification | % `KIND:Person` with Role + Seniority | 2.7% | ≥40% |
| Email validity | % TAG:VerifiedEmail of rows with email | 0% (not checked) | ≥90% |
| Label hygiene | rows w/ multi-singleton or missing minimum-6 | 715 + ~900 | 0 |
| Schema-drift rate | unknown label values per week | unmeasured | 0 |

### 7.2 Sales-readiness metrics

| KPI | Formula | Current | Target (3 mo) |
|---|---|---|---|
| Actionable book | % with `STG:New` + CH + OWN | ~60% (est) | ≥95% |
| Channel coverage | % with non-empty CH | 72.4% | 100% |
| Owner coverage | % with `OWN:*` | ~0.06% | 100% |
| Coverage per owner | even distribution ±15% | n/a | ±15% |
| DNC rate | % `TAG:DNC` | 0% | <2% (healthy sign) |

### 7.3 Conversion metrics (unmeasurable today — requires Phase 2/3)

| KPI | Formula | Target |
|---|---|---|
| WA reply rate | replies / sends by (SUB, SCR) | ≥10% on SUB:Contractor SCR:HT, ≥3% elsewhere |
| Meeting-book rate | meetings / replies | ≥25% |
| Meeting-show rate | meetings held / booked | ≥70% |
| Opportunity rate | opps created / meetings held | ≥40% |
| Cycle time | days from STG:Contacted → STG:Meeting | ≤14 |
| Source ROI | closed-won deals attributed to SRC / contacts in SRC | ≥0.5% for each registry |

Every one of these requires the Phase 2 STG-mirror and Phase 3 Opp-back-reference to exist.

---

## 8. Automation Architecture

### 8.1 Layer diagram

```
                     ┌──────────────────────────────────────┐
                     │   SOURCES (nightly/weekly ingest)    │
                     │  Muqawil · EO · Developers · Apollo  │
                     │  Manual · Referrals · Events         │
                     └──────────────┬───────────────────────┘
                                    │
                                    ▼
                     ┌──────────────────────────────────────┐
  quality fails →    │   INGESTION GATE (validate_labels)   │ ← canonical enums
  quarantine queue   │   phone format · dedup · schema      │
                     └──────────────┬───────────────────────┘
                                    │
                                    ▼
                     ┌──────────────────────────────────────┐
                     │   MASTER CSV / Google Contacts       │
                     │   (or later: Google Contacts API)    │
                     └──────────────┬───────────────────────┘
                                    │
             ┌──────────────────────┼──────────────────────┐
             ▼                      ▼                      ▼
      ┌───────────────┐     ┌───────────────┐      ┌───────────────┐
      │ ENRICHMENT    │     │ KIND CLASSIFY │      │ CHANNEL ROUTE │
      │ Apollo orgs/  │     │ (nightly)     │      │ CH: → queue   │
      │ people match  │     │               │      │               │
      └──────┬────────┘     └──────┬────────┘      └──────┬────────┘
             │                     │                      │
             └──────────┬──────────┴──────────────────────┘
                        ▼
             ┌──────────────────────────┐
             │   EXECUTION LAYER        │
             │   WhatsApp BSP · Apollo  │
             │   Sequences · Manual CRM │
             └──────────┬───────────────┘
                        │
                        ▼
             ┌──────────────────────────┐
             │   OUTCOME FEEDBACK       │
             │   Notion meeting_tracker │
             │   → mirror STG back      │
             └──────────┬───────────────┘
                        │
                        ▼
             ┌──────────────────────────┐
             │   LEARNING LOOP          │
             │   reply-rate → SCR       │
             │   label-drift alerts     │
             └──────────────────────────┘
```

### 8.2 Jobs — what runs when

| Job | Schedule | What it does |
|---|---|---|
| `ingest_registry.py <src>` | on-demand | Ingests a new source. Runs validator. Writes to master. |
| `validate_labels.py` | on every write + nightly | Enforces schema. Quarantines violators. |
| `kind_classifier.py` | nightly | Classifies Person / Company / Shared. Updates KIND. |
| `enrich_apollo.py` | weekly | Runs orgs/enrich + people_match for every KIND:Company. Adds net-new KIND:Person rows. |
| `channel_router_sync.py` | daily | Re-computes CH: for rows missing it. Exports WhatsApp / email / call queues. |
| `stage_mirror.py` | nightly | Pulls Notion meeting_tracker + outcome_tracker stats. Updates STG:*. |
| `dedup_monitor.py` | nightly | Detects shared-phone patterns. Flags as KIND:Shared. Alerts operator. |
| `dnc_sync.py` | hourly during campaigns | Pulls STOP / unsubscribe signals from WhatsApp BSP. Writes TAG:DNC. |
| `optimizer.py` | weekly | Computes reply rate by (SUB, SCR, CH). Reassigns SCR: labels for next week's sends. |

### 8.3 Single-writer rule

To avoid the label-drift that caused the current PRI bug: **each label layer has exactly one owner script**.

| Layer | Owner script |
|---|---|
| `KIND` | `kind_classifier.py` |
| `IND`, `SUB` | `ingest_registry.py` |
| `REG`, `CITY` | `ingest_registry.py` |
| `PRI` | `ingest_registry.py` on first touch; `optimizer.py` on re-score |
| `STG` | `stage_mirror.py` (from Notion, single source of truth for stage) |
| `CH` | `channel_router_sync.py` |
| `SRC` | `ingest_registry.py` |
| `OWN` | `owner_assignment.py` (round-robin by SUB/REG) |
| `SCR` | `optimizer.py` |
| `TAG` | Multiple writers allowed, each appends its own tag namespace |

If a second script tries to write a layer it doesn't own, `validate_labels.py` blocks it in CI.

### 8.4 Alerts

Send to operator Slack/WhatsApp when any of these trip:

- Ingest validation failure rate >5%
- Schema drift: unknown label value seen
- DNC rate >3% in 24h (compliance / bad-list risk)
- Shared-phone count grows by >10% week-over-week (registry quality issue)
- Any `KIND:Company` phone matching a `KIND:Person` phone (collision)
- Google Contacts ↔ Notion drift (any row with mismatched STG for >24h)

---

## Appendix — First 24-Hour Punch List

If you want a concrete today/tomorrow sequence, not a plan:

1. Run the `PRI` single-value fix script (below, Phase 1.1).
2. Run the `KIND` classifier, backfill the layer (Phase 1.3).
3. Run the `CH:` backfill for the developer registry (Phase 1.4).
4. Run the CITY English-normalization + top-20 cap (Phase 1.2).
5. Commit the updated merge scripts (Phase 1.7) so the next registry import doesn't re-introduce drift.
6. Export `PRI:Hot AND SUB:Contractor AND KIND:Company` → first WhatsApp queue → 120 contacts → send with the 1-template-per-SUB copy you already have as `SCR:HT`.

If step 6 ships a reply within 48 hours, Phase 2 becomes the roadmap. If not, Phase 2 item 2.3 (templates) jumps to the top.

---

*End of audit.*
