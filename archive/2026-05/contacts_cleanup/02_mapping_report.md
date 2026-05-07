# Mapping Report — Source → Google Contacts Master

**Source file**: `contacts (1).csv` (1,122 rows, 34 columns)
**Target schema**: Google Contacts import template (36 columns)
**Pipeline**: `clean_contacts.py`

---

## Schema delta

| Direction | Columns |
|---|---|
| **In source, not in template** | `Address 1 - Formatted`, `Photo` |
| **In template, not in source** | `Event 1 - Label`, `Event 1 - Value`, `Relation 1 - Label`, `Relation 1 - Value` |

Source columns `Address 1 - Formatted` and `Photo` are dropped — Google reconstructs the formatted address from the atomic parts, and Photos can't be round-tripped through CSV. The four `Event` / `Relation` columns in the template stay empty (reserved for future enrichment, e.g. birthdays, known referrers).

---

## Column-by-column transformation

| Source column | Target column | Transformation |
|---|---|---|
| `First Name` | `First Name` | `clean_name()` — strips tracking-code prefix `\d{3,5}[_-]\d+\s` (e.g. `0401_189 صكوك…` → `صكوك…`), collapses whitespace, trims noise symbols. If the cleaned value looks like a company (contains شركة/مؤسسة/company/ltd etc.) and no `Last Name` exists, it's moved to `Organization Name` instead. |
| `Last Name` | `Last Name` | `clean_name()` |
| `Middle Name`, `Name Prefix`, `Name Suffix`, `Phonetic *`, `Nickname` | (same) | Pass-through, but empty in 100% of rows so effectively unused. |
| `File As` | `File As` | Rebuilt as `First Name OR Organization Name` — ignores any stale `File As` from source. |
| `Organization Name` | `Organization Name` | `clean_name()` |
| `Organization Title` | `Organization Title` | Pass-through. Also mined as a signal for `Role:*` and `Industry:*` labels. |
| `Organization Department` | `Organization Department` | Pass-through (empty in source). |
| `Birthday` | `Birthday` | Pass-through (empty in source). |
| `Notes` | `Notes` | Pass-through. Extra phone numbers (when a cell had multiple) are appended as `Additional phones: +9665..., +9665...`. |
| `Photo` | — | **Dropped** (not supported). |
| `Labels` | `Labels` | **Completely rebuilt.** Existing label strings are mined for campaign/source/priority hints via `EXISTING_LABEL_MAP` (see `01_label_structure.md`). The new `Labels` cell is built from six orthogonal layers (Source / Segment / Status / Action / Priority / Smart) and always ends with `* myContacts` so Google keeps the contacts visible. |
| `E-mail 1 - Label` | `E-mail 1 - Label` | Default `Work` if missing. |
| `E-mail 1 - Value` | `E-mail 1 - Value` | Pass-through, trimmed. No validation beyond whitespace. |
| `Phone 1 - Label` | `Phone 1 - Label` | Default `Mobile` if missing. |
| `Phone 1 - Value` | `Phone 1 - Value` | **Normalized** to `+9665XXXXXXXX` via `normalize_phone()`. See rules below. |
| `Address 1 - Label / Street / City / Region / Postal Code / PO Box / Country / Extended Address` | (same) | Pass-through. `Address 1 - Country` is force-set to `Saudi Arabia` (every surviving contact passed the Saudi mobile filter). |
| `Address 1 - Formatted` | — | **Dropped** (Google regenerates it). |
| `Website 1 - Label / Value` | (same) | Pass-through. |
| `Custom Field 1 - Label / Value` | (same) | Pass-through. In practice the source uses this for pre-composed WhatsApp deep-links (`https://wa.me/...`). |

---

## Phone normalization logic

`normalize_phone()` returns `(primary, extras, reason)`:

1. **Split** the cell on `:::`, `|`, `,`, `/`, `;` — some rows carry two phones in one field.
2. For each part: strip everything that is not a digit or `+`.
3. Accept one of:
   - Starts with `+966` and length 13 (with `+`) → use as-is.
   - Starts with `966` and length 12 → prepend `+`.
   - Starts with `00966` → strip `00`, prepend `+`.
   - Starts with `05` and length 10 → `+966` + digits after the leading `0`.
   - Starts with `5` and length 9 → `+966` + digits.
4. **Reject** if:
   - Starts with `+971`, `+973`, `+974`, `+965`, `+968`, `+20`, `+1`, `+44`, `+91` → non-KSA.
   - `966` prefix with wrong total length → bad KSA length.
   - `966` followed by 1/2/3/4/6/7 → Saudi **landline**, not mobile.
   - Any format unrecognizable after cleaning.
5. After the above, the value must match `^\+9665\d{8}$` (Saudi mobile = country code `966` + MNO prefix `5` + 8 digits). Anything else is rejected.
6. Multiple valid KSA mobiles in the same cell: first one becomes `Phone 1 - Value`; the rest are appended to `Notes` as `Additional phones: …` (Google template only exposes `Phone 1`, so we don't silently lose them).

---

## Derived labels — how each source column feeds the taxonomy

| Derived label | Pulled from |
|---|---|
| `Industry:*` | `Organization Title` + `Organization Name` + source `Labels` + `Notes`, keyword-matched against a bilingual (AR/EN) dictionary (11 industries). |
| `Role:*` | `Organization Title` + name fields, keyword-matched against 12 role buckets. |
| `Seniority:Decision Maker` / `Seniority:Influencer` | Derived from `Role:*`. |
| `Priority:Hot` / `Priority:Warm` / `Priority:Cold` | Triggered by source `Labels` containing `First 100`, `Hot`, `Strong`, `Warm`; otherwise `Cold`. |
| `Campaign:*` | Preserves existing meaningful tags: `Campaign:First-100-Leads`, `Campaign:MUHIDE-Sellers`, `Campaign:Jibex`, and imports `Imported on 4/23` → `Source:Import:2026-04-23`. |
| `Segment:SubIndustry:Developer` | `مطور عقاري` tag in the source. |
| `Segment:Persona:Seller` | `MUHIDE Sellers Tracker` tag in the source. |
| `Source:Apollo` / `Source:Existing` | Inferred from the presence of `apollo` in source labels; defaults to `Existing`. |
| `Region:SA` | Added to every surviving row — the phone filter already guarantees KSA-only. |
| `Status:New` | Default for all fresh imports. |
| `Action:WhatsApp` | Default — every surviving row has a valid Saudi mobile. |
| `* myContacts` | Always appended last so Google keeps the contact in the default address book. |

---

## What was NOT done (explicitly deferred)

- **Notion merge** — no Notion export was attached. When one is provided, run the same pipeline with an additional Notion parser module; dedupe by `normalize_phone()` + email against the existing master.
- **Email validation** — only 104 contacts (11%) carry an email and we didn't try to detect role emails or MX-verify. That's a nice-to-have for a later pass.
- **Last name parsing for Arabic names** — Arabic names often encode full patronymic chains in `First Name`; splitting into First/Last reliably is a separate project (and Google handles the display fine from `File As` alone).
