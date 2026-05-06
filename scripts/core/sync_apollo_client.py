"""
Apollo API Client — requests, pagination, and fetch functions.

Extracted from daily_sync.py during surgical refactor (2026-05-06).
No business logic changes. Preserves exact behavior.
"""

import os
import time
import logging
from typing import Any, Dict, List, Optional

import requests

# Config (moved from daily_sync.py)
APOLLO_API_KEY = os.getenv("APOLLO_API_KEY")
APOLLO_BASE_URL = "https://api.apollo.io/v1"
APOLLO_MAX_PAGES = 500
APOLLO_PAGE_SIZE = 100
APOLLO_WINDOW_LIMIT = APOLLO_MAX_PAGES * APOLLO_PAGE_SIZE  # 50,000

logger = logging.getLogger("sync_apollo_client")


# ─── Apollo Helpers ──────────────────────────────────────────────────

def apollo_headers() -> Dict[str, str]:
    return {
        "Content-Type": "application/json",
        "X-Api-Key": APOLLO_API_KEY,
    }


def apollo_request(url: str, body: dict, max_retries: int = 5) -> Optional[dict]:
    """
    Make an Apollo API request with retry logic for connection errors.
    Returns parsed JSON or None on permanent failure.
    """
    for attempt in range(max_retries):
        try:
            resp = requests.post(url, json=body, headers=apollo_headers(), timeout=30)
            resp.raise_for_status()
            return resp.json()
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            if attempt < max_retries - 1:
                wait = min(2 ** attempt, 30)
                logger.warning(
                    f"Apollo connection error (attempt {attempt + 1}/{max_retries}): "
                    f"{type(e).__name__}, retrying in {wait}s"
                )
                time.sleep(wait)
                continue
            logger.error(f"Apollo connection error after {max_retries} retries: {e}")
            return None
        except requests.exceptions.RequestException as e:
            logger.error(f"Apollo API error: {e}")
            return None


# ─── ICP Filter Injection ───────────────────────────────────────────────

def set_icp_filter(active: bool, include_adjacent: bool = False) -> None:
    """Set module-level ICP filter flag (used by _fetch_with_date_filter)."""
    global _ICP_FILTER_ACTIVE, _ICP_INCLUDE_ADJACENT
    _ICP_FILTER_ACTIVE = active
    _ICP_INCLUDE_ADJACENT = include_adjacent


_ICP_FILTER_ACTIVE = False
_ICP_INCLUDE_ADJACENT = False


def _icp_industries_list() -> List[str]:
    """Return ICP industry list based on filter settings."""
    from core.constants import ICP_INDUSTRIES
    if _ICP_INCLUDE_ADJACENT:
        return list(ICP_INDUSTRIES) + ["fintech", "real estate"]
    return list(ICP_INDUSTRIES)


def build_icp_filter_body(record_key: str) -> Dict:
    """Build Apollo API filter body for ICP industries."""
    industries = _icp_industries_list()
    if not _ICP_FILTER_ACTIVE or not industries:
        return {}

    return {
        record_key: {
            "industry": {"in": industries}
        }
    }


# ─── Date-Filtered Fetch (incremental / backfill) ─────────────────────

def _fetch_with_date_filter(
    endpoint: str,
    record_key: str,
    date_range_key: str,
    sort_field: str,
    since: datetime,
    stats: SyncStats,
    label: str = "records",
) -> List[Dict]:
    """
    Generic date-filtered fetch with time-window splitting.
    Used by both incremental and backfill modes.

    Note: Apollo's date filter uses day-granularity only. A local timestamp
    filter is applied after fetch as a safety net to ensure only records
    genuinely updated within the requested window are returned.
    """
    all_records = []
    seen_ids = set()
    current_since = since.strftime("%Y-%m-%d")

    logger.info(f"Fetching Apollo {label} updated since {current_since}...")

    while True:
        page = 1
        window_records = []

        while page <= APOLLO_MAX_PAGES:
            body = {
                "page": page,
                "per_page": APOLLO_PAGE_SIZE,
                date_range_key: {"min": current_since},
                "sort_by_field": sort_field,
                "sort_ascending": True,
            }

            # Phase 0 (P0-1): Inject ICP filter at request level.
            body.update(build_icp_filter_body(record_key))

            data = apollo_request(f"{APOLLO_BASE_URL}/{endpoint}", body)
            if data is None:
                break

            records = data.get(record_key, [])
            if not records:
                break

            window_records.extend(records)
            logger.info(
                f"  Page {page}: {len(records)} {label} "
                f"(window: {len(window_records)}, total: {len(all_records) + len(window_records)})"
            )
            page += 1
            time.sleep(0.1)

        # Deduplicate and track updated_at
        new_in_window = 0
        for r in window_records:
            rid = r.get("id")
            if rid and rid not in seen_ids:
                seen_ids.add(rid)
                all_records.append(r)
                new_in_window += 1
                stats.track_updated_at(r.get("updated_at"))
            elif rid:
                stats.duplicates_prevented += 1

        logger.info(
            f"  Window done: {len(window_records)} fetched, "
            f"{new_in_window} new, "
            f"{len(window_records) - new_in_window} duplicates skipped"
        )

        # Time-window splitting if we hit the pagination ceiling
        if len(window_records) >= APOLLO_WINDOW_LIMIT:
            last_updated = window_records[-1].get("updated_at")
            if last_updated:
                new_since = last_updated[:10]  # "YYYY-MM-DD"
                if new_since == current_since:
                    dt = datetime.strptime(new_since, "%Y-%m-%d") + timedelta(days=1)
                    new_since = dt.strftime("%Y-%m-%d")
                logger.info(
                    f"  Hit {APOLLO_WINDOW_LIMIT} limit, "
                    f"advancing window from {current_since} → {new_since}"
                )
                current_since = new_since
                continue
            else:
                logger.warning("  Could not find updated_at on last record, stopping window split")
                break
        else:
            break

    # ── Local timestamp safety filter ───────────────────────────────────────
    # Apollo's API filter uses date-only precision and may return records from
    # the full calendar day instead of the exact requested hour window.
    # We apply a client-side filter to drop anything genuinely outside the window.
    since_str = since.strftime("%Y-%m-%dT%H:%M:%S")
    original_count = len(all_records)
    all_records = [
        r for r in all_records
        if not r.get("updated_at") or r.get("updated_at", "")[:19] >= since_str
    ]
    dropped = original_count - len(all_records)
    if dropped > 0:
        logger.warning(
            f"⚠️  Local timestamp filter removed {dropped} {label} with "
            f"updated_at < {since.strftime('%Y-%m-%d %H:%M')} UTC. "
            f"Apollo's API date filter returned records outside the requested window."
        )
        logger.info(
            f"✅ After local filter: {len(all_records)} {label} "
            f"(was {original_count} before filter)"
        )
    # ─────────────────────────────────────────────────────────────────
    logger.info(
        f"Fetched {len(all_records)} {label} from Apollo "
        f"(deduplicated from {len(all_records) + stats.duplicates_prevented})"
    )
    return all_records


def fetch_updated_contacts(since: datetime, stats: SyncStats) -> List[Dict]:
    """Fetch contacts updated since a given datetime (incremental/backfill)."""
    results = _fetch_with_date_filter(
        endpoint="contacts/search",
        record_key="contacts",
        date_range_key="contact_updated_at_range",
        sort_field="contact_updated_at",
        since=since,
        stats=stats,
        label="contacts",
    )
    stats.apollo_fetched_contacts = len(results)
    return results


def fetch_updated_accounts(since: datetime, stats: SyncStats) -> List[Dict]:
    """Fetch accounts updated since a given datetime (incremental/backfill)."""
    results = _fetch_with_date_filter(
        endpoint="accounts/search",
        record_key="accounts",
        date_range_key="account_updated_at_range",
        sort_field="account_updated_at",
        since=since,
        stats=stats,
        label="accounts",
    )
    stats.apollo_fetched_accounts = len(results)
    return results


# ─── Full Fetch (no date filter) ─────────────────────────────────────

def _fetch_all_paginated(
    endpoint: str,
    record_key: str,
    stats: SyncStats,
    label: str,
) -> List[Dict]:
    """Fetch ALL records with pagination (used in full mode)."""
    all_records = []
    seen_ids = set()
    cursor: Optional[str] = None
    page_count = 0

    logger.info(f"Fetching all {label} from Apollo (no date filter)...")

    while True:
        body: Dict = {"per_page": APOLLO_PAGE_SIZE}
        if cursor:
            body["cursor"] = cursor

        data = apollo_request(f"{APOLLO_BASE_URL}/{endpoint}", body)
        if data is None:
            break

        records = data.get(record_key, [])
        if not records:
            break

        # Deduplicate
        new_in_page = 0
        for r in records:
            rid = r.get("id")
            if rid and rid not in seen_ids:
                seen_ids.add(rid)
                all_records.append(r)
                new_in_page += 1
            elif rid:
                stats.duplicates_prevented += 1

        stats.track_updated_at(records[0].get("updated_at"))

        logger.info(
            f"  Page {page_count + 1}: {len(records)} fetched, "
            f"{new_in_page} new (total: {len(all_records)})"
        )
        page_count += 1
        time.sleep(0.1)

        if not data.get("has_more", False):
            break
        cursor = data.get("cursor")

    logger.info(
        f"Fetched {len(all_records)} {label} from Apollo "
        f"(deduplicated from {len(all_records) + stats.duplicates_prevented})"
    )
    return all_records


def fetch_all_contacts(stats: SyncStats) -> List[Dict]:
    """Fetch all contacts (full sync, no date filter)."""
    results = _fetch_all_paginated(
        endpoint="contacts/search",
        record_key="contacts",
        stats=stats,
        label="contacts",
    )
    stats.apollo_fetched_contacts = len(results)
    return results


def fetch_all_accounts(stats: SyncStats) -> List[Dict]:
    """Fetch all accounts (full sync, no date filter)."""
    results = _fetch_all_paginated(
        endpoint="accounts/search",
        record_key="accounts",
        stats=stats,
        label="accounts",
    )
    stats.apollo_fetched_accounts = len(results)
    return results
