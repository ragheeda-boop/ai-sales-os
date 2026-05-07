# KPI Checklist — Single Operator

Every metric here has a **target**, a **trigger threshold**, and an **action** when the trigger fires. Nothing is informational. Everything drives a decision.

---

## 1. Daily metrics (log at 16:30 every day)

Fill these in the **daily log** section of `02_daily_runbook.md`. No copy-paste from memory — count live in Notion.

| # | Metric | How to count | Target | Yellow (review) | Red (act today) |
|---|---|---|---|---|---|
| D1 | **Total touches sent** | Sum of all sends logged today | 80 | 60–79 | <60 |
| D2 | T1 touches | Count rows with today's audit note `T1 first touch` or `T1 follow-up` | 15 | 10–14 | <10 |
| D3 | T2 touches | Same, tier T2 | 25 | 18–24 | <18 |
| D4 | T3a touches | Same, tier T3a | 5 | 3–4 | <3 |
| D5 | T3b touches | Same, tier T3b | 30 | 20–29 | <20 |
| D6 | Follow-up touches | Same, prefix `Follow-up` | 5 | 3–4 | <3 |
| D7 | **Replies received** | Count inbound WA + emails received today | — | — | — *(absolute # not gated; rate matters — see weekly)* |
| D8 | Positive replies | Count of replies classified Positive today | ≥3/day | 1–2 | 0 (2nd consecutive day = act) |
| D9 | Meetings booked | Count of rows where `TAG:MeetingBooked:{today}` was added | ≥2/day | 1 | 0 (3rd consecutive day = act) |
| D10 | DNC count | Count of `TAG:DNC` added today | — | >5 | >10 |
| D11 | Wrong-contact count | Count of `TAG:WrongContact` added today | — | >3 | >8 |
| D12 | Bounces / bad data | Count of `TAG:BadData` or `TAG:BadChannel:*` added today | — | >3 | >8 |
| D13 | **Stage transitions** | Per §3 — log every transition count | — | — | — |
| D14 | Queue readiness for tomorrow | Y/N — all 5 queues pulled and clean | Y | — | N (must fix before 17:00) |

### Daily action triggers

- **D1 Red (touches <60):** log shortfall reason in daily log. If cause was reply-interrupt surge → acceptable. If cause was personal slowness → cut one bulk block tomorrow to catch up.
- **D8 Red (0 positive replies 2 days running):** message angle is wrong. Open `04_kpi_checklist.md §4` — run the angle review before the next send.
- **D9 Red (0 meetings booked 3 days running):** full funnel review mandatory. Do not send T3b tomorrow; use the block to audit active `STG:Interested` rows and push meeting requests.
- **D10/D11/D12 Red:** data quality issue. Stop the tier that produced the flags. Re-verify the segment's phone/email/WA data before next touch.
- **D14 = N:** work late. Queues must be ready by 17:00; non-negotiable.

---

## 2. Weekly metrics (Thursday 16:30 review)

Compute across Sun–Thu. Target is 5 working days.

| # | Metric | How to compute | Target | Yellow | Red |
|---|---|---|---|---|---|
| W1 | **Total weekly touches** | Σ D1 | 400 | 300–399 | <300 |
| W2 | Reply rate overall | W_replies / W1 × 100 | ≥5% | 3–4.9% | <3% |
| W3 | Reply rate T1 | T1_replies / T1_touches | ≥8% | 5–7.9% | <5% |
| W4 | Reply rate T2 | T2_replies / T2_touches | ≥5% | 3–4.9% | <3% |
| W5 | Reply rate T3a | T3a_replies / T3a_touches | ≥6% | 3–5.9% | <3% |
| W6 | Reply rate T3b | T3b_replies / T3b_touches | ≥3% | 1.5–2.9% | <1.5% |
| W7 | Positive reply share | Positive / Total replies | ≥40% | 25–39% | <25% |
| W8 | **Meetings booked (north-star)** | Σ D9 | ≥10 | 5–9 | <5 |
| W9 | Meeting show rate | Meetings held / Meetings booked (week prior) | ≥70% | 50–69% | <50% |
| W10 | Meeting-to-opp conversion | Opps created / Meetings held | ≥30% | 15–29% | <15% |
| W11 | DNC rate | DNCs / Total touches | ≤2% | 2–4% | >4% |
| W12 | Wrong-contact rate | WrongContact / Total touches | ≤3% | 3–6% | >6% |
| W13 | Bad-data rate | BadData/BadChannel / Total touches | ≤2% | 2–5% | >5% |
| W14 | Segment reply rate | Per (SRC × CITY × SUB) cell: replies / touches, min 50 touches | varies | <half of tier target | <3% on 100+ touches |
| W15 | Channel switch effectiveness | D+7 switched contacts that replied / total switched | ≥15% | 5–14% | <5% |
| W16 | Follow-up yield | Replies to D+3/D+7/D+30 nudges / nudges sent | ≥8% | 4–7.9% | <4% |
| W17 | Time-to-first-reply | Median hours from touch to positive reply | <48h | 48–96h | >96h |
| W18 | Queue coverage | Unique contacts touched this week / (tier size × fraction) | per plan | — | gaps across days |

### Weekly action triggers (run every Thursday)

- **W1 Red:** execution capacity problem. Review which block(s) lost time. Adjust tomorrow's queue sizes down by the shortfall; never carry debt beyond one week.
- **W2 or W7 Red:** messaging problem → run §4 angle review.
- **W3/W4/W5/W6 Red on specific tier:** that tier's template is broken OR data is stale. Pause that tier for 2 business days. Rewrite the template + re-verify 50 random rows. Re-activate tier at half volume for 5 days before returning to plan.
- **W8 Red (<5 meetings):** cascading issue. Run full funnel audit: are positives converting to meetings? Are meetings being booked on first positive reply? Is `STG:Interested` growing without moving to `MeetingBooked`?
- **W9 Red (<50% show):** meeting confirmation discipline is failing. Add a confirmation touch 24h before every meeting.
- **W11/W12/W13 Red:** data decay. Pause the offending segment. Schedule one day of data-only work (no outbound) to clean.
- **W14 Red per cell:** **kill the segment.** Apply `STG:Closed` to the untouched remainder. Replace with reserve segment from T3b.
- **W15 Red:** channel-switching isn't working — contacts ignoring WA are also ignoring email. Skip D+7 switch for that tier going forward; go straight to D+30.
- **W17 Red:** replies exist but you're slow. Enforce 30-min reply interrupt rule stricter.

---

## 3. Stage transition counters (log with daily metrics)

Track these as daily DELTA counts, then aggregate weekly.

| Transition | Daily target | Weekly target | Weekly red |
|---|---|---|---|
| New → Contacted | ~75/day (≈touches minus follow-ups) | ~375 | <250 |
| Contacted → Replied | — (follows from touches) | ≥20 | <12 |
| Replied → Interested | — | ≥12 | <6 |
| Interested → MeetingBooked | — | ≥10 (W8) | <5 |
| MeetingBooked → InOpportunity | — | ≥3 | <1 |
| Any → Closed (Won) | — | ≥1 | 0 for 3 consecutive weeks = crisis |
| Any → Closed (Lost) | — | — | >50/week (cleanup pass needed) |

---

## 4. Angle review protocol (triggered by W2/W7/D8 Red)

When messaging is underperforming, **do not tweak templates ad-hoc.** Run this protocol:

1. **Pull the last 100 sends** of the failing tier. Check in Notion: template used, sub-industry, city, reply outcome.
2. **Segment the failures** by `SUB` (Contractor / Consultant / Manufacturer / Supplier / etc.) and by `CITY`. Find which segment drives the overall red.
3. **Read the 20 most recent outbound messages** to that segment. Ask three questions:
   - Is the opening line industry-specific or generic?
   - Does it reference a real pain the segment has? (If you can't say what the pain is, that's your answer.)
   - Does the CTA ask for too much too soon?
4. **Rewrite ONE template** (the worst-performing one) with a sharper opening and a smaller ask.
5. **A/B split** over 100 sends to that segment: 50 with old, 50 with new. Compare reply rates after 7 days.
6. **If new ≥1.5× old reply rate:** promote new to canonical. Archive old.
7. **If new < old or flat:** the pain hypothesis is wrong. Do NOT rewrite again. Talk to 3 closed-won customers in that segment and ask why they bought. Rebuild from their words.

Max one angle review per tier per week. Don't thrash the templates.

---

## 5. Segment kill list (run every Thursday 16:30)

Any (Tier × SUB × CITY) cell meeting ALL three conditions gets killed:

1. ≥100 touches sent in the last 21 days.
2. Reply rate <3%.
3. 0 meetings booked in the last 21 days.

**Kill procedure:**
1. Export the untouched remainder of the cell.
2. Apply `STG:Closed` with audit note `Segment kill · reply<3% · {date}`.
3. Remove from future queue generation.
4. Replace volume with next-ranked reserve segment from T3b (highest-value untouched sub × city).

This is non-negotiable. Segments that don't perform rob capacity from segments that could.

---

## 6. Escalation rules — when to pause / pivot / restart

| Trigger | Action | Who decides |
|---|---|---|
| W8 Red (meetings <5) for 2 consecutive weeks | **Pause all T3b for 1 week.** Use the freed capacity for angle rewrites + active opportunity push. | Operator |
| Overall reply rate <2% for 5 consecutive days | **Stop outbound. Data + template audit day.** No sends until audit complete. | Operator |
| DNC rate >5% on a single tier for a week | **Kill that tier's template.** Write new from scratch. Restart tier at 25% volume for 5 days. | Operator |
| System outage (WA down, Notion down) >2 hours | **Pivot to email-only for affected tier.** Log the hours lost. Do not attempt make-up sends the next day. | Operator |
| Burnout / personal capacity loss (>2 days <50 touches) | **Pause for 1 day.** Resume at 50% capacity, ramp 10% daily until 80/day restored. | Operator |
| 3 consecutive weeks of W8 red (meetings <5) | **Full strategy review.** Re-examine ICP, tier definitions, priority allocation. Consider pulling external review. | Operator + stakeholder |
| 0 Closed Won for 8 consecutive weeks | **Crisis mode.** Stop outbound. Audit opportunity pipeline end-to-end. Return to customer discovery with 10 closed-lost interviews. | Operator + stakeholder |

---

## 7. Weekly review meeting template (Thursday 16:30, alone or with stakeholder)

Run through in order. 30 minutes max.

```
Week of: {Sun YYYY-MM-DD to Thu YYYY-MM-DD}

1. Top-line (W1, W2, W8)
   - Touches: ___ / 400 → {Green/Yellow/Red}
   - Reply rate: ___% → {G/Y/R}
   - Meetings booked: ___ / 10 → {G/Y/R}

2. Tier reply rates (W3–W6)
   - T1: ___% · T2: ___% · T3a: ___% · T3b: ___%
   - Any tier Red? → {tier, action taken}

3. Data quality (W11–W13)
   - DNC rate: ___% · WrongContact: ___% · BadData: ___%
   - Any Red? → {segment, cleanup scheduled}

4. Segment kill list (§5)
   - Cells killed this week: {list}
   - Replacement segments activated: {list}

5. Angle review (§4)
   - Templates rewritten: {list + A/B status}
   - Templates promoted: {list}
   - Templates retired: {list}

6. Escalations triggered (§6)
   - {trigger, action, status}

7. Next week's changes
   - Queue size changes: {tier: from → to}
   - New segment added: {name}
   - Template version active: {per tier}

8. One thing that didn't work and why:
   {honest answer, one sentence}

9. One thing that worked better than expected:
   {honest answer, one sentence}
```

---

## 8. Minimal KPI dashboard — what to actually track in Notion

Create ONE dashboard page with 8 metrics. If you track more, you track nothing.

1. **Today's touches** (D1) — single number, against target 80.
2. **Today's positive replies** (D8) — single number.
3. **Today's meetings booked** (D9) — single number.
4. **This week's touches** — progress bar vs 400.
5. **This week's reply rate** — single % against ≥5%.
6. **This week's meetings** — progress bar vs ≥10.
7. **Active Interested stage count** — live count of rows at `STG:Interested` (should grow mid-week, shrink Thursday as they advance to MeetingBooked).
8. **Overdue follow-ups** — count of rows where scheduled follow-up date < today AND no send today. Must be 0 by end of day.

---

## 9. The only 3 numbers that matter

If everything else is chaos, still hit these:

1. **80 touches per working day.** 400/week.
2. **≥5% overall reply rate.**
3. **≥10 meetings booked per week.**

Anything above this is detail. Anything below this is the whole job.

---

## 10. When to change KPI targets

Do not adjust targets inside a month. At month-end:

- Hit all 3 north stars for 4 consecutive weeks → increase touches target 80 → 90 or meetings 10 → 12.
- Missed W8 for 2 of 4 weeks with no clear cause → **reduce touches target** to 60 and focus on quality + data before re-scaling.
- Reply rate consistently ≥8% → you're leaving volume on the table. Increase touches before increasing meeting target.

Adjust one metric per month. Never two simultaneously.
