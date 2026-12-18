import csv
import os
import sys
import re

def normalize_string(s):
    if not s:
        return ""
    return " ".join(str(s).split()).lower()

def clean_collection(c):
    c = normalize_string(c)
    # Remove common suffixes that might be present in one file but not the other
    suffixes = [
        " modular sectional",
        " sectional",
        " living room set",
        " set",
        " modular",
        " collection",
        " group"
    ]
    for suffix in suffixes:
        if c.endswith(suffix):
            c = c[:-len(suffix)].strip()
    return c

def get_sku_patterns(s):
    if not s:
        return set()
    patterns = set()
    s_lower = s.lower().strip()
    
    # Pattern 1: replace /0 with / and remove non-alphanumeric (removes hyphens, slashes, etc.)
    s_v1 = s_lower.replace("/0", "/")
    patterns.add(re.sub(r'[^a-z0-9]', '', s_v1))
    
    # Pattern 2: strip suffixes first, then replace /0 with / and remove non-alphanumeric
    s_v2 = s_lower
    for suffix in ["-c", "-host", "-room"]:
        if s_v2.endswith(suffix):
            s_v2 = s_v2[:-len(suffix)]
            break
    s_v2 = s_v2.replace("/0", "/")
    patterns.add(re.sub(r'[^a-z0-9]', '', s_v2))
    
    # Pattern 3: if it ends with 'c' but not '-c', try stripping it
    if s_lower.endswith('c') and not s_lower.endswith('-c'):
        s_v3 = s_lower[:-1].replace("/0", "/")
        patterns.add(re.sub(r'[^a-z0-9]', '', s_v3))
        
    return patterns

def clean_name(name, collection_name=None):
    if not name:
        return ""
    name_lower = name.lower().strip()
    
    # 1. Remove brand names if present
    for b in ["jackson", "catnapper"]:
        name_lower = name_lower.replace(b, "")
        
    # 2. Remove collection name if present
    if collection_name:
        col_clean = collection_name.lower().strip()
        name_lower = name_lower.replace(col_clean, "")
        # Also clean collection variations (e.g. without suffix)
        c_suffix_removed = clean_collection(collection_name)
        if c_suffix_removed:
            name_lower = name_lower.replace(c_suffix_removed, "")
            
    # 3. Standardize common abbreviations & terms
    name_lower = re.sub(r'\bw\s*/\s*', 'with ', name_lower)
    name_lower = name_lower.replace(" & ", " and ")
    
    # Standardize Left/Right Arm/Side Facing to common codes (lsf / rsf)
    name_lower = re.sub(r'\b(left side facing|left arm facing|left arm|left-arm|laf|lsf)\b', 'lsf', name_lower)
    name_lower = re.sub(r'\b(right side facing|right arm facing|right arm|right-arm|raf|rsf)\b', 'rsf', name_lower)
    
    # 4. Remove common descriptive words that are often omitted or mismatched
    words_to_remove = [
        "leather match", "leather", "match", "fabric", "power", 
        "lay flat", "lay-flat", "reclining", "recliner", "recl", "couch",
        "w/power", "w/cupholders", "w/usb", "with cupholders", "with power",
        "w/usb/power", "with usb", "charging port", "usb charging port", "usb"
    ]
    for word in words_to_remove:
        name_lower = name_lower.replace(word, " ")
        
    # Remove all non-alphanumeric except spaces
    name_clean = re.sub(r'[^a-z0-9\s]', ' ', name_lower)
    
    # Normalize spacing
    return " ".join(name_clean.split()).strip()

def load_bundle_simple(file_path):
    lookup = {}
    if not os.path.exists(file_path):
        print(f"Error: {file_path} not found.")
        sys.exit(1)
        
    with open(file_path, mode="r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            brand = row.get("brand", "")
            collection = row.get("collection", "")
            s_sku = row.get("s_sku", "")
            s_name_val = row.get("s_name", "")
            short_name_val = row.get("short_name", "")
            s_product_id = row.get("s_product_id", "")
            
            if not brand or not collection:
                continue
                
            b_norm = normalize_string(brand)
            c_norm = normalize_string(collection)
            c_clean = clean_collection(collection)
            sku_norm = normalize_string(s_sku)
            sku_patterns = get_sku_patterns(s_sku)
            
            if b_norm not in lookup:
                lookup[b_norm] = {
                    "collections": {},
                    "clean_collections": {},
                    "all_exact_skus": {},
                    "all_pattern_skus": {},
                    "all_exact_names": {},
                    "all_clean_names": {}
                }
            
            brand_data = lookup[b_norm]
            sku_info = {"s_sku": s_sku, "s_product_id": s_product_id}
            if sku_norm:
                brand_data["all_exact_skus"][sku_norm] = sku_info
            for pattern in sku_patterns:
                brand_data["all_pattern_skus"][pattern] = sku_info
                
            # Add to brand-wide names (using only short_name from bundle-simple.csv)
            names_to_add = []
            if short_name_val:
                names_to_add.append((short_name_val, short_name_val))
                
            for val, orig in names_to_add:
                n_norm = normalize_string(val)
                n_clean = clean_name(val, collection)
                if n_norm:
                    brand_data["all_exact_names"][n_norm] = orig
                if n_clean:
                    brand_data["all_clean_names"][n_clean] = orig
            
            # Helper to add collection data
            def add_to_col_map(col_map, col_key):
                if col_key not in col_map:
                    col_map[col_key] = {
                        "exact_skus": {},
                        "pattern_skus": {},
                        "exact_names": {},
                        "clean_names": {}
                    }
                col_data = col_map[col_key]
                if sku_norm:
                    col_data["exact_skus"][sku_norm] = sku_info
                for pattern in sku_patterns:
                    col_data["pattern_skus"][pattern] = sku_info
                for val, orig in names_to_add:
                    n_norm = normalize_string(val)
                    n_clean = clean_name(val, col_key)
                    if n_norm:
                        col_data["exact_names"][n_norm] = orig
                    if n_clean:
                        col_data["clean_names"][n_clean] = orig
            
            add_to_col_map(brand_data["collections"], c_norm)
            add_to_col_map(brand_data["clean_collections"], c_clean)
                
    return lookup

def check_match(brand, collection, s_sku, lookup):
    b_norm = normalize_string(brand)
    c_norm = normalize_string(collection)
    c_clean = clean_collection(collection)
    sku_norm = normalize_string(s_sku)
    sku_patterns = get_sku_patterns(s_sku)
    
    # 1. Check Brand
    if b_norm not in lookup:
        return "brand", "NOT MATCHED", "", ""
        
    brand_data = lookup[b_norm]
    
    # 2. Determine if collection matches
    collection_matched = False
    col_data = None
    if c_norm in brand_data["collections"]:
        collection_matched = True
        col_data = brand_data["collections"][c_norm]
    elif c_clean in brand_data["clean_collections"]:
        collection_matched = True
        col_data = brand_data["clean_collections"][c_clean]
        
    # 3. Determine if SKU matches (exact or pattern)
    sku_match_status = "none" # can be: "exact", "pattern", "none"
    matched_info = None
    
    if collection_matched and col_data:
        # Check if SKU is in the matched collection
        if sku_norm in col_data["exact_skus"]:
            sku_match_status = "exact"
            matched_info = col_data["exact_skus"][sku_norm]
        else:
            intersect = sku_patterns.intersection(col_data["pattern_skus"].keys())
            if intersect:
                sku_match_status = "pattern"
                matched_info = col_data["pattern_skus"][list(intersect)[0]]
    else:
        # Check if SKU is anywhere under the brand
        if sku_norm in brand_data["all_exact_skus"]:
            sku_match_status = "exact"
            matched_info = brand_data["all_exact_skus"][sku_norm]
        else:
            intersect = sku_patterns.intersection(brand_data["all_pattern_skus"].keys())
            if intersect:
                sku_match_status = "pattern"
                matched_info = brand_data["all_pattern_skus"][list(intersect)[0]]
            
    # 4. Formulate the issue type and match type based on match results
    matched_sku = matched_info["s_sku"] if matched_info else ""
    matched_prod_id = matched_info["s_product_id"] if matched_info else ""
    
    if collection_matched:
        if sku_match_status == "exact":
            return "", "EXACT MATCHED", matched_sku, matched_prod_id
        elif sku_match_status == "pattern":
            return "", "PATTERN MATCHED", matched_sku, matched_prod_id
        else:
            return "s_sku", "NOT MATCHED", "", ""
    else:
        if sku_match_status in ("exact", "pattern"):
            return "collection", "NOT MATCHED", matched_sku, matched_prod_id
        else:
            return "collection, s_sku", "NOT MATCHED", "", ""

def check_name_match(brand, collection, s_name, lookup):
    b_norm = normalize_string(brand)
    c_norm = normalize_string(collection)
    c_clean = clean_collection(collection)
    
    if not s_name:
        return "NOT MATCHED", ""
        
    name_norm = normalize_string(s_name)
    name_clean = clean_name(s_name, collection)
    
    if b_norm not in lookup:
        return "NOT MATCHED", ""
        
    brand_data = lookup[b_norm]
    
    # 1. Determine if collection matches
    collection_matched = False
    col_data = None
    if c_norm in brand_data["collections"]:
        collection_matched = True
        col_data = brand_data["collections"][c_norm]
    elif c_clean in brand_data["clean_collections"]:
        collection_matched = True
        col_data = brand_data["clean_collections"][c_clean]
        
    # 2. Check name match status (exact or pattern) strictly within the matched collection
    if collection_matched and col_data:
        if name_norm in col_data["exact_names"]:
            return "EXACT MATCHED", col_data["exact_names"][name_norm]
        elif name_clean in col_data["clean_names"]:
            return "PATTERN MATCHED", col_data["clean_names"][name_clean]
            
    return "NOT MATCHED", ""

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    bundle_simple_path = os.path.join(script_dir, "bundle-simple.csv")
    mfr_path = os.path.join(script_dir, "mfr.csv")
    output_path = os.path.join(script_dir, "mfr-report.csv")
    
    print(f"Loading reference data from {bundle_simple_path}...")
    lookup = load_bundle_simple(bundle_simple_path)
    
    print(f"Processing matches for {mfr_path}...")
    if not os.path.exists(mfr_path):
        print(f"Error: {mfr_path} not found.")
        sys.exit(1)
        
    with open(mfr_path, mode="r", encoding="utf-8-sig") as f_in, \
         open(output_path, mode="w", encoding="utf-8", newline="") as f_out:
         
        reader = csv.reader(f_in)
        writer = csv.writer(f_out)
        
        header = next(reader)
        # Find index for Index, brand, collection, s_sku, s_name
        try:
            index_idx = header.index("Index")
            brand_idx = header.index("brand")
            collection_idx = header.index("collection")
            s_sku_idx = header.index("s_sku")
            s_name_idx = header.index("s_name")
        except ValueError as e:
            print(f"Error: Column not found in mfr.csv. Details: {e}")
            sys.exit(1)
            
        # Write header with both original and matched s_sku and s_name
        writer.writerow([
            "INDEX", "BRAND", "COLLECTION", "MFR_SKU", "MFR_NAME", 
            "MATCHED_S_SKU", "COLEMAN_S_NAME", "COLEMAN_PRODUCT_ID", "COLEMAN_SKU",
            "NOT_MATCHED_PARAMETER", "MATCH_TYPE", "MATCH_TYPE_LABEL"
        ])
        
        exact_matched_count = 0
        pattern_matched_count = 0
        not_matched_count = 0
        
        # Label/name match counters
        label_exact_count = 0
        label_pattern_count = 0
        label_not_matched_count = 0
        
        brand_mismatch_count = 0
        collection_mismatch_count = 0
        sku_mismatch_count = 0
        both_mismatch_count = 0
        total_rows = 0
        
        for row in reader:
            if not row:
                continue
            total_rows += 1
            index_val = row[index_idx]
            brand = row[brand_idx]
            collection = row[collection_idx]
            s_sku = row[s_sku_idx]
            s_name = row[s_name_idx]
            
            issue, match_type, matched_s_sku, matched_s_product_id = check_match(brand, collection, s_sku, lookup)
            match_type_label, matched_s_name = check_name_match(brand, collection, s_name, lookup)
            
            # Populate COLEMAN_PRODUCT_ID and COLEMAN_SKU only if exact or pattern matched
            col_prod_id = matched_s_product_id if match_type in ("EXACT MATCHED", "PATTERN MATCHED") else ""
            col_sku = matched_s_sku if match_type in ("EXACT MATCHED", "PATTERN MATCHED") else ""
            
            # Update SKU match counters
            if match_type == "EXACT MATCHED":
                exact_matched_count += 1
            elif match_type == "PATTERN MATCHED":
                pattern_matched_count += 1
            else:
                not_matched_count += 1
                
            # Update label match counters
            if match_type_label == "EXACT MATCHED":
                label_exact_count += 1
            elif match_type_label == "PATTERN MATCHED":
                label_pattern_count += 1
            else:
                label_not_matched_count += 1
                
            if issue == "brand":
                brand_mismatch_count += 1
            elif issue == "collection":
                collection_mismatch_count += 1
            elif issue == "s_sku":
                sku_mismatch_count += 1
            elif issue == "collection, s_sku":
                both_mismatch_count += 1
                
            writer.writerow([
                index_val, brand, collection, s_sku, s_name, 
                matched_s_sku, matched_s_name, col_prod_id, col_sku,
                issue, match_type, match_type_label
            ])
            
    print("\nProcessing complete!")
    print(f"Total rows processed: {total_rows}")
    print(f"SKU Match Type Summary:")
    print(f"  - EXACT MATCHED: {exact_matched_count}")
    print(f"  - PATTERN MATCHED: {pattern_matched_count}")
    print(f"  - NOT MATCHED: {not_matched_count}")
    print(f"Label/Name Match Type Summary:")
    print(f"  - EXACT MATCHED: {label_exact_count}")
    print(f"  - PATTERN MATCHED: {label_pattern_count}")
    print(f"  - NOT MATCHED: {label_not_matched_count}")
    print(f"Mismatches Breakdown:")
    print(f"  - Brand mismatch: {brand_mismatch_count}")
    print(f"  - Collection mismatch: {collection_mismatch_count}")
    print(f"  - SKU mismatch: {sku_mismatch_count}")
    print(f"  - Both collection & SKU mismatch: {both_mismatch_count}")
    print(f"Report written to: {output_path}")

if __name__ == "__main__":
    main()
