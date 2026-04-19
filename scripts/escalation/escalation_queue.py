#!/usr/bin/env python3
"""
Escalation Queue (v1.0)

Persists routed escalation actions to channel-specific queue files that the
operator (or downstream automation) consumes:

    data/queues/escalation/whatsapp_queue.json   # Path 2 — WhatsApp outreach
    data/queues/escalation/phone_queue.json      # Path 2 — Call outreach
    data/queues/escalation/email_queue.json      # Path 2 — Email outreach
    data/logs/escalation/escalation_events.jsonl # append-only audit log

Additionally maintains dedup state so the same contact is not re-queued
inside the dedup window:

    data/stats/escalation/escalation_state.json
        {
          "last_escalated":  { contact_id: ISO_ts },
          "open_actions":    { contact_id: RoutedAction }
        }

Path 1 (priority_task) does NOT end up in a queue file — it becomes a
Notion task via the existing `automation/auto_tasks.py` surface, wrapped
by `escalation_engine.py`. Path 3 (meeting_accelerate) produces a meeting
acceleration record that `meetings/meeting_tracker.py` consumes.

Public API:
    enqueue_actions(actions: list[dict], *, dry_run=False) -> dict
        # splits by path/channel, writes queue files, updates state
    load_state() -> dict
    should_skip_duplicate(contact_id: str, within_hours: int = 24) -> bool
    summarize_queues() -> dict
"""
from __future__ import annotations

import csv
import json
import logging
import os
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from escalation_config import (
    EMAIL_QUEUE_FILE,
    ESCALATION_DEDUP_HOURS,
    ESCALATION_EVENTS_FILE,
    ESCALATION_STATE_FILE,
    LOG_DIR,
    PATH_MANUAL_OUTREACH,
    PATH_MEETING_ACCELERATE,
    PATH_PRIORITY_TASK,
    PHONE_QUEUE_FILE,
    QUEUE_DIR,
    STATS_DIR,
    WHATSAPP_QUEUE_FILE,
)

# ─── Logging ─────────────────────────────────────────────────────────────────

_LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "escalation_queue.log")
logger = logging.getLogger("escalation_queue")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    fh = logging.FileHandler(_LOG_FILE)
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
    logger.addHandler(fh)


# ─── State file ──────────────────────────────────────────────────────────────


def load_state() -> Dict[str, Any]:
    if not os.path.exists(ESCALATION_STATE_FILE):
        return {"last_escalated": {}, "open_actions": {}}
    try:
        with open(ESCALATION_STATE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        data.setdefault("last_escalated", {})
        data.setdefault("open_actions", {})
        return data
    except (json.JSONDecodeError, OSError):
        return {"last_escalated": {}, "open_actions": {}}


def _save_state(state: Dict[str, Any]) -> None:
    os.makedirs(STATS_DIR, exist_ok=True)
    tmp = f"{ESCALATION_STATE_FILE}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, sort_keys=True)
    os.replace(tmp, ESCALATION_STATE_FILE)


# ─── Dedup ───────────────────────────────────────────────────────────────────


def should_skip_duplicate(contact_id: str,
                           within_hours: int = ESCALATION_DEDUP_HOURS,
                           *,
                           state: Optional[Dict[str, Any]] = None) -> bool:
    """Return True if this contact was escalated within the dedup window."""
    if not contact_id:
        return False
    s = state if state is not None else load_state()
    last = s.get("last_escalated", {}).get(str(contact_id))
    if not last:
        return False
    try:
        last_dt = datetime.fromisoformat(last.replace("Z", "+00:00"))
    except ValueError:
        return False
    if last_dt.tzinfo is None:
        last_dt = last_dt.replace(tzinfo=timezone.utc)
    age = datetime.now(timezone.utc) - last_dt
    return age < timedelta(hours=within_hours)


# ─── Event log ───────────────────────────────────────────────────────────────


def _append_event(kind: str, payload: Dict[str, Any]) -> None:
    os.makedirs(LOG_DIR, exist_ok=True)
    event = {
        "ts":      datetime.now(timezone.utc).isoformat(),
        "kind":    kind,
        "payload": payload,
    }
    with open(ESCALATION_EVENTS_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")


# ─── Queue writers ───────────────────────────────────────────────────────────


def _write_json_queue(path: str, items: List[Dict[str, Any]]) -> None:
    os.makedirs(QUEUE_DIR, exist_ok=True)
    tmp = f"{path}.tmp"
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "count":        len(items),
        "items":        items,
    }
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, path)


def _write_csv_queue(path: str, items: List[Dict[str, Any]]) -> None:
    if not items:
        return
    csv_path = path.replace(".json", ".csv")
    # Deterministic field order. New fields go to the end.
    preferred = ["contact_id", "tier", "hot_score", "channel", "target",
                 "sla_due_at", "reply_intent", "path", "path_reason"]
    # Collect any extra keys we haven't accounted for.
    all_keys = list(preferred)
    seen = set(preferred)
    for item in items:
        for k in item:
            if k not in seen:
                all_keys.append(k)
                seen.add(k)
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=all_keys, extrasaction="ignore")
        w.writeheader()
        for item in items:
            w.writerow(item)


# ─── Public API ──────────────────────────────────────────────────────────────


def enqueue_actions(actions: List[Dict[str, Any]],
                     *,
                     dry_run: bool = False) -> Dict[str, Any]:
    """Route each RoutedAction into the correct queue/task output.

    Returns a summary dict describing what was queued / skipped.
    """
    state = load_state()
    now_iso = datetime.now(timezone.utc).isoformat()

    by_channel: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    priority_tasks: List[Dict[str, Any]] = []
    meeting_accelerations: List[Dict[str, Any]] = []
    skipped_dup = 0
    skipped_invalid = 0
    processed = 0

    for action in actions:
        cid = str(action.get("contact_id") or "")
        if not cid:
            skipped_invalid += 1
            continue

        if should_skip_duplicate(cid, state=state):
            skipped_dup += 1
            logger.info("[Queue] Skipping duplicate escalation for contact %s", cid)
            continue

        path = action.get("path")
        if path == PATH_PRIORITY_TASK:
            priority_tasks.append(action)
        elif path == PATH_MEETING_ACCELERATE:
            meeting_accelerations.append(action)
        elif path == PATH_MANUAL_OUTREACH:
            channel = (action.get("channel") or "email").lower()
            by_channel[channel].append(_outreach_row(action))
        else:
            skipped_invalid += 1
            continue

        # Update state
        if not dry_run:
            state["last_escalated"][cid] = now_iso
            state["open_actions"][cid] = action
            _append_event("escalation_queued", action)

        processed += 1

    queue_summary = {}
    if not dry_run:
        # Write channel queues
        for ch, items in by_channel.items():
            path_map = {
                "whatsapp": WHATSAPP_QUEUE_FILE,
                "phone":    PHONE_QUEUE_FILE,
                "email":    EMAIL_QUEUE_FILE,
            }
            out_path = path_map.get(ch)
            if not out_path:
                logger.warning("[Queue] Unknown channel %s — skipping", ch)
                continue
            _write_json_queue(out_path, items)
            _write_csv_queue(out_path, items)
            queue_summary[ch] = {"count": len(items), "path": out_path}

        # Rewrite state file
        _save_state(state)

    summary = {
        "generated_at":           now_iso,
        "dry_run":                dry_run,
        "processed":              processed,
        "skipped_duplicate":      skipped_dup,
        "skipped_invalid":        skipped_invalid,
        "priority_tasks":         len(priority_tasks),
        "meeting_accelerations":  len(meeting_accelerations),
        "channel_queues":         queue_summary,
        "priority_task_actions":  priority_tasks,
        "meeting_acceleration_actions": meeting_accelerations,
    }

    logger.info(
        "[Queue] Processed=%d priority_tasks=%d meetings=%d channels=%s "
        "dup_skipped=%d invalid_skipped=%d%s",
        processed, len(priority_tasks), len(meeting_accelerations),
        {k: v["count"] for k, v in queue_summary.items()},
        skipped_dup, skipped_invalid, " [dry-run]" if dry_run else "",
    )
    return summary


def _outreach_row(action: Dict[str, Any]) -> Dict[str, Any]:
    """Flatten a RoutedAction into an operator-facing outreach row."""
    target = action.get("target")
    if not target:
        channel = (action.get("channel") or "").lower()
        target = (action.get("channel_contact_map") or {}).get(channel)
    return {
        "contact_id":    action.get("contact_id"),
        "tier":          action.get("tier"),
        "hot_score":     action.get("hot_score"),
        "channel":       action.get("channel"),
        "target":        target,
        "sla_due_at":    action.get("sla_due_at"),
        "reply_intent":  action.get("reply_intent"),
        "path":          action.get("path"),
        "path_reason":   action.get("path_reason"),
        "reasons":       "; ".join(action.get("reasons") or []),
    }


def summarize_queues() -> Dict[str, Any]:
    """Quick snapshot of current queue counts for observability."""
    out = {}
    for name, path in (
        ("whatsapp", WHATSAPP_QUEUE_FILE),
        ("phone",    PHONE_QUEUE_FILE),
        ("email",    EMAIL_QUEUE_FILE),
    ):
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                out[name] = {"count": data.get("count", 0),
                             "generated_at": data.get("generated_at")}
            except (json.JSONDecodeError, OSError):
                out[name] = {"count": 0, "error": "malformed"}
        else:
            out[name] = {"count": 0}
    return out


# ─── CLI self-test ───────────────────────────────────────────────────────────


def _self_test():
    print("=== Escalation Queue — Self-Test ===\n")
    passed = failed = 0

    # Use a disposable state file for the test to avoid polluting prod state.
    import tempfile
    global ESCALATION_STATE_FILE
    global ESCALATION_EVENTS_FILE
    global WHATSAPP_QUEUE_FILE, PHONE_QUEUE_FILE, EMAIL_QUEUE_FILE

    # Monkey-patch module-level constants to point into a tempdir.
    tmpdir = tempfile.mkdtemp(prefix="escalation_queue_test_")
    import sys
    mod = sys.modules[__name__]
    mod.ESCALATION_STATE_FILE = os.path.join(tmpdir, "state.json")
    mod.ESCALATION_EVENTS_FILE = os.path.join(tmpdir, "events.jsonl")
    mod.WHATSAPP_QUEUE_FILE = os.path.join(tmpdir, "whatsapp_queue.json")
    mod.PHONE_QUEUE_FILE = os.path.join(tmpdir, "phone_queue.json")
    mod.EMAIL_QUEUE_FILE = os.path.join(tmpdir, "email_queue.json")
    mod.STATS_DIR = tmpdir
    mod.LOG_DIR = tmpdir
    mod.QUEUE_DIR = tmpdir

    actions = [
        {
            "contact_id": "c_001", "tier": "H1", "hot_score": 95.0,
            "path": PATH_PRIORITY_TASK, "path_reason": "H1 tier",
            "channel": "whatsapp", "sla_due_at": "2026-04-19T00:30:00+00:00",
            "reply_intent": None, "reasons": ["c_suite", "meeting_req"],
            "task_type": "HOT Call — H1 (15min SLA)", "task_priority": "Critical",
            "target": "+966501234567",
        },
        {
            "contact_id": "c_002", "tier": "H2", "hot_score": 68.0,
            "path": PATH_MANUAL_OUTREACH, "path_reason": "H2 tier",
            "channel": "email", "sla_due_at": "2026-04-19T01:00:00+00:00",
            "reply_intent": "pricing_request",
            "reasons": ["pricing reply"], "target": "cfo@bank.com",
        },
        {
            "contact_id": "c_003", "tier": "H1", "hot_score": 88.0,
            "path": PATH_MEETING_ACCELERATE, "path_reason": "Meeting request",
            "channel": "email", "sla_due_at": "2026-04-19T00:30:00+00:00",
            "reply_intent": "meeting_request", "reasons": ["meeting_req"],
            "target": "ceo@fintech.com",
        },
        {
            "contact_id": "c_004", "tier": "H3", "hot_score": 45.0,
            "path": PATH_MANUAL_OUTREACH, "path_reason": "H3 tier",
            "channel": "whatsapp", "sla_due_at": "2026-04-19T08:00:00+00:00",
            "reply_intent": None, "reasons": ["industry fit"],
            "target": "+966501111111",
        },
    ]

    summary = enqueue_actions(actions)
    print(f"  processed          : {summary['processed']}")
    print(f"  priority_tasks     : {summary['priority_tasks']}")
    print(f"  meeting_accels     : {summary['meeting_accelerations']}")
    print(f"  channel_queues     : { {k: v['count'] for k,v in summary['channel_queues'].items()} }")
    print(f"  skipped_duplicate  : {summary['skipped_duplicate']}")

    if summary["processed"] == 4:
        print("  [PASS] all 4 actions processed"); passed += 1
    else:
        print(f"  [FAIL] expected 4, got {summary['processed']}"); failed += 1

    if summary["priority_tasks"] == 1:
        print("  [PASS] 1 priority_task routed"); passed += 1
    else:
        print(f"  [FAIL] expected 1 priority_task, got {summary['priority_tasks']}"); failed += 1

    if summary["meeting_accelerations"] == 1:
        print("  [PASS] 1 meeting_acceleration routed"); passed += 1
    else:
        print(f"  [FAIL] expected 1 meeting accel, got {summary['meeting_accelerations']}"); failed += 1

    if {"email", "whatsapp"} <= set(summary["channel_queues"].keys()):
        print("  [PASS] both email + whatsapp queues written"); passed += 1
    else:
        print(f"  [FAIL] expected email+whatsapp channels, got {list(summary['channel_queues'].keys())}"); failed += 1

    # Verify files
    if os.path.exists(mod.WHATSAPP_QUEUE_FILE):
        with open(mod.WHATSAPP_QUEUE_FILE) as f:
            data = json.load(f)
        if data.get("count") == 1:
            print("  [PASS] whatsapp_queue.json has 1 item"); passed += 1
        else:
            print(f"  [FAIL] expected 1 whatsapp item, got {data.get('count')}"); failed += 1
    else:
        print(f"  [FAIL] whatsapp_queue.json not written"); failed += 1

    # Run dedup: re-enqueue the same 4 actions. All 4 should be skipped.
    summary2 = enqueue_actions(actions)
    if summary2["processed"] == 0 and summary2["skipped_duplicate"] == 4:
        print("  [PASS] dedup blocked all 4 re-enqueues"); passed += 1
    else:
        print(f"  [FAIL] dedup failed: processed={summary2['processed']} dup={summary2['skipped_duplicate']}")
        failed += 1

    # summarize_queues snapshot
    snap = summarize_queues()
    print(f"\n  Queue snapshot: {snap}")
    if snap.get("whatsapp", {}).get("count", 0) >= 1:
        print("  [PASS] summarize_queues reads whatsapp count"); passed += 1
    else:
        print(f"  [FAIL] snapshot: {snap}"); failed += 1

    # Cleanup
    import shutil
    shutil.rmtree(tmpdir, ignore_errors=True)

    print(f"\n=== {passed} passed, {failed} failed ===")
    return failed == 0


if __name__ == "__main__":
    import sys
    ok = _self_test()
    sys.exit(0 if ok else 1)
