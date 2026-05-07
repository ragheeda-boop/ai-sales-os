# ICP Filtering Strategy — Muqawil Suppliers Dataset

**Dataset:** 3,789 suppliers from muqawil.org
**Date:** 2026-05-04
**Context:** Suppliers are material manufacturers/distributors in Saudi Arabia — upstream vendors for construction projects.

---

## 1. High-Value Industries (by Activity)

### Tier 1 — Direct ICP Match (Construction + Heavy Manufacturing)
These activities represent core construction material suppliers — highest commercial value for MUHIDE:

| Activity Keyword | Records | Rationale |
|------------------|---------|-----------|
| `الخرسانة والاسمنت والجص` (concrete/cement/gypsum) | 988 | Core building materials — every project needs them |
| `الحديد القاعدي والصلب` (steel/iron) | 228 | Rebar, structural steel — high-volume purchases |
| `المنتجات المعدنية الانشائية` (structural metals) | 492 | Metal frameworks, roofing, beams |
| `منتجات المعادن المشكلة` (formed metals) | 220 | Metal fabrication for construction |
| `المنتجات الطفلية الانشائية` (clay/construction ceramics) | 25 | Bricks, tiles — direct construction supply |
| `منتجات ومشغولات النجارة... البناء` (construction carpentry) | 73 | Doors, frames, formwork |
| `قطع وتشكيل وصقل الاحجار` (stone cutting) | 145 | Marble, granite — finishing materials |
| `الزجاج والمنتجات الزجاجية` (glass) | 130 | Windows, facades, glazing |
| `المحركات والمولدات... الكهرباء` (electrical equipment) | 133 | MEP supplies — electrical installations |

**Total Tier 1 (industry): ~2,434 records**

### Tier 2 — Adjacent Value (Industrial + B2B Services)
These are suppliers to the construction ecosystem or adjacent industries:

| Activity Keyword | Records | Rationale |
|------------------|---------|-----------|
| `المنتجات اللدائنية` (plastic products) | 445 | Pipes, insulation, fittings |
| `الاثاث` (furniture) | 174 | Office/commercial furniture — indirect |
| `الصهاريج والخزانات` (tanks/tanks) | 48 | Water tanks, storage — construction-adjacent |
| `المضخات والضواغط والصنابير` (pumps/valves) | 51 | Plumbing/HVAC components |
| `معدات الاضاءة الكهربائية` (lighting) | 34 | Electrical finishing |
| `الدهانات والورنيشات` (paints/varnish) | 37 | Finishing materials |
| `اللدائن والمطاط` (plastics/rubber raw) | 28 | Raw materials supplier |
| `اسلاك وكابلات` (wires/cables) | 17 | Electrical infrastructure |
| `معدات التعدين والتشييد` (mining/construction equip) | 15 | Heavy equipment |

**Total Tier 2 (industry): ~849 records**

### Tier 3 — Low Relevance
- `المنتجات الكيميائية` (chemicals) — niche industrial
- `الاجهزة الكهربائية المنزلية` (home appliances) — retail, not B2B construction
- `الصابون والمنظفات` (cleaning products) — FMCG, unrelated to construction
- Any activity not matching above keywords

---

## 2. City Prioritization (Saudi B2B Reality)

### Tier 1 Cities (Major Industrial Hubs)
| City | Records | Rationale |
|------|---------|-----------|
| الرياض | 1,122 | Capital, HQ of most contractors, highest project density |
| الدمام | 526 | Eastern Province hub, oil/gas construction ecosystem |
| جدة | 444 | Western gateway, Red Sea projects, port access |
| الجبيل | 141 | Industrial city — petrochemical/industrial construction |
| الخبر | 46 | Eastern business corridor, near Dammam |
| ينبع | 51 | Industrial city — western industrial hub |
| الظهران | 11 | Aramco ecosystem, high-value projects |

**Total Tier 1 (city): ~2,341 records**

### Tier 2 Cities (Regional Centers)
| City | Records | Rationale |
|------|---------|-----------|
| خميس مشيط | 97 | Southern commercial hub |
| المدينة المنورة | 87 | Pilgrimage infrastructure projects |
| مكة المكرمة | 56 | Pilgrimage mega-projects |
| بريدة | 61 | Qassim region center |
| الاحساء | 58 | Agricultural/industrial mix |
| الطائف | 30 | Red Sea development zone |
| تبوك | 22 | NEOM supply chain |
| حائل | 34 | Northern logistics hub |
| نجران | 23 | Southern development |
| القطيف | 26 | Eastern oil region |
| الخرج | 108 | Riyadh suburb, industrial zone |

**Total Tier 2 (city): ~603 records**

### Tier 3 Cities (All Others)
Remaining 80+ smaller towns and villages — ~845 records. Low project density, mostly local suppliers.

---

## 3. Company Size Proxy

Muqawil doesn't provide employee count. Use these proxy signals from scraped data:

| Signal | How to Measure | Threshold |
|--------|---------------|-----------|
| **Product breadth** | Count of pipe-delimited products | ≥3 products = likely medium+ |
| **Activity breadth** | Count of pipe-delimited activities | ≥2 activities = diversified operations |
| **Specialist category** | `primary_specialist_name` diversity | Multiple categories = larger operation |
| **Corporate email** | Domain is company website (not Gmail/Yahoo) | Corporate = likely formalized business |

---

## 4. Email Quality Segmentation

| Type | Domains | Count | % of Total | Quality |
|------|---------|-------|------------|---------|
| **Corporate** | Company-specific domains (e.g., `@almajdouie.com`) | 1,629 | 43.0% | High — verified business |
| **Personal** | Gmail, Yahoo, Hotmail, Outlook, Live, etc. | 1,838 | 48.5% | Medium — real but less professional |
| **Missing** | Empty or "nan" | 317 | 8.4% | Low — no direct contact |
| **Invalid** | Malformed | 5 | 0.1% | None |

**Corporate email boost:** +1 tier for corporate domains when industry+city are borderline.

---

## 5. Tier Definitions (Combined Scoring)

### Tier 1 — High Priority (Est. ~900–1,100 records)

**Must meet ALL of:**
- Industry: Any Tier 1 activity keyword
- City: Any Tier 1 city
- Has email (corporate or personal)

**Examples:**
- Steel supplier in Dammam with corporate email
- Concrete manufacturer in Riyadh
- Glass factory in Jeddah

**Action:** Immediate Notion sync, Apollo enrichment, priority outreach.

### Tier 2 — Medium Priority (Est. ~1,200–1,500 records)

**Must meet ANY TWO of:**
- Industry: Tier 1 activity **OR** Tier 2 activity
- City: Tier 1 city **OR** Tier 2 city
- Has corporate email

**Examples:**
- Plastic pipes supplier in Riyadh (Tier 2 industry + Tier 1 city)
- Furniture maker in Riyadh (Tier 2 industry + Tier 1 city)
- Concrete supplier in small town (Tier 1 industry + Tier 3 city)
- Steel supplier in Jeddah with personal email (Tier 1 industry + Tier 1 city, email quality lowers it)

**Action:** Sync to Notion, enrich later, batch outreach after Tier 1 exhausted.

### Tier 3 — Low Priority (Est. ~1,200–1,500 records)

**Everything else:**
- Tier 3 industries regardless of location
- Tier 3 cities even with Tier 1 industry
- No email + weak signals

**Action:** Archive in Notion, do not actively pursue. Re-evaluate if pipeline needs volume.

---

## Tier Count Estimates

| Tier | Est. Records | % of Total | Description |
|------|-------------|------------|-------------|
| **Tier 1** | ~1,000 | ~26% | Construction/heavy manufacturing in major hubs |
| **Tier 2** | ~1,300 | ~34% | Adjacent industries OR secondary cities |
| **Tier 3** | ~1,489 | ~40% | Low relevance, small towns, no contact info |

---

## Implementation Notes

1. **Pipeline sync order:** Tier 1 → Tier 2 → Tier 3. Sync only Tier 1 first to Notion.
2. **Apollo matching:** Prioritize Tier 1 records for Apollo cross-referencing (find same companies on Apollo for richer data).
3. **Email validation:** Corporate emails get immediate value; personal emails should be validated before outreach (higher bounce risk).
4. **Dedup first:** 1.8% dupe rate (68 records) — clean before tier assignment.
5. **Re-scoring quarterly:** Update tier assignments as market conditions and project pipelines shift.
