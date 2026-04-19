"""
AI Sales OS — Apollo Net-New Prospecting Engine

Production-grade module for discovering, scoring, segmenting, assigning,
and activating net-new Apollo prospects for outbound execution.

Public entrypoints:
    apollo_net_new_engine.run(mode=...)      — main orchestrator
    apollo_signal_scorer.score_person(...)   — standalone scoring
    apollo_segment_router.route(...)         — segment classification
    apollo_list_manager.ensure_list(...)     — list management
    apollo_sequence_mapper.map_sequence(...) — sequence lookup + templates

See README.md for architecture, rollout plan, and operational runbook.
"""

__version__ = "1.0.0"
