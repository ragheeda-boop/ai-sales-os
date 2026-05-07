# DELIVERABLE 2 — Full Collateral Registry

## Package summary

- **Package:** `Marketing Collateral – Sales & CS Use (2026)-20260423T141555Z-3-001.zip`
- **Files total:** 26
- **Text-bearing files analyzed:** 21 (5 logo/image files have no text)
- **Languages:** 8 pure-EN, 9 pure-AR, 2 bilingual DOCX, 1 bilingual PDF deck, 1 bilingual deck, 1 brand guidelines PDF
- **File types:** 2 PPTX, 16 PDF, 2 DOCX, 3 PNG, 1 SVG, 2 logo PNG variants
- **Primary use:** Sales + CS enablement
- **Cross-file consistency:** High — all assets share tagline, problem statements, trust stack, and contact numbers.

## Group 1 — Pitch Decks (governing commercial narrative)

| File | Language | Slides | Audience | Purpose | Reusability |
|------|----------|--------|-----------|----------|-------------|
| `Pitch Decks/MUHIDE Platform (April 2026).pptx` | EN | 22 | Customers & Partners — deck for mid-senior stakeholder meetings | Full pitch: About → Problem (6 pains + 77K court cases + SAR 7B) → Solution (4-layer architecture) → How it works (DAP + KYB + TCI) → Business model (5-tier pricing) → Stakeholder benefits → Vision 2030 alignment | **As-is** — this IS the canonical deck. Do not edit without cross-checking with the Arabic version. |
| `Pitch Decks/Muhide Presentation - AR - 2026.pptx` | AR | 17 (abridged) | Same audience, Arabic KSA market | Same narrative in Arabic. Slightly abridged (no business-model / pricing slides — likely because Arabic audience gets pricing in follow-up) | **As-is** for delivery; needs the missing business-model slide ported from EN version before next-cycle re-issue. Flag as minor gap. |

**Governing extracts:**
- Category: "Unified Trade Ecosystem" / "المنظومة التجارية الموحدة"
- Tagline: "Trust in Every Transaction" / "ثقة في كل عملية"
- Owner: RATL Technology (Saudi company)
- Launch: April 2025
- Board: H.E. Dr. Ghassan Al Sulaiman (Chairman), Dr. Mansour Al Hussaini (Founder), Hashim Al Hussaini (CEO/Co-Founder), Bandar Al Sulaiman, Ghassan Amoudi
- Scale proof: 300+ customers; 180 days to build partnership network
- Problem anchor: 77K MOJ commercial court cases in 2025; SAR 7B case value
- 4-layer architecture: L1 Authentication (KYB via Wathq) / L2 Legal Governance (unified digital agreement via Nafath) / L3 Ops Governance (DAP: tracking, inspection, acceptance) / L4 TCI & Finance Governance
- Transactions modeled: RFQ → PI → PO → DR → DN → CI
- 5-tier pricing: Growth (SAR 4,750/yr, 50 invoices) → Essential (SAR 10,200, 120) → Pro (SAR 18,000, 240) → Elite (SAR 28,800, 480) → Enterprise (custom)
- Financier benefits: operational risk mitigation, real-time dashboard, Blockchain trade documentation, tap high-risk segments
- Vision 2030 alignment: 6 national-level benefits (governance, SME support, tax avoidance reduction, accountability, digital transformation, credible business ecosystem)

---

## Group 2 — Onboarding Kits (customer-facing activation assets)

### Buyer Onboarding Kit
| File | Language | Asset type | Audience | Purpose | Reusability |
|------|----------|-----------|----------|---------|-------------|
| `Onboarding Kits/Buyer Onboarding Kit/MUHIDE_For_Buyers.pdf` | EN | Single-page flyer | Buyer receiving an invite from their supplier | Persuades the buyer to register for the free Buyer account | **As-is** |
| `Onboarding Kits/Buyer Onboarding Kit/محايد_للمشترين.pdf` | AR | Single-page flyer | Same | Same | **As-is** |
| `Onboarding Kits/Buyer Onboarding Kit/Onboarding Buyers Emails - Final.docx` | EN + AR | Bilingual email template | Supplier → Buyer | Supplier-to-buyer first-touch email. Template slots: [Name], [Registration Link], [Company Name], [Phone] | **As-is** — drop into Sequence family `SEQ_KSA_Buyer_Onboarding_*` |

**Commercial essence:**
- Hook (EN): "STOP CHASING SIGNATURES" is not used here; buyer flyer headline is "YOUR SUPPLIER IS NOW ON MUHIDE — Your orders. Tracked, digital, authenticated."
- Hook (AR): "مورّدك الآن على منصة محايد. طلباتك. رقمية، متتبعة، موثقة."
- Promise: 100% free for buyers, <1 min registration, CST-registered, Wathq-verified
- Target industries explicitly listed: Construction, FMCG, Manufacturing, Healthcare
- 4 buyer value props: Digital orders & invoices / Real-time GPS tracking / Invoice issued post-delivery / Optional procurement financing
- Trust stack: ZATCA compliant, Wathq-verified businesses only, Nafath identity authentication
- CTA: "Register for free" + WhatsApp (0555096314) + call (9200-31-651) + `info@muhide.com`

### RE Developer (Tarmeem) Onboarding Kit
| File | Language | Asset type | Audience | Purpose | Reusability |
|------|----------|-----------|----------|---------|-------------|
| `Onboarding Kits/.../Contractor Flyer.pdf` | EN | Single-page flyer | Contractor receiving an invite from an RE developer | "STOP CHASING SIGNATURES — Deliver your milestone. Get paid. Seamlessly." | **As-is** |
| `Onboarding Kits/.../فلاير المقاولين.pdf` | AR | Single-page flyer | Same | Same | **As-is** |
| `Onboarding Kits/.../Supplier Flyer.pdf` | EN | Single-page flyer | Supplier receiving developer invite | "STOP CHASING PAYMENTS — Deliver your order. Get paid. Seamlessly." | **As-is** |
| `Onboarding Kits/.../فلاير الموردين.pdf` | AR | Single-page flyer | Same | Same | **As-is** |
| `Onboarding Kits/.../Service Provider Flyer.pdf` | EN | Single-page flyer | Service provider (architects, engineers, PM, consultants) | "STOP CHASING SIGN-OFFS — Deliver your service. Get paid. Seamlessly." | **As-is** |
| `Onboarding Kits/.../فلاير مزودي الخدمات.pdf` | AR | Single-page flyer | Same | Same | **As-is** |
| `Onboarding Kits/.../Contractor-Supplier - Seller Email.docx` | EN + AR | Bilingual email template | RE Developer → Contractor / Supplier / Service Provider | "Notice: Official adoption of MUHIDE Platform for Project Delivery Management" — generic enough to use across all three seller categories | **As-is** with minor persona-adaptation notes needed |

**Commercial essence:**
- Contractor sub-segments (from flyer body): Real Estate, Construction, Infrastructure, MEP, Fit-out, Civil Works, Landscaping, Facilities Management
- Supplier sub-segments: Steel, Concrete, Finishing Materials, MEP Supplies, Electrical, Plumbing
- Service Provider sub-segments: Architecture, Engineering, Project Management, Design, Supervision, Consultancy
- Shared 4 value props: Accelerated Digital Acceptance / Full Documentation of Work / Optional ZATCA-compliant auto-invoice / Optional Trade Credit Insurance + Financing + Credibility-that-wins-more-work
- Shared primary angle: "Registered [contractor/supplier/service-provider] receives priority consideration for our upcoming projects"
- Call-out: CTA is "Register now — takes less than 1 minute" with the same WhatsApp + 9200-31-651 channel pack
- Trust angle unique to Tarmeem kit: "Build a verified, authenticated project history recognized by developers. Be the [contractor/supplier/service-provider] they call first."

---

## Group 3 — Financing Flyers (partner-offer layer)

| File | Language | Program partner | Financing type | Terms | Eligibility (key) | Reusability |
|------|----------|------------------|-----------------|--------|--------------------|-------------|
| `Financing Flyers/MUHIDE & SAB financing program.pdf` | EN | SAB (Saudi Awwal Bank) | Payables + Assets Financing | Rate from 11%/yr, 2–4% mgmt fee, 10–20% of turnover, up to 5yr (assets) / 6mo (WC) | SAR 3M–40M annual turnover, 2+ yrs in KSA, Nitaqat Platinum/Green, existing seller relationship | **As-is** — attach to financing-interested accounts with ≥SAR 3M turnover |
| `Financing Flyers/برنامج التمويل لمنصة محايد والأول.pdf` | AR | SAB / Al-Awwal (Arabic name for SAB) | Same program | Same | Same | **As-is** — Arabic version of the SAB flyer |
| `Financing Flyers/برنامج التمويل لمنصة محايد وتأجير.pdf` | AR | Ta'ajeer (تأجير) | Invoice Financing | Up to 10M SAR, 1–12% annual margin, 3% admin, 90% of invoice value | SAR 3M–200M revenue, 1+ yr, SME classification, 15-supplier cap | **As-is** — attach to MUHIDE sellers needing short-term working capital |
| `Financing Flyers/برنامج تمويل الأسطول لمنصة محايد وتأجير.pdf` | AR | Ta'ajeer | Fleet / Vehicle Financing | Up to 10M SAR, 85% financing (15% down), 3yr tenure, 1–12%/yr | No turnover floor/ceiling, 1+ yr age, SAMA SME classification | **As-is** — attach to contractors/logistics sellers expanding fleet |
| `Financing Flyers/برنامج محايد وثمار لتمويل المشتريات.pdf` | AR | Thimar (Sharia-compliant crowdfund) | Purchase Financing (pre-shipment) | Up to 24 months, 1.5–2.5% monthly margin, 3–5 weeks funding cycle | SAR 1M+ annual sales, 2+ yrs, commercial registration, existing supplier history | **As-is** — attach to importers / construction material buyers needing pre-shipment purchase financing |

**Governance rule:** financing is NEVER the opener. It is always the second-conversation offer or the post-discovery value-add. Leading with financing in cold outreach is against the doctrine (GTM memory: "Never lead with financing unless persona is finance-led AND pain is established") and the collateral structure (financing flyers live under a separate folder, not in the Buyer / Seller onboarding kits).

---

## Group 4 — Partners Flyers (add-on services layer)

| File | Language | Program | Purpose | Eligibility | Reusability |
|------|----------|---------|---------|-------------|-------------|
| `Partners Flyers/MUHIDE Trade Credit Insurance Program.pdf` | EN | TCI (unnamed partners) | Protect receivables, enhance financing access, market intelligence on buyers | Min SAR 50M annual turnover for Whole-Turnover policy; Single-Buyer min coverage SAR 3.75M | **As-is** — attach to mid-market+ sellers with receivables concentration risk |
| `Partners Flyers/برنامج محايد لتأمين الائتمان التجاري.pdf` | AR | TCI | Same | Same | **As-is** — Arabic version |
| `Partners Flyers/MUHIDE Inspection & Certification Services.pdf` | EN | SGS (Société Générale de Surveillance) | Physical inspection / Virtual inspection / "Golden Verified Supplier" certification | Any MUHIDE user; preferential terms for platform users | **As-is** — attach to suppliers/contractors where buyer-seller dispute risk is high (new relationships, first shipments, cross-border) |
| `Partners Flyers/خدمات محايد لفحص البضائع.pdf` | AR | SGS | Same | Same | **As-is** — Arabic version |

**Commercial essence:**
- TCI coverage options: Whole-Turnover / Key-Account / Single-Buyer policies
- Partnerships Director contact: Soha Joumaa, 0505676412, soha@muhide.com
- SGS positioning: "Add extra transparency, reduce commercial disputes, boost sales through certified-trusted-supplier status"

---

## Group 5 — Brand Assets

| File | Language | Asset type | Purpose | Reusability |
|------|----------|-----------|---------|-------------|
| `MUHIDE Branding/MUHIDE BRAND GUIDELINES.pdf` | EN | 17-page brand book | Defines logo, colors, typography, collateral standards | **As-is — governing** |
| `MUHIDE Branding/Billingual-logo.svg` | — | Vector logo | Primary bilingual logo for web / print | **As-is** |
| `MUHIDE Branding/Billingual-logo.png` / `Billingual-logo (PNG).png` | — | Raster logo | Same | **As-is** |
| `MUHIDE Branding/Muhide Logo (White)-02.png` | — | White-on-dark logo | For dark backgrounds | **As-is** |

**Governing brand system:**
- Primary colors: `#F57C1E` (orange), `#151214` (black), `#FAFAFA` (off-white)
- Secondary colors: `#CD6A1D`, `#CCC6BA`, `#CD4E1B`, `#403D38`
- Primary EN font: **Viga-Regular**
- Primary AR font: **Geeza Pro-Regular**
- Clear-space rule around logo, bilingual primary usage preferred
- Letterhead / business-card / email-signature / stamp templates included

**Match with existing memory:** `reference_muhide_brand.md` correctly captures `#F57C1E / #151214 / #FAFAFA` and `Viga-Regular / Geeza Pro`. Memory is aligned with collateral.

---

## Risks / ambiguity / duplication / gaps flagged

| Flag | Asset(s) | Note |
|------|----------|------|
| **Duplication** | SAB EN + Al-Awwal AR flyers | Same program, just EN vs AR. Treat as one asset in two languages. No real duplication. |
| **Arabic-only gaps** | Ta'ajeer Invoice, Ta'ajeer Fleet, Thimar | No English versions. If a non-Arabic reader requires these, the EN SAB program is the only parallel. Flag: produce EN versions or confirm AR-only is policy. |
| **Missing from kit** | Pricing slide in AR deck | EN pitch has pricing table (slides 16–17), AR version omits it. Flag: port the slide; operators relying on AR deck may quote from memory. |
| **Missing from kit** | Case studies / logo wall of the 300+ customers | "Our Customers" slide 6 references 300+ customers but shows a wall of logos not parseable from the pptx text export. Cannot cite any specific customer name externally. |
| **Placeholder / template** | Onboarding Buyers DOCX + Seller DOCX | Use `[Name]`, `[Registration Link]`, `[Company Name]`, `[Phone]` placeholders. Must be tokenized in the Message Composer. Any script that uses these must map to the composer's 5-token contract. |
| **No content for CS handoff** | — | The folder is named "Sales & CS Use (2026)" but every asset is sales/acquisition-focused. CS-motion assets (renewal reminders, health checks, expansion pitches, quarterly business reviews) are not present. Flag: confirm CS collateral exists elsewhere or is planned. |
| **Governance risk** | "Registered contractors receive priority consideration for our upcoming projects" (Tarmeem kit) | This is a commitment the developer makes, not MUHIDE. Must not be repurposed as MUHIDE making a commitment on developer's behalf. Guardrail in collateral routing rules. |
| **Banned external framing** | AI Sales OS is internal | Confirmed. No collateral mentions AI Sales OS. No mismatch. |

## Cross-asset aggregate view

| Dimension | What the collateral says |
|-----------|----------------------------|
| Languages supported in primary assets | Arabic = first-class for KSA; English = parallel for pitch deck, buyer kit, Tarmeem kit, SAB, TCI, SGS. Ta'ajeer + Thimar = Arabic-only. |
| Industries named | Construction (primary), FMCG, Manufacturing, Healthcare, Real Estate, Infrastructure, MEP, Steel/Concrete/Finishing, Architecture/Engineering/PM. |
| Industries NOT named as targets | Banking, FinTech, Financial Services (banks named ONLY as partners), Retail (absent), Government (absent), Telecom (absent), SaaS/IT (absent). |
| Primary persona pairs | Buyer↔Supplier, RE-Developer↔(Contractor / Supplier / Service Provider), Importer↔Financier (Thimar), Seller↔Insurer (TCI), Shipper↔Inspector (SGS). |
| Primary trust signals | Wathq, Nafath, ZATCA, CST, Blockchain, KYB, Board credentials (H.E. Dr. Ghassan Al Sulaiman), 300+ customers, 77K court cases + SAR 7B anchor, named bank/leasing/crowdfund/certifier partners. |
| Primary CTA patterns | "Register for free — takes less than 1 minute" + QR + WhatsApp 0555096314 + call 9200-31-651 + info@muhide.com. Soha Joumaa for partnerships; Mohamed Alharthi for financing. |
| Primary pain language | Payment delay, chasing signatures, manual delivery acceptance, document fraud, commercial court cases, financier hesitation, disputes. |
| Primary value prop language | Digital, authenticated, immutable record, real-time tracking, auto-invoice on acceptance, optional ZATCA / TCI / financing, governance layered across 4 stages. |
| Offer structure | Core Platform (paid tiered) + free-for-Buyer model + financing (partner conditional) + insurance (partner conditional) + inspection (partner conditional). |

End of Deliverable 2.
