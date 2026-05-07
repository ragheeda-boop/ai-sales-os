#!/usr/bin/env python3
"""
AI Sales OS — Meeting Payload Builder.

Extracted from meeting_tracker.py v2.0. No business logic changes.
"""
import os
import sys
import logging

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.notion_helpers import create_page, update_page
from core.constants import (
    FIELD_MEETING_TITLE, FIELD_MEETING_TYPE, FIELD_MEETING_SCHEDULED_DATE,
    FIELD_MEETING_DURATION, FIELD_MEETING_NUM_ATTENDEES, FIELD_MEETING_LINK,
    FIELD_MEETING_AGENDA, FIELD_MEETING_CONTACT, FIELD_MEETING_COMPANY,
    FIELD_MEETING_TIMEZONE,
    FIELD_MEETING_BOOKED, FIELD_OUTREACH_STATUS, FIELD_STAGE,
    MEETING_TYPE_DISCOVERY,
    OUTREACH_MEETING_BOOKED,
)

logger = logging.getLogger(__name__)

NOTION_DATABASE_ID_MEETINGS = os.getenv("NOTION_DATABASE_ID_MEETINGS")


def create_meeting_from_event(
    event: dict,
    matched_contacts: list[dict],
    dry_run: bool = False,
) -> str | None:
    """Create a Meeting record in Notion from a calendar event."""
    if not NOTION_DATABASE_ID_MEETINGS:
        logger.error("NOTION_DATABASE_ID_MEETINGS not set")
        return None

    primary = matched_contacts[0]

    properties = {
        FIELD_MEETING_TITLE: {
            "title": [{"text": {"content": event["summary"][:100]}}]
        },
        FIELD_MEETING_TYPE: {"select": {"name": MEETING_TYPE_DISCOVERY}},
        FIELD_MEETING_TIMEZONE: {"select": {"name": "AST (UTC+3)"}},
    }

    if event.get("start"):
        date_obj = {"start": event["start"]}
        if "T" in event["start"]:
            date_obj["start"] = event["start"]
        properties[FIELD_MEETING_SCHEDULED_DATE] = {"date": date_obj}

    if event.get("duration") and event["duration"] > 0:
        properties[FIELD_MEETING_DURATION] = {"number": event["duration"]}

    properties[FIELD_MEETING_NUM_ATTENDEES] = {
        "number": len(event.get("attendees", []))
    }

    link = event.get("hangout_link") or event.get("html_link") or ""
    if link:
        properties[FIELD_MEETING_LINK] = {"url": link}

    desc = event.get("description", "")
    if desc:
        properties[FIELD_MEETING_AGENDA] = {
            "rich_text": [{"text": {"content": desc[:2000]}}]
        }

    properties[FIELD_MEETING_CONTACT] = {
        "relation": [{"id": primary["page_id"]}]
    }

    if primary.get("company_ids"):
        properties[FIELD_MEETING_COMPANY] = {
            "relation": [{"id": primary["company_ids"][0]}]
        }

    if dry_run:
        logger.info(
            f"  [DRY RUN] Would create meeting: {event['summary']} "
            f"| Contact: {primary['name']} | Date: {event.get('start', 'N/A')}"
        )
        return "dry-run-id"

    try:
        page_id = create_page(NOTION_DATABASE_ID_MEETINGS, properties)
        logger.info(f"  Created meeting: {event['summary']} \u2192 {page_id}")
        return page_id
    except Exception as e:
        logger.error(f"  Failed to create meeting '{event['summary']}': {e}")
        return None


def update_contact_meeting_booked(
    contact: dict,
    dry_run: bool = False,
) -> bool:
    """Update contact: Meeting Booked=True, Outreach Status=Meeting Booked, Stage=Engaged."""
    properties = {
        FIELD_MEETING_BOOKED: {"checkbox": True},
    }

    properties[FIELD_OUTREACH_STATUS] = {
        "select": {"name": OUTREACH_MEETING_BOOKED}
    }

    properties[FIELD_STAGE] = {"select": {"name": "Engaged"}}

    if dry_run:
        logger.info(f"  [DRY RUN] Would update contact: {contact['name']} \u2192 Meeting Booked")
        return True

    try:
        update_page(contact["page_id"], properties)
        logger.info(f"  Updated contact: {contact['name']} \u2192 Meeting Booked")
        return True
    except Exception as e:
        logger.error(f"  Failed to update contact {contact['name']}: {e}")
        return False
