# 09 — التصميم البرمجي التفصيلي (Code Blueprint)

**الإصدار:** 1.0
**التاريخ:** 2026-04-19
**الحالة:** مرجع تنفيذي — Pseudocode فقط، لا تُنفَّذ مباشرة

---

## 1. نظرة عامة

هذا الفصل يحتوي على **Pseudocode كامل** للسكربتات الجديدة والمرقّاة في V12. يُقرأ جنباً إلى جنب مع:
- [05_EXECUTION_RULES.md](05_EXECUTION_RULES.md) — القواعد
- [07_MODULE_REGISTRY.md](07_MODULE_REGISTRY.md) — البنية
- [08_V12_MASTER_PLAN.md](08_V12_MASTER_PLAN.md) — الجدول الزمني

**مبدأ حاكم:** كل سكربت جديد يحتوي على:
1. Docstring يشرح الهدف + Input + Output
2. Self-tests في بداية الملف
3. CLI with `--dry-run` as default
4. Logging إلى module-relative log file
5. Stats JSON output

---

## 2. الطبقة 1 — Input Layer

### 2.1 `scripts/layer1_input/open_intent_scorer.py`

```python
"""
Open Intent Scorer — v1.0

Computes Open Intent Score and Tier for every contact based on:
- open_count_7d (weight 40%)
- unique_openers_count (weight 20%)
- recency of last open (weight 30%)
- click_count (weight 10%)

Writes to Notion Contacts DB:
- Open Intent Score (0-100)
- Open Intent Tier (L0/L1/L2/L3/L4)

Runs every hour via cron. Reads webhook inbox for real-time updates.
"""

import os
from datetime import datetime, timedelta, timezone
from typing import Dict, List

# Imports from module relative paths
from core.constants import (
    FIELD_OPEN_COUNT_7D, FIELD_UNIQUE_OPENERS_7D, FIELD_LAST_OPEN_AT_7D,
    FIELD_CLICK_COUNT_7D, FIELD_OPEN_INTENT_SCORE, FIELD_OPEN_INTENT_TIER,
    OPEN_INTENT_L1, OPEN_INTENT_L2, OPEN_INTENT_L3, OPEN_INTENT_L4,
)
from core.notion_helpers import notion_request, preload_contacts_with_fields


# ============================================================
# Scoring Configuration
# ============================================================
WEIGHTS = {
    "open_count":     0.40,
    "unique_openers": 0.20,
    "recency":        0.30,
    "click":          0.10,
}

RECENCY_BUCKETS = {
    # (min_hours, max_hours): score_multiplier
    (0, 1):    100,   # <1 hour — super fresh
    (1, 4):    90,    # 1-4 hours
    (4, 24):   70,    # 4-24 hours
    (24, 72):  40,    # 1-3 days
    (72, 168): 15,    # 3-7 days
    (168, float('inf')): 0,  # >7 days
}

TIER_THRESHOLDS = {
    "L0": (0, 9),     # No intent
    "L1": (10, 29),   # Single open
    "L2": (30, 49),   # Multiple opens, no recency
    "L3": (50, 79),   # Fresh multi-open or single open within 2h
    "L4": (80, 100),  # Fresh + multi + click
}


# ============================================================
# Core Scoring Function
# ============================================================
def compute_open_intent_score(contact: dict) -> tuple[float, str]:
    """
    Args:
        contact: Notion contact page with fields populated.

    Returns:
        (score, tier) — score 0-100, tier L0-L4
    """
    open_count = contact.get(FIELD_OPEN_COUNT_7D, 0) or 0
    unique_openers = contact.get(FIELD_UNIQUE_OPENERS_7D, 0) or 0
    last_open_at = contact.get(FIELD_LAST_OPEN_AT_7D)
    click_count = contact.get(FIELD_CLICK_COUNT_7D, 0) or 0

    # Base scores
    open_count_score = min(100, open_count * 20)  # 5+ opens = 100
    unique_openers_score = min(100, unique_openers * 30)  # 3+ unique = 90
    recency_score = compute_recency_score(last_open_at)
    click_score = min(100, click_count * 50)  # 2+ clicks = 100

    # Weighted total
    total = (
        open_count_score * WEIGHTS["open_count"] +
        unique_openers_score * WEIGHTS["unique_openers"] +
        recency_score * WEIGHTS["recency"] +
        click_score * WEIGHTS["click"]
    )

    # Tier
    tier = classify_tier(total)

    return round(total, 1), tier


def compute_recency_score(last_open_at: str | None) -> float:
    """Maps hours since last open → 0-100 score."""
    if last_open_at is None:
        return 0

    last = datetime.fromisoformat(last_open_at.replace("Z", "+00:00"))
    now = datetime.now(timezone.utc)
    hours_ago = (now - last).total_seconds() / 3600

    for (min_h, max_h), score in RECENCY_BUCKETS.items():
        if min_h <= hours_ago < max_h:
            return score

    return 0


def classify_tier(score: float) -> str:
    """Maps score 0-100 → L0/L1/L2/L3/L4."""
    for tier, (low, high) in TIER_THRESHOLDS.items():
        if low <= score <= high:
            return tier
    return "L0"


# ============================================================
# Main Runner
# ============================================================
def run(dry_run: bool = True, limit: int | None = None):
    """
    1. Preload all contacts with relevant fields
    2. Compute score + tier for each
    3. Write back to Notion (unless dry_run)
    4. Emit stats JSON
    """
    contacts = preload_contacts_with_fields([
        FIELD_OPEN_COUNT_7D, FIELD_UNIQUE_OPENERS_7D,
        FIELD_LAST_OPEN_AT_7D, FIELD_CLICK_COUNT_7D,
    ], limit=limit)

    stats = {
        "total_contacts": len(contacts),
        "tier_distribution": {"L0": 0, "L1": 0, "L2": 0, "L3": 0, "L4": 0},
        "updated": 0,
        "skipped_no_change": 0,
    }

    for contact in contacts:
        score, tier = compute_open_intent_score(contact)
        stats["tier_distribution"][tier] += 1

        current_score = contact.get(FIELD_OPEN_INTENT_SCORE)
        current_tier = contact.get(FIELD_OPEN_INTENT_TIER)

        if current_score == score and current_tier == tier:
            stats["skipped_no_change"] += 1
            continue

        if not dry_run:
            notion_request("PATCH", f"/pages/{contact['id']}", {
                "properties": {
                    FIELD_OPEN_INTENT_SCORE: {"number": score},
                    FIELD_OPEN_INTENT_TIER: {"select": {"name": tier}},
                }
            })

        stats["updated"] += 1

    save_stats("last_open_intent_stats.json", stats)
    log_summary(stats)
    return stats


# ============================================================
# Self-tests
# ============================================================
def _self_test():
    """Run 10 unit tests for scoring logic."""
    assert compute_open_intent_score({"open_count_7d": 0}) == (0.0, "L0")

    assert classify_tier(0) == "L0"
    assert classify_tier(15) == "L1"
    assert classify_tier(40) == "L2"
    assert classify_tier(60) == "L3"
    assert classify_tier(90) == "L4"

    # Test recency
    assert compute_recency_score(None) == 0
    # ... additional tests

    print("[SelfTest] All 10 tests passed ✓")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", default=True)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()

    if args.self_test:
        _self_test()
    else:
        dry_run = not args.execute
        run(dry_run=dry_run, limit=args.limit)
```

---

### 2.2 `scripts/layer1_input/click_detector.py`

```python
"""
Click Detector — v1.0

Wraps outbound links with UTM + contact_id tracking.
Listens to /webhook/click endpoint.
Writes click events to Composition Ledger and triggers signal_scorer.

Critical: DOES NOT directly modify Notion — only logs events.
Consumer: analytics_tracker.py reads click log + aggregates into Notion.
"""

import hmac
import hashlib
import json
from urllib.parse import urlencode


def wrap_link(url: str, contact_id: str, variant_id: str, campaign_id: str) -> str:
    """
    Wraps an outbound link with tracking params.

    Input:  https://muhide.com/product
    Output: https://t.muhide.com/c?url=ENCODED&cid=X&vid=Y&cmp=Z&sig=HMAC
    """
    payload = {
        "url": url,
        "cid": contact_id,
        "vid": variant_id,
        "cmp": campaign_id,
    }
    sig = hmac.new(
        os.getenv("CLICK_SIGNING_KEY").encode(),
        json.dumps(payload, sort_keys=True).encode(),
        hashlib.sha256
    ).hexdigest()
    payload["sig"] = sig
    return f"https://t.muhide.com/c?{urlencode(payload)}"


def on_click_webhook(event: dict):
    """
    Called by webhook_server.py when /webhook/click hits.

    Event schema: {contact_id, variant_id, url, clicked_at}
    """
    # 1. Verify HMAC signature
    if not verify_signature(event):
        log("[ClickDetector] Invalid signature, dropping event")
        return

    # 2. Append to Composition Ledger (click event)
    composition_ledger.append_click(
        contact_id=event["contact_id"],
        variant_id=event["variant_id"],
        url=event["url"],
        clicked_at=event["clicked_at"],
    )

    # 3. Trigger signal_scorer re-computation
    # (async, via queue or direct call)
    open_intent_scorer.bump_contact(event["contact_id"])

    # 4. Emit to escalation_engine for H3 detection
    escalation_engine.on_click_event(event)


def verify_signature(event: dict) -> bool:
    """HMAC-SHA256 verification."""
    # ... implementation
    ...
```

---

### 2.3 `scripts/layer1_input/webhook_router.py`

```python
"""
Webhook Router — v1.0

Routes incoming webhook events to the right consumer.
Single entry point from webhook_server → splits into:
- /webhook/open → open_intent_scorer + escalation (H1)
- /webhook/click → click_detector + escalation (H3)
- /webhook/reply → reply_intelligence + escalation (H2)
- /webhook/meeting → meeting_tracker + preparation_kit

Stateless — pure routing logic.
"""

from typing import Callable
from enum import Enum


class EventType(Enum):
    EMAIL_OPEN = "email_open"
    EMAIL_CLICK = "email_click"
    EMAIL_REPLY = "email_reply"
    MEETING_BOOKED = "meeting_booked"
    CALENDLY_EVENT = "calendly_event"
    APOLLO_SEQUENCE_COMPLETE = "apollo_sequence_complete"


ROUTES: dict[EventType, list[Callable]] = {
    EventType.EMAIL_OPEN: [
        "open_intent_scorer.on_open",
        "escalation_engine.on_open",
        "analytics_tracker.on_open",
    ],
    EventType.EMAIL_CLICK: [
        "click_detector.on_click",
        "escalation_engine.on_click",
    ],
    EventType.EMAIL_REPLY: [
        "reply_intelligence.on_reply",
        "escalation_engine.on_reply",
    ],
    EventType.MEETING_BOOKED: [
        "meeting_tracker.on_booking",
        "meeting_preparation_kit.on_booking",
        "ca.on_meeting_booked",  # Conversion Agent
    ],
    EventType.CALENDLY_EVENT: [
        "meeting_tracker.on_calendly",
        "meeting_preparation_kit.on_calendly",
    ],
}


def route(event_type: EventType, payload: dict):
    """
    Fan-out to all registered consumers.
    Any consumer failure logged but doesn't block others.
    """
    for consumer_path in ROUTES.get(event_type, []):
        try:
            module_name, func_name = consumer_path.rsplit(".", 1)
            module = import_module(module_name)
            func = getattr(module, func_name)
            func(payload)
        except Exception as e:
            log(f"[WebhookRouter] Consumer {consumer_path} failed: {e}")
```

---

## 3. الطبقة 2 — Decide Layer

### 3.1 `scripts/layer2_decide/decision_fusion.py`

```python
"""
Decision Fusion — v1.0

Combines 4 signal sources into a unified Decision Score:
- CPS (Company Priority Score) — 35%
- Lead Score — 25%
- Open Intent Tier — 25%
- Engagement (reply/meeting) — 15%

Output: `Decision Tier` (P0/P1/P2/P3) → consumed by auto_tasks v4.0
"""

from core.constants import (
    FIELD_CPS, FIELD_LEAD_SCORE, FIELD_OPEN_INTENT_SCORE,
    FIELD_REPLIED, FIELD_MEETING_BOOKED,
    FIELD_DECISION_SCORE, FIELD_DECISION_TIER,
)


WEIGHTS = {
    "cps":          0.35,
    "lead_score":   0.25,
    "open_intent":  0.25,
    "engagement":   0.15,
}


TIER_THRESHOLDS = {
    "P0": (90, 100),  # Immediate human intervention (rare)
    "P1": (70, 89),   # Critical — 24h SLA
    "P2": (50, 69),   # High — 48h SLA
    "P3": (0, 49),    # Nurture / no task
}


def compute_decision_score(contact: dict, company: dict) -> tuple[float, str]:
    """Fuses 4 signals → decision score 0-100."""

    cps = company.get(FIELD_CPS, 0) or 0
    lead_score = contact.get(FIELD_LEAD_SCORE, 0) or 0
    open_intent = contact.get(FIELD_OPEN_INTENT_SCORE, 0) or 0
    engagement_score = _engagement_score(contact)

    total = (
        cps * WEIGHTS["cps"] +
        lead_score * WEIGHTS["lead_score"] +
        open_intent * WEIGHTS["open_intent"] +
        engagement_score * WEIGHTS["engagement"]
    )

    tier = _classify_tier(total)
    return round(total, 1), tier


def _engagement_score(contact: dict) -> float:
    """
    Engagement signals → 0-100:
    - Meeting Booked = 100
    - Replied = 80
    - Email Opened = 40
    - Email Sent = 20
    - None = 0
    """
    if contact.get(FIELD_MEETING_BOOKED):
        return 100
    if contact.get(FIELD_REPLIED):
        return 80
    if contact.get("Email Opened"):
        return 40
    if contact.get("Email Sent"):
        return 20
    return 0


def _classify_tier(score: float) -> str:
    for tier, (low, high) in TIER_THRESHOLDS.items():
        if low <= score <= high:
            return tier
    return "P3"


def run(dry_run: bool = True, limit: int | None = None):
    """Update Decision Score + Tier for all Action-Ready contacts."""
    contacts = preload_action_ready_contacts(limit=limit)
    companies = preload_companies()

    stats = {"updated": 0, "tier_dist": {"P0": 0, "P1": 0, "P2": 0, "P3": 0}}

    for contact in contacts:
        company = companies.get(contact["company_id"])
        if not company:
            continue

        score, tier = compute_decision_score(contact, company)
        stats["tier_dist"][tier] += 1

        if not dry_run:
            notion_request("PATCH", f"/pages/{contact['id']}", {
                "properties": {
                    FIELD_DECISION_SCORE: {"number": score},
                    FIELD_DECISION_TIER: {"select": {"name": tier}},
                }
            })

        stats["updated"] += 1

    save_stats("last_decision_fusion_stats.json", stats)
    return stats
```

---

### 3.2 `scripts/layer2_decide/script_variant_selector.py`

انظر [06_MESSAGING_SYSTEM.md §4](06_MESSAGING_SYSTEM.md) للتفاصيل الكاملة. الـpseudocode هناك.

---

## 4. الطبقة 3 — Execute Layer

### 4.1 `scripts/automation/auto_tasks.py v4.0` (ترقية)

انظر [05_EXECUTION_RULES.md §3](05_EXECUTION_RULES.md) للتفاصيل الكاملة.

**نقاط التعديل الحرجة على النسخة الحالية v3.0:**

```python
# --- OLD v3.0 (CPS-Driven) ---
def select_rule(company, contact):
    priority_tier = company.get("Priority Tier")  # P1/P2/P3
    ai_action_type = company.get("AI Action Type")
    return CPS_RULES.get((priority_tier, ai_action_type))


# --- NEW v4.0 (Signal Fusion) ---
def select_rule(company, contact):
    # 1. Priority: Open Intent L3/L4 + fresh = Urgent Call
    open_tier = contact.get("Open Intent Tier")
    if open_tier in ("L3", "L4") and is_fresh(contact, max_hours=4):
        return RULES["URGENT_CALL_FRESH"]

    # 2. Open Intent L2 = Priority Follow-up
    if open_tier == "L2":
        return RULES["PRIORITY_FOLLOWUP"]

    # 3. Click event = Strategic Email
    if contact.get("Click Count 7D", 0) > 0:
        return RULES["STRATEGIC_EMAIL"]

    # 4. Legacy: Decision Tier (from decision_fusion)
    decision_tier = contact.get("Decision Tier")
    if decision_tier == "P0":
        return RULES["EXECUTIVE_HANDOFF"]
    elif decision_tier == "P1":
        return RULES["URGENT_CALL"]
    elif decision_tier == "P2":
        return RULES["FOLLOWUP"]

    # 5. No task
    return None
```

---

### 4.2 `scripts/layer3_execute/owner_availability.py`

```python
"""
Owner Availability — v1.0

Checks calendar + working hours + current workload to decide
if an owner can take a hot task NOW, or needs to queue it.
"""

from datetime import datetime, time, timezone, timedelta


WORKING_HOURS = {
    "Ibrahim":  (time(9, 0), time(17, 0)),   # 9am-5pm KSA
    "Ragheed":  (time(9, 0), time(17, 0)),
    "Soha":     (time(9, 0), time(17, 0)),
}

DAILY_CAPS = {
    "Urgent Call": 10,      # Max 10 urgent calls per owner per day
    "Strategic Email": 20,
    "Follow-up": 30,
    "Meeting": 6,
}


def is_available(owner: str, task_type: str) -> tuple[bool, str]:
    """
    Returns:
        (available, reason)
    """
    # 1. Check working hours (KSA time)
    now_ksa = datetime.now(timezone(timedelta(hours=3))).time()
    start, end = WORKING_HOURS[owner]
    if not (start <= now_ksa <= end):
        return False, f"outside_working_hours ({start}-{end})"

    # 2. Check daily cap
    count_today = count_tasks_completed_today(owner, task_type)
    cap = DAILY_CAPS.get(task_type, 100)
    if count_today >= cap:
        return False, f"daily_cap_reached ({count_today}/{cap})"

    # 3. Check calendar (if available)
    if is_in_meeting(owner):
        return False, "in_meeting"

    # 4. Check current open urgent tasks
    open_urgent = count_open_urgent_tasks(owner)
    if open_urgent >= 5:
        return False, f"too_many_open_urgent ({open_urgent})"

    return True, "available"


def best_owner_for_task(task_type: str, primary: str) -> str:
    """
    If primary is available → use primary.
    Else → round-robin to next available owner.
    """
    if is_available(primary, task_type)[0]:
        return primary

    for alt in ["Ibrahim", "Ragheed", "Soha"]:
        if alt != primary and is_available(alt, task_type)[0]:
            log(f"[OwnerAvail] Primary {primary} unavailable, using {alt}")
            return alt

    # All unavailable → queue for morning
    return primary  # assign to primary but will be deferred by queue logic
```

---

## 5. Agents Implementation Blueprint

كل agent يتبع نفس الهيكل. هنا مثال كامل لـOTA (Open-to-Action Agent):

### 5.1 `scripts/agents/ota/ota_agent.py`

```python
"""
Open-to-Action Agent (OTA) — v1.0

Purpose: Watches Open Intent signals and fires actions within minutes.

Inputs:
- Webhook events: email_open, email_click
- Notion contacts with Open Intent Tier ≥ L2

Outputs:
- Notion tasks (via auto_tasks)
- Notion sequence enrollments (via auto_sequence)
- Alerts to Slack/Notion for L4 signals

Boundaries:
- DOES NOT send messages directly (delegates to MA)
- DOES NOT modify Lead Score (delegates to scoring)
- DOES NOT bypass Operator Control Layer
"""

import os
from datetime import datetime, timezone

from agents.base_agent import BaseAgent
from automation.auto_tasks import create_task_for_contact
from automation.auto_sequence import enroll_in_sequence
from layer3_execute.owner_availability import best_owner_for_task


class OTAAgent(BaseAgent):
    name = "OTA"
    version = "1.0"
    budget_per_day = {"tasks_created": 50, "alerts": 10}

    def on_open_event(self, event: dict):
        """
        Triggered by /webhook/open.

        Logic:
        1. Get contact + compute new Open Intent Tier
        2. If L3/L4 → create Urgent Call task
        3. If L4 → also emit alert to Slack
        4. If L2 → create Priority Follow-up
        5. Otherwise → just log
        """
        contact_id = event["contact_id"]
        contact = notion_request("GET", f"/pages/{contact_id}")

        tier = contact["properties"]["Open Intent Tier"]["select"]["name"]

        if self._exceeds_budget("tasks_created"):
            log(f"[OTA] Daily budget reached, skipping")
            return

        if tier == "L4":
            self._emit_urgent_call(contact, alert=True)
        elif tier == "L3":
            self._emit_urgent_call(contact, alert=False)
        elif tier == "L2":
            self._emit_priority_followup(contact)

        self._increment_budget("tasks_created")

    def _emit_urgent_call(self, contact: dict, alert: bool):
        owner = best_owner_for_task("Urgent Call", contact["owner"])
        task = create_task_for_contact(
            contact=contact,
            task_type="Urgent Call",
            priority="Critical",
            owner=owner,
            trigger_rule="OTA-L3-L4-Fresh",
            description=f"Contact reached {contact['Open Intent Tier']} — call now",
        )

        if alert:
            slack_alert(
                channel="#sales-urgent",
                text=f"🚨 L4 Signal: {contact['name']} at {contact['company']}",
            )

    def _emit_priority_followup(self, contact: dict):
        owner = best_owner_for_task("Follow-up", contact["owner"])
        create_task_for_contact(
            contact=contact,
            task_type="Priority Follow-up",
            priority="High",
            owner=owner,
            trigger_rule="OTA-L2",
            description="Multi-open signal — priority follow-up needed",
        )
```

---

### 5.2 `scripts/agents/base_agent.py`

```python
"""
Base Agent — Abstract class for all 7 agents.

Provides:
- Daily budget tracking
- State persistence
- Logging
- Operator override check
"""

import json
import os
from abc import ABC
from datetime import datetime, timezone


class BaseAgent(ABC):
    name: str = "BaseAgent"
    version: str = "0.0"
    budget_per_day: dict = {}

    def __init__(self):
        self.state_file = f"data/agents/{self.name.lower()}_state.json"
        self.state = self._load_state()

    def _load_state(self) -> dict:
        if os.path.exists(self.state_file):
            with open(self.state_file) as f:
                return json.load(f)
        return {"budget_consumed": {}, "last_reset": self._today()}

    def _save_state(self):
        os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
        with open(self.state_file, "w") as f:
            json.dump(self.state, f, indent=2)

    def _today(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def _reset_if_new_day(self):
        if self.state["last_reset"] != self._today():
            self.state = {"budget_consumed": {}, "last_reset": self._today()}
            self._save_state()

    def _exceeds_budget(self, key: str) -> bool:
        self._reset_if_new_day()
        consumed = self.state["budget_consumed"].get(key, 0)
        cap = self.budget_per_day.get(key, float('inf'))
        return consumed >= cap

    def _increment_budget(self, key: str, amount: int = 1):
        self._reset_if_new_day()
        self.state["budget_consumed"][key] = (
            self.state["budget_consumed"].get(key, 0) + amount
        )
        self._save_state()

    def _check_operator_override(self) -> bool:
        """Check if operator has disabled this agent."""
        from learning.operator_controls import get_agent_override
        override = get_agent_override(self.name)
        if override and override["state"] == "disabled":
            log(f"[{self.name}] Disabled by operator — skipping")
            return False
        return True
```

---

## 6. Upgrades لسكربتات قائمة

### 6.1 `core/daily_sync.py` → v9.0

**النقطة المضافة:** استهلاك webhook inbox لتحديث `Open Count 7D` و`Last Open At 7D` قبل الـincremental fetch.

```python
# في run_incremental() — قبل fetch_contacts_since:
def run_incremental(hours: int = 26):
    """
    v9.0 — now consumes webhook inbox first for real-time signal freshness.
    """
    # NEW: Drain webhook inbox
    webhook_events = drain_webhook_inbox(max_age_minutes=hours * 60)
    for event in webhook_events:
        update_contact_from_webhook(event)

    # Existing logic
    contacts = fetch_contacts_since(hours=hours)
    # ...


def drain_webhook_inbox(max_age_minutes: int) -> list[dict]:
    """
    Reads webhook_inbox.jsonl, returns events within window, archives processed.
    """
    # ... implementation
```

---

### 6.2 `enrichment/analytics_tracker.py` → v2.0

**النقاط المضافة:**
1. يكتب `Open Count 7D` و `Unique Openers 7D` بدل boolean فقط
2. يكتب `First Open At 7D` و `Last Open At 7D`
3. يحسب `Click Count 7D` من click log

```python
def sync_engagement_v2(contact: dict, apollo_data: dict):
    """v2.0 — writes granular open/click counts."""

    seven_days_ago = now() - timedelta(days=7)

    # Count opens in last 7 days
    opens_7d = [
        o for o in apollo_data["email_opens"]
        if parse_date(o["opened_at"]) >= seven_days_ago
    ]
    unique_openers = {o["opener_email"] for o in opens_7d if "opener_email" in o}

    clicks_7d = [
        c for c in composition_ledger.get_clicks(contact["id"])
        if parse_date(c["clicked_at"]) >= seven_days_ago
    ]

    updates = {
        "Open Count 7D": len(opens_7d),
        "Unique Openers 7D": len(unique_openers),
        "Click Count 7D": len(clicks_7d),
    }

    if opens_7d:
        updates["First Open At 7D"] = min(o["opened_at"] for o in opens_7d)
        updates["Last Open At 7D"] = max(o["opened_at"] for o in opens_7d)

    notion_request("PATCH", f"/pages/{contact['id']}", {"properties": updates})
```

---

### 6.3 `automation/outcome_tracker.py` → v2.1

**النقطة المضافة:** hook يُعيد حساب Open Intent Score بعد كل outcome.

```python
def handle_outcome(task: dict, outcome: str):
    """v2.1 — consumes outcome + triggers signal refresh."""

    # Existing v2.0 logic (sets Contact Responded, Sales Outcome, DNC chain)
    apply_outcome_to_contact(task, outcome)

    # NEW: Trigger Open Intent re-score
    # (because outcome affects recency/engagement inputs)
    contact_id = task["contact_id"]
    open_intent_scorer.bump_contact(contact_id)

    # NEW: Trigger Decision Fusion re-score
    decision_fusion.bump_contact(contact_id)
```

---

## 7. ملفات البيانات الجديدة

### 7.1 Webhook Inbox

**المسار:** `data/webhooks/inbox.jsonl`

**الشكل (أسطر منفصلة):**
```json
{"event_type": "email_open", "contact_id": "notion_page_id", "opened_at": "2026-04-19T10:30:00Z", "source": "apollo"}
{"event_type": "email_click", "contact_id": "notion_page_id", "url": "https://...", "clicked_at": "2026-04-19T10:31:00Z"}
{"event_type": "email_reply", "contact_id": "notion_page_id", "replied_at": "2026-04-19T10:35:00Z", "intent": "positive"}
```

**دورة الحياة:**
1. `webhook_server.py` يكتب append-only
2. `daily_sync.py` (incremental) يقرأ ويحرك للـprocessed log
3. Processed events ينتقلون لـ`data/webhooks/processed_YYYY-MM-DD.jsonl`

---

### 7.2 Composition Ledger

**المسار:** `data/learning/composition_ledger.jsonl`

**موجود بالفعل** — يُوسَّع ليشمل click events:

```json
{"event_type": "message_sent", "variant_id": "SV-COLD-CFO-EMAIL-01", "contact_id": "...", "sent_at": "..."}
{"event_type": "click", "variant_id": "SV-COLD-CFO-EMAIL-01", "contact_id": "...", "url": "...", "clicked_at": "..."}
```

---

### 7.3 Agent State Files

**المسار:** `data/agents/{agent_name}_state.json`

**الشكل:**
```json
{
  "last_reset": "2026-04-19",
  "budget_consumed": {
    "tasks_created": 12,
    "alerts": 2
  },
  "last_action_at": "2026-04-19T14:23:00Z"
}
```

---

## 8. Environment Variables الجديدة

```bash
# Webhooks
CLICK_SIGNING_KEY=<random_32_char_hex>
WEBHOOK_SIGNING_SECRET=<apollo_webhook_secret>
CLOUDFLARE_TUNNEL_TOKEN=<from_cloudflare_dashboard>

# Agents
AGENT_OTA_ENABLED=true
AGENT_REVEXEC_ENABLED=true
AGENT_CCA_ENABLED=true
AGENT_MA_ENABLED=true
AGENT_CA_ENABLED=true
AGENT_EA_ENABLED=true
AGENT_RMA_ENABLED=true

# Slack Alerts (optional)
SLACK_WEBHOOK_URL_URGENT=<slack_webhook>
SLACK_WEBHOOK_URL_GENERAL=<slack_webhook>
```

---

## 9. Notion Schema Changes

### 9.1 Contacts DB — 9 حقول جديدة

| الحقل | النوع | الوصف |
|-------|------|-------|
| `Open Count 7D` | Number | عدد الفتحات آخر 7 أيام |
| `First Open At 7D` | Date | وقت أول فتح |
| `Last Open At 7D` | Date | وقت آخر فتح |
| `Unique Openers 7D` | Number | عدد الفاتحين المميّزين |
| `Click Count 7D` | Number | عدد الضغطات |
| `Open Intent Score` | Number | 0-100 |
| `Open Intent Tier` | Select | L0/L1/L2/L3/L4 |
| `Decision Score` | Number | 0-100 (fusion) |
| `Decision Tier` | Select | P0/P1/P2/P3 |

### 9.2 Tasks DB — 4 حقول جديدة

| الحقل | النوع | الوصف |
|-------|------|-------|
| `Trigger Signal` | Select | open_l3, open_l4, click, reply, meeting_booked, multi_open |
| `Signal Age (hours)` | Number | كم مضى على الـsignal |
| `Agent` | Select | OTA, RevExec, CCA, MA, CA, EA, RMA, Manual |
| `Agent Confidence` | Number | 0-100 (كم الوكيل واثق) |

### 9.3 Companies DB — 1 حقل جديد

| الحقل | النوع | الوصف |
|-------|------|-------|
| `Account Open Heat` | Number | مجموع open_count_7d لكل contacts الشركة |

---

## 10. CI/CD — GitHub Actions Updates

### 10.1 workflow جديد: `webhook-drain.yml`

```yaml
name: Webhook Drain
on:
  schedule:
    - cron: "*/5 * * * *"  # Every 5 minutes
  workflow_dispatch:

jobs:
  drain:
    runs-on: ubuntu-latest
    timeout-minutes: 4
    steps:
      - uses: actions/checkout@v3
      - name: Setup Python
        uses: actions/setup-python@v4
        with:
          python-version: "3.11"
      - name: Install deps
        run: pip install -r scripts/requirements.txt
      - name: Drain webhook inbox
        working-directory: scripts
        run: python layer1_input/webhook_router.py --drain --max-age-minutes 30
        env:
          NOTION_API_KEY: ${{ secrets.NOTION_API_KEY }}
          # ... other secrets
      - name: Run OTA Agent
        working-directory: scripts
        run: python agents/ota/ota_agent.py --execute --limit 50
```

### 10.2 daily_sync.yml — تحديثات

**Job 1 — إضافة:**
- Step بين 10 و 11: `python layer2_decide/decision_fusion.py --execute`
- Step قبل lead_score: `python layer1_input/open_intent_scorer.py --execute`

**Job 2 — إضافة:**
- Step في البداية: `python layer1_input/webhook_router.py --drain`

---

## 11. خلاصة قرارات هذا الفصل

| # | القرار | الأثر |
|---|--------|-------|
| C1 | كل سكربت جديد له self-tests | جودة مضمونة |
| C2 | كل سكربت له `--dry-run` افتراضي | أمان |
| C3 | Base class للـAgents مع budget tracking | حوكمة موحّدة |
| C4 | Webhook routing مركزي | صيانة أسهل |
| C5 | Decision Fusion signals من 4 مصادر | قرارات أدقّ |
| C6 | 9 حقول جديدة في Notion Contacts | تتبّع كامل |
| C7 | Workflow جديد `webhook-drain.yml` كل 5 دقائق | Real-time |
| C8 | Env Variables منفصلة لكل Agent | قابلية تعطيل فردية |

---

**التالي:** [README.md](README.md) — فهرس الوثائق الكاملة.
