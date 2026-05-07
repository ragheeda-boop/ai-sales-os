import pandas as pd

df = pd.read_csv('output/tier1_suppliers.csv', dtype=str)
df100 = df.head(100).copy()

apollo = pd.DataFrame()
apollo['First Name'] = ''
apollo['Last Name'] = ''
apollo['Title'] = 'المدير التجاري'
apollo['Company Name'] = df100['company_name']
apollo['Email'] = df100['email']
apollo['Phone'] = ''
apollo['Stage'] = 'Cold'
apollo['Person Linkedin Url'] = ''

# Save
fname = 'output/apollo_100_contacts.csv'
apollo.to_csv(fname, index=False, encoding='utf-8-sig')

print(f'Created: {fname}')
print(f'Records: {len(apollo)}')
print(f'Columns: {list(apollo.columns)}')
print()

# Show first 5
print('=== SAMPLE (5) ===')
for _, r in apollo.head(5).iterrows():
    print(f"  Company: {r['Company Name'][:50]}")
    print(f"    Email: {r['Email'][:40]}")
    print(f"    Stage: {r['Stage']}")
    print()
