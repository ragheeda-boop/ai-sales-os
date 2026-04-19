#!/usr/bin/env python3
"""
Escalation Stats (v1.0)

Rolling-window observability for the HOT Lead Escalation Layer.
Reads the append-only event log + current state file and produces a
summary report that the operator consumes via:

    python escalation_stats.py                      # 7-day rolling report
    python escalation_stats.py --days 1             # today only
    python escalation_stats.py --days 30            # last month
    python escalation_stats.py --export             # also write JSON

Report sections:

    1. Volume            — HOT leads escalated per day / by tier
    2. Tier distribution — H1 / H2 / H3 split + mix over time
    3. Path split        — priority_task vs manual_outreach vs meeting_accel
    4. Channel split     — whatsapp / phone / email
    5. Intent breakdown  — which reply intents triggered escalations
    6. SLA compliance    — % actioned before sla_due_at
    7. Dedup load        — how many re-escalations were blocked
    8. Queue snapshot    — current open queues

Public API:
    build_report(days: int = 7) -> dict
    print_report(days: int = 7) -> int    # prints human-readable, returns exit code

No Notion writes. Reads only from `data/logs/escalation/escalation_events.jsonl`
and `data/stats/escalation/escalation_state.json`. Writes a summary JSON to
`data/stats/escalation/last_escalation_stats.json` when `--export` is passed.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from escalation_config import (
    ALL_PATHS,
    ALL_TIERS,
    ESCALATION_EVENTS_FILE,
    ESCALATION_STATE_FILE,
    ESCALATION_STATS_FILE,
    HOT_SLA_MINUTES,
    STATS_DIR,
)
from escalation_queue import summarize_queues

# ─── Logging ─────────────────────────────────────────────────────────────────

_LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "escalation_stats.log")
logger = logging.getLogger("escalation_stats")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    fh = logging.FileHandler(_LOG_FILE)
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
    logger.addHandler(fh)


# ─── Event log reader ────────────────────────────────────────────────────────


def _iter_events(since: datetime) -> List[Dict[str, Any]]:
    """Read the JSONL event log and return events ≥ `since`."""
    out: List[Dict[str, Any]] = []
    if not os.path.exists(ESCALATION_EVENTS_FILE):
        return out
    with open(ESCALATION_EVENTS_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                evt = json.loads(line)
            except json.JSONDecodeError:
                continue
            ts_raw = evt.get("ts")
            if not ts_raw:
                continue
            try:
                ts = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
            except ValueError:
                continue
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            if ts >= since:
                evt["_ts"] = ts
                out.append(evt)
    return out


def _iso_day(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d")


# ─── Report builder ──────────────────────────────────────────────────────────


def build_report(days: int = 7) -> Dict[str, Any]:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    events = _iter_events(since)

    # Only consider "escalation_queued" for volume — "escalation_actioned"
    # / "escalation_expired" get counted separately.
    queued = [e for e in events if e.get("kind") == "escalation_queued"]
    actioned = [e for e in events if e.get("kind") == "escalation_actioned"]
    expired = [e for e in events if e.get("kind") == "escalation_expired"]

    per_day: Dict[str, int] = defaultdict(int)
    tier_counts: Counter = Counter()
    path_counts: Counter = Counter()
    channel_counts: Counter = Counter()
    intent_counts: Counter = Counter()
    tier_per_day: Dict[str, Counter] = defaultdict(Counter)

    for evt in queued:
        p = evt.get("payload") or {}
        day = _iso_day(evt["_ts"])
        per_day[day] += 1
        tier = p.get("tier") or "unknown"
        tier_counts[tier] += 1
        tier_per_day[day][tier] += 1
        path = p.get("path") or "unknown"
        path_counts[path] += 1
        channel = (p.get("channel") or "unknown").lower()
        channel_counts[channel] += 1
        intent = p.get("reply_intent") or "none"
        intent_counts[intent] += 1

    # SLA compliance: an event is "compliant" if it was actioned before
    # its sla_due_at. We need to pair actioned events with queued events
    # by contact_id (best-effort; a contact may be re-escalated).
    queued_by_contact: Dict[str, Dict[str, Any]] = {}
    for evt in queued:
        cid = (evt.get("payload") or {}).get("contact_id")
        if cid:
            queued_by_contact[str(cid)] = evt

    sla_total = sla_compliant = sla_breach = 0
    for evt in actioned:
        p = evt.get("payload") or {}
        cid = str(p.get("contact_id") or "")
        original = queued_by_contact.get(cid)
        if not original:
            continue
        op = original.get("payload") or {}
        sla_due_raw = op.get("sla_due_at")
        if not sla_due_raw:
            continue
        try:
            sla_due = datetime.fromisoformat(sla_due_raw.replace("Z", "+00:00"))
        except ValueError:
            continue
        if sla_due.tzinfo is None:
            sla_due = sla_due.replace(tzinfo=timezone.utc)
        sla_total += 1
        if evt["_ts"] <= sla_due:
            sla_compliant += 1
        else:
            sla_breach += 1

    sla_compliance_pct = (100.0 * sla_compliant / sla_total) if sla_total else None

    # Dedup load (how many re-escalations were blocked).
    dedup_events = [e for e in events if e.get("kind") == "escalation_deduped"]
    dedup_blocked = len(dedup_events)

    # Current queue snapshot.
    queues = summarize_queues()

    # Open actions (from state file).
    open_actions_count = 0
    if os.path.exists(ESCALATION_STATE_FILE):
        try:
            with open(ESCALATION_STATE_FILE, encoding="utf-8") as f:
                state = json.load(f)
            open_actions_count = len(state.get("open_actions", {}))
        except (json.JSONDecodeError, OSError):
            pass

    report = {
        "generated_at":     datetime.now(timezone.utc).isoformat(),
        "window_days":      days,
        "since":            since.isoformat(),
        "events_read":      len(events),
        "volume": {
            "total_queued":      len(queued),
            "total_actioned":    len(actioned),
            "total_expired":     len(expired),
            "per_day":           dict(sorted(per_day.items())),
            "tier_per_day":      {d: dict(c) for d, c in sorted(tier_per_day.items())},
        },
        "tier_distribution":  dict(tier_counts),
        "path_distribution":  dict(path_counts),
        "channel_distribution": dict(channel_counts),
        "intent_distribution": dict(intent_counts),
        "sla_compliance": {
            "total":         sla_total,
            "compliant":     sla_compliant,
            "breach":        sla_breach,
            "compliance_pct": sla_compliance_pct,
        },
        "dedup_blocked":   dedup_blocked,
        "queue_snapshot":  queues,
        "open_actions":    open_actions_count,
    }
    return report


# ─── Printer ─────────────────────────────────────────────────────────────────


def print_report(days: int = 7, *, export: bool = False) -> int:
    report = build_report(days=days)

    print("=" * 72)
    print(f"Escalation Stats  —  last {days} day(s)")
    print(f"Generated: {report['generated_at']}")
    print(f"Events read: {report['events_read']}")
    print("=" * 72)

    v = report["volume"]
    print(f"\n[1] Volume")
    print(f"    Queued    : {v['total_queued']}")
    print(f"    Actioned  : {v['total_actioned']}")
    print(f"    Expired   : {v['total_expired']}")
    if v["per_day"]:
        print(f"    Per day   :")
        for d, c in v["per_day"].items():
            tier_split = report["volume"]["tier_per_day"].get(d, {})
            split_str = ", ".join(f"{t}={n}" for t, n in tier_split.items())
            print(f"      {d}  {c:>4}   ({split_str})")

    print(f"\n[2] Tier distribution")
    for t in ALL_TIERS + ["unknown"]:
        n = report["tier_distribution"].get(t, 0)
        if n:
            print(f"    {t:<8} : {n}")

    print(f"\n[3] Path distribution")
    for p in ALL_PATHS + ["unknown"]:
        n = report["path_distribution"].get(p, 0)
        if n:
            print(f"    {p:<22} : {n}")

    print(f"\n[4] Channel distribution")
    for c, n in sorted(report["channel_distribution"].items(), key=lambda x: -x[1]):
        print(f"    {c:<10} : {n}")

    print(f"\n[5] Intent breakdown")
    for i, n in sorted(report["intent_distribution"].items(), key=lambda x: -x[1]):
        print(f"    {i:<20} : {n}")

    sla = report["sla_compliance"]
    print(f"\n[6] SLA compliance")
    if sla["total"]:
        print(f"    Actioned within SLA : {sla['compliant']}/{sla['total']}  ({sla['compliance_pct']:.1f}%)")
        print(f"    SLA breach          : {sla['breach']}")
        if sla["compliance_pct"] is not None and sla["compliance_pct"] < 80:
            print(f"    ⚠  SLA compliance below 80% — response capacity likely saturated.")
    else:
        print(f"    No actioned events yet in window.")

    print(f"\n[7] Dedup load")
    print(f"    Re-escalations blocked: {report['dedup_blocked']}")

    print(f"\n[8] Queue snapshot")
    for ch, info in report["queue_snapshot"].items():
        n = info.get("count", 0)
        ts = info.get("generated_at", "—")
        print(f"    {ch:<10} : {n}   (last written: {ts})")

    print(f"\n[9] Open actions (in-flight)")
    print(f"    Tracked contacts: {report['open_actions']}")

    print("\n" + "=" * 72)

    if export:
        os.makedirs(STATS_DIR, exist_ok=True)
        with open(ESCALATION_STATS_FILE, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, sort_keys=True, default=str)
        print(f"Exported: {ESCALATION_STATS_FILE}")

    # Exit code conventions:
    #   0 = healthy
    #   1 = SLA compliance < 80% OR open_actions > 200 (likely saturation)
    if sla["compliance_pct"] is not None and sla["compliance_pct"] < 80:
        return 1
    if report["open_actions"] > 200:
        return 1
    return 0


# ─── CLI ────────────────────────────────────────────────────────────────────


def main() -> int:
    parser = argparse.ArgumentParser(description="Escalation Layer stats report")
    parser.add_argument("--days", type=int, default=7,
                        help="Rolling window in days (default: 7)")
    parser.add_argument("--export", action="store_true",
                        help="Also write summary JSON to last_escalation_stats.json")
    args = parser.parse_args()
    return print_report(days=args.days, export=args.export)


# ─── CLI self-test ───────────────────────────────────────────────────────────


def _self_test() -> int:
    """Smoke test: exercise build_report with a synthetic event log."""
    import tempfile
    print("=== Escalation Stats — Self-Test ===\n")
    passed = failed = 0

    tmpdir = tempfile.mkdtemp(prefix="escalation_stats_test_")
    events_path = os.path.join(tmpdir, "events.jsonl")

    now = datetime.now(timezone.utc)
    synthetic_events = [
        # Queued (today)
        {"ts": now.isoformat(), "kind": "escalation_queued",
         "payload": {"contact_id": "c1", "tier": "H1", "path": "priority_task",
                     "channel": "whatsapp", "reply_intent": "meeting_request",
                     "sla_due_at": (now + timedelta(minutes=15)).isoformat()}},
        {"ts": now.isoformat(), "kind": "escalation_queued",
         "payload": {"contact_id": "c2", "tier": "H2", "path": "manual_outreach",
                     "channel": "email", "reply_intent": "pricing_request",
                     "sla_due_at": (now + timedelta(minutes=60)).isoformat()}},
        {"ts": now.isoformat(), "kind": "escalation_queued",
         "payload": {"contact_id": "c3", "tier": "H3", "path": "manual_outreach",
                     "channel": "email", "reply_intent": None,
                     "sla_due_at": (now + timedelta(hours=8)).isoformat()}},
        # Actioned within SLA
        {"ts": (now + timedelta(minutes=5)).isoformat(), "kind": "escalation_actioned",
         "payload": {"contact_id": "c1"}},
        # Actioned breach (beyond SLA)
        {"ts": (now + timedelta(minutes=120)).isoformat(), "kind": "escalation_actioned",
         "payload": {"contact_id": "c2"}},
        # Deduped
        {"ts": now.isoformat(), "kind": "escalation_deduped",
         "payload": {"contact_id": "c1"}},
        {"ts": now.isoformat(), "kind": "escalation_deduped",
         "payload": {"contact_id": "c1"}},
    ]
    with open(events_path, "w", encoding="utf-8") as f:
        for evt in synthetic_events:
            f.write(json.dumps(evt) + "\n")

    # Monkey-patch module globals to point into tempdir.
    mod = sys.modules[__name__]
    mod.ESCALATION_EVENTS_FILE = events_path
    mod.ESCALATION_STATE_FILE = os.path.join(tmpdir, "state.json")
    mod.ESCALATION_STATS_FILE = os.path.join(tmpdir, "last_escalation_stats.json")
    mod.STATS_DIR = tmpdir

    report = build_report(days=7)
    print(f"  events_read         : {report['events_read']}")
    print(f"  total_queued        : {report['volume']['total_queued']}")
    print(f"  tier_distribution   : {report['tier_distribution']}")
    print(f"  path_distribution   : {report['path_distribution']}")
    print(f"  channel_distribution: {report['channel_distribution']}")
    print(f"  sla_compliance      : {report['sla_compliance']}")
    print(f"  dedup_blocked       : {report['dedup_blocked']}")

    if report["volume"]["total_queued"] == 3:
        print("  [PASS] 3 queued events counted"); passed += 1
    else:
        print(f"  [FAIL] expected 3 queued, got {report['volume']['total_queued']}"); failed += 1

    if report["tier_distribution"].get("H1") == 1 \
       and report["tier_distribution"].get("H2") == 1 \
       and report["tier_distribution"].get("H3") == 1:
        print("  [PASS] tier split 1/1/1 correct"); passed += 1
    else:
        print(f"  [FAIL] tier split wrong: {report['tier_distribution']}"); failed += 1

    if report["path_distribution"].get("priority_task") == 1 \
       and report["path_distribution"].get("manual_outreach") == 2:
        print("  [PASS] path split correct"); passed += 1
    else:
        print(f"  [FAIL] path split wrong: {report['path_distribution']}"); failed += 1

    if report["sla_compliance"]["compliant"] == 1 \
       and report["sla_compliance"]["breach"] == 1:
        print("  [PASS] SLA compliance 1 compliant + 1 breach"); passed += 1
    else:
        print(f"  [FAIL] SLA wrong: {report['sla_compliance']}"); failed += 1

    if report["dedup_blocked"] == 2:
        print("  [PASS] 2 dedup events counted"); passed += 1
    else:
        print(f"  [FAIL] expected 2 dedups, got {report['dedup_blocked']}"); failed += 1

    # Cleanup
    import shutil
    shutil.rmtree(tmpdir, ignore_errors=True)

    print(f"\n=== {passed} passed, {failed} failed ===")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    # If self-test flag present, run it; otherwise normal CLI.
    if "--self-test" in sys.argv:
        sys.exit(_self_test())
    sys.exit(main())
