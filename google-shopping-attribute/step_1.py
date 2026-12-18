import pandas as pd
from pathlib import Path

def save_dataframe_to_csv(df: pd.DataFrame, path: Path, **kwargs):
    try:
        df.to_csv(path, **kwargs)
    except PermissionError as e:
        print(f"\n[ERROR] Permission denied when writing to: {path}")
        print("Please close the file if it is open in Microsoft Excel or another program, then run again.\n")
        raise e

# Inputs
INPUT_FILE = Path(__file__).parent / "output" / "step_0" / "cao.csv"
INPUT_MANUAL = Path(__file__).parent / "input" / "manual.csv"

# Outputs
OUTPUT_FILE = Path(__file__).parent / "output" / "step_1" / "option.csv"
OUTPUT_FILE_DIM_ATTR = Path(__file__).parent / "output" / "step_1" / "dimension-attribute.csv"
OUTPUT_FILE_CAO_STEP_1 = Path(__file__).parent / "output" / "step_1" / "cao_step_1.csv"
OUTPUT_FILE_ATTR_1 = Path(__file__).parent / "output" / "step_1" / "attribute-1.csv"

def main():
    print("Running Step 1 (Manual Mapping & Filtering)...")
    
    # 1. Ensure outputs directory exists
    OUTPUT_FILE_CAO_STEP_1.parent.mkdir(parents=True, exist_ok=True)
    
    if not INPUT_FILE.exists():
        print(f"[ERROR] Step 0 output ({INPUT_FILE.name}) not found. Please run step 0 first.")
        return
    if not INPUT_MANUAL.exists():
        print(f"[ERROR] Manual mapping file ({INPUT_MANUAL.name}) not found.")
        return

    # 2. Load manual.csv mapping
    print(f"Loading manual mapping from {INPUT_MANUAL.name}...")
    manual_df = pd.read_csv(INPUT_MANUAL)
    manual_df["attribute"] = manual_df["attribute"].astype(str).str.strip()
    
    # Clean NaN canonical_attribute values (e.g. for REVIEW type attributes)
    manual_df["canonical_attribute"] = manual_df["canonical_attribute"].fillna("").astype(str).str.strip()
    manual_df["type"] = manual_df["type"].astype(str).str.strip()
    
    # Create mapping dictionaries
    # Only map active attributes (type != REVIEW and canonical_attribute != "")
    active_manual = manual_df[(manual_df["type"] != "REVIEW") & (manual_df["canonical_attribute"] != "")]
    attr_to_canonical = active_manual.set_index("attribute")["canonical_attribute"].to_dict()
    
    # Track the type of all attributes in manual.csv
    attr_types = manual_df.set_index("attribute")["type"].to_dict()
    
    # Load raw CAO data (output from step 0)
    print(f"Loading raw CAO data from {INPUT_FILE.name}...")
    df = pd.read_csv(INPUT_FILE)
    df["attribute_orig"] = df["attribute"].astype(str).str.strip()
    
    # Unique attributes in the raw data
    raw_attrs = sorted(df["attribute_orig"].unique())
    print(f"Found {len(raw_attrs)} unique attributes in raw data.")
    
    # 3. Filter CAO to keep only active attributes listed in manual.csv
    df_filtered = df[df["attribute_orig"].isin(attr_to_canonical.keys())].copy()
    print(f"Filtered CAO data: keeping {df_filtered['attribute_orig'].nunique()} attributes (dropped {len(raw_attrs) - df_filtered['attribute_orig'].nunique()}).")
    
    # Map attribute to its canonical name
    df_filtered["attribute"] = df_filtered["attribute_orig"].map(attr_to_canonical)
    
    # 4. Group and aggregate option counts for merged canonical attributes
    print("Aggregating option counts for consolidated attributes...")
    grouped = df_filtered.groupby(["category", "attribute", "option"]).agg({
        "option_product_count": "sum",
        "category_product_count": "first"
    }).reset_index()
    
    # Calculate new attribute product count for each category + attribute
    attr_counts = grouped.groupby(["category", "attribute"])["option_product_count"].sum().to_dict()
    grouped["attribute_product_count"] = grouped.apply(
        lambda r: attr_counts.get((r["category"], r["attribute"]), r["option_product_count"]),
        axis=1
    )
    
    # Recompute option_share and option_percentile
    grouped["option_share"] = (grouped["option_product_count"] / grouped["attribute_product_count"] * 100).round(2)
    grouped["option_percentile"] = (
        grouped.groupby(["category", "attribute"])["option_product_count"]
        .rank(method="min", pct=True) * 100
    ).round(2)
    
    # Sort for predictability
    grouped = grouped.sort_values(by=["category", "attribute", "option_percentile", "option"], ascending=[True, True, False, True])
    
    # Rearrange columns to standard format
    final_cols = [
        "category", "attribute", "option", 
        "category_product_count", "attribute_product_count", "option_product_count", 
        "option_percentile", "option_share"
    ]
    grouped = grouped[final_cols]
    
    # Save the filtered and mapped cao_step_1.csv
    save_dataframe_to_csv(grouped, OUTPUT_FILE_CAO_STEP_1, index=False)
    print(f"Created cao_step_1.csv with {len(grouped)} rows.")
    
    # 5. Generate attribute-1.csv tracking the status and mapping of all raw attributes
    print("Generating standardized attribute-1.csv...")
    attr_records = []
    for raw_attr in raw_attrs:
        if raw_attr in attr_types:
            a_type = attr_types[raw_attr]
            if a_type == "REVIEW":
                attr_records.append({
                    "attribute": raw_attr,
                    "single_option": "No",
                    "status_reason": "Under Review: Needs manual mapping",
                    "move_on_attribute": ""
                })
            else:
                canonical = attr_to_canonical.get(raw_attr, "")
                if raw_attr == canonical:
                    status_reason = "Active: Retained for final report"
                else:
                    status_reason = f"Merged: Consolidated to synonym representative -> {canonical}"
                attr_records.append({
                    "attribute": raw_attr,
                    "single_option": "No",
                    "status_reason": status_reason,
                    "move_on_attribute": canonical
                })
        else:
            attr_records.append({
                "attribute": raw_attr,
                "single_option": "No",
                "status_reason": "Dropped: Excluded (not in manual.csv)",
                "move_on_attribute": ""
            })
            
    attr_df = pd.DataFrame(attr_records)
    save_dataframe_to_csv(attr_df, OUTPUT_FILE_ATTR_1, index=False)
    print(f"Created attribute-1.csv with {len(attr_df)} entries.")
    
    # 6. Create dummy / empty helper files to prevent downstream pipeline script errors
    dim_df = pd.DataFrame(columns=["attribute", "dimension_type", "reason"])
    save_dataframe_to_csv(dim_df, OUTPUT_FILE_DIM_ATTR, index=False)
    
    opt_df = pd.DataFrame(columns=["canonical_option", "aliases", "alias_count", "attribute_count", "attributes"])
    save_dataframe_to_csv(opt_df, OUTPUT_FILE, index=False)
    
    print("Step 1 Finished.")

if __name__ == "__main__":
    main()
