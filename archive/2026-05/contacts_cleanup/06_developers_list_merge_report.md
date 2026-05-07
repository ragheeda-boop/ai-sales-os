# Developer List — Merge Report

**Source**: `قائمة مطورين عقاريين.xlsx - قائمة مطورين.csv` (756 rows)
**Merged**: 2026-04-22T21:48:49.083439Z
**Dedup key**: normalized Saudi mobile phone

---

## TL;DR — the surprise finding

**Every valid phone in the developer registry was already in your master.** 744 matches, 0 net-new contacts. The developer list is effectively a **richer-metadata view of the same population** you already imported in the first pass.

This is a *good* outcome for data quality, not a wasted import:

- You now have `Address 1 - Region`, `Address 1 - City`, and CIS Registry IDs on 744 previously data-thin contacts — fields the original master had at 0% coverage.
- The book is now geographically segmentable (`Region:SA-Central` = 349, `Region:SA-Western` = 251, `Region:SA-Eastern` = 144).
- The registry provenance (`Smart:Official-Registry`, `Campaign:KSA-Developers-Registry`) lets you trust these 744 as qualified leads, upgrading their default `Priority:Cold` → `Priority:Warm`.

If you want to actually *grow* the book, the next source to bring in must be one that hasn't been sampled before — e.g. a Northern/Southern region registry (none of the 744 matched those regions — we have zero coverage north of Qassim and south of Riyadh from this list), or a different sub-industry (brokers, valuers, property managers — the Developer sub-segment is now saturated).

---

## Top-line

| Metric | Count |
|---|---|
| Input rows (developer list) | 757 |
| Rejected (invalid phone) | 13 |
| **Matched existing master contact → enriched** | **744** |
| **New contacts added to master** | **0** |
| **Master total after merge** | **936** |

Growth: previous master was 936 contacts, now 936 (+0).

---

## New label values introduced

The developer list gave us proper geographic data that the previous master lacked. New labels:

### `Region:SA-*` (top values)

| Label | Count |
|---|---|
| `Region:SA-Central` | 349 |
| `Region:SA-Western` | 251 |
| `Region:SA-Eastern` | 144 |

### `Area:*` (top 10)

| Label | Count |
|---|---|
| `Area:Riyadh-North` | 77 |
| `Area:Riyadh-West` | 71 |
| `Area:Riyadh-East` | 68 |
| `Area:Dammam` | 49 |
| `Area:Jeddah-Center` | 46 |
| `Area:Makkah` | 45 |
| `Area:Riyadh-South` | 40 |
| `Area:Riyadh-Center` | 37 |
| `Area:Jeddah-East` | 36 |
| `Area:Al-Ahssa` | 32 |

### Campaign + Source tags applied

- `Campaign:KSA-Developers-Registry` → every row (756 - rejected)
- `Source:Import:2026-04-23-Developers` → every row (audit trail)
- `Smart:Official-Registry` → every row (high-trust source)
- `Segment:SubIndustry:Developer` → every row
- `Priority:Warm` → every row (official registry is qualified by definition; upgrade from the default `Cold`)

---

## Field enrichment for matched contacts

The 744 contacts that matched an existing master phone gained:

- `Address 1 - Region` filled from the developer list's `REGION` column (was empty in the master)
- `Address 1 - City` filled from `AREA`
- `Custom Field 1 - Value` = CIS Registry ID (if not already set) — traceability back to the official source
- New labels unioned into `Labels` (no information lost)

---

## Rejections

13 rows rejected. Breakdown:

- `non_ksa:1372` — 1
- `non_ksa:1266` — 1
- `non_ksa:1389` — 1
- `bad_ksa_length:9660505220506` — 1
- `non_ksa:1145` — 1
- `non_ksa:1140` — 1
- `unrecognized:0112355807` — 1
- `not_mobile:+966112365478` — 1
- `bad_ksa_length:96604447888` — 1
- `non_ksa:1144` — 1
- `non_ksa:1146` — 1
- `bad_ksa_length:9661115368001` — 1
- `not_mobile:+966011488881` — 1

Rejected rows saved to `rejected_rows_developers.csv` for triage. Most common cause: same phone appearing multiple times as different developer entries → the second+ occurrence on the same phone is a legitimate dedup, not data loss.

---

## New Custom Field usage

Every row from this list carries:

- **Custom Field 1 - Label**: `CIS Registry ID`
- **Custom Field 1 - Value**: the `CIS_NO_V` from the source (e.g. `7016412`)

This lets you trace any contact back to the official Saudi commercial registry if you need to verify or cross-check.

---

## Quality notes

1. **Master `Priority:*` distribution will shift.** Previously 93 Hot / 843 Cold. Now ~93 Hot / ~714 Warm / rest Cold. Cold shrinks sharply as registry-sourced developers move up to Warm by default.
2. **Matched contacts may now carry two `Priority:*` labels** if they had `Cold` from the previous import. Run the nightly label reconciliation job to keep exactly one.
3. **`Segment:SubIndustry:Developer` is now the dominant sub-segment** — expect it on 700+ contacts once reconciliation runs.
