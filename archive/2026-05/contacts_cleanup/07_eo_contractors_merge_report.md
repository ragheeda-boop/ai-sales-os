# Engineering Offices + Contractors — Merge Report

**Sources**:
- `مكاتب هندسية  - Sheet1.csv` — Engineering Offices (EO), 759 rows
- `مقاولين.csv` — Contractors (Muqawil pipeline), 1,717 rows

**Merged**: 2026-04-22T21:54:14.622473Z
**Dedup key**: normalized Saudi mobile phone
**Master before**: 936 rows → **Master after**: **3339** rows (net +2403)

---

## Top-line

| Source | Input | Rejected | Matched (enriched) | New (added) |
|---|---|---|---|---|
| Engineering Offices | 760 | 15 | **35** | **710** |
| Contractors | 1717 | 7 | **17** | **1693** |
| **Combined** | 2477 | 22 | **52** | **2403** |

---

## Why this merge matters

Unlike the developer registry (100% overlap with the existing master), these two
sources bring genuinely new populations:

- **Engineering Offices** — 710 net-new contacts in a sub-industry the book
  had almost zero coverage of before (~22 Construction + near-zero pure Engineering).
- **Contractors (Muqawil)** — 1693 net-new contacts from an official KSA
  contractor registry, **including Northern and Southern region coverage** that
  the master lacked entirely until now.

This is the first time the book has meaningful geographic spread outside
Riyadh / Jeddah / Eastern.

---

## Geographic coverage gained

### Engineering Offices — `Region:SA-*`

| Label | Count |
|---|---|
| `Region:SA-Central` | 324 |
| `Region:SA-Western` | 218 |
| `Region:SA-Southern` | 75 |
| `Region:SA-Eastern` | 71 |
| `Region:SA-Northern` | 45 |

### Contractors — `Region:SA-*` (includes previously-missing Northern + Southern)

| Label | Count |
|---|---|
| `Region:SA-Central` | 746 |
| `Region:SA-Western` | 535 |
| `Region:SA-Eastern` | 241 |
| `Region:SA-Southern` | 89 |
| `Region:SA-Other` | 61 |
| `Region:SA-Northern` | 38 |

Combined with the developer-list regions (Central 349 / Western 251 / Eastern 144),
the master now has segmentable geography across all five KSA regions for the
first time.

---

## Contractor-specific metadata preserved

### Priority tiers (from Muqawil pipeline — file-authoritative, overrides default Cold)

| Priority | Count | Label applied |
|---|---|---|
| P2 - Medium | 1291 | `Priority:Warm` |
| P3 - Low | 299 | `Priority:Cold` |
| P1 - High | 120 | `Priority:Hot` |

### Script variants (for Channel Router → Decision #39)

| Variant | Count |
|---|---|
| `Smart:Script-WA-ST-01` | 1291 |
| `Smart:Script-WA-LT-01` | 299 |
| `Smart:Script-WA-HT-01` | 120 |

### Contractor type distribution

| Type | Count |
|---|---|
| مقاول سعودي | 1563 |
| مقاول غير سعودي | 144 |
| مهتم - منشأة | 3 |

---

## New label values introduced

- `Industry:Engineering` + `Segment:SubIndustry:Engineering-Office` (new sub-industry)
- `Industry:Construction` + `Segment:SubIndustry:Contractor` (expands existing Construction from 22 → ~1710)
- `Preferred-Channel:WhatsApp` on both sets — feeds directly into the AI Sales OS Channel Router (Decision #38/#39)
- `Smart:Muqawil-Pipeline` — traceability back to the Muqawil official registry
- `Smart:Script-WA-*` — pre-existing outreach variant from the Muqawil pipeline (preserved for future execution)
- `Smart:Saudi-Contractor` / `Smart:Non-Saudi-Contractor`
- `Smart:Classified-Contractor` — has a Classification Grade from MOMRA/Muqawil

---

## Enrichment applied to matched contacts

- CR Number → `Custom Field 1` (traceability back to Saudi commercial registry / Muqawil membership)
- Muqawil profile URL → `Website 1 - Value` (Contractors only)
- `Address 1 - Region` / `Address 1 - City` backfilled where master was empty
- Muqawil-assigned priority tier supersedes any prior default `Priority:Cold`

---

## Rejections

| Source | Rejected | Breakdown |
|---|---|---|
| EO | 15 | `bad_ksa_length:96650477753`=2; `unrecognized:50540968`=1; `unrecognized:58283555`=1; `bad_ksa_length:966554414`=1; `bad_ksa_length:966555424`=1; `non_ksa:1141`=1; `unrecognized:50475764`=1; `unrecognized:56668984`=1; `bad_ksa_length:9665050781531`=1; `unrecognized:50412379`=1; `no_valid_phone`=1; `bad_ksa_length:96656444117`=1; `unrecognized:50012653`=1; `unrecognized:54289844`=1 |
| Contractors | 7 | `unrecognized:0966568222044`=1; `unrecognized:05045459119`=1; `unrecognized:05697587666`=1; `unrecognized:05595666163`=1; `unrecognized:05480599118`=1; `unrecognized:05434686140`=1; `unrecognized:0966558448147`=1 |

Full rejection list in `rejected_rows_eo_contractors.csv`.

---

## Downstream actions (recommended)

1. **Activate the Channel Router** (Decision #39) — every EO and Contractor now
   carries `Preferred-Channel:WhatsApp`. These contacts must be routed through
   the WhatsApp queue export, NOT the Apollo email pipeline.
2. **Pipeline Orchestrator** (Decision #38) — mark all `Source:Import:2026-04-23-EO`
   and `Source:Import:2026-04-23-Contractors` records with `Primary Pipeline = EO`
   or `Primary Pipeline = Contractor` respectively so `auto_tasks` and `auto_sequence`
   skip them (the orchestration guards are already in place).
3. **Priority-aware outreach sequencing** — P1 Contractors (120) should go first
   with the script variant they were pre-assigned; P2 (1,296) second; P3 (301)
   only after P1/P2 finish.
4. **Northern + Southern opportunity** — 127 contacts in previously-uncovered
   regions. Worth a dedicated campaign — these are accounts the sales book had
   zero reach into 24 hours ago.
