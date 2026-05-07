# Collateral Routing Map — v1.0

This file is the human-readable source of truth. A machine-readable version belongs at `data/collateral_routing.json` — generate by running `scripts/automation/collateral_router.py --emit-json`.

## Routing key

`(persona_code, offer_theme, stage, language) → [{collateral_file, attachment_as, template_token}]`

- `collateral_file`: path relative to `/mnt/AI Sales OS/`
- `attachment_as`: `email_attachment` / `apollo_sequence_attachment` / `whatsapp_link` / `inline_reference`
- `template_token`: if the composer template has a slot for this collateral, the token name; otherwise `null`

## Governing rules

- Max 1 collateral per message (composer enforces)
- Max 2 distinct collaterals per contact per 7-day rolling window
- Arabic-first: if AR variant exists, always prefer AR for KSA contacts
- Partner flyers (financing, TCI, SGS) NEVER attach at Stage 1–2 (cold open, diagnosis)
- Pitch deck is pointer-only at Stage 1 (linked in signature, not attached)
- Onboarding kit attaches ONLY when the operator is generating a customer→their-buyer message (`developer_buyer_invite.py` or `supplier_buyer_invite.py`)

## Stage 1 — Qualification (cold open)

| Persona | Offer | Language | Collateral | How attached |
|---------|-------|----------|-------------|---------------|
| Any | Core | any | (none) | Do not attach |

## Stage 2 — Diagnosis (first engaged reply)

| Persona | Offer | Language | Collateral | How attached |
|---------|-------|----------|-------------|---------------|
| Any | Core | AR | Pitch Decks/Muhide Presentation - AR - 2026.pptx | inline_reference (link in signature) |
| Any | Core | EN | Pitch Decks/MUHIDE Platform (April 2026).pptx | inline_reference |

## Stage 3 — Positioning (pitch delivered)

| Persona | Offer | Language | Collateral | How attached |
|---------|-------|----------|-------------|---------------|
| Any | Core | AR | Pitch Decks/Muhide Presentation - AR - 2026.pptx | email_attachment |
| Any | Core | EN | Pitch Decks/MUHIDE Platform (April 2026).pptx | email_attachment |

## Stage 4 — Proof (pricing / partner programs / credibility)

| Persona | Offer | Language | Collateral | How attached |
|---------|-------|----------|-------------|---------------|
| CFO_IMPORTER | Financing_SAB | AR | Financing Flyers/برنامج التمويل لمنصة محايد والأول.pdf | email_attachment |
| CFO_IMPORTER | Financing_SAB | EN | Financing Flyers/MUHIDE & SAB financing program.pdf | email_attachment |
| CFO_IMPORTER | Financing_Taajeer_Invoice | AR | Financing Flyers/برنامج التمويل لمنصة محايد وتأجير.pdf | email_attachment |
| CONTRACTOR | Financing_Taajeer_Fleet | AR | Financing Flyers/برنامج تمويل الأسطول لمنصة محايد وتأجير.pdf | email_attachment |
| CFO_IMPORTER | Financing_Thimar | AR | Financing Flyers/برنامج محايد وثمار لتمويل المشتريات.pdf | email_attachment |
| CFO_IMPORTER | TCI | AR | Partners Flyers/برنامج محايد لتأمين الائتمان التجاري.pdf | email_attachment |
| CFO_IMPORTER | TCI | EN | Partners Flyers/MUHIDE Trade Credit Insurance Program.pdf | email_attachment |
| SUPPLIER | Inspection_SGS | AR | Partners Flyers/خدمات محايد لفحص البضائع.pdf | email_attachment |
| SUPPLIER | Inspection_SGS | EN | Partners Flyers/MUHIDE Inspection & Certification Services.pdf | email_attachment |
| LEGAL_COMPLIANCE | Core | any | (pitch deck legal-governance excerpt) | inline_reference with slide reference |
| RE_DEVELOPER | Core | AR | Pitch Decks/Muhide Presentation - AR - 2026.pptx + Tarmeem Kit preview | email_attachment |

## Stage 5 — Activation (onboarding)

| Persona (owner) | Offer | Language | Collateral sent to (recipient) | How attached |
|------------------|-------|----------|---------------------------------|---------------|
| SUPPLIER (our customer) | Onboarding_Buyer | AR | Onboarding Kits/Buyer Onboarding Kit/محايد_للمشترين.pdf + DOCX email template | email_attachment (supplier sends; we draft) |
| SUPPLIER (our customer) | Onboarding_Buyer | EN | Onboarding Kits/Buyer Onboarding Kit/MUHIDE_For_Buyers.pdf + DOCX email template | email_attachment |
| RE_DEVELOPER (our customer) | Onboarding_Tarmeem (Contractor) | AR | Onboarding Kits/.../فلاير المقاولين.pdf + DOCX email template | email_attachment |
| RE_DEVELOPER (our customer) | Onboarding_Tarmeem (Contractor) | EN | Onboarding Kits/.../Contractor Flyer.pdf + DOCX email template | email_attachment |
| RE_DEVELOPER (our customer) | Onboarding_Tarmeem (Supplier) | AR | Onboarding Kits/.../فلاير الموردين.pdf + DOCX email template | email_attachment |
| RE_DEVELOPER (our customer) | Onboarding_Tarmeem (Supplier) | EN | Onboarding Kits/.../Supplier Flyer.pdf + DOCX email template | email_attachment |
| RE_DEVELOPER (our customer) | Onboarding_Tarmeem (Service Provider) | AR | Onboarding Kits/.../فلاير مزودي الخدمات.pdf + DOCX email template | email_attachment |
| RE_DEVELOPER (our customer) | Onboarding_Tarmeem (Service Provider) | EN | Onboarding Kits/.../Service Provider Flyer.pdf + DOCX email template | email_attachment |

## Stage 6 — Expansion (post-win add-ons)

| Persona | Offer | Language | Collateral | How attached |
|---------|-------|----------|-------------|---------------|
| Existing_Customer | TCI | any | TCI flyer | email_attachment (post-renewal or expansion conversation) |
| Existing_Customer | Financing_Taajeer_Invoice | any | Ta'ajeer flyer | email_attachment |
| Existing_Customer | Inspection_SGS | any | SGS flyer | email_attachment |

## Objection-trigger overrides

When an objection is classified, override the stage-based routing:

| Objection | Collateral |
|-----------|-------------|
| "We can't force our buyer" | Onboarding_Buyer PDF (of the correct language) |
| "We have a bank already" | SAB flyer (bank-parity framing) |
| "Is the data safe?" | inline_reference: slides 11 + 13 of pitch deck + Brand Guidelines |
| "Blockchain is overkill" | inline_reference: slides 11, 13, 19 of pitch deck |
| "We can't onboard all vendors" | Tarmeem Kit full pack |

## Rate-limit rules

- Composer: max 1 collateral per `compose()` call
- `collateral_router.should_attach(contact, offer_theme)` returns False if:
  - The same `(contact, offer_theme)` was attached in the last 7 days (check `Collateral Pack Sent` log)
  - The contact has `Outreach Status = Do Not Contact`
  - The contact's company has `Anti-ICP Flag = True`
  - The collateral file does not exist at the resolved path
