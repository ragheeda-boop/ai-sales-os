#!/usr/bin/env python3
"""Resumable verification — saves state every 20 pages."""
import json, requests, time, re, os, sys

KEY = open('../../../scripts/.env').read()
m = re.search(r'NOTION_API_KEY=([^\n]+)', KEY)
key = m.group(1).strip().strip('"').strip("'")
DB = '25384c7f9128462b8737773004e7d1bd'
H = {'Authorization': f'Bearer {key}', 'Notion-Version': '2022-06-28', 'Content-Type': 'application/json'}
STATE = 'verify_state.json'

if os.path.exists(STATE):
    s = json.load(open(STATE))
    cursor, total, mems, pages = s['cursor'], s['total'], s['mems'], s['pages']
    print(f'RESUME: {pages}p total={total} unique={len(set(mems))}', flush=True)
else:
    cursor, total, mems, pages = None, 0, [], 0

t0 = time.time()
MAX_TIME = 480  # 8 min, save and exit before bash timeout

url = f'https://api.notion.com/v1/databases/{DB}/query'
while True:
    if time.time() - t0 > MAX_TIME:
        json.dump({'cursor': cursor, 'total': total, 'mems': mems, 'pages': pages}, open(STATE, 'w'))
        print(f'PAUSE: {pages}p total={total} unique={len(set(mems))} — run again to resume', flush=True)
        sys.exit(0)
    body = {'page_size': 100}
    if cursor: body['start_cursor'] = cursor
    r = None
    for attempt in range(8):
        try:
            r = requests.post(url, headers=H, json=body, timeout=60)
        except Exception:
            time.sleep(2**attempt); continue
        if r.status_code == 200: break
        if r.status_code == 429:
            time.sleep(float(r.headers.get('Retry-After', 5*(attempt+1)))); continue
        time.sleep(2**attempt)
    if not r or r.status_code != 200:
        json.dump({'cursor': cursor, 'total': total, 'mems': mems, 'pages': pages}, open(STATE, 'w'))
        print(f'ERR — saved state'); sys.exit(1)
    d = r.json()
    for p in d['results']:
        mn = p['properties'].get('Membership Number', {}).get('rich_text', [])
        if mn: mems.append(mn[0]['plain_text'].strip())
    total += len(d['results'])
    pages += 1
    if pages % 20 == 0:
        json.dump({'cursor': cursor, 'total': total, 'mems': mems, 'pages': pages}, open(STATE, 'w'))
        print(f'  {pages}p total={total} unique={len(set(mems))} t={time.time()-t0:.0f}s', flush=True)
    if not d.get('has_more'):
        unique = len(set(mems))
        print(f'\nDONE: pages={total} unique_mems={unique} duplicates={len(mems)-unique}', flush=True)
        if os.path.exists(STATE): os.remove(STATE)
        json.dump({'final_total': total, 'unique_mems': unique, 'duplicates': len(mems)-unique, 'mems': sorted(set(mems))}, open('verify_final.json', 'w'))
        sys.exit(0)
    cursor = d.get('next_cursor')
