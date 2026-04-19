#!/usr/bin/env python3
"""
AI Sales OS — MUHIDE Pain Hypothesis Generator (v1.0, 2026-04-19)

Per private-sector top-CPS company with a populated Trigger Pack, uses Claude
to produce a structured MUHIDE Pain Hypothesis: account-level pain pillars,
the primary "why now" narrative, per-persona specific pain + angle + opening
hook, and an anti-ICP risk check against MUHIDE's hard-reject list. Writes
the result to the Notion `MUHIDE Pain Hypothesis` rich_text field.

Inputs (already on each company):
  • Firmographics          — Name, Industry, Employees, Country, Annual Revenue,
                             Keywords, Technologies (from daily_sync enrich)
  • Trigger Pack           — JSON written by orchestration/trigger_pack_generator
  • AI signals             — AI Priority, AI Qualification, AI Call Hook,
                             MUHIDE Fit Score, Priority Tier, CPS

Consumers (once Pain Hypothesis is populated):
  • auto-sequence variant chooser → selects persona sequence by primary_persona
  • escalation_engine      → uses opening_hook for first-touch message
  • Morning brief / exec   → surfaces pain-first narratives per account

Output JSON shape (truncated):
  {
    "generated_at":   "2026-04-19T12:00:00Z",
    "model":          "claude-...",
    "account":        {"name", "cps", "industry", ...},
    "account_pain":   {"summary", "pain_pillars": [...], "why_now"},
    "personas":       [{"persona", "specific_pain", "primary_angle",
                        "opening_hook", "recommended_sequence", "confidence"}],
    "primary_persona": "CFO|CEO|Sales|Legal",
    "anti_icp_risk":   {"flag": bool, "reasons": [...]},
    "disqualify":      bool
  }

CLI:
  python orchestration/muhide_pain_hypothesis.py                         # dry-run, new-only
  python orchestration/muhide_pain_hypothesis.py --new-only --execute    # write pains
  python orchestration/muhide_pain_hypothesis.py --all --execute         # re-run everyone
  python orchestration/muhide_pain_hypothesis.py --limit 5               # testing cap
  python orchestration/muhide_pain_hypothesis.py --no-cache              # ignore 30d cache
  python orchestration/muhide_pain_hypothesis.py --self-test             # pure-logic tests

Safety:
  • Dry-run is the default. Requires --execute to write.
  • Without ANTHROPIC_API_KEY, the run aborts (no silent fallback — the value
    of this module IS the LLM synthesis; returning a stub would be misleading).
  • Per-company failure is non-fatal — logged and counted.
  • 30-day cache keyed by Apollo Account ID (or page ID fallback) prevents
    redundant Claude spend when the Trigger Pack hasn't changed.
"""
from __future__ import annotations

import argparse
import hashlib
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
    FIELD_ANNUAL_REVENUE, FIELD_REVENUE_RANGE,
    FIELD_KEYWORDS, FIELD_TECHNOLOGIES, FIELD_SHORT_DESCRIPTION,
    FIELD_AI_PRIORITY, FIELD_AI_QUALIFICATION_STATUS, FIELD_AI_CALL_HOOK,
    FIELD_MUHIDE_FIT_SCORE,
    FIELD_COMPANY_PRIORITY_SCORE, FIELD_PRIORITY_TIER,
)

# ── Constants ─────────────────────────────────────────────────────────────────
NOTION_API_KEY     = os.getenv("NOTION_API_KEY")
COMPANIES_DB_ID    = os.getenv("NOTION_DATABASE_ID_COMPANIES")
ANTHROPIC_API_KEY  = os.getenv("ANTHROPIC_API_KEY")

NOTION_BASE_URL    = "https://api.notion.com/v1"
NOTION_VERSION     = "2022-06-28"
ANTHROPIC_BASE_URL = "https://api.anthropic.com/v1"
ANTHROPIC_VERSION  = "2023-06-01"

CLAUDE_MODEL       = "claude-sonnet-4-20250514"
CLAUDE_MAX_TOKENS  = 2500
CLAUDE_TIMEOUT_S   = 90

STATS_FILE = os.path.join(HERE, "last_muhide_pain_stats.json")
CACHE_FILE = os.path.join(HERE, "muhide_pain_cache.json")
LOG_FILE   = os.path.join(HERE, "muhide_pain_hypothesis.log")

CACHE_TTL_DAYS = 30  # pain hypothesis drifts more slowly than triggers

# User-approved Notion field names (added manually to Companies DB)
FIELD_TRIGGER_PACK           = "Trigger Pack"
FIELD_MUHIDE_PAIN_HYPOTHESIS = "MUHIDE Pain Hypothesis"

# Canonical MUHIDE personas (persona codes used throughout output)
PERSONAS = ("CEO", "CFO", "Sales", "Legal")

# Valid primary angles from the MUHIDE messaging hierarchy
VALID_ANGLES = {
    "control", "clarity", "enforceability", "risk",
    "cash", "scale", "compliance", "governance",
}


# ── Logging ───────────────────────────────────────────────────────────────────
def _setup_logger() -> logging.Logger:
    lg = logging.getLogger("muhide_pain_hypothesis")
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


# ── HTTP layer ────────────────────────────────────────────────────────────────
def _notion_headers() -> Dict[str, str]:
    return {
        "Authorization": f"Bearer {NOTION_API_KEY}",
        "Content-Type":  "application/json",
        "Notion-Version": NOTION_VERSION,
    }


def _notion_request(method: str, url: str, *, json_body: Optional[dict] = None,
                    max_retries: int = 5) -> Optional[dict]:
    """Notion request with 429/5xx backoff. Returns parsed JSON or None."""
    import requests
    for attempt in range(max_retries):
        try:
            resp = requests.request(method, url, headers=_notion_headers(),
                                    json=json_body, timeout=60)
        except requests.RequestException as e:
            wait = min(2 ** attempt, 30)
            logger.warning("Notion %s connect error (attempt %d): %s — wait %ds",
                           method, attempt + 1, e, wait)
            time.sleep(wait); continue
        if resp.status_code == 429:
            wait = float(resp.headers.get("Retry-After", min(2 ** attempt, 30)))
            logger.warning("Notion 429, wait %.1fs", wait)
            time.sleep(wait); continue
        if resp.status_code >= 500:
            wait = min(2 ** attempt, 30)
            logger.warning("Notion %d, retry %ds", resp.status_code, wait)
            time.sleep(wait); continue
        if resp.status_code >= 400:
            logger.error("Notion %d on %s: %s",
                         resp.status_code, url[-60:], resp.text[:300])
            return None
        try:
            return resp.json()
        except Exception:
            return None
    return None


def _anthropic_call(prompt: str) -> Optional[Dict[str, Any]]:
    """Call Claude API. Returns parsed JSON dict or None on failure."""
    if not ANTHROPIC_API_KEY:
        logger.error("ANTHROPIC_API_KEY missing — cannot synthesize hypothesis")
        return None
    import requests
    headers = {
        "x-api-key":         ANTHROPIC_API_KEY,
        "anthropic-version": ANTHROPIC_VERSION,
        "content-type":      "application/json",
    }
    body = {
        "model":      CLAUDE_MODEL,
        "max_tokens": CLAUDE_MAX_TOKENS,
        "messages":   [{"role": "user", "content": prompt}],
    }
    try:
        resp = requests.post(f"{ANTHROPIC_BASE_URL}/messages", headers=headers,
                             json=body, timeout=CLAUDE_TIMEOUT_S)
    except Exception as e:
        logger.error("Claude connect error: %s", e)
        return None
    if resp.status_code == 429:
        logger.warning("Claude 429 — waiting 30s and retrying once")
        time.sleep(30)
        try:
            resp = requests.post(f"{ANTHROPIC_BASE_URL}/messages", headers=headers,
                                 json=body, timeout=CLAUDE_TIMEOUT_S)
        except Exception as e:
            logger.error("Claude retry failed: %s", e)
            return None
    if resp.status_code >= 400:
        logger.error("Claude %d: %s", resp.status_code, resp.text[:400])
        return None
    try:
        data    = resp.json()
        content = (data.get("content") or [{}])[0].get("text", "")
    except Exception as e:
        logger.error("Claude parse outer: %s", e)
        return None
    return _parse_json_from_model_reply(content)


def _parse_json_from_model_reply(text: str) -> Optional[Dict[str, Any]]:
    """Extract JSON from a Claude reply, tolerating markdown code fences."""
    if not text:
        return None
    s = text.strip()
    # Strip ```json ... ``` or ``` ... ```
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\s*\n?", "", s)
        s = re.sub(r"\n?```\s*$", "", s)
    # Find the first { and the last } — some replies prepend/append text
    first = s.find("{")
    last  = s.rfind("}")
    if first == -1 or last == -1 or last <= first:
        logger.warning("No JSON object found in Claude reply (first 120 chars): %s",
                       text[:120])
        return None
    candidate = s[first:last + 1]
    try:
        return json.loads(candidate)
    except Exception as e:
        logger.warning("JSON parse failure: %s — first 200 chars: %s", e, candidate[:200])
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


def _is_cache_fresh(entry: dict, trigger_fingerprint: str) -> bool:
    """Cache is fresh when generated within TTL AND trigger fingerprint matches.
    If the Trigger Pack changed since the last hypothesis, invalidate the cache."""
    ts = entry.get("generated_at", "")
    fp = entry.get("trigger_fingerprint", "")
    if not ts:
        return False
    try:
        gen = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return False
    if datetime.now(timezone.utc) - gen >= timedelta(days=CACHE_TTL_DAYS):
        return False
    if fp and trigger_fingerprint and fp != trigger_fingerprint:
        return False
    return True


def _fingerprint_trigger_pack(tp_json: str) -> str:
    """Stable hash of the Trigger Pack JSON so cache invalidates when triggers
    change. We fingerprint the whole string rather than the parsed structure
    because string equality is enough and cheap."""
    if not tp_json:
        return ""
    return hashlib.sha1(tp_json.encode("utf-8")).hexdigest()


# ── Trigger Pack parse ────────────────────────────────────────────────────────
def _read_trigger_pack(props: dict) -> Tuple[str, Optional[Dict[str, Any]]]:
    """Return (raw_json_string, parsed_dict_or_None) for a company's Trigger Pack."""
    raw = _ptext(props.get(FIELD_TRIGGER_PACK)).strip()
    if not raw:
        return "", None
    try:
        return raw, json.loads(raw)
    except Exception as e:
        logger.warning("Trigger Pack parse failure: %s", e)
        return raw, None


# ── Firmographics snapshot ────────────────────────────────────────────────────
def build_firmographics(props: dict) -> Dict[str, Any]:
    """Extract firmographic fields already synced to Notion."""
    return {
        "name":        _ptext(props.get(FIELD_COMPANY_NAME)),
        "domain":      _ptext(props.get(FIELD_DOMAIN)),
        "industry":    _ptext(props.get(FIELD_INDUSTRY)),
        "employees":   int(_pnumber(props.get(FIELD_EMPLOYEES)) or 0),
        "country":     _ptext(props.get(FIELD_COMPANY_COUNTRY)),
        "revenue_est": _ptext(props.get(FIELD_REVENUE_RANGE))
                       or (str(int(_pnumber(props.get(FIELD_ANNUAL_REVENUE)) or 0))
                           if _pnumber(props.get(FIELD_ANNUAL_REVENUE)) else ""),
        "keywords":    _ptext(props.get(FIELD_KEYWORDS))[:400],
        "technologies": _ptext(props.get(FIELD_TECHNOLOGIES))[:400],
        "description": _ptext(props.get(FIELD_SHORT_DESCRIPTION))[:600],
        "cps":         int(_pnumber(props.get(FIELD_COMPANY_PRIORITY_SCORE)) or 0),
        "priority_tier":     _ptext(props.get(FIELD_PRIORITY_TIER)),
        "ai_priority":       _ptext(props.get(FIELD_AI_PRIORITY)),
        "ai_qualification":  _ptext(props.get(FIELD_AI_QUALIFICATION_STATUS)),
        "ai_call_hook":      _ptext(props.get(FIELD_AI_CALL_HOOK))[:280],
        "muhide_fit_score":  int(_pnumber(props.get(FIELD_MUHIDE_FIT_SCORE)) or 0),
    }


# ── Prompt ────────────────────────────────────────────────────────────────────
MUHIDE_DOCTRINE = """\
MUHIDE POSITIONING (do not invent features):
MUHIDE is governed trade infrastructure for KSA B2B companies selling on credit.
It connects: agreement → delivery → evidence → enforcement → liquidity — in one
workflow. Not a financing-only product. Not a collections-only product.

The ideal customer is a SUPPLIER that sells on credit to buyers and has
leverage to require those buyers to adopt a governed workflow.

MESSAGING HIERARCHY (use this priority order; never lead with financing unless
the persona is finance-led AND the pain is already established):
  1. Control           — business decisions controlled by us, not disputes
  2. Clarity           — what was agreed, delivered, owed — one source of truth
  3. Enforceability    — documented obligations that hold up when needed
  4. Risk reduction    — AR / bad-debt exposure down
  5. Cash / financing  — governed receivables become usable liquidity
  6. Scale             — grow credit volume without growing chaos

PERSONAS (only these four — use these exact codes in output):
  • CEO    — owner / founder. Cares about growth + control + risk. Does not
             want disputes running the business. Wants to scale on credit
             without exposure.
  • CFO    — finance leader. Cares about AR, cash predictability, provisions.
             Wants to turn receivables into governed, usable assets.
  • Sales  — head of sales / commercial. Wants to win on stronger terms
             without exposing the company. Credit-enabled deal velocity.
  • Legal  — head of legal / compliance / GC. Cares about evidence,
             enforceability, signatory governance, audit trails.

ANTI-ICP HARD REJECTS (set disqualify=true if any clearly applies):
  • Government / quasi-government / PIF-owned entity
  • Cash-only business — no meaningful credit receivables
  • Supplier is weaker than buyer (can't enforce adoption)
  • Wants emergency financing only, no appetite for governance
  • No realistic CEO/CFO access
  • No realistic first buyer inside 30 days of activation
"""


PROMPT_TEMPLATE = """\
You are MUHIDE's senior GTM strategist. Produce a structured pain hypothesis
for the account below. Your output MUST be a single valid JSON object — no
markdown fences, no preamble, no trailing commentary.

{doctrine}

INPUT — FIRMOGRAPHICS:
{firmographics_json}

INPUT — TRIGGER PACK (fresh signals extracted from Apollo + Notion today):
{trigger_pack_json}

YOUR TASK:
Return a JSON object with EXACTLY this schema:

{{
  "account_pain": {{
    "summary":        "2-3 sentence diagnosis of the commercial pain MUHIDE
                       would address at this account. Anchor to firmographics
                       and triggers — do NOT use generic copy.",
    "pain_pillars":   ["pillar1", "pillar2", ...],   // 1-4 from:
                                                     // dispute_cost,
                                                     // dso_cash_lock,
                                                     // evidence_gaps,
                                                     // enforcement_weakness,
                                                     // governance_drag,
                                                     // collection_overhead,
                                                     // credit_risk_exposure
    "why_now":        "1-sentence tied to the strongest signal in the
                       Trigger Pack (hiring, headcount growth, AI signal,
                       recent engagement). Must reference the specific signal."
  }},
  "personas": [
    {{
      "persona":              "CEO" | "CFO" | "Sales" | "Legal",
      "specific_pain":        "1-2 sentences, persona-specific",
      "primary_angle":        "control" | "clarity" | "enforceability" |
                              "risk" | "cash" | "scale" | "compliance" |
                              "governance",
      "opening_hook":         "≤140 chars. First-line of a cold email or call.
                               Must reference the trigger or firmographic fact
                               — no generic hooks.",
      "recommended_sequence": "Short code, e.g. CEO_Risk_Control |
                               CEO_Sales_Focus | CFO_Net90 | Sales_Winning_Credit |
                               Legal_Evidence",
      "confidence":           "high" | "medium" | "low"
    }}
    // INCLUDE ALL 4 PERSONAS (CEO, CFO, Sales, Legal). Rank them by
    // suitability for THIS account. If a persona is not a good fit here,
    // you may still include it but set confidence="low".
  ],
  "primary_persona":  "CEO" | "CFO" | "Sales" | "Legal",   // the persona to
                                                           // lead with
  "anti_icp_risk":    {{
    "flag":    true | false,
    "reasons": ["short reason1", ...]
  }},
  "disqualify":       true | false                          // only true if
                                                           // clearly anti-ICP
}}

RULES:
- Return ONLY the JSON object. No markdown. No explanation.
- Never invent MUHIDE features that are not in the doctrine.
- Never cite a trigger that is not in the Trigger Pack input.
- "primary_angle" values must come from the MESSAGING HIERARCHY list.
- "personas" array must include all 4 of {PERSONAS}.
- If the account is clearly government / PIF-owned / quasi-government, set
  disqualify=true, flag=true, reasons=["government_or_state_owned"], and you
  may still produce a short pain summary but mark every persona as low
  confidence.
- If the Trigger Pack is empty or weak, say so in why_now ("no strong
  trigger — firmographic fit only") and lower persona confidence.
"""


def build_prompt(firmographics: Dict[str, Any],
                 trigger_pack: Optional[Dict[str, Any]],
                 trigger_pack_raw: str) -> str:
    # Prefer the parsed dict if we have it, fall back to raw JSON string
    if trigger_pack:
        tp_json = json.dumps(trigger_pack, ensure_ascii=False, indent=2)
    elif trigger_pack_raw:
        tp_json = trigger_pack_raw
    else:
        tp_json = "{}"

    return PROMPT_TEMPLATE.format(
        doctrine             = MUHIDE_DOCTRINE,
        firmographics_json   = json.dumps(firmographics, ensure_ascii=False, indent=2),
        trigger_pack_json    = tp_json[:6000],  # hard cap so we don't blow context
        PERSONAS             = list(PERSONAS),
    )


# ── Validation of model output ────────────────────────────────────────────────
def validate_hypothesis(h: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Return (ok, errors). An ok=False hypothesis is still returned to the
    caller but is flagged in stats and not cached."""
    errs: List[str] = []
    if not isinstance(h, dict):
        return False, ["not_a_dict"]

    ap = h.get("account_pain")
    if not isinstance(ap, dict):
        errs.append("account_pain_missing")
    else:
        if not ap.get("summary"):
            errs.append("account_pain.summary_missing")
        if not isinstance(ap.get("pain_pillars"), list):
            errs.append("account_pain.pain_pillars_not_list")
        if not ap.get("why_now"):
            errs.append("account_pain.why_now_missing")

    personas = h.get("personas")
    if not isinstance(personas, list) or not personas:
        errs.append("personas_missing")
    else:
        seen_codes = set()
        for i, p in enumerate(personas):
            if not isinstance(p, dict):
                errs.append(f"persona[{i}]_not_dict"); continue
            code = p.get("persona")
            if code not in PERSONAS:
                errs.append(f"persona[{i}].persona_invalid:{code}")
            else:
                seen_codes.add(code)
            ang = p.get("primary_angle")
            if ang and ang not in VALID_ANGLES:
                errs.append(f"persona[{i}].primary_angle_invalid:{ang}")
            hook = p.get("opening_hook") or ""
            if len(hook) > 200:  # lenient — model sometimes overshoots 140
                errs.append(f"persona[{i}].opening_hook_too_long:{len(hook)}")
            if not p.get("specific_pain"):
                errs.append(f"persona[{i}].specific_pain_missing")
        missing = set(PERSONAS) - seen_codes
        if missing:
            errs.append(f"personas_missing_codes:{sorted(missing)}")

    if h.get("primary_persona") not in PERSONAS:
        errs.append(f"primary_persona_invalid:{h.get('primary_persona')}")

    air = h.get("anti_icp_risk")
    if not isinstance(air, dict) or "flag" not in air:
        errs.append("anti_icp_risk_missing_or_malformed")

    if "disqualify" not in h:
        errs.append("disqualify_missing")

    return (len(errs) == 0), errs


# ── Notion Query ──────────────────────────────────────────────────────────────
def fetch_candidates(*, new_only: bool, limit: Optional[int] = None,
                     page_size: int = 100) -> List[dict]:
    """Query Companies DB for candidates:
        - has a populated `Trigger Pack`
        - if new_only=True: does NOT have `MUHIDE Pain Hypothesis` yet
    Sorted by CPS DESC so we hit the highest-value accounts first.
    """
    if not COMPANIES_DB_ID:
        logger.error("NOTION_DATABASE_ID_COMPANIES not set")
        return []

    and_filters: List[dict] = [
        {"property": FIELD_TRIGGER_PACK, "rich_text": {"is_not_empty": True}},
    ]
    if new_only:
        and_filters.append(
            {"property": FIELD_MUHIDE_PAIN_HYPOTHESIS, "rich_text": {"is_empty": True}}
        )

    url = f"{NOTION_BASE_URL}/databases/{COMPANIES_DB_ID}/query"
    keepers: List[dict] = []
    cursor: Optional[str] = None

    while True:
        body: Dict[str, Any] = {
            "page_size": page_size,
            "sorts":     [{"property": FIELD_COMPANY_PRIORITY_SCORE,
                           "direction": "descending"}],
            "filter":    {"and": and_filters},
        }
        if cursor:
            body["start_cursor"] = cursor

        data = _notion_request("POST", url, json_body=body)
        if not data:
            break

        for page in data.get("results", []):
            props = page.get("properties", {})
            keepers.append({
                "page_id":  page["id"],
                "name":     _ptext(props.get(FIELD_COMPANY_NAME)),
                "domain":   _ptext(props.get(FIELD_DOMAIN)),
                "industry": _ptext(props.get(FIELD_INDUSTRY)),
                "cps":      int(_pnumber(props.get(FIELD_COMPANY_PRIORITY_SCORE)) or 0),
                "apollo_id": _ptext(props.get(FIELD_APOLLO_ACCOUNT_ID)),
                "props":    props,
            })
            if limit and len(keepers) >= limit:
                break

        if limit and len(keepers) >= limit:
            break
        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    logger.info("Fetched %d candidates (new_only=%s, limit=%s)",
                len(keepers), new_only, limit or "ALL")
    return keepers


# ── Notion writeback ──────────────────────────────────────────────────────────
def write_pain_hypothesis(page_id: str, hypothesis: Dict[str, Any]) -> bool:
    """Write compact JSON to Notion rich_text, chunked for the 2000-char cap."""
    payload = json.dumps(hypothesis, ensure_ascii=False, separators=(",", ":"))
    chunks = [payload[i:i + 1900] for i in range(0, len(payload), 1900)] or [""]
    body = {
        "properties": {
            FIELD_MUHIDE_PAIN_HYPOTHESIS: {
                "rich_text": [{"type": "text", "text": {"content": c}} for c in chunks]
            }
        }
    }
    res = _notion_request("PATCH", f"{NOTION_BASE_URL}/pages/{page_id}", json_body=body)
    return res is not None


# ── Run stats ─────────────────────────────────────────────────────────────────
@dataclass
class RunStats:
    started_at:       str = ""
    finished_at:      str = ""
    mode:             str = "dry_run"
    new_only:         bool = True
    limit:            int = 0
    candidates_total: int = 0
    cache_hits:       int = 0
    claude_calls:     int = 0
    claude_failures:  int = 0
    invalid_outputs:  int = 0
    notion_writes:    int = 0
    notion_failures:  int = 0
    skipped_no_triggerpack: int = 0
    disqualified:     int = 0
    persona_distribution: Dict[str, int] = field(default_factory=dict)
    pillar_distribution:  Dict[str, int] = field(default_factory=dict)


def _record_stats(stats: RunStats, h: Dict[str, Any]) -> None:
    pp = h.get("primary_persona")
    if pp:
        stats.persona_distribution[pp] = stats.persona_distribution.get(pp, 0) + 1
    pillars = (h.get("account_pain") or {}).get("pain_pillars") or []
    for p in pillars:
        if isinstance(p, str):
            stats.pillar_distribution[p] = stats.pillar_distribution.get(p, 0) + 1
    if h.get("disqualify"):
        stats.disqualified += 1


def _save_stats(stats: RunStats) -> None:
    try:
        with open(STATS_FILE, "w", encoding="utf-8") as f:
            json.dump(asdict(stats), f, indent=2)
    except Exception as e:
        logger.warning("Could not save stats: %s", e)


# ── Main pipeline ─────────────────────────────────────────────────────────────
def run(*, new_only: bool = True, limit: Optional[int] = None,
        execute: bool = False, no_cache: bool = False) -> RunStats:
    stats = RunStats(
        started_at = datetime.now(timezone.utc).isoformat(),
        mode       = "execute" if execute else "dry_run",
        new_only   = new_only,
        limit      = limit or 0,
    )

    logger.info("=" * 72)
    logger.info("MUHIDE PAIN HYPOTHESIS | mode=%s new_only=%s limit=%s",
                stats.mode, new_only, limit or "ALL")
    logger.info("=" * 72)

    if not ANTHROPIC_API_KEY:
        logger.error("ANTHROPIC_API_KEY not set — aborting run (no silent fallback)")
        stats.finished_at = datetime.now(timezone.utc).isoformat()
        _save_stats(stats)
        return stats

    cache = {} if no_cache else _load_cache()
    candidates = fetch_candidates(new_only=new_only, limit=limit)
    stats.candidates_total = len(candidates)

    if not candidates:
        logger.warning("No candidates to process.")
        stats.finished_at = datetime.now(timezone.utc).isoformat()
        _save_stats(stats)
        return stats

    for i, rec in enumerate(candidates, 1):
        name   = rec["name"] or "(unnamed)"
        props  = rec["props"]
        raw_tp, tp = _read_trigger_pack(props)

        if not raw_tp:
            stats.skipped_no_triggerpack += 1
            logger.warning("[%d/%d] %s — no Trigger Pack, skip", i, len(candidates), name)
            continue

        fingerprint = _fingerprint_trigger_pack(raw_tp)
        cache_key   = rec["apollo_id"] or rec["page_id"]

        # Cache hit: Trigger Pack unchanged AND hypothesis within TTL
        if cache_key in cache and _is_cache_fresh(cache[cache_key], fingerprint):
            stats.cache_hits += 1
            cached = cache[cache_key].get("hypothesis")
            if cached:
                logger.info("[%d/%d] %s — CACHED (primary=%s)",
                            i, len(candidates), name, cached.get("primary_persona"))
                _record_stats(stats, cached)
                if execute:
                    if write_pain_hypothesis(rec["page_id"], cached):
                        stats.notion_writes += 1
                    else:
                        stats.notion_failures += 1
                continue

        # Build firmographics from Notion props (avoids a second Claude trip)
        firm = build_firmographics(props)
        prompt = build_prompt(firm, tp, raw_tp)

        # Claude call
        stats.claude_calls += 1
        hypothesis = _anthropic_call(prompt)
        if not hypothesis:
            stats.claude_failures += 1
            logger.warning("[%d/%d] %s — Claude call failed, skip",
                           i, len(candidates), name)
            time.sleep(1.0)
            continue

        ok, errs = validate_hypothesis(hypothesis)
        if not ok:
            stats.invalid_outputs += 1
            logger.warning("[%d/%d] %s — invalid hypothesis: %s",
                           i, len(candidates), name, errs[:3])
            # Still record and (optionally) write — model output may be useful
            # for operator review. We just don't cache it.

        # Stamp metadata on the hypothesis object before writing
        hypothesis["generated_at"] = datetime.now(timezone.utc).isoformat()
        hypothesis["model"]        = CLAUDE_MODEL
        hypothesis["trigger_fingerprint"] = fingerprint
        hypothesis["validation_errors"] = errs if not ok else []

        _record_stats(stats, hypothesis)

        if ok and cache_key:
            cache[cache_key] = {
                "generated_at":        hypothesis["generated_at"],
                "trigger_fingerprint": fingerprint,
                "hypothesis":          hypothesis,
            }

        logger.info("[%d/%d] %s — primary=%s pillars=%d disqualify=%s",
                    i, len(candidates), name,
                    hypothesis.get("primary_persona"),
                    len((hypothesis.get("account_pain") or {}).get("pain_pillars") or []),
                    hypothesis.get("disqualify"))

        if execute:
            if write_pain_hypothesis(rec["page_id"], hypothesis):
                stats.notion_writes += 1
            else:
                stats.notion_failures += 1

        # Gentle pacing for the Claude API
        time.sleep(0.8)

    _save_cache(cache)
    stats.finished_at = datetime.now(timezone.utc).isoformat()
    _save_stats(stats)

    logger.info("=" * 72)
    logger.info("DONE | candidates=%d cache=%d claude=%d failures=%d invalid=%d "
                "writes=%d notion_fail=%d disqualified=%d",
                stats.candidates_total, stats.cache_hits, stats.claude_calls,
                stats.claude_failures, stats.invalid_outputs,
                stats.notion_writes, stats.notion_failures, stats.disqualified)
    logger.info("Primary-persona distribution: %s", dict(stats.persona_distribution))
    logger.info("Pain-pillar distribution:     %s", dict(stats.pillar_distribution))
    logger.info("=" * 72)
    return stats


# ── Self-test ─────────────────────────────────────────────────────────────────
def _self_test() -> int:
    """Pure-logic tests — no Notion / Claude / filesystem side effects outside
    of an isolated tempdir for the cache roundtrip."""
    failed = 0

    # T1: JSON parse — clean object
    clean = '{"primary_persona": "CFO", "disqualify": false}'
    got = _parse_json_from_model_reply(clean)
    if not got or got.get("primary_persona") != "CFO":
        print(f"[FAIL] T1 clean parse: {got}"); failed += 1

    # T2: JSON parse — markdown-fenced
    fenced = "```json\n" + clean + "\n```"
    got = _parse_json_from_model_reply(fenced)
    if not got or got.get("primary_persona") != "CFO":
        print(f"[FAIL] T2 fenced parse: {got}"); failed += 1

    # T3: JSON parse — preamble + trailing
    messy = "Here is the JSON:\n```\n" + clean + "\n```\nThanks!"
    got = _parse_json_from_model_reply(messy)
    if not got or got.get("primary_persona") != "CFO":
        print(f"[FAIL] T3 messy parse: {got}"); failed += 1

    # T4: JSON parse — invalid returns None (does not raise)
    bad = "no json here"
    if _parse_json_from_model_reply(bad) is not None:
        print("[FAIL] T4 bad input should return None"); failed += 1

    # T5: validate_hypothesis — well-formed passes
    good = {
        "account_pain": {
            "summary":      "Real pain summary.",
            "pain_pillars": ["dso_cash_lock", "dispute_cost"],
            "why_now":      "Hiring CFO per Trigger Pack.",
        },
        "personas": [
            {"persona": "CEO",   "specific_pain": "p", "primary_angle": "control",
             "opening_hook": "h", "recommended_sequence": "s", "confidence": "high"},
            {"persona": "CFO",   "specific_pain": "p", "primary_angle": "cash",
             "opening_hook": "h", "recommended_sequence": "s", "confidence": "high"},
            {"persona": "Sales", "specific_pain": "p", "primary_angle": "scale",
             "opening_hook": "h", "recommended_sequence": "s", "confidence": "medium"},
            {"persona": "Legal", "specific_pain": "p", "primary_angle": "enforceability",
             "opening_hook": "h", "recommended_sequence": "s", "confidence": "low"},
        ],
        "primary_persona": "CFO",
        "anti_icp_risk":   {"flag": False, "reasons": []},
        "disqualify":      False,
    }
    ok, errs = validate_hypothesis(good)
    if not ok:
        print(f"[FAIL] T5 good should validate: {errs}"); failed += 1

    # T6: validate_hypothesis — missing persona flagged
    missing_p = json.loads(json.dumps(good))
    missing_p["personas"] = missing_p["personas"][:3]  # drop Legal
    ok, errs = validate_hypothesis(missing_p)
    if ok or not any("Legal" in e for e in errs):
        print(f"[FAIL] T6 expected Legal missing error, got: {errs}"); failed += 1

    # T7: validate_hypothesis — invalid primary_angle flagged
    bad_angle = json.loads(json.dumps(good))
    bad_angle["personas"][0]["primary_angle"] = "bogus"
    ok, errs = validate_hypothesis(bad_angle)
    if ok or not any("primary_angle_invalid" in e for e in errs):
        print(f"[FAIL] T7 expected invalid angle, got: {errs}"); failed += 1

    # T8: validate_hypothesis — invalid primary_persona flagged
    bad_pp = json.loads(json.dumps(good))
    bad_pp["primary_persona"] = "CTO"
    ok, errs = validate_hypothesis(bad_pp)
    if ok or not any("primary_persona_invalid" in e for e in errs):
        print(f"[FAIL] T8 expected invalid primary, got: {errs}"); failed += 1

    # T9: trigger-pack fingerprint stable for same input, different for diff input
    fp1 = _fingerprint_trigger_pack('{"a":1}')
    fp2 = _fingerprint_trigger_pack('{"a":1}')
    fp3 = _fingerprint_trigger_pack('{"a":2}')
    if fp1 != fp2 or fp1 == fp3:
        print(f"[FAIL] T9 fingerprint: {fp1} vs {fp2} vs {fp3}"); failed += 1

    # T10: cache freshness — TTL + fingerprint match
    now_iso = datetime.now(timezone.utc).isoformat()
    fresh_entry = {"generated_at": now_iso, "trigger_fingerprint": "fp123"}
    if not _is_cache_fresh(fresh_entry, "fp123"):
        print("[FAIL] T10 fresh+match classified stale"); failed += 1
    if _is_cache_fresh(fresh_entry, "fp_changed"):
        print("[FAIL] T10 fingerprint mismatch classified fresh"); failed += 1
    stale_entry = {"generated_at":
                   (datetime.now(timezone.utc) - timedelta(days=60)).isoformat(),
                   "trigger_fingerprint": "fp123"}
    if _is_cache_fresh(stale_entry, "fp123"):
        print("[FAIL] T10 stale classified fresh"); failed += 1

    # T11: build_firmographics defaults gracefully
    empty_firm = build_firmographics({})
    if empty_firm.get("employees") != 0 or empty_firm.get("name") != "":
        print(f"[FAIL] T11 empty firmographics: {empty_firm}"); failed += 1

    # T12: cache load/save roundtrip in isolated tempdir
    global CACHE_FILE
    saved = CACHE_FILE
    try:
        with tempfile.TemporaryDirectory() as td:
            CACHE_FILE = os.path.join(td, "cache.json")
            sample = {"abc": {"generated_at": "now", "trigger_fingerprint": "fp",
                              "hypothesis": {"primary_persona": "CEO"}}}
            _save_cache(sample)
            loaded = _load_cache()
            if loaded != sample:
                print(f"[FAIL] T12 cache roundtrip: {loaded}"); failed += 1
    finally:
        CACHE_FILE = saved

    # T13: build_prompt contains key markers
    firm = {"name": "Acme", "industry": "Distribution", "employees": 300}
    tp   = {"trigger_score": 70, "primary_trigger": "hiring_surge"}
    prompt = build_prompt(firm, tp, json.dumps(tp))
    for marker in ("MUHIDE POSITIONING", "primary_persona", "disqualify",
                   "Acme", "hiring_surge"):
        if marker not in prompt:
            print(f"[FAIL] T13 prompt missing marker '{marker}'"); failed += 1
            break

    # T14: record_stats increments distributions
    stats = RunStats()
    _record_stats(stats, good)
    if stats.persona_distribution.get("CFO") != 1:
        print(f"[FAIL] T14 persona dist: {stats.persona_distribution}"); failed += 1
    if stats.pillar_distribution.get("dispute_cost") != 1:
        print(f"[FAIL] T14 pillar dist: {stats.pillar_distribution}"); failed += 1

    disq = {"disqualify": True, "primary_persona": "CEO",
            "account_pain": {"pain_pillars": []}}
    stats2 = RunStats()
    _record_stats(stats2, disq)
    if stats2.disqualified != 1:
        print(f"[FAIL] T14 disqualified counter: {stats2.disqualified}"); failed += 1

    total = 14
    passed = total - failed
    if failed == 0:
        print(f"[PASS] {passed}/{total} self-tests")
        return 0
    print(f"[FAIL] {failed}/{total} self-tests failed")
    return 1


# ── CLI ───────────────────────────────────────────────────────────────────────
def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="AI Sales OS — MUHIDE Pain Hypothesis Generator")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--new-only", action="store_true",
                      help="Only companies with Trigger Pack but no MUHIDE Pain Hypothesis (default)")
    mode.add_argument("--all", action="store_true",
                      help="Process ALL companies with a Trigger Pack (re-run)")
    p.add_argument("--execute",  action="store_true",
                   help="Write to Notion (default: dry-run)")
    p.add_argument("--limit",    type=int, default=None,
                   help="Cap number of companies processed (testing)")
    p.add_argument("--no-cache", action="store_true",
                   help="Ignore 30-day cache, re-synthesize all")
    p.add_argument("--self-test", action="store_true",
                   help="Run internal self-tests (no network)")
    return p.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    if args.self_test:
        return _self_test()

    if args.execute and not NOTION_API_KEY:
        logger.error("--execute requires NOTION_API_KEY")
        return 2

    # Default: --new-only unless --all is explicitly set
    new_only = not args.all

    run(new_only = new_only,
        limit    = args.limit,
        execute  = args.execute,
        no_cache = args.no_cache)
    return 0


if __name__ == "__main__":
    sys.exit(main())
