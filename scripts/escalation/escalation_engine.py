#!/usr/bin/env python3
"""
Escalation Engine (v1.0)

The orchestrator for the HOT Lead Escalation Layer.

    signal bundles ──► detector ──► policy ──► router ──► queue
                                                           │
                                                           ├─► Notion Task (Path 1)
                                                           ├─► JSON/CSV queue (Path 2)
                                                           └─► Meeting record (Path 3)

What it does:
    1. Builds a list of signal bundles for candidate contacts (either from
       Notion directly via `--live`, or from a file via `--input`, or from
       an in-memory list in the library API).
    2. Runs each through `hot_lead_detector.score_contact()` → tier + score.
    3. For each detection, calls `escalation_policy.decide_for_contact()` to
       resolve what to do with the Apollo sequence (stop/pause/keep).
    4. Calls `escalation_router.route_contact()` to pick the Path + Channel.
    5. Hands routed actions to `escalation_queue.enqueue_actions()` for
       persistence + dedup.
    6. For Path 1 (priority_task), creates a Notion Task via Notion API.
    7. For Path 3 (meeting_accelerate), logs the action to the event log
       as `meeting_acceleration_queued` — a downstream script (meeting_tracker)
       is expected to consume these events to create Meeting records.

No Notion writes in dry-run (the default). `--execute` is required for real
side-effects.

Public API (library):
    run_escalation(signal_bundles: list[dict], *, dry_run: bool = True) -> dict

CLI:
    python escalation_engine.py --self-test
    python escalation_engine.py --live --execute
    python escalation_engine.py --live --lookback-minutes 30 --execute
    python escalation_engine.py --live --no-webhooks --execute
    python escalation_engine.py --live --no-notion --execute
    python escalation_engine.py --input bundles.json --execute

`--live` assembles candidate bundles from two streams (webhook inbox +
Notion HOT candidate scan) via `escalation_live.build_live_bundles()` and
feeds them into `run_escalation()`. Default lookback is
LIVE_DEFAULT_LOOKBACK_MINUTES from escalation_config.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from escalation_config import (
    ALL_TIERS,
    ESCALATION_EXPIRY_HOURS,
    HOT_SLA_MINUTES,
    HOT_TASK_PRIORITY,
    HOT_TASK_TYPES,
    LIVE_DEFAULT_LOOKBACK_MINUTES,
    LIVE_NOTION_FETCH_LIMIT,
    PATH_MANUAL_OUTREACH,
    PATH_MEETING_ACCELERATE,
    PATH_PRIORITY_TASK,
)
from escalation_policy import decide_for_contact as decide_policy
from escalation_queue import _append_event, enqueue_actions, should_skip_duplicate
from escalation_router import route_contact as route_action
from hot_lead_detector import detect_batch

# ─── Logging ─────────────────────────────────────────────────────────────────

_LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "escalation_engine.log")
logger = logging.getLogger("escalation_engine")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    fh = logging.FileHandler(_LOG_FILE)
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
    logger.addHandler(fh)


# ─── Notion Task writer (Path 1) ────────────────────────────────────────────
# Thin writer that is intentionally separate from automation/auto_tasks.py
# so that HOT escalation tasks carry a distinct signature (Automation Type
# = "HOT Escalation", Trigger Rule = "escalation_engine v1.0 — <tier>").


def _get_notion_env() -> Dict[str, str]:
    """Returns the Notion env vars required for task creation. Empty if missing."""
    return {
        "NOTION_API_KEY":            os.getenv("NOTION_API_KEY", ""),
        "NOTION_DATABASE_ID_TASKS":  os.getenv("NOTION_DATABASE_ID_TASKS", ""),
        "NOTION_DATABASE_ID_CONTACTS": os.getenv("NOTION_DATABASE_ID_CONTACTS", ""),
    }


def _build_task_properties(action: Dict[str, Any]) -> Dict[str, Any]:
    """Build Notion properties dict for a HOT escalation task."""
    tier = action.get("tier")
    task_type = action.get("task_type") or HOT_TASK_TYPES.get(tier, "HOT Follow-up")
    priority = action.get("task_priority") or HOT_TASK_PRIORITY

    sla_minutes = action.get("sla_minutes") or HOT_SLA_MINUTES.get(tier, 480)
    sla_due = action.get("sla_due_at") or (
        datetime.now(timezone.utc) + timedelta(minutes=sla_minutes)
    ).isoformat()
    # Notion `date` property uses YYYY-MM-DD; preserve ISO timestamp in the
    # description so the rep still sees the exact minute.
    try:
        sla_due_dt = datetime.fromisoformat(sla_due.replace("Z", "+00:00"))
    except ValueError:
        sla_due_dt = datetime.now(timezone.utc) + timedelta(minutes=sla_minutes)

    reasons_str = "; ".join(action.get("reasons") or [])
    description = (
        f"🔥 HOT Escalation ({tier}) — HOT Score {action.get('hot_score', 0):.1f}/100\n"
        f"Path: {action.get('path')}  |  Channel: {action.get('channel')}\n"
        f"SLA due: {sla_due}\n"
        f"Reply intent: {action.get('reply_intent') or '—'}\n"
        f"Reason: {action.get('path_reason') or '—'}\n"
        f"Signals: {reasons_str or '—'}"
    )[:1990]

    contact_id = action.get("contact_id")
    contact_name = action.get("contact_name") or contact_id

    props: Dict[str, Any] = {
        "Task Title":       {"title": [{"text": {"content": f"🔥 HOT {tier} — {contact_name}"[:300]}}]},
        "Priority":         {"select": {"name": priority}},
        "Status":           {"status": {"name": "Not Started"}},
        "Due Date":         {"date": {"start": sla_due_dt.strftime("%Y-%m-%d")}},
        "Task Type":        {"select": {"name": task_type}},
        "Description":      {"rich_text": [{"text": {"content": description}}]},
        "Expected Outcome": {"rich_text": [{"text": {"content":
            f"Respond within {sla_minutes} minutes — call/message before SLA expires."
        }}]},
        "Auto Created":     {"checkbox": True},
        "Automation Type":  {"select": {"name": "HOT Escalation"}},
        "Trigger Rule":     {"rich_text": [{"text": {"content":
            f"escalation_engine v1.0 — tier={tier} path={action.get('path')} score={action.get('hot_score', 0):.1f}"
        }}]},
    }

    # Optional task owner if the caller passed it through
    if action.get("task_owner"):
        props["Task Owner"] = {"select": {"name": action["task_owner"]}}

    # Link to the contact page if caller provided a page_id (not the Apollo ID).
    contact_page_id = action.get("contact_page_id")
    if contact_page_id:
        props["Contact"] = {"relation": [{"id": contact_page_id}]}

    # Link to company if present
    company_page_id = action.get("company_page_id")
    if company_page_id:
        props["Company"] = {"relation": [{"id": company_page_id}]}

    return props


def create_priority_task(action: Dict[str, Any],
                          *, dry_run: bool = True) -> Optional[str]:
    """Create a Notion Task for a Path 1 priority_task RoutedAction.

    Returns the new page_id on success, None on failure or dry_run.
    """
    env = _get_notion_env()
    if not env["NOTION_API_KEY"] or not env["NOTION_DATABASE_ID_TASKS"]:
        logger.warning("[Engine] NOTION_API_KEY / NOTION_DATABASE_ID_TASKS not set — "
                       "cannot create task for %s", action.get("contact_id"))
        return None

    if dry_run:
        logger.info("[Engine][dry-run] Would create HOT task for %s (tier=%s, score=%.1f)",
                    action.get("contact_id"), action.get("tier"),
                    action.get("hot_score", 0.0))
        return None

    props = _build_task_properties(action)

    # Late import to avoid hard dependency on requests when only running self-tests
    try:
        import requests  # type: ignore
    except ImportError:
        logger.error("[Engine] requests library not available — cannot POST to Notion")
        return None

    headers = {
        "Authorization":   f"Bearer {env['NOTION_API_KEY']}",
        "Content-Type":    "application/json",
        "Notion-Version":  "2022-06-28",
    }
    body = {
        "parent":     {"database_id": env["NOTION_DATABASE_ID_TASKS"]},
        "properties": props,
    }
    try:
        resp = requests.post("https://api.notion.com/v1/pages",
                             headers=headers, json=body, timeout=30)
        if resp.status_code >= 400:
            logger.error("[Engine] Notion task POST failed: %s %s",
                         resp.status_code, resp.text[:300])
            return None
        return resp.json().get("id")
    except Exception as e:
        logger.error("[Engine] Notion task POST threw: %s", e)
        return None


# ─── Meeting acceleration (Path 3) ──────────────────────────────────────────
# We do NOT directly write a Meeting here — meeting_tracker.py is the single
# writer for that DB. Instead we emit a `meeting_acceleration_queued` event
# that meeting_tracker can consume.


def emit_meeting_acceleration(action: Dict[str, Any], *, dry_run: bool = True) -> None:
    if dry_run:
        logger.info("[Engine][dry-run] Would emit meeting_acceleration for %s",
                    action.get("contact_id"))
        return
    _append_event("meeting_acceleration_queued", action)


# ─── Core orchestrator ───────────────────────────────────────────────────────


def run_escalation(signal_bundles: List[Dict[str, Any]],
                    *,
                    dry_run: bool = True) -> Dict[str, Any]:
    """Run the full pipeline for a batch of signal bundles.

    signal_bundles: list of dicts shaped for hot_lead_detector.score_contact().
    Returns a summary dict.
    """
    logger.info("[Engine] Starting run over %d signal bundle(s) (dry_run=%s)",
                len(signal_bundles), dry_run)

    # 1) Detect
    detections = detect_batch(signal_bundles)  # filters out non-HOT
    logger.info("[Engine] Detector: %d HOT leads out of %d bundles",
                len(detections), len(signal_bundles))

    # Index signal bundles by contact_id for policy lookup.
    bundle_by_cid = {str(b.get("contact_id")): b for b in signal_bundles if b.get("contact_id")}

    # 2) Policy + 3) Route  →  RoutedAction list
    routed: List[Dict[str, Any]] = []
    engine_deduped = 0
    for det in detections:
        cid = str(det.get("contact_id"))
        bundle = bundle_by_cid.get(cid, {})

        # Dedup check (early exit before policy/router work).
        if should_skip_duplicate(cid):
            _append_event("escalation_deduped", det)
            engine_deduped += 1
            continue

        policy_payload = {
            "contact_id":      det.get("contact_id"),
            "intent":          (bundle.get("reply_intent") or det.get("reply_intent")),
            "tier":            det.get("tier"),
            "in_sequence":     bool(bundle.get("in_sequence", False)),
            "sequence_name":   bundle.get("sequence_name"),
            "stop_sequence":   bool(bundle.get("stop_sequence", False)),
            "pause_sequence":  bool(bundle.get("pause_sequence", False)),
        }
        policy = decide_policy(policy_payload)

        # Build the decision input for the router.
        expires_hours = ESCALATION_EXPIRY_HOURS.get(det.get("tier"), 24)
        decision = {
            "contact_id":       det.get("contact_id"),
            "tier":             det.get("tier"),
            "hot_score":        det.get("hot_score"),
            "reply_intent":     policy_payload["intent"],
            "policy_verdict":   policy.get("verdict", "keep"),
            "sequence_name":    bundle.get("sequence_name"),
            "contact_channels": bundle.get("contact_channels") or {},
            "expires_at":       (datetime.now(timezone.utc)
                                  + timedelta(hours=expires_hours)).isoformat(),
            "sla_minutes":      det.get("sla_minutes"),
            "reasons":          det.get("reasons") or [],
        }
        action = route_action(decision)
        if not action:
            logger.info("[Engine] No action for contact %s — skipping", cid)
            continue

        # Carry through extra fields the RoutedAction writer/task builder may want.
        action["contact_name"]    = bundle.get("contact_name")
        action["contact_page_id"] = bundle.get("contact_page_id")
        action["company_page_id"] = bundle.get("company_page_id")
        action["task_owner"]      = bundle.get("contact_owner") or bundle.get("company_owner")
        action["target"]          = action.get("target") or (bundle.get("contact_channels") or {}).get(action.get("channel"))

        routed.append(action)

    logger.info("[Engine] Routed %d action(s)", len(routed))

    # 4) Enqueue — writes channel queues + state, logs each as escalation_queued
    queue_summary = enqueue_actions(routed, dry_run=dry_run)

    # 5) Path-specific side effects
    priority_actions = queue_summary.get("priority_task_actions") or []
    meeting_actions = queue_summary.get("meeting_acceleration_actions") or []
    tasks_created = 0
    meetings_emitted = 0

    for a in priority_actions:
        new_id = create_priority_task(a, dry_run=dry_run)
        if new_id:
            tasks_created += 1
            _append_event("escalation_notion_task_created",
                          {"contact_id": a.get("contact_id"),
                           "task_page_id": new_id,
                           "tier": a.get("tier")})

    for a in meeting_actions:
        emit_meeting_acceleration(a, dry_run=dry_run)
        meetings_emitted += 1

    summary = {
        "generated_at":        datetime.now(timezone.utc).isoformat(),
        "dry_run":             dry_run,
        "bundles_in":          len(signal_bundles),
        "detections":          len(detections),
        "routed":              len(routed),
        "tasks_created":       tasks_created,
        "meetings_emitted":    meetings_emitted,
        "channel_queues":      queue_summary.get("channel_queues") or {},
        "skipped_duplicate":   (queue_summary.get("skipped_duplicate") or 0) + engine_deduped,
        "skipped_invalid":     queue_summary.get("skipped_invalid") or 0,
        "tier_distribution":   {t: sum(1 for d in detections if d.get("tier") == t)
                                 for t in ALL_TIERS},
    }

    logger.info(
        "[Engine] Done. bundles=%d detections=%d routed=%d tasks=%d meetings=%d channel_queues=%s%s",
        summary["bundles_in"], summary["detections"], summary["routed"],
        summary["tasks_created"], summary["meetings_emitted"],
        {k: v.get("count") for k, v in summary["channel_queues"].items()},
        " [dry-run]" if dry_run else "",
    )
    return summary


# ─── CLI ────────────────────────────────────────────────────────────────────


def _load_bundles_from_file(path: str) -> List[Dict[str, Any]]:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and "bundles" in data:
        return data["bundles"]
    raise ValueError(f"{path}: expected a list of bundles or {{\"bundles\": [...]}}")


def main() -> int:
    parser = argparse.ArgumentParser(description="HOT Lead Escalation Engine")
    parser.add_argument("--input", help="Path to a JSON file containing signal bundles")
    parser.add_argument("--live", action="store_true",
                        help="Pull candidate bundles from webhook inbox + Notion HOT scan "
                             "via escalation_live.build_live_bundles().")
    parser.add_argument("--lookback-minutes", type=int,
                        default=LIVE_DEFAULT_LOOKBACK_MINUTES,
                        help=f"Lookback window for --live mode "
                             f"(default: {LIVE_DEFAULT_LOOKBACK_MINUTES} min)")
    parser.add_argument("--no-webhooks", action="store_true",
                        help="Skip the webhook inbox stream in --live mode "
                             "(still drains state? NO — inbox preserved).")
    parser.add_argument("--no-notion", action="store_true",
                        help="Skip the Notion HOT candidate scan in --live mode.")
    parser.add_argument("--notion-limit", type=int, default=LIVE_NOTION_FETCH_LIMIT,
                        help=f"Max Notion pages to scan in --live mode "
                             f"(default: {LIVE_NOTION_FETCH_LIMIT})")
    parser.add_argument("--execute", action="store_true",
                        help="Apply side effects (create Notion tasks, write queue files). "
                             "Default is dry-run.")
    parser.add_argument("--self-test", action="store_true",
                        help="Run in-memory self-test and exit.")
    args = parser.parse_args()

    if args.self_test:
        return _self_test()

    if args.live:
        if args.input:
            print("[Engine] --live and --input are mutually exclusive. Pick one.",
                  file=sys.stderr)
            return 2
        try:
            from escalation_live import build_live_bundles  # local import
        except ImportError as e:
            print(f"[Engine] Failed to import escalation_live: {e}", file=sys.stderr)
            return 2

        live = build_live_bundles(
            since_minutes=args.lookback_minutes,
            include_webhooks=not args.no_webhooks,
            include_notion=not args.no_notion,
            notion_limit=args.notion_limit,
        )
        bundles = live.get("bundles") or []
        live_stats = live.get("stats") or {}
        logger.info("[Engine] --live ingest: %s", live_stats)
        print(f"[Engine] --live ingest stats: {json.dumps(live_stats)}", file=sys.stderr)

        if not bundles:
            print("[Engine] --live mode: no bundles in lookback window — nothing to do.",
                  file=sys.stderr)
            return 0

        dry_run = not args.execute
        summary = run_escalation(bundles, dry_run=dry_run)
        summary["live_ingest"] = live_stats
        print(json.dumps(summary, indent=2, default=str))
        return 0

    if not args.input:
        parser.print_help()
        return 2

    bundles = _load_bundles_from_file(args.input)
    dry_run = not args.execute
    summary = run_escalation(bundles, dry_run=dry_run)
    print(json.dumps(summary, indent=2, default=str))
    return 0


# ─── CLI self-test ───────────────────────────────────────────────────────────


def _self_test() -> int:
    """Run the full pipeline against synthetic bundles in an isolated tempdir."""
    import tempfile
    print("=== Escalation Engine — Self-Test ===\n")
    passed = failed = 0

    # Monkey-patch escalation_queue module paths so we don't pollute prod state.
    tmpdir = tempfile.mkdtemp(prefix="escalation_engine_test_")
    import escalation_queue as eq
    eq.ESCALATION_STATE_FILE = os.path.join(tmpdir, "state.json")
    eq.ESCALATION_EVENTS_FILE = os.path.join(tmpdir, "events.jsonl")
    eq.WHATSAPP_QUEUE_FILE = os.path.join(tmpdir, "whatsapp_queue.json")
    eq.PHONE_QUEUE_FILE = os.path.join(tmpdir, "phone_queue.json")
    eq.EMAIL_QUEUE_FILE = os.path.join(tmpdir, "email_queue.json")
    eq.STATS_DIR = tmpdir
    eq.LOG_DIR = tmpdir
    eq.QUEUE_DIR = tmpdir

    now = datetime.now(timezone.utc)
    iso = lambda t: t.isoformat()

    # Bundle 1: CFO at a bank, requested a meeting — should → H1 + meeting_accelerate
    # Bundle 2: VP at retail, repeated opens — should → lower tier, manual_outreach
    # Bundle 3: Intern at entertainment — should NOT classify HOT
    # Bundle 4: Head of sales at fintech with pricing reply — should → priority_task
    bundles = [
        {
            "contact_id":   "c_cfo_bank",
            "contact_name": "Khalid CFO",
            "title":        "Chief Financial Officer",
            "seniority":    "c_suite",
            "role":         "cfo",
            "industry":     "banking",
            "employee_count": 8000,
            "reply_intent":     "meeting_request",
            "reply_intent_confidence": 0.95,
            "reply_received_at": iso(now - timedelta(hours=1)),
            "email_open_count":  4,
            "replied":           True,
            "last_engaged_at":   iso(now - timedelta(hours=1)),
            "in_sequence":       True,
            "sequence_name":     "seq_cfo_A",
            "contact_channels":  {"email": "cfo@bank.com", "phone": "+9665000001",
                                   "whatsapp": "+9665000001"},
        },
        {
            "contact_id":   "c_vp_retail",
            "contact_name": "Retail VP",
            "title":        "VP of Finance",
            "seniority":    "vp",
            "role":         "vp_finance",
            "industry":     "retail",
            "employee_count": 500,
            "reply_intent":     None,
            "email_open_count":  3,
            "repeated_engagement_detected": True,
            "last_engaged_at":   iso(now - timedelta(hours=5)),
            "in_sequence":       True,
            "sequence_name":     "seq_vp_B",
            "contact_channels":  {"email": "vp@retail.com"},
        },
        {
            "contact_id":   "c_intern",
            "contact_name": "Intern",
            "title":        "Intern",
            "seniority":    "intern",
            "role":         "manager",
            "industry":     "entertainment",
            "employee_count": 50,
            "reply_intent":     None,
            "email_open_count":  1,
            "last_engaged_at":   iso(now - timedelta(hours=12)),
            "in_sequence":       False,
            "contact_channels":  {"email": "intern@ent.com"},
        },
        {
            "contact_id":   "c_headsales_fintech",
            "contact_name": "FinTech Head of Sales",
            "title":        "Head of Sales",
            "seniority":    "head",
            "role":         "head_sales",
            "industry":     "fintech",
            "employee_count": 1200,
            "reply_intent":     "pricing_request",
            "reply_intent_confidence": 0.9,
            "reply_received_at": iso(now - timedelta(hours=2)),
            "email_open_count":  5,
            "replied":           True,
            "last_engaged_at":   iso(now - timedelta(hours=2)),
            "in_sequence":       True,
            "sequence_name":     "seq_hs_C",
            "contact_channels":  {"email": "hs@fintech.com", "whatsapp": "+9665000002"},
        },
    ]

    summary = run_escalation(bundles, dry_run=True)
    print(f"  bundles_in       : {summary['bundles_in']}")
    print(f"  detections       : {summary['detections']}")
    print(f"  routed           : {summary['routed']}")
    print(f"  tasks_created    : {summary['tasks_created']}  (expected 0 in dry-run)")
    print(f"  meetings_emitted : {summary['meetings_emitted']}")
    print(f"  tier_distribution: {summary['tier_distribution']}")
    print(f"  skipped_duplicate: {summary['skipped_duplicate']}")

    if summary["bundles_in"] == 4:
        print("  [PASS] 4 bundles processed"); passed += 1
    else:
        print(f"  [FAIL] expected 4, got {summary['bundles_in']}"); failed += 1

    if summary["detections"] >= 2:
        print("  [PASS] at least 2 HOT detections (bank CFO + fintech head_sales)"); passed += 1
    else:
        print(f"  [FAIL] expected ≥2 detections, got {summary['detections']}"); failed += 1

    if summary["routed"] >= 2:
        print("  [PASS] at least 2 routed actions"); passed += 1
    else:
        print(f"  [FAIL] expected ≥2 routed, got {summary['routed']}"); failed += 1

    # The bank CFO requested a meeting → meeting_accelerate emitted.
    if summary["meetings_emitted"] >= 1:
        print("  [PASS] at least 1 meeting acceleration emitted"); passed += 1
    else:
        print(f"  [FAIL] expected ≥1 meeting, got {summary['meetings_emitted']}"); failed += 1

    # tasks_created should be 0 in dry-run
    if summary["tasks_created"] == 0:
        print("  [PASS] 0 tasks created in dry-run (correct)"); passed += 1
    else:
        print(f"  [FAIL] dry-run should not create tasks, got {summary['tasks_created']}"); failed += 1

    # Re-run — everything should be deduped
    summary2 = run_escalation(bundles, dry_run=True)
    # Dry-run doesn't write state, so dedup won't fire — acceptable.
    # Exercise real dedup by writing state (non-dry-run) and re-running.
    summary3 = run_escalation(bundles, dry_run=False)
    summary4 = run_escalation(bundles, dry_run=False)
    if summary4["routed"] == 0 and summary4["skipped_duplicate"] >= summary3["routed"]:
        print("  [PASS] second non-dry-run pass fully deduped"); passed += 1
    else:
        print(f"  [FAIL] dedup didn't fire: pass3_routed={summary3['routed']} "
              f"pass4_routed={summary4['routed']} pass4_dup={summary4['skipped_duplicate']}")
        failed += 1

    # Cleanup
    import shutil
    shutil.rmtree(tmpdir, ignore_errors=True)

    print(f"\n=== {passed} passed, {failed} failed ===")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
