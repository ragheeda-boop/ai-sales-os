#!/usr/bin/env python3
"""
Apollo Net-New Prospecting — Volume Planner (v2.0)

Models the relationship between new-prospect intake and steady-state email
sends, and enforces per-segment quotas based on performance in adaptive mode.

Core identity:
    At steady state, a 3-step sequence with 5-day cadence produces
    sends_per_day = enrollments_per_day × SEQUENCE_EMAIL_STEPS
    So for a daily send target T:
        enrollments_per_day = T / SEQUENCE_EMAIL_STEPS

During ramp-up (first ~10 days):
    Day 1:  N new enrollments → N step1 sends.
    Day 6:  N new + N step2 (from day 1 cohort) → 2N sends.
    Day 11: N new + N step2 (-5d) + N step3 (-10d) → 3N sends (steady state).

Public API:
    plan_volume(target_sends_per_day, mode=...) -> dict
    plan_segment_quotas(mode, daily_enrollments) -> {segment: int}
    adaptive_reallocate(base_quotas, segment_performance) -> {segment: int}

All functions are pure — no Apollo I/O, no disk writes (except when the caller
passes a file path explicitly). Side effects live in feedback_tracker.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from apollo_prospecting_config import (
    ADAPTIVE_BOTTOM_SEGMENT_CUT,
    ADAPTIVE_MAX_CHANGE_PER_RUN,
    ADAPTIVE_MIN_ENROLLMENTS_FOR_JUDGMENT,
    ADAPTIVE_SEGMENT_FLOOR,
    ADAPTIVE_TOP_SEGMENT_BOOST,
    INDUSTRY_DAILY_SHARE,
    INTAKE_PER_MODE,
    MODE_SCALE_EXECUTE,
    MODE_ADAPTIVE_EXECUTE,
    ROLE_CEO,
    ROLE_DAILY_SHARE,
    ROLE_FINANCE,
    ROLE_OPERATIONS,
    ROLE_PROCUREMENT,
    SCALE_RAMP_DAYS_THEORETICAL,
    SCALE_TARGET_SENDS_PER_DAY,
    SCALE_TARGET_SENDS_PER_DAY_CEILING,
    SCALE_TARGET_SENDS_PER_DAY_FLOOR,
    SEQUENCE_EMAIL_STEPS,
    SEQUENCE_STEP_DELAY_DAYS,
    TARGET_INDUSTRIES,
    TARGET_ROLES,
    INDUSTRY_CONSTRUCTION,
    INDUSTRY_HEALTHCARE,
    INDUSTRY_INDUSTRIAL,
    INDUSTRY_LOGISTICS,
    INDUSTRY_FINANCIAL,
    segment_key,
)

logger = logging.getLogger("apollo_volume_planner")
if not logger.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    logger.addHandler(_h)
logger.setLevel(logging.INFO)


# ─── Core volume math ────────────────────────────────────────────────────────


def plan_volume(
    target_sends_per_day: int = SCALE_TARGET_SENDS_PER_DAY,
    mode: Optional[str] = None,
) -> Dict[str, Any]:
    """Return a full volume plan for a given daily send target.

    Output:
        {
            "target_sends_per_day":     400,
            "enrollments_per_day":      134,
            "projected_sends_day_1":    134,   # only step1 fires
            "projected_sends_day_6":    268,   # step1 + step2
            "projected_sends_day_11":   402,   # steady state
            "ramp_days":                10,
            "sequence_steps":           3,
            "step_delay_days":          5,
            "mode":                     "scale-execute",
        }
    """
    target_sends_per_day = max(
        SCALE_TARGET_SENDS_PER_DAY_FLOOR,
        min(target_sends_per_day, SCALE_TARGET_SENDS_PER_DAY_CEILING),
    )
    enrollments = max(1, round(target_sends_per_day / SEQUENCE_EMAIL_STEPS))
    ramp_days = SCALE_RAMP_DAYS_THEORETICAL

    # Simulate the first N days of sends assuming constant enrollment rate.
    # active_cohorts = number of sequence steps that have fired so far
    proj = {}
    for day in (1, 1 + SEQUENCE_STEP_DELAY_DAYS, 1 + 2 * SEQUENCE_STEP_DELAY_DAYS):
        steps_active = min(SEQUENCE_EMAIL_STEPS, 1 + (day - 1) // SEQUENCE_STEP_DELAY_DAYS)
        proj[f"projected_sends_day_{day}"] = enrollments * steps_active

    return {
        "target_sends_per_day":  target_sends_per_day,
        "enrollments_per_day":   enrollments,
        "sequence_steps":        SEQUENCE_EMAIL_STEPS,
        "step_delay_days":       SEQUENCE_STEP_DELAY_DAYS,
        "ramp_days":             ramp_days,
        "steady_state_sends":    enrollments * SEQUENCE_EMAIL_STEPS,
        "mode":                  mode,
        **proj,
    }


def intake_cap_for_mode(mode: str) -> int:
    """Return the mode-specific cap on new prospects per day."""
    return INTAKE_PER_MODE.get(mode, INTAKE_PER_MODE[MODE_SCALE_EXECUTE])


# ─── Segment quota planning ──────────────────────────────────────────────────


def plan_segment_quotas(mode: str, daily_enrollments: Optional[int] = None) -> Dict[str, int]:
    """Plan per-segment quotas for a run, respecting the mode's intake cap.

    Allocation = daily_enrollments × INDUSTRY_DAILY_SHARE × ROLE_DAILY_SHARE.
    Quantized to integers with a floor of 1 so every segment stays alive.
    """
    if daily_enrollments is None:
        daily_enrollments = intake_cap_for_mode(mode)

    out: Dict[str, int] = {}
    for industry in TARGET_INDUSTRIES:
        for role in TARGET_ROLES:
            raw = daily_enrollments * INDUSTRY_DAILY_SHARE[industry] * ROLE_DAILY_SHARE[role]
            out[segment_key(industry, role)] = max(1, int(round(raw)))
    return out


# ─── Adaptive reallocation (v2.0) ────────────────────────────────────────────


def adaptive_reallocate(
    base_quotas: Dict[str, int],
    segment_performance: Dict[str, Dict[str, Any]],
    top_boost: float = ADAPTIVE_TOP_SEGMENT_BOOST,
    bottom_cut: float = ADAPTIVE_BOTTOM_SEGMENT_CUT,
    max_change: float = ADAPTIVE_MAX_CHANGE_PER_RUN,
    min_enrollments: int = ADAPTIVE_MIN_ENROLLMENTS_FOR_JUDGMENT,
) -> Dict[str, Any]:
    """Rebalance per-segment quotas based on rolling performance.

    Inputs:
        base_quotas:         output of plan_segment_quotas(mode)
        segment_performance: { segment_key: {
                                 "enrollments": N,
                                 "performance_score": float 0-100,
                                 ... } }

    Rules:
        - Segments with < min_enrollments (default 30) get base_quota (not judged yet).
        - Among segments with enough data, top 20% get +top_boost (30% more).
        - Bottom 20% get ×(1 - bottom_cut) (half).
        - No segment drops below ADAPTIVE_SEGMENT_FLOOR.
        - No segment changes by more than max_change × its base quota in one run.
        - Total preserves sum(base_quotas) within rounding.

    Output:
        {
            "new_quotas":       { segment: int },
            "changes":          { segment: {"base": N, "new": M, "delta_pct": X} },
            "top_segments":     [seg, ...],
            "bottom_segments":  [seg, ...],
            "unjudged_segments":[seg, ...],
        }
    """
    judged = []
    unjudged = []
    for seg, base in base_quotas.items():
        perf = segment_performance.get(seg) or {}
        if int(perf.get("enrollments", 0)) >= min_enrollments and "performance_score" in perf:
            judged.append((seg, float(perf["performance_score"])))
        else:
            unjudged.append(seg)

    new_quotas: Dict[str, int] = dict(base_quotas)  # start from base
    top_segments: List[str] = []
    bottom_segments: List[str] = []

    if judged:
        judged.sort(key=lambda x: x[1], reverse=True)  # highest score first
        n = len(judged)
        top_n = max(1, n // 5)           # top 20%
        bot_n = max(1, n // 5)           # bottom 20%
        top_segments = [s for s, _ in judged[:top_n]]
        bottom_segments = [s for s, _ in judged[-bot_n:]] if n >= 2 else []

        for seg in top_segments:
            base = base_quotas[seg]
            boosted = int(round(base * (1 + top_boost)))
            # cap change
            max_delta = int(round(base * max_change))
            new_quotas[seg] = min(boosted, base + max_delta)

        for seg in bottom_segments:
            base = base_quotas[seg]
            cut = int(round(base * (1 - bottom_cut)))
            new_quotas[seg] = max(ADAPTIVE_SEGMENT_FLOOR, cut)

    # Normalize total back to sum(base) to avoid silent budget drift.
    target_total = sum(base_quotas.values())
    cur_total = sum(new_quotas.values())
    if cur_total > 0 and cur_total != target_total:
        factor = target_total / cur_total
        for seg in new_quotas:
            new_quotas[seg] = max(ADAPTIVE_SEGMENT_FLOOR, int(round(new_quotas[seg] * factor)))

    changes = {}
    for seg, base in base_quotas.items():
        new = new_quotas[seg]
        delta_pct = ((new - base) / base * 100.0) if base else 0.0
        changes[seg] = {"base": base, "new": new, "delta_pct": round(delta_pct, 1)}

    return {
        "new_quotas":         new_quotas,
        "changes":            changes,
        "top_segments":       top_segments,
        "bottom_segments":    bottom_segments,
        "unjudged_segments":  unjudged,
    }


# ─── Feedback-driven segment performance (Decision Activation Layer) ────────
#
# The Revenue Feedback Loop (scripts/learning/) stamps every composition with a
# `cell` of the form "<industry_bucket>:<role>", aggregates per-cell outcomes
# into data/learning/last_feedback_report.json, and the prospecting engine can
# use those aggregates to tilt segment quotas.
#
# Composer cell taxonomy ≠ prospecting segment taxonomy, so we translate:
#   composer "banking"      → prospecting INDUSTRY_FINANCIAL    ("financial_services")
#   composer "retail"       → (no prospecting equivalent — skipped)
#   composer "construction" → INDUSTRY_CONSTRUCTION
#   composer "healthcare"   → INDUSTRY_HEALTHCARE
#   composer "industrial"   → INDUSTRY_INDUSTRIAL
#   composer "logistics"    → INDUSTRY_LOGISTICS
#
#   composer "cfo"          → ROLE_FINANCE
#   composer "ceo"          → ROLE_CEO
#   composer "coo"          → ROLE_OPERATIONS
#   composer "procurement"  → ROLE_PROCUREMENT
#   composer "legal"/"sales"→ (no prospecting equivalent — skipped)
#
# Unmapped cells don't produce an error — they're tallied under `unmapped`
# in the return meta so the operator can see data arriving from segments
# outside the prospecting universe.

_CELL_INDUSTRY_MAP: Dict[str, str] = {
    "banking":            INDUSTRY_FINANCIAL,
    "financial":          INDUSTRY_FINANCIAL,
    "financial_services": INDUSTRY_FINANCIAL,
    "construction":       INDUSTRY_CONSTRUCTION,
    "healthcare":         INDUSTRY_HEALTHCARE,
    "industrial":         INDUSTRY_INDUSTRIAL,
    "manufacturing":      INDUSTRY_INDUSTRIAL,
    "logistics":          INDUSTRY_LOGISTICS,
    "supply_chain":       INDUSTRY_LOGISTICS,
}

_CELL_ROLE_MAP: Dict[str, str] = {
    "cfo":         ROLE_FINANCE,
    "finance":     ROLE_FINANCE,
    "ceo":         ROLE_CEO,
    "coo":         ROLE_OPERATIONS,
    "operations":  ROLE_OPERATIONS,
    "procurement": ROLE_PROCUREMENT,
    "supply":      ROLE_PROCUREMENT,
}


def _cell_to_segment_key(cell: str) -> Optional[str]:
    """Translate a composer cell ("banking:cfo") to prospecting segment_key.
    Returns None if either half is not in the prospecting universe.
    """
    if not cell or ":" not in cell:
        return None
    left, _, right = cell.partition(":")
    left = (left or "").strip().lower()
    right = (right or "").strip().lower()
    industry = _CELL_INDUSTRY_MAP.get(left)
    role = _CELL_ROLE_MAP.get(right)
    if not industry or not role:
        return None
    return segment_key(industry, role)


def _performance_score_from_bucket(bucket: Dict[str, Any]) -> float:
    """Map feedback-bucket rates into a 0–100 score used by adaptive_reallocate.

    Formula:
        score = clamp( positive_reply_rate * 400
                       + reply_rate          * 50
                       - bounce_rate         * 200,
                       0, 100 )

    Why these coefficients:
      • positive_reply_rate is the strongest signal; a 10% pos rate → 40 pts
      • reply_rate is secondary noise-reducing signal; 10% reply  → 5 pts
      • bounce_rate is heavily penalised; 10% bounce → −20 pts
      • a "healthy" segment (pos=0.15, reply=0.30, bounce=0.03) → 60 + 15 − 6 = 69
      • a "weak" segment (pos=0.01, reply=0.05, bounce=0.20)    → 4 + 2.5 − 40 → 0
    This keeps the top-vs-bottom gap large enough that adaptive_reallocate's
    top-20%/bottom-20% slicing surfaces meaningful differences.
    """
    pos = float(bucket.get("positive_reply_rate") or 0.0)
    rep = float(bucket.get("reply_rate") or 0.0)
    bnc = float(bucket.get("bounce_rate") or 0.0)
    raw = (pos * 400.0) + (rep * 50.0) - (bnc * 200.0)
    return max(0.0, min(100.0, raw))


def load_segment_performance_from_feedback(
    report_path: Optional[str | Path] = None,
    *,
    base_dir: Optional[str | Path] = None,
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """Load per-segment performance from the learning-layer feedback report.

    Returns `(segment_performance, meta)` where:
        segment_performance = { prospecting_segment_key: {
            "enrollments":       int,    # from bucket.sample_size
            "performance_score": float,  # 0–100
            "positive_reply_rate": float,
            "reply_rate":        float,
            "bounce_rate":       float,
            "source_cell":       str,    # original "industry:role" cell
        } }

    The dict is *directly consumable* by `adaptive_reallocate()`.

    Meta:
        {
            "report_path":        <path>,
            "report_exists":      bool,
            "cells_seen":         int,
            "cells_mapped":       int,
            "cells_unmapped":     int,
            "unmapped_examples":  [str, ...]    # up to 10 for observability
        }

    Safe-by-default: when the report file is missing or malformed, returns
    ({}, meta) without raising. Callers should treat empty `segment_performance`
    as "no adaptive signal yet — hold base quotas".
    """
    # Resolve the report path
    path: Path
    if report_path is not None:
        path = Path(report_path)
    elif base_dir is not None:
        path = Path(base_dir) / "data" / "learning" / "last_feedback_report.json"
    else:
        # Default: walk up from this file to project root and use canonical path
        here = Path(__file__).resolve()
        root = here
        for _ in range(6):
            if (root / "CLAUDE.md").exists() and (root / "data").exists():
                break
            root = root.parent
        path = root / "data" / "learning" / "last_feedback_report.json"

    meta: Dict[str, Any] = {
        "report_path":       str(path),
        "report_exists":     False,
        "cells_seen":        0,
        "cells_mapped":      0,
        "cells_unmapped":    0,
        "unmapped_examples": [],
    }

    if not path.exists():
        logger.info(f"[VolumePlanner] Feedback report not found at {path} — base quotas will hold.")
        return {}, meta

    meta["report_exists"] = True

    try:
        with open(path, "r", encoding="utf-8") as fh:
            report = json.load(fh)
    except (json.JSONDecodeError, OSError) as e:
        logger.warning(f"[VolumePlanner] Could not parse feedback report {path}: {e}")
        return {}, meta

    by_cell = report.get("by_cell") or {}
    meta["cells_seen"] = len(by_cell)

    out: Dict[str, Dict[str, Any]] = {}
    for cell, bucket in by_cell.items():
        if not isinstance(bucket, dict):
            continue
        seg = _cell_to_segment_key(cell)
        if seg is None:
            meta["cells_unmapped"] += 1
            if len(meta["unmapped_examples"]) < 10:
                meta["unmapped_examples"].append(cell)
            continue
        meta["cells_mapped"] += 1
        score = _performance_score_from_bucket(bucket)
        out[seg] = {
            "enrollments":         int(bucket.get("sample_size") or 0),
            "performance_score":   round(score, 2),
            "positive_reply_rate": round(float(bucket.get("positive_reply_rate") or 0.0), 4),
            "reply_rate":          round(float(bucket.get("reply_rate") or 0.0), 4),
            "bounce_rate":         round(float(bucket.get("bounce_rate") or 0.0), 4),
            "source_cell":         cell,
        }

    logger.info(
        f"[VolumePlanner] Feedback-driven performance loaded: "
        f"{meta['cells_mapped']} mapped / {meta['cells_seen']} seen "
        f"({meta['cells_unmapped']} unmapped)"
    )
    return out, meta


# ─── CLI self-test ───────────────────────────────────────────────────────────


def _self_test():
    import json
    import tempfile

    failures = 0

    def _chk(cond: bool, msg: str) -> None:
        nonlocal failures
        if cond:
            print(f"  ok   — {msg}")
        else:
            failures += 1
            print(f"  FAIL — {msg}")

    print("=== Volume plan @ 400 sends/day ===")
    print(json.dumps(plan_volume(400, mode="scale-execute"), indent=2))

    print("\n=== Segment quotas (scale-execute) ===")
    q = plan_segment_quotas("scale-execute")
    print(json.dumps(q, indent=2))
    print(f"Total enrollments/day: {sum(q.values())}")

    print("\n=== Adaptive reallocation demo (synthetic perf) ===")
    fake_perf = {k: {"enrollments": 50, "performance_score": float((i * 7) % 100)}
                 for i, k in enumerate(q.keys())}
    out = adaptive_reallocate(q, fake_perf)
    print(json.dumps({
        "top": out["top_segments"],
        "bottom": out["bottom_segments"],
        "new_total": sum(out["new_quotas"].values()),
    }, indent=2))

    print("\n=== Feedback loader: cell → segment translation ===")
    _chk(_cell_to_segment_key("banking:cfo") == segment_key(INDUSTRY_FINANCIAL, ROLE_FINANCE),
         "banking:cfo → financial_services + Finance")
    _chk(_cell_to_segment_key("construction:ceo") == segment_key(INDUSTRY_CONSTRUCTION, ROLE_CEO),
         "construction:ceo → Construction + CEO")
    _chk(_cell_to_segment_key("industrial:coo") == segment_key(INDUSTRY_INDUSTRIAL, ROLE_OPERATIONS),
         "industrial:coo → Industrial + Operations")
    _chk(_cell_to_segment_key("retail:cfo") is None,
         "retail:cfo → unmapped (None)")
    _chk(_cell_to_segment_key("banking:legal") is None,
         "banking:legal → unmapped (legal not in prospecting roles)")
    _chk(_cell_to_segment_key("unknown_industry:cfo") is None,
         "unknown:cfo → None")
    _chk(_cell_to_segment_key("") is None, "empty cell → None")
    _chk(_cell_to_segment_key("no_colon_here") is None, "malformed cell → None")

    print("\n=== Feedback loader: performance_score_from_bucket ===")
    strong = _performance_score_from_bucket({
        "positive_reply_rate": 0.15, "reply_rate": 0.30, "bounce_rate": 0.03,
    })
    weak = _performance_score_from_bucket({
        "positive_reply_rate": 0.01, "reply_rate": 0.05, "bounce_rate": 0.20,
    })
    _chk(50 < strong <= 100, f"strong segment score > 50 (got {strong})")
    _chk(weak == 0.0, f"weak segment score = 0 (got {weak})")
    _chk(strong > weak, f"strong > weak (strong={strong} weak={weak})")

    print("\n=== Feedback loader: missing file → ({}, meta.report_exists=False) ===")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "data" / "learning").mkdir(parents=True, exist_ok=True)
        # No report file exists
        perf, meta = load_segment_performance_from_feedback(base_dir=root)
        _chk(perf == {}, "empty performance map when no file")
        _chk(meta["report_exists"] is False, "meta flags report_exists=False")
        _chk(meta["cells_seen"] == 0, "cells_seen=0")

    print("\n=== Feedback loader: synthetic report produces segment map ===")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "data" / "learning").mkdir(parents=True, exist_ok=True)
        report_path = root / "data" / "learning" / "last_feedback_report.json"
        report_path.write_text(json.dumps({
            "schema_version": "1.0",
            "by_cell": {
                "financial_services:cfo": {"sample_size": 80, "reply_rate": 0.30,
                                           "positive_reply_rate": 0.18, "bounce_rate": 0.03},
                "construction:ceo":       {"sample_size": 60, "reply_rate": 0.08,
                                           "positive_reply_rate": 0.02, "bounce_rate": 0.04},
                "industrial:procurement": {"sample_size": 40, "reply_rate": 0.15,
                                           "positive_reply_rate": 0.10, "bounce_rate": 0.06},
                "retail:cfo":             {"sample_size": 30, "reply_rate": 0.20,
                                           "positive_reply_rate": 0.12, "bounce_rate": 0.02},
                "banking:legal":          {"sample_size": 25, "reply_rate": 0.25,
                                           "positive_reply_rate": 0.15, "bounce_rate": 0.03},
            },
        }), encoding="utf-8")
        perf, meta = load_segment_performance_from_feedback(base_dir=root)

        _chk(meta["report_exists"] is True, "report_exists=True")
        _chk(meta["cells_seen"] == 5, f"cells_seen=5 (got {meta['cells_seen']})")
        _chk(meta["cells_mapped"] == 3,
             f"3 cells mapped (financial_services:cfo, construction:ceo, industrial:procurement) — got {meta['cells_mapped']}")
        _chk(meta["cells_unmapped"] == 2,
             f"2 cells unmapped (retail:cfo, banking:legal) — got {meta['cells_unmapped']}")

        fs_cfo = segment_key(INDUSTRY_FINANCIAL, ROLE_FINANCE)
        ct_ceo = segment_key(INDUSTRY_CONSTRUCTION, ROLE_CEO)
        id_proc = segment_key(INDUSTRY_INDUSTRIAL, ROLE_PROCUREMENT)
        _chk(fs_cfo in perf, f"{fs_cfo} present")
        _chk(ct_ceo in perf, f"{ct_ceo} present")
        _chk(id_proc in perf, f"{id_proc} present")

        fs_score = perf[fs_cfo]["performance_score"]
        ct_score = perf[ct_ceo]["performance_score"]
        _chk(fs_score > ct_score,
             f"financial_services:cfo (score={fs_score}) beats construction:ceo (score={ct_score})")

    print("\n=== Feedback loader: end-to-end → adaptive_reallocate ===")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "data" / "learning").mkdir(parents=True, exist_ok=True)
        report_path = root / "data" / "learning" / "last_feedback_report.json"
        # Build a report where financial_services:cfo dominates and
        # construction:ceo underperforms, while others have insufficient data.
        cell_buckets = {
            "financial_services:cfo": {"sample_size": 80, "reply_rate": 0.40,
                                       "positive_reply_rate": 0.25, "bounce_rate": 0.02},
            "construction:ceo":       {"sample_size": 60, "reply_rate": 0.04,
                                       "positive_reply_rate": 0.005, "bounce_rate": 0.15},
        }
        report_path.write_text(json.dumps({
            "schema_version": "1.0",
            "by_cell": cell_buckets,
        }), encoding="utf-8")

        perf, _ = load_segment_performance_from_feedback(base_dir=root)
        base_q = plan_segment_quotas(MODE_SCALE_EXECUTE)
        out = adaptive_reallocate(base_q, perf)

        fs_cfo = segment_key(INDUSTRY_FINANCIAL, ROLE_FINANCE)
        ct_ceo = segment_key(INDUSTRY_CONSTRUCTION, ROLE_CEO)
        _chk(fs_cfo in out["top_segments"],
             f"financial_services:cfo in top_segments (got {out['top_segments']})")
        _chk(ct_ceo in out["bottom_segments"],
             f"construction:ceo in bottom_segments (got {out['bottom_segments']})")
        _chk(out["changes"][fs_cfo]["new"] >= out["changes"][fs_cfo]["base"],
             "top segment quota did not drop")
        _chk(out["changes"][ct_ceo]["new"] <= out["changes"][ct_ceo]["base"],
             "bottom segment quota did not grow")

    print("\n" + ("SELF-TEST PASSED" if failures == 0 else f"SELF-TEST FAILED: {failures} failures"))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    import sys
    sys.exit(_self_test())
