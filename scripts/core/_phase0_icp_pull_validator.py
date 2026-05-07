"""
Phase 0 (P0-1) — ICP Pull Validator
====================================

Read-only Apollo probe that exercises the new request-level ICP filter and
reports match-rate. DOES NOT write to Notion. DOES NOT mutate any state.

The validator:
  1. Activates the ICP filter (set_icp_filter).
  2. Calls `contacts/search` and `accounts/search` with a small page_size so
     the run finishes in <60s even in dry-run mode.
  3. For every returned contact/account, checks whether each ICP dimension
     matches:
        • country  = Saudi Arabia
        • industry ∈ ICP_PULL_MATCH_INDUSTRIES
        • seniority ∈ ICP_PULL_MATCH_SENIORITIES  (contacts only)
        • employees ∈ [50, 5000]
  4. Prints a PASS/FAIL gate line for G1 (≥ICP_PULL_MIN_MATCH_RATE).

Usage:
    python3 core/_phase0_icp_pull_validator.py
    python3 core/_phase0_icp_pull_validator.py --limit 100
    python3 core/_phase0_icp_pull_validator.py --no-filter    # control run
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Dict, List, Tuple

# Ensure script dir is on path so `from constants import ...` works.
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

# daily_sync needs its parent on the path too (for `governance.ingestion_gate`).
PARENT_DIR = os.path.dirname(SCRIPT_DIR)
if PARENT_DIR not in sys.path:
    sys.path.insert(0, PARENT_DIR)

import requests
from dotenv import load_dotenv

load_dotenv(os.path.join(PARENT_DIR, ".env"))

from constants import (
    ICP_PULL_COUNTRIES,
    ICP_PULL_INDUSTRIES,
    ICP_PULL_INDUSTRIES_ADJACENT,
    ICP_PULL_SENIORITIES,
    ICP_PULL_EMPLOYEE_RANGES,
    ICP_PULL_MATCH_INDUSTRIES,
    ICP_PULL_MATCH_SENIORITIES,
    ICP_PULL_MIN_MATCH_RATE,
)

APOLLO_API_KEY = os.getenv("APOLLO_API_KEY")
APOLLO_BASE_URL = "https://api.apollo.io/v1"


# ─── Minimal Apollo caller (standalone — no daily_sync dep) ──────────────────

def apollo_post(endpoint: str, body: Dict) -> Dict:
    url = f"{APOLLO_BASE_URL}/{endpoint}"
    headers = {
        "accept": "application/json",
        "Cache-Control": "no-cache",
        "Content-Type": "application/json",
        "X-Api-Key": APOLLO_API_KEY,
    }
    for attempt in range(3):
        try:
            r = requests.post(url, headers=headers, json=body, timeout=60)
            if r.status_code == 429:
                wait = 2 ** attempt
                print(f"  [rate-limit] sleeping {wait}s", file=sys.stderr)
                time.sleep(wait)
                continue
            r.raise_for_status()
            return r.json()
        except requests.RequestException as e:
            if attempt == 2:
                raise
            print(f"  [retry {attempt+1}] {e}", file=sys.stderr)
            time.sleep(2 ** attempt)
    return {}


def build_icp_body(record_key: str, include_adjacent: bool) -> Dict:
    """Return Apollo filter body matching the Phase 0 pull spec."""
    industries = list(ICP_PULL_INDUSTRIES) + (
        list(ICP_PULL_INDUSTRIES_ADJACENT) if include_adjacent else []
    )
    body = {
        "organization_locations": list(ICP_PULL_COUNTRIES),
        "organization_industries": industries,
        "organization_num_employees_ranges": list(ICP_PULL_EMPLOYEE_RANGES),
    }
    if record_key == "contacts":
        body["person_locations"] = list(ICP_PULL_COUNTRIES)
        body["person_seniorities"] = list(ICP_PULL_SENIORITIES)
    return body


# ─── Match classifier per record ─────────────────────────────────────────────
#
# IMPORTANT: Apollo's `contacts/search` and `accounts/search` endpoints STRIP
# firmographic fields (industry, estimated_num_employees, seniority) from
# their responses by design — they route you to enrichment endpoints for
# those. So we extract what IS available:
#   • country ← contact.country / contact.account.country / account.country
#   • seniority ← contact.seniority (often None) + title keyword inference
#   • org name/domain ← contact.account.name + account.name  (for spot-check)
# industry/employees are NOT reliably available in search responses, so we
# report them separately as "unknown in search response" rather than a false
# 0% match rate.

SENIOR_TITLE_KEYWORDS = {
    "ceo", "cfo", "coo", "cto", "cio", "cmo", "cro", "ciso",
    "chief", "president", "vp", "vice president", "svp", "evp",
    "director", "head of", "managing director", "general manager",
    "owner", "founder", "partner", "md",
}

MEDICAL_DOMAIN_HINTS = {"med", "medical", "hospital", "health", "clinic",
                        "pharma", "diagnos", "dental", "dent", "surg",
                        "doctor", "dr-", "ksama", "lab"}
CONSTRUCTION_DOMAIN_HINTS = {"contract", "construction", "build", "engineer",
                              "develop", "archit", "materials", "concrete",
                              "steel", "alumin", "metal", "industr", "factory",
                              "plast", "cement", "pipe", "iron", "glass",
                              "marine", "tamir", "tmco", "emar", "enjaz",
                              "bina", "aqar"}

MEDICAL_NAME_HINTS = {"medical", "hospital", "health", "clinic", "pharma",
                       "dental", "dentist", "diagnos", "polyclinic",
                       "surgical", "surg ", "doctor", "laboratories", "lab ",
                       "طب", "صحة", "مستشفى", "عيادة", "صيدل", "اسنان", "أسنان"}
CONSTRUCTION_NAME_HINTS = {"construction", "contract", "engineer", "build",
                            "building", "materials", "cement", "concrete",
                            "develop", "steel", "aluminium", "aluminum",
                            "metal", "industr", "industries", "factory",
                            "plast", "pipes", "piping", "iron", "glass",
                            "marine", "electromech", "emar", "tameer",
                            "enjaz",
                            "مقاول", "بناء", "هندس", "عقار", "مواد",
                            "حديد", "اسمنت", "تعمير", "صناع", "مصنع"}


def contact_country(c: Dict) -> str:
    # Apollo returns country at top level OR nested under account
    acct = c.get("account") or {}
    return (c.get("country") or acct.get("country") or "").lower().strip()


def contact_seniority(c: Dict) -> str:
    """Return seniority — prefer explicit field, fallback to title keyword."""
    sen = (c.get("seniority") or "").lower().strip()
    if sen:
        return sen
    # Fallback: infer from title
    title = (c.get("title") or "").lower()
    if not title:
        return ""
    for kw in SENIOR_TITLE_KEYWORDS:
        if kw in title:
            # Normalize to one of Apollo's seniority tokens
            if kw in ("ceo", "cfo", "coo", "cto", "cio", "cmo", "cro", "ciso", "chief"):
                return "c_suite"
            if kw in ("vp", "vice president", "svp", "evp"):
                return "vp"
            if kw in ("director", "head of", "md"):
                return "director"
            if kw in ("managing director", "general manager"):
                return "director"
            if kw in ("owner", "founder", "partner", "president"):
                return kw if kw != "president" else "c_suite"
    return ""


def contact_org_name(c: Dict) -> str:
    acct = c.get("account") or {}
    return (c.get("organization_name") or acct.get("name") or "").strip()


def contact_org_domain(c: Dict) -> str:
    acct = c.get("account") or {}
    return (acct.get("domain") or acct.get("primary_domain") or "").lower().strip()


def contact_org_sector_hint(c: Dict) -> str:
    """Infer sector from org name + domain. Returns: medical, construction, or (unknown)."""
    name = contact_org_name(c).lower()
    domain = contact_org_domain(c)
    haystack = f"{name} {domain}"
    if any(h in haystack for h in MEDICAL_NAME_HINTS | MEDICAL_DOMAIN_HINTS):
        return "medical"
    if any(h in haystack for h in CONSTRUCTION_NAME_HINTS | CONSTRUCTION_DOMAIN_HINTS):
        return "construction"
    return "(unknown)"


def account_country(a: Dict) -> str:
    return (a.get("country") or "").lower().strip()


def account_org_name(a: Dict) -> str:
    return (a.get("name") or "").strip()


def account_org_domain(a: Dict) -> str:
    return (a.get("domain") or a.get("primary_domain") or "").lower().strip()


def account_sector_hint(a: Dict) -> str:
    name = account_org_name(a).lower()
    domain = account_org_domain(a)
    haystack = f"{name} {domain}"
    if any(h in haystack for h in MEDICAL_NAME_HINTS | MEDICAL_DOMAIN_HINTS):
        return "medical"
    if any(h in haystack for h in CONSTRUCTION_NAME_HINTS | CONSTRUCTION_DOMAIN_HINTS):
        return "construction"
    return "(unknown)"


def match_country(country_str: str) -> bool:
    if not country_str:
        return False
    target = {c.lower() for c in ICP_PULL_COUNTRIES}
    return country_str in target


def match_industry(industry_str: str) -> bool:
    if not industry_str:
        return False
    # Exact match first, then substring fallback (Apollo sometimes returns
    # compound strings like "hospital & health care").
    if industry_str in ICP_PULL_MATCH_INDUSTRIES:
        return True
    return any(ind in industry_str for ind in ICP_PULL_MATCH_INDUSTRIES)


def match_seniority(seniority_str: str) -> bool:
    if not seniority_str:
        return False
    return any(
        s in seniority_str or seniority_str in s
        for s in ICP_PULL_MATCH_SENIORITIES
    )


def match_employees(n: int) -> bool:
    return 50 <= n <= 5000


# ─── Main validator ──────────────────────────────────────────────────────────
#
# NOTE: Apollo's `contacts/search` and `accounts/search` endpoints DO NOT
# return industry, estimated_num_employees, or reliably return seniority.
# Those fields are routed to enrichment endpoints. So the validator:
#   • measures country via response field (contact.country OR account.country)
#   • measures sector via name+domain keyword hints (medical / construction)
#   • measures seniority for contacts via explicit field with title fallback
#   • reports "employees: unmeasurable in search response" (skipped)
# G1 metric = per-record "ICP hit" = country_match AND sector_match
# (for contacts we additionally require seniority_match).

def validate(limit: int, use_filter: bool, include_adjacent: bool) -> Dict:
    report: Dict = {
        "filter_active": use_filter,
        "include_adjacent": include_adjacent,
        "contacts": {},
        "accounts": {},
        "overall": {},
    }

    # ── CONTACTS ─────────────────────────────────────────────────────────
    c_body = {
        "page": 1,
        "per_page": min(limit, 100),
        "sort_by_field": "contact_updated_at",
        "sort_ascending": False,
    }
    if use_filter:
        c_body.update(build_icp_body("contacts", include_adjacent))

    print(f"\n[Probe] POST contacts/search  filter={'ON' if use_filter else 'OFF'}")
    print(f"        body keys: {sorted(c_body.keys())}")
    c_resp = apollo_post("contacts/search", c_body)
    contacts = c_resp.get("contacts", [])[:limit]
    print(f"        returned: {len(contacts)} contacts")

    c_matches = {"country": 0, "sector": 0, "seniority": 0, "icp_hit": 0}
    c_sectors: Dict[str, int] = {}
    c_countries: Dict[str, int] = {}
    c_seniorities: Dict[str, int] = {}
    c_top_orgs: Dict[str, int] = {}

    for c in contacts:
        ctry = contact_country(c)
        sen = contact_seniority(c)
        sec = contact_org_sector_hint(c)
        org = contact_org_name(c)

        c_sectors[sec] = c_sectors.get(sec, 0) + 1
        c_countries[ctry or "(empty)"] = c_countries.get(ctry or "(empty)", 0) + 1
        c_seniorities[sen or "(empty)"] = c_seniorities.get(sen or "(empty)", 0) + 1
        if org:
            c_top_orgs[org] = c_top_orgs.get(org, 0) + 1

        m_ctry = match_country(ctry)
        m_sen = match_seniority(sen)
        m_sec = sec in ("medical", "construction")

        if m_ctry: c_matches["country"] += 1
        if m_sec: c_matches["sector"] += 1
        if m_sen: c_matches["seniority"] += 1
        # ICP hit for contact = country + sector + seniority
        if m_ctry and m_sec and m_sen:
            c_matches["icp_hit"] += 1

    n_c = len(contacts) or 1
    report["contacts"] = {
        "total": len(contacts),
        "match_country_pct": round(100 * c_matches["country"] / n_c, 1),
        "match_sector_pct": round(100 * c_matches["sector"] / n_c, 1),
        "match_seniority_pct": round(100 * c_matches["seniority"] / n_c, 1),
        "match_icp_pct": round(100 * c_matches["icp_hit"] / n_c, 1),
        "sector_breakdown": dict(sorted(c_sectors.items(), key=lambda kv: -kv[1])),
        "top_countries": dict(sorted(c_countries.items(), key=lambda kv: -kv[1])[:5]),
        "top_seniorities": dict(sorted(c_seniorities.items(), key=lambda kv: -kv[1])[:10]),
        "top_orgs": dict(sorted(c_top_orgs.items(), key=lambda kv: -kv[1])[:10]),
    }

    # ── ACCOUNTS ─────────────────────────────────────────────────────────
    a_body = {
        "page": 1,
        "per_page": min(limit, 100),
        "sort_by_field": "account_updated_at",
        "sort_ascending": False,
    }
    if use_filter:
        a_body.update(build_icp_body("accounts", include_adjacent))

    print(f"\n[Probe] POST accounts/search  filter={'ON' if use_filter else 'OFF'}")
    print(f"        body keys: {sorted(a_body.keys())}")
    a_resp = apollo_post("accounts/search", a_body)
    accounts = a_resp.get("accounts", [])[:limit]
    print(f"        returned: {len(accounts)} accounts")

    a_matches = {"country": 0, "sector": 0, "icp_hit": 0}
    a_sectors: Dict[str, int] = {}
    a_countries: Dict[str, int] = {}
    a_top_orgs: Dict[str, int] = {}

    for a in accounts:
        ctry = account_country(a)
        sec = account_sector_hint(a)
        org = account_org_name(a)

        a_sectors[sec] = a_sectors.get(sec, 0) + 1
        a_countries[ctry or "(empty)"] = a_countries.get(ctry or "(empty)", 0) + 1
        if org:
            a_top_orgs[org] = a_top_orgs.get(org, 0) + 1

        m_ctry = match_country(ctry)
        m_sec = sec in ("medical", "construction")

        if m_ctry: a_matches["country"] += 1
        if m_sec: a_matches["sector"] += 1
        # ICP hit for account = country + sector
        if m_ctry and m_sec:
            a_matches["icp_hit"] += 1

    n_a = len(accounts) or 1
    report["accounts"] = {
        "total": len(accounts),
        "match_country_pct": round(100 * a_matches["country"] / n_a, 1),
        "match_sector_pct": round(100 * a_matches["sector"] / n_a, 1),
        "match_icp_pct": round(100 * a_matches["icp_hit"] / n_a, 1),
        "sector_breakdown": dict(sorted(a_sectors.items(), key=lambda kv: -kv[1])),
        "top_countries": dict(sorted(a_countries.items(), key=lambda kv: -kv[1])[:5]),
        "top_orgs": dict(sorted(a_top_orgs.items(), key=lambda kv: -kv[1])[:10]),
    }

    # ── Overall ──────────────────────────────────────────────────────────
    # Gate G1 = ≥ICP_PULL_MIN_MATCH_RATE on the tightest metric (icp_hit)
    # pooled across contacts + accounts.
    overall_hit_pct = round(
        100 * (c_matches["icp_hit"] + a_matches["icp_hit"]) / max(n_c + n_a, 1),
        1,
    )
    overall_sec_pct = round(
        100 * (c_matches["sector"] + a_matches["sector"]) / max(n_c + n_a, 1),
        1,
    )
    overall_ctry_pct = round(
        100 * (c_matches["country"] + a_matches["country"]) / max(n_c + n_a, 1),
        1,
    )

    min_required_pct = round(ICP_PULL_MIN_MATCH_RATE * 100, 1)
    passed = overall_hit_pct >= min_required_pct

    report["overall"] = {
        "total_records": len(contacts) + len(accounts),
        "match_icp_pct": overall_hit_pct,
        "match_sector_pct": overall_sec_pct,
        "match_country_pct": overall_ctry_pct,
        "threshold_pct": min_required_pct,
        "gate_g1_passed": passed,
        "note": (
            "Apollo search responses DO NOT include industry, employees, or "
            "reliable seniority — those are routed to enrichment endpoints. "
            "Sector is inferred from organization name + domain keyword hints. "
            "Employees is unmeasurable at this stage and is not gated."
        ),
    }

    return report


def print_report(report: Dict) -> None:
    print("\n" + "=" * 78)
    print("PHASE 0 (P0-1) — ICP PULL VALIDATOR REPORT")
    print("=" * 78)
    filt = "ON" if report["filter_active"] else "OFF (control run)"
    adj = " +adjacent" if report["include_adjacent"] else ""
    print(f"Filter state: {filt}{adj}")
    print(f"Target countries:   {ICP_PULL_COUNTRIES}")
    print(f"Target industries:  {len(ICP_PULL_INDUSTRIES)} core"
          f"{' + ' + str(len(ICP_PULL_INDUSTRIES_ADJACENT)) + ' adjacent' if report['include_adjacent'] else ''}")
    print(f"Target seniorities: {ICP_PULL_SENIORITIES}")
    print(f"Target employees:   50–5000  (not measurable in search response — skipped)")

    c = report["contacts"]
    print(f"\n── CONTACTS  (n={c['total']}) ─────────────────────────────────")
    print(f"  country:     {c['match_country_pct']}%")
    print(f"  sector:      {c['match_sector_pct']}%  (medical OR construction — inferred from name/domain)")
    print(f"  seniority:   {c['match_seniority_pct']}%")
    print(f"  ICP hit:     {c['match_icp_pct']}%  (country AND sector AND seniority)")
    print(f"  sector breakdown: {c['sector_breakdown']}")
    print(f"  top countries:    {c['top_countries']}")
    print(f"  top seniorities:  {c['top_seniorities']}")
    print(f"  top orgs:         {c['top_orgs']}")

    a = report["accounts"]
    print(f"\n── ACCOUNTS  (n={a['total']}) ─────────────────────────────────")
    print(f"  country:     {a['match_country_pct']}%")
    print(f"  sector:      {a['match_sector_pct']}%")
    print(f"  ICP hit:     {a['match_icp_pct']}%  (country AND sector)")
    print(f"  sector breakdown: {a['sector_breakdown']}")
    print(f"  top countries:    {a['top_countries']}")
    print(f"  top orgs:         {a['top_orgs']}")

    o = report["overall"]
    print(f"\n── OVERALL  (n={o['total_records']}) ────────────────────────────")
    print(f"  ICP hit:      {o['match_icp_pct']}%   (threshold {o['threshold_pct']}%)")
    print(f"  sector:       {o['match_sector_pct']}%")
    print(f"  country:      {o['match_country_pct']}%")
    print(f"  note: {o['note']}")
    gate_line = "✅ G1 PASS" if o["gate_g1_passed"] else "❌ G1 FAIL"
    print(f"\n  {gate_line}  (ICP ≥{o['threshold_pct']}% required, got {o['match_icp_pct']}%)")
    print("=" * 78)


def main():
    p = argparse.ArgumentParser(description="Phase 0 ICP Pull Validator")
    p.add_argument("--limit", type=int, default=50,
                   help="Max records per endpoint (default 50)")
    p.add_argument("--no-filter", action="store_true",
                   help="Control run: hit Apollo WITHOUT ICP filter (baseline)")
    p.add_argument("--include-adjacent", action="store_true",
                   help="Also include pharmaceuticals + industrial engineering")
    p.add_argument("--save", type=str, default=None,
                   help="Save JSON report to this path")
    args = p.parse_args()

    if not APOLLO_API_KEY:
        print("ERROR: APOLLO_API_KEY not set in environment.", file=sys.stderr)
        sys.exit(1)

    use_filter = not args.no_filter
    report = validate(
        limit=args.limit,
        use_filter=use_filter,
        include_adjacent=args.include_adjacent,
    )
    print_report(report)

    if args.save:
        Path(args.save).write_text(json.dumps(report, indent=2, ensure_ascii=False))
        print(f"\n[saved] {args.save}")

    sys.exit(0 if report["overall"]["gate_g1_passed"] else 2)


if __name__ == "__main__":
    main()
