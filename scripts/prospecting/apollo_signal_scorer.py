#!/usr/bin/env python3
"""
Apollo Net-New Prospecting Engine — Signal Scorer (v2.0 — layered)

Pre-creation scoring layer. Given a raw Apollo `person` record (plus attached
`organization` data from the same payload), compute a layered decision:

    Layer 1 — HARD FILTERS      → pass/fail gates. Any failure → reject.
    Layer 2 — QUALITY BOOSTERS  → basic data completeness (phone, linkedin, etc.)
    Layer 3 — INTENT BOOSTERS   → active signals of interest (intent, opens, hiring)
    Layer 4 — PRIORITY BOOSTERS → differentiators that elevate (growth, funding,
                                  AI qualification, job change, tech match)

Returns:
    - decision:    "accept" | "review" | "reject"
    - tier:        "P1" | "P2" | "P3" | None
    - score:       int 0-100   (weighted composite)
    - sub_scores:  { industry, company, role, seniority, signal, quality, freshness }
    - signal_layers: { hard, quality, intent, priority } — layered breakdown
                   with {score, signals[], reasons[]} per layer
    - reasons:     flat list of booster labels (legacy, still populated)
    - hard_fail:   list of hard-filter failures (legacy, still populated)
    - meta:        enriched contact card

This module has NO side effects. It never calls Apollo, never writes to
Notion, never logs state — it's pure classification + math. That makes it
trivial to test and safe to invoke on huge batches.

Public API:
    score_person(person, organization=None) -> dict
    classify_industry(industry_str, keywords) -> str
    classify_role(title, seniority) -> str
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from apollo_prospecting_config import (
    ACCEPTANCE_ACCEPT,
    ACCEPTANCE_REJECT,
    ACCEPTANCE_REVIEW,
    EMAIL_STATUS_REJECTED,
    EMAIL_STATUS_VERIFIED,
    FRESHNESS_WINDOW_DAYS,
    GENERIC_EMAIL_DOMAINS,
    INDUSTRY_FIT_SCORES,
    INDUSTRY_KEYWORDS,
    INDUSTRY_UNKNOWN_FIT,
    MARKET_COUNTRY,
    MARKET_COUNTRY_ALIASES,
    MARKET_COUNTRY_CODES,
    QUALITY_POINTS,
    REVENUE_BAND_SCORES,
    REVENUE_UNKNOWN_FIT,
    ROLE_FIT_SCORES,
    ROLE_KEYWORDS,
    ROLE_UNKNOWN_FIT,
    SAUDI_PHONE_PREFIX,
    SCORE_P1_MIN,
    SCORE_P2_MIN,
    SCORE_P3_MIN,
    SCORE_REJECT_BELOW,
    SCORING_WEIGHTS,
    SENIORITY_FIT_SCORES,
    SENIORITY_UNKNOWN_FIT,
    SIGNAL_POINTS,
    TARGET_INDUSTRIES,
    TARGET_ROLES,
    company_size_fit_score,
)

# ─── Classification helpers ──────────────────────────────────────────────────


def classify_industry(industry_str: Optional[str], keywords: Optional[List[str]] = None) -> Optional[str]:
    """Map a free-text industry string (+ optional org keywords) to a canonical bucket.

    Returns one of TARGET_INDUSTRIES or None if no bucket wins.
    """
    haystack_parts: List[str] = []
    if industry_str:
        haystack_parts.append(industry_str.lower())
    if keywords:
        for kw in keywords:
            if isinstance(kw, str):
                haystack_parts.append(kw.lower())
    if not haystack_parts:
        return None
    haystack = " | ".join(haystack_parts)

    # Score each bucket by keyword hits, winner-takes-all
    best: Tuple[Optional[str], int] = (None, 0)
    for bucket, kws in INDUSTRY_KEYWORDS.items():
        hits = sum(1 for kw in kws if kw in haystack)
        if hits > best[1]:
            best = (bucket, hits)
    return best[0]


def classify_role(title: Optional[str], seniority: Optional[str] = None) -> Optional[str]:
    """Map a job title (+ seniority hint) to a canonical role bucket."""
    title_l = (title or "").lower()
    seniority_l = (seniority or "").lower()

    if not title_l and not seniority_l:
        return None

    # Explicit title keyword match — first strong match wins
    # Check Finance BEFORE CEO so titles like "CFO" don't accidentally trip
    # the generic "chief" check. Order matters here.
    priority = [
        ("Finance",     ROLE_KEYWORDS["Finance"]),
        ("Procurement", ROLE_KEYWORDS["Procurement"]),
        ("Operations",  ROLE_KEYWORDS["Operations"]),
        ("CEO",         ROLE_KEYWORDS["CEO"]),
    ]
    for bucket, kws in priority:
        if any(kw in title_l for kw in kws):
            return bucket

    # Seniority-only fallback: if we know they're C-suite / owner, default CEO
    if seniority_l in ("c_suite", "owner", "founder"):
        return "CEO"
    return None


# ─── Hard filter checks ──────────────────────────────────────────────────────


def _country_matches_saudi(person: Dict[str, Any], organization: Optional[Dict[str, Any]]) -> bool:
    """Saudi Arabia by country code, country name, or alias."""
    candidates: List[str] = []
    # Person-level
    candidates.append((person.get("country") or "").strip().lower())
    candidates.append((person.get("country_code") or "").strip().lower())
    # Organization-level fallbacks (many net-new records lack person.country)
    if organization:
        candidates.append((organization.get("country") or "").strip().lower())
        candidates.append((organization.get("country_code") or "").strip().lower())
    # Raw address
    raw = person.get("present_raw_address") or person.get("raw_address") or ""
    if raw:
        candidates.append(raw.lower())

    code_set = {c.lower() for c in MARKET_COUNTRY_CODES}
    alias_set = {a.lower() for a in MARKET_COUNTRY_ALIASES}

    for c in candidates:
        if not c:
            continue
        if c in code_set or c in alias_set:
            return True
        # Substring match for raw addresses, e.g. "Riyadh, Saudi Arabia"
        if MARKET_COUNTRY.lower() in c:
            return True
    return False


def _email_verified(person: Dict[str, Any]) -> Tuple[bool, str]:
    """Return (ok, status) for the verified-email rule.

    Apollo exposes the email status as `email_status` on the top-level person,
    sometimes also as `extrapolated_email_confidence` or per-email objects.
    We only accept the explicit 'verified' status.
    """
    status_raw = (
        person.get("email_status")
        or person.get("primary_email_status")
        or ""
    )
    status = status_raw.strip().lower()
    if status == EMAIL_STATUS_VERIFIED:
        return True, status
    if status in EMAIL_STATUS_REJECTED or not status:
        return False, status or "missing"
    # Any other value (e.g. custom Apollo flags) → treat as non-verified.
    return False, status


def _email_domain(email: Optional[str]) -> Optional[str]:
    if not email or "@" not in email:
        return None
    return email.split("@", 1)[1].strip().lower()


# ─── Signal extraction ───────────────────────────────────────────────────────


def _saudi_phone(person: Dict[str, Any]) -> bool:
    """Any phone number on the person starts with +966."""
    phones = []
    for k in ("sanitized_phone", "mobile_phone", "direct_phone", "work_phone", "home_phone", "phone_numbers"):
        v = person.get(k)
        if isinstance(v, str):
            phones.append(v)
        elif isinstance(v, list):
            for item in v:
                if isinstance(item, str):
                    phones.append(item)
                elif isinstance(item, dict):
                    val = item.get("raw_number") or item.get("sanitized_number") or item.get("number")
                    if val:
                        phones.append(val)
    return any(p and str(p).replace(" ", "").startswith(SAUDI_PHONE_PREFIX) for p in phones)


def _any_phone(person: Dict[str, Any]) -> bool:
    for k in ("sanitized_phone", "mobile_phone", "direct_phone", "work_phone", "home_phone"):
        if person.get(k):
            return True
    pn = person.get("phone_numbers")
    if isinstance(pn, list) and pn:
        return True
    return False


def _mobile_phone(person: Dict[str, Any]) -> bool:
    return bool(person.get("mobile_phone"))


def _recent_job_change(person: Dict[str, Any]) -> bool:
    """True if Apollo indicates a recent job change (<90d)."""
    changed = person.get("job_change_event") or person.get("job_start_date") or person.get("started_at")
    if not changed:
        return False
    try:
        if isinstance(changed, bool):
            return changed
        dt = _parse_date(changed)
        if dt is None:
            return False
        delta = datetime.now(timezone.utc) - dt
        return delta.days <= 90
    except Exception:
        return False


def _parse_date(value: Any) -> Optional[datetime]:
    """Parse an ISO-ish date string to a timezone-aware UTC datetime."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not isinstance(value, str):
        return None
    s = value.strip()
    if not s:
        return None
    # Accept YYYY-MM-DD and full ISO.
    try:
        if "T" in s:
            return datetime.fromisoformat(s.replace("Z", "+00:00"))
        return datetime.strptime(s[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


def _days_since(value: Any) -> Optional[int]:
    dt = _parse_date(value)
    if dt is None:
        return None
    return max(0, (datetime.now(timezone.utc) - dt).days)


def _intent_strength(person: Dict[str, Any], organization: Optional[Dict[str, Any]]) -> Optional[str]:
    """Apollo's Intent Strength signal lives on person or org typed_custom_fields.

    Returns lowercase string 'high' | 'medium' | 'low' | None.
    """
    # Direct string on person (seen in v4.3 sync code path)
    for k in ("intent_strength", "buying_intent_strength"):
        v = person.get(k)
        if isinstance(v, str) and v:
            return v.strip().lower()
    if organization:
        v = organization.get("intent_strength")
        if isinstance(v, str) and v:
            return v.strip().lower()
    # typed_custom_fields lookup
    tcfs = person.get("typed_custom_fields") or {}
    if isinstance(tcfs, dict):
        for key in ("intent_strength", "buying_intent"):
            v = tcfs.get(key)
            if isinstance(v, str) and v:
                return v.strip().lower()
    return None


def _ai_qualification(organization: Optional[Dict[str, Any]]) -> Optional[str]:
    """Return lowercase AI qualification status (qualified / possible / disqualified / None)."""
    if not organization:
        return None
    for k in ("ai_qualification_status", "AI Qualification Status"):
        v = organization.get(k)
        if isinstance(v, str) and v:
            return v.strip().lower()
    tcfs = organization.get("typed_custom_fields") or {}
    if isinstance(tcfs, dict):
        v = tcfs.get("ai_qualification_status")
        if isinstance(v, str) and v:
            return v.strip().lower()
    return None


def _headcount_growth(organization: Optional[Dict[str, Any]]) -> Tuple[float, float]:
    """Return (6m_growth, 12m_growth) as floats (percentages). 0.0 if unknown."""
    if not organization:
        return 0.0, 0.0
    g6 = _safe_float(organization.get("headcount_6month_growth") or organization.get("headcount_growth_6m"))
    g12 = _safe_float(organization.get("headcount_12month_growth") or organization.get("headcount_growth_12m"))
    return g6 or 0.0, g12 or 0.0


def _safe_float(v: Any) -> Optional[float]:
    try:
        if v is None:
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _has_active_job_postings(organization: Optional[Dict[str, Any]]) -> bool:
    if not organization:
        return False
    for k in ("has_active_job_postings", "job_postings_active"):
        if bool(organization.get(k)):
            return True
    jp = organization.get("job_postings")
    if isinstance(jp, list) and len(jp) > 0:
        return True
    v = organization.get("job_postings_count")
    if isinstance(v, (int, float)) and v > 0:
        return True
    return False


def _job_postings_relevant(organization: Optional[Dict[str, Any]], role_bucket: Optional[str]) -> bool:
    """Do the org's job postings overlap with our target roles?"""
    if not organization or not role_bucket:
        return False
    jp = organization.get("job_postings") or []
    if not isinstance(jp, list) or not jp:
        return False
    role_kws = [kw.lower() for kw in ROLE_KEYWORDS.get(role_bucket, [])]
    if not role_kws:
        return False
    for posting in jp:
        if not isinstance(posting, dict):
            continue
        title = (posting.get("title") or posting.get("job_title") or "").lower()
        if not title:
            continue
        if any(kw in title for kw in role_kws):
            return True
    return False


def _engagement_any(person: Dict[str, Any]) -> bool:
    """True if there's any engagement footprint (rare for net-new but possible)."""
    counts = [
        person.get("email_open_count"),
        person.get("emails_opened_count"),
        person.get("emails_replied_count"),
        person.get("emails_clicked_count"),
    ]
    for c in counts:
        if isinstance(c, (int, float)) and c > 0:
            return True
    return False


def _technology_match(organization: Optional[Dict[str, Any]]) -> bool:
    """Tech stack overlap with our solution area (simple keyword match)."""
    if not organization:
        return False
    techs = organization.get("technologies") or organization.get("technology_names") or []
    if not isinstance(techs, list):
        return False
    tech_str = " ".join(str(t).lower() for t in techs)
    return any(kw in tech_str for kw in ("sap", "oracle", "erp", "sage", "quickbooks", "xero", "netsuite"))


def _recent_funding(organization: Optional[Dict[str, Any]]) -> bool:
    """Funding raised within last 12 months."""
    if not organization:
        return False
    for k in ("latest_funding_round_date", "last_funding_date"):
        v = organization.get(k)
        days = _days_since(v)
        if days is not None and days <= 365:
            return True
    return False


# ─── Layer architecture (v2.0) ───────────────────────────────────────────────

LAYER_HARD      = "hard"
LAYER_QUALITY   = "quality"
LAYER_INTENT    = "intent"
LAYER_PRIORITY  = "priority"


class _Layers:
    """Accumulates per-layer scores, signals, and reasons during scoring."""
    def __init__(self) -> None:
        self.data: Dict[str, Dict[str, Any]] = {
            LAYER_HARD:     {"score": 0, "signals": [], "reasons": [], "failures": []},
            LAYER_QUALITY:  {"score": 0, "signals": [], "reasons": []},
            LAYER_INTENT:   {"score": 0, "signals": [], "reasons": []},
            LAYER_PRIORITY: {"score": 0, "signals": [], "reasons": []},
        }

    def add(self, layer: str, signal: str, points: int, reason: str) -> None:
        bucket = self.data[layer]
        bucket["score"] += points
        bucket["signals"].append({"signal": signal, "points": points})
        bucket["reasons"].append(reason)

    def fail_hard(self, signal: str, reason: str) -> None:
        self.data[LAYER_HARD]["failures"].append({"signal": signal, "reason": reason})

    def as_dict(self) -> Dict[str, Any]:
        return {k: dict(v) for k, v in self.data.items()}


# Signal-layer routing — intent vs priority.
#
# Intent boosters = immediate signals the prospect is evaluating / interested.
# Priority boosters = slower-moving firmographic or trigger signals that
# elevate strategic importance but don't necessarily mean 'buying now'.
_INTENT_SIGNALS = {
    "intent_strength_high", "intent_strength_medium", "intent_strength_low",
    "job_postings_active", "job_postings_relevant",
    "engagement_any",
}
_PRIORITY_SIGNALS = {
    "headcount_growth_positive", "headcount_growth_strong",
    "job_change_recent",
    "ai_qualified", "ai_possible_fit",
    "technology_match",
    "recent_funding",
}


# ─── Composite sub-score calculators ─────────────────────────────────────────


def _score_industry(industry_bucket: Optional[str]) -> int:
    if not industry_bucket:
        return INDUSTRY_UNKNOWN_FIT
    return INDUSTRY_FIT_SCORES.get(industry_bucket, INDUSTRY_UNKNOWN_FIT)


def _score_company(organization: Optional[Dict[str, Any]]) -> int:
    """Composite size + revenue + domain presence. 0-100."""
    if not organization:
        return 20
    num = organization.get("num_employees") or organization.get("estimated_num_employees")
    size_score = company_size_fit_score(int(num) if isinstance(num, (int, float)) else None)
    revenue_band = (organization.get("estimated_annual_revenue") or organization.get("revenue_range") or "").strip()
    rev_score = REVENUE_BAND_SCORES.get(revenue_band, REVENUE_UNKNOWN_FIT)
    # 70/30 weight on size vs revenue — revenue band is sparser
    return int(round(0.7 * size_score + 0.3 * rev_score))


def _score_role(role_bucket: Optional[str]) -> int:
    if not role_bucket:
        return ROLE_UNKNOWN_FIT
    return ROLE_FIT_SCORES.get(role_bucket, ROLE_UNKNOWN_FIT)


def _score_seniority(person: Dict[str, Any]) -> int:
    s = (person.get("seniority") or "").strip().lower().replace("-", "_").replace(" ", "_")
    if not s:
        return SENIORITY_UNKNOWN_FIT
    return SENIORITY_FIT_SCORES.get(s, SENIORITY_UNKNOWN_FIT)


def _score_signals(
    person: Dict[str, Any],
    organization: Optional[Dict[str, Any]],
    role_bucket: Optional[str],
    reasons: List[str],
    layers: Optional[_Layers] = None,
) -> int:
    """Emit intent + priority booster points. Also populates layered breakdown."""

    def _emit(signal_key: str, reason_label: str) -> None:
        pts = SIGNAL_POINTS[signal_key]
        reasons.append(reason_label)
        if layers is not None:
            layer = LAYER_INTENT if signal_key in _INTENT_SIGNALS else LAYER_PRIORITY
            layers.add(layer, signal_key, pts, reason_label)

    pts_total = 0

    intent = _intent_strength(person, organization)
    if intent == "high":
        _emit("intent_strength_high", "intent:high"); pts_total += SIGNAL_POINTS["intent_strength_high"]
    elif intent == "medium":
        _emit("intent_strength_medium", "intent:medium"); pts_total += SIGNAL_POINTS["intent_strength_medium"]
    elif intent == "low":
        _emit("intent_strength_low", "intent:low"); pts_total += SIGNAL_POINTS["intent_strength_low"]

    if _has_active_job_postings(organization):
        _emit("job_postings_active", "hiring:active"); pts_total += SIGNAL_POINTS["job_postings_active"]
    if _job_postings_relevant(organization, role_bucket):
        _emit("job_postings_relevant", "hiring:role-relevant"); pts_total += SIGNAL_POINTS["job_postings_relevant"]

    g6, g12 = _headcount_growth(organization)
    if g6 > 0 or g12 > 0:
        _emit("headcount_growth_positive", "growth:positive"); pts_total += SIGNAL_POINTS["headcount_growth_positive"]
    if g12 > 0.10:
        _emit("headcount_growth_strong", "growth:strong"); pts_total += SIGNAL_POINTS["headcount_growth_strong"]

    if _recent_job_change(person):
        _emit("job_change_recent", "job-change:recent"); pts_total += SIGNAL_POINTS["job_change_recent"]

    aiq = _ai_qualification(organization)
    if aiq and "qualified" in aiq and "dis" not in aiq:
        _emit("ai_qualified", "ai:qualified"); pts_total += SIGNAL_POINTS["ai_qualified"]
    elif aiq and "possible" in aiq:
        _emit("ai_possible_fit", "ai:possible-fit"); pts_total += SIGNAL_POINTS["ai_possible_fit"]

    if _engagement_any(person):
        _emit("engagement_any", "engagement:any"); pts_total += SIGNAL_POINTS["engagement_any"]

    if _technology_match(organization):
        _emit("technology_match", "tech:erp-stack"); pts_total += SIGNAL_POINTS["technology_match"]

    if _recent_funding(organization):
        _emit("recent_funding", "funding:recent"); pts_total += SIGNAL_POINTS["recent_funding"]

    return min(100, pts_total)


def _score_quality(
    person: Dict[str, Any],
    organization: Optional[Dict[str, Any]],
    reasons: List[str],
    layers: Optional[_Layers] = None,
) -> int:
    """Layer-2 quality boosters — basic data completeness."""

    def _emit(signal_key: str, reason_label: str) -> int:
        pts = QUALITY_POINTS[signal_key]
        reasons.append(reason_label)
        if layers is not None:
            layers.add(LAYER_QUALITY, signal_key, pts, reason_label)
        return pts

    pts_total = 0
    email_ok, _ = _email_verified(person)
    if email_ok:
        pts_total += _emit("email_verified", "email:verified")
    if _any_phone(person):
        pts_total += _emit("phone_present", "phone:present")
    if _saudi_phone(person):
        pts_total += _emit("saudi_phone", "phone:saudi")
    if _mobile_phone(person):
        pts_total += _emit("mobile_phone", "phone:mobile")
    if person.get("linkedin_url"):
        pts_total += _emit("linkedin_present", "linkedin:present")
    emails = person.get("personal_emails") or person.get("alternate_emails")
    if isinstance(emails, list) and len(emails) >= 1:
        pts_total += _emit("multiple_emails", "email:multi")
    if organization and (organization.get("primary_domain") or organization.get("domain")):
        pts_total += _emit("company_has_domain", "domain:present")

    return min(100, pts_total)


def _score_freshness(person: Dict[str, Any]) -> int:
    """Linear-decay freshness score based on most-recent activity timestamp."""
    for k in ("updated_at", "last_email_activity_date", "last_activity_date"):
        days = _days_since(person.get(k))
        if days is not None:
            if days >= FRESHNESS_WINDOW_DAYS:
                return 10  # floor — not fully zero to keep stale records eligible
            return int(round(100 * (1 - days / FRESHNESS_WINDOW_DAYS)))
    return 30  # unknown — neither reward nor punish hard


# ─── Public: score_person ────────────────────────────────────────────────────


def score_person(
    person: Dict[str, Any],
    organization: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Score a single Apollo person record + attached organization payload.

    Returns a dict with:
        - decision: "accept" | "review" | "reject"
        - tier: "P1" | "P2" | "P3" | None
        - score: int 0-100
        - sub_scores: {industry,company,role,seniority,signal,quality,freshness}
        - industry: canonical bucket or None
        - role: canonical bucket or None
        - reasons: list[str] — priority boosters that fired
        - hard_fail: list[str] — hard filter failures (empty if accepted)
        - meta: { email, country, seniority, title, name, organization_name }
    """
    organization = organization or person.get("organization") or {}

    reasons: List[str] = []
    hard_fail: List[str] = []
    layers = _Layers()

    # ── Classification ──────────────────────────────────────────────────────
    industry_bucket = classify_industry(
        (organization or {}).get("industry"),
        (organization or {}).get("keywords") or [],
    )
    role_bucket = classify_role(person.get("title"), person.get("seniority"))

    # ── Layer 1 — Hard filters ──────────────────────────────────────────────
    email = (person.get("email") or "").strip().lower()
    if not email:
        hard_fail.append("no_email")
        layers.fail_hard("email_present", "missing email")
    else:
        domain = _email_domain(email)
        if domain and domain in GENERIC_EMAIL_DOMAINS:
            hard_fail.append("generic_email_domain")
            layers.fail_hard("email_domain", f"generic domain ({domain})")

    email_ok, email_status = _email_verified(person)
    if not email_ok:
        hard_fail.append(f"email_not_verified:{email_status}")
        layers.fail_hard("email_verified", f"status={email_status}")

    if not _country_matches_saudi(person, organization):
        hard_fail.append("outside_market")
        layers.fail_hard("country_match", "outside Saudi Arabia")

    if industry_bucket is None:
        # Soft-ish: we can still review, but never auto-accept, if industry unknown.
        reasons.append("industry:unknown")

    if role_bucket is None:
        reasons.append("role:unknown")

    # ── Layers 2-4 + sub-scores ─────────────────────────────────────────────
    industry_score  = _score_industry(industry_bucket)
    company_score   = _score_company(organization)
    role_score      = _score_role(role_bucket)
    seniority_score = _score_seniority(person)
    signal_score    = _score_signals(person, organization, role_bucket, reasons, layers)
    quality_score   = _score_quality(person, organization, reasons, layers)
    freshness_score = _score_freshness(person)

    sub_scores = {
        "industry":  industry_score,
        "company":   company_score,
        "role":      role_score,
        "seniority": seniority_score,
        "signal":    signal_score,
        "quality":   quality_score,
        "freshness": freshness_score,
    }

    # ── Composite score ─────────────────────────────────────────────────────
    composite = (
        SCORING_WEIGHTS["industry_fit"]  * industry_score  +
        SCORING_WEIGHTS["company_fit"]   * company_score   +
        SCORING_WEIGHTS["role_fit"]      * role_score      +
        SCORING_WEIGHTS["seniority_fit"] * seniority_score +
        SCORING_WEIGHTS["signal_fit"]    * signal_score    +
        SCORING_WEIGHTS["quality_fit"]   * quality_score   +
        SCORING_WEIGHTS["freshness_fit"] * freshness_score
    )
    score = int(round(composite))

    # ── Tier assignment ─────────────────────────────────────────────────────
    tier: Optional[str]
    if score >= SCORE_P1_MIN:
        tier = "P1"
    elif score >= SCORE_P2_MIN:
        tier = "P2"
    elif score >= SCORE_P3_MIN:
        tier = "P3"
    else:
        tier = None

    # ── Decision ────────────────────────────────────────────────────────────
    if hard_fail:
        decision = ACCEPTANCE_REJECT
        tier = None
    elif industry_bucket is None or role_bucket is None:
        # Unknown industry OR role: never auto-accept — send to review bucket
        # unless score is clearly below floor.
        if score < SCORE_REJECT_BELOW:
            decision = ACCEPTANCE_REJECT
            tier = None
        else:
            decision = ACCEPTANCE_REVIEW
    elif score >= SCORE_P2_MIN:
        decision = ACCEPTANCE_ACCEPT
    elif score >= SCORE_P3_MIN:
        decision = ACCEPTANCE_REVIEW
    else:
        decision = ACCEPTANCE_REJECT
        tier = None

    meta = {
        "apollo_id": person.get("id"),
        "apollo_person_id": person.get("person_id") or person.get("id"),
        "email": email,
        "name": person.get("name") or f"{person.get('first_name','')} {person.get('last_name','')}".strip(),
        "title": person.get("title") or "",
        "seniority": person.get("seniority") or "",
        "country": person.get("country") or (organization or {}).get("country") or "",
        "organization_name": (organization or {}).get("name") or "",
        "organization_domain": (organization or {}).get("primary_domain") or (organization or {}).get("domain") or "",
        "email_status": email_status,
    }

    # ── Layer breakdown (v2.0) ──────────────────────────────────────────────
    # Mirror the existing quality score into the quality layer total so layer
    # totals are consistent with _score_quality. (Intent + priority layers
    # already accumulate inside _score_signals.)
    layers.data[LAYER_QUALITY]["score"] = quality_score
    # Hard layer: score is binary-ish — 0 if any failures, else 100.
    layers.data[LAYER_HARD]["score"] = 0 if hard_fail else 100

    return {
        "decision": decision,
        "tier": tier,
        "score": score,
        "sub_scores": sub_scores,
        "signal_layers": layers.as_dict(),  # v2.0 layered breakdown
        "industry": industry_bucket,
        "role": role_bucket,
        "reasons": reasons,
        "hard_fail": hard_fail,
        "meta": meta,
    }


# ─── CLI self-test ───────────────────────────────────────────────────────────


def _self_test():
    """Quick smoke test — call `python apollo_signal_scorer.py` to run."""
    sample_person = {
        "id": "demo-1",
        "email": "cfo@acme-construction.sa",
        "email_status": "verified",
        "first_name": "Ali",
        "last_name": "AlSaud",
        "title": "Chief Financial Officer",
        "seniority": "c_suite",
        "country": "Saudi Arabia",
        "linkedin_url": "https://linkedin.com/in/example",
        "sanitized_phone": "+966501112222",
        "mobile_phone": "+966501112222",
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "email_open_count": 3,
        "intent_strength": "medium",
    }
    sample_org = {
        "name": "Acme Construction",
        "primary_domain": "acme-construction.sa",
        "country": "Saudi Arabia",
        "industry": "construction",
        "keywords": ["construction", "building materials", "infrastructure"],
        "num_employees": 420,
        "estimated_annual_revenue": "$50M-$100M",
        "headcount_12month_growth": 0.18,
        "job_postings_count": 3,
        "job_postings": [{"title": "Finance Manager"}],
        "ai_qualification_status": "qualified",
    }
    result = score_person(sample_person, sample_org)
    import json as _json
    print(_json.dumps(result, indent=2))


if __name__ == "__main__":
    _self_test()
