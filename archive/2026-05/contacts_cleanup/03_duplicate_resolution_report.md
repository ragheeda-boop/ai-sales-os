# Duplicate Resolution Report

**Dedup key**: normalized Saudi mobile phone (`+9665XXXXXXXX`)
**Strategy**: first occurrence wins as the anchor; subsequent matches merged into it with richest-data-wins per field.

---

## Headline numbers

| Metric | Count |
|---|---|
| Input rows | 1,122 |
| Rejected (no valid Saudi mobile) | 155 |
| Survivors entering dedup | 967 |
| **Duplicate rows merged** | **31** |
| **Unique contacts in master** | **936** |

Net reduction: 1,122 → 936 (**−16.6%**). The vast majority of shrinkage comes from the phone filter (155 rejections) rather than dedup (31 merges), which says the source was already mostly unique at the row level — but had heavy noise at the value level (rejections).

---

## What the duplicate rows looked like

### Pattern 1 — Tracking-code clones (8 rows on a single phone)

Eight rows shared phone `+966544555684` and only differed in a code prefix on the name:

```
0401-115 صكوك التطوير العقاري
0401-174 صكوك التطوير العقاري
0401-189 صكوك التطوير العقاري
0401-197 صكوك التطوير العقاري
0401-201 صكوك التطوير العقاري
0401-203 صكوك التطوير العقاري
0401-208 صكوك التطوير العقاري
0401-214 صكوك التطوير العقاري
0401-751 صكوك التطوير العقاري
```

All nine rows represent the same entity (الهيئة العامة للعقار / صكوك التطوير). Resolution: cleaned name (strip code prefix → `صكوك التطوير العقاري`), one surviving row, labels merged.

### Pattern 2 — Near-duplicates with whitespace / spelling drift

Same entity, two spellings:
```
شركة أريب روابي أبحر العقارية شخص  واحد  (double space)
شركة أريب روابي أبحر العقارية شخص واحد   (single space)
→ merged on phone +966549433322
```

### Pattern 3 — Same phone, genuinely different people

This is the dangerous class. Example — phone `+966547076141` linked to:
```
Ashraf Kamel
Ahood Alfahd
```
Two clearly-different names on the same number. The pipeline merged them (anchor = Ahood Alfahd, first occurrence) but **this is a data issue, not a true duplicate.** See "Action required" below.

---

## Complete merge log (30 records)

Full list saved in `_summary.json → merge_log_sample`. Top hotspots:

| Phone | Merged into | Merge count |
|---|---|---|
| `+966544555684` | صكوك التطوير العقاري | 8 |
| `+966550222222` | شركة روابي التلال للتطوير العقاري | 3 |
| `+966503404021` | خالد بن عبدالله بن عيسى المرشد | 2 |
| `+966554477612` | شركة دوم التطوير العقارية | 2 |
| `+966547076141` | Ahood Alfahd (⚠️ not a real duplicate) | 1 |
| `+966560062200` | Basma Adel Bushank | 1 |
| others | — | 14 |

---

## Action required — suspected data issues

Three phone numbers have **more than 2 rows merged** with non-identical names that don't share an obvious parent entity. These are likely shared office numbers, not true duplicates:

1. **`+966550222222`** — 3 different company names merged. This number pattern (six 2's) is almost certainly a placeholder/test number.
2. **`+966544555684`** — 9 rows, all tracking codes of the same developer. Legitimate merge.
3. **`+966547076141`** — `Ashraf Kamel` vs `Ahood Alfahd`. Different people sharing a line or a data-entry error.

**Recommendation**: spot-check these three phones in Apollo / original source. If they're real shared lines, split back into separate contacts with distinct names and tag them `Smart:Shared-Line` so future campaigns know not to WhatsApp them twice in one day.

---

## Dedup rules applied (for auditability)

1. **Key**: `normalize_phone()` output. Email is **not** used as a dedup key because only 11% of rows have one.
2. **Anchor**: first row with a given phone becomes the master record.
3. **Name choice**: the longer, non-code-prefixed name wins (avoids `0401_189 صكوك…` beating `صكوك التطوير العقاري`).
4. **Organization**: richer (longer) value wins.
5. **Email**: first non-empty wins; never overwritten once set.
6. **Labels**: unioned across all merged rows — no information loss.
7. **Notes**: longer value wins.
8. **Extra phones** detected in multi-phone cells (e.g. `966A ::: 966B`) are appended into `Notes` as `Additional phones: …`.
