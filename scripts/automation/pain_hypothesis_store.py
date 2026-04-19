#!/usr/bin/env python3
"""
Pain Hypothesis Store — v0.1 — AI Sales OS

A thin file-backed store for Pain Hypothesis objects. The composer reads from
here whenever a hypothesis is not passed in explicitly (see
docs/architecture/PAIN_HYPOTHESIS_INTEGRATION.md for the full contract).

Canonical location: data/cache/pain_hypothesis/<company_notion_id>.json

Invariants:
  - One file per company (keyed by Notion company page_id)
  - Schema v1.0 (see PAIN_HYPOTHESIS_INTEGRATION.md)
  - Atomic writes (tmp + os.replace) so partial writes never corrupt cache
  - `disqualify: true` is a hard veto — message_composer blocks immediately
  - `anti_icp_risk.flag: true` is advisory — messaging continues with warning

Intended callers:
  - scripts/orchestration/muhide_pain_hypothesis.py (the generator; not in pipeline yet)
  - scripts/automation/message_composer.py (read-only consumer via _load_pain_hypothesis_from_cache)
  - CLI (--put, --get, --list, --seed) for manual authoring until the generator is wired

Usage:
    # Read a hypothesis
    python automation/pain_hypothesis_store.py --get <company_id>

    # List all cached hypotheses
    python automation/pain_hypothesis_store.py --list

    # Author a hypothesis from a JSON file
    python automation/pain_hypothesis_store.py --put <company_id> --from path/to/hyp.json

    # Seed a known-good sample hypothesis (for composer wiring validation)
    python automation/pain_hypothesis_store.py --seed
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MODULE_DIR = Path(__file__).resolve().parent
REPO_DIR = MODULE_DIR.parent.parent
CACHE_DIR = REPO_DIR / "data" / "cache" / "pain_hypothesis"
SCHEMA_VERSION = "1.0"

logger = logging.getLogger("pain_hypothesis_store")
logger.setLevel(logging.INFO)
if not logger.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    logger.addHandler(_h)


# ─────────────────────────────────────────────────────────────────────────────
# SCHEMA VALIDATION
# ─────────────────────────────────────────────────────────────────────────────

REQUIRED_TOP_LEVEL = {
    "schema_version",
    "account_pain",
    "pain_pillars",
    "personas",
    "anti_icp_risk",
    "disqualify",
}

VALID_ANGLES = {
    "control", "clarity", "enforceability",
    "risk", "cash", "scale", "compliance", "governance",
}

VALID_PERSONAS = {"ceo", "cfo", "sales", "legal"}


def validate_hypothesis(h: dict) -> tuple[bool, list]:
    """Returns (ok, errors_list). Does not mutate h."""
    errors: list = []
    if not isinstance(h, dict):
        return False, ["hypothesis must be an object"]
    missing = REQUIRED_TOP_LEVEL - set(h.keys())
    if missing:
        errors.append(f"missing_top_level_keys:{sorted(missing)}")
    ap = h.get("account_pain") or {}
    if not isinstance(ap, dict) or not ap.get("summary"):
        errors.append("account_pain.summary required")
    if ap.get("primary_angle") and ap["primary_angle"] not in VALID_ANGLES:
        errors.append(f"account_pain.primary_angle not in {sorted(VALID_ANGLES)}")
    pillars = h.get("pain_pillars") or []
    if not isinstance(pillars, list) or len(pillars) == 0:
        errors.append("pain_pillars must be a non-empty list")
    personas = h.get("personas") or {}
    if not isinstance(personas, dict):
        errors.append("personas must be an object")
    else:
        for role, spec in personas.items():
            if role not in VALID_PERSONAS:
                errors.append(f"personas.{role}: unknown role (expected one of {sorted(VALID_PERSONAS)})")
            if not isinstance(spec, dict) or not spec.get("pain"):
                errors.append(f"personas.{role}.pain required")
    ai = h.get("anti_icp_risk") or {}
    if not isinstance(ai, dict) or "flag" not in ai:
        errors.append("anti_icp_risk.flag required (bool)")
    if not isinstance(h.get("disqualify"), bool):
        errors.append("disqualify must be a boolean")
    if h.get("disqualify") is True and not h.get("disqualify_reason"):
        errors.append("disqualify=true requires disqualify_reason")
    return len(errors) == 0, errors


# ─────────────────────────────────────────────────────────────────────────────
# READ / WRITE
# ─────────────────────────────────────────────────────────────────────────────

def _path_for(company_id: str) -> Path:
    return CACHE_DIR / f"{company_id}.json"


def get_hypothesis(company_id: str) -> dict | None:
    p = _path_for(company_id)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        logger.warning(f"Failed to read hypothesis for {company_id}: {e}")
        return None


def put_hypothesis(company_id: str, hypothesis: dict, *, validate: bool = True) -> tuple[bool, list]:
    """Atomic write. Returns (ok, errors)."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    hyp = dict(hypothesis)  # shallow copy
    hyp.setdefault("schema_version", SCHEMA_VERSION)
    hyp.setdefault("generated_at", datetime.now(timezone.utc).isoformat())
    hyp["company_notion_id"] = company_id
    if validate:
        ok, errs = validate_hypothesis(hyp)
        if not ok:
            return False, errs
    p = _path_for(company_id)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(hyp, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)
    logger.info(f"Hypothesis written: {p}")
    return True, []


def list_hypotheses() -> list[dict]:
    """Returns summary dicts for every cached hypothesis."""
    if not CACHE_DIR.exists():
        return []
    out = []
    for fp in sorted(CACHE_DIR.glob("*.json")):
        try:
            h = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:
            continue
        ap = h.get("account_pain") or {}
        out.append({
            "company_id": fp.stem,
            "summary": (ap.get("summary") or "")[:80],
            "primary_angle": ap.get("primary_angle"),
            "primary_persona": h.get("primary_persona"),
            "disqualify": bool(h.get("disqualify")),
            "anti_icp_risk": bool((h.get("anti_icp_risk") or {}).get("flag")),
            "generated_at": h.get("generated_at"),
            "confidence": (ap.get("confidence")),
        })
    return out


# ─────────────────────────────────────────────────────────────────────────────
# SEED — sample hypothesis for composer wiring validation
# ─────────────────────────────────────────────────────────────────────────────

SEED_COMPANY_ID = "seed-banking-cfo-ksa-001"

SEED_HYPOTHESIS = {
    "schema_version": "1.0",
    "generated_at": "2026-04-19T00:00:00+00:00",
    "company_notion_id": SEED_COMPANY_ID,
    "account_pain": {
        "summary": "Manual reconciliation of trade and payment data is the dominant operational tax on the finance organization.",
        "primary_angle": "control",
        "confidence": 0.78,
    },
    "why_now": "New KSA real-time trade-reporting requirement (Q1 2026) combined with finance headcount growth above 15% YoY.",
    "opening_hook": "Saudi auditors tightened real-time trade-reporting requirements in Q1 2026.",
    "pain_pillars": [
        {
            "name": "Reconciliation drag",
            "evidence": "Public job postings indicate sustained hiring for manual reconciliation roles despite digital-transformation messaging.",
            "angle": "control",
        },
        {
            "name": "Close-cycle elongation",
            "evidence": "Industry benchmarks show KSA Tier-1 banks running 9-12 day month-end close vs. global peer of 4-6 days.",
            "angle": "clarity",
        },
    ],
    "personas": {
        "cfo": {
            "pain": "Teams like yours still reconcile trade and payment data in spreadsheets, so month-end close slips four to six days.",
            "language": {
                "en": "Teams like yours still reconcile trade and payment data in spreadsheets, so month-end close slips four to six days.",
                "ar": "الفرق المماثلة لفريقك ما زالت تطابق بيانات التجارة والدفع يدوياً، فيؤخر ذلك إقفال الشهر أربعة إلى ستة أيام.",
            },
        },
        "ceo": {
            "pain": "Operational drag in finance gets read by the board as strategic drift in the second half of the year.",
            "language": {
                "en": "Operational drag in finance gets read by the board as strategic drift in the second half of the year.",
                "ar": "يُقرأ الجمود التشغيلي في الإدارة المالية لدى المجلس على أنه انحراف استراتيجي في النصف الثاني من العام.",
            },
        },
        "legal": {
            "pain": "Trade-document workflows split across email and ERP exports leave enforceability gaps that surface only during a dispute.",
            "language": {
                "en": "Trade-document workflows split across email and ERP exports leave enforceability gaps that surface only during a dispute.",
                "ar": "تترك مستندات التجارة الموزعة بين البريد الإلكتروني وتصديرات الأنظمة فجوات في قابلية التنفيذ لا تظهر إلا أثناء النزاع.",
            },
        },
    },
    "primary_persona": "cfo",
    "anti_icp_risk": {
        "flag": False,
        "reason": None,
    },
    "disqualify": False,
    "disqualify_reason": None,
    "tags": ["banking", "ksa", "tier_1", "doctrine_seed"],
    "source": "doctrine_muhide_gtm:2026-04-19 (seed for composer wiring validation; regenerate once muhide_pain_hypothesis.py runs against real Notion page)",
}


def seed_sample() -> tuple[str, bool, list]:
    ok, errs = put_hypothesis(SEED_COMPANY_ID, SEED_HYPOTHESIS)
    return SEED_COMPANY_ID, ok, errs


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser(description="Pain Hypothesis Store v0.1")
    ap.add_argument("--get", metavar="COMPANY_ID", help="Print the hypothesis for COMPANY_ID")
    ap.add_argument("--put", metavar="COMPANY_ID", help="Write a hypothesis for COMPANY_ID (requires --from)")
    ap.add_argument("--from", dest="from_file", metavar="PATH", help="JSON file containing the hypothesis body")
    ap.add_argument("--list", action="store_true", help="List all cached hypotheses")
    ap.add_argument("--seed", action="store_true", help="Write the built-in doctrine seed hypothesis")
    ap.add_argument("--validate", metavar="PATH", help="Validate a hypothesis JSON file without writing")
    args = ap.parse_args()

    if args.list:
        rows = list_hypotheses()
        if not rows:
            print("(no hypotheses cached)")
            return 0
        for r in rows:
            flags = []
            if r["disqualify"]:       flags.append("DISQUALIFY")
            if r["anti_icp_risk"]:    flags.append("anti-icp")
            flag_str = f" [{','.join(flags)}]" if flags else ""
            conf = f" conf={r['confidence']}" if r["confidence"] is not None else ""
            print(f"  {r['company_id']:40} {r['primary_angle'] or '-':15} {r['primary_persona'] or '-':8}{conf}{flag_str}")
            print(f"    summary: {r['summary']}...")
        return 0

    if args.seed:
        cid, ok, errs = seed_sample()
        if ok:
            print(f"Seeded {cid}")
            return 0
        print(f"Seed failed: {errs}")
        return 1

    if args.get:
        h = get_hypothesis(args.get)
        if h is None:
            print(f"Not found: {args.get}")
            return 1
        print(json.dumps(h, indent=2, ensure_ascii=False))
        return 0

    if args.put:
        if not args.from_file:
            print("--put requires --from <path>")
            return 2
        body = json.loads(Path(args.from_file).read_text(encoding="utf-8"))
        ok, errs = put_hypothesis(args.put, body)
        if ok:
            print(f"Wrote {args.put}")
            return 0
        print(f"Validation failed: {errs}")
        return 1

    if args.validate:
        body = json.loads(Path(args.validate).read_text(encoding="utf-8"))
        ok, errs = validate_hypothesis(body)
        if ok:
            print("valid")
            return 0
        print("invalid:")
        for e in errs:
            print(f"  - {e}")
        return 1

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
