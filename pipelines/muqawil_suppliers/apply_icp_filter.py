import pandas as pd
import re

df = pd.read_csv('output/muqawil_suppliers.csv', dtype=str)

# ─── Tier 1 industry keywords ───────────────────────────────────────────────
TIER1_ACTIVITIES = [
    'الخرسانة والاسمنت والجص',        # concrete/cement/gypsum
    'الحديد القاعدي والصلب',          # steel/iron
    'المنتجات المعدنية الانشائية',    # structural metals
    'منتجات المعادن المشكلة',         # formed metals
    'المنتجات الطفلية الانشائية',     # clay/ceramics
    'منتجات ومشغولات النجارة',        # construction carpentry
    'قطع وتشكيل وصقل الاحجار',        # stone cutting
    'الزجاج والمنتجات الزجاجية',      # glass
    'المحركات والمولدات',             # electrical equipment
    'اجهزة توزيع الكهرباء',           # power distribution
]

# ─── Tier 2 industry keywords ───────────────────────────────────────────────
TIER2_ACTIVITIES = [
    'المنتجات اللدائنية',             # plastic products
    'الاثاث',                         # furniture
    'الصهاريج والخزانات',            # tanks
    'المضخات والضواغط',              # pumps/valves
    'معدات الاضاءة',                  # lighting
    'الدهانات والورنيشات',           # paints
    'اللدائن والمطاط',               # plastics/rubber raw
    'اسلاك وكابلات',                 # wires/cables
    'معدات التعدين والتشييد',         # mining/construction equip
    'المنتجات الكيميائية',           # chemicals
    'الاجهزة الكهربائية المنزلية',    # home appliances
    'الصابون والمنظفات',             # cleaning products
]

# ─── Tier 1 cities ──────────────────────────────────────────────────────────
TIER1_CITIES = {
    'الرياض', 'الدمام', 'جدة', 'الجبيل', 'الخبر', 'ينبع', 'الظهران',
}

# ─── Tier 2 cities ──────────────────────────────────────────────────────────
TIER2_CITIES = {
    'خميس مشيط', 'المدينة المنورة', 'مكة المكرمة', 'بريدة', 'الاحساء',
    'الطائف', 'تبوك', 'حائل', 'نجران', 'القطيف', 'الخرج',
}

# ─── Personal email domains ─────────────────────────────────────────────────
PERSONAL_DOMAINS = {
    'gmail.com', 'yahoo.com', 'hotmail.com', 'outlook.com', 'live.com',
    'ymail.com', 'icloud.com', 'aol.com', 'msn.com',
}

def classify_industry(activity) -> int:
    """0=unknown, 1=tier1, 2=tier2"""
    if activity is None or pd.isna(activity):
        return 0
    activity = str(activity)
    if not activity or activity == 'nan':
        return 0
    acts_lower = activity.lower()
    for kw in TIER1_ACTIVITIES:
        if kw in acts_lower:
            return 1
    for kw in TIER2_ACTIVITIES:
        if kw in acts_lower:
            return 2
    return 0

def classify_city(city) -> int:
    """0=unknown, 1=tier1, 2=tier2, 3=tier3"""
    if city is None or pd.isna(city):
        return 3
    city = str(city).strip()
    if not city or city == 'nan':
        return 3
    if city in TIER1_CITIES:
        return 1
    if city in TIER2_CITIES:
        return 2
    return 3

def has_corporate_email(email: str) -> bool:
    if email is None or pd.isna(email):
        return False
    email = str(email)
    if not email or email == 'nan':
        return False
    e = email.split('|')[0].strip().lower()
    if '@' not in e:
        return False
    domain = e.split('@')[1]
    return domain not in PERSONAL_DOMAINS

def has_any_email(email: str) -> bool:
    if email is None or pd.isna(email):
        return False
    email = str(email)
    if not email or email == 'nan':
        return False
    e = email.split('|')[0].strip()
    return '@' in e and len(e) > 5

def assign_tier(row) -> str:
    ind = classify_industry(row.get('activities', ''))
    city = classify_city(row.get('city', ''))
    email_any = has_any_email(row.get('email', ''))
    email_corp = has_corporate_email(row.get('email', ''))

    # Tier 1: Tier1 industry AND Tier1 city AND has email
    if ind == 1 and city == 1 and email_any:
        return 'Tier 1'

    # Tier 2: Any 2 of (Tier1/2 industry, Tier1/2 city, corporate email)
    score = 0
    if ind in (1, 2):
        score += 1
    if city in (1, 2):
        score += 1
    if email_corp:
        score += 1
    if score >= 2:
        return 'Tier 2'

    # Tier 3: Everything else
    return 'Tier 3'

# ─── Classify ───────────────────────────────────────────────────────────────
df['tier'] = df.apply(assign_tier, axis=1)

# ─── Output columns ─────────────────────────────────────────────────────────
out_cols = [
    'supplier_id', 'company_name', 'email', 'city', 'region',
    'primary_specialist_name', 'activities', 'products', 'company_url',
    'tier',
]

# ─── Write tier files ───────────────────────────────────────────────────────
for tier_name, label in [('Tier 1', 'tier1'), ('Tier 2', 'tier2'), ('Tier 3', 'tier3')]:
    subset = df[df['tier'] == tier_name][out_cols].copy()
    fname = f'output/{label}_suppliers.csv'
    subset.to_csv(fname, index=False, encoding='utf-8-sig')
    print(f'  {fname}: {len(subset):,} records')

# ─── Summary ────────────────────────────────────────────────────────────────
total = len(df)
print()
for label in ['Tier 1', 'Tier 2', 'Tier 3']:
    n = len(df[df['tier'] == label])
    print(f'  {label}: {n:,} ({n/total*100:.1f}%)')
print(f'  Total: {total:,}')

# ─── Samples ────────────────────────────────────────────────────────────────
print()
for label in ['Tier 1', 'Tier 2', 'Tier 3']:
    subset = df[df['tier'] == label]
    print(f'\n=== {label} SAMPLES (5) ===')
    for _, r in subset.head(5).iterrows():
        name = str(r.get('company_name', ''))[:50]
        email = str(r.get('email', ''))[:45]
        city = r.get('city', '-')
        region = r.get('region', '-')
        acts = str(r.get('activities', ''))[:50]
        print(f'  [{r.get("supplier_id")}] {name}')
        print(f'    Email: {email}')
        print(f'    City: {city} | Region: {region}')
        print(f'    Activities: {acts}')
        print()
