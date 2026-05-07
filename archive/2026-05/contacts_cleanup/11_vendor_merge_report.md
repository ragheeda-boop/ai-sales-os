# Phase 2 Vendor Merge Report

**Vendor source**: `Vendor Registration Form ... 2025.xlsx` (1,960 rows, 22 columns)
**Target master**: `google_contacts_master_phase1.csv` (3339 rows)
**Output**: `google_contacts_master_phase2_vendor.csv` (5140 rows)
**Generated**: 2026-04-23

## Headline impact

| Metric | Value |
|---|---|
| Vendor rows processed | 1960 |
| Dedup hits (enriched existing) | **159** |
| &nbsp;&nbsp;&nbsp;by phone | 146 |
| &nbsp;&nbsp;&nbsp;by email | 6 |
| &nbsp;&nbsp;&nbsp;by name+city | 7 |
| Net-new rows appended | **1801** |
| Net master growth | 1801 (53.9%) |
| Validation violations | 0 |

## PRI impact

### New rows

| Tier | Count |
|---|---|
| PRI:Hot  (decision-maker title) | 790 |
| PRI:Warm (default vendor floor) | 1011 |

### Upgrades on existing rows (Hot > Warm > Cold)

| Transition | Count |
|---|---|
| Warm→Hot | 4 |

## TAG impact

| Tag | New rows | Note |
|---|---|---|
| TAG:Verified | 1801 | All vendor rows carry Verified — formal form + CR number |
| TAG:HighValue | 613 | DM + Saudi + high-value vendor type, OR foreign Consultant/Manufacturer |
| TAG:Foreign | 148 | Country ≠ Saudi Arabia |

TAG:Verified was also added to the **159** existing rows that matched.

## KIND distribution (vendor rows)

| KIND | Count | % |
|---|---|---|
| KIND:Person | 1956 | 99.8% |
| KIND:Company | 4 | 0.2% |
| KIND:Shared | 0 | 0.0% |

_Vendor form design guarantees a named contact + job title per row, so nearly all classify as Person. KIND:Shared is reserved for rows where contact_name == company_name or contains company-suffix words._

## CITY normalization (vendor rows only)

| Raw City | Canonical | Rows |
|---|---|---|
| `Riyadh` | `CITY:الرياض` | 651 |
| `Jeddah` | `CITY:جدة` | 380 |
| `jeddah` | `CITY:جدة` | 57 |
| `Dammam` | `CITY:الدمام` | 44 |
| `riyadh` | `CITY:الرياض` | 42 |
| `RIYADH` | `CITY:الرياض` | 36 |
| `JEDDAH` | `CITY:جدة` | 34 |
| `Al Khobar` | `CITY:الخبر` | 17 |
| `DAMMAM` | `CITY:الدمام` | 10 |
| `جده` | `CITY:جدة` | 8 |
| `Khobar` | `CITY:الخبر` | 7 |
| `مكة المكرمة` | `CITY:مكة-المكرمة` | 7 |
| `Al-Khobar` | `CITY:الخبر` | 6 |
| `المدينة المنورة` | `CITY:المدينة-المنورة` | 5 |
| `Makkah` | `CITY:مكة-المكرمة` | 5 |
| `khobar` | `CITY:الخبر` | 5 |
| `Riyad` | `CITY:الرياض` | 4 |
| `Jubail` | `CITY:الجبيل` | 4 |
| `Al Riyadh` | `CITY:الرياض` | 4 |
| `AlKhobar` | `CITY:الخبر` | 4 |
| `Tabuk` | `CITY:تبوك` | 3 |
| `Yanbu` | `CITY:ينبع` | 3 |
| `dammam` | `CITY:الدمام` | 3 |
| `Al-Riyadh` | `CITY:الرياض` | 2 |
| `AL Khobar` | `CITY:الخبر` | 2 |
| `Madinah` | `CITY:المدينة-المنورة` | 2 |
| `al Khobar` | `CITY:الخبر` | 1 |
| `al kharj` | `CITY:الخرج` | 1 |
| `riyad` | `CITY:الرياض` | 1 |
| `KHOBAR` | `CITY:الخبر` | 1 |
| `JEddah` | `CITY:جدة` | 1 |
| `Mecca` | `CITY:مكة-المكرمة` | 1 |
| `al riyadh` | `CITY:الرياض` | 1 |
| `al Riyadh` | `CITY:الرياض` | 1 |
| `Qatif` | `CITY:القطيف` | 1 |
| `taif` | `CITY:الطائف` | 1 |
| `AL QATIF` | `CITY:القطيف` | 1 |
| `AL Riyadh` | `CITY:الرياض` | 1 |
| `makkah` | `CITY:مكة-المكرمة` | 1 |
| `Al Jubail` | `CITY:الجبيل` | 1 |

## Validation

**PASS** — every row in the merged master carries exactly one PRI, one STG, one CH, one KIND, and no duplicate labels.

## Exceptions

_No exceptions._

## Residual risks & next steps

1. **Name+city dedup is heuristic.** For the tertiary dedup path (when phone and email both miss), lower-cased company name + canonical city is the join key. This will miss rows where the Phase 1 master stored the company's trade name but the vendor form used the legal registered name. These will appear as net-new adds — safe but double-counted.
2. **PRI:Hot depends on self-declared job title.** Vendors who filled in rank-inflated titles (e.g., 'Managing Partner' on a 2-person shop) will surface as Hot. Phase 3 SCR scoring should cross-check against employee count via Apollo/Wathq enrichment before sequence enrollment.
3. **CR numbers are stored but not validated.** Custom Field 1 now carries the CR number, but no reachability check against Wathq was done. Recommend a one-shot CR validation pass before treating `TAG:Verified` as legal-grade proof.
4. **Vendor category coverage is 47.9%.** The vendor_cat field (Private/Public/Foreign/Individual) is half-empty on the source file. Rows without a category still got TAG:Verified — justified by CR presence — but scoring nuance is lost.
5. **No OWN assignment.** Like Phase 1, owner routing is a human decision; recommend SRC:Vendor + TAG:HighValue → Ragheed, rest → round-robin team.
