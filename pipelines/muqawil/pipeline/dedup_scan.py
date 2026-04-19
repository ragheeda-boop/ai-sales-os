#!/usr/bin/env python3
"""Scan Notion DB and build list of (mem, [page_ids sorted by last_edited_time desc]).
Resumable: saves state every 20 pages."""
import json, requests, time, re, os, sys

KEY = open('../../../scripts/.env').read()
m = re.search(r'NOTION_API_KEY=([^\n]+)', KEY)
key = m.group(1).strip().strip('"').strip("'")
DB = '25384c7f9128462b8737773004e7d1bd'
H = {'Authorization': f'Bearer {key}', 'Notion-Version': '2022-06-28', 'Content-Type': 'application/json'}
STATE = 'dedup_scan_state.json'
OUT = 'dedup_map.json'

if os.path.exists(STATE):
    s = json.load(open(STATE))
    cursor, pages, records = s['cursor'], s['pages'], s['records']
    print(f'RESUME: {pages}p records={len(records)}', flush=True)
else:
    cursor, pages, records = None, 0, []

t0 = time.time()
MAX_TIME = 480
url = f'https://api.notion.com/v1/databases/{DB}/query'
while True:
    if time.time() - t0 > MAX_TIME:
        json.dump({'cursor': cursor, 'pages': pages, 'records': records}, open(STATE, 'w'))
        print(f'PAUSE: {pages}p records={len(records)}', flush=True)
        sys.exit(0)
    body = {'page_size': 100}
    if cursor: body['start_cursor'] = cursor
    r = None
    for attempt in range(8):
        try: r = requests.post(url, headers=H, json=body, timeout=60)
        except Exception: time.sleep(2**attempt); continue
        if r.status_code == 200: break
        if r.status_code == 429:
            time.sleep(float(r.headers.get('Retry-After', 5*(attempt+1)))); continue
        time.sleep(2**attempt)
    if not r or r.status_code != 200:
        json.dump({'cursor': cursor, 'pages': pages, 'records': records}, open(STATE, 'w'))
        print(f'ERR saved'); sys.exit(1)
    d = r.json()
    for p in d['results']:
        mn = p['properties'].get('Membership Number', {}).get('rich_text', [])
        mem = mn[0]['plain_text'].strip() if mn else ''
        if mem:
            records.append([mem, p['id'], p.get('last_edited_time', '')])
    pages += 1
    if pages % 20 == 0:
        json.dump({'cursor': cursor, 'pages': pages, 'records': records}, open(STATE, 'w'))
        print(f'  {pages}p records={len(records)} t={time.time()-t0:.0f}s', flush=True)
    if not d.get('has_more'):
        # Build map: mem -> [page_ids sorted by last_edited desc]
        by_mem = {}
        for mem, pid, led in records:
            by_mem.setdefault(mem, []).append((led, pid))
        dup_map = {}
        for mem, lst in by_mem.items():
            lst.sort(reverse=True)  # newest first
            if len(lst) > 1:
                dup_map[mem] = {'keep': lst[0][1], 'archive': [x[1] for x in lst[1:]]}
        json.dump(dup_map, open(OUT, 'w'))
        print(f'\nDONE: total_records={len(records)} unique_mems={len(by_mem)} mems_with_dups={len(dup_map)} pages_to_archive={sum(len(v["archive"]) for v in dup_map.values())}', flush=True)
        try: os.remove(STATE)
        except: pass
        sys.exit(0)
    cursor = d.get('next_cursor')
