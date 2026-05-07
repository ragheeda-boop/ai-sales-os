# Deletion Proposal — Temp/Artifact Files

## ⚠️ DO NOT EXECUTE YET — REVIEW ONLY

This is a proposal. No files have been deleted.

---

## 🗑️ Proposed Deletions

### 1. Temp/Debug Scripts (4 files)

| File | Why Safe | Referenced? | Recoverable? | Recommendation |
|------|----------|-------------|--------------|----------------|
| `fix_csv_encoding.py` | Debug script, not part of pipeline | No | Yes (can recreate) | ✅ DELETE |
| `fix_csv_encoding_v2.py` | Debug script, not part of pipeline | No | Yes (can recreate) | ✅ DELETE |
| `fix_csv_encoding_v3.py` | Debug script, not part of pipeline | No | Yes (can recreate) | ✅ DELETE |
| `restore_seq.bat` | Temp bat file, not part of pipeline | No | Yes (can recreate) | ✅ DELETE |

### 2. Phase0 Artifacts (11 files)

| File | Why Safe | Referenced? | Recoverable? | Recommendation |
|------|----------|-------------|--------------|----------------|
| `scripts/core/_phase0_artifacts/` (10 files) | Phase0 cleanup artifacts, historical only | No | Yes (in archive/2026-05 if needed) | ⚠️ KEEP for now (recovery context) |
| `scripts/core/_phase0_icp_pull_validator.py` | Phase0 validator script | No | Yes (can recreate) | ⚠️ KEEP for now (recovery context) |

### 3. Phase0 Pull Control JSONs (5 files)

| File | Why Safe | Referenced? | Recoverable? | Recommendation |
|------|----------|-------------|--------------|----------------|
| `scripts/core/_phase0_icp_pull_control.json` | Phase0 control file | No | Yes (can recreate) | ⚠️ KEEP for now (recovery context) |
| `scripts/core/_phase0_icp_pull_control_v2.json` | Phase0 control file | No | Yes (can recreate) | ⚠️ KEEP for now (recovery context) |
| `scripts/core/_phase0_icp_pull_filtered.json` | Phase0 filtered output | No | Yes (can recreate) | ⚠️ KEEP for now (recovery context) |
| `scripts/core/_phase0_icp_pull_filtered_v2.json` | Phase0 filtered output | No | Yes (can recreate) | ⚠️ KEEP for now (recovery context) |
| `scripts/core/_phase0_icp_pull_filtered_v3.json` | Phase0 filtered output | No | Yes (can recreate) | ⚠️ KEEP for now (recovery context) |

### 4. v12 Migration Artifacts (7 files)

| File | Why Safe | Referenced? | Recoverable? | Recommendation |
|------|----------|-------------|--------------|----------------|
| `scripts/core/_v12_migrations/` (6 files) | v12 migration artifacts | No | Yes (Phase0 archive) | ⚠️ KEEP for now (recovery context) |
| `scripts/core/enrich_cache.json.phase0_step2_backup` | Phase0 backup cache | No | Yes (cache rebuilt) | ⚠️ KEEP for now (recovery context) |

### 5. Test Scripts (4 files)

| File | Why Safe | Referenced? | Recoverable? | Recommendation |
|------|----------|-------------|--------------|----------------|
| `scripts/test_p1_summary.py` | Temp test script | No | Yes (can recreate) | ✅ DELETE |
| `scripts/test_v12_after_exec.py` | Temp test script | No | Yes (can recreate) | ✅ DELETE |
| `scripts/test_v12_intent.py` | Temp test script | No | Yes (can recreate) | ✅ DELETE |
| `scripts/test_v12_real.py` | Temp test script | No | Yes (can recreate) | ✅ DELETE |
| `scripts/lead_score_dryrun.txt` | Temp dry-run output | No | Yes (rebuilt) | ✅ DELETE |

### 6. Cache/Output Files (2 files)

| File | Why Safe | Referenced? | Recoverable? | Recommendation |
|------|----------|-------------|--------------|----------------|
| `scripts/core/enrich_cache.json` | Cache file (rebuilt on run) | No | Yes (API call) | Already in .gitignore |
| `scripts/scoring/open_intent_scorer_result.json` | Scorer output (rebuilt) | No | Yes (re-run scorer) | ⚠️ KEEP for now |

---

## 📊 Summary

| Category | Count | Action |
|----------|-------|--------|
| Temp/Debug Scripts | 4 | ✅ DELETE (safe) |
| Phase0 Artifacts | 11 | ⚠️ KEEP (recovery context) |
| Phase0 JSONs | 5 | ⚠️ KEEP (recovery context) |
| v12 Migrations | 7 | ⚠️ KEEP (recovery context) |
| Test Scripts | 5 | ✅ DELETE (safe) |
| Cache Files | 2 | Already ignored or KEEP |

**Total to DELETE (if approved)**: 9 files
**Total to KEEP (for now)**: 25 files

---

## 🔍 Recovery Check

All "DELETE" candidates:
- ✅ Not referenced in any script
- ✅ Not part of pipeline
- ✅ Can be recreated if needed
- ✅ No behavioral impact if removed

All "KEEP" candidates:
- ⚠️ May contain recovery context for Phase0
- ⚠️ May be needed if pipeline issues arise
- ⚠️ User requested to keep for now

---

## 📝 Next Steps (When Approved)

```bash
# Delete temp scripts
del fix_csv_encoding.py
del fix_csv_encoding_v2.py
del fix_csv_encoding_v3.py
del restore_seq.bat

# Delete temp test scripts
del scripts\test_p1_summary.py
del scripts\test_v12_after_exec.py
del scripts\test_v12_intent.py
del scripts\test_v12_real.py
del scripts\lead_score_dryrun.txt
```

**DO NOT EXECUTE UNTIL EXPLICITLY APPROVED**

---

## ✅ Current State (After Archiving)

**Archived** (moved to `archive/2026-05/`):
- `AI_Sales_OS_Contact_Pipeline_Recovery_2026-04-20.md`
- `AI_Sales_OS_Principal_Audit_2026-04-20.md`
- `contacts_cleanup/` (17 files)
- `dashboards/active/Contractor_Outreach_Engine_Report.html`

**Remaining Untracked Files**: 31
- 20 "KEEP" files (commit later in separate commits)
- 11 "DELETION" candidates (proposed)
- 3 "DECISION" files (AGENTS.md, CLEANUP_PLAN.md, Contractor_Outreach_Engine_Report.html duplicate)

---

**Status**: Proposal ready for review. No deletions executed yet.
