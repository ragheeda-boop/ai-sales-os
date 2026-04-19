#!/usr/bin/env python3
"""
Composition Ledger — v1.0 — AI Sales OS Revenue Feedback Loop

An append-only JSONL ledger that records EVERY composer visibility render so the
feedback aggregator can later join those events against Apollo engagement
(replies / positive replies / meetings / bounces) to evaluate per-cell,
per-proof, per-pain-hypothesis, per-trigger, and per-template performance.

Storage model:
    Live window:      data/composition_ledger.jsonl
    Monthly archive:  data/learning/archive/YYYY-MM.jsonl.gz

Retention:
    - Live ledger holds the last LIVE_WINDOW_DAYS (default 90) of records.
    - On each `rotate_if_needed()`, records older than the window are sliced
      out, grouped by their YYYY-MM month bucket, and appended to the matching
      gzipped archive (gzip 'ab' mode = lossless concatenation of jsonl gz).
    - The live ledger is then atomically rewritten to contain only fresh
      records.
    - Live ledger is never rewritten unless rotation actually moves records.

Invariants:
    - Append-only writes. No record is ever mutated in place.
    - All writes are atomic (tmp + os.replace) for the live ledger.
    - Public API never raises into the caller; failures degrade to logged
      warnings so a broken ledger can never break outbound enrollment.
    - Schema is forward-compatible: unknown keys on read are tolerated.
    - All timestamps are ISO-8601 UTC ("YYYY-MM-DDTHH:MM:SS+00:00").

Record shape (schema_version = "1.0"):
    {
        "schema_version":    "1.0",
        "composition_id":    "<uuid4>",
        "timestamp":         "2026-04-19T08:00:00+00:00",
        "apollo_contact_id": "<apollo id — primary join key>",
        "notion_page_id":    "<contact page id>",
        "contact_name":      "...",
        "contact_email":     "...",
        "contact_seniority": "...",
        "company_name":      "...",
        "company_notion_id": "...",
        "industry_bucket":   "banking" | "retail" | "..." | "<industry>",
        "role":              "cfo" | "ceo" | "legal" | "sales" | "coo" | "other",
        "cell":              "<industry_bucket>:<role>",
        "tier":              "HOT" | "WARM" | "COLD" | "<priority tier>",
        "language":          "en" | "ar",
        "language_natural":  "en" | "ar",          # what the composer would have picked
        "language_forced_en": false,                # true when scope policy forced ar→en
        "arabic_eligible":   false,
        "template_id":       "<template id>",
        "status":            "rendered" | "fallback_rendered" | "blocked",
        "blocked_reason":    null | "...",
        "warnings":          ["..."],
        "token_sources":     {"trigger": "...", "pain": "...", "impact": "...",
                              "proof": "...", "cta": "..."},
        "trigger_source":    "<trigger source string>" | null,
        "pain_source":       "<pain source string>" | null,
        "impact_source":     "<impact source string>" | null,
        "proof_id":          "PP-001" | null,
        "cta_source":        "<cta source string>" | null,
        "subject_len":       0,
        "body_len":          0,
    }

Public API (the only stable surface):
    record_composition(summary, contact, company, tier, *, base_dir=None) -> str | None
    load_ledger(since=None, include_archive=False, base_dir=None) -> list[dict]
    latest_per_contact(records) -> dict[str, dict]
    rotate_if_needed(base_dir=None, window_days=LIVE_WINDOW_DAYS) -> dict

CLI:
    python learning/composition_ledger.py --self-test
    python learning/composition_ledger.py --rotate
    python learning/composition_ledger.py --tail 20
    python learning/composition_ledger.py --stats

Self-test runs entirely in a tempdir — never touches production data.
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import logging
import os
import sys
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

# ─── Paths & Constants ────────────────────────────────────────────────────────

MODULE_DIR = Path(__file__).resolve().parent
REPO_DIR = MODULE_DIR.parent.parent
DEFAULT_DATA_DIR = REPO_DIR / "data"

LEDGER_FILENAME = "composition_ledger.jsonl"
ARCHIVE_SUBDIR = Path("learning") / "archive"

SCHEMA_VERSION = "1.0"
LIVE_WINDOW_DAYS = 90

# ─── Logger ───────────────────────────────────────────────────────────────────

logger = logging.getLogger("composition_ledger")
logger.setLevel(logging.INFO)
if not logger.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    logger.addHandler(_h)

# ─── Path helpers ─────────────────────────────────────────────────────────────


def _resolve_data_dir(base_dir: Path | str | None) -> Path:
    """All paths derive from a single base. Tests pass an isolated tmp dir."""
    if base_dir is None:
        return DEFAULT_DATA_DIR
    return Path(base_dir)


def _live_ledger_path(base_dir: Path | str | None = None) -> Path:
    return _resolve_data_dir(base_dir) / LEDGER_FILENAME


def _archive_dir(base_dir: Path | str | None = None) -> Path:
    return _resolve_data_dir(base_dir) / ARCHIVE_SUBDIR


def _archive_path_for_month(month_key: str, base_dir: Path | str | None = None) -> Path:
    return _archive_dir(base_dir) / f"{month_key}.jsonl.gz"


# ─── Time helpers ─────────────────────────────────────────────────────────────


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_utc(dt: datetime | None = None) -> str:
    # microseconds precision so two records composed within the same second can
    # still be ordered (needed for latest_per_contact to resolve same-run ties)
    dt = dt or _utc_now()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _parse_iso(ts: str) -> datetime | None:
    """Tolerant ISO-8601 parser. Returns None on garbage."""
    if not ts or not isinstance(ts, str):
        return None
    try:
        # Python's fromisoformat handles "+00:00" but not "Z" pre-3.11
        s = ts.replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


# ─── Token source extraction ──────────────────────────────────────────────────


def _proof_id_from_source(src: str | None) -> str | None:
    """Token sources for proof are formatted as 'proof:<PROOF_ID>'. Anything else
    (None, fallback, placeholder) yields None."""
    if not src or not isinstance(src, str):
        return None
    if src.startswith("proof:"):
        pid = src.split(":", 1)[1].strip()
        return pid or None
    return None


def _safe_int(x: Any) -> int:
    try:
        return int(x)
    except (TypeError, ValueError):
        return 0


def _safe_str(x: Any) -> str:
    if x is None:
        return ""
    return str(x)


def _safe_list(x: Any) -> list:
    if x is None:
        return []
    if isinstance(x, list):
        return list(x)
    return [x]


# ─── Atomic JSONL append ──────────────────────────────────────────────────────


def _ensure_dir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)


def _append_jsonl(path: Path, record: dict) -> None:
    """Append one JSON line. Uses 'a' so the OS handles concurrent writes
    line-atomically on POSIX (line < PIPE_BUF). Creates parent dir on demand."""
    _ensure_dir(path.parent)
    line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
    with open(path, "a", encoding="utf-8") as f:
        f.write(line)


def _atomic_rewrite_jsonl(path: Path, records: Iterable[dict]) -> None:
    """Rewrite the entire JSONL atomically (used by rotation only)."""
    _ensure_dir(path.parent)
    fd, tmp_path = tempfile.mkstemp(prefix=".ledger_", suffix=".jsonl", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            for r in records:
                f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _gz_append_jsonl(path: Path, records: Iterable[dict]) -> int:
    """Append records to a gzipped JSONL archive. gzip 'ab' produces a valid
    multi-member stream that gzip.open(...,'rt') reads transparently. Returns
    number of records appended."""
    _ensure_dir(path.parent)
    n = 0
    with gzip.open(path, "ab") as gz:
        for r in records:
            line = json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n"
            gz.write(line.encode("utf-8"))
            n += 1
    return n


def _read_jsonl_lenient(path: Path) -> list[dict]:
    """Read a plain JSONL file, skipping malformed lines."""
    out: list[dict] = []
    if not path.exists():
        return out
    try:
        with open(path, "r", encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    out.append(json.loads(ln))
                except json.JSONDecodeError:
                    logger.debug(f"skipping malformed ledger line: {ln[:120]!r}")
        return out
    except OSError as e:
        logger.warning(f"could not read ledger {path}: {e}")
        return out


def _read_gz_jsonl_lenient(path: Path) -> list[dict]:
    out: list[dict] = []
    if not path.exists():
        return out
    try:
        with gzip.open(path, "rt", encoding="utf-8") as gz:
            for ln in gz:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    out.append(json.loads(ln))
                except json.JSONDecodeError:
                    logger.debug(f"skipping malformed archive line: {ln[:120]!r}")
        return out
    except (OSError, gzip.BadGzipFile, EOFError) as e:
        logger.warning(f"could not read archive {path}: {e}")
        return out


# ─── Record builder ───────────────────────────────────────────────────────────


def _build_record(summary: dict, contact: dict, company: dict | None, tier: str) -> dict:
    """Translate composer visibility summary + contact + company into a ledger
    record. Pure function — no I/O."""
    company = company or {}
    token_sources = (summary.get("token_sources") or {}) if isinstance(summary, dict) else {}
    proof_src = token_sources.get("proof")
    body = _safe_str(summary.get("body"))
    subject = _safe_str(summary.get("subject"))

    return {
        "schema_version":     SCHEMA_VERSION,
        "composition_id":     uuid.uuid4().hex,
        "timestamp":          _iso_utc(),
        # Join keys
        "apollo_contact_id":  _safe_str(contact.get("apollo_contact_id")),
        "notion_page_id":     _safe_str(contact.get("page_id")),
        # Identity (for human review of reports — never used as a join)
        "contact_name":       _safe_str(contact.get("name")),
        "contact_email":      _safe_str(contact.get("email")),
        "contact_seniority":  _safe_str(contact.get("seniority")),
        "company_name":       _safe_str(company.get("name")),
        "company_notion_id":  _safe_str(company.get("notion_page_id")),
        # Routing
        "industry_bucket":    _safe_str(summary.get("industry")),
        "role":               _safe_str(summary.get("role")),
        "cell":               _safe_str(summary.get("cell") or f"{summary.get('industry')}:{summary.get('role')}"),
        "tier":               _safe_str(tier or company.get("priority_tier") or contact.get("tier")),
        # Language scope
        "language":           _safe_str(summary.get("language")),
        "language_natural":   _safe_str(summary.get("arabic_natural_lang")),
        "language_forced_en": bool(summary.get("arabic_forced_to_en")),
        "arabic_eligible":    bool(summary.get("arabic_eligible")),
        # Composer outcome
        "template_id":        _safe_str(summary.get("template_id")),
        "status":             _safe_str(summary.get("status")),
        "blocked_reason":     summary.get("blocked"),
        "warnings":           _safe_list(summary.get("warnings")),
        # Token attribution
        "token_sources":      {
            "trigger": _safe_str(token_sources.get("trigger")) or None,
            "pain":    _safe_str(token_sources.get("pain")) or None,
            "impact":  _safe_str(token_sources.get("impact")) or None,
            "proof":   _safe_str(proof_src) or None,
            "cta":     _safe_str(token_sources.get("cta")) or None,
        },
        "trigger_source":     _safe_str(token_sources.get("trigger")) or None,
        "pain_source":        _safe_str(token_sources.get("pain")) or None,
        "impact_source":      _safe_str(token_sources.get("impact")) or None,
        "proof_id":           _proof_id_from_source(proof_src),
        "cta_source":         _safe_str(token_sources.get("cta")) or None,
        # Quality metrics (cheap, useful for skim reports)
        "subject_len":        len(subject),
        "body_len":           len(body),
    }


# ─── Public API ───────────────────────────────────────────────────────────────


def record_composition(
    summary: dict,
    contact: dict,
    company: dict | None,
    tier: str,
    *,
    base_dir: Path | str | None = None,
) -> str | None:
    """Record one composition event. Returns the composition_id on success,
    None on failure (failure is logged, never raised — outbound enrollment
    must never break because the ledger had a hiccup)."""
    if summary is None or not isinstance(summary, dict):
        return None
    # apollo_contact_id is the join key; if it's missing we still log the event
    # (so the composer-side render is auditable) but the row will be unjoinable.
    try:
        rec = _build_record(summary, contact or {}, company, tier)
        _append_jsonl(_live_ledger_path(base_dir), rec)
        return rec["composition_id"]
    except Exception as e:
        logger.warning(f"record_composition failed: {e}")
        return None


def load_ledger(
    since: datetime | str | None = None,
    include_archive: bool = False,
    base_dir: Path | str | None = None,
) -> list[dict]:
    """Load ledger records, optionally filtered to records with timestamp >= since.
    Live records are loaded first, then (optionally) archive records appended.
    Records are returned in insertion order within each source — caller should
    sort if a strict global order is needed."""
    if isinstance(since, str):
        since = _parse_iso(since)
    cutoff = since.astimezone(timezone.utc) if since else None

    out: list[dict] = []

    # Live
    live = _read_jsonl_lenient(_live_ledger_path(base_dir))
    if cutoff is None:
        out.extend(live)
    else:
        for r in live:
            ts = _parse_iso(r.get("timestamp", ""))
            if ts and ts >= cutoff:
                out.append(r)

    # Archives (only relevant when caller asks for older history)
    if include_archive:
        arc_dir = _archive_dir(base_dir)
        if arc_dir.exists():
            for fp in sorted(arc_dir.glob("*.jsonl.gz")):
                arc_records = _read_gz_jsonl_lenient(fp)
                if cutoff is None:
                    out.extend(arc_records)
                else:
                    for r in arc_records:
                        ts = _parse_iso(r.get("timestamp", ""))
                        if ts and ts >= cutoff:
                            out.append(r)

    return out


def latest_per_contact(records: list[dict]) -> dict[str, dict]:
    """Pick the most recent ledger record per apollo_contact_id. Used by the
    feedback aggregator to attribute current engagement state to the LAST
    message that was composed for the contact (correct for cold-open
    attribution — replies map to whatever variant we sent most recently)."""
    out: dict[str, dict] = {}
    for r in records:
        cid = r.get("apollo_contact_id")
        if not cid:
            continue
        ts = _parse_iso(r.get("timestamp", ""))
        if ts is None:
            continue
        cur = out.get(cid)
        if cur is None:
            out[cid] = r
            continue
        cur_ts = _parse_iso(cur.get("timestamp", ""))
        # Use >= so that on identical timestamps, insertion order (later-in-list)
        # wins. This matches human intuition when two records are composed in
        # the same microsecond — the one appended later is the newer one.
        if cur_ts is None or ts >= cur_ts:
            out[cid] = r
    return out


def rotate_if_needed(
    base_dir: Path | str | None = None,
    window_days: int = LIVE_WINDOW_DAYS,
    now: datetime | None = None,
) -> dict:
    """Move records older than `window_days` from the live ledger to monthly
    gzipped archives. Returns a stats dict:

        {
            "live_path":        "...",
            "live_total_before": int,
            "live_kept":         int,
            "archived_total":    int,
            "archived_by_month": {"2026-01": 42, "2026-02": 17},
            "rewrote":           bool,   # True iff live ledger was rewritten
        }

    Safe to call repeatedly — no-ops when nothing is old enough."""
    now = (now or _utc_now()).astimezone(timezone.utc)
    cutoff = now - timedelta(days=window_days)

    live_path = _live_ledger_path(base_dir)
    stats: dict = {
        "live_path":         str(live_path),
        "live_total_before": 0,
        "live_kept":         0,
        "archived_total":    0,
        "archived_by_month": {},
        "rewrote":           False,
    }

    if not live_path.exists():
        return stats

    records = _read_jsonl_lenient(live_path)
    stats["live_total_before"] = len(records)

    keep: list[dict] = []
    archive_buckets: dict[str, list[dict]] = {}
    for r in records:
        ts = _parse_iso(r.get("timestamp", ""))
        if ts is None:
            # Unparseable timestamp — keep in live (don't lose it; won't
            # match any aggregator window anyway)
            keep.append(r)
            continue
        if ts >= cutoff:
            keep.append(r)
        else:
            month_key = ts.strftime("%Y-%m")
            archive_buckets.setdefault(month_key, []).append(r)

    if not archive_buckets:
        # Nothing to rotate
        stats["live_kept"] = len(keep)
        return stats

    # Append to monthly gz archives
    for month_key, recs in sorted(archive_buckets.items()):
        n = _gz_append_jsonl(_archive_path_for_month(month_key, base_dir), recs)
        stats["archived_by_month"][month_key] = n
        stats["archived_total"] += n

    # Rewrite live ledger atomically with only the survivors
    _atomic_rewrite_jsonl(live_path, keep)
    stats["live_kept"] = len(keep)
    stats["rewrote"] = True
    return stats


# ─── CLI / Self-test ──────────────────────────────────────────────────────────


def _cli_stats(base_dir: Path | str | None = None) -> dict:
    live = _read_jsonl_lenient(_live_ledger_path(base_dir))
    arc_dir = _archive_dir(base_dir)
    arc_files = sorted(arc_dir.glob("*.jsonl.gz")) if arc_dir.exists() else []
    by_status: dict[str, int] = {}
    by_lang: dict[str, int] = {}
    by_cell: dict[str, int] = {}
    contacts = set()
    for r in live:
        by_status[r.get("status", "?")] = by_status.get(r.get("status", "?"), 0) + 1
        by_lang[r.get("language", "?")] = by_lang.get(r.get("language", "?"), 0) + 1
        by_cell[r.get("cell", "?")] = by_cell.get(r.get("cell", "?"), 0) + 1
        cid = r.get("apollo_contact_id")
        if cid:
            contacts.add(cid)
    return {
        "live_records":      len(live),
        "unique_contacts":   len(contacts),
        "archive_files":     len(arc_files),
        "archive_filenames": [p.name for p in arc_files],
        "by_status":         by_status,
        "by_language":       by_lang,
        "by_cell":           by_cell,
        "live_path":         str(_live_ledger_path(base_dir)),
    }


def _cli_tail(n: int, base_dir: Path | str | None = None) -> list[dict]:
    live = _read_jsonl_lenient(_live_ledger_path(base_dir))
    return live[-n:]


def _self_test() -> int:
    """End-to-end self-test in a tempdir. No production data is touched."""
    failures: list[str] = []

    def expect(cond: bool, msg: str) -> None:
        if not cond:
            failures.append(msg)
            print(f"  FAIL — {msg}")
        else:
            print(f"  ok   — {msg}")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)

        # Fixtures
        contact = {
            "page_id": "ntn_contact_1",
            "name": "Mohammed Al Shamri",
            "email": "m.shamri@alrajhibank.com.sa",
            "apollo_contact_id": "apl_001",
            "score": 92,
            "tier": "HOT",
            "seniority": "C-Suite",
        }
        company = {
            "name": "Al Rajhi Bank",
            "industry": "Banking",
            "country": "Saudi Arabia",
            "priority_tier": "P1",
            "notion_page_id": "ntn_company_1",
            "employees": 12000,
        }
        summary_ar = {
            "status": "rendered",
            "template_id": "tpl_cold_open_v1",
            "language": "ar",
            "subject": "تسريع دورة المدفوعات بين الموردين",
            "body": "محمد، لاحظنا...",
            "warnings": [],
            "blocked": None,
            "token_sources": {
                "trigger": "pain_hypothesis_why_now",
                "pain":    "pain_hypothesis_persona",
                "impact":  "impact_anchor_role:cfo",
                "proof":   "proof:PP-001",
                "cta":     "cta_rule:tier=P1:channel=email:intent=cold_open",
            },
            "role": "cfo",
            "industry": "banking",
            "cell": "banking:cfo",
            "arabic_eligible": True,
            "arabic_natural_lang": "ar",
            "arabic_forced_to_en": False,
        }

        print("\n[1/9] basic record_composition")
        cid = record_composition(summary_ar, contact, company, "P1", base_dir=tmp_path)
        expect(cid is not None and len(cid) == 32, "composition_id returned (uuid4 hex)")
        expect(_live_ledger_path(tmp_path).exists(), "live ledger file created")

        print("\n[2/9] record shape")
        loaded = load_ledger(base_dir=tmp_path)
        expect(len(loaded) == 1, "exactly 1 record loaded")
        rec = loaded[0]
        expect(rec.get("schema_version") == SCHEMA_VERSION, "schema_version stamped")
        expect(rec.get("apollo_contact_id") == "apl_001", "apollo join key preserved")
        expect(rec.get("proof_id") == "PP-001", "proof_id parsed from 'proof:PP-001'")
        expect(rec.get("language") == "ar", "language stamped")
        expect(rec.get("cell") == "banking:cfo", "cell stamped")
        expect(rec.get("status") == "rendered", "status stamped")
        expect(rec.get("body_len") == len(summary_ar["body"]), "body_len computed")
        expect(rec["token_sources"]["proof"] == "proof:PP-001", "raw token source preserved")

        print("\n[3/9] graceful handling of missing apollo_contact_id")
        contact_no_apl = {**contact, "apollo_contact_id": ""}
        cid2 = record_composition(summary_ar, contact_no_apl, company, "P1", base_dir=tmp_path)
        expect(cid2 is not None, "still records when apollo_contact_id missing (auditable)")
        loaded2 = load_ledger(base_dir=tmp_path)
        expect(len(loaded2) == 2, "second record persisted")

        print("\n[4/9] graceful handling of broken summary")
        cid_bad = record_composition(None, contact, company, "P1", base_dir=tmp_path)  # type: ignore[arg-type]
        expect(cid_bad is None, "returns None on broken summary")
        loaded3 = load_ledger(base_dir=tmp_path)
        expect(len(loaded3) == 2, "no record appended on broken summary")

        print("\n[5/9] proof_id None when no proof matched")
        summary_no_proof = {**summary_ar, "token_sources": {**summary_ar["token_sources"], "proof": None}}
        record_composition(summary_no_proof, {**contact, "apollo_contact_id": "apl_002"}, company, "P1", base_dir=tmp_path)
        loaded4 = load_ledger(base_dir=tmp_path)
        last = loaded4[-1]
        expect(last["proof_id"] is None, "proof_id is None when source missing")
        expect(last["token_sources"]["proof"] is None, "raw proof source is None")

        print("\n[6/9] latest_per_contact picks newest")
        # Append a 2nd render for apl_001 with a different template
        summary_v2 = {**summary_ar, "template_id": "tpl_cold_open_v2"}
        record_composition(summary_v2, contact, company, "P1", base_dir=tmp_path)
        all_recs = load_ledger(base_dir=tmp_path)
        latest = latest_per_contact(all_recs)
        expect("apl_001" in latest, "latest contains apl_001")
        expect(latest["apl_001"]["template_id"] == "tpl_cold_open_v2", "latest is the newer record for apl_001")
        expect("apl_002" in latest, "latest contains apl_002")
        # apl_002 only has 1 render
        expect(latest["apl_002"]["template_id"] == "tpl_cold_open_v1", "apl_002 keeps its only render")

        print("\n[7/9] rotation: nothing old → no-op")
        stats_a = rotate_if_needed(base_dir=tmp_path)
        expect(stats_a["rewrote"] is False, "no rewrite when nothing is older than window")
        expect(stats_a["archived_total"] == 0, "no records archived")

        print("\n[8/9] rotation: forge old timestamps → archive + rewrite")
        live_path = _live_ledger_path(tmp_path)
        recs_now = _read_jsonl_lenient(live_path)
        # Mark first 2 records as 200 days old (well past the 90-day window)
        old_ts = _iso_utc(_utc_now() - timedelta(days=200))
        recs_now[0]["timestamp"] = old_ts
        recs_now[1]["timestamp"] = old_ts
        _atomic_rewrite_jsonl(live_path, recs_now)
        stats_b = rotate_if_needed(base_dir=tmp_path)
        expect(stats_b["rewrote"] is True, "rewrote live ledger after rotation")
        expect(stats_b["archived_total"] == 2, "exactly 2 records archived")
        live_after = _read_jsonl_lenient(live_path)
        expect(len(live_after) == len(recs_now) - 2, "live ledger shrunk by archived count")
        # Archive file exists for the right month
        month_key = _parse_iso(old_ts).strftime("%Y-%m")  # type: ignore[union-attr]
        arc = _archive_path_for_month(month_key, tmp_path)
        expect(arc.exists(), f"archive file created at {arc.name}")
        arc_recs = _read_gz_jsonl_lenient(arc)
        expect(len(arc_recs) == 2, "archive contains the 2 archived records")

        print("\n[9/9] include_archive merges history")
        merged = load_ledger(include_archive=True, base_dir=tmp_path)
        expect(len(merged) == len(recs_now), "include_archive returns full history (live + archive)")
        # Sanity: all unique composition_ids
        ids = {r.get("composition_id") for r in merged}
        expect(len(ids) == len(merged), "no duplicate composition_ids across live + archive")
        # since= filter prunes correctly
        recent = load_ledger(since=_utc_now() - timedelta(days=30), include_archive=True, base_dir=tmp_path)
        expect(all(_parse_iso(r["timestamp"]) >= _utc_now() - timedelta(days=30) for r in recent),
               "since= filter excludes old records")

        # Multi-member gzip integrity: append a second batch and reread
        forced_more = [{"schema_version": SCHEMA_VERSION,
                        "composition_id": uuid.uuid4().hex,
                        "timestamp": old_ts,
                        "apollo_contact_id": f"apl_old_{i}",
                        "status": "rendered"} for i in range(3)]
        _atomic_rewrite_jsonl(live_path, live_after + forced_more)
        rotate_if_needed(base_dir=tmp_path)
        arc_recs2 = _read_gz_jsonl_lenient(_archive_path_for_month(month_key, tmp_path))
        expect(len(arc_recs2) == 5, "gz archive correctly appends multi-member (now 5 records)")

    print()
    if failures:
        print(f"SELF-TEST FAILED: {len(failures)} failure(s)")
        for f in failures:
            print(f"  - {f}")
        return 1
    print(f"SELF-TEST PASSED: all checks green")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="AI Sales OS — Composition Ledger v1.0")
    parser.add_argument("--self-test", action="store_true", help="Run end-to-end self-test in tempdir")
    parser.add_argument("--rotate", action="store_true", help="Run retention rotation (archive >90d records)")
    parser.add_argument("--stats", action="store_true", help="Print live ledger summary stats")
    parser.add_argument("--tail", type=int, metavar="N", help="Print last N records as JSON")
    parser.add_argument("--window-days", type=int, default=LIVE_WINDOW_DAYS,
                        help=f"Retention window in days (default {LIVE_WINDOW_DAYS})")
    args = parser.parse_args()

    if args.self_test:
        return _self_test()
    if args.rotate:
        s = rotate_if_needed(window_days=args.window_days)
        print(json.dumps(s, indent=2, ensure_ascii=False))
        return 0
    if args.stats:
        print(json.dumps(_cli_stats(), indent=2, ensure_ascii=False))
        return 0
    if args.tail:
        for r in _cli_tail(args.tail):
            print(json.dumps(r, ensure_ascii=False))
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
