#!/usr/bin/env python3
"""Archive duplicate pages (Notion native archived=true). Resumable via done set."""
import json, requests, time, re, os, sys
from concurrent.futures import ThreadPoolExecutor, as_completed

KEY = open('../../../scripts/.env').read()
m = re.search(r'NOTION_API_KEY=([^\n]+)', KEY)
key = m.group(1).strip().strip('"').strip("'")
H = {'Authorization': f'Bearer {key}', 'Notion-Version': '2022-06-28', 'Content-Type': 'application/json'}

dup_map = json.load(open('dedup_map.json'))
to_archive = []
for mem, v in dup_map.items():
    for pid in v['archive']:
        to_archive.append(pid)

DONE_FILE = 'dedup_done.json'
done = set(json.load(open(DONE_FILE))) if os.path.exists(DONE_FILE) else set()
pending = [pid for pid in to_archive if pid not in done]
print(f'Total to archive: {len(to_archive)} | already done: {len(done)} | pending: {len(pending)}', flush=True)

def archive(pid):
    body = {'archived': True}
    for attempt in range(6):
        try:
            r = requests.patch(f'https://api.notion.com/v1/pages/{pid}', headers=H, json=body, timeout=30)
        except Exception:
            time.sleep(2**attempt); continue
        if r.status_code == 200: return pid, True
        if r.status_code == 429:
            time.sleep(float(r.headers.get('Retry-After', 3*(attempt+1)))); continue
        if r.status_code >= 500:
            time.sleep(2**attempt); continue
        return pid, False
    return pid, False

t0 = time.time()
MAX_TIME = 480
ok, fail = 0, 0
with ThreadPoolExecutor(max_workers=3) as ex:
    futs = {ex.submit(archive, pid): pid for pid in pending}
    for f in as_completed(futs):
        pid, success = f.result()
        if success:
            ok += 1
            done.add(pid)
        else:
            fail += 1
        n = ok + fail
        if n % 50 == 0:
            json.dump(list(done), open(DONE_FILE, 'w'))
            rate = n / (time.time()-t0) if time.time()-t0 > 0 else 0
            print(f'  {n}/{len(pending)} ok={ok} fail={fail} {rate:.1f}/s', flush=True)
        if time.time() - t0 > MAX_TIME:
            json.dump(list(done), open(DONE_FILE, 'w'))
            print(f'PAUSE: ok={ok} fail={fail} done_total={len(done)}', flush=True)
            # Cancel remaining futures
            for fut in futs:
                if not fut.done(): fut.cancel()
            sys.exit(0)

json.dump(list(done), open(DONE_FILE, 'w'))
print(f'\nDONE: ok={ok} fail={fail} total_archived={len(done)}', flush=True)
