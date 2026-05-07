# Git Working Tree Cleanup Plan

## 📊 Summary

- **Total untracked files**: 84
- **After .gitignore update**: Many will be auto-ignored
- **Goal**: Clean working tree without committing unrelated files

---

## 📋 Categorization

### 1. ✅ SHOULD COMMIT LATER (Important source/docs)

**Docs & Architecture**:
- `AGENTS.md` — System entrypoint rules (should be in repo)
- `docs/collateral_governance/` (14 files) — Marketing collateral governance
- `docs/transformation/` (12 files) — System transformation docs
- `docs/ops/AI_Sales_OS_Operating_System_Admin_Layer.md`

**Scripts (potential features)**:
- `scripts/automation/cps_task_creator.py`
- `scripts/automation/open_intent_task_creator.py`
- `scripts/automation/task_dedup.py`
- `scripts/automation/task_payload_builder.py`
- `scripts/automation/task_types.py`
- `scripts/decision/` (new module)
- `scripts/integrations/` (new module)
- `scripts/monitoring/decision_dashboard.py`
- `scripts/webhooks/_webhook_open_smoke.py`

**Pipelines (standalone projects)**:
- `pipelines/muqawil/` (3 files) — Muqawil contractor outreach
- `pipelines/muqawil_suppliers/` (4 files) — Supplier outreach
- `pipelines/sfda_licensed_establishments_pipeline/` — SFDA pipeline

**Scoring/Analysis**:
- `scripts/scoring/open_intent_scorer.py`
- `scripts/scoring/open_intent_scorer_result.json`
- `scripts/p1_report.py`

**Testing**:
- `scripts/tests/automation/` (new tests)

---

### 2. 📁 SHOULD MOVE TO ARCHIVE (Historical reports)

**Audit Reports**:
- `AI_Sales_OS_Contact_Pipeline_Recovery_2026-04-20.md`
- `AI_Sales_OS_Principal_Audit_2026-04-20.md`

**Pitch Decks (finalized)**:
- `MUHIDE_Pitch_Deck_FINAL.pptx`
- `MUHIDE_Pitch_Deck_FINAL_v1.docx`
- `MUHIDE_Pitch_Deck_Strategic_Review.docx`
- `MUHIDE_Pitch_Deck_VISUAL_v2.pptx`
- `MUHIDE_Pitch_Deck_EN_PREMIUM.pdf`
- `MUHIDE_Pitch_Deck_EN_PREMIUM.pptx`
- `MUHIDE_Speaker_Notes.docx`
- `MUHIDE_Verification_List.docx`
- `MUHIDE_Visual_Design_Report.docx`

**Old Cleanup Reports**:
- `contacts_cleanup/` (17 files) — Phase 0 cleanup artifacts

**Dashboards (old)**:
- `dashboards/active/Contractor_Outreach_Engine_Report.html`

**Move to**: `archive/2026-05/` (create archive directory, git ignore archive/)

---

### 3. 🗑️ SHOULD DELETE (Temp/dev/debug files)

**Temp Scripts**:
- `analyze_corrupted_csv.py`
- `clean_csv_fix.py`
- `fix_csv_encoding.py`
- `fix_csv_encoding_v2.py`
- `fix_csv_encoding_v3.py`
- `temp_git_commit.py`
- `scripts/lead_score_dryrun.txt`

**Temp Bat Files**:
- `commit_coo_fix.bat`
- `do_commit.bat`
- `restore_seq.bat`
- `unlock_and_commit.bat`

**Phase 0 Artifacts**:
- `scripts/core/_phase0_artifacts/` (10 files)
- `scripts/core/_phase0_icp_pull_control.json`
- `scripts/core/_phase0_icp_pull_control_v2.json`
- `scripts/core/_phase0_icp_pull_filtered.json`
- `scripts/core/_phase0_icp_pull_filtered_v2.json`
- `scripts/core/_phase0_icp_pull_filtered_v3.json`
- `scripts/core/_phase0_icp_pull_validator.py`

**v12 Migration Artifacts**:
- `scripts/core/_v12_migrations/` (6 files)

**Cache/Checkpoint Files**:
- `scripts/core/enrich_cache.json` (now in .gitignore)
- `scripts/core/enrich_cache.json.phase0_step2_backup`

**Test Scripts**:
- `scripts/test_p1_summary.py`
- `scripts/test_v12_after_exec.py`
- `scripts/test_v12_intent.py`
- `scripts/test_v12_real.py`

**Images**:
- `bottom_view.png` (now in .gitignore)
- `infographic_original.png` (now in .gitignore)

---

### 4. 🚫 SHOULD IGNORE (Added to .gitignore)

**Build/Test Artifacts**:
- `data/input/` (now in .gitignore)
- `data/output/` (now in .gitignore)
- `*.pptx`, `*.docx`, `*.pdf` (now in .gitignore)
- `.pytest_cache/` (now in .gitignore)
- `temp_*.py`, `*_fix.py` (now in .gitignore)
- `enrich_cache.json`, `*.json` cache files (now in .gitignore)

---

## 📝 Action Plan (Do NOT execute yet)

### Step 1: Verify .gitignore works
```bash
cd "C:\Users\PC\Documents\AI Sales OS"
git status --short | Select-String "^\?\?" | Measure-Object -Line
# Should be much less than 84 after .gitignore update
```

### Step 2: Move to archive (keep history)
```bash
mkdir archive\2026-05
move AI_Sales_OS_Contact_Pipeline_Recovery_2026-04-20.md archive\2026-05\
move AI_Sales_OS_Principal_Audit_2026-04-20.md archive\2026-05\
move MUHIDE_*.pptx archive\2026-05\
move MUHIDE_*.docx archive\2026-05\
move MUHIDE_*.pdf archive\2026-05\
move contacts_cleanup archive\2026-05\
move dashboards\active\Contractor_Outreach_Engine_Report.html archive\2026-05\
```

### Step 3: Delete temp files (permanent)
```bash
del analyze_corrupted_csv.py
del clean_csv_fix.py
del fix_csv_encoding*.py
del temp_git_commit.py
del scripts\lead_score_dryrun.txt
del scripts\core\enrich_cache.json
del scripts\core\enrich_cache.json.phase0_step2_backup
del scripts\test_*.py
del scripts\core\_phase0_*
del scripts\core\_v12_*
# ... (add all from "SHOULD DELETE" section)
```

### Step 4: Review "COMMIT LATER" files
- Create separate commits for each category
- Example: `feat(docs): add collateral governance framework`
- Example: `feat(pipelines): add muqawil supplier outreach`
- Example: `feat(automation): add cps task creator`

---

## ⚠️ Files Needing Decision

1. **`AGENTS.md`** — Is this the same as `AGENTS.md` in root? If yes, delete duplicate.
2. **`scripts/decision/`** — New module? Review before committing.
3. **`scripts/integrations/`** — New module? Review before committing.
4. **`scripts/scoring/open_intent_scorer.py`** — Should this replace existing scorer?
5. **`pipelines/sfda_licensed_establishments_pipeline/`** — Standalone project? Keep or delete?

---

## ✅ After Cleanup

**Expected state**:
- Working tree clean (or only intentional files staged)
- `git status` shows ~20 files to commit later (not 84)
- All temp/debug files removed
- Archive created for historical artifacts
- `.gitignore` properly ignores build/test artifacts

**Next steps**:
1. Run meeting_tracker.py regression tests
2. Run opportunity_manager.py regression tests
3. Refactor meeting_tracker.py (if needed)
4. Refactor opportunity_manager.py (if needed)
