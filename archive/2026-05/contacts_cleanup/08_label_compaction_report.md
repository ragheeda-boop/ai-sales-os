# Label Compaction Report

**Rows processed**: 3339
**Unique labels before**: 232  →  **after**: 218
**Total label instances before**: 52,440  →  **after**: 31,011
**Avg labels per contact before**: 15.7  →  **after**: 9.3

## Top 40 labels AFTER compaction

| Label | Count |
|---|---|
| `* myContacts` | 3339 |
| `PRI:Warm` | 2706 |
| `CH:WA` | 2416 |
| `IND:Construction` | 1725 |
| `SRC:Muqawil` | 1703 |
| `SUB:Contractor` | 1703 |
| `TAG:Saudi` | 1556 |
| `TAG:Official` | 1430 |
| `REG:Central` | 1379 |
| `SCR:ST` | 1286 |
| `PRI:Cold` | 1137 |
| `REG:Western` | 992 |
| `CITY:الرياض` | 889 |
| `IND:Engineering` | 717 |
| `SRC:EO` | 717 |
| `SUB:Engineering-Office` | 717 |
| `IND:Real Estate` | 715 |
| `SRC:Developers` | 714 |
| `SUB:Developer` | 714 |
| `TAG:Classified` | 543 |
| `REG:Eastern` | 452 |
| `CITY:جدة` | 396 |
| `SCR:LT` | 299 |
| `PRI:Hot` | 211 |
| `REG:Southern` | 162 |
| `CITY:مكة-المكرمة` | 157 |
| `TAG:NonSaudi` | 144 |
| `SCR:HT` | 120 |
| `CITY:الدمام` | 97 |
| `CITY:المدينة-المنورة` | 86 |
| `REG:Northern` | 83 |
| `CITY:الخبر` | 83 |
| `CITY:Riyadh-West` | 69 |
| `CITY:Riyadh-North` | 67 |
| `Seniority:Decision Maker` | 67 |
| `CITY:Riyadh-East` | 67 |
| `CITY:الطائف` | 50 |
| `CITY:Dammam` | 48 |
| `CITY:Jeddah-Center` | 45 |
| `CITY:Makkah` | 45 |

## Dropped labels (exact-match)

- `Action:WhatsApp`  (3339 rows)
- `Region:SA`  (3339 rows)
- `Smart:Muqawil-Pipeline`  (1703 rows)
- `Source:Existing`  (3339 rows)
- `Status:New`  (3339 rows)

## Dropped by prefix

- `Segment:Industry:*`  (3134 instances)
- `Campaign:*`  (3236 instances)

## Full rename map

### Exact renames
- `Source:Import:2026-04-23-Contractors` → `SRC:Muqawil`
- `Source:Import:2026-04-23-EO` → `SRC:EO`
- `Source:Import:2026-04-23-Developers` → `SRC:Developers`
- `Smart:Official-Registry` → `TAG:Official`
- `Smart:Saudi-Contractor` → `TAG:Saudi`
- `Smart:Non-Saudi-Contractor` → `TAG:NonSaudi`
- `Smart:Classified-Contractor` → `TAG:Classified`
- `Smart:Script-WA-HT-01` → `SCR:HT`
- `Smart:Script-WA-ST-01` → `SCR:ST`
- `Smart:Script-WA-LT-01` → `SCR:LT`
- `Preferred-Channel:WhatsApp` → `CH:WA`
- `Preferred-Channel:Email` → `CH:Email`
- `Preferred-Channel:Call` → `CH:Call`

### Prefix renames
- `Segment:SubIndustry:*` → `SUB:*`
- `Region:SA-*` → `REG:*`
- `Industry:*` → `IND:*`
- `Area:*` → `CITY:*`
- `Priority:*` → `PRI:*`
