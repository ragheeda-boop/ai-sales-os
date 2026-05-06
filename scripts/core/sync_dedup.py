"""
Checkpoint — save/load/clear for dedup sets.

Extracted from daily_sync.py during surgical refactor (2026-05-06).
No business logic changes. Preserves exact behavior.
"""

import logging
import json
import os
from typing import Any, Dict, Optional

logger = logging.getLogger("sync_dedup")

# Moved from daily_sync.py
CHECKPOINT_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "backfill_checkpoint.json"
)


def load_checkpoint() -> Optional[Dict]:
    """Load backfill checkpoint if it exists."""
    if os.path.exists(CHECKPOINT_FILE):
        try:
            with open(CHECKPOINT_FILE, "r") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Could not load checkpoint: {e}")
    return None


def save_checkpoint(data: Dict):
    """Save backfill checkpoint."""
    try:
        with open(CHECKPOINT_FILE, "w") as f:
            json.dump(data, f, indent=2, default=str)
        logger.info(f"Checkpoint saved: {data}")
    except Exception as e:
        logger.warning(f"Could not save checkpoint: {e}")


def clear_checkpoint():
    """Remove checkpoint file after successful completion."""
    if os.path.exists(CHECKPOINT_FILE):
        os.remove(CHECKPOINT_FILE)
        logger.info("Backfill checkpoint cleared (sync complete)")
