"""Pytest collection hygiene for legacy script-style checks.

These files are ad hoc verification scripts under ``scripts/``. They are not
part of the maintained regression suite in ``scripts/tests/`` and some require
real environment/data assumptions.
"""

collect_ignore = [
    "scripts/test_p1_summary.py",
    "scripts/test_v12_after_exec.py",
    "scripts/test_v12_intent.py",
    "scripts/test_v12_real.py",
]
