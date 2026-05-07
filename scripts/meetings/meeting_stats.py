#!/usr/bin/env python3
"""
AI Sales OS — Meeting Stats Persistence.

Extracted from meeting_tracker.py v2.0. No business logic changes.
"""
import os
import json
import logging

logger = logging.getLogger(__name__)


def save_meeting_stats(stats: dict, script_dir: str) -> None:
    """Save meeting tracker stats to JSON file."""
    stats_file = os.path.join(script_dir, "last_meeting_tracker_stats.json")
    try:
        with open(stats_file, "w") as f:
            json.dump(stats, f, indent=2)
    except Exception as e:
        logger.warning(f"Could not save stats: {e}")
