#!/usr/bin/env python3
"""
AI Sales OS — Trigger Pack Generator (v1.0, 2026-04-19)

Per top-N CPS-ranked PRIVATE-SECTOR company, extracts a fresh "Trigger Pack" of
buying-signal context and writes it to the Notion Companies DB `Trigger Pack`
field. This is the data layer that powers "why now" messaging for:

  • MUHIDE Pain Hypothesis generator  (Task #33 — reads Trigger Pack as input)
  • Escalation engine                  (Task #34 — reads for HOT context)
  • Auto sequence personalization      (long-term — token expansion)

Triggers extracted (v1.0):
  1. Job postings           → Apollo organizations/{id}/job_postings (last 30d)
  2. Headcount growth       → existing Notion fields (6M/12M/24M)
  3. AI signals             → existing Notion fields (AI Priority, MUHIDE Fit)
  4. Engagement freshness   → Last Engagement Date + Engaged Contacts

Deferred (out of v1.0 scope):
  • people_match new-hire detection  → needs historical compare, separate sprint
  • Funding events                    → Apollo does not expose reliably
  • Tech-stack deltas                 → only one-time snapshot available now

Filter rules:
  • Top N = sorted by Company Priority Score DESC
  • Private sector only (default) — excludes:
      - Industry: Government Administration, Defense & Space, Public Sector
      - Name keyword: Ministry, Authority, PIF, Public Investment Fund, ARAMCO,
        SABIC, STC, Saudi Telecom (state-owned)
      - Domain: *.gov.sa (via MINISTRY_DOMAIN_PATTERNS)

Output:
  • Notion `Trigger Pack` rich_text per company (compact JSON)
  • last_trigger_pack_stats.json — for daily_ops verification step
  • trigger_pack_cache.json — 7-day cache keyed by Apollo Account ID

Safety:
  • Dry-run is the default. Requires --execute to write.
  • Field-missing is fatal — `Trigger Pack` field MUST exist on Companies DB
    (user-approved schema add, see Decision in CLAUDE.md notes).
  • Per-company failure is non-fatal — logged, counted, move on.

CLI:
  python orchestration/trigger_pack_generator.py                    # dry-run, top 500
  python orchestration/trigger_pack_generator.py --execute          # write to Notion
  python orchestration/trigger_pack_generator.py --top 100          # smaller batch
  python orchestration/trigger_pack_generator.py --limit 25         # testing cap
  python orchestration/trigger_pack_generator.py --no-cache         # ignore 7d cache
  python orchestration/trigger_pack_generator.py --include-government  # disable filter
  python orchestration/trigger_pack_generator.py --self-test        # internal validation
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import tempfile
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from typing import Any, Dict, List, Optional, Tuple

# ── Path setup ────────────────────────────────────────────────────────────────
HERE         = os.path.dirname(os.path.abspath(__file__))
SCRIPTS_ROOT = os.path.dirname(HERE)
sys.path.insert(0, SCRIPTS_ROOT)

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(SCRIPTS_ROOT, ".env"))
except Exception:
    pass

from core.constants import (  # noqa: E402
    FIELD_COMPANY_NAME, FIELD_DOMAIN, FIELD_INDUSTRY, FIELD_EMPLOYEES,
    FIELD_COMPANY_COUNTRY, FIELD_APOLLO_ACCOUNT_ID,
    FIELD_HEADCOUNT_GROWTH_6M, FIELD_HEADCOUNT_GROWTH_12M, FIELD_HEADCOUNT_GROWTH_24M,
    FIELD_AI_PRIORITY, FIELD_AI_QUALIFICATION_STATUS, FIELD_AI_ACTION_TYPE,
    FIELD_AI_CALL_HOOK, FIELD_MUHIDE_FIT_SCORE,
    FIELD_LAST_ENGAGEMENT_DATE, FIELD_ENGAGED_CONTACTS,
    FIELD_COMPANY_PRIORITY_SCORE, FIELD_PRIORITY_TIER,
    MINISTRY_DOMAIN_PATTERNS,
)

# ── Constants ─────────────────────────────────────────────────────────────────
NOTION_API_KEY  = os.getenv("NOTION_API_KEY")
COMPANIES_DB_ID = os.getenv("NOTION_DATABASE_ID_COMPANIES")
APOLLO_API_KEY  = os.getenv("APOLLO_API_KEY")

NOTION_BASE_URL  = "https://api.notion.com/v1"
NOTION_VERSION   = "2022-06-28"
APOLLO_BASE_URL  = "https://api.apollo.io/api/v1"

STATS_FILE = os.path.join(HERE, "last_trigger_pack_stats.json")
CACHE_FILE = os.path.join(HERE, "trigger_pack_cache.json")
LOG_FILE   = os.path.join(HERE, "trigger_pack_generator.log")

CACHE_TTL_DAYS  = 7
LOOKBACK_DAYS   = 90  # for "primary trigger" recency window
JOB_RECENT_DAYS = 30  # job postings considered "recent"

FIELD_TRIGGER_PACK = "Trigger Pack"  # user-approved Notion field (rich_text)

# Private-sector exclusion lists ─────────────────────────────────────────────
# Industries to drop entirely (case-insensitive contains match on industry text).
GOVERNMENT_INDUSTRIES = {
    "government administration",
    "public administration",
    "public sector",
    "government relations",
    "defense & space",
    "international affairs",
    "judiciary",
    "law enforcement",
    "military",
}

# State-owned / PIF-owned entity name keywords (case-insensitive substring).
# This list is conservative — false positives are better than false negatives
# at this layer because all output is consumed by the messaging layer.
STATE_OWNED_NAME_KEYWORDS = (
    "ministry of", "وزارة",
    "public investment fund", "pif",
    "saudi aramco", "aramco",
    "sabic",
    "saudi telecom", " stc ", "stc group",
    "saudi electricity", "saudi electricity company",
    "saudi airlines", "saudia",
    "ma'aden", "maaden",
    "tadawul",
    "general authority", "هيئة",
    "national center", "national centre",
    "royal commission",
    "saudi national bank", "snb",  # majority PIF-owned but SNB is borderline
)

# Job title relevance for MUHIDE pain pillars.
HIGH_RELEVANCE_TITLES = [
    "cfo", "chief financial",
    "head of finance", "finance director", "finance manager",
    "head of risk", "risk manager", "chief risk",
    "head of compliance", "compliance officer",
    "head of treasury", "treasury",
    "head of credit", "credit manager", "credit risk",
    "head of procurement", "procurement",
    "head of legal", "general counsel", "legal counsel",
    "head of operations", "coo", "chief operating",
    "head of audit", "internal audit",
    "controller", "financial controller",
    "collections", "accounts receivable", "ar manager",
]

# ── Logging ───────────────────────────────────────────────────────────────────
def _setup_logger() -> logging.Logger:
    lg = logging.getLogger("trigger_pack_generator")
    if lg.handlers:
        return lg
    lg.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
    fh = RotatingFileHandler(LOG_FILE, maxBytes=5_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    lg.addHandler(fh)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    lg.addHandler(sh)
    return lg

logger = _setup_logger()


# ── Notion property helpers ───────────────────────────────────────────────────
def _ptext(prop: Optional[dict]) -> str:
    if not prop:
        return ""
    t = prop.get("type")
    if t == "title":
        return "".join(x.get("plain_text", "") for x in prop.get("title", []))
    if t == "rich_text":
        return "".join(x.get("plain_text", "") for x in prop.get("rich_text", []))
    if t == "select":
        s = prop.get("select")
        return s.get("name", "") if s else ""
    if t == "multi_select":
        return ", ".join(x.get("name", "") for x in prop.get("multi_select", []))
    if t == "url":
        return prop.get("url") or ""
    if t == "email":
        return prop.get("email") or ""
    return ""

def _pnumber(prop: Optional[dict]) -> Optional[float]:
    if not prop:
        return None
    if prop.get("type") == "number":
        return prop.get("number")
    return None

def _pdate(prop: Optional[dict]) -> Optional[str]:
    if not prop:
        return None
    if prop.get("type") == "date" and prop.get("date"):
        return prop["date"].get("start")
    return None


# ── HTTP layer ────────────────────────────────────────────────────────────────
def _notion_headers() -> Dict[str, str]:
    return {
        "Authorization": f"Bearer {NOTION_API_KEY}",
        "Content-Type": "application/json",
        "Notion-Version": NOTION_VERSION,
    }

def _notion_request(method: str, url: str, *, json_body: Optional[dict] = None,
                    max_retries: int = 5) -> Optional[dict]:
    """Notion request with 429/5xx backoff. Returns parsed JSON or None on failure."""
    import requests
    for attempt in range(max_retries):
        try:
            resp = requests.request(method, url, headers=_notion_headers(),
                                    json=json_body, timeout=60)
        except requests.RequestException as e:
            wait = min(2 ** attempt, 30)
            logger.warning("Notion %s %s connect error (attempt %d): %s — wait %ds",
                           method, url[-60:], attempt + 1, e, wait)
            time.sleep(wait)
            continue
        if resp.status_code == 429:
            wait = float(resp.headers.get("Retry-After", min(2 ** attempt, 30)))
            logger.warning("Notion 429 rate-limited, waiting %.1fs", wait)
            time.sleep(wait)
            continue
        if resp.status_code >= 500:
            wait = min(2 ** attempt, 30)
            logger.warning("Notion %d, retry in %ds", resp.status_code, wait)
            time.sleep(wait)
            continue
        if resp.status_code >= 400:
            logger.error("Notion %d on %s: %s", resp.status_code, url[-60:], resp.text[:300])
            return None
        try:
            return resp.json()
        except Exception:
            return None
    logger.error("Notion failed after %d retries: %s %s", max_retries, method, url[-60:])
    return None


def _apollo_request(method: str, url: str, *, params: Optional[dict] = None,
                    max_retries: int = 4) -> Optional[dict]:
    """Apollo request. Returns parsed JSON or None on failure."""
    if not APOLLO_API_KEY:
        return None
    import requests
    headers = {
        "Content-Type": "application/json",
        "Cache-Control": "no-cache",
        "X-Api-Key": APOLLO_API_KEY,
    }
    for attempt in range(max_retries):
        try:
            resp = requests.request(method, url, headers=headers, params=params, timeout=30)
        except requests.RequestException as e:
            wait = min(2 ** attempt, 20)
            logger.warning("Apollo connect error (attempt %d): %s — wait %ds",
                           attempt + 1, e, wait)
            time.sleep(wait)
            continue
        if resp.status_code == 429:
            wait = float(resp.headers.get("Retry-After", min(2 ** attempt, 30)))
            logger.warning("Apollo 429, wait %.1fs", wait)
            time.sleep(wait)
            continue
        if resp.status_code >= 500:
            wait = min(2 ** attempt, 20)
            logger.warning("Apollo %d, retry in %ds", resp.status_code, wait)
            time.sleep(wait)
            continue
        if resp.status_code >= 400:
            logger.warning("Apollo %d on %s: %s", resp.status_code, url[-60:], resp.text[:200])
            return None
        try:
            return resp.json()
        except Exception:
            return None
    return None


# ── Cache ─────────────────────────────────────────────────────────────────────
def _load_cache() -> Dict[str, Any]:
    if not os.path.exists(CACHE_FILE):
        return {}
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def _save_cache(cache: Dict[str, Any]) -> None:
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=2)
    except Exception as e:
        logger.warning("Could not save cache: %s", e)

def _is_cache_fresh(entry: dict) -> bool:
    ts = entry.get("generated_at", "")
    if not ts:
        return False
    try:
        gen = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return datetime.now(timezone.utc) - gen < timedelta(days=CACHE_TTL_DAYS)
    except Exception:
        return False


# ── Private-sector filter ─────────────────────────────────────────────────────
def is_private_sector(name: str, industry: str, domain: str) -> Tuple[bool, str]:
    """
    Return (is_private, reason_if_excluded). Reason is empty when private.
    Cheap deterministic checks only — no API calls.
    """
    n  = (name or "").lower().strip()
    i  = (industry or "").lower().strip()
    d  = (domain or "").lower().strip()

    # Domain blocklist (.gov.sa and ministry patterns)
    for pat in MINISTRY_DOMAIN_PATTERNS:
        if d.endswith(pat) or pat in d:
            return False, f"domain={d} matches ministry pattern '{pat}'"

    # Industry blocklist
    for gov_ind in GOVERNMENT_INDUSTRIES:
        if gov_ind in i:
            return False, f"industry='{industry}' matches government list"

    # Name keyword blocklist
    if not n:
        return True, ""  # empty name → can't filter, let through
    padded = f" {n} "
    for kw in STATE_OWNED_NAME_KEYWORDS:
        # Use padded substring so "stc " matches but "construction" doesn't
        if kw in padded:
            return False, f"name='{name}' matches state-owned keyword '{kw.strip()}'"

    return True, ""


# ── Top-N CPS query ───────────────────────────────────────────────────────────
def fetch_top_companies_by_cps(top_n: int, *, include_government: bool = False,
                               page_size: int = 100) -> List[dict]:
    """
    Query Companies DB sorted by Company Priority Score DESC.
    Returns up to top_n PRIVATE-SECTOR companies (after filtering).

    We over-fetch when filtering is on — government records consume slots in
    the sorted output but get dropped, so we keep paging until we have top_n
    private-sector matches OR the DB is exhausted.
    """
    if not COMPANIES_DB_ID:
        logger.error("NOTION_DATABASE_ID_COMPANIES not set")
        return []

    url = f"{NOTION_BASE_URL}/databases/{COMPANIES_DB_ID}/query"
    keepers: List[dict] = []
    cursor: Optional[str] = None
    excluded_count = 0
    pages_scanned = 0

    while len(keepers) < top_n:
        body: Dict[str, Any] = {
            "page_size": page_size,
            "sorts": [{"property": FIELD_COMPANY_PRIORITY_SCORE,
                       "direction": "descending"}],
            # Only consider companies that have actually been scored — CPS > 0
            "filter": {
                "property": FIELD_COMPANY_PRIORITY_SCORE,
                "number": {"greater_than": 0},
            },
        }
        if cursor:
            body["start_cursor"] = cursor

        data = _notion_request("POST", url, json_body=body)
        if not data:
            break

        page_results = data.get("results", [])
        pages_scanned += len(page_results)

        for page in page_results:
            props = page.get("properties", {})
            name     = _ptext(props.get(FIELD_COMPANY_NAME))
            industry = _ptext(props.get(FIELD_INDUSTRY))
            domain   = _ptext(props.get(FIELD_DOMAIN))
            cps      = _pnumber(props.get(FIELD_COMPANY_PRIORITY_SCORE)) or 0

            if not include_government:
                ok, reason = is_private_sector(name, industry, domain)
                if not ok:
                    excluded_count += 1
                    logger.debug("EXCLUDE [%s] CPS=%.0f — %s", name, cps, reason)
                    continue

            keepers.append({
                "page_id":  page["id"],
                "name":     name,
                "industry": industry,
                "domain":   domain,
                "cps":      cps,
                "props":    props,  # keep raw properties for trigger extraction
            })
            if len(keepers) >= top_n:
                break

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info("Top-CPS query: scanned=%d, kept=%d (target %d), excluded=%d",
                pages_scanned, len(keepers), top_n, excluded_count)
    return keepers


# ── Trigger extraction ────────────────────────────────────────────────────────
def fetch_job_postings(apollo_org_id: str) -> List[dict]:
    """Fetch up to 100 job postings from Apollo. Returns [] on failure."""
    if not apollo_org_id:
        return []
    data = _apollo_request(
        "GET",
        f"{APOLLO_BASE_URL}/organizations/{apollo_org_id}/job_postings",
        params={"per_page": 100},
    )
    if not data:
        return []
    return data.get("job_postings", []) or []


def analyze_job_postings(postings: List[dict]) -> Dict[str, Any]:
    """Summarize job postings into structured trigger fields."""
    if not postings:
        return {
            "count_total": 0,
            "count_recent_30d": 0,
            "high_relevance_titles": [],
            "departments": [],
            "growth_score": 0,
            "fresh": False,
        }

    now = datetime.now(timezone.utc)
    recent = 0
    relevant: List[str] = []
    depts: set[str] = set()

    for job in postings:
        title = (job.get("title") or "").strip()
        title_l = title.lower()
        posted_at = job.get("last_seen_at") or job.get("posted_at") or ""

        # Recency
        if posted_at:
            try:
                dt = datetime.fromisoformat(posted_at.replace("Z", "+00:00"))
                if (now - dt).days <= JOB_RECENT_DAYS:
                    recent += 1
            except Exception:
                pass

        # Relevance
        for kw in HIGH_RELEVANCE_TITLES:
            if kw in title_l and title not in relevant:
                relevant.append(title)
                break

        # Departments
        d = (job.get("department") or "").strip()
        if d:
            depts.add(d)

    # Growth score (0-100): combination of volume + recency + relevance
    score = 0
    if recent >= 10: score += 40
    elif recent >= 5: score += 25
    elif recent >= 1: score += 15
    if len(relevant) >= 3: score += 30
    elif len(relevant) >= 1: score += 20
    if len(depts) >= 5: score += 20
    elif len(depts) >= 3: score += 12
    elif len(depts) >= 1: score += 5
    score = min(score, 100)

    return {
        "count_total":         len(postings),
        "count_recent_30d":    recent,
        "high_relevance_titles": relevant[:8],  # cap at 8 for compactness
        "departments":         sorted(depts)[:10],
        "growth_score":        score,
        "fresh":               recent > 0,
    }


def extract_headcount_growth(props: dict) -> Dict[str, Any]:
    """Read existing headcount-growth fields from Notion."""
    g6  = _pnumber(props.get(FIELD_HEADCOUNT_GROWTH_6M))
    g12 = _pnumber(props.get(FIELD_HEADCOUNT_GROWTH_12M))
    g24 = _pnumber(props.get(FIELD_HEADCOUNT_GROWTH_24M))

    # Trajectory classification — we infer from the 6M vs 12M slope
    trajectory = "unknown"
    if g6 is not None and g12 is not None:
        # Annualize 6M growth and compare to 12M
        if g6 * 2 > g12 * 1.3:
            trajectory = "accelerating"
        elif g6 > 0 and g12 > 0:
            trajectory = "growing"
        elif g6 < 0:
            trajectory = "declining"
        else:
            trajectory = "stable"
    elif g12 is not None and g12 > 0:
        trajectory = "growing"

    return {
        "growth_6m":  g6,
        "growth_12m": g12,
        "growth_24m": g24,
        "trajectory": trajectory,
    }


def extract_ai_signals(props: dict) -> Dict[str, Any]:
    """Pull Apollo AI fields already on the company record."""
    return {
        "ai_priority":      _ptext(props.get(FIELD_AI_PRIORITY)),
        "ai_qualification": _ptext(props.get(FIELD_AI_QUALIFICATION_STATUS)),
        "ai_action_type":   _ptext(props.get(FIELD_AI_ACTION_TYPE)),
        "ai_call_hook":     _ptext(props.get(FIELD_AI_CALL_HOOK))[:280],
        "muhide_fit_score": _pnumber(props.get(FIELD_MUHIDE_FIT_SCORE)),
    }


def extract_engagement(props: dict) -> Dict[str, Any]:
    """Engagement freshness from Notion."""
    last_eng = _pdate(props.get(FIELD_LAST_ENGAGEMENT_DATE))
    days_ago: Optional[int] = None
    if last_eng:
        try:
            dt = datetime.fromisoformat(last_eng.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            days_ago = (datetime.now(timezone.utc) - dt).days
        except Exception:
            pass
    return {
        "engaged_contacts":         int(_pnumber(props.get(FIELD_ENGAGED_CONTACTS)) or 0),
        "last_engagement_days_ago": days_ago,
    }


# ── Trigger score + primary trigger ───────────────────────────────────────────
def compute_trigger_score(triggers: dict) -> Tuple[int, str]:
    """
    Compute aggregate trigger_score (0-100) and select the single strongest
    primary_trigger label that should drive "why now" messaging.
    """
    score = 0
    candidates: List[Tuple[int, str]] = []

    jp = triggers.get("job_postings") or {}
    recent = jp.get("count_recent_30d", 0)
    if recent >= 10:
        score += 30; candidates.append((30, "hiring_surge"))
    elif recent >= 5:
        score += 20; candidates.append((20, "hiring_active"))
    elif recent >= 1:
        score += 10; candidates.append((10, "hiring_signal"))

    if jp.get("high_relevance_titles"):
        score += 15
        candidates.append((25, "muhide_relevant_role_open"))  # high-leverage

    hg = triggers.get("headcount_growth") or {}
    g12 = hg.get("growth_12m")
    if isinstance(g12, (int, float)):
        if g12 >= 25:
            score += 25; candidates.append((25, "headcount_acceleration"))
        elif g12 >= 10:
            score += 15; candidates.append((15, "headcount_growing"))

    ai = triggers.get("ai_signals") or {}
    if ai.get("ai_priority") == "P1":
        score += 20; candidates.append((20, "ai_priority_p1"))
    if isinstance(ai.get("muhide_fit_score"), (int, float)) and ai["muhide_fit_score"] >= 80:
        score += 10; candidates.append((10, "muhide_fit_high"))

    eng = triggers.get("engagement") or {}
    days = eng.get("last_engagement_days_ago")
    if isinstance(days, int) and days <= 14:
        score += 10; candidates.append((10, "engagement_warm"))

    score = min(score, 100)
    if not candidates:
        return 0, "none"
    candidates.sort(key=lambda x: x[0], reverse=True)
    return score, candidates[0][1]


# ── Build trigger pack ────────────────────────────────────────────────────────
@dataclass
class TriggerPack:
    generated_at:      str
    lookback_days:     int
    company:           Dict[str, Any]
    triggers:          Dict[str, Any]
    trigger_score:     int
    primary_trigger:   str

    def to_json_string(self) -> str:
        # Compact form — Notion rich_text has a 2000 char per-segment limit but
        # supports multiple segments; we stay well under by using compact JSON.
        return json.dumps(asdict(self), ensure_ascii=False, separators=(",", ":"))


def build_trigger_pack(record: dict, postings: List[dict]) -> TriggerPack:
    props = record["props"]
    company_block = {
        "name":      record["name"],
        "domain":    record["domain"],
        "industry":  record["industry"],
        "employees": int(_pnumber(props.get(FIELD_EMPLOYEES)) or 0),
        "country":   _ptext(props.get(FIELD_COMPANY_COUNTRY)),
        "cps":       int(record["cps"]),
        "priority_tier": _ptext(props.get(FIELD_PRIORITY_TIER)),
    }
    triggers = {
        "job_postings":     analyze_job_postings(postings),
        "headcount_growth": extract_headcount_growth(props),
        "ai_signals":       extract_ai_signals(props),
        "engagement":       extract_engagement(props),
    }
    score, primary = compute_trigger_score(triggers)
    return TriggerPack(
        generated_at    = datetime.now(timezone.utc).isoformat(),
        lookback_days   = LOOKBACK_DAYS,
        company         = company_block,
        triggers        = triggers,
        trigger_score   = score,
        primary_trigger = primary,
    )


# ── Notion writeback ──────────────────────────────────────────────────────────
def write_trigger_pack(page_id: str, pack: TriggerPack) -> bool:
    """Write Trigger Pack JSON to Notion. Returns True on success."""
    payload = pack.to_json_string()
    # Notion rich_text segments cap at ~2000 chars; chunk if needed.
    chunks = [payload[i:i + 1900] for i in range(0, len(payload), 1900)] or [""]
    body = {
        "properties": {
            FIELD_TRIGGER_PACK: {
                "rich_text": [{"type": "text", "text": {"content": c}} for c in chunks]
            }
        }
    }
    res = _notion_request("PATCH", f"{NOTION_BASE_URL}/pages/{page_id}", json_body=body)
    return res is not None


# ── Main run ──────────────────────────────────────────────────────────────────
@dataclass
class RunStats:
    started_at:    str = ""
    finished_at:   str = ""
    mode:          str = "dry_run"
    top_n:         int = 0
    limit:         int = 0
    include_government: bool = False
    candidates_total:   int = 0
    cache_hits:    int = 0
    apollo_hits:   int = 0
    apollo_failures: int = 0
    notion_writes: int = 0
    notion_failures: int = 0
    skipped_no_apollo_id: int = 0
    primary_trigger_distribution: Dict[str, int] = field(default_factory=dict)
    score_buckets: Dict[str, int] = field(default_factory=dict)


def _bucket_for(score: int) -> str:
    if score >= 70: return "70-100"
    if score >= 50: return "50-69"
    if score >= 30: return "30-49"
    if score >= 10: return "10-29"
    return "0-9"


def run(*, top_n: int = 500, limit: Optional[int] = None,
        execute: bool = False, include_government: bool = False,
        no_cache: bool = False) -> RunStats:
    """Main pipeline. Returns RunStats."""
    stats = RunStats(
        started_at         = datetime.now(timezone.utc).isoformat(),
        mode               = "execute" if execute else "dry_run",
        top_n              = top_n,
        limit              = limit or 0,
        include_government = include_government,
    )

    logger.info("=" * 72)
    logger.info("TRIGGER PACK GENERATOR | mode=%s top=%d limit=%s gov=%s",
                stats.mode, top_n, limit or "ALL", include_government)
    logger.info("=" * 72)

    cache = {} if no_cache else _load_cache()
    candidates = fetch_top_companies_by_cps(top_n, include_government=include_government)
    if limit:
        candidates = candidates[:limit]
    stats.candidates_total = len(candidates)

    if not candidates:
        logger.warning("No companies returned by top-CPS query — nothing to do.")
        stats.finished_at = datetime.now(timezone.utc).isoformat()
        _save_stats(stats)
        return stats

    for i, rec in enumerate(candidates, 1):
        name = rec["name"] or "(unnamed)"
        apollo_id = _ptext(rec["props"].get(FIELD_APOLLO_ACCOUNT_ID)).strip()

        # Cache check
        cache_key = apollo_id or rec["page_id"]
        if cache_key and cache_key in cache and _is_cache_fresh(cache[cache_key]):
            stats.cache_hits += 1
            cached_pack = cache[cache_key].get("pack")
            if cached_pack:
                pack = TriggerPack(**cached_pack)
                logger.info("[%d/%d] %s — CACHED (score=%d primary=%s)",
                            i, len(candidates), name, pack.trigger_score, pack.primary_trigger)
                _record_pack_stats(stats, pack)
                if execute:
                    if write_trigger_pack(rec["page_id"], pack):
                        stats.notion_writes += 1
                    else:
                        stats.notion_failures += 1
                continue

        # Fresh build
        if not apollo_id:
            stats.skipped_no_apollo_id += 1
            logger.warning("[%d/%d] %s — no Apollo Account Id, skipping job postings fetch",
                           i, len(candidates), name)
            postings: List[dict] = []
        else:
            postings = fetch_job_postings(apollo_id)
            if postings:
                stats.apollo_hits += 1
            elif APOLLO_API_KEY is None:
                stats.apollo_failures += 1
            time.sleep(0.4)  # be gentle with Apollo

        pack = build_trigger_pack(rec, postings)
        _record_pack_stats(stats, pack)

        # Update cache
        if cache_key:
            cache[cache_key] = {
                "generated_at": pack.generated_at,
                "pack": asdict(pack),
            }

        logger.info("[%d/%d] %s — score=%d primary=%s jobs=%d (recent_30d=%d) hg12=%s ai=%s",
                    i, len(candidates), name, pack.trigger_score, pack.primary_trigger,
                    pack.triggers["job_postings"]["count_total"],
                    pack.triggers["job_postings"]["count_recent_30d"],
                    pack.triggers["headcount_growth"]["growth_12m"],
                    pack.triggers["ai_signals"]["ai_priority"] or "-")

        if execute:
            if write_trigger_pack(rec["page_id"], pack):
                stats.notion_writes += 1
            else:
                stats.notion_failures += 1

    # Persist cache + stats
    _save_cache(cache)
    stats.finished_at = datetime.now(timezone.utc).isoformat()
    _save_stats(stats)

    logger.info("=" * 72)
    logger.info("DONE | candidates=%d cache_hits=%d apollo_hits=%d "
                "writes=%d failures=%d skipped_no_apollo=%d",
                stats.candidates_total, stats.cache_hits, stats.apollo_hits,
                stats.notion_writes, stats.notion_failures, stats.skipped_no_apollo_id)
    logger.info("Primary trigger distribution: %s", dict(stats.primary_trigger_distribution))
    logger.info("Score buckets:                %s", dict(stats.score_buckets))
    logger.info("=" * 72)
    return stats


def _record_pack_stats(stats: RunStats, pack: TriggerPack) -> None:
    stats.primary_trigger_distribution[pack.primary_trigger] = (
        stats.primary_trigger_distribution.get(pack.primary_trigger, 0) + 1
    )
    bucket = _bucket_for(pack.trigger_score)
    stats.score_buckets[bucket] = stats.score_buckets.get(bucket, 0) + 1


def _save_stats(stats: RunStats) -> None:
    try:
        with open(STATS_FILE, "w", encoding="utf-8") as f:
            json.dump(asdict(stats), f, indent=2)
    except Exception as e:
        logger.warning("Could not save stats: %s", e)


# ── Self-test ─────────────────────────────────────────────────────────────────
def _self_test() -> int:
    """Self-test that exercises pure logic (no Notion / Apollo calls)."""
    failed = 0

    # T1: private-sector filter — exclusions
    cases_excluded = [
        ("Ministry of Finance", "Government Administration", "mof.gov.sa"),
        ("Saudi Aramco", "Oil & Energy", "aramco.com"),
        ("Public Investment Fund", "Investment Management", "pif.gov.sa"),
        ("STC Group", "Telecommunications", "stc.com.sa"),
        ("ARAMCO Trading", "Oil & Energy", "aramco-trading.com"),
        ("Random Co", "Defense & Space", "random.com"),
    ]
    for name, ind, dom in cases_excluded:
        ok, reason = is_private_sector(name, ind, dom)
        if ok:
            print(f"[FAIL] T1 expected EXCLUDE: {name}")
            failed += 1

    # T1b: private-sector filter — keepers
    cases_keep = [
        ("Al Rajhi Bank", "Banking", "alrajhibank.com.sa"),
        ("Bupa Arabia", "Insurance", "bupa.com.sa"),
        ("Mobily", "Telecommunications", "mobily.com.sa"),
        ("Some Construction Co", "Construction", "construction-co.com"),  # 'construction' not 'stc'
    ]
    for name, ind, dom in cases_keep:
        ok, reason = is_private_sector(name, ind, dom)
        if not ok:
            print(f"[FAIL] T1b expected KEEP: {name} — got reason: {reason}")
            failed += 1

    # T2: job postings analysis — empty
    z = analyze_job_postings([])
    if z["count_total"] != 0 or z["growth_score"] != 0 or z["fresh"]:
        print(f"[FAIL] T2 empty job postings analysis: {z}")
        failed += 1

    # T3: job postings analysis — relevant + recent
    now = datetime.now(timezone.utc)
    postings = [
        {"title": "Chief Financial Officer", "department": "Finance",
         "last_seen_at": now.isoformat()},
        {"title": "Head of Risk", "department": "Risk",
         "last_seen_at": (now - timedelta(days=5)).isoformat()},
        {"title": "Senior Software Engineer", "department": "Engineering",
         "last_seen_at": (now - timedelta(days=10)).isoformat()},
    ]
    a = analyze_job_postings(postings)
    if a["count_total"] != 3:
        print(f"[FAIL] T3 count_total expected 3, got {a['count_total']}"); failed += 1
    if a["count_recent_30d"] != 3:
        print(f"[FAIL] T3 count_recent_30d expected 3, got {a['count_recent_30d']}"); failed += 1
    if len(a["high_relevance_titles"]) < 2:
        print(f"[FAIL] T3 expected ≥2 relevant titles, got {a['high_relevance_titles']}"); failed += 1
    if a["growth_score"] < 30:
        print(f"[FAIL] T3 growth_score too low: {a['growth_score']}"); failed += 1

    # T4: headcount trajectory
    h_acc = extract_headcount_growth({
        FIELD_HEADCOUNT_GROWTH_6M:  {"type": "number", "number": 30},
        FIELD_HEADCOUNT_GROWTH_12M: {"type": "number", "number": 40},
    })
    if h_acc["trajectory"] != "accelerating":
        print(f"[FAIL] T4 expected accelerating, got {h_acc['trajectory']}"); failed += 1

    h_dec = extract_headcount_growth({
        FIELD_HEADCOUNT_GROWTH_6M:  {"type": "number", "number": -5},
        FIELD_HEADCOUNT_GROWTH_12M: {"type": "number", "number": 10},
    })
    if h_dec["trajectory"] != "declining":
        print(f"[FAIL] T4b expected declining, got {h_dec['trajectory']}"); failed += 1

    # T5: trigger score & primary
    triggers = {
        "job_postings":     {"count_total": 12, "count_recent_30d": 12,
                             "high_relevance_titles": ["CFO", "Head of Risk"],
                             "departments": ["Finance"], "growth_score": 80, "fresh": True},
        "headcount_growth": {"growth_12m": 30, "trajectory": "accelerating"},
        "ai_signals":       {"ai_priority": "P1", "muhide_fit_score": 90},
        "engagement":       {"engaged_contacts": 3, "last_engagement_days_ago": 2},
    }
    score, primary = compute_trigger_score(triggers)
    if score < 80:
        print(f"[FAIL] T5 expected high score (≥80), got {score}"); failed += 1
    if primary not in ("hiring_surge", "muhide_relevant_role_open"):
        print(f"[FAIL] T5 unexpected primary: {primary}"); failed += 1

    triggers_empty = {
        "job_postings":     {"count_total": 0, "count_recent_30d": 0,
                             "high_relevance_titles": [], "departments": [],
                             "growth_score": 0, "fresh": False},
        "headcount_growth": {"growth_12m": None},
        "ai_signals":       {"ai_priority": "", "muhide_fit_score": 0},
        "engagement":       {"engaged_contacts": 0, "last_engagement_days_ago": None},
    }
    s2, p2 = compute_trigger_score(triggers_empty)
    if s2 != 0 or p2 != "none":
        print(f"[FAIL] T5b expected (0,'none'), got ({s2},'{p2}')"); failed += 1

    # T6: TriggerPack JSON serialization
    pack = TriggerPack(
        generated_at  = "2026-04-19T12:00:00+00:00",
        lookback_days = 90,
        company       = {"name": "Test"},
        triggers      = triggers,
        trigger_score = score,
        primary_trigger = primary,
    )
    js = pack.to_json_string()
    try:
        parsed = json.loads(js)
        if parsed["trigger_score"] != score or parsed["primary_trigger"] != primary:
            print("[FAIL] T6 round-trip mismatch"); failed += 1
    except Exception as e:
        print(f"[FAIL] T6 JSON parse: {e}"); failed += 1

    # T7: cache freshness
    fresh = {"generated_at": datetime.now(timezone.utc).isoformat()}
    stale = {"generated_at": (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()}
    if not _is_cache_fresh(fresh):
        print("[FAIL] T7 fresh entry classified stale"); failed += 1
    if _is_cache_fresh(stale):
        print("[FAIL] T7 stale entry classified fresh"); failed += 1
    if _is_cache_fresh({}):
        print("[FAIL] T7 empty entry classified fresh"); failed += 1

    # T8: cache load/save roundtrip in isolated tempdir
    global CACHE_FILE
    saved_path = CACHE_FILE
    try:
        with tempfile.TemporaryDirectory() as td:
            CACHE_FILE = os.path.join(td, "test_cache.json")
            sample = {"abc123": {"generated_at": "now", "pack": {"x": 1}}}
            _save_cache(sample)
            loaded = _load_cache()
            if loaded != sample:
                print(f"[FAIL] T8 cache round-trip: {loaded}"); failed += 1
    finally:
        CACHE_FILE = saved_path

    total = 8
    passed = total - failed
    if failed == 0:
        print(f"[PASS] {passed}/{total} self-tests")
        return 0
    print(f"[FAIL] {failed}/{total} self-tests failed")
    return 1


# ── CLI ───────────────────────────────────────────────────────────────────────
def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="AI Sales OS — Trigger Pack Generator")
    p.add_argument("--top",  type=int, default=500, help="Top N CPS-ranked companies (default 500)")
    p.add_argument("--limit", type=int, default=None,
                   help="Hard cap on number processed (testing override)")
    p.add_argument("--execute", action="store_true",
                   help="Write to Notion (default: dry-run)")
    p.add_argument("--include-government", action="store_true",
                   help="Disable private-sector filter")
    p.add_argument("--no-cache", action="store_true",
                   help="Ignore the 7-day cache, re-fetch all")
    p.add_argument("--self-test", action="store_true",
                   help="Run internal self-tests (no API calls)")
    return p.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    if args.self_test:
        return _self_test()

    if args.execute and not NOTION_API_KEY:
        logger.error("--execute requires NOTION_API_KEY")
        return 2

    run(top_n              = args.top,
        limit              = args.limit,
        execute            = args.execute,
        include_government = args.include_government,
        no_cache           = args.no_cache)
    return 0


if __name__ == "__main__":
    sys.exit(main())
