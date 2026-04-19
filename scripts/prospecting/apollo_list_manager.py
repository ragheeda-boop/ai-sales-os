#!/usr/bin/env python3
"""
Apollo Net-New Prospecting Engine — List Manager

Owns the lifecycle of Apollo Contact Lists used for net-new segmentation:

    - ensure_list(industry, role) -> list_id
        Checks Apollo for a list with the deterministic name; creates it if
        missing; returns the Apollo list_id. Caches the result to a local
        registry so subsequent runs avoid repeated lookups.

    - add_contacts_to_list(list_id, contact_ids) -> bool
        Idempotent add — Apollo will silently no-op on contacts already in
        the list.

    - refresh_registry() -> Dict[str, str]
        Force a full Apollo list-index pull to rebuild the local registry.

List naming is deterministic (LIST_KSA_{Industry}_{Role}) so that (a) the
engine can re-derive the expected name at any time and (b) operators can
eyeball lists in the Apollo UI.

All Apollo calls use the same X-Api-Key header pattern as the rest of
AI Sales OS (see scripts/core/daily_sync.py and scripts/automation/auto_sequence.py).
"""
from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Dict, List, Optional, Set

import requests

from apollo_prospecting_config import (
    APOLLO_API_KEY,
    APOLLO_BASE_URL,
    APOLLO_REQUEST_TIMEOUT,
    LIST_NAME_PREFIX,
    LIST_REGISTRY_FILE,
    list_name,
)

logger = logging.getLogger("prospecting.list_manager")

# ─── Registry persistence ────────────────────────────────────────────────────


def _load_registry() -> Dict[str, str]:
    """Load { list_name: apollo_list_id } from local JSON cache."""
    if not os.path.exists(LIST_REGISTRY_FILE):
        return {}
    try:
        with open(LIST_REGISTRY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError) as e:
        logger.warning(f"[ListMgr] Registry corrupt ({e}), starting fresh")
        return {}


def _save_registry(registry: Dict[str, str]) -> None:
    tmp = LIST_REGISTRY_FILE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(registry, f, indent=2, sort_keys=True)
        os.replace(tmp, LIST_REGISTRY_FILE)
    except IOError as e:
        logger.warning(f"[ListMgr] Could not save registry: {e}")


# ─── Apollo API helpers ──────────────────────────────────────────────────────


def _headers() -> Dict[str, str]:
    return {
        "Content-Type": "application/json",
        "X-Api-Key": APOLLO_API_KEY or "",
    }


def _apollo_request(
    method: str,
    url: str,
    max_retries: int = 4,
    **kwargs: Any,
) -> Optional[requests.Response]:
    """Generic Apollo request with exponential backoff on 429/5xx."""
    if not APOLLO_API_KEY:
        logger.error("[ListMgr] APOLLO_API_KEY not set — cannot call Apollo")
        return None

    headers = kwargs.pop("headers", {}) or {}
    headers.setdefault("Content-Type", "application/json")
    headers.setdefault("X-Api-Key", APOLLO_API_KEY)
    kwargs["headers"] = headers
    kwargs.setdefault("timeout", APOLLO_REQUEST_TIMEOUT)

    for attempt in range(max_retries):
        try:
            resp = requests.request(method, url, **kwargs)
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            if attempt < max_retries - 1:
                wait = min(2 ** attempt, 30)
                logger.warning(f"[ListMgr] Connection error ({e}), retrying in {wait}s")
                time.sleep(wait)
                continue
            logger.error(f"[ListMgr] Connection failed after {max_retries} tries: {e}")
            return None

        if resp.status_code == 429:
            wait = float(resp.headers.get("Retry-After", min(2 ** attempt, 30)))
            logger.warning(f"[ListMgr] Rate limited, waiting {wait}s")
            time.sleep(wait)
            continue

        if resp.status_code >= 500 and attempt < max_retries - 1:
            wait = min(2 ** attempt, 30)
            logger.warning(f"[ListMgr] Server error {resp.status_code}, retrying in {wait}s")
            time.sleep(wait)
            continue

        return resp

    return None


# ─── Apollo List API ─────────────────────────────────────────────────────────
#
# Apollo exposes contact lists under `labels` in the API. The standard
# conventions used by the Apollo plugin we already call (see README in apollo:*
# skills) are:
#   GET  /labels           → index of lists
#   POST /labels           → create a list  ({name: "...", modality: "contacts"})
#   POST /labels/add_contacts or /contacts/add_to_lists
#                          → attach contact IDs to a list
#
# We implement the canonical patterns and fall back to alternate paths on 404.


def _fetch_all_lists_from_apollo() -> Dict[str, str]:
    """Pull every label/list the Apollo workspace has and return {name: id}."""
    out: Dict[str, str] = {}
    page = 1
    while True:
        url = f"{APOLLO_BASE_URL}/labels"
        resp = _apollo_request("GET", url, params={"page": page, "per_page": 100})
        if not resp:
            break
        if resp.status_code == 404:
            # Some Apollo workspaces expose lists under /contact_lists — try fallback
            break
        if resp.status_code >= 400:
            logger.warning(f"[ListMgr] Unexpected /labels status {resp.status_code}: {resp.text[:200]}")
            break
        data = resp.json() or {}
        labels = data.get("labels") or data.get("contact_lists") or []
        if not labels:
            break
        for lab in labels:
            name = (lab.get("name") or "").strip()
            lid = lab.get("id")
            if name and lid:
                out[name] = lid
        # Pagination
        pagination = data.get("pagination") or {}
        total_pages = pagination.get("total_pages") or 0
        if total_pages and page >= total_pages:
            break
        if len(labels) < 100:
            break
        page += 1
    return out


def refresh_registry() -> Dict[str, str]:
    """Force-refresh the local list registry from Apollo."""
    logger.info("[ListMgr] Refreshing registry from Apollo /labels")
    lists = _fetch_all_lists_from_apollo()
    filtered = {name: lid for name, lid in lists.items() if name.startswith(LIST_NAME_PREFIX)}
    _save_registry(filtered)
    logger.info(f"[ListMgr] Registry refreshed: {len(filtered)} {LIST_NAME_PREFIX}* lists cached")
    return filtered


def _create_list(name: str) -> Optional[str]:
    """Create a new Apollo list with the given name. Returns list_id or None."""
    url = f"{APOLLO_BASE_URL}/labels"
    body = {"name": name, "modality": "contacts"}
    resp = _apollo_request("POST", url, json=body)
    if not resp:
        return None
    if resp.status_code >= 400:
        logger.error(f"[ListMgr] Create list failed ({resp.status_code}): {resp.text[:300]}")
        return None
    try:
        data = resp.json() or {}
    except ValueError:
        logger.error(f"[ListMgr] Create list returned non-JSON: {resp.text[:200]}")
        return None
    label = data.get("label") or data.get("contact_list") or data
    lid = label.get("id") if isinstance(label, dict) else None
    if not lid:
        logger.error(f"[ListMgr] Create list response missing id: {data}")
        return None
    logger.info(f"[ListMgr] Created list '{name}' → {lid}")
    return lid


def ensure_list(
    industry: str,
    role: str,
    registry: Optional[Dict[str, str]] = None,
    dry_run: bool = False,
) -> Optional[str]:
    """Return the Apollo list_id for (industry, role), creating it if needed.

    - If registry is provided, it's used as a mutable cache; otherwise loaded
      from disk and persisted after any change.
    - In dry_run mode, never writes to Apollo — returns a synthetic id like
      "DRY_<name>" so downstream logic can still thread through the flow.
    """
    name = list_name(industry, role)
    own_registry = registry is None
    if own_registry:
        registry = _load_registry()

    if name in registry:
        return registry[name]

    if dry_run:
        dry_id = f"DRY_{name}"
        registry[name] = dry_id
        if own_registry:
            _save_registry(registry)
        logger.info(f"[ListMgr] [dry-run] Would ensure list '{name}' → {dry_id}")
        return dry_id

    # Not in local registry — refresh from Apollo first in case the list exists
    # but wasn't previously cached (e.g., created manually in UI).
    apollo_index = _fetch_all_lists_from_apollo()
    if name in apollo_index:
        lid = apollo_index[name]
        registry[name] = lid
        if own_registry:
            _save_registry(registry)
        logger.info(f"[ListMgr] Found existing list '{name}' → {lid}")
        return lid

    # Create fresh.
    lid = _create_list(name)
    if not lid:
        return None
    registry[name] = lid
    if own_registry:
        _save_registry(registry)
    return lid


# ─── Add contacts to a list ──────────────────────────────────────────────────


def add_contacts_to_list(
    list_id: str,
    contact_ids: List[str],
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Add a batch of Apollo contact IDs to a list.

    Returns:
        { "added": int, "skipped": int, "failed": int, "list_id": str }

    Apollo's POST /contacts/add_to_lists accepts {contact_ids:[], label_ids:[]}.
    It's idempotent — contacts already in the list are silently skipped.
    """
    result = {"added": 0, "skipped": 0, "failed": 0, "list_id": list_id}
    if not contact_ids:
        return result

    # De-dupe within the batch to avoid wasting API quota
    unique_ids = list(dict.fromkeys(cid for cid in contact_ids if cid))
    if len(unique_ids) != len(contact_ids):
        result["skipped"] += len(contact_ids) - len(unique_ids)

    if dry_run or str(list_id).startswith("DRY_"):
        result["added"] = len(unique_ids)
        logger.info(f"[ListMgr] [dry-run] Would add {len(unique_ids)} contacts to list {list_id}")
        return result

    # Apollo caps bulk adds around 100 per request — chunk defensively.
    chunk_size = 100
    for i in range(0, len(unique_ids), chunk_size):
        chunk = unique_ids[i:i + chunk_size]
        url = f"{APOLLO_BASE_URL}/contacts/add_to_lists"
        body = {"contact_ids": chunk, "label_ids": [list_id]}
        resp = _apollo_request("POST", url, json=body)
        if not resp:
            result["failed"] += len(chunk)
            continue
        if resp.status_code == 404:
            # Fallback path used by some Apollo workspaces
            url2 = f"{APOLLO_BASE_URL}/labels/{list_id}/add_contacts"
            resp = _apollo_request("POST", url2, json={"contact_ids": chunk})
            if not resp:
                result["failed"] += len(chunk)
                continue
        if resp.status_code >= 400:
            logger.error(f"[ListMgr] add_to_lists failed ({resp.status_code}): {resp.text[:300]}")
            result["failed"] += len(chunk)
            continue
        result["added"] += len(chunk)
        logger.info(f"[ListMgr] Added {len(chunk)} contacts to list {list_id}")

    return result


# ─── Bulk-ensure helper (engine entrypoint) ──────────────────────────────────


def ensure_all_segment_lists(
    segments: List[Dict[str, str]],
    dry_run: bool = False,
) -> Dict[str, Dict[str, str]]:
    """Given a list of segment dicts ({industry, role, ...}), ensure every
    list exists in Apollo and return { segment_key: { list_name, list_id } }.
    """
    registry = _load_registry()
    out: Dict[str, Dict[str, str]] = {}
    created = 0
    reused = 0
    failed = 0
    for seg in segments:
        industry = seg["industry"]
        role = seg["role"]
        skey = seg.get("segment") or f"KSA_{industry}_{role}"
        name = list_name(industry, role)
        existed = name in registry
        lid = ensure_list(industry, role, registry=registry, dry_run=dry_run)
        if lid:
            out[skey] = {"list_name": name, "list_id": lid}
            if existed:
                reused += 1
            else:
                created += 1
        else:
            failed += 1
            logger.error(f"[ListMgr] Failed to ensure list for segment {skey}")
    _save_registry(registry)
    logger.info(f"[ListMgr] ensure_all_segment_lists: {created} created, {reused} reused, {failed} failed")
    return out


# ─── CLI self-test ───────────────────────────────────────────────────────────


def _self_test():
    print("Registry file:", LIST_REGISTRY_FILE)
    print("Loaded registry:", _load_registry())
    from apollo_segment_router import all_target_segments
    print("\nDry-run ensuring all 20 segment lists:")
    result = ensure_all_segment_lists(all_target_segments(), dry_run=True)
    for skey, info in result.items():
        print(f"  {skey:40s} → {info['list_id']}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    _self_test()
