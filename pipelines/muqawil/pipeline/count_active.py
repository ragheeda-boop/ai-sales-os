#!/usr/bin/env python3
"""Count only active (non-archived) pages. Resumable."""
import json, requests, time, re, os, sys

KEY = open('../../../scripts/.env').read()
m = re.search(r'NOTION_API_KEY=([^\n]+)', KEY)
key = m.group(1).strip().strip('"').strip("'")
DB = '25384c7f9128462b8737773004e7d1bd'
H = {'Authorization': f'Bearer {key}', 'Notion-Version': '2022-06-28', 'Content-Type': 'application/json'}
STATE = 'count_active_state.json'

if os.path.exists(STATE):
    s = json.load(open(STATE))
    cursor, total, pages = s['cursor'], s['total'], s['pages']
    print(f'RESUME: {pages}p total={total}', flush=True)
else:
    cursor, total, pages = None, 0, 0

t0 = time.time()
MAX_TIME = 480
url = f'https://api.notion.com/v1/databases/{DB}/query'
while True:
    if time.time() - t0 > MAX_TIME:
        json.dump({'cursor': cursor, 'total': total, 'pages': pages}, open(STATE, 'w'))
        print(f'PAUSE: {pages}p total={total}', flush=True)
        sys.exit(0)
    body = {'page_size': 100, 'filter': {'property': 'Membership Number', 'rich_text': {'is_not_empty': True}}}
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
        json.dump({'cursor': cursor, 'total': total, 'pages': pages}, open(STATE, 'w'))
        print(f'ERR saved at {pages}p'); sys.exit(1)
    d = r.json()
    # Notion query already excludes archived pages by default
    total += len(d['results'])
    pages += 1
    if pages % 50 == 0:
        print(f'  {pages}p total={total} t={time.time()-t0:.0f}s', flush=True)
    if not d.get('has_more'):
        print(f'\nFINAL ACTIVE COUNT: {total} pages', flush=True)
        try: os.remove(STATE)
        except: pass
        sys.exit(0)
    cursor = d.get('next_cursor')
