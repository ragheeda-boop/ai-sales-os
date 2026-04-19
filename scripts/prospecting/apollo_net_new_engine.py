#!/usr/bin/env python3
"""
Apollo Net-New Prospecting Engine — Main Orchestrator
======================================================

End-to-end pipeline for net-new Saudi Arabia prospecting. One command runs the
whole flow:

    Discover → Score → Dedup → Route → Quota → Ensure Lists/Sequences
             → Create Contacts (owner=Ragheed) → Add to List → Enroll in Sequence

Design principles:
    1. **Signal-first.** ICP + intent + buying signals + quality signals drive
       every decision. Weak-fit records are rejected pre-creation.
    2. **Verified emails only.** No catch-all, no guesses, no estimates.
    3. **Segmented from discovery to execution.** Every contact lands in the
       correct (Industry × Role) list AND the matching 3E-5D sequence.
    4. **Idempotent.** Lists + sequences use deterministic names. Re-runs
       deduplicate against Apollo IDs, email, and a local run-memory file.
    5. **Modes, not flags.** `dry-run` / `review` / `execute` / `safe-execute`
       are first-class — you can always test the entire pipeline dry before
       touching Apollo.
    6. **Observable.** Every run emits a timestamped stats JSON and a log file
       that `health_check.py` can consume.

Modes:
    --mode dry-run       No Apollo writes. Logs what would happen.
    --mode review        Live Apollo reads, but only creates/enrolls P1+P2
                         contacts (skips P3). Useful for initial rollout.
    --mode execute       Full live pipeline; respects EXECUTE_DAILY_LIMIT.
    --mode safe-execute  Full live pipeline with a tight daily cap
                         (SAFE_EXECUTE_DAILY_LIMIT, default 25/day).

Example:
    # Full dry run across every segment
    python apollo_net_new_engine.py --mode dry-run

    # One-segment test
    python apollo_net_new_engine.py --mode dry-run \\
        --industry construction --role Finance --limit 20

    # Safe live run
    python apollo_net_new_engine.py --mode safe-execute

    # Full live run
    python apollo_net_new_engine.py --mode execute
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from typing import Any, Dict, List, Optional, Set, Tuple

# ── Path shim so we can import sibling modules whether run from anywhere ──
_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)
_SCRIPTS_DIR = os.path.dirname(_THIS_DIR)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import requests  # noqa: E402

try:
    from dotenv import load_dotenv  # type: ignore
    load_dotenv()
except ImportError:
    # python-dotenv is optional — env vars from shell also work
    pass

from apollo_prospecting_config import (  # noqa: E402
    ACCEPTANCE_ACCEPT,
    ACCEPTANCE_REJECT,
    ACCEPTANCE_REVIEW,
    ADAPTIVE_MIN_ENROLLMENTS_FOR_JUDGMENT,
    APOLLO_API_KEY,
    APOLLO_BASE_URL,
    APOLLO_INDUSTRY_QUERY_TERMS,
    APOLLO_MAX_PAGES_PER_QUERY,
    APOLLO_PAGE_SIZE,
    APOLLO_REQUEST_TIMEOUT,
    ALL_MODES,
    DAILY_NEW_PROSPECTS_TARGET,
    DAILY_NEW_PROSPECTS_TARGET_SAFE,
    DEDUP_KEYS,
    DEDUP_MEMORY_FILE,
    DEDUP_MEMORY_RETAIN_DAYS,
    DEFAULT_PERSON_SEARCH_PAGES,
    DRY_RUN_OUTPUT_SAMPLE,
    EXECUTE_DAILY_LIMIT,
    LOG_DIR,
    LOG_FILENAME,
    MARKET_COUNTRY,
    MAX_CONTACTS_PER_COMPANY_PER_RUN,
    MAX_CONTACTS_PER_DOMAIN_30D,
    MODE_ADAPTIVE_EXECUTE,
    MODE_DRY_RUN,
    MODE_EXECUTE,
    MODE_REVIEW,
    MODE_SAFE_EXECUTE,
    MODE_SCALE_EXECUTE,
    MODES_ADAPTIVE,
    MODES_WITH_WRITES,
    PROSPECT_OWNER_APOLLO_ID,
    PROSPECT_OWNER_NAME,
    PROSPECTING_VERSION,
    ROLE_KEYWORDS,
    RUN_STATS_PREFIX,
    SAFE_EXECUTE_DAILY_LIMIT,
    SCALE_TARGET_SENDS_PER_DAY,
    SEQUENCE_EMAIL_STEPS,
    STATS_DIR,
    STATS_FILENAME,
    TARGET_INDUSTRIES,
    TARGET_ROLES,
    TARGET_SENIORITIES,
    segment_key,
)
from apollo_signal_scorer import score_person  # noqa: E402
from apollo_segment_router import (  # noqa: E402
    all_target_segments,
    enforce_quota,
    plan_run_quotas,
    route,
    summary_by_segment,
)
from apollo_list_manager import (  # noqa: E402
    add_contacts_to_list,
    ensure_all_segment_lists,
)
from apollo_sequence_mapper import (  # noqa: E402
    ensure_all_segment_sequences,
    get_next_mailbox,
    validate_sequence,
)
# v2.0 intelligence layer
from apollo_volume_planner import (  # noqa: E402
    adaptive_reallocate,
    intake_cap_for_mode,
    plan_segment_quotas,
    plan_volume,
)
from apollo_mailbox_capacity import (  # noqa: E402
    all_mailbox_status,
    get_capacity,
    pick_mailbox_with_capacity,
    try_reserve,
)
from apollo_feedback_tracker import (  # noqa: E402
    get_segment_stats,
    record_event,
)

# ─── Logger setup ────────────────────────────────────────────────────────────

os.makedirs(LOG_DIR, exist_ok=True)
os.makedirs(STATS_DIR, exist_ok=True)

logger = logging.getLogger("prospecting.engine")
logger.setLevel(logging.INFO)
if not logger.handlers:
    _fh = RotatingFileHandler(
        os.path.join(LOG_DIR, LOG_FILENAME),
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    _sh = logging.StreamHandler()
    _fmt = logging.Formatter("%(asctime)s  %(levelname)-7s  %(message)s")
    _fh.setFormatter(_fmt)
    _sh.setFormatter(_fmt)
    logger.addHandler(_fh)
    logger.addHandler(_sh)


# ─── Stats tracker ───────────────────────────────────────────────────────────


class RunStats:
    """In-memory tally of everything that happened during a run.

    Written to disk at the end of the run in two places:
        - data/stats/prospecting/last_prospecting_stats.json
        - data/stats/prospecting/run_<timestamp>.json
    """

    def __init__(self, mode: str):
        self.mode = mode
        self.started_at = datetime.now(timezone.utc).isoformat()
        self.finished_at: Optional[str] = None
        self.version = PROSPECTING_VERSION
        self.owner = PROSPECT_OWNER_NAME
        self.daily_target = 0
        self.per_segment_quota: Dict[str, int] = {}
        self.discovery: Dict[str, int] = {
            "api_calls": 0,
            "api_errors": 0,
            "people_fetched": 0,
        }
        self.scoring = {
            "scored_total": 0,
            "accepted": 0,
            "review": 0,
            "rejected": 0,
            "hard_fail_reasons": defaultdict(int),
        }
        self.dedup = {
            "skipped_in_memory": 0,
            "skipped_by_email": 0,
            "skipped_by_domain_saturation": 0,
            "skipped_by_run_company_cap": 0,
        }
        self.routing: Dict[str, Any] = {}
        self.lists: Dict[str, Any] = {}
        self.sequences: Dict[str, Any] = {}
        self.creation = {
            "contacts_attempted": 0,
            "contacts_created": 0,
            "contacts_failed": 0,
            "contacts_existing": 0,  # Apollo returned an existing contact
        }
        self.enrollment = {
            "list_adds_attempted": 0,
            "list_adds_succeeded": 0,
            "list_adds_failed": 0,
            "sequence_enrollments_attempted": 0,
            "sequence_enrollments_succeeded": 0,
            "sequence_enrollments_failed": 0,
            "mailbox_capacity_blocked": 0,  # enrollments skipped for capacity
        }
        # v2.0 intelligence layer
        self.volume_plan: Dict[str, Any] = {}
        self.sequence_validation: Dict[str, Any] = {}
        self.mailbox_status: List[Dict[str, Any]] = []
        self.per_mailbox_sends: Dict[str, int] = defaultdict(int)
        self.errors: List[str] = []

    def as_dict(self) -> Dict[str, Any]:
        # Serialize defaultdicts
        s = dict(self.scoring)
        s["hard_fail_reasons"] = dict(self.scoring["hard_fail_reasons"])
        return {
            "mode": self.mode,
            "version": self.version,
            "owner": self.owner,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "daily_target": self.daily_target,
            "per_segment_quota": self.per_segment_quota,
            "discovery": self.discovery,
            "scoring": s,
            "dedup": self.dedup,
            "routing": self.routing,
            "lists": self.lists,
            "sequences": self.sequences,
            "creation": self.creation,
            "enrollment": self.enrollment,
            # v2.0 intelligence layer
            "volume_plan": self.volume_plan,
            "sequence_validation": self.sequence_validation,
            "mailbox_status": self.mailbox_status,
            "per_mailbox_sends": dict(self.per_mailbox_sends),
            "errors": self.errors[-50:],  # keep most recent 50
        }

    def save(self) -> None:
        self.finished_at = datetime.now(timezone.utc).isoformat()
        payload = self.as_dict()
        last_path = os.path.join(STATS_DIR, STATS_FILENAME)
        ts = time.strftime("%Y%m%d_%H%M%S")
        run_path = os.path.join(STATS_DIR, f"{RUN_STATS_PREFIX}_{ts}.json")
        try:
            for path in (last_path, run_path):
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(payload, f, indent=2, sort_keys=True)
            logger.info(f"[Stats] Saved → {last_path}")
            logger.info(f"[Stats] Saved → {run_path}")
        except IOError as e:
            logger.error(f"[Stats] Failed to save: {e}")


# ─── Dedup memory ────────────────────────────────────────────────────────────


class DedupMemory:
    """Persistent + in-memory dedup ledger.

    On-disk shape:
        {
          "version": 1,
          "records": [
            {"email": "x@y.com", "apollo_person_id": "...",
             "apollo_contact_id": "...", "domain": "y.com",
             "first_seen": "ISO-8601", "last_seen": "ISO-8601",
             "segment": "KSA_Construction_CEO"},
            ...
          ]
        }

    Old records (> DEDUP_MEMORY_RETAIN_DAYS) are pruned on load.
    """

    def __init__(self):
        self.records: List[Dict[str, Any]] = []
        self._email_index: Set[str] = set()
        self._apollo_person_index: Set[str] = set()
        self._apollo_contact_index: Set[str] = set()
        # Run-scoped counters
        self._domain_30d: Dict[str, int] = defaultdict(int)
        self._company_run: Dict[str, int] = defaultdict(int)
        self._load()

    def _load(self) -> None:
        if not os.path.exists(DEDUP_MEMORY_FILE):
            return
        try:
            with open(DEDUP_MEMORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, IOError) as e:
            logger.warning(f"[Dedup] memory file corrupt ({e}), starting fresh")
            return
        records = data.get("records") or []
        cutoff = datetime.now(timezone.utc).timestamp() - (DEDUP_MEMORY_RETAIN_DAYS * 86400)
        keep: List[Dict[str, Any]] = []
        for r in records:
            ts = r.get("last_seen") or r.get("first_seen") or ""
            try:
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00")) if ts else None
            except ValueError:
                dt = None
            if dt and dt.timestamp() < cutoff:
                continue
            keep.append(r)
            if r.get("email"):
                self._email_index.add(r["email"])
            if r.get("apollo_person_id"):
                self._apollo_person_index.add(r["apollo_person_id"])
            if r.get("apollo_contact_id"):
                self._apollo_contact_index.add(r["apollo_contact_id"])
            # Count toward 30d domain ledger (used for saturation)
            now = datetime.now(timezone.utc).timestamp()
            if dt and (now - dt.timestamp()) <= 30 * 86400 and r.get("domain"):
                self._domain_30d[r["domain"]] += 1
        self.records = keep
        logger.info(
            f"[Dedup] Loaded {len(keep)} persisted records "
            f"({len(self._email_index)} emails, {len(self._apollo_person_index)} person_ids)"
        )

    def save(self) -> None:
        try:
            os.makedirs(os.path.dirname(DEDUP_MEMORY_FILE), exist_ok=True)
            tmp = DEDUP_MEMORY_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "records": self.records}, f, indent=2)
            os.replace(tmp, DEDUP_MEMORY_FILE)
        except IOError as e:
            logger.warning(f"[Dedup] Could not save memory: {e}")

    def is_duplicate(self, scored: Dict[str, Any]) -> Tuple[bool, str]:
        """Return (is_dup, reason). Runs BEFORE Apollo writes."""
        meta = scored.get("meta", {}) or {}
        email = (meta.get("email") or "").lower()
        person_id = meta.get("apollo_person_id") or ""
        apollo_id = meta.get("apollo_id") or ""
        domain = (meta.get("organization_domain") or "").lower()
        company_name = (meta.get("organization_name") or "").lower()

        if email and email in self._email_index:
            return True, "email_seen_before"
        if person_id and person_id in self._apollo_person_index:
            return True, "apollo_person_id_seen_before"
        if apollo_id and apollo_id in self._apollo_contact_index:
            return True, "apollo_contact_id_seen_before"
        # Saturation: per-domain lifetime cap over the retain window
        if domain and self._domain_30d.get(domain, 0) >= MAX_CONTACTS_PER_DOMAIN_30D:
            return True, "domain_saturated_30d"
        # In-run per-company cap
        key = company_name or domain
        if key and self._company_run.get(key, 0) >= MAX_CONTACTS_PER_COMPANY_PER_RUN:
            return True, "company_saturated_this_run"
        return False, ""

    def commit(self, scored: Dict[str, Any], segment: Optional[str] = None) -> None:
        meta = scored.get("meta", {}) or {}
        email = (meta.get("email") or "").lower()
        person_id = meta.get("apollo_person_id") or ""
        apollo_id = meta.get("apollo_id") or ""
        domain = (meta.get("organization_domain") or "").lower()
        company_name = (meta.get("organization_name") or "").lower()
        now = datetime.now(timezone.utc).isoformat()

        if email:
            self._email_index.add(email)
        if person_id:
            self._apollo_person_index.add(person_id)
        if apollo_id:
            self._apollo_contact_index.add(apollo_id)
        if domain:
            self._domain_30d[domain] += 1
        key = company_name or domain
        if key:
            self._company_run[key] += 1

        self.records.append({
            "email": email,
            "apollo_person_id": person_id,
            "apollo_contact_id": apollo_id,
            "domain": domain,
            "company": company_name,
            "segment": segment,
            "first_seen": now,
            "last_seen": now,
        })


# ─── Apollo HTTP helper ──────────────────────────────────────────────────────


def _apollo_request(method: str, url: str, *, max_retries: int = 4, **kwargs: Any) -> Optional[requests.Response]:
    if not APOLLO_API_KEY:
        logger.error("[Apollo] APOLLO_API_KEY not set")
        return None
    headers = kwargs.pop("headers", {}) or {}
    headers.setdefault("X-Api-Key", APOLLO_API_KEY)
    headers.setdefault("Content-Type", "application/json")
    kwargs["headers"] = headers
    kwargs.setdefault("timeout", APOLLO_REQUEST_TIMEOUT)

    for attempt in range(max_retries):
        try:
            resp = requests.request(method, url, **kwargs)
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            if attempt < max_retries - 1:
                time.sleep(min(2 ** attempt, 30))
                continue
            logger.error(f"[Apollo] Connection failed: {e}")
            return None
        if resp.status_code == 429:
            wait = float(resp.headers.get("Retry-After", min(2 ** attempt, 30)))
            logger.warning(f"[Apollo] Rate limited — waiting {wait}s")
            time.sleep(wait)
            continue
        if resp.status_code >= 500 and attempt < max_retries - 1:
            time.sleep(min(2 ** attempt, 30))
            continue
        return resp
    return None


# ─── Discovery ───────────────────────────────────────────────────────────────


def discover_people(
    industry: str,
    role: str,
    pages: int,
    stats: RunStats,
) -> List[Dict[str, Any]]:
    """Call Apollo mixed_people_api_search for one (industry × role) segment.

    Hard filters applied at the API layer:
        - person_locations = Saudi Arabia
        - person_seniorities = [c_suite, vp, head, director, owner, founder, partner]
        - organization_industry_tag_hashes / q_organization_industry_tag_ids
          (we send organization_industries as free-text fallback)
        - person_titles = ROLE_KEYWORDS[role]

    Returns the raw list of person dicts from Apollo's `people` key, with the
    `organization` payload attached when Apollo inlines it.
    """
    url = f"{APOLLO_BASE_URL}/mixed_people/search"
    titles = ROLE_KEYWORDS.get(role, [])
    industry_terms = APOLLO_INDUSTRY_QUERY_TERMS.get(industry, [industry])

    people: List[Dict[str, Any]] = []
    for page in range(1, pages + 1):
        body: Dict[str, Any] = {
            "person_locations": [MARKET_COUNTRY],
            "person_seniorities": TARGET_SENIORITIES,
            "person_titles": titles,
            "organization_industries": industry_terms,
            "page": page,
            "per_page": APOLLO_PAGE_SIZE,
        }
        stats.discovery["api_calls"] += 1
        resp = _apollo_request("POST", url, json=body)
        if not resp:
            stats.discovery["api_errors"] += 1
            logger.warning(f"[Discover] {industry}/{role} page {page}: no response")
            break
        if resp.status_code == 404:
            # Some Apollo plans expose this as /mixed_people_api_search
            url2 = f"{APOLLO_BASE_URL}/mixed_people_api_search"
            resp = _apollo_request("POST", url2, json=body)
            if not resp:
                stats.discovery["api_errors"] += 1
                break
        if resp.status_code >= 400:
            stats.discovery["api_errors"] += 1
            logger.error(
                f"[Discover] {industry}/{role} page {page} HTTP {resp.status_code}: "
                f"{resp.text[:300]}"
            )
            break
        try:
            data = resp.json() or {}
        except ValueError:
            stats.discovery["api_errors"] += 1
            logger.error(f"[Discover] {industry}/{role} page {page}: non-JSON body")
            break
        batch = data.get("people") or data.get("contacts") or []
        if not isinstance(batch, list) or not batch:
            break
        # Apollo returns org in a parallel `organizations` list on some plans —
        # merge by organization_id when the person dict lacks an inline org.
        org_by_id: Dict[str, Dict[str, Any]] = {}
        for o in data.get("organizations", []) or []:
            if isinstance(o, dict) and o.get("id"):
                org_by_id[o["id"]] = o
        for person in batch:
            if not person.get("organization") and person.get("organization_id"):
                org = org_by_id.get(person["organization_id"])
                if org:
                    person["organization"] = org
            people.append(person)
        stats.discovery["people_fetched"] += len(batch)
        logger.info(
            f"[Discover] {industry}/{role} page {page}: +{len(batch)} people "
            f"(total this segment: {len(people)})"
        )
        if len(batch) < APOLLO_PAGE_SIZE:
            break
    return people


# ─── Apollo contact creation ─────────────────────────────────────────────────


def create_apollo_contact(
    scored: Dict[str, Any],
    dry_run: bool,
    stats: RunStats,
) -> Optional[str]:
    """Create the person in Apollo as a 'contact' assigned to Ragheed.

    Returns the Apollo contact_id on success, None on failure.
    In dry-run: returns a synthetic "DRY_CONTACT_<email>" id.
    """
    meta = scored.get("meta", {}) or {}
    email = meta.get("email") or ""
    name = meta.get("name") or email
    apollo_person_id = meta.get("apollo_person_id")

    stats.creation["contacts_attempted"] += 1

    if dry_run:
        synth = f"DRY_CONTACT_{email or apollo_person_id or 'unknown'}"
        logger.info(f"[Create] [dry-run] Would create contact {name} ({email}) → {synth}")
        stats.creation["contacts_created"] += 1
        return synth

    url = f"{APOLLO_BASE_URL}/contacts"
    body: Dict[str, Any] = {
        "email": email,
        "first_name": scored.get("_raw_person", {}).get("first_name") or "",
        "last_name": scored.get("_raw_person", {}).get("last_name") or "",
        "name": name,
        "title": meta.get("title") or "",
        "organization_name": meta.get("organization_name") or "",
        "website_url": meta.get("organization_domain") or "",
    }
    if PROSPECT_OWNER_APOLLO_ID:
        # Apollo's /contacts create accepts `contact_owner_id` (varies by plan).
        body["contact_owner_id"] = PROSPECT_OWNER_APOLLO_ID
    if apollo_person_id:
        # Helpful hint: ties the Apollo person record to the new contact.
        body["person_id"] = apollo_person_id

    resp = _apollo_request("POST", url, json=body)
    if not resp:
        stats.creation["contacts_failed"] += 1
        stats.errors.append(f"create:no-response:{email}")
        return None
    if resp.status_code == 422:
        # Contact already exists — Apollo returns the existing id in most plans.
        try:
            data = resp.json() or {}
        except ValueError:
            data = {}
        cid = (data.get("contact") or {}).get("id") if isinstance(data.get("contact"), dict) else None
        if cid:
            stats.creation["contacts_existing"] += 1
            logger.info(f"[Create] Contact already exists for {email} → {cid}")
            return cid
        stats.creation["contacts_failed"] += 1
        logger.warning(f"[Create] 422 but no existing id for {email}: {resp.text[:200]}")
        stats.errors.append(f"create:422:{email}")
        return None
    if resp.status_code >= 400:
        stats.creation["contacts_failed"] += 1
        logger.error(f"[Create] {email} HTTP {resp.status_code}: {resp.text[:300]}")
        stats.errors.append(f"create:{resp.status_code}:{email}")
        return None
    try:
        data = resp.json() or {}
    except ValueError:
        stats.creation["contacts_failed"] += 1
        logger.error(f"[Create] non-JSON body for {email}")
        return None
    contact = data.get("contact") or data
    cid = contact.get("id") if isinstance(contact, dict) else None
    if not cid:
        stats.creation["contacts_failed"] += 1
        logger.error(f"[Create] response missing id for {email}: {data}")
        return None
    stats.creation["contacts_created"] += 1
    logger.info(f"[Create] Created contact {name} ({email}) → {cid}")
    return cid


# ─── Sequence enrollment ─────────────────────────────────────────────────────


def enroll_contact_in_sequence(
    contact_id: str,
    sequence_id: str,
    mailbox_apollo_id: Optional[str],
    dry_run: bool,
    stats: RunStats,
) -> bool:
    """Enroll a single Apollo contact in a sequence using the given mailbox."""
    stats.enrollment["sequence_enrollments_attempted"] += 1

    if dry_run or str(sequence_id).startswith("DRY_") or str(contact_id).startswith("DRY_"):
        stats.enrollment["sequence_enrollments_succeeded"] += 1
        logger.info(
            f"[Enroll] [dry-run] Would enroll {contact_id} in {sequence_id} "
            f"(mailbox={mailbox_apollo_id})"
        )
        return True

    url = f"{APOLLO_BASE_URL}/emailer_campaigns/{sequence_id}/add_contact_ids"
    body: Dict[str, Any] = {"contact_ids": [contact_id]}
    if mailbox_apollo_id:
        body["send_email_from_email_account_id"] = mailbox_apollo_id

    resp = _apollo_request("POST", url, json=body)
    if not resp or resp.status_code >= 400:
        # Fallback: plan variant uses /add_contact_ids at a different path
        alt_url = f"{APOLLO_BASE_URL}/emailer_campaigns/add_contact_ids"
        body2 = dict(body)
        body2["emailer_campaign_id"] = sequence_id
        resp = _apollo_request("POST", alt_url, json=body2)

    if not resp or resp.status_code >= 400:
        stats.enrollment["sequence_enrollments_failed"] += 1
        code = resp.status_code if resp else "no-response"
        text = resp.text[:300] if resp else ""
        logger.error(f"[Enroll] Failed ({code}) for contact {contact_id} in {sequence_id}: {text}")
        stats.errors.append(f"enroll:{code}:{contact_id}")
        return False

    stats.enrollment["sequence_enrollments_succeeded"] += 1
    logger.info(f"[Enroll] Enrolled {contact_id} in {sequence_id}")
    return True


# ─── Mode / capacity helpers ─────────────────────────────────────────────────


def effective_daily_cap(mode: str) -> int:
    if mode == MODE_DRY_RUN:
        return 10_000
    if mode == MODE_REVIEW:
        return EXECUTE_DAILY_LIMIT
    if mode == MODE_SAFE_EXECUTE:
        return SAFE_EXECUTE_DAILY_LIMIT
    if mode == MODE_EXECUTE:
        return EXECUTE_DAILY_LIMIT
    if mode in (MODE_SCALE_EXECUTE, MODE_ADAPTIVE_EXECUTE):
        # Steady-state enrollments = target_sends / sequence_email_steps
        # e.g. 400 sends/day ÷ 3 email steps = ~134 enrollments/day
        return max(1, SCALE_TARGET_SENDS_PER_DAY // max(1, SEQUENCE_EMAIL_STEPS))
    return SAFE_EXECUTE_DAILY_LIMIT


def is_dry_run(mode: str) -> bool:
    return mode == MODE_DRY_RUN


def allowed_to_write(mode: str) -> bool:
    return mode in MODES_WITH_WRITES


def mode_allows_review_tier(mode: str) -> bool:
    """Should we process P3 (Review) contacts, or accept-only?"""
    # Only dry-run processes P3 (for visibility). All live modes —
    # review / execute / safe-execute / scale-execute / adaptive-execute —
    # enroll only accepted contacts. Matches the gate in run() enroll loop.
    return mode == MODE_DRY_RUN


# ─── Volume planning + sequence validation helpers (v2.0) ───────────────────


def _compute_volume_plan(mode: str) -> Dict[str, Any]:
    """Build the full volume plan for a run.

    Output:
        {
            "mode":                <str>,
            "target_sends_per_day": <int>,
            "enrollments_per_day":  <int>,
            "ramp_days":            <int>,
            "projected_sends_day_1":  <int>,
            "projected_sends_day_6":  <int>,
            "projected_sends_day_11": <int>,
            "segment_quotas":       {segment_key: int},
            "adaptive_applied":     <bool>,
            "adaptive_top":         [segment_keys],
            "adaptive_bottom":      [segment_keys],
            "adaptive_unjudged":    [segment_keys],
        }

    For scale-execute:   quotas come from plan_segment_quotas (uniform share).
    For adaptive-execute: quotas are reallocated by recent performance.
    For other modes:      plan_run_quotas (legacy) is preserved by the caller.
    """
    is_adaptive = mode in MODES_ADAPTIVE
    target_sends = SCALE_TARGET_SENDS_PER_DAY
    plan = plan_volume(target_sends_per_day=target_sends, mode=mode)
    base_quotas = plan_segment_quotas(mode)

    final_quotas = dict(base_quotas)
    adaptive_applied = False
    top_segments: List[str] = []
    bottom_segments: List[str] = []
    unjudged_segments: List[str] = []

    if is_adaptive:
        try:
            # Build segment_performance dict from feedback_tracker
            seg_perf: Dict[str, Dict[str, Any]] = {}
            for seg in base_quotas.keys():
                s = get_segment_stats(seg) or {}
                seg_perf[seg] = {
                    "enrollments":       int(s.get("enrollments_total", 0)),
                    "performance_score": float(s.get("performance_score", 0.0)),
                }
            realloc = adaptive_reallocate(
                base_quotas=base_quotas,
                segment_performance=seg_perf,
                min_enrollments=ADAPTIVE_MIN_ENROLLMENTS_FOR_JUDGMENT,
            )
            final_quotas = realloc["new_quotas"]
            top_segments = realloc.get("top_segments") or []
            bottom_segments = realloc.get("bottom_segments") or []
            unjudged_segments = realloc.get("unjudged_segments") or []
            adaptive_applied = True
            logger.info(
                f"[Volume] Adaptive reallocation applied: "
                f"top={len(top_segments)}  bottom={len(bottom_segments)}  "
                f"unjudged={len(unjudged_segments)}"
            )
        except Exception as e:  # pragma: no cover
            logger.warning(
                f"[Volume] Adaptive reallocation failed ({e}) — "
                f"falling back to base quotas"
            )
            final_quotas = dict(base_quotas)
            adaptive_applied = False

    return {
        "mode":                   mode,
        "target_sends_per_day":   plan.get("target_sends_per_day"),
        "enrollments_per_day":    plan.get("enrollments_per_day"),
        "ramp_days":              plan.get("ramp_days"),
        "projected_sends_day_1":  plan.get("projected_sends_day_1"),
        "projected_sends_day_6":  plan.get("projected_sends_day_6"),
        "projected_sends_day_11": plan.get("projected_sends_day_11"),
        "steady_state_sends":     plan.get("steady_state_sends"),
        "segment_quotas":         final_quotas,
        "base_quotas":            base_quotas,
        "adaptive_applied":       adaptive_applied,
        "adaptive_top":           top_segments,
        "adaptive_bottom":        bottom_segments,
        "adaptive_unjudged":      unjudged_segments,
    }


def _validate_sequence_setup(
    sequence_map: Dict[str, Dict[str, Any]],
    dry_run: bool,
) -> Dict[str, Any]:
    """Run validate_sequence() on every (industry × role) sequence we just set up.

    Returns a dict keyed by segment with per-sequence validation results.
    Dry-run sequences (sequence_id starts with 'DRY_' or is missing) are reported
    as 'skipped' rather than failed — validate_sequence handles them safely.

    Mutates nothing; just logs and returns.
    """
    out: Dict[str, Any] = {
        "checked":  0,
        "valid":    0,
        "invalid":  0,
        "skipped":  0,
        "by_segment": {},
    }
    for skey, info in (sequence_map or {}).items():
        sid = info.get("sequence_id")
        if not sid:
            out["skipped"] += 1
            out["by_segment"][skey] = {"valid": False, "issues": ["missing_sequence_id"]}
            continue
        if dry_run or str(sid).startswith("DRY_"):
            out["skipped"] += 1
            out["by_segment"][skey] = {"valid": True, "issues": ["dry_run_skipped"]}
            continue
        try:
            v = validate_sequence(sid)
        except Exception as e:  # pragma: no cover
            out["invalid"] += 1
            out["by_segment"][skey] = {"valid": False, "issues": [f"exception:{e}"]}
            logger.warning(f"[Validate] {skey} sequence {sid}: exception {e}")
            continue
        out["checked"] += 1
        out["by_segment"][skey] = {
            "valid":   bool(v.get("valid")),
            "issues":  v.get("issues") or [],
            "sequence_name":     v.get("sequence_name"),
            "sequence_active":   v.get("sequence_active"),
            "email_step_count":  v.get("email_step_count"),
            "cadence_ok":        v.get("cadence_ok"),
            "mailbox_assigned":  v.get("mailbox_assigned"),
        }
        if v.get("valid"):
            out["valid"] += 1
        else:
            out["invalid"] += 1
            logger.warning(
                f"[Validate] {skey} sequence {sid} INVALID → {v.get('issues')}"
            )
    logger.info(
        f"[Validate] Sequence setup: checked={out['checked']}  "
        f"valid={out['valid']}  invalid={out['invalid']}  skipped={out['skipped']}"
    )
    return out


# ─── Filtering segments from CLI args ────────────────────────────────────────


def filter_segments(
    segments: List[Dict[str, Any]],
    industry: Optional[str],
    role: Optional[str],
) -> List[Dict[str, Any]]:
    out = []
    for seg in segments:
        if industry and seg["industry"] != industry:
            continue
        if role and seg["role"] != role:
            continue
        out.append(seg)
    return out


# ─── Main orchestrator ───────────────────────────────────────────────────────


def run(
    mode: str,
    industry_filter: Optional[str] = None,
    role_filter: Optional[str] = None,
    limit_per_segment: Optional[int] = None,
    pages_per_segment: int = DEFAULT_PERSON_SEARCH_PAGES,
    no_enroll: bool = False,
) -> RunStats:
    """Top-level run. Returns populated RunStats."""
    if mode not in ALL_MODES:
        raise ValueError(f"Unknown mode '{mode}'. Valid: {ALL_MODES}")

    stats = RunStats(mode)
    dry = is_dry_run(mode)

    logger.info("")
    logger.info("=" * 70)
    logger.info(
        f"Apollo Net-New Prospecting Engine v{PROSPECTING_VERSION} — mode={mode}"
    )
    logger.info(f"Owner = {PROSPECT_OWNER_NAME} ({PROSPECT_OWNER_APOLLO_ID or '<no APOLLO_ID env>'})")
    logger.info("=" * 70)

    if not APOLLO_API_KEY and not dry:
        logger.error("APOLLO_API_KEY is not set — refusing to run in live mode.")
        stats.errors.append("no_apollo_api_key")
        stats.save()
        return stats

    # Plan quotas
    # For scale-execute and adaptive-execute, compute a full volume plan and
    # use the v2.0 segment quotas (uniform share + optional adaptive boost/cut).
    # For all other modes, fall back to the legacy plan_run_quotas() logic.
    if mode in (MODE_SCALE_EXECUTE, MODE_ADAPTIVE_EXECUTE):
        vplan = _compute_volume_plan(mode)
        quotas = vplan["segment_quotas"]
        daily_target = int(vplan.get("enrollments_per_day") or sum(quotas.values()))
        stats.volume_plan = vplan
        logger.info(
            f"[Plan] v2.0 Volume Plan: target_sends/day={vplan['target_sends_per_day']}  "
            f"enrollments/day={vplan['enrollments_per_day']}  "
            f"ramp_days={vplan['ramp_days']}"
        )
        logger.info(
            f"       ramp projection: day1={vplan['projected_sends_day_1']}  "
            f"day6={vplan['projected_sends_day_6']}  "
            f"day11={vplan['projected_sends_day_11']} (steady state)"
        )
        if vplan.get("adaptive_applied"):
            logger.info(
                f"       adaptive: top={vplan['adaptive_top']}  "
                f"bottom={vplan['adaptive_bottom']}  "
                f"unjudged_count={len(vplan['adaptive_unjudged'])}"
            )
    else:
        daily_target = (
            DAILY_NEW_PROSPECTS_TARGET_SAFE if mode == MODE_SAFE_EXECUTE
            else DAILY_NEW_PROSPECTS_TARGET
        )
        quotas = plan_run_quotas(daily_target=daily_target, mode=mode)
    stats.daily_target = daily_target
    stats.per_segment_quota = quotas
    logger.info(f"[Plan] Daily target = {daily_target} new prospects")
    for k, v in sorted(quotas.items()):
        logger.info(f"       {k:40s} quota={v}")

    # Segment selection
    all_segments = all_target_segments()
    segments = filter_segments(all_segments, industry_filter, role_filter)
    if not segments:
        logger.error(f"No segments match filter (industry={industry_filter}, role={role_filter})")
        stats.errors.append("no_segments_matched_filter")
        stats.save()
        return stats
    logger.info(f"[Plan] Running {len(segments)} segment(s)")

    # Ensure lists + sequences up-front so we have the IDs ready.
    logger.info("[Setup] Ensuring Apollo lists …")
    list_map = ensure_all_segment_lists(segments, dry_run=dry)
    stats.lists = list_map

    logger.info("[Setup] Ensuring Apollo sequences …")
    sequence_map = ensure_all_segment_sequences(segments, dry_run=dry)
    # Flatten: don't serialize the full template bodies into stats JSON.
    stats.sequences = {
        skey: {
            "sequence_name": info.get("sequence_name"),
            "sequence_id":   info.get("sequence_id"),
            "created":       info.get("created", False),
            "steps_created": info.get("steps_created", 0),
            "mailbox":       {
                "email":     (info.get("mailbox") or {}).get("email"),
                "label":     (info.get("mailbox") or {}).get("label"),
                "apollo_id": (info.get("mailbox") or {}).get("apollo_id"),
            },
        }
        for skey, info in sequence_map.items()
    }

    # ── v2.0: Validate every sequence before any enrollment ─────────────────
    logger.info("[Setup] Validating sequence structure (v2.0) …")
    stats.sequence_validation = _validate_sequence_setup(sequence_map, dry_run=dry)
    if (
        stats.sequence_validation.get("invalid", 0) > 0
        and allowed_to_write(mode)
    ):
        logger.warning(
            f"[Setup] {stats.sequence_validation['invalid']} sequence(s) failed validation — "
            f"enrollment for those segments will be skipped. "
            f"Run `python apollo_sequence_mapper.py --repair` to heal."
        )

    # ── v2.0: Snapshot mailbox capacity before the enrollment loop ──────────
    try:
        stats.mailbox_status = all_mailbox_status()
        if stats.mailbox_status:
            logger.info("[Capacity] Mailbox status before enrollment:")
            for mb in stats.mailbox_status:
                logger.info(
                    f"   {mb.get('label','?'):20.20s}  "
                    f"daily={mb.get('sent_today',0)}/{mb.get('max_per_day',0)}  "
                    f"hourly={mb.get('sent_this_hour',0)}/{mb.get('max_per_hour',0)}  "
                    f"health={mb.get('health','?')}"
                )
    except Exception as e:  # pragma: no cover
        logger.warning(f"[Capacity] Could not snapshot mailbox status: {e}")
        stats.mailbox_status = []

    # Dedup memory (spans runs)
    dedup = DedupMemory()

    # Daily cap — absolute ceiling on new contacts created in this run
    daily_cap = effective_daily_cap(mode)
    logger.info(f"[Plan] Effective daily creation cap = {daily_cap}")

    total_created_this_run = 0
    all_scored: List[Dict[str, Any]] = []
    accepted_by_segment: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    # ── Per-segment: Discover + Score + Dedup + Route ───────────────────────
    for seg in segments:
        if total_created_this_run >= daily_cap:
            logger.warning(f"[Cap] Daily cap ({daily_cap}) hit before segment {seg['segment']}")
            break

        logger.info("")
        logger.info(f"── Segment: {seg['segment']} ─────────────────────────")
        logger.info(
            f"   quota={quotas.get(seg['segment'], 0)}  "
            f"list='{seg['list_name']}'  sequence='{seg['sequence_name']}'"
        )

        # Discovery
        people = discover_people(
            seg["industry"], seg["role"], pages=pages_per_segment, stats=stats
        )
        if limit_per_segment:
            people = people[:limit_per_segment]
        if not people:
            logger.info(f"   No people returned by Apollo for {seg['segment']}")
            continue

        # Score + pre-creation dedup
        for person in people:
            org = person.get("organization")
            scored = score_person(person, org)
            # Stash raw for contact-creation step
            scored["_raw_person"] = person
            all_scored.append(scored)
            stats.scoring["scored_total"] += 1

            decision = scored["decision"]
            if decision == ACCEPTANCE_ACCEPT:
                stats.scoring["accepted"] += 1
            elif decision == ACCEPTANCE_REVIEW:
                stats.scoring["review"] += 1
            else:
                stats.scoring["rejected"] += 1
                for reason in scored.get("hard_fail", []):
                    stats.scoring["hard_fail_reasons"][reason] += 1
                continue  # no routing for rejected records

            # Route for accept/review (review keeps segment assignment for visibility)
            if decision == ACCEPTANCE_ACCEPT:
                seg_info = route(scored)
                if seg_info is None:
                    # Can happen if classifier drops after scoring (unknown ind/role)
                    continue
                scored["segment"] = seg_info["segment"]
                accepted_by_segment[seg_info["segment"]].append(scored)

    # ── Quota enforcement across segments ──────────────────────────────────
    # Flatten accepted list (scorer + router already segmented them)
    accepted_flat: List[Dict[str, Any]] = []
    for lst in accepted_by_segment.values():
        accepted_flat.extend(lst)

    quota_result = enforce_quota(accepted_flat, quotas)
    kept: List[Dict[str, Any]] = quota_result["kept"]
    deferred: List[Dict[str, Any]] = quota_result["deferred"]
    stats.routing = {
        "kept":     len(kept),
        "deferred": len(deferred),
        "by_segment": quota_result["by_segment"],
        "summary_by_segment": summary_by_segment(all_scored),
    }
    logger.info(
        f"[Quota] kept={len(kept)}  deferred={len(deferred)}  "
        f"(segments with supply: {sum(1 for s in quota_result['by_segment'].values() if s.get('available',0) > 0)})"
    )

    # ── Creation + List add + Sequence enrollment ──────────────────────────
    per_mailbox_seq_counter: Dict[str, int] = defaultdict(int)

    for scored in kept:
        if total_created_this_run >= daily_cap:
            logger.warning(f"[Cap] Hit daily cap at {daily_cap} — breaking out")
            break

        # In-run/cross-run dedup
        dup, reason = dedup.is_duplicate(scored)
        if dup:
            if "email" in reason:
                stats.dedup["skipped_by_email"] += 1
            elif "domain_saturated" in reason:
                stats.dedup["skipped_by_domain_saturation"] += 1
            elif "company_saturated" in reason:
                stats.dedup["skipped_by_run_company_cap"] += 1
            else:
                stats.dedup["skipped_in_memory"] += 1
            logger.debug(f"[Dedup] skip {scored['meta'].get('email')}: {reason}")
            continue

        # Gate P3 (review) records except in dry-run
        if scored.get("decision") != ACCEPTANCE_ACCEPT and not is_dry_run(mode):
            continue

        skey = scored.get("segment")
        if not skey:
            # Without a segment we can't map list/sequence
            continue

        list_info = list_map.get(skey) or {}
        seq_info = sequence_map.get(skey) or {}
        list_id = list_info.get("list_id")
        sequence_id = seq_info.get("sequence_id")
        mailbox = (seq_info.get("mailbox") or {})
        mailbox_apollo_id = mailbox.get("apollo_id")
        mailbox_label = mailbox.get("label") or mailbox.get("email") or "unknown"

        if not list_id or not sequence_id:
            logger.error(
                f"[Route] Missing list/sequence for {skey} "
                f"(list_id={list_id}, sequence_id={sequence_id}) — skipping"
            )
            stats.errors.append(f"missing_list_or_sequence:{skey}")
            continue

        # v2.0 — Skip segments whose sequence failed validation (live modes only).
        seg_validation = (stats.sequence_validation.get("by_segment") or {}).get(skey) or {}
        if (
            allowed_to_write(mode)
            and seg_validation
            and not seg_validation.get("valid", True)
        ):
            stats.errors.append(f"sequence_invalid:{skey}")
            logger.warning(
                f"[Route] Skipping enrollment for {skey}: "
                f"sequence validation failed ({seg_validation.get('issues')})"
            )
            continue

        # v2.0 — Capacity gating (scale/adaptive modes only).
        # Pick the first mailbox with free capacity; fall back to the
        # sequence-default mailbox when capacity engine returns nothing.
        reserved_mailbox: Optional[str] = None
        if mode in (MODE_SCALE_EXECUTE, MODE_ADAPTIVE_EXECUTE) and not dry and not no_enroll:
            try:
                picked = pick_mailbox_with_capacity(needed=1)
                if picked:
                    ok_reserve = try_reserve(picked, count=1)
                    if ok_reserve:
                        reserved_mailbox = picked
                    else:
                        logger.debug(
                            f"[Capacity] Reserve failed for {picked} "
                            f"(contact {scored['meta'].get('email')})"
                        )
                else:
                    logger.info(
                        f"[Capacity] No mailbox has free capacity — "
                        f"stopping enrollment for this run "
                        f"(processed {total_created_this_run}/{daily_cap} so far)"
                    )
                    stats.enrollment["mailbox_capacity_blocked"] += 1
                    break
            except Exception as e:  # pragma: no cover
                logger.warning(f"[Capacity] Error picking mailbox: {e} — using sequence default")

        # Create contact
        contact_id = create_apollo_contact(scored, dry_run=dry, stats=stats)
        if not contact_id:
            continue

        # Add to list
        stats.enrollment["list_adds_attempted"] += 1
        add_result = add_contacts_to_list(list_id, [contact_id], dry_run=dry)
        if add_result.get("added", 0) > 0:
            stats.enrollment["list_adds_succeeded"] += 1
        else:
            stats.enrollment["list_adds_failed"] += 1
            stats.errors.append(f"list_add_failed:{skey}:{contact_id}")

        # Enroll in sequence
        if not no_enroll:
            ok = enroll_contact_in_sequence(
                contact_id,
                sequence_id,
                mailbox_apollo_id,
                dry_run=dry,
                stats=stats,
            )
            if ok:
                final_mailbox = reserved_mailbox or mailbox_label
                per_mailbox_seq_counter[final_mailbox] += 1
                stats.per_mailbox_sends[final_mailbox] += 1
                # v2.0 — feedback_tracker event (keeps segment + mailbox
                # performance stats for adaptive reallocation)
                try:
                    record_event(
                        event_type="send",
                        segment=skey,
                        sequence_id=str(sequence_id) if sequence_id else None,
                        mailbox=str(final_mailbox),
                        contact_id=str(contact_id),
                        meta={
                            "mode":  mode,
                            "tier":  scored.get("tier"),
                            "score": scored.get("score"),
                            "email": (scored.get("meta") or {}).get("email"),
                            "domain": (scored.get("meta") or {}).get("organization_domain"),
                        },
                    )
                except Exception as e:  # pragma: no cover
                    logger.debug(f"[Feedback] record_event failed: {e}")

        # Commit to dedup memory (both dry + live — so dry-run doesn't re-pick
        # the same person within a single run's paging overlap)
        dedup.commit(scored, segment=skey)
        total_created_this_run += 1

    # Persist dedup memory
    dedup.save()

    # ── Write stats ────────────────────────────────────────────────────────
    stats.save()

    # ── Terminal summary ───────────────────────────────────────────────────
    logger.info("")
    logger.info("=" * 70)
    logger.info("Run complete")
    logger.info(
        f"  scored   : {stats.scoring['scored_total']}  "
        f"(accept={stats.scoring['accepted']}  review={stats.scoring['review']}  "
        f"reject={stats.scoring['rejected']})"
    )
    logger.info(f"  quota kept / deferred : {len(kept)} / {len(deferred)}")
    logger.info(
        f"  contacts : attempted={stats.creation['contacts_attempted']}  "
        f"created={stats.creation['contacts_created']}  "
        f"existing={stats.creation['contacts_existing']}  "
        f"failed={stats.creation['contacts_failed']}"
    )
    logger.info(
        f"  lists    : added={stats.enrollment['list_adds_succeeded']}  "
        f"failed={stats.enrollment['list_adds_failed']}"
    )
    logger.info(
        f"  sequence : enrolled={stats.enrollment['sequence_enrollments_succeeded']}  "
        f"failed={stats.enrollment['sequence_enrollments_failed']}  "
        f"capacity_blocked={stats.enrollment['mailbox_capacity_blocked']}"
    )
    if per_mailbox_seq_counter:
        logger.info("  by mailbox:")
        for mb, n in per_mailbox_seq_counter.items():
            logger.info(f"     {mb}: {n}")

    # v2.0 — Volume plan + sequence validation summary (scale/adaptive modes)
    if stats.volume_plan:
        vp = stats.volume_plan
        logger.info("")
        logger.info("  [v2.0 Volume Plan]")
        logger.info(
            f"     target_sends/day   : {vp.get('target_sends_per_day')}   "
            f"(steady-state after ~{vp.get('ramp_days')} days)"
        )
        logger.info(
            f"     enrollments/day    : {vp.get('enrollments_per_day')}   "
            f"(sequence_steps={SEQUENCE_EMAIL_STEPS})"
        )
        logger.info(
            f"     ramp: day1={vp.get('projected_sends_day_1')}  "
            f"day6={vp.get('projected_sends_day_6')}  "
            f"day11={vp.get('projected_sends_day_11')}"
        )
        if vp.get("adaptive_applied"):
            logger.info(
                f"     adaptive: top={len(vp.get('adaptive_top') or [])}  "
                f"bottom={len(vp.get('adaptive_bottom') or [])}  "
                f"unjudged={len(vp.get('adaptive_unjudged') or [])}"
            )
    if stats.sequence_validation:
        sv = stats.sequence_validation
        logger.info(
            f"  [Validation] checked={sv.get('checked',0)}  "
            f"valid={sv.get('valid',0)}  "
            f"invalid={sv.get('invalid',0)}  "
            f"skipped={sv.get('skipped',0)}"
        )
    logger.info("=" * 70)

    # Show dry-run accept/review/reject preview
    if is_dry_run(mode) and all_scored:
        logger.info("")
        logger.info(f"[Preview] First {DRY_RUN_OUTPUT_SAMPLE} scored records:")
        for sp in all_scored[:DRY_RUN_OUTPUT_SAMPLE]:
            meta = sp.get("meta", {}) or {}
            logger.info(
                f"   {sp.get('decision','?'):7s}  tier={sp.get('tier') or '—':3s}  "
                f"score={sp.get('score', 0):3d}  "
                f"{meta.get('name','?'):28.28s}  "
                f"{meta.get('title','')[:24]:24s}  "
                f"{meta.get('organization_name','')[:24]:24s}  "
                f"{meta.get('country','')}"
            )

    return stats


# ─── CLI ─────────────────────────────────────────────────────────────────────


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Apollo Net-New Prospecting Engine — discover + score + enroll qualified KSA contacts.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument(
        "--mode",
        choices=ALL_MODES,
        default=MODE_DRY_RUN,
        help="Execution mode (default: dry-run).",
    )
    p.add_argument(
        "--industry",
        choices=TARGET_INDUSTRIES,
        default=None,
        help="Restrict to a single industry bucket.",
    )
    p.add_argument(
        "--role",
        choices=TARGET_ROLES,
        default=None,
        help="Restrict to a single role bucket.",
    )
    p.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Per-segment cap on people returned from Apollo (testing).",
    )
    p.add_argument(
        "--pages",
        type=int,
        default=DEFAULT_PERSON_SEARCH_PAGES,
        help=f"Pages of 100 people to fetch per segment (default: {DEFAULT_PERSON_SEARCH_PAGES}).",
    )
    p.add_argument(
        "--no-enroll",
        action="store_true",
        help="Create contacts + add to list but do NOT enroll in a sequence.",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Alias for --mode dry-run.",
    )
    return p.parse_args()


def main() -> int:
    args = _parse_args()
    mode = MODE_DRY_RUN if args.dry_run else args.mode
    stats = run(
        mode=mode,
        industry_filter=args.industry,
        role_filter=args.role,
        limit_per_segment=args.limit,
        pages_per_segment=args.pages,
        no_enroll=args.no_enroll,
    )
    # Exit 0 on success; 1 if we never got past API-key guard
    if not APOLLO_API_KEY and mode != MODE_DRY_RUN:
        return 1
    if stats.creation["contacts_failed"] > 0 and stats.creation["contacts_created"] == 0:
        # Every attempted creation failed — flag as non-zero for CI
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
