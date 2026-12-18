"""
collection.py
-------------
Reads PRODUCT-LIST.csv and populates the 'Collection' column based on the beginning
words of the 'Product Name' column.

Algorithm:
  1. Split each 'Product Name' into words.
  2. Build a prefix frequency map (e.g., 'Carmen' -> 3 times, 'Carmen Porcelain' -> 2 times).
  3. For each product:
     - Find the longest prefix of words that appears at least twice in the CSV.
     - If no multi-word prefix appears at least twice, default to the first word of the name.
  4. Write the results back to the 'Collection' column of PRODUCT-LIST.csv.
"""

import csv
import sys
import os
from pathlib import Path

# Reconfigure stdout to support Unicode/emojis in Windows console
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

CSV_PATH = Path(__file__).parent.resolve() / "PRODUCT-LIST.csv"
TEMP_CSV_PATH = Path(__file__).parent.resolve() / "PRODUCT-LIST_temp.csv"

def clean_words(name: str) -> list[str]:
    """Split string into clean, non-empty words."""
    if not name:
        return []
    # Split by whitespace
    return [w for w in name.strip().split() if w]

def main() -> None:
    if not CSV_PATH.exists():
        print(f"❌ Error: {CSV_PATH.name} not found in the current directory.")
        return

    print(f"📖 Reading {CSV_PATH.name}...")
    
    # 1. Read all rows from the CSV
    rows = []
    product_names = []
    
    with open(CSV_PATH, "r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames
        for row in reader:
            rows.append(row)
            product_names.append(row.get("Product Name", "").strip())

    print(f"🔍 Analyzing prefixes for {len(product_names):,} products...")

    # 2. Build prefix frequency map for the first 2 words
    two_word_counts = {}
    
    for name in product_names:
        words = clean_words(name)
        if len(words) >= 2:
            two_word_prefix = " ".join(words[:2]).lower()
            two_word_counts[two_word_prefix] = two_word_counts.get(two_word_prefix, 0) + 1

    print("🏷️ Determining collection names...")

    # 3. Assign collection names
    updated_count = 0
    for row in rows:
        name = row.get("Product Name", "").strip()
        words = clean_words(name)
        
        if not words:
            row["Collection"] = ""
            continue
            
        collection = ""
        
        # Check if the first two words appear at least twice
        if len(words) >= 2:
            prefix_val = " ".join(words[:2])
            prefix_key = prefix_val.lower()
            if two_word_counts.get(prefix_key, 0) >= 2:
                collection = prefix_val
                
        # Otherwise, default to the first word
        if not collection:
            collection = words[0]
            
        # Update row and track change
        old_val = row.get("Collection", "")
        if old_val != collection:
            row["Collection"] = collection
            updated_count += 1

    print(f"💾 Saving updates to {CSV_PATH.name} ({updated_count:,} rows updated)...")

    # 4. Safe write: write to temp file first, then rename
    try:
        with open(TEMP_CSV_PATH, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
            
        # Replace the original file with the updated one
        if CSV_PATH.exists():
            os.remove(CSV_PATH)
        os.rename(TEMP_CSV_PATH, CSV_PATH)
        print("🎉 Successfully updated PRODUCT-LIST.csv!")
        
    except Exception as e:
        print(f"❌ Error saving CSV file: {e}")
        if TEMP_CSV_PATH.exists():
            os.remove(TEMP_CSV_PATH)

if __name__ == "__main__":
    main()
