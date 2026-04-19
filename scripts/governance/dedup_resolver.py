#!/usr/bin/env python3
"""
AI Sales OS — Cross-Pipeline Dedup Resolver v1.0
scripts/governance/dedup_resolver.py

WHAT IT DOES
────────────
Scans email, phone/mobile, and company domain across three Notion databases:
  • Main Contacts DB  (Apollo pipeline)
  • Engineering Offices DB (مكاتب هندسية)
  • Contractors DB (Muqawil)

Identifies records that appear in more than one pipeline and produces a
non-destructive JSON report with:
  • Exact match list (same email in multiple DBs)
  • Domain/company name near-matches
  • Recommended canonical ownership for each duplicate group
  • Suggested Routing Authority for the main CRM record

SAFE DESIGN
───────────
• Read-only — never writes to any Notion database.
• Non-destructive — produces a report file only. Humans decide on merges.
• No Apollo API calls — operates only on Notion data.
• Idempotent — re-running produces a fresh report, does not accumulate state.

CANONICAL OWNERSHIP RULES
──────────────────────────
1. Live buying signal wins over source origin.
   If the same contact has replied/booked-meeting in ANY pipeline, that
   pipeline record is considered the authoritative CRM source.
2. Engineering Offices > Contractors > Apollo for personal-email contacts.
   (EO has the most context on these individuals; we should not overwrite
   with generic Apollo data.)
3. Apollo wins for corporate-email contacts with an Apollo Contact ID.
4. When ambiguous, recommend "Manual Review" with all options presented.

OUTPUT
──────
  data/dedup_report_cross_pipeline.json — full dedup report
  Stdout summary table

USAGE
─────
    python governance/dedup_resolver.py                    # scan + report
    python governance/dedup_resolver.py --save-report      # force save report
    python governance/dedup_resolver.py --email-only       # skip phone/domain matching
    python governance/dedup_resolver.py --limit 500        # cap per DB
"""
import sys as _sys, os as _os
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))

import os
import sys
import json
import logging
import argparse
import re
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set, Tuple
from collections import defaultdict
from dotenv import load_dotenv

load_dotenv()

from core.notion_helpers import rate_limiter, notion_request, NOTION_BASE_URL
from core.constants import (
    EO_NOTION_DB_ID, MUQAWIL_NOTION_DB_ID,
    EO_EMAIL_FIELD, EO_MOBILE_FIELD, EO_WA_FIELD,
    PERSONAL_EMAIL_DOMAINS,
    PIPELINE_SRC_APOLLO, PIPELINE_SRC_EO, PIPELINE_SRC_MUQAWIL,
    ROUTING_AUTH_APOLLO_AUTO, ROUTING_AUTH_EO_MANUAL,
    ROUTING_AUTH_MUQAWIL_MANUAL, ROUTING_AUTH_CONFLICT_HOLD,
    CHANNEL_EMAIL, CHANNEL_WHATSAPP, CHANNEL_PHONE,
)

NOTION_DATABASE_ID_CONTACTS  = os.getenv("NOTION_DATABASE_ID_CONTACTS")
NOTION_DATABASE_ID_COMPANIES = os.getenv("NOTION_DATABASE_ID_COMPANIES")

# ─── Logging ──────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "dedup_resolver.log"),
            encoding="utf-8",
        ),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)

SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORT_PATH = os.path.join(SCRIPTS_DIR, "..", "data", "dedup_report_cross_pipeline.json")


# ══════════════════════════════════════════════════════════════════════════════
# DATA LOADERS
# ══════════════════════════════════════════════════════════════════════════════

def _paginate(db_id: str, limit: Optional[int] = None) -> List[Dict]:
    pages = []
    cursor = None
    while True:
        body: Dict = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor
        rate_limiter.wait()
        try:
            resp = notion_request("POST", f"{NOTION_BASE_URL}/databases/{db_id}/query", json=body)
            data = resp.json()
        except Exception as e:
            logger.error(f"[Paginate] DB {db_id}: {e}")
            break
        pages.extend(data.get("results", []))
        if limit and len(pages) >= limit:
            pages = pages[:limit]
            break
        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")
    return pages


def _txt(props: Dict, field: str) -> str:
    p = props.get(field, {})
    ptype = p.get("type", "")
    if ptype == "email":
        return (p.get("email") or "").strip().lower()
    if ptype == "phone_number":
        return (p.get("phone_number") or "").strip()
    if ptype in ("rich_text", "title"):
        return "".join(t.get("plain_text", "") for t in p.get(ptype, [])).strip()
    if ptype == "url":
        return (p.get("url") or "").strip().lower()
    return ""


def _normalise_phone(phone: str) -> str:
    if not phone:
        return ""
    digits = re.sub(r"\D", "", phone)
    if digits.startswith("00966"):
        digits = "966" + digits[5:]
    elif digits.startswith("05") and len(digits) >= 9:
        digits = "966" + digits[1:]
    return digits if len(digits) >= 9 else ""


def _normalise_company_name(name: str) -> str:
    """Strip common legal suffixes and whitespace for fuzzy matching."""
    name = name.lower().strip()
    for suffix in (" llc", " ltd", " co", " corp", " company", " شركة", " مكتب", " مؤسسة", " inc"):
        name = name.rstrip(suffix)
    return re.sub(r"\s+", " ", name).strip()


# ── Main DB loader ─────────────────────────────────────────────────────────────

def load_main_contacts(limit: Optional[int] = None) -> List[Dict]:
    """Load contacts from the main Apollo Contacts DB."""
    logger.info("[Loader] Main Contacts DB…")
    if not NOTION_DATABASE_ID_CONTACTS:
        logger.warning("  NOTION_DATABASE_ID_CONTACTS not set — skipping")
        return []
    pages = _paginate(NOTION_DATABASE_ID_CONTACTS, limit=limit)
    records = []
    for p in pages:
        props = p.get("properties", {})
        email  = _txt(props, "Email")
        name   = _txt(props, "Full Name")
        apollo_id = _txt(props, "Apollo Contact Id")
        phone = ""
        for pf in ("Work Direct Phone", "Mobile Phone", "Home Phone"):
            ph = props.get(pf, {})
            if ph.get("type") == "phone_number":
                phone = (ph.get("phone_number") or "").strip()
                if phone:
                    break
        replied   = (props.get("Replied", {}).get("checkbox") or False)
        mtg       = (props.get("Meeting Booked", {}).get("checkbox") or False)
        lead_score = (props.get("Lead Score", {}).get("number") or 0)
        # Company relation
        company_id = ""
        cr = props.get("Company", {})
        if cr.get("type") == "relation" and cr.get("relation"):
            company_id = cr["relation"][0]["id"]

        records.append({
            "source":     PIPELINE_SRC_APOLLO,
            "db":         "main_contacts",
            "page_id":    p["id"],
            "name":       name,
            "email":      email,
            "phone_norm": _normalise_phone(phone),
            "apollo_id":  apollo_id,
            "replied":    replied,
            "meeting":    mtg,
            "lead_score": lead_score,
            "company_id": company_id,
        })
    logger.info(f"  Loaded {len(records)} main contacts")
    return records


def load_eo_contacts(limit: Optional[int] = None) -> List[Dict]:
    """Load records from Engineering Offices DB."""
    logger.info("[Loader] Engineering Offices DB…")
    pages = _paginate(EO_NOTION_DB_ID, limit=limit)
    records = []
    for p in pages:
        props = p.get("properties", {})
        email  = _txt(props, EO_EMAIL_FIELD)
        name   = _txt(props, "Company Name")
        mobile = _txt(props, EO_MOBILE_FIELD)
        wa     = _txt(props, EO_WA_FIELD)
        phone  = mobile or wa
        replied  = (props.get("Email Replied", {}).get("checkbox") or False)
        mtg      = (props.get("Meeting Booked", {}).get("checkbox") or False)
        pos_sig  = (props.get("Positive Signal", {}).get("checkbox") or False)
        seq_status_p = props.get("Sequence Status", {})
        seq_status = (seq_status_p.get("select") or {}).get("name", "")

        records.append({
            "source":     PIPELINE_SRC_EO,
            "db":         "engineering_offices",
            "page_id":    p["id"],
            "name":       name,
            "email":      email,
            "phone_norm": _normalise_phone(phone),
            "apollo_id":  "",
            "replied":    replied,
            "meeting":    mtg,
            "pos_signal": pos_sig,
            "seq_status": seq_status,
            "lead_score": 0,
            "company_id": "",
        })
    logger.info(f"  Loaded {len(records)} EO records")
    return records


def load_muqawil_contacts(limit: Optional[int] = None) -> List[Dict]:
    """Load records from Contractors (Muqawil) DB."""
    logger.info("[Loader] Contractors DB…")
    pages = _paginate(MUQAWIL_NOTION_DB_ID, limit=limit)
    records = []
    for p in pages:
        props = p.get("properties", {})
        email  = _txt(props, "Main Email")
        name   = _txt(props, "Company Name")
        phone  = _txt(props, "Mobile")

        records.append({
            "source":     PIPELINE_SRC_MUQAWIL,
            "db":         "contractors",
            "page_id":    p["id"],
            "name":       name,
            "email":      email,
            "phone_norm": _normalise_phone(phone),
            "apollo_id":  "",
            "replied":    False,
            "meeting":    False,
            "lead_score": 0,
            "company_id": "",
        })
    logger.info(f"  Loaded {len(records)} Contractor records")
    return records


# ══════════════════════════════════════════════════════════════════════════════
# DEDUP ANALYSIS
# ══════════════════════════════════════════════════════════════════════════════

def _canonical_recommendation(group: List[Dict]) -> Dict:
    """
    Given a group of records that share the same email/phone,
    recommend which pipeline should own the record and what routing authority to set.

    Rules (priority order):
      1. If any record has replied=True or meeting=True → that record is canonical.
      2. EO wins over Contractors wins over Apollo for personal-email contacts.
      3. Apollo wins for corporate-email contacts with apollo_id.
      4. Else: Manual Review.
    """
    # Check for strong engagement signals
    engaged = [r for r in group if r.get("replied") or r.get("meeting")]
    if engaged:
        winner = sorted(engaged, key=lambda r: (r.get("replied", False), r.get("meeting", False)), reverse=True)[0]
        return {
            "recommended_owner":    winner["source"],
            "recommended_db":       winner["db"],
            "recommended_page_id":  winner["page_id"],
            "routing_authority":    _routing_for(winner["source"]),
            "reason":               "live_buying_signal",
        }

    # Check email domain for personal vs corporate
    emails = [r.get("email", "") for r in group if r.get("email")]
    is_personal = any(
        e.split("@")[-1] in PERSONAL_EMAIL_DOMAINS for e in emails if "@" in e
    )

    if is_personal:
        # EO > Muqawil > Apollo for personal emails
        for src in (PIPELINE_SRC_EO, PIPELINE_SRC_MUQAWIL, PIPELINE_SRC_APOLLO):
            match = next((r for r in group if r["source"] == src), None)
            if match:
                return {
                    "recommended_owner":   match["source"],
                    "recommended_db":      match["db"],
                    "recommended_page_id": match["page_id"],
                    "routing_authority":   _routing_for(match["source"]),
                    "reason":              "personal_email_source_priority",
                }

    # Corporate email with Apollo ID → Apollo wins
    apollo_rec = next((r for r in group if r.get("apollo_id")), None)
    if apollo_rec:
        return {
            "recommended_owner":   PIPELINE_SRC_APOLLO,
            "recommended_db":      apollo_rec["db"],
            "recommended_page_id": apollo_rec["page_id"],
            "routing_authority":   ROUTING_AUTH_APOLLO_AUTO,
            "reason":              "apollo_id_present",
        }

    return {
        "recommended_owner":   "Manual Review",
        "recommended_db":      "—",
        "recommended_page_id": "—",
        "routing_authority":   ROUTING_AUTH_CONFLICT_HOLD,
        "reason":              "ambiguous_no_signal",
    }


def _routing_for(source: str) -> str:
    return {
        PIPELINE_SRC_APOLLO:  ROUTING_AUTH_APOLLO_AUTO,
        PIPELINE_SRC_EO:      ROUTING_AUTH_EO_MANUAL,
        PIPELINE_SRC_MUQAWIL: ROUTING_AUTH_MUQAWIL_MANUAL,
    }.get(source, ROUTING_AUTH_CONFLICT_HOLD)


def find_duplicates(
    all_records: List[Dict],
    email_only: bool = False,
) -> Tuple[List[Dict], Dict]:
    """
    Group records by email and (optionally) phone.
    Returns:
        duplicate_groups: list of {match_key, match_type, records, recommendation}
        stats: summary dict
    """
    email_index:  Dict[str, List[Dict]] = defaultdict(list)
    phone_index:  Dict[str, List[Dict]] = defaultdict(list)

    for r in all_records:
        if r.get("email"):
            email_index[r["email"]].append(r)
        if not email_only and r.get("phone_norm"):
            phone_index[r["phone_norm"]].append(r)

    groups = []

    # Email duplicates — exact match, multi-source only
    for email, recs in email_index.items():
        sources = {r["source"] for r in recs}
        if len(sources) < 2:
            continue  # same-pipeline duplicates are handled elsewhere
        rec = _canonical_recommendation(recs)
        groups.append({
            "match_key":      email,
            "match_type":     "email",
            "sources":        list(sources),
            "record_count":   len(recs),
            "records":        [{"source": r["source"], "db": r["db"], "page_id": r["page_id"],
                                "name": r["name"], "email": r["email"], "replied": r.get("replied"),
                                "meeting": r.get("meeting")} for r in recs],
            "recommendation": rec,
        })

    # Phone duplicates (skip if email match already captured this pair)
    if not email_only:
        captured_pairs: Set[frozenset] = set()
        for _, group in groups:
            pass  # no-op placeholder

        captured_emails = {g["match_key"] for g in groups if g["match_type"] == "email"}

        for phone, recs in phone_index.items():
            sources = {r["source"] for r in recs}
            if len(sources) < 2:
                continue
            # Skip if all these records were already captured by an email match
            page_ids = {r["page_id"] for r in recs}
            already = any(
                {r["page_id"] for r in g["records"]} >= page_ids
                for g in groups
            )
            if already:
                continue
            rec = _canonical_recommendation(recs)
            groups.append({
                "match_key":      phone,
                "match_type":     "phone",
                "sources":        list(sources),
                "record_count":   len(recs),
                "records":        [{"source": r["source"], "db": r["db"], "page_id": r["page_id"],
                                    "name": r["name"], "phone": r.get("phone_norm"),
                                    "replied": r.get("replied")} for r in recs],
                "recommendation": rec,
            })

    # Sort by record_count desc
    groups.sort(key=lambda g: g["record_count"], reverse=True)

    stats = {
        "total_duplicate_groups":      len(groups),
        "email_matches":               sum(1 for g in groups if g["match_type"] == "email"),
        "phone_matches":               sum(1 for g in groups if g["match_type"] == "phone"),
        "needs_manual_review":         sum(1 for g in groups if g["recommendation"]["reason"] == "ambiguous_no_signal"),
        "recommended_apollo":          sum(1 for g in groups if g["recommendation"]["recommended_owner"] == PIPELINE_SRC_APOLLO),
        "recommended_eo":              sum(1 for g in groups if g["recommendation"]["recommended_owner"] == PIPELINE_SRC_EO),
        "recommended_muqawil":         sum(1 for g in groups if g["recommendation"]["recommended_owner"] == PIPELINE_SRC_MUQAWIL),
        "live_signal_resolutions":     sum(1 for g in groups if g["recommendation"]["reason"] == "live_buying_signal"),
    }

    return groups, stats


# ══════════════════════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════════════════════

def run(args) -> Dict:
    limit      = args.limit
    email_only = args.email_only
    save       = args.save_report

    logger.info("=" * 65)
    logger.info("Dedup Resolver v1.0 — Cross-Pipeline Duplicate Scanner")
    logger.info("=" * 65)

    main_contacts  = load_main_contacts(limit=limit)
    eo_contacts    = load_eo_contacts(limit=limit)
    muq_contacts   = load_muqawil_contacts(limit=limit)

    all_records = main_contacts + eo_contacts + muq_contacts
    logger.info(f"\n[Scan] Total records loaded: {len(all_records)}")

    groups, stats = find_duplicates(all_records, email_only=email_only)

    # ── Print summary ─────────────────────────────────────────────────────────
    logger.info("\n" + "=" * 65)
    logger.info("DEDUP SCAN RESULTS")
    logger.info("=" * 65)
    logger.info(f"  Duplicate groups found:   {stats['total_duplicate_groups']}")
    logger.info(f"  Email matches:            {stats['email_matches']}")
    logger.info(f"  Phone matches:            {stats['phone_matches']}")
    logger.info(f"  Resolved by live signal:  {stats['live_signal_resolutions']}")
    logger.info(f"  Recommended → Apollo:     {stats['recommended_apollo']}")
    logger.info(f"  Recommended → EO:         {stats['recommended_eo']}")
    logger.info(f"  Recommended → Muqawil:    {stats['recommended_muqawil']}")
    logger.info(f"  Needs Manual Review:      {stats['needs_manual_review']}")

    if groups:
        logger.info("\n  Top 10 duplicates:")
        for g in groups[:10]:
            srcs = " ∩ ".join(sorted(g["sources"]))
            owner = g["recommendation"]["recommended_owner"]
            reason = g["recommendation"]["reason"]
            logger.info(f"    [{g['match_type']}] {g['match_key'][:45]} | {srcs} → {owner} ({reason})")

    # ── Save report ───────────────────────────────────────────────────────────
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "stats": stats,
        "duplicate_groups": groups,
    }

    os.makedirs(os.path.dirname(REPORT_PATH), exist_ok=True)
    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    logger.info(f"\n  Full report → {REPORT_PATH}")

    return report


def main():
    parser = argparse.ArgumentParser(description="AI Sales OS — Cross-Pipeline Dedup Resolver v1.0")
    parser.add_argument("--limit",       type=int, default=None, help="Max records per DB")
    parser.add_argument("--email-only",  action="store_true",    help="Skip phone matching")
    parser.add_argument("--save-report", action="store_true",    help="Force save report (default: always saves)")
    args = parser.parse_args()

    if not NOTION_DATABASE_ID_CONTACTS:
        logger.error("NOTION_DATABASE_ID_CONTACTS env var not set")
        sys.exit(1)

    run(args)


if __name__ == "__main__":
    main()
