#!/usr/bin/env python3
"""
AI Sales OS — Opportunity Stats Persistence.

Extracted from opportunity_manager.py v2.0. No business logic changes.
"""
import os
import json
import logging

logger = logging.getLogger(__name__)


def save_opportunity_stats(stats: dict, script_dir: str) -> None:
    """Save opportunity manager stats to JSON file."""
    stats_file = os.path.join(script_dir, "last_opportunity_stats.json")
    try:
        with open(stats_file, "w") as f:
            json.dump(stats, f, indent=2)
    except Exception as e:
        logger.warning(f"Could not save stats: {e}")
