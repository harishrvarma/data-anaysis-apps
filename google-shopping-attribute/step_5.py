import pandas as pd
from pathlib import Path
import re

# Inputs
INPUT_FILE = Path(__file__).parent / "output" / "step_4" / "cao_step_4.csv"
INPUT_ATTR_4 = Path(__file__).parent / "output" / "step_4" / "attribute-4.csv"

# Output Excel
OUTPUT_FILE = Path(__file__).parent / "output" / "step_4" / "cao_step_4.xlsx"


def write_df_to_worksheet(worksheet, df, workbook, bg_type):
    # Professional dark blue header format
    header_format = workbook.add_format({
        'bold': True,
        'text_wrap': False,
        'valign': 'vcenter',
        'align': 'left',
        'bg_color': '#1F497D',      # Navy Blue
        'font_color': '#FFFFFF',    # White text
        'border': 1,
        'border_color': '#1F497D',
        'font_name': 'Calibri',
        'font_size': 11
    })
    
    # White background with standard light gray border lines
    border_format_white = workbook.add_format({
        'bg_color': '#FFFFFF',
        'border': 1,
        'border_color': '#D9D9D9',  # Standard Excel light gray gridlines
        'font_name': 'Calibri',
        'font_size': 11,
        'valign': 'vcenter'
    })
    
    # Soft light blue-gray background with light gray border lines
    border_format_shaded = workbook.add_format({
        'bg_color': '#F2F5F9',      # Alternate shading color
        'border': 1,
        'border_color': '#D9D9D9',
        'font_name': 'Calibri',
        'font_size': 11,
        'valign': 'vcenter'
    })
    
    # Custom conditional formats for TYPE column on ATTRIBUTE-MAPPING sheet
    green_format = workbook.add_format({
        'bg_color': '#C6EFCE',      # Medium Green background
        'font_color': '#006100',    # Dark Green text
        'border': 1,
        'border_color': '#D9D9D9',
        'font_name': 'Calibri',
        'font_size': 11,
        'valign': 'vcenter'
    })
    
    yellow_format = workbook.add_format({
        'bg_color': '#FFEB9C',      # Medium Yellow background
        'font_color': '#9C6500',    # Dark Yellow text
        'border': 1,
        'border_color': '#D9D9D9',
        'font_name': 'Calibri',
        'font_size': 11,
        'valign': 'vcenter'
    })
    
    red_format = workbook.add_format({
        'bg_color': '#FFC7CE',      # Medium Red background
        'font_color': '#9C0006',    # Dark Red text
        'border': 1,
        'border_color': '#D9D9D9',
        'font_name': 'Calibri',
        'font_size': 11,
        'valign': 'vcenter'
    })
    
    # Write header (row 0) and set row height to 25
    worksheet.set_row(0, 25)
    for col_idx, col_name in enumerate(df.columns):
        worksheet.write(0, col_idx, str(col_name).upper(), header_format)
        
    # Write data (rows 1 to len(df)) and apply row height 22.5 (1.5 times the default 15)
    bg_state = False
    prev_key = None
    
    col_names_upper = [str(c).upper() for c in df.columns]
    category_col_idx = col_names_upper.index("CATEGORY") if "CATEGORY" in col_names_upper else -1
    
    col_key_name = "CANONICAL_ATTRIBUTE" if "CANONICAL_ATTRIBUTE" in col_names_upper else ("ATTRIBUTE" if "ATTRIBUTE" in col_names_upper else "")
    col_key_idx = col_names_upper.index(col_key_name) if col_key_name else -1
    
    fallback_col_name = "ORIGINAL_ATTRIBUTE" if "ORIGINAL_ATTRIBUTE" in col_names_upper else ("ATTRIBUTE" if "ATTRIBUTE" in col_names_upper else "")
    fallback_col_idx = col_names_upper.index(fallback_col_name) if fallback_col_name else -1
    
    for row_idx, row_vals in enumerate(df.itertuples(index=False, name=None)):
        worksheet.set_row(row_idx + 1, 22.5)
        
        # Alternate category-wise, attribute-wise, or row-wise
        if bg_type == "category_wise":
            key = row_vals[category_col_idx] if category_col_idx != -1 else None
            if key != prev_key:
                bg_state = not bg_state
                prev_key = key
        elif bg_type == "product_wise":
            key = row_vals[col_key_idx] if col_key_idx != -1 else None
            if pd.isna(key) or str(key).strip() == "":
                fallback_key = row_vals[fallback_col_idx] if fallback_col_idx != -1 else ""
                key = f"_empty_{fallback_key}"
            if key != prev_key:
                bg_state = not bg_state
                prev_key = key
        elif bg_type == "row_wise":
            bg_state = not bg_state
        else:
            bg_state = False
            
        current_format = border_format_shaded if bg_state else border_format_white
        
        for col_idx, val in enumerate(row_vals):
            col_name = str(df.columns[col_idx]).upper()
            if pd.isna(val):
                val = ""
                
            # Apply custom cell format to TYPE column on ATTRIBUTE-MAPPING sheet
            if worksheet.name == "ATTRIBUTE-MAPPING" and col_name == "TYPE":
                val_str = str(val).upper().strip()
                if val_str in ["GENERAL - YES", "SPECIFIC"]:
                    worksheet.write(row_idx + 1, col_idx, val, green_format)
                elif "REVIEW" in val_str:
                    worksheet.write(row_idx + 1, col_idx, val, yellow_format)
                elif val_str == "IGNORED":
                    worksheet.write(row_idx + 1, col_idx, val, red_format)
                else:
                    worksheet.write(row_idx + 1, col_idx, val, current_format)
            else:
                worksheet.write(row_idx + 1, col_idx, val, current_format)

    # Locked header row (freeze row 1)
    worksheet.freeze_panes(1, 0)
    
    # Set gridlines visible (force Excel gridlines settings)
    worksheet.hide_gridlines(2) # 2 = Show gridlines on screen, hide when printing
    
    # Autofit columns
    for i, col in enumerate(df.columns):
        max_val_len = df[col].astype(str).replace('nan', '').str.len().max()
        max_len = max(max_val_len, len(str(col))) + 3
        worksheet.set_column(i, i, min(max(max_len, 10), 60))


def main():
    if not INPUT_FILE.exists():
        print(f"[ERROR] Step 4 output ({INPUT_FILE.name}) not found. Please run step 4 first.")
        return
    if not INPUT_ATTR_4.exists():
        print(f"[ERROR] Step 4 output ({INPUT_ATTR_4.name}) not found. Please run step 4 first.")
        return

    print("Running Step 5 (Excel Spreadsheet Formatting & Generation)...")
    
    # Load original raw data for CAO-ORI (first tab) and for category counts
    print("Loading original raw data (output/step_0/cao.csv) for CAO-ORI...")
    raw_df_path = Path(__file__).parent / "output" / "step_0" / "cao.csv"
    raw_df = pd.read_csv(raw_df_path, encoding="latin1", on_bad_lines="skip")
    
    tab_ori = raw_df.copy()
    tab_ori.columns = [c.upper() for c in tab_ori.columns]
    
    print(f"Loading {INPUT_FILE.name}...")
    df_cao = pd.read_csv(INPUT_FILE)

    # Load manual.csv for type information
    manual_path = Path(__file__).parent / "input" / "manual.csv"
    if not manual_path.exists():
        print(f"[ERROR] Manual mapping file ({manual_path.name}) not found.")
        return
        
    print(f"Loading manual type configurations from {manual_path.name}...")
    manual_df = pd.read_csv(manual_path)
    manual_df["attribute"] = manual_df["attribute"].astype(str).str.strip()
    manual_df["canonical_attribute"] = manual_df["canonical_attribute"].fillna("").astype(str).str.strip()
    manual_df["type"] = manual_df["type"].astype(str).str.strip()
    
    # Create type dictionaries
    orig_to_type = manual_df.set_index("attribute")["type"].to_dict()
    orig_to_canonical = manual_df.set_index("attribute")["canonical_attribute"].to_dict()
    
    # Canonical attribute type resolution
    canonical_to_type = {}
    for canon in manual_df["canonical_attribute"].unique():
        if not canon:
            continue
        # Check if there is an exact match in attribute column
        exact = manual_df[manual_df["attribute"] == canon]
        if not exact.empty:
            canonical_to_type[canon] = exact["type"].values[0]
        else:
            # Check if there's any GENERAL - YES raw attribute mapping to it
            subset = manual_df[manual_df["canonical_attribute"] == canon]
            general = subset[subset["type"] == "GENERAL - YES"]
            if not general.empty:
                canonical_to_type[canon] = "GENERAL - YES"
            else:
                canonical_to_type[canon] = "SPECIFIC"

    # 1. CATEGORY-ATTRIBUTE-OPTION Tab (retains standard columns)
    tab1 = df_cao.copy()
    tab1.columns = [c.upper() for c in tab1.columns]

    # 2. CATEGORY ATTRIBUTE Tab (now includes TYPE)
    print("Generating CATEGORY ATTRIBUTE tab...")
    grouped2 = df_cao.groupby(["category", "attribute"])
    tab2 = grouped2.agg(
        option_count=("option", "nunique"),
        category_product_count=("category_product_count", "first"),
        attribute_product_count=("option_product_count", "sum")
    ).reset_index()
    tab2["type"] = tab2["attribute"].map(canonical_to_type)
    
    # Reorder
    tab2 = tab2[["category", "attribute", "type", "option_count", "category_product_count", "attribute_product_count"]]
    tab2.columns = [c.upper() for c in tab2.columns]
    tab2 = tab2.sort_values(by=["CATEGORY", "ATTRIBUTE"], ascending=[True, True])

    # 3. ATTRIBUTE-OPTIONS Tab (now includes TYPE)
    print("Generating ATTRIBUTE-OPTIONS tab...")
    attr_global_counts = df_cao.groupby("attribute")["option_product_count"].sum().to_dict()

    grouped3 = df_cao.groupby(["attribute", "option"])
    tab3 = grouped3.agg(
        category_count=("category", "count"),
        option_product_count=("option_product_count", "sum")
    ).reset_index()

    tab3["type"] = tab3["attribute"].map(canonical_to_type)
    tab3["attribute_product_count"] = tab3["attribute"].map(attr_global_counts)
    
    # Reorder
    tab3 = tab3[["attribute", "type", "option", "category_count", "attribute_product_count", "option_product_count"]]
    tab3.columns = [c.upper() for c in tab3.columns]
    tab3 = tab3.sort_values(by=["ATTRIBUTE", "OPTION"], ascending=[True, True])

    # 4. CATEGORY Tab (includes product_count and general/specific attribute counts)
    print("Generating CATEGORY tab...")
    cat_prod_counts = raw_df.groupby("category")["category_product_count"].first().to_dict()
    
    df_cao_with_type = df_cao.copy()
    df_cao_with_type["attr_type"] = df_cao_with_type["attribute"].map(canonical_to_type)
    
    cat_attrs = df_cao_with_type.drop_duplicates(subset=["category", "attribute"])
    
    cat_general_counts = cat_attrs[cat_attrs["attr_type"] == "GENERAL - YES"].groupby("category")["attribute"].nunique().to_dict()
    cat_specific_counts = cat_attrs[cat_attrs["attr_type"] == "SPECIFIC"].groupby("category")["attribute"].nunique().to_dict()
    cat_total_counts = cat_attrs.groupby("category")["attribute"].nunique().to_dict()
    
    categories = sorted(df_cao["category"].unique())
    cat_records = []
    for cat in categories:
        cat_records.append({
            "category": cat,
            "product_count": cat_prod_counts.get(cat, 0),
            "general_attribute_count": cat_general_counts.get(cat, 0),
            "specific_attribute_count": cat_specific_counts.get(cat, 0),
            "attribute_count": cat_total_counts.get(cat, 0)
        })
        
    tab_cat = pd.DataFrame(cat_records)
    tab_cat.columns = [c.upper() for c in tab_cat.columns]
    tab_cat = tab_cat.sort_values(by="CATEGORY", ascending=True)

    # 5. ATTRIBUTE Tab (includes type, option_count, and global product_count)
    print("Generating ATTRIBUTE tab...")
    option_counts = df_cao.groupby("attribute")["option"].nunique().to_dict()
    prod_counts = df_cao.groupby("attribute")["option_product_count"].sum().to_dict()
    
    attr_records = []
    for attr in sorted(df_cao["attribute"].unique()):
        attr_records.append({
            "attribute": attr,
            "type": canonical_to_type.get(attr, "SPECIFIC"),
            "option_count": option_counts.get(attr, 0),
            "product_count": prod_counts.get(attr, 0)
        })
        
    tab_attr = pd.DataFrame(attr_records)
    tab_attr.columns = [c.upper() for c in tab_attr.columns]
    tab_attr = tab_attr.sort_values(by="ATTRIBUTE", ascending=True)

    # 6. ATTRIBUTE-MAPPING Tab (includes TYPE from manual.csv)
    print("Generating ATTRIBUTE-MAPPING tab...")
    attr4_df = pd.read_csv(INPUT_ATTR_4)
    raw_cat_counts = raw_df.groupby("attribute")["category"].nunique().to_dict()
    raw_prod_counts = raw_df.groupby("attribute")["option_product_count"].sum().to_dict()
    
    attr_tracking_records = []
    for _, row in attr4_df.iterrows():
        orig_attr = str(row["attribute"]).strip() if pd.notna(row["attribute"]) else ""
        if not orig_attr:
            continue
            
        move_on = str(row["move_on_attribute"]).strip() if pd.notna(row["move_on_attribute"]) else ""
        
        # Look up type from manual.csv
        attr_type = orig_to_type.get(orig_attr, "")
        
        status = "USED"
        used_status = "No"
        step_name = "Final"
        match_based_on = "No Merge"
        
        if not move_on:
            if attr_type == "REVIEW":
                status = "UNDER-REVIEW"
                used_status = "No"
                step_name = "Review"
                match_based_on = "Needs Review"
            else:
                status = "IGNORED"
                used_status = "No"
                step_name = "Step 1"
                match_based_on = "Manual Excluded Filter"
        else:
            used_status = "Yes"
            if move_on != orig_attr:
                status = "DUPLICATE"
                step_name = "Step 1"
                match_based_on = "Manual Mapping Synonym"
            else:
                status = "USED"
                step_name = "Final"
                match_based_on = "No Merge"
                
        # Classification Attribute: Use the type from manual.csv if available, otherwise "N/A"
        classification_attr = attr_type if attr_type else "N/A"
        
        attr_tracking_records.append({
            "ORIGINAL_ATTRIBUTE": orig_attr,
            "CANONICAL_ATTRIBUTE": move_on,
            "TYPE": attr_type if attr_type else "IGNORED",
            "STATUS": status,
            "USED_STATUS": used_status,
            "CLASSIFICATION_ATTRIBUTE": classification_attr,
            "MATCH_BASED_ON": match_based_on,
            "CATEGORIES_COUNT": raw_cat_counts.get(orig_attr, 0),
            "PRODUCT_COUNT": raw_prod_counts.get(orig_attr, 0),
            "STEP NAME": step_name
        })
        
    tab_mapping = pd.DataFrame(attr_tracking_records)
    
    status_order = {"USED": 0, "DUPLICATE": 1, "UNDER-REVIEW": 2, "IGNORED": 3}
    tab_mapping["_status_order"] = tab_mapping["STATUS"].map(status_order).fillna(4)
    tab_mapping["_sort_canonical"] = tab_mapping["CANONICAL_ATTRIBUTE"].apply(lambda x: x if str(x).strip() != "" else None)
    tab_mapping = tab_mapping.sort_values(
        by=["_sort_canonical", "_status_order", "ORIGINAL_ATTRIBUTE"],
        ascending=[True, True, True],
        na_position='last'
    ).drop(columns=["_status_order", "_sort_canonical"])

    # 7. CA-ORI Tab (includes original category + attribute mappings with TYPE)
    print("Generating CA-ORI tab...")
    tab_ca_ori = raw_df[["category", "attribute"]].dropna().copy()
    tab_ca_ori["category"] = tab_ca_ori["category"].astype(str).str.strip()
    tab_ca_ori["attribute"] = tab_ca_ori["attribute"].astype(str).str.strip()
    tab_ca_ori = tab_ca_ori.drop_duplicates()
    tab_ca_ori.columns = ["CATEGORY", "ATTRIBUTE"]

    # Merge with tab_mapping to retrieve status and mapping fields
    tab_ca_ori = pd.merge(
        tab_ca_ori,
        tab_mapping[["ORIGINAL_ATTRIBUTE", "CANONICAL_ATTRIBUTE", "TYPE", "STATUS", "USED_STATUS", "CLASSIFICATION_ATTRIBUTE", "MATCH_BASED_ON", "CATEGORIES_COUNT", "STEP NAME"]],
        left_on="ATTRIBUTE",
        right_on="ORIGINAL_ATTRIBUTE",
        how="left"
    )
    tab_ca_ori = tab_ca_ori.drop(columns=["ORIGINAL_ATTRIBUTE"])

    # Calculate category + attribute specific product counts from raw_df
    raw_ca_prod_counts = {
        (str(k[0]).strip(), str(k[1]).strip()): v 
        for k, v in raw_df.groupby(["category", "attribute"])["option_product_count"].sum().to_dict().items()
    }
    tab_ca_ori["PRODUCT_COUNT"] = tab_ca_ori.apply(
        lambda r: raw_ca_prod_counts.get((r["CATEGORY"], r["ATTRIBUTE"]), 0),
        axis=1
    )

    ca_ori_cols = [
        "CATEGORY", "ATTRIBUTE", "CANONICAL_ATTRIBUTE", "TYPE", "STATUS", "USED_STATUS",
        "CLASSIFICATION_ATTRIBUTE", "MATCH_BASED_ON", "CATEGORIES_COUNT", "PRODUCT_COUNT", "STEP NAME"
    ]
    tab_ca_ori = tab_ca_ori[ca_ori_cols]
    tab_ca_ori = tab_ca_ori.sort_values(by=["CATEGORY", "ATTRIBUTE"], ascending=[True, True])

    # Writing to Excel using xlsxwriter
    print(f"Writing Excel workbook to {OUTPUT_FILE}...")
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    
    try:
        with pd.ExcelWriter(OUTPUT_FILE, engine='xlsxwriter') as writer:
            workbook = writer.book
            
            # 1. CAO-ORI Sheet
            print("Writing CAO-ORI sheet...")
            worksheet_ori = workbook.add_worksheet("CAO-ORI")
            writer.sheets["CAO-ORI"] = worksheet_ori
            write_df_to_worksheet(worksheet_ori, tab_ori, workbook, bg_type="default")
            
            # 2. CA-ORI Sheet
            print("Writing CA-ORI sheet...")
            worksheet_ca_ori = workbook.add_worksheet("CA-ORI")
            writer.sheets["CA-ORI"] = worksheet_ca_ori
            write_df_to_worksheet(worksheet_ca_ori, tab_ca_ori, workbook, bg_type="category_wise")
            
            # 3. CATEGORY-ATTRIBUTE-OPTION Sheet
            print("Writing CATEGORY-ATTRIBUTE-OPTION sheet...")
            worksheet1 = workbook.add_worksheet("CATEGORY-ATTRIBUTE-OPTION")
            writer.sheets["CATEGORY-ATTRIBUTE-OPTION"] = worksheet1
            write_df_to_worksheet(worksheet1, tab1, workbook, bg_type="default")
            
            # 4. CATEGORY ATTRIBUTE Sheet
            print("Writing CATEGORY ATTRIBUTE sheet...")
            worksheet2 = workbook.add_worksheet("CATEGORY ATTRIBUTE")
            writer.sheets["CATEGORY ATTRIBUTE"] = worksheet2
            write_df_to_worksheet(worksheet2, tab2, workbook, bg_type="category_wise")
            
            # 5. ATTRIBUTE-OPTIONS Sheet
            print("Writing ATTRIBUTE-OPTIONS sheet...")
            worksheet3 = workbook.add_worksheet("ATTRIBUTE-OPTIONS")
            writer.sheets["ATTRIBUTE-OPTIONS"] = worksheet3
            write_df_to_worksheet(worksheet3, tab3, workbook, bg_type="product_wise")
            
            # 6. CATEGORY Sheet
            print("Writing CATEGORY sheet...")
            worksheet4 = workbook.add_worksheet("CATEGORY")
            writer.sheets["CATEGORY"] = worksheet4
            write_df_to_worksheet(worksheet4, tab_cat, workbook, bg_type="row_wise")
            
            # 7. ATTRIBUTE Sheet
            print("Writing ATTRIBUTE sheet...")
            worksheet5 = workbook.add_worksheet("ATTRIBUTE")
            writer.sheets["ATTRIBUTE"] = worksheet5
            write_df_to_worksheet(worksheet5, tab_attr, workbook, bg_type="row_wise")

            # 8. ATTRIBUTE-MAPPING Sheet
            print("Writing ATTRIBUTE-MAPPING sheet...")
            worksheet6 = workbook.add_worksheet("ATTRIBUTE-MAPPING")
            writer.sheets["ATTRIBUTE-MAPPING"] = worksheet6
            write_df_to_worksheet(worksheet6, tab_mapping, workbook, bg_type="product_wise")
            
    except PermissionError as e:
        print(f"\n[ERROR] Permission denied when writing to: {OUTPUT_FILE}")
        print("Please close the file if it is open in Microsoft Excel or another program, then run again.\n")
        raise e

    print(f"Excel workbook created successfully with custom styling at: {OUTPUT_FILE}")
    print("Step 5 Finished.")


if __name__ == "__main__":
    main()
