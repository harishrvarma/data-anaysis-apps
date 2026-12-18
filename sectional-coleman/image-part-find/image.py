import csv
import re
import os
import openpyxl
import time

# Core item types used to find matching parts in image filenames
CORE_TYPES = {'loveseat', 'sofa', 'chaise', 'recliner', 'wedge', 'ottoman', 'chair', 'console', 'corner', 'section', 'cuddler'}

# Synonyms mapped to standard core types
SYNONYMS = {
    'lvst': 'loveseat',
    'recl': 'recliner',
    'sofa': 'sofa',
    'chair': 'chair',
    'wedge': 'wedge',
    'console': 'console',
    'cnsl': 'console',
    'otto': 'ottoman',
    'ott': 'ottoman',
    'ottoman': 'ottoman',
    'ckt': 'ottoman',
    'cktl': 'ottoman',
    'cktlott': 'ottoman',
    'chaise': 'chaise',
    'corner': 'corner',
    'sect': 'section',
    'sectional': 'section',
    'section': 'section',
    'cuddler': 'cuddler',
    'pwr': 'power',
    'love': 'loveseat',
    'rhs': 'rsf',
    'raf': 'rsf',
    'lhs': 'lsf',
    'laf': 'lsf'
}

def get_tokens(text):
    """
    Tokenizes and normalizes the input text, mapping synonyms and identifying core types and modifiers.
    """
    normalized = text.lower()
    normalized = normalized.replace("left side facing", "lsf")
    normalized = normalized.replace("right side facing", "rsf")
    normalized = normalized.replace("rhs", "rsf")
    normalized = normalized.replace("raf", "rsf")
    normalized = normalized.replace("lhs", "lsf")
    normalized = normalized.replace("laf", "lsf")
    
    words = re.split(r'[^a-z0-9]+', normalized)
    tokens = set()
    for w in words:
        if w:
            tokens.add(SYNONYMS.get(w, w))
            # Also handle combined words like 'lsfchaise' -> 'lsf' and 'chaise'
            for core in CORE_TYPES:
                if core in w:
                    tokens.add(core)
            # Handle modifiers in combined words (e.g. 'lsfchaise' -> 'lsf')
            for mod in ['lsf', 'rsf', 'power', 'manual', 'pwr', 'lhs', 'rhs', 'laf', 'raf']:
                if mod in w:
                    norm_mod = SYNONYMS.get(mod, mod)
                    tokens.add('power' if norm_mod == 'pwr' else norm_mod)
            # Handle synonyms as substrings inside combined words (e.g. 'love' or 'lvst' inside 'sofalove')
            for syn_key, syn_val in SYNONYMS.items():
                if syn_key in w:
                    tokens.add(syn_val)
    return tokens
def extract_parts_from_filename(folder_path, file_name):
    # Segment original file name by split chars
    fn_no_ext = os.path.splitext(file_name)[0]
    segments = re.split(r'[-_\s/]+', folder_path + " " + fn_no_ext)
    
    parts = []
    for seg in segments:
        seg_lower = seg.lower()
        if not seg_lower or seg_lower in ['dims', 'dim', 'rev', 'room', 'front', 'side', 'back', 'angle', 'top', 'pillow', 'jaden', 'harper']:
            continue
            
        # Check if segment has core items
        seg_tokens = get_tokens(seg)
        if not seg_tokens.intersection(CORE_TYPES):
            continue
            
        # Split by camel case transitions
        s = re.sub(r'(?<!^)(?=[A-Z][a-z])', ' ', seg)
        s = re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', s)
        
        # Split lowercase combined words by replacing core types/synonyms/modifiers with space padding
        s_lower = s.lower()
        for core in CORE_TYPES:
            s_lower = s_lower.replace(core, f" {core} ")
        for syn in SYNONYMS:
            s_lower = s_lower.replace(syn, f" {syn} ")
        for mod in ['lsf', 'rsf', 'power', 'manual', 'lhs', 'rhs', 'laf', 'raf']:
            s_lower = s_lower.replace(mod, f" {mod} ")
            
        words = [w.strip() for w in s_lower.split() if w.strip()]
        
        # Reconstruct combined modifier + core words
        i = 0
        while i < len(words):
            w = words[i]
            w_lower = w.lower()
            mapped_mod = None
            for mod in ['lsf', 'rsf', 'power', 'manual', 'lhs', 'rhs', 'laf', 'raf']:
                if mod == w_lower or w_lower.startswith(mod):
                    mapped_mod = SYNONYMS.get(mod, mod).upper()
                    break
            
            if mapped_mod and i + 1 < len(words):
                next_w = words[i+1]
                next_w_lower = next_w.lower()
                next_w_norm = SYNONYMS.get(next_w_lower, next_w_lower).capitalize()
                if next_w_lower in CORE_TYPES or any(core in next_w_lower for core in CORE_TYPES):
                    parts.append(f"{mapped_mod}{next_w_norm}")
                    i += 2
                    continue
            
            w_norm = SYNONYMS.get(w_lower, w_lower).capitalize()
            if w_lower in SYNONYMS or w_lower in CORE_TYPES or any(core in w_lower for core in CORE_TYPES):
                parts.append(w_norm)
            i += 1
            
    # Deduplicate and normalize modifiers to RSF/LSF
    seen = set()
    unique_parts = []
    for p in parts:
        p_clean = p.replace(" ", "")
        if p_clean.startswith("RHS") or p_clean.startswith("RAF"):
            p_clean = "RSF" + p_clean[3:]
        elif p_clean.startswith("LHS") or p_clean.startswith("LAF"):
            p_clean = "LSF" + p_clean[3:]
            
        if p_clean.lower() not in seen:
            seen.add(p_clean.lower())
            unique_parts.append(p_clean)
            
    return sorted(unique_parts)
def extract_color_from_filename(folder_path, file_name, mfr_data):
    all_colors = set()
    for k in mfr_data:
        all_colors.update(mfr_data[k]["colors"])
    common_colors = {'white', 'black', 'grey', 'gray', 'brown', 'beige', 'cream', 'blue', 'red', 'green', 'yellow', 'tan', 'cocoa', 'chocolate', 'charcoal', 'slate', 'steel', 'navy'}
    all_colors.update(common_colors)
    path_lower = folder_path.lower().replace("_", " ").replace("-", " ")
    fn_lower = file_name.lower().replace("_", " ").replace("-", " ")
    for c in sorted(list(all_colors), key=len, reverse=True):
        pattern = r'\b' + re.escape(c) + r'\b'
        if re.search(pattern, path_lower) or re.search(pattern, fn_lower):
            return c.capitalize()
    return ""

def extract_color_from_mfr(folder_path, file_name, mfr_data, brand, collection):
    """Scan filename/folder path for a color that exists in mfr.csv for this collection only."""
    key = (brand.lower(), collection.lower())
    mfr_colors = mfr_data.get(key, {}).get("colors", set())
    if not mfr_colors:
        return ""
    path_lower = (folder_path + " " + file_name).lower().replace("_", " ").replace("-", " ")
    for c in sorted(mfr_colors, key=len, reverse=True):
        pattern = r'\b' + re.escape(c) + r'\b'
        if re.search(pattern, path_lower):
            return c.capitalize()
    return ""

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    mfr_path = os.path.join(script_dir, "mfr.csv")
    images_path = os.path.join(script_dir, "images.csv")
    excel_path = os.path.join(script_dir, "Final-Sectionals.xlsx")

    print("=== Populating images.csv fields using image.py (synonym-aware matching) ===")
    t0 = time.time()

    # 1. Load collections, colors, power options, and parts from mfr.csv
    mfr_data = {}  # (brand_lower, collection_lower) -> dict
    brand_collections = {}  # brand_lower -> set of (brand, collection)
    all_collections = set()

    if not os.path.exists(mfr_path):
        print(f"Error: mfr.csv not found at {mfr_path}!")
        return

    with open(mfr_path, mode="r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            brand = row.get("brand", "").strip()
            collection = row.get("collection", "").strip()
            color = row.get("color", "").strip()
            power_option = row.get("power_option", "").strip()
            part_name = row.get("name", "").strip()

            if not brand or not collection:
                continue

            bl = brand.lower()
            cl = collection.lower()
            key = (bl, cl)
            
            if key not in mfr_data:
                mfr_data[key] = {
                    "colors": set(),
                    "power_options": set(),
                    "parts": []
                }
            
            if color:
                mfr_data[key]["colors"].add(color.lower())
            if power_option:
                mfr_data[key]["power_options"].add(power_option.lower())
            if part_name:
                mfr_data[key]["parts"].append(part_name)

            brand_collections.setdefault(bl, set()).add((brand, collection))
            all_collections.add(collection)

    # Sort candidates by collection name length descending
    candidates = []
    for b in brand_collections:
        candidates.extend(brand_collections[b])
    candidates = sorted(list(set(candidates)), key=lambda x: len(x[1]), reverse=True)

    # 2. Load Excel mappings if Final-Sectionals.xlsx exists
    image_to_set = {}
    set_to_details = {}

    if os.path.exists(excel_path):
        print(f"Loading matched layouts from {excel_path}...")
        try:
            wb = openpyxl.load_workbook(excel_path)
            
            # 2.1 Load Layout Parts to build parts list per set
            set_to_parts = {}
            if "Layout Parts" in wb.sheetnames:
                ws_parts = wb["Layout Parts"]
                headers = [ws_parts.cell(row=1, column=col).value for col in range(1, ws_parts.max_column + 1)]
                idx_sn = headers.index("Set Number") + 1
                idx_pn = headers.index("Part Name") + 1
                
                for row in range(2, ws_parts.max_row + 1):
                    sn = ws_parts.cell(row=row, column=idx_sn).value
                    part_name = ws_parts.cell(row=row, column=idx_pn).value
                    if sn is not None and part_name:
                        set_to_parts.setdefault(sn, []).append(part_name)
                        
            set_to_parts_str = {sn: ", ".join(parts) for sn, parts in set_to_parts.items()}
            
            # 2.2 Load Layout Items to get set details
            if "Layout Items" in wb.sheetnames:
                ws_items = wb["Layout Items"]
                headers = [ws_items.cell(row=1, column=col).value for col in range(1, ws_items.max_column + 1)]
                idx_sn = headers.index("Set Number") + 1
                idx_col = headers.index("Collection") + 1
                idx_color = headers.index("Color") + 1
                idx_power = headers.index("Power Options") + 1
                idx_pc = headers.index("Total Parts") + 1
                
                for row in range(2, ws_items.max_row + 1):
                    sn = ws_items.cell(row=row, column=idx_sn).value
                    if sn is not None:
                        set_to_details[sn] = {
                            "collection": ws_items.cell(row=row, column=idx_col).value,
                            "color": ws_items.cell(row=row, column=idx_color).value,
                            "peice count": ws_items.cell(row=row, column=idx_pc).value,
                            "power/manual": ws_items.cell(row=row, column=idx_power).value,
                            "parts": set_to_parts_str.get(sn, "")
                        }
                        
            # 2.3 Load Layout Images to map image paths to set numbers
            if "Layout Images" in wb.sheetnames:
                ws_images = wb["Layout Images"]
                headers = [ws_images.cell(row=1, column=col).value for col in range(1, ws_images.max_column + 1)]
                idx_sn = headers.index("Set Number") + 1
                idx_fp = headers.index("Folder Path") + 1
                idx_fn = headers.index("File Name") + 1
                
                for row in range(2, ws_images.max_row + 1):
                    sn = ws_images.cell(row=row, column=idx_sn).value
                    fp = ws_images.cell(row=row, column=idx_fp).value
                    fn = ws_images.cell(row=row, column=idx_fn).value
                    if sn is not None and fp and fn:
                        key = (fp.strip().lower(), fn.strip().lower())
                        image_to_set[key] = sn
                        
            print(f"Loaded {len(image_to_set)} matched layout images.")
        except Exception as e:
            print(f"Warning: Could not read Final-Sectionals.xlsx: {e}. Falling back to parsing.")
    else:
        print("Final-Sectionals.xlsx not found, using folder segments parsing for all records.")

    def resolve_row_info(row):
        brand = row.get("brand", "").strip()
        folder_path = row.get("folder_path", "").strip()
        file_name = row.get("file_name", "").strip()
        
        # 1. Try Excel Lookup first
        lookup_key = (folder_path.strip().lower(), file_name.strip().lower())
        if lookup_key in image_to_set:
            sn = image_to_set[lookup_key]
            details = set_to_details.get(sn)
            if details:
                col_val = details["color"]
                if not col_val or not str(col_val).strip():
                    col_val = extract_color_from_mfr(folder_path, file_name, mfr_data, brand, str(details["collection"]))
                    
                parts_val = details["parts"]
                is_generic = any(kw in str(parts_val).lower() for kw in ["section"])
                collection_lower = str(details["collection"]).lower()
                collection_in_mfr = any(collection_lower == k[1] for k in mfr_data)

                # Only populate if collection is known in mfr.csv
                if not collection_in_mfr:
                    return {
                        "source": "Excel Match (Collection Not in MFR)",
                        "collection": "", "color": "", "peice count": "", "power/manual": "", "parts (comma, seperated)": ""
                    }

                if not parts_val or is_generic:
                    extracted_parts = extract_parts_from_filename(folder_path, file_name)
                    if extracted_parts:
                        parts_val = ", ".join(extracted_parts)

                return {
                    "source": "Excel Match",
                    "collection": details["collection"],
                    "color": col_val,
                    "peice count": details["peice count"],
                    "power/manual": details["power/manual"],
                    "parts (comma, seperated)": parts_val
                }
                
        # 2. Fallback to Folder Segment Parsing
        segments = [s.strip() for s in folder_path.split("/") if s.strip()]
        if not segments:
            return {
                "source": "Fallback (No Path)",
                "collection": "", "color": "", "peice count": "", "power/manual": "", "parts (comma, seperated)": ""
            }
            
        collection = ""
        color = ""
        piece_count = ""
        
        # Segment 1: Collection / Frame Info
        s1 = segments[0]
        if " - " in s1:
            s1_parts = s1.split(" - ")
            collection = s1_parts[0].strip()
        else:
            collection = s1.strip()
            
        # Segment 2: Collection + Color Info
        if len(segments) > 1:
            s2 = segments[1]
            if " - " in s2:
                s2_parts = s2.split(" - ")
                if len(s2_parts) > 1:
                    color = s2_parts[1].strip()
                    
        # Extract piece count from last segment or file name
        last_seg = segments[-1]
        last_seg_lower = last_seg.lower()
        fn_lower = file_name.lower()
        pc_match = re.search(r'\b(\d+)\s*-?\s*pc\b', last_seg_lower) or re.search(r'\b(\d+)\s*-?\s*pc\b', fn_lower)
        if pc_match:
            piece_count = int(pc_match.group(1))
        else:
            # Check standard single item keywords using synonym tokens
            tokens = get_tokens(last_seg + " " + file_name)
            is_single = any(core in tokens for core in (CORE_TYPES - {'section'}))
            is_set = any(kw in tokens for kw in ['section'])
            if is_single and not is_set:
                matched_cores = tokens.intersection(CORE_TYPES - {'section'})
                if len(matched_cores) > 1:
                    piece_count = len(matched_cores)
                else:
                    piece_count = 1

        # Match Collection to exact case/spelling in mfr.csv
        # Only accept if an exact match is found — reject unrecognized collections
        matched_collection = ""
        for b_name, col_name in candidates:
            if col_name.lower() == collection.lower():
                matched_collection = col_name
                break

        if not matched_collection:
            # Collection not recognized in mfr.csv — leave all fields blank
            return {
                "source": "Fallback (Collection Not in MFR)",
                "collection": "", "color": "", "peice count": "", "power/manual": "", "parts (comma, seperated)": ""
            }

        collection = matched_collection

        # Match Color strictly from mfr.csv colors for this collection
        mfr_key = (brand.lower(), collection.lower())
        mfr_colors = mfr_data.get(mfr_key, {}).get("colors", set())
        matched_color = ""
        # First try exact match from folder segment
        for c in mfr_colors:
            if c.lower() == color.lower():
                matched_color = c.capitalize()
                break
        # Then try scanning folder/filename for any mfr color
        if not matched_color:
            matched_color = extract_color_from_mfr(folder_path, file_name, mfr_data, brand, collection)
        color = matched_color
                    
        # Match Power/Manual using synonym tokens
        matched_power = ""
        tokens = get_tokens(last_seg + " " + file_name)
        if 'power' in tokens and 'manual' not in tokens:
            matched_power = "Power"
        elif 'manual' in tokens and 'power' not in tokens:
            matched_power = "Manual"
        elif 'power' in tokens and 'manual' in tokens:
            matched_power = "Power"
        else:
            if collection:
                key = (brand.lower(), collection.lower())
                if key in mfr_data:
                    power_options = mfr_data[key]["power_options"]
                    if len(power_options) == 1:
                        matched_power = list(power_options)[0].capitalize()

        # Match Parts (comma-separated list of names) using synonym tokens
        matched_parts_list = []
        if collection:
            key = (brand.lower(), collection.lower())
            if key in mfr_data:
                parts_list = mfr_data[key]["parts"]
                tokens = get_tokens(last_seg + " " + file_name)
                for p_name in parts_list:
                    p_tokens = get_tokens(p_name)
                    part_cores = p_tokens.intersection(CORE_TYPES)
                    if not part_cores:
                        continue
                    
                    if part_cores.issubset(tokens):
                        # Verify modifiers like lsf, rsf, power, manual
                        mod_ok = True
                        for mod in ['lsf', 'rsf', 'power', 'manual']:
                            if mod in p_tokens and mod not in tokens:
                                mod_ok = False
                                break
                        if mod_ok:
                            matched_parts_list.append(p_name)
                            
        # Fallback to extract parts from filename/path using CamelCase and combined word parsing
        if not matched_parts_list:
            matched_parts_list = extract_parts_from_filename(folder_path, file_name)

        matched_parts_list = sorted(list(set(matched_parts_list)))
        parts_str = ", ".join(matched_parts_list) if matched_parts_list else ""

        return {
            "source": "Fallback Segment",
            "collection": collection,
            "color": color.capitalize() if color else "",
            "peice count": piece_count,
            "power/manual": matched_power,
            "parts (comma, seperated)": parts_str
        }

    # 3. Read images.csv, resolve columns, and store updated rows
    if not os.path.exists(images_path):
        print(f"Error: images.csv not found at {images_path}!")
        return

    updated_rows = []
    headers = []
    
    excel_count = 0
    fallback_count = 0
    not_in_mfr_count = 0

    with open(images_path, mode="r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames
        for row in reader:
            info = resolve_row_info(row)
            if "Not in MFR" in info["source"]:
                not_in_mfr_count += 1
            elif info["source"] == "Excel Match":
                excel_count += 1
            else:
                fallback_count += 1
                
            row["collection"] = info["collection"]
            row["color"] = info["color"]
            row["peice count"] = info["peice count"]
            row["power/manual"] = info["power/manual"]
            row["parts (comma, seperated)"] = info["parts (comma, seperated)"]
            
            updated_rows.append(row)

    # 4. Write back to images.csv
    with open(images_path, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        writer.writeheader()
        writer.writerows(updated_rows)

    print(f"Successfully populated {len(updated_rows)} rows in images.csv using image.py!")
    print(f"  - Matched from Excel layouts:   {excel_count} rows")
    print(f"  - Resolved from fallback:        {fallback_count} rows")
    print(f"  - Skipped (not in mfr.csv):      {not_in_mfr_count} rows (fields left blank)")
    print(f"Process completed in {time.time() - t0:.2f} seconds.")

if __name__ == "__main__":
    main()
