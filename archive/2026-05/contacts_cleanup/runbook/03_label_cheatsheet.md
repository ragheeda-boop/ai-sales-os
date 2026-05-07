# Label Update Cheat Sheet — Single Operator

Every action on a contact maps to a **label change** in Notion. No change = no audit trail. Stick to this sheet.

**Shorthand:** Layer prefixes are `PRI:`, `STG:`, `CH:`, `KIND:`, `TAG:`, `SRC:`, `OWN:`, `SCR:`. Single-value layers (PRI, STG, CH, KIND) = exactly one per row — replace, never append. Multi-value (SRC, TAG) = append/remove freely.

---

## 1. Template Mapping Table — Tier × Source × Channel → Template

Use this as the single source of truth when choosing which template to paste.

| Tier | SRC | CH | First Touch | D+3 Nudge | D+7 Channel Switch | D+30 Re-engage | Meeting Booking | Wrong Contact |
|---|---|---|---|---|---|---|---|---|
| **T1** (Hot, Vendor-Verified, Saudi) | SRC:Vendor | CH:WA | **A** (AR, personalized) | **G** (AR soft nudge, WA) | **H** (switch to Email, AR) | **I** (AR re-engagement) | **J** (AR meeting confirm) | **K** (AR wrong-contact) |
| **T1-Foreign** (Hot, Vendor-Verified, TAG:Foreign) | SRC:Vendor | CH:Email | **F** (EN, personalized) | **G-EN** (EN soft nudge) | **H-EN** (switch to WA if phone exists) | **I-EN** (EN re-engagement) | **J-EN** (EN meeting) | **K-EN** (EN wrong-contact) |
| **T2** (Warm, Vendor-Verified) | SRC:Vendor | CH:WA | **C** (AR, semi-personal routing ask) | **G** (AR soft nudge) | **H** (switch to Email) | **I** (AR re-engagement) | **J** | **K** |
| **T3a** (Hot, Non-Vendor) | NOT SRC:Vendor | CH:WA | **D** (AR, neutral, short) | **G** | **H** | **I** | **J** | **K** |
| **T3b** (Warm, Non-Vendor, Volume) | NOT SRC:Vendor | CH:WA | **E** (AR, bulk, minimal personalization) | — *(skipped — volume tier gets only 1 follow-up)* | **H** (D+7 only) | **I** | **J** | **K** |
| **Call subset** (any tier, CH:Call, landline) | — | CH:Call | Verbal pitch (45s) → ask for email → send **B** if secured | — | — | — | **J** after callback | — |
| **Any tier, any SRC** | — | CH:Email fallback | **B** (EN, full intro for email) | — | — | — | — | — |

**Rules:**
- Never send two templates in the same day to the same contact, even across channels.
- Never fall back to a template from a higher tier (e.g., T2 contact does not receive Template A).
- Every send must log an audit note in Notion: `{Tier} · {template letter} · {date}`.

---

## 2. Label Update SOP — By Scenario

Each scenario is a **state transition**. Apply ALL listed changes, in order, in one Notion save.

### 2.1 After first touch (send made, no reply yet)

**Trigger:** you sent a template, confirmation of delivery.

Changes:
- `STG:New` → `STG:Contacted`
- Set `Last Contacted` = today's date.
- Set `First Contacted` = today's date (only if empty; never overwrite).
- Add audit note: `{tier} first touch · template {X} · {date}`.
- Schedule follow-up reminder: D+3 for T1/T2/T3a, D+7 for T3b.

**Do not change:** PRI, CH, SRC, TAG.

---

### 2.2 After no reply at D+3 (first follow-up sent)

**Trigger:** D+3 nudge sent via same channel.

Changes:
- `STG` stays at `STG:Contacted` (no promotion without reply).
- `Last Contacted` = today.
- Audit note: `Follow-up · template G · D+3 · {date}`.
- Schedule next reminder: D+7.

---

### 2.3 After no reply at D+7 (channel switch)

**Trigger:** D+7 nudge sent via opposite channel (WA → Email or Email → WA).

Changes:
- `STG` stays at `STG:Contacted`.
- `Last Contacted` = today.
- Add `TAG:ChannelSwitched` (one-time flag — helps kill segments later).
- Audit note: `Follow-up · template H · D+7 · channel-switched to {WA|Email} · {date}`.
- Schedule next reminder: D+30.

---

### 2.4 After no reply at D+30 (final re-engagement)

**Trigger:** D+30 re-engagement sent.

Changes:
- `STG:Contacted` → `STG:Closed`.
- Add `TAG:LostReason:NoReply`.
- Demote priority: `PRI:Hot` → `PRI:Warm`; `PRI:Warm` → `PRI:Cold`. (PRI:Cold stays.)
- `Last Contacted` = today.
- Audit note: `Closed (lost) · 3-touch no-reply · {date}`.
- Freeze for 30 days — do not re-queue until `Last Contacted + 30 days`.

---

### 2.5 After reply — **positive** (interested, asking questions, wants to meet)

**Trigger:** inbound message indicates interest (any wording signaling intent: "send me more", "what's the price", "can we meet", "sounds interesting", etc.).

Changes:
- `STG:Contacted` → `STG:Replied` → (immediately if clearly interested) `STG:Interested`.
- Add `TAG:Replied` and `TAG:Interested` (both).
- If PRI was Warm → promote to `PRI:Hot`. (Hot stays Hot.)
- Set `Last Contacted` = today.
- Set `First Reply Date` = today (only if empty).
- Audit note: `Positive reply · {short summary} · {date}`.
- Respond inside 30 min using the appropriate next-step template (usually J for meeting-booking or a tailored human reply).

**Cancel all scheduled follow-ups** for this contact — they enter the active pipeline now.

---

### 2.6 After reply — **negative** ("not interested" / polite decline)

**Trigger:** explicit rejection. Not to be confused with "not right now" (that's a re-engagement candidate).

Changes:
- `STG` → `STG:Closed`.
- Add `TAG:DNC` (Do Not Contact).
- Add `TAG:LostReason:NotInterested`.
- `PRI` → `PRI:Cold` regardless of prior tier.
- `Last Contacted` = today.
- Audit note: `Negative reply · DNC applied · {date}`.
- Cancel all scheduled follow-ups.
- Remove contact from tomorrow's queues.

---

### 2.7 After reply — **wrong contact** ("this isn't me" / "contact my colleague")

**Trigger:** reply indicating the person reached is not the right buyer, or the number/email belongs to someone else.

Two sub-cases:

**2.7a — Redirected to a specific new contact:**
- Current row: `STG` → `STG:Closed`. Add `TAG:WrongContact`. Add `TAG:LostReason:WrongContact`. `Last Contacted` = today.
- Send Template K acknowledgment to the old contact.
- Create NEW Notion row for the redirected contact. Populate what was shared (name, role, channel). Set `STG:New`, inherit `PRI` and `SRC` from the original row, `CH:WA` by default.
- Audit note on old row: `Wrong contact · redirected to {new_name} · {date}`.
- Audit note on new row: `Inbound via redirect from {old_name} · {date}`.

**2.7b — No redirect offered:**
- `STG` → `STG:Closed`. Add `TAG:WrongContact`. Add `TAG:LostReason:WrongContact`. `Last Contacted` = today.
- Send Template K acknowledgment.
- Audit note: `Wrong contact · no redirect · {date}`.
- Cancel all scheduled follow-ups.

---

### 2.8 After reply — **auto-reply / out-of-office**

**Trigger:** automated response (detected by sender signature or common OOO phrases).

Changes:
- **No stage change.** OOO is not a signal.
- Optional `TAG:OOO:{return_date}` if return date is parseable.
- Do not update `Last Contacted` (the send already set it).
- Audit note: `Auto-reply detected · OOO until {date if known} · {date}`.
- Keep follow-ups on schedule.

---

### 2.9 After reply — **ambiguous / unclear**

**Trigger:** reply received but intent is unclear ("who is this?", "what company?", "send info").

Changes:
- `STG:Contacted` → `STG:Replied`. Do NOT advance to `STG:Interested` yet.
- Add `TAG:Replied`.
- `Last Contacted` = today.
- Audit note: `Ambiguous reply · {quote} · clarification sent · {date}`.
- Send clarifying reply inside 30 min during work hours; otherwise next morning.
- Reschedule D+3 follow-up for 3 days from the clarification date.

---

### 2.10 After meeting booked

**Trigger:** confirmed meeting on calendar (not just "interested in a meeting" — actually scheduled).

Changes:
- `STG` → `STG:MeetingBooked` (new stage value — add if not present).
- `PRI` → `PRI:Hot` (regardless of prior tier).
- Add `TAG:MeetingBooked:{YYYY-MM-DD}`.
- Set `Meeting Date` = confirmed slot.
- Set `Meeting Owner` = you.
- Audit note: `Meeting booked for {date/time} via {channel} · {date}`.
- Cancel D+3/D+7/D+30 follow-ups for this contact.
- Add to tomorrow's morning brief as `Upcoming meeting: {contact} @ {time}`.

---

### 2.11 After meeting **held**

**Trigger:** the scheduled meeting happened.

Two sub-outcomes:

**2.11a — Meeting positive (next steps agreed):**
- `STG:MeetingBooked` → `STG:InOpportunity`.
- Add `TAG:OppCreated`.
- Create row in Opportunities DB with link back to this Contact.
- Audit note: `Meeting held · positive · next step {short desc} · {date}`.

**2.11b — Meeting negative (no fit, polite decline):**
- `STG:MeetingBooked` → `STG:Closed`.
- Add `TAG:LostReason:PostMeetingNoFit`.
- `PRI` → `PRI:Cold`.
- Audit note: `Meeting held · no fit · {reason} · {date}`.

**2.11c — No-show:**
- `STG:MeetingBooked` → `STG:Contacted`.
- Add `TAG:NoShow:{YYYY-MM-DD}`.
- Send recovery message (Template J with rescheduling offer).
- Audit note: `No-show · recovery sent · {date}`.
- If 2nd no-show → `STG:Closed` + `TAG:LostReason:MultipleNoShow` + `PRI:Cold`.

---

### 2.12 After explicit DNC request

**Trigger:** contact explicitly asks to not be contacted again ("stop", "remove me", "don't message me", "احذفني", "لا تراسلوني").

Changes:
- `STG` → `STG:Closed`.
- Add `TAG:DNC` (permanent).
- Add `TAG:LostReason:ExplicitDNC`.
- `PRI` → `PRI:Cold`.
- `Last Contacted` = today.
- Audit note: `Explicit DNC · verbatim: "{quote}" · {date}`.
- Cancel all scheduled follow-ups.
- Add phone + email to a global suppression list (separate Notion DB or CSV).
- Do not acknowledge with another message — silence is the correct response.

---

### 2.13 After bad data detected (bounced email, invalid number, WA-not-registered)

**Trigger:** channel-level failure (email bounce, WA shows "phone not on WhatsApp", SMS undelivered).

Changes:
- If only ONE channel failed and another exists: switch `CH` to the working channel; add `TAG:BadChannel:{email|phone|wa}`; continue outreach.
- If ALL channels fail: `STG` → `STG:Closed`; add `TAG:BadData`; add `TAG:LostReason:NoChannels`; `PRI` → `PRI:Cold`.
- Audit note: `Bad data · {channel} failed · {action taken} · {date}`.

---

## 3. Label Invariants — Do Not Violate

1. **Every row carries exactly one PRI, one STG, one CH, one KIND.** Never two, never zero.
2. **TAG:DNC trumps all.** If TAG:DNC is present, the row never re-enters any outreach queue, even if PRI is later bumped back to Hot by mistake.
3. **STG progression is forward-only** except: `MeetingBooked → Contacted` (no-show recovery) and `Replied → Interested`. Never regress from `Closed` — if re-engagement works, create a NEW row with `TAG:Reactivated` rather than un-closing.
4. **TAG:Verified** is set once by the vendor form ingestion and never removed.
5. **TAG:Foreign** is immutable.
6. **PRI demotions are allowed** (Hot → Warm → Cold), but promotions require an explicit reply signal — never promote based on operator intuition.
7. **`Last Contacted` updates on every outbound send**, never on replies or label-only changes.
8. **Audit notes are append-only.** Never edit or delete historical notes.

---

## 4. Quick Reference — "What do I label after...?"

| Situation | Stage | Priority | Tag(s) added | Follow-ups |
|---|---|---|---|---|
| First touch sent | `Contacted` | unchanged | — | D+3 scheduled |
| D+3 sent, no reply | `Contacted` | unchanged | — | D+7 scheduled |
| D+7 sent, no reply | `Contacted` | unchanged | `ChannelSwitched` | D+30 scheduled |
| D+30 sent, no reply | `Closed` | demote 1 tier | `LostReason:NoReply` | frozen 30d |
| Positive reply | `Interested` | → `Hot` | `Replied`, `Interested` | canceled |
| Negative reply | `Closed` | → `Cold` | `DNC`, `LostReason:NotInterested` | canceled |
| Wrong contact (+redirect) | `Closed` | → `Cold` | `WrongContact`, `LostReason:WrongContact` | canceled; new row created |
| Wrong contact (no redirect) | `Closed` | → `Cold` | `WrongContact`, `LostReason:WrongContact` | canceled |
| Auto-reply / OOO | unchanged | unchanged | `OOO:{date}` optional | unchanged |
| Ambiguous reply | `Replied` | unchanged | `Replied` | reset D+3 from today |
| Meeting booked | `MeetingBooked` | → `Hot` | `MeetingBooked:{date}` | canceled |
| Meeting held (positive) | `InOpportunity` | unchanged | `OppCreated` | opp DB handles it |
| Meeting held (negative) | `Closed` | → `Cold` | `LostReason:PostMeetingNoFit` | canceled |
| No-show (1st) | `Contacted` | unchanged | `NoShow:{date}` | recovery send |
| No-show (2nd) | `Closed` | → `Cold` | `LostReason:MultipleNoShow` | canceled |
| Explicit DNC | `Closed` | → `Cold` | `DNC`, `LostReason:ExplicitDNC` | canceled + suppression |
| Bounce / bad data (partial) | unchanged | unchanged | `BadChannel:{ch}` | continue on other ch |
| Bad data (no channels left) | `Closed` | → `Cold` | `BadData`, `LostReason:NoChannels` | canceled |

---

## 5. Notion mechanical steps per update (so you don't forget)

For every label change, in Notion:

1. Open the contact row.
2. Change the **STG** select (if stage moves).
3. Change the **PRI** select (if priority moves).
4. Open the **TAG** multi-select — add/remove tags per the matrix above.
5. Update **Last Contacted** date if you sent something today.
6. Paste a one-line audit note into the **Notes** field prefixed with today's date.
7. Update / cancel / create follow-up reminders in the reminders view.
8. Save. Move on.

Target: 90 seconds per update during active blocks. If it takes longer, you're overthinking — the matrix above is the decision.
