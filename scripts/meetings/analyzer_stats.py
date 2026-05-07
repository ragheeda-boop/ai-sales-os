#!/usr/bin/env python3
"""Meeting analyzer — stats persistence module."""

import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import sys
import json
import logging
from datetime import datetime, timezone
from typing import Dict

sys.path.insert(0, os.path.dirname(__file__))

logger = logging.getLogger(__name__)


def save_analyzer_stats(stats: Dict, script_dir: str) -> None:
    """Save analyzer stats to JSON file."""
    stats["timestamp"] = datetime.now(timezone.utc).isoformat()
    stats_file = os.path.join(script_dir, "last_analyzer_stats.json")
    try:
        with open(stats_file, "w") as f:
            json.dump(stats, f, indent=2)
    except Exception as e:
        logger.warning(f"Could not save stats: {e}")
