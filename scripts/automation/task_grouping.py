#!/usr/bin/env python3
"""Contact grouping module for the Action Engine."""

import sys as _sys, os as _os; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import sys
import logging
from typing import Dict, List
from collections import defaultdict

sys.path.insert(0, os.path.dirname(__file__))

logger = logging.getLogger(__name__)


def group_contacts_by_company(contacts_info: List[Dict]) -> Dict[str, List[Dict]]:
    """Group contacts by their Company page ID.

    v2.0: This is the core of company-centric task creation.
    Returns: { company_page_id: [contact_info_1, contact_info_2, ...] }
    Contacts without a company are grouped under "NO_COMPANY".
    Each group is sorted by score descending (highest first).
    """
    groups: Dict[str, List[Dict]] = defaultdict(list)

    for info in contacts_info:
        company_id = info["company_ids"][0] if info["company_ids"] else "NO_COMPANY"
        groups[company_id].append(info)

    # Sort each group by score descending
    for company_id in groups:
        groups[company_id].sort(key=lambda x: x["score"], reverse=True)

    return dict(groups)
