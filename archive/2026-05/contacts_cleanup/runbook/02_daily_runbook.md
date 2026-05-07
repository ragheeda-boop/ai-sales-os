# Daily Runbook — Single Operator

**Every Sunday, Monday, Tuesday, Wednesday, Thursday.** Same structure. Same discipline.

---

## 0. Pre-flight (08:45–09:00, before work officially starts)

- [ ] Open Notion Contacts DB + today's Tasks view.
- [ ] Open WhatsApp Business (web).
- [ ] Open email client.
- [ ] Open daily log (template at bottom of this file).
- [ ] Coffee.

---

## 1. Morning Brief (09:00–09:30) — 0 touches

Goal: know exactly what the day looks like before touching anyone.

**Checklist:**
- [ ] Read all WA replies received since yesterday 17:00.
- [ ] Read all email replies received overnight.
- [ ] For each reply: classify into `Positive / Negative / Wrong contact / Auto-reply` — handle immediately if Positive (see §5 Reply Interrupt).
- [ ] Pull today's T1 queue (15 rows). Screenshot or print.
- [ ] Pull today's T2 queue (25 rows).
- [ ] Pull today's T3a queue (5 rows).
- [ ] Pull today's T3b queue (30 rows).
- [ ] Pull today's Follow-up queue (D+3, D+7, D+30 hits from prior days).
- [ ] Verify none of today's queue rows carry `TAG:DNC` or `TAG:BadData` or `STG:Closed`. Drop any that do.

**Queue order (always):** T1 → T2 → Follow-ups → T3b → T3a.
Rationale: do the hardest (highest-value) work when fresh, bulk work at midday, calls last when voice is warm.

---

## 2. T1 Block (09:30–11:00) — 15 touches

**Contacts:** 15 from Tier 1 queue (`SRC:Vendor AND TAG:Verified AND PRI:Hot AND KIND:Person`).
**Channel:** WhatsApp primary. If contact has TAG:Foreign → Email only.
**Templates:** A (WA first touch, AR) · F (Email EN for foreign).
**Style:** personalized. Must reference their `sub` (Contractor/Consultant/etc.) + `city`. No copy-paste sameness.

**Per-contact flow (expect ~6 min each):**
1. Open row. Read: `first_name`, `company`, `sub`, `city`, `job_title`, `country`.
2. Choose template: A if Saudi, F if Foreign.
3. Fill placeholders. Eye-scan for awkwardness.
4. Send.
5. Update Notion: `STG:New → STG:Contacted`. Set `Last Contacted` = today. Add audit note "T1 first touch · template A · {date}".
6. Schedule D+3 follow-up reminder for this contact.

**Stop condition:** 15 done OR clock hits 11:00 — whichever comes first. If clock beats you, log shortfall, move on.

---

## 3. T2 Block (11:00–12:00) — 25 touches

**Contacts:** 25 from Tier 2 queue (`SRC:Vendor AND TAG:Verified AND PRI:Warm`).
**Channel:** WhatsApp.
**Template:** C (AR, routing ask).
**Style:** semi-personal. Placeholders only; no bespoke writing. You have 2.5 min/contact.

**Per-contact flow:**
1. Paste template C with `first_name` + `company` + `sub` filled.
2. Send.
3. Update Notion: `STG:New → STG:Contacted`. `Last Contacted` = today. Note: "T2 first touch · template C".
4. Schedule D+3 reminder.

**Stop condition:** 25 done or 12:00.

---

## 4. Lunch + Dhuhr (12:00–13:00) — 0 touches

Closed loop. Do not send. Do not check replies.

---

## 5. Follow-up Block (13:00–14:00) — 5 touches

**Source of queue:** Notion filter `Due today AND STG:Contacted AND no reply received`. Split by age:
- D+3 from first touch → Template G (soft nudge, same channel).
- D+7 from first touch → Template H (channel switch: WA contacts now emailed; email contacts now WA).
- D+30 stale → Template I (re-engagement).

**Per-contact flow:**
1. Identify day offset (D+3/D+7/D+30).
2. Select template (G/H/I).
3. Send.
4. Update Notion: `Last Contacted` = today. Audit note "Follow-up · template {G|H|I} · D+{n}".
5. If this is the 3rd touch with no reply AND any channel → apply `STG:Closed` (lost, reason=no_reply) + demote `PRI:Warm → PRI:Cold`. Freeze 30 days.

**Reply-interrupt rule (applies all day):**
If a **positive reply** lands mid-block: stop, handle the reply inside 30 min, then return to the queue. Negative/wrong-contact/auto-reply: flag it, handle at day wrap.

---

## 6. T3b Volume Block (14:00–15:30) — 30 touches

**Contacts:** 30 from Tier 3b queue (`NOT SRC:Vendor AND PRI:Warm AND CH:WA`).
**Channel:** WhatsApp.
**Template:** E (short, generic, AR).
**Style:** bulk-speed. ~3 min/contact. No personalization beyond `company` + `sub`.

**Per-contact flow:**
1. Paste E.
2. Send.
3. Notion: `STG:New → STG:Contacted`. Note "T3b template E".
4. Schedule D+7 nudge only (not D+3 — volume tier gets one follow-up, not two).

**Stop condition:** 30 done or 15:30.

---

## 7. T3a + Calls + Reply Handling (15:30–16:30) — 5 touches + clean-up

**Part A — T3a (5 touches):**
- Queue: `NOT SRC:Vendor AND PRI:Hot`.
- Template D (AR, WhatsApp).
- Same flow as T1 but shorter — T3a doesn't have a verified vendor form, so keep it neutral.

**Part B — Call attempts (up to 10 calls):**
- Only from CH:Call subset (200 landlines) AND only Tier 1 rows that hit D+5 with WA read but no reply.
- 45-second pitch. If no answer: log "call attempted, no answer". No voicemail.
- If picked up: cover pitch, ask for email, promise to send. Do not negotiate on call.

**Part C — Reply handling:**
- Process the day's accumulated replies from §5 interrupt queue + morning brief leftovers.
- Each reply → classify + apply the label SOP (see separate cheat sheet).
- Meeting-booking replies: send Template J immediately with a proposed slot.

---

## 8. Day Wrap (16:30–17:00) — 0 touches

- [ ] Update Notion for every row touched today (stages, last contacted, outcomes).
- [ ] Tomorrow's queue: verify T1 (15) + T2 (25) + T3a (5) + T3b (30) + Follow-ups (5) all pulled and clean (no DNC/BadData/Closed).
- [ ] Fill daily log entry (template below).
- [ ] Close all tabs. Laptop shut.

---

## Queue allocation rule (who gets contacted first)

Inside each tier, rank by:

1. `Last Contacted` = empty first (never-touched takes precedence).
2. Among never-touched, rank by `CITY` priority: Riyadh → Jeddah → Dammam/Khobar → Makkah/Madinah → Other.
3. Within same city, rank by `TAG:HighValue` first.
4. Tie-break on alphabetical `company`.

Produces deterministic queues you can regenerate identically each morning.

---

## Reply interrupt — full rules

| Reply type | Inside work hours | After 17:00 / weekend |
|---|---|---|
| Positive (meeting / interest / pricing question) | **Stop current action.** Respond within 30 min. Use Template J if booking. | Respond next work morning, first thing. |
| Negative ("not interested") | Log at end of current block. Apply DNC SOP at day wrap. | Apply DNC at next morning brief. |
| Wrong contact | Log at end of current block. Apply Template K at day wrap. | Apply at next morning brief. |
| Auto-reply (OOO) | Ignore. Don't change stage. | Ignore. |
| Unclear / ambiguous | Ask clarifying question inside 30 min if work hours; otherwise next morning. | Next morning. |

---

## Daily log template (copy into log file at 16:30)

```
Date: 2026-MM-DD
Day: Sun/Mon/Tue/Wed/Thu
Touches planned: 80
Touches sent: ___
  T1: ___ / 15
  T2: ___ / 25
  T3a: ___ / 5
  T3b: ___ / 30
  Follow-ups: ___ / 5
Replies received: ___
  Positive: ___
  Negative: ___
  Wrong-contact: ___
  Auto-reply: ___
Meetings booked today: ___
Stage transitions:
  New→Contacted: ___
  Contacted→Replied: ___
  Replied→Interested: ___
  Interested→Closed (Won): ___
  Interested→Closed (Lost): ___
Blockers / notes:
  -
Tomorrow's queue ready: Y/N
```

---

## When to break the script

- **Hot deal momentum:** if a Tier 1 contact is in active negotiation, skip all other T1 touches for the day and own that deal.
- **Inbox fire:** >10 unhandled positive replies in morning brief → cancel T3b block, clear replies instead.
- **Personal capacity:** if you hit 60 touches by 15:00 and you're fried, stop. Quality beats quantity. Log the shortfall, resume full pace tomorrow.
- **System outage:** WA / Notion down → pivot to email for the duration.

Do not improvise outside these four cases.
