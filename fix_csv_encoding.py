#!/usr/bin/env python3
"""
Fix CSV encoding issues
"""
import csv
import os

# File paths
original_file = r"C:\Users\PC\Documents\AI Sales OS\sample_csv_contacts (2).csv"
output_file = r"C:\Users\PC\Documents\AI Sales OS\sample_csv_contacts_clean.csv"

# Try different encodings
encodings_to_try = ['utf-8', 'latin-1', 'cp1252', 'iso-8859-1', 'utf-16', 'utf-16-le', 'utf-16-be']

print("Trying to read the CSV file with different encodings...\n")

successful_read = None
successful_encoding = None

for encoding in encodings_to_try:
    try:
        with open(original_file, 'r', encoding=encoding) as f:
            content = f.read()
            lines = content.split('\n')
            if len(lines) > 1 and 'First Name' in lines[0]:
                print(f"SUCCESS with {encoding}!")
                print(f"Header: {lines[0]}")
                print(f"Total lines: {len(lines)}")
                successful_read = content
                successful_encoding = encoding
                break
            else:
                print(f"{encoding}: Header not found in first line")
    except Exception as e:
        print(f"{encoding}: {e}")

if not successful_read:
    print("\nTrying with error handling...")
    for encoding in encodings_to_try:
        try:
            with open(original_file, 'r', encoding=encoding, errors='ignore') as f:
                content = f.read()
                lines = content.split('\n')
                print(f"{encoding} (ignore errors): Read {len(lines)} lines")
                if len(lines) > 0:
                    print(f"  First line: {lines[0][:100]}")
        except Exception as e:
            print(f"{encoding}: {e}")

# Let's examine the raw bytes
print("\n" + "="*50)
print("Examining raw file bytes...")
print("="*50)

with open(original_file, 'rb') as f:
    raw_data = f.read(500)  # Read first 500 bytes
    print(f"First 500 bytes: {raw_data}")
    print(f"\nAs hex: {raw_data.hex()}")
    
# Check if it looks like a normal CSV
if raw_data[:3] == b'\xef\xbb\xbf':
    print("\nDetected UTF-8 BOM")
elif raw_data[:2] == b'\xff\xfe':
    print("\nDetected UTF-16 LE BOM")
elif raw_data[:2] == b'\xfe\xff':
    print("\nDetected UTF-16 BE BOM")
else:
    print("\nNo BOM detected")

# Try to read with utf-8 and show what we get
print("\n" + "="*50)
print("Reading with UTF-8 (replace errors)...")
print("="*50)

try:
    with open(original_file, 'r', encoding='utf-8', errors='replace') as f:
        lines = f.readlines()
        print(f"Total lines: {len(lines)}")
        if len(lines) > 0:
            print(f"\nHeader (first line):")
            print(lines[0])
        if len(lines) > 1:
            print(f"\nFirst data row:")
            print(lines[1])
            # Parse the first data row
            parts = lines[1].split(',')
            print(f"\nParsed fields:")
            for i, part in enumerate(parts):
                print(f"  Column {i}: {part}")
except Exception as e:
    print(f"Error: {e}")
