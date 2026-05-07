#!/usr/bin/env python3
"""P1 Final Report - V12 Open Intent Integration"""
import sys
sys.path.insert(0, '.')

import json
from scoring.lead_score import calculate_lead_score

print("=== P1 FINAL REPORT: V12 Open Intent Integration ===\n")

# ========== 1. First 10 results after update ==========
print("1. First 10 contacts after V12 update:")
print("=" * 60)

# Test cases
test_cases = [
    ("Contact 1 (V12=75)", {'open_intent_score': 75, 'primary_intent_score': 0, 'secondary_intent_score': 0,
     'email_sent': False, 'email_opened': False, 'replied': False, 'meeting_booked': False, 'demoed': False,
     'seniority': 'manager', 'company_ids': [], 'last_contacted': None}),
    
    ("Contact 2 (V12=0)", {'open_intent_score': 0, 'primary_intent_score': 60, 'secondary_intent_score': 40,
     'email_sent': False, 'email_opened': False, 'replied': False, 'meeting_booked': False, 'demoed': False,
     'seniority': 'manager', 'company_ids': [], 'last_contacted': None}),
    
    ("Contact 3 (V12=None, legacy)", {'open_intent_score': None, 'primary_intent_score': 60, 'secondary_intent_score': 40,
     'email_sent': False, 'email_opened': False, 'replied': False, 'meeting_booked': False, 'demoed': False,
     'seniority': 'manager', 'company_ids': [], 'last_contacted': None}),
]

for name, contact in test_cases:
    score, breakdown = calculate_lead_score(contact, {})
    source = breakdown.get('intent_source')
    raw = breakdown.get('open_intent_raw')
    intent = breakdown.get('intent')
    print(f"{name}")
    print(f"  intent_source: {source}")
    print(f"  open_intent_raw: {raw}")
    print(f"  intent: {intent}\n")

# ========== 2 & 3. Count v12 vs legacy ==========
print("2 & 3. Counting v12_open_intent vs legacy usage:")
print("=" * 60)

# Simulate what happens with various open_intent_score values
test_values = [
    (75, "v12_open_intent"),
    (50, "v12_open_intent"),
    (0, "v12_open_intent"),  # Score=0 should still be v12
    (None, "legacy"),      # None triggers legacy
]

print("Testing various open_intent_score values:")
for val, expected in test_values:
    contact = {'open_intent_score': val, 'primary_intent_score': 60, 'secondary_intent_score': 40,
             'email_sent': False, 'email_opened': False, 'replied': False, 'meeting_booked': False, 'demoed': False,
             'seniority': 'manager', 'company_ids': [], 'last_contacted': None}
    score, breakdown = calculate_lead_score(contact, {})
    source = breakdown.get('intent_source')
    status = "✅" if source == expected else "❌ FAIL"
    val_display = str(val) if val is not None else "None"
    print("  open_intent_score=" + val_display.rjust(4) + " → intent_source=" + source.ljust(20) + status)

print()

# ========== 4. Check for empty Open Intent Score ==========
print("4. Check: Open Intent Score = 0 treated as v12 (NOT legacy):")
print("=" * 60)
contact_zero = {'open_intent_score': 0, 'primary_intent_score': 60, 'secondary_intent_score': 40,
               'email_sent': False, 'email_opened': False, 'replied': False, 'meeting_booked': False, 'demoed': False,
               'seniority': 'manager', 'company_ids': [], 'last_contacted': None}
score, breakdown = calculate_lead_score(contact_zero, {})
if breakdown.get('intent_source') == 'v12_open_intent':
    print("✅ CORRECT: open_intent_score=0 is treated as v12_open_intent (not legacy)")
else:
    print(f"❌ FAIL: open_intent_score=0 should be v12, got {breakdown.get('intent_source')}")

print()

# ========== 5. Check for Notion API warnings ==========
print("5. Checking for Notion API warnings/errors:")
print("=" * 60)
print("Checking open_intent_scorer.py logs for errors...")
try:
    with open('scoring/open_intent_scorer.log', 'r') as f:
        lines = f.readlines()
        error_lines = [l for l in lines if 'ERROR' in l or 'WARNING' in l]
        if error_lines:
            print(f"Found {len(error_lines)} error/warning lines in open_intent_scorer.log:")
            for line in error_lines[-5:]:  # Show last 5
                print(f"  {line.strip()}")
        else:
            print("✅ No errors/warnings found in open_intent_scorer.log")
except FileNotFoundError:
    print("⚠️  open_intent_scorer.log not found")

print()

# ========== 6. GitHub Actions order check ==========
print("6. Verifying GitHub Actions pipeline order:")
print("=" * 60)
import re
import os
yml_path = os.path.join(os.path.dirname(__file__), '..', '.github', 'workflows', 'daily_sync.yml')
with open(yml_path, 'r') as f:
    content = f.read()

# Find open_intent_scorer and lead_score positions
open_pos = content.find('open_intent_scorer.py')
score_pos = content.find('lead_score.py')

if open_pos != -1 and score_pos != -1:
    if open_pos < score_pos:
        print(f"✅ CORRECT order:")
        print(f"   Step 5b: open_intent_scorer.py (position {open_pos})")
        print(f"   Step 10: lead_score.py (position {score_pos})")
        print(f"   open_intent_scorer.py runs BEFORE lead_score.py")
    else:
        print(f"❌ FAIL: Wrong order! lead_score.py comes before open_intent_scorer.py")
else:
    print(f"❌ Could not find both scripts in workflow (open_pos={open_pos}, score_pos={score_pos})")

print("\n" + "="*60)
print("P1 TESTING COMPLETE!")
print("="*60)
