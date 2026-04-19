"""
AI Sales OS — Learning Module

Revenue Feedback Loop v1.0 — lightweight layer that connects composition events
(what the composer produced per contact) to Apollo engagement outcomes (replies,
positive replies, meetings, bounces) so the system can learn which proofs,
triggers, and pain hypotheses actually convert.

Modules:
    composition_ledger   — append-only JSONL of every composer render event
    feedback_aggregator  — joins ledger + Notion engagement → per-cell/proof/pain stats
    feedback_applier     — apply-gated updater for proof rankings + pain confidence
    feedback_reporter    — top/bottom segments, proofs, triggers report

This layer is strictly additive. It never rewrites composer, prospecting, or the
main daily_sync pipeline. All writes are dry-run by default.
"""
