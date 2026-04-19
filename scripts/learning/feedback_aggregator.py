#!/usr/bin/env python3
"""
Feedback Aggregator — v1.0 — AI Sales OS Revenue Feedback Loop

Joins composition ledger events against Notion Contacts engagement fields
and rolls up performance stats by cell, proof, pain source, trigger source,
template, and language.

This is a READ-ONLY analytical layer. It never writes to Notion, never
writes to the proof library, and never writes to the pain hypothesis cache.
All writes are limited to `data/learning/last_feedback_report.json`.

Data flow:

    data/composition_ledger.jsonl   (what we composed)
                │
                ▼ latest_per_contact()   (dedupe to most recent render per contact)
                │
                ▼ _fetch_engagement()    (Notion Contacts DB — per-apollo-id query)
                │
                ▼ _classify_contact()    (two-layer positive-reply proxy)
                │
                ▼ _aggregate()           (group by cell/proof/pain/trigger/template/lang)
                │
                ▼ _apply_reporting_threshold()   (filter groups with < MIN_SAMPLES)
                │
                ▼ data/learning/last_feedback_report.json

Two-layer positive-reply proxy:

    Primary (stronger):
        AI Reply Status in {"Interested", "Soft Interest"}

    Fallback (use if primary field is empty):
        Meeting Booked = True
        OR Outreach Status in {"Meeting Booked", "Replied"}

The aggregator records which layer fired (primary vs fallback vs none) so
the applier can weight positive-reply rates by the proxy confidence.

Reporting threshold (MIN_SAMPLES_REPORTING):
    Groups with fewer samples than this are flagged `low_sample=true` and
    excluded from "top"/"bottom" rankings, but the raw counts are still
    reported so small segments are not invisible.

CLI:
    python learning/feedback_aggregator.py --days 30
    python learning/feedback_aggregator.py --days 30 --min-samples 20
    python learning/feedback_aggregator.py --fixture path/to/engagement.json
    python learning/feedback_aggregator.py --self-test
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

# ─── Path bootstrap so this file can be run as a script ──────────────────────
_HERE = Path(__file__).resolve()
REPO_DIR = _HERE.parent.parent.parent
SCRIPTS_DIR = _HERE.parent.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from learning.composition_ledger import (
    load_ledger,
    latest_per_contact,
)

# ─── Constants ────────────────────────────────────────────────────────────────

SCHEMA_VERSION = "1.0"
DEFAULT_DAYS = 30
MIN_SAMPLES_REPORTING = 15
# NOTE: applier threshold lives in feedback_applier.py (30).

REPORT_FILENAME = "last_feedback_report.json"
LEARNING_SUBDIR = Path("learning")

# Positive-reply classifier values (must match core/constants.py exactly — we
# duplicate the strings here to keep the aggregator self-contained and usable
# even when core.constants fails to import in a degraded environment)
AI_REPLY_POSITIVE_VALUES = {"Interested", "Soft Interest"}
AI_REPLY_NEGATIVE_VALUES = {"Soft Rejection", "Hard Rejection"}
OUTREACH_POSITIVE_VALUES = {"Meeting Booked", "Replied"}
OUTREACH_BOUNCED_VALUES = {"Bounced"}

# ─── Logger ───────────────────────────────────────────────────────────────────

logger = logging.getLogger("feedback_aggregator")
logger.setLevel(logging.INFO)
if not logger.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    logger.addHandler(_h)


# ─── Engagement loader (Notion-backed, pluggable for tests) ──────────────────


def _fetch_engagement_from_notion(apollo_contact_ids: list[str]) -> dict[str, dict]:
    """Query Notion Contacts DB for engagement fields for the given Apollo IDs.

    Returns {apollo_contact_id: {replied, email_opened, meeting_booked, bounced,
                                 outreach_status, ai_reply_status, ai_reply_confidence}}

    Missing contacts are simply absent from the result dict. Notion errors are
    logged and skipped — the aggregator continues with whatever engagement it
    could fetch.
    """
    try:
        from core.notion_helpers import NOTION_BASE_URL, notion_request, NOTION_DATABASE_ID_CONTACTS
    except Exception as e:
        logger.warning(f"Notion helpers unavailable: {e} — returning empty engagement")
        return {}
    from core.constants import (
        FIELD_APOLLO_CONTACT_ID, FIELD_REPLIED, FIELD_EMAIL_OPENED, FIELD_MEETING_BOOKED,
        FIELD_EMAIL_BOUNCED, FIELD_OUTREACH_STATUS, FIELD_AI_REPLY_STATUS,
        FIELD_AI_REPLY_CONFIDENCE, FIELD_EMAIL_OPEN_COUNT, FIELD_LAST_CONTACTED,
    )

    url = f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_CONTACTS}/query"
    out: dict[str, dict] = {}

    for apl_id in apollo_contact_ids:
        if not apl_id:
            continue
        payload = {
            "filter": {
                "property": FIELD_APOLLO_CONTACT_ID,
                "rich_text": {"equals": apl_id},
            },
            "page_size": 1,
        }
        try:
            resp = notion_request("POST", url, json=payload)
            if resp.status_code != 200:
                logger.debug(f"Notion query for {apl_id} returned {resp.status_code}")
                continue
            results = resp.json().get("results") or []
            if not results:
                continue
            props = results[0].get("properties", {})

            def _checkbox(name: str) -> bool:
                v = props.get(name, {})
                return bool(v.get("checkbox"))

            def _select(name: str) -> str:
                v = props.get(name, {}).get("select")
                return (v or {}).get("name") or ""

            def _number(name: str) -> int | None:
                v = props.get(name, {}).get("number")
                return v if isinstance(v, (int, float)) else None

            def _date(name: str) -> str | None:
                v = props.get(name, {}).get("date")
                return (v or {}).get("start") if v else None

            out[apl_id] = {
                "replied":             _checkbox(FIELD_REPLIED),
                "email_opened":        _checkbox(FIELD_EMAIL_OPENED),
                "meeting_booked":      _checkbox(FIELD_MEETING_BOOKED),
                "bounced":             _checkbox(FIELD_EMAIL_BOUNCED),
                "outreach_status":     _select(FIELD_OUTREACH_STATUS),
                "ai_reply_status":     _select(FIELD_AI_REPLY_STATUS),
                "ai_reply_confidence": _select(FIELD_AI_REPLY_CONFIDENCE),
                "email_open_count":    _number(FIELD_EMAIL_OPEN_COUNT),
                "last_contacted":      _date(FIELD_LAST_CONTACTED),
            }
        except Exception as e:
            logger.debug(f"fetch_engagement failed for {apl_id}: {e}")
            continue

    logger.info(f"Engagement fetched for {len(out)}/{len(apollo_contact_ids)} contacts from Notion")
    return out


def _fetch_engagement_from_fixture(path: Path | str) -> dict[str, dict]:
    """Load engagement from a JSON file. The fixture should be a dict
    {apollo_contact_id: {replied, meeting_booked, ...}} — same shape that
    _fetch_engagement_from_notion returns. Used by tests and dry-runs.
    """
    p = Path(path)
    if not p.exists():
        logger.warning(f"engagement fixture not found at {p}")
        return {}
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            logger.warning(f"engagement fixture at {p} is not a dict")
            return {}
        logger.info(f"engagement fixture loaded: {len(data)} contacts")
        return data
    except Exception as e:
        logger.warning(f"engagement fixture load failed at {p}: {e}")
        return {}


# ─── Classification ──────────────────────────────────────────────────────────


def _classify_contact(eng: dict | None) -> dict:
    """Return classification flags for one contact. Missing engagement → all
    False / layer='none'. Two-layer positive-reply proxy logic documented in
    module docstring."""
    eng = eng or {}
    replied      = bool(eng.get("replied")) or (eng.get("outreach_status") in {"Replied", "Meeting Booked"})
    meeting      = bool(eng.get("meeting_booked")) or eng.get("outreach_status") == "Meeting Booked"
    bounced      = bool(eng.get("bounced")) or eng.get("outreach_status") in OUTREACH_BOUNCED_VALUES
    email_opened = bool(eng.get("email_opened")) or (eng.get("email_open_count") or 0) >= 1

    ai_reply = (eng.get("ai_reply_status") or "").strip()

    # Two-layer positive-reply proxy
    # Primary: AI Reply Status
    if ai_reply in AI_REPLY_POSITIVE_VALUES:
        positive = True
        layer = "primary_ai_reply"
    elif ai_reply in AI_REPLY_NEGATIVE_VALUES:
        # Explicitly negative — do NOT fall through to fallback
        positive = False
        layer = "primary_ai_reply_negative"
    elif ai_reply == "Neutral":
        positive = False
        layer = "primary_ai_reply_neutral"
    else:
        # Primary field empty → fall back to Meeting Booked / Outreach Status
        if meeting:
            positive = True
            layer = "fallback_meeting_booked"
        elif eng.get("outreach_status") in OUTREACH_POSITIVE_VALUES:
            positive = True
            layer = "fallback_outreach_status"
        else:
            positive = False
            layer = "none"

    return {
        "replied":         bool(replied),
        "positive":        bool(positive),
        "meeting":         bool(meeting),
        "bounced":         bool(bounced),
        "email_opened":    bool(email_opened),
        "positive_layer":  layer,
        "has_engagement":  bool(eng),
    }


# ─── Aggregation ─────────────────────────────────────────────────────────────


def _empty_bucket() -> dict:
    return {
        "sample_size":            0,
        "replied":                0,
        "positive":               0,
        "meeting":                0,
        "bounced":                0,
        "email_opened":           0,
        "positive_primary":       0,   # positive flagged by primary AI reply layer
        "positive_fallback":      0,   # positive flagged by meeting/outreach fallback
        "has_engagement":         0,
    }


def _bump(bucket: dict, cls: dict) -> None:
    bucket["sample_size"]     += 1
    bucket["replied"]         += int(cls["replied"])
    bucket["positive"]        += int(cls["positive"])
    bucket["meeting"]         += int(cls["meeting"])
    bucket["bounced"]         += int(cls["bounced"])
    bucket["email_opened"]    += int(cls["email_opened"])
    bucket["has_engagement"]  += int(cls["has_engagement"])
    if cls["positive_layer"] == "primary_ai_reply":
        bucket["positive_primary"] += 1
    elif cls["positive_layer"] in ("fallback_meeting_booked", "fallback_outreach_status"):
        bucket["positive_fallback"] += 1


def _finalize_bucket(b: dict, min_samples: int) -> dict:
    n = b["sample_size"] or 0
    def _rate(c: int) -> float:
        return round((c / n) if n else 0.0, 4)
    out = {
        **b,
        "reply_rate":          _rate(b["replied"]),
        "positive_reply_rate": _rate(b["positive"]),
        "meeting_rate":        _rate(b["meeting"]),
        "bounce_rate":         _rate(b["bounced"]),
        "open_rate":           _rate(b["email_opened"]),
        "engagement_coverage": _rate(b["has_engagement"]),
        "low_sample":          n < min_samples,
        "min_samples_met":     n >= min_samples,
    }
    return out


def _aggregate(
    records: list[dict],
    engagement: dict[str, dict],
    min_samples: int,
) -> dict:
    """Per-dimension roll-ups. For each dimension, key=None is tracked under
    the '<none>' bucket so we see how often a token was unresolved."""
    dims: dict[str, dict[str, dict]] = {
        "by_cell":           {},
        "by_proof_id":       {},
        "by_pain_source":    {},
        "by_trigger_source": {},
        "by_template_id":    {},
        "by_language":       {},
        "by_status":         {},
        "by_tier":           {},
        "overall":           {"<all>": _empty_bucket()},
    }
    overall_classes = {
        "positive_layer_counts": {},
    }

    for r in records:
        apl_id = r.get("apollo_contact_id")
        eng = engagement.get(apl_id) if apl_id else None
        cls = _classify_contact(eng)

        # Track positive_layer distribution overall
        overall_classes["positive_layer_counts"][cls["positive_layer"]] = (
            overall_classes["positive_layer_counts"].get(cls["positive_layer"], 0) + 1
        )

        def _bump_dim(dim: str, key: Any) -> None:
            k = str(key) if key not in (None, "") else "<none>"
            dims[dim].setdefault(k, _empty_bucket())
            _bump(dims[dim][k], cls)

        _bump_dim("by_cell",           r.get("cell"))
        _bump_dim("by_proof_id",       r.get("proof_id"))
        _bump_dim("by_pain_source",    r.get("pain_source"))
        _bump_dim("by_trigger_source", r.get("trigger_source"))
        _bump_dim("by_template_id",    r.get("template_id"))
        _bump_dim("by_language",       r.get("language"))
        _bump_dim("by_status",         r.get("status"))
        _bump_dim("by_tier",           r.get("tier"))
        _bump(dims["overall"]["<all>"], cls)

    # Finalize: add rates per bucket
    finalized: dict[str, dict[str, dict]] = {}
    for dim, groups in dims.items():
        finalized[dim] = {
            k: _finalize_bucket(v, min_samples)
            for k, v in groups.items()
        }

    return {
        "dimensions":            finalized,
        "positive_layer_counts": overall_classes["positive_layer_counts"],
    }


# ─── Report writer ───────────────────────────────────────────────────────────


def _report_dir(base_dir: Path | str | None = None) -> Path:
    base = Path(base_dir) if base_dir else REPO_DIR / "data"
    return base / LEARNING_SUBDIR


def _report_path(base_dir: Path | str | None = None) -> Path:
    return _report_dir(base_dir) / REPORT_FILENAME


def _write_report(report: dict, base_dir: Path | str | None = None) -> Path:
    out_path = _report_path(base_dir)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    os.replace(tmp, out_path)
    return out_path


# ─── Public API ──────────────────────────────────────────────────────────────


def run_aggregation(
    days: int = DEFAULT_DAYS,
    min_samples: int = MIN_SAMPLES_REPORTING,
    *,
    include_archive: bool = False,
    engagement_loader: Callable[[list[str]], dict[str, dict]] | None = None,
    base_dir: Path | str | None = None,
    write: bool = True,
) -> dict:
    """Main entrypoint. Returns the full report dict; also writes it to
    `<base_dir>/learning/last_feedback_report.json` when write=True.

    Parameters:
        days:              lookback window for ledger records
        min_samples:       per-group reporting threshold (flags low_sample)
        include_archive:   also read data/learning/archive/*.jsonl.gz
        engagement_loader: optional callable for tests — defaults to Notion
        base_dir:          data dir root (for tests) — defaults to ./data
        write:             if False, return report dict without writing
    """
    since = datetime.now(timezone.utc) - timedelta(days=days)
    # Ledger lives under base_dir (if provided) else under data/
    ledger_base = base_dir if base_dir else None
    records = load_ledger(since=since, include_archive=include_archive, base_dir=ledger_base)

    # Attribute each contact to its most recent composition
    latest = latest_per_contact(records)
    unique_records = list(latest.values())
    apollo_ids = [r["apollo_contact_id"] for r in unique_records if r.get("apollo_contact_id")]

    # Load engagement (pluggable for tests)
    if engagement_loader is None:
        engagement_loader = _fetch_engagement_from_notion
    engagement = engagement_loader(apollo_ids) if apollo_ids else {}

    agg = _aggregate(unique_records, engagement, min_samples)

    # Top / bottom rankings (cells only — that's where the operator-level
    # decision happens; proofs/triggers get their own rankings in the reporter)
    cells = agg["dimensions"]["by_cell"]
    ranked_cells = [
        {"cell": k, **v}
        for k, v in cells.items()
        if v["min_samples_met"]
    ]
    ranked_cells.sort(key=lambda x: (x["positive_reply_rate"], x["reply_rate"]), reverse=True)
    top_cells    = ranked_cells[:5]
    bottom_cells = list(reversed(ranked_cells))[:5]

    report = {
        "schema_version":     SCHEMA_VERSION,
        "generated_at":       datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "lookback_days":      days,
        "min_samples_reporting": min_samples,
        "include_archive":    include_archive,
        "totals": {
            "ledger_records_in_window":    len(records),
            "unique_contacts":             len(unique_records),
            "contacts_with_engagement":    sum(1 for aid in apollo_ids if aid in engagement),
            "engagement_coverage_rate":    round(
                (sum(1 for aid in apollo_ids if aid in engagement) / len(apollo_ids))
                if apollo_ids else 0.0, 4),
            "positive_layer_counts":       agg["positive_layer_counts"],
        },
        "overall":            agg["dimensions"]["overall"]["<all>"],
        "by_cell":            agg["dimensions"]["by_cell"],
        "by_proof_id":        agg["dimensions"]["by_proof_id"],
        "by_pain_source":     agg["dimensions"]["by_pain_source"],
        "by_trigger_source":  agg["dimensions"]["by_trigger_source"],
        "by_template_id":     agg["dimensions"]["by_template_id"],
        "by_language":        agg["dimensions"]["by_language"],
        "by_status":          agg["dimensions"]["by_status"],
        "by_tier":            agg["dimensions"]["by_tier"],
        "rankings": {
            "top_cells":    top_cells,
            "bottom_cells": bottom_cells,
        },
    }

    if write:
        p = _write_report(report, base_dir=base_dir)
        logger.info(f"wrote feedback report: {p}")
    return report


# ─── Self-test ───────────────────────────────────────────────────────────────


def _self_test() -> int:
    failures: list[str] = []

    def expect(cond: bool, msg: str) -> None:
        if not cond:
            failures.append(msg)
            print(f"  FAIL — {msg}")
        else:
            print(f"  ok   — {msg}")

    # Use a temp base_dir so the ledger + report both land in isolation
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        # Seed a synthetic ledger with 3 cells × 6 contacts = 18 records
        from learning.composition_ledger import record_composition

        cells = [
            ("banking", "cfo"),
            ("banking", "legal"),
            ("retail",  "coo"),
        ]
        proofs = {"banking:cfo": "PP-001", "banking:legal": "PP-003", "retail:coo": "PP-002"}
        engagement_fixture: dict[str, dict] = {}

        for ind, role in cells:
            for i in range(6):
                apl = f"apl_{ind}_{role}_{i:02d}"
                summary = {
                    "status": "rendered" if i % 5 != 0 else "fallback_rendered",
                    "template_id": "cold_open__email__v1_with_proof",
                    "language": "ar" if i < 3 else "en",
                    "subject": "subj",
                    "body":    "body" * 50,
                    "warnings": [],
                    "blocked": None,
                    "token_sources": {
                        "trigger": "pain_hypothesis_why_now" if i < 3 else "industry_macro",
                        "pain":    "pain_hypothesis_persona" if i < 2 else "role_generic",
                        "impact":  f"impact_anchor:{role}",
                        "proof":   f"proof:{proofs[f'{ind}:{role}']}",
                        "cta":     "cta_rule:tier=P1:channel=email:intent=cold_open",
                    },
                    "role": role, "industry": ind, "cell": f"{ind}:{role}",
                    "arabic_eligible": True, "arabic_natural_lang": "ar",
                    "arabic_forced_to_en": False,
                }
                contact = {
                    "page_id": f"ntn_{apl}", "name": f"Person {i}",
                    "email": f"{apl}@example.com", "apollo_contact_id": apl,
                    "seniority": "C-Suite",
                }
                company = {
                    "name": f"Co {ind}", "industry": ind, "country": "Saudi Arabia",
                    "priority_tier": "P1", "notion_page_id": f"ntn_co_{ind}",
                }
                record_composition(summary, contact, company, "HOT", base_dir=base)

                # Build engagement fixture:
                # banking:cfo → strong (half positive via primary AI reply, half meetings)
                # banking:legal → replies but no positives (all Neutral AI reply)
                # retail:coo → all bounces
                if ind == "banking" and role == "cfo":
                    if i < 3:
                        engagement_fixture[apl] = {
                            "replied": True, "meeting_booked": False, "bounced": False,
                            "outreach_status": "Replied", "ai_reply_status": "Interested",
                            "email_opened": True, "email_open_count": 3,
                        }
                    else:
                        engagement_fixture[apl] = {
                            "replied": False, "meeting_booked": True, "bounced": False,
                            "outreach_status": "Meeting Booked", "ai_reply_status": "",
                            "email_opened": True, "email_open_count": 5,
                        }
                elif ind == "banking" and role == "legal":
                    engagement_fixture[apl] = {
                        "replied": True, "meeting_booked": False, "bounced": False,
                        "outreach_status": "Replied", "ai_reply_status": "Neutral",
                        "email_opened": True, "email_open_count": 1,
                    }
                elif ind == "retail" and role == "coo":
                    engagement_fixture[apl] = {
                        "replied": False, "meeting_booked": False, "bounced": True,
                        "outreach_status": "Bounced", "ai_reply_status": "",
                        "email_opened": False, "email_open_count": 0,
                    }

        print("\n[1/8] aggregator runs end-to-end with fixture loader")
        report = run_aggregation(
            days=30, min_samples=5,
            engagement_loader=lambda ids: {i: engagement_fixture[i] for i in ids if i in engagement_fixture},
            base_dir=base, write=True,
        )
        expect(isinstance(report, dict), "report is a dict")
        expect(report["schema_version"] == SCHEMA_VERSION, "schema_version stamped")
        expect(report["totals"]["unique_contacts"] == 18, f"18 unique contacts (got {report['totals']['unique_contacts']})")

        print("\n[2/8] engagement coverage")
        expect(report["totals"]["contacts_with_engagement"] == 18, "all 18 have engagement in fixture")
        expect(report["totals"]["engagement_coverage_rate"] == 1.0, "coverage rate = 1.0")

        print("\n[3/8] by_cell roll-up")
        by_cell = report["by_cell"]
        expect("banking:cfo" in by_cell, "banking:cfo present")
        expect(by_cell["banking:cfo"]["sample_size"] == 6, "banking:cfo = 6 samples")
        expect(by_cell["banking:cfo"]["positive_reply_rate"] == 1.0,
               f"banking:cfo all positive (got {by_cell['banking:cfo']['positive_reply_rate']})")
        expect(by_cell["banking:legal"]["positive_reply_rate"] == 0.0,
               "banking:legal = 0 positives (all Neutral AI reply)")
        expect(by_cell["banking:legal"]["reply_rate"] == 1.0,
               "banking:legal = 100% reply_rate (all Replied)")
        expect(by_cell["retail:coo"]["bounce_rate"] == 1.0,
               "retail:coo = 100% bounce rate")

        print("\n[4/8] two-layer positive proxy accounting")
        bcfo = by_cell["banking:cfo"]
        # First 3 via primary AI reply, next 3 via meeting fallback
        expect(bcfo["positive_primary"] == 3, f"banking:cfo primary_ai_reply count = 3 (got {bcfo['positive_primary']})")
        expect(bcfo["positive_fallback"] == 3, f"banking:cfo fallback count = 3 (got {bcfo['positive_fallback']})")

        print("\n[5/8] by_proof_id roll-up")
        by_proof = report["by_proof_id"]
        expect("PP-001" in by_proof and "PP-002" in by_proof and "PP-003" in by_proof,
               "all 3 proofs present")
        expect(by_proof["PP-001"]["positive_reply_rate"] == 1.0, "PP-001 = 100% positive")
        expect(by_proof["PP-002"]["bounce_rate"] == 1.0, "PP-002 = 100% bounce")
        expect(by_proof["PP-003"]["positive_reply_rate"] == 0.0, "PP-003 = 0% positive")

        print("\n[6/8] MIN_SAMPLES_REPORTING threshold flags low_sample groups")
        # Min is 5, each cell has 6 → none should be low_sample
        expect(all(not v["low_sample"] for v in by_cell.values()),
               "all cells meet threshold=5")
        # Now re-run with min=10 → all should be low_sample
        report2 = run_aggregation(
            days=30, min_samples=10,
            engagement_loader=lambda ids: {i: engagement_fixture[i] for i in ids if i in engagement_fixture},
            base_dir=base, write=False,
        )
        expect(all(v["low_sample"] for v in report2["by_cell"].values()),
               "all cells flagged low_sample at threshold=10")

        print("\n[7/8] rankings")
        rk = report["rankings"]
        expect(len(rk["top_cells"]) > 0, "top_cells non-empty")
        expect(rk["top_cells"][0]["cell"] == "banking:cfo",
               f"top cell is banking:cfo (got {rk['top_cells'][0]['cell']})")
        expect(rk["bottom_cells"][0]["cell"] in ("banking:legal", "retail:coo"),
               f"bottom cell is legal or coo (got {rk['bottom_cells'][0]['cell']})")

        print("\n[8/8] report file written")
        rp = _report_path(base)
        expect(rp.exists(), f"report written to {rp.name}")
        with open(rp, "r", encoding="utf-8") as f:
            on_disk = json.load(f)
        expect(on_disk["totals"]["unique_contacts"] == 18, "disk-read report matches")

        # Bonus: positive_layer_counts
        plc = report["totals"]["positive_layer_counts"]
        print(f"         positive_layer_counts = {plc}")
        expect(plc.get("primary_ai_reply", 0) == 3, f"3 primary AI reply positives (got {plc.get('primary_ai_reply', 0)})")
        expect(plc.get("fallback_meeting_booked", 0) == 3,
               f"3 fallback meeting positives (got {plc.get('fallback_meeting_booked', 0)})")

    print()
    if failures:
        print(f"SELF-TEST FAILED: {len(failures)} failure(s)")
        for f in failures:
            print(f"  - {f}")
        return 1
    print(f"SELF-TEST PASSED: all checks green")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="AI Sales OS — Feedback Aggregator v1.0")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS,
                        help=f"Lookback window in days (default {DEFAULT_DAYS})")
    parser.add_argument("--min-samples", type=int, default=MIN_SAMPLES_REPORTING,
                        help=f"Reporting threshold (default {MIN_SAMPLES_REPORTING})")
    parser.add_argument("--include-archive", action="store_true",
                        help="Include archived months from data/learning/archive/")
    parser.add_argument("--fixture", type=str, default=None,
                        help="Load engagement from a JSON fixture instead of Notion")
    parser.add_argument("--no-write", action="store_true",
                        help="Print the report to stdout without writing the JSON file")
    parser.add_argument("--self-test", action="store_true",
                        help="Run end-to-end self-test in tempdir")
    parser.add_argument("--base-dir", type=str, default=None,
                        help="Override project root. Ledger is read from <base>/data/"
                             " and the report is written to <base>/data/learning/.")
    args = parser.parse_args()

    if args.self_test:
        return _self_test()

    loader: Callable[[list[str]], dict[str, dict]] | None
    if args.fixture:
        fixture = _fetch_engagement_from_fixture(args.fixture)
        loader = lambda ids: {i: fixture[i] for i in ids if i in fixture}
    else:
        loader = _fetch_engagement_from_notion

    base_dir = None
    if args.base_dir:
        # Point aggregator at <base_dir>/data for both the ledger and the report.
        base_dir = str(Path(args.base_dir).resolve() / "data")

    report = run_aggregation(
        days=args.days,
        min_samples=args.min_samples,
        include_archive=args.include_archive,
        engagement_loader=loader,
        base_dir=base_dir,
        write=not args.no_write,
    )

    # Short operator-style summary
    tot = report["totals"]
    print(f"\n─── Feedback Report ───")
    print(f"  Lookback:           {report['lookback_days']} days")
    print(f"  Ledger records:     {tot['ledger_records_in_window']}")
    print(f"  Unique contacts:    {tot['unique_contacts']}")
    print(f"  Engagement coverage: {int(tot['engagement_coverage_rate']*100)}% "
          f"({tot['contacts_with_engagement']} of {tot['unique_contacts']})")
    ov = report["overall"]
    print(f"  Overall reply rate:   {int(ov['reply_rate']*100)}%")
    print(f"  Overall positive:     {int(ov['positive_reply_rate']*100)}%  "
          f"[primary={tot['positive_layer_counts'].get('primary_ai_reply', 0)}, "
          f"fallback_meeting={tot['positive_layer_counts'].get('fallback_meeting_booked', 0)}, "
          f"fallback_outreach={tot['positive_layer_counts'].get('fallback_outreach_status', 0)}]")
    print(f"  Overall meeting rate: {int(ov['meeting_rate']*100)}%")
    print(f"  Overall bounce rate:  {int(ov['bounce_rate']*100)}%")
    top = report["rankings"]["top_cells"][:3]
    if top:
        print(f"\n  Top cells:")
        for c in top:
            print(f"    {c['cell']:<25} n={c['sample_size']:<4} "
                  f"positive={int(c['positive_reply_rate']*100):>3}% "
                  f"reply={int(c['reply_rate']*100):>3}%")
    bot = report["rankings"]["bottom_cells"][:3]
    if bot:
        print(f"  Bottom cells:")
        for c in bot:
            print(f"    {c['cell']:<25} n={c['sample_size']:<4} "
                  f"positive={int(c['positive_reply_rate']*100):>3}% "
                  f"reply={int(c['reply_rate']*100):>3}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
