"""
Enrichment Layer — Apollo organizations/enrich + cache logic.

Extracted from daily_sync.py during surgical refactor (2026-05-06).
No business logic changes. Preserves exact behavior.
"""

import json
import os
import time
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

import requests
from core.sync_apollo_client import APOLLO_BASE_URL, apollo_request
from core.sync_stats import SyncStats

logger = logging.getLogger("sync_enrichment")


ENRICH_CACHE_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "enrich_cache.json"
)
ENRICH_CACHE_TTL_SUCCESS_DAYS = 30
ENRICH_CACHE_TTL_NOTFOUND_DAYS = 7

# Intent-Based Enrichment Thresholds (v8.5)
DEFAULT_INTENT_THRESHOLD = 50      # Skip enrichment if intent_score < 50
DEFAULT_RECENT_ENRICH_DAYS = 30   # Re-enrich if last enrichment > 30 days
INTENT_TIER_BASIC = 50       # Basic enrichment only (firmographic)
INTENT_TIER_EMAIL = 70       # Email enrichment (firmographic + contact info)
INTENT_TIER_FULL = 85        # Full enrichment (all data)

# Sentinel return values for enrich_single_account
ENRICH_RESULT_NOTFOUND = "__NOT_FOUND__"  # Apollo returned 404
ENRICH_RESULT_ERROR = "__ERROR__"          # network/5xx/unknown failure


# ─── Cache Management ───────────────────────────────────────────────

def _load_enrich_cache() -> Dict:
    """Load enrichment cache.

    Returns a dict of `{domain: {"status": str, "at": ISO}}`.
    Legacy entries (plain ISO string) are transparently upgraded on read.
    """
    if not os.path.exists(ENRICH_CACHE_FILE):
        return {}
    try:
        with open(ENRICH_CACHE_FILE, "r") as f:
            raw = json.load(f)
    except (json.JSONDecodeError, IOError):
        logger.warning("[Enrich] Cache file corrupt, starting fresh")
        return {}

    # Upgrade any legacy string entries in-memory
    upgraded = {}
    for domain, val in raw.items():
        if isinstance(val, str):
            upgraded[domain] = {"status": "success", "at": val}
        elif isinstance(val, dict) and "at" in val:
            upgraded[domain] = {
                "status": val.get("status", "success"),
                "at": val["at"]
            }
    return upgraded


def _save_enrich_cache(cache: Dict):
    """Persist enrichment cache to disk."""
    tmp = ENRICH_CACHE_FILE + ".tmp"
    try:
        with open(tmp, "w") as f:
            json.dump(cache, f, indent=2)
        os.replace(tmp, ENRICH_CACHE_FILE)
    except IOError as e:
        logger.warning(f"[Enrich] Could not save cache: {e}")


def _cache_entry_fresh(cache: Dict, domain: str) -> Optional[str]:
    """Return the cached status ('success'|'not_found') if the entry is still
    within its TTL; otherwise None (meaning: re-enrich).

    Supports two cache schemas:
      - v2 (new): {"status": "success|not_found", "at": ISO8601}
      - legacy (v5.3): ISO8601 string only — treated as success+TTL_SUCCESS
    """
    entry = cache.get(domain)
    if not entry:
        return None

    if isinstance(entry, str):
        # Legacy v5.3 string-only entry — treat as success with success TTL.
        ts_str = entry
        status = "success"
    elif isinstance(entry, dict):
        ts_str = entry.get("at")
        status = entry.get("status", "success")
    else:
        return None

    if not isinstance(ts_str, str):
        return None

    try:
        cached_at = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
    except (ValueError, TypeError, AttributeError):
        return None

    age = datetime.now(timezone.utc) - cached_at
    ttl = (
        ENRICH_CACHE_TTL_SUCCESS_DAYS
        if status == "success"
        else ENRICH_CACHE_TTL_NOTFOUND_DAYS
    )
    if age.days < ttl:
        return status
    return None


def _is_valid_domain(domain: Optional[str]) -> bool:
    """Basic domain validation."""
    if not domain:
        return False
    # Must have at least one dot and no spaces
    return "." in domain and " " not in domain


def _account_needs_enrichment(account: Dict, mode: str) -> bool:
    """Check if account needs enrichment based on mode."""
    if mode == "skip":
        return False
    if mode == "force":
        return True
    # mode == 'missing' (default): enrich only if critical fields are absent
    has_industry = bool(account.get("industry"))
    has_employees = bool(account.get("num_employees"))
    return not (has_industry and has_employees)


# ─── Intent Evaluation ─────────────────────────────────────────────────

def should_enrich_account(
    account: Dict, cache: Dict, domain: str,
    intent_threshold: int = DEFAULT_INTENT_THRESHOLD,
    recent_days: int = DEFAULT_RECENT_ENRICH_DAYS
) -> Tuple[bool, Dict]:
    """Determine if an account should be enriched based on ICP fit + intent signals.

    Returns:
        (should_enrich: bool, reasons: dict)
        reasons includes: icp_fit, has_intent, cache_status, signals
    """
    reasons = {
        "icp_fit": False,
        "has_intent": False,
        "intent_score": 0,
        "cache_status": None,
        "signals": [],
        "should_skip": False,
        "skip_reason": "",
    }

    # 1. Check ICP fit (from account data)
    industry = (account.get("industry") or "").lower()
    country = (account.get("country") or "").lower()
    employees = account.get("num_employees") or 0

    # ICP fit: KSA + target industries + viable size
    icp_industries = ["construction", "medical", "manufacturing", "fmcg", "food"]
    icp_countries = ["saudi arabia", "ksa", "saudi"]

    is_icp_industry = any(ind in industry for ind in icp_industries)
    is_icp_country = any(cty in country for cty in icp_countries)
    is_valid_size = isinstance(employees, (int, float)) and 10 <= employees <= 10000

    reasons["icp_fit"] = is_icp_industry and is_icp_country and is_valid_size

    if not reasons["icp_fit"]:
        reasons["should_skip"] = True
        reasons["skip_reason"] = "No ICP fit (industry/country/size)"
        return (False, reasons)

    # 2. Check cache freshness
    cached_status = _cache_entry_fresh(cache, domain)
    reasons["cache_status"] = cached_status

    if cached_status == "success":
        # Check if enrichment is recent enough
        entry = cache.get(domain, {})
        if isinstance(entry, dict) and "at" in entry:
            try:
                cached_at = datetime.fromisoformat(entry["at"].replace("Z", "+00:00"))
                age = datetime.now(timezone.utc) - cached_at
                if age.days < recent_days:
                    reasons["should_skip"] = True
                    reasons["skip_reason"] = (
                        f"Cache hit (success, {age.days}d ago < {recent_days}d)"
                    )
                    return (False, reasons)
            except Exception:
                pass  # Re-enrich if we can't parse the date

    if cached_status == "not_found":
        reasons["should_skip"] = True
        reasons["skip_reason"] = "Cache hit (not_found, TTL active)"
        return (False, reasons)

    # 3. Evaluate intent signals
    signals = []
    intent_score = 0

    # Signal 1: Primary Intent Score (from Notion field)
    primary_intent = account.get("intent_score_primary") or 0
    if isinstance(primary_intent, (int, float)) and primary_intent > 0:
        intent_score += min(int(primary_intent * 0.5), 30)  # Max 30 points
        signals.append(f"primary_intent={primary_intent}")

    # Signal 2: Job Postings Intent (from job_postings_enricher)
    job_intent = account.get("job_postings_intent") or 0
    if isinstance(job_intent, (int, float)) and job_intent > 0:
        intent_score += min(int(job_intent * 0.3), 20)  # Max 20 points
        signals.append(f"job_intent={job_intent}")

    # Signal 3: Email open count (engagement)
    open_count = account.get("email_open_count") or 0
    if isinstance(open_count, (int, float)):
        if open_count >= 5:
            intent_score += 15
            signals.append(f"high_engagement (opens={open_count})")
        elif open_count >= 2:
            intent_score += 8
            signals.append(f"medium_engagement (opens={open_count})")

    # Signal 4: Reply status
    replied = account.get("replied") or False
    if replied:
        intent_score += 20
        signals.append("replied=True")

    # Signal 5: Company growth/funding
    total_funding = account.get("total_funding") or 0
    if isinstance(total_funding, (int, float)) and total_funding > 1000000:  # > $1M
        intent_score += 10
        signals.append(f"funded={total_funding}")

    # Signal 6: Recent job postings (hiring signal)
    if account.get("job_postings_intent") and isinstance(job_intent, (int, float)) and job_intent >= 50:
        intent_score += 10
        signals.append("active_hiring")

    reasons["intent_score"] = min(intent_score, 100)
    reasons["signals"] = signals
    reasons["has_intent"] = intent_score >= intent_threshold

    if not reasons["has_intent"]:
        reasons["should_skip"] = True
        reasons["skip_reason"] = (
            f"Low intent (score={intent_score} < threshold={intent_threshold})"
        )
        return (False, reasons)

    reasons["should_skip"] = False
    reasons["skip_reason"] = f"Qualified (intent={intent_score} >= {intent_threshold})"
    return (True, reasons)


# ─── Apollo Enrichment Call ──────────────────────────────────────────

def enrich_single_account(domain: str, max_retries: int = 3):
    """Call Apollo organizations/enrich for a single domain.

    Returns:
        Parsed organization dict, or ENRICH_RESULT_NOTFOUND, or ENRICH_RESULT_ERROR.
    """
    if not _is_valid_domain(domain):
        return ENRICH_RESULT_ERROR

    for attempt in range(max_retries):
        try:
            resp = apollo_request(
                f"{APOLLO_BASE_URL}/organizations/enrich",
                {"domain": domain, "reveal_personal_emails": True}
            )
            if resp is None:
                if attempt < max_retries - 1:
                    time.sleep(min(2 ** attempt, 30))
                    continue
                return ENRICH_RESULT_ERROR

            # Check for 404 (domain not found)
            if resp.get("error") and "not found" in str(resp.get("error")).lower():
                return ENRICH_RESULT_NOTFOUND

            org = resp.get("organization")
            if not org:
                return ENRICH_RESULT_NOTFOUND

            return org

        except Exception as e:
            if attempt < max_retries - 1:
                time.sleep(min(2 ** attempt, 30))
                continue
            logger.error(f"[Enrich] Error enriching {domain}: {e}")
            return ENRICH_RESULT_ERROR

    return ENRICH_RESULT_ERROR


def _merge_enrichment_into_account(account: Dict, org: Dict):
    """Merge Apollo enrichment fields into account dict.

    Copies: industry, num_employees, annual_revenue, etc.
    """
    fields_to_copy = [
        "industry", "num_employees", "annual_revenue",
        "total_funding", "keywords", "technologies",
        "headquarters_city", "headquarters_state", "headquarters_country",
    ]
    for field in fields_to_copy:
        if field in org and org[field]:
            account[field] = org[field]

    # Also copy any typed_custom_fields if present
    tcf = org.get("typed_custom_fields", [])
    if tcf:
        account["typed_custom_fields"] = tcf


# ─── Bulk Enrichment ─────────────────────────────────────────────────

def enrich_accounts_from_apollo(
    accounts: List[Dict],
    stats: SyncStats,
    enrich_mode: str = "missing",
    enrich_limit: Optional[int] = None,
    dry_run: bool = False,
) -> None:
    """Enrich accounts from Apollo (bulk operation).

    Updates accounts in-place with enriched data.
    """
    cache = _load_enrich_cache()
    enriched_count = 0
    skipped_count = 0

    logger.info(
        f"[Enrich] Starting enrichment: {len(accounts)} accounts, "
        f"mode={enrich_mode}, limit={enrich_limit or 'unlimited'}"
    )

    for i, account in enumerate(accounts):
        if enrich_limit and enriched_count >= enrich_limit:
            logger.info(f"[Enrich] Hit limit={enrich_limit}, stopping")
            break

        domain = account.get("domain", "")
        if not domain:
            stats.enrichment_skipped += 1
            skipped_count += 1
            continue

        # Check if enrichment is needed
        if not _account_needs_enrichment(account, enrich_mode):
            stats.enrichment_skipped += 1
            skipped_count += 1
            continue

        # Check intent/cache (should_enrich)
        should_enrich, reasons = should_enrich_account(account, cache, domain)
        if not should_enrich:
            stats.enrichment_skipped += 1
            skipped_count += 1
            continue

        # Call Apollo
        stats.enrichment_attempted += 1
        if dry_run:
            logger.info(f"[Enrich] [DRY] {domain}: {reasons['skip_reason']}")
            continue

        org = enrich_single_account(domain)
        now_iso = datetime.now(timezone.utc).isoformat()

        if org == ENRICH_RESULT_NOTFOUND:
            cache[domain] = {"status": "not_found", "at": now_iso}
            stats.enrichment_skipped += 1
            skipped_count += 1
        elif org == ENRICH_RESULT_ERROR:
            stats.enrichment_failed += 1
        else:
            _merge_enrichment_into_account(account, org)
            cache[domain] = {"status": "success", "at": now_iso}
            stats.enrichment_success += 1
            enriched_count += 1

        # Throttle
        if stats.enrichment_attempted % 10 == 0:
            time.sleep(1)

    _save_enrich_cache(cache)
    logger.info(
        f"[Enrich] Done: {enriched_count} enriched, "
        f"{skipped_count} skipped, "
        f"{stats.enrichment_failed} failed"
    )
