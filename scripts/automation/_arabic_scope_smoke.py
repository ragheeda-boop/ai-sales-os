#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Arabic Scope Policy v0.2 — Smoke Test Harness
===============================================

Synthetic, no-Notion / no-Apollo test for the Step 5 rollout.

Exercises `_compose_visibility()` in `auto_sequence.py` for:
  • 3 contacts matching the unlocked live cells (banking:cfo, banking:legal,
    retail:coo) with Arabic names so the composer's natural heuristic picks 'ar'
  • 2 out-of-scope controls:
      – Technology Sales Director (Arabic name, KSA)  → natural 'ar', forced 'en'
      – Financial Services CEO   (Arabic name, KSA)  → natural 'ar', forced 'en'

Aggregates the same `composer_stats["arabic_scope"]` shape that the real
enrollment loop builds, then prints the Step 5 coverage report.

No network. No writes. Safe to run standalone.
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict, List

# Make "automation" importable
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)  # scripts/
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# Import the pieces we need from auto_sequence
from automation import auto_sequence as seq  # noqa: E402


# ── Synthetic fixtures ──────────────────────────────────────────────────────

def _make_contact(name: str, title: str, seniority: str, company_id: str,
                  tier: str = "HOT", score: float = 82.0) -> Dict[str, Any]:
    """Match the internal contact shape used by the enrollment loop."""
    return {
        "apollo_contact_id": f"syn_{name.replace(' ', '_')}",
        "page_id":           f"syn_page_{name.replace(' ', '_')}",
        "name":              name,
        "title":             title,
        "seniority":         seniority,
        "email":             f"{name.lower().replace(' ', '.')}@example.com",
        "score":             score,
        "tier":              tier,
        "outreach_status":   "",
        "stage":             "",
        "do_not_call":       False,
        "company_ids":       [company_id],
        "has_ai_email":      False,
    }


def _make_company(pid: str, name: str, industry: str, employees: int,
                  country: str = "Saudi Arabia",
                  priority_tier: str = "P1") -> Dict[str, Any]:
    """Match the shape returned by preload_company_data()."""
    return {
        "ai_action_type":       "",
        "name":                 name,
        "industry":             industry,
        "employees":            employees,
        "country":              country,
        "priority_tier":        priority_tier,
        "headcount_growth_12m": 0.12,
        "notion_page_id":       pid,
    }


# Arabic names chosen so composer_resolve_language() picks 'ar' via the
# KSA + Arabic-char-in-name heuristic (no ambiguity).
FIXTURES: List[Dict[str, Any]] = [
    # ── Unlocked cells ──────────────────────────────────────────────────────
    {
        "label":   "banking:cfo  (in-scope)",
        "tier":    "HOT",
        "contact": _make_contact(
            name="محمد الشمري",
            title="Chief Financial Officer",
            seniority="C-Suite",
            company_id="co_alrajhi",
        ),
        "company": _make_company(
            pid="co_alrajhi",
            name="مصرف الراجحي",
            industry="Banking",
            employees=15000,
        ),
    },
    {
        "label":   "banking:legal (in-scope)",
        "tier":    "HOT",
        "contact": _make_contact(
            name="سارة القحطاني",
            title="General Counsel",
            seniority="VP",
            company_id="co_snb",
        ),
        "company": _make_company(
            pid="co_snb",
            name="البنك الأهلي السعودي",
            industry="Banking",
            employees=20000,
        ),
    },
    {
        "label":   "retail:coo  (in-scope)",
        "tier":    "HOT",
        "contact": _make_contact(
            name="عبدالله الغامدي",
            title="Chief Operating Officer",
            seniority="C-Suite",
            company_id="co_panda",
        ),
        "company": _make_company(
            pid="co_panda",
            name="أسواق بندة",
            industry="Retail",
            employees=12000,
        ),
    },
    # ── Out-of-scope controls ───────────────────────────────────────────────
    {
        "label":   "technology:sales (OUT of scope — should force EN)",
        "tier":    "WARM",
        "contact": _make_contact(
            name="خالد السبيعي",
            title="VP of Sales",
            seniority="VP",
            company_id="co_stc",
            tier="WARM", score=65.0,
        ),
        "company": _make_company(
            pid="co_stc",
            name="الاتصالات السعودية",
            industry="Technology",
            employees=25000,
            priority_tier="P2",
        ),
    },
    {
        "label":   "financial_services:ceo (OUT of scope — should force EN)",
        "tier":    "HOT",
        "contact": _make_contact(
            name="فيصل العتيبي",
            title="Chief Executive Officer",
            seniority="C-Suite",
            company_id="co_tadawul",
        ),
        "company": _make_company(
            pid="co_tadawul",
            name="تداول السعودية",
            industry="Financial Services",
            employees=8000,
        ),
    },
]


# ── Aggregator (mirrors the per-contact bookkeeping in auto_sequence) ──────

def _init_composer_stats() -> Dict[str, Any]:
    ar_cells = seq.ARABIC_ENABLED_CELLS
    return {
        "calls":             0,
        "rendered":          0,
        "fallback_rendered": 0,
        "blocked":           0,
        "errors":            0,
        "by_status":         {},
        "by_language":       {},
        "by_template":       {},
        "token_sources":     {"trigger": {}, "pain": {}, "impact": {}, "proof": {}, "cta": {}},
        "warnings_tally":    {"impact_missing": 0, "proof_missing": 0, "other": 0},
        "sample_rendered":   [],
        "arabic_scope": {
            "enabled_cells":        sorted(f"{i}:{r}" for (i, r) in ar_cells),
            "eligible_contacts":    0,
            "eligible_rendered_ar": 0,
            "eligible_rendered_en": 0,
            "forced_to_en":         0,
            "out_of_scope_total":   0,
            "by_cell": {
                f"{i}:{r}": {
                    "contacts": 0, "rendered_ar": 0, "rendered_en": 0,
                    "fallback_rendered": 0, "blocked": 0,
                    "warnings": {"impact_missing": 0, "proof_missing": 0},
                }
                for (i, r) in ar_cells
            },
            "ar_warnings_tally":  {"impact_missing": 0, "proof_missing": 0, "other": 0},
            "ar_token_sources":   {"trigger": {}, "pain": {}, "impact": {}, "proof": {}, "cta": {}},
            "sample_arabic_rendered": [],
        },
    }


def _record(composer_stats: Dict[str, Any], contact: Dict, cd: Dict, tier: str,
            summary: Dict) -> None:
    """Mirror the per-contact block in auto_sequence.main()."""
    composer_stats["calls"] += 1
    if summary is None:
        composer_stats["errors"] += 1
        return
    st = summary.get("status") or "unknown"
    composer_stats["by_status"][st] = composer_stats["by_status"].get(st, 0) + 1
    if st == "rendered":             composer_stats["rendered"] += 1
    elif st == "fallback_rendered":  composer_stats["fallback_rendered"] += 1
    elif st == "blocked":            composer_stats["blocked"] += 1

    lang = summary.get("language") or "?"
    composer_stats["by_language"][lang] = composer_stats["by_language"].get(lang, 0) + 1
    tpl = summary.get("template_id") or "?"
    composer_stats["by_template"][tpl] = composer_stats["by_template"].get(tpl, 0) + 1

    for tok, src in (summary.get("token_sources") or {}).items():
        if tok in composer_stats["token_sources"]:
            key = src or "<missing>"
            composer_stats["token_sources"][tok][key] = (
                composer_stats["token_sources"][tok].get(key, 0) + 1
            )
    for w in summary.get("warnings") or []:
        if w in composer_stats["warnings_tally"]:
            composer_stats["warnings_tally"][w] += 1
        else:
            composer_stats["warnings_tally"]["other"] += 1

    if (st in ("rendered", "fallback_rendered")
            and len(composer_stats["sample_rendered"]) < 3):
        composer_stats["sample_rendered"].append({
            "contact": contact.get("name"),
            "company": (cd or {}).get("name"),
            "tier":    tier,
            "language": summary.get("language"),
            "template_id": summary.get("template_id"),
            "subject": summary.get("subject"),
            "body":    summary.get("body"),
            "token_sources": summary.get("token_sources"),
            "warnings": summary.get("warnings"),
        })

    # ── Arabic Scope Policy — per-contact bookkeeping ─────────────────────
    ar_scope = composer_stats["arabic_scope"]
    cell = summary.get("cell") or f"{summary.get('industry')}:{summary.get('role')}"
    is_ar_eligible = bool(summary.get("arabic_eligible"))
    if is_ar_eligible:
        ar_scope["eligible_contacts"] += 1
        if lang == "ar":  ar_scope["eligible_rendered_ar"] += 1
        else:             ar_scope["eligible_rendered_en"] += 1
        if cell in ar_scope["by_cell"]:
            bc = ar_scope["by_cell"][cell]
            bc["contacts"] += 1
            if lang == "ar":  bc["rendered_ar"] += 1
            else:             bc["rendered_en"] += 1
            if st == "fallback_rendered":  bc["fallback_rendered"] += 1
            if st == "blocked":            bc["blocked"] += 1
            for w in summary.get("warnings") or []:
                if w in bc["warnings"]:  bc["warnings"][w] += 1
        if lang == "ar":
            for tok, src in (summary.get("token_sources") or {}).items():
                if tok in ar_scope["ar_token_sources"]:
                    key = src or "<missing>"
                    ar_scope["ar_token_sources"][tok][key] = (
                        ar_scope["ar_token_sources"][tok].get(key, 0) + 1
                    )
            for w in summary.get("warnings") or []:
                if w in ar_scope["ar_warnings_tally"]:
                    ar_scope["ar_warnings_tally"][w] += 1
                else:
                    ar_scope["ar_warnings_tally"]["other"] += 1
            if len(ar_scope["sample_arabic_rendered"]) < 3:
                ar_scope["sample_arabic_rendered"].append({
                    "contact":  contact.get("name"),
                    "company":  (cd or {}).get("name"),
                    "cell":     cell,
                    "tier":     tier,
                    "status":   st,
                    "template_id": summary.get("template_id"),
                    "subject":  summary.get("subject"),
                    "body":     summary.get("body"),
                    "token_sources": summary.get("token_sources"),
                    "warnings": summary.get("warnings"),
                })
    else:
        ar_scope["out_of_scope_total"] += 1
        if summary.get("arabic_forced_to_en"):
            ar_scope["forced_to_en"] += 1


# ── Report ──────────────────────────────────────────────────────────────────

def _print_report(composer_stats: Dict[str, Any]) -> None:
    ar = composer_stats["arabic_scope"]
    print()
    print("=" * 72)
    print("  STEP 5  —  Arabic Scope Policy v0.2 Coverage Report")
    print("=" * 72)

    print()
    print("Enabled cells (live proof + impact coverage):")
    for c in ar["enabled_cells"]:
        print(f"  • {c}")

    total = composer_stats["calls"]
    rendered = composer_stats["rendered"]
    fallback = composer_stats["fallback_rendered"]
    blocked  = composer_stats["blocked"]
    errors   = composer_stats["errors"]
    print()
    print("Overall composer outcomes:")
    print(f"  calls              : {total}")
    print(f"  rendered           : {rendered}")
    print(f"  fallback_rendered  : {fallback}")
    print(f"  blocked            : {blocked}")
    print(f"  errors             : {errors}")
    fallback_rate = (fallback / total * 100) if total else 0.0
    block_rate    = (blocked  / total * 100) if total else 0.0
    print(f"  fallback rate      : {fallback_rate:5.1f}%")
    print(f"  block rate         : {block_rate:5.1f}%")
    print(f"  by_language        : {dict(composer_stats['by_language'])}")

    print()
    print("Arabic coverage (scope-gated):")
    elig = ar["eligible_contacts"]
    rend_ar = ar["eligible_rendered_ar"]
    rend_en = ar["eligible_rendered_en"]
    forced  = ar["forced_to_en"]
    oos     = ar["out_of_scope_total"]
    ar_quality = (rend_ar / elig * 100) if elig else 0.0
    print(f"  eligible_contacts  : {elig}")
    print(f"  rendered_ar        : {rend_ar}   ({ar_quality:5.1f}% of eligible)")
    print(f"  rendered_en        : {rend_en}   (eligible but Arabic not triggered)")
    print(f"  out_of_scope_total : {oos}")
    print(f"  forced_to_en       : {forced}    (OUT-of-scope contacts whose natural lang was 'ar')")

    print()
    print("Per-cell readiness:")
    print(f"  {'cell':<28}  {'contacts':>8}  {'ar':>4}  {'en':>4}  {'fallback':>8}  {'blocked':>7}  {'ar_warnings':>14}")
    for cell in ar["enabled_cells"]:
        bc = ar["by_cell"].get(cell, {})
        warns = bc.get("warnings", {}) or {}
        wstr = ",".join(f"{k[:6]}:{v}" for k, v in warns.items() if v)
        print(
            f"  {cell:<28}  {bc.get('contacts',0):>8}  "
            f"{bc.get('rendered_ar',0):>4}  {bc.get('rendered_en',0):>4}  "
            f"{bc.get('fallback_rendered',0):>8}  {bc.get('blocked',0):>7}  "
            f"{wstr or '—':>14}"
        )

    print()
    print("Arabic token resolution (ar-language renders only):")
    for tok in ("trigger", "pain", "impact", "proof", "cta"):
        dist = ar["ar_token_sources"].get(tok, {})
        if not dist:
            print(f"  {tok:<8} : (no Arabic renders)")
            continue
        parts = ", ".join(f"{k}={v}" for k, v in sorted(dist.items(), key=lambda kv: -kv[1]))
        print(f"  {tok:<8} : {parts}")

    print()
    print("Arabic warnings tally:")
    print(f"  {ar['ar_warnings_tally']}")

    if ar["sample_arabic_rendered"]:
        print()
        print("Arabic render samples (first 3):")
        for i, s in enumerate(ar["sample_arabic_rendered"], 1):
            print(f"  — sample {i} [{s['cell']}] — {s['contact']} @ {s['company']}")
            print(f"      status      : {s['status']}")
            print(f"      template_id : {s['template_id']}")
            print(f"      subject     : {s.get('subject')!r}")
            body = (s.get("body") or "").strip()
            if len(body) > 260:
                body = body[:260] + " …"
            print(f"      body        : {body}")
            print(f"      tokens      : {s.get('token_sources')}")
            if s.get("warnings"):
                print(f"      warnings    : {s.get('warnings')}")
            print()

    # Readiness verdict per cell
    print("Segment-level readiness verdict:")
    for cell in ar["enabled_cells"]:
        bc = ar["by_cell"].get(cell, {})
        contacts = bc.get("contacts", 0)
        ok = (contacts > 0 and bc.get("rendered_ar", 0) > 0 and bc.get("blocked", 0) == 0
              and all(v == 0 for v in (bc.get("warnings") or {}).values()))
        verdict = "READY" if ok else ("PARTIAL" if contacts else "NO DATA")
        print(f"  {cell:<28} → {verdict}")
    print("=" * 72)


# ── Main ────────────────────────────────────────────────────────────────────

def main() -> int:
    if not getattr(seq, "COMPOSER_AVAILABLE", False) or seq.composer_compose is None:
        print("Composer not available — cannot run smoke test.", file=sys.stderr)
        return 2

    stats = _init_composer_stats()
    print(f"Enabled cells: {sorted(f'{i}:{r}' for (i, r) in seq.ARABIC_ENABLED_CELLS)}")
    print(f"Running {len(FIXTURES)} synthetic contacts through _compose_visibility() …\n")

    for fx in FIXTURES:
        contact = fx["contact"]
        cd      = fx["company"]
        tier    = fx["tier"]
        summary = seq._compose_visibility(contact, cd, tier)
        _record(stats, contact, cd, tier, summary)

        # Per-fixture one-line diagnostic
        if summary is None:
            print(f"  [ERROR] {fx['label']}: composer returned None")
            continue
        print(
            f"  [{summary.get('status'):<18}] {fx['label']:<48} "
            f"cell={summary.get('cell'):<28} "
            f"lang={summary.get('language')}  "
            f"ar_elig={summary.get('arabic_eligible')}  "
            f"forced_en={summary.get('arabic_forced_to_en')}  "
            f"tpl={summary.get('template_id')}"
        )
        if summary.get("warnings"):
            print(f"           warnings: {summary.get('warnings')}")

    _print_report(stats)

    # Also emit the raw arabic_scope block as JSON so it's copy-pastable
    print()
    print("Raw arabic_scope block (JSON):")
    print(json.dumps(stats["arabic_scope"], ensure_ascii=False, indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
