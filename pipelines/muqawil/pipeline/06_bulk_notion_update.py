#!/usr/bin/env python3
"""Bulk push Priority + Next Action + Company Status from rules engine to Notion.
Uses preloaded page ID map + parallel workers. Resumable via checkpoint."""
import json, requests, time, re, os, sys
from concurrent.futures import ThreadPoolExecutor, as_completed

KEY = open(os.path.join(os.path.dirname(__file__), '..', '..', '..', 'scripts', '.env')).read()
m = re.search(r'NOTION_API_KEY=([^\n]+)', KEY)
key = m.group(1).strip().strip('"').strip("'")
DB = '25384c7f9128462b8737773004e7d1bd'
H = {'Authorization': f'Bearer {key}', 'Notion-Version': '2022-06-28', 'Content-Type': 'application/json'}

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, '06_bulk_update_state.json')
PAGEMAP = os.path.join(HERE, '06_page_map.json')

WORKERS = 3
MAX_TIME = 480  # 8 min per chunk

def load_rules():
    """Load rules engine output → {mem: {priority, next_action, company_status, ready_for_outreach}}"""
    with open(os.path.join(HERE, 'cleaned_contractors.json')) as f:
        recs = json.load(f)
    rules = {}
    for r in recs:
        mem = str(r.get('membership_number', '')).strip()
        if mem:
            rules[mem] = {
                'priority': r.get('priority', ''),
                'next_action': r.get('next_action', ''),
                'company_status': r.get('company_status', ''),
                'ready_for_outreach': bool(r.get('ready_for_outreach')),
            }
    return rules

def build_page_map():
    """Scan Notion DB → {membership_number: page_id}. Resumable."""
    if os.path.exists(PAGEMAP):
        print(f'Page map exists ({PAGEMAP}), loading...', flush=True)
        return json.load(open(PAGEMAP))

    print('Building page map from Notion (one-time scan)...', flush=True)
    pm = {}
    cursor = None
    pages = 0
    url = f'https://api.notion.com/v1/databases/{DB}/query'
    while True:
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
            # Save partial
            json.dump(pm, open(PAGEMAP, 'w'))
            print(f'ERR at {pages}p, partial saved ({len(pm)} entries)')
            return pm
        d = r.json()
        for p in d['results']:
            mn = p['properties'].get('Membership Number', {}).get('rich_text', [])
            if mn:
                mem = mn[0]['plain_text'].strip()
                if mem:
                    pm[mem] = p['id']
        pages += 1
        if pages % 50 == 0:
            print(f'  scan: {pages}p map={len(pm)}', flush=True)
        if not d.get('has_more'): break
        cursor = d.get('next_cursor')

    json.dump(pm, open(PAGEMAP, 'w'))
    print(f'Page map built: {len(pm)} entries', flush=True)
    return pm

def patch_page(page_id, mem, rules_data):
    """Update a single Notion page with priority + next action."""
    props = {}
    if rules_data.get('priority'):
        props['Priority'] = {'select': {'name': rules_data['priority']}}
    if rules_data.get('next_action'):
        props['Next Action'] = {'select': {'name': rules_data['next_action']}}
    if rules_data.get('company_status'):
        props['Company Status'] = {'select': {'name': rules_data['company_status']}}
    props['Ready for Outreach'] = {'checkbox': rules_data.get('ready_for_outreach', False)}
    props['Sequence Enrollment Ready'] = {'checkbox': rules_data.get('ready_for_outreach', False)}

    if not props: return mem, True

    for attempt in range(6):
        try:
            r = requests.patch(f'https://api.notion.com/v1/pages/{page_id}',
                             headers=H, json={'properties': props}, timeout=30)
        except Exception:
            time.sleep(2**attempt); continue
        if r.status_code == 200: return mem, True
        if r.status_code == 429:
            time.sleep(float(r.headers.get('Retry-After', 3*(attempt+1)))); continue
        if r.status_code >= 500:
            time.sleep(2**attempt); continue
        # 400 = might be archived page, skip
        if r.status_code == 400: return mem, True
        return mem, False
    return mem, False

def main():
    rules = load_rules()
    print(f'Rules loaded: {len(rules)} records', flush=True)

    page_map = build_page_map()
    print(f'Page map: {len(page_map)} pages', flush=True)

    # Load checkpoint
    done = set()
    if os.path.exists(STATE):
        done = set(json.load(open(STATE)).get('done', []))
        print(f'Resuming: {len(done)} already done', flush=True)

    # Build work list: only records that have rules AND page_id AND not done
    work = []
    for mem, rd in rules.items():
        if mem not in done and mem in page_map:
            work.append((mem, page_map[mem], rd))

    print(f'Work items: {len(work)} (skipping {len(done)} done)', flush=True)
    if not work:
        print('Nothing to do!'); return

    t0 = time.time()
    ok, fail = 0, 0

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(patch_page, pid, mem, rd): mem for mem, pid, rd in work}
        for f in as_completed(futs):
            mem, success = f.result()
            if success:
                ok += 1; done.add(mem)
            else:
                fail += 1
            n = ok + fail
            if n % 100 == 0:
                json.dump({'done': list(done), 'ok': ok, 'fail': fail}, open(STATE, 'w'))
                elapsed = time.time() - t0
                rate = n / elapsed if elapsed > 0 else 0
                eta = (len(work) - n) / rate / 60 if rate > 0 else 0
                print(f'  {n}/{len(work)} ok={ok} fail={fail} {rate:.1f}/s ETA={eta:.0f}m', flush=True)
            if time.time() - t0 > MAX_TIME:
                json.dump({'done': list(done), 'ok': ok, 'fail': fail}, open(STATE, 'w'))
                # Cancel remaining
                for fut in futs:
                    if not fut.done(): fut.cancel()
                print(f'PAUSE: ok={ok} fail={fail} done_total={len(done)} — run again to resume', flush=True)
                return

    json.dump({'done': list(done), 'ok': ok, 'fail': fail}, open(STATE, 'w'))
    print(f'\nDONE: ok={ok} fail={fail} total_done={len(done)}', flush=True)

if __name__ == '__main__':
    main()
