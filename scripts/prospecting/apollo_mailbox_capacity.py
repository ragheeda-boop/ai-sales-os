#!/usr/bin/env python3
"""
Apollo Net-New Prospecting — Mailbox Capacity Allocator (v2.0)

Capacity-aware mailbox selection with:
    - Per-mailbox daily + hourly caps
    - Warm-up ramp for new mailboxes (30/day → 150/day over 14 days)
    - Persistent usage counter (mailbox_usage.json)
    - Health-aware throttling (reads mailbox_health.json written by feedback_tracker)
    - Pick-next function that replaces blind round-robin in scale/adaptive modes

Persistent state format (MAILBOX_USAGE_FILE):
    {
        "date": "2026-04-19",
        "first_seen": {                  # when each mailbox first started sending
            "ragheed_muhide": "2026-03-01",
            ...
        },
        "daily_used": { "ragheed_muhide": 42, ... },
        "hourly_used": {
            "ragheed_muhide": { "2026-04-19T14": 8, ... },
            ...
        }
    }

The file rolls over to a fresh day automatically when loaded on a new date.
Hourly buckets older than 24h are pruned on load.

Health file format (MAILBOX_HEALTH_FILE) — written by feedback_tracker:
    {
        "ragheed_muhide": {
            "window_days": 7,
            "sends": 412,
            "bounces": 6,
            "replies": 31,
            "bounce_rate": 0.0146,
            "reply_rate": 0.0752,
            "last_updated": "2026-04-19T06:02:11Z"
        },
        ...
    }

Public API:
    get_capacity(mailbox_label) -> dict
    try_reserve(mailbox_label, count=1) -> bool
    pick_mailbox_with_capacity(needed=1) -> dict | None
    record_send(mailbox_label, count=1) -> None
    reset_daily() -> None                 # manual, for tests
    all_mailbox_status() -> list[dict]
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Any, Dict, List, Optional

from apollo_prospecting_config import (
    MAILBOXES,
    MAILBOX_CAPACITY_DEFAULT,
    MAILBOX_CAPACITY_OVERRIDES,
    MAILBOX_HEALTH_BOUNCE_PAUSE,
    MAILBOX_HEALTH_BOUNCE_THROTTLE,
    MAILBOX_HEALTH_BOUNCE_WARN,
    MAILBOX_HEALTH_MIN_SAMPLE,
    MAILBOX_HEALTH_REPLY_STRONG,
    MAILBOX_HEALTH_WINDOW_DAYS,
    MAILBOX_HEALTH_FILE,
    MAILBOX_USAGE_FILE,
)

log = logging.getLogger(__name__)

# Lock for cross-call safety within a single process. This is NOT a
# multi-process lock — scale-execute assumes a single pipeline runner.
_IO_LOCK = Lock()


# ─── Time helpers ────────────────────────────────────────────────────────────


def _today_str(now: Optional[datetime] = None) -> str:
    now = now or datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%d")


def _hour_bucket(now: Optional[datetime] = None) -> str:
    now = now or datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%dT%H")


# ─── Capacity resolution ─────────────────────────────────────────────────────


def _mailbox_labels() -> List[str]:
    return [m["label"] for m in MAILBOXES]


def _capacity_config(mailbox_label: str) -> Dict[str, int]:
    merged = dict(MAILBOX_CAPACITY_DEFAULT)
    merged.update(MAILBOX_CAPACITY_OVERRIDES.get(mailbox_label, {}))
    return merged


def _warmup_cap(mailbox_label: str, first_seen_iso: Optional[str]) -> int:
    """Return today's effective max_per_day considering warm-up ramp.

    If first_seen is None (brand new), use warmup_day1.
    If it's been N days since first_seen, cap = warmup_day1 + N * warmup_step
    (clipped to max_per_day).
    """
    cfg = _capacity_config(mailbox_label)
    max_per_day = cfg["max_per_day"]
    warmup_day1 = cfg.get("warmup_day1", max_per_day)
    warmup_step = cfg.get("warmup_step", 0)
    warmup_days = cfg.get("warmup_days", 0)

    if not first_seen_iso or warmup_days <= 0:
        return max_per_day  # assume fully warm

    try:
        first = datetime.strptime(first_seen_iso, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return max_per_day

    days_elapsed = (datetime.now(timezone.utc) - first).days
    if days_elapsed >= warmup_days:
        return max_per_day

    ramped = warmup_day1 + days_elapsed * warmup_step
    return min(max_per_day, ramped)


# ─── Health adjustment ───────────────────────────────────────────────────────


def _load_health() -> Dict[str, Dict[str, Any]]:
    if not os.path.exists(MAILBOX_HEALTH_FILE):
        return {}
    try:
        with open(MAILBOX_HEALTH_FILE, encoding="utf-8") as f:
            return json.load(f) or {}
    except (json.JSONDecodeError, OSError) as e:
        log.warning("Could not read mailbox health file %s: %s", MAILBOX_HEALTH_FILE, e)
        return {}


def _health_multiplier(mailbox_label: str, health: Dict[str, Dict[str, Any]]) -> float:
    """Return a multiplier in (0.0, 1.2] based on bounce/reply performance.

    - bounce_rate >= PAUSE   → 0.0   (paused)
    - bounce_rate >= THROTTLE→ 0.5   (capped at half)
    - reply_rate >= STRONG   → 1.2   (allow 20% boost)
    - default                → 1.0
    """
    h = health.get(mailbox_label) or {}
    sends = int(h.get("sends", 0) or 0)
    if sends < MAILBOX_HEALTH_MIN_SAMPLE:
        return 1.0  # not enough data to judge

    bounce_rate = float(h.get("bounce_rate", 0.0) or 0.0)
    reply_rate = float(h.get("reply_rate", 0.0) or 0.0)

    if bounce_rate >= MAILBOX_HEALTH_BOUNCE_PAUSE:
        return 0.0
    if bounce_rate >= MAILBOX_HEALTH_BOUNCE_THROTTLE:
        return 0.5
    if reply_rate >= MAILBOX_HEALTH_REPLY_STRONG:
        return 1.2
    if bounce_rate >= MAILBOX_HEALTH_BOUNCE_WARN:
        log.info(
            "[Mailbox Health] %s bounce_rate=%.2f%% (warn threshold) — capacity unchanged",
            mailbox_label, bounce_rate * 100,
        )
    return 1.0


# ─── Persistent usage state ──────────────────────────────────────────────────


def _empty_state() -> Dict[str, Any]:
    return {
        "date": _today_str(),
        "first_seen": {},
        "daily_used": {label: 0 for label in _mailbox_labels()},
        "hourly_used": {label: {} for label in _mailbox_labels()},
    }


def _load_state() -> Dict[str, Any]:
    if not os.path.exists(MAILBOX_USAGE_FILE):
        state = _empty_state()
        _save_state(state)
        return state
    try:
        with open(MAILBOX_USAGE_FILE, encoding="utf-8") as f:
            state = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        log.warning("Could not read mailbox usage file (%s) — starting fresh: %s", MAILBOX_USAGE_FILE, e)
        state = _empty_state()

    today = _today_str()
    if state.get("date") != today:
        # Roll over — preserve first_seen, reset counters.
        state = {
            "date": today,
            "first_seen": state.get("first_seen", {}),
            "daily_used": {label: 0 for label in _mailbox_labels()},
            "hourly_used": {label: {} for label in _mailbox_labels()},
        }
        _save_state(state)
        return state

    # Ensure all known mailboxes are represented.
    for label in _mailbox_labels():
        state.setdefault("daily_used", {}).setdefault(label, 0)
        state.setdefault("hourly_used", {}).setdefault(label, {})

    # Prune hourly buckets older than 24h (defensive — usually date rollover handles it).
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).strftime("%Y-%m-%dT%H")
    for label, buckets in list(state["hourly_used"].items()):
        state["hourly_used"][label] = {
            h: n for h, n in buckets.items() if h >= cutoff
        }

    return state


def _save_state(state: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(MAILBOX_USAGE_FILE) or ".", exist_ok=True)
    tmp = MAILBOX_USAGE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, sort_keys=True)
    os.replace(tmp, MAILBOX_USAGE_FILE)


# ─── Public API ──────────────────────────────────────────────────────────────


def get_capacity(mailbox_label: str) -> Dict[str, Any]:
    """Return today's effective capacity for one mailbox.

    Output:
        {
            "mailbox":         "ragheed_muhide",
            "max_per_day":     150,          # raw config
            "max_per_hour":    25,
            "effective_daily": 120,          # after warmup + health
            "used_today":      42,
            "available_today": 78,
            "used_this_hour":  5,
            "available_hour":  20,
            "health_mult":     1.0,
            "warmup_cap":      150,
            "paused":          False,
        }
    """
    with _IO_LOCK:
        state = _load_state()
        health = _load_health()

    cfg = _capacity_config(mailbox_label)
    first_seen = state.get("first_seen", {}).get(mailbox_label)
    wu_cap = _warmup_cap(mailbox_label, first_seen)
    mult = _health_multiplier(mailbox_label, health)
    effective_daily = max(0, int(wu_cap * mult))

    used_today = int(state["daily_used"].get(mailbox_label, 0) or 0)
    hour = _hour_bucket()
    used_hour = int(state["hourly_used"].get(mailbox_label, {}).get(hour, 0) or 0)

    return {
        "mailbox":         mailbox_label,
        "max_per_day":     cfg["max_per_day"],
        "max_per_hour":    cfg["max_per_hour"],
        "effective_daily": effective_daily,
        "used_today":      used_today,
        "available_today": max(0, effective_daily - used_today),
        "used_this_hour":  used_hour,
        "available_hour":  max(0, cfg["max_per_hour"] - used_hour),
        "health_mult":     mult,
        "warmup_cap":      wu_cap,
        "paused":          mult == 0.0,
    }


def all_mailbox_status() -> List[Dict[str, Any]]:
    """Return capacity status for every configured mailbox, sorted by availability."""
    statuses = [get_capacity(m["label"]) for m in MAILBOXES]
    statuses.sort(key=lambda s: s["available_today"], reverse=True)
    return statuses


def try_reserve(mailbox_label: str, count: int = 1) -> bool:
    """Atomically attempt to reserve `count` sends for this mailbox.

    Returns True if reserved, False if exceeds daily or hourly cap.
    On True: daily_used + hourly_used persisted.

    Note: first_seen is NOT auto-populated on first reserve. A mailbox with
    no first_seen entry is treated as fully warm (existing long-running mailbox).
    To mark a mailbox as newly provisioned and subject to warm-up ramp, call
    mark_mailbox_new(label, date) explicitly.
    """
    if count <= 0:
        return True

    with _IO_LOCK:
        state = _load_state()
        health = _load_health()

        first_seen = state.get("first_seen", {}).get(mailbox_label)
        cfg = _capacity_config(mailbox_label)
        wu_cap = _warmup_cap(mailbox_label, first_seen)
        mult = _health_multiplier(mailbox_label, health)
        effective_daily = max(0, int(wu_cap * mult))

        used_today = int(state["daily_used"].get(mailbox_label, 0) or 0)
        hour = _hour_bucket()
        used_hour = int(state["hourly_used"].get(mailbox_label, {}).get(hour, 0) or 0)

        if used_today + count > effective_daily:
            log.debug(
                "[Mailbox Capacity] %s DENIED — used_today=%d + %d > effective_daily=%d",
                mailbox_label, used_today, count, effective_daily,
            )
            return False
        if used_hour + count > cfg["max_per_hour"]:
            log.debug(
                "[Mailbox Capacity] %s DENIED — used_this_hour=%d + %d > max_per_hour=%d",
                mailbox_label, used_hour, count, cfg["max_per_hour"],
            )
            return False

        state["daily_used"][mailbox_label] = used_today + count
        state["hourly_used"].setdefault(mailbox_label, {})[hour] = used_hour + count
        _save_state(state)
        return True


def record_send(mailbox_label: str, count: int = 1) -> None:
    """Post-hoc recording when a send happens outside the reservation flow.

    Increments counters without capacity checks. Use sparingly — prefer
    try_reserve() for scheduled sends.
    """
    if count <= 0:
        return
    with _IO_LOCK:
        state = _load_state()
        state.setdefault("first_seen", {}).setdefault(mailbox_label, _today_str())
        state["daily_used"][mailbox_label] = int(state["daily_used"].get(mailbox_label, 0) or 0) + count
        hour = _hour_bucket()
        bucket = state["hourly_used"].setdefault(mailbox_label, {})
        bucket[hour] = int(bucket.get(hour, 0) or 0) + count
        _save_state(state)


def pick_mailbox_with_capacity(needed: int = 1) -> Optional[Dict[str, Any]]:
    """Select the mailbox with the most available capacity for `needed` sends.

    Returns the full mailbox dict from MAILBOXES (label + email + apollo_id_env)
    augmented with "_capacity" info, or None if no mailbox can accommodate it.

    Does NOT reserve — caller should then call try_reserve() to commit.
    """
    candidates = []
    for mb in MAILBOXES:
        cap = get_capacity(mb["label"])
        if cap["paused"]:
            continue
        if cap["available_today"] < needed:
            continue
        if cap["available_hour"] < needed:
            continue
        candidates.append((cap["available_today"], mb, cap))

    if not candidates:
        return None

    # Prefer the mailbox with most available_today (fairest distribution).
    candidates.sort(key=lambda t: t[0], reverse=True)
    _, mb, cap = candidates[0]
    enriched = dict(mb)
    enriched["_capacity"] = cap
    return enriched


def reset_daily() -> None:
    """Reset today's counters (test/dev helper)."""
    with _IO_LOCK:
        state = _load_state()
        for label in _mailbox_labels():
            state["daily_used"][label] = 0
            state["hourly_used"][label] = {}
        state["date"] = _today_str()
        _save_state(state)


def mark_mailbox_new(mailbox_label: str, first_seen_date: Optional[str] = None) -> None:
    """Declare a mailbox as newly provisioned — subjects it to warm-up ramp.

    Use this when adding a brand-new sender. Without this declaration, mailboxes
    are assumed fully warm (the safe default for existing long-running senders).

    Args:
        mailbox_label: must match a label in MAILBOXES.
        first_seen_date: 'YYYY-MM-DD'. Defaults to today.
    """
    if mailbox_label not in _mailbox_labels():
        raise ValueError(f"Unknown mailbox label: {mailbox_label}")
    date_str = first_seen_date or _today_str()
    with _IO_LOCK:
        state = _load_state()
        state.setdefault("first_seen", {})[mailbox_label] = date_str
        _save_state(state)
    log.info("[Mailbox Capacity] Marked %s as newly provisioned (first_seen=%s)", mailbox_label, date_str)


def clear_mailbox_warmup(mailbox_label: str) -> None:
    """Remove warm-up tracking for a mailbox — treats it as fully warm again."""
    with _IO_LOCK:
        state = _load_state()
        state.get("first_seen", {}).pop(mailbox_label, None)
        _save_state(state)


# ─── CLI self-test ───────────────────────────────────────────────────────────


def _self_test():
    print("=== Mailbox Capacity Self-Test ===")
    print(f"Configured mailboxes: {_mailbox_labels()}")
    print(f"Default cap: {MAILBOX_CAPACITY_DEFAULT}")
    print(f"Health window: {MAILBOX_HEALTH_WINDOW_DAYS}d, min sample: {MAILBOX_HEALTH_MIN_SAMPLE}")

    print("\n--- Initial status ---")
    for s in all_mailbox_status():
        print(f"  {s['mailbox']:25} eff_daily={s['effective_daily']} avail={s['available_today']} "
              f"hour_avail={s['available_hour']} paused={s['paused']}")

    print("\n--- Try reserving 10 sends from best mailbox ---")
    pick = pick_mailbox_with_capacity(needed=10)
    if not pick:
        print("  No mailbox with capacity.")
    else:
        print(f"  Picked: {pick['label']} ({pick['_capacity']['available_today']} avail)")
        ok = try_reserve(pick["label"], 10)
        print(f"  Reserved: {ok}")
        after = get_capacity(pick["label"])
        print(f"  After: used_today={after['used_today']} used_hour={after['used_this_hour']}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    _self_test()
