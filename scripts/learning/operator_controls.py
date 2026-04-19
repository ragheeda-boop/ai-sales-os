"""
AI Sales OS — Learning: Operator Controls v1.0
===============================================

Small, dependency-free layer that lets a human operator *supervise* the
Decision Activation Layer without rewriting it. Covers five control axes:

    1. Segment Control       — force-enable / force-disable / lock a cell
                               (e.g. "banking:cfo")
    2. Proof Control         — lock / force-promote / force-demote / disable
                               a proof_point by id (e.g. "PP-001")
    3. Pain Control          — force-enable / force-block a pain source
                               (e.g. "role_generic")
    4. Execution Control     — safe / normal / aggressive mode + approve /
                               reject gating for feedback_applier --apply
    5. Visibility            — `status` command prints all decisions, all
                               overrides, and all locked states

Scope (per user directive 2026-04-19):
--------------------------------------
    • No new heavy modules. Only this file + a single JSON state file
      (data/learning/operator_overrides.json).
    • Minimal additions to existing consumers:
        – feedback_applier.py : read overrides, filter decision_actions,
          apply execution_mode delta-scaling, enforce approval gate
        – feedback_reporter.py: emit OPERATOR OVERRIDES section
        – message_composer.py : honour proof + pain overrides at render
    • Integrates with the existing feedback + applier system. No daemons,
      no schedulers, no HTTP.

State file shape (data/learning/operator_overrides.json):
---------------------------------------------------------
    {
      "schema_version": "1.0",
      "updated_at": "iso8601",
      "updated_by": "string",
      "execution_mode": "safe"|"normal"|"aggressive",
      "approval": {
          "required": bool,
          "last_approved_at": "iso8601"|null,
          "last_approved_by": "string"|null,
          "expires_at": "iso8601"|null,
          "note": "string"|null
      },
      "segments":      {<cell>:     {force_state, reason, set_by, set_at}},
      "proofs":        {<proof_id>: {locked, force_status, reason, set_by, set_at}},
      "pain_sources":  {<source>:   {force_state, reason, set_by, set_at}}
    }

CLI:
    python operator_controls.py status
    python operator_controls.py mode safe|normal|aggressive
    python operator_controls.py segment banking:cfo enabled --reason "priority Q2" --by ragheed
    python operator_controls.py proof PP-003 lock --reason "hero proof" --by ragheed
    python operator_controls.py pain role_generic enabled --reason "cold start" --by ragheed
    python operator_controls.py approval require
    python operator_controls.py approve --expires-hours 24 --by ragheed --note "go for it"
    python operator_controls.py --self-test
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

CONTROLS_VERSION = "1.0"
SCHEMA_VERSION = "1.0"

# Relative to project root
DEFAULT_OVERRIDES_REL = Path("data/learning/operator_overrides.json")

# Execution mode → multiplier on MAX_DELTA_PER_RUN inside feedback_applier.
# Consumer reads these directly, does not import from applier.
MODE_DELTA_MULTIPLIERS = {
    "safe": 0.5,
    "normal": 1.0,
    "aggressive": 2.0,
}
VALID_MODES = tuple(MODE_DELTA_MULTIPLIERS.keys())

# Valid values for each axis
VALID_SEGMENT_STATES = ("enabled", "disabled", "locked")
VALID_PROOF_STATUSES = ("promoted", "neutral", "demoted", "disabled")
VALID_PAIN_STATES = ("enabled", "blocked")

# Default approval expiry (used when no --expires-hours is passed).
DEFAULT_APPROVAL_EXPIRY_HOURS = 24


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logger = logging.getLogger("operator_controls")
if not logger.handlers:
    h = logging.StreamHandler()
    h.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    logger.addHandler(h)
logger.setLevel(logging.INFO)


# ---------------------------------------------------------------------------
# Path + I/O helpers
# ---------------------------------------------------------------------------

def _project_root() -> Path:
    """Walk up from this file to the AI Sales OS project root (has CLAUDE.md + data/)."""
    p = Path(__file__).resolve()
    while p.parent != p:
        if (p / "CLAUDE.md").exists() and (p / "data").exists():
            return p
        p = p.parent
    return Path(__file__).resolve().parents[2]


def default_overrides_path(base_dir: Path | None = None) -> Path:
    return (base_dir or _project_root()) / DEFAULT_OVERRIDES_REL


def _iso_utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        # Handle trailing Z
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (TypeError, ValueError):
        return None


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".ovr_", suffix=".tmp", dir=str(path.parent))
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


def _empty_overrides() -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "updated_at": None,
        "updated_by": None,
        "execution_mode": "normal",
        "approval": {
            "required": False,
            "last_approved_at": None,
            "last_approved_by": None,
            "expires_at": None,
            "note": None,
        },
        "segments": {},
        "proofs": {},
        "pain_sources": {},
    }


def load_overrides(path: Path | None = None, *, base_dir: Path | None = None) -> dict:
    """Load overrides from disk. Returns an empty-but-valid doc if file missing.

    Always normalises missing keys — callers may safely read any top-level
    field without KeyError.
    """
    p = path or default_overrides_path(base_dir=base_dir)
    if not p.exists():
        return _empty_overrides()
    try:
        with open(p, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, json.JSONDecodeError) as e:
        logger.warning(f"operator_overrides unreadable ({e}); using empty defaults")
        return _empty_overrides()
    if not isinstance(doc, dict):
        logger.warning("operator_overrides not a dict; using empty defaults")
        return _empty_overrides()

    # Normalise — fill in any missing top-level fields from the empty template.
    base = _empty_overrides()
    for k, v in base.items():
        doc.setdefault(k, v)
    if not isinstance(doc.get("approval"), dict):
        doc["approval"] = base["approval"]
    else:
        for ak, av in base["approval"].items():
            doc["approval"].setdefault(ak, av)
    for section in ("segments", "proofs", "pain_sources"):
        if not isinstance(doc.get(section), dict):
            doc[section] = {}
    if doc.get("execution_mode") not in VALID_MODES:
        doc["execution_mode"] = "normal"
    return doc


def save_overrides(
    overrides: dict,
    path: Path | None = None,
    *,
    base_dir: Path | None = None,
    updated_by: str | None = None,
) -> Path:
    """Stamp + write. Returns the path written."""
    p = path or default_overrides_path(base_dir=base_dir)
    overrides = dict(overrides)  # shallow copy
    overrides["schema_version"] = SCHEMA_VERSION
    overrides["updated_at"] = _iso_utc_now()
    if updated_by:
        overrides["updated_by"] = updated_by
    _atomic_write_json(p, overrides)
    return p


def ensure_overrides_file(path: Path | None = None, *, base_dir: Path | None = None) -> Path:
    """Ensure the overrides file exists on disk with an empty-but-valid shape.
    Safe to call repeatedly — will NOT overwrite an existing file."""
    p = path or default_overrides_path(base_dir=base_dir)
    if p.exists():
        return p
    _atomic_write_json(p, _empty_overrides())
    return p


# ---------------------------------------------------------------------------
# Section mutators (pure: take overrides dict, return updated overrides dict)
# ---------------------------------------------------------------------------

def _stamp(reason: str | None, by: str | None) -> dict:
    return {
        "reason": reason or "",
        "set_by": by or "",
        "set_at": _iso_utc_now(),
    }


def segment_override(
    overrides: dict,
    cell: str,
    state: str | None,
    *,
    reason: str | None = None,
    by: str | None = None,
) -> dict:
    """Set the override on a segment cell (e.g. "banking:cfo").

    state in {"enabled","disabled","locked"} — pass None or "clear" to remove.
    """
    if not cell:
        raise ValueError("segment_override: cell is required")
    section = overrides.setdefault("segments", {})
    if state is None or state == "clear":
        section.pop(cell, None)
        return overrides
    if state not in VALID_SEGMENT_STATES:
        raise ValueError(f"segment_override: invalid state '{state}', expected {VALID_SEGMENT_STATES}")
    section[cell] = {"force_state": state, **_stamp(reason, by)}
    return overrides


def proof_override(
    overrides: dict,
    proof_id: str,
    action: str | None,
    *,
    reason: str | None = None,
    by: str | None = None,
) -> dict:
    """Set an override on a proof_point.

    action values:
        "lock"       → {locked: true, force_status: <keep>}
        "unlock"     → {locked: false, force_status: <keep>}
        "promote"    → force_status = "promoted"
        "demote"     → force_status = "demoted"
        "disable"    → force_status = "disabled"
        "neutral"    → force_status = "neutral"
        "clear"|None → remove override entirely
    """
    if not proof_id:
        raise ValueError("proof_override: proof_id is required")
    section = overrides.setdefault("proofs", {})

    if action is None or action == "clear":
        section.pop(proof_id, None)
        return overrides

    current = section.get(proof_id) or {"locked": False, "force_status": None}
    stamp = _stamp(reason, by)

    if action == "lock":
        current["locked"] = True
    elif action == "unlock":
        current["locked"] = False
    elif action in ("promote", "demote", "disable", "neutral"):
        current["force_status"] = {"promote": "promoted", "demote": "demoted",
                                   "disable": "disabled", "neutral": "neutral"}[action]
    else:
        raise ValueError(
            f"proof_override: invalid action '{action}', "
            f"expected lock|unlock|promote|demote|disable|neutral|clear"
        )

    current.setdefault("locked", False)
    current.setdefault("force_status", None)
    current.update(stamp)
    section[proof_id] = current
    return overrides


def pain_override(
    overrides: dict,
    source: str,
    state: str | None,
    *,
    reason: str | None = None,
    by: str | None = None,
) -> dict:
    """Set an override on a pain source (e.g. "role_generic", "account_specific").

    state in {"enabled","blocked"} — pass None or "clear" to remove.
    """
    if not source:
        raise ValueError("pain_override: source is required")
    section = overrides.setdefault("pain_sources", {})
    if state is None or state == "clear":
        section.pop(source, None)
        return overrides
    if state not in VALID_PAIN_STATES:
        raise ValueError(f"pain_override: invalid state '{state}', expected {VALID_PAIN_STATES}")
    section[source] = {"force_state": state, **_stamp(reason, by)}
    return overrides


def set_mode(overrides: dict, mode: str) -> dict:
    if mode not in VALID_MODES:
        raise ValueError(f"set_mode: invalid mode '{mode}', expected {VALID_MODES}")
    overrides["execution_mode"] = mode
    return overrides


def set_approval_required(overrides: dict, required: bool) -> dict:
    approval = overrides.setdefault("approval", {})
    approval["required"] = bool(required)
    return overrides


def grant_approval(
    overrides: dict,
    *,
    by: str | None = None,
    expires_hours: float | None = None,
    note: str | None = None,
) -> dict:
    """Grant a time-limited approval for the next feedback_applier --apply run.

    If `approval.required` is False, grant still writes a record (audit), but
    it will never actually block anything.
    """
    approval = overrides.setdefault("approval", {})
    now = datetime.now(timezone.utc)
    hours = float(expires_hours) if expires_hours is not None else DEFAULT_APPROVAL_EXPIRY_HOURS
    approval["last_approved_at"] = now.isoformat(timespec="seconds")
    approval["last_approved_by"] = by or ""
    approval["expires_at"] = (now + timedelta(hours=hours)).isoformat(timespec="seconds")
    approval["note"] = note or ""
    return overrides


def consume_approval(overrides: dict) -> dict:
    """Expire the current approval after a successful apply — forces operator
    to re-approve for the next run. We clear last_approved_at to signal
    'already consumed'; the audit trail remains via set_at history in
    downstream logs."""
    approval = overrides.setdefault("approval", {})
    approval["expires_at"] = None  # force any future is_approval_fresh() to false
    return overrides


def is_approval_fresh(overrides: dict, *, now: datetime | None = None) -> bool:
    """Is an approval currently active (i.e. expires_at > now)?

    If approval.required is False, this function is meaningless — callers
    should only gate on it when approval.required is True.
    """
    approval = (overrides or {}).get("approval") or {}
    exp = _parse_iso(approval.get("expires_at"))
    if exp is None:
        return False
    now = now or datetime.now(timezone.utc)
    return exp > now


# ---------------------------------------------------------------------------
# Read-only accessors (used by applier / composer / reporter patches)
# ---------------------------------------------------------------------------

def segment_force_state(overrides: dict, cell: str) -> str | None:
    entry = (overrides.get("segments") or {}).get(cell) or {}
    state = entry.get("force_state")
    return state if state in VALID_SEGMENT_STATES else None


def proof_force_status(overrides: dict, proof_id: str) -> str | None:
    entry = (overrides.get("proofs") or {}).get(proof_id) or {}
    status = entry.get("force_status")
    return status if status in VALID_PROOF_STATUSES else None


def proof_is_locked(overrides: dict, proof_id: str) -> bool:
    entry = (overrides.get("proofs") or {}).get(proof_id) or {}
    return bool(entry.get("locked"))


def pain_force_state(overrides: dict, source: str) -> str | None:
    entry = (overrides.get("pain_sources") or {}).get(source) or {}
    state = entry.get("force_state")
    return state if state in VALID_PAIN_STATES else None


def execution_mode(overrides: dict) -> str:
    mode = (overrides or {}).get("execution_mode")
    return mode if mode in VALID_MODES else "normal"


def mode_delta_multiplier(overrides: dict) -> float:
    return MODE_DELTA_MULTIPLIERS.get(execution_mode(overrides), 1.0)


# ---------------------------------------------------------------------------
# Decision Actions filter — used by feedback_applier + feedback_reporter
# ---------------------------------------------------------------------------

def filter_decision_actions(
    decision_actions: dict,
    overrides: dict,
) -> dict:
    """Apply operator overrides to a `decision_actions` block produced by
    feedback_applier._build_decision_actions. Returns a NEW dict — does not
    mutate the input. Adds an `operator_overrides_applied` audit block so
    consumers (reporter) can render the full picture.

    Rules:
      SEGMENTS:
        • force_state='enabled' : remove cell from segments_paused + segments_reduced
        • force_state='disabled': move cell into segments_paused (add if absent),
                                  remove from segments_boosted + segments_reduced
        • force_state='locked'  : leave current lists untouched but mark the cell
                                  in operator_overrides_applied.segments_locked so
                                  the volume_planner freezes allocation
      PROOFS:
        • force_status='promoted' : ensure proof_id in proofs_promoted,
                                    remove from proofs_demoted / _insufficient
        • force_status='demoted'  : ensure proof_id in proofs_demoted,
                                    remove from proofs_promoted
        • force_status='disabled' : add to proofs_disabled (new list), remove
                                    from promoted + demoted
        • force_status='neutral'  : remove proof_id from all three lists
        • locked=True             : mark in operator_overrides_applied.proofs_locked
                                    (applier respects the lock and skips the plan)
      PAIN SOURCES:
        • force_state='enabled'   : remove from pain_sources_gated entries
        • force_state='blocked'   : add synthetic entry {pain_source, forced:true}
    """
    da = dict(decision_actions or {})
    # Deep-copy the lists we're going to mutate
    segments_boosted = list(da.get("segments_boosted") or [])
    segments_reduced = list(da.get("segments_reduced") or [])
    segments_paused = list(da.get("segments_paused") or [])
    proofs_promoted: list[str] = list(da.get("proofs_promoted") or [])
    proofs_demoted: list[str] = list(da.get("proofs_demoted") or [])
    proofs_insufficient: list[str] = list(da.get("proofs_insufficient") or [])
    proofs_disabled: list[str] = list(da.get("proofs_disabled") or [])
    pain_sources_gated: list[dict] = list(da.get("pain_sources_gated") or [])

    def _cell_of(entry: Any) -> str | None:
        if isinstance(entry, dict):
            return entry.get("cell")
        return None

    def _remove_cell(lst: list, cell: str) -> list:
        return [e for e in lst if _cell_of(e) != cell]

    def _has_cell(lst: list, cell: str) -> bool:
        return any(_cell_of(e) == cell for e in lst)

    audit: dict = {
        "segments_force_enabled": [],
        "segments_force_disabled": [],
        "segments_locked": [],
        "proofs_force_promoted": [],
        "proofs_force_demoted": [],
        "proofs_force_disabled": [],
        "proofs_force_neutral": [],
        "proofs_locked": [],
        "pain_force_enabled": [],
        "pain_force_blocked": [],
        "execution_mode": execution_mode(overrides),
        "approval": {
            "required": bool((overrides.get("approval") or {}).get("required", False)),
            "fresh": is_approval_fresh(overrides),
        },
    }

    # --- Segments
    for cell, entry in (overrides.get("segments") or {}).items():
        state = entry.get("force_state")
        if state == "enabled":
            segments_paused = _remove_cell(segments_paused, cell)
            segments_reduced = _remove_cell(segments_reduced, cell)
            audit["segments_force_enabled"].append(cell)
        elif state == "disabled":
            # Remove from boosted/reduced, ensure present in paused.
            segments_boosted = _remove_cell(segments_boosted, cell)
            segments_reduced = _remove_cell(segments_reduced, cell)
            if not _has_cell(segments_paused, cell):
                segments_paused.append({"cell": cell, "forced": True})
            audit["segments_force_disabled"].append(cell)
        elif state == "locked":
            audit["segments_locked"].append(cell)

    # --- Proofs
    for proof_id, entry in (overrides.get("proofs") or {}).items():
        if entry.get("locked"):
            audit["proofs_locked"].append(proof_id)
        forced = entry.get("force_status")
        if forced == "promoted":
            if proof_id in proofs_demoted:
                proofs_demoted.remove(proof_id)
            if proof_id in proofs_insufficient:
                proofs_insufficient.remove(proof_id)
            if proof_id in proofs_disabled:
                proofs_disabled.remove(proof_id)
            if proof_id not in proofs_promoted:
                proofs_promoted.append(proof_id)
            audit["proofs_force_promoted"].append(proof_id)
        elif forced == "demoted":
            if proof_id in proofs_promoted:
                proofs_promoted.remove(proof_id)
            if proof_id in proofs_insufficient:
                proofs_insufficient.remove(proof_id)
            if proof_id in proofs_disabled:
                proofs_disabled.remove(proof_id)
            if proof_id not in proofs_demoted:
                proofs_demoted.append(proof_id)
            audit["proofs_force_demoted"].append(proof_id)
        elif forced == "disabled":
            if proof_id in proofs_promoted:
                proofs_promoted.remove(proof_id)
            if proof_id in proofs_demoted:
                proofs_demoted.remove(proof_id)
            if proof_id in proofs_insufficient:
                proofs_insufficient.remove(proof_id)
            if proof_id not in proofs_disabled:
                proofs_disabled.append(proof_id)
            audit["proofs_force_disabled"].append(proof_id)
        elif forced == "neutral":
            if proof_id in proofs_promoted:
                proofs_promoted.remove(proof_id)
            if proof_id in proofs_demoted:
                proofs_demoted.remove(proof_id)
            if proof_id in proofs_insufficient:
                proofs_insufficient.remove(proof_id)
            audit["proofs_force_neutral"].append(proof_id)

    # --- Pain sources
    for source, entry in (overrides.get("pain_sources") or {}).items():
        state = entry.get("force_state")
        if state == "enabled":
            pain_sources_gated = [
                e for e in pain_sources_gated
                if (e.get("pain_source") if isinstance(e, dict) else None) != source
            ]
            audit["pain_force_enabled"].append(source)
        elif state == "blocked":
            if not any(isinstance(e, dict) and e.get("pain_source") == source for e in pain_sources_gated):
                pain_sources_gated.append({"pain_source": source, "forced": True})
            audit["pain_force_blocked"].append(source)

    da["segments_boosted"] = segments_boosted
    da["segments_reduced"] = segments_reduced
    da["segments_paused"] = segments_paused
    da["proofs_promoted"] = proofs_promoted
    da["proofs_demoted"] = proofs_demoted
    da["proofs_insufficient"] = proofs_insufficient
    da["proofs_disabled"] = proofs_disabled
    da["pain_sources_gated"] = pain_sources_gated

    # Refresh counts if they were present in the original
    if "counts" in da and isinstance(da.get("counts"), dict):
        da["counts"] = {
            **da["counts"],
            "segments_boosted": len(segments_boosted),
            "segments_reduced": len(segments_reduced),
            "segments_paused": len(segments_paused),
            "proofs_promoted": len(proofs_promoted),
            "proofs_demoted": len(proofs_demoted),
            "proofs_insufficient": len(proofs_insufficient),
            "proofs_disabled": len(proofs_disabled),
            "pain_sources_gated": len(pain_sources_gated),
        }

    da["operator_overrides_applied"] = audit
    return da


# ---------------------------------------------------------------------------
# Visibility / status report
# ---------------------------------------------------------------------------

def status_report(overrides: dict) -> str:
    """Human-readable status string. Used by `operator_controls.py status` and
    by feedback_reporter when emitting OPERATOR OVERRIDES."""
    lines: list[str] = []
    lines.append(f"Operator Overrides v{CONTROLS_VERSION}")
    lines.append(f"  schema_version : {overrides.get('schema_version')}")
    lines.append(f"  updated_at     : {overrides.get('updated_at')}")
    lines.append(f"  updated_by     : {overrides.get('updated_by')}")
    mode = execution_mode(overrides)
    lines.append(f"  execution_mode : {mode}  (delta x{MODE_DELTA_MULTIPLIERS[mode]})")

    approval = overrides.get("approval") or {}
    lines.append("  approval:")
    lines.append(f"    required          : {bool(approval.get('required'))}")
    lines.append(f"    last_approved_at  : {approval.get('last_approved_at')}")
    lines.append(f"    last_approved_by  : {approval.get('last_approved_by')}")
    lines.append(f"    expires_at        : {approval.get('expires_at')}")
    lines.append(f"    fresh             : {is_approval_fresh(overrides)}")
    if approval.get("note"):
        lines.append(f"    note              : {approval.get('note')}")

    segments = overrides.get("segments") or {}
    lines.append(f"  segments ({len(segments)}):")
    for cell in sorted(segments.keys()):
        entry = segments[cell] or {}
        lines.append(
            f"    {cell:30s} force_state={entry.get('force_state') or '-':>10s}"
            f"  by={entry.get('set_by') or '-':>12s}"
            f"  at={entry.get('set_at') or '-'}"
        )
        if entry.get("reason"):
            lines.append(f"      reason: {entry.get('reason')}")

    proofs = overrides.get("proofs") or {}
    lines.append(f"  proofs ({len(proofs)}):")
    for pid in sorted(proofs.keys()):
        entry = proofs[pid] or {}
        lines.append(
            f"    {pid:30s} locked={str(bool(entry.get('locked'))):>5s}"
            f"  force_status={entry.get('force_status') or '-':>10s}"
            f"  by={entry.get('set_by') or '-':>12s}"
        )
        if entry.get("reason"):
            lines.append(f"      reason: {entry.get('reason')}")

    pains = overrides.get("pain_sources") or {}
    lines.append(f"  pain_sources ({len(pains)}):")
    for src in sorted(pains.keys()):
        entry = pains[src] or {}
        lines.append(
            f"    {src:30s} force_state={entry.get('force_state') or '-':>10s}"
            f"  by={entry.get('set_by') or '-':>12s}"
            f"  at={entry.get('set_at') or '-'}"
        )
        if entry.get("reason"):
            lines.append(f"      reason: {entry.get('reason')}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _cli_status(args: argparse.Namespace) -> int:
    path = default_overrides_path()
    doc = load_overrides(path)
    print(status_report(doc))
    print(f"\n  path: {path}")
    return 0


def _cli_mode(args: argparse.Namespace) -> int:
    doc = load_overrides()
    set_mode(doc, args.mode)
    save_overrides(doc, updated_by=args.by)
    print(f"execution_mode = {args.mode} (delta x{MODE_DELTA_MULTIPLIERS[args.mode]})")
    return 0


def _cli_segment(args: argparse.Namespace) -> int:
    doc = load_overrides()
    segment_override(doc, args.cell, args.state, reason=args.reason, by=args.by)
    save_overrides(doc, updated_by=args.by)
    state_repr = "clear" if args.state in (None, "clear") else args.state
    print(f"segments[{args.cell}] = {state_repr}")
    return 0


def _cli_proof(args: argparse.Namespace) -> int:
    doc = load_overrides()
    proof_override(doc, args.proof_id, args.action, reason=args.reason, by=args.by)
    save_overrides(doc, updated_by=args.by)
    print(f"proofs[{args.proof_id}] {args.action}")
    return 0


def _cli_pain(args: argparse.Namespace) -> int:
    doc = load_overrides()
    pain_override(doc, args.source, args.state, reason=args.reason, by=args.by)
    save_overrides(doc, updated_by=args.by)
    state_repr = "clear" if args.state in (None, "clear") else args.state
    print(f"pain_sources[{args.source}] = {state_repr}")
    return 0


def _cli_approval(args: argparse.Namespace) -> int:
    doc = load_overrides()
    required = True if args.flag == "require" else False
    set_approval_required(doc, required)
    save_overrides(doc, updated_by=args.by)
    print(f"approval.required = {required}")
    return 0


def _cli_approve(args: argparse.Namespace) -> int:
    doc = load_overrides()
    grant_approval(doc, by=args.by, expires_hours=args.expires_hours, note=args.note)
    save_overrides(doc, updated_by=args.by)
    ap = doc.get("approval") or {}
    print(
        f"approval granted by={ap.get('last_approved_by')!r} "
        f"expires_at={ap.get('expires_at')} fresh={is_approval_fresh(doc)}"
    )
    return 0


def _cli_revoke(args: argparse.Namespace) -> int:
    doc = load_overrides()
    consume_approval(doc)
    save_overrides(doc, updated_by=args.by)
    print("approval revoked (expires_at cleared)")
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="operator_controls", description=__doc__.splitlines()[0])
    p.add_argument("--self-test", action="store_true", help="Run internal self-test suite")
    sub = p.add_subparsers(dest="cmd")

    # status
    p_status = sub.add_parser("status", help="Show all overrides and decision state")
    p_status.set_defaults(func=_cli_status)

    # mode
    p_mode = sub.add_parser("mode", help="Set execution_mode (safe|normal|aggressive)")
    p_mode.add_argument("mode", choices=list(VALID_MODES))
    p_mode.add_argument("--by", default=os.environ.get("USER", ""))
    p_mode.set_defaults(func=_cli_mode)

    # segment
    p_seg = sub.add_parser("segment", help="Force-enable / disable / lock a segment cell")
    p_seg.add_argument("cell", help='Segment cell, e.g. "banking:cfo"')
    p_seg.add_argument(
        "state",
        choices=list(VALID_SEGMENT_STATES) + ["clear"],
        help="enabled | disabled | locked | clear",
    )
    p_seg.add_argument("--reason", default=None)
    p_seg.add_argument("--by", default=os.environ.get("USER", ""))
    p_seg.set_defaults(func=_cli_segment)

    # proof
    p_proof = sub.add_parser("proof", help="Lock / promote / demote / disable a proof")
    p_proof.add_argument("proof_id", help='Proof id, e.g. "PP-003"')
    p_proof.add_argument(
        "action",
        choices=["lock", "unlock", "promote", "demote", "disable", "neutral", "clear"],
    )
    p_proof.add_argument("--reason", default=None)
    p_proof.add_argument("--by", default=os.environ.get("USER", ""))
    p_proof.set_defaults(func=_cli_proof)

    # pain
    p_pain = sub.add_parser("pain", help="Force-enable / block a pain source")
    p_pain.add_argument("source", help='Pain source, e.g. "role_generic"')
    p_pain.add_argument(
        "state",
        choices=list(VALID_PAIN_STATES) + ["clear"],
        help="enabled | blocked | clear",
    )
    p_pain.add_argument("--reason", default=None)
    p_pain.add_argument("--by", default=os.environ.get("USER", ""))
    p_pain.set_defaults(func=_cli_pain)

    # approval (toggle required on/off)
    p_appr_req = sub.add_parser("approval", help="Require or un-require approval for --apply")
    p_appr_req.add_argument("flag", choices=["require", "unrequire"])
    p_appr_req.add_argument("--by", default=os.environ.get("USER", ""))
    p_appr_req.set_defaults(func=_cli_approval)

    # approve (grant fresh approval)
    p_appr = sub.add_parser("approve", help="Grant an approval for the next --apply run")
    p_appr.add_argument("--expires-hours", type=float, default=None)
    p_appr.add_argument("--by", default=os.environ.get("USER", ""))
    p_appr.add_argument("--note", default=None)
    p_appr.set_defaults(func=_cli_approve)

    # revoke
    p_rev = sub.add_parser("revoke", help="Clear the current approval")
    p_rev.add_argument("--by", default=os.environ.get("USER", ""))
    p_rev.set_defaults(func=_cli_revoke)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    if args.self_test:
        return _self_test()
    if not getattr(args, "cmd", None):
        parser.print_help()
        return 2
    return args.func(args)


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------

def _self_test() -> int:
    failures = 0

    def chk(cond: bool, msg: str):
        nonlocal failures
        if cond:
            print(f"  ok   — {msg}")
        else:
            failures += 1
            print(f"  FAIL — {msg}")

    print("operator_controls self-test")

    # --- 1. empty load + normalisation
    doc = _empty_overrides()
    chk(doc["execution_mode"] == "normal", "empty mode defaults to normal")
    chk(doc["approval"]["required"] is False, "empty approval.required is false")
    chk(is_approval_fresh(doc) is False, "empty approval is not fresh")

    # --- 2. segment overrides
    segment_override(doc, "banking:cfo", "enabled", reason="priority Q2", by="ragheed")
    chk(segment_force_state(doc, "banking:cfo") == "enabled", "segment enabled")
    segment_override(doc, "retail:ceo", "disabled", reason="low fit")
    chk(segment_force_state(doc, "retail:ceo") == "disabled", "segment disabled")
    segment_override(doc, "industrial:coo", "locked")
    chk(segment_force_state(doc, "industrial:coo") == "locked", "segment locked")
    segment_override(doc, "retail:ceo", "clear")
    chk(segment_force_state(doc, "retail:ceo") is None, "segment cleared")

    # --- 3. proof overrides
    proof_override(doc, "PP-001", "lock", by="ragheed")
    chk(proof_is_locked(doc, "PP-001") is True, "proof PP-001 locked")
    proof_override(doc, "PP-002", "promote", by="ragheed")
    chk(proof_force_status(doc, "PP-002") == "promoted", "proof PP-002 force-promoted")
    proof_override(doc, "PP-003", "demote")
    chk(proof_force_status(doc, "PP-003") == "demoted", "proof PP-003 force-demoted")
    proof_override(doc, "PP-004", "disable")
    chk(proof_force_status(doc, "PP-004") == "disabled", "proof PP-004 force-disabled")
    proof_override(doc, "PP-002", "unlock")  # still promoted, just not locked
    chk(proof_is_locked(doc, "PP-002") is False, "proof PP-002 unlocked (status retained)")
    chk(proof_force_status(doc, "PP-002") == "promoted", "proof PP-002 status retained after unlock")
    proof_override(doc, "PP-004", "clear")
    chk(proof_force_status(doc, "PP-004") is None, "proof PP-004 cleared")

    # --- 4. pain overrides
    pain_override(doc, "role_generic", "enabled", by="ragheed")
    chk(pain_force_state(doc, "role_generic") == "enabled", "pain role_generic enabled")
    pain_override(doc, "account_specific", "blocked")
    chk(pain_force_state(doc, "account_specific") == "blocked", "pain account_specific blocked")

    # --- 5. mode + multiplier
    set_mode(doc, "aggressive")
    chk(execution_mode(doc) == "aggressive", "mode set to aggressive")
    chk(mode_delta_multiplier(doc) == 2.0, "aggressive multiplier = 2x")
    set_mode(doc, "safe")
    chk(mode_delta_multiplier(doc) == 0.5, "safe multiplier = 0.5x")
    set_mode(doc, "normal")

    # --- 6. approval gating
    set_approval_required(doc, True)
    chk(doc["approval"]["required"] is True, "approval required=true")
    chk(is_approval_fresh(doc) is False, "approval not fresh before grant")

    grant_approval(doc, by="ragheed", expires_hours=1, note="test")
    chk(is_approval_fresh(doc) is True, "approval fresh right after grant")
    chk(doc["approval"]["last_approved_by"] == "ragheed", "approval stamped with user")

    consume_approval(doc)
    chk(is_approval_fresh(doc) is False, "approval no longer fresh after consume")

    # Expired approval
    grant_approval(doc, by="x", expires_hours=0.0001, note="microtest")
    # Force time forward by constructing a now > expires_at
    future = datetime.now(timezone.utc) + timedelta(hours=1)
    chk(is_approval_fresh(doc, now=future) is False, "approval not fresh after expiry")

    # --- 7. validation errors
    raised = False
    try:
        set_mode(doc, "turbo")
    except ValueError:
        raised = True
    chk(raised, "set_mode raises on invalid mode")

    raised = False
    try:
        segment_override(doc, "banking:cfo", "ignite")
    except ValueError:
        raised = True
    chk(raised, "segment_override raises on invalid state")

    raised = False
    try:
        proof_override(doc, "PP-999", "explode")
    except ValueError:
        raised = True
    chk(raised, "proof_override raises on invalid action")

    # --- 8. load/save round-trip
    with tempfile.TemporaryDirectory() as td:
        tmp_path = Path(td) / "overrides.json"
        save_overrides(doc, path=tmp_path, updated_by="ragheed")
        chk(tmp_path.exists(), "overrides file written")
        loaded = load_overrides(tmp_path)
        chk(segment_force_state(loaded, "banking:cfo") == "enabled", "round-trip preserves segment")
        chk(proof_is_locked(loaded, "PP-001") is True, "round-trip preserves proof lock")
        chk(loaded["updated_by"] == "ragheed", "round-trip preserves updated_by")

        # ensure_overrides_file on empty dir creates valid doc
        fresh_path = Path(td) / "fresh.json"
        ensure_overrides_file(fresh_path)
        chk(fresh_path.exists(), "ensure_overrides_file creates file")
        fresh_doc = load_overrides(fresh_path)
        chk(fresh_doc["schema_version"] == SCHEMA_VERSION, "fresh file has schema_version")

    # --- 9. load missing file returns empty-but-valid
    with tempfile.TemporaryDirectory() as td:
        missing = Path(td) / "nonexistent.json"
        empty = load_overrides(missing)
        chk(empty["execution_mode"] == "normal", "missing file → empty default mode")
        chk(empty["segments"] == {}, "missing file → empty segments")

    # --- 10. filter_decision_actions — the heart of the layer
    decision_actions = {
        "thresholds": {"top_n": 3, "bottom_n": 3, "pause_bounce_rate": 0.25,
                       "pain_confidence_gate": 0.40, "min_samples_apply": 30},
        "segments_boosted": [
            {"cell": "banking:cfo", "positive_reply_rate": 0.4},
            {"cell": "industrial:coo", "positive_reply_rate": 0.3},
        ],
        "segments_reduced": [
            {"cell": "retail:ceo", "positive_reply_rate": 0.01},
        ],
        "segments_paused": [
            {"cell": "entertainment:cmo", "bounce_rate": 0.30},
        ],
        "proofs_promoted": ["PP-001", "PP-010"],
        "proofs_demoted": ["PP-020"],
        "proofs_insufficient": ["PP-030"],
        "pain_sources_gated": [{"pain_source": "role_generic", "confidence": 0.20}],
        "counts": {
            "segments_boosted": 2, "segments_reduced": 1, "segments_paused": 1,
            "proofs_promoted": 2, "proofs_demoted": 1, "proofs_insufficient": 1,
            "proofs_disabled": 0, "pain_sources_gated": 1,
            "cells_eligible": 3, "cells_total": 5,
        },
    }

    ovr = _empty_overrides()
    segment_override(ovr, "retail:ceo", "enabled", reason="revive")
    segment_override(ovr, "banking:cfo", "locked")
    segment_override(ovr, "industrial:coo", "disabled")
    proof_override(ovr, "PP-020", "promote")   # should flip PP-020 demoted→promoted
    proof_override(ovr, "PP-010", "disable")   # should move PP-010 promoted→disabled
    proof_override(ovr, "PP-001", "lock")
    pain_override(ovr, "role_generic", "enabled")     # should remove from gated
    pain_override(ovr, "account_specific", "blocked") # should add to gated

    filtered = filter_decision_actions(decision_actions, ovr)

    # Segments
    retail_cells = [e["cell"] for e in filtered["segments_reduced"]]
    chk("retail:ceo" not in retail_cells, "filter: force-enabled retail:ceo removed from reduced")
    paused_cells = [e.get("cell") for e in filtered["segments_paused"]]
    chk("industrial:coo" in paused_cells, "filter: force-disabled industrial:coo added to paused")
    boosted_cells = [e["cell"] for e in filtered["segments_boosted"]]
    chk("industrial:coo" not in boosted_cells, "filter: force-disabled industrial:coo removed from boosted")
    chk("banking:cfo" in filtered["operator_overrides_applied"]["segments_locked"],
        "filter: locked segment noted in audit")

    # Proofs
    chk("PP-020" in filtered["proofs_promoted"], "filter: force-promoted PP-020 now in promoted")
    chk("PP-020" not in filtered["proofs_demoted"], "filter: force-promoted PP-020 removed from demoted")
    chk("PP-010" in filtered["proofs_disabled"], "filter: force-disabled PP-010 in disabled list")
    chk("PP-010" not in filtered["proofs_promoted"], "filter: force-disabled PP-010 removed from promoted")
    chk("PP-001" in filtered["operator_overrides_applied"]["proofs_locked"],
        "filter: locked proof noted in audit")

    # Pain
    gated_sources = [e.get("pain_source") for e in filtered["pain_sources_gated"]]
    chk("role_generic" not in gated_sources, "filter: force-enabled role_generic removed from gated")
    chk("account_specific" in gated_sources, "filter: force-blocked account_specific added to gated")

    # Audit block
    audit = filtered["operator_overrides_applied"]
    chk("retail:ceo" in audit["segments_force_enabled"], "audit: segments_force_enabled includes retail:ceo")
    chk("industrial:coo" in audit["segments_force_disabled"], "audit: segments_force_disabled includes industrial:coo")
    chk("PP-020" in audit["proofs_force_promoted"], "audit: proofs_force_promoted includes PP-020")
    chk("PP-010" in audit["proofs_force_disabled"], "audit: proofs_force_disabled includes PP-010")
    chk("role_generic" in audit["pain_force_enabled"], "audit: pain_force_enabled includes role_generic")
    chk("account_specific" in audit["pain_force_blocked"], "audit: pain_force_blocked includes account_specific")

    # Counts are refreshed
    counts = filtered.get("counts") or {}
    chk(counts.get("proofs_disabled") == len(filtered["proofs_disabled"]),
        "counts refreshed after filter")

    # --- 11. status_report renders
    report = status_report(ovr)
    chk("Operator Overrides" in report, "status_report renders header")
    chk("banking:cfo" in report, "status_report lists locked segment")
    chk("PP-001" in report, "status_report lists locked proof")

    print(f"\ndone  failures={failures}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
