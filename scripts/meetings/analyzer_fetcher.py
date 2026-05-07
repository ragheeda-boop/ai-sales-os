#!/usr/bin/env python3
"""Meeting analyzer — Notion fetch module."""

import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import sys
import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, List

sys.path.insert(0, os.path.dirname(__file__))
from core.notion_helpers import (
    rate_limiter,
    notion_request,
    NOTION_BASE_URL,
)
from core.constants import (
    FIELD_MEETING_TITLE, FIELD_MEETING_TYPE, FIELD_MEETING_SCHEDULED_DATE,
    FIELD_MEETING_OUTCOME, FIELD_MEETING_NOTES, FIELD_MEETING_KEY_TAKEAWAYS,
    FIELD_MEETING_CONTACT, FIELD_MEETING_COMPANY, FIELD_MEETING_AGENDA,
)

NOTION_DATABASE_ID_MEETINGS = os.getenv("NOTION_DATABASE_ID_MEETINGS")

logger = logging.getLogger(__name__)


def fetch_unanalyzed_meetings(days: int = 7) -> List[Dict]:
    """
    Fetch meetings from Notion that have notes/agenda but no Outcome set.
    These are the meetings waiting for AI analysis.
    """
    if not NOTION_DATABASE_ID_MEETINGS:
        return []

    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
    results = []
    cursor = None

    while True:
        body = {
            "page_size": 100,
            "filter": {
                "and": [
                    {"property": FIELD_MEETING_SCHEDULED_DATE, "date": {"on_or_after": cutoff}},
                    {"property": FIELD_MEETING_OUTCOME, "select": {"is_empty": True}},
                    {
                        "or": [
                            {"property": FIELD_MEETING_NOTES, "rich_text": {"is_not_empty": True}},
                            {"property": FIELD_MEETING_AGENDA, "rich_text": {"is_not_empty": True}},
                            {"property": FIELD_MEETING_KEY_TAKEAWAYS, "rich_text": {"is_not_empty": True}},
                        ]
                    },
                ]
            },
            "sorts": [{"property": FIELD_MEETING_SCHEDULED_DATE, "direction": "descending"}],
        }
        if cursor:
            body["start_cursor"] = cursor

        rate_limiter.wait()
        try:
            resp = notion_request(
                "POST",
                f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_MEETINGS}/query",
                json=body,
            )
            data = resp.json()
        except Exception as e:
            logger.error(f"Error fetching meetings: {e}")
            break

        for page in data.get("results", []):
            pid = page["id"]
            props = page.get("properties", {})

            title_items = props.get(FIELD_MEETING_TITLE, {}).get("title", [])
            title = title_items[0]["text"]["content"] if title_items else "Unknown"

            type_sel = props.get(FIELD_MEETING_TYPE, {}).get("select")
            meeting_type = type_sel.get("name", "") if type_sel else ""

            date_prop = props.get(FIELD_MEETING_SCHEDULED_DATE, {}).get("date")
            scheduled = date_prop.get("start", "") if date_prop else ""

            notes_rt = props.get(FIELD_MEETING_NOTES, {}).get("rich_text", [])
            notes = notes_rt[0]["text"]["content"] if notes_rt else ""

            agenda_rt = props.get(FIELD_MEETING_AGENDA, {}).get("rich_text", [])
            agenda = agenda_rt[0]["text"]["content"] if agenda_rt else ""

            takeaways_rt = props.get(FIELD_MEETING_KEY_TAKEAWAYS, {}).get("rich_text", [])
            takeaways = takeaways_rt[0]["text"]["content"] if takeaways_rt else ""

            # Get linked contact(s)
            contact_rel = props.get(FIELD_MEETING_CONTACT, {}).get("relation", [])
            contact_ids = [r["id"] for r in contact_rel] if contact_rel else []

            # Get linked company
            company_rel = props.get(FIELD_MEETING_COMPANY, {}).get("relation", [])
            company_ids = [r["id"] for r in company_rel] if company_rel else []

            results.append({
                "page_id": pid,
                "title": title,
                "type": meeting_type,
                "scheduled": scheduled,
                "notes": notes or takeaways,  # Use whatever text is available
                "agenda": agenda,
                "contact_ids": contact_ids,
                "company_ids": company_ids,
            })

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info(f"Found {len(results)} unanalyzed meetings (last {days} days)")
    return results
