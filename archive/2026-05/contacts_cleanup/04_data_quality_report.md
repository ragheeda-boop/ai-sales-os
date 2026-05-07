# Data Quality Report

**Generated**: 2026-04-23
**Source**: `contacts (1).csv` — 1,122 rows
**Output**: `google_contacts_master.csv` — 936 rows

---

## Top-line

| Metric | Value |
|---|---|
| Input rows | 1,122 |
| Output rows (unique contacts) | **936** |
| Rejected (no valid Saudi mobile) | 155 |
| Duplicates merged | 31 |
| **Valid Saudi mobile rate (of input)** | **83.4 %** |
| **Retention rate** | **83.4 %** |

---

## Rejections — 155 rows

| Reason | Count | Note |
|---|---|---|
| Empty phone field | 141 | Rows with no phone at all — nothing to campaign against. These are almost entirely the `Imported on 4/23 :: 2. Strong Saudi` batch. Recover by enriching against Apollo. |
| Saudi landline | 3 | `+966112365478`, `+966011488881`, `+966114000000` — the `11X`/`12X` prefix marks landlines (Riyadh/Jeddah). Landlines are out of WhatsApp scope. Keep them in a separate `landlines.csv` if phone-call outreach is in scope. |
| Non-KSA number | 7 | `+9715…` (UAE), `+1372`, `+1266`, `+1146`, `+1144`, `+1145`, `+1389`, `+1123` — all look like truncated/garbled international numbers. |
| Bad KSA length | 3 | `96604447888`, `9660505220506`, `9661115368001` — 966 prefix but wrong digit count, unrecoverable. |
| Unrecognizable | 1 | Free-form text in a phone field. |

Full rejection log saved to `rejected_rows.csv` — keep for manual triage.

---

## Field completeness (936 output contacts)

| Field | Populated | Rate |
|---|---|---|
| Phone 1 - Value | 936 | 100.0 % |
| First Name | 928 | 99.1 % |
| Organization Name | 840 | 89.7 % |
| Organization Title | 811 | 86.6 % |
| Last Name | 129 | 13.8 % |
| E-mail 1 - Value | 104 | 11.1 % |
| Notes | 0 | 0.0 % |

**Reading**: phone and name coverage are excellent. Last-name coverage is low because most Arabic entries carry the full patronymic in `First Name` — not a data issue, just a convention. Email coverage (11%) is the real gap: email enrichment is the highest-value next step if you plan to run any email outreach.

---

## Label coverage — how segmented is the book?

Label layer coverage (out of 936):

| Label layer | Coverage | Top values |
|---|---|---|
| `Industry:*` | 785 / 936 = 83.9 % | Real Estate (715), Construction (22), Retail (18), Consulting (10), Finance (8), Medical (2) |
| `Role:*` | 86 / 936 = 9.2 % | CEO (24), GM (23), Sales (12), CTO (8), Director (5), COO (4), CFO (4) |
| `Seniority:*` | 90 / 936 = 9.6 % | Decision Maker (67), Influencer (23) |
| `Priority:*` | 936 / 936 = 100 % | Hot (93), Cold (843) |
| `Campaign:*` | 102 / 936 = 10.9 % | First-100-Leads (93), MUHIDE-Sellers (6), Jibex (3) |
| `Source:*` | 936 / 936 = 100 % | Existing (936) |

**Reading**: Industry segmentation is strong because the source had a dominant Real-Estate campaign. Role/Seniority is very thin (9%) because most source rows only carry a company name, not a person's title. Priority is entirely driven by existing campaign tags — there is no behavioral data yet (opens/replies). Expect both Role coverage and Priority resolution to improve dramatically once Apollo engagement data flows in.

---

## Risks & known issues

1. **One phone, multiple companies pattern**: `+966550222222` appears in 4 rows with 4 different company names. This is almost certainly a placeholder. Recommend: flag `Smart:Suspicious-Phone` for any phone appearing in >2 distinct company names.
2. **Real-estate campaign dominates (76% of the book)**. Any aggregate metric you compute will mostly reflect that one campaign. Segment-aware dashboards are essential.
3. **Name ≠ Person for ~90% of rows**. Most `First Name` values are company names (e.g. `شركة روابي التلال للتطوير العقاري`). Your WhatsApp templates must handle both company-first and person-first salutations, or the messages will read awkwardly.
4. **Zero email enrichment done in this pass.** Email is the cheapest channel; consider running Apollo `people_match` against this master to fill emails where possible.

---

## What "good" looks like in 90 days

| Metric | Current | 90-day target |
|---|---|---|
| Email coverage | 11 % | ≥ 40 % |
| Role coverage | 9 % | ≥ 60 % |
| Seniority coverage | 10 % | ≥ 60 % |
| Contacts with `Status:*` beyond `New` | 0 % | ≥ 30 % |
| Contacts with at least one `Campaign:*` | 11 % | ≥ 80 % |
| Duplicate phone rate | 3.3 % | < 1 % |
| Rejected-at-ingestion rate | 14 % | < 5 % (with an upstream Ingestion Gate) |

These are the KPIs to track weekly. Each one has a specific automation to drive it — see `05_automation_ideas.md`.
