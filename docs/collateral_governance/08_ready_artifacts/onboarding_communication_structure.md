# Onboarding Communication Structure — v1.0

## Two motions, two scripts

### Motion 1 — Supplier-driven Buyer Onboarding

**Our customer** = the SUPPLIER who has joined MUHIDE.
**Invite recipient** = their BUYER (one buyer per invite).
**Script** = `scripts/onboarding/supplier_buyer_invite.py` (new).

**Email sender:** the supplier's own mailbox (or supplier's company mail via their team). We generate a draft; the supplier presses Send.

**Flow:**
1. Supplier meets with Ragheed → Ragheed marks `Company > Ecosystem Role = Supplier`, `Onboarding Track = Pending`.
2. Supplier lists their target buyers (1 or more) in Notion (new page per buyer-account, linked to the supplier).
3. `supplier_buyer_invite.py` runs daily (or on-demand). For each new `Buyer` page with `Onboarding Track = None`:
   - Generate draft email from `Onboarding Kits/Buyer Onboarding Kit/Onboarding Buyers Emails - Final.docx` template
   - Substitute tokens: `[Name]` = buyer contact first name; `[Registration Link]` = signed link tied to the supplier (for attribution); `[Company Name]` = supplier's company; `[Phone Number]` = supplier's signer phone
   - Attach `المحايد_للمشترين.pdf` (AR) or `MUHIDE_For_Buyers.pdf` (EN) per language
   - Write a Notion task `"Send Buyer Onboarding Invite to [Buyer Name]"` assigned to the supplier's rep
   - Update `Onboarding Track = Buyer_Invite_Drafted`
4. Supplier opens task, reviews the draft email, presses Send.
5. On buyer registration (tracked via signed link + Apollo webhook): `Onboarding Track = Buyer_Registered`; Company Stage on buyer's account → `Customer`.

**Email template structure (AR):**
```
Subject: دعوة للتسجيل في منصة محايد، التسجيل مجاني
السلام عليكم ورحمة الله وبركاته،

نود إعلامكم بأننا انضممنا مؤخرًا إلى منصة محايد، وهي منصة سعودية تُسهّل إدارة المعاملات التجارية بين البائعين والمشترين بشكل رقمي وموثق، والتسجيل فيها مجاني كليًا لكم.

من خلال المنصة ستتمكنون من:
- إصدار أوامر الشراء وإذونات التسليم والفواتير بيننا بشكل رقمي وفي أي وقت
- متابعة شحناتكم لحظةً بلحظة من مستودعاتنا حتى موقعكم
- الاحتفاظ بسجل موثق وآمن لجميع معاملاتنا، محدَّث بشكل فوري
- الاستفادة من خدمات تمويل المشتريات وفحص البضائع، اختياريًا وحسب حاجتكم

يرجى التسجيل عبر الرابط أدناه حتى نتمكن من متابعة طلباتكم عبر المنصة:
👈 [رابط التسجيل الموثق بالمورّد]

إن احتجتم أي مساعدة في عملية التسجيل، فريق محايد جاهز لمساعدتكم فورًا:
📞 9200-31-651
💬 واتساب: 0555096314

نرفق لكم نشرة تعريفية مختصرة للاطلاع على مزايا المنصة.

مع تحياتي،
[اسم المُرسِل]
[اسم الشركة]
[رقم الهاتف]
```

**Email template structure (EN):** per Buyer DOCX (already tokenized in collateral).

---

### Motion 2 — Developer-driven Seller Onboarding (Tarmeem style)

**Our customer** = the RE DEVELOPER who has joined MUHIDE.
**Invite recipients** = their CONTRACTORS, SUPPLIERS, and SERVICE PROVIDERS (one invite per vendor, possibly batched).
**Script** = `scripts/onboarding/developer_buyer_invite.py` (new).

**Email sender:** the developer's own mailbox. We generate a draft; the developer presses Send.

**Flow:**
1. Developer onboards onto MUHIDE → `Company > Ecosystem Role = RE_Developer`, `Onboarding Track = Pending`.
2. Developer uploads or connects their vendor network (contractors / suppliers / service providers) — either via CSV, Notion entry, or Apollo pull using their known domain + industry keywords.
3. `developer_buyer_invite.py` runs. For each new vendor page:
   - Classify vendor as Contractor / Supplier / Service Provider via industry + title keywords
   - Generate draft email from `Contractor-Supplier - Seller Email.docx` template
   - Substitute tokens: `[Name]` = vendor contact first name; `[Registration Link]` = signed link tied to the developer; `[Company Name]` = developer's company
   - Attach the MATCHING persona-specific flyer (Contractor / Supplier / Service Provider × AR/EN)
   - Write a Notion task `"Send Tarmeem Invite to [Vendor Name] ([Type])"`
   - Update `Onboarding Track` on the vendor to `Tarmeem_{Type}_Invited`
4. Developer reviews and sends.
5. On vendor registration: `Onboarding Track = Active`; Company Stage → `Customer`; optional: vendor's own buyer network gets Motion 1 invites (second-wave adoption).

**Email template structure (AR):**
```
Subject: إشعار: اعتماد منصة محايد لإدارة تسليم المشاريع
السلام عليكم ورحمة الله وبركاته،

يسعدنا إبلاغكم بأن [اسم الشركة المطوّرة] قد اعتمدت رسمياً منصة محايد كمنصتها الرئيسية لإدارة تسليم المشاريع وإصدار الفواتير.

ابتداءً من الآن، سيتم إسناد الأعمال واعتماد التسليم وإصدار الفواتير رقمياً عبر منصة محايد، مما يمنحكم تجربة أسرع وتوثيقاً في كل مشروع.

من خلال التسجيل، ستحصلون على:
- تعيين الطلبات والخدمات مباشرةً عبر المنصة
- اعتماد أعمالكم رقمياً من أي مكان، دون تأخيرات في توقيع أذونات التسليم
- إصدار فاتورتكم تلقائياً فور اعتماد التسليم
- الأولوية في الاعتبار لمشاريعنا القادمة

التسجيل لا يستغرق أكثر من دقيقة. يرجى الاطلاع على التفاصيل الكاملة في الفلاير المرفق، والتسجيل عبر الرابط أدناه:
👈 [رابط التسجيل الموثق بالمطوّر]

للاستفسار أو الدعم، فريق محايد متاح لمساعدتكم:
📞 9200-31-651
💬 واتساب: 0555096314
info@muhide.com ✉️

نتطلع إلى الاستمرار في العمل معكم عبر منصة محايد.

مع أطيب التحيات،
[اسم المسؤول]
[المسمى الوظيفي]
[اسم الشركة]
```

**Persona-specific flyer attachment matrix:**

| Vendor Type | AR flyer (attach if buyer language = AR) | EN flyer (attach if buyer language = EN) |
|--------------|------------------------------------------|--------------------------------------------|
| Contractor | `فلاير المقاولين.pdf` | `Contractor Flyer.pdf` |
| Supplier | `فلاير الموردين.pdf` | `Supplier Flyer.pdf` |
| Service Provider | `فلاير مزودي الخدمات.pdf` | `Service Provider Flyer.pdf` |

## Onboarding data-flow

```
Notion Company (Supplier / RE_Developer) signs up as MUHIDE customer
         │
         ▼
    Operator confirms: `Ecosystem Role`, `Onboarding Track = Pending`
         │
         ▼
  supplier_buyer_invite.py (daily)   OR   developer_buyer_invite.py (daily)
         │                                         │
         ▼                                         ▼
  For each pending buyer/vendor →           For each pending vendor →
    draft email via composer                  draft email via composer
    attach correct flyer                      attach persona-specific flyer
    write Notion task                         write Notion task
    update Onboarding Track                   update Onboarding Track
         │                                         │
         ▼                                         ▼
  Supplier / Developer reviews & sends
         │
         ▼
  Track registration via signed-link Apollo webhook OR Notion manual update
         │
         ▼
  Onboarding Track → Active; Company Stage → Customer
```

## Governance & safety

- **Sender protection**: onboarding emails NEVER send from Ragheed/Soha mailboxes. Only from the customer's own mail (supplier or developer). Preserves the commercial fiction that "your supplier / your developer sent you this."
- **Template lock**: operator cannot modify the email body beyond token substitution + one free-text paragraph. Prevents off-narrative drift.
- **Rate limit**: max 5 invites per customer per day (prevents developers with 100+ vendors from blasting in one batch and triggering spam filters).
- **Dedup**: same buyer/vendor invited by multiple of our customers? — take the first customer's invite as primary; log the rest as secondary relationships.
- **Attribution**: signed link embeds both the inviter's ID and the invitee's ID so the registration event attributes correctly.
- **Fallback channel**: if email bounces, fall back to WhatsApp using same template (shortened to ≤400 chars).
