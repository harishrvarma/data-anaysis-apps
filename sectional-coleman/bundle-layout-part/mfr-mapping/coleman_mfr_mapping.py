import os
import csv
import sys
import re
import openpyxl
from openpyxl.styles import PatternFill, Font, Border, Side

def normalize_string(s):
    if not s:
        return ""
    return " ".join(str(s).split()).lower()

def clean_collection(c):
    c = normalize_string(c)
    
    # Map synonyms/variations of collections
    collection_mapping = {
        "ava": "ava",
        "ava sectional": "ava",
        "elliot": "elliott",
        "elliott": "elliott",
    }
    if c in collection_mapping:
        c = collection_mapping[c]
        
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
            
    if c in collection_mapping:
        c = collection_mapping[c]
        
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
    
    # Normalize love seat/loveseat
    name_lower = name_lower.replace("love seat", "loveseat")
    
    # Normalize chair half variations
    name_lower = name_lower.replace("chair and a half", "chair half")
    name_lower = name_lower.replace("chair and half", "chair half")
    name_lower = name_lower.replace("chair 1/2", "chair half")
    name_lower = name_lower.replace("chair 1 2", "chair half")
    
    # Normalize console terms
    name_lower = name_lower.replace("storage console", "console")
    name_lower = name_lower.replace("console storage box", "console")
    name_lower = name_lower.replace("console storage", "console")
    
    # Standardize Left/Right Arm/Side Facing to common codes (lsf / rsf)
    name_lower = re.sub(r'\b(left side facing|left arm facing|left arm|left-arm|laf|lsf)\b', 'lsf', name_lower)
    name_lower = re.sub(r'\b(right side facing|right arm facing|right arm|right-arm|raf|rsf)\b', 'rsf', name_lower)
    
    # 4. Remove common descriptive words that are often omitted or mismatched
    words_to_remove = [
        "leather match", "leather", "match", "fabric", "power", 
        "lay flat", "lay-flat", "reclining", "recliner", "recl", "couch",
        "w/power", "w/cupholders", "w/usb", "with cupholders", "with power",
        "w/usb/power", "with usb", "charging port", "usb charging port", "usb",
        "castered", "square", "cocktail"
    ]
    for word in words_to_remove:
        name_lower = name_lower.replace(word, " ")
        
    # Remove dimensions/numbers
    name_lower = re.sub(r'\b\d+("\s*|\s*inch(es)?\b)', ' ', name_lower)
    name_lower = re.sub(r'\b\d+\b', ' ', name_lower)
    
    # Remove all non-alphanumeric except spaces
    name_clean = re.sub(r'[^a-z0-9\s]', ' ', name_lower)
    
    # Normalize spacing
    return " ".join(name_clean.split()).strip()

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    
    # Input file paths
    mfr_path = os.path.normpath(os.path.join(script_dir, "..", "..", "bundle-simple", "mfr.csv"))
    layout_final_path = os.path.normpath(os.path.join(script_dir, "..", "layout_item_mapping_final.csv"))
    
    # Output file path
    output_path = os.path.join(script_dir, "coleman-mfr-mapping.csv")
    
    print(f"Reading mfr catalog data from: {mfr_path}")
    print(f"Reading layout mapping final data from: {layout_final_path}")
    print(f"Writing mapping report to: {output_path}")
    
    if not os.path.exists(mfr_path):
        print(f"Error: {mfr_path} not found.", file=sys.stderr)
        sys.exit(1)
        
    if not os.path.exists(layout_final_path):
        print(f"Error: {layout_final_path} not found.", file=sys.stderr)
        sys.exit(1)
        
    # 1. Load mfr catalog data (file1) and group by brand + collection normalized keys
    mfr_groups = {}
    with open(mfr_path, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            brand = row.get("brand", "").strip()
            collection = row.get("collection", "").strip()
            
            b_norm = normalize_string(brand)
            c_clean = clean_collection(collection)
            group_key = (b_norm, c_clean)
            
            mfr_groups.setdefault(group_key, []).append(row)
            
    # 2. Read layout_item_mapping_final.csv (file2)
    layout_rows = []
    with open(layout_final_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        layout_fieldnames = reader.fieldnames
        for row in reader:
            layout_rows.append(row)
            
    # 3. Process matching for each row
    for row in layout_rows:
        brand = row.get("brand", "").strip()
        collection = row.get("collection", "").strip()
        
        b_norm = normalize_string(brand)
        c_clean = clean_collection(collection)
        group_key = (b_norm, c_clean)
        
        candidates = mfr_groups.get(group_key, [])
        
        mfr_sku = ""
        mfr_upc = ""
        mfr_name = ""
        mfr_item_match = "No"
        
        match_sku = row.get("match_item_sku", "").strip()
        match_name = row.get("match_item_name", "").strip()
        
        matched_candidate = None
        mfr_matched_by = ""
        
        # Priority 1: SKU Match
        if match_sku and candidates:
            match_sku_patterns = get_sku_patterns(match_sku)
            for cand in candidates:
                cand_sku = cand.get("s_sku", "").strip()
                if cand_sku:
                    cand_sku_patterns = get_sku_patterns(cand_sku)
                    if match_sku_patterns & cand_sku_patterns:
                        matched_candidate = cand
                        mfr_matched_by = "sku"
                        break
                        
        # Priority 2: Name Match (if SKU match failed)
        if matched_candidate is None and match_name and candidates:
            cleaned_match_name = clean_name(match_name, collection)
            if cleaned_match_name:
                for cand in candidates:
                    cand_name = cand.get("name", "").strip()
                    if cand_name:
                        cleaned_cand_name = clean_name(cand_name, cand.get("collection", ""))
                        if cleaned_match_name in cleaned_cand_name or cleaned_cand_name in cleaned_match_name:
                            matched_candidate = cand
                            mfr_matched_by = "name"
                            break
                            
        # Populate matching details if candidate found
        if matched_candidate is not None:
            mfr_sku = matched_candidate.get("s_sku", "").strip()
            mfr_upc = matched_candidate.get("upc", "").strip()
            # use name column from mfr.csv for display
            mfr_name = matched_candidate.get("name", "").strip()
            mfr_item_match = "Yes"
            
        row["mfr_sku"] = mfr_sku
        row["mfr_upc"] = mfr_upc
        row["mfr_name"] = mfr_name
        row["mfr_matched_by"] = mfr_matched_by
        row["mfr_item_match"] = mfr_item_match
        
    # 4. Determine mfr_layout_match per unique layout_sku
    layout_mfr_status = {}
    for row in layout_rows:
        l_sku = row.get("layout_sku", "").strip()
        if l_sku:
            layout_mfr_status.setdefault(l_sku, []).append(row["mfr_item_match"])
            
    for row in layout_rows:
        l_sku = row.get("layout_sku", "").strip()
        if l_sku:
            statuses = layout_mfr_status.get(l_sku, [])
            if all(s == "Yes" for s in statuses):
                row["mfr_layout_match"] = "Yes"
            else:
                row["mfr_layout_match"] = "No"
        else:
            row["mfr_layout_match"] = "No"
            
    # 5. Write to coleman-mfr-mapping.csv
    new_fieldnames = list(layout_fieldnames) + ["mfr_sku", "mfr_upc", "mfr_name", "mfr_matched_by", "mfr_item_match", "mfr_layout_match"]
    
    try:
        with open(output_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=new_fieldnames)
            writer.writeheader()
            writer.writerows(layout_rows)
        print(f"Successfully wrote {len(layout_rows)} rows to {output_path}")
    except Exception as e:
        print(f"Error writing to output CSV: {e}", file=sys.stderr)
        sys.exit(1)
        
    # 6. Generate Excel workbook
    xlsx_output_path = os.path.join(script_dir, "coleman-mfr-mapping-and-summary.xlsx")
    print(f"Generating Excel report to: {xlsx_output_path}")
    
    wb = openpyxl.Workbook()
    
    # Define styles
    header_fill = PatternFill(start_color="87CEEB", end_color="87CEEB", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="000000")
    
    # Alternating layout fill
    alt_layout_fill = PatternFill(start_color="E2E2E2", end_color="E2E2E2", fill_type="solid")
    white_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
    
    # Border styles
    thin_border = Border(
        left=Side(style='thin', color='D9D9D9'),
        right=Side(style='thin', color='D9D9D9'),
        top=Side(style='thin', color='D9D9D9'),
        bottom=Side(style='thin', color='D9D9D9')
    )
    product_separator_border = Border(
        left=Side(style='thin', color='D9D9D9'),
        right=Side(style='thin', color='D9D9D9'),
        top=Side(style='thin', color='D9D9D9'),
        bottom=Side(style='medium', color='595959')  # Medium border at bottom for division
    )
    
    # 1. LAYOUT MAPPING SUMMARY sheet
    ws_layout = wb.active
    ws_layout.title = "LAYOUT MAPPING SUMMARY"
    
    # 2. MFR MAPPING SUMMARY sheet
    ws_mfr = wb.create_sheet(title="MFR MAPPING SUMMARY")
    
    # Compute summaries
    # Group by product_id
    product_groups = {}
    for row in layout_rows:
        p_id = row.get("product_id", "").strip()
        if p_id:
            product_groups.setdefault(p_id, []).append(row)
            
    sorted_product_ids = sorted(product_groups.keys(), key=lambda x: int(x) if x.isdigit() else x)
    
    layout_summary_rows = []
    mfr_summary_rows = []
    
    for p_id in sorted_product_ids:
        rows_for_prod = product_groups[p_id]
        first_row = rows_for_prod[0]
        sku = first_row.get("product_sku", "").strip()
        url = first_row.get("product_url", "").strip()
        brand = first_row.get("brand", "").strip()
        collection = first_row.get("collection", "").strip()
        category = first_row.get("category", "").strip()
        
        # unique layout_sku per product_id
        unique_layouts = set()
        
        # layout_item_match = 'Yes' layouts count
        matching_layouts_layout = set()
        # mfr_layout_match = 'Yes' layouts count
        matching_layouts_mfr = set()
        
        # total_simple_items layout count
        unique_layout_simple_items = set()
        # total mfr simple items count
        unique_mfr_simple_items = set()
        
        for r in rows_for_prod:
            l_sku = r.get("layout_sku", "").strip()
            if l_sku:
                unique_layouts.add(l_sku)
                if r.get("layout_item_match") == "Yes":
                    matching_layouts_layout.add(l_sku)
                if r.get("mfr_layout_match") == "Yes":
                    matching_layouts_mfr.add(l_sku)
            
            m_sku = r.get("match_item_sku", "").strip()
            if m_sku:
                unique_layout_simple_items.add(m_sku)
                
            mfr_sku_val = r.get("mfr_sku", "").strip()
            if mfr_sku_val:
                unique_mfr_simple_items.add(mfr_sku_val)
                
        layout_count = len(unique_layouts)
        
        # Layout Mapping Summary row
        matching_layout_l = len(matching_layouts_layout)
        not_match_count_l = layout_count - matching_layout_l
        total_items_l = len(unique_layout_simple_items)
        
        layout_summary_rows.append([
            p_id, sku, url, brand, collection, category,
            layout_count, matching_layout_l, not_match_count_l, total_items_l
        ])
        
        # MFR Mapping Summary row
        matching_layout_m = len(matching_layouts_mfr)
        not_match_count_m = layout_count - matching_layout_m
        total_items_m = len(unique_mfr_simple_items)
        
        mfr_summary_rows.append([
            p_id, sku, url, brand, collection, category,
            layout_count, matching_layout_m, not_match_count_m, total_items_m
        ])
        
    summary_headers = [
        "product_id", "sku", "url", "brand", "collection", "category",
        "layout_count", "matching_layout", "not_match_count", "total_items"
    ]
    
    # Helper function to write sheet data and style headers/frozen row
    def write_summary_sheet(ws, headers, data_rows):
        ws.append(headers)
        for r in data_rows:
            ws.append(r)
        
        # Style headers
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.border = thin_border
            
        # Freeze header row
        ws.freeze_panes = "A2"
        
    write_summary_sheet(ws_layout, summary_headers, layout_summary_rows)
    write_summary_sheet(ws_mfr, summary_headers, mfr_summary_rows)
    
    # 3. MAPPING DATA sheet
    ws_mapping = wb.create_sheet(title="MAPPING DATA")
    
    # Sort mapping rows: asc product_id (numeric sorting where applicable), then layout_sku
    def mapping_sort_key(r):
        p_id = r.get("product_id", "").strip()
        is_digit = 0 if p_id.isdigit() else 1
        p_id_val = int(p_id) if p_id.isdigit() else p_id
        l_sku = r.get("layout_sku", "").strip()
        return (is_digit, p_id_val, l_sku)
        
    sorted_layout_rows = sorted(layout_rows, key=mapping_sort_key)
    
    # Headers
    ws_mapping.append(new_fieldnames)
    for col_idx in range(1, len(new_fieldnames) + 1):
        cell = ws_mapping.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.border = thin_border
        
    ws_mapping.freeze_panes = "A2"
    
    # Alternate color states and row grouping
    # alternations based on unique layout_sku
    layout_colors = {}
    use_gray = False
    
    # Populating rows in MAPPING DATA and formatting
    max_rows = len(sorted_layout_rows)
    for idx, r in enumerate(sorted_layout_rows, start=2):
        row_data = [r.get(f, "") for f in new_fieldnames]
        ws_mapping.append(row_data)
        
        l_sku = r.get("layout_sku", "").strip()
        if l_sku not in layout_colors:
            layout_colors[l_sku] = alt_layout_fill if use_gray else white_fill
            use_gray = not use_gray
            
        row_fill = layout_colors[l_sku]
        
        # Check if it's the last row of the current product_id
        p_id = r.get("product_id", "").strip()
        is_last_for_prod = False
        if idx - 2 == max_rows - 1:
            is_last_for_prod = True
        else:
            next_p_id = sorted_layout_rows[idx - 1].get("product_id", "").strip()
            if p_id != next_p_id:
                is_last_for_prod = True
                
        row_border = product_separator_border if is_last_for_prod else thin_border
        
        # Apply style to all cells in the row
        for col_idx in range(1, len(new_fieldnames) + 1):
            cell = ws_mapping.cell(row=idx, column=col_idx)
            cell.fill = row_fill
            cell.border = row_border
            
    try:
        wb.save(xlsx_output_path)
        print(f"Successfully saved Excel report to {xlsx_output_path}")
    except Exception as e:
        print(f"Error saving Excel file: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
