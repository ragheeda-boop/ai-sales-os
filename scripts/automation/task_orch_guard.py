#!/usr/bin/env python3
"""Pipeline orchestration guard — determines whether a contact is blocked from automation."""

import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import sys
import logging
from typing import Dict, Tuple

sys.path.insert(0, os.path.dirname(__file__))
from core.constants import (
    EXEC_MODE_PAUSED, EXEC_MODE_MANUAL,
    ROUTING_AUTH_CONFLICT_HOLD,
    PRIMARY_PIPELINE_APOLLO,
    CHANNEL_WHATSAPP,
)

logger = logging.getLogger(__name__)


def _is_orchestration_blocked(info: Dict) -> Tuple[bool, str]:
    """
    Return (blocked: bool, reason: str) based on Pipeline Orchestration fields.

    Rules (in priority order):
      1. Execution Mode = Paused → BLOCK (DNC / conflict hold)
      2. Execution Mode = Manual-Only → BLOCK (human-only, no automation)
      3. Routing Authority = Conflict-Hold → BLOCK (cross-pipeline conflict)
      4. Primary Pipeline is set but NOT Apollo → BLOCK (wrong engine for this record)
         Exception: if Primary Pipeline is empty (orchestrator not yet run), ALLOW
         so we don't break the pipeline for un-orchestrated records.
      5. Preferred Channel = WhatsApp → BLOCK (not an email-sequence contact)
         Exception: if channel is empty, ALLOW.

    Safety note: If orchestration fields are all empty (orchestrator not yet run),
    ALL contacts pass through. The guard only fires once tags are written.
    """
    exec_mode       = info.get("execution_mode", "")
    routing_auth    = info.get("routing_authority", "")
    primary_pipeline = info.get("primary_pipeline", "")
    preferred_channel = info.get("preferred_channel", "")
    conflict_status  = info.get("conflict_status", "")

    # Block 1: explicitly paused
    if exec_mode == EXEC_MODE_PAUSED:
        return True, f"Execution Mode={exec_mode}"

    # Block 2: manual-only
    if exec_mode == EXEC_MODE_MANUAL:
        return True, f"Execution Mode={exec_mode} (manual-only pipeline)"

    # Block 3: conflict hold
    if routing_auth == ROUTING_AUTH_CONFLICT_HOLD:
        return True, f"Routing Authority={routing_auth} (conflict pending review)"

    # Block 4: non-Apollo primary pipeline (once tagged)
    if primary_pipeline and primary_pipeline != PRIMARY_PIPELINE_APOLLO:
        return True, f"Primary Pipeline={primary_pipeline} (not Apollo — wrong engine)"

    # Block 5: WhatsApp-preferred contacts (EO / Contractors)
    if preferred_channel == CHANNEL_WHATSAPP:
        return True, f"Preferred Channel={preferred_channel} (use channel_router instead)"

    return False, ""
