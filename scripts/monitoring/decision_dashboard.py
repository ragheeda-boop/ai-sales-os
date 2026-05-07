#!/usr/bin/env python3
"""
Decision Dashboard v2.1 — Console Output Only

Reads: data/logs/decision_trace.jsonl
Outputs: stats to console (no UI, no execution)
"""

import json
import os
from collections import Counter
from datetime import datetime, timezone

TRACE_PATH = "data/logs/decision_trace.jsonl"


def load_traces():
    """Load all traces from JSONL file."""
    traces = []
    if not os.path.exists(TRACE_PATH):
        print(f"[ERROR] Trace file not found: {TRACE_PATH}")
        return traces

    with open(TRACE_PATH, "r", encoding="utf-8") as f:
        for line_num, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                trace = json.loads(line)
                traces.append(trace)
            except json.JSONDecodeError as e:
                print(f"[WARN] Line {line_num}: JSON parse error: {e}")

    return traces


def compute_stats(traces):
    """Compute all stats from traces."""
    if not traces:
        return None

    total = len(traces)

    # Action distribution
    action_counts = Counter(t["action"] for t in traces)

    # NO_ACTION rate
    no_action_count = action_counts.get("NO_ACTION", 0)
    no_action_rate = (no_action_count / total * 100) if total > 0 else 0

    # Dedup blocked rate
    dedup_blocked = sum(1 for t in traces if t.get("winning_rule") == "dedup_blocked")
    dedup_rate = (dedup_blocked / total * 100) if total > 0 else 0

    # Escalation: CRITICAL vs SOFT
    esc_critical = sum(1 for t in traces if t.get("escalation_type") == "CRITICAL")
    esc_soft = sum(1 for t in traces if t.get("escalation_type") == "SOFT")

    # Average SLA (only for actions that have SLA)
    sla_values = [t["sla_hours"] for t in traces if t.get("sla_hours", 0) > 0]
    avg_sla = sum(sla_values) / len(sla_values) if sla_values else 0

    # Top 10 decision reasons
    reason_counter = Counter(t["reason"] for t in traces if t.get("reason"))
    top_reasons = reason_counter.most_common(10)

    # Top 10 winning rules
    rule_counter = Counter(t["winning_rule"] for t in traces if t.get("winning_rule"))
    top_rules = rule_counter.most_common(10)

    # State distribution
    state_counts = Counter(t.get("state", "UNKNOWN") for t in traces)

    # Mode distribution
    mode_counts = Counter(t.get("mode", "UNKNOWN") for t in traces)

    # Executed vs not executed
    executed = sum(1 for t in traces if t.get("executed"))
    errors = sum(1 for t in traces if t.get("error"))

    return {
        "total": total,
        "action_counts": action_counts,
        "no_action_rate": no_action_rate,
        "dedup_blocked": dedup_blocked,
        "dedup_rate": dedup_rate,
        "esc_critical": esc_critical,
        "esc_soft": esc_soft,
        "avg_sla": avg_sla,
        "top_reasons": top_reasons,
        "top_rules": top_rules,
        "state_counts": state_counts,
        "mode_counts": mode_counts,
        "executed": executed,
        "errors": errors,
    }


def print_dashboard(stats):
    """Print dashboard to console."""
    if stats is None:
        print("\n[NO DATA] No traces found. Run shadow mode first:")
        print("  python scripts/decision/unified_decision_engine.py --shadow --limit 100\n")
        return

    print("\n" + "=" * 70)
    print(" " * 25 + "DECISION DASHBOARD v2.1" + " " * 25)
    print("=" * 70)

    # Summary
    print(f"\n📊 TOTAL DECISIONS: {stats['total']}")
    print(f"   Executed: {stats['executed']} | Errors: {stats['errors']}")

    # Mode distribution
    print(f"\n🎛  MODE DISTRIBUTION:")
    for mode, count in sorted(stats["mode_counts"].items(), key=lambda x: -x[1]):
        pct = (count / stats["total"] * 100) if stats["total"] > 0 else 0
        print(f"   {mode:15s}: {count:4d} ({pct:5.1f}%)")

    # Action distribution
    print(f"\n⚡ ACTION DISTRIBUTION:")
    for action, count in sorted(stats["action_counts"].items(), key=lambda x: -x[1]):
        pct = (count / stats["total"] * 100) if stats["total"] > 0 else 0
        print(f"   {action:20s}: {count:4d} ({pct:5.1f}%)")

    # NO_ACTION rate
    print(f"\n🚫 NO_ACTION RATE: {stats['no_action_rate']:.1f}% ({stats['action_counts'].get('NO_ACTION', 0)} contacts)")

    # Dedup blocked
    print(f"🛑 DEDUP BLOCKED: {stats['dedup_blocked']} ({stats['dedup_rate']:.1f}%)")

    # Escalation split
    print(f"\n🚨 ESCALATION SPLIT:")
    print(f"   CRITICAL: {stats['esc_critical']}")
    print(f"   SOFT:     {stats['esc_soft']}")

    # Average SLA
    print(f"\n⏱ AVERAGE SLA: {stats['avg_sla']:.1f} hours")

    # State distribution
    print(f"\n📍 CONTACT STATE DISTRIBUTION:")
    for state, count in sorted(stats["state_counts"].items(), key=lambda x: -x[1]):
        pct = (count / stats["total"] * 100) if stats["total"] > 0 else 0
        print(f"   {state:25s}: {count:4d} ({pct:5.1f}%)")

    # Top 10 decision reasons
    print(f"\n📝 TOP 10 DECISION REASONS:")
    for i, (reason, count) in enumerate(stats["top_reasons"], 1):
        pct = (count / stats["total"] * 100) if stats["total"] > 0 else 0
        reason_short = reason[:60] + "..." if len(reason) > 60 else reason
        print(f"   {i:2d}. {reason_short:62s} {count:4d} ({pct:5.1f}%)")

    # Top 10 winning rules
    print(f"\n🏆 TOP 10 WINNING RULES:")
    for i, (rule, count) in enumerate(stats["top_rules"], 1):
        pct = (count / stats["total"] * 100) if stats["total"] > 0 else 0
        print(f"   {i:2d}. {rule:30s} {count:4d} ({pct:5.1f}%)")

    print("\n" + "=" * 70)
    print(f"Log: {TRACE_PATH}")
    print("=" * 70 + "\n")


def main():
    print("Decision Dashboard v2.1 — Loading traces...")
    traces = load_traces()

    if not traces:
        print_dashboard(None)
        return

    print(f"Loaded {len(traces)} traces from {TRACE_PATH}")
    stats = compute_stats(traces)
    print_dashboard(stats)


if __name__ == "__main__":
    main()
