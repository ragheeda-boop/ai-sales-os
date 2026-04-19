#!/usr/bin/env python3
"""
Apollo Net-New Prospecting — Feedback Tracker (v2.0)

Central performance registry for the self-learning outbound engine.
Records send / open / reply / bounce / meeting / unsub events tagged by
segment, sequence, variant, and mailbox, then computes rolling rates.

Written files (under data/stats/prospecting/):
    segment_performance.json   — per (industry × role) rolling stats
    sequence_performance.json  — per sequence + per variant rolling stats
    mailbox_health.json        — per mailbox rolling stats (bounce/reply/sends)
    ab_test_results.json       — per segment A/B winner analysis

All rates are rolling over PERFORMANCE_WINDOW_DAYS (14d default), refreshed
each time record_event() or rebuild_all() is called.

Event storage:
    events.jsonl (append-only) — each line:
        {"ts": iso, "type": "send|open|reply|bounce|meeting|unsub",
         "segment": "...", "sequence": "...", "variant": "A|B|null",
         "mailbox": "...", "contact_id": "..." }

This is an append-only log to preserve full auditability. Rates are recomputed
from the log on demand — no hidden denormalized state.

Public API:
    record_event(event_type, segment=None, sequence=None, variant=None,
                 mailbox=None, contact_id=None, intent=None) -> None
    rebuild_all() -> dict        # recompute all stats files from events.jsonl
    get_segment_stats(segment) -> dict
    get_mailbox_health(mailbox) -> dict
    get_sequence_stats(sequence, variant=None) -> dict
    top_segments(n=4) -> list     # by performance_score desc
    bottom_segments(n=4) -> list  # by performance_score asc (judged only)
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Any, Dict, Iterable, List, Optional, Tuple

from apollo_prospecting_config import (
    AB_MIN_REPLY_SAMPLE,
    AB_MIN_SAMPLE_PER_VARIANT,
    AB_VARIANT_A,
    AB_VARIANT_B,
    AB_WINNER_LIFT_THRESHOLD,
    AB_TEST_RESULTS_FILE,
    LOG_DIR,
    MAILBOX_HEALTH_FILE,
    MAILBOX_HEALTH_WINDOW_DAYS,
    PERFORMANCE_SCORE_CEILING,
    PERFORMANCE_SCORE_FLOOR,
    PERFORMANCE_WEIGHTS,
    PERFORMANCE_WINDOW_DAYS,
    SEGMENT_PERFORMANCE_FILE,
    SEQUENCE_PERFORMANCE_FILE,
    STATS_DIR,
)

log = logging.getLogger(__name__)

# Event log lives next to the other logs.
EVENTS_FILE = os.path.join(LOG_DIR, "prospecting_events.jsonl")

_IO_LOCK = Lock()

EVENT_TYPES = {"send", "open", "reply", "bounce", "meeting", "unsub"}
POSITIVE_INTENTS = {"positive", "meeting_request", "pricing_request",
                    "demo_request", "buying_signal"}


# ─── File helpers ────────────────────────────────────────────────────────────


def _ensure_dirs():
    os.makedirs(LOG_DIR, exist_ok=True)
    os.makedirs(STATS_DIR, exist_ok=True)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(ts: str) -> Optional[datetime]:
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (ValueError, AttributeError):
        return None


def _write_json_atomic(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True, default=str)
    os.replace(tmp, path)


def _read_json(path: str, default: Any) -> Any:
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        log.warning("Could not read %s: %s", path, e)
        return default


# ─── Event ingest ────────────────────────────────────────────────────────────


def record_event(
    event_type: str,
    segment: Optional[str] = None,
    sequence: Optional[str] = None,
    variant: Optional[str] = None,
    mailbox: Optional[str] = None,
    contact_id: Optional[str] = None,
    intent: Optional[str] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> None:
    """Append one event to the log. No rate computation here — cheap operation.

    For batched runs, the pipeline should call rebuild_all() at the end
    to refresh the stats files in one pass.
    """
    if event_type not in EVENT_TYPES:
        log.warning("Unknown event type: %s", event_type)
        return
    _ensure_dirs()
    payload = {
        "ts":        _now_iso(),
        "type":      event_type,
        "segment":   segment,
        "sequence":  sequence,
        "variant":   variant,
        "mailbox":   mailbox,
        "contact_id": contact_id,
        "intent":    intent,
    }
    if extra:
        payload["extra"] = extra
    with _IO_LOCK:
        with open(EVENTS_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(payload, default=str) + "\n")


# ─── Event scan ──────────────────────────────────────────────────────────────


def _iter_events_since(cutoff: datetime) -> Iterable[Dict[str, Any]]:
    if not os.path.exists(EVENTS_FILE):
        return
    with open(EVENTS_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            dt = _parse_iso(e.get("ts", ""))
            if not dt or dt < cutoff:
                continue
            yield e


# ─── Aggregation primitive ───────────────────────────────────────────────────


def _empty_bucket() -> Dict[str, int]:
    return {"sends": 0, "opens": 0, "replies": 0, "bounces": 0,
            "meetings": 0, "unsubs": 0, "positive_replies": 0}


def _inc_bucket(b: Dict[str, int], event: Dict[str, Any]) -> None:
    t = event.get("type")
    if t == "send":
        b["sends"] += 1
    elif t == "open":
        b["opens"] += 1
    elif t == "reply":
        b["replies"] += 1
        if event.get("intent") in POSITIVE_INTENTS:
            b["positive_replies"] += 1
    elif t == "bounce":
        b["bounces"] += 1
    elif t == "meeting":
        b["meetings"] += 1
    elif t == "unsub":
        b["unsubs"] += 1


def _rates(b: Dict[str, int]) -> Dict[str, float]:
    s = max(1, b["sends"])
    return {
        "open_rate":          b["opens"] / s,
        "reply_rate":         b["replies"] / s,
        "positive_reply_rate": b["positive_replies"] / s,
        "bounce_rate":        b["bounces"] / s,
        "meeting_rate":       b["meetings"] / s,
        "unsub_rate":         b["unsubs"] / s,
    }


def _performance_score(rates: Dict[str, float]) -> float:
    """Weighted score 0-100 using PERFORMANCE_WEIGHTS.

    Bounce is penalized (weight is negative in config); we apply the negative
    weight as a positive penalty: score -= |w_bounce| * bounce_rate.
    """
    score = 0.0
    for metric, weight in PERFORMANCE_WEIGHTS.items():
        val = rates.get(metric, 0.0)
        # Clamp rate to [0, 1] for scoring — some datasets can overshoot
        val = max(0.0, min(1.0, val))
        score += weight * val * 100.0
    score = max(PERFORMANCE_SCORE_FLOOR, min(PERFORMANCE_SCORE_CEILING, score))
    return round(score, 2)


# ─── Rebuild pipelines ───────────────────────────────────────────────────────


def rebuild_all(window_days: int = PERFORMANCE_WINDOW_DAYS,
                mailbox_window_days: int = MAILBOX_HEALTH_WINDOW_DAYS) -> Dict[str, Any]:
    """Rebuild every stats file from the event log.

    Returns a summary dict of what was written. Missing events file is OK —
    produces empty stats, writes them, and returns zero counters.
    """
    _ensure_dirs()

    now = datetime.now(timezone.utc)
    seg_cutoff = now - timedelta(days=window_days)
    mb_cutoff = now - timedelta(days=mailbox_window_days)

    segment_buckets: Dict[str, Dict[str, int]] = {}
    sequence_buckets: Dict[Tuple[str, str], Dict[str, int]] = {}  # (seq, variant)
    mailbox_buckets: Dict[str, Dict[str, int]] = {}

    events_scanned = 0
    for event in _iter_events_since(min(seg_cutoff, mb_cutoff)):
        events_scanned += 1
        dt = _parse_iso(event.get("ts", "")) or now

        # Segment / sequence use long window.
        if dt >= seg_cutoff:
            if event.get("segment"):
                segment_buckets.setdefault(event["segment"], _empty_bucket())
                _inc_bucket(segment_buckets[event["segment"]], event)
            if event.get("sequence"):
                key = (event["sequence"], event.get("variant") or "")
                sequence_buckets.setdefault(key, _empty_bucket())
                _inc_bucket(sequence_buckets[key], event)

        # Mailbox health uses shorter window.
        if dt >= mb_cutoff and event.get("mailbox"):
            mailbox_buckets.setdefault(event["mailbox"], _empty_bucket())
            _inc_bucket(mailbox_buckets[event["mailbox"]], event)

    # ── Segment performance ──
    segment_stats = {}
    for seg, b in segment_buckets.items():
        rates = _rates(b)
        segment_stats[seg] = {
            **b,
            **rates,
            "performance_score": _performance_score(rates),
            "enrollments":       b["sends"],   # alias used by volume_planner
            "window_days":       window_days,
            "last_updated":      now.isoformat(),
        }

    # ── Sequence performance (with A/B roll-up) ──
    sequence_stats: Dict[str, Any] = {}
    for (seq, variant), b in sequence_buckets.items():
        sequence_stats.setdefault(seq, {"variants": {}, "total": _empty_bucket()})
        rates = _rates(b)
        entry = {
            **b,
            **rates,
            "performance_score": _performance_score(rates),
        }
        key = variant if variant else "_no_variant"
        sequence_stats[seq]["variants"][key] = entry
        # Roll into total.
        t = sequence_stats[seq]["total"]
        for k in b:
            t[k] = t.get(k, 0) + b[k]

    # Finalize sequence totals.
    for seq, payload in sequence_stats.items():
        t = payload["total"]
        payload["total"] = {**t, **_rates(t), "performance_score": _performance_score(_rates(t))}
        payload["window_days"] = window_days
        payload["last_updated"] = now.isoformat()

    # ── Mailbox health ──
    mailbox_health: Dict[str, Any] = {}
    for mb, b in mailbox_buckets.items():
        rates = _rates(b)
        mailbox_health[mb] = {
            "window_days":  mailbox_window_days,
            "sends":        b["sends"],
            "bounces":      b["bounces"],
            "replies":      b["replies"],
            "bounce_rate":  round(rates["bounce_rate"], 4),
            "reply_rate":   round(rates["reply_rate"], 4),
            "last_updated": now.isoformat(),
        }

    # ── A/B test winner analysis ──
    ab_results = _compute_ab_results(sequence_stats)

    # ── Persist ──
    _write_json_atomic(SEGMENT_PERFORMANCE_FILE, segment_stats)
    _write_json_atomic(SEQUENCE_PERFORMANCE_FILE, sequence_stats)
    _write_json_atomic(MAILBOX_HEALTH_FILE, mailbox_health)
    _write_json_atomic(AB_TEST_RESULTS_FILE, ab_results)

    summary = {
        "events_scanned":   events_scanned,
        "segments":         len(segment_stats),
        "sequences":        len(sequence_stats),
        "mailboxes":        len(mailbox_health),
        "ab_decisions":     sum(1 for r in ab_results.values() if r.get("winner")),
        "window_days":      window_days,
        "mailbox_window":   mailbox_window_days,
        "generated_at":     now.isoformat(),
    }
    log.info("[Feedback Tracker] Rebuilt stats: %s", summary)
    return summary


def _compute_ab_results(sequence_stats: Dict[str, Any]) -> Dict[str, Any]:
    """Given per-sequence variant rates, decide winners.

    Rules:
        - Both variants must have AB_MIN_SAMPLE_PER_VARIANT sends
        - Each must have at least AB_MIN_REPLY_SAMPLE replies
        - Winner's reply_rate must exceed loser's by AB_WINNER_LIFT_THRESHOLD (relative)
        - Otherwise status = "insufficient" or "tied"
    """
    results = {}
    for seq, payload in sequence_stats.items():
        variants = payload.get("variants", {})
        a = variants.get(AB_VARIANT_A)
        b = variants.get(AB_VARIANT_B)
        if not (a and b):
            results[seq] = {"status": "no_ab_data", "winner": None}
            continue

        if a["sends"] < AB_MIN_SAMPLE_PER_VARIANT or b["sends"] < AB_MIN_SAMPLE_PER_VARIANT:
            results[seq] = {
                "status":  "insufficient_sample",
                "winner":  None,
                "a_sends": a["sends"], "b_sends": b["sends"],
            }
            continue

        if a["replies"] < AB_MIN_REPLY_SAMPLE or b["replies"] < AB_MIN_REPLY_SAMPLE:
            results[seq] = {
                "status":  "insufficient_replies",
                "winner":  None,
                "a_replies": a["replies"], "b_replies": b["replies"],
            }
            continue

        ar, br = a["reply_rate"], b["reply_rate"]
        if ar == 0 and br == 0:
            results[seq] = {"status": "no_engagement", "winner": None}
            continue

        best, other, best_label, other_label = (
            (ar, br, AB_VARIANT_A, AB_VARIANT_B) if ar >= br
            else (br, ar, AB_VARIANT_B, AB_VARIANT_A)
        )
        lift = (best - other) / max(other, 1e-6)
        if lift >= AB_WINNER_LIFT_THRESHOLD:
            results[seq] = {
                "status":     "winner",
                "winner":     best_label,
                "loser":      other_label,
                "lift":       round(lift, 3),
                "a_rate":     round(ar, 4),
                "b_rate":     round(br, 4),
                "a_sends":    a["sends"],
                "b_sends":    b["sends"],
            }
        else:
            results[seq] = {
                "status":  "tied",
                "winner":  None,
                "lift":    round(lift, 3),
                "a_rate":  round(ar, 4),
                "b_rate":  round(br, 4),
            }
    return results


# ─── Read helpers (no recompute) ─────────────────────────────────────────────


def get_segment_stats(segment: Optional[str] = None) -> Any:
    stats = _read_json(SEGMENT_PERFORMANCE_FILE, {})
    if segment:
        return stats.get(segment, {})
    return stats


def get_mailbox_health(mailbox: Optional[str] = None) -> Any:
    stats = _read_json(MAILBOX_HEALTH_FILE, {})
    if mailbox:
        return stats.get(mailbox, {})
    return stats


def get_sequence_stats(sequence: Optional[str] = None, variant: Optional[str] = None) -> Any:
    stats = _read_json(SEQUENCE_PERFORMANCE_FILE, {})
    if sequence and variant is not None:
        return stats.get(sequence, {}).get("variants", {}).get(variant, {})
    if sequence:
        return stats.get(sequence, {})
    return stats


def get_ab_results() -> Dict[str, Any]:
    return _read_json(AB_TEST_RESULTS_FILE, {})


def top_segments(n: int = 4) -> List[Dict[str, Any]]:
    stats = get_segment_stats()
    ranked = sorted(
        stats.items(),
        key=lambda kv: kv[1].get("performance_score", 0),
        reverse=True,
    )
    return [{"segment": k, **v} for k, v in ranked[:n]]


def bottom_segments(n: int = 4, min_enrollments: int = 30) -> List[Dict[str, Any]]:
    stats = get_segment_stats()
    judged = [(k, v) for k, v in stats.items() if v.get("enrollments", 0) >= min_enrollments]
    ranked = sorted(judged, key=lambda kv: kv[1].get("performance_score", 0))
    return [{"segment": k, **v} for k, v in ranked[:n]]


# ─── CLI self-test ───────────────────────────────────────────────────────────


def _self_test():
    import random
    from apollo_prospecting_config import all_segments

    print("=== Feedback Tracker Self-Test ===")
    _ensure_dirs()

    # Seed some synthetic events across 4 segments to exercise rebuild_all.
    segs = all_segments()[:6]
    random.seed(42)
    for seg in segs:
        name = seg["segment"]
        for _ in range(80):
            record_event("send", segment=name, sequence=seg["sequence_name"],
                         variant=random.choice(["A", "B"]), mailbox="ragheed_muhide")
        for _ in range(25):
            record_event("open", segment=name, sequence=seg["sequence_name"], mailbox="ragheed_muhide")
        for _ in range(random.randint(2, 8)):
            record_event("reply", segment=name, sequence=seg["sequence_name"],
                         variant=random.choice(["A", "B"]), mailbox="ragheed_muhide",
                         intent=random.choice(["positive", "neutral", "negative"]))

    summary = rebuild_all()
    print("Rebuild summary:", json.dumps(summary, indent=2))
    print("\nTop 3 segments by performance:")
    for s in top_segments(3):
        print(f"  {s['segment']:40} score={s['performance_score']:.1f} reply_rate={s['reply_rate']:.2%}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    _self_test()
