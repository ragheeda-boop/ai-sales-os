#!/usr/bin/env python3
"""Apply rules engine to old 14k batch and push Priority + Next Action to Notion.
Resumable."""
import json, requests, time, re, os, sys
from concurrent.futures import ThreadPoolExecutor, as_completed

KEY = open(os.path.join(os.path.dirname(__file__), '..', '..', '..', 'scripts', '.env')).read()
m = re.search(r'NOTION_API_KEY=([^\n]+)', KEY)
key = m.group(1).strip().strip('"').strip("'")
DB = '25384c7f9128462b8737773004e7d1bd'
H = {'Authorization': f'Bearer {key}', 'Notion-Version': '2022-06-28', 'Content-Type': 'application/json'}

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, '06b_old_update_state.json')
PAGEMAP = os.path.join(HERE, '06_page_map.json')
WORKERS = 3
MAX_TIME = 480

TIER1_REGIONS = {"الرياض", "المنطقة الشرقية", "مكة المكرمة"}
HIGH_GRADES = {"مصنف درجة أولى", "مصنف درجة ثانية"}
MID_GRADES = {"مصنف درجة ثالثة", "مصنف درجة رابعة"}

def apply_rules(rec):
    has_email = bool(rec.get("has_email") or rec.get("email"))
    dup = bool(rec.get("duplicate_suspected"))
    manual = bool(rec.get("needs_manual_review"))
    in_seq = bool(rec.get("in_sequence"))
    prev_out = bool(rec.get("previous_outreach_detected"))
    grade = rec.get("classification_grade", "")
    region = rec.get("region", "")

    if in_seq: stage, action = "In Sequence", "Follow-up"
    elif prev_out: stage, action = "Previous Outreach", "Human Follow-up Required"
    elif dup: stage, action = "Needs Manual Review", "Human Follow-up Required"
    elif manual: stage, action = "Needs Manual Review", "Human Follow-up Required"
    elif not has_email: stage, action = "No Valid Email", "Find Contact / Enrich"
    else: stage, action = "Ready for Initial Outreach", "Enroll in Sequence"

    if not has_email or dup or manual: priority = "P4 - Monitor"
    elif grade in HIGH_GRADES and region in TIER1_REGIONS: priority = "P1 - High"
    elif grade in HIGH_GRADES or region in TIER1_REGIONS: priority = "P2 - Medium"
    elif grade in MID_GRADES and has_email: priority = "P2 - Medium"
    elif has_email: priority = "P3 - Low"
    else: priority = "P4 - Monitor"

    if in_seq: status = "Outreach Sent"
    elif prev_out: status = "Prospect"
    else: status = "New"

    rfo = has_email and not dup and not manual and not in_seq
    return {'priority': priority, 'next_action': action, 'company_status': status,
            'follow_up_stage': stage, 'ready_for_outreach': rfo}

def patch_page(page_id, mem, rd):
    props = {}
    if rd.get('priority'): props['Priority'] = {'select': {'name': rd['priority']}}
    if rd.get('next_action'): props['Next Action'] = {'select': {'name': rd['next_action']}}
    if rd.get('company_status'): props['Company Status'] = {'select': {'name': rd['company_status']}}
    if rd.get('follow_up_stage'): props['Follow-up Stage'] = {'select': {'name': rd['follow_up_stage']}}
    props['Ready for Outreach'] = {'checkbox': rd.get('ready_for_outreach', False)}
    props['Sequence Enrollment Ready'] = {'checkbox': rd.get('ready_for_outreach', False)}
    for attempt in range(6):
        try:
            r = requests.patch(f'https://api.notion.com/v1/pages/{page_id}', headers=H, json={'properties': props}, timeout=30)
        except: time.sleep(2**attempt); continue
        if r.status_code == 200: return mem, True
        if r.status_code == 429: time.sleep(float(r.headers.get('Retry-After', 3*(attempt+1)))); continue
        if r.status_code >= 500: time.sleep(2**attempt); continue
        if r.status_code == 400: return mem, True
        return mem, False
    return mem, False

def main():
    # Load old batch, exclude new batch mems
    with open(os.path.join(HERE, 'cleaned_contractors.json')) as f:
        new_mems = {str(r.get('membership_number','')).strip() for r in json.load(f)}
    with open(os.path.join(HERE, 'cleaned_contractors_OLD_14k.json')) as f:
        old_recs = json.load(f)
    old_only = [r for r in old_recs if str(r.get('membership_number','')).strip() not in new_mems]
    print(f'Old-only records: {len(old_only)}', flush=True)

    # Apply rules
    rules_map = {}
    stats = {"P1 - High": 0, "P2 - Medium": 0, "P3 - Low": 0, "P4 - Monitor": 0}
    for r in old_only:
        mem = str(r.get('membership_number','')).strip()
        if mem:
            rd = apply_rules(r)
            rules_map[mem] = rd
            stats[rd['priority']] = stats.get(rd['priority'], 0) + 1
    print(f'Rules: P1={stats["P1 - High"]} P2={stats["P2 - Medium"]} P3={stats["P3 - Low"]} P4={stats["P4 - Monitor"]}', flush=True)

    # Load page map
    page_map = json.load(open(PAGEMAP))
    done = set(json.load(open(STATE)).get('done', [])) if os.path.exists(STATE) else set()
    work = [(mem, page_map[mem], rd) for mem, rd in rules_map.items() if mem not in done and mem in page_map]
    print(f'Work: {len(work)} (done={len(done)})', flush=True)
    if not work: print('Nothing!'); return

    t0 = time.time()
    ok, fail = 0, 0
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(patch_page, pid, mem, rd): mem for mem, pid, rd in work}
        for f in as_completed(futs):
            mem, success = f.result()
            if success: ok += 1; done.add(mem)
            else: fail += 1
            n = ok + fail
            if n % 100 == 0:
                json.dump({'done': list(done)}, open(STATE, 'w'))
                rate = n / (time.time()-t0) if time.time()-t0 > 0 else 0
                eta = (len(work)-n)/rate/60 if rate > 0 else 0
                print(f'  {n}/{len(work)} ok={ok} fail={fail} {rate:.1f}/s ETA={eta:.0f}m', flush=True)
            if time.time()-t0 > MAX_TIME:
                json.dump({'done': list(done)}, open(STATE, 'w'))
                for fut in futs:
                    if not fut.done(): fut.cancel()
                print(f'PAUSE: ok={ok} fail={fail} done={len(done)}', flush=True)
                return
    json.dump({'done': list(done)}, open(STATE, 'w'))
    print(f'\nDONE: ok={ok} fail={fail} total={len(done)}', flush=True)

if __name__ == '__main__':
    main()
