#!/usr/bin/env python3
"""
Message Composer v0.1 — AI Sales OS

Single deterministic engine that turns (contact, company, channel, intent) into a
send-ready message by assembling fixed JSON templates with 5 personalization tokens:

    {{trigger}}  {{pain}}  {{impact}}  {{proof}}  {{cta}}

See docs/architecture/APOLLO_PERSONALIZATION_TOKENS.md for the token contract,
docs/architecture/MESSAGE_COMPOSER_SPEC.md for the full spec, and
docs/architecture/PAIN_HYPOTHESIS_INTEGRATION.md for Pain Hypothesis consumer rules.

Scope at v0.1 (intentionally small — working, not complete):
  - English + Arabic rendering supported when templates have both
  - One built-in template: cold_open + email (with and without proof)
  - JSON template registry (YAML migration deferred to keep deps minimal)
  - Pain Hypothesis loaded from local cache OR passed in directly
  - Proof Library loaded from data/proof_library.json at module init
  - Stats emitted to scripts/automation/last_composer_stats.json
  - --self-test runs fully offline (no Notion, no Apollo, no LLM)

Live-mode invariants enforced:
  - placeholder: true proof_points are BLOCKED in live mode (used only in dry-run/self-test)
  - pending_operator_signoff: true is treated the same as placeholder: true in live mode
  - Banned phrases cause render to block, not ship degraded copy
  - Required tokens missing → block, not fake

Stats visibility — coverage gaps surface via:
  - scripts/automation/last_composer_stats.json → `coverage_gaps` block
  - self-test exit code + summary table

Usage:
    python automation/message_composer.py --self-test
    python automation/message_composer.py --demo          # dry-run synthetic render
    python automation/message_composer.py --coverage      # report Proof Library gaps only

Programmatic:
    from automation.message_composer import compose, RenderResult
    result = compose(contact=..., company=..., channel='email', intent='cold_open',
                     pain_hypothesis=..., dry_run=False)
    if result.status == 'rendered':
        send(result.body, subject=result.subject)

v0.1 — 2026-04-19
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

# Operator Control Layer v1.0 — lazy import (graceful degradation if module
# missing, which keeps message_composer runnable even when the learning
# sub-system has been removed or path issues block import).
_OPCTL_LEARNING_DIR = Path(__file__).resolve().parent.parent / "learning"
if str(_OPCTL_LEARNING_DIR) not in sys.path:
    sys.path.insert(0, str(_OPCTL_LEARNING_DIR))
try:
    import operator_controls as _opctl  # type: ignore
except Exception:
    _opctl = None  # type: ignore

# ═══════════════════════════════════════════════════════════════════════════════
# PATHS & CONSTANTS
# ═══════════════════════════════════════════════════════════════════════════════

MODULE_DIR      = Path(__file__).resolve().parent
REPO_DIR        = MODULE_DIR.parent.parent
DATA_DIR        = REPO_DIR / "data"
PROOF_LIB_PATH  = DATA_DIR / "proof_library.json"
PAIN_CONF_PATH  = DATA_DIR / "learning" / "pain_confidence.json"
# Operator Control Layer v1.0 — live overrides file. Composer consults this
# at every render to honour locks/forced statuses/disabled proofs/forced
# pain-source enablement. Missing file → no-op (cold-start preserved).
OPERATOR_OVERRIDES_PATH = DATA_DIR / "learning" / "operator_overrides.json"
PH_CACHE_DIR    = DATA_DIR / "cache" / "pain_hypothesis"
TEMPLATES_DIR   = MODULE_DIR / "composer_templates"
STATS_FILE      = MODULE_DIR / "last_composer_stats.json"
LOG_FILE        = MODULE_DIR / "message_composer.log"

# Pain confidence gating (Decision Activation Layer).
# Sources whose measured confidence falls below this threshold are skipped in the
# fallback chain. Missing/empty pain_confidence.json is treated as NO gating so
# that cold-start behavior is preserved.
PAIN_CONFIDENCE_MIN_THRESHOLD = 0.40

# The 5-token contract (also envelope metadata, excluded from token validation)
TOKENS          = ("trigger", "pain", "impact", "proof", "cta")
TOKENS_REQUIRED = ("trigger", "pain", "cta")
TOKENS_OPTIONAL = ("impact", "proof")
ENVELOPE_VARS   = ("first_name", "company_name", "sender_name", "trigger_short")

# Any brace-wrapped identifier in a template that isn't in TOKENS ∪ ENVELOPE_VARS
# is off-spec and will fail _validate_template().
ALLOWED_SUBST   = set(TOKENS) | set(ENVELOPE_VARS)

# Channels and the intents recognized by the composer
CHANNELS        = ("email", "whatsapp", "call_script", "linkedin")
INTENTS         = (
    "cold_open", "follow_up", "meeting_request",
    "reply_to_positive", "reply_to_objection", "reactivation",
    "channel_router_track_a", "channel_router_track_b",
    "channel_router_track_c", "channel_router_track_d",
    "escalation_h1", "escalation_h2", "escalation_h3",
)

LANGUAGES       = ("en", "ar")
DEFAULT_LANGUAGE = "en"

# Length caps per channel (body chars) — from MESSAGE_COMPOSER_SPEC.md
LENGTH_CAPS = {
    "email":        800,
    "whatsapp":     400,
    "call_script":  1200,
    "linkedin":     300,
}
SUBJECT_CAPS = {"en": 60, "ar": 50}

# Priority tiers from CPS
TIERS = ("P1", "P2", "P3")

# Brand names allowed to appear in body (all others trigger a banned-phrase block)
ALLOWED_BRAND_NAMES = {"MUHIDE", "Ratl"}

# Banned phrases — post-render check (case-insensitive, both languages)
# Decision #44 (Collateral Governance, 2026-04-23): extended with the
# messaging map's "Don't" policy from
# docs/collateral_governance/08_ready_artifacts/enablement_framework.md
BANNED_PHRASES = [
    # v0.1 — generic weak language (kept)
    "let me know if interested",
    "let me know if you're interested",
    "circle back",
    "touch base",
    "synergy",
    "leverage our solution",
    "we help companies",
    "would love to",
    "أعلمني إذا كنت مهتماً",
    "نعود إليك",
    "تآزر",
    "نحن نساعد الشركات",
    "سأكون سعيداً",
    # Decision #44 — collateral-anchored bans
    # Don't position MUHIDE as a bank/fintech/collections platform
    "muhide is a bank",
    "muhide is a fintech",
    "we are a fintech",
    "we are a bank",
    "we provide loans",
    "we lend money",
    "we collect debts",
    # Don't lead with blockchain in customer-facing copy
    "powered by blockchain",
    "blockchain platform",
    "blockchain solution",
    # Arabic equivalents
    "محايد بنك",
    "محايد فنتك",
    "نحن بنك",
    "منصة بلوك تشين",
    # Don't name banks as competitors
    "instead of your bank",
    "replace your bank",
    "بديلاً عن بنكك",
]
BANNED_REGEX = [
    # First-person superlative claims
    re.compile(r"\b(we are|we're)\s+(the\s+)?(best|leading|world[\s-]*class|#1)\b", re.I),
    re.compile(r"\b(fortune\s*500|global\s+leader)\b", re.I),
    # Decision #44 — fictitious customer names ("Customer X said…")
    re.compile(r"\bcustomer\s+x\b", re.I),
    re.compile(r"\bclient\s+y\b", re.I),
]

# ═══════════════════════════════════════════════════════════════════════════════
# LOGGING
# ═══════════════════════════════════════════════════════════════════════════════

logger = logging.getLogger("message_composer")
logger.setLevel(logging.INFO)
if not logger.handlers:
    _fh = RotatingFileHandler(LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=3)
    _fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(_fh)
    _sh = logging.StreamHandler()
    _sh.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    logger.addHandler(_sh)

# ═══════════════════════════════════════════════════════════════════════════════
# RESULT TYPES
# ═══════════════════════════════════════════════════════════════════════════════

@dataclass
class RenderResult:
    status: str                        # 'rendered' | 'blocked' | 'fallback_rendered'
    body: str | None                   = None
    subject: str | None                = None
    language: str                      = DEFAULT_LANGUAGE
    template_id: str | None            = None
    token_report: dict                 = field(default_factory=dict)
    blocked_reason: str | None         = None
    warnings: list                     = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


# ═══════════════════════════════════════════════════════════════════════════════
# LOADERS
# ═══════════════════════════════════════════════════════════════════════════════

def _load_proof_library(path: Path = PROOF_LIB_PATH) -> dict:
    if not path.exists():
        logger.warning(f"Proof Library not found at {path}; composer will block on {{proof}} tokens.")
        return {"proof_points": [], "impact_anchors": {}, "ban_list": {}, "resolution_rules": {}}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        # Compute live-active vs placeholder counts
        pps = data.get("proof_points", [])
        live = [p for p in pps if not p.get("placeholder") and not p.get("pending_operator_signoff")]
        logger.info(
            f"Proof Library loaded: {len(pps)} total ({len(live)} live-active, "
            f"{len(pps) - len(live)} placeholder/pending)"
        )
        return data
    except Exception as e:
        logger.error(f"Failed to parse Proof Library at {path}: {e}")
        return {"proof_points": [], "impact_anchors": {}, "ban_list": {}, "resolution_rules": {}}


def _load_pain_confidence(path: Path = PAIN_CONF_PATH) -> dict:
    """Load pain_confidence.json from the learning layer.
    Missing file → empty dict = NO gating (cold-start preservation)."""
    if not path.exists():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        by_src = data.get("confidence_by_source") or {}
        logger.info(f"Pain confidence loaded: {len(by_src)} source(s) scored")
        return data if isinstance(data, dict) else {}
    except Exception as e:
        logger.warning(f"Failed to parse pain_confidence.json at {path}: {e}")
        return {}


def _load_pain_hypothesis_from_cache(company_notion_id: str) -> dict | None:
    """Read a Pain Hypothesis from the local cache. Returns None if absent/invalid."""
    if not company_notion_id:
        return None
    path = PH_CACHE_DIR / f"{company_notion_id}.json"
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.warning(f"Pain Hypothesis cache corrupt for {company_notion_id}: {e}")
        return None


def _load_templates(dir_path: Path = TEMPLATES_DIR) -> dict:
    """
    Template registry keyed by (intent, channel) → list of variants.
    Each variant has: id, requires_tokens, en.{subject, body}, ar.{subject, body}.
    If templates dir is missing, returns a minimal built-in cold_open+email template.
    """
    if not dir_path.exists():
        logger.info(f"Template dir not found at {dir_path}; using built-in templates only.")
        return _builtin_templates()
    registry: dict = {}
    for fp in sorted(dir_path.glob("*.json")):
        try:
            with open(fp, "r", encoding="utf-8") as f:
                tpl = json.load(f)
            key = (tpl["intent"], tpl["channel"])
            registry.setdefault(key, []).extend(tpl.get("variants", []))
        except Exception as e:
            logger.error(f"Failed to load template {fp}: {e}")
    # Merge built-in fallbacks for any missing (intent, channel) we need
    for k, v in _builtin_templates().items():
        registry.setdefault(k, v)
    return registry


def _builtin_templates() -> dict:
    """Minimum viable templates embedded in code so --self-test works without files."""
    return {
        ("cold_open", "email"): [
            {
                "id": "cold_open__email__v1_with_proof",
                "requires_tokens": ["trigger", "pain", "proof", "cta"],
                "en": {
                    "subject": "{{first_name}} — {{trigger_short}}",
                    "body": (
                        "{{first_name}},\n\n"
                        "{{trigger}}\n\n"
                        "{{pain}} {{impact}}\n\n"
                        "{{proof}}\n\n"
                        "{{cta}}\n\n"
                        "— {{sender_name}}"
                    ),
                },
                "ar": {
                    "subject": "{{first_name}} — {{trigger_short}}",
                    "body": (
                        "{{first_name}}،\n\n"
                        "{{trigger}}\n\n"
                        "{{pain}} {{impact}}\n\n"
                        "{{proof}}\n\n"
                        "{{cta}}\n\n"
                        "— {{sender_name}}"
                    ),
                },
            },
            {
                "id": "cold_open__email__v2_no_proof",
                "requires_tokens": ["trigger", "pain", "cta"],
                "en": {
                    "subject": "{{first_name}} — quick question",
                    "body": (
                        "{{first_name}},\n\n"
                        "{{trigger}}\n\n"
                        "{{pain}}\n\n"
                        "{{cta}}\n\n"
                        "— {{sender_name}}"
                    ),
                },
                "ar": {
                    "subject": "{{first_name}} — سؤال سريع",
                    "body": (
                        "{{first_name}}،\n\n"
                        "{{trigger}}\n\n"
                        "{{pain}}\n\n"
                        "{{cta}}\n\n"
                        "— {{sender_name}}"
                    ),
                },
            },
        ],
        ("channel_router_track_b", "whatsapp"): [
            {
                "id": "cr_track_b__whatsapp__v1",
                "requires_tokens": ["pain", "cta"],
                "en": {
                    "subject": None,
                    "body": (
                        "{{first_name}} — {{pain}} {{cta}}\n"
                        "— {{sender_name}}, {{company_name}}"
                    ),
                },
                "ar": {
                    "subject": None,
                    "body": (
                        "{{first_name}} — {{pain}} {{cta}}\n"
                        "— {{sender_name}}، {{company_name}}"
                    ),
                },
            },
        ],
    }


# ═══════════════════════════════════════════════════════════════════════════════
# LANGUAGE ROUTING
# ═══════════════════════════════════════════════════════════════════════════════

_ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF]")


def resolve_language(contact: dict, company: dict | None = None) -> str:
    """
    Decision #44 (Collateral Governance, 2026-04-23) — Arabic-first for KSA.
    Every collateral asset is Arabic-first or bilingual; KSA contacts default to
    Arabic, and English is selected only when an explicit English indicator
    overrides (and even then only outside Saudi Arabia or with Preferred
    Language = 'en' on the contact).

    Priority:
      1. contact['Preferred Language'] / contact['Language'] = 'ar' or 'en' (explicit override)
      2. Country = Saudi Arabia → 'ar' (default; was 'en' pre-Decision-#44)
         · Override to 'en' only if title is fully Latin AND company name is fully Latin
           AND email domain is non-Saudi (.com / .org without 'sa.' subdomain)
      3. Country ≠ Saudi Arabia → 'en' (unchanged)
    """
    # 1. explicit override on contact (Notion-side opt-out)
    lang = (contact.get("Preferred Language") or contact.get("Language") or "").strip().lower()
    if lang in LANGUAGES:
        return lang

    country = (contact.get("Country") or "").strip().lower()
    is_ksa = country in ("saudi arabia", "ksa", "المملكة العربية السعودية")

    if not is_ksa:
        return "en"

    # 2. KSA default = Arabic. Only override to 'en' when there is a POSITIVE
    # Latin signal — title is fully Latin (non-empty) AND company name is fully
    # Latin (non-empty) AND email domain has no Saudi indicator. Absence of
    # data alone never overrides — empty contact in KSA stays Arabic-first.
    title = contact.get("Title") or ""
    name = (company or {}).get("Name") or contact.get("Company") or ""
    email = (contact.get("Email") or "").lower()

    title_has_ar = bool(_ARABIC_CHAR_RE.search(title))
    name_has_ar = bool(_ARABIC_CHAR_RE.search(name))
    domain_is_saudi = email.endswith(".sa") or ".com.sa" in email or ".net.sa" in email

    def _is_latin_nonempty(s: str) -> bool:
        if not s.strip():
            return False
        letters = [c for c in s if c.isalpha()]
        if not letters:
            return False
        latin_count = sum(1 for c in letters if c.isascii())
        return latin_count == len(letters)

    title_is_latin = _is_latin_nonempty(title)
    name_is_latin = _is_latin_nonempty(name)

    # Override to en ONLY when both title and name are explicitly Latin (positive
    # signals) AND no Saudi domain indicator present.
    if title_is_latin and name_is_latin and not domain_is_saudi:
        return "en"

    # KSA default: Arabic-first
    return "ar"


# ═══════════════════════════════════════════════════════════════════════════════
# TOKEN RESOLVERS
# ═══════════════════════════════════════════════════════════════════════════════

def _role_from_contact(contact: dict) -> str:
    """Coarse role bucket for Pain Hypothesis persona lookup."""
    seniority = (contact.get("Seniority") or "").lower()
    title = (contact.get("Title") or "").lower()
    if "cfo" in title or "chief financial" in title or "finance" in title and "vp" in title:
        return "cfo"
    if "coo" in title or "chief operating" in title or "head of operations" in title or "vp operations" in title or "vp of operations" in title:
        return "coo"
    if "ceo" in title or "founder" in title or "chief executive" in title or "owner" in title:
        return "ceo"
    if "legal" in title or "counsel" in title or "compliance" in title:
        return "legal"
    if "sales" in title or "revenue" in title or "business development" in title or "bd" in title:
        return "sales"
    # fall back on seniority
    if seniority in ("c_suite", "c-suite", "c suite"):
        return "ceo"
    return "other"


def _industry_bucket(company: dict) -> str:
    raw = (company.get("Industry") or "").lower().strip()
    # normalize common variants to taxonomy values
    aliases = {
        "financial services":       "financial_services",
        "banking & finance":        "banking",
        "information technology":   "technology",
        "it services":              "technology",
        # Healthcare variants — map to canonical key used in macro_triggers
        "healthcare":               "hospital_&_health_care",
        "health care":              "hospital_&_health_care",
        "health_care":              "hospital_&_health_care",
        # Construction/Engineering aliases
        "construction & materials": "construction",
        "civil engineering":        "civil_engineering",
        # Food/FMCG aliases
        "food & beverages":         "food_&_beverages",
        "fmcg":                     "fmcg",
        "consumer goods":           "consumer_services",
    }
    return aliases.get(raw, raw.replace(" ", "_") or "other")


def _size_band(company: dict) -> str:
    try:
        n = int(company.get("Employee Count") or company.get("num_employees") or 0)
    except (TypeError, ValueError):
        n = 0
    if n >= 10000:
        return "tier_1"
    if n >= 1000:
        return "enterprise"
    if n >= 200:
        return "mid_market"
    if n >= 20:
        return "sme"
    return "startup"


def _resolve_trigger(contact, company, pain_hypothesis, language):
    """Primary → fallback chain per APOLLO_PERSONALIZATION_TOKENS.md."""
    # 1. Pain Hypothesis why_now (account-specific)
    if pain_hypothesis:
        wn = pain_hypothesis.get("why_now")
        if wn and len(wn.strip()) > 0:
            return wn.strip(), {"source": "pain_hypothesis_why_now", "fallback_level": 0}
        hook = pain_hypothesis.get("opening_hook")
        if hook:
            return hook.strip(), {"source": "pain_hypothesis_opening_hook", "fallback_level": 1}
    # 2. Apollo signals on the company record
    growth = company.get("Headcount Growth 12M")
    if isinstance(growth, (int, float)) and growth >= 10:
        t = (f"Your headcount grew {int(growth)}% over the last 12 months."
             if language == "en"
             else f"فريقك نما {int(growth)}٪ خلال آخر 12 شهراً.")
        return t, {"source": "headcount_growth_12m", "fallback_level": 2}
    jce = company.get("Job Change Event") or contact.get("Job Change Event")
    if jce:
        t = (f"I noticed a recent leadership change at your organization — {jce}."
             if language == "en"
             else f"لاحظت تغييراً قيادياً حديثاً في منظمتك — {jce}.")
        return t, {"source": "job_change_event", "fallback_level": 2}
    # 3. Industry-level macro trigger (static fallback per industry)
    # Decision #44 (Collateral Governance v1.0): expanded to cover core ICP sectors.
    # Fallback order rationale:
    #   Level 3 — industry_macro: sector-specific context, stronger than generic signal.
    #              Added construction/building_materials/civil_engineering (Decision #44 ICP),
    #              medical_devices/hospital_&_health_care/medical_practice (Decision #44 ICP).
    #              Legacy banking/financial_services/retail preserved unchanged.
    #   Level 4 — open_intent_signal: contact-level engagement signal (L2/L3/L4).
    #              Fires only when no industry macro exists AND open intent tier is active.
    #              Intentionally placed AFTER macro_triggers so industry context wins.
    industry = _industry_bucket(company)
    _CONSTRUCTION_TRIGGER = {
        "en": (
            "Managing multi-party project contracts in KSA — with milestone payments, "
            "subcontractor chains, and retention terms — creates cash-flow timing gaps "
            "that are hard to close without verified documentation at each stage."
        ),
        "ar": (
            "إدارة عقود المشاريع متعددة الأطراف في المملكة — مع دفعات المستخلصات والمقاولين "
            "من الباطن وشروط الاحتجاز — تخلق فجوات في التدفق النقدي يصعب إغلاقها بدون "
            "توثيق موثوق في كل مرحلة."
        ),
    }
    _MEDICAL_TRIGGER = {
        "en": (
            "Healthcare providers in KSA often operate across multiple supplier and "
            "payment cycles — compressing working capital when payment terms between "
            "procurement, finance, and external counterparties diverge."
        ),
        "ar": (
            "مزودو الرعاية الصحية في المملكة يعملون غالباً عبر دورات توريد ودفع متعددة "
            "— مما يضغط على رأس المال العامل عندما تتباين شروط الدفع بين الجهات الداخلية والخارجية."
        ),
    }
    # ── Patch v0.2 (2026-05-03): Facilities Services trigger ─────────────────
    # Rationale: facilities management companies in KSA operate on long-term
    # performance-linked service contracts with retention clauses — structurally
    # similar to construction but recurring. Conservative framing; no hard numbers.
    _FACILITIES_TRIGGER = {
        "en": (
            "Long-term service contracts in KSA often carry performance-linked billing "
            "and multi-party SLA obligations — creating documentation gaps at each renewal "
            "or payment milestone that are hard to close without a verified audit trail."
        ),
        "ar": (
            "عقود الخدمات طويلة الأجل في المملكة كثيراً ما تتضمن فوترة مرتبطة بالأداء "
            "والتزامات متعددة الأطراف — مما يخلق فجوات في التوثيق عند كل نقطة تجديد أو "
            "استحقاق يصعب إغلاقها بدون سجل تدقيق موثوق."
        ),
    }
    # ── Patch v0.2 (2026-05-03): Food/FMCG/Manufacturing trigger ─────────────
    # Rationale: food importers and FMCG manufacturers in KSA operate on tight
    # supplier credit cycles against longer retailer payment terms. Conservative;
    # no specific metric cited (no public record to cite yet in proof_library).
    _FOOD_MANUFACTURING_TRIGGER = {
        "en": (
            "Food and consumer-goods importers in KSA typically manage short supplier "
            "credit cycles against longer retailer payment terms — creating working-capital "
            "pressure that accurate trade documentation can help navigate."
        ),
        "ar": (
            "يدير مستوردو المواد الغذائية والسلع الاستهلاكية في المملكة عادةً دورات ائتمان "
            "قصيرة مع الموردين في مقابل آجال دفع أطول من تجار التجزئة — مما يخلق ضغطاً "
            "على رأس المال العامل يمكن أن يُيسّره التوثيق الدقيق للمعاملات."
        ),
    }
    # ── Patch v0.2 (2026-05-03): Generic KSA B2B context trigger ────────────
    # Rationale: catch-all for sectors present in the data but not ICP-core.
    # Fires for consumer_services, professional_training, and similar.
    # Intentionally generic — no sector claim, no number, no product mention.
    # Purpose: provide an opening context, not a strong industry hook.
    _KSA_GENERIC_TRIGGER = {
        "en": (
            "As Vision 2030 accelerates B2B activity across KSA sectors, supplier payment "
            "documentation and verification practices are becoming a point of friction for "
            "companies managing multi-party trade relationships."
        ),
        "ar": (
            "مع تسارع النشاط التجاري بين الشركات في قطاعات المملكة في إطار رؤية 2030، "
            "أصبحت متطلبات توثيق مدفوعات الموردين والتحقق منها نقطة احتكاك للشركات التي "
            "تدير علاقات تجارية متعددة الأطراف."
        ),
    }
    macro_triggers = {
        # ── Legacy: preserved unchanged ──────────────────────────────────────
        "banking": {
            "en": "Saudi auditors tightened real-time trade-reporting requirements in Q1 2026.",
            "ar": "شدّد المدققون السعوديون متطلبات الإفصاح اللحظي عن المعاملات التجارية في الربع الأول من 2026.",
        },
        "financial_services": {
            "en": "Saudi auditors tightened real-time trade-reporting requirements in Q1 2026.",
            "ar": "شدّد المدققون السعوديون متطلبات الإفصاح اللحظي عن المعاملات التجارية في الربع الأول من 2026.",
        },
        "retail": {
            "en": "KSA B2B retail credit terms have stretched past Net-90 in roughly a third of mid-market suppliers this year.",
            "ar": "امتدت شروط الائتمان في تجارة التجزئة B2B السعودية إلى أكثر من 90 يوماً لدى نحو ثلث الموردين متوسطي الحجم هذا العام.",
        },
        # ── Decision #44 ICP: Construction vertical ───────────────────────────
        "construction":         _CONSTRUCTION_TRIGGER,
        "building_materials":   _CONSTRUCTION_TRIGGER,
        "civil_engineering":    _CONSTRUCTION_TRIGGER,
        # ── Decision #44 ICP: Medical/Healthcare vertical ────────────────────
        "medical_devices":          _MEDICAL_TRIGGER,
        "hospital_&_health_care":   _MEDICAL_TRIGGER,
        "medical_practice":         _MEDICAL_TRIGGER,
        "pharmaceuticals":          _MEDICAL_TRIGGER,
        "health,_wellness_&_fitness": _MEDICAL_TRIGGER,
        # ── Patch v0.2 (2026-05-03): Facilities Services ─────────────────────
        "facilities_services":          _FACILITIES_TRIGGER,
        "facility_management":          _FACILITIES_TRIGGER,
        "real_estate":                  _FACILITIES_TRIGGER,
        "real_estate_development":      _FACILITIES_TRIGGER,
        # ── Patch v0.2 (2026-05-03): Food / FMCG / Manufacturing ─────────────
        "food_production":              _FOOD_MANUFACTURING_TRIGGER,
        "food_&_beverages":             _FOOD_MANUFACTURING_TRIGGER,
        "fmcg":                         _FOOD_MANUFACTURING_TRIGGER,
        "manufacturing":                _FOOD_MANUFACTURING_TRIGGER,
        "mechanical_or_industrial_engineering": _FOOD_MANUFACTURING_TRIGGER,
        "electrical/electronic_manufacturing":  _FOOD_MANUFACTURING_TRIGGER,
        # ── Patch v0.2 (2026-05-03): Generic KSA B2B (non-ICP catch-all) ─────
        # Keeps claim level low — opening context only.
        "consumer_services":             _KSA_GENERIC_TRIGGER,
        "professional_training_&_coaching": _KSA_GENERIC_TRIGGER,
        "logistics_&_supply_chain":      _KSA_GENERIC_TRIGGER,
        "transportation/trucking/railroad": _KSA_GENERIC_TRIGGER,
    }
    if industry in macro_triggers and language in macro_triggers[industry]:
        return (macro_triggers[industry][language],
                {"source": "industry_macro", "fallback_level": 3})
    # 4. Open Intent signal — fires when no industry macro exists but contact has
    #    demonstrated active engagement (L2/L3/L4 tier from open_intent_scorer.py).
    #    Generic by design — keeps claim level low, just acknowledges the signal.
    #    Intentionally placed AFTER macro_triggers: industry context is stronger.
    oi_tier = contact.get("Open Intent Tier") or ""
    if oi_tier in ("L2", "L3", "L4"):
        t = (
            "We noticed renewed interest from your organization and wanted to follow up "
            "with a more relevant angle."
            if language == "en"
            else
            "لاحظنا اهتماماً متجدداً من منظمتكم، وحبيت أتابع معكم بزاوية أكثر ارتباطاً بوضعكم."
        )
        return t, {"source": "open_intent_signal", "fallback_level": 4}
    # 5. Nothing resolved
    return None, {"source": None, "fallback_level": -1}


def _pain_source_allowed(source_key: str, pain_confidence: dict | None,
                         gated_sources: list,
                         overrides: dict | None = None) -> bool:
    """Returns True if this pain source is allowed. Precedence (highest first):
      1. Operator override force_state='blocked' → always deny (operator wins)
      2. Operator override force_state='enabled' → always allow (operator wins,
         confidence gate bypassed)
      3. Confidence gating (existing behaviour)
      4. Empty/missing pain_confidence or missing source key → allow (cold-start)
    Appends to gated_sources when a source is dropped due to override-blocked
    or sub-threshold confidence."""
    # Operator Control Layer — precedence over confidence gating
    if overrides is not None and _opctl is not None:
        try:
            forced = _opctl.pain_force_state(overrides, source_key)
        except Exception:
            forced = None
        if forced == "blocked":
            gated_sources.append({"source": source_key,
                                  "reason": "operator_blocked"})
            return False
        if forced == "enabled":
            # explicit operator enable bypasses the confidence gate entirely
            return True

    if not pain_confidence:
        return True
    by_src = pain_confidence.get("confidence_by_source") or {}
    if not by_src:
        return True
    entry = by_src.get(source_key)
    if not entry:
        # source has never been measured → allow (cold-start path)
        return True
    conf = entry.get("confidence")
    if conf is None:
        return True
    try:
        conf_val = float(conf)
    except (TypeError, ValueError):
        return True
    if conf_val < PAIN_CONFIDENCE_MIN_THRESHOLD:
        gated_sources.append({"source": source_key, "confidence": conf_val,
                              "threshold": PAIN_CONFIDENCE_MIN_THRESHOLD})
        return False
    return True


def _resolve_pain(contact, company, pain_hypothesis, language):
    role = _role_from_contact(contact)
    pain_confidence = _get_pain_confidence()
    overrides = _get_operator_overrides()
    gated_sources: list = []

    if pain_hypothesis:
        personas = pain_hypothesis.get("personas") or {}
        persona = personas.get(role)
        if persona and _pain_source_allowed("pain_hypothesis_persona",
                                            pain_confidence, gated_sources,
                                            overrides=overrides):
            # prefer per-language if present
            lang_pair = persona.get("language") or {}
            txt = lang_pair.get(language) or persona.get("pain")
            if txt:
                return txt.strip(), {"source": "pain_hypothesis_persona",
                                     "fallback_level": 0, "role": role,
                                     "gated_sources": gated_sources}
        # fallback to account-level summary
        summary = (pain_hypothesis.get("account_pain") or {}).get("summary")
        if summary and _pain_source_allowed("pain_hypothesis_account_summary",
                                            pain_confidence, gated_sources,
                                            overrides=overrides):
            return summary.strip(), {"source": "pain_hypothesis_account_summary",
                                     "fallback_level": 1,
                                     "gated_sources": gated_sources}
        pillars = pain_hypothesis.get("pain_pillars") or []
        if pillars:
            p0 = pillars[0]
            if p0.get("evidence") and _pain_source_allowed("pain_pillar_evidence",
                                                            pain_confidence,
                                                            gated_sources,
                                                            overrides=overrides):
                return p0["evidence"].strip(), {"source": "pain_pillar_evidence",
                                                "fallback_level": 2,
                                                "gated_sources": gated_sources}
    # Role-generic last-resort pain (language-routed)
    generic = {
        "cfo": {
            "en": "Most KSA finance teams still reconcile trade and payment data manually, which pushes month-end close several days out.",
            "ar": "معظم فرق المالية في المملكة لا تزال تطابق بيانات التجارة والدفع يدوياً، مما يؤخر إقفال نهاية الشهر عدة أيام.",
        },
        "coo": {
            "en": "Operations teams managing multi-party workflows often track delivery confirmations, approvals, and payment milestones across separate systems, which slows resolution when a finance or compliance question requires a clear audit trail.",
            "ar": "فرق العمليات التي تدير سير عمل متعدد الأطراف غالباً تتعامل مع تأكيدات التسليم والموافقات ومراحل الدفع عبر أنظمة متفرقة، مما يبطئ الحسم عند الحاجة إلى تتبع واضح من ناحية مالية أو امتثال.",
        },
        "ceo": {
            "en": "Scaling on credit without a governance layer means disputes and receivables end up steering the business instead of the other way around.",
            "ar": "التوسع بالبيع الآجل دون طبقة حوكمة يعني أن النزاعات والذمم تقود العمل بدلاً من العكس.",
        },
        "legal": {
            "en": "Trade-document workflows split across email, PDFs and ERP exports leave enforceability gaps that surface only when a dispute is already live.",
            "ar": "سير مستندات التجارة الموزّع بين البريد والملفات وتصديرات الأنظمة يترك فجوات في قابلية التنفيذ لا تظهر إلا بعد وقوع نزاع.",
        },
        "sales": {
            "en": "Winning on credit-based terms without verified buyer controls is how deal velocity and write-offs end up coupled.",
            "ar": "الفوز بشروط ائتمانية دون ضوابط مُتحقَّقة على المشترين هو ما يجعل سرعة الصفقات مرتبطة بالشطوبات.",
        },
        "general": {
            "en": "Multi-party trade workflows often leave payment evidence, contract status, and operational approvals split across teams, which slows decisions when a finance or legal question comes up.",
            "ar": "سير العمل التجاري متعدد الأطراف غالباً يترك إثباتات الدفع وحالة العقد والموافقات التشغيلية موزعة بين الفرق، مما يبطئ القرار عند ظهور سؤال مالي أو قانوني.",
        },
        "other": {
            "en": "Multi-party trade workflows often leave payment evidence, contract status, and operational approvals split across teams, which slows decisions when a finance or legal question comes up.",
            "ar": "سير العمل التجاري متعدد الأطراف غالباً يترك إثباتات الدفع وحالة العقد والموافقات التشغيلية موزعة بين الفرق، مما يبطئ القرار عند ظهور سؤال مالي أو قانوني.",
        },
    }
    if role in generic and _pain_source_allowed("role_generic", pain_confidence,
                                                  gated_sources,
                                                  overrides=overrides):
        return generic[role][language], {"source": "role_generic",
                                         "fallback_level": 3, "role": role,
                                         "gated_sources": gated_sources}
    return None, {"source": None, "fallback_level": -1,
                  "gated_sources": gated_sources,
                  "reason": "all_pain_sources_gated_or_missing" if gated_sources else "no_pain_data"}


def _resolve_impact(contact, company, pain_hypothesis, proof_library, language):
    """Impact is optional — returning None is not a render blocker.
    Respects BOTH placeholder=true AND pending_operator_signoff=true as 'dry-run only'."""
    role = _role_from_contact(contact)
    industry = _industry_bucket(company)
    anchors = proof_library.get("impact_anchors", {}) if proof_library else {}
    candidates = [
        f"{role}__{industry}",
        f"{role}__*",
        f"*__{industry}",
    ]
    for key in candidates:
        anchor = anchors.get(key)
        if not anchor or key.startswith("_"):
            continue
        is_gated = bool(anchor.get("placeholder")) or bool(anchor.get("pending_operator_signoff"))
        if is_gated:
            # In live mode, gated anchors are skipped. In dry-run, they're usable.
            if _dry_run_active():
                txt = anchor.get(language)
                if txt:
                    tag = "placeholder" if anchor.get("placeholder") else "pending_signoff"
                    return txt.strip(), {"source": f"impact_anchor_{tag}:{key}",
                                         "fallback_level": 1}
            continue
        # Non-gated, fully live-usable anchor
        txt = anchor.get(language)
        if txt:
            return txt.strip(), {"source": f"impact_anchor:{key}", "fallback_level": 0}
    # Not found — impact token is optional, return None
    return None, {"source": None, "fallback_level": -1}


def _resolve_proof(contact, company, pain_hypothesis, proof_library, language, *,
                   dry_run: bool = False):
    """Proof is optional but preferred. Placeholder + pending_operator_signoff
    proofs are BLOCKED in live mode, usable in dry-run.

    Operator Control Layer (v1.0) precedence:
      - force_status='disabled' → proof is removed from the pool (never used).
      - force_status in {promoted, demoted, neutral} → overrides the
        performance-based perf_adjust for that proof. Firmographic fit remains
        dominant; operator force_status is a stronger version of a calibration
        signal, not a hard select.
      - locked → composer does NOT change its behaviour (locking only affects
        whether feedback_applier may write to performance.status). The
        composer continues to read the current performance status.
    """
    role = _role_from_contact(contact)
    industry = _industry_bucket(company)
    angle = None
    if pain_hypothesis:
        angle = (pain_hypothesis.get("account_pain") or {}).get("primary_angle")
    size_band = _size_band(company)
    country = (company.get("Country") or contact.get("Country") or "").strip()

    pool = proof_library.get("proof_points", []) if proof_library else []
    overrides = _get_operator_overrides()

    def _forced_status(proof_id: str | None) -> str | None:
        """Returns the operator-forced status for this proof_id, or None if
        no override exists. Safe when overrides/module missing."""
        if not proof_id or overrides is None or _opctl is None:
            return None
        try:
            return _opctl.proof_force_status(overrides, proof_id)
        except Exception:
            return None

    def _usable(p: dict) -> bool:
        pid = p.get("id") or ""
        # Operator disable takes precedence over everything — remove from pool.
        if _forced_status(pid) == "disabled":
            return False
        if p.get("placeholder"):
            return dry_run
        if p.get("pending_operator_signoff"):
            return dry_run
        # expiry check
        exp = p.get("expires_at")
        if exp:
            try:
                d = datetime.strptime(exp, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                if d < datetime.now(timezone.utc):
                    return False
            except ValueError:
                pass
        return True

    def _effective_perf_status(p: dict) -> str | None:
        """Resolve the performance status to use for scoring. Operator
        force_status overrides the library performance.status when present."""
        pid = p.get("id") or ""
        forced = _forced_status(pid)
        if forced in ("promoted", "demoted", "neutral"):
            return forced
        raw = ((p.get("performance") or {}).get("status") or "").strip().lower()
        return raw or None

    def _perf_adjust(p: dict) -> int:
        """Performance-status adjustment from feedback loop, possibly
        overridden by operator force_status.
        promoted: +30 (tip ties toward proven winners)
        demoted:  -50 (strong push away from losers; still overridable by firmographic fit)
        neutral / insufficient_data / missing: 0
        Firmographic fit (max 215) remains dominant — this only tips ties.
        """
        status = _effective_perf_status(p)
        if status == "promoted":
            return 30
        if status == "demoted":
            return -50
        return 0

    def _score(p: dict) -> tuple:
        """Higher tuple = better match. Sort descending.
        Tie-breakers: delta_pct (higher = stronger outcome),
        then id ASCENDING (lowered via string negation via sorted-after-primary-desc).
        We return a tuple where index 2 is a NEGATIVE-sortable proxy for id so that
        when sorted descending overall, lower ids still beat higher ids on tie.
        """
        s = 0
        if p.get("industry") == industry:  s += 100
        if p.get("role") == role:          s += 60
        if angle and p.get("pain_category") == angle: s += 40
        if p.get("country") == country or country in ("Saudi Arabia", "KSA"): s += 10
        if p.get("size_band") == size_band: s += 5
        # performance tiebreaker (Decision Activation Layer)
        s += _perf_adjust(p)
        # tie-breakers
        delta = abs((p.get("metric") or {}).get("delta_pct") or 0)
        # id tie-break: flip string ordering by taking a tuple of negated code points
        pid = p.get("id", "") or ""
        id_sortkey = tuple(-ord(c) for c in pid)  # when sorted desc, lower ids win
        return (s, delta, id_sortkey)

    usable = [p for p in pool if _usable(p)]
    if not usable:
        return None, {"source": None, "fallback_level": -1,
                      "reason": "no_usable_proof_points"}
    usable.sort(key=_score, reverse=True)
    best = usable[0]
    txt = best.get(language)
    if not txt:
        # language missing → not a match (we don't auto-translate)
        return None, {"source": None, "fallback_level": -1,
                      "reason": f"proof_{best.get('id')}_missing_{language}"}
    fallback_level = 0
    if best.get("industry") != industry:
        fallback_level = 1
    if best.get("role") != role:
        fallback_level = max(fallback_level, 2)
    raw_perf_status = ((best.get("performance") or {}).get("status") or "").strip().lower() or None
    effective_perf_status = _effective_perf_status(best)
    forced_for_best = _forced_status(best.get("id"))
    return txt.strip(), {
        "source": f"proof:{best.get('id')}",
        "fallback_level": fallback_level,
        "industry_match": best.get("industry") == industry,
        "role_match": best.get("role") == role,
        "angle_match": (angle is not None and best.get("pain_category") == angle),
        "performance_status": effective_perf_status,
        "raw_performance_status": raw_perf_status,
        "operator_force_status": forced_for_best,
    }


def _resolve_cta(contact, company, channel, intent, language):
    """Deterministic rules. No LLM. Priority Tier × Stage × Channel × Intent."""
    tier = (company.get("Priority Tier") or company.get("CPS Priority Tier") or "").upper()
    stage = (contact.get("Stage") or "").strip()

    # ── Lead Tier fallback: used when CPS Priority Tier is not yet populated ────
    _raw_lead_tier = (
        contact.get("Lead Tier") or contact.get("tier") or contact.get("Tier")
        or company.get("Lead Tier") or company.get("tier") or company.get("Tier")
        or ""
    ).upper().strip()
    _LEAD_TIER_MAP = {
        "HOT": "HOT", "H1": "HOT", "HIGH": "HOT", "ACTION_READY": "HOT",
        "WARM": "WARM", "MEDIUM": "WARM",
        "COLD": "COLD", "LOW": "COLD",
    }
    lead_tier = _LEAD_TIER_MAP.get(_raw_lead_tier, "")
    # ─────────────────────────────────────────────────────────────────────────────

    # Channel_router and escalation intents have their own CTA pool
    cta_en = cta_ar = None
    if intent.startswith("channel_router_track_b"):
        cta_en = "Reply 'yes' and I'll send a 15-min slot tomorrow."
        cta_ar = "أجب بـ 'نعم' وسأرسل لك موعداً لمدة 15 دقيقة غداً."
    elif intent.startswith("channel_router_track_a"):
        cta_en = "Reply when you're ready — I'll send the 2-page brief right after."
        cta_ar = "راسلني متى ما كنت جاهزاً — سأرسل لك الموجز المكوّن من صفحتين مباشرة بعد ذلك."
    elif intent.startswith("channel_router_track_c"):
        cta_en = "Worth a quick check-in this week to see if anything's changed?"
        cta_ar = "ما رأيك في لقاء قصير هذا الأسبوع لمعرفة ما إن تغيّر شيء؟"
    elif intent.startswith("escalation_h1"):
        cta_en = "Can we lock 20 minutes tomorrow? I'll send two times."
        cta_ar = "هل يمكننا تثبيت 20 دقيقة غداً؟ سأرسل لك موعدين."
    elif intent.startswith("escalation_h2"):
        cta_en = "Shall I send the proposal draft before our call?"
        cta_ar = "هل أرسل مسودة المقترح قبل اتصالنا؟"
    elif intent.startswith("escalation_h3"):
        cta_en = "What would it take to get this over the line this quarter?"
        cta_ar = "ما الذي يلزم لإنهاء هذا الأمر هذا الربع؟"
    elif tier == "P1" and channel == "email" and intent == "cold_open":
        cta_en = "Worth 15 minutes Tuesday or Wednesday at 10 AM KSA?"
        cta_ar = "هل يناسبك لقاء 15 دقيقة الثلاثاء أو الأربعاء القادم الساعة 10 صباحاً بتوقيت الرياض؟"
    elif tier == "P1" and channel == "whatsapp":
        cta_en = "Worth 15 min tomorrow — 10 AM or 2 PM?"
        cta_ar = "هل يناسبك لقاء 15 دقيقة غداً — 10 صباحاً أو 2 ظهراً؟"
    elif tier == "P2" and channel == "email":
        cta_en = "Want me to send the 2-page control-framework brief?"
        cta_ar = "هل ترغب أن أرسل لك الموجز المكوّن من صفحتين حول إطار الحوكمة؟"
    elif tier == "P2":
        cta_en = "Happy to send a 2-page brief — interested?"
        cta_ar = "يسعدني إرسال موجز من صفحتين — هل يهمك ذلك؟"
    elif intent == "follow_up":
        cta_en = "Bumping this — should I send the brief, or is the timing off?"
        cta_ar = "أعاود التواصل — هل أرسل الموجز أم أن التوقيت غير مناسب؟"
    else:
        # P3 / unset Priority Tier — check Lead Tier fallback before blocking
        if lead_tier == "HOT" and channel == "email" and intent == "cold_open":
            cta_en = "Worth 15 minutes this week to see if this is relevant?"
            cta_ar = "هل يناسبك لقاء 15 دقيقة هذا الأسبوع لمعرفة ما إذا كان هذا مناسباً؟"
        elif lead_tier == "HOT" and channel == "whatsapp":
            cta_en = "Worth a quick 15-min check this week?"
            cta_ar = "هل يناسبك فحص سريع لمدة 15 دقيقة هذا الأسبوع؟"
        elif lead_tier == "WARM" and channel == "email":
            cta_en = "Should I send a short brief with the relevant use case?"
            cta_ar = "هل أرسل لك موجزاً قصيراً بالحالة الأقرب لكم؟"
        elif lead_tier == "WARM" and channel == "whatsapp":
            cta_en = "Should I send the short brief?"
            cta_ar = "هل أرسل لك الموجز القصير؟"
        else:
            # COLD or no lead_tier — no CTA, keep blocked
            return None, {"source": None, "fallback_level": -1}
        return (cta_en if language == "en" else cta_ar), {
            "source": f"cta_rule:lead_tier={lead_tier}:channel={channel}:intent={intent}",
            "fallback_level": 1,
        }
    return (cta_en if language == "en" else cta_ar), {
        "source": f"cta_rule:tier={tier or 'NA'}:channel={channel}:intent={intent}",
        "fallback_level": 0,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# DRY-RUN CONTEXT (module-level — simple flag, thread-local not needed at v0.1)
# ═══════════════════════════════════════════════════════════════════════════════

_DRY_RUN_FLAG = {"active": False}

def _dry_run_active() -> bool: return _DRY_RUN_FLAG["active"]
def _allow_placeholder_live() -> bool: return False  # never in live mode


# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC API
# ═══════════════════════════════════════════════════════════════════════════════

_PROOF_LIBRARY_CACHE: dict | None = None
_TEMPLATES_CACHE: dict | None = None
_PAIN_CONFIDENCE_CACHE: dict | None = None
_OPERATOR_OVERRIDES_CACHE: dict | None = None


def _get_proof_library() -> dict:
    global _PROOF_LIBRARY_CACHE
    if _PROOF_LIBRARY_CACHE is None:
        _PROOF_LIBRARY_CACHE = _load_proof_library()
    return _PROOF_LIBRARY_CACHE


def _get_pain_confidence() -> dict:
    """Lazy-cached pain_confidence.json. Empty dict → no gating (cold-start)."""
    global _PAIN_CONFIDENCE_CACHE
    if _PAIN_CONFIDENCE_CACHE is None:
        _PAIN_CONFIDENCE_CACHE = _load_pain_confidence()
    return _PAIN_CONFIDENCE_CACHE


def _get_operator_overrides() -> dict | None:
    """Lazy-cached operator_overrides.json. None → no overrides (cold-start
    preserved). Safe on missing file or missing operator_controls module."""
    global _OPERATOR_OVERRIDES_CACHE
    if _OPERATOR_OVERRIDES_CACHE is not None:
        return _OPERATOR_OVERRIDES_CACHE
    if _opctl is None:
        return None
    try:
        ov = _opctl.load_overrides(OPERATOR_OVERRIDES_PATH)
    except Exception as e:
        logging.getLogger("message_composer").warning(
            f"Failed to load operator overrides from {OPERATOR_OVERRIDES_PATH}: {e}"
        )
        return None
    _OPERATOR_OVERRIDES_CACHE = ov
    return _OPERATOR_OVERRIDES_CACHE


def reset_operator_overrides_cache() -> None:
    """Clear the cached overrides. Called by self-tests to get a fresh read.
    Public so external callers (reloading composer in-process) can bust it."""
    global _OPERATOR_OVERRIDES_CACHE
    _OPERATOR_OVERRIDES_CACHE = None


def reset_pain_confidence_cache() -> None:
    """Clear the cached pain_confidence. Parallel to overrides cache bust."""
    global _PAIN_CONFIDENCE_CACHE
    _PAIN_CONFIDENCE_CACHE = None


def _get_templates() -> dict:
    global _TEMPLATES_CACHE
    if _TEMPLATES_CACHE is None:
        _TEMPLATES_CACHE = _load_templates()
    return _TEMPLATES_CACHE


def resolve_tokens(contact, company, pain_hypothesis, proof_library, intent, channel, language,
                   *, dry_run: bool = False) -> tuple[dict, dict]:
    tokens: dict = {}
    report: dict = {}
    t, r = _resolve_trigger(contact, company, pain_hypothesis, language)
    tokens["trigger"], report["trigger"] = t, r
    t, r = _resolve_pain(contact, company, pain_hypothesis, language)
    tokens["pain"], report["pain"] = t, r
    t, r = _resolve_impact(contact, company, pain_hypothesis, proof_library, language)
    tokens["impact"], report["impact"] = t, r
    t, r = _resolve_proof(contact, company, pain_hypothesis, proof_library, language, dry_run=dry_run)
    tokens["proof"], report["proof"] = t, r
    t, r = _resolve_cta(contact, company, channel, intent, language)
    tokens["cta"], report["cta"] = t, r
    return tokens, report


def _check_required_tokens(tokens: dict) -> str | None:
    for k in TOKENS_REQUIRED:
        if not tokens.get(k):
            return f"missing_required_token:{k}"
    return None


def _select_template(registry, intent, channel, resolved_tokens: dict, variant: str | None = None):
    key = (intent, channel)
    variants = registry.get(key) or []
    if not variants:
        return None, None
    resolved_keys = {k for k, v in resolved_tokens.items() if v}
    eligible = [
        v for v in variants
        if set(v.get("requires_tokens", [])).issubset(resolved_keys)
    ]
    if not eligible:
        return None, None
    if variant:
        for v in eligible:
            if v.get("id") == variant:
                return v, None
    # pick the variant with the most requirements — richer template first
    eligible.sort(key=lambda v: len(v.get("requires_tokens", [])), reverse=True)
    return eligible[0], None


def validate_template(template_text: str) -> tuple[bool, list]:
    """Asserts only {{allowed}} substitutions appear. Returns (ok, [errors])."""
    errors: list = []
    referenced = set(re.findall(r"\{\{\s*(\w+)\s*\}\}", template_text))
    unknown = referenced - ALLOWED_SUBST
    if unknown:
        errors.append(f"unknown_tokens:{sorted(unknown)}")
    return len(errors) == 0, errors


def _render(template: str, tokens: dict, envelope: dict) -> str:
    """Substitute {{var}} with strict-miss handling — missing required var returns unchanged."""
    merged = {**{k: (v or "") for k, v in tokens.items()}, **envelope}
    def sub(m):
        name = m.group(1).strip()
        return str(merged.get(name, ""))
    # Substitute everything known
    body = re.sub(r"\{\{\s*(\w+)\s*\}\}", sub, template)
    # Collapse any run of 3+ newlines to 2 (happens when {{impact}} or {{proof}} is empty)
    body = re.sub(r"\n{3,}", "\n\n", body)
    # Trim
    return body.strip() + "\n" if template.endswith("\n") else body.strip()


def _build_trigger_short(trigger: str | None, max_chars: int = 30) -> str:
    """Short slug of the trigger for subject lines. Caps at max_chars."""
    if not trigger:
        return ""
    # Replace hyphens with spaces before stripping punctuation so
    # hyphenated words (e.g. "Medical-device") become two words ("Medical device")
    normalised = trigger.replace("-", " ")
    cleaned = re.sub(r"[^\w\s\u0600-\u06FF]", "", normalised).split()
    # Build up greedily but stop before exceeding max_chars
    out: list = []
    running = 0
    for w in cleaned[:6]:
        add = (1 if out else 0) + len(w)
        if running + add > max_chars:
            break
        out.append(w)
        running += add
    return " ".join(out).lower()


def _post_render_checks(body: str, subject: str | None, channel: str, language: str) -> list:
    """Returns list of blocking reasons. Empty list = ok."""
    problems = []
    # Length cap
    cap = LENGTH_CAPS.get(channel)
    if cap and len(body) > cap:
        problems.append(f"length_exceeded:{channel}:{len(body)}>{cap}")
    if subject:
        scap = SUBJECT_CAPS.get(language, 60)
        if len(subject) > scap:
            problems.append(f"subject_length_exceeded:{language}:{len(subject)}>{scap}")
    # Banned phrases
    lower_body = body.lower()
    for phrase in BANNED_PHRASES:
        if phrase.lower() in lower_body:
            problems.append(f"banned_phrase:{phrase}")
    for rx in BANNED_REGEX:
        if rx.search(body):
            problems.append(f"banned_regex:{rx.pattern}")
    # Forbidden brand leak — any capitalised word run not in allowlist that looks brand-ish.
    # Crude: flag any long-form explicit mention of "our client / our customer" etc.
    return problems


def compose(contact: dict, company: dict, channel: str, intent: str,
            pain_hypothesis: dict | None = None,
            proof_library: dict | None = None,
            *,
            language_override: str | None = None,
            template_variant: str | None = None,
            sender_name: str = "Ragheed",
            dry_run: bool = False) -> RenderResult:
    """Public entry point. See MESSAGE_COMPOSER_SPEC.md for full contract."""
    _DRY_RUN_FLAG["active"] = dry_run
    # Validate inputs
    if channel not in CHANNELS:
        return RenderResult(status="blocked", blocked_reason=f"invalid_channel:{channel}")
    if intent not in INTENTS:
        return RenderResult(status="blocked", blocked_reason=f"invalid_intent:{intent}")
    # Load stores
    if proof_library is None:
        proof_library = _get_proof_library()
    # Pain Hypothesis: if not passed, try cache
    if pain_hypothesis is None:
        cid = company.get("notion_page_id") or company.get("id") or ""
        pain_hypothesis = _load_pain_hypothesis_from_cache(cid)
    # Early veto
    if pain_hypothesis and pain_hypothesis.get("disqualify") is True:
        reason = pain_hypothesis.get("disqualify_reason") or "unspecified"
        return RenderResult(status="blocked", blocked_reason=f"disqualified:{reason}")
    # Language
    language = language_override if language_override in LANGUAGES else resolve_language(contact, company)
    # Resolve tokens
    tokens, token_report = resolve_tokens(
        contact, company, pain_hypothesis, proof_library, intent, channel, language,
        dry_run=dry_run
    )
    # Required check
    missing = _check_required_tokens(tokens)
    if missing:
        return RenderResult(
            status="blocked",
            blocked_reason=missing,
            language=language,
            token_report=token_report,
        )
    # Template selection
    registry = _get_templates()
    template, _ = _select_template(registry, intent, channel, tokens, template_variant)
    if not template:
        return RenderResult(
            status="blocked",
            blocked_reason=f"no_eligible_template:{intent}:{channel}",
            language=language,
            token_report=token_report,
        )
    raw = template.get(language) or {}
    body_template = raw.get("body")
    subject_template = raw.get("subject")
    if not body_template:
        # Language missing from template — try fallback to en with warning
        en_raw = template.get("en") or {}
        if en_raw.get("body"):
            body_template = en_raw["body"]
            subject_template = en_raw.get("subject")
            token_report["_language_fallback"] = f"{language}→en"
            language = "en"
        else:
            return RenderResult(
                status="blocked",
                blocked_reason=f"template_missing_language:{template.get('id')}:{language}",
                language=language,
                token_report=token_report,
            )
    # Validate template structurally
    valid, errs = validate_template(body_template + (subject_template or ""))
    if not valid:
        return RenderResult(
            status="blocked",
            blocked_reason=f"template_validation_failed:{errs}",
            language=language,
            token_report=token_report,
        )
    # Envelope
    first_name = (contact.get("First Name") or (contact.get("Full Name") or "").split(" ")[0] or "").strip()
    company_name = company.get("Name") or company.get("company_name") or ""
    trigger_short = _build_trigger_short(tokens.get("trigger"))
    envelope = {
        "first_name": first_name,
        "company_name": company_name,
        "sender_name": sender_name,
        "trigger_short": trigger_short,
    }
    # Render
    body = _render(body_template, tokens, envelope)
    subject = _render(subject_template, tokens, envelope) if subject_template else None
    # Post-render checks
    problems = _post_render_checks(body, subject, channel, language)
    if problems:
        return RenderResult(
            status="blocked",
            blocked_reason=";".join(problems),
            body=body,  # exposed for debugging, but caller must not ship
            subject=subject,
            language=language,
            template_id=template.get("id"),
            token_report=token_report,
        )
    # Warnings (non-blocking)
    warnings = []
    if not tokens.get("impact"):  warnings.append("impact_missing")
    if not tokens.get("proof"):   warnings.append("proof_missing")
    status = "fallback_rendered" if any(
        (r or {}).get("fallback_level", 0) >= 2 for r in token_report.values()
    ) else "rendered"
    return RenderResult(
        status=status,
        body=body,
        subject=subject,
        language=language,
        template_id=template.get("id"),
        token_report=token_report,
        warnings=warnings,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# STATS & COVERAGE
# ═══════════════════════════════════════════════════════════════════════════════

def compute_coverage(proof_library: dict, active_matrix: list[tuple[str, str]] | None = None) -> dict:
    """
    Report which (industry, role) pairs in the active sales matrix have NO
    live-active proof_point. Default active matrix: KSA banking/retail × cfo/ceo/legal.
    """
    if active_matrix is None:
        active_matrix = [
            ("banking", "cfo"), ("banking", "ceo"), ("banking", "legal"),
            ("retail", "cfo"),  ("retail", "ceo"),
            ("financial_services", "cfo"),
            ("wholesale_trade", "ceo"),
            ("manufacturing", "ceo"),
        ]
    pps = [p for p in proof_library.get("proof_points", [])
           if not p.get("placeholder") and not p.get("pending_operator_signoff")]
    coverage = []
    for ind, role in active_matrix:
        matches = [p for p in pps if p.get("industry") == ind and p.get("role") == role]
        coverage.append({
            "industry": ind,
            "role": role,
            "live_proof_count": len(matches),
            "gap": len(matches) == 0,
            "sample_id": matches[0]["id"] if matches else None,
        })
    return {
        "active_matrix_size": len(active_matrix),
        "pairs_covered": sum(1 for c in coverage if not c["gap"]),
        "pairs_missing": [f"{c['industry']}:{c['role']}" for c in coverage if c["gap"]],
        "detail": coverage,
    }


def write_stats(totals: dict, coverage: dict, duration_s: float):
    stats = {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "composer_version": "v0.1",
        "duration_seconds": round(duration_s, 3),
        "totals": totals,
        "coverage_gaps": coverage,
    }
    STATS_FILE.write_text(json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info(f"Stats written to {STATS_FILE}")


# ═══════════════════════════════════════════════════════════════════════════════
# SELF-TEST
# ═══════════════════════════════════════════════════════════════════════════════

def _self_test_contact(lang="en"):
    return {
        "First Name": "Khalid" if lang == "ar" else "John",
        "Full Name": "Khalid Al-X" if lang == "ar" else "John Doe",
        "Title": "Chief Financial Officer",
        "Seniority": "c_suite",
        "Country": "Saudi Arabia",
        "Stage": "Prospect",
        "Language": lang,
    }


def _self_test_company(industry="banking", tier="P1"):
    return {
        "Name": "FinCorp KSA",
        "Industry": industry,
        "Employee Count": 2500,
        "Country": "Saudi Arabia",
        "Priority Tier": tier,
        "Headcount Growth 12M": 18,
        "notion_page_id": "test-notion-id",
    }


def _self_test_pain_hypothesis():
    return {
        "schema_version": "1.0",
        "account_pain": {
            "summary": "Manual reconciliation of trade and payment data is the dominant operational tax.",
            "primary_angle": "control",
            "confidence": 0.78,
        },
        "why_now": "New KSA real-time trade-reporting requirement (Q1 2026) plus 18% finance headcount growth.",
        "opening_hook": "Saudi auditors tightened real-time trade-reporting requirements in Q1 2026.",
        "pain_pillars": [{"name": "Reconciliation drag", "evidence": "Job postings surge", "angle": "control"}],
        "personas": {
            "cfo": {
                "pain": "Teams like yours still reconcile trade and payment data in spreadsheets, so month-end close slips four to six days.",
                "language": {
                    "en": "Teams like yours still reconcile trade and payment data in spreadsheets, so month-end close slips four to six days.",
                    "ar": "الفرق المماثلة لفريقك ما زالت تطابق بيانات التجارة والدفع يدوياً، فيؤخر ذلك إقفال الشهر أربعة إلى ستة أيام.",
                },
            },
            "ceo": {"pain": "Scale-control mismatch.", "language": {"en": "Scale-control mismatch.", "ar": "عدم توازن بين التوسع والتحكم."}},
            "sales": {"pain": "Cycle drag.", "language": {"en": "Cycle drag.", "ar": "تأخر الدورة."}},
            "legal": {"pain": "Enforceability gaps.", "language": {"en": "Enforceability gaps.", "ar": "فجوات في قابلية التنفيذ."}},
        },
        "primary_persona": "cfo",
        "anti_icp_risk": {"flag": False, "reason": None},
        "disqualify": False,
        "disqualify_reason": None,
        "tags": ["banking", "ksa"],
    }


def run_self_test() -> int:
    print("message_composer v0.1 — self-test")
    print("=" * 60)
    failures = 0
    contact = _self_test_contact("en")
    company = _self_test_company("banking", "P1")
    ph = _self_test_pain_hypothesis()
    pl = _get_proof_library()
    # Test 1: live mode with placeholder proofs — proof token should be absent (blocked from use)
    r = compose(contact, company, "email", "cold_open", pain_hypothesis=ph, proof_library=pl, dry_run=False)
    assert r.status in ("rendered", "fallback_rendered"), f"T1: expected render, got {r.status}: {r.blocked_reason}"
    # Proof should NOT be rendered in live mode if all PL entries are placeholders
    live_proof_count = sum(1 for p in pl.get("proof_points", [])
                           if not p.get("placeholder") and not p.get("pending_operator_signoff"))
    if live_proof_count == 0:
        assert not r.token_report.get("proof", {}).get("source"), "T1: live mode should not use placeholder proofs"
        assert "proof_missing" in r.warnings
    print(f"  T1 live-mode with only placeholder proofs → {r.status} (proof_missing={('proof_missing' in r.warnings)})")
    # Test 2: dry-run mode should allow placeholder proofs
    r = compose(contact, company, "email", "cold_open", pain_hypothesis=ph, proof_library=pl, dry_run=True)
    assert r.status in ("rendered", "fallback_rendered"), f"T2: expected render in dry-run, got {r.status}"
    print(f"  T2 dry-run allows placeholders → {r.status}")
    # Test 3: missing Pain Hypothesis should block (pain required)
    r = compose(contact, company, "email", "cold_open", pain_hypothesis=None, proof_library=pl, dry_run=False)
    # Note: our fallback chain includes role_generic pain, so pain may still resolve
    # What blocks is NOT having any pain source. Check trigger — without PH, trigger falls back to
    # headcount_growth (18%), so it should still render.
    print(f"  T3 no Pain Hypothesis, headcount fallback → {r.status}")
    # Test 4: disqualify veto
    ph_disq = dict(ph); ph_disq["disqualify"] = True; ph_disq["disqualify_reason"] = "cash-only business"
    r = compose(contact, company, "email", "cold_open", pain_hypothesis=ph_disq, proof_library=pl)
    assert r.status == "blocked" and "disqualified" in (r.blocked_reason or ""), f"T4 failed: {r.blocked_reason}"
    print(f"  T4 disqualify veto → {r.status}: {r.blocked_reason}")
    # Test 5: banned phrase detection
    bad_body = "Hi there — we help companies scale. Let me know if interested. — Ragheed"
    problems = _post_render_checks(bad_body, None, "email", "en")
    assert problems, "T5: expected banned phrases to trip"
    assert any("banned_phrase" in p for p in problems)
    print(f"  T5 banned-phrase detection → {len(problems)} problems caught")
    # Test 6: language routing
    ar_contact = _self_test_contact("ar")
    lang = resolve_language(ar_contact, company)
    assert lang == "ar", f"T6 expected ar, got {lang}"
    print(f"  T6 Arabic routing → {lang}")
    # Test 7: template validation rejects unknown tokens
    ok, errs = validate_template("Hi {{first_name}}, {{not_a_real_token}} and {{pain}}")
    assert not ok and any("unknown_tokens" in e for e in errs), f"T7 unexpected pass: {errs}"
    print(f"  T7 template validation rejects unknown → {errs[0]}")
    # Test 8: length cap enforcement
    long_body = "a" * 900
    problems = _post_render_checks(long_body, None, "email", "en")
    assert any("length_exceeded" in p for p in problems), "T8 length cap should trigger"
    print(f"  T8 length cap → {[p for p in problems if 'length_exceeded' in p][0]}")
    # Test 9: P3 tier blocks (no CTA → no send)
    company_p3 = dict(company); company_p3["Priority Tier"] = "P3"
    r = compose(contact, company_p3, "email", "cold_open", pain_hypothesis=ph, proof_library=pl)
    # For cold_open intent, P3 returns None CTA ->
    print(f"  T9 P3 tier on cold_open → {r.status}: {r.blocked_reason}")
    # Test 10: coverage report
    cov = compute_coverage(pl)
    print(f"  T10 coverage: {cov['pairs_covered']}/{cov['active_matrix_size']} covered; "
          f"missing={cov['pairs_missing'][:3]}{'...' if len(cov['pairs_missing']) > 3 else ''}")
    # Test 11: whatsapp Channel Router Track B
    r = compose(contact, company, "whatsapp", "channel_router_track_b",
                pain_hypothesis=ph, proof_library=pl, dry_run=True)
    print(f"  T11 WhatsApp CR Track B → {r.status}")
    assert r.status in ("rendered", "fallback_rendered"), f"T11 failed: {r.blocked_reason}"
    # Test 12: Arabic render end-to-end
    r = compose(ar_contact, company, "email", "cold_open",
                pain_hypothesis=ph, proof_library=pl, dry_run=True, language_override="ar")
    assert r.status in ("rendered", "fallback_rendered"), f"T12 failed: {r.blocked_reason}"
    assert r.language == "ar"
    assert _ARABIC_CHAR_RE.search(r.body or ""), "T12: Arabic render should contain Arabic chars"
    print(f"  T12 Arabic end-to-end → {r.status}, body_len={len(r.body or '')}")
    # Test 13: Lead Tier HOT fallback CTA when Priority Tier is absent
    contact_hot = dict(contact); contact_hot["Lead Tier"] = "HOT"
    company_no_tier = dict(_self_test_company("construction", "P1"))
    company_no_tier.pop("Priority Tier", None)   # remove CPS tier
    cta_text, cta_meta = _resolve_cta(contact_hot, company_no_tier, "email", "cold_open", "en")
    cta_src = cta_meta.get("source") or ""
    assert cta_text is not None, f"T13: expected CTA text, got None (meta={cta_meta})"
    assert "lead_tier=HOT" in cta_src, f"T13: expected lead_tier=HOT in source, got {cta_src!r}"
    assert cta_meta.get("fallback_level") == 1, \
        f"T13: expected fallback_level=1, got {cta_meta}"
    print(f"  T13 Lead Tier HOT CTA fallback -> cta_src={cta_src}")
    # Test 14: generic role pain fallback (role=other, no Pain Hypothesis)
    contact_other = {
        "Title": "",
        "Seniority": "",
        "Lead Tier": "HOT",
        "Stage": "Prospect",
        "Country": "Saudi Arabia",
    }
    company_const = dict(_self_test_company("construction", "P1"))
    company_const.pop("Priority Tier", None)
    pain_text, pain_meta = _resolve_pain(contact_other, company_const, None, "en")
    pain_src = pain_meta.get("source") or ""
    pain_role = pain_meta.get("role") or ""
    assert pain_text is not None, "T14: expected pain text, got None"
    assert pain_src == "role_generic", f"T14: expected role_generic, got {pain_src!r}"
    assert pain_role in ("other", "general"), f"T14: expected role other/general, got {pain_role!r}"
    assert "trade" in pain_text.lower(), "T14: generic pain should mention trade workflows"
    print(f"  T14 generic role pain fallback -> role={pain_role}, source={pain_src}")
    print("=" * 60)
    print(f"Self-test complete: {14 - failures}/14 passed")
    return 0 if failures == 0 else 1

def run_demo():
    contact = _self_test_contact("en")
    company = _self_test_company("banking", "P1")
    ph = _self_test_pain_hypothesis()
    pl = _get_proof_library()
    for mode, label in [(True, "DRY-RUN (placeholders allowed)"), (False, "LIVE (placeholders blocked)")]:
        print(f"\n═══ {label} ═══")
        r = compose(contact, company, "email", "cold_open",
                    pain_hypothesis=ph, proof_library=pl, dry_run=mode)
        print(f"status: {r.status}")
        print(f"template: {r.template_id}")
        print(f"language: {r.language}")
        print(f"subject: {r.subject!r}")
        print(f"warnings: {r.warnings}")
        if r.blocked_reason:
            print(f"BLOCKED: {r.blocked_reason}")
        else:
            print("--- body ---")
            print(r.body)
            print("--- /body ---")
        print(f"token report: {json.dumps(r.token_report, indent=2, ensure_ascii=False)[:800]}")


def run_coverage_report():
    pl = _get_proof_library()
    cov = compute_coverage(pl)
    print(json.dumps(cov, indent=2, ensure_ascii=False))
    return 0 if not cov["pairs_missing"] else 2


def main():
    parser = argparse.ArgumentParser(description="Message Composer v0.1")
    parser.add_argument("--self-test", action="store_true", help="Run offline self-test")
    parser.add_argument("--demo", action="store_true", help="Render a demo message")
    parser.add_argument("--coverage", action="store_true", help="Report Proof Library coverage gaps")
    args = parser.parse_args()
    t0 = time.time()
    if args.self_test:
        rc = run_self_test()
        sys.exit(rc)
    if args.coverage:
        rc = run_coverage_report()
        sys.exit(rc)
    if args.demo:
        run_demo()
        # Emit stats on demo
        pl = _get_proof_library()
        cov = compute_coverage(pl)
        write_stats({"compose_calls": 2, "demo_mode": True}, cov, time.time() - t0)
        sys.exit(0)
    parser.print_help()
    sys.exit(0)


if __name__ == "__main__":
    main()
