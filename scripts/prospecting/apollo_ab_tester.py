#!/usr/bin/env python3
"""
Apollo A/B Test Orchestrator (v2.0)

Sits between the prospecting engine and Apollo sequence enrollment. Decides,
for each contact about to be enrolled, which sequence variant (A or B) to
route them into, based on:

    1. Per-segment A/B enablement (global default + override).
    2. Whether a winner has already been declared in the feedback tracker.
       If yes → 100% traffic to the winner (no more splitting).
    3. A deterministic, persistent assignment per contact — the same
       contact always ends up in the same variant across retries.
    4. Approximate running 50/50 balance per segment, biased by actual
       per-variant send counts to self-correct any drift.

The A/B WINNER DECISION (who beat whom) lives in apollo_feedback_tracker —
this module is ONLY responsible for the traffic-splitting side.

Public API:
    assign_variant(segment, contact_id)              -> "A" | "B" | None
    get_variant_sequence_name(industry, role, contact_id) -> str
    segment_ab_status(segment)                       -> dict
    record_assignment(segment, contact_id, variant)  -> None
    reset_segment(segment)                           -> None   (clears assignments for tests)
    should_split_traffic(segment)                    -> bool

Persistence:
    _cache/ab_assignments.json — {segment: {contact_id: "A"|"B"}}
    (append-only semantics: we never rewrite a contact's variant once set.)
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from threading import Lock
from typing import Any, Dict, Optional

from apollo_prospecting_config import (
    AB_MIN_REPLY_SAMPLE,
    AB_MIN_SAMPLE_PER_VARIANT,
    AB_TEST_ENABLED_BY_DEFAULT,
    AB_TRAFFIC_SPLIT,
    AB_VARIANT_A,
    AB_VARIANT_B,
    AB_WINNER_LIFT_THRESHOLD,
    CACHE_DIR,
    sequence_name,
    sequence_name_variant,
)

# feedback_tracker gives us the declared winners + live per-variant counters
from apollo_feedback_tracker import get_ab_results, get_sequence_stats

# ─── Logging ─────────────────────────────────────────────────────────────────

_LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "apollo_ab_tester.log")
logger = logging.getLogger("ab_tester")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    fh = logging.FileHandler(_LOG_FILE)
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
    logger.addHandler(fh)

# ─── Persistence ─────────────────────────────────────────────────────────────

AB_ASSIGNMENTS_FILE = os.path.join(CACHE_DIR, "ab_assignments.json")
AB_OVERRIDES_FILE   = os.path.join(CACHE_DIR, "ab_overrides.json")  # per-segment on/off

_file_lock = Lock()


def _read_json(path: str, default: Any) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _write_json_atomic(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    os.replace(tmp, path)


def _load_assignments() -> Dict[str, Dict[str, str]]:
    return _read_json(AB_ASSIGNMENTS_FILE, {})


def _save_assignments(data: Dict[str, Dict[str, str]]) -> None:
    _write_json_atomic(AB_ASSIGNMENTS_FILE, data)


def _load_overrides() -> Dict[str, bool]:
    return _read_json(AB_OVERRIDES_FILE, {})


# ─── Public API ──────────────────────────────────────────────────────────────


def is_ab_enabled(segment: str) -> bool:
    """True if A/B testing is enabled for this segment (global default unless overridden)."""
    overrides = _load_overrides()
    if segment in overrides:
        return bool(overrides[segment])
    return bool(AB_TEST_ENABLED_BY_DEFAULT)


def set_ab_override(segment: str, enabled: bool) -> None:
    """Explicitly enable or disable A/B for a specific segment."""
    with _file_lock:
        overrides = _load_overrides()
        overrides[segment] = bool(enabled)
        _write_json_atomic(AB_OVERRIDES_FILE, overrides)


def segment_ab_status(segment: str) -> Dict[str, Any]:
    """Full status snapshot for a segment.

    Returns:
        {
            "segment":                "...",
            "ab_enabled":             bool,
            "winner":                 "A"|"B"|None,
            "winner_locked":          bool,      # traffic no longer splits
            "lift":                   float,
            "a_sends": int, "b_sends": int,
            "a_reply_rate": float, "b_reply_rate": float,
            "total_assignments":      int,
            "assigned_a":             int, "assigned_b": int,
        }
    """
    enabled = is_ab_enabled(segment)
    ab_results = get_ab_results()
    # ab_results is keyed by SEQUENCE name, not segment. Look up by prefix.
    # Segment "KSA_Construction_CEO" maps to sequence "SEQ_KSA_Construction_CEO_3E_5D".
    matching = {seq: data for seq, data in ab_results.items() if seq.startswith("SEQ_") and seq.find(segment.split("KSA_", 1)[-1]) >= 0}
    # Take the first match (there should be exactly one sequence per segment).
    sequence_result = next(iter(matching.values()), {})

    assignments = _load_assignments().get(segment, {})
    n_a = sum(1 for v in assignments.values() if v == AB_VARIANT_A)
    n_b = sum(1 for v in assignments.values() if v == AB_VARIANT_B)

    winner = sequence_result.get("winner")
    status = sequence_result.get("status", "no_ab_data")

    # Fallback: compute live a/b stats from the sequence stats ourselves,
    # since `ab_results` only populates once the decision gate is met.
    # `get_sequence_stats(seq)` returns variant-level counters when available.
    a_stats = {}
    b_stats = {}
    for seq in matching.keys():
        full = get_sequence_stats(sequence=seq)
        variants = (full or {}).get("variants", {})
        a_stats = variants.get(AB_VARIANT_A, {})
        b_stats = variants.get(AB_VARIANT_B, {})
        break

    return {
        "segment":           segment,
        "ab_enabled":        enabled,
        "status":            status,
        "winner":            winner,
        "winner_locked":     bool(winner) and status == "winner",
        "lift":              sequence_result.get("lift", 0.0),
        "a_sends":           a_stats.get("sends", 0),
        "b_sends":           b_stats.get("sends", 0),
        "a_replies":         a_stats.get("replies", 0),
        "b_replies":         b_stats.get("replies", 0),
        "a_reply_rate":      a_stats.get("reply_rate", 0.0),
        "b_reply_rate":      b_stats.get("reply_rate", 0.0),
        "total_assignments": len(assignments),
        "assigned_a":        n_a,
        "assigned_b":        n_b,
    }


def should_split_traffic(segment: str) -> bool:
    """Split traffic only while A/B is enabled AND no winner locked yet."""
    status = segment_ab_status(segment)
    return status["ab_enabled"] and not status["winner_locked"]


def _stable_hash(contact_id: str, segment: str) -> float:
    """Deterministic hash → float in [0.0, 1.0). Same contact always gets same value."""
    s = f"{segment}||{contact_id}"
    digest = hashlib.sha256(s.encode("utf-8")).digest()
    # Take first 8 bytes, normalize to [0,1)
    n = int.from_bytes(digest[:8], "big")
    return (n % 10_000_000) / 10_000_000.0


def _pick_with_balance(segment: str, contact_id: str) -> str:
    """Pick A or B with mild rebalancing.

    Primary assignment is by stable hash vs AB_TRAFFIC_SPLIT. If actual
    assignments have drifted significantly (one variant > 1.4x the other
    AND the contact's hash lands in the boundary zone), nudge the contact
    into the smaller bucket to self-correct.
    """
    assignments = _load_assignments().get(segment, {})
    n_a = sum(1 for v in assignments.values() if v == AB_VARIANT_A)
    n_b = sum(1 for v in assignments.values() if v == AB_VARIANT_B)
    h = _stable_hash(contact_id, segment)

    raw_pick = AB_VARIANT_A if h < AB_TRAFFIC_SPLIT else AB_VARIANT_B

    # Rebalance guard: only kicks in once we have a sample to compare.
    if n_a + n_b >= 20:
        ratio = (n_a / n_b) if n_b > 0 else float("inf")
        # Allow up to 40% imbalance before correcting.
        if ratio > 1.4 and raw_pick == AB_VARIANT_A:
            return AB_VARIANT_B
        if ratio < (1 / 1.4) and raw_pick == AB_VARIANT_B:
            return AB_VARIANT_A

    return raw_pick


def assign_variant(segment: str, contact_id: str) -> Optional[str]:
    """Return the variant (A or B) this contact should be enrolled in.

    Returns None if A/B testing is disabled for this segment — caller should
    then use the base (non-variant) sequence.

    Idempotent: the same (segment, contact_id) always returns the same variant,
    even across restarts.
    """
    if not contact_id:
        return None

    status = segment_ab_status(segment)

    # Winner locked → everyone routes to the winner.
    if status["winner_locked"] and status["winner"] in (AB_VARIANT_A, AB_VARIANT_B):
        winner = status["winner"]
        record_assignment(segment, contact_id, winner)
        return winner

    if not status["ab_enabled"]:
        return None

    # Check existing assignment (idempotency).
    assignments = _load_assignments()
    seg_map = assignments.get(segment, {})
    if contact_id in seg_map:
        return seg_map[contact_id]

    pick = _pick_with_balance(segment, contact_id)
    record_assignment(segment, contact_id, pick)
    return pick


def record_assignment(segment: str, contact_id: str, variant: str) -> None:
    """Persist the variant assignment. Idempotent — never overwrites."""
    if variant not in (AB_VARIANT_A, AB_VARIANT_B):
        logger.warning(f"[AB] Refusing to record invalid variant '{variant}' for {contact_id}")
        return
    with _file_lock:
        assignments = _load_assignments()
        seg_map = assignments.setdefault(segment, {})
        if contact_id in seg_map and seg_map[contact_id] != variant:
            logger.info(
                f"[AB] {segment}/{contact_id}: already assigned '{seg_map[contact_id]}', "
                f"ignoring new '{variant}'"
            )
            return
        seg_map[contact_id] = variant
        _save_assignments(assignments)


def get_variant_sequence_name(industry: str, role: str, contact_id: str) -> Dict[str, Any]:
    """Produce the sequence name to enroll `contact_id` into for (industry, role).

    Returns:
        {
            "sequence_name": str,          # full Apollo sequence name
            "variant":       "A"|"B"|None, # None = no variant (A/B disabled)
            "segment":       str,
        }
    """
    # Segment key format comes from config — replicate it here to avoid circular import.
    # `industry` is lowercase slug (construction, healthcare, …) and `role` is PascalCase.
    # apollo_prospecting_config.segment_key() is the source of truth.
    from apollo_prospecting_config import segment_key
    seg = segment_key(industry, role)
    variant = assign_variant(seg, contact_id)
    if variant is None:
        name = sequence_name(industry, role)
    else:
        name = sequence_name_variant(industry, role, variant)
    return {"sequence_name": name, "variant": variant, "segment": seg}


def reset_segment(segment: str) -> None:
    """Clear all variant assignments for a segment. USE IN TESTS ONLY."""
    with _file_lock:
        assignments = _load_assignments()
        assignments.pop(segment, None)
        _save_assignments(assignments)


def readable_summary(segments: Optional[list] = None) -> str:
    """One-line per-segment status, suitable for terminal output."""
    from apollo_prospecting_config import all_segments
    if segments is None:
        segments = [s["segment"] for s in all_segments()]

    lines = []
    lines.append(
        f"{'segment':<38} {'enabled':>8} {'A sends':>8} {'B sends':>8} "
        f"{'A reply':>8} {'B reply':>8} {'winner':>8} {'status':>20}"
    )
    for seg in segments:
        s = segment_ab_status(seg)
        lines.append(
            f"{seg:<38} {str(s['ab_enabled']):>8} {s['a_sends']:>8} {s['b_sends']:>8} "
            f"{s['a_reply_rate']:>7.2%} {s['b_reply_rate']:>7.2%} "
            f"{str(s['winner'] or '—'):>8} {s['status']:>20}"
        )
    return "\n".join(lines)


# ─── CLI self-test ───────────────────────────────────────────────────────────


def _self_test():
    print("=== Apollo A/B Tester — Self-Test ===\n")

    test_segment = "KSA_Test_Segment_AB_SELFTEST"
    reset_segment(test_segment)

    # 1) Idempotent assignment
    v1 = assign_variant(test_segment, "apollo_contact_123")
    v2 = assign_variant(test_segment, "apollo_contact_123")
    assert v1 == v2, f"Idempotency broken: {v1} != {v2}"
    print(f"[PASS] idempotent: contact_123 → {v1} (called twice, same answer)")

    # 2) Deterministic across new processes (stable hash — simulate by resetting)
    assignments = _load_assignments()
    stored = assignments.get(test_segment, {}).get("apollo_contact_123")
    print(f"[INFO] persisted variant: {stored}")

    # 3) Rough 50/50 balance across a synthetic cohort
    reset_segment(test_segment)
    counts = {AB_VARIANT_A: 0, AB_VARIANT_B: 0}
    n_samples = 400
    for i in range(n_samples):
        v = assign_variant(test_segment, f"contact_{i:05d}")
        counts[v] = counts.get(v, 0) + 1
    a_pct = counts[AB_VARIANT_A] / n_samples
    b_pct = counts[AB_VARIANT_B] / n_samples
    print(f"[INFO] balance after {n_samples}: A={counts[AB_VARIANT_A]} ({a_pct:.1%}) B={counts[AB_VARIANT_B]} ({b_pct:.1%})")
    assert 0.40 <= a_pct <= 0.60, f"Balance drift: A={a_pct:.1%}"
    print(f"[PASS] traffic split within 40-60%")

    # 4) Variant sequence name resolution
    info = get_variant_sequence_name("construction", "CEO", "contact_abc")
    print(f"[INFO] seq resolution for construction/CEO/contact_abc: {info}")
    assert info["sequence_name"].endswith(f"_{info['variant']}") if info["variant"] else True
    print(f"[PASS] sequence name includes variant suffix when A/B active")

    # 5) Segment-level override
    set_ab_override(test_segment, False)
    v_off = assign_variant(test_segment, "contact_disabled_check")
    assert v_off is None, f"Expected None when A/B disabled, got {v_off}"
    print(f"[PASS] override=False → variant=None")
    set_ab_override(test_segment, True)

    # 6) Status snapshot
    snap = segment_ab_status(test_segment)
    print(f"[INFO] status snapshot: assigned_a={snap['assigned_a']} assigned_b={snap['assigned_b']}")

    # Cleanup
    reset_segment(test_segment)
    # Remove test override
    overrides = _load_overrides()
    overrides.pop(test_segment, None)
    _write_json_atomic(AB_OVERRIDES_FILE, overrides)

    print("\nAll A/B tester checks passed.")
    return True


if __name__ == "__main__":
    import sys
    ok = _self_test()
    sys.exit(0 if ok else 1)
