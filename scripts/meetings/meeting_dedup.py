#!/usr/bin/env python3
"""
AI Sales OS — Meeting Dedup Key Generator.

Extracted from meeting_tracker.py v2.0. No business logic changes.
"""


def build_meeting_dedup_key(event_summary: str, event_start: str) -> str:
    """Create a dedup key from summary + date."""
    date_part = event_start[:10] if event_start else ""
    return f"{event_summary.strip().lower()}|{date_part}"
