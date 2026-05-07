# AI Sales OS — Execution Engine v1.0

**Source of truth:** `google_contacts_master_phase2_vendor.csv` (5,140 rows)
**Date:** 2026-04-23
**Market:** KSA B2B, WhatsApp-first
**Operating team:** Ragheed (senior) + 1 SDR

---

## System Snapshot (what you actually have)

| Slice | Count | % |
|---|---:|---:|
| Total contacts | 5,140 | 100% |
| **PRI:Hot** | 1,005 | 19.6% |
| **PRI:Warm** | 3,712 | 72.2% |
| **PRI:Cold** | 423 | 8.2% |
| **CH:WA** (WhatsApp primary) | 4,940 | **96.1%** |
| CH:Call (landline only) | 200 | 3.9% |
| KIND:Person | 1,987 | 38.7% |
| KIND:Company | 3,003 | 58.4% |
| KIND:Shared | 150 | 2.9% |
| SRC:Vendor | 1,913 | 37.2% |
| SRC:Muqawil | 1,703 | 33.1% |
| SRC:EO | 717 | 13.9% |
| SRC:Developers | 714 | 13.9% |
| TAG:Verified | 1,913 | 37.2% |
| TAG:HighValue | 676 | 13.1% |
| TAG:Foreign | 148 | 2.9% |

**One fact that shapes everything that follows:** 96.1% of the book is WhatsApp-reachable. Any channel strategy that leads with email ignores the data.

---

## TASK 1 — Priority Engine (4 Tiers)

### Tier 1 — Verified Hot DMs
**Size:** **871 contacts**
**Filter:** `SRC:Vendor AND TAG:Verified AND PRI:Hot AND KIND:Person`
**Why this tier exists:** Every row = a named human being with a decision-maker title at a CR-registered KSA vendor company. They already raised their hand by filling the vendor form. Email + mobile + job title all present.
**Expected behavior:** 18–25% WhatsApp reply rate, 5–8% meeting rate, shortest cycle to first call.
**Execution strategy:** 1-to-1 outreach owned by **Ragheed**. No templates. Personalized opener referencing their SUB (`Contractor`/`Consultant`/`Manufacturer`) + their city. First touch on **WhatsApp**, second touch on **email** 48h later.

### Tier 2 — Verified Vendor Warm
**Size:** **998 contacts** (998 pure T2 + 23 HighValue-Warm folded in → 1,021)
**Filter:** `SRC:Vendor AND TAG:Verified AND PRI:Warm`
**Why:** Vendor-registered, verified CR, but the title is operational (Accountant, Coordinator, Admin). Still a real lead — the company is validated — but the human is not the DM.
**Expected behavior:** 8–12% reply rate, routing is the game: get them to forward you to the DM.
**Execution strategy:** Semi-personalized WhatsApp template, owned by **SDR**. Primary ask is not a meeting — it's "who owns this decision?". On reply, promote to Tier 1 under Ragheed.

### Tier 3a — Non-Vendor Hot (Muqawil / EO / Apollo legacy)
**Size:** **113 contacts**
**Filter:** `NOT SRC:Vendor AND PRI:Hot`
**Why:** Decision-makers sitting in the existing Muqawil / EO / Developer pools — smaller set but already-qualified seniority.
**Execution strategy:** WhatsApp-first, Arabic-first. Owned by **Ragheed**. Short daily batch (~5/day) so it clears in ~3 weeks.

### Tier 3b — Non-Vendor Warm Volume
**Size:** **2,691 contacts**
**Filter:** `NOT SRC:Vendor AND PRI:Warm AND CH:WA`
**Why:** Bulk of the Phase 1 master — contractors, engineering offices, developers. Real companies, real phones, but no declared DM title.
**Execution strategy:** WhatsApp bulk templates, Arabic-first, batched 40/day by **SDR**. Measure reply rate by SRC + by CITY — kill segments that underperform.

### Tier 4 — Cold
**Size:** **423 contacts**
**Filter:** `PRI:Cold`
**Rule:** **Do not outbound.** Monthly bulk re-engagement broadcast only. If no response after 2 rounds → archive.

---

## TASK 2 — Channel Strategy

### WhatsApp (CH:WA) — default primary channel

**Use when:** Contact has `CH:WA` and `TAG:Saudi` (or KSA mobile format). This is 4,940 of 5,140 contacts — always assume WA first unless told otherwise.
**Do not use when:** `TAG:Foreign`, contact explicitly opted out (TAG:DNC), or Friday all day + after 18:00 on any day.
**Message style:** 2–4 short lines. Arabic. No marketing language. No formatting. Open with `السلام عليكم أستاذ {first_name}` and get to the ask within 3 lines. Soft CTA, never "book a demo".
**Hours:** 09:00–12:30 and 14:30–17:00 KSA. Avoid prayer windows.

### Call (CH:Call) — escalation channel

**Use when:** Tier 1 Hot DM hasn't responded after 2 WhatsApp touches (D0 + D3), AND phone is a landline (`+9661…`), OR the mobile is marked CH:Call (200 contacts — typically office lines).
**Do not use when:** Cold intro on Tier 2/3/4, or first-touch channel in any tier.
**Style:** 45-second pitch maximum. One sentence about who you are, one about why you're calling them specifically, one ask.
**Hours:** 10:00–12:00 and 14:00–16:00 only.

### Email (CH:Email) — secondary wrap channel

**Use when:** Tier 1 DMs (paired with WA, 48h apart), all `TAG:Foreign` (primary channel), formal proposals after initial reply.
**Do not use when:** Phase 1 Muqawil/EO contacts — 60%+ have no email or a shared info@ mailbox. Sending there looks spammy and is low-conversion.
**Style:** Arabic or English matching the contact's form input. Subject line <50 chars. Body <120 words. One CTA. No attachments on first send.

**Bottom line:** On a 5,140-contact book, email is a follow-up channel, not a leading channel. WhatsApp is the system.

---

## TASK 3 — Message Framework

Real copy, ready to paste. Every template assumes you have `first_name`, `company`, `sub` (vendor sub-type), `city`, and `sender`.

### A. First contact — Tier 1 (Vendor Hot DM, WhatsApp AR)

```
السلام عليكم أستاذ {first_name}،
شفت اسم {company} ضمن {sub} في {city}. عندنا في MUHIDE
فرصة شغل محددة تناسب شركتكم.
تنفع 10 دقائق هذا الأسبوع؟
— {sender}, MUHIDE
```

### B. First contact — Tier 1 (Vendor Hot DM, Email AR — 48h follow-on)

Subject: `فرصة عمل مشتركة — MUHIDE × {company}`
```
أستاذ {first_name}،
شركة {company} واحدة من الموردين اللي رشحتهم لفرص Q2 في {sub}.
الفرصة باختصار: {one_line_pitch}.
تصلح مكالمة 15 دقيقة يوم الثلاثاء أو الأربعاء؟
شكراً،
{sender} | MUHIDE
{phone} | {email}
```

### C. First contact — Tier 2 (Vendor Verified Warm, WhatsApp AR)

```
السلام عليكم أستاذ {first_name}،
من MUHIDE. نشتغل مع شركات {sub} في السعودية.
من الشخص المختص في {company} للعروض التجارية؟
أرسله لكم بالتفاصيل مباشرة.
```

### D. First contact — Tier 3a (Non-vendor Hot, WhatsApp AR)

```
السلام عليكم أستاذ {first_name}،
من MUHIDE. عندنا برنامج جديد للمقاولين تصنيف {class} في {city}.
أرسل لكم التفاصيل هنا أو تفضل اتصال قصير؟
```

### E. First contact — Tier 3b (Non-vendor Warm volume, WhatsApp AR)

```
السلام عليكم،
من MUHIDE. هل {company} مهتمة بفرص شغل في {sub}؟
أرسل التفاصيل عند اهتمامكم.
```

### F. First contact — Foreign (Email EN)

Subject: `{sub} partnership — MUHIDE KSA`
```
{first_name},
{company} came up in our vendor database for {sub}.
We're sourcing partners for Q2 KSA projects.
15 minutes this week?
— {sender}
MUHIDE | Riyadh
```

### G. Follow-up D+3 (any tier, WA AR)

```
تذكير ودي أستاذ {first_name}،
الموضوع من ناحيتنا لسه مفتوح. 10 دقائق متى ما يناسبك.
```

### H. Follow-up D+7 / channel switch (WA → email, AR)

```
أستاذ {first_name}،
جربت التواصل بدون رد. أرسل لك التفاصيل بالإيميل بعد قليل،
وإذا حاب نغلق الموضوع من جهتنا قل لي فقط.
```

### I. Re-engagement (D+30, WA AR)

```
{first_name}، مر وقت بدون تواصل.
الفرصة لا تزال قائمة — تحب أبعث عرضاً جديداً يناسبكم الآن؟
```

### J. Interested → Meeting booking (WA AR)

```
ممتاز أستاذ {first_name}.
أقترح {day} الساعة {time} — مكالمة 15 دقيقة.
يناسبك أم أقترح وقتاً آخر؟
```

### K. Wrong contact (WA AR)

```
الشكر لك أستاذ {first_name}.
ممكن أحد مختص بـ {topic} في {company}؟ رقمه أو إيميله يكفي.
```

**Rules for all templates:**
- Never open with "hope you're well" / "نأمل أن تكونوا بخير" — KSA B2B sees it as Western filler.
- Never use emoji in first touch. One emoji (🙏 or ✅) acceptable from D+3 onward.
- Never send images or PDFs on first touch.
- If contact has `TAG:Foreign`, switch to template F regardless of tier.

---

## TASK 4 — Follow-up System

Timing grid. Day 0 = first touch.

| Day | Tier 1 | Tier 2 | Tier 3a | Tier 3b |
|---|---|---|---|---|
| D0 | WA (A) | WA (C) | WA (D) | WA (E) |
| D2 | — | — | — | — |
| D3 | WA nudge (G) + Email (B) | WA nudge (G) | WA nudge (G) | — |
| D5 | Call attempt (if WA read, no reply) | — | Call attempt | — |
| D7 | Final WA + email (H) | WA (H) | Final WA (H) | WA nudge (G) |
| D10 | — | Close: cold or archive | — | Close: cold or archive |
| D14 | Close: cold or archive | — | Close: cold or archive | — |
| D30 | Re-engage (I) | Re-engage (I) | Re-engage (I) | — |

### Stop conditions

1. **Reply received (positive):** stop automation. Manual handoff. Move `STG:Contacted → STG:Replied`.
2. **Reply received ("not interested"):** `STG:Closed` (Lost), `TAG:DNC`, freeze 365 days.
3. **3 no-responses across 2 channels:** `PRI:Warm → PRI:Cold`, freeze 30 days.
4. **Bounced email / invalid phone:** `TAG:BadData`, archive, flag for re-enrichment.
5. **Contact replies "not me":** use template K to reroute, keep original row but add `TAG:WrongContact`.

### Escalation rules

| Trigger | Action |
|---|---|
| Tier 1 replies positively | Ragheed takes over immediately. `OWN:Ragheed`. |
| Tier 2 names a DM | New contact row created, tagged Tier 1, SRC:Vendor inherited. |
| Tier 1 no-reply after D7 | Switch seller OR switch angle (from `project_opportunity` → `cost_reduction`). |
| Hot company, 3 unreachable contacts | Company-level alert. Manually source a new DM via LinkedIn/Apollo. |

---

## TASK 5 — Stage Engine

```
STG:New ──▶ STG:Contacted ──▶ STG:Replied ──▶ STG:Interested ──▶ STG:Closed
```

### Transition rules (what moves the label)

| From → To | Trigger | Updater |
|---|---|---|
| New → Contacted | First outbound of any channel sent | auto — writes on send |
| Contacted → Replied | Inbound text reply (WA or email), NOT a read-receipt | manual or WA webhook |
| Replied → Interested | "Meeting Scheduled", "send proposal", pricing question, explicit "نعم مهتم" | manual tag by operator on outcome |
| Interested → Closed (Won) | Contract signed / PO received | manual, adds `TAG:Customer` |
| Interested → Closed (Lost) | Explicit rejection or 30d silence post-proposal | manual, adds `TAG:Lost` |
| Any → Archived | BadData, DNC, or 90d no-activity | auto-job weekly |

### What does NOT move the stage

- WhatsApp delivered/read ticks alone → stays `Contacted`.
- Email open → stays `Contacted`.
- Auto-reply "out of office" → stays `Contacted`.
- "Not me" reply → stays `Contacted`, adds `TAG:WrongContact`.

**Single-writer rule:** only one system/person writes the STG label per row. Operator override always wins over automation.

---

## TASK 6 — Daily Execution Plan

Team: **Ragheed** (senior, personalized) + **1 SDR** (volume, templated).

### Daily capacity — 130 touches / day

| Slot (KSA time) | Owner | Tier | Activity | Touches |
|---|---|---|---|---|
| 09:00–09:30 | Both | — | Morning brief: review overnight replies, today's due tasks, stage transitions | — |
| 09:30–11:00 | Ragheed | T1 | Personal WA (A) + Email (B) to Hot DMs | 20 |
| 11:00–12:00 | SDR | T2 | Template WA (C) to Warm vendors | 30 |
| 12:00–13:00 | — | — | Prayer + lunch | — |
| 13:00–14:00 | SDR | T2/T3b | Follow-up nudges (G, H) by day grid | 25 |
| 14:00–15:30 | SDR | T3b | Volume WA (E) to non-vendor Warm | 40 |
| 15:30–16:30 | Ragheed | T1/T3a | Call attempts (200-line CH:Call subset) + reply handling | 10 calls + 5 touches |
| 16:30–17:00 | Both | — | Notion hygiene: log outcomes, set stages, queue tomorrow | — |

### Weekly target math (5-day week)

- **650 touches / week** (130 × 5)
- Blended reply rate target: **10%** → 65 replies/week
- Reply → meeting rate: **20%** → **13 meetings / week**
- Meeting → deal rate: **15%** → **~2 deals / week**

### Tier-level cycle time

| Tier | Size | Touches/week | Weeks to clear once |
|---|---:|---:|---:|
| T1 (871) | 871 | 100 | ~9 weeks |
| T2 (1,021) | 1,021 | 150 | ~7 weeks |
| T3a (113) | 113 | 25 | ~5 weeks |
| T3b (2,691) | 2,691 | 200 | ~13 weeks |

**First 90-day plan:** clear T1 + T2 end-to-end (both complete inside 9 weeks), keep T3a on Ragheed's side pocket, burn T3b in background.

### Holiday / prayer / Friday rules

- Friday: **no outbound all day.** Scheduled messages blocked.
- Prayer windows (Dhuhr, Asr): 20-minute silence automatic.
- Ramadan: shift window to 21:00–00:30 + 10:00–12:00.

---

## TASK 7 — KPI System

### Daily KPIs (check every 17:00)

| KPI | Target | Red line |
|---|---:|---:|
| Touches sent | ≥ 130 | <100 = escalate |
| Replies received | ≥ 12 | <6 for 3 days = message problem |
| Reply rate | ≥ 10% | <5% = angle is wrong |
| Meetings booked | ≥ 2 | 0 for 3 days = T1 pipeline problem |

### Weekly KPIs

| KPI | Target |
|---|---:|
| T1 touch completion | 100/week |
| T1 reply rate | ≥ 15% |
| New → Contacted conversion | 100% inside 48h of lead entering New |
| Contacted → Replied conversion | ≥ 12% |
| Replied → Interested conversion | ≥ 35% |
| Closed Won deals | ≥ 2 |

### Monthly KPIs

| KPI | Target |
|---|---:|
| Closed Won | 8–10 deals |
| Revenue booked | sales quota (set by Ragheed) |
| ICP calibration | Hot reply rate must be ≥ 2× Warm reply rate — if not, PRI rules are wrong |
| Segment kill list | Any (SRC × CITY) bucket with <3% reply rate over 100+ touches → pause outreach there |

### Label-level performance slices (monthly review)

Cut the funnel by these dimensions and check for outliers:

1. **By SRC:** Vendor vs Muqawil vs EO vs Developers — which source returns the highest reply rate? Double down.
2. **By IND:** Construction vs Consulting vs Manufacturing vs Trading — which industry converts best for MUHIDE?
3. **By CH:** WA reply rate vs Email reply rate on equivalent Tier 2 — is WA really winning as assumed? Verify.
4. **By CITY:** Riyadh vs Jeddah vs Dammam vs Khobar — where do meetings convert? Sellers should prioritize those cities.
5. **By Tier:** Did T1 outperform T2 by ≥2x? If not, TAG:HighValue + DM detection are producing noise.

### Dashboard structure (Notion or HTML)

**Four tiles, in this order:**

1. **Funnel (5 stages):** New → Contacted → Replied → Interested → Closed. Absolute counts + conversion % between each stage. Color-code any <50% of benchmark red.
2. **Daily touch bar:** last 14 days, stacked by tier (T1/T2/T3a/T3b). Goal line at 130.
3. **Channel performance:** WA reply rate / Email reply rate / Call pickup rate — side-by-side, last 30 days.
4. **Segment heatmap:** SRC × CITY matrix, cells colored by reply rate. Lets you see in 2 seconds which pocket is producing.

### Computable from current labels (no new fields needed)

All of the above can be derived from existing labels + Notion Tasks DB (if AI Sales OS is live on this book) or from manual CSV logging. The label schema is **already sufficient for full KPI tracking** — no schema changes required.

---

## What to do Monday morning

1. Load the 5,140-row master into your outreach tool (Notion DB / Apollo / WA Business API).
2. Filter `Tier 1` (871 rows) — assign all to Ragheed's queue.
3. Filter `Tier 2` (998 rows) — assign all to SDR's queue.
4. Ragheed sends 20 Template-A messages between 09:30 and 11:00.
5. SDR sends 30 Template-C messages between 11:00 and 12:00.
6. Log every outcome in Notion using the `STG:` + `TAG:` vocabulary defined above.
7. End of day: check `Touches sent`, `Replies`, `Reply rate`. Write one line in a daily log.
8. Do it again Tuesday. The system compounds.

The design is complete. The data is ready. The only remaining variable is execution discipline.
