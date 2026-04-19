#!/usr/bin/env python3
"""Parallel version of 02_notion_sync.py — 3 workers for ~3x speedup.
Reuses make_page_body + create_page logic from original script."""
import os, sys, json, time, pathlib
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))

# Import from original
import importlib.util
spec = importlib.util.spec_from_file_location("sync_orig", HERE / "02_notion_sync.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

make_page_body = mod.make_page_body
create_page = mod.create_page
load_checkpoint = mod.load_checkpoint
save_checkpoint = mod.save_checkpoint
INPUT_FILE = mod.INPUT_FILE
log = mod.log

WORKERS = 3
SAVE_EVERY = 100

def process(rec):
    mem = rec.get("membership_number", "?")
    try:
        result = create_page(make_page_body(rec))
        return (mem, True) if result else (mem, False)
    except Exception as e:
        log.error("EXC %s: %s", mem, e)
        return (mem, False)

def main():
    with open(INPUT_FILE, encoding="utf-8") as f:
        records = json.load(f)
    done = load_checkpoint()
    to_process = [r for r in records if r.get("membership_number") not in done]
    total = len(to_process)
    log.info("Parallel sync: %d records, %d workers", total, WORKERS)

    success, failed = 0, 0
    t0 = time.time()
    last_save = 0

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(process, r): r.get("membership_number") for r in to_process}
        for f in as_completed(futs):
            mem, ok = f.result()
            if ok:
                done.add(mem)
                success += 1
            else:
                failed += 1
            processed = success + failed
            if processed % 50 == 0:
                elapsed = time.time() - t0
                rate = processed / elapsed if elapsed > 0 else 0
                eta_m = int((total - processed) / rate / 60) if rate > 0 else 0
                log.info("[%d/%d] ok=%d fail=%d | %.1f rec/s | ETA ~%dm",
                         processed, total, success, failed, rate, eta_m)
            if processed - last_save >= SAVE_EVERY:
                save_checkpoint(done)
                last_save = processed

    save_checkpoint(done)
    log.info("DONE. ok=%d fail=%d total_synced=%d", success, failed, len(done))

if __name__ == "__main__":
    main()
