# Automation Ideas — Keeping the Master Contact Book Clean Over Time

A one-off cleanup is worth little if the master decays. The suggestions below are ordered by **ROI** (effort × impact), biggest win first.

---

## 1. Ingestion Gate (highest ROI — block bad data at the door)

Every new contact, from any source (Apollo, Notion, manual CSV drops, form fills), should pass through a single Python gate before being written to the master. The gate already exists in AI Sales OS (`scripts/governance/ingestion_gate.py`) — extend it with these four checks specific to the Google Contacts master:

1. `normalize_phone()` returns a non-null `+9665XXXXXXXX` → else reject.
2. Phone not already in master → else route to **merge path** (union labels, richer-field-wins), not duplicate path.
3. Name or organization present → else reject as "no identity".
4. If existing master has `Status:Do Not Contact` for this phone → **hard block** new imports silently. Never re-surface a DNC contact.

**Cost**: a few hours to wire into your existing governance module. **Benefit**: rejection rate on the master drops from 14% to near-zero permanently.

---

## 2. Nightly label reconciliation job

One Python script, one cron (GitHub Actions is free), runs at 2 AM KSA:

- **Unique-per-layer check**: every contact must have exactly one `Status:*`, one `Priority:*`, one `Region:*`. Fix violations by keeping the most-recent (or most-advanced in the lifecycle).
- **Seniority ↔ Role sync**: if a contact has `Role:CEO` but no `Seniority:Decision Maker`, add it. Vice versa too.
- **Status vs Engagement sync**: if Apollo shows `Replied=true` but the contact is still `Status:New`, upgrade to `Status:Replied`. This is where the outcome-tracker pattern from AI Sales OS fits perfectly.
- **`* myContacts` always present** — Google drops contacts from the default view without it.

Output: a diff log to Slack/email. Operator sees what changed overnight.

---

## 3. Phone normalization on every write (idempotent)

Wrap `normalize_phone()` as a pre-save hook on anything that can touch the Google Contacts CSV (imports, exports, manual edits pulled back). An idempotent normalizer is cheap and defends against re-introducing `05X…`, `00966…`, spaces, hyphens, or `:::`-separated multi-phones. Run it on every field access, not just at import time.

---

## 4. Weekly deduplication sweep

On Sundays, a job scans for:

- **Exact duplicates** (same normalized phone) — should be zero if the Ingestion Gate works; log any that slipped through as a gate failure.
- **Suspicious-phone alert**: any phone appearing in >2 distinct `Organization Name` values → tag `Smart:Suspicious-Phone`. Operator manually triages.
- **Near-duplicate names on same phone**: Levenshtein distance >2 between names on the same phone → log for review (the `Ashraf Kamel` vs `Ahood Alfahd` case).

Report lands in `dashboards/active/` as HTML — same pattern as your existing `Conversion_Dashboard.html`.

---

## 5. Label taxonomy validator (pre-commit)

A JSON file in the repo (`config/label_taxonomy.json`) is the single source of truth for allowed label values. A validator script refuses to write any label not in the taxonomy. When someone wants a new label, they update the JSON first. This kills the #1 failure mode of any label system: uncontrolled growth into `Industry:real estate`, `Industry:RealEstate`, `Industry:Real-Estate`, and `Industry:Real Estate` all meaning the same thing.

---

## 6. Apollo engagement → label sync

You already have `scripts/enrichment/analytics_tracker.py`. Extend it to write Google Contacts labels:

- Apollo `Replied=true` → add `Status:Replied`, remove `Status:New`, `Status:Contacted`.
- Apollo `Email Opened >= 2 times` → upgrade `Priority:Cold` to `Priority:Warm`.
- Apollo meeting booked → add `Action:Meeting`, `Status:Interested`.
- Apollo bounced/DNC → add `Status:Do Not Contact`.

Google Contacts has a limited write API but it's enough for labels. Use the same retry/backoff logic you have for Notion.

---

## 7. Monthly "stale contact" audit

Any contact in `Status:New` for >30 days without outreach gets flagged `Smart:Needs-Follow-Up` (or auto-enrolled in a default WhatsApp sequence, depending on how aggressive you want to be). Pair it with a Sunday email to the operator: *"243 contacts in your book have never been contacted. Here's a CSV to bulk-enroll them."*

---

## 8. Bidirectional sync with Apollo (when you have budget)

Currently the flow is Apollo → Notion. Adding Google Contacts → Apollo closes the loop: any contact manually added in Google (from a business card, event, referral) auto-appears in Apollo for sequencing. The cheapest version is a daily export from Google Contacts (they have a CSV export API) → ingest via the Ingestion Gate → push to Apollo via the people API.

---

## 9. Data-quality KPI dashboard (weekly email)

Single HTML, Chart.js, mirrors your existing dashboard pattern. Tracks the six KPIs from the Data Quality report:

| KPI | Current | Target | Trend |
|---|---|---|---|
| Email coverage | 11% | 40% | ↗ |
| Role coverage | 9% | 60% | ↗ |
| Seniority coverage | 10% | 60% | ↗ |
| Contacts beyond `Status:New` | 0% | 30% | ↗ |
| Duplicate phone rate | 3.3% | <1% | ↘ |
| Rejection rate at ingestion | 14% | <5% | ↘ |

Goes out every Monday 8 AM KSA. Over 12 weeks you'll see which automations are moving the needle.

---

## 10. Guardrails (non-negotiable)

- **No automation ever deletes a contact.** Only `Status:Archived`. Recovery is always cheaper than re-acquisition.
- **Dry-run mode default** for any job that mutates labels at scale. Operator approval required to go `--execute`, same as your existing AI Sales OS pattern.
- **Backup before every bulk write.** A `contacts_master_YYYY-MM-DD.csv` snapshot, 30-day retention, keeps you out of "oh no, I accidentally flipped 900 contacts to Do Not Contact" situations.

---

## Sequencing — what to build first

1. **Week 1**: Ingestion Gate + phone normalizer hook (blocks bad data).
2. **Week 2**: Nightly label reconciliation (keeps the book consistent).
3. **Week 3**: Apollo engagement → label sync (makes the labels *behavioral*, not just static).
4. **Week 4**: KPI dashboard (so you can see progress).
5. **Month 2**: Taxonomy validator + dedupe sweep (defense in depth).
6. **Month 3+**: Bidirectional Google ↔ Apollo sync (close the loop).

Each step is small, independently testable, and reuses the patterns already in AI Sales OS — don't invent new architecture, just extend what works.
