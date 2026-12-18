"""
part.py
-------
Reads parts.csv, parses the JSON string in the 'Dimensions' column,
and extracts unique level-one keys (splitting them by commas).

For each unique key/word extracted from a row:
  - It creates a separate row in the output file 'part-1.csv' with the same JSON.
  - It adds a 'Part Keyword' column for the extracted key.
  - It adds a 'Type' column with:
    - "Item" if the keyword belongs to a key where no comma exists.
    - "Group" if the keyword belongs to a key where a comma exists in the key.
"""

import csv
import json
import sys
import re
from pathlib import Path

# Reconfigure stdout to support Unicode/emojis in Windows console
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

INPUT_CSV_PATH = Path(__file__).parent.resolve() / "part.csv"
OUTPUT_CSV_PATH = Path(__file__).parent.resolve() / "part-1.csv"


def clean_single_key(key: str) -> str:
    """Removes digits and hyphens from the beginning of a key segment."""
    return re.sub(r'^\d+-\s*', '', key.strip())


def process_keyword(keyword: str, ktype: str, row_items: set) -> tuple[str, str]:
    """
    Cleans a keyword and checks for missing items within the same row.
    Returns a tuple of (cleaned_keyword, missing_keyword)
    """
    if not keyword:
        return "", ""
        
    if ktype == "Group":
        # 1. Split by comma
        parts = [p.strip() for p in keyword.split(",") if p.strip()]
        
        # 2. Split by '&' or 'and'
        split_parts = []
        for part in parts:
            sub_parts = re.split(r'\s+&\s+|\s+and\s+', part, flags=re.IGNORECASE)
            split_parts.extend([sp.strip() for sp in sub_parts if sp.strip()])
            
        # 3. Clean each sub-part and check
        seen_clean = set()
        cleaned_parts = []
        missing_keywords = []
        
        for sp in split_parts:
            cleaned = clean_single_key(sp)
            if not cleaned:
                continue
            cleaned_lower = cleaned.lower()
            
            # Deduplicate case-insensitively
            if cleaned_lower not in seen_clean:
                seen_clean.add(cleaned_lower)
                cleaned_parts.append(cleaned)
                
                # Check against current row's item list
                if cleaned_lower not in row_items:
                    missing_keywords.append(cleaned)
                    
        return ", ".join(cleaned_parts), ", ".join(missing_keywords)
        
    else:
        # For Type = "Item", just clean the single keyword
        cleaned = clean_single_key(keyword)
        return cleaned, ""


def extract_keywords_with_types(dimensions_json: str) -> list[tuple[str, str]]:
    """
    Parses dimensions_json, extracts level-one keys and determines their types.
    Returns a list of tuples: (keyword, type)
    """
    if not dimensions_json or not dimensions_json.strip():
        return []
        
    try:
        data = json.loads(dimensions_json)
        if not isinstance(data, dict):
            return []
            
        keywords = []
        for key in data.keys():
            key_clean = key.strip()
            if not key_clean:
                continue
            t = "Group" if "," in key_clean else "Item"
            keywords.append((key_clean, t))
                    
        return keywords
        
    except Exception:
        return []


def main() -> None:
    if not INPUT_CSV_PATH.exists():
        print(f"❌ Error: {INPUT_CSV_PATH.name} not found in the current directory.")
        return

    print(f"📖 Reading {INPUT_CSV_PATH.name}...")
    
    rows = []
    
    # 1. Read the input CSV
    with open(INPUT_CSV_PATH, "r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        input_fieldnames = list(reader.fieldnames or [])
        
        # Prepare output fieldnames: add new columns right after 'Dimensions'
        # Rename original 'Index' to 'Item Number'
        if "Index" in input_fieldnames:
            idx_pos = input_fieldnames.index("Index")
            input_fieldnames[idx_pos] = "Item Number"

        output_fieldnames = ["Index"]
        for fn in input_fieldnames:
            if fn == "Item Number":
                continue
            output_fieldnames.append(fn)
            if fn == "Dimensions":
                output_fieldnames.extend(["Type", "Item Number", "Keyword Group", "Item Keyword", "Item Keyword Clean", "Keyword Missing in Item Type"])
                
        # If 'Dimensions' wasn't in fieldnames, append them at the end
        if "Type" not in output_fieldnames:
            output_fieldnames.extend(["Type", "Item Number", "Keyword Group", "Item Keyword", "Item Keyword Clean", "Keyword Missing in Item Type"])
            
        for row in reader:
            if "Index" in row:
                row["Item Number"] = row.pop("Index")
            rows.append(row)

    print(f"🔍 Processing and duplicating {len(rows):,} rows into {OUTPUT_CSV_PATH.name}...")

    # 2. Duplicate rows and run validation check per row
    output_rows = []
    auto_idx = 0
    
    for row in rows:
        dimensions_val = row.get("Dimensions", "")
        keywords = extract_keywords_with_types(dimensions_val)
        
        if not keywords:
            auto_idx += 1
            new_row = row.copy()
            new_row["Index"] = auto_idx
            new_row["Keyword Group"] = ""
            new_row["Item Keyword"] = ""
            new_row["Item Keyword Clean"] = ""
            new_row["Keyword Missing in Item Type"] = ""
            new_row["Type"] = ""
            output_rows.append(new_row)
        else:
            # Build local items set for this row's JSON
            row_items = set()
            for keyword, ktype in keywords:
                if ktype == "Item":
                    cleaned = clean_single_key(keyword).lower()
                    if cleaned:
                        row_items.add(cleaned)
            
            for k_idx, (keyword, ktype) in enumerate(keywords, 1):
                auto_idx += 1
                new_row = row.copy()
                cleaned_val, missing_val = process_keyword(keyword, ktype, row_items)
                
                new_row["Index"] = auto_idx
                new_row["Keyword Group"] = k_idx
                new_row["Item Keyword"] = keyword
                new_row["Item Keyword Clean"] = cleaned_val
                new_row["Keyword Missing in Item Type"] = missing_val
                new_row["Type"] = ktype
                output_rows.append(new_row)

    print(f"💾 Saving {len(output_rows):,} rows to {OUTPUT_CSV_PATH.name}...")

    # 3. Write to part-1.csv
    try:
        with open(OUTPUT_CSV_PATH, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=output_fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(output_rows)
        print(f"🎉 Successfully created {OUTPUT_CSV_PATH.name}!")
        
    except Exception as e:
        print(f"❌ Error saving CSV file: {e}")

    # 4. Generate item-1.csv
    generate_item_csv(output_rows)


def generate_item_csv(output_rows: list[dict]) -> None:
    """
    Generates item-1.csv by splitting the cleaned keywords in each row into
    separate rows.
    """
    item_rows = []
    item_auto_idx = 0
    
    for row in output_rows:
        item_keyword_clean = row.get("Item Keyword Clean", "")
        if not item_keyword_clean:
            continue
            
        # Parse missing keywords into a set of lowercased strings
        missing_val = row.get("Keyword Missing in Item Type", "")
        missing_set = {mk.strip().lower() for mk in missing_val.split(",") if mk.strip()}
        
        # Split by comma to get individual keywords
        keywords = [k.strip() for k in item_keyword_clean.split(",") if k.strip()]
        
        for kw in keywords:
            # Check if this specific keyword is missing
            is_missing = "Yes" if kw.lower() in missing_set else ""
            
            item_auto_idx += 1
            item_rows.append({
                "Index": item_auto_idx,
                "Item Keyword": row.get("Item Keyword", ""),
                "Item Keyword Clean": item_keyword_clean,
                "Type": row.get("Type", ""),
                "Item Number": row.get("Item Number", ""),
                "Keyword Group": row.get("Keyword Group", ""),
                "Keyword": kw,
                "Keyword Missing in Item Type": is_missing
            })
            
    output_path = Path(__file__).parent.resolve() / "item-1.csv"
    print(f"💾 Saving {len(item_rows):,} rows to {output_path.name}...")
    
    try:
        with open(output_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f, 
                fieldnames=["Index", "Item Keyword", "Item Keyword Clean", "Type", "Item Number", "Keyword Group", "Keyword", "Keyword Missing in Item Type"]
            )
            writer.writeheader()
            writer.writerows(item_rows)
        print(f"🎉 Successfully created {output_path.name}!")
    except Exception as e:
        print(f"❌ Error saving item-1.csv: {e}")


if __name__ == "__main__":
    main()
