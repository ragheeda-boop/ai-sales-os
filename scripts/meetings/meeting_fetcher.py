#!/usr/bin/env python3
"""
AI Sales OS — Meeting Fetcher.

Extracted from meeting_tracker.py v2.0. No business logic changes.
Handles all Notion and Calendar data fetching.
"""
import os
import sys
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Set

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.notion_helpers import (
    NOTION_DATABASE_ID_CONTACTS,
    rate_limiter,
    notion_request,
    NOTION_BASE_URL,
)
from core.constants import (
    FIELD_FULL_NAME, FIELD_EMAIL, FIELD_MEETING_BOOKED,
    FIELD_OUTREACH_STATUS, FIELD_LEAD_TIER,
    FIELD_LEAD_SCORE, FIELD_COMPANY_RELATION,
    FIELD_MEETING_TITLE, FIELD_MEETING_TYPE, FIELD_MEETING_SCHEDULED_DATE,
    FIELD_MEETING_OUTCOME, FIELD_MEETING_CONTACT, FIELD_MEETING_COMPANY,
    FIELD_PRIMARY_COMPANY_OWNER, FIELD_COMPANY_STAGE,
)

logger = logging.getLogger(__name__)

NOTION_DATABASE_ID_MEETINGS = os.getenv("NOTION_DATABASE_ID_MEETINGS")
GOOGLE_CALENDAR_CREDENTIALS = os.getenv("GOOGLE_CALENDAR_CREDENTIALS")


# ─── Google Calendar ─────────────────────────────────────────────────────────


def get_calendar_service():
    """Build Google Calendar API service from credentials."""
    try:
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
    except ImportError:
        logger.error(
            "Google API libraries not installed. "
            "Run: pip install google-api-python-client google-auth-oauthlib"
        )
        return None

    if not GOOGLE_CALENDAR_CREDENTIALS:
        logger.warning("GOOGLE_CALENDAR_CREDENTIALS not set \u2014 calendar sync disabled")
        return None

    try:
        creds_data = json.loads(GOOGLE_CALENDAR_CREDENTIALS)
        creds = Credentials.from_authorized_user_info(creds_data)
        service = build("calendar", "v3", credentials=creds, cache_discovery=False)
        return service
    except Exception as e:
        logger.error(f"Failed to initialize Calendar API: {e}")
        return None


def fetch_calendar_events(service, days: int = 2) -> List[Dict]:
    """Fetch calendar events from the last N days."""
    now = datetime.now(timezone.utc)
    time_min = (now - timedelta(days=days)).isoformat()
    time_max = (now + timedelta(days=1)).isoformat()

    events = []
    page_token = None

    while True:
        try:
            result = service.events().list(
                calendarId="primary",
                timeMin=time_min,
                timeMax=time_max,
                maxResults=100,
                singleEvents=True,
                orderBy="startTime",
                pageToken=page_token,
            ).execute()
        except Exception as e:
            logger.error(f"Error fetching calendar events: {e}")
            break

        for event in result.get("items", []):
            if event.get("status") == "cancelled":
                continue

            attendees = event.get("attendees", [])
            if not attendees:
                continue

            start = event.get("start", {})
            end = event.get("end", {})

            start_dt = start.get("dateTime", start.get("date", ""))
            end_dt = end.get("dateTime", end.get("date", ""))

            duration = 0
            try:
                if "T" in start_dt and "T" in end_dt:
                    s = datetime.fromisoformat(start_dt.replace("Z", "+00:00"))
                    e = datetime.fromisoformat(end_dt.replace("Z", "+00:00"))
                    duration = int((e - s).total_seconds() / 60)
            except Exception:
                pass

            events.append({
                "id": event.get("id", ""),
                "summary": event.get("summary", "Untitled Meeting"),
                "description": event.get("description", ""),
                "start": start_dt,
                "end": end_dt,
                "duration": duration,
                "location": event.get("location", ""),
                "hangout_link": event.get("hangoutLink", ""),
                "html_link": event.get("htmlLink", ""),
                "attendees": [
                    a.get("email", "").lower().strip()
                    for a in attendees
                    if a.get("email")
                ],
                "organizer_email": event.get("organizer", {}).get("email", ""),
            })

        page_token = result.get("nextPageToken")
        if not page_token:
            break

    logger.info(f"Fetched {len(events)} calendar events from last {days} days")
    return events


# ─── Notion Contact Lookup ───────────────────────────────────────────────────


def preload_contact_emails() -> Dict[str, Dict]:
    """
    Pre-load contact emails + page IDs + company relations.
    Returns: { email: { page_id, name, company_ids, tier, score } }
    """
    lookup = {}
    cursor = None
    count = 0

    logger.info("Pre-loading contact emails from Notion...")

    while True:
        body = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor

        try:
            resp = notion_request(
                "POST",
                f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_CONTACTS}/query",
                json=body,
            )
            data = resp.json()
        except Exception as e:
            logger.error(f"Error pre-loading contacts: {e}")
            break

        for page in data.get("results", []):
            pid = page["id"]
            props = page.get("properties", {})

            email_val = props.get(FIELD_EMAIL, {}).get("email")
            if not email_val:
                continue

            email = email_val.strip().lower()
            name_items = props.get(FIELD_FULL_NAME, {}).get("title", [])
            name = name_items[0]["text"]["content"] if name_items else "Unknown"

            company_rel = props.get(FIELD_COMPANY_RELATION, {}).get("relation", [])
            company_ids = [r["id"] for r in company_rel] if company_rel else []

            tier_sel = props.get(FIELD_LEAD_TIER, {}).get("select")
            tier = tier_sel.get("name", "") if tier_sel else ""

            score = props.get(FIELD_LEAD_SCORE, {}).get("number", 0) or 0

            lookup[email] = {
                "page_id": pid,
                "name": name,
                "company_ids": company_ids,
                "tier": tier,
                "score": score,
            }
            count += 1

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info(f"Pre-loaded {count} contacts with emails")
    return lookup


def preload_existing_meetings() -> Set[str]:
    """
    Load existing meeting titles to prevent duplicates.
    Returns: set of meeting titles (lowercase).
    """
    if not NOTION_DATABASE_ID_MEETINGS:
        return set()

    titles = set()
    cursor = None

    while True:
        body = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor

        try:
            resp = notion_request(
                "POST",
                f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_MEETINGS}/query",
                json=body,
            )
            data = resp.json()
        except Exception as e:
            logger.error(f"Error pre-loading meetings: {e}")
            break

        for page in data.get("results", []):
            props = page.get("properties", {})
            title_items = props.get(FIELD_MEETING_TITLE, {}).get("title", [])
            if title_items:
                t = title_items[0].get("text", {}).get("content", "").strip().lower()
                if t:
                    titles.add(t)

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info(f"Pre-loaded {len(titles)} existing meetings")
    return titles


# ─── Notion-Native Processing ─────────────────────────────────────────────────


def fetch_unprocessed_meetings(days: int = 7) -> List[Dict]:
    """
    Fetch meetings from Notion Meetings DB that have a linked Contact
    but where the Contact hasn't been updated yet (Meeting Booked != True).
    Also finds meetings without linked contacts that need attention.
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
                    {
                        "property": FIELD_MEETING_SCHEDULED_DATE,
                        "date": {"on_or_after": cutoff},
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
            logger.error(f"Error fetching meetings from Notion: {e}")
            break

        for page in data.get("results", []):
            pid = page["id"]
            props = page.get("properties", {})

            title_items = props.get(FIELD_MEETING_TITLE, {}).get("title", [])
            title = title_items[0]["text"]["content"] if title_items else "Unknown"

            type_sel = props.get(FIELD_MEETING_TYPE, {}).get("select")
            meeting_type = type_sel.get("name", "") if type_sel else ""

            outcome_sel = props.get(FIELD_MEETING_OUTCOME, {}).get("select")
            outcome = outcome_sel.get("name", "") if outcome_sel else ""

            date_prop = props.get(FIELD_MEETING_SCHEDULED_DATE, {}).get("date")
            scheduled = date_prop.get("start", "") if date_prop else ""

            contact_rel = props.get(FIELD_MEETING_CONTACT, {}).get("relation", [])
            contact_ids = [r["id"] for r in contact_rel] if contact_rel else []

            company_rel = props.get(FIELD_MEETING_COMPANY, {}).get("relation", [])
            company_ids = [r["id"] for r in company_rel] if company_rel else []

            results.append({
                "page_id": pid,
                "title": title,
                "type": meeting_type,
                "outcome": outcome,
                "scheduled": scheduled,
                "contact_ids": contact_ids,
                "company_ids": company_ids,
            })

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info(f"Found {len(results)} meetings in Notion (last {days} days)")
    return results


def fetch_contact_meeting_status(contact_id: str) -> Dict:
    """Check if a contact already has Meeting Booked = True."""
    rate_limiter.wait()
    try:
        resp = notion_request("GET", f"{NOTION_BASE_URL}/pages/{contact_id}")
        page = resp.json()
        props = page.get("properties", {})

        name_items = props.get(FIELD_FULL_NAME, {}).get("title", [])
        name = name_items[0]["text"]["content"] if name_items else "Unknown"

        meeting_booked = props.get(FIELD_MEETING_BOOKED, {}).get("checkbox", False)
        outreach_sel = props.get(FIELD_OUTREACH_STATUS, {}).get("select")
        outreach = outreach_sel.get("name", "") if outreach_sel else ""

        return {
            "page_id": contact_id,
            "name": name,
            "meeting_booked": meeting_booked,
            "outreach_status": outreach,
        }
    except Exception as e:
        logger.error(f"Error fetching contact {contact_id}: {e}")
        return {}


def resolve_company_from_contact(contact_id: str) -> Optional[str]:
    """Fetch a contact's linked company ID from Notion."""
    rate_limiter.wait()
    try:
        resp = notion_request("GET", f"{NOTION_BASE_URL}/pages/{contact_id}")
        props = resp.json().get("properties", {})
        comp_rel = props.get(FIELD_COMPANY_RELATION, {}).get("relation", [])
        if comp_rel:
            return comp_rel[0]["id"]
    except Exception as e:
        logger.warning(f"Could not resolve company for contact {contact_id}: {e}")
    return None


def fetch_company_primary_owner(company_id: str) -> str:
    """Fetch Primary Company Owner name from Companies DB."""
    rate_limiter.wait()
    try:
        resp = notion_request("GET", f"{NOTION_BASE_URL}/pages/{company_id}")
        props = resp.json().get("properties", {})
        owner_sel = props.get(FIELD_PRIMARY_COMPANY_OWNER, {}).get("select")
        if owner_sel:
            return owner_sel.get("name", "")
    except Exception as e:
        logger.warning(f"Could not fetch company owner for {company_id}: {e}")
    return ""


def fetch_company_current_stage(company_id: str) -> str:
    """Fetch current Company Stage from Companies DB."""
    rate_limiter.wait()
    try:
        resp = notion_request("GET", f"{NOTION_BASE_URL}/pages/{company_id}")
        props = resp.json().get("properties", {})
        stage_sel = props.get(FIELD_COMPANY_STAGE, {}).get("select")
        if stage_sel:
            return stage_sel.get("name", "")
    except Exception as e:
        logger.warning(f"Could not fetch company stage for {company_id}: {e}")
    return ""
