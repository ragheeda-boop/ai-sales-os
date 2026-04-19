"""
AI Sales OS — Learning: Feedback Applier v1.0
===============================================

Takes the latest feedback report (data/learning/last_feedback_report.json) and
applies *gated, reversible* updates to two places:

    1. data/proof_library.json          — adds/refreshes a `performance` block
                                           on each proof_point based on per-proof
                                           engagement stats, and flags status:
                                           "promoted" | "demoted" | "neutral" | "insufficient_data".

    2. data/learning/pain_confidence.json — central per-pain-source confidence
                                            map (role_generic vs. account_specific,
                                            etc.). This is a NEW file — the applier
                                            owns it.

Scope decisions (per user directive 2026-04-19):
------------------------------------------------
    • v1 scope = proof ranking + pain confidence ONLY. No auto-template-selection.
    • Apply threshold = 30 samples (stricter than the aggregator's reporting
      threshold of 15).
    • --apply flag REQUIRED for any writes. Default is dry-run.
    • MAX_DELTA_PER_RUN caps how much confidence can shift per run.
    • Never auto-flip an operator-signed proof (placeholder=False) into
      placeholder=True. Demotion is status='demoted' only — the placeholder
      boolean is not touched.
    • Status thresholds are conservative; most buckets stay 'neutral'.

Every run writes a full audit snapshot to
    data/learning/feedback_history/run_<ts>.json

So any applied change can be reversed by re-running with an earlier audit
as input (future work — for v1 we just produce the audit).

CLI:
    python feedback_applier.py                  # dry-run (default), reports planned changes
    python feedback_applier.py --apply          # actually write proof_library.json + pain_confidence.json
    python feedback_applier.py --apply --limit 5  # cap at 5 changes
    python feedback_applier.py --self-test      # synthetic end-to-end
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Operator Control Layer v1.0 — optional; applier degrades gracefully if absent.
# Sibling module lives at scripts/learning/operator_controls.py.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import operator_controls as _opctl  # type: ignore
except Exception:  # pragma: no cover — absence is non-fatal
    _opctl = None  # type: ignore

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

APPLIER_VERSION = "1.1"  # v1.1 adds Operator Control Layer integration

# Reporting threshold was 15 in aggregator; apply threshold is STRICTER.
MIN_SAMPLES_APPLY = 30

# Maximum absolute change in confidence per run, per bucket.
# Prevents a single noisy run from flipping a proof or pain source hard.
MAX_DELTA_PER_RUN = 0.10

# Floor and ceiling so confidence never collapses to 0 or saturates to 1.
CONFIDENCE_FLOOR = 0.05
CONFIDENCE_CEILING = 0.99

# Status promotion/demotion thresholds (based on positive_reply_rate).
# Conservative — most buckets will stay neutral.
STATUS_PROMOTE_POSITIVE_RATE = 0.12   # top-tier performing
STATUS_DEMOTE_POSITIVE_RATE = 0.02    # meaningful underperform
STATUS_DEMOTE_BOUNCE_RATE = 0.25      # high bounce overrides everything

# Decision Activation Layer — segment routing thresholds (audit-only; consumed by
# volume_planner.adaptive_reallocate() and reporter's ACTIONS TAKEN block).
DECISION_TOP_N = 3                    # top N cells boosted
DECISION_BOTTOM_N = 3                 # bottom N cells reduced
DECISION_PAUSE_BOUNCE_RATE = 0.25     # pause cells at or above this bounce rate
# Must match composer.PAIN_CONFIDENCE_MIN_THRESHOLD — kept as a local const so
# the applier does not import the composer. Update both if you change one.
DECISION_PAIN_CONFIDENCE_GATE = 0.40

# Paths (resolved at runtime, overridable via base_dir)
DEFAULT_PROOF_LIB_REL = Path("data/proof_library.json")
DEFAULT_FEEDBACK_REPORT_REL = Path("data/learning/last_feedback_report.json")
DEFAULT_PAIN_CONFIDENCE_REL = Path("data/learning/pain_confidence.json")
DEFAULT_FEEDBACK_HISTORY_REL = Path("data/learning/feedback_history")

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logger = logging.getLogger("feedback_applier")
if not logger.handlers:
    h = logging.StreamHandler()
    h.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    logger.addHandler(h)
logger.setLevel(logging.INFO)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _project_root() -> Path:
    """Walk up from this file to the AI Sales OS project root."""
    p = Path(__file__).resolve()
    while p.parent != p:
        if (p / "CLAUDE.md").exists() and (p / "data").exists():
            return p
        p = p.parent
    # fallback
    return Path(__file__).resolve().parents[2]


def _iso_utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _run_timestamp() -> str:
    # Filesystem-safe timestamp for audit filename
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".apply_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False, sort_keys=False)
            fh.write("\n")
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except FileNotFoundError:
            pass
        raise


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _round(x: float, digits: int = 4) -> float:
    return round(float(x), digits)


# ---------------------------------------------------------------------------
# Core logic: status assignment
# ---------------------------------------------------------------------------

def _decide_status(bucket: dict) -> str:
    """
    Given an aggregated bucket {sample_size, reply_rate, positive_reply_rate,
    meeting_rate, bounce_rate, ...}, return a status tag.

    insufficient_data < demoted < neutral < promoted
    """
    n = int(bucket.get("sample_size", 0))
    if n < MIN_SAMPLES_APPLY:
        return "insufficient_data"

    bounce = float(bucket.get("bounce_rate") or 0.0)
    if bounce >= STATUS_DEMOTE_BOUNCE_RATE:
        return "demoted"

    pos = float(bucket.get("positive_reply_rate") or 0.0)
    if pos >= STATUS_PROMOTE_POSITIVE_RATE:
        return "promoted"
    if pos <= STATUS_DEMOTE_POSITIVE_RATE:
        return "demoted"
    return "neutral"


def _confidence_from_rates(positive_rate: float, bounce_rate: float) -> float:
    """
    Simple monotonic mapping from observed positive_reply_rate (minus a
    bounce penalty) into a confidence score in [0, 1], BEFORE clamping and
    delta-capping.

    Design:
      baseline_confidence = 0.5
      signal = positive_rate * 3.0  — 10% positive → +0.30; 20% → +0.60
      penalty = bounce_rate * 1.5   — 10% bounce → −0.15
      confidence = baseline + signal − penalty  (clamped to [floor, ceiling])
    """
    baseline = 0.5
    signal = float(positive_rate or 0.0) * 3.0
    penalty = float(bounce_rate or 0.0) * 1.5
    raw = baseline + signal - penalty
    return _clamp(raw, CONFIDENCE_FLOOR, CONFIDENCE_CEILING)


def _delta_capped(old: float | None, new: float, max_delta: float | None = None) -> float:
    """
    Cap per-run change in confidence. If old is None (first write) return
    new directly clamped.

    max_delta defaults to MAX_DELTA_PER_RUN; the Operator Control Layer can
    scale it via execution_mode (safe=0.5x, normal=1.0x, aggressive=2.0x).
    """
    cap = float(max_delta) if max_delta is not None else MAX_DELTA_PER_RUN
    new_clamped = _clamp(new, CONFIDENCE_FLOOR, CONFIDENCE_CEILING)
    if old is None:
        return _round(new_clamped)
    delta = new_clamped - float(old)
    if delta > cap:
        return _round(float(old) + cap)
    if delta < -cap:
        return _round(float(old) - cap)
    return _round(new_clamped)


# ---------------------------------------------------------------------------
# Proof library updates
# ---------------------------------------------------------------------------

def _build_proof_performance_updates(
    report: dict,
    proof_library: dict,
    overrides: dict | None = None,
) -> list[dict]:
    """
    Returns a list of planned updates per proof_point. Does NOT mutate.

    Each item:
        {
            "proof_id": "PP-001",
            "before": {... existing performance block or None ...},
            "after": {sample_size, reply_rate, positive_reply_rate,
                      meeting_rate, bounce_rate, status, last_updated},
            "status_change": "<old_status>→<new_status>" or "unchanged",
            "applied": False  (filled when --apply runs),
            "notes": "..."
        }

    Operator Control Layer integration (overrides):
        • proof locked=True  → after=None (skipped), status_change="skipped_locked"
        • force_status set   → new_status overridden; note carries forced tag
    """
    plans: list[dict] = []
    by_proof = (report.get("by_proof_id") or {})
    now_iso = _iso_utc_now()

    # Index existing proofs by id
    existing = {p.get("id"): p for p in (proof_library.get("proof_points") or []) if p.get("id")}

    for proof_id, bucket in sorted(by_proof.items()):
        if not proof_id:
            continue
        existing_proof = existing.get(proof_id)
        if existing_proof is None:
            plans.append({
                "proof_id": proof_id,
                "before": None,
                "after": None,
                "status_change": "skipped_unknown_proof",
                "applied": False,
                "notes": f"Proof {proof_id} present in ledger but not in proof_library.json — skipped (will not autocreate).",
            })
            continue

        existing_perf = existing_proof.get("performance") or {}
        old_status = existing_perf.get("status")

        # -- Operator lock: skip writing a new performance block entirely.
        if overrides is not None and _opctl is not None and _opctl.proof_is_locked(overrides, proof_id):
            plans.append({
                "proof_id": proof_id,
                "before": existing_perf if existing_perf else None,
                "after": None,
                "status_change": "skipped_locked",
                "applied": False,
                "notes": "operator-locked: proof_library.performance left untouched",
            })
            continue

        new_status = _decide_status(bucket)
        sample_size = int(bucket.get("sample_size", 0))

        # -- Operator force_status: overrides the computed status.
        forced_note = ""
        if overrides is not None and _opctl is not None:
            forced = _opctl.proof_force_status(overrides, proof_id)
            if forced:
                forced_note = f"operator-forced status '{new_status}' → '{forced}'"
                new_status = forced

        performance_block = {
            "sample_size": sample_size,
            "reply_rate": _round(float(bucket.get("reply_rate") or 0.0)),
            "positive_reply_rate": _round(float(bucket.get("positive_reply_rate") or 0.0)),
            "meeting_rate": _round(float(bucket.get("meeting_rate") or 0.0)),
            "bounce_rate": _round(float(bucket.get("bounce_rate") or 0.0)),
            "open_rate": _round(float(bucket.get("open_rate") or 0.0)),
            "status": new_status,
            "last_updated": now_iso,
        }

        status_change = (
            "unchanged"
            if (old_status == new_status)
            else f"{old_status or 'none'}→{new_status}"
        )

        # Safety rail: never auto-flip an operator-signed live proof into placeholder
        # (we don't touch the placeholder boolean at all — just noting the guard).
        notes = []
        if existing_proof.get("placeholder") is False and new_status == "demoted":
            notes.append("demoted-live-proof: status='demoted' but placeholder bool left untouched (operator-signed)")
        if forced_note:
            notes.append(forced_note)

        plans.append({
            "proof_id": proof_id,
            "before": existing_perf if existing_perf else None,
            "after": performance_block,
            "status_change": status_change,
            "applied": False,
            "notes": "; ".join(notes) if notes else "",
        })

    return plans


def _apply_proof_updates(
    proof_library: dict,
    plans: list[dict],
) -> int:
    """
    Mutates proof_library in place by attaching/replacing the `performance`
    block for each proof in `plans` where after is not None. Marks each plan
    as applied=True. Returns count applied.
    """
    index = {p.get("id"): p for p in (proof_library.get("proof_points") or [])}
    applied = 0
    for plan in plans:
        if plan.get("after") is None:
            continue
        proof = index.get(plan["proof_id"])
        if proof is None:
            continue
        proof["performance"] = plan["after"]
        plan["applied"] = True
        applied += 1
    if applied:
        proof_library["last_updated"] = _iso_utc_now()
    return applied


# ---------------------------------------------------------------------------
# Pain confidence updates
# ---------------------------------------------------------------------------

def _build_pain_confidence_updates(
    report: dict,
    pain_confidence_doc: dict,
    max_delta: float | None = None,
) -> list[dict]:
    """
    Aggregates by_pain_source in the feedback report into confidence updates.

    Each plan item:
        {
            "pain_source": "role_generic",
            "before": {confidence, sample_size, ...} or None,
            "after":  {sample_size, reply_rate, positive_reply_rate,
                       bounce_rate, confidence, last_updated},
            "applied": False,
            "notes": "..."
        }

    Delta-capped via MAX_DELTA_PER_RUN.
    """
    plans: list[dict] = []
    now_iso = _iso_utc_now()
    existing = (pain_confidence_doc.get("confidence_by_source") or {})

    by_pain = (report.get("by_pain_source") or {})
    for source, bucket in sorted(by_pain.items()):
        n = int(bucket.get("sample_size", 0))
        existing_entry = existing.get(source) or {}

        if n < MIN_SAMPLES_APPLY:
            plans.append({
                "pain_source": source,
                "before": existing_entry if existing_entry else None,
                "after": None,
                "applied": False,
                "notes": f"insufficient_data: n={n} < MIN_SAMPLES_APPLY={MIN_SAMPLES_APPLY}",
            })
            continue

        pos_rate = float(bucket.get("positive_reply_rate") or 0.0)
        bnc_rate = float(bucket.get("bounce_rate") or 0.0)
        raw_conf = _confidence_from_rates(pos_rate, bnc_rate)
        old_conf = existing_entry.get("confidence")
        effective_cap = float(max_delta) if max_delta is not None else MAX_DELTA_PER_RUN
        new_conf = _delta_capped(old_conf, raw_conf, max_delta=effective_cap)

        after = {
            "sample_size": n,
            "reply_rate": _round(float(bucket.get("reply_rate") or 0.0)),
            "positive_reply_rate": _round(pos_rate),
            "bounce_rate": _round(bnc_rate),
            "confidence": new_conf,
            "last_updated": now_iso,
        }

        delta_note = ""
        if old_conf is not None:
            raw_delta = raw_conf - float(old_conf)
            if abs(raw_delta) > effective_cap:
                delta_note = (
                    f"delta-capped: raw_conf={_round(raw_conf)} "
                    f"old_conf={_round(float(old_conf))} "
                    f"raw_delta={_round(raw_delta)} max_delta={_round(effective_cap)}"
                )

        plans.append({
            "pain_source": source,
            "before": existing_entry if existing_entry else None,
            "after": after,
            "applied": False,
            "notes": delta_note,
        })

    return plans


def _apply_pain_updates(
    pain_doc: dict,
    plans: list[dict],
) -> int:
    """
    Mutates pain_doc.confidence_by_source in place. Returns count applied.
    """
    if "confidence_by_source" not in pain_doc or not isinstance(pain_doc.get("confidence_by_source"), dict):
        pain_doc["confidence_by_source"] = {}
    applied = 0
    for plan in plans:
        if plan.get("after") is None:
            continue
        pain_doc["confidence_by_source"][plan["pain_source"]] = plan["after"]
        plan["applied"] = True
        applied += 1
    if applied:
        pain_doc["last_updated"] = _iso_utc_now()
        pain_doc.setdefault("schema_version", "1.0")
    return applied


# ---------------------------------------------------------------------------
# Decision Activation Layer — audit-only decision blocks
# ---------------------------------------------------------------------------

def _build_decision_actions(
    report: dict,
    proof_plans: list[dict],
    pain_plans: list[dict],
) -> dict:
    """Produce an audit-only `decision_actions` block summarizing how the
    Decision Activation Layer will shape execution. Does NOT write anywhere —
    consumers (volume_planner, message_composer, reporter) read this from the
    audit file or read the underlying proof_library / pain_confidence.

    Sections:
      • segments_boosted  — top N cells by positive_reply_rate (min apply samples)
      • segments_reduced  — bottom N cells by positive_reply_rate
      • segments_paused   — any cell with bounce_rate >= DECISION_PAUSE_BOUNCE_RATE
      • proofs_promoted / _demoted / _insufficient — derived from proof_plans
      • pain_sources_gated — sources whose applied confidence < composer gate
    """
    by_cell = (report.get("by_cell") or {})

    eligible = []
    for cell, bucket in by_cell.items():
        n = int(bucket.get("sample_size", 0))
        if n < MIN_SAMPLES_APPLY:
            continue
        eligible.append((cell, bucket))

    # Sort descending by positive_reply_rate (with reply_rate as secondary tiebreaker)
    eligible_sorted = sorted(
        eligible,
        key=lambda kv: (
            float(kv[1].get("positive_reply_rate") or 0.0),
            float(kv[1].get("reply_rate") or 0.0),
        ),
        reverse=True,
    )

    def _cell_summary(cell: str, bucket: dict) -> dict:
        return {
            "cell": cell,
            "sample_size": int(bucket.get("sample_size", 0)),
            "positive_reply_rate": _round(float(bucket.get("positive_reply_rate") or 0.0)),
            "reply_rate": _round(float(bucket.get("reply_rate") or 0.0)),
            "bounce_rate": _round(float(bucket.get("bounce_rate") or 0.0)),
        }

    segments_boosted = [_cell_summary(c, b) for c, b in eligible_sorted[:DECISION_TOP_N]]
    segments_reduced = [
        _cell_summary(c, b)
        for c, b in list(reversed(eligible_sorted))[:DECISION_BOTTOM_N]
    ]

    # Paused = bounce rate past threshold; may overlap with segments_reduced —
    # this is intentional (pause is a stronger signal than reduce).
    segments_paused = [
        _cell_summary(c, b)
        for c, b in eligible
        if float(b.get("bounce_rate") or 0.0) >= DECISION_PAUSE_BOUNCE_RATE
    ]

    # Proof decisions — read from the status field on each plan's `after` block.
    proofs_promoted: list[str] = []
    proofs_demoted: list[str] = []
    proofs_insufficient: list[str] = []
    for p in proof_plans:
        after = p.get("after") or {}
        status = after.get("status")
        pid = p.get("proof_id")
        if not pid:
            continue
        if status == "promoted":
            proofs_promoted.append(pid)
        elif status == "demoted":
            proofs_demoted.append(pid)
        elif status == "insufficient_data":
            proofs_insufficient.append(pid)

    # Pain sources that fall below the composer's gate — composer will drop them
    # in future compositions (after pain_confidence.json is written with apply=True).
    pain_sources_gated: list[dict] = []
    for p in pain_plans:
        after = p.get("after") or {}
        conf = after.get("confidence")
        if conf is None:
            continue
        try:
            conf_val = float(conf)
        except (TypeError, ValueError):
            continue
        if conf_val < DECISION_PAIN_CONFIDENCE_GATE:
            pain_sources_gated.append({
                "pain_source": p.get("pain_source"),
                "confidence": _round(conf_val),
                "threshold": DECISION_PAIN_CONFIDENCE_GATE,
            })

    return {
        "thresholds": {
            "top_n": DECISION_TOP_N,
            "bottom_n": DECISION_BOTTOM_N,
            "pause_bounce_rate": DECISION_PAUSE_BOUNCE_RATE,
            "pain_confidence_gate": DECISION_PAIN_CONFIDENCE_GATE,
            "min_samples_apply": MIN_SAMPLES_APPLY,
        },
        "segments_boosted": segments_boosted,
        "segments_reduced": segments_reduced,
        "segments_paused": segments_paused,
        "proofs_promoted": proofs_promoted,
        "proofs_demoted": proofs_demoted,
        "proofs_insufficient": proofs_insufficient,
        "pain_sources_gated": pain_sources_gated,
        "counts": {
            "segments_boosted": len(segments_boosted),
            "segments_reduced": len(segments_reduced),
            "segments_paused": len(segments_paused),
            "proofs_promoted": len(proofs_promoted),
            "proofs_demoted": len(proofs_demoted),
            "proofs_insufficient": len(proofs_insufficient),
            "pain_sources_gated": len(pain_sources_gated),
            "cells_eligible": len(eligible),
            "cells_total": len(by_cell),
        },
    }


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------

def _build_audit(
    mode: str,
    feedback_report_meta: dict,
    proof_plans: list[dict],
    pain_plans: list[dict],
    applied_counts: dict,
    paths_used: dict,
    limit: int | None,
    overrides: dict | None = None,
    effective_max_delta: float | None = None,
    approval_state: dict | None = None,
) -> dict:
    decision_actions = _build_decision_actions(
        report=feedback_report_meta,
        proof_plans=proof_plans,
        pain_plans=pain_plans,
    )
    # Operator Control Layer: apply overrides to decision_actions + surface
    # a top-level operator_overrides block so reporter/volume_planner can read it.
    operator_block: dict | None = None
    if overrides is not None and _opctl is not None:
        decision_actions = _opctl.filter_decision_actions(decision_actions, overrides)
        operator_block = {
            "execution_mode": _opctl.execution_mode(overrides),
            "mode_delta_multiplier": _opctl.mode_delta_multiplier(overrides),
            "effective_max_delta": effective_max_delta if effective_max_delta is not None else MAX_DELTA_PER_RUN,
            "approval": approval_state or {
                "required": bool((overrides.get("approval") or {}).get("required", False)),
                "fresh": _opctl.is_approval_fresh(overrides),
                "last_approved_at": (overrides.get("approval") or {}).get("last_approved_at"),
                "last_approved_by": (overrides.get("approval") or {}).get("last_approved_by"),
                "expires_at": (overrides.get("approval") or {}).get("expires_at"),
            },
            "segments": overrides.get("segments") or {},
            "proofs": overrides.get("proofs") or {},
            "pain_sources": overrides.get("pain_sources") or {},
        }
    audit = {
        "run_id": uuid.uuid4().hex,
        "applier_version": APPLIER_VERSION,
        "mode": mode,  # "dry-run" or "apply"
        "run_at": _iso_utc_now(),
        "min_samples_apply": MIN_SAMPLES_APPLY,
        "max_delta_per_run": MAX_DELTA_PER_RUN,
        "effective_max_delta": effective_max_delta if effective_max_delta is not None else MAX_DELTA_PER_RUN,
        "confidence_floor": CONFIDENCE_FLOOR,
        "confidence_ceiling": CONFIDENCE_CEILING,
        "status_thresholds": {
            "promote_positive_rate": STATUS_PROMOTE_POSITIVE_RATE,
            "demote_positive_rate": STATUS_DEMOTE_POSITIVE_RATE,
            "demote_bounce_rate": STATUS_DEMOTE_BOUNCE_RATE,
        },
        "limit": limit,
        "feedback_report": {
            "generated_at": feedback_report_meta.get("generated_at"),
            "window_days": feedback_report_meta.get("window_days"),
            "overall_samples": (feedback_report_meta.get("overall") or {}).get("sample_size"),
        },
        "paths_used": paths_used,
        "proof_performance": {
            "total_plans": len(proof_plans),
            "applied": applied_counts.get("proofs", 0),
            "plans": proof_plans,
        },
        "pain_confidence": {
            "total_plans": len(pain_plans),
            "applied": applied_counts.get("pain", 0),
            "plans": pain_plans,
        },
        "decision_actions": decision_actions,
    }
    if operator_block is not None:
        audit["operator_overrides"] = operator_block
    return audit


# ---------------------------------------------------------------------------
# Public API: run()
# ---------------------------------------------------------------------------

def run(
    *,
    base_dir: Path | None = None,
    feedback_report_path: Path | None = None,
    proof_library_path: Path | None = None,
    pain_confidence_path: Path | None = None,
    history_dir: Path | None = None,
    overrides_path: Path | None = None,
    apply: bool = False,
    limit: int | None = None,
) -> dict:
    """
    Returns the audit dict. If apply=True, also writes:
      • proof_library.json           (in place)
      • pain_confidence.json         (in place)
      • feedback_history/run_<ts>.json (new)
    If apply=False, nothing is written EXCEPT the audit file (review artifact).

    Operator Control Layer v1.0 (v1.1 applier):
      • execution_mode scales MAX_DELTA_PER_RUN (safe=0.5x / normal=1x / aggressive=2x).
      • Proof locks skip performance updates for that proof_id.
      • force_status on a proof overrides the computed status in the plan.
      • segments/proofs/pain overrides are applied to decision_actions audit block.
      • If approval.required is True and apply=True and no fresh approval exists,
        the run auto-downgrades to dry-run and records the reason in the audit.
      • After a successful apply gated by approval, the approval is consumed
        (expires_at cleared) so the next apply requires fresh re-approval.
    """
    root = base_dir or _project_root()

    feedback_report_path = feedback_report_path or (root / DEFAULT_FEEDBACK_REPORT_REL)
    proof_library_path = proof_library_path or (root / DEFAULT_PROOF_LIB_REL)
    pain_confidence_path = pain_confidence_path or (root / DEFAULT_PAIN_CONFIDENCE_REL)
    history_dir = history_dir or (root / DEFAULT_FEEDBACK_HISTORY_REL)

    # --- Load operator overrides (optional; applier still runs if module missing)
    overrides: dict = {}
    resolved_overrides_path: Path | None = None
    if _opctl is not None:
        resolved_overrides_path = overrides_path or _opctl.default_overrides_path(base_dir=root)
        try:
            overrides = _opctl.load_overrides(resolved_overrides_path)
        except Exception as e:  # pragma: no cover — very defensive
            logger.warning(f"operator_overrides load failed ({e}); proceeding without overrides")
            overrides = {}

    paths_used = {
        "feedback_report": str(feedback_report_path),
        "proof_library": str(proof_library_path),
        "pain_confidence": str(pain_confidence_path),
        "history_dir": str(history_dir),
        "overrides": str(resolved_overrides_path) if resolved_overrides_path else None,
    }

    # --- Load feedback report
    if not feedback_report_path.exists():
        raise FileNotFoundError(
            f"Feedback report not found at {feedback_report_path}. "
            f"Run feedback_aggregator.py first."
        )
    with open(feedback_report_path, "r", encoding="utf-8") as fh:
        report = json.load(fh)

    # --- Load proof library
    if not proof_library_path.exists():
        raise FileNotFoundError(f"Proof library not found at {proof_library_path}")
    with open(proof_library_path, "r", encoding="utf-8") as fh:
        proof_lib = json.load(fh)

    # --- Load (or initialize) pain confidence doc
    if pain_confidence_path.exists():
        with open(pain_confidence_path, "r", encoding="utf-8") as fh:
            pain_doc = json.load(fh)
        if not isinstance(pain_doc, dict):
            pain_doc = {}
    else:
        pain_doc = {}

    pain_doc.setdefault("schema_version", "1.0")
    pain_doc.setdefault("confidence_by_source", {})
    pain_doc.setdefault("generated_at", _iso_utc_now())

    # --- Execution mode → effective delta cap
    if _opctl is not None:
        delta_multiplier = _opctl.mode_delta_multiplier(overrides)
    else:
        delta_multiplier = 1.0
    effective_max_delta = _round(MAX_DELTA_PER_RUN * float(delta_multiplier), digits=6)

    # --- Approval gate for --apply runs
    approval_state: dict = {}
    approval_gate_blocked = False
    if _opctl is not None and apply:
        approval = overrides.get("approval") or {}
        required = bool(approval.get("required"))
        fresh = _opctl.is_approval_fresh(overrides)
        approval_state = {
            "required": required,
            "fresh": fresh,
            "last_approved_at": approval.get("last_approved_at"),
            "last_approved_by": approval.get("last_approved_by"),
            "expires_at": approval.get("expires_at"),
        }
        if required and not fresh:
            approval_gate_blocked = True
            logger.warning(
                "[Operator] approval.required=true and no fresh approval — "
                "downgrading --apply to dry-run. Run `operator_controls.py approve` first."
            )
            apply = False

    # --- Build plans
    proof_plans = _build_proof_performance_updates(report, proof_lib, overrides=overrides)
    pain_plans = _build_pain_confidence_updates(
        report,
        pain_doc,
        max_delta=effective_max_delta,
    )

    # --- Apply limit if set (cap by combined count, proofs first, then pain)
    if limit is not None and limit >= 0:
        countable_proofs = [p for p in proof_plans if p.get("after") is not None]
        countable_pains = [p for p in pain_plans if p.get("after") is not None]
        proof_allowed = countable_proofs[:limit]
        remaining = max(0, limit - len(proof_allowed))
        pain_allowed = countable_pains[:remaining]
        allowed_proof_ids = {p["proof_id"] for p in proof_allowed}
        allowed_pain_sources = {p["pain_source"] for p in pain_allowed}
        # Nullify `after` on anything beyond the limit to preserve plan visibility
        for p in proof_plans:
            if p.get("after") is not None and p["proof_id"] not in allowed_proof_ids:
                p["notes"] = ("; " if p.get("notes") else "") + "skipped: over --limit"
                p["after"] = None
        for p in pain_plans:
            if p.get("after") is not None and p["pain_source"] not in allowed_pain_sources:
                p["notes"] = ("; " if p.get("notes") else "") + "skipped: over --limit"
                p["after"] = None

    applied_counts = {"proofs": 0, "pain": 0}
    if approval_gate_blocked:
        mode = "dry-run-approval-blocked"
    else:
        mode = "apply" if apply else "dry-run"

    if apply:
        applied_counts["proofs"] = _apply_proof_updates(proof_lib, proof_plans)
        applied_counts["pain"] = _apply_pain_updates(pain_doc, pain_plans)
        if applied_counts["proofs"]:
            _atomic_write_json(proof_library_path, proof_lib)
        if applied_counts["pain"]:
            _atomic_write_json(pain_confidence_path, pain_doc)

        # Consume approval if it was required and used
        if _opctl is not None and approval_state.get("required") and approval_state.get("fresh"):
            try:
                _opctl.consume_approval(overrides)
                _opctl.save_overrides(overrides, path=resolved_overrides_path, updated_by="feedback_applier")
                logger.info("[Operator] approval consumed (expires_at cleared)")
            except Exception as e:  # pragma: no cover
                logger.warning(f"[Operator] failed to consume approval: {e}")

    audit = _build_audit(
        mode=mode,
        feedback_report_meta=report,
        proof_plans=proof_plans,
        pain_plans=pain_plans,
        applied_counts=applied_counts,
        paths_used=paths_used,
        limit=limit,
        overrides=overrides if _opctl is not None else None,
        effective_max_delta=effective_max_delta,
        approval_state=approval_state or None,
    )

    # Always write an audit snapshot (dry-run or apply) for traceability.
    ts = _run_timestamp()
    audit_path = history_dir / f"run_{ts}_{audit['run_id'][:8]}.json"
    _atomic_write_json(audit_path, audit)
    audit["audit_path"] = str(audit_path)

    logger.info(
        f"mode={mode} proofs_applied={applied_counts['proofs']}/{len(proof_plans)} "
        f"pain_applied={applied_counts['pain']}/{len(pain_plans)} "
        f"delta_cap={effective_max_delta} audit={audit_path}"
    )
    return audit


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------

def _self_test() -> int:
    import tempfile as _tf
    failures = 0

    def chk(cond: bool, msg: str):
        nonlocal failures
        if cond:
            print(f"  ok   — {msg}")
        else:
            failures += 1
            print(f"  FAIL — {msg}")

    with _tf.TemporaryDirectory() as td:
        root = Path(td)
        (root / "data" / "learning").mkdir(parents=True, exist_ok=True)
        (root / "data").mkdir(parents=True, exist_ok=True)

        # --- Synthetic feedback report
        report = {
            "schema_version": "1.0",
            "generated_at": _iso_utc_now(),
            "window_days": 30,
            "overall": {
                "sample_size": 100,
                "reply_rate": 0.25,
                "positive_reply_rate": 0.15,
                "meeting_rate": 0.10,
                "bounce_rate": 0.05,
            },
            "by_proof_id": {
                "PP-001": {
                    "sample_size": 50,
                    "reply_rate": 0.40,
                    "positive_reply_rate": 0.30,   # strong → promoted
                    "meeting_rate": 0.20,
                    "bounce_rate": 0.04,
                    "open_rate": 0.60,
                },
                "PP-002": {
                    "sample_size": 40,
                    "reply_rate": 0.05,
                    "positive_reply_rate": 0.01,   # low pos → demoted
                    "meeting_rate": 0.00,
                    "bounce_rate": 0.40,            # also high bounce
                    "open_rate": 0.10,
                },
                "PP-003": {
                    "sample_size": 10,             # below MIN_SAMPLES_APPLY → insufficient_data
                    "reply_rate": 0.10,
                    "positive_reply_rate": 0.05,
                    "meeting_rate": 0.02,
                    "bounce_rate": 0.08,
                    "open_rate": 0.20,
                },
                "PP-UNKNOWN-999": {                 # unknown proof — should be skipped
                    "sample_size": 45,
                    "reply_rate": 0.20,
                    "positive_reply_rate": 0.15,
                    "meeting_rate": 0.10,
                    "bounce_rate": 0.03,
                    "open_rate": 0.40,
                },
            },
            "by_pain_source": {
                "role_generic": {
                    "sample_size": 60,
                    "reply_rate": 0.15,
                    "positive_reply_rate": 0.05,   # mid — confidence starts ~0.53 so
                    "meeting_rate": 0.02,          # the block-6 jump to 0.60 triggers
                    "bounce_rate": 0.08,           # the delta cap (not the ceiling)
                },
                "account_specific": {
                    "sample_size": 12,             # below threshold
                    "reply_rate": 0.40,
                    "positive_reply_rate": 0.20,
                    "meeting_rate": 0.15,
                    "bounce_rate": 0.03,
                },
            },
        }
        feedback_path = root / DEFAULT_FEEDBACK_REPORT_REL
        feedback_path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write_json(feedback_path, report)

        # --- Synthetic proof library
        proof_lib = {
            "schema_version": "1.0",
            "last_updated": "2026-01-01T00:00:00+00:00",
            "status": "seeded",
            "authoring_rules": {},
            "industry_taxonomy": ["banking"],
            "role_taxonomy": ["cfo"],
            "pain_category_taxonomy": ["control"],
            "size_band_taxonomy": ["tier_1"],
            "proof_points": [
                {
                    "id": "PP-001",
                    "placeholder": False,           # operator-signed
                    "industry": "banking",
                    "role": "cfo",
                    "pain_category": "control",
                    "en": "...",
                },
                {
                    "id": "PP-002",
                    "placeholder": False,           # operator-signed but will be demoted
                    "industry": "banking",
                    "role": "legal",
                    "pain_category": "enforceability",
                    "en": "...",
                },
                {
                    "id": "PP-003",
                    "placeholder": True,
                    "industry": "retail",
                    "role": "coo",
                    "pain_category": "visibility",
                    "en": "...",
                },
            ],
            "impact_anchors": [],
            "resolution_rules": {},
            "ban_list": [],
            "stats_derived_at_load_time": {},
        }
        proof_path = root / DEFAULT_PROOF_LIB_REL
        _atomic_write_json(proof_path, proof_lib)

        # -------------------------------------------------------------------
        print("\n[1/8] dry-run produces plans but writes no mutating changes")
        audit = run(base_dir=root, apply=False)
        chk(audit["mode"] == "dry-run", "mode=dry-run")
        chk(audit["proof_performance"]["total_plans"] >= 3, "at least 3 proof plans")
        chk(audit["proof_performance"]["applied"] == 0, "0 proof plans applied in dry-run")
        chk(audit["pain_confidence"]["applied"] == 0, "0 pain plans applied in dry-run")

        # Confirm proof_library unchanged
        with open(proof_path, "r", encoding="utf-8") as fh:
            proof_after_dry = json.load(fh)
        perf_presence = any(
            p.get("performance") is not None
            for p in proof_after_dry["proof_points"]
        )
        chk(not perf_presence, "proof_library still has no performance blocks")

        # -------------------------------------------------------------------
        print("\n[2/8] status assignment: promote / demote / insufficient / skip-unknown")
        plans = {p["proof_id"]: p for p in audit["proof_performance"]["plans"]}
        chk(plans["PP-001"]["after"]["status"] == "promoted", "PP-001 → promoted")
        chk(plans["PP-002"]["after"]["status"] == "demoted", "PP-002 → demoted (bounce rate)")
        chk(plans["PP-003"]["after"]["status"] == "insufficient_data", "PP-003 → insufficient_data")
        chk(plans["PP-UNKNOWN-999"]["status_change"] == "skipped_unknown_proof",
            "PP-UNKNOWN-999 skipped, not injected")
        chk(plans["PP-UNKNOWN-999"]["after"] is None, "PP-UNKNOWN-999 has no 'after' block")

        # -------------------------------------------------------------------
        print("\n[3/8] pain confidence: threshold + first-write")
        pain_plans = {p["pain_source"]: p for p in audit["pain_confidence"]["plans"]}
        chk(pain_plans["role_generic"]["after"] is not None,
            "role_generic has after block (n=60 >= threshold)")
        chk(pain_plans["account_specific"]["after"] is None,
            "account_specific has no after block (n=12 < threshold)")

        role_generic_conf = pain_plans["role_generic"]["after"]["confidence"]
        chk(CONFIDENCE_FLOOR <= role_generic_conf <= CONFIDENCE_CEILING,
            f"role_generic confidence in [floor, ceiling] (got {role_generic_conf})")

        # -------------------------------------------------------------------
        print("\n[4/8] --apply actually writes files")
        audit2 = run(base_dir=root, apply=True)
        chk(audit2["mode"] == "apply", "mode=apply")
        chk(audit2["proof_performance"]["applied"] >= 3, "≥3 proof plans applied")
        chk(audit2["pain_confidence"]["applied"] >= 1, "≥1 pain plan applied")

        with open(proof_path, "r", encoding="utf-8") as fh:
            proof_after_apply = json.load(fh)
        perfs = {p["id"]: p.get("performance") for p in proof_after_apply["proof_points"]}
        chk(perfs["PP-001"] and perfs["PP-001"]["status"] == "promoted",
            "PP-001 performance written with status=promoted")
        chk(perfs["PP-002"] and perfs["PP-002"]["status"] == "demoted",
            "PP-002 performance written with status=demoted")
        chk(perfs["PP-003"] and perfs["PP-003"]["status"] == "insufficient_data",
            "PP-003 performance written with status=insufficient_data")

        pain_path = root / DEFAULT_PAIN_CONFIDENCE_REL
        chk(pain_path.exists(), "pain_confidence.json created")
        with open(pain_path, "r", encoding="utf-8") as fh:
            pain_after = json.load(fh)
        chk("role_generic" in pain_after["confidence_by_source"],
            "role_generic present in confidence_by_source after apply")
        chk("account_specific" not in pain_after["confidence_by_source"],
            "account_specific NOT present (below threshold)")

        # -------------------------------------------------------------------
        print("\n[5/8] operator-signed proof safety rail")
        # PP-002 is operator-signed (placeholder=False) and got demoted.
        # Placeholder bool must NOT be flipped.
        pp002 = next(p for p in proof_after_apply["proof_points"] if p["id"] == "PP-002")
        chk(pp002["placeholder"] is False,
            "PP-002 still placeholder=False even though demoted")

        demote_plan = next(p for p in audit2["proof_performance"]["plans"] if p["proof_id"] == "PP-002")
        chk("demoted-live-proof" in (demote_plan.get("notes") or ""),
            "demoted-live-proof safety note present in audit")

        # -------------------------------------------------------------------
        print("\n[6/8] delta-cap on second run")
        # Run again with a massively-shifted positive_reply_rate to trigger cap
        report2 = json.loads(json.dumps(report))
        report2["by_pain_source"]["role_generic"]["positive_reply_rate"] = 0.60
        _atomic_write_json(feedback_path, report2)

        audit3 = run(base_dir=root, apply=True)
        pain_plan3 = next(p for p in audit3["pain_confidence"]["plans"] if p["pain_source"] == "role_generic")
        old_conf = pain_plan3["before"]["confidence"]
        new_conf = pain_plan3["after"]["confidence"]
        delta = abs(new_conf - old_conf)
        chk(delta <= MAX_DELTA_PER_RUN + 1e-9,
            f"delta-capped at {MAX_DELTA_PER_RUN} (got {delta:.4f})")
        chk("delta-capped" in (pain_plan3.get("notes") or ""),
            "delta-capped note in audit")

        # -------------------------------------------------------------------
        print("\n[7/8] --limit caps applied writes")
        report3 = json.loads(json.dumps(report))
        _atomic_write_json(feedback_path, report3)
        # Reset proof library so we can see limit effect
        _atomic_write_json(proof_path, proof_lib)
        if pain_path.exists():
            pain_path.unlink()

        audit4 = run(base_dir=root, apply=True, limit=1)
        # limit=1 → only 1 total write (proofs first)
        chk(audit4["proof_performance"]["applied"] == 1,
            f"exactly 1 proof applied under limit=1 (got {audit4['proof_performance']['applied']})")
        chk(audit4["pain_confidence"]["applied"] == 0,
            "0 pain applied (limit exhausted)")

        # -------------------------------------------------------------------
        print("\n[8/8] audit file written")
        audit_path = Path(audit4["audit_path"])
        chk(audit_path.exists(), f"audit file exists ({audit_path.name})")
        with open(audit_path, "r", encoding="utf-8") as fh:
            audit_from_disk = json.load(fh)
        chk(audit_from_disk["run_id"] == audit4["run_id"],
            "audit on disk matches returned audit")
        chk(audit_from_disk["mode"] == "apply", "audit records mode=apply")
        chk("limit" in audit_from_disk and audit_from_disk["limit"] == 1,
            "audit records limit")

    print("\n" + ("SELF-TEST PASSED: all checks green" if failures == 0 else f"SELF-TEST FAILED: {failures} failures"))
    return 0 if failures == 0 else 1


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _main() -> int:
    ap = argparse.ArgumentParser(description="Apply feedback report to proof_library + pain_confidence.")
    ap.add_argument("--apply", action="store_true",
                    help="Actually write changes. Default is dry-run.")
    ap.add_argument("--limit", type=int, default=None,
                    help="Cap total number of applied updates per run.")
    ap.add_argument("--base-dir", type=str, default=None, help="Override project root.")
    ap.add_argument("--self-test", action="store_true", help="Run self-test and exit.")
    args = ap.parse_args()

    if args.self_test:
        return _self_test()

    base = Path(args.base_dir).resolve() if args.base_dir else None
    try:
        audit = run(base_dir=base, apply=args.apply, limit=args.limit)
    except FileNotFoundError as e:
        logger.error(str(e))
        return 2

    mode = audit["mode"]
    print(f"\nmode={mode}")
    print(f"proof performance: {audit['proof_performance']['applied']}/{audit['proof_performance']['total_plans']} applied")
    print(f"pain confidence:   {audit['pain_confidence']['applied']}/{audit['pain_confidence']['total_plans']} applied")
    print(f"audit written to:  {audit['audit_path']}")
    if mode == "dry-run":
        print("\nNO CHANGES WRITTEN (dry-run). Re-run with --apply to commit.")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
