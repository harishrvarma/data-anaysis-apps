import os
import csv
import sys

def main():
    # Directories
    script_dir = os.path.dirname(os.path.abspath(__file__))
    
    # Input file paths
    bundle_simple_path = os.path.normpath(os.path.join(script_dir, "..", "bundle-simple", "bundle-simple.csv"))
    layout_manual_path = os.path.join(script_dir, "layout_item_mapping_manual.csv")
    
    # Output file paths
    layout_final_path = os.path.join(script_dir, "layout_item_mapping_final.csv")
    
    print(f"Reading bundle simple data from: {bundle_simple_path}")
    print(f"Reading manual layout mapping from: {layout_manual_path}")
    print(f"Writing final layout mapping to: {layout_final_path}")
    
    if not os.path.exists(bundle_simple_path):
        print(f"Error: {bundle_simple_path} not found.", file=sys.stderr)
        sys.exit(1)
        
    if not os.path.exists(layout_manual_path):
        print(f"Error: {layout_manual_path} not found.", file=sys.stderr)
        sys.exit(1)
        
    # 1. Load simple item mappings (s_sku -> s_product_id)
    # We map both (product_id, s_sku) -> s_product_id and s_sku -> s_product_id for fallback lookup
    simple_sku_to_id = {}
    simple_prod_sku_to_id = {}
    
    with open(bundle_simple_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            p_id = row.get("product_id", "").strip()
            s_sku = row.get("s_sku", "").strip()
            s_prod_id = row.get("s_product_id", "").strip()
            
            if s_sku:
                simple_sku_to_id[s_sku] = s_prod_id
                if p_id:
                    simple_prod_sku_to_id[(p_id, s_sku)] = s_prod_id
                    
    # 2. Read layout_item_mapping_manual.csv
    layout_rows = []
    with open(layout_manual_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            layout_rows.append(row)
            
    # 3. Process each row
    for row in layout_rows:
        # Check manual wrong match
        manual_val = row.get("manual", "").strip()
        if manual_val == "wrong_match":
            row["match_item_name"] = ""
            row["match_item_sku"] = ""
            
        # Get matching s_product_id (match_item_id)
        match_sku = row.get("match_item_sku", "").strip()
        p_id = row.get("product_id", "").strip()
        
        match_id = ""
        if match_sku:
            # Try product-scoped match first
            if p_id and (p_id, match_sku) in simple_prod_sku_to_id:
                match_id = simple_prod_sku_to_id[(p_id, match_sku)]
            # Fallback to global match
            elif match_sku in simple_sku_to_id:
                match_id = simple_sku_to_id[match_sku]
                
        row["match_item_id"] = match_id
        
        # Determine item_match: 'Yes' for non-empty (successful matches), 'No' for empty (unmatched)
        m_name = row.get("match_item_name", "").strip()
        m_sku = row.get("match_item_sku", "").strip()
        if m_name and m_sku:
            row["item_match"] = "Yes"
        else:
            row["item_match"] = "No"
            
    # 4. Group by layout_sku to determine layout_item_match
    layout_status = {}
    for row in layout_rows:
        l_sku = row.get("layout_sku", "").strip()
        if l_sku:
            layout_status.setdefault(l_sku, []).append(row["item_match"])
            
    for row in layout_rows:
        l_sku = row.get("layout_sku", "").strip()
        if l_sku:
            statuses = layout_status.get(l_sku, [])
            # layout_item_match will be 'Yes' if all item_match is 'Yes' for that unique layout_sku else 'No'
            if all(s == "Yes" for s in statuses):
                row["layout_item_match"] = "Yes"
            else:
                row["layout_item_match"] = "No"
        else:
            row["layout_item_match"] = "No"
            
    # 5. Write to layout_item_mapping_final.csv (omit manual & reason)
    # The columns: product_id,product_sku,product_url,brand,collection,category,layout_sku,layout_name,layout_url,layout_itemShortName,item_match,layout_item_match,match_item_id,match_item_name,match_item_sku
    new_fieldnames = [
        "product_id", "product_sku", "product_url", "brand", "collection", "category",
        "layout_sku", "layout_name", "layout_url", "layout_itemShortName",
        "item_match", "layout_item_match", "match_item_id", "match_item_name", "match_item_sku"
    ]
    
    try:
        with open(layout_final_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=new_fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(layout_rows)
        print(f"Successfully wrote {len(layout_rows)} rows to {layout_final_path}")
    except Exception as e:
        print(f"Error writing output layout CSV: {e}", file=sys.stderr)
        sys.exit(1)
        
if __name__ == "__main__":
    main()
