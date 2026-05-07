#!/usr/bin/env python3
"""
Smoke test for POST /webhook/open (V12 Signal Hierarchy Day 2-B).

Uses Flask's test client + monkey-patched Notion I/O so we can validate the
handler end-to-end without hitting real APIs. Covers:

    1. open event    — email lookup → Email Open Count increment + Last Opened At
    2. open event    — contact_id lookup
    3. open event    — direct contact_page_id lookup
    4. click event   — sets Click Signal + Last Clicked At + Click Target + bump count
    5. missing event_type → 400
    6. unsupported event_type → 400
    7. no contact match → 404
    8. malformed payload → 400
    9. signature mismatch → 401 (when APOLLO_WEBHOOK_SECRET set)
    10. opened_at passes through when provided
    11. current open count increments correctly (read-modify-write)
    12. Apollo-native email.opened on /webhook routes to engagement writer
    13. Apollo-native email.replied sets Replied + Contact Responded fields

Run:
    python scripts/webhooks/_webhook_open_smoke.py
"""
import os
import sys
import json
import hmac
import hashlib
from datetime import datetime

# Make scripts/ importable (webhook_server.py does this at runtime too)
HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS_ROOT = os.path.dirname(HERE)
sys.path.insert(0, SCRIPTS_ROOT)

# Set env BEFORE importing webhook_server (it reads at import time)
os.environ.setdefault("NOTION_API_KEY", "test-key")
os.environ.setdefault("APOLLO_API_KEY", "test-apollo")
os.environ.setdefault("NOTION_DATABASE_ID_CONTACTS", "contacts-db")
os.environ.setdefault("NOTION_DATABASE_ID_COMPANIES", "companies-db")

# Import the module under test
import webhooks.webhook_server as ws

# ═══════════════════════════════════════════════════════════════════════════
# In-memory stand-ins for Notion
# ═══════════════════════════════════════════════════════════════════════════

PAGE_STATE = {}  # page_id → {"properties": {...}}
UPDATES = []     # list of (page_id, properties)
ESCALATION_APPENDS = []  # list of (event_type, payload)

def _mock_notion_request(method, endpoint, *args, **kwargs):
    if method == "GET" and endpoint.startswith("/pages/"):
        pid = endpoint.split("/pages/")[1].strip("/")
        page = PAGE_STATE.get(pid)
        if page is None:
            return None
        return page
    return {"ok": True}

def _mock_update_page(page_id, properties):
    UPDATES.append((page_id, properties))
    # Merge into PAGE_STATE so subsequent GETs see the write
    page = PAGE_STATE.setdefault(page_id, {"properties": {}})
    page["properties"].update(properties)
    return True

def _mock_escalation_append(event_type, payload):
    ESCALATION_APPENDS.append((event_type, payload))
    return True

class _MockEscLive:
    @staticmethod
    def append_webhook_event(event_type, payload):
        return _mock_escalation_append(event_type, payload)

def _mock_lazy_import_escalation_live():
    return _MockEscLive

# Apply patches
ws.notion_request = _mock_notion_request
ws.update_page = _mock_update_page
ws._lazy_import_escalation_live = _mock_lazy_import_escalation_live

# Seed lookups + page state
ws.contact_lookup.clear()
ws.contact_lookup["email:alice@example.com"] = "page-alice"
ws.contact_lookup["aid:apollo-bob"] = "page-bob"
PAGE_STATE["page-alice"] = {"properties": {"Email Open Count": {"number": 3}}}
PAGE_STATE["page-bob"]   = {"properties": {"Email Open Count": {"number": 0}}}
PAGE_STATE["page-carol"] = {"properties": {}}  # direct page_id; no count yet
PAGE_STATE["page-dana"] = {"properties": {"Emails Replied Count": {"number": 1}}}
ws.contact_lookup["aid:apollo-dana"] = "page-dana"

# Flask test client
ws.app.config["TESTING"] = True
client = ws.app.test_client()

# ═══════════════════════════════════════════════════════════════════════════
# Test harness
# ═══════════════════════════════════════════════════════════════════════════

PASS = 0
FAIL = 0

def check(cond, label):
    global PASS, FAIL
    if cond:
        print(f"  PASS — {label}")
        PASS += 1
    else:
        print(f"  FAIL — {label}")
        FAIL += 1

def post(body, headers=None):
    return client.post(
        "/webhook/open",
        data=json.dumps(body),
        content_type="application/json",
        headers=headers or {},
    )

def post_main_webhook(body, headers=None):
    return client.post(
        "/webhook",
        data=json.dumps(body),
        content_type="application/json",
        headers=headers or {},
    )

# ═══════════════════════════════════════════════════════════════════════════
# Test cases
# ═══════════════════════════════════════════════════════════════════════════

print("\n=== /webhook/open smoke test ===\n")

# --- 1. Open event via email lookup ---
UPDATES.clear(); ESCALATION_APPENDS.clear()
resp = post({
    "event_type": "email_open",
    "payload": {"email": "alice@example.com"},
})
body = resp.get_json()
check(resp.status_code == 202, f"1a. email_open returns 202 (got {resp.status_code})")
check(body and body.get("action") == "open", "1b. action=open in response")
check(body and body.get("contact_page_id") == "page-alice", "1c. resolved page_id=page-alice")
check(len(UPDATES) == 1, "1d. exactly 1 Notion update issued")
if UPDATES:
    pid, props = UPDATES[0]
    check(pid == "page-alice", "1e. updated page-alice")
    check("Last Opened At" in props, "1f. Last Opened At set")
    check(props.get("Email Open Count", {}).get("number") == 4, "1g. open count 3→4 increment")
check(len(ESCALATION_APPENDS) == 1, "1h. escalation mirror appended")
check(ESCALATION_APPENDS and ESCALATION_APPENDS[0][0] == "email_open",
      "1i. escalation event_type=email_open")

# --- 2. Open event via apollo contact_id lookup ---
UPDATES.clear(); ESCALATION_APPENDS.clear()
resp = post({
    "event_type": "email_open",
    "payload": {"contact_id": "apollo-bob"},
})
check(resp.status_code == 202, "2a. apollo_id lookup returns 202")
check(UPDATES and UPDATES[0][0] == "page-bob", "2b. resolved to page-bob")
check(UPDATES and UPDATES[0][1].get("Email Open Count", {}).get("number") == 1,
      "2c. open count 0→1")

# --- 3. Open event via direct contact_page_id ---
UPDATES.clear(); ESCALATION_APPENDS.clear()
resp = post({
    "event_type": "email_open",
    "payload": {"contact_page_id": "page-carol"},
})
check(resp.status_code == 202, "3a. page_id lookup returns 202")
check(UPDATES and UPDATES[0][0] == "page-carol", "3b. resolved to page-carol")
check(UPDATES and UPDATES[0][1].get("Email Open Count", {}).get("number") == 1,
      "3c. missing count treated as 0, bumped to 1")

# --- 4. Click event ---
UPDATES.clear(); ESCALATION_APPENDS.clear()
resp = post({
    "event_type": "email_click",
    "payload": {
        "email": "alice@example.com",
        "url": "https://muhide.com/demo",
        "clicked_at": "2026-04-20T12:30:00Z",
    },
})
body = resp.get_json()
check(resp.status_code == 202, "4a. click returns 202")
check(body and body.get("action") == "click", "4b. action=click")
if UPDATES:
    props = UPDATES[0][1]
    check(props.get("Click Signal", {}).get("checkbox") is True, "4c. Click Signal=True")
    check(props.get("Last Clicked At", {}).get("date", {}).get("start") == "2026-04-20T12:30:00Z",
          "4d. Last Clicked At pass-through")
    check(props.get("Last Opened At", {}).get("date", {}).get("start") == "2026-04-20T12:30:00Z",
          "4e. Last Opened At falls back to clicked_at")
    click_target_txt = props.get("Click Target", {}).get("rich_text", [{}])[0].get("text", {}).get("content", "")
    check(click_target_txt == "https://muhide.com/demo", "4f. Click Target preserved")
    check(props.get("Email Open Count", {}).get("number") == 5, "4g. click also bumps count (alice 4→5)")

# --- 5. Missing event_type ---
UPDATES.clear(); ESCALATION_APPENDS.clear()
resp = post({"payload": {"email": "alice@example.com"}})
check(resp.status_code == 400, "5a. missing event_type → 400")
check(len(UPDATES) == 0, "5b. no Notion write on 400")

# --- 6. Unsupported event_type ---
resp = post({"event_type": "email_bounce", "payload": {"email": "alice@example.com"}})
check(resp.status_code == 400, "6a. unsupported event_type → 400")
body = resp.get_json()
check(body and "accepted" in body, "6b. 400 lists accepted event types")

# --- 7. No contact match ---
UPDATES.clear(); ESCALATION_APPENDS.clear()
resp = post({
    "event_type": "email_open",
    "payload": {"email": "nobody@nowhere.zz"},
})
check(resp.status_code == 404, "7a. unknown email → 404")
check(len(UPDATES) == 0, "7b. no Notion write on 404")

# --- 8. Malformed payload (not an object) ---
resp = post({"event_type": "email_open", "payload": "not-an-object"})
check(resp.status_code == 400, "8. payload-not-object → 400")

# --- 9. Signature mismatch (when secret is set) ---
ws.APOLLO_WEBHOOK_SECRET = "test-secret"
UPDATES.clear()
bad_body = json.dumps({"event_type": "email_open", "payload": {"email": "alice@example.com"}})
resp = client.post(
    "/webhook/open",
    data=bad_body,
    content_type="application/json",
    headers={"X-Webhook-Signature": "bogus"},
)
check(resp.status_code == 401, "9a. invalid signature → 401")
check(len(UPDATES) == 0, "9b. no Notion write on 401")

# 9c. Correct signature passes
good_sig = hmac.new(b"test-secret", bad_body.encode(), hashlib.sha256).hexdigest()
resp = client.post(
    "/webhook/open",
    data=bad_body,
    content_type="application/json",
    headers={"X-Webhook-Signature": good_sig},
)
check(resp.status_code == 202, f"9c. valid signature → 202 (got {resp.status_code})")
ws.APOLLO_WEBHOOK_SECRET = ""  # reset

# --- 10. opened_at pass-through ---
UPDATES.clear(); ESCALATION_APPENDS.clear()
resp = post({
    "event_type": "email_open",
    "payload": {
        "email": "alice@example.com",
        "opened_at": "2026-04-20T09:00:00Z",
    },
})
check(resp.status_code == 202, "10a. opened_at accepted")
if UPDATES:
    ts = UPDATES[0][1].get("Last Opened At", {}).get("date", {}).get("start")
    check(ts == "2026-04-20T09:00:00Z", "10b. Last Opened At pass-through")

# --- 11. Read-modify-write on multiple opens ---
UPDATES.clear(); ESCALATION_APPENDS.clear()
# First open on alice: 5 → 6 (alice was bumped to 5 above; plus one more in step 10 → 6; plus one more → 7)
# But PAGE_STATE is being merged, so reset cleanly:
PAGE_STATE["page-alice"] = {"properties": {"Email Open Count": {"number": 10}}}
post({"event_type": "email_open", "payload": {"email": "alice@example.com"}})
post({"event_type": "email_open", "payload": {"email": "alice@example.com"}})
post({"event_type": "email_open", "payload": {"email": "alice@example.com"}})
final = PAGE_STATE["page-alice"]["properties"].get("Email Open Count", {}).get("number")
check(final == 13, f"11. three sequential opens: 10 → 13 (got {final})")

# --- 12. Apollo-native email.opened routed through main /webhook ---
UPDATES.clear(); ESCALATION_APPENDS.clear()
resp = post_main_webhook({
    "type": "email.opened",
    "data": {"contact": {"id": "apollo-bob", "email": "bob@example.com"}},
})
body = resp.get_json()
check(resp.status_code == 202, f"12a. /webhook email.opened returns 202 (got {resp.status_code})")
check(body and body.get("action") == "open", "12b. main webhook routed action=open")
check(UPDATES and UPDATES[0][0] == "page-bob", "12c. nested Apollo contact.id resolved")

# --- 13. Apollo-native email.replied writes reply fields ---
UPDATES.clear(); ESCALATION_APPENDS.clear()
resp = post_main_webhook({
    "type": "email.replied",
    "data": {"contact": {"id": "apollo-dana", "email": "dana@example.com"}},
})
body = resp.get_json()
check(resp.status_code == 202, f"13a. /webhook email.replied returns 202 (got {resp.status_code})")
check(body and body.get("action") == "reply", "13b. action=reply in response")
if UPDATES:
    props = UPDATES[0][1]
    check(props.get("Replied", {}).get("checkbox") is True, "13c. Replied=True")
    check(props.get("Contact Responded", {}).get("checkbox") is True, "13d. Contact Responded=True")
    check(props.get("Outreach Status", {}).get("select", {}).get("name") == "Replied",
          "13e. Outreach Status=Replied")
    check(props.get("Emails Replied Count", {}).get("number") == 2,
          "13f. replied count 1→2")
check(ESCALATION_APPENDS and ESCALATION_APPENDS[0][0] == "email_reply",
      "13g. reply mirrored to escalation inbox")

# ═══════════════════════════════════════════════════════════════════════════
# Summary
# ═══════════════════════════════════════════════════════════════════════════

print(f"\n=== /webhook/open: {PASS} passed, {FAIL} failed ===")
sys.exit(0 if FAIL == 0 else 1)
