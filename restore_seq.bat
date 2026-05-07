@echo off
cd /d "C:\Users\PC\Documents\AI Sales OS"
if exist ".git\index.lock" del /f ".git\index.lock"
if exist ".git\HEAD.lock" del /f ".git\HEAD.lock"
git checkout -- scripts/automation/auto_sequence.py
echo RESTORE_DONE
git diff --stat
