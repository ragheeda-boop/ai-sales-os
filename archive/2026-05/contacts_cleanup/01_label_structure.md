# Label Structure Documentation

**System**: AI Sales OS — Google Contacts Master
**Scope**: Multi-layer label taxonomy designed to scale to 50,000+ contacts
**Separator**: Google Contacts uses ` ::: ` internally to join multiple labels in one cell
**Format convention**: `Layer:Sub:Value` — colon-delimited, never spaces, always sortable

---

## Why this structure

Google Contacts has exactly one `Labels` field per contact, but each contact can hold many labels joined by ` ::: `. The search UI filters on any matching token, so a well-designed label taxonomy gives you free segmentation without a CRM. The six layers below are orthogonal — a contact can hold one label from each layer simultaneously, and the prefix (`Industry:`, `Role:`, `Priority:` …) makes it trivial to filter or bulk-update using Google's label management.

---

## Layer 1 — Source

Who brought this contact in. Used for attribution and for deciding how "warm" a contact is before first contact.

| Label | Meaning |
|---|---|
| `Source:Apollo` | Pulled from Apollo.io (main sales engine) |
| `Source:Notion` | Pulled from Notion CRM |
| `Source:Existing` | Already in Google Contacts before cleanup — provenance unknown |
| `Source:Manual` | Typed in by an operator |
| `Source:Import:YYYY-MM-DD` | Bulk imported on a specific date — useful for "what came in from the Riyadh event on Mar 15?" |
| `Source:Referral` | Introduced by another contact |

---

## Layer 2 — Segment (Industry / SubIndustry / Role / Seniority / Region / Persona)

The commercial fingerprint of the contact. This is the **most important** layer for segmentation and sequencing.

### Industry
`Real Estate`, `Construction`, `Medical`, `Finance`, `Retail`, `Technology`, `Manufacturing`, `Logistics`, `Government`, `Education`, `Consulting`.

### SubIndustry (optional precision)
Example: `Segment:SubIndustry:Developer` for real-estate developers specifically. Add only when the sub-segment has distinct messaging.

### Role
Job function. Deterministic dictionary:
- **C-level**: `Role:CEO`, `Role:CFO`, `Role:COO`, `Role:CTO`
- **Leadership**: `Role:GM`, `Role:Director`
- **Functional**: `Role:Sales`, `Role:Finance`, `Role:Operations`, `Role:Marketing`, `Role:Engineering`, `Role:HR`

### Seniority
Derived from role. Only two values:
- `Seniority:Decision Maker` — CEO / CFO / COO / CTO / GM / Director
- `Seniority:Influencer` — Sales / Finance / Operations / Marketing / Engineering / HR

### Region
Currently all `Region:SA` (Saudi-only filter applied). Reserve `Region:GCC`, `Region:MENA` for future expansion.

### Persona
Commercial archetypes specific to MUHIDE's GTM:
- `Segment:Persona:Seller` — appears in "MUHIDE Sellers Tracker"
- `Segment:Persona:Buyer` — reserved for buyer-side contacts

---

## Layer 3 — Status (lifecycle state)

Exactly **one** status label per contact at any time. The lifecycle is linear:

```
New → Contacted → Replied → Interested → [Meeting] → [Customer]
                                        ↘ Not Interested
                                        ↘ Do Not Contact
```

| Label | When to apply |
|---|---|
| `Status:New` | Default on import |
| `Status:Contacted` | First message/call sent |
| `Status:Replied` | Contact responded to outreach |
| `Status:Interested` | Expressed buying intent |
| `Status:Not Interested` | Explicitly said no |
| `Status:Do Not Contact` | Asked to be removed — **hard block** on all future automation |

**Operational rule**: only one `Status:*` label at a time. Moving forward should replace, not append. A nightly job should reconcile.

---

## Layer 4 — Action (next channel)

What the system (or the rep) should do next. Multiple action labels allowed if the contact is in parallel workflows.

| Label | Use |
|---|---|
| `Action:Call` | Queue for phone outreach |
| `Action:WhatsApp` | Queue for WhatsApp campaign (default for mobile-only contacts) |
| `Action:Follow-Up` | Needs a reminder touch |
| `Action:Meeting` | Scheduled or requested a meeting |
| `Action:Sequence` | Enrolled in an automated sequence (Apollo / email tool) |

---

## Layer 5 — Priority

Exactly **one** priority label. Drives queue order.

| Label | Rule |
|---|---|
| `Priority:Hot` | HOT lead (First 100, meeting booked, explicit buying signal) |
| `Priority:Warm` | WARM lead (strong Saudi ICP fit, some engagement) |
| `Priority:Cold` | Default for unqualified mass imports |

---

## Layer 6 — Smart / Custom Labels

Behavioral and campaign-specific labels layered on top.

| Label | Use |
|---|---|
| `Campaign:First-100-Leads` | Core 100 lead campaign |
| `Campaign:MUHIDE-Sellers` | MUHIDE seller-focused campaign |
| `Campaign:Jibex` | Jibex campaign |
| `Owner:<Name>` | Explicit human owner (e.g. `Owner:Raj`, `Owner:Ragheed`) |
| `Smart:High-Value` | Flagged as a strategic account |
| `Smart:Frequent-Buyer` | Closed more than once |
| `Smart:Needs-Follow-Up` | Stale — hasn't been touched in >14 days |
| `Smart:No-Response` | Reached out 3+ times without reply |
| `* myContacts` | **System label** — Google Contacts' own "My Contacts" group. Always append it last so contacts stay visible in the default address book view. |

---

## Final shape of a cleaned contact's `Labels` cell

```
Action:WhatsApp ::: Campaign:First-100-Leads ::: Industry:Real Estate ::: Priority:Hot ::: Region:SA ::: Role:CEO ::: Segment:Industry:Real Estate ::: Segment:SubIndustry:Developer ::: Seniority:Decision Maker ::: Source:Existing ::: Status:New ::: * myContacts
```

That one cell lets you filter in Google Contacts by **any** single token — `Industry:Real Estate`, `Priority:Hot`, `Role:CEO`, etc. — without any extra tooling.

---

## Rules of the road

1. **Use colons, never spaces, in label keys.** `Industry:Real Estate` is one label. `Real Estate Industry` would become two mis-split tokens in some exports.
2. **One Status, one Priority, one Region.** Multiple values in these layers break analytics.
3. **Never delete `* myContacts`** — it's the only reason these contacts show up in Google's default view.
4. **New label? Add it here first**, then write it. A label taxonomy that grows ad-hoc becomes unusable at 5,000+ contacts.
5. **Case-sensitive.** `Industry:Real Estate` and `industry:real estate` will NOT match each other in Google's filter.
