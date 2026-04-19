#!/usr/bin/env python3
"""
Apollo Net-New Prospecting Engine — Segment Router

Given a scored Apollo person record (from apollo_signal_scorer.score_person),
classify it into exactly one segment defined by:

    Segment = (Industry, Role)

Examples:
    KSA_Construction_CEO
    KSA_Construction_Finance
    KSA_Healthcare_Finance
    KSA_Industrial_Operations
    KSA_Logistics_Procurement

Also computes per-run quota allocation across segments based on:
    daily_target  ×  industry_share  ×  role_share

This module is pure — no Apollo calls, no Notion writes. It returns plans
that the engine then enforces.

Public API:
    route(scored_person)   -> segment dict or None
    plan_run_quotas(...)   -> { segment_key: target_count }
    enforce_quota(...)     -> filter accepted contacts down to quota
    summary_by_segment(scored_list) -> { segment_key: count_dict }
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Optional

from apollo_prospecting_config import (
    ACCEPTANCE_ACCEPT,
    DAILY_NEW_PROSPECTS_TARGET,
    DAILY_NEW_PROSPECTS_TARGET_SAFE,
    INDUSTRY_DAILY_SHARE,
    LIST_NAME_PREFIX,
    MODE_SAFE_EXECUTE,
    ROLE_DAILY_SHARE,
    SEQUENCE_NAME_PREFIX,
    TARGET_INDUSTRIES,
    TARGET_ROLES,
    list_name,
    segment_daily_quota,
    segment_key,
    sequence_name,
)


# ─── Routing ─────────────────────────────────────────────────────────────────


def route(scored: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """Return segment dict for a scored person, or None if unroutable.

    Unroutable cases:
        - decision != "accept"
        - industry or role classification missing
    """
    if scored.get("decision") != ACCEPTANCE_ACCEPT:
        return None
    industry = scored.get("industry")
    role = scored.get("role")
    if not industry or not role:
        return None
    return {
        "industry": industry,
        "role": role,
        "segment": segment_key(industry, role),
        "list_name": list_name(industry, role),
        "sequence_name": sequence_name(industry, role),
    }


# ─── Quota planning ──────────────────────────────────────────────────────────


def plan_run_quotas(
    daily_target: Optional[int] = None,
    mode: Optional[str] = None,
) -> Dict[str, int]:
    """Compute target new-prospect counts per segment for one run.

    Returns: { segment_key: target_int }

    Quotas are derived from the configured industry × role allocation:
        target = daily_target × industry_share × role_share
    """
    if daily_target is None:
        daily_target = (
            DAILY_NEW_PROSPECTS_TARGET_SAFE
            if mode == MODE_SAFE_EXECUTE
            else DAILY_NEW_PROSPECTS_TARGET
        )

    out: Dict[str, int] = {}
    for industry in TARGET_INDUSTRIES:
        for role in TARGET_ROLES:
            key = segment_key(industry, role)
            out[key] = max(1, int(round(daily_target * INDUSTRY_DAILY_SHARE[industry] * ROLE_DAILY_SHARE[role])))
    return out


# ─── Quota enforcement ──────────────────────────────────────────────────────


def enforce_quota(
    accepted: List[Dict[str, Any]],
    quotas: Dict[str, int],
) -> Dict[str, Any]:
    """Trim the accepted list down to per-segment quotas.

    Inputs:
        accepted: list of scored-person dicts (as returned by score_person())
                  — each must have a 'segment' key set by `route()`.
        quotas:   { segment_key: target_count } from plan_run_quotas()

    Returns:
        {
            "kept":    [scored_person, ...]      # under-quota
            "deferred":[scored_person, ...]      # exceeded quota — defer to next run
            "by_segment": { segment_key: { kept, deferred, target } }
        }

    Within each segment, prioritize by composite score descending so the best
    contacts get the limited daily slots.
    """
    by_seg: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for sp in accepted:
        seg = sp.get("segment")
        if not seg:
            continue
        by_seg[seg].append(sp)

    kept: List[Dict[str, Any]] = []
    deferred: List[Dict[str, Any]] = []
    breakdown: Dict[str, Dict[str, int]] = {}

    for seg, items in by_seg.items():
        target = quotas.get(seg, 0)
        # Score descending; break ties by quality + freshness.
        items.sort(
            key=lambda x: (
                x.get("score", 0),
                x.get("sub_scores", {}).get("quality", 0),
                x.get("sub_scores", {}).get("freshness", 0),
            ),
            reverse=True,
        )
        keep_count = min(target, len(items))
        kept.extend(items[:keep_count])
        deferred.extend(items[keep_count:])
        breakdown[seg] = {
            "target":   target,
            "kept":     keep_count,
            "deferred": max(0, len(items) - keep_count),
            "available": len(items),
        }

    # Surface segments that received no candidates this run (under-supply signal)
    for seg, target in quotas.items():
        if seg not in breakdown:
            breakdown[seg] = {
                "target":   target,
                "kept":     0,
                "deferred": 0,
                "available": 0,
            }

    return {
        "kept":       kept,
        "deferred":   deferred,
        "by_segment": breakdown,
    }


# ─── Aggregation helpers ─────────────────────────────────────────────────────


def summary_by_segment(scored_list: List[Dict[str, Any]]) -> Dict[str, Dict[str, int]]:
    """Aggregate scored results by segment + decision for stats / dashboards.

    Returns: { segment_key: { "accept": N, "review": M, "reject": K, "total": T } }
    Records with no segment (rejected, unclassified) bucket under "_unrouted".
    """
    out: Dict[str, Dict[str, int]] = defaultdict(lambda: {"accept": 0, "review": 0, "reject": 0, "total": 0})
    for sp in scored_list:
        decision = sp.get("decision", "reject")
        seg = sp.get("segment")
        if not seg:
            industry = sp.get("industry") or "Unknown"
            role = sp.get("role") or "Unknown"
            seg = f"_unrouted_{industry}_{role}"
        bucket = out[seg]
        bucket["total"] += 1
        if decision in bucket:
            bucket[decision] += 1
    return dict(out)


def all_target_segments() -> List[Dict[str, str]]:
    """Return the canonical list of every segment we target (15 industries + roles → 20)."""
    out = []
    for industry in TARGET_INDUSTRIES:
        for role in TARGET_ROLES:
            out.append({
                "industry": industry,
                "role": role,
                "segment": segment_key(industry, role),
                "list_name": list_name(industry, role),
                "sequence_name": sequence_name(industry, role),
                "daily_quota": segment_daily_quota(industry, role),
            })
    return out


# ─── CLI self-test ───────────────────────────────────────────────────────────


def _self_test():
    import json
    quotas = plan_run_quotas()
    print("Daily quotas (per segment):")
    print(json.dumps(quotas, indent=2))
    print("\nAll segments:")
    for s in all_target_segments():
        print(f"  {s['segment']:35s}  list={s['list_name']:50s}  seq={s['sequence_name']}  quota={s['daily_quota']}")


if __name__ == "__main__":
    _self_test()
