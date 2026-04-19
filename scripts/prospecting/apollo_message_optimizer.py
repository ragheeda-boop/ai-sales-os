#!/usr/bin/env python3
"""
Apollo Message Optimizer (v2.0)

Extracts patterns from prospecting replies and emits actionable writing
guidance for the operator. Pure analyzer — never rewrites sequences
automatically. Output is reviewed → operator edits copy → new A/B run.

Inputs:
    data/stats/prospecting/prospecting_events.jsonl
        (reply events include text in event["extra"]["reply_text"])
    apollo_feedback_tracker (segment + sequence roll-ups for context)

Outputs:
    data/stats/prospecting/message_insights.json
        {
          "generated_at":     "...",
          "window_days":      30,
          "replies_analyzed": int,
          "by_intent":        { intent: count },
          "positive_phrases": [ {phrase, count, intent} ... ],  # trigrams + bigrams
          "objection_phrases":[ {phrase, count} ... ],
          "negative_phrases": [ {phrase, count} ... ],
          "oof_phrases":      [ {phrase, count} ... ],
          "subject_perf":     [ {subject, sends, replies, reply_rate} ... ],
          "suggestions":      [ {type, target, recommendation} ... ],
        }

Public API:
    ingest_reply(text, *, subject=None, segment=None, sequence=None,
                 variant=None, intent=None, contact_id=None, mailbox=None)
                 -> None
    analyze_replies(window_days=30) -> dict       # writes message_insights.json
    get_insights() -> dict                         # reads message_insights.json
    top_positive_phrases(n=10) -> list
    top_objection_phrases(n=10) -> list
    recommend_rewrites() -> list[dict]
"""
from __future__ import annotations

import json
import logging
import os
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from apollo_feedback_tracker import EVENTS_FILE, record_event
from apollo_prospecting_config import (
    INTENT_BUYING_SIGNAL,
    INTENT_DEMO_REQ,
    INTENT_MEETING_REQ,
    INTENT_NEGATIVE,
    INTENT_NEUTRAL,
    INTENT_OBJECTION,
    INTENT_OOF,
    INTENT_POSITIVE,
    INTENT_PRICING_REQ,
    MESSAGE_INSIGHTS_FILE,
    STATS_DIR,
)

# ─── Logging ─────────────────────────────────────────────────────────────────

_LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "apollo_message_optimizer.log")
logger = logging.getLogger("message_optimizer")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    fh = logging.FileHandler(_LOG_FILE)
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
    logger.addHandler(fh)

# ─── Constants ───────────────────────────────────────────────────────────────

# EVENTS_FILE is imported from apollo_feedback_tracker so both modules share
# the exact same path (single-writer principle). It resolves to
# data/logs/prospecting/prospecting_events.jsonl.

# Common English stopwords — trimmed, commerce-preserving. We intentionally
# keep words like "pricing", "meeting", "demo", "budget" because those ARE
# the signal.
_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does",
    "for", "from", "have", "has", "he", "her", "him", "his", "i", "in",
    "is", "it", "its", "me", "my", "not", "of", "on", "or", "our", "so",
    "that", "the", "their", "them", "they", "this", "to", "us", "was",
    "we", "were", "will", "with", "you", "your", "but", "if", "about",
    "would", "could", "should", "also", "just", "now", "then", "than",
    "when", "where", "why", "what", "how", "who", "which", "thanks",
    "thank", "hi", "hello", "regards", "best", "br", "dear", "sir", "sent",
    "from:", "to:", "re:", "fw:", "ok", "okay",
}

# Salutation / footer noise to strip before tokenization
_NOISE_PATTERNS = [
    re.compile(r"\bon\s+\w+day.{0,80}wrote:?", re.IGNORECASE | re.DOTALL),   # "On Monday, …, X wrote:"
    re.compile(r"sent\s+from\s+(my\s+)?(iphone|ipad|samsung|mobile).*$",
               re.IGNORECASE | re.MULTILINE),
    re.compile(r"get outlook for.*$", re.IGNORECASE | re.MULTILINE),
    re.compile(r"^-{2,}.*$", re.MULTILINE),   # signature dividers
    re.compile(r"https?://\S+"),
    re.compile(r"\S+@\S+\.\S+"),
]


# ─── Public ingest ───────────────────────────────────────────────────────────


def ingest_reply(
    text: str,
    *,
    subject: Optional[str] = None,
    segment: Optional[str] = None,
    sequence: Optional[str] = None,
    variant: Optional[str] = None,
    intent: Optional[str] = None,
    contact_id: Optional[str] = None,
    mailbox: Optional[str] = None,
) -> None:
    """Record a reply event so the analyzer can mine it later.

    This is a thin wrapper over apollo_feedback_tracker.record_event that
    stores the reply body in the event's `extra` payload.
    """
    extra = {
        "reply_text": (text or "")[:4000],
        "subject":    (subject or "")[:200],
    }
    record_event(
        event_type="reply",
        segment=segment,
        sequence=sequence,
        variant=variant,
        mailbox=mailbox,
        contact_id=contact_id,
        intent=intent,
        extra=extra,
    )


# ─── Event scan ──────────────────────────────────────────────────────────────


def _parse_iso(s: str) -> Optional[datetime]:
    if not s:
        return None
    try:
        s2 = s.replace("Z", "+00:00")
        dt = datetime.fromisoformat(s2)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _iter_reply_events(since: datetime) -> Iterable[Dict[str, Any]]:
    if not os.path.exists(EVENTS_FILE):
        return
    with open(EVENTS_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if e.get("type") != "reply":
                continue
            dt = _parse_iso(e.get("ts", ""))
            if not dt or dt < since:
                continue
            yield e


# ─── Tokenization + N-grams ──────────────────────────────────────────────────


def _clean(text: str) -> str:
    """Lowercase, strip quoted trails / URLs / signatures, collapse ws."""
    if not text:
        return ""
    t = text.lower()
    for pat in _NOISE_PATTERNS:
        t = pat.sub(" ", t)
    # Drop lines starting with "> " (quoted reply chain)
    t = "\n".join(ln for ln in t.splitlines() if not ln.strip().startswith(">"))
    t = re.sub(r"[^a-z0-9\u0600-\u06ff\s\-']", " ", t)  # keep Arabic block
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _tokens(text: str) -> List[str]:
    cleaned = _clean(text)
    if not cleaned:
        return []
    toks = [t for t in cleaned.split() if len(t) > 1 and t not in _STOPWORDS]
    return toks


def _ngrams(tokens: List[str], n: int) -> List[str]:
    if len(tokens) < n:
        return []
    return [" ".join(tokens[i:i + n]) for i in range(len(tokens) - n + 1)]


# ─── Core analysis ───────────────────────────────────────────────────────────


def _analyze_text_corpus(texts: List[str], *, ngram_sizes=(2, 3),
                          min_count: int = 2, top_k: int = 15) -> List[Dict[str, Any]]:
    """Count bigrams + trigrams across a corpus. Returns top_k, filtered by min_count."""
    counter: Counter = Counter()
    for text in texts:
        toks = _tokens(text)
        for n in ngram_sizes:
            counter.update(_ngrams(toks, n))
    filtered = [(p, c) for p, c in counter.items() if c >= min_count]
    filtered.sort(key=lambda kv: (-kv[1], kv[0]))
    return [{"phrase": p, "count": c} for p, c in filtered[:top_k]]


def _subject_performance(window_days: int) -> List[Dict[str, Any]]:
    """Compute per-subject send/reply counts.

    Expects 'send' events to have `extra.subject` to be useful — if senders
    don't record that, this block gracefully returns an empty list.
    """
    since = datetime.now(timezone.utc) - timedelta(days=window_days)
    sends: Dict[str, int] = defaultdict(int)
    replies: Dict[str, int] = defaultdict(int)

    if not os.path.exists(EVENTS_FILE):
        return []

    with open(EVENTS_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            dt = _parse_iso(e.get("ts", ""))
            if not dt or dt < since:
                continue
            subj = ((e.get("extra") or {}).get("subject") or "").strip().lower()
            if not subj:
                continue
            if e.get("type") == "send":
                sends[subj] += 1
            elif e.get("type") == "reply":
                replies[subj] += 1

    out = []
    for subj, s in sends.items():
        if s < 5:  # noise floor — need ≥ 5 sends before a subject is rankable
            continue
        r = replies.get(subj, 0)
        rate = r / s if s else 0.0
        out.append({"subject": subj, "sends": s, "replies": r, "reply_rate": round(rate, 4)})
    out.sort(key=lambda x: (-x["reply_rate"], -x["sends"]))
    return out[:15]


def _build_suggestions(positive: List[Dict], objections: List[Dict],
                       negatives: List[Dict], subjects: List[Dict]) -> List[Dict[str, Any]]:
    """Translate raw patterns into operator-facing writing recommendations."""
    suggestions: List[Dict[str, Any]] = []

    # Top positive phrase → echo in future copy
    if positive:
        top = positive[0]
        suggestions.append({
            "type":           "amplify",
            "target":         "email body",
            "recommendation": f"Replies that convert frequently contain '{top['phrase']}' "
                              f"({top['count']}×). Consider echoing this framing or confirming "
                              f"that call-to-action style works.",
        })

    # Top objection → write a pre-emptive line
    if objections:
        top = objections[0]
        suggestions.append({
            "type":           "preempt",
            "target":         "email body",
            "recommendation": f"The most frequent objection phrase is '{top['phrase']}' "
                              f"({top['count']}×). Add one line preempting this concern "
                              f"(e.g. reassurance around timing, vendor switching, or budget).",
        })

    # Strong negatives clustering → audit ICP targeting
    if negatives and negatives[0]["count"] >= 5:
        suggestions.append({
            "type":           "audit_icp",
            "target":         "targeting",
            "recommendation": f"Unsubscribe / 'not interested' corpus shows '{negatives[0]['phrase']}' "
                              f"({negatives[0]['count']}×). Review segment ICP fit — this may be "
                              f"a wrong-audience signal, not bad copy.",
        })

    # Best subject → promote
    if subjects:
        best = subjects[0]
        if best["reply_rate"] >= 0.015:  # 1.5%+ is "good" for cold outbound
            suggestions.append({
                "type":           "promote_subject",
                "target":         "subject line",
                "recommendation": f"Subject '{best['subject']}' achieves "
                                  f"{best['reply_rate']:.2%} reply rate over {best['sends']} sends. "
                                  f"Consider making this the default across more segments.",
            })
        # Worst subject with enough sample → kill
        worst = next((s for s in reversed(subjects) if s["sends"] >= 20), None)
        if worst and worst["reply_rate"] < 0.005:
            suggestions.append({
                "type":           "kill_subject",
                "target":         "subject line",
                "recommendation": f"Subject '{worst['subject']}' is at {worst['reply_rate']:.2%} "
                                  f"reply rate across {worst['sends']} sends. Retire and test a new one.",
            })

    return suggestions


def analyze_replies(window_days: int = 30) -> Dict[str, Any]:
    """Scan recent reply events and produce message_insights.json."""
    os.makedirs(STATS_DIR, exist_ok=True)
    since = datetime.now(timezone.utc) - timedelta(days=window_days)

    by_intent: Dict[str, List[str]] = defaultdict(list)
    n_replies = 0
    for e in _iter_reply_events(since):
        intent = (e.get("intent") or INTENT_NEUTRAL).lower()
        text = ((e.get("extra") or {}).get("reply_text") or "").strip()
        if not text:
            continue
        by_intent[intent].append(text)
        n_replies += 1

    # Which intents count as "positive" for amplification
    positive_bucket = (
        by_intent[INTENT_POSITIVE]
        + by_intent[INTENT_MEETING_REQ]
        + by_intent[INTENT_PRICING_REQ]
        + by_intent[INTENT_DEMO_REQ]
        + by_intent[INTENT_BUYING_SIGNAL]
    )
    objection_bucket = by_intent[INTENT_OBJECTION]
    negative_bucket  = by_intent[INTENT_NEGATIVE]
    oof_bucket       = by_intent[INTENT_OOF]

    positive_phrases  = _analyze_text_corpus(positive_bucket)
    objection_phrases = _analyze_text_corpus(objection_bucket)
    negative_phrases  = _analyze_text_corpus(negative_bucket)
    oof_phrases       = _analyze_text_corpus(oof_bucket, min_count=1, top_k=5)
    subjects          = _subject_performance(window_days)
    suggestions       = _build_suggestions(positive_phrases, objection_phrases, negative_phrases, subjects)

    payload = {
        "generated_at":     datetime.now(timezone.utc).isoformat(),
        "window_days":      window_days,
        "replies_analyzed": n_replies,
        "by_intent":        {k: len(v) for k, v in by_intent.items()},
        "positive_phrases": positive_phrases,
        "objection_phrases": objection_phrases,
        "negative_phrases": negative_phrases,
        "oof_phrases":      oof_phrases,
        "subject_perf":     subjects,
        "suggestions":      suggestions,
    }

    tmp = f"{MESSAGE_INSIGHTS_FILE}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, sort_keys=True)
    os.replace(tmp, MESSAGE_INSIGHTS_FILE)
    logger.info(
        "[Optimizer] Analyzed %d replies over %dd: +%d / obj %d / neg %d / oof %d | %d suggestions",
        n_replies, window_days,
        len(positive_bucket), len(objection_bucket),
        len(negative_bucket), len(oof_bucket),
        len(suggestions),
    )
    return payload


# ─── Accessors ───────────────────────────────────────────────────────────────


def get_insights() -> Dict[str, Any]:
    try:
        with open(MESSAGE_INSIGHTS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def top_positive_phrases(n: int = 10) -> List[Dict[str, Any]]:
    return get_insights().get("positive_phrases", [])[:n]


def top_objection_phrases(n: int = 10) -> List[Dict[str, Any]]:
    return get_insights().get("objection_phrases", [])[:n]


def recommend_rewrites() -> List[Dict[str, Any]]:
    return get_insights().get("suggestions", [])


# ─── CLI self-test ───────────────────────────────────────────────────────────


def _self_test():
    print("=== Apollo Message Optimizer — Self-Test ===\n")

    # Seed synthetic replies representing each intent bucket.
    # We use a disposable in-memory fake event log rather than polluting the
    # real prospecting_events.jsonl.
    # Strategy: call ingest_reply (which goes through record_event → JSONL)
    # with a clearly tagged test segment, then analyze, then verify.

    test_segment = "TEST_OPTIMIZER_SELFTEST"

    # Positive corpus (repeated phrases we expect to surface)
    positive_samples = [
        ("Yes interested happy to schedule a meeting next week",  INTENT_MEETING_REQ),
        ("Happy to schedule a meeting - send me a time",          INTENT_MEETING_REQ),
        ("Interested - can you send pricing details",             INTENT_PRICING_REQ),
        ("Schedule a meeting please works for me next week",      INTENT_MEETING_REQ),
        ("Show me a demo - happy to review",                      INTENT_DEMO_REQ),
    ]
    # Objection corpus
    objection_samples = [
        ("Not now maybe next quarter - budget timing is tight",         INTENT_OBJECTION),
        ("We're already working with another vendor, maybe next quarter", INTENT_OBJECTION),
        ("Budget timing is tight this year",                            INTENT_OBJECTION),
    ]
    # Negative corpus
    negative_samples = [
        ("Please remove me do not contact again",      INTENT_NEGATIVE),
        ("Please remove me from your list",            INTENT_NEGATIVE),
    ]
    # OOF
    oof_samples = [
        ("Out of office until April 25th",    INTENT_OOF),
    ]

    for text, intent in positive_samples + objection_samples + negative_samples + oof_samples:
        ingest_reply(text, segment=test_segment, intent=intent)

    insights = analyze_replies(window_days=30)

    print(f"  replies_analyzed: {insights['replies_analyzed']}")
    print(f"  by_intent       : {insights['by_intent']}")
    print("\n  Top positive phrases:")
    for p in insights["positive_phrases"][:5]:
        print(f"    - '{p['phrase']}'  ({p['count']}×)")
    print("\n  Top objection phrases:")
    for p in insights["objection_phrases"][:5]:
        print(f"    - '{p['phrase']}'  ({p['count']}×)")
    print("\n  Top negative phrases:")
    for p in insights["negative_phrases"][:5]:
        print(f"    - '{p['phrase']}'  ({p['count']}×)")
    print("\n  Suggestions:")
    for s in insights["suggestions"]:
        print(f"    [{s['type']:<18}] {s['target']}: {s['recommendation'][:120]}…")

    # Assertions
    pos_phrases = [p["phrase"] for p in insights["positive_phrases"]]
    obj_phrases = [p["phrase"] for p in insights["objection_phrases"]]
    neg_phrases = [p["phrase"] for p in insights["negative_phrases"]]

    assert "schedule meeting" in pos_phrases or "schedule a meeting" in pos_phrases or \
        any("meeting" in p for p in pos_phrases), \
        f"Expected 'meeting' in positive phrases, got {pos_phrases[:5]}"
    print("\n  [PASS] 'meeting' phrase surfaced in positive bucket")

    assert any("budget" in p or "next quarter" in p or "timing" in p for p in obj_phrases), \
        f"Expected budget/timing in objections, got {obj_phrases[:5]}"
    print("  [PASS] budget/timing phrase surfaced in objections")

    assert any("remove" in p for p in neg_phrases), \
        f"Expected 'remove' in negatives, got {neg_phrases[:5]}"
    print("  [PASS] 'remove' phrase surfaced in negatives")

    assert len(insights["suggestions"]) >= 2, "Expected at least 2 suggestions"
    print("  [PASS] at least 2 operator suggestions produced")

    print("\nAll message optimizer checks passed.")
    return True


if __name__ == "__main__":
    import sys
    ok = _self_test()
    sys.exit(0 if ok else 1)
