import pandas as pd
from collections import Counter

df = pd.read_csv('output/muqawil_suppliers.csv', dtype=str)
total = len(df)
print(f'Total records: {total:,}')
print()

# 1. Sample records
print('=== SAMPLE RECORDS (10) ===')
sample = df.sample(10, random_state=42)
for _, r in sample.iterrows():
    sid = r.get('supplier_id', '-')
    name = str(r.get('company_name', ''))[:45]
    email = str(r.get('email', ''))[:50]
    city = r.get('city', '-')
    region = r.get('region', '-')
    spec = str(r.get('primary_specialist_name', ''))[:30]
    acts = str(r.get('activities', ''))[:40]
    print(f'  ID: {sid} | {name}')
    print(f'  Email: {email}')
    print(f'  City: {city} | Region: {region}')
    print(f'  Specialist: {spec}')
    print(f'  Activities: {acts}')
    print()

# 2. Missing emails
emails_missing = df['email'].isna().sum() + (df['email'].astype(str).str.strip() == '').sum()
print('=== EMAIL COVERAGE ===')
print(f'  Missing: {emails_missing:,} ({emails_missing/total*100:.1f}%)')
print(f'  Present: {total-emails_missing:,} ({(total-emails_missing)/total*100:.1f}%)')

# 3. Missing company names
names_missing = df['company_name'].isna().sum() + (df['company_name'].astype(str).str.strip() == '').sum()
print(f'\n=== COMPANY NAME COVERAGE ===')
print(f'  Missing: {names_missing:,} ({names_missing/total*100:.1f}%)')

# 4. Duplicate rate
df['dupe_key'] = (df['company_name'].fillna('').str.lower() + '|' + df['email'].fillna(''))
dupes = df.duplicated('dupe_key', keep=False).sum()
dupes_pct = dupes/total*100
print(f'\n=== DUPLICATE RATE ===')
print(f'  Duplicate records: {dupes:,} ({dupes_pct:.1f}%)')

# 5. Top 5 cities
print(f'\n=== TOP 5 CITIES ===')
cities = df['city'].dropna().replace('', pd.NA).dropna()
top_cities = cities.value_counts().head(5)
for c, n in top_cities.items():
    print(f'  {c}: {n:,} ({n/total*100:.1f}%)')

# 6. Top 5 activities
print(f'\n=== TOP 5 ACTIVITIES ===')
acts = df['activities'].dropna().replace('', pd.NA).dropna()
all_acts = []
for a in acts:
    for x in str(a).split('|'):
        x = x.strip()
        if x:
            all_acts.append(x)
top_acts = Counter(all_acts).most_common(5)
for a, n in top_acts:
    print(f'  {a}: {n:,}')

# 7. Data quality score
scores = []
scores.append((total-emails_missing)/total * 30)
scores.append((total-names_missing)/total * 20)
scores.append((1-dupes_pct/100) * 20)
cities_present = len(cities)
scores.append(cities_present/total * 15)
regions = df['region'].dropna().replace('', pd.NA).dropna()
scores.append(len(regions)/total * 15)

quality = sum(scores)
print(f'\n=== DATA QUALITY SCORE: {quality:.0f}/100 ===')
print(f'  Email coverage:    {scores[0]:.1f}/30')
print(f'  Name coverage:     {scores[1]:.1f}/20')
print(f'  Uniqueness:        {scores[2]:.1f}/20')
print(f'  City completeness: {scores[3]:.1f}/15')
print(f'  Region completeness: {scores[4]:.1f}/15')

if quality >= 90:
    explanation = 'Excellent quality. Near-complete fields, minimal dupes, strong email coverage.'
elif quality >= 75:
    explanation = 'Good quality. Some gaps in email/city fields but overall solid dataset.'
elif quality >= 60:
    explanation = 'Moderate quality. Significant missing fields or dupes need attention.'
else:
    explanation = 'Poor quality. Major gaps in core fields — enrichment or re-scraping needed.'
print(f'\n  {explanation}')
