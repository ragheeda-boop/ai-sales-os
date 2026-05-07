#!/usr/bin/env python3
"""
Unified Decision Engine v2.1 — CLI Wrapper

Modes:
  --shadow        : decide + log only (DEFAULT)
  --calls-only    : execute CALL only
  --execute       : execute all actions
  --kill-switch   : stop immediately

Rollout:
  Phase 1 (3-5 days): --shadow
  Phase 2:          --calls-only
  Phase 3:          --execute (after reviewing duplicate rate, NO_ACTION rate, CALL accuracy)
"""

import sys
import os
import json
import argparse
from datetime import datetime, timezone

# Ensure scripts/ is on path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from core.constants import *
    from decision.unified_engine import (
        decide_action,
        persist_contact_state,
        persist_last_action,
        execute_action,
        DecisionTrace
    )
except ImportError as e:
    print(f"Import error: {e}")
    sys.exit(1)


def load_notion_contacts():
    """Stub: load contacts from Notion. Real impl calls Notion API."""
    print("[STUB] Loading contacts from Notion...")
    return []


def load_notion_companies():
    """Stub: load companies from Notion. Real impl calls Notion API."""
    print("[STUB] Loading companies from Notion...")
    return {}


def get_mode(args):
    """Determine execution mode from args."""
    if args.kill_switch:
        return DECISION_MODE_KILL_SWITCH
    elif args.execute:
        return DECISION_MODE_EXECUTE
    elif args.calls_only:
        return DECISION_MODE_CALLS_ONLY
    else:
        return DECISION_MODE_SHADOW


def main():
    parser = argparse.ArgumentParser(description="Unified Decision Engine v2.1")
    parser.add_argument("--shadow", action="store_true", help="Shadow mode: decide + log only (default)")
    parser.add_argument("--calls-only", action="store_true", help="Execute CALL actions only")
    parser.add_argument("--execute", action="store_true", help="Execute all actions")
    parser.add_argument("--kill-switch", action="store_true", help="Stop immediately")
    parser.add_argument("--dry-run", action="store_true", help="Alias for --shadow")
    parser.add_argument("--limit", type=int, default=0, help="Max contacts to process (0=all)")
    args = parser.parse_args()

    mode = get_mode(args)

    # Kill switch env var check
    if os.getenv(KILL_SWITCH_ENV_VAR) == "true":
        print(f"Kill switch enabled ({KILL_SWITCH_ENV_VAR}=true). Exiting.")
        return

    print(f"Unified Decision Engine v2.1 — Mode: {mode}")
    print(f"Started at: {datetime.now(timezone.utc).isoformat()}")

    # Kill-switch mode
    if mode == DECISION_MODE_KILL_SWITCH:
        print("Kill switch mode: would stop all execution.")
        return

    # Load data
    contacts = load_notion_contacts()
    companies = load_notion_companies()

    if not contacts:
        print("No contacts loaded. Exiting.")
        return

    # Process contacts
    processed = 0
    stats = {
        "total": 0,
        "NO_ACTION": 0,
        "CALL": 0,
        "WHATSAPP": 0,
        "LINKEDIN": 0,
        "EMAIL_SEQUENCE": 0,
        "ESCALATION": 0,
        "dedup_blocked": 0,
        "errors": 0,
    }

    notion_token = os.getenv("NOTION_API_KEY", "")

    for contact in contacts:
        if args.limit > 0 and processed >= args.limit:
            break

        company_id = contact.get("company_id")
        company = companies.get(company_id, {})

        # Decide
        trace = decide_action(contact, company, mode=mode)
        stats["total"] += 1

        # Count action
        action = trace.action
        if action in stats:
            stats[action] += 1
        else:
            stats[action] = 1

        if trace.winning_rule == "dedup_blocked":
            stats["dedup_blocked"] += 1

        # Persist Contact State (shadow: log only, no Notion write)
        # NOTE: In shadow mode, state is computed but NOT written to Notion.
        # Remove this condition to enable visibility in shadow mode.
        if trace.state and notion_token and mode != DECISION_MODE_SHADOW:
            success = persist_contact_state(contact["id"], trace.state, notion_token)
            trace.state_persisted = success
        elif trace.state:
            trace.state_persisted = False  # Shadow: not persisted

        # Execute based on mode
        executed = False
        if mode in [DECISION_MODE_EXECUTE, DECISION_MODE_CALLS_ONLY]:
            if action != "NO_ACTION":
                # calls-only: only execute CALL
                if mode == DECISION_MODE_CALLS_ONLY and action != "CALL":
                    print(f"  [CALLS-ONLY] Skip {action} for {trace.contact_name}")
                    continue

                success, msg = execute_action(contact, company, trace, notion_token)
                trace.executed = success
                if not success:
                    trace.error = msg
                    stats["errors"] += 1

                # Persist Last Action after successful execution
                if success and trace.dedup_check_passed and notion_token:
                    persist_last_action(contact["id"], action, trace, notion_token)

        processed += 1

        # Progress log (every 50 contacts)
        if processed % 50 == 0:
            print(f"  Processed {processed}/{len(contacts)} contacts...")

    # Print stats
    print("\n" + "="*60)
    print("DECISION ENGINE v2.1 — RUN COMPLETE")
    print("="*60)
    print(f"Mode: {mode}")
    print(f"Total processed: {stats['total']}")
    print(f"  NO_ACTION:        {stats.get('NO_ACTION', 0)}")
    print(f"  CALL:              {stats.get('CALL', 0)}")
    print(f"  WHATSAPP:          {stats.get('WHATSAPP', 0)}")
    print(f"  LINKEDIN:          {stats.get('LINKEDIN', 0)}")
    print(f"  EMAIL_SEQUENCE:    {stats.get('EMAIL_SEQUENCE', 0)}")
    print(f"  ESCALATION:        {stats.get('ESCALATION', 0)}")
    print(f"  Dedup blocked:     {stats.get('dedup_blocked', 0)}")
    print(f"  Errors:            {stats.get('errors', 0)}")
    print(f"\nLog: data/logs/decision_trace.jsonl")
    print("="*60)


if __name__ == "__main__":
    main()
