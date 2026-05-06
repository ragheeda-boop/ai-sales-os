"""
Notion Writer — formatting (Apollo → Notion) + sync functions + company-centric logic.

Extracted from daily_sync.py during surgical refactor (2026-05-06).
No business logic changes. Preserves exact behavior.
"""

import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

from core.constants import (
    APOLLO_OWNER_MAP,
    FIELD_COMPANY_OWNERS,
    FIELD_PRIMARY_COMPANY_OWNER,
    FIELD_SUPPORTING_OWNERS,
    FIELD_COMPANY_STAGE,
    STAGE_INFER_FROM_OUTREACH,
    STAGE_INFER_DEFAULT,
    MAX_WORKERS,
)
from core.sync_stats import SyncStats
from core.sync_filters import _contact_has_email_sent

from core.notion_helpers import (
    NOTION_BASE_URL,
    NOTION_DATABASE_ID_CONTACTS,
    NOTION_DATABASE_ID_COMPANIES,
    preload_companies,
    preload_contacts,
    create_page,
    update_page,
    notion_request,
)

logger = logging.getLogger("sync_notion_writer")


# ─── Formatting (Apollo API → Notion) ─────────────────────────

def _rt(value: str) -> dict:
    return {"rich_text": [{"text": {"content": str(value)[:2000]}}]}


def _safe_int(val) -> Optional[int]:
    if val is None:
        return None
    try:
        return int(val)
    except (ValueError, TypeError):
        return None


def map_employee_size(count: Optional[int]) -> Optional[str]:
    if not count:
        return None
    if count <= 10:
        return "1-10"
    elif count <= 50:
        return "11-50"
    elif count <= 200:
        return "51-200"
    elif count <= 500:
        return "201-500"
    elif count <= 1000:
        return "501-1000"
    elif count <= 5000:
        return "1001-5000"
    else:
        return "5001+"


def format_company_from_api(account: Dict) -> Dict:
    """Format Apollo API account data for Notion."""
    props = {}

    name = account.get("name", "Unknown Company")
    props["Company Name"] = {"title": [{"text": {"content": name[:300]}}]}

    text_map = {
        "Domain": account.get("domain"),
        "Company Address": account.get("raw_address"),
        "Company City": account.get("city"),
        "Company State": account.get("state"),
        "Company Country": account.get("country"),
        "Industry": account.get("industry"),
        "Keywords": ", ".join(account.get("keywords") or []),
        "Technologies": ", ".join(account.get("technologies") or []),
        "Apollo Account Id": account.get("id"),
        "Short Description": account.get("short_description"),
        "Record Source": "Apollo",
        "Data Status": "Raw",
    }
    for prop_name, value in text_map.items():
        if value and str(value).strip():
            props[prop_name] = _rt(str(value).strip())

    url_map = {
        "Website": account.get("website_url"),
        "Company Linkedin Url": account.get("linkedin_url"),
        "Facebook Url": account.get("facebook_url"),
        "Twitter Url": account.get("twitter_url"),
    }
    for prop_name, value in url_map.items():
        if value:
            props[prop_name] = {"url": value}

    phone = account.get("phone")
    if phone:
        props["Company Phone"] = {"phone_number": phone}

    emp = _safe_int(account.get("num_employees"))
    if emp:
        props["Employees"] = {"number": emp}
        es = map_employee_size(emp)
        if es:
            props["Employee Size"] = _rt(es)

    rev = account.get("annual_revenue")
    if rev:
        props["Annual Revenue"] = {"number": rev}

    rev_range = account.get("estimated_annual_revenue")
    if rev_range and str(rev_range).strip():
        props["Revenue Range"] = _rt(str(rev_range).strip())

    funding = account.get("total_funding")
    if funding:
        props["Total Funding"] = {"number": funding}

    latest_funding = account.get("latest_funding_amount")
    if latest_funding:
        props["Latest Funding Amount"] = {"number": latest_funding}

    last_raised = account.get("last_funding_date") or account.get("latest_funding_date")
    if last_raised:
        props["Last Raised At"] = {"date": {"start": str(last_raised)[:10]}}

    account_stage = account.get("stage")
    if account_stage and str(account_stage).strip():
        props["Account Stage"] = {"select": {"name": str(account_stage).strip().title()}}

    # NEW: Headcount Growth signals (percentage change)
    for months, field_name in [(6, "Headcount Growth 6M"), (12, "Headcount Growth 12M"), (24, "Headcount Growth 24M")]:
        key = f"organization_headcount_{months}_month_growth" if months != 6 else "organization_headcount_six_month_growth"
        # Also check alternate key names
        val = account.get(key) or account.get(f"headcount_{months}_month_growth")
        if val is not None:
            try:
                props[field_name] = {"number": round(float(val), 2)}
            except (ValueError, TypeError):
                pass

    # NEW: AI Qualification from Apollo AI typed_custom_fields
    typed_fields = account.get("typed_custom_fields") or {}
    if isinstance(typed_fields, dict):
        # AI Qualification Status
        ai_qual_raw = typed_fields.get("6913a64c52c2780001146d22") or typed_fields.get("ai_qualification_status")
        if ai_qual_raw and isinstance(ai_qual_raw, str) and ai_qual_raw.strip():
            first_line = ai_qual_raw.strip().split("\n")[0]
            qual_status = None
            if "Disqualified" in first_line:
                qual_status = "Disqualified"
            elif "Qualified" in first_line and "Disqualified" not in first_line:
                qual_status = "Qualified"
            elif "Possible Fit" in first_line:
                qual_status = "Possible Fit"
            if qual_status:
                props["AI Qualification Status"] = {"select": {"name": qual_status}}
            # Extract detail
            detail_start = ai_qual_raw.find("Detail:")
            if detail_start >= 0:
                detail = ai_qual_raw[detail_start + 7:].strip()
                props["AI Qualification Detail"] = _rt(detail)
            else:
                props["AI Qualification Detail"] = _rt(ai_qual_raw.strip())

        # AI Sales Actions — raw directive block
        ai_actions_raw = typed_fields.get("69d979efebf741000dfbce23") or typed_fields.get("ai_sales_actions")
        if ai_actions_raw and isinstance(ai_actions_raw, str) and ai_actions_raw.strip():
            props["AI Sales Actions"] = _rt(ai_actions_raw.strip())

    return props


def _normalize_seniority(raw: str) -> str:
    """Normalize seniority to consistent Notion select values."""
    from core.constants import SENIORITY_NORMALIZE
    key = raw.strip().lower()
    if key in SENIORITY_NORMALIZE:
        return SENIORITY_NORMALIZE[key]
    return raw.strip().title()


def _infer_contact_stage(contact: Dict) -> Optional[str]:
    """
    Infer Contact Stage from outreach signals when Apollo returns empty Stage.

    T8 (v1.5) — Fixes the 85% empty Stage problem.
    Priority: Meeting Booked > Replied > Outreach Status > Email Sent.
    Only applied when Apollo's stage field is empty.
    Never overwrites Customer/Churned (handled by caller).
    """
    # Highest signal: boolean flags
    if contact.get("meeting_booked"):
        return "Engaged"
    if contact.get("replied"):
        return "Prospect"

    # Second signal: Outreach Status
    outreach = (contact.get("outreach_status") or "").lower().strip()
    if outreach and outreach in STAGE_INFER_FROM_OUTREACH:
        return STAGE_INFER_FROM_OUTREACH[outreach]

    # Third signal: email_sent boolean — at minimum, they're a "Lead"
    if contact.get("email_sent") or contact.get("emailer_campaign_ids"):
        return STAGE_INFER_DEFAULT  # "Lead"

    # No signal — don't write anything (preserve empty)
    return None


def format_contact_from_api(contact: Dict, company_page_id: Optional[str] = None) -> Dict:
    """Format Apollo API contact data for Notion."""
    props = {}

    first = contact.get("first_name", "")
    last = contact.get("last_name", "")
    full = contact.get("name", f"{first} {last}".strip()) or "Unknown"

    props["Full Name"] = {"title": [{"text": {"content": full[:300]}}]}

    text_map = {
        "First Name": first,
        "Last Name": last,
        "Title": contact.get("title"),
        "City": contact.get("city"),
        "State": contact.get("state"),
        "Country": contact.get("country"),
        "Apollo Contact Id": contact.get("id"),
        "Apollo Account Id": contact.get("account_id"),
        "Company Name for Emails": contact.get("organization_name"),
    }

    # NEW: Departments (Apollo sends as list)
    departments = contact.get("departments")
    if departments and isinstance(departments, list):
        text_map["Departments"] = ", ".join(departments)

    for prop_name, value in text_map.items():
        if value and str(value).strip():
            props[prop_name] = _rt(str(value).strip())

    email = contact.get("email")
    if email:
        props["Email"] = {"email": email}

    linkedin = contact.get("linkedin_url")
    if linkedin:
        props["Person Linkedin Url"] = {"url": linkedin}

    # Seniority — normalized
    seniority = contact.get("seniority")
    if seniority:
        props["Seniority"] = {"select": {"name": _normalize_seniority(seniority)}}

    # Outreach Status
    outreach_status = contact.get("outreach_status")
    if outreach_status and str(outreach_status).strip():
        props["Outreach Status"] = {"select": {"name": str(outreach_status).strip().title()}}

    props["Record Source"] = {"select": {"name": "Apollo"}}
    props["Data Status"] = {"select": {"name": "Raw"}}

    # Stage — Apollo value takes priority; if empty, infer from signals
    stage = contact.get("stage")
    if stage and str(stage).strip():
        props["Stage"] = {"select": {"name": str(stage).strip().title()}}
    else:
        inferred = _infer_contact_stage(contact)
        if inferred and inferred not in ("Customer", "Churned"):
            props["Stage"] = {"select": {"name": inferred}}

    # AI Sales Actions from typed_custom_fields
    typed_fields = contact.get("typed_custom_fields") or {}
    if isinstance(typed_fields, dict):
        ai_actions_raw = typed_fields.get("69d979efebf741000dfbce23") or typed_fields.get("ai_sales_actions")
        if ai_actions_raw and isinstance(ai_actions_raw, str) and ai_actions_raw.strip():
            props["AI Sales Actions"] = _rt(ai_actions_raw.strip())

    # Engagement booleans (defensive — only writes if Apollo explicitly returns field)
    bool_fields = {
        "Email Sent": "email_sent",
        "Email Opened": "email_open",
        "Email Bounced": "email_bounced",
        "Replied": "replied",
        "Meeting Booked": "meeting_booked",
        "Demoed": "demoed",
        "Do Not Call": "do_not_call",
    }
    for notion_field, apollo_key in bool_fields.items():
        if apollo_key in contact and contact[apollo_key] is not None:
            props[notion_field] = {"checkbox": bool(contact[apollo_key])}

    # Intent Strength
    intent_strength = contact.get("intent_strength")
    if intent_strength and str(intent_strength).strip():
        props["Intent Strength"] = _rt(str(intent_strength).strip())

    # Job Change Event
    job_change = contact.get("contact_job_change_event")
    if job_change and isinstance(job_change, dict):
        change_type = job_change.get("type", "")
        old_company = job_change.get("old_company_name", "")
        new_company = job_change.get("new_company_name", "")
        change_summary = f"{change_type}"
        if old_company:
            change_summary += f" | From: {old_company}"
        if new_company:
            change_summary += f" | To: {new_company}"
        props["Job Change Event"] = _rt(change_summary.strip())
        change_date = job_change.get("date") or job_change.get("changed_at")
        if change_date:
            props["Job Change Date"] = {"date": {"start": str(change_date)[:10]}}

    # Primary Intent Score
    primary_intent = contact.get("intent_score_primary")
    if primary_intent:
        props["Primary Intent Score"] = {"number": primary_intent}

    # Company relation
    if company_page_id:
        props["Company"] = {"relation": [{"id": company_page_id}]}

    return props


# ─── Sync Functions ──────────────────────────────────────────────

def sync_companies(accounts: List[Dict], company_lookup: Dict, stats: SyncStats) -> Dict:
    """Sync companies to Notion. Returns updated company_lookup."""
    def process(account):
        aid = account.get("id", "")
        existing = company_lookup.get(f"aid:{aid}")
        props = format_company_from_api(account)

        try:
            if existing:
                update_page(existing, props)
                return "updated", aid, existing
            else:
                page_id = create_page(NOTION_DATABASE_ID_COMPANIES, props)
                return "created", aid, page_id
        except Exception as e:
            logger.error(f"Error syncing company {account.get('name', '?')}: {e}")
            return "error", aid, None

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(process, a): a for a in accounts}
        for i, fut in enumerate(as_completed(futures), 1):
            status, aid, page_id = fut.result()
            if status == "created":
                stats.notion_created_companies += 1
                if page_id:
                    company_lookup[f"aid:{aid}"] = page_id
            elif status == "updated":
                stats.notion_updated_companies += 1
            else:
                stats.failed_companies += 1
            if i % 100 == 0:
                logger.info(
                    f"  Companies progress: {i}/{len(accounts)} "
                    f"(created: {stats.notion_created_companies}, "
                    f"updated: {stats.notion_updated_companies}, "
                    f"failed: {stats.failed_companies})"
                )

    logger.info(
        f"Company sync done: {stats.notion_created_companies} created, "
        f"{stats.notion_updated_companies} updated, "
        f"{stats.failed_companies} failed"
    )
    return company_lookup


def sync_contacts(contacts: List[Dict], company_lookup: Dict, contact_lookup: Dict, stats: SyncStats):
    """Sync contacts to Notion."""
    # Deduplicate
    seen = set()
    unique = []
    for c in contacts:
        cid = c.get("id", "")
        if cid and cid not in seen:
            seen.add(cid)
            unique.append(c)
        elif cid:
            stats.duplicates_prevented += 1

    logger.info(
        f"Contacts to sync: {len(unique)} unique "
        f"(from {len(contacts)}, {len(contacts) - len(unique)} duplicates removed)"
    )

    def process(contact):
        cid = contact.get("id", "")
        email = (contact.get("email") or "").lower()

        existing = contact_lookup.get(f"aid:{cid}")
        if not existing and email:
            existing = contact_lookup.get(f"email:{email}")

        # Find company
        aid = contact.get("account_id", "")
        company_page_id = company_lookup.get(f"aid:{aid}") if aid else None

        props = format_contact_from_api(contact, company_page_id)

        try:
            if existing:
                update_page(existing, props)
                return "updated", cid
            else:
                page_id = create_page(NOTION_DATABASE_ID_CONTACTS, props)
                if page_id:
                    contact_lookup[f"aid:{cid}"] = page_id
                    if email:
                        contact_lookup[f"email:{email}"] = page_id
                return "created", cid
        except Exception as e:
            logger.error(f"Error syncing contact {contact.get('name', '?')}: {e}")
            return "error", cid

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(process, c): c for c in unique}
        for i, fut in enumerate(as_completed(futures), 1):
            status, cid = fut.result()
            if status == "created":
                stats.notion_created_contacts += 1
            elif status == "updated":
                stats.notion_updated_contacts += 1
            else:
                stats.failed_contacts += 1
            if i % 100 == 0:
                logger.info(
                    f"  Contacts progress: {i}/{len(unique)} "
                    f"(created: {stats.notion_created_contacts}, "
                    f"updated: {stats.notion_updated_contacts}, "
                    f"failed: {stats.failed_contacts})"
                )

    logger.info(
        f"Contact sync done: {stats.notion_created_contacts} created, "
        f"{stats.notion_updated_contacts} updated, "
        f"{stats.failed_contacts} failed"
    )


# ─── Company-Centric Post-Sync (v5.0) ────────────────────────
# After contact sync, compute company-level ownership, metrics, and stage.

def compute_company_ownership(
    contacts: List[Dict],
    company_lookup: Dict,
    accounts: Optional[List[Dict]] = None,
):
    """Derive Primary Company Owner + Supporting Owners.

    v5.1 Priority Logic:
    1. If the Apollo Account has `owner_id` → that owner wins directly.
    2. Otherwise → fall back to v5.0 logic (most contacts).
    """
    # Step 0: Build account_id → Apollo owner_id map from current accounts
    account_owner_map: Dict[str, str] = {}
    if accounts:
        for a in accounts:
            aid = a.get("id")
            a_owner_id = a.get("owner_id")
            if aid and a_owner_id:
                account_owner_map[aid] = a_owner_id

    # Step 1: Build contact-based ownership data
    company_data: Dict[str, Dict[str, Dict]] = {}
    for c in contacts:
        account_id = c.get("account_id")
        owner_id = c.get("owner_id")
        if not account_id or not owner_id:
            continue
        owner_name = APOLLO_OWNER_MAP.get(owner_id)
        if not owner_name:
            continue
        if account_id not in company_data:
            company_data[account_id] = {}
        if owner_name not in company_data[account_id]:
            company_data[account_id][owner_name] = {"count": 0, "last_activity": ""}
        company_data[account_id][owner_name]["count"] += 1
        last_activity = c.get("last_activity_date") or ""
        if last_activity > company_data[account_id][owner_name]["last_activity"]:
            company_data[account_id][owner_name]["last_activity"] = last_activity

    # Step 2: Compute Primary + Supporting per company and write to Notion
    candidate_account_ids = set(company_data.keys()) | set(account_owner_map.keys())
    if not candidate_account_ids:
        logger.info("  No company ownership data to compute")
        return

    updated = 0
    skipped = 0
    apollo_wins = 0
    fallback_wins = 0
    apollo_unmapped = 0

    for account_id in candidate_account_ids:
        page_id = company_lookup.get(f"aid:{account_id}")
        if not page_id:
            skipped += 1
            continue

        primary_owner: Optional[str] = None
        supporting: List[str] = []
        all_owners_str: str = ""
        source: str = ""

        # Priority 1 — Apollo Account owner_id
        apollo_owner_id = account_owner_map.get(account_id)
        if apollo_owner_id:
            mapped = APOLLO_OWNER_MAP.get(apollo_owner_id)
            if mapped:
                primary_owner = mapped
                supporting = []
                all_owners_str = mapped
                source = "apollo"
                apollo_wins += 1
                logger.info(f"[Ownership] Using Apollo owner for company {account_id} → {mapped}")
            else:
                apollo_unmapped += 1
                logger.warning(f"[Ownership] Apollo owner_id {apollo_owner_id} not in APOLLO_OWNER_MAP")

        # Priority 2 — Fallback to contact-based (v5.0 logic)
        if not primary_owner and account_id in company_data:
            owners = company_data[account_id]
            sorted_owners = sorted(
                owners.items(), key=lambda x: (-x[1]["count"], -x[1]["last_activity"])
            )
            primary_owner = sorted_owners[0][0]
            supporting = [o[0] for o in sorted_owners[1:]]
            all_owners_str = ", ".join([primary_owner] + supporting)
            source = "contacts"
            fallback_wins += 1

        # Write to Notion
        props = {}
        if primary_owner:
            props[FIELD_PRIMARY_COMPANY_OWNER] = {"select": {"name": primary_owner}}
        if supporting:
            props[FIELD_SUPPORTING_OWNERS] = _rt(", ".join(supporting))
        if all_owners_str:
            props[FIELD_COMPANY_OWNERS] = _rt(all_owners_str)

        if props:
            try:
                update_page(page_id, props)
                updated += 1
            except Exception as e:
                logger.error(f"[Ownership] Failed to update company {account_id}: {e}")

    logger.info(
        f"[Ownership] Done: {updated} updated, {skipped} skipped — "
        f"Apollo wins: {apollo_wins}, Fallback wins: {fallback_wins}, "
        f"Apollo unmapped: {apollo_unmapped}"
    )


def compute_company_metrics(contacts: List[Dict], company_lookup: Dict):
    """Compute company-level metrics from contacts."""
    # { company_page_id: { active, emailed, engaged, last_date } }
    metrics: Dict[str, Dict] = {}

    for c in contacts:
        aid = c.get("account_id")
        if not aid:
            continue
        page_id = company_lookup.get(f"aid:{aid}")
        if not page_id:
            continue
        if page_id not in metrics:
            metrics[page_id] = {
                "active": 0, "emailed": 0, "engaged": 0,
                "last_date": "", "has_email": False,
            }
        m = metrics[page_id]
        m["active"] += 1
        if c.get("email"):
            m["has_email"] = True
        if _contact_has_email_sent(c):
            m["emailed"] += 1
        if c.get("replied") or c.get("meeting_booked"):
            m["engaged"] += 1
        last = c.get("updated_at") or ""
        if last > m["last_date"]:
            m["last_date"] = last

    updated = 0
    for page_id, m in metrics.items():
        props = {
            "Active Contacts": {"number": m["active"]},
            "Emailed Contacts": {"number": m["emailed"]},
            "Engaged Contacts": {"number": m["engaged"]},
            "Last Engagement Date": {"date": {"start": m["last_date"][:10]}} if m["last_date"] else {},
            "Email Availability": {"checkbox": m["has_email"]},
        }
        # Remove empty props
        props = {k: v for k, v in props.items() if v}
        if props:
            try:
                update_page(page_id, props)
                updated += 1
            except Exception as e:
                logger.error(f"[Metrics] Failed to update company: {e}")

    logger.info(f"[Metrics] Updated {updated} companies")


def _preload_company_stages() -> Dict[str, str]:
    """Preload current company stages from Notion."""
    from core.constants import NOTION_DATABASE_ID_COMPANIES
    stages = {}
    has_more = True
    start_cursor = None
    pages_scanned = 0

    logger.info("[Stage] Preloading current company stages from Notion...")

    while has_more:
        body: Dict = {"page_size": 100, "filter": {"property": FIELD_COMPANY_STAGE, "select": {"is_not_empty": True}}}
        if start_cursor:
            body["start_cursor"] = start_cursor

        try:
            resp = notion_request("POST", f"{NOTION_BASE_URL}/databases/{NOTION_DATABASE_ID_COMPANIES}/query", json=body)
            data = resp.json() if resp else {}
        except Exception as e:
            logger.error(f"[Stage] Preload error: {e}")
            break

        for page in data.get("results", []):
            props = page.get("properties", {})
            sel = props.get(FIELD_COMPANY_STAGE, {}).get("select")
            if sel:
                stages[page["id"]] = sel.get("name", "")

        has_more = data.get("has_more", False)
        start_cursor = data.get("next_cursor")
        pages_scanned += 1
        if pages_scanned % 2000 == 0 and pages_scanned:
            logger.info(f"[Stage] Preload progress: {pages_scanned} companies scanned...")

    elapsed = round(time.time() - time.time(), 1)  # Placeholder
    logger.info(f"[Stage] Preload done: {len(stages)} stages loaded")
    return stages


def compute_company_stage(contacts: List[Dict], company_lookup: Dict):
    """Compute company stage from contact signals (v5.0).

    Stage machine: Prospect → Outreach → Engaged → Meeting → Opportunity.
    Never regresses. Never overwrites Customer/Churned.
    """
    # { company_page_id: { has_intent, intent_reasons, has_email } }
    company_signals: Dict[str, Dict] = {}

    for c in contacts:
        aid = c.get("account_id")
        if not aid:
            continue
        page_id = company_lookup.get(f"aid:{aid}")
        if not page_id:
            continue
        if page_id not in company_signals:
            company_signals[page_id] = {
                "has_intent": False,
                "intent_reasons": [],
                "has_email": False,
            }
        s = company_signals[page_id]
        if c.get("meeting_booked"):
            s["has_intent"] = True
            s["intent_reasons"].append("meeting_booked")
        if c.get("replied"):
            s["has_intent"] = True
            s["intent_reasons"].append("replied")
        if c.get("email_opened"):
            s["has_intent"] = True
            s["intent_reasons"].append("email_opened")
        if c.get("email"):
            s["has_email"] = True

    if not company_signals:
        logger.info("[Stage] No company signals found — skipping stage computation")
        return

    # Load current stages (for regression protection)
    current_stages = _preload_company_stages()

    updated = 0
    skipped_unchanged = 0
    for page_id, s in company_signals.items():
        current = current_stages.get(page_id, "")
        if current in ("Customer", "Churned"):
            skipped_unchanged += 1
            continue

        if s["has_intent"]:
            new_stage = "Meeting" if s["has_intent"] else "Outreach"
            if "meeting_booked" in s["intent_reasons"]:
                new_stage = "Meeting"
            elif "replied" in s["intent_reasons"] or "email_opened" in s["intent_reasons"]:
                new_stage = "Engaged"
        elif s["has_email"]:
            new_stage = "Outreach"
        else:
            new_stage = "Prospect"

        if new_stage != current:
            try:
                update_page(page_id, {FIELD_COMPANY_STAGE: {"select": {"name": new_stage}}})
                updated += 1
                logger.info(
                    f"[Stage] {page_id}: {current or '(empty)'} → {new_stage} "
                    f"({', '.join(s['intent_reasons'])})"
                )
            except Exception as e:
                logger.error(f"[Stage] Failed to update company {page_id}: {e}")
        else:
            skipped_unchanged += 1

    logger.info(
        f"[Stage] Done: {updated} updated, {skipped_unchanged} unchanged "
        f"(protected: Customer/Churned)"
    )


# Import time at the end to avoid circular import issues
import time
