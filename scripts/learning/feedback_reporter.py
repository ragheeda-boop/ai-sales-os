"""
AI Sales OS — Learning: Feedback Reporter v1.0
===============================================

Human-readable output layer on top of `feedback_aggregator.py`. Reads the
latest aggregator report and produces:

    1. A CSV dump per dimension (segment=cell, proof, pain_source,
       trigger_source, template_id, language, status, tier) → one CSV each,
       written under `data/learning/reports/<ts>/`.

    2. A top-level `summary.txt` with the highlight ranking (top / bottom 5
       for each dimension where there's enough signal).

    3. A JSON index at `data/learning/last_report_index.json` listing every
       CSV written in the last run, for downstream tools.

This layer is additive — it never writes to proof_library, pain_hypothesis,
Notion, Apollo, or any production data file. Safe to run on every pipeline.

CLI:
    python feedback_reporter.py                  # default: read latest report, write reports/<ts>/
    python feedback_reporter.py --no-csv         # print summary to stdout only
    python feedback_reporter.py --top-n 3        # change ranking size (default 5)
    python feedback_reporter.py --self-test      # synthetic end-to-end
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import logging
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Sibling-module import: Operator Control Layer (graceful degradation).
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import operator_controls as _opctl  # type: ignore
except Exception:
    _opctl = None  # type: ignore

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# v1.1: surfaces OPERATOR OVERRIDES section (live state from
# data/learning/operator_overrides.json) and stamps overrides snapshot into
# the index. Backwards-compatible: section is hidden if the override file is
# missing/empty or operator_controls module fails to import.
REPORTER_VERSION = "1.1"

DEFAULT_FEEDBACK_REPORT_REL = Path("data/learning/last_feedback_report.json")
DEFAULT_REPORTS_DIR_REL = Path("data/learning/reports")
DEFAULT_INDEX_REL = Path("data/learning/last_report_index.json")
# Decision Activation Layer audit trail (written by feedback_applier).
DEFAULT_FEEDBACK_HISTORY_REL = Path("data/learning/feedback_history")
# Operator Control Layer v1.0 — live overrides file.
DEFAULT_OVERRIDES_REL = Path("data/learning/operator_overrides.json")

# Dimensions in the aggregator report we know how to render.
# Order matters — this is the display order.
DIMENSIONS = [
    ("by_cell",            "cell",            "segment"),
    ("by_proof_id",        "proof_id",        "proof"),
    ("by_pain_source",     "pain_source",     "pain_source"),
    ("by_trigger_source",  "trigger_source",  "trigger_source"),
    ("by_template_id",     "template_id",     "template"),
    ("by_language",        "language",        "language"),
    ("by_status",          "status",          "status"),
    ("by_tier",            "tier",            "tier"),
]

DEFAULT_TOP_N = 5

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logger = logging.getLogger("feedback_reporter")
if not logger.handlers:
    h = logging.StreamHandler()
    h.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    logger.addHandler(h)
logger.setLevel(logging.INFO)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _project_root() -> Path:
    p = Path(__file__).resolve()
    while p.parent != p:
        if (p / "CLAUDE.md").exists() and (p / "data").exists():
            return p
        p = p.parent
    return Path(__file__).resolve().parents[2]


def _iso_utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _run_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".rpt_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except FileNotFoundError:
            pass
        raise


def _atomic_write_json(path: Path, payload: Any) -> None:
    _atomic_write_text(path, json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=False) + "\n")


def _round(x: float | int | None, digits: int = 4) -> float:
    if x is None:
        return 0.0
    return round(float(x), digits)


def _sort_key(bucket: dict) -> tuple:
    # Sort by positive_reply_rate desc, then reply_rate desc, then sample_size desc.
    return (
        -float(bucket.get("positive_reply_rate") or 0.0),
        -float(bucket.get("reply_rate") or 0.0),
        -int(bucket.get("sample_size", 0)),
    )


# ---------------------------------------------------------------------------
# CSV rendering
# ---------------------------------------------------------------------------

CSV_HEADERS = [
    "key",
    "sample_size",
    "reply_rate",
    "positive_reply_rate",
    "meeting_rate",
    "bounce_rate",
    "open_rate",
    "min_samples_met",
    "low_sample",
    "primary_ai_reply_count",
    "primary_ai_reply_neutral_count",
    "primary_ai_reply_negative_count",
    "fallback_meeting_booked_count",
    "fallback_outreach_status_count",
    "none_count",
]


def _render_dimension_rows(key_field: str, dim_data: dict) -> list[dict]:
    """
    Convert dim_data {key: bucket} into a list of CSV-ready row dicts,
    sorted by positive_reply_rate desc.
    """
    items = sorted(dim_data.items(), key=lambda kv: _sort_key(kv[1]))
    rows = []
    for key, bucket in items:
        positive_layer_counts = (bucket.get("positive_layer_counts") or {})
        row = {
            "key": key if key is not None else "",
            "sample_size": int(bucket.get("sample_size", 0)),
            "reply_rate": _round(bucket.get("reply_rate")),
            "positive_reply_rate": _round(bucket.get("positive_reply_rate")),
            "meeting_rate": _round(bucket.get("meeting_rate")),
            "bounce_rate": _round(bucket.get("bounce_rate")),
            "open_rate": _round(bucket.get("open_rate")),
            "min_samples_met": bool(bucket.get("min_samples_met", False)),
            "low_sample": bool(bucket.get("low_sample", False)),
            "primary_ai_reply_count": int(positive_layer_counts.get("primary_ai_reply", 0)),
            "primary_ai_reply_neutral_count": int(positive_layer_counts.get("primary_ai_reply_neutral", 0)),
            "primary_ai_reply_negative_count": int(positive_layer_counts.get("primary_ai_reply_negative", 0)),
            "fallback_meeting_booked_count": int(positive_layer_counts.get("fallback_meeting_booked", 0)),
            "fallback_outreach_status_count": int(positive_layer_counts.get("fallback_outreach_status", 0)),
            "none_count": int(positive_layer_counts.get("none", 0)),
        }
        rows.append(row)
    return rows


def _rows_to_csv(rows: list[dict]) -> str:
    if not rows:
        # Still write header-only CSV
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=CSV_HEADERS)
        w.writeheader()
        return buf.getvalue()
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CSV_HEADERS)
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Summary rendering
# ---------------------------------------------------------------------------

def _format_rate(v: float | None) -> str:
    return f"{(float(v) if v is not None else 0.0) * 100:5.1f}%"


def _load_latest_audit(history_dir: Path) -> dict | None:
    """Return the newest audit JSON from feedback_history/ by mtime.
    Missing dir or no audits → None (reporter degrades gracefully)."""
    if not history_dir.exists() or not history_dir.is_dir():
        return None
    candidates = sorted(
        history_dir.glob("run_*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not candidates:
        return None
    try:
        with open(candidates[0], "r", encoding="utf-8") as fh:
            audit = json.load(fh)
        audit["_source_path"] = str(candidates[0])
        return audit
    except Exception as e:
        logger.warning(f"Failed to parse audit {candidates[0]}: {e}")
        return None


def _actions_taken_lines(audit: dict, top_n: int = DEFAULT_TOP_N) -> list[str]:
    """Render the ACTIONS TAKEN block from a feedback_applier audit's
    decision_actions field. Returns [] if the audit has no decision_actions
    (backwards compat with audits written before Decision Activation Layer)."""
    da = (audit or {}).get("decision_actions")
    if not da:
        return []

    lines: list[str] = []
    lines.append("")
    lines.append("=" * 72)
    lines.append("ACTIONS TAKEN — DECISION ACTIVATION LAYER")
    lines.append("=" * 72)
    lines.append(f"Source audit: {audit.get('_source_path', 'n/a')}")
    lines.append(f"Applier mode: {audit.get('mode', 'n/a')}   "
                 f"Run at: {audit.get('run_at', 'n/a')}")
    th = da.get("thresholds") or {}
    lines.append(
        f"Thresholds: top_n={th.get('top_n')}  bottom_n={th.get('bottom_n')}  "
        f"pause_bounce>={th.get('pause_bounce_rate')}  "
        f"pain_gate<{th.get('pain_confidence_gate')}  "
        f"min_samples={th.get('min_samples_apply')}"
    )
    counts = da.get("counts") or {}
    lines.append(
        f"Scope: {counts.get('cells_eligible', 0)}/{counts.get('cells_total', 0)} "
        f"cells eligible (met min samples)"
    )
    lines.append("")

    # Segments boosted
    lines.append("SEGMENTS BOOSTED (volume_planner will reallocate up)")
    lines.append("-" * 72)
    boost = da.get("segments_boosted") or []
    if not boost:
        lines.append("  (none — insufficient segment performance data)")
    else:
        for i, s in enumerate(boost[:top_n], 1):
            lines.append(
                f"  {i}. {str(s.get('cell',''))[:32]:<32} "
                f"n={s.get('sample_size',0):<5} "
                f"pos={_format_rate(s.get('positive_reply_rate'))} "
                f"reply={_format_rate(s.get('reply_rate'))} "
                f"bnc={_format_rate(s.get('bounce_rate'))}"
            )
    lines.append("")

    # Segments reduced
    lines.append("SEGMENTS REDUCED (volume_planner will reallocate down)")
    lines.append("-" * 72)
    reduc = da.get("segments_reduced") or []
    if not reduc:
        lines.append("  (none)")
    else:
        for i, s in enumerate(reduc[:top_n], 1):
            lines.append(
                f"  {i}. {str(s.get('cell',''))[:32]:<32} "
                f"n={s.get('sample_size',0):<5} "
                f"pos={_format_rate(s.get('positive_reply_rate'))} "
                f"reply={_format_rate(s.get('reply_rate'))} "
                f"bnc={_format_rate(s.get('bounce_rate'))}"
            )
    lines.append("")

    # Segments paused
    lines.append("SEGMENTS PAUSED (bounce rate over threshold — halt enrollment)")
    lines.append("-" * 72)
    paused = da.get("segments_paused") or []
    if not paused:
        lines.append("  (none — all eligible cells below bounce threshold)")
    else:
        for i, s in enumerate(paused, 1):
            lines.append(
                f"  {i}. {str(s.get('cell',''))[:32]:<32} "
                f"n={s.get('sample_size',0):<5} "
                f"bnc={_format_rate(s.get('bounce_rate'))} "
                f"pos={_format_rate(s.get('positive_reply_rate'))}"
            )
    lines.append("")

    # Proof decisions
    lines.append("PROOF CHANGES (composer will prefer promoted, avoid demoted)")
    lines.append("-" * 72)
    promoted = da.get("proofs_promoted") or []
    demoted = da.get("proofs_demoted") or []
    insuff = da.get("proofs_insufficient") or []
    lines.append(f"  promoted        ({len(promoted):>2}): {', '.join(promoted) if promoted else '(none)'}")
    lines.append(f"  demoted         ({len(demoted):>2}): {', '.join(demoted) if demoted else '(none)'}")
    lines.append(f"  insufficient    ({len(insuff):>2}): {', '.join(insuff) if insuff else '(none)'}")
    lines.append("")

    # Pain sources gated
    lines.append("PAIN SOURCES GATED (composer will skip sub-threshold sources)")
    lines.append("-" * 72)
    gated = da.get("pain_sources_gated") or []
    if not gated:
        lines.append("  (none — all measured pain sources at or above the confidence gate)")
    else:
        for g in gated:
            lines.append(
                f"  • {str(g.get('pain_source',''))[:40]:<40} "
                f"confidence={_format_rate(g.get('confidence'))} "
                f"< threshold={_format_rate(g.get('threshold'))}"
            )
    lines.append("")

    return lines


def _operator_overrides_lines(overrides: dict | None,
                              top_n: int = DEFAULT_TOP_N) -> list[str]:
    """Render OPERATOR OVERRIDES block from a live operator_overrides.json
    payload. Returns [] when overrides is None or has no active state — keeps
    the summary clean when no operator control has been engaged."""
    if not overrides:
        return []

    # Normalise pulls (operator_controls.load_overrides already does this, but
    # be defensive in case caller passed a raw dict).
    execution_mode = overrides.get("execution_mode") or "normal"
    multiplier = (
        _opctl.mode_delta_multiplier(overrides) if _opctl is not None
        else {"safe": 0.5, "normal": 1.0, "aggressive": 2.0}.get(execution_mode, 1.0)
    )
    approval = overrides.get("approval") or {}
    segments = overrides.get("segments") or {}
    proofs = overrides.get("proofs") or {}
    pain_sources = overrides.get("pain_sources") or {}

    # Suppress when the file exists but contains no active overrides AND mode
    # is the default. Operator visibility is the goal — empty noise isn't.
    has_any_override = bool(segments) or bool(proofs) or bool(pain_sources)
    has_non_default_mode = execution_mode != "normal"
    has_approval_state = bool(approval.get("required")) or bool(approval.get("expires_at"))
    if not (has_any_override or has_non_default_mode or has_approval_state):
        return []

    lines: list[str] = []
    lines.append("")
    lines.append("=" * 72)
    lines.append("OPERATOR OVERRIDES — CONTROL LAYER STATE")
    lines.append("=" * 72)
    lines.append(
        f"Updated: {overrides.get('updated_at') or 'never'}   "
        f"By: {overrides.get('updated_by') or 'n/a'}"
    )
    lines.append(
        f"Execution mode: {execution_mode}   "
        f"Delta multiplier: {multiplier:.2f}x"
    )

    # Approval gate
    appr_req = bool(approval.get("required"))
    appr_exp = approval.get("expires_at")
    appr_by = approval.get("last_approved_by")
    appr_at = approval.get("last_approved_at")
    appr_note = approval.get("note")
    if _opctl is not None:
        fresh = _opctl.is_approval_fresh(overrides)
    else:
        fresh = bool(appr_exp)  # crude fallback: presence implies fresh

    fresh_label = "FRESH" if fresh else ("STALE" if appr_exp else "NONE")
    lines.append(
        f"Approval: required={appr_req}   "
        f"status={fresh_label}   "
        f"expires_at={appr_exp or 'n/a'}"
    )
    if appr_at:
        line = f"           last approved by {appr_by or 'unknown'} at {appr_at}"
        if appr_note:
            line += f"  ({appr_note})"
        lines.append(line)
    lines.append("")

    # Segment overrides
    lines.append(f"SEGMENT OVERRIDES ({len(segments)})")
    lines.append("-" * 72)
    if not segments:
        lines.append("  (none)")
    else:
        # Sort by cell name for deterministic output
        for cell in sorted(segments.keys()):
            entry = segments[cell] or {}
            state = entry.get("force_state") or "n/a"
            reason = entry.get("reason") or ""
            by = entry.get("set_by") or "n/a"
            at = entry.get("set_at") or "n/a"
            line = f"  • {str(cell)[:30]:<30} state={state:<8} by={by} at={at}"
            lines.append(line)
            if reason:
                lines.append(f"      reason: {reason}")
    lines.append("")

    # Proof overrides — show locks separately for readability
    lines.append(f"PROOF OVERRIDES ({len(proofs)})")
    lines.append("-" * 72)
    if not proofs:
        lines.append("  (none)")
    else:
        for proof_id in sorted(proofs.keys()):
            entry = proofs[proof_id] or {}
            locked = bool(entry.get("locked"))
            forced = entry.get("force_status") or "n/a"
            reason = entry.get("reason") or ""
            by = entry.get("set_by") or "n/a"
            at = entry.get("set_at") or "n/a"
            lock_label = "LOCKED" if locked else "      "
            lines.append(
                f"  • {str(proof_id)[:24]:<24} {lock_label} "
                f"force={forced:<10} by={by} at={at}"
            )
            if reason:
                lines.append(f"      reason: {reason}")
    lines.append("")

    # Pain-source overrides
    lines.append(f"PAIN SOURCE OVERRIDES ({len(pain_sources)})")
    lines.append("-" * 72)
    if not pain_sources:
        lines.append("  (none)")
    else:
        for source in sorted(pain_sources.keys()):
            entry = pain_sources[source] or {}
            state = entry.get("force_state") or "n/a"
            reason = entry.get("reason") or ""
            by = entry.get("set_by") or "n/a"
            at = entry.get("set_at") or "n/a"
            line = f"  • {str(source)[:30]:<30} state={state:<8} by={by} at={at}"
            lines.append(line)
            if reason:
                lines.append(f"      reason: {reason}")
    lines.append("")

    return lines


def _summary_lines(report: dict, top_n: int = DEFAULT_TOP_N,
                   audit: dict | None = None,
                   overrides: dict | None = None) -> list[str]:
    lines: list[str] = []
    lines.append("=" * 72)
    lines.append("AI SALES OS — FEEDBACK REPORT")
    lines.append("=" * 72)
    lines.append(f"Generated at (aggregator): {report.get('generated_at', 'n/a')}")
    lines.append(f"Reporter run at:          {_iso_utc_now()}")
    lines.append(f"Window (days):            {report.get('window_days', 'n/a')}")
    lines.append(f"Schema:                   {report.get('schema_version', 'n/a')}")
    lines.append("")

    overall = (report.get("overall") or {})
    lines.append("OVERALL")
    lines.append("-" * 72)
    lines.append(f"  samples:            {overall.get('sample_size', 0)}")
    lines.append(f"  reply_rate:         {_format_rate(overall.get('reply_rate'))}")
    lines.append(f"  positive_reply:     {_format_rate(overall.get('positive_reply_rate'))}")
    lines.append(f"  meeting_rate:       {_format_rate(overall.get('meeting_rate'))}")
    lines.append(f"  bounce_rate:        {_format_rate(overall.get('bounce_rate'))}")
    lines.append(f"  open_rate:          {_format_rate(overall.get('open_rate'))}")
    lines.append(f"  engagement_coverage:{_format_rate(overall.get('engagement_coverage'))}")
    lines.append("")

    for dim_key, key_field, human_name in DIMENSIONS:
        dim_data = report.get(dim_key) or {}
        if not dim_data:
            continue
        rows = _render_dimension_rows(key_field, dim_data)
        met = [r for r in rows if r["min_samples_met"]]
        lines.append(f"TOP {top_n} — {human_name.upper()} (min_samples_met only)")
        lines.append("-" * 72)
        if not met:
            lines.append("  (no buckets met the minimum sample threshold — insufficient data)")
        else:
            for i, r in enumerate(met[:top_n], 1):
                lines.append(
                    f"  {i}. {str(r['key'])[:30]:<30} "
                    f"n={r['sample_size']:<5} "
                    f"reply={_format_rate(r['reply_rate'])} "
                    f"pos={_format_rate(r['positive_reply_rate'])} "
                    f"meet={_format_rate(r['meeting_rate'])} "
                    f"bnc={_format_rate(r['bounce_rate'])}"
                )
        lines.append("")

        lines.append(f"BOTTOM {top_n} — {human_name.upper()} (min_samples_met only)")
        lines.append("-" * 72)
        if not met:
            lines.append("  (no buckets met the minimum sample threshold — insufficient data)")
        else:
            bottom = list(reversed(met))[:top_n]
            for i, r in enumerate(bottom, 1):
                lines.append(
                    f"  {i}. {str(r['key'])[:30]:<30} "
                    f"n={r['sample_size']:<5} "
                    f"reply={_format_rate(r['reply_rate'])} "
                    f"pos={_format_rate(r['positive_reply_rate'])} "
                    f"meet={_format_rate(r['meeting_rate'])} "
                    f"bnc={_format_rate(r['bounce_rate'])}"
                )
        lines.append("")

    # Decision Activation Layer — ACTIONS TAKEN block (appended only if an
    # applier audit is available; reporter stays backward-compatible when run
    # before the applier has produced an audit).
    if audit:
        lines.extend(_actions_taken_lines(audit, top_n=top_n))

    # Operator Control Layer v1.0 — OPERATOR OVERRIDES block (appended only
    # if an active override or non-default execution mode/approval state
    # exists; reporter stays backward-compatible when no operator controls
    # have been engaged).
    if overrides:
        lines.extend(_operator_overrides_lines(overrides, top_n=top_n))

    lines.append("=" * 72)
    lines.append(f"Reporter version: {REPORTER_VERSION}")
    lines.append("=" * 72)
    return lines


# ---------------------------------------------------------------------------
# Public API: run()
# ---------------------------------------------------------------------------

def run(
    *,
    base_dir: Path | None = None,
    feedback_report_path: Path | None = None,
    reports_dir: Path | None = None,
    index_path: Path | None = None,
    history_dir: Path | None = None,
    overrides_path: Path | None = None,
    write_csv: bool = True,
    top_n: int = DEFAULT_TOP_N,
) -> dict:
    """
    Returns an index dict describing what was written. If write_csv=False,
    renders the summary to the returned dict under "summary" but writes
    nothing to disk.

    Reporter v1.1 also surfaces the live Operator Control Layer state from
    operator_overrides.json. The overrides section is hidden when no active
    overrides exist — no noise for routine runs.
    """
    root = base_dir or _project_root()
    feedback_report_path = feedback_report_path or (root / DEFAULT_FEEDBACK_REPORT_REL)
    reports_dir = reports_dir or (root / DEFAULT_REPORTS_DIR_REL)
    index_path = index_path or (root / DEFAULT_INDEX_REL)
    history_dir = history_dir or (root / DEFAULT_FEEDBACK_HISTORY_REL)
    overrides_path = overrides_path or (root / DEFAULT_OVERRIDES_REL)

    if not feedback_report_path.exists():
        raise FileNotFoundError(
            f"Feedback report not found at {feedback_report_path}. "
            f"Run feedback_aggregator.py first."
        )

    with open(feedback_report_path, "r", encoding="utf-8") as fh:
        report = json.load(fh)

    # Pull the latest applier audit (may be absent — reporter degrades gracefully)
    audit = _load_latest_audit(history_dir)

    # Pull live operator overrides state (may be absent — reporter renders
    # the OPERATOR OVERRIDES section only if at least one override is active).
    overrides: dict | None = None
    if _opctl is not None:
        try:
            overrides = _opctl.load_overrides(overrides_path)
        except Exception as e:
            logger.warning(f"Failed to load operator overrides from {overrides_path}: {e}")
            overrides = None

    summary_lines = _summary_lines(report, top_n=top_n, audit=audit, overrides=overrides)
    summary_text = "\n".join(summary_lines) + "\n"

    ts = _run_timestamp()
    run_dir = reports_dir / ts
    csv_files_written: list[dict] = []

    if write_csv:
        for dim_key, key_field, human_name in DIMENSIONS:
            dim_data = report.get(dim_key) or {}
            rows = _render_dimension_rows(key_field, dim_data)
            csv_text = _rows_to_csv(rows)
            csv_path = run_dir / f"{human_name}.csv"
            _atomic_write_text(csv_path, csv_text)
            csv_files_written.append({
                "dimension": human_name,
                "source_key": dim_key,
                "path": str(csv_path),
                "rows": len(rows),
            })
        # Also write the summary
        summary_path = run_dir / "summary.txt"
        _atomic_write_text(summary_path, summary_text)
    else:
        summary_path = None

    # Build a compact operator-overrides snapshot for the index. Keep it
    # small and structural — this is for downstream consumers (dashboards,
    # ops health checks) that want to know override state without parsing
    # the full JSON file.
    overrides_snapshot: dict | None = None
    if overrides:
        segments = overrides.get("segments") or {}
        proofs = overrides.get("proofs") or {}
        pain_sources = overrides.get("pain_sources") or {}
        approval = overrides.get("approval") or {}
        fresh = None
        if _opctl is not None:
            try:
                fresh = _opctl.is_approval_fresh(overrides)
            except Exception:
                fresh = None
        overrides_snapshot = {
            "source_path": str(overrides_path),
            "updated_at": overrides.get("updated_at"),
            "updated_by": overrides.get("updated_by"),
            "execution_mode": overrides.get("execution_mode") or "normal",
            "approval": {
                "required": bool(approval.get("required")),
                "fresh": fresh,
                "expires_at": approval.get("expires_at"),
                "last_approved_by": approval.get("last_approved_by"),
                "last_approved_at": approval.get("last_approved_at"),
            },
            "counts": {
                "segments": len(segments),
                "proofs": len(proofs),
                "proofs_locked": sum(
                    1 for v in proofs.values() if isinstance(v, dict) and v.get("locked")
                ),
                "pain_sources": len(pain_sources),
            },
        }

    index = {
        "schema_version": "1.0",
        "reporter_version": REPORTER_VERSION,
        "generated_at": _iso_utc_now(),
        "feedback_report_generated_at": report.get("generated_at"),
        "window_days": report.get("window_days"),
        "overall_samples": (report.get("overall") or {}).get("sample_size", 0),
        "run_dir": str(run_dir) if write_csv else None,
        "summary_path": str(summary_path) if summary_path else None,
        "csv_files": csv_files_written,
        "top_n": top_n,
        "decision_audit": {
            "source_path": (audit or {}).get("_source_path"),
            "applier_mode": (audit or {}).get("mode"),
            "run_at": (audit or {}).get("run_at"),
            "counts": ((audit or {}).get("decision_actions") or {}).get("counts"),
        } if audit else None,
        "operator_overrides": overrides_snapshot,
    }
    if write_csv:
        _atomic_write_json(index_path, index)

    # Always embed summary text for callers that want it in-memory
    index["summary_text"] = summary_text
    logger.info(
        f"reporter: wrote {len(csv_files_written)} CSV(s), top_n={top_n}, "
        f"dir={run_dir if write_csv else '(no-csv)'}"
    )
    return index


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

        # Synthetic feedback report mirroring real aggregator output shape.
        report = {
            "schema_version": "1.0",
            "generated_at": _iso_utc_now(),
            "window_days": 30,
            "min_samples_reporting": 15,
            "overall": {
                "sample_size": 100,
                "reply_rate": 0.25,
                "positive_reply_rate": 0.15,
                "meeting_rate": 0.10,
                "bounce_rate": 0.05,
                "open_rate": 0.40,
                "engagement_coverage": 0.98,
                "min_samples_met": True,
                "low_sample": False,
                "positive_layer_counts": {
                    "primary_ai_reply": 8,
                    "fallback_meeting_booked": 7,
                    "none": 85,
                },
            },
            "by_cell": {
                "banking:cfo": {
                    "sample_size": 20,
                    "reply_rate": 0.50, "positive_reply_rate": 0.40,
                    "meeting_rate": 0.20, "bounce_rate": 0.05, "open_rate": 0.60,
                    "min_samples_met": True, "low_sample": False,
                    "positive_layer_counts": {"primary_ai_reply": 5, "fallback_meeting_booked": 3, "none": 12},
                },
                "banking:legal": {
                    "sample_size": 18,
                    "reply_rate": 0.20, "positive_reply_rate": 0.05,
                    "meeting_rate": 0.02, "bounce_rate": 0.10, "open_rate": 0.30,
                    "min_samples_met": True, "low_sample": False,
                    "positive_layer_counts": {"primary_ai_reply_neutral": 3, "none": 15},
                },
                "retail:coo": {
                    "sample_size": 5,   # below threshold
                    "reply_rate": 0.00, "positive_reply_rate": 0.00,
                    "meeting_rate": 0.00, "bounce_rate": 1.00, "open_rate": 0.00,
                    "min_samples_met": False, "low_sample": True,
                    "positive_layer_counts": {"none": 5},
                },
            },
            "by_proof_id": {
                "PP-001": {
                    "sample_size": 25,
                    "reply_rate": 0.40, "positive_reply_rate": 0.30,
                    "meeting_rate": 0.15, "bounce_rate": 0.03, "open_rate": 0.55,
                    "min_samples_met": True, "low_sample": False,
                    "positive_layer_counts": {"primary_ai_reply": 5, "fallback_meeting_booked": 2, "none": 18},
                },
            },
            "by_pain_source": {
                "role_generic": {
                    "sample_size": 80,
                    "reply_rate": 0.25, "positive_reply_rate": 0.15,
                    "meeting_rate": 0.10, "bounce_rate": 0.05, "open_rate": 0.40,
                    "min_samples_met": True, "low_sample": False,
                    "positive_layer_counts": {"primary_ai_reply": 8, "fallback_meeting_booked": 4, "none": 68},
                },
                "account_specific": {
                    "sample_size": 12,   # below threshold
                    "reply_rate": 0.00, "positive_reply_rate": 0.00,
                    "meeting_rate": 0.00, "bounce_rate": 0.00, "open_rate": 0.00,
                    "min_samples_met": False, "low_sample": True,
                    "positive_layer_counts": {"none": 12},
                },
            },
            "by_trigger_source": {
                "industry_macro": {
                    "sample_size": 60,
                    "reply_rate": 0.30, "positive_reply_rate": 0.20,
                    "meeting_rate": 0.12, "bounce_rate": 0.04, "open_rate": 0.50,
                    "min_samples_met": True, "low_sample": False,
                    "positive_layer_counts": {"primary_ai_reply": 6, "fallback_meeting_booked": 6, "none": 48},
                },
            },
            "by_template_id": {
                "canonical_5_token_v1": {
                    "sample_size": 100,
                    "reply_rate": 0.25, "positive_reply_rate": 0.15,
                    "meeting_rate": 0.10, "bounce_rate": 0.05, "open_rate": 0.40,
                    "min_samples_met": True, "low_sample": False,
                    "positive_layer_counts": {},
                },
            },
            "by_language": {
                "en": {
                    "sample_size": 80,
                    "reply_rate": 0.25, "positive_reply_rate": 0.15,
                    "meeting_rate": 0.10, "bounce_rate": 0.05, "open_rate": 0.40,
                    "min_samples_met": True, "low_sample": False,
                    "positive_layer_counts": {},
                },
                "ar": {
                    "sample_size": 20,
                    "reply_rate": 0.25, "positive_reply_rate": 0.15,
                    "meeting_rate": 0.10, "bounce_rate": 0.05, "open_rate": 0.40,
                    "min_samples_met": True, "low_sample": False,
                    "positive_layer_counts": {},
                },
            },
            "by_status": {
                "rendered": {
                    "sample_size": 95,
                    "reply_rate": 0.26, "positive_reply_rate": 0.16,
                    "meeting_rate": 0.11, "bounce_rate": 0.05, "open_rate": 0.42,
                    "min_samples_met": True, "low_sample": False,
                    "positive_layer_counts": {},
                },
                "forced_en": {
                    "sample_size": 5,
                    "reply_rate": 0.00, "positive_reply_rate": 0.00,
                    "meeting_rate": 0.00, "bounce_rate": 0.00, "open_rate": 0.00,
                    "min_samples_met": False, "low_sample": True,
                    "positive_layer_counts": {},
                },
            },
            "by_tier": {
                "HOT": {
                    "sample_size": 30,
                    "reply_rate": 0.40, "positive_reply_rate": 0.30,
                    "meeting_rate": 0.20, "bounce_rate": 0.03, "open_rate": 0.60,
                    "min_samples_met": True, "low_sample": False,
                    "positive_layer_counts": {},
                },
                "WARM": {
                    "sample_size": 70,
                    "reply_rate": 0.20, "positive_reply_rate": 0.10,
                    "meeting_rate": 0.06, "bounce_rate": 0.06, "open_rate": 0.30,
                    "min_samples_met": True, "low_sample": False,
                    "positive_layer_counts": {},
                },
            },
        }
        feedback_path = root / DEFAULT_FEEDBACK_REPORT_REL
        feedback_path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write_json(feedback_path, report)

        # -------------------------------------------------------------------
        print("\n[1/9] runs with CSV writing")
        index = run(base_dir=root, write_csv=True, top_n=3)
        chk(index["reporter_version"] == REPORTER_VERSION, "version stamped")
        chk(index["run_dir"] is not None, "run_dir set")
        chk(len(index["csv_files"]) == len(DIMENSIONS), f"wrote {len(DIMENSIONS)} CSVs")

        # -------------------------------------------------------------------
        print("\n[2/9] all CSV files exist and parse")
        for f in index["csv_files"]:
            p = Path(f["path"])
            chk(p.exists(), f"{f['dimension']}.csv exists")
            with open(p, "r", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            chk(len(rows) == f["rows"], f"{f['dimension']}.csv row count matches index")
            if rows:
                chk(set(CSV_HEADERS).issubset(set(rows[0].keys())),
                    f"{f['dimension']}.csv headers include all required columns")

        # -------------------------------------------------------------------
        print("\n[3/9] summary.txt written with top/bottom blocks")
        summary_path = Path(index["summary_path"])
        chk(summary_path.exists(), "summary.txt exists")
        with open(summary_path, "r", encoding="utf-8") as fh:
            summary_txt = fh.read()
        chk("OVERALL" in summary_txt, "summary contains OVERALL block")
        chk("TOP 3 — SEGMENT" in summary_txt, "summary contains TOP 3 block")
        chk("BOTTOM 3 — SEGMENT" in summary_txt, "summary contains BOTTOM 3 block")
        chk("banking:cfo" in summary_txt, "summary mentions banking:cfo (strongest cell)")

        # -------------------------------------------------------------------
        print("\n[4/9] CSV sort order: top cell is banking:cfo, legal is bottom")
        segment_csv = [f for f in index["csv_files"] if f["dimension"] == "segment"][0]
        with open(segment_csv["path"], "r", encoding="utf-8") as fh:
            seg_rows = list(csv.DictReader(fh))
        chk(seg_rows[0]["key"] == "banking:cfo", f"first row is banking:cfo (got {seg_rows[0]['key']})")
        met_rows = [r for r in seg_rows if r["min_samples_met"].lower() == "true"]
        chk(met_rows[-1]["key"] == "banking:legal",
            f"last min_samples_met row is banking:legal (got {met_rows[-1]['key']})")

        # -------------------------------------------------------------------
        print("\n[5/9] below-threshold buckets appear in CSV but NOT in summary top/bottom")
        chk(any(r["key"] == "retail:coo" for r in seg_rows),
            "retail:coo appears in segment.csv despite low samples")
        # retail:coo has sample_size=5, low_sample=True. Top/bottom should exclude it.
        # banking:cfo and banking:legal should be in summary, retail:coo should NOT appear in top/bottom blocks
        top_blk_idx = summary_txt.find("TOP 3 — SEGMENT")
        bot_blk_idx = summary_txt.find("TOP 3 — PROOF")  # next block after bottom-segment
        seg_section = summary_txt[top_blk_idx:bot_blk_idx] if bot_blk_idx > top_blk_idx else summary_txt[top_blk_idx:]
        chk("retail:coo" not in seg_section,
            "retail:coo NOT in segment top/bottom summary (low sample filtered)")

        # -------------------------------------------------------------------
        print("\n[6/9] index.json written and readable")
        index_path = root / DEFAULT_INDEX_REL
        chk(index_path.exists(), "last_report_index.json exists")
        with open(index_path, "r", encoding="utf-8") as fh:
            idx_disk = json.load(fh)
        chk(len(idx_disk["csv_files"]) == len(DIMENSIONS), "index has all dimensions")
        chk(idx_disk["top_n"] == 3, "index records top_n=3")

        # -------------------------------------------------------------------
        print("\n[7/9] --no-csv mode returns summary without writing")
        # Use a fresh temp root so we can assert nothing was written
        with _tf.TemporaryDirectory() as td2:
            root2 = Path(td2)
            fb2 = root2 / DEFAULT_FEEDBACK_REPORT_REL
            fb2.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write_json(fb2, report)
            idx2 = run(base_dir=root2, write_csv=False, top_n=5)
            chk(idx2["run_dir"] is None, "run_dir is None in no-csv mode")
            chk(len(idx2["csv_files"]) == 0, "csv_files empty in no-csv mode")
            chk("summary_text" in idx2 and "OVERALL" in idx2["summary_text"],
                "summary_text returned in no-csv mode")
            chk(not (root2 / DEFAULT_REPORTS_DIR_REL).exists(),
                "reports/ dir NOT created in no-csv mode")
            chk(not (root2 / DEFAULT_INDEX_REL).exists(),
                "last_report_index.json NOT written in no-csv mode")

        # -------------------------------------------------------------------
        print("\n[8/9] ACTIONS TAKEN block rendered when an applier audit exists")
        # Synthesize a feedback_applier audit in feedback_history/
        history_dir = root / DEFAULT_FEEDBACK_HISTORY_REL
        history_dir.mkdir(parents=True, exist_ok=True)
        audit_payload = {
            "run_at": _iso_utc_now(),
            "mode": "dry-run",
            "decision_actions": {
                "thresholds": {
                    "top_n": 3,
                    "bottom_n": 3,
                    "pause_bounce_rate": 0.25,
                    "pain_confidence_gate": 0.40,
                    "min_samples_apply": 30,
                },
                "counts": {
                    "cells_total": 3,
                    "cells_eligible": 2,
                    "segments_boosted": 1,
                    "segments_reduced": 1,
                    "segments_paused": 0,
                    "proofs_promoted": 1,
                    "proofs_demoted": 1,
                    "proofs_insufficient": 0,
                    "pain_sources_gated": 1,
                },
                "segments_boosted": [{
                    "cell": "banking:cfo",
                    "sample_size": 40,
                    "reply_rate": 0.55,
                    "positive_reply_rate": 0.42,
                    "bounce_rate": 0.02,
                }],
                "segments_reduced": [{
                    "cell": "retail:marketing",
                    "sample_size": 35,
                    "reply_rate": 0.08,
                    "positive_reply_rate": 0.02,
                    "bounce_rate": 0.05,
                }],
                "segments_paused": [],
                "proofs_promoted": ["PP-001"],
                "proofs_demoted": ["PP-099"],
                "proofs_insufficient": [],
                "pain_sources_gated": [{
                    "pain_source": "account_specific",
                    "confidence": 0.18,
                    "threshold": 0.40,
                }],
            },
        }
        audit_path = history_dir / "run_20260419T000000Z.json"
        _atomic_write_json(audit_path, audit_payload)

        # Re-run reporter in no-csv mode to capture summary text
        idx_with_audit = run(base_dir=root, write_csv=False, top_n=3)
        summary_with_audit = idx_with_audit["summary_text"]
        chk("ACTIONS TAKEN — DECISION ACTIVATION LAYER" in summary_with_audit,
            "summary contains ACTIONS TAKEN header")
        chk("SEGMENTS BOOSTED" in summary_with_audit,
            "summary contains SEGMENTS BOOSTED section")
        chk("banking:cfo" in summary_with_audit,
            "boosted cell banking:cfo appears in summary")
        chk("SEGMENTS REDUCED" in summary_with_audit,
            "summary contains SEGMENTS REDUCED section")
        chk("retail:marketing" in summary_with_audit,
            "reduced cell retail:marketing appears in summary")
        chk("SEGMENTS PAUSED" in summary_with_audit,
            "summary contains SEGMENTS PAUSED section (even when empty)")
        chk("PROOF CHANGES" in summary_with_audit,
            "summary contains PROOF CHANGES section")
        chk("PP-001" in summary_with_audit and "PP-099" in summary_with_audit,
            "both promoted and demoted proof ids appear in summary")
        chk("PAIN SOURCES GATED" in summary_with_audit,
            "summary contains PAIN SOURCES GATED section")
        chk("account_specific" in summary_with_audit,
            "gated pain source account_specific appears in summary")
        chk(idx_with_audit.get("decision_audit") is not None,
            "index.decision_audit is populated")
        chk(idx_with_audit["decision_audit"]["applier_mode"] == "dry-run",
            "decision_audit.applier_mode captured")
        chk(idx_with_audit["decision_audit"]["counts"]["segments_boosted"] == 1,
            "decision_audit.counts.segments_boosted captured")

        # -------------------------------------------------------------------
        print("\n[9/9] ACTIONS TAKEN block absent when no audit exists")
        with _tf.TemporaryDirectory() as td3:
            root3 = Path(td3)
            fb3 = root3 / DEFAULT_FEEDBACK_REPORT_REL
            fb3.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write_json(fb3, report)
            # Deliberately do NOT create history_dir here
            idx_no_audit = run(base_dir=root3, write_csv=False, top_n=3)
            summary_no_audit = idx_no_audit["summary_text"]
            chk("ACTIONS TAKEN" not in summary_no_audit,
                "no ACTIONS TAKEN block when audit absent (backwards-compat)")
            chk("OVERALL" in summary_no_audit,
                "regular OVERALL block still present without audit")
            chk(idx_no_audit.get("decision_audit") is None,
                "index.decision_audit is None when no audit found")

        # Also verify the latest-audit selection logic by writing a second, newer audit
        print("       + sub-check: newest audit by mtime wins when multiple exist")
        import time as _time
        _time.sleep(1.1)  # ensure mtime strictly newer
        newer_audit = json.loads(json.dumps(audit_payload))  # deep copy
        newer_audit["mode"] = "execute"
        newer_audit["decision_actions"]["counts"]["segments_boosted"] = 2
        newer_audit_path = history_dir / "run_20260420T000000Z.json"
        _atomic_write_json(newer_audit_path, newer_audit)
        idx_newest = run(base_dir=root, write_csv=False, top_n=3)
        chk(idx_newest["decision_audit"]["applier_mode"] == "execute",
            "newest audit picked up (mode=execute)")
        chk(idx_newest["decision_audit"]["counts"]["segments_boosted"] == 2,
            "newest audit counts reflected in index")

    print("\n" + ("SELF-TEST PASSED: all checks green" if failures == 0 else f"SELF-TEST FAILED: {failures} failures"))
    return 0 if failures == 0 else 1


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _main() -> int:
    ap = argparse.ArgumentParser(description="Render a human-readable feedback report (CSV + summary).")
    ap.add_argument("--no-csv", action="store_true", help="Print summary to stdout only; skip CSV writing.")
    ap.add_argument("--top-n", type=int, default=DEFAULT_TOP_N, help="Top/bottom ranking size (default 5).")
    ap.add_argument("--base-dir", type=str, default=None, help="Override project root.")
    ap.add_argument("--self-test", action="store_true", help="Run self-test and exit.")
    args = ap.parse_args()

    if args.self_test:
        return _self_test()

    base = Path(args.base_dir).resolve() if args.base_dir else None
    try:
        index = run(base_dir=base, write_csv=not args.no_csv, top_n=args.top_n)
    except FileNotFoundError as e:
        logger.error(str(e))
        return 2

    # Print summary to stdout so the operator can read it immediately
    print(index["summary_text"])
    if index["run_dir"]:
        print(f"CSV dir:   {index['run_dir']}")
        print(f"index:     {Path(index['run_dir']).parent.parent / 'last_report_index.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
