#!/usr/bin/env python3
"""Build {membership_number: page_id} map from Notion. Resumable."""
import json, requests, time, re, os, sys

KEY = open(os.path.join(os.path.dirname(__file__), '..', '..', '..', 'scripts', '.env')).read()
m = re.search(r'NOTION_API_KEY=([^\n]+)', KEY)
key = m.group(1).strip().strip('"').strip("'")
DB = '25384c7f9128462b8737773004e7d1bd'
H = {'Authorization': f'Bearer {key}', 'Notion-Version': '2022-06-28', 'Content-Type': 'application/json'}

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, '06a_pagemap_state.json')
OUT = os.path.join(HERE, '06_page_map.json')
MAX_TIME = 480

if os.path.exists(STATE):
    s = json.load(open(STATE))
    cursor, pm, pages = s['cursor'], s['pm'], s['pages']
    print(f'RESUME: {pages}p map={len(pm)}', flush=True)
else:
    cursor, pm, pages = None, {}, 0

t0 = time.time()
url = f'https://api.notion.com/v1/databases/{DB}/query'
while True:
    if time.time() - t0 > MAX_TIME:
        json.dump({'cursor': cursor, 'pm': pm, 'pages': pages}, open(STATE, 'w'))
        print(f'PAUSE: {pages}p map={len(pm)}', flush=True)
        sys.exit(0)
    body = {'page_size': 100}
    if cursor: body['start_cursor'] = cursor
    r = None
    for attempt in range(8):
        try: r = requests.post(url, headers=H, json=body, timeout=60)
        except: time.sleep(2**attempt); continue
        if r.status_code == 200: break
        if r.status_code == 429:
            time.sleep(float(r.headers.get('Retry-After', 5*(attempt+1)))); continue
        time.sleep(2**attempt)
    if not r or r.status_code != 200:
        json.dump({'cursor': cursor, 'pm': pm, 'pages': pages}, open(STATE, 'w'))
        print(f'ERR at {pages}p'); sys.exit(1)
    d = r.json()
    for p in d['results']:
        mn = p['properties'].get('Membership Number', {}).get('rich_text', [])
        if mn:
            mem = mn[0]['plain_text'].strip()
            if mem: pm[mem] = p['id']
    pages += 1
    if pages % 50 == 0:
        json.dump({'cursor': cursor, 'pm': pm, 'pages': pages}, open(STATE, 'w'))
        print(f'  {pages}p map={len(pm)} t={time.time()-t0:.0f}s', flush=True)
    if not d.get('has_more'):
        json.dump(pm, open(OUT, 'w'))
        print(f'\nDONE: {len(pm)} entries saved to {OUT}', flush=True)
        try: os.remove(STATE)
        except: pass
        sys.exit(0)
    cursor = d.get('next_cursor')
