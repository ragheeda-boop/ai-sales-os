#!/usr/bin/env python3
"""
Daily Ops Orchestrator (v1.0) — AI Sales OS

Single entry point that sequences all daily-ops scripts in 5 stages.

  STAGE A — Data & Intelligence Refresh   (sync + analytics + enrich + triggers + pain)
  STAGE B — Decision & Scoring             (outcome + scoring + CPS + orchestration)
  STAGE C — Real-Time Execution            (escalation + tasks + sequence enroll)
  STAGE D — Net-New Prospecting            (Apollo prospecting engine)
  STAGE E — Reporting & Health             (health_check + dashboards + report)

Design contract:
  * Each script is a subprocess call (preserves their own logging + env handling).
  * Each script has an explicit `continue_on_error` (default True).
  * Stage E always runs — even when prior stages failed — because we ALWAYS
    want a daily report ("did the system work today?").
  * Per-script timeout, captured stderr tail, return code.
  * Writes scripts/orchestration/last_daily_ops_stats.json (consumed by
    health_check) + scripts/orchestration/daily_ops.log.
  * Verification step at end: reads sibling last_*_stats.json files, flags
    zero-where-nonzero-expected anomalies, surfaces them to stdout.

Does NOT rebuild any module. Calls existing scripts only. New scripts that
get added (trigger_pack_generator, muhide_pain_hypothesis, daily_revenue_report)
slot into the existing stages by editing PIPELINE below — no orchestrator changes.

CLI:
  python orchestration/daily_ops.py                      # full run, mode=normal
  python orchestration/daily_ops.py --mode weekly        # adds calibrator + memory
  python orchestration/daily_ops.py --only-stage E       # rerun reporting only
  python orchestration/daily_ops.py --skip-stage D       # skip prospecting
  python orchestration/daily_ops.py --dry-run            # log commands only
  python orchestration/daily_ops.py --self-test          # smoke test the runner
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

# ─── Paths ───────────────────────────────────────────────────────────────────

HERE         = os.path.dirname(os.path.abspath(__file__))
SCRIPTS_ROOT = os.path.dirname(HERE)                  # .../scripts
STATS_FILE   = os.path.join(HERE, "last_daily_ops_stats.json")
LOG_FILE     = os.path.join(HERE, "daily_ops.log")
PYTHON       = sys.executable or "python3"

# ─── Logging ─────────────────────────────────────────────────────────────────

logger = logging.getLogger("daily_ops")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    fh = logging.FileHandler(LOG_FILE)
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
    logger.addHandler(fh)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
    logger.addHandler(sh)

# ─── Pipeline definition ─────────────────────────────────────────────────────
# Each entry: (relative_module_path, [args...], continue_on_error, timeout_s,
#              modes_in_which_to_run)
# modes: {"normal", "weekly"} — empty == both
#
# Edit this dict to add/remove scripts. The runner needs no other changes.

PIPELINE: Dict[str, List[Dict[str, Any]]] = {
    "A_data_intelligence_refresh": [
        {"script": "core/daily_sync.py",
         "args": ["--mode", "incremental", "--hours", "26", "--gate", "audit",
                  "--enrich-mode", "missing"],
         "continue_on_error": True,  "timeout": 5_400,  "modes": set()},
        {"script": "enrichment/analytics_tracker.py",
         "args": ["--days", "7"],
         "continue_on_error": True,  "timeout": 1_800,  "modes": set()},
        {"script": "enrichment/ai_sales_actions_enricher.py",
         "args": ["--execute", "--limit", "200"],
         "continue_on_error": True,  "timeout": 1_800,  "modes": set()},
        {"script": "orchestration/trigger_pack_generator.py",
         "args": ["--top", "500", "--execute"],
         "continue_on_error": True,  "timeout": 2_400,  "modes": set(),
         "optional": True},  # not yet built — soft skip if file missing
        {"script": "orchestration/muhide_pain_hypothesis.py",
         "args": ["--new-only", "--execute"],
         "continue_on_error": True,  "timeout": 2_400,  "modes": set(),
         "optional": True},
    ],
    "B_decision_and_scoring": [
        {"script": "automation/outcome_tracker.py",
         "args": ["--execute"],
         "continue_on_error": True,  "timeout": 1_200,  "modes": set()},
        {"script": "meetings/meeting_tracker.py",
         "args": ["--days", "7"],
         "continue_on_error": True,  "timeout": 1_200,  "modes": set()},
        {"script": "meetings/opportunity_manager.py",
         "args": [],
         "continue_on_error": True,  "timeout": 1_200,  "modes": set()},
        {"script": "enrichment/reply_intelligence.py",
         "args": [],
         "continue_on_error": True,  "timeout": 1_200,  "modes": set()},
        {"script": "scoring/lead_score.py",
         "args": [],
         "continue_on_error": True,  "timeout": 2_400,  "modes": set()},
        {"script": "scoring/action_ready_updater.py",
         "args": [],
         "continue_on_error": True,  "timeout": 1_200,  "modes": set()},
        {"script": "scoring/company_priority_scorer.py",
         "args": ["--execute", "--force"],
         "continue_on_error": True,  "timeout": 1_800,  "modes": set()},
        {"script": "governance/pipeline_orchestrator.py",
         "args": ["--contacts-only", "--limit", "500"],
         "continue_on_error": True,  "timeout": 1_200,  "modes": set()},
    ],
    "C_realtime_execution": [
        {"script": "escalation/escalation_engine.py",
         "args": ["--live", "--execute"],
         "continue_on_error": True,  "timeout": 900,  "modes": set(),
         "optional": True},  # --live not yet wired (Task #34)
        {"script": "automation/auto_tasks.py",
         "args": [],
         "continue_on_error": True,  "timeout": 1_200,  "modes": set()},
        {"script": "automation/auto_sequence.py",
         "args": ["--limit", "50"],
         "continue_on_error": True,  "timeout": 1_200,  "modes": set()},
    ],
    "D_net_new_prospecting": [
        {"script": "prospecting/apollo_net_new_engine.py",
         "args": ["--mode", "scale-execute"],
         "continue_on_error": True,  "timeout": 3_600,  "modes": set()},
    ],
    "E_reporting_and_health": [
        {"script": "monitoring/health_check.py",
         "args": [],
         "continue_on_error": True,  "timeout": 600,   "modes": set()},
        {"script": "monitoring/conversion_dashboard.py",
         "args": ["--days", "30"],
         "continue_on_error": True,  "timeout": 1_200, "modes": set()},
        {"script": "scoring/score_calibrator.py",
         "args": ["--days", "30", "--export"],
         "continue_on_error": True,  "timeout": 1_200, "modes": {"weekly"}},
    ],
}

STAGE_ORDER = ["A_data_intelligence_refresh", "B_decision_and_scoring",
               "C_realtime_execution", "D_net_new_prospecting",
               "E_reporting_and_health"]

# Files that should report nonzero counts on a healthy run (used by verify step).
EXPECTED_NONZERO: List[Dict[str, Any]] = [
    {"path": "core/last_sync_stats.json",          "key": "contacts_processed"},
    {"path": "scoring/last_lead_score_stats.json", "key": "scored"},
]

# ─── Data shapes ─────────────────────────────────────────────────────────────


@dataclass
class ScriptResult:
    script:        str
    args:          List[str]
    return_code:   int
    duration_s:    float
    status:        str                    # "passed" | "failed" | "skipped" | "timeout"
    stderr_tail:   str = ""
    skipped_reason: str = ""


@dataclass
class StageResult:
    name:        str
    started_at:  str
    duration_s:  float
    passed:      int
    failed:      int
    skipped:     int
    scripts:     List[ScriptResult] = field(default_factory=list)


# ─── Runner ──────────────────────────────────────────────────────────────────


def _run_script(entry: Dict[str, Any], *, dry_run: bool) -> ScriptResult:
    script = entry["script"]
    args   = entry.get("args") or []
    abspath = os.path.join(SCRIPTS_ROOT, script)

    # Soft-skip if optional + file missing.
    if entry.get("optional") and not os.path.isfile(abspath):
        return ScriptResult(script, args, 0, 0.0, "skipped",
                            skipped_reason=f"optional, file not found: {script}")

    if not os.path.isfile(abspath):
        return ScriptResult(script, args, 127, 0.0, "failed",
                            stderr_tail=f"script not found: {abspath}")

    cmd = [PYTHON, abspath, *args]
    if dry_run:
        logger.info("[DRY-RUN] would run: %s", " ".join(cmd))
        return ScriptResult(script, args, 0, 0.0, "skipped",
                            skipped_reason="dry-run")

    logger.info("[Run] %s %s", script, " ".join(args))
    t0 = time.time()
    try:
        proc = subprocess.run(
            cmd,
            cwd=SCRIPTS_ROOT,
            capture_output=True,
            text=True,
            timeout=entry.get("timeout", 1800),
            check=False,
        )
        dt = round(time.time() - t0, 2)
        rc = proc.returncode
        tail = (proc.stderr or "")[-1500:].strip()
        status = "passed" if rc == 0 else "failed"
        if rc == 0:
            logger.info("[OK] %s in %.2fs", script, dt)
        else:
            logger.warning("[FAIL rc=%d] %s in %.2fs — stderr tail: %s",
                           rc, script, dt, tail.splitlines()[-1] if tail else "(empty)")
        return ScriptResult(script, args, rc, dt, status, stderr_tail=tail)
    except subprocess.TimeoutExpired:
        dt = round(time.time() - t0, 2)
        logger.error("[TIMEOUT %ds] %s after %.2fs", entry.get("timeout", 1800), script, dt)
        return ScriptResult(script, args, -9, dt, "timeout",
                            stderr_tail=f"timed out after {entry.get('timeout', 1800)}s")
    except Exception as e:                                   # noqa: BLE001
        dt = round(time.time() - t0, 2)
        logger.exception("[CRASH] %s: %s", script, e)
        return ScriptResult(script, args, -1, dt, "failed",
                            stderr_tail=f"orchestrator crash: {e}")


def _run_stage(stage_name: str, *, mode: str, dry_run: bool) -> StageResult:
    entries = PIPELINE.get(stage_name, [])
    started = datetime.now(timezone.utc).isoformat()
    t0 = time.time()
    results: List[ScriptResult] = []
    p = f = s = 0

    logger.info("==== STAGE %s — %d scripts (mode=%s) ====",
                stage_name, len(entries), mode)

    for entry in entries:
        # Mode filter (empty modes set = run in all modes).
        modes = entry.get("modes") or set()
        if modes and mode not in modes:
            r = ScriptResult(entry["script"], entry.get("args") or [],
                             0, 0.0, "skipped",
                             skipped_reason=f"not in mode={mode}")
            results.append(r); s += 1
            continue

        r = _run_script(entry, dry_run=dry_run)
        results.append(r)
        if r.status == "passed":   p += 1
        elif r.status == "skipped": s += 1
        else:
            f += 1
            if not entry.get("continue_on_error", True):
                logger.error("[Stage %s] hard-stop on %s", stage_name, r.script)
                break

    dt = round(time.time() - t0, 2)
    return StageResult(stage_name, started, dt, p, f, s, results)


# ─── Verification ────────────────────────────────────────────────────────────


def _verify_expected_nonzero() -> List[Dict[str, Any]]:
    """Read sibling stats files; return any that look broken."""
    issues: List[Dict[str, Any]] = []
    for spec in EXPECTED_NONZERO:
        path = os.path.join(SCRIPTS_ROOT, spec["path"])
        if not os.path.isfile(path):
            issues.append({"file": spec["path"], "issue": "missing"})
            continue
        try:
            with open(path, encoding="utf-8") as fp:
                data = json.load(fp)
        except Exception as e:                                # noqa: BLE001
            issues.append({"file": spec["path"], "issue": f"parse_error: {e}"})
            continue
        v = data.get(spec["key"])
        if not isinstance(v, (int, float)) or v <= 0:
            issues.append({"file": spec["path"], "issue": f"{spec['key']}={v}"})
    return issues


# ─── Orchestrator ────────────────────────────────────────────────────────────


def run(*, mode: str = "normal",
         only_stage: Optional[str] = None,
         skip_stages: Optional[List[str]] = None,
         dry_run: bool = False) -> Dict[str, Any]:
    skip_stages = set(s.upper() for s in (skip_stages or []))
    target_stages: List[str] = []

    if only_stage:
        only = only_stage.upper()
        match = next((s for s in STAGE_ORDER if s.startswith(f"{only}_")), None)
        if not match:
            raise ValueError(f"--only-stage {only}: no stage matches "
                             f"(valid: A B C D E)")
        target_stages = [match]
    else:
        target_stages = [s for s in STAGE_ORDER
                         if s.split("_", 1)[0].upper() not in skip_stages]

    started_at = datetime.now(timezone.utc).isoformat()
    overall_t0 = time.time()
    stage_results: List[StageResult] = []

    # Stages A–D in order; Stage E ALWAYS runs (try/finally), unless explicitly
    # skipped by --only-stage / --skip-stage.
    e_stage = "E_reporting_and_health"
    e_in_targets = e_stage in target_stages
    abcd_targets = [s for s in target_stages if s != e_stage]

    try:
        for st in abcd_targets:
            stage_results.append(_run_stage(st, mode=mode, dry_run=dry_run))
    finally:
        if e_in_targets:
            stage_results.append(_run_stage(e_stage, mode=mode, dry_run=dry_run))

    overall_dt = round(time.time() - overall_t0, 2)
    issues = _verify_expected_nonzero() if not dry_run else []

    summary = {
        "version":      "1.0",
        "mode":         mode,
        "dry_run":      dry_run,
        "started_at":   started_at,
        "finished_at":  datetime.now(timezone.utc).isoformat(),
        "duration_s":   overall_dt,
        "stages":       [
            {**asdict(s),
             "scripts": [asdict(r) for r in s.scripts]}
            for s in stage_results
        ],
        "totals": {
            "stages_run":      len(stage_results),
            "scripts_passed":  sum(s.passed for s in stage_results),
            "scripts_failed":  sum(s.failed for s in stage_results),
            "scripts_skipped": sum(s.skipped for s in stage_results),
        },
        "verification_issues": issues,
    }

    try:
        with open(STATS_FILE, "w", encoding="utf-8") as fp:
            json.dump(summary, fp, indent=2, default=str)
    except Exception as e:                                   # noqa: BLE001
        logger.error("[Stats] failed to write %s: %s", STATS_FILE, e)

    logger.info("==== DONE in %.2fs — passed=%d failed=%d skipped=%d issues=%d ====",
                overall_dt,
                summary["totals"]["scripts_passed"],
                summary["totals"]["scripts_failed"],
                summary["totals"]["scripts_skipped"],
                len(issues))
    return summary


# ─── CLI ─────────────────────────────────────────────────────────────────────


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="AI Sales OS — Daily Ops Orchestrator")
    p.add_argument("--mode", choices=["normal", "weekly"], default="normal",
                   help="weekly mode adds calibrator + memory steps")
    p.add_argument("--only-stage", help="Single letter A|B|C|D|E to run that stage only")
    p.add_argument("--skip-stage", action="append", default=[],
                   help="Letter A|B|C|D|E to skip (repeatable)")
    p.add_argument("--dry-run", action="store_true",
                   help="Log commands without executing them")
    p.add_argument("--self-test", action="store_true",
                   help="Smoke test the runner against synthetic stages")
    return p.parse_args()


def _self_test() -> int:
    """Synthetic stages — verify the runner skeleton without touching real scripts."""
    print("=== daily_ops Self-Test ===\n")
    passed = failed = 0

    # Patch PIPELINE in-place to an isolated mock pipeline.
    global PIPELINE, STAGE_ORDER  # noqa: PLW0603
    saved_pipeline = PIPELINE
    saved_order    = STAGE_ORDER

    PIPELINE = {
        "A_data_intelligence_refresh": [
            {"script": "__nonexistent__/foo.py", "args": [],
             "continue_on_error": True, "timeout": 5,
             "modes": set(), "optional": True},  # soft-skip
        ],
        "E_reporting_and_health": [
            {"script": "__nonexistent__/bar.py", "args": [],
             "continue_on_error": True, "timeout": 5,
             "modes": set(), "optional": True},  # soft-skip
        ],
    }
    STAGE_ORDER = ["A_data_intelligence_refresh", "E_reporting_and_health"]

    try:
        s = run(mode="normal", dry_run=False)
        s2 = run(mode="normal", dry_run=True)
    finally:
        PIPELINE   = saved_pipeline
        STAGE_ORDER = saved_order

    if len(s["stages"]) == 2:
        print("  [PASS] both stages ran"); passed += 1
    else:
        print(f"  [FAIL] expected 2 stages, got {len(s['stages'])}"); failed += 1

    if s["totals"]["scripts_skipped"] == 2:
        print("  [PASS] both optional missing scripts soft-skipped"); passed += 1
    else:
        print(f"  [FAIL] expected 2 skipped, got {s['totals']['scripts_skipped']}")
        failed += 1

    if s["totals"]["scripts_failed"] == 0:
        print("  [PASS] no failures (optional missing → skipped, not failed)"); passed += 1
    else:
        print(f"  [FAIL] expected 0 failures, got {s['totals']['scripts_failed']}")
        failed += 1

    # Verify Stage E ran even when A had no real work.
    e_stage = next((st for st in s["stages"] if st["name"].startswith("E_")), None)
    if e_stage:
        print("  [PASS] Stage E ran (always-runs guarantee)"); passed += 1
    else:
        print("  [FAIL] Stage E did not run"); failed += 1

    if s2["totals"]["scripts_skipped"] == 2 and s2["dry_run"]:
        print("  [PASS] dry-run skipped all scripts"); passed += 1
    else:
        print(f"  [FAIL] dry-run did not behave as expected "
              f"(skipped={s2['totals']['scripts_skipped']}, dry_run={s2['dry_run']})")
        failed += 1

    print(f"\n=== {passed} passed, {failed} failed ===")
    return 0 if failed == 0 else 1


def main() -> int:
    args = _parse_args()
    if args.self_test:
        return _self_test()
    s = run(mode=args.mode,
            only_stage=args.only_stage,
            skip_stages=args.skip_stage,
            dry_run=args.dry_run)
    # Exit 1 if any non-skipped script failed, so CI can detect it.
    return 0 if s["totals"]["scripts_failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
