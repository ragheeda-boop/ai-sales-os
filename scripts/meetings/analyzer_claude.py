#!/usr/bin/env python3
"""Meeting analyzer — Claude API module."""

import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import sys
import json
import logging
from typing import Dict, Optional

sys.path.insert(0, os.path.dirname(__file__))

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
CLAUDE_MODEL = "claude-sonnet-4-20250514"
CLAUDE_MAX_TOKENS = 2000

logger = logging.getLogger(__name__)

ANALYSIS_PROMPT = """You are a sales intelligence analyst for AI Sales OS. Analyze this meeting and return ONLY valid JSON (no markdown, no explanation).

Meeting Title: {title}
Meeting Type: {meeting_type}
Date: {date}
Agenda: {agenda}
Notes: {notes}

Return this exact JSON structure:
{{
  "outcome": "Positive" | "Neutral" | "Negative" | "No Show",
  "key_takeaways": "2-3 sentence summary of what matters most",
  "decision_made": "What was decided, or 'No decision made'",
  "next_steps": "Specific follow-up actions with who and when",
  "buying_signals": ["signal1", "signal2"],
  "objections": ["objection1", "objection2"],
  "opportunity_signal": true | false,
  "estimated_deal_value": null | number,
  "contact_stage": "Lead" | "Prospect" | "Engaged" | "Customer" | null,
  "follow_up_task": {{
    "needed": true | false,
    "title": "Task title",
    "priority": "Critical" | "High" | "Medium",
    "due_days": 3,
    "type": "Follow-up" | "Demo" | "Proposal" | "Review",
    "context": "Why this task is needed",
    "expected_outcome": "What success looks like"
  }}
}}

Rules:
- Be specific, not generic. Use details from the notes.
- If notes are thin, say so in key_takeaways and set outcome to "Neutral".
- buying_signals and objections can be empty arrays.
- opportunity_signal = true ONLY if there are real buying signals.
- contact_stage = null if no change is warranted.
- due_days = number of days from today for the follow-up task.
"""


def analyze_meeting_with_claude(meeting: Dict) -> Optional[Dict]:
    """Send meeting data to Claude API and get structured analysis."""
    import requests

    if not ANTHROPIC_API_KEY:
        logger.error("ANTHROPIC_API_KEY not set — cannot analyze meetings")
        return None

    prompt = ANALYSIS_PROMPT.format(
        title=meeting.get("title", ""),
        meeting_type=meeting.get("type", ""),
        date=meeting.get("scheduled", ""),
        agenda=meeting.get("agenda", ""),
        notes=meeting.get("notes", ""),
    )

    try:
        resp = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": ANTHROPIC_API_KEY,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": CLAUDE_MODEL,
                "max_tokens": CLAUDE_MAX_TOKENS,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=60,
        )

        if resp.status_code != 200:
            logger.error(f"Claude API error {resp.status_code}: {resp.text[:200]}")
            return None

        data = resp.json()
        content = data.get("content", [{}])[0].get("text", "")

        # Parse JSON from response (handle potential markdown wrapping)
        json_str = content.strip()
        if json_str.startswith("```"):
            json_str = json_str.split("\n", 1)[1].rsplit("```", 1)[0]

        analysis = json.loads(json_str)
        logger.info(f"  Claude analysis: outcome={analysis.get('outcome')}, "
                     f"opportunity={analysis.get('opportunity_signal')}")
        return analysis

    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse Claude response as JSON: {e}")
        logger.debug(f"Raw response: {content[:500]}")
        return None
    except Exception as e:
        logger.error(f"Claude API request failed: {e}")
        return None
