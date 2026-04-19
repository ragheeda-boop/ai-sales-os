#!/usr/bin/env python3
"""
HOT Lead Detector (v1.0)

Pure scorer. Takes a contact signal bundle and returns a HOT classification
(H1 / H2 / H3 / None) plus the underlying HOT score (0-100) and a breakdown
of which components contributed.

No I/O. No Notion writes. No JSONL append. Caller is responsible for
persistence.

Input shape — all fields optional except one of (reply_intent, engagement):

    signals = {
        "contact_id":                 str,
        "reply_intent":               str | None,   # from apollo_intent_classifier
        "reply_confidence":           float (0..1),
        "reply_age_hours":            float,
        "engagement": {
            "replied":                       bool,
            "meeting_booked":                bool,
            "internal_forward_detected":     bool,
            "repeated_engagement_detected":  bool,
            "clicked_link":                  bool,
            "email_open_count":              int,
            "last_engagement_age_hours":     float,
        },
        "seniority":                  str,          # e.g. "c_suite", "vp", "director"
        "role":                       str,          # e.g. "cfo", "ceo"
        "industry":                   str,          # e.g. "banking", "fintech"
        "num_employees":              int,
    }

Output:

    {
        "contact_id":    ...,
        "hot_score":     72,
        "tier":          "H2",           # or "H1" / "H3" / None
        "components": {
            "reply_intent":  { "raw": 100, "weighted": 40.0, "detail": "meeting_request" },
            "engagement":    { "raw":  85, "weighted": 21.25, "detail": "replied + recent" },
            "seniority":     { "raw":  80, "weighted": 12.0, "detail": "vp" },
            "role_fit":      { "raw":  95, "weighted":  9.5, "detail": "ceo" },
            "firmographic":  { "raw":  80, "weighted":  8.0, "detail": "banking × 1000" },
        },
        "reasons":       [ "meeting_request reply", "vp seniority", "banking sector" ],
        "sla_minutes":   60,
        "expires_at":    "2026-04-19T14:00:00+00:00",   # if tier is set
    }

Public API:
    score_contact(signals: dict) -> dict
    classify_tier(score: float) -> str | None
    detect_batch(contact_signals: list[dict]) -> list[dict]
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from escalation_config import (
    COMPANY_SIZE_MULTIPLIER,
    ENGAGEMENT_RECENCY_HOURS_FULL,
    ENGAGEMENT_RECENCY_HOURS_MAX,
    ENGAGEMENT_RECENCY_HOURS_PARTIAL,
    ENGAGEMENT_SCORING,
    ESCALATION_EXPIRY_HOURS,
    HOT_SCORE_H1_MIN,
    HOT_SCORE_H2_MIN,
    HOT_SCORE_H3_MIN,
    HOT_SCORING_WEIGHTS,
    HOT_SLA_MINUTES,
    INDUSTRY_FIT_SCORE,
    REPLY_INTENT_SCORE,
    ROLE_ALIASES,
    ROLE_FIT_SCORE,
    SENIORITY_SCORE,
    TIER_H1,
    TIER_H2,
    TIER_H3,
)

# ─── Logging ─────────────────────────────────────────────────────────────────

_LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hot_lead_detector.log")
logger = logging.getLogger("hot_lead_detector")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    fh = logging.FileHandler(_LOG_FILE)
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
    logger.addHandler(fh)


# ─── Component scorers ───────────────────────────────────────────────────────


def _score_reply_intent(signals: Dict[str, Any]) -> Dict[str, Any]:
    intent = (signals.get("reply_intent") or "").lower().strip()
    if not intent:
        return {"raw": 0, "detail": "no reply"}
    base = REPLY_INTENT_SCORE.get(intent, 0)
    if base == 0:
        return {"raw": 0, "detail": f"intent={intent} non-escalating"}
    # Decay by age: <24h full, 24-72h 0.8x, >72h 0.5x
    age = float(signals.get("reply_age_hours") or 0.0)
    if age >= 72:
        mult = 0.50
    elif age >= 24:
        mult = 0.80
    else:
        mult = 1.00
    # Confidence from intent_classifier (0..1). Below 0.5 we down-weight.
    conf = float(signals.get("reply_confidence") or 1.0)
    conf = max(0.0, min(1.0, conf))
    raw = int(round(base * mult * (0.5 + 0.5 * conf)))
    return {"raw": raw, "detail": f"intent={intent} age={age:.0f}h conf={conf:.2f}"}


def _score_engagement(signals: Dict[str, Any]) -> Dict[str, Any]:
    eng = signals.get("engagement") or {}
    # Pick the strongest engagement bucket that fired.
    order = [
        ("meeting_booked",              "meeting_booked"),
        ("replied",                     "replied"),
        ("internal_forward_detected",   "internal_forward_detected"),
        ("repeated_engagement_detected", "repeated_engagement_detected"),
        ("clicked_link",                "clicked_link"),
    ]
    best_key = None
    best_raw = 0
    for flag, score_key in order:
        if eng.get(flag):
            best_key = flag
            best_raw = ENGAGEMENT_SCORING.get(score_key, 0)
            break
    if best_raw == 0:
        # Fall back to email_open_count buckets
        opens = int(eng.get("email_open_count") or 0)
        if opens >= 2:
            best_key = "opened_multiple"
            best_raw = ENGAGEMENT_SCORING["opened_multiple"]
        elif opens == 1:
            best_key = "opened_once"
            best_raw = ENGAGEMENT_SCORING["opened_once"]

    if best_raw == 0:
        return {"raw": 0, "detail": "no engagement"}

    # Recency decay.
    age = float(eng.get("last_engagement_age_hours") or 0.0)
    if age > ENGAGEMENT_RECENCY_HOURS_MAX:
        return {"raw": 0, "detail": f"{best_key} but stale (age={age:.0f}h)"}
    if age > ENGAGEMENT_RECENCY_HOURS_PARTIAL:
        mult = 0.50
    elif age > ENGAGEMENT_RECENCY_HOURS_FULL:
        mult = 0.75
    else:
        mult = 1.00

    raw = int(round(best_raw * mult))
    return {"raw": raw, "detail": f"{best_key} age={age:.0f}h mult={mult}"}


def _score_seniority(signals: Dict[str, Any]) -> Dict[str, Any]:
    s = (signals.get("seniority") or "").strip().lower().replace(" ", "_")
    raw = SENIORITY_SCORE.get(s, 30)  # default: generic "manager"-ish
    return {"raw": raw, "detail": s or "unknown"}


def _normalize_role(r: str) -> str:
    r = (r or "").strip().lower()
    if not r:
        return ""
    # Direct alias hit?
    if r in ROLE_ALIASES:
        return ROLE_ALIASES[r]
    # Substring aliasing — "vp of sales, emea" → "vp_sales"
    for phrase, canonical in ROLE_ALIASES.items():
        if phrase in r:
            return canonical
    return r


def _score_role_fit(signals: Dict[str, Any]) -> Dict[str, Any]:
    r_raw = (signals.get("role") or "").strip().lower()
    r = _normalize_role(r_raw)
    raw = ROLE_FIT_SCORE.get(r, 40)  # default = soft target
    label = r if r else "unknown"
    if r != r_raw and r_raw:
        label = f"{r_raw}→{r}"
    return {"raw": raw, "detail": label}


def _score_firmographic(signals: Dict[str, Any]) -> Dict[str, Any]:
    industry = (signals.get("industry") or "").strip().lower()
    # Normalize common separators
    industry_norm = industry.replace("-", "_")
    i_score = INDUSTRY_FIT_SCORE.get(industry_norm) or INDUSTRY_FIT_SCORE.get(industry, 30)

    size = int(signals.get("num_employees") or 0)
    size_mult = 0.40
    for bucket in COMPANY_SIZE_MULTIPLIER:
        if size >= bucket["min"]:
            size_mult = bucket["mult"]
            break

    raw = int(round(i_score * size_mult))
    raw = min(raw, 100)
    return {"raw": raw, "detail": f"{industry or '?'} × {size} (mult={size_mult})"}


# ─── Aggregator ──────────────────────────────────────────────────────────────


def score_contact(signals: Dict[str, Any]) -> Dict[str, Any]:
    """Compute HOT score + tier + components for a single contact."""
    components_raw = {
        "reply_intent":  _score_reply_intent(signals),
        "engagement":    _score_engagement(signals),
        "seniority":     _score_seniority(signals),
        "role_fit":      _score_role_fit(signals),
        "firmographic":  _score_firmographic(signals),
    }

    components = {}
    total = 0.0
    for name, data in components_raw.items():
        w = HOT_SCORING_WEIGHTS[name]
        weighted = round(data["raw"] * w, 2)
        total += weighted
        components[name] = {
            "raw":      data["raw"],
            "weighted": weighted,
            "detail":   data["detail"],
        }

    hot_score = round(total, 2)
    tier = classify_tier(hot_score)

    reasons: List[str] = []
    # Human-readable top-three contributors (sorted by weighted contribution)
    sorted_comps = sorted(components.items(), key=lambda kv: -kv[1]["weighted"])
    for name, c in sorted_comps[:3]:
        if c["weighted"] > 0:
            reasons.append(f"{name}: {c['detail']} ({c['weighted']:.1f}pts)")

    out: Dict[str, Any] = {
        "contact_id":   signals.get("contact_id"),
        "hot_score":    hot_score,
        "tier":         tier,
        "components":   components,
        "reasons":      reasons,
        "sla_minutes":  HOT_SLA_MINUTES.get(tier) if tier else None,
    }
    if tier:
        expiry_h = ESCALATION_EXPIRY_HOURS[tier]
        out["expires_at"] = (datetime.now(timezone.utc)
                              + timedelta(hours=expiry_h)).isoformat()
    return out


def classify_tier(score: float) -> Optional[str]:
    """Map a numeric HOT score to a tier label."""
    if score >= HOT_SCORE_H1_MIN:
        return TIER_H1
    if score >= HOT_SCORE_H2_MIN:
        return TIER_H2
    if score >= HOT_SCORE_H3_MIN:
        return TIER_H3
    return None


def detect_batch(contact_signals: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Score a batch and return only those that reach a tier (H1/H2/H3)."""
    hot: List[Dict[str, Any]] = []
    for s in contact_signals:
        r = score_contact(s)
        if r["tier"]:
            hot.append(r)
    hot.sort(key=lambda x: (-_tier_rank(x["tier"]), -x["hot_score"]))
    return hot


def _tier_rank(t: Optional[str]) -> int:
    return {"H1": 3, "H2": 2, "H3": 1}.get(t or "", 0)


# ─── CLI self-test ───────────────────────────────────────────────────────────


def _self_test():
    print("=== HOT Lead Detector — Self-Test ===\n")
    passed = failed = 0

    # Test 1 — CFO at large bank who asked for a meeting → H1
    s1 = {
        "contact_id":       "c_001",
        "reply_intent":     "meeting_request",
        "reply_confidence": 0.95,
        "reply_age_hours":  2,
        "engagement": {"replied": True, "last_engagement_age_hours": 2},
        "seniority":        "c_suite",
        "role":             "cfo",
        "industry":         "banking",
        "num_employees":    12000,
    }
    r1 = score_contact(s1)
    print(f"  CFO at bank, meeting_request → tier={r1['tier']}, score={r1['hot_score']}")
    for reason in r1["reasons"]:
        print(f"     • {reason}")
    if r1["tier"] == TIER_H1:
        print("  [PASS] Classified as H1\n"); passed += 1
    else:
        print(f"  [FAIL] expected H1, got {r1['tier']}\n"); failed += 1

    # Test 2 — Director at mid-market fintech who opened twice → H2 or H3
    s2 = {
        "contact_id":       "c_002",
        "reply_intent":     None,
        "engagement": {"email_open_count": 3, "repeated_engagement_detected": True,
                       "last_engagement_age_hours": 6},
        "seniority":        "director",
        "role":             "head_sales",
        "industry":         "fintech",
        "num_employees":    400,
    }
    r2 = score_contact(s2)
    print(f"  Director at fintech, repeated opens → tier={r2['tier']}, score={r2['hot_score']}")
    for reason in r2["reasons"]:
        print(f"     • {reason}")
    if r2["tier"] in (TIER_H2, TIER_H3):
        print("  [PASS] Classified as H2/H3\n"); passed += 1
    else:
        print(f"  [FAIL] expected H2/H3, got {r2['tier']}\n"); failed += 1

    # Test 3 — junior at retail who hasn't engaged → None
    s3 = {
        "contact_id":       "c_003",
        "seniority":        "manager",
        "role":             "cto",
        "industry":         "retail",
        "num_employees":    80,
    }
    r3 = score_contact(s3)
    print(f"  Jr manager, retail, no engagement → tier={r3['tier']}, score={r3['hot_score']}")
    if r3["tier"] is None:
        print("  [PASS] No tier assigned\n"); passed += 1
    else:
        print(f"  [FAIL] expected None, got {r3['tier']}\n"); failed += 1

    # Test 4 — VP of Sales, pricing_request, stale (10 days old) → partial decay
    s4 = {
        "contact_id":       "c_004",
        "reply_intent":     "pricing_request",
        "reply_confidence": 0.9,
        "reply_age_hours":  240,  # 10 days
        "engagement":       {"replied": True, "last_engagement_age_hours": 240},
        "seniority":        "vp",
        "role":             "head_sales",
        "industry":         "insurance",
        "num_employees":    2500,
    }
    r4 = score_contact(s4)
    print(f"  VP insurance pricing, stale 10d → tier={r4['tier']}, score={r4['hot_score']}")
    # Stale replies should still fire but at lower tier than fresh ones.
    # With 0.5x age decay on a 95-pt intent + 0.5x engagement recency, should
    # land in H2/H3 zone (not H1).
    if r4["tier"] in (TIER_H2, TIER_H3):
        print("  [PASS] Stale pricing reply still escalates but at lower tier\n"); passed += 1
    elif r4["tier"] == TIER_H1:
        print("  [FAIL] Stale reply should not be H1\n"); failed += 1
    else:
        print(f"  [FAIL] expected H2/H3, got {r4['tier']}\n"); failed += 1

    # Test 5 — batch detect
    batch = detect_batch([s1, s2, s3, s4])
    print(f"  Batch detect: {len(batch)} HOT leads (of 4 input)")
    print(f"     Order: {[ (b['tier'], b['hot_score']) for b in batch ]}")
    if len(batch) == 3 and batch[0]["tier"] == TIER_H1:
        print("  [PASS] Batch filtered + sorted correctly\n"); passed += 1
    else:
        print(f"  [FAIL] expected 3 HOT sorted by tier, got {batch}\n"); failed += 1

    # Test 6 — classify_tier edge cases
    assert classify_tier(85) == TIER_H1
    assert classify_tier(60) == TIER_H2
    assert classify_tier(40) == TIER_H3
    assert classify_tier(39.99) is None
    assert classify_tier(0) is None
    print("  [PASS] classify_tier boundary tests\n"); passed += 1

    print(f"=== {passed} passed, {failed} failed ===")
    return failed == 0


if __name__ == "__main__":
    import sys
    ok = _self_test()
    sys.exit(0 if ok else 1)
