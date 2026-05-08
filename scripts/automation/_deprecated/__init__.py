"""
⚠️ HISTORICAL EXTRACTION ARTIFACTS — NOT RUNTIME DEPENDENCIES

These modules are retained for audit reference only. They were created during
an earlier refactoring attempt that was superseded by the structured extraction
described in docs/architecture/auto_tasks_stabilization.md.

All functions in these modules exist in auto_tasks.py or its current helper modules.

Do NOT import from this directory. Use the canonical modules instead:
  - task_types.py (rule constants)
  - task_rules.py (rule functions)
  - task_fetcher.py (fetch functions)
  - etc.
"""
