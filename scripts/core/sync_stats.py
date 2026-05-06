"""
SyncStats — Track detailed sync statistics for daily_sync.py.

Extracted from daily_sync.py during surgical refactor (2026-05-06).
No business logic changes. Preserves exact stats output format.
"""

import json
import os
from typing import Any, Dict, Optional


class SyncStats:
    """Track detailed sync statistics for enhanced logging."""

    def __init__(self):
        self.apollo_fetched_contacts = 0
        self.apollo_fetched_accounts = 0
        self.notion_created_contacts = 0
        self.notion_updated_contacts = 0
        self.notion_created_companies = 0
        self.notion_updated_companies = 0
        self.skipped_unchanged = 0
        self.duplicates_prevented = 0
        self.failed_contacts = 0
        self.failed_companies = 0
        self.enrichment_attempted = 0
        self.enrichment_success = 0
        self.enrichment_skipped = 0
        self.enrichment_failed = 0
        # P0-2 additions (2026-04-20)
        self.enrichment_notfound = 0         # Apollo 404 — cached 7 days, no retry
        self.enrichment_invalid_domain = 0   # skipped pre-call due to bad domain
        self.earliest_updated_at: Optional[str] = None
        self.latest_updated_at: Optional[str] = None
        # Run metadata — set by main() before save() is called
        self.mode: Optional[str] = None
        self.started_at: Optional[str] = None
        self.completed_at: Optional[str] = None
        self.duration_seconds: Optional[float] = None

    def track_updated_at(self, updated_at: Optional[str]):
        """Track earliest and latest updated_at timestamps."""
        if not updated_at:
            return
        if self.earliest_updated_at is None or updated_at < self.earliest_updated_at:
            self.earliest_updated_at = updated_at
        if self.latest_updated_at is None or updated_at > self.latest_updated_at:
            self.latest_updated_at = updated_at

    def summary(self) -> str:
        lines = [
            "─── SYNC SUMMARY ───────────────────────────────",
            f"  Apollo fetched:     {self.apollo_fetched_contacts} contacts, "
            f"{self.apollo_fetched_accounts} accounts",
            f"  Notion created:     {self.notion_created_contacts} contacts, "
            f"{self.notion_created_companies} companies",
            f"  Notion updated:     {self.notion_updated_contacts} contacts, "
            f"{self.notion_updated_companies} companies",
            f"  Duplicates prevented: {self.duplicates_prevented}",
            f"  Failed:             {self.failed_contacts} contacts, "
            f"{self.failed_companies} companies",
            f"  Enrichment:         "
            f"{self.enrichment_success}/{self.enrichment_attempted} enriched, "
            f"{self.enrichment_skipped} skipped, "
            f"{self.enrichment_notfound} not_found, "
            f"{self.enrichment_invalid_domain} invalid_domain, "
            f"{self.enrichment_failed} failed",
            f"  Earliest updated_at: {self.earliest_updated_at or 'N/A'}",
            f"  Latest updated_at:   {self.latest_updated_at or 'N/A'}",
            "────────────────────────────────────────────────",
        ]
        return "\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        """Serializable dict for last_sync_stats.json export."""
        return {
            "mode":                    self.mode,
            "started_at":              self.started_at,
            "completed_at":            self.completed_at,
            "duration_seconds":        self.duration_seconds,
            "apollo_fetched_contacts": self.apollo_fetched_contacts,
            "apollo_fetched_accounts": self.apollo_fetched_accounts,
            "notion_created_contacts": self.notion_created_contacts,
            "notion_updated_contacts": self.notion_updated_contacts,
            "notion_created_companies": self.notion_created_companies,
            "notion_updated_companies": self.notion_updated_companies,
            "duplicates_prevented":    self.duplicates_prevented,
            "failed_contacts":         self.failed_contacts,
            "failed_companies":        self.failed_companies,
            "enrichment_attempted":    self.enrichment_attempted,
            "enrichment_success":      self.enrichment_success,
            "enrichment_skipped":      self.enrichment_skipped,
            "enrichment_failed":       self.enrichment_failed,
            "enrichment_notfound":     self.enrichment_notfound,
            "enrichment_invalid_domain": self.enrichment_invalid_domain,
            "skipped_unchanged":       self.skipped_unchanged,
            "earliest_updated_at":     self.earliest_updated_at,
            "latest_updated_at":       self.latest_updated_at,
        }

    def save(self) -> str:
        """Persist stats to scripts/core/last_sync_stats.json.

        Called from main() after every run. The file is consumed by
        monitoring/health_check.py and uploaded by the GitHub Actions
        workflow for Job 2 visibility. Writing lives next to this script
        so the path is stable regardless of CWD.
        """
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "last_sync_stats.json")
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.to_dict(), f, indent=2, default=str)
        os.replace(tmp, path)
        logger.info(f"Stats → {path}")
        return path


import logging

# Logger will be configured by daily_sync.py's logging setup
# We just need a basic logger here
logger = logging.getLogger("sync_stats")

# If running standalone, ensure basicConfig
if not logger.handlers:
    logging.basicConfig(level=logging.INFO)
