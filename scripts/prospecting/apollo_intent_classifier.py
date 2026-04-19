#!/usr/bin/env python3
"""
Apollo Reply Intent Classifier (v2.0)

Classifies replies received on prospecting sequences into one of the canonical
intent labels declared in apollo_prospecting_config.py:

    positive | meeting_request | pricing_request | demo_request |
    objection | buying_signal | out_of_office | bounce | negative | neutral

Two-tier classification:
    1. **Heuristic layer (always)** — pattern matching against the EN/AR
       keyword lists in config. Cheap, deterministic, no API calls.
    2. **LLM layer (optional)** — if ANTHROPIC_API_KEY is set, escalates
       low-confidence heuristic results (or anything that ends up `neutral`)
       to Claude for a higher-quality call. Failures fall back silently
       to the heuristic result.

Outputs a structured `IntentResult` containing:
    - intent label (one of the canonical labels)
    - confidence (0.0–1.0)
    - signals_detected (which patterns fired — for explainability)
    - should_stop_sequence / should_pause_sequence / should_escalate
    - suggested_action (string for the operator queue)
    - source ("heuristic" | "llm" | "llm_fallback_to_heuristic")

Public API:
    classify_reply(text, *, subject=None, sender_email=None, use_llm=None) -> IntentResult
    batch_classify(messages: List[dict]) -> List[IntentResult]
    is_high_intent(result: IntentResult) -> bool
    suggested_action(intent: str) -> str

This module is PURE — no Apollo / Notion writes, no disk side effects (except
the optional LLM cache below). The escalation engine in scripts/escalation/
consumes its results.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from apollo_prospecting_config import (
    INTENT_BOUNCE,
    INTENT_BOUNCE_PATTERNS,
    INTENT_BUYING_SIGNAL,
    INTENT_BUYING_SIGNAL_PATTERNS,
    INTENT_CONTINUE_FLAG,
    INTENT_DEMO_PATTERNS,
    INTENT_DEMO_REQ,
    INTENT_ESCALATE,
    INTENT_MEETING_REQ,
    INTENT_MEETING_REQUEST_PATTERNS,
    INTENT_NEGATIVE,
    INTENT_NEGATIVE_PATTERNS,
    INTENT_NEUTRAL,
    INTENT_OBJECTION,
    INTENT_OBJECTION_PATTERNS,
    INTENT_OOF,
    INTENT_OOF_PATTERNS,
    INTENT_PAUSE_SEQUENCE,
    INTENT_POSITIVE,
    INTENT_POSITIVE_PATTERNS,
    INTENT_PRICING_PATTERNS,
    INTENT_PRICING_REQ,
    INTENT_STOP_SEQUENCE,
    LOG_DIR,
)

# ─── Logging ─────────────────────────────────────────────────────────────────

_LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "apollo_intent_classifier.log")
logger = logging.getLogger("intent_classifier")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s")
    fh = logging.FileHandler(_LOG_FILE)
    fh.setFormatter(fmt)
    logger.addHandler(fh)

# ─── Tunables (kept local — anything tweaked frequently goes to config) ──────

HEURISTIC_HIT_WEIGHT = {
    INTENT_POSITIVE:      1.0,
    INTENT_MEETING_REQ:   1.4,   # stronger commercial signal than positive alone
    INTENT_PRICING_REQ:   1.4,
    INTENT_DEMO_REQ:      1.3,
    INTENT_BUYING_SIGNAL: 1.2,
    INTENT_OBJECTION:     0.9,
    INTENT_NEGATIVE:      1.0,
    INTENT_OOF:           1.0,
    INTENT_BOUNCE:        2.0,   # one hit = certain
}

# A heuristic result with confidence below this is upgraded via LLM (when available).
LOW_CONFIDENCE_THRESHOLD = 0.55

# Maximum chars passed to the LLM — replies longer than this are truncated.
LLM_MAX_CHARS = 4000

# In-memory LLM result cache (per-process). Avoids re-classifying the same reply.
_LLM_CACHE: Dict[str, "IntentResult"] = {}


# ─── Result dataclass ────────────────────────────────────────────────────────


@dataclass
class IntentResult:
    intent: str
    confidence: float
    signals_detected: List[str] = field(default_factory=list)
    should_stop_sequence: bool = False
    should_pause_sequence: bool = False
    should_continue_flag: bool = False
    should_escalate: bool = False
    suggested_action: str = ""
    source: str = "heuristic"   # heuristic | llm | llm_fallback_to_heuristic
    raw_text_excerpt: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ─── Heuristic layer ─────────────────────────────────────────────────────────


def _normalize(text: str) -> str:
    """Lowercase + collapse whitespace. Arabic letters preserved."""
    if not text:
        return ""
    t = text.lower().strip()
    t = re.sub(r"\s+", " ", t)
    return t


_ASCII_TOKEN = re.compile(r"^[\x00-\x7f]+$")


def _is_arabic_pattern(p: str) -> bool:
    """Quick test — Arabic patterns get plain substring; English gets word boundaries."""
    return not _ASCII_TOKEN.match(p or "")


def _match_patterns(text: str, patterns: List[str]) -> List[str]:
    """Return the list of patterns that hit in `text`.

    English patterns are matched with word-boundary regex to avoid false
    positives like 'looking for' inside 'looking forward'. Arabic patterns
    fall back to simple substring matching (no equivalent of \\b for non-Latin).
    """
    if not text:
        return []
    hits: List[str] = []
    for p in patterns:
        p_low = p.lower()
        if _is_arabic_pattern(p_low):
            if p_low in text:
                hits.append(p)
        else:
            # Word-boundary regex; escape any regex metacharacters in pattern
            pattern = r"\b" + re.escape(p_low) + r"\b"
            if re.search(pattern, text):
                hits.append(p)
    return hits


def _score_intent_hits(text: str) -> Dict[str, List[str]]:
    """Run all pattern groups against the normalized text. Returns label → hits."""
    return {
        INTENT_BOUNCE:        _match_patterns(text, INTENT_BOUNCE_PATTERNS),
        INTENT_OOF:           _match_patterns(text, INTENT_OOF_PATTERNS),
        INTENT_NEGATIVE:      _match_patterns(text, INTENT_NEGATIVE_PATTERNS),
        INTENT_MEETING_REQ:   _match_patterns(text, INTENT_MEETING_REQUEST_PATTERNS),
        INTENT_PRICING_REQ:   _match_patterns(text, INTENT_PRICING_PATTERNS),
        INTENT_DEMO_REQ:      _match_patterns(text, INTENT_DEMO_PATTERNS),
        INTENT_BUYING_SIGNAL: _match_patterns(text, INTENT_BUYING_SIGNAL_PATTERNS),
        INTENT_OBJECTION:     _match_patterns(text, INTENT_OBJECTION_PATTERNS),
        INTENT_POSITIVE:      _match_patterns(text, INTENT_POSITIVE_PATTERNS),
    }


def _pick_winner(hits: Dict[str, List[str]]) -> Tuple[str, float, List[str]]:
    """Decide the dominant intent from per-label hits.

    Priority order (most decisive first):
      1. bounce — single hit wins outright (delivery infra signal)
      2. oof — short-circuit; sequence continues
      3. negative — STOP signal beats positive in same reply
      4. meeting_request / pricing_request / demo_request — strongest commercial intent
      5. buying_signal
      6. objection
      7. positive
      8. neutral (no hits)

    Confidence is weighted: more hits + higher per-hit weight → higher confidence,
    capped at 1.0. Ties broken by priority order above.
    """
    # 1) Bounce short-circuit
    if hits[INTENT_BOUNCE]:
        return INTENT_BOUNCE, 1.0, hits[INTENT_BOUNCE]
    # 2) OOF short-circuit
    if hits[INTENT_OOF]:
        return INTENT_OOF, 0.9, hits[INTENT_OOF]
    # 3) Negative beats positive in conflict
    if hits[INTENT_NEGATIVE]:
        n = len(hits[INTENT_NEGATIVE])
        conf = min(1.0, 0.7 + 0.1 * n)
        return INTENT_NEGATIVE, conf, hits[INTENT_NEGATIVE]

    # 4) Strong commercial intents beat `positive` whenever any of them fire,
    #    because "positive" is the weakest commercial label. Someone who says
    #    "yes, interested, schedule a meeting" is a meeting_request, not just
    #    positive sentiment.
    strong_priority = [
        INTENT_MEETING_REQ,
        INTENT_PRICING_REQ,
        INTENT_DEMO_REQ,
        INTENT_BUYING_SIGNAL,
    ]
    strong_candidates: List[Tuple[str, float, List[str], int]] = []
    for idx, label in enumerate(strong_priority):
        h = hits[label]
        if not h:
            continue
        weight = HEURISTIC_HIT_WEIGHT.get(label, 1.0)
        raw = (0.5 + 0.15 * len(h)) * weight
        conf = min(1.0, raw)
        strong_candidates.append((label, conf, h, idx))

    if strong_candidates:
        # If a strong intent fired, pick the highest-confidence one.
        # Positive sentiment from the same reply boosts confidence further
        # (someone requesting a meeting AND saying "yes" is a stronger signal).
        strong_candidates.sort(key=lambda x: (-x[1], x[3]))
        label, conf, h, _ = strong_candidates[0]
        if hits[INTENT_POSITIVE]:
            conf = min(1.0, conf + 0.1)
            h = h + [f"+positive:{sig}" for sig in hits[INTENT_POSITIVE][:2]]
        return label, conf, h

    # 5) No strong intent — fall through to objection / positive
    weak_priority = [INTENT_OBJECTION, INTENT_POSITIVE]
    weak_candidates: List[Tuple[str, float, List[str], int]] = []
    for idx, label in enumerate(weak_priority):
        h = hits[label]
        if not h:
            continue
        weight = HEURISTIC_HIT_WEIGHT.get(label, 1.0)
        raw = (0.5 + 0.15 * len(h)) * weight
        conf = min(1.0, raw)
        weak_candidates.append((label, conf, h, idx))

    if not weak_candidates:
        return INTENT_NEUTRAL, 0.5, []

    weak_candidates.sort(key=lambda x: (-x[1], x[3]))
    label, conf, h, _ = weak_candidates[0]
    return label, conf, h


def _classify_heuristic(text: str, subject: Optional[str], sender_email: Optional[str]) -> IntentResult:
    """Run the deterministic keyword / regex layer."""
    body_norm = _normalize(text or "")
    subject_norm = _normalize(subject or "")
    combined = (subject_norm + " " + body_norm).strip()

    # Sender domain quick check for known auto-reply daemons
    sender = (sender_email or "").lower()
    if sender.startswith("mailer-daemon@") or "postmaster@" in sender:
        return IntentResult(
            intent=INTENT_BOUNCE,
            confidence=1.0,
            signals_detected=["sender:mailer-daemon"],
            should_stop_sequence=True,
            should_escalate=False,
            suggested_action=suggested_action(INTENT_BOUNCE),
            source="heuristic",
            raw_text_excerpt=text[:240],
        )

    hits_map = _score_intent_hits(combined)
    label, conf, hits = _pick_winner(hits_map)

    return IntentResult(
        intent=label,
        confidence=conf,
        signals_detected=hits,
        should_stop_sequence=label in INTENT_STOP_SEQUENCE,
        should_pause_sequence=label in INTENT_PAUSE_SEQUENCE,
        should_continue_flag=label in INTENT_CONTINUE_FLAG,
        should_escalate=label in INTENT_ESCALATE,
        suggested_action=suggested_action(label),
        source="heuristic",
        raw_text_excerpt=text[:240] if text else "",
    )


# ─── Optional LLM layer (Claude) ─────────────────────────────────────────────


def _has_anthropic_key() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY"))


def _llm_cache_key(text: str, subject: Optional[str], sender_email: Optional[str]) -> str:
    raw = f"{subject or ''}||{sender_email or ''}||{text[:LLM_MAX_CHARS]}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _classify_llm(text: str, subject: Optional[str], sender_email: Optional[str]) -> Optional[IntentResult]:
    """Use Claude to classify a reply. Returns None on any failure."""
    if not _has_anthropic_key():
        return None

    cache_key = _llm_cache_key(text or "", subject, sender_email)
    if cache_key in _LLM_CACHE:
        cached = _LLM_CACHE[cache_key]
        return IntentResult(**asdict(cached))  # shallow copy

    try:
        import anthropic  # type: ignore
    except Exception as e:
        logger.warning(f"[Intent] anthropic SDK unavailable: {e}")
        return None

    body = (text or "")[:LLM_MAX_CHARS]
    valid_labels = [
        INTENT_POSITIVE, INTENT_MEETING_REQ, INTENT_PRICING_REQ,
        INTENT_DEMO_REQ, INTENT_BUYING_SIGNAL, INTENT_OBJECTION,
        INTENT_OOF, INTENT_BOUNCE, INTENT_NEGATIVE, INTENT_NEUTRAL,
    ]
    prompt = (
        "You are classifying B2B sales email replies into ONE intent label. "
        "Return STRICT JSON only, no commentary.\n\n"
        f"Allowed labels: {valid_labels}\n\n"
        "Schema:\n"
        '  { "intent": <label>, "confidence": <0.0-1.0>, "reason": "<short>" }\n\n'
        f"Subject: {subject or ''}\n"
        f"Sender:  {sender_email or ''}\n"
        f"Body:\n{body}\n"
    )

    try:
        client = anthropic.Anthropic()
        msg = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=200,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = "".join(block.text for block in msg.content if getattr(block, "type", "") == "text")
        # Find first JSON object in response
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if not m:
            logger.warning(f"[Intent][LLM] No JSON in response: {raw[:200]}")
            return None
        payload = json.loads(m.group(0))
        intent = payload.get("intent", "").strip().lower()
        if intent not in valid_labels:
            logger.warning(f"[Intent][LLM] Invalid label: {intent}")
            return None
        conf = float(payload.get("confidence", 0.6))
        conf = max(0.0, min(1.0, conf))
        reason = payload.get("reason", "")[:200]

        result = IntentResult(
            intent=intent,
            confidence=conf,
            signals_detected=[f"llm:{reason}"] if reason else ["llm"],
            should_stop_sequence=intent in INTENT_STOP_SEQUENCE,
            should_pause_sequence=intent in INTENT_PAUSE_SEQUENCE,
            should_continue_flag=intent in INTENT_CONTINUE_FLAG,
            should_escalate=intent in INTENT_ESCALATE,
            suggested_action=suggested_action(intent),
            source="llm",
            raw_text_excerpt=body[:240],
        )
        _LLM_CACHE[cache_key] = result
        return result
    except Exception as e:
        logger.warning(f"[Intent][LLM] Classification failed: {e}")
        return None


# ─── Public API ──────────────────────────────────────────────────────────────


def classify_reply(
    text: str,
    *,
    subject: Optional[str] = None,
    sender_email: Optional[str] = None,
    use_llm: Optional[bool] = None,
) -> IntentResult:
    """Classify a single reply.

    `use_llm`:
        - None (default) → use LLM only when heuristic confidence < threshold AND
          ANTHROPIC_API_KEY is set.
        - True           → always use LLM (still falls back to heuristic on failure).
        - False          → never use LLM (deterministic mode for tests).

    Returns an `IntentResult` with full metadata.
    """
    heuristic = _classify_heuristic(text or "", subject, sender_email)

    # Hard short-circuits — no need to consult the LLM.
    if heuristic.intent in (INTENT_BOUNCE, INTENT_OOF) and heuristic.confidence >= 0.85:
        return heuristic

    should_llm = (
        (use_llm is True)
        or (use_llm is None and _has_anthropic_key() and heuristic.confidence < LOW_CONFIDENCE_THRESHOLD)
    )
    if not should_llm:
        return heuristic

    llm_result = _classify_llm(text or "", subject, sender_email)
    if llm_result is None:
        # LLM unavailable / failed — keep heuristic but mark the source for transparency.
        heuristic.source = "llm_fallback_to_heuristic"
        return heuristic

    # Trust LLM if it's confident; otherwise prefer the higher-confidence one.
    if llm_result.confidence >= heuristic.confidence:
        return llm_result
    return heuristic


def batch_classify(messages: List[Dict[str, Any]], *, use_llm: Optional[bool] = None) -> List[IntentResult]:
    """Classify a batch.

    Each message dict should contain at least 'text', and optionally
    'subject' and 'sender_email'. Returns one IntentResult per message,
    in the same order.
    """
    out: List[IntentResult] = []
    for m in messages:
        out.append(
            classify_reply(
                text=m.get("text") or m.get("body") or "",
                subject=m.get("subject"),
                sender_email=m.get("sender_email") or m.get("from"),
                use_llm=use_llm,
            )
        )
    return out


def is_high_intent(result: IntentResult) -> bool:
    """Convenience predicate for the escalation engine.

    A reply is "high intent" if it asks for a meeting, pricing, demo,
    or shows buying signals, with non-trivial confidence.
    """
    high = {INTENT_MEETING_REQ, INTENT_PRICING_REQ, INTENT_DEMO_REQ, INTENT_BUYING_SIGNAL, INTENT_POSITIVE}
    return result.intent in high and result.confidence >= 0.6


def suggested_action(intent: str) -> str:
    """One-line operator instruction per intent label."""
    return {
        INTENT_MEETING_REQ:   "Send calendar link IMMEDIATELY (SLA 15 min). Stop sequence. Escalate to H1.",
        INTENT_PRICING_REQ:   "Reply with pricing or call now. Stop sequence. Escalate to H1.",
        INTENT_DEMO_REQ:      "Schedule demo today. Stop sequence. Escalate to H1.",
        INTENT_POSITIVE:      "Personal reply within 1 hour. Stop sequence. Escalate to H2.",
        INTENT_BUYING_SIGNAL: "Personal reply, qualify timeline + budget. Pause sequence. Escalate to H2.",
        INTENT_OBJECTION:     "Pause sequence. Operator decides: address objection or move on.",
        INTENT_OOF:           "Continue sequence. Flag in queue, do nothing.",
        INTENT_BOUNCE:        "Mark email invalid in Apollo. Stop sequence. No escalation.",
        INTENT_NEGATIVE:      "Stop sequence. Mark Do Not Contact. No escalation.",
        INTENT_NEUTRAL:       "No action — continue sequence as normal.",
    }.get(intent, "Review manually.")


# ─── CLI self-test ───────────────────────────────────────────────────────────


def _self_test():
    """Smoke-test the heuristic layer with representative replies."""
    cases = [
        ("Yes, very interested. Can we schedule a meeting next week?", None, None, INTENT_MEETING_REQ),
        ("What's your pricing for 100 users?",                          None, None, INTENT_PRICING_REQ),
        ("Please remove me from your list. Do not contact again.",     None, None, INTENT_NEGATIVE),
        ("Out of office until April 25th. Will reply when back.",      "Auto-Reply", None, INTENT_OOF),
        ("",                                                            None, "mailer-daemon@example.com", INTENT_BOUNCE),
        ("delivery has failed permanently",                            "Undeliverable", None, INTENT_BOUNCE),
        ("Sounds good — happy to chat. Send me a calendar link.",      None, None, INTENT_MEETING_REQ),
        ("Can you show me a demo of how this works?",                  None, None, INTENT_DEMO_REQ),
        ("We're already working with another vendor for now.",         None, None, INTENT_OBJECTION),
        # Polite ack with no concrete commercial signal — heuristic correctly
        # returns neutral; the LLM layer would classify this as soft-positive.
        ("Thanks for reaching out, looking forward to learning more.", None, None, INTENT_NEUTRAL),
        ("We're evaluating vendors and have an active RFP.",           None, None, INTENT_BUYING_SIGNAL),
        ("",                                                            None, None, INTENT_NEUTRAL),
        ("مهتم جدا، فلنتحدث الأسبوع القادم في اجتماع",                 None, None, INTENT_MEETING_REQ),
        ("لست مهتم، الغي اشتراكي",                                     None, None, INTENT_NEGATIVE),
    ]

    print("=== Apollo Intent Classifier — Heuristic Self-Test ===")
    passed = 0
    failed = 0
    for body, subj, sender, expected in cases:
        r = classify_reply(body, subject=subj, sender_email=sender, use_llm=False)
        ok = (r.intent == expected)
        passed += int(ok)
        failed += int(not ok)
        status = "PASS" if ok else "FAIL"
        excerpt = (body or "")[:60]
        print(f"  [{status}] expected={expected:<18} got={r.intent:<18} conf={r.confidence:.2f}  '{excerpt}'")
        if not ok:
            print(f"           signals={r.signals_detected}")

    print(f"\n  {passed} passed / {failed} failed (total {len(cases)})")

    print("\n=== Action suggestions ===")
    for label in (INTENT_MEETING_REQ, INTENT_PRICING_REQ, INTENT_NEGATIVE, INTENT_OOF, INTENT_BOUNCE):
        print(f"  {label:<20} → {suggested_action(label)}")

    print("\n=== High-intent predicate sanity ===")
    samples = [
        "I'd like a demo next Tuesday.",
        "Out of office until April 25th",
        "What's your pricing?",
        "Please stop emailing me",
    ]
    for s in samples:
        r = classify_reply(s, use_llm=False)
        print(f"  high_intent={is_high_intent(r)!s:<5}  intent={r.intent:<18}  '{s}'")

    return failed == 0


if __name__ == "__main__":
    ok = _self_test()
    sys.exit(0 if ok else 1)
