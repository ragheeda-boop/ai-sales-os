#!/usr/bin/env python3
"""
Fix CSV encoding issues - the company names appear to be garbled/hex-encoded
"""
import os
import csv
import re
import glob

# Find the file with special characters in name
base_path = r'C:\Users\PC\Documents\AI Sales OS'
pattern = os.path.join(base_path, '*.csv')
csv_files = glob.glob(pattern)

print(f"Found {len(csv_files)} CSV files:")
for f in csv_files:
    if 'sample' in os.path.basename(f).lower() or 'contacts' in os.path.basename(f).lower():
        print(f"  -> {f}")

# The file from the Read output appears to be "sample_csv_contacts (2).csv"
# Let's try to find it
target_file = None
for f in csv_files:
    basename = os.path.basename(f)
    if 'sample' in basename.lower() and 'csv' in basename.lower():
        target_file = f
        print(f"\nFound target file: {target_file}")
        break

if not target_file:
    print("\nSearching more broadly...")
    for root, dirs, files in os.walk(base_path):
        for file in files:
            if 'sample' in file.lower() and file.endswith('.csv'):
                target_file = os.path.join(root, file)
                print(f"Found: {target_file}")
                break
        if target_file:
            break

if not target_file:
    print("ERROR: Could not find the sample CSV file!")
    exit(1)

print(f"\nReading file: {target_file}")

# Read the file content
with open(target_file, 'rb') as f:
    raw_bytes = f.read()

print(f"File size: {len(raw_bytes)} bytes")
print(f"First 100 bytes (hex): {raw_bytes[:100].hex()}")
print(f"First 100 bytes (repr): {repr(raw_bytes[:100])}")

# Try to decode with different encodings
encodings = ['utf-8', 'latin-1', 'cp1252', 'iso-8859-1', 'utf-16', 'utf-16-le', 'utf-16-be']

for enc in encodings:
    try:
        text = raw_bytes.decode(enc)
        print(f"\n{enc}: Successfully decoded")
        lines = text.split('\n')[:3]
        for i, line in enumerate(lines):
            print(f"  Line {i}: {line[:100]}")
    except Exception as e:
        print(f"\n{enc}: Failed - {e}")

# The garbled company names look like they might be hex values
# Let's check if the "company name" column contains hex-like strings
print("\n" + "="*50)
print("Analyzing the garbled company names...")
print("="*50)

try:
    text = raw_bytes.decode('utf-8', errors='ignore')
    lines = text.strip().split('\n')
    if len(lines) > 1:
        print(f"Header: {lines[0]}")
        if len(lines) > 1:
            # Parse CSV properly
            reader = csv.reader(lines)
            rows = list(reader)
            print(f"\nTotal rows: {len(rows)}")
            if len(rows) > 1:
                print(f"Header columns: {rows[0]}")
                print(f"\nFirst few data rows:")
                for i in range(1, min(4, len(rows))):
                    print(f"  Row {i}: {rows[i]}")
except Exception as e:
    print(f"Error: {e}")

# Try to identify the encoding issue
# The garbled text like "E5F9 41C)" might be:
# 1. Double-encoded UTF-8
# 2. Text that was converted to hex and then mangled
# 3. File corruption

print("\n" + "="*50)
print("Attempting to fix the encoding...")
print("="*50)

# Let's try reading the file as UTF-8 with error replacement
try:
    with open(target_file, 'r', encoding='utf-8', errors='replace') as f:
        content = f.read()
    
    lines = content.split('\n')
    print(f"Read {len(lines)} lines")
    
    # Write cleaned version
    output_file = os.path.join(base_path, 'sample_csv_contacts_CLEANED.csv')
    with open(output_file, 'w', encoding='utf-8', newline='') as f:
        f.write(content)
    print(f"Written cleaned file to: {output_file}")
    
    # Show sample of cleaned data
    print(f"\nFirst 3 lines of cleaned data:")
    for i, line in enumerate(lines[:3]):
        print(f"  Line {i}: {line[:150]}")
        
except Exception as e:
    print(f"Error during cleaning: {e}")
