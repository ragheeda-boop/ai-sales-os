# Phase 1 Cleanup Report

**Source**: `google_contacts_master_compact.csv`  (3339 rows)
**Output**: `google_contacts_master_phase1.csv`  (3339 rows)
**Generated**: 2026-04-23

## Summary of changes

| Layer | Action | Rows affected |
|---|---|---|
| PRI  | conflicts resolved (Hot > Warm > Cold) | **715** |
| PRI  | backfilled (was missing) | 0 |
| CH   | backfilled | **923** |
| STG  | backfilled (all default to STG:New) | **3339** |
| KIND | classified (Person / Company / Shared) | **3339** |
| CITY | remapped to canonical Arabic | **805** |
| CITY | already canonical | 2290 |
| CITY | duplicate CITY labels dropped | 2 |

## KIND distribution

| KIND | Count | % |
|---|---|---|
| KIND:Person | 190 | 5.7% |
| KIND:Company | 2999 | 89.8% |
| KIND:Shared | 150 | 4.5% |

## CITY — unique values after normalization

**Before**: 170 unique CITY labels (mixed AR/EN, with suburb splits).
**After**:  127 unique CITY labels (Arabic canonical).

### Top 20 canonical cities

| City | Count |
|---|---|
| `CITY:الرياض` | 1176 |
| `CITY:جدة` | 502 |
| `CITY:مكة-المكرمة` | 199 |
| `CITY:الدمام` | 145 |
| `CITY:المدينة-المنورة` | 110 |
| `CITY:الخبر` | 109 |
| `CITY:الأحساء` | 74 |
| `CITY:الطائف` | 61 |
| `CITY:حائل` | 57 |
| `CITY:بريدة` | 52 |
| `CITY:جازان` | 45 |
| `CITY:أبها` | 43 |
| `CITY:تبوك` | 40 |
| `CITY:القطيف` | 38 |
| `CITY:خميس-مشيط` | 29 |
| `CITY:الخرج` | 27 |
| `CITY:الجبيل` | 24 |
| `CITY:حفر-الباطن` | 23 |
| `CITY:نجران` | 19 |
| `CITY:عنيزة` | 14 |

## CITY remapping table (old → new)

Only remapped entries are shown. Entries not listed here were already canonical.

| Old label | New label | Rows |
|---|---|---|
| `CITY:Riyadh-West` | `CITY:الرياض` | 69 |
| `CITY:Riyadh-North` | `CITY:الرياض` | 67 |
| `CITY:Riyadh-East` | `CITY:الرياض` | 67 |
| `CITY:Dammam` | `CITY:الدمام` | 48 |
| `CITY:Jeddah-Center` | `CITY:جدة` | 45 |
| `CITY:Makkah` | `CITY:مكة-المكرمة` | 45 |
| `CITY:Riyadh-South` | `CITY:الرياض` | 39 |
| `CITY:Jeddah-East` | `CITY:جدة` | 36 |
| `CITY:Riyadh-Center` | `CITY:الرياض` | 35 |
| `CITY:Jeddah-West` | `CITY:جدة` | 32 |
| `CITY:Al-Ahssa` | `CITY:الأحساء` | 31 |
| `CITY:Qatif-and-Jubail` | `CITY:القطيف` | 28 |
| `CITY:Alkhobar` | `CITY:الخبر` | 26 |
| `CITY:Al-Madinah` | `CITY:المدينة-المنورة` | 24 |
| `CITY:Jazan-and-Najran` | `CITY:جازان` | 21 |
| `CITY:Asir` | `CITY:أبها` | 20 |
| `CITY:Northern` | `CITY:حائل` | 18 |
| `CITY:Tuwaiq` | `CITY:الرياض` | 18 |
| `CITY:الهفوف` | `CITY:الأحساء` | 18 |
| `CITY:Qaseim` | `CITY:بريدة` | 14 |
| `CITY:Tabuk` | `CITY:تبوك` | 14 |
| `CITY:ابها` | `CITY:أبها` | 13 |
| `CITY:بريده` | `CITY:بريدة` | 12 |
| `CITY:Taif` | `CITY:الطائف` | 11 |
| `CITY:Hafir-Al-Batin` | `CITY:حفر-الباطن` | 8 |
| `CITY:عنيزه` | `CITY:عنيزة` | 7 |
| `CITY:الاحساء` | `CITY:الأحساء` | 7 |
| `CITY:بيشه` | `CITY:بيشة` | 5 |
| `CITY:المبرز` | `CITY:الأحساء` | 5 |
| `CITY:الباحه` | `CITY:الباحة` | 4 |
| `CITY:Central-Private` | `CITY:الرياض` | 3 |
| `CITY:ينبع-الصناعية` | `CITY:ينبع` | 3 |
| `CITY:صبياء` | `CITY:صبيا` | 2 |
| `CITY:الأطاولة` | `CITY:الاطاولة` | 2 |
| `CITY:العيون` | `CITY:الأحساء` | 2 |
| `CITY:الدرعيه` | `CITY:الدرعية` | 1 |
| `CITY:أبو-عريش` | `CITY:ابو-عريش` | 1 |
| `CITY:قياء` | `CITY:قيا` | 1 |
| `CITY:الجفر` | `CITY:الأحساء` | 1 |
| `CITY:الطرف` | `CITY:الأحساء` | 1 |
| `CITY:شرورة` | `CITY:شروره` | 1 |

## Validation

**PASS** — every row has exactly one PRI, one STG, one CH, one KIND, and no duplicate labels.

## Exceptions (KIND:Shared — could not classify confidently)

Total: **150** rows flagged as `KIND:Shared`.

These are rows with a single ambiguous name (no last name, no role/seniority label, no company keyword). They are not blockers — Shared is a legitimate bucket — but they are the first candidates for Phase 2 Apollo `people_match` enrichment to confirm whether a real Person sits behind the phone.

Full list: `10_phase1_exceptions.csv` (150 rows).

Sample (first 10):

| First Name | Last Name | Phone | Email |
|---|---|---|---|
| Abdulrhman |  | `+966553230004` | info@progmed.sa |
| Ac.ali Hassan / 2 |  | `+966547280657` |  |
| Afnan Aljehani COL |  | `+966555680200` |  |
| Alaa Pro Fm |  | `+966537650188` |  |
| ALJ Oil Hassan Bogari Abo Talal |  | `+966505515439` |  |
| Amr Bawzir | Managing Partner | `+966555618425` | amr@streams.sa |
| Bandar Hasanain | Vice President - Adm | `+966582461049` | business@almabani.com |
| Eng Islam |  | `+966540044821` | islam_hafez@lasetech.com |
| Haitham Mohammed Majdi |  | `+966559908919` |  |
| Khader💛🖤 |  | `+966546599377` |  |

## Risks still remaining after Phase 1

1. **KIND:Shared is still the largest bucket** — single-name rows that could be persons, companies, or shared lines. Apollo `people_match` enrichment is the only way to resolve these at scale. Plan: feed the Shared list into `apollo_prospecting` to verify-or-promote.
2. **96% of rows still have no Last Name.** Phase 1 didn't fix the underlying name-shape problem — it only labeled it. Personalization templates will still fall back to company name or generic Arabic greeting until Phase 2 enrichment runs.
3. **Role / Seniority coverage is still 2.7%.** Until we enrich, decision-maker routing cannot fire on 97% of the book.
4. **STG:New is a blanket default.** No real stage tracking exists yet — every row is 'new'. First real stage transitions will happen only when the WhatsApp queue writes back engagement (Phase 2).
5. **No OWN layer was populated.** Phase 1 preserves any existing Owner: labels, but owner assignment itself is an operator task — not a data transformation. Recommend assigning owners by SRC layer (SRC:Muqawil → Ibrahim, SRC:EO → Ragheed, etc.) in a follow-up pass.
6. **Email coverage is 75.4%** — the other ~25% will be WA-only contacts. The CH:WA label is correct for them, but any sequence that expects email will skip them. This is an execution design constraint, not a data bug.
7. **CITY canonical list has some edge cases** — a few single-row cities remain unchanged (no English variant existed to collapse). These are either legitimate rare villages or typos; Phase 2 should add a fuzzy-match pass against the official KSA city list.
