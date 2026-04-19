# Revenue Memory (v1.0)

Per-opportunity frozen snapshots of every deal that has reached a terminal stage
(Closed Won or Closed Lost). Populated by
`scripts/orchestration/revenue_memory_builder.py` from the Notion
Opportunities DB + linked Companies, Contacts, and Meetings.

## Why this exists

The Opportunities DB in Notion is live state — fields get overwritten as deals
move through stages, contracts get re-signed, companies churn and come back.
Revenue Memory is the immutable, append-only record of what actually happened
at each deal's moment of closure. It's the dataset behind:

- **Pain Hypothesis calibration** — "we won 3 banking CFOs via the `control`
  angle; this next CFO likely responds to the same"
- **Anti-ICP refinement** — loss reasons aggregated by industry/size/role feed
  back into the ICP scorecard
- **Sequence ROI** — which sequences closed which kinds of deals
- **Revenue dashboards** — historical win-rate by segment, cycle time, value
- **Executive briefs** — "this quarter we won X SAR across N deals, avg cycle Y"

Crucially: every snapshot is frozen at close time. Re-running the builder
**updates** the snapshot for deals that changed after close (e.g., late-arriving
ARR, re-signed contract term) but never rewrites the historical outcome field.

## Structure

```
data/revenue_memory/
├── README.md                              (this file)
├── index.json                             (aggregate stats + list)
├── <opp_id_or_page_id>.json               (one per closed opportunity)
└── archive/                               (superseded snapshots, optional)
```

## Per-opportunity record shape

```json
{
  "schema_version": "1.0",
  "snapshot_at": "2026-04-19T12:00:00Z",

  "opportunity": {
    "notion_page_id":   "<uuid>",
    "opportunity_id":   "OPP-001 (custom ID from Notion field)",
    "name":             "MUHIDE — FinCorp KSA",
    "stage":            "Closed Won | Closed Lost",
    "outcome":          "won | lost",
    "outcome_at":       "2026-03-15T00:00:00Z",
    "expected_close":   "2026-03-01",
    "actual_close":     "2026-03-15",
    "cycle_days":       45,
    "record_source":    "Referral | Apollo | Manual | ..."
  },

  "financial": {
    "deal_value":           50000,
    "currency":             "SAR",
    "annual_recurring_rev": 50000,
    "contract_term_months": 12,
    "probability_at_close": "100%"
  },

  "company": {
    "notion_page_id": "<uuid>",
    "name":           "FinCorp KSA",
    "domain":         "fincorp.sa",
    "industry":       "banking",
    "employees":      2500,
    "country":        "Saudi Arabia",
    "annual_revenue": 500000000,
    "muhide_fit_score": 85,
    "cps_at_open":    78,
    "priority_tier_at_open": "P1"
  },

  "primary_contact": {
    "notion_page_id": "<uuid>",
    "name":           "Khalid Al-X",
    "title":          "Chief Financial Officer",
    "seniority":      "c_suite",
    "role":           "cfo"
  },

  "stakeholders": {
    "buying_committee_size":    4,
    "decision_maker_identified": true,
    "contact_names":            ["Khalid Al-X", "Aisha Y", "Omar Z"]
  },

  "journey": {
    "meetings_count":     3,
    "first_touch_at":     "2026-01-30T00:00:00Z",
    "sequence_used":      "SEQ_KSA_Banking_CFO_3E_5D",
    "trigger_event":      "Headcount growth +22% over 12 months",
    "blockers_at_close":  "Legal review of data-residency clause",
    "notes":              "..."
  },

  "outcome_analysis": {
    "outcome":        "won | lost",
    "win_reason":     "Control narrative resonated; CFO pain was audit-trail gaps — MUHIDE sold on enforceability",
    "loss_reason":    "Budget postponed to Q3 — not a fit/competitive loss",
    "muhide_angle":   "control | clarity | enforceability | risk | cash | scale | compliance | governance",
    "deal_health_at_close": "Green | Yellow | Red",
    "risk_level":     "Low | Medium | High",
    "tags":           ["referral", "warm_inbound", "enterprise", "re-engaged"]
  }
}
```

Fields marked with `..._at_open` are *pinned* — recorded when the opportunity
record was first created, not at close. The builder pulls these from the Notion
Companies DB state at snapshot time. Historical values prior to Revenue Memory
existing will be estimated from available fields; re-running the builder won't
improve them retroactively without a dedicated migration.

## index.json shape

```json
{
  "schema_version": "1.0",
  "generated_at":   "2026-04-19T12:00:00Z",
  "builder_version": "revenue_memory_builder.py v1.0",

  "stats": {
    "total_records":          0,
    "won_count":              0,
    "lost_count":             0,
    "total_won_value":        0,
    "total_won_value_currency": "SAR",
    "avg_deal_value_won":     0,
    "avg_cycle_days_won":     0,
    "avg_cycle_days_lost":    0,
    "by_industry": {
      "banking": {"won": 0, "lost": 0, "value": 0}
    },
    "by_role": {
      "cfo": {"won": 0, "lost": 0}
    },
    "loss_reasons_top": {},
    "win_angles_top":   {}
  },

  "opportunities": [
    {
      "file":       "<opp_id>.json",
      "opp_id":     "OPP-001",
      "name":       "...",
      "outcome":    "won",
      "value":      50000,
      "industry":   "banking",
      "outcome_at": "2026-03-15"
    }
  ]
}
```

## Populating

```bash
# Dry-run — shows what would be snapshotted, no writes
python orchestration/revenue_memory_builder.py

# Execute — writes all closed Won/Lost snapshots
python orchestration/revenue_memory_builder.py --execute

# Limit for testing
python orchestration/revenue_memory_builder.py --limit 5 --execute

# Single opportunity
python orchestration/revenue_memory_builder.py --single <page_id> --execute

# Include active deals (Discovery/Proposal/Negotiation) — useful for sandbox
python orchestration/revenue_memory_builder.py --include-active --execute

# Self-tests (no Notion calls)
python orchestration/revenue_memory_builder.py --self-test
```

## Safety invariants

1. **Dry-run is default.** `--execute` required for any disk writes.
2. **Append-only semantics.** Re-running the builder overwrites an opp's
   snapshot only if fields changed; the historical outcome cannot be flipped.
3. **No Notion writes.** Revenue Memory is a downstream read-only consumer of
   the Opportunities DB.
4. **Per-opportunity failure is non-fatal.** Logged and counted; the run
   continues.
5. **Snapshots are deterministic** for the same Notion state — no randomness,
   no LLM calls at snapshot time.
6. **Index is rebuilt from scratch** on every run from the per-opp files on
   disk — never accumulated in-place, so deletions propagate.

## Status

v1.0 seeded 2026-04-19. Empty index.json. Builder script has self-tests passing.
Not yet wired into any scheduled job — populate manually after first material
deal closes, or run retroactively once there are ≥5 closed opportunities in
Notion.
