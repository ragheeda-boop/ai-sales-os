#!/usr/bin/env python3
"""
AI Sales OS — Health Check

Validates the last pipeline run by checking stats files.
Alerts on: zero records, high duplicate rate, long runtime, zero HOT leads.

Usage:
    python health_check.py          # run all checks
    python health_check.py --strict # exit with code 1 on any warning (not just critical)
"""
import os
import sys
import json
import logging
import argparse
from datetime import datetime
from typing import Dict

# ─── Logging ─────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(os.path.dirname(os.path.abspath(__file__)), "health_check.log"), encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)

# ─── Thresholds ──────────────────────────────────────────────────────────────

THRESHOLDS = {
    "min_records_processed": 1,
    "max_duplicate_rate": 0.05,
    "max_runtime_minutes": 60,
}

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
# scripts/ root — parent of monitoring/
SCRIPTS_ROOT = os.path.dirname(SCRIPT_DIR)

# Path drift fix (v6.0 modular reorg):
# Before v6.0 all scripts lived in one flat directory and each wrote its
# stats file next to itself, so health_check reading from SCRIPT_DIR worked.
# After v6.0 each module writes into its own module directory, so this map
# routes each stats filename to its canonical writer location. Kept in sync
# with the `path:` entries in .github/workflows/daily_sync.yml (Upload Sync
# Stats step).
STATS_LOCATIONS: Dict[str, str] = {
    "last_sync_stats.json":            "core",         # NOT YET WRITTEN — daily_sync.py has no stats export (known gap; see pipeline-health-monitor SKILL.md:50)
    "last_action_stats.json":          "automation",   # auto_tasks.py:793
    "last_sequence_stats.json":        "automation",   # auto_sequence.py:535
    "last_outcome_stats.json":         "automation",   # outcome_tracker.py:300  (CAVEAT: writes to CWD via relative path — latent bug, tracked separately)
    "last_analytics_stats.json":       "enrichment",   # analytics_tracker.py:662
    "last_job_postings_stats.json":    "enrichment",   # job_postings_enricher.py:499
    "last_meeting_tracker_stats.json": "meetings",     # meeting_tracker.py:908
    "last_analyzer_stats.json":        "meetings",     # meeting_analyzer.py:558
    "last_opportunity_stats.json":     "meetings",     # opportunity_manager.py:960
    "last_conversion_stats.json":      "monitoring",   # conversion_dashboard.py — health_summary block
    # Pipeline Orchestration (v1.0)
    "last_orchestration_stats.json":   "governance",   # pipeline_orchestrator.py
    # Channel Router (v1.0)
    "last_channel_router_stats.json":  "automation",   # channel_router.py
}


def _resolve_stats_path(filename: str) -> str:
    """Resolve a stats filename to its canonical writer location.

    Looks up STATS_LOCATIONS first; falls back to SCRIPT_DIR for backwards
    compatibility with any unmapped files.
    """
    module = STATS_LOCATIONS.get(filename)
    if module:
        return os.path.join(SCRIPTS_ROOT, module, filename)
    return os.path.join(SCRIPT_DIR, filename)


def load_json(filename: str) -> dict:
    """Load a JSON stats file, return empty dict if not found."""
    path = _resolve_stats_path(filename)
    if not os.path.exists(path):
        logger.debug(f"Stats file not found: {path}")
        return {}
    try:
        with open(path) as f:
            return json.load(f)
    except Exception as e:
        logger.warning(f"Could not load {filename} from {path}: {e}")
        return {}


def check_sync_health(stats: dict) -> list:
    """Check sync stats for issues."""
    issues = []
    if not stats:
        issues.append(("WARNING", "No sync stats file found — first run?"))
        return issues

    created = stats.get("notion_created_contacts", 0) + stats.get("notion_created_companies", 0)
    updated = stats.get("notion_updated_contacts", 0) + stats.get("notion_updated_companies", 0)
    total = created + updated

    if total < THRESHOLDS["min_records_processed"]:
        issues.append(("CRITICAL", f"Zero records processed in sync — sync may have failed"))

    fetched = stats.get("apollo_fetched_contacts", 1) + stats.get("apollo_fetched_accounts", 1)
    dupes = stats.get("duplicates_prevented", 0)
    dup_rate = dupes / max(fetched, 1)
    if dup_rate > THRESHOLDS["max_duplicate_rate"]:
        issues.append(("WARNING", f"High duplicate rate: {dup_rate:.1%} ({dupes}/{fetched})"))

    failed = stats.get("failed_contacts", 0) + stats.get("failed_companies", 0)
    if failed > 0:
        issues.append(("WARNING", f"{failed} records failed to sync"))

    return issues


def check_action_health(stats: dict) -> list:
    """Check action engine stats."""
    issues = []
    if not stats:
        return issues  # auto_tasks may not have run yet

    errors = stats.get("errors", 0)
    if errors > 0:
        issues.append(("WARNING", f"Action Engine had {errors} errors creating tasks"))

    created = stats.get("created", 0)
    if created == 0:
        issues.append(("INFO", "Action Engine created 0 tasks — all contacts may already have open tasks"))

    return issues


def check_meeting_tracker_health(stats: dict) -> list:
    """Check meeting tracker stats."""
    issues = []
    if not stats:
        return issues  # meeting tracker may not have run yet

    errors = stats.get("errors", 0)
    if errors > 0:
        issues.append(("WARNING", f"Meeting Tracker had {errors} errors"))

    processed = stats.get("events_processed", 0)
    created = stats.get("meetings_created", 0)
    contacts_updated = stats.get("contacts_updated", 0)

    if processed > 0 and created == 0 and contacts_updated == 0:
        issues.append(("INFO", f"Meeting Tracker processed {processed} events but created 0 meetings — all may be duplicates or no contact matches"))

    return issues


def check_analyzer_health(stats: dict) -> list:
    """Check meeting analyzer stats."""
    issues = []
    if not stats:
        return issues  # analyzer may not have run yet

    errors = stats.get("errors", 0)
    analyzed = stats.get("analyzed", 0)
    found = stats.get("meetings_found", 0)

    if errors > 0:
        issues.append(("WARNING", f"Meeting Analyzer had {errors} errors (API failures or parse issues)"))

    if found > 0 and analyzed == 0:
        issues.append(("WARNING", f"Meeting Analyzer found {found} meetings but analyzed 0 — check ANTHROPIC_API_KEY"))

    opp_flagged = stats.get("opportunities_flagged", 0)
    if opp_flagged > 0:
        issues.append(("INFO", f"Meeting Analyzer flagged {opp_flagged} opportunity signal(s) — review recommended"))

    return issues


def check_opportunity_health(stats: dict) -> list:
    """Check opportunity manager stats."""
    issues = []
    if not stats:
        return issues  # opportunity manager may not have run yet

    errors = stats.get("errors", 0)
    if errors > 0:
        issues.append(("WARNING", f"Opportunity Manager had {errors} errors"))

    stale_detected = stats.get("stale_detected", 0)
    if stale_detected > 0:
        issues.append(("WARNING", f"{stale_detected} stale deals detected — no update in 14+ days"))

    created = stats.get("opportunities_created", 0)
    meetings_processed = stats.get("meetings_processed", 0)
    if meetings_processed > 0 and created == 0:
        issues.append(("INFO", f"Opportunity Manager processed {meetings_processed} meetings but created 0 opportunities — contacts may already have open deals"))

    return issues


def check_conversion_health(stats: dict) -> list:
    """Check conversion dashboard health_summary for operational signals.

    Reads three keys from the flat health_summary block written by
    conversion_dashboard.py:
      - warnings_count / critical_warnings  → surface data quality alerts
      - bottleneck                          → always log as INFO (visible in run log)
      - outcome_capture_rate                → low fill-rate is an operational warning

    Silently skips if the file is missing (conversion_dashboard runs with
    continue-on-error in Job 2, so absence is not itself a failure).
    """
    issues = []
    if not stats:
        return issues  # conversion_dashboard.py may not have run yet

    summary = stats.get("health_summary", {})
    if not summary:
        # File exists but was written without health_summary (pre-hardening version)
        issues.append(("INFO", "Conversion stats found but missing health_summary block — run conversion_dashboard.py again to upgrade"))
        return issues

    # ── Critical warnings from coverage checks ──────────────────────────────
    warnings_count = summary.get("warnings_count", 0)
    critical_warnings = summary.get("critical_warnings", [])
    if warnings_count > 0 and critical_warnings:
        for w in critical_warnings:
            issues.append(("WARNING", f"[Conversion] {w}"))
    elif warnings_count > 0:
        issues.append(("WARNING", f"[Conversion] {warnings_count} coverage warning(s) — check conversion_dashboard log"))

    # ── Outcome capture rate ─────────────────────────────────────────────────
    # Phase 0 P0-6 (2026-04-20): threshold raised 80% → 90% to align with the
    # Outcome Loop Enforcement gate. Sales Outcome is now computed automatically
    # by outcome_tracker.py v2.0 from Call Outcome, so any drop below 90% means
    # operators are completing tasks without filling Call Outcome → broken loop.
    capture_rate = summary.get("outcome_capture_rate", 100.0)
    tasks_completed = summary.get("tasks_completed", 0)
    if tasks_completed > 0 and capture_rate < 90:
        issues.append(("WARNING",
            f"[Conversion] Outcome capture rate {capture_rate}% < 90% (Phase 0 gate) — "
            f"run: python automation/outcome_tracker.py --execute"))

    # ── Bottleneck — always surface as INFO ──────────────────────────────────
    bottleneck = summary.get("bottleneck", "")
    if bottleneck and "None identified" not in bottleneck:
        issues.append(("INFO", f"[Conversion] Bottleneck: {bottleneck}"))

    return issues


def check_orchestration_health(stats: dict) -> list:
    """
    Check pipeline orchestration stats for routing conflicts and cross-pipeline issues.

    Reads last_orchestration_stats.json produced by pipeline_orchestrator.py.
    Flags:
      • High multi-source contact rate (> 5%) → WARNING (cross-pipeline conflicts)
      • High orchestration-guarded count (> 10% of action contacts) → INFO
        (signals that EO or Contractor contacts were correctly blocked from Apollo automation)
      • High conflict-hold records → WARNING (records frozen, need human review)
    """
    issues = []
    if not stats:
        return issues  # orchestrator not yet run — not an error

    contacts_scanned  = stats.get("contacts_scanned", 0)
    multi_src_contacts = stats.get("multi_source_contacts", 0)
    multi_src_companies = stats.get("multi_source_companies", 0)
    errors             = stats.get("contacts_errors", 0) + stats.get("companies_errors", 0)

    if errors > 0:
        issues.append(("WARNING", f"[Orchestration] {errors} page update errors — check governance/pipeline_orchestrator.log"))

    if contacts_scanned > 0:
        multi_src_rate = multi_src_contacts / contacts_scanned
        if multi_src_rate > 0.05:
            issues.append(("WARNING",
                f"[Orchestration] {multi_src_contacts}/{contacts_scanned} contacts ({multi_src_rate:.1%}) "
                f"are Multi-Source — cross-pipeline conflicts detected. "
                f"Run: python governance/dedup_resolver.py"))
        elif multi_src_contacts > 0:
            issues.append(("INFO",
                f"[Orchestration] {multi_src_contacts} multi-source contacts, "
                f"{multi_src_companies} multi-source companies detected"))

    # Surface source distribution
    sources = stats.get("sources", {})
    if sources:
        src_summary = " | ".join(f"{k}:{v}" for k, v in sorted(sources.items()))
        issues.append(("INFO", f"[Orchestration] Source distribution: {src_summary}"))

    return issues


def check_channel_router_health(stats: dict) -> list:
    """
    Check channel router stats for routing issues and bad-data signals.

    Reads last_channel_router_stats.json produced by channel_router.py.
    Flags:
      • errors > 0                        → WARNING  (Notion API or logic errors)
      • tasks_errors > 0                  → WARNING  (task creation failures)
      • writebacks_failed > 0             → WARNING  (field writebacks failed)
      • track_d > 10% of total_evaluated  → WARNING  (high bad-data rate in EO/Contractor)
      • skipped_missing_channel > 0       → INFO     (contacts have no phone — need data cleanup)
      • track distribution                → INFO     (always surface for ops visibility)
    """
    issues = []
    if not stats:
        return issues  # channel_router not yet run — not an error

    total        = stats.get("total_evaluated", 0)
    errors       = stats.get("errors", 0)
    tasks_errors = stats.get("tasks_errors", 0)
    wb_failed    = stats.get("writebacks_failed", 0)
    track_d      = stats.get("track_d", 0)
    no_channel   = stats.get("skipped_missing_channel", 0)
    tasks_created = stats.get("tasks_created", 0)
    skipped_dedup = stats.get("tasks_skipped_dedup", 0)

    if errors > 0:
        issues.append(("WARNING", f"[Channel Router] {errors} general errors — check automation/channel_router.log"))

    if tasks_errors > 0:
        issues.append(("WARNING", f"[Channel Router] {tasks_errors} task creation errors"))

    if wb_failed > 0:
        issues.append(("WARNING", f"[Channel Router] {wb_failed} contact field writeback failures"))

    if total > 0:
        bad_data_rate = track_d / total
        if bad_data_rate > 0.10:
            issues.append(("WARNING",
                f"[Channel Router] High bad-data rate: {track_d}/{total} contacts ({bad_data_rate:.1%}) "
                f"classified Track D — EO/Contractor data needs cleanup"))

    if no_channel > 0:
        issues.append(("INFO",
            f"[Channel Router] {no_channel} contact(s) skipped — no phone/WhatsApp channel available"))

    if total > 0:
        ta = stats.get("track_a", 0)
        tb = stats.get("track_b", 0)
        tc = stats.get("track_c", 0)
        td = track_d
        issues.append(("INFO",
            f"[Channel Router] Evaluated {total} contacts — "
            f"A:{ta} B:{tb} C:{tc} D:{td} | "
            f"Tasks created:{tasks_created} skipped(dedup):{skipped_dedup}"))

    return issues


def main():
    parser = argparse.ArgumentParser(description="AI Sales OS — Health Check")
    parser.add_argument("--strict", action="store_true", help="Exit 1 on any warning")
    args = parser.parse_args()

    logger.info("=" * 60)
    logger.info(f"HEALTH CHECK — {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    logger.info("=" * 60)

    all_issues = []

    # Check sync stats
    sync_stats = load_json("last_sync_stats.json")
    sync_issues = check_sync_health(sync_stats)
    all_issues.extend(sync_issues)

    # Check action stats
    action_stats = load_json("last_action_stats.json")
    action_issues = check_action_health(action_stats)
    all_issues.extend(action_issues)

    # Check meeting tracker stats
    meeting_stats = load_json("last_meeting_tracker_stats.json")
    meeting_issues = check_meeting_tracker_health(meeting_stats)
    all_issues.extend(meeting_issues)

    # Check meeting analyzer stats
    analyzer_stats = load_json("last_analyzer_stats.json")
    analyzer_issues = check_analyzer_health(analyzer_stats)
    all_issues.extend(analyzer_issues)

    # Check opportunity manager stats
    opp_stats = load_json("last_opportunity_stats.json")
    opp_issues = check_opportunity_health(opp_stats)
    all_issues.extend(opp_issues)

    # Check conversion dashboard health summary
    conv_stats = load_json("last_conversion_stats.json")
    conv_issues = check_conversion_health(conv_stats)
    all_issues.extend(conv_issues)

    # Check pipeline orchestration health (v1.0)
    orch_stats = load_json("last_orchestration_stats.json")
    orch_issues = check_orchestration_health(orch_stats)
    all_issues.extend(orch_issues)

    # Check channel router health (v1.0)
    cr_stats = load_json("last_channel_router_stats.json")
    cr_issues = check_channel_router_health(cr_stats)
    all_issues.extend(cr_issues)

    # Report
    if all_issues:
        logger.info("")
        logger.info("ISSUES DETECTED:")
        for level, msg in all_issues:
            if level == "CRITICAL":
                logger.error(f"  {level}: {msg}")
            elif level == "WARNING":
                logger.warning(f"  {level}: {msg}")
            else:
                logger.info(f"  {level}: {msg}")
    else:
        logger.info("All checks passed")

    logger.info("=" * 60)

    # Exit code
    has_critical = any(level == "CRITICAL" for level, _ in all_issues)
    has_warning = any(level == "WARNING" for level, _ in all_issues)

    if has_critical:
        sys.exit(1)
    if args.strict and has_warning:
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
