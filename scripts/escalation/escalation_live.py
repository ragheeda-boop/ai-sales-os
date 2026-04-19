#!/usr/bin/env python3
"""
Escalation Live (v1.0)

Real-time bundle source for the HOT Lead Escalation Layer.

Two independent candidate streams feed the engine:

    1. Webhook Inbox    — append-only JSONL written by webhook_server.py
                          when Apollo POSTs engagement events (email_reply,
                          email_open, meeting_requested, buying_signal).
                          Drained and archived per run.

    2. Notion HOT scan  — lightweight Notion Contacts DB query for pages
                          updated within the lookback window that carry
                          Replied / Meeting Booked / high Email Open Count.

    webhook inbox ─┐
                   ├──► build_live_bundles() ──► escalation_engine.run_escalation()
    notion scan ──┘

Both streams produce bundles in the shape expected by hot_lead_detector —
the engine itself is stream-agnostic. Dedup across streams: if the same
contact_id arrives from both, the webhook bundle wins (it's fresher and
carries explicit reply_intent).

This module is pure side-effect-aware (it moves processed webhook events
from the inbox to an archive file) but does NOT create tasks, does NOT
call Apollo, does NOT write to Notion. It ONLY reads Notion pages and
drains the inbox queue.

Public API:
    append_webhook_event(event_type, payload)        # thin writer for webhook_server
    drain_webhook_inbox(since_minutes)               # returns drained bundles
    fetch_notion_hot_candidates(since_minutes, limit) # returns Notion bundles
    build_live_bundles(since_minutes, *, include_webhooks=True,
                       include_notion=True, notion_limit=None)

CLI:
    python escalation_live.py --self-test
    python escalation_live.py --preview --lookback-minutes 30
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from escalation_config import (
    INTENT_BUYING_SIGNAL,
    INTENT_DEMO_REQ,
    INTENT_MEETING_REQ,
    INTENT_PRICING_REQ,
    LIVE_DEFAULT_LOOKBACK_MINUTES,
    LIVE_NOTION_FETCH_LIMIT,
    LIVE_NOTION_FIELDS,
    QUEUE_DIR,
    WEBHOOK_INBOX_FILE,
    WEBHOOK_INBOX_PROCESSED_FILE,
)

# ─── Logging ─────────────────────────────────────────────────────────────────

_LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "escalation_live.log")
logger = logging.getLogger("escalation_live")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    fh = logging.FileHandler(_LOG_FILE)
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
    logger.addHandler(fh)


# ─── Webhook Inbox writer (used by webhook_server.py) ────────────────────────


def append_webhook_event(event_type: str, payload: Dict[str, Any]) -> bool:
    """Append one event to the webhook inbox JSONL. Called by webhook_server.

    event_type: one of "email_reply", "email_open", "meeting_requested",
                "buying_signal", or any free-form string. Escalation will
                best-effort-map unknown types.
    payload:    arbitrary JSON-serializable dict containing at minimum
                contact_id (Apollo Contact Id or Notion page_id).
    Returns True on successful write.
    """
    if not event_type:
        logger.warning("append_webhook_event: empty event_type — dropping")
        return False
    if not isinstance(payload, dict):
        logger.warning("append_webhook_event: non-dict payload — dropping")
        return False

    record = {
        "received_at":  datetime.now(timezone.utc).isoformat(),
        "type":         str(event_type),
        "payload":      payload,
    }
    try:
        os.makedirs(os.path.dirname(WEBHOOK_INBOX_FILE), exist_ok=True)
        with open(WEBHOOK_INBOX_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, default=str) + "\n")
        return True
    except OSError as e:
        logger.error("append_webhook_event: write failed: %s", e)
        return False


# ─── Webhook Inbox drain ─────────────────────────────────────────────────────


# Event-type → reply_intent map. Keep in sync with the escalation_policy
# INTENT_TO_SEQ_POLICY keys so the detector/policy layers stay aligned.
_WEBHOOK_INTENT_MAP: Dict[str, str] = {
    "meeting_requested":    INTENT_MEETING_REQ,
    "meeting_request":      INTENT_MEETING_REQ,
    "pricing_request":      INTENT_PRICING_REQ,
    "demo_request":         INTENT_DEMO_REQ,
    "buying_signal":        INTENT_BUYING_SIGNAL,
}


def _read_inbox_lines(path: str) -> List[Dict[str, Any]]:
    if not os.path.exists(path):
        return []
    rows: List[Dict[str, Any]] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                logger.warning("Skipping malformed inbox line: %s", line[:120])
    return rows


def _archive_processed(rows: List[Dict[str, Any]]) -> None:
    if not rows:
        return
    try:
        os.makedirs(os.path.dirname(WEBHOOK_INBOX_PROCESSED_FILE), exist_ok=True)
        with open(WEBHOOK_INBOX_PROCESSED_FILE, "a", encoding="utf-8") as f:
            for row in rows:
                row_ts = dict(row)
                row_ts["processed_at"] = datetime.now(timezone.utc).isoformat()
                f.write(json.dumps(row_ts, default=str) + "\n")
    except OSError as e:
        logger.error("_archive_processed: write failed: %s", e)


def _rewrite_inbox(remaining: List[Dict[str, Any]]) -> None:
    """Atomically rewrite the inbox with only the un-drained (future-window) rows."""
    try:
        os.makedirs(os.path.dirname(WEBHOOK_INBOX_FILE), exist_ok=True)
        tmp = WEBHOOK_INBOX_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for row in remaining:
                f.write(json.dumps(row, default=str) + "\n")
        os.replace(tmp, WEBHOOK_INBOX_FILE)
    except OSError as e:
        logger.error("_rewrite_inbox: failed: %s", e)


def _parse_iso(ts: str) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _webhook_event_to_bundle(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Convert one webhook inbox row → a signal bundle for hot_lead_detector."""
    payload = row.get("payload") or {}
    event_type = (row.get("type") or "").strip().lower()
    contact_id = str(payload.get("contact_id") or payload.get("apollo_contact_id")
                     or payload.get("id") or "").strip()
    if not contact_id:
        return None

    received_at = row.get("received_at") or datetime.now(timezone.utc).isoformat()

    # Intent mapping: explicit reply_intent in payload wins, else derived from event_type.
    intent = (payload.get("reply_intent") or "").strip().lower() or None
    if not intent:
        intent = _WEBHOOK_INTENT_MAP.get(event_type)

    replied         = bool(payload.get("replied") or event_type in {"email_reply"})
    meeting_booked  = bool(payload.get("meeting_booked") or event_type in {"meeting_booked"})
    email_open_cnt  = int(payload.get("email_open_count") or (1 if event_type == "email_open" else 0))

    bundle: Dict[str, Any] = {
        "contact_id":                  contact_id,
        "contact_name":                payload.get("contact_name") or payload.get("full_name"),
        "contact_page_id":             payload.get("contact_page_id"),
        "company_page_id":             payload.get("company_page_id"),
        "title":                       payload.get("title"),
        "seniority":                   payload.get("seniority"),
        "role":                        payload.get("role"),
        "industry":                    payload.get("industry"),
        "employee_count":              payload.get("employee_count"),
        "reply_intent":                intent,
        "reply_intent_confidence":     payload.get("reply_intent_confidence"),
        "reply_received_at":           payload.get("reply_received_at") or received_at,
        "replied":                     replied,
        "meeting_booked":              meeting_booked,
        "email_open_count":            email_open_cnt,
        "repeated_engagement_detected": bool(payload.get("repeated_engagement_detected")),
        "last_engaged_at":             payload.get("last_engaged_at") or received_at,
        "in_sequence":                 bool(payload.get("in_sequence", False)),
        "sequence_name":               payload.get("sequence_name"),
        "stop_sequence":               bool(payload.get("stop_sequence", False)),
        "pause_sequence":              bool(payload.get("pause_sequence", False)),
        "contact_channels":            payload.get("contact_channels") or {},
        "contact_owner":               payload.get("contact_owner"),
        "company_owner":               payload.get("company_owner"),
        "_source":                     "webhook",
        "_webhook_event_type":         event_type,
    }
    return bundle


def drain_webhook_inbox(since_minutes: int = LIVE_DEFAULT_LOOKBACK_MINUTES
                        ) -> Tuple[List[Dict[str, Any]], int, int]:
    """Drain webhook inbox events received within the lookback window.

    Events older than the window are discarded (they're stale HOT signals
    and would fail SLA anyway). Events newer than the window (shouldn't
    happen but defensive) are kept in the inbox for the next run.

    Returns (bundles, drained_count, stale_count).
    """
    rows = _read_inbox_lines(WEBHOOK_INBOX_FILE)
    if not rows:
        return [], 0, 0

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(minutes=since_minutes)

    drained: List[Dict[str, Any]] = []
    stale:   List[Dict[str, Any]] = []
    future:  List[Dict[str, Any]] = []  # unusual but keep for next run

    for row in rows:
        ts = _parse_iso(row.get("received_at", ""))
        if ts is None:
            # Can't time-locate — treat as drainable (don't leak forever).
            drained.append(row)
        elif ts < cutoff:
            stale.append(row)
        elif ts > now + timedelta(minutes=1):
            future.append(row)
        else:
            drained.append(row)

    # Archive everything we're consuming (drained + stale). Keep future rows.
    _archive_processed(drained + stale)
    _rewrite_inbox(future)

    bundles: List[Dict[str, Any]] = []
    for row in drained:
        b = _webhook_event_to_bundle(row)
        if b is not None:
            bundles.append(b)

    if bundles or stale:
        logger.info("[Live] Webhook drain: drained=%d stale=%d bundles=%d "
                    "future_kept=%d", len(drained), len(stale), len(bundles),
                    len(future))
    return bundles, len(drained), len(stale)


# ─── Notion HOT candidate scan ───────────────────────────────────────────────


def _notion_env() -> Dict[str, str]:
    return {
        "NOTION_API_KEY":              os.getenv("NOTION_API_KEY", ""),
        "NOTION_DATABASE_ID_CONTACTS": os.getenv("NOTION_DATABASE_ID_CONTACTS", ""),
        "NOTION_DATABASE_ID_COMPANIES": os.getenv("NOTION_DATABASE_ID_COMPANIES", ""),
    }


def _rt_text(prop: Optional[Dict[str, Any]]) -> str:
    if not prop:
        return ""
    for key in ("rich_text", "title"):
        items = prop.get(key)
        if items:
            return "".join(i.get("plain_text") or i.get("text", {}).get("content", "")
                            for i in items).strip()
    if "email" in prop and prop.get("email"):
        return str(prop["email"]).strip()
    if "phone_number" in prop and prop.get("phone_number"):
        return str(prop["phone_number"]).strip()
    return ""


def _select_name(prop: Optional[Dict[str, Any]]) -> str:
    if not prop:
        return ""
    sel = prop.get("select") or prop.get("status") or {}
    return (sel.get("name") or "").strip()


def _checkbox(prop: Optional[Dict[str, Any]]) -> bool:
    if not prop:
        return False
    return bool(prop.get("checkbox"))


def _number(prop: Optional[Dict[str, Any]]) -> Optional[int]:
    if not prop:
        return None
    n = prop.get("number")
    if n is None:
        return None
    try:
        return int(n)
    except (ValueError, TypeError):
        return None


def _date_start(prop: Optional[Dict[str, Any]]) -> Optional[str]:
    if not prop:
        return None
    d = prop.get("date") or {}
    return d.get("start")


def _ai_reply_action_to_intent(action: str) -> Optional[str]:
    """Map reply_intelligence's AI Reply Action free-text → canonical intent."""
    a = (action or "").strip().lower()
    if not a:
        return None
    if "meeting" in a or "book" in a:
        return INTENT_MEETING_REQ
    if "pricing" in a or "pricing request" in a:
        return INTENT_PRICING_REQ
    if "demo" in a:
        return INTENT_DEMO_REQ
    if "buying" in a or "commercial" in a:
        return INTENT_BUYING_SIGNAL
    return None


def _query_notion_contacts_recent(
    db_id: str,
    api_key: str,
    since_minutes: int,
    limit: int,
) -> List[Dict[str, Any]]:
    """Query the Contacts DB for pages edited within the lookback window.

    Uses Notion's `timestamp=last_edited_time` sort + cursor pagination.
    Client-side filter: we keep only pages where at least one of
    Replied / Meeting Booked / Email Open Count >= 2 is present.
    """
    try:
        import requests  # type: ignore
    except ImportError:
        logger.error("[Live] requests library not available — cannot query Notion")
        return []

    if not db_id or not api_key:
        logger.info("[Live] Notion env not configured — skipping Notion scan")
        return []

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(minutes=since_minutes)
    cutoff_iso = cutoff.isoformat()

    url = f"https://api.notion.com/v1/databases/{db_id}/query"
    headers = {
        "Authorization":  f"Bearer {api_key}",
        "Content-Type":   "application/json",
        "Notion-Version": "2022-06-28",
    }

    pages: List[Dict[str, Any]] = []
    cursor: Optional[str] = None
    page_cap_hit = False

    while len(pages) < limit:
        body: Dict[str, Any] = {
            "page_size": min(100, limit - len(pages)),
            "sorts": [{"timestamp": "last_edited_time", "direction": "descending"}],
        }
        if cursor:
            body["start_cursor"] = cursor
        try:
            resp = requests.post(url, headers=headers, json=body, timeout=30)
        except Exception as e:
            logger.error("[Live] Notion query threw: %s", e)
            return pages
        if resp.status_code >= 400:
            logger.error("[Live] Notion query %s %s", resp.status_code, resp.text[:300])
            return pages
        data = resp.json()
        results = data.get("results") or []

        # Early-exit once we walk past the cutoff — results are DESC by last_edited.
        stopped = False
        for page in results:
            last_edit = page.get("last_edited_time") or ""
            if last_edit and last_edit < cutoff_iso:
                stopped = True
                break
            pages.append(page)
            if len(pages) >= limit:
                page_cap_hit = True
                break

        if stopped or not data.get("has_more") or page_cap_hit:
            break
        cursor = data.get("next_cursor")

    if page_cap_hit:
        logger.warning("[Live] Notion fetch hit LIVE_NOTION_FETCH_LIMIT=%d — "
                       "results may be incomplete", limit)
    return pages


def _notion_page_to_bundle(
    page: Dict[str, Any],
    *,
    company_industry_lookup: Optional[Dict[str, Tuple[str, Optional[int]]]] = None,
) -> Optional[Dict[str, Any]]:
    """Convert one Notion Contacts page → a signal bundle. Returns None if the
    page shows no real engagement signal."""
    props = page.get("properties") or {}
    F = LIVE_NOTION_FIELDS

    replied        = _checkbox(props.get(F["replied"]))
    meeting_booked = _checkbox(props.get(F["meeting_booked"]))
    open_count     = _number(props.get(F["email_open_count"])) or 0

    if not (replied or meeting_booked or open_count >= 2):
        return None  # no HOT-shaped signal on this page

    contact_id = (_rt_text(props.get(F["apollo_contact_id"]))
                   or page.get("id") or "").strip()
    if not contact_id:
        return None

    full_name    = _rt_text(props.get(F["full_name"]))
    title        = _rt_text(props.get(F["title"]))
    seniority    = _select_name(props.get(F["seniority"]))
    email        = _rt_text(props.get(F["email"]))
    owner        = _rt_text(props.get(F["contact_owner"]))
    last_ct_iso  = _date_start(props.get(F["last_contacted"]))
    ai_status    = _select_name(props.get(F["ai_reply_status"]))
    ai_action    = _rt_text(props.get(F["ai_reply_action"]))

    # Company lookup (Industry + Employees) if we've preloaded them.
    company_rel = (props.get(F["company"]) or {}).get("relation") or []
    company_page_id = company_rel[0]["id"] if company_rel else None
    industry, employee_count = "", None
    if company_page_id and company_industry_lookup:
        industry, employee_count = company_industry_lookup.get(
            company_page_id, ("", None)
        )

    # Intent preference: AI Reply Action → AI Reply Status → derived from signals
    intent = _ai_reply_action_to_intent(ai_action)
    if not intent and replied:
        # Fallback: a bare "replied" with no AI classification → positive-ish
        intent = None  # let the engine score engagement, not intent

    channels: Dict[str, str] = {}
    if email:
        channels["email"] = email

    last_engaged_at = last_ct_iso or (page.get("last_edited_time"))

    bundle: Dict[str, Any] = {
        "contact_id":                  contact_id,
        "contact_name":                full_name or None,
        "contact_page_id":             page.get("id"),
        "company_page_id":             company_page_id,
        "title":                       title or None,
        "seniority":                   (seniority or "").lower().replace("-", "_") or None,
        "role":                        None,
        "industry":                    (industry or "").lower() or None,
        "employee_count":              employee_count,
        "reply_intent":                intent,
        "reply_intent_confidence":     None,
        "reply_received_at":           last_engaged_at,
        "replied":                     replied,
        "meeting_booked":              meeting_booked,
        "email_open_count":            open_count,
        "repeated_engagement_detected": open_count >= 3,
        "last_engaged_at":             last_engaged_at,
        "in_sequence":                 False,  # unknown from page props alone
        "sequence_name":               None,
        "stop_sequence":               False,
        "pause_sequence":              False,
        "contact_channels":            channels,
        "contact_owner":               owner or None,
        "company_owner":               None,
        "_source":                     "notion_scan",
        "_ai_reply_status":            ai_status or None,
        "_ai_reply_action":            ai_action or None,
    }
    return bundle


def fetch_notion_hot_candidates(
    since_minutes: int = LIVE_DEFAULT_LOOKBACK_MINUTES,
    limit: int = LIVE_NOTION_FETCH_LIMIT,
) -> List[Dict[str, Any]]:
    """Scan Notion Contacts DB for recently-edited pages carrying HOT signals.

    Returns a list of bundles. Empty if env is not configured or nothing
    qualified in the window.
    """
    env = _notion_env()
    pages = _query_notion_contacts_recent(
        env["NOTION_DATABASE_ID_CONTACTS"], env["NOTION_API_KEY"],
        since_minutes, limit,
    )
    if not pages:
        return []

    bundles: List[Dict[str, Any]] = []
    for page in pages:
        b = _notion_page_to_bundle(page)
        if b is not None:
            bundles.append(b)
    logger.info("[Live] Notion scan: pages=%d bundles=%d (lookback=%dm)",
                len(pages), len(bundles), since_minutes)
    return bundles


# ─── Combined build (webhook + notion, deduped) ──────────────────────────────


def build_live_bundles(
    since_minutes: int = LIVE_DEFAULT_LOOKBACK_MINUTES,
    *,
    include_webhooks: bool = True,
    include_notion: bool = True,
    notion_limit: Optional[int] = None,
) -> Dict[str, Any]:
    """Fetch live HOT candidates from both streams, deduped on contact_id.

    Dedup rule: webhook bundle wins over Notion bundle for the same contact_id
    (webhook is fresher + carries explicit reply_intent). Order preserved:
    webhook bundles first, then Notion bundles that aren't already covered.

    Returns:
        {
          "bundles": [...],
          "stats":   {webhook_bundles, webhook_stale, notion_bundles,
                      deduped_notion, total},
        }
    """
    webhook_bundles: List[Dict[str, Any]] = []
    webhook_stale = 0
    if include_webhooks:
        webhook_bundles, _drained, webhook_stale = drain_webhook_inbox(since_minutes)

    notion_bundles: List[Dict[str, Any]] = []
    if include_notion:
        notion_bundles = fetch_notion_hot_candidates(
            since_minutes, notion_limit or LIVE_NOTION_FETCH_LIMIT,
        )

    seen_cids = {b.get("contact_id") for b in webhook_bundles if b.get("contact_id")}
    filtered_notion: List[Dict[str, Any]] = []
    deduped = 0
    for b in notion_bundles:
        if b.get("contact_id") in seen_cids:
            deduped += 1
            continue
        filtered_notion.append(b)

    combined = webhook_bundles + filtered_notion
    stats = {
        "webhook_bundles":  len(webhook_bundles),
        "webhook_stale":    webhook_stale,
        "notion_bundles":   len(notion_bundles),
        "deduped_notion":   deduped,
        "total":            len(combined),
        "lookback_minutes": since_minutes,
    }
    logger.info("[Live] build_live_bundles: %s", stats)
    return {"bundles": combined, "stats": stats}


# ─── CLI ─────────────────────────────────────────────────────────────────────


def main() -> int:
    p = argparse.ArgumentParser(description="Escalation live bundle builder")
    p.add_argument("--self-test", action="store_true")
    p.add_argument("--preview", action="store_true",
                   help="Build live bundles and print a summary — no engine run")
    p.add_argument("--lookback-minutes", type=int, default=LIVE_DEFAULT_LOOKBACK_MINUTES)
    p.add_argument("--no-webhooks", action="store_true")
    p.add_argument("--no-notion", action="store_true")
    p.add_argument("--notion-limit", type=int, default=LIVE_NOTION_FETCH_LIMIT)
    args = p.parse_args()

    if args.self_test:
        return _self_test()

    if args.preview:
        result = build_live_bundles(
            args.lookback_minutes,
            include_webhooks=not args.no_webhooks,
            include_notion=not args.no_notion,
            notion_limit=args.notion_limit,
        )
        print(json.dumps({
            "stats": result["stats"],
            "sample_bundles": result["bundles"][:3],
            "contact_ids": [b.get("contact_id") for b in result["bundles"]],
        }, indent=2, default=str))
        return 0

    p.print_help()
    return 2


# ─── Self-test ───────────────────────────────────────────────────────────────


def _self_test() -> int:  # noqa: C901  (testing code allowed to be longer)
    import tempfile
    print("=== Escalation Live — Self-Test ===\n")
    passed = failed = 0

    # Redirect inbox paths into a tempdir and ensure we never touch prod.
    global WEBHOOK_INBOX_FILE, WEBHOOK_INBOX_PROCESSED_FILE  # noqa: PLW0603
    import escalation_config as ec  # re-aliased so we can flip its module attrs too
    tmpdir = tempfile.mkdtemp(prefix="escalation_live_test_")
    orig_inbox   = WEBHOOK_INBOX_FILE
    orig_archive = WEBHOOK_INBOX_PROCESSED_FILE
    orig_cfg_inbox   = ec.WEBHOOK_INBOX_FILE
    orig_cfg_archive = ec.WEBHOOK_INBOX_PROCESSED_FILE
    WEBHOOK_INBOX_FILE           = os.path.join(tmpdir, "webhook_inbox.jsonl")
    WEBHOOK_INBOX_PROCESSED_FILE = os.path.join(tmpdir, "webhook_inbox_processed.jsonl")
    ec.WEBHOOK_INBOX_FILE            = WEBHOOK_INBOX_FILE
    ec.WEBHOOK_INBOX_PROCESSED_FILE  = WEBHOOK_INBOX_PROCESSED_FILE

    try:
        # 1) append_webhook_event writes a valid line
        ok = append_webhook_event("email_reply", {
            "contact_id":   "c_abc",
            "contact_name": "Khalid CFO",
            "title":        "Chief Financial Officer",
            "seniority":    "c_suite",
            "industry":     "banking",
            "employee_count": 3000,
            "replied":      True,
            "email_open_count": 3,
            "contact_channels": {"email": "k@b.com", "phone": "+9665555"},
        })
        if ok and os.path.exists(WEBHOOK_INBOX_FILE):
            print("  [PASS] append_webhook_event wrote a line"); passed += 1
        else:
            print("  [FAIL] append_webhook_event didn't write"); failed += 1

        # 2) meeting_requested mapping
        append_webhook_event("meeting_requested", {
            "contact_id":   "c_meeting",
            "contact_name": "Meeting Person",
            "title":        "VP Sales",
            "seniority":    "vp",
            "industry":     "fintech",
            "employee_count": 1200,
            "contact_channels": {"email": "m@f.com"},
        })
        # Older (stale) — outside lookback window
        old_ts = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()
        with open(WEBHOOK_INBOX_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "received_at": old_ts,
                "type": "email_open",
                "payload": {"contact_id": "c_stale", "email_open_count": 2},
            }) + "\n")

        bundles, drained, stale = drain_webhook_inbox(since_minutes=30)
        if drained == 2 and stale == 1:
            print(f"  [PASS] drained=2 stale=1 (got drained={drained} stale={stale})"); passed += 1
        else:
            print(f"  [FAIL] drained=2 stale=1 expected, got drained={drained} stale={stale}"); failed += 1

        if len(bundles) == 2:
            print("  [PASS] 2 fresh bundles built"); passed += 1
        else:
            print(f"  [FAIL] expected 2 bundles, got {len(bundles)}"); failed += 1

        meeting_bundle = next((b for b in bundles if b["contact_id"] == "c_meeting"), None)
        if meeting_bundle and meeting_bundle.get("reply_intent") == INTENT_MEETING_REQ:
            print("  [PASS] meeting_requested → reply_intent=meeting_request"); passed += 1
        else:
            print(f"  [FAIL] meeting_requested mapping wrong: {meeting_bundle}"); failed += 1

        reply_bundle = next((b for b in bundles if b["contact_id"] == "c_abc"), None)
        if reply_bundle and reply_bundle.get("replied") is True:
            print("  [PASS] email_reply → replied=True"); passed += 1
        else:
            print(f"  [FAIL] email_reply bundle missing replied flag: {reply_bundle}"); failed += 1

        # 3) Inbox is now empty (future rows only); archive has 3 rows
        remaining_inbox = _read_inbox_lines(WEBHOOK_INBOX_FILE)
        archive_rows    = _read_inbox_lines(WEBHOOK_INBOX_PROCESSED_FILE)
        if len(remaining_inbox) == 0 and len(archive_rows) == 3:
            print(f"  [PASS] inbox drained (0 remaining), archive has 3 rows"); passed += 1
        else:
            print(f"  [FAIL] inbox={len(remaining_inbox)} archive={len(archive_rows)}"); failed += 1

        # 4) Second drain is a no-op
        bundles2, drained2, stale2 = drain_webhook_inbox(since_minutes=30)
        if not bundles2 and drained2 == 0 and stale2 == 0:
            print("  [PASS] second drain is a no-op"); passed += 1
        else:
            print(f"  [FAIL] second drain: bundles={len(bundles2)} drained={drained2} stale={stale2}"); failed += 1

        # 5) Malformed payload returns None (contact_id missing)
        with open(WEBHOOK_INBOX_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "received_at": datetime.now(timezone.utc).isoformat(),
                "type": "email_reply",
                "payload": {"full_name": "no_id"},
            }) + "\n")
        bundles3, drained3, _ = drain_webhook_inbox(since_minutes=30)
        if drained3 == 1 and len(bundles3) == 0:
            print("  [PASS] malformed payload (no contact_id) is dropped"); passed += 1
        else:
            print(f"  [FAIL] malformed drain: drained={drained3} bundles={len(bundles3)}"); failed += 1

        # 6) _parse_iso handles Z-suffix
        dt = _parse_iso("2026-04-19T07:00:00Z")
        if dt and dt.tzinfo is not None:
            print("  [PASS] _parse_iso handles Z-suffix"); passed += 1
        else:
            print(f"  [FAIL] _parse_iso Z-suffix: {dt}"); failed += 1

        # 7) _ai_reply_action_to_intent mapping
        cases = [
            ("book a meeting",       INTENT_MEETING_REQ),
            ("send pricing info",    INTENT_PRICING_REQ),
            ("schedule demo",        INTENT_DEMO_REQ),
            ("buying committee",     INTENT_BUYING_SIGNAL),
            ("unsubscribe",          None),
            ("",                     None),
        ]
        ok_count = sum(1 for s, want in cases if _ai_reply_action_to_intent(s) == want)
        if ok_count == len(cases):
            print(f"  [PASS] _ai_reply_action_to_intent {ok_count}/{len(cases)}"); passed += 1
        else:
            print(f"  [FAIL] _ai_reply_action_to_intent {ok_count}/{len(cases)}"); failed += 1

        # 8) _notion_page_to_bundle filters out pages with no signal
        no_signal_page = {
            "id": "page_nosig",
            "properties": {
                LIVE_NOTION_FIELDS["apollo_contact_id"]: {"rich_text": [{"plain_text": "cid_x"}]},
                LIVE_NOTION_FIELDS["full_name"]:         {"title": [{"plain_text": "Quiet Contact"}]},
                LIVE_NOTION_FIELDS["replied"]:           {"checkbox": False},
                LIVE_NOTION_FIELDS["meeting_booked"]:    {"checkbox": False},
                LIVE_NOTION_FIELDS["email_open_count"]:  {"number": 1},
            },
        }
        if _notion_page_to_bundle(no_signal_page) is None:
            print("  [PASS] Notion page without HOT signal → None"); passed += 1
        else:
            print("  [FAIL] Notion page without HOT signal should be None"); failed += 1

        # 9) _notion_page_to_bundle builds a valid bundle
        live_page = {
            "id": "page_hot",
            "last_edited_time": datetime.now(timezone.utc).isoformat(),
            "properties": {
                LIVE_NOTION_FIELDS["apollo_contact_id"]: {"rich_text": [{"plain_text": "cid_hot"}]},
                LIVE_NOTION_FIELDS["full_name"]:         {"title": [{"plain_text": "Hot Lead"}]},
                LIVE_NOTION_FIELDS["title"]:             {"rich_text": [{"plain_text": "CFO"}]},
                LIVE_NOTION_FIELDS["seniority"]:         {"select": {"name": "C-Suite"}},
                LIVE_NOTION_FIELDS["email"]:             {"email": "hot@lead.com"},
                LIVE_NOTION_FIELDS["contact_owner"]:     {"rich_text": [{"plain_text": "Ragheed"}]},
                LIVE_NOTION_FIELDS["replied"]:           {"checkbox": True},
                LIVE_NOTION_FIELDS["meeting_booked"]:    {"checkbox": False},
                LIVE_NOTION_FIELDS["email_open_count"]:  {"number": 4},
                LIVE_NOTION_FIELDS["last_contacted"]:    {"date": {"start": "2026-04-19T06:00:00.000Z"}},
                LIVE_NOTION_FIELDS["ai_reply_action"]:   {"rich_text": [{"plain_text": "Schedule demo"}]},
            },
        }
        hot_bundle = _notion_page_to_bundle(live_page)
        if (hot_bundle and hot_bundle["contact_id"] == "cid_hot"
                and hot_bundle["seniority"] == "c_suite"
                and hot_bundle["replied"] is True
                and hot_bundle["reply_intent"] == INTENT_DEMO_REQ
                and hot_bundle["contact_channels"].get("email") == "hot@lead.com"):
            print("  [PASS] Notion page → valid bundle (seniority normalized, intent mapped)"); passed += 1
        else:
            print(f"  [FAIL] Notion page bundle wrong: {hot_bundle}"); failed += 1

        # 10) build_live_bundles merges + dedups
        # Put a webhook event for cid_hot so webhook wins over Notion.
        append_webhook_event("meeting_requested", {
            "contact_id": "cid_hot",
            "contact_name": "Hot Lead (webhook)",
            "seniority": "c_suite",
            "industry": "banking",
            "employee_count": 5000,
            "contact_channels": {"email": "hot@lead.com", "phone": "+9661111"},
        })
        # Monkey-patch fetch_notion_hot_candidates so we don't hit the network.
        mod = sys.modules[__name__]
        orig_fetch = mod.fetch_notion_hot_candidates
        mod.fetch_notion_hot_candidates = lambda since_minutes=30, limit=200: [hot_bundle, {
            "contact_id": "cid_notion_only",
            "contact_name": "Other Notion Lead",
            "seniority": "vp",
            "replied": True,
            "email_open_count": 2,
            "contact_channels": {"email": "other@x.com"},
            "_source": "notion_scan",
        }]
        try:
            result = build_live_bundles(30, include_webhooks=True, include_notion=True)
        finally:
            mod.fetch_notion_hot_candidates = orig_fetch

        stats = result["stats"]
        if (stats["webhook_bundles"] == 1 and stats["notion_bundles"] == 2
                and stats["deduped_notion"] == 1 and stats["total"] == 2):
            print(f"  [PASS] build_live_bundles dedup: {stats}"); passed += 1
        else:
            print(f"  [FAIL] build_live_bundles stats wrong: {stats}"); failed += 1

        # The surviving cid_hot bundle must be the webhook one (has meeting_requested)
        cid_hot_bundles = [b for b in result["bundles"] if b["contact_id"] == "cid_hot"]
        if (len(cid_hot_bundles) == 1
                and cid_hot_bundles[0].get("_source") == "webhook"
                and cid_hot_bundles[0].get("reply_intent") == INTENT_MEETING_REQ):
            print("  [PASS] webhook wins over Notion for same contact_id"); passed += 1
        else:
            print(f"  [FAIL] dedup winner wrong: {cid_hot_bundles}"); failed += 1

        # 11) include_webhooks=False skips webhook drain
        append_webhook_event("email_reply", {"contact_id": "should_not_drain"})
        mod.fetch_notion_hot_candidates = lambda since_minutes=30, limit=200: []
        try:
            r2 = build_live_bundles(30, include_webhooks=False, include_notion=True)
        finally:
            mod.fetch_notion_hot_candidates = orig_fetch
        if r2["stats"]["webhook_bundles"] == 0:
            print("  [PASS] include_webhooks=False skips drain"); passed += 1
        else:
            print(f"  [FAIL] include_webhooks=False leaked: {r2['stats']}"); failed += 1

        # Confirm inbox still has the un-drained row
        kept = _read_inbox_lines(WEBHOOK_INBOX_FILE)
        if len(kept) == 1 and kept[0]["payload"]["contact_id"] == "should_not_drain":
            print("  [PASS] un-drained inbox row preserved across skip"); passed += 1
        else:
            print(f"  [FAIL] skip drain didn't preserve inbox: {kept}"); failed += 1

        # 12) include_notion=False skips Notion scan
        called = {"n": 0}
        def _mocked(*_a, **_kw):
            called["n"] += 1
            return []
        mod.fetch_notion_hot_candidates = _mocked
        try:
            _ = build_live_bundles(30, include_webhooks=False, include_notion=False)
        finally:
            mod.fetch_notion_hot_candidates = orig_fetch
        if called["n"] == 0:
            print("  [PASS] include_notion=False skips Notion query"); passed += 1
        else:
            print(f"  [FAIL] include_notion=False still called Notion {called['n']} times"); failed += 1

    finally:
        import shutil
        shutil.rmtree(tmpdir, ignore_errors=True)
        WEBHOOK_INBOX_FILE           = orig_inbox
        WEBHOOK_INBOX_PROCESSED_FILE = orig_archive
        ec.WEBHOOK_INBOX_FILE            = orig_cfg_inbox
        ec.WEBHOOK_INBOX_PROCESSED_FILE  = orig_cfg_archive

    print(f"\n=== {passed} passed, {failed} failed ===")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
