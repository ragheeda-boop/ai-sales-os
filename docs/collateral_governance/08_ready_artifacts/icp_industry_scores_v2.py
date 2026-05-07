# ═══════════════════════════════════════════════════════════════════════════════
# ICP_INDUSTRY_SCORES v2.0 — Collateral-aligned, ICP-corrected (2026-04-23)
# ═══════════════════════════════════════════════════════════════════════════════
# Replaces the 2025-era dict in scripts/core/constants.py.
#
# Source of truth for industry-fit scoring. Reflects:
#   - Ragheed's ICP correction (2026-04-20): Medical + Construction = 100;
#     FinTech/Banking = 35; licensed-trade-finance FinTech = 0 (Anti-ICP).
#   - Marketing Collateral (Sales & CS Use 2026): Buyer Kit names
#     "Construction, FMCG, Manufacturing, Healthcare" as target industries;
#     Tarmeem Kit names the full construction ecosystem sub-segments.
#   - Financing partner eligibility (SAB, Ta'ajeer, Thimar) targets SMEs
#     in real-economy verticals, not financial services companies.
#
# Used by scoring/lead_score.py (industry_fit_score 15% weight of Lead Score).
# Lookup rules: lowercase-exact-match first; fall back via INDUSTRY_KEYWORD_MAP.
# Unknown / unmatched → INDUSTRY_UNKNOWN_FIT = 25.
# ═══════════════════════════════════════════════════════════════════════════════

ICP_INDUSTRY_SCORES = {
    # ────────────────────────────────────────────────────────────────────
    # Tier 1: Core ICP — maximum fit (MUHIDE's primary customers)
    # Explicitly named in Buyer Kit cover or Tarmeem kit.
    # ────────────────────────────────────────────────────────────────────
    "construction":                       100,
    "building materials":                 100,
    "real estate development":            100,
    "civil engineering":                  100,
    "architecture & planning":             95,
    "infrastructure":                     100,

    "medical devices":                    100,
    "medical supplies":                   100,
    "hospital & health care":             100,
    "health, wellness & fitness":          85,
    "pharmaceuticals":                     95,
    "medical practice":                   100,
    "biotechnology":                       80,

    "consumer goods":                      95,  # FMCG — explicit Buyer Kit target
    "food & beverages":                    95,
    "food production":                     90,

    "manufacturing":                      100,
    "industrial automation":               90,
    "mechanical or industrial engineering": 90,
    "chemicals":                           85,
    "mining & metals":                     80,
    "machinery":                           85,

    # ────────────────────────────────────────────────────────────────────
    # Tier 2: Strong secondary — high fit
    # Import-heavy / receivables-heavy / B2B trade verticals adjacent to Tier 1.
    # ────────────────────────────────────────────────────────────────────
    "import and export":                   90,
    "wholesale":                           85,
    "wholesale trade":                     85,
    "logistics & supply chain":            80,
    "transportation/trucking/railroad":    75,
    "warehousing":                         75,
    "maritime":                            70,
    "package/freight delivery":            70,
    "3pl":                                 75,

    "oil & energy":                        75,
    "utilities":                           65,
    "automotive":                          75,  # fleet + aftermarket suppliers
    "aviation & aerospace":                55,
    "defense & space":                     55,

    # ────────────────────────────────────────────────────────────────────
    # Tier 3: Adjacent — moderate fit
    # May buy MUHIDE if they have receivables pain; but not primary target.
    # ────────────────────────────────────────────────────────────────────
    "telecommunications":                  50,
    "information technology and services": 45,
    "information technology":              45,
    "computer software":                   40,
    "real estate":                         60,  # real estate agencies; RE_Developer is higher
    "facilities services":                 55,
    "management consulting":               45,
    "accounting":                          50,
    "professional services":               45,
    "education management":                30,
    "higher education":                    30,

    # ────────────────────────────────────────────────────────────────────
    # Tier 4: Weak fit — low alignment
    # ────────────────────────────────────────────────────────────────────
    "retail":                              25,  # retail as a direct prospect is weak;
                                                 # FMCG selling INTO retail stays Tier 1
    "apparel & fashion":                   20,
    "hospitality":                         25,
    "restaurants":                         20,
    "entertainment":                       15,
    "media production":                    15,
    "broadcast media":                     15,
    "publishing":                          15,
    "luxury goods & jewelry":              20,

    # ────────────────────────────────────────────────────────────────────
    # Anti-ICP: banks / fintechs / government — DO NOT PROSPECT DIRECTLY
    # Banks and NBFIs are MUHIDE PARTNERS, not customers.
    # Licensed trade-finance FinTech = direct competitor.
    # SAMA-regulated banks = partners, not prospects.
    # ────────────────────────────────────────────────────────────────────
    "banking":                             25,  # demoted; partner, not target
    "financial services":                  25,  # demoted; partner, not target
    "investment banking":                  20,
    "capital markets":                     25,
    "fintech":                             20,  # broad fintech; licensed trade finance = 0 (handled via Anti-ICP Flag)
    "insurance":                           30,  # TCI partners; non-TCI insurers can be customers
    "investment management":               25,
    "venture capital & private equity":    15,

    "government administration":            0,  # Anti-ICP hard reject per doctrine
    "government relations":                 5,
    "public policy":                        0,
    "military":                            10,  # rare; defense contractors could qualify via manufacturing map

    # ────────────────────────────────────────────────────────────────────
    # Fallback
    # ────────────────────────────────────────────────────────────────────
    # Any industry not in this dict → INDUSTRY_UNKNOWN_FIT (25)
}

# Used by lead_score.py and any other consumer.
INDUSTRY_UNKNOWN_FIT = 25

# Anti-ICP industries that hard-set Anti-ICP Flag (separate from fit score)
# — no amount of signal overrides these.
ANTI_ICP_INDUSTRIES = {
    "government administration",
    "public policy",
    "military",  # defense-only (not defense-adjacent manufacturing)
    # Note: specific licensed-trade-finance FinTech companies get flagged per-company,
    # not via industry string.
}
