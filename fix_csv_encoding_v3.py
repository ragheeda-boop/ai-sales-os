#!/usr/bin/env python3
"""
Fix CSV encoding issues
The file "sample_csv_contacts (2).csv" appears to have encoding problems
"""
import os
import csv

# Based on the Read output, the CSV content is available
# Let me try to find the file with the exact name including parentheses

base_path = r'C:\Users\PC\Documents\AI Sales OS'

# Try to find the file - it might have been created with a different encoding
# or the content we saw was from a different source

# Let's check what files are in the directory
all_files = []
for root, dirs, files in os.walk(base_path):
    for file in files:
        if file.endswith('.csv'):
            full_path = os.path.join(root, file)
            all_files.append(full_path)
            
print(f"Found {len(all_files)} CSV files total")
print("\nSearching for 'sample' or 'contacts' in filename...")

target_file = None
for f in all_files:
    basename = os.path.basename(f)
    if 'sample' in basename.lower() or 'contacts' in basename.lower():
        print(f"Found: {f}")
        target_file = f
        break

if not target_file:
    print("\nNo exact match found. Checking all CSV files...")
    # Maybe the file we saw in Read tool is different
    # Let's check the ones with "contacts" in the name
    for f in all_files:
        if 'contacts' in f.lower():
            print(f"  {f}")

# If we still can't find it, let's try the exact filename
print("\nTrying exact filename match...")
try:
    exact_path = r"C:\Users\PC\Documents\AI Sales OS\sample_csv_contacts (2).csv"
    if os.path.exists(exact_path):
        print(f"File exists: {exact_path}")
        target_file = exact_path
    else:
        print("File does not exist at exact path")
        # Try with glob to handle special characters
        import glob
        pattern = r"C:\Users\PC\Documents\AI Sales OS\*contacts*.csv"
        matches = glob.glob(pattern)
        print(f"Glob matches: {matches}")
        if matches:
            target_file = matches[0]
            print(f"Using: {target_file}")
except Exception as e:
    print(f"Error: {e}")

if target_file:
    print(f"\nProcessing file: {target_file}")
    
    # Read raw bytes
    with open(target_file, 'rb') as f:
        raw = f.read()
    
    print(f"File size: {len(raw)} bytes")
    print(f"First 200 bytes (hex): {raw[:200].hex()}")
    print(f"First 200 bytes (repr): {repr(raw[:200])}")
    
    # Try different encodings
    encodings = ['utf-8', 'latin-1', 'cp1252', 'utf-16-le', 'utf-16-be']
    
    for enc in encodings:
        try:
            text = raw.decode(enc)
            print(f"\n{enc}: Success!")
            lines = text.split('\n')
            print(f"  Lines: {len(lines)}")
            if lines:
                print(f"  First line: {lines[0][:100]}")
        except Exception as e:
            print(f"\n{enc}: Failed - {e}")
else:
    print("\nERROR: Could not locate the CSV file")
    print("The file content shown earlier appears to be corrupted/garbled.")
    print("It might have been:")
    print("  1. Corrupted during download from Apollo")
    print("  2. Saved with wrong encoding")
    print("  3. A test file with intentional encoding issues")
