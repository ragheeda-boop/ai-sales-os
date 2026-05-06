"""
Contact/Account Filtering — owner/email gates + Activation-First.

Extacted from daily_sync.py during surgical refactor (2026-05-06).
No business logic changes. Preserves exact filtering behavior.
"""

import logging
from typing import Dict, List

from core.constants import (
    CAMPAIGN_FAILED_STATUSES,
)
from core.sync_stats import SyncStats

logger = logging.getLogger("sync_filters")


def _contact_has_email_sent(contact: Dict) -> bool:
    """Check if a contact has had at least one email actually sent.

    Requires: emailer_campaign_ids is non-empty AND at least one
    campaign status is not 'failed'. This ensures we only sync
    contacts who received real outreach, not just enrolled ones
    that bounced/failed.

    NOTE (v8.0): This function is NO LONGER used as a hard gate in
    filter_qualified_contacts(). It is retained as a utility for
    downstream scripts that need to distinguish outreached vs.
    pre-outreach contacts (e.g., analytics_tracker, scoring).
    """
    campaigns = contact.get("emailer_campaign_ids") or []
    if not campaigns:
        return False

    # Check campaign statuses for at least one non-failed
    statuses = contact.get("contact_campaign_statuses") or []
    if not statuses:
        # Has campaigns but no statuses = enrolled, assume sent
        return True

    for cs in statuses:
        status = (cs.get("status") or "").lower()
        if status not in CAMPAIGN_FAILED_STATUSES:
            return True

    # All campaigns failed → email never actually delivered
    return False


def filter_qualified_contacts(contacts: List[Dict], stats: SyncStats) -> List[Dict]:
    """Filter contacts to only those meeting minimum data quality gates.

    v8.0 Activation-First gates (relaxed from v4.4):
    - Gate 1: owner_id must exist (hard — no unowned contacts)
    - Gate 2: Must have an email address (hard — need contact method)

    The previous v4.4 gate also required emailer_campaign_ids (prior outreach).
    That gate was the #1 root cause of 0 tasks / 0 sequences / all-P3 scores
    because it prevented pre-outreach contacts from entering the system entirely.

    Contacts without prior outreach are now synced with an Outreach Status of
    empty/None, which downstream scripts (auto_sequence) use to identify them
    as candidates for first-touch enrollment.

    Logs detailed breakdown of why contacts were filtered.
    """
    qualified = []
    pre_outreach_count = 0

    for c in contacts:
        # Gate 1: Must have owner_id
        owner_id = c.get("owner_id")
        if not owner_id:
            continue

        # Gate 2: Must have email
        email = c.get("email", "")
        if not email:
            continue

        # Track pre-outreach vs. outreached contacts for logging
        if not _contact_has_email_sent(c):
            pre_outreach_count += 1

        qualified.append(c)

    logger.info(
        f"Qualified: {len(qualified)}/{len(contacts)} contacts "
        f"({pre_outreach_count} pre-outreach, "
        f"{len(contacts) - len(qualified)} filtered)"
    )
    return qualified
