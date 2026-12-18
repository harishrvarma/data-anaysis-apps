import sys
import select
import pandas as pd
import glob
import os
import re
from dimension_cleaner import extract_dimension, round1
from swap_issue_detector import detect_swaps, SWAP_COLS, is_close
from datetime import datetime
import xlsxwriter

ROUND_DIFF_THRESHOLD = 1

LIVE_DTYPES = {
    "web_id": str, "brand": str, "edi_part_sku": str,
    "product_id": str, "brand_id": str, "quantity": str,
    "height": str, "width": str, "depth": str
}

MATCH_DTYPES = {
    "brand": str, "identifier": str, "mpn": str, "part_number": str,
    "system_web_id": str, "system_mpn": str, "system_part_number": str,
    "brand_id": str, "system_product_id": str, "visibility": str
}

MFR_DTYPES = {
    "identifier": str, "brand": str, "sku": str, "mpn": str,
    "part_number": str, "carton_part_number": str, "filename": str,
    "total_no_of_cartons": str, "carton_quantity": str,
    "carton_height": str, "carton_width": str, "carton_length": str
}

def _ask_regenerate(filename, timeout=5):
    print(f"'{filename}' already exists. Regenerate? (y/N) ", end="", flush=True)
    if sys.platform == "win32":
        import msvcrt, time
        start = time.time()
        response = ""
        while time.time() - start < timeout:
            if msvcrt.kbhit():
                ch = msvcrt.getwche()
                if ch in ("\r", "\n"):
                    print()
                    break
                response += ch
        else:
            print("(timeout)")
    else:
        ready, _, _ = select.select([sys.stdin], [], [], timeout)
        response = sys.stdin.readline().strip() if ready else ""
        if not ready:
            print("(timeout)")
    return response.strip().lower() == "y"


def merge_csv_files(regenerate=False):
    input_folder = os.path.join(os.path.dirname(__file__), "input", "csv")
    output_file = os.path.join(os.path.dirname(__file__), "input", "mfr-items.csv")

    if not os.path.exists(input_folder):
        print(f"Input folder not found: {input_folder}")
        return False

    if os.path.exists(output_file):
        if not regenerate:
            print("Skipping mfr-items.csv generation.")
            return False
        os.remove(output_file)

    csv_files = glob.glob(os.path.join(input_folder, "*.csv"))
    print(f"Looking for CSV files in: {input_folder}")

    if not csv_files:
        print("No CSV files found. Please add CSV files to the 'csv' folder.")
        return False

    merged = pd.concat(
        [pd.read_csv(f, dtype={"brand": str}).assign(filename=os.path.basename(f)) for f in csv_files],
        ignore_index=True
    )

    merged.to_csv(output_file, index=False)
    print(f"Merged {len(csv_files)} files into '{output_file}'")
    return True


def read_live(path):
    if not os.path.exists(path):
        print(f"Input file not found: {path}")
        return pd.DataFrame()
    return pd.read_csv(path, dtype=LIVE_DTYPES, low_memory=False)

def read_match(path):
    if not os.path.exists(path):
        print(f"Input file not found: {path}")
        return pd.DataFrame()
    return pd.read_csv(path, dtype=MATCH_DTYPES, low_memory=False)

def read_mfr(path):
    if not os.path.exists(path):
        print(f"Input file not found: {path}")
        return pd.DataFrame()
    return pd.read_csv(path, dtype=MFR_DTYPES, low_memory=False)

def read_intermediate(path):
    if not os.path.exists(path):
        print(f"Input file not found: {path}")
        return pd.DataFrame()
    try:
        return pd.read_csv(path, dtype={"brand": str}, low_memory=False)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()

def _read_allow_brands():
    allow_file = os.path.join(os.path.dirname(__file__), "input", "allow_brands.csv")
    if not os.path.exists(allow_file):
        print(f"Input file not found: {allow_file}")
        return pd.DataFrame()
    return pd.read_csv(allow_file, dtype={"brand": str}, low_memory=False)


def safe_folder_name(brand):
    """Sanitize brand name for use as a folder name."""
    name = str(brand).strip().rstrip(". ").replace("/", "-").replace("\\", "-")
    name = name.replace("..", "")
    return name


def all_allowed_brands():
    df = _read_allow_brands()
    allowed = df[df["allow"].astype(str).str.strip().str.lower() == "yes"]
    return [
        {"brand": row["brand"], "folder": safe_folder_name(str(row["folder"]))}
        for _, row in allowed.iterrows()
    ]


def allow_brands():
    df = _read_allow_brands()
    allowed = df[
        (df["allow"].astype(str).str.strip().str.lower() == "yes") &
        (df.get("has_seperate_xls", pd.Series("No", index=df.index)).astype(str).str.strip().str.lower() != "yes")
    ]
    return [
        {"brand": row["brand"], "folder": safe_folder_name(str(row["folder"]))}
        for _, row in allowed.iterrows()
    ]


def mark_brand_executed(brand):
    allow_file = os.path.join(os.path.dirname(__file__), "input", "allow_brands.csv")
    df = _read_allow_brands()
    if "has_seperate_xls" not in df.columns:
        df["has_seperate_xls"] = "No"
    df.loc[df["brand"] == brand, "has_seperate_xls"] = "Yes"
    try:
        df.to_csv(allow_file, index=False)
    except PermissionError:
        print(f"Warning: Could not update execution status for '{brand}' — allow_brands.csv is open in another program. Please close it and update manually.")


def brand_wise_files():
    base = os.path.dirname(__file__)
    match_file = os.path.join(base, "input", "match-items.csv")
    live_file = os.path.join(base, "input", "live-items.csv")
    mfr_file = os.path.join(base, "input", "mfr-items.csv")

    if not os.path.exists(mfr_file):
        print("mfr-items.csv not found. Skipping brand-wise file generation.")
        return

    print("Regenerating brand-wise mfr-items.csv files...")

    match_df = read_match(match_file)
    live_df = read_live(live_file)
    mfr_df = read_mfr(mfr_file)

    brands = match_df["brand"].dropna().unique()
    allowed = all_allowed_brands()
    allowed_map = {e["brand"]: e["folder"] for e in allowed}
    brands = [b for b in brands if b in allowed_map]

    created_folders = set()
    for brand in brands:
        parent_folder = allowed_map[brand]
        parent_path = os.path.join(base, "output", parent_folder)
        if parent_folder not in created_folders:
            os.makedirs(parent_path, exist_ok=True)
            created_folders.add(parent_folder)

        brand_folder = os.path.join(parent_path, safe_folder_name(brand))
        os.makedirs(brand_folder, exist_ok=True)

        match_df[match_df["brand"] == brand].to_csv(os.path.join(brand_folder, "match-items.csv"), index=False)
        live_df[live_df["brand"].astype(str).str.strip().str.lower() == str(brand).strip().lower()].to_csv(os.path.join(brand_folder, "live-items.csv"), index=False)
        mfr_df[mfr_df["brand"].astype(str).str.strip().str.lower() == str(brand).strip().lower()].to_csv(os.path.join(brand_folder, "mfr-items.csv"), index=False)

    print(f"Brand-wise files created for {len(brands)} brands")


def filter_carton_dimensions(folder):
    input_file = os.path.join(folder, "mfr-items.csv")
    output_file = os.path.join(folder, "mfr-items-v1.csv")

    if os.path.exists(output_file):
        os.remove(output_file)

    df = read_intermediate(input_file)
    if df.empty:
        df.to_csv(output_file, index=False)
        print(f"[{os.path.basename(folder)}] mfr-items-v1.csv saved (empty)")
        return

    dim_cols = [c for c in ["carton_height", "carton_width", "carton_length"] if c in df.columns]
    cpn_col = "carton_part_number" if "carton_part_number" in df.columns else None
    mpn_col = "mpn" if "mpn" in df.columns else None
    
    if not dim_cols:
        df.to_csv(output_file, index=False)
        print(f"[{os.path.basename(folder)}] mfr-items-v1.csv saved (no dimension columns)")
        return

    # Check if dimensions are empty
    dims_empty = df[dim_cols].apply(lambda col: col.fillna("").astype(str).str.strip().isin(["", "0", "0.0"])).all(axis=1)
    
    # Check if carton_part_number is empty
    cpn_empty = df[cpn_col].fillna("").astype(str).str.strip().isin(["", "0", "0.0"]) if cpn_col else pd.Series(True, index=df.index)
    
    # RULE 1: Remove rows where BOTH dimensions AND carton_part_number are missing
    mask_rule1 = dims_empty & cpn_empty
    
    # RULE 2: For duplicate carton_part_numbers (or mpn which will become carton_part_number),
    # remove rows without dimensions if other rows with same identifier+mpn have dimensions
    mask_rule2 = pd.Series(False, index=df.index)
    
    if mpn_col:
        # Group by identifier and mpn (since mpn will be used to fill carton_part_number)
        for (identifier, mpn), group in df.groupby(["identifier", mpn_col], dropna=False):
            # Skip if mpn is empty
            if pd.isna(mpn) or str(mpn).strip() in ("", "0", "0.0"):
                continue
            
            # Check which rows in this group have dimensions
            group_dims_empty = group[dim_cols].apply(lambda col: col.fillna("").astype(str).str.strip().isin(["", "0", "0.0"])).all(axis=1)
            
            # If at least one row has dimensions (i.e., not all rows have empty dimensions)
            if not group_dims_empty.all():
                # Mark rows WITHOUT dimensions for removal
                rows_without_dims = group[group_dims_empty].index
                mask_rule2.loc[rows_without_dims] = True
    
    # Combine both rules: remove rows that match either rule
    final_mask = mask_rule1 | mask_rule2
    filtered = df[~final_mask]
    
    removed_rule1 = mask_rule1.sum()
    removed_rule2 = mask_rule2.sum()
    total_removed = final_mask.sum()

    filtered.to_csv(output_file, index=False)
    print(f"[{os.path.basename(folder)}] mfr-items-v1.csv saved ({len(filtered)} rows kept, {total_removed} removed: {removed_rule1} missing both, {removed_rule2} duplicate mpn without dims)")


def fill_carton_part_number(folder):
    input_file = os.path.join(folder, "mfr-items-v1.csv")
    output_file = os.path.join(folder, "mfr-items-v2.csv")

    if os.path.exists(output_file):
        os.remove(output_file)

    df = read_intermediate(input_file)
    if df.empty:
        df.to_csv(output_file, index=False)
        print(f"[{os.path.basename(folder)}] mfr-items-v2.csv saved (empty)")
        return

    empty_mask = df["carton_part_number"].isna() | (df["carton_part_number"].astype(str).str.strip() == "")

    df["carton_part_number"] = df["carton_part_number"].astype(object)
    df["mpn"] = df["mpn"].astype(object)
    df.loc[empty_mask, "carton_part_number"] = df.loc[empty_mask, "mpn"]
    df["carton_part_number_added"] = ""
    df.loc[empty_mask, "carton_part_number_added"] = "Yes"

    df.to_csv(output_file, index=False)
    print(f"[{os.path.basename(folder)}] mfr-items-v2.csv Filled carton_part_number from mpn for {empty_mask.sum()} rows")

def fill_carton_dimensions_child(folder):
    input_file = os.path.join(folder, "mfr-items-v2.csv")
    output_file = os.path.join(folder, "mfr-items-v3.csv")

    if os.path.exists(output_file):
        os.remove(output_file)

    df = read_intermediate(input_file)
    if df.empty:
        df.to_csv(output_file, index=False)
        print(f"[{os.path.basename(folder)}] mfr-items-v3.csv saved (empty)")
        return

    dim_cols = ["carton_height", "carton_width", "carton_length"]
    if "carton_part_number" not in df.columns or not all(c in df.columns for c in dim_cols):
        df.to_csv(output_file, index=False)
        print(f"[{os.path.basename(folder)}] mfr-items-v3.csv saved (missing required columns)")
        return

    def _is_empty(val):
        return pd.isna(val) or str(val).strip() in ("", "0", "0.0")

    def _dims_empty(row):
        return all(_is_empty(row[c]) for c in dim_cols)

    # Build lookup: carton_part_number -> dims, only from rows that have dimensions
    has_dims_mask = ~df.apply(_dims_empty, axis=1)
    has_valid_cpn_mask = df["carton_part_number"].apply(lambda v: not _is_empty(v))
    dim_lookup = (
        df[has_dims_mask & has_valid_cpn_mask]
        .drop_duplicates(subset=["carton_part_number"])
        .set_index("carton_part_number")[dim_cols]
    )

    filled = 0
    for idx, row in df.iterrows():
        if _is_empty(row["carton_part_number"]):
            continue
        if not _dims_empty(row):
            continue
        cpn = str(row["carton_part_number"]).strip()
        if cpn in dim_lookup.index:
            for col in dim_cols:
                df.at[idx, col] = dim_lookup.at[cpn, col]
            filled += 1

    df.to_csv(output_file, index=False)
    print(f"[{os.path.basename(folder)}] mfr-items-v3.csv saved ({filled} rows filled from matching carton_part_number)")

    

def aggregate_carton_quantity(folder):
    input_file = os.path.join(folder, "mfr-items-v3.csv")
    output_file = os.path.join(folder, "mfr-items-v4.csv")

    if os.path.exists(output_file):
        os.remove(output_file)

    df = read_intermediate(input_file)
    if df.empty:
        df.to_csv(output_file, index=False)
        print(f"[{os.path.basename(folder)}] mfr-items-v4.csv saved (empty, no input rows)")
        return

    # Group by identifier, brand, carton_part_number AND dimensions
    # This ensures rows with same part number but different dimensions are kept separate
    group_cols = [c for c in ["identifier", "brand", "carton_part_number", "carton_height", "carton_width", "carton_length"] if c in df.columns]
    
    # Count occurrences for each unique combination
    counts = df.groupby(group_cols, dropna=False).size().rename("carton_quantity")
    
    # Get first row for each group
    df_grouped = df.groupby(group_cols, dropna=False).first().reset_index()
    
    # Remove old carton_quantity if exists
    if "carton_quantity" in df_grouped.columns:
        df_grouped.drop(columns=["carton_quantity"], inplace=True)
    
    # Merge with counts
    df_final = df_grouped.merge(counts, on=group_cols, how="left")

    df_final.to_csv(output_file, index=False)
    print(f"[{os.path.basename(folder)}] mfr-items-v4.csv saved with carton_quantity counts ({len(df_final)} rows)")


def match_live_items(folder):
    match_file = os.path.join(folder, "match-items.csv")
    live_file = os.path.join(folder, "live-items.csv")
    output_file = os.path.join(folder, "match-items-v2.csv")

    if os.path.exists(output_file):
        os.remove(output_file)

    match_df = read_match(match_file)
    live_df = read_live(live_file)

    if match_df.empty:
        match_df.to_csv(output_file, index=False)
        print(f"[{os.path.basename(folder)}] match-items-v2.csv saved (empty)")
        return

    match_df["_key"] = match_df["brand_id"].astype(str).str.strip().str.lower() + "+" + match_df["system_product_id"].astype(str).str.strip().str.lower()

    if live_df.empty:
        live_subset = pd.DataFrame(columns=["_key", "quantity", "edi_part_sku", "height", "width", "depth"])
    else:
        live_df["_key"] = live_df["brand_id"].astype(str).str.strip().str.lower() + "+" + live_df["product_id"].astype(str).str.strip().str.lower()
        live_subset = live_df[["_key", "quantity", "edi_part_sku", "height", "width", "depth"]]

    merged = match_df.merge(live_subset, on="_key", how="left")
    merged.drop(columns=["_key"], inplace=True)

    merged.to_csv(output_file, index=False)
    print(f"[{os.path.basename(folder)}] match-items-v2.csv saved with {len(merged)} rows")


def match_mfr_items(folder):
    input_file = os.path.join(folder, "match-items-v2.csv")
    mfr_file = os.path.join(folder, "mfr-items-v4.csv")
    output_file = os.path.join(folder, "match-items-v3.csv")

    if os.path.exists(output_file):
        os.remove(output_file)

    match_df = read_intermediate(input_file)
    mfr_df = read_intermediate(mfr_file)

    if match_df.empty:
        match_df.to_csv(output_file, index=False)
        print(f"[{os.path.basename(folder)}] match-items-v3.csv saved (empty match input)")
        return

    if mfr_df.empty or "brand" not in mfr_df.columns or "identifier" not in mfr_df.columns:
        match_df.to_csv(output_file, index=False)
        print(f"[{os.path.basename(folder)}] match-items-v3.csv saved (no mfr data, {len(match_df)} rows)")
        return

    match_df["_key"] = match_df["brand"].astype(str).str.strip().str.lower() + "+" + match_df["identifier"].astype(str).str.strip().str.lower()
    mfr_df["_key"] = mfr_df["brand"].astype(str).str.strip().str.lower() + "+" + mfr_df["identifier"].astype(str).str.strip().str.lower()

    mfr_subset = mfr_df[["_key", "carton_quantity", "carton_part_number", "carton_height", "carton_width", "carton_length"] + (["carton_part_number_added"] if "carton_part_number_added" in mfr_df.columns else [])]

    results = []
    for key, match_group in match_df.groupby("_key", sort=False):
        mfr_group = mfr_subset[mfr_subset["_key"] == key].reset_index(drop=True)
        match_group = match_group.reset_index(drop=True)

        if mfr_group.empty:
            results.append(match_group)
            continue

        # Determine how many rows we need
        num_match_rows = len(match_group)
        num_mfr_rows = len(mfr_group)
        
        # Case 1: Equal rows - Simple 1:1 mapping
        if num_match_rows == num_mfr_rows:
            match_expanded = match_group.copy()
            mfr_expanded = mfr_group.copy()
        # Case 2: More MFR rows - Duplicate match rows to accommodate all MFR rows
        elif num_mfr_rows > num_match_rows:
            # Repeat match rows to cover all MFR rows
            repeats_needed = (num_mfr_rows + num_match_rows - 1) // num_match_rows
            match_expanded = pd.concat([match_group] * repeats_needed, ignore_index=True).iloc[:num_mfr_rows].reset_index(drop=True)
            mfr_expanded = mfr_group.copy()
            
            # Mark duplicated live data as None for extra rows beyond original match rows
            live_cols = ["edi_part_sku", "height", "width", "depth"]
            for col in live_cols:
                if col in match_expanded.columns:
                    match_expanded[col] = match_expanded[col].astype(object)
                    match_expanded.loc[num_match_rows:, col] = None
        # Case 3: More match rows - Pad MFR with None values
        else:
            match_expanded = match_group.copy()
            mfr_expanded = mfr_group.reindex(range(num_match_rows)).reset_index(drop=True)

        # Assign MFR columns to match data
        mfr_cols = ["carton_quantity", "carton_part_number", "carton_height", "carton_width", "carton_length"]
        if "carton_part_number_added" in mfr_expanded.columns:
            mfr_cols.append("carton_part_number_added")

        for col in mfr_cols:
            if col in mfr_expanded.columns:
                match_expanded[col] = mfr_expanded[col].values

        results.append(match_expanded)

    final = pd.concat(results, ignore_index=True)
    final.drop(columns=["_key"], inplace=True)

    final.to_csv(output_file, index=False)
    print(f"[{os.path.basename(folder)}] match-items-v3.csv saved with {len(final)} rows")


def exchange_carton_by_edi_and_dimension(folder):
    input_file = os.path.join(folder, "match-items-v3.csv")
    output_file = os.path.join(folder, "match-items-v4.csv")

    if os.path.exists(output_file):
        os.remove(output_file)

    df = read_intermediate(input_file)

    if df.empty or "carton_part_number" not in df.columns or "edi_part_sku" not in df.columns or "carton_height" not in df.columns or "height" not in df.columns:
        df.to_csv(output_file, index=False)
        print(f"[{os.path.basename(folder)}] match-items-v4.csv saved (skipped exchange, missing columns)")
        return

    carton_cols = ["carton_quantity", "carton_part_number", "carton_height", "carton_width", "carton_length"]
    if "carton_part_number_added" in df.columns:
        carton_cols.append("carton_part_number_added")

    df["exchange_type"] = ""

    for _, group in df.groupby(["brand", "identifier"], sort=False):
        indices = group.index.tolist()
        locked = set()  # track locked indices (both matched i and swapped j)

        for i in indices:
            if i in locked:
                continue

            edi = str(df.at[i, "edi_part_sku"]).strip().lower()
            if not edi or edi == "nan":
                continue

            h = extract_dimension(df.at[i, "height"])
            w = extract_dimension(df.at[i, "width"])
            d = extract_dimension(df.at[i, "depth"])

            if h is None:
                continue

            exact_match_j = None
            threshold_match_j = None

            # Pass 1: check all rows for exact dimension match
            for j in indices:
                cpn = str(df.at[j, "carton_part_number"]).strip().lower()
                if edi != cpn:
                    continue
                ch = extract_dimension(df.at[j, "carton_height"])
                cw = extract_dimension(df.at[j, "carton_width"])
                cl = extract_dimension(df.at[j, "carton_length"])
                if ch is None:
                    continue
                if h == ch and w == cw and d == cl:
                    exact_match_j = j
                    break

            # Pass 2: only if no exact match, check all rows with threshold
            if exact_match_j is None:
                for j in indices:
                    cpn = str(df.at[j, "carton_part_number"]).strip().lower()
                    if edi != cpn:
                        continue
                    ch = extract_dimension(df.at[j, "carton_height"])
                    cw = extract_dimension(df.at[j, "carton_width"])
                    cl = extract_dimension(df.at[j, "carton_length"])
                    if ch is None:
                        continue
                    if is_close(h, ch, ROUND_DIFF_THRESHOLD) and is_close(w, cw, ROUND_DIFF_THRESHOLD) and is_close(d, cl, ROUND_DIFF_THRESHOLD):
                        threshold_match_j = j
                        break

            if exact_match_j is not None:
                j = exact_match_j
                exchange_label = "part_number_and_dimension"
            elif threshold_match_j is not None:
                j = threshold_match_j
                exchange_label = "part_number_and_threshold_dimension"
            else:
                continue

            if i != j:
                for col in carton_cols:
                    if col in df.columns:
                        df.at[i, col], df.at[j, col] = df.at[j, col], df.at[i, col]
            df.at[i, "exchange_type"] = exchange_label
            locked.add(i)

    df.to_csv(output_file, index=False)
    print(f"[{os.path.basename(folder)}] match-items-v4.csv saved with {len(df)} rows")


def exchange_carton_by_dimension(folder):
    input_file = os.path.join(folder, "match-items-v4.csv")
    output_file = os.path.join(folder, "match-items-v5.csv")

    if os.path.exists(output_file):
        os.remove(output_file)

    df = read_intermediate(input_file)

    if df.empty or "carton_height" not in df.columns or "height" not in df.columns:
        df.to_csv(output_file, index=False)
        print(f"[{os.path.basename(folder)}] match-items-v5.csv saved (skipped exchange, missing columns)")
        return

    carton_cols = ["carton_quantity", "carton_part_number", "carton_height", "carton_width", "carton_length"]
    if "carton_part_number_added" in df.columns:
        carton_cols.append("carton_part_number_added")

    df["exchange_type"] = df["exchange_type"].astype(object) if "exchange_type" in df.columns else ""
    df["exchange_type"] = df["exchange_type"].fillna("").astype(object)

    for _, group in df.groupby(["brand", "identifier"], sort=False):
        indices = group.index.tolist()
        locked = set()

        for i in indices:
            if i in locked:
                continue
            exc = str(df.at[i, "exchange_type"]).strip().lower()
            if exc and exc != "nan":
                continue

            h = extract_dimension(df.at[i, "height"])
            w = extract_dimension(df.at[i, "width"])
            d = extract_dimension(df.at[i, "depth"])

            if h is None:
                continue

            exact_match_j = None
            threshold_match_j = None

            # Pass 1: check all rows for exact dimension match
            for j in indices:
                exc_j = str(df.at[j, "exchange_type"]).strip().lower()
                if exc_j and exc_j != "nan":
                    continue
                ch = extract_dimension(df.at[j, "carton_height"])
                cw = extract_dimension(df.at[j, "carton_width"])
                cl = extract_dimension(df.at[j, "carton_length"])
                if ch is None:
                    continue
                if h == ch and w == cw and d == cl:
                    exact_match_j = j
                    break

            # Pass 2: only if no exact match, check all rows with threshold
            if exact_match_j is None:
                for j in indices:
                    exc_j = str(df.at[j, "exchange_type"]).strip().lower()
                    if exc_j and exc_j != "nan":
                        continue
                    ch = extract_dimension(df.at[j, "carton_height"])
                    cw = extract_dimension(df.at[j, "carton_width"])
                    cl = extract_dimension(df.at[j, "carton_length"])
                    if ch is None:
                        continue
                    if is_close(h, ch, ROUND_DIFF_THRESHOLD) and is_close(w, cw, ROUND_DIFF_THRESHOLD) and is_close(d, cl, ROUND_DIFF_THRESHOLD):
                        threshold_match_j = j
                        break

            if exact_match_j is not None:
                j = exact_match_j
                exchange_label = "dimension"
            elif threshold_match_j is not None:
                j = threshold_match_j
                exchange_label = "threshold_dimension"
            else:
                continue

            if i != j:
                for col in carton_cols:
                    if col in df.columns:
                        df.at[i, col], df.at[j, col] = df.at[j, col], df.at[i, col]
            df.at[i, "exchange_type"] = exchange_label
            locked.add(i)

    df.to_csv(output_file, index=False)
    print(f"[{os.path.basename(folder)}] match-items-v5.csv saved with {len(df)} rows")



def exchange_carton_by_edi(folder):
    input_file = os.path.join(folder, "match-items-v5.csv")
    output_file = os.path.join(folder, "match-items-v6.csv")

    if os.path.exists(output_file):
        os.remove(output_file)

    df = read_intermediate(input_file)

    if df.empty or "carton_part_number" not in df.columns or "edi_part_sku" not in df.columns:
        df.to_csv(output_file, index=False)
        print(f"[{os.path.basename(folder)}] match-items-v6.csv saved (skipped exchange, missing columns)")
        return

    carton_cols = ["carton_quantity", "carton_part_number", "carton_height", "carton_width", "carton_length", "carton_part_number_added"]
    df["exchange_type"] = df["exchange_type"].astype(object) if "exchange_type" in df.columns else ""
    df["exchange_type"] = df["exchange_type"].fillna("").astype(object)

    for _, group in df.groupby(["brand", "identifier"], sort=False):
        indices = group.index.tolist()
        locked = set()

        for i in indices:
            if i in locked:
                continue
            exc = str(df.at[i, "exchange_type"]).strip().lower()
            if exc and exc != "nan":
                continue

            edi = str(df.at[i, "edi_part_sku"]).strip().lower()
            if not edi or edi == "nan":
                continue

            for j in indices:
                exc_j = str(df.at[j, "exchange_type"]).strip().lower()
                if exc_j and exc_j != "nan":
                    continue

                cpn = str(df.at[j, "carton_part_number"]).strip().lower()
                if edi == cpn:
                    if i != j:
                        for col in carton_cols:
                            if col in df.columns:
                                df.at[i, col], df.at[j, col] = df.at[j, col], df.at[i, col]
                    df.at[i, "exchange_type"] = "part_number"
                    locked.add(i)
                    break

    df.to_csv(output_file, index=False)
    print(f"[{os.path.basename(folder)}] match-items-v6.csv saved with {len(df)} rows")



def exchange_carton_by_dimension_partially(folder):
    input_file = os.path.join(folder, "match-items-v6.csv")
    output_file = os.path.join(folder, "match-items-v7.csv")

    if os.path.exists(output_file):
        os.remove(output_file)

    df = read_intermediate(input_file)

    if df.empty or "carton_height" not in df.columns or "height" not in df.columns:
        df.to_csv(output_file, index=False)
        print(f"[{os.path.basename(folder)}] match-items-v7.csv saved (skipped exchange, missing columns)")
        return

    carton_cols = ["carton_quantity", "carton_part_number", "carton_height", "carton_width", "carton_length"]
    if "carton_part_number_added" in df.columns:
        carton_cols.append("carton_part_number_added")

    df["exchange_type"] = df["exchange_type"].astype(object) if "exchange_type" in df.columns else ""
    df["exchange_type"] = df["exchange_type"].fillna("").astype(object)

    for _, group in df.groupby(["brand", "identifier"], sort=False):
        indices = group.index.tolist()
        locked = set()

        for i in indices:
            if i in locked:
                continue
            exc = str(df.at[i, "exchange_type"]).strip().lower()
            if exc and exc != "nan":
                continue

            h = extract_dimension(df.at[i, "height"])
            w = extract_dimension(df.at[i, "width"])
            d = extract_dimension(df.at[i, "depth"])

            if h is None:
                continue

            exact_match_j = None
            threshold_match_j = None

            # Pass 1: check all rows for exact partial dimension match (at least 2 of 3)
            for j in indices:
                if j == i:
                    continue
                exc_j = str(df.at[j, "exchange_type"]).strip().lower()
                if exc_j and exc_j != "nan":
                    continue
                ch = extract_dimension(df.at[j, "carton_height"])
                cw = extract_dimension(df.at[j, "carton_width"])
                cl = extract_dimension(df.at[j, "carton_length"])
                if ch is None:
                    continue
                if h == ch and w == cw and d == cl:
                    exact_match_j = j
                    break

            # Pass 2: only if no exact match, check all rows with threshold
            if exact_match_j is None:
                for j in indices:
                    if j == i:
                        continue
                    exc_j = str(df.at[j, "exchange_type"]).strip().lower()
                    if exc_j and exc_j != "nan":
                        continue
                    ch = extract_dimension(df.at[j, "carton_height"])
                    cw = extract_dimension(df.at[j, "carton_width"])
                    cl = extract_dimension(df.at[j, "carton_length"])
                    if ch is None:
                        continue
                    if is_close(h, ch, ROUND_DIFF_THRESHOLD) and is_close(w, cw, ROUND_DIFF_THRESHOLD) and is_close(d, cl, ROUND_DIFF_THRESHOLD):
                        threshold_match_j = j
                        break

            if exact_match_j is not None:
                j = exact_match_j
                exchange_label = "dimension_partial"
            elif threshold_match_j is not None:
                j = threshold_match_j
                exchange_label = "threshold_dimension_partial"
            else:
                continue

            if i != j:
                for col in carton_cols:
                    if col in df.columns:
                        df.at[i, col], df.at[j, col] = df.at[j, col], df.at[i, col]
            df.at[i, "exchange_type"] = exchange_label
            locked.add(i)

    df.to_csv(output_file, index=False)
    print(f"[{os.path.basename(folder)}] match-items-v7.csv saved with {len(df)} rows")

def compareDimensionData(folder):
    input_file = os.path.join(folder, "match-items-v7.csv")
    output_file = os.path.join(folder, "match-items-v8.csv")

    if os.path.exists(output_file):
        os.remove(output_file)

    df = read_intermediate(input_file)
    if df.empty:
        df.to_csv(output_file, index=False)
        print(f"[{os.path.basename(folder)}] match-items-v8.csv saved (empty)")
        return

    dim_pairs = [
        ("height", "carton_height", "height_issue"),
        ("width", "carton_width", "width_issue"),
        ("depth", "carton_length", "depth_issue"),
    ]

    for live_col, carton_col, issue_col in dim_pairs:
        def check_issue(row, lc=live_col, cc=carton_col):
            live_val = extract_dimension(row.get(lc))
            carton_val = extract_dimension(row.get(cc))

            if live_val is None and carton_val is None:
                return ""

            if live_val is None or carton_val is None:
                return "Yes"

            return "Yes" if not is_close(live_val, carton_val, ROUND_DIFF_THRESHOLD) else ""
        df[issue_col] = df.apply(check_issue, axis=1)

    df.to_csv(output_file, index=False)
    print(f"[{os.path.basename(folder)}] match-items-v8.csv saved with {len(df)} rows")

def dimensionSwapIssue(folder):
    file = os.path.join(folder, "match-items-v8.csv")

    df = read_intermediate(file)
    if df.empty:
        print(f"[{os.path.basename(folder)}] match-items-v8.csv swap issue skipped (empty)")
        return
    df[SWAP_COLS] = ""

    for idx, row in df.iterrows():
        swap_result = detect_swaps(row, ROUND_DIFF_THRESHOLD)
        for col, val in swap_result.items():
            df.at[idx, col] = val

    df.to_csv(file, index=False)
    print(f"[{os.path.basename(folder)}] match-items-v8.csv updated with swap issue columns ({len(df)} rows)")

def matchRowItem(folder):
    input_file = os.path.join(folder, "match-items-v8.csv")
    output_file = os.path.join(folder, "match-items-v9.csv")

    if os.path.exists(output_file):
        os.remove(output_file)

    df = read_intermediate(input_file)
    if df.empty:
        df.to_csv(output_file, index=False)
        print(f"[{os.path.basename(folder)}] match-items-v9.csv saved (empty)")
        return

    issue_cols = ["height_issue", "width_issue", "depth_issue"]
    dim_cols = ["height", "width", "depth", "carton_height", "carton_width", "carton_length"]

    def get_match_row(row):
        all_empty = all(str(row.get(c, "")).strip() in ("", "nan", "0", "0.0") for c in dim_cols)
        if all_empty:
            return "Missing"
        has_issue = any(str(row.get(c, "")).strip() == "Yes" for c in issue_cols)
        return "No" if has_issue else "Yes"

    df["match_row"] = df.apply(get_match_row, axis=1)
    df["match_item"] = ""

    for _, group in df.groupby(["brand", "identifier"], sort=False):
        indices = group.index.tolist()
        values = set(df.at[i, "match_row"] for i in indices)

        if values == {"Yes"}:
            match_item = "Yes"
        elif values == {"No"}:
            match_item = "No"
        elif values == {"Missing"}:
            match_item = "Missing"
        elif "Yes" in values:
            match_item = "Partial"
        else:
            match_item = "No"

        for i in indices:
            df.at[i, "match_item"] = match_item

    df.to_csv(output_file, index=False)
    print(f"[{os.path.basename(folder)}] match-items-v9.csv saved with {len(df)} rows")

def addRowPerItem(folder):
    file = os.path.join(folder, "match-items-v9.csv")

    df = read_intermediate(file)
    if df.empty:
        print(f"[{os.path.basename(folder)}] match-items-v9.csv row_per_item skipped (empty)")
        return

    counts = df.groupby(["brand", "identifier"], sort=False).transform("size")
    df["row_per_item"] = counts

    df.to_csv(file, index=False)
    print(f"[{os.path.basename(folder)}] match-items-v9.csv updated with row_per_item column ({len(df)} rows)")

_FT_IN_PATTERN = re.compile(
    r"^\s*(\d+)\s*(?:ft|feet|')\s*(\d{1,2})?\s*(?:in|inch|inches|\")?\s*$",
    re.IGNORECASE
)

_NUM_PATTERN = re.compile(r"^\d+(?:\.\d+)?$")


def _convert_mfr_to_inches(raw):
    """Convert a raw MFR dimension string to inches. Returns float or None."""
    if raw is None:
        return None

    raw_str = str(raw).strip().lower()
    if not raw_str or raw_str == "nan":
        return None

    match = _FT_IN_PATTERN.match(raw_str)
    if match:
        ft = int(match.group(1))
        inch = int(match.group(2)) if match.group(2) else 0

        if inch >= 12:
            return None
        return round1(ft * 12 + inch)

    if _NUM_PATTERN.match(raw_str):
        if "." not in raw_str:
            return round1(int(raw_str) * 12)
        return round1(float(raw_str) * 12)

    return None


def process_brands():
    allowed = allow_brands()
    allowed_map = {e["brand"]: e["folder"] for e in allowed}

    base = os.path.dirname(__file__)
    output_root = os.path.join(base, "output")

    if not os.path.exists(output_root):
        os.makedirs(output_root, exist_ok=True)

    brand_folders = []
    for parent in os.listdir(output_root):
        parent_path = os.path.join(output_root, parent)
        if os.path.isdir(parent_path):
            for brand_dir in os.listdir(parent_path):
                brand_path = os.path.join(parent_path, brand_dir)
                if os.path.isdir(brand_path):
                    brand_folders.append((brand_path, brand_dir))

    allowed_brand_names = {safe_folder_name(e["brand"]): e["brand"] for e in allowed}
    brand_folders = [(f, allowed_brand_names[bn]) for f, bn in brand_folders if bn in allowed_brand_names]

    # Sort brands in ascending order by brand name
    brand_folders = sorted(brand_folders, key=lambda x: x[1].lower())
    
    total_brands = len(brand_folders)
    print(f"\n{'='*80}")
    print(f"Total brands to process: {total_brands}")
    print(f"{'='*80}")
    print(f"Brands: {', '.join([brand_name for _, brand_name in brand_folders])}")
    print(f"{'='*80}\n")

    for idx, (folder, brand_name) in enumerate(brand_folders, 1):
        print(f"\n{'='*80}")
        print(f"[{idx}/{total_brands}] Processing brand: {brand_name}")
        print(f"{'='*80}")
        filter_carton_dimensions(folder)
        fill_carton_part_number(folder)
        fill_carton_dimensions_child(folder)
        aggregate_carton_quantity(folder)
        match_live_items(folder)
        match_mfr_items(folder)
        exchange_carton_by_edi_and_dimension(folder)
        exchange_carton_by_dimension(folder)
        exchange_carton_by_edi(folder)
        exchange_carton_by_dimension_partially(folder)
        compareDimensionData(folder)
        dimensionSwapIssue(folder)
        matchRowItem(folder)
        addRowPerItem(folder)
        mark_brand_executed(brand_name)
        brand_wise_export_xlsx(brand_name)
        
        print(f"[{idx}/{total_brands}] ✓ Completed: {brand_name}")

def merge_folder_wise_files():
    base = os.path.dirname(__file__)
    output_root = os.path.join(base, "output")

    allowed = all_allowed_brands()

    # Group brands by folder
    folder_groups = {}
    for entry in allowed:
        folder_groups.setdefault(entry["folder"], []).append(entry["brand"])

    for folder_name, brands in folder_groups.items():
        dfs = []
        for brand in brands:
            v8_file = os.path.join(output_root, folder_name, safe_folder_name(brand), "match-items-v9.csv")
            if not os.path.exists(v8_file):
                print(f"[{folder_name}/{safe_folder_name(brand)}] match-items-v9.csv not found, skipping.")
                continue
            dfs.append(pd.read_csv(v8_file, dtype={"brand": str}, low_memory=False))

        if not dfs:
            print(f"[{folder_name}] No match-items-v9.csv files found, skipping.")
            continue

        out_file = os.path.join(output_root, f"{folder_name}.csv")
        if os.path.exists(out_file):
            os.remove(out_file)

        merged = pd.concat(dfs, ignore_index=True)

        col_map = get_col_map()
        for col in col_map:
            if col not in merged.columns:
                merged[col] = ""
        merged = merged[list(col_map.keys())].rename(columns=col_map)

        merged.to_csv(out_file, index=False)
        print(f"[{folder_name}] {folder_name}.csv saved with {len(merged)} rows from {len(dfs)} brands")

def export_brand_wise_summary_xlsx():
    base = os.path.dirname(__file__)
    output_root = os.path.join(base, "output")

    allow_df = _read_allow_brands().fillna("")
    if allow_df.empty:
        return

    brand_stats = {}
    for _, brand_row in allow_df.iterrows():
        if str(brand_row.get("allow", "")).strip().lower() != "yes":
            continue
        brand = str(brand_row["brand"]).strip()
        folder_name = safe_folder_name(str(brand_row["folder"]))
        v9_file = os.path.join(output_root, folder_name, safe_folder_name(brand), "match-items-v9.csv")
        if not os.path.exists(v9_file):
            continue
        df = pd.read_csv(v9_file, dtype={"brand": str}, low_memory=False).fillna("")
        col_map = get_col_map()
        for col in col_map:
            if col not in df.columns:
                df[col] = ""
        df = df[list(col_map.keys())].rename(columns=col_map)
        if "Match Item" not in df.columns or "Identifier" not in df.columns or "Brand" not in df.columns:
            continue
        swap_cols_check = [c for c in ["Height Swapped", "Width Swapped", "Depth Swapped"] if c in df.columns]
        archived_mask = df["Archived"].astype(str).str.strip() == "Yes" if "Archived" in df.columns else pd.Series(False, index=df.index)
        stats = {"total": 0, "matched": 0, "not_matched": 0, "partial": 0, "missing": 0, "archived": 0, "swapped": 0}
        for (_, identifier), group in df.groupby(["Brand", "Identifier"], sort=False):
            mi = str(group["Match Item"].iloc[0]).strip()
            is_arch    = bool(archived_mask.loc[group.index].any())
            is_swapped = bool(swap_cols_check and group[swap_cols_check].apply(lambda col: col.str.strip().str.lower() == "yes").any(axis=None))
            stats["total"] += 1
            if mi == "Yes":       stats["matched"] += 1
            elif is_arch:         stats["archived"] += 1
            elif is_swapped:      stats["swapped"] += 1
            elif mi == "Partial": stats["partial"] += 1
            elif mi == "Missing": stats["missing"] += 1
            else:                 stats["not_matched"] += 1
        brand_stats[brand] = stats

    timestamp = datetime.now().strftime("%Y%m%d-%H%M")
    xlsx_file = os.path.join(output_root, f"BRANDS_SUMMARY-{timestamp}.xlsx")
    os.makedirs(output_root, exist_ok=True)

    with pd.ExcelWriter(xlsx_file, engine="xlsxwriter") as writer:
        wb = writer.book
        fmts = _make_formats(wb)

        allow_col_map = {"brand": "BRAND", "allow": "ALLOW", "folder": "FOLDER"}
        stat_cols = ["TOTAL", "MATCHED", "NOT MATCHED", "PARTIAL MATCH", "MISSING", "ARCHIVED", "SWAPPED"]
        headers = [allow_col_map.get(c, c.upper()) for c in allow_df.columns] + stat_cols

        ws = wb.add_worksheet("BRANDS")
        ws.freeze_panes(1, 0)
        for col_idx, col_name in enumerate(headers):
            ws.write(0, col_idx, col_name, fmts["header"])
        for row_idx, row in enumerate(allow_df.itertuples(index=False), 1):
            for col_idx, value in enumerate(row):
                fmt = fmts["center"] if headers[col_idx] in CENTER_COLS else None
                ws.write(row_idx, col_idx, value, fmt)
            brand = str(row[allow_df.columns.tolist().index("brand")]).strip() if "brand" in allow_df.columns else ""
            stats = brand_stats.get(brand, {"total": 0, "matched": 0, "not_matched": 0, "partial": 0, "missing": 0, "archived": 0, "swapped": 0})
            base_col = len(allow_df.columns)
            for offset, val in enumerate([stats["total"], stats["matched"], stats["not_matched"], stats["partial"], stats["missing"], stats["archived"], stats["swapped"]]):
                ws.write(row_idx, base_col + offset, val, fmts["center"])

    print(f"'{os.path.basename(xlsx_file)}' saved")


def export_xlsx():
    base = os.path.dirname(__file__)
    output_root = os.path.join(base, "output")

    timestamp = datetime.now().strftime("%Y%m%d-%H%M")
    xlsx_file = os.path.join(base, f"output/CARTON-DIMENSION-{timestamp}.xlsx")

    csv_files = [f for f in glob.glob(os.path.join(output_root, "*.csv"))]

    if not csv_files:
        print("No CSV files found in output/ for xlsx export.")
        return

    allow_df = _read_allow_brands().fillna("")

    brand_stats = {}
    for csv_file in csv_files:
        df = pd.read_csv(csv_file, dtype={"Brand": str}, low_memory=False).fillna("")
        if "Brand" not in df.columns or "Match Item" not in df.columns or "Identifier" not in df.columns:
            continue
        for (brand, identifier), group in df.groupby(["Brand", "Identifier"], sort=False):
            match_item = str(group["Match Item"].iloc[0]).strip()
            if brand not in brand_stats:
                brand_stats[brand] = {"total": 0, "matched": 0, "not_matched": 0, "partial": 0, "missing": 0, "archived": 0}
            is_archived = "Archived" in df.columns and str(group["Archived"].iloc[0]).strip() == "Yes"
            brand_stats[brand]["total"] += 1
            if match_item == "Yes":                     brand_stats[brand]["matched"] += 1
            elif match_item == "No" and not is_archived: brand_stats[brand]["not_matched"] += 1
            elif match_item == "Partial":               brand_stats[brand]["partial"] += 1
            elif match_item == "Missing":               brand_stats[brand]["missing"] += 1
            if is_archived:                             brand_stats[brand]["archived"] += 1

    with pd.ExcelWriter(xlsx_file, engine="xlsxwriter") as writer:
        wb = writer.book
        fmts = _make_formats(wb)

        # BRANDS sheet
        allow_col_map = {"brand": "BRAND", "allow": "ALLOW", "folder": "FOLDER"}
        stat_cols = ["TOTAL", "MATCHED", "NOT MATCHED", "PARTIAL MATCH", "MISSING", "ARCHIVED", "SWAPPED"]
        headers = [allow_col_map.get(c, c.upper()) for c in allow_df.columns] + stat_cols

        ws_allow = wb.add_worksheet("BRANDS")
        ws_allow.freeze_panes(1, 0)
        for col_idx, col_name in enumerate(headers):
            ws_allow.write(0, col_idx, col_name, fmts["header"])
        for row_idx, row in enumerate(allow_df.itertuples(index=False), 1):
            for col_idx, value in enumerate(row):
                fmt = fmts["center"] if headers[col_idx] in CENTER_COLS else None
                ws_allow.write(row_idx, col_idx, value, fmt)
            brand = str(row[allow_df.columns.tolist().index("brand")]).strip() if "brand" in allow_df.columns else ""
            stats = brand_stats.get(brand, {"total": 0, "matched": 0, "not_matched": 0, "partial": 0, "missing": 0, "archived": 0, "swapped": 0})
            base_col = len(allow_df.columns)
            for offset, val in enumerate([stats["total"], stats["matched"], stats["not_matched"], stats["partial"], stats["missing"], stats["archived"], stats["swapped"]]):
                ws_allow.write(row_idx, base_col + offset, val, fmts["center"])

        # ALL sheet
        all_dfs = [pd.read_csv(f, dtype={"Brand": str}, low_memory=False).fillna("") for f in sorted(csv_files)]
        if all_dfs:
            all_df = pd.concat(all_dfs, ignore_index=True)
            sort_cols_all = [c for c in ["Brand", "brand", "Identifier", "identifier"] if c in all_df.columns]
            if len(sort_cols_all) >= 2:
                all_df = all_df.sort_values(sort_cols_all[:2], kind="stable").reset_index(drop=True)
            _xls_write_sheet(wb, "ALL", all_df, CENTER_COLS, fmts)

        # Per-CSV sheets
        for csv_file in sorted(csv_files):
            sheet_name = os.path.splitext(os.path.basename(csv_file))[0][:31]
            df = pd.read_csv(csv_file, dtype={"Brand": str}, low_memory=False).fillna("")
            sort_cols = [c for c in ["Brand", "brand", "Identifier", "identifier"] if c in df.columns]
            if len(sort_cols) >= 2:
                df = df.sort_values(sort_cols[:2], kind="stable").reset_index(drop=True)
            _xls_write_sheet(wb, sheet_name, df, CENTER_COLS, fmts)

    print(f"'{xlsx_file}' saved with {len(csv_files) + 2} sheets")

def _compute_item_stats(df, match_item_col="Match Item"):
    """Classify each identifier into exactly one category using priority order.
    Priority: matched > archived > swapped > partial > missing > not_matched
    Returns (stats dict, category_ids dict of sets).
    """
    swap_cols = [c for c in ["Height Swapped", "Width Swapped", "Depth Swapped"] if c in df.columns]
    archived_mask = df["Archived"].astype(str).str.strip() == "Yes" if "Archived" in df.columns else pd.Series(False, index=df.index)
    brand_col = next((c for c in ["Brand", "brand"] if c in df.columns), None)
    ident_col = next((c for c in ["Identifier", "identifier"] if c in df.columns), None)

    ids = {"matched": set(), "archived": set(), "swapped": set(), "partial": set(), "missing": set(), "not_matched": set()}

    if brand_col and ident_col and match_item_col in df.columns:
        for (_, identifier), group in df.groupby([brand_col, ident_col], sort=False):
            mi = str(group[match_item_col].iloc[0]).strip()
            is_arch    = bool(archived_mask.loc[group.index].any())
            is_swapped = bool(swap_cols and group[swap_cols].apply(lambda col: col.str.strip().str.lower() == "yes").any(axis=None))
            if mi == "Yes":       ids["matched"].add(identifier)
            elif is_arch:         ids["archived"].add(identifier)
            elif is_swapped:      ids["swapped"].add(identifier)
            elif mi == "Partial": ids["partial"].add(identifier)
            elif mi == "Missing": ids["missing"].add(identifier)
            else:                 ids["not_matched"].add(identifier)

    stats = {
        "total":       sum(len(s) for s in ids.values()),
        "matched":     len(ids["matched"]),
        "not_matched": len(ids["not_matched"]),
        "partial":     len(ids["partial"]),
        "missing":     len(ids["missing"]),
        "archived":    len(ids["archived"]),
        "swapped":     len(ids["swapped"]),
    }
    return stats, ids, ident_col


def get_col_map():
    return {
        "brand": "Brand",
        "system_web_id": "Web Id",
        "visibility": "Visibility",
        "identifier": "Identifier",
        "system_mpn": "MPN",
        "mpn": "M MPN",
        "system_part_number": "Part Number",
        "part_number": "M Part Number",
        "quantity": "Carton Quantity",
        "carton_quantity": "M Carton Quantity",
        "edi_part_sku": "Carton Part Number",
        "carton_part_number": "M Carton Part Number",
        "row_per_item": "Row Per Item",
        "height": "Height",
        "carton_height": "M Height",
        "width": "Width",
        "carton_width": "M Width",
        "depth": "Depth",
        "carton_length": "M Depth",
        "carton_part_number_added": "M Carton Part Number Added",
        "exchange_type": "Exchange Type",
        "height_issue": "Height Issue",
        "width_issue": "Width Issue",
        "depth_issue": "Depth Issue",
        "height_swap_issue": "Height Swapped",
        "width_swap_issue": "Width Swapped",
        "depth_swap_issue": "Depth Swapped",
        "is_archived": "Archived",
        "match_row": "Match Row",
        "match_item": "Match Item",
    }



CENTER_COLS = {
    "Carton Quantity", "M Carton Quantity",
    "Height", "M Height", "Width", "M Width", "Depth", "M Depth",
    "M Carton Part Number Added", "Exchange Type",
    "Height Issue", "Width Issue", "Depth Issue",
    "Height Swapped", "Width Swapped", "Depth Swapped",
    "Match Row", "Match Item", "Row Per Item",
    "ALLOW", "SEPARATE", "TOTAL", "MATCHED", "NOT MATCHED", "PARTIAL MATCH", "MISSING", "SWAPPED", "ARCHIVED",
}


def _make_formats(wb):
    return {
        "header":      wb.add_format({"bold": True, "bg_color": "#87CEEB", "align": "center", "valign": "vcenter", "border": 1}),
        "center":      wb.add_format({"align": "center"}),
        "gray":        wb.add_format({"bg_color": "#EEEEEE"}),
        "gray_center": wb.add_format({"bg_color": "#EEEEEE", "align": "center"}),
    }


def _xls_write_sheet(wb, sheet_name, df, center_cols, fmts):
    ws = wb.add_worksheet(sheet_name)
    ws.freeze_panes(1, 0)

    cols = list(df.columns)
    for col_idx, col_name in enumerate(cols):
        ws.write(0, col_idx, col_name, fmts["header"])

    brand_col = next((c for c in ["Brand", "brand"] if c in df.columns), None)
    ident_col = next((c for c in ["Identifier", "identifier"] if c in df.columns), None)

    if brand_col and ident_col:
        keys = list(zip(df[brand_col], df[ident_col]))
        group_idx, prev_key, gray_mask = 0, None, []
        for key in keys:
            if key != prev_key:
                group_idx += 1
                prev_key = key
            gray_mask.append(group_idx % 2 == 0)
    else:
        gray_mask = [False] * len(df)

    for row_idx, (row_data, is_gray) in enumerate(zip(df.itertuples(index=False), gray_mask), 1):
        for col_idx, (col_name, value) in enumerate(zip(cols, row_data)):
            is_center = col_name in center_cols
            fmt = (fmts["gray_center"] if is_center else fmts["gray"]) if is_gray else (fmts["center"] if is_center else None)
            ws.write(row_idx, col_idx, value, fmt)

    return ws

def validate_counts_consistency():
    """Validate that counts are consistent across all brand-wise reports and exports."""
    base = os.path.dirname(__file__)
    output_root = os.path.join(base, "output")
    
    print("\n=== COUNT VALIDATION REPORT ===")
    
    # Get all allowed brands
    allowed = all_allowed_brands()
    total_validation_errors = 0
    
    for entry in allowed:
        brand = entry["brand"]
        folder_name = entry["folder"]
        brand_folder = os.path.join(output_root, folder_name, safe_folder_name(brand))
        v9_file = os.path.join(brand_folder, "match-items-v9.csv")
        
        if not os.path.exists(v9_file):
            print(f"[{brand}] SKIP - match-items-v9.csv not found")
            continue
            
        # Read the processed data
        df = pd.read_csv(v9_file, dtype={"brand": str}, low_memory=False).fillna("")
        
        # Apply column mapping
        col_map = get_col_map()
        for col in col_map:
            if col not in df.columns:
                df[col] = ""
        df = df[list(col_map.keys())].rename(columns=col_map)
        
        # Calculate stats using the same logic as export functions
        stats, ids, ident_col = _compute_item_stats(df, "Match Item")
        
        # Validate row counts vs item counts
        total_rows = len(df)
        total_items = stats["total"]
        
        print(f"\n[{brand}]")
        print(f"  Total Rows: {total_rows}")
        print(f"  Total Items: {total_items}")
        print(f"  Matched: {stats['matched']}")
        print(f"  Not Matched: {stats['not_matched']}")
        print(f"  Partial: {stats['partial']}")
        print(f"  Missing: {stats['missing']}")
        print(f"  Archived: {stats['archived']}")
        
        # Validation checks
        validation_errors = 0
        
        # Check if sum of categories equals total
        calculated_total = (stats['matched'] + stats['not_matched'] + 
                          stats['partial'] + stats['missing'] + 
                          stats['archived'])
        
        if calculated_total != total_items:
            print(f"  ERROR: Category sum ({calculated_total}) != Total items ({total_items})")
            validation_errors += 1
            
        # Check for duplicate identifiers across categories
        all_ids = set()
        for category, id_set in ids.items():
            overlap = all_ids.intersection(id_set)
            if overlap:
                print(f"  ERROR: Duplicate identifiers found in {category}: {len(overlap)} items")
                validation_errors += 1
            all_ids.update(id_set)
            
        # Verify each identifier appears in exactly one category
        if ident_col and "Brand" in df.columns:
            unique_identifiers = set(df.groupby(["Brand", ident_col]).groups.keys())
            categorized_identifiers = set()
            for id_set in ids.values():
                categorized_identifiers.update(id_set)
                
            missing_from_categories = unique_identifiers - categorized_identifiers
            extra_in_categories = categorized_identifiers - unique_identifiers
            
            if missing_from_categories:
                print(f"  ERROR: Identifiers missing from categories: {len(missing_from_categories)}")
                validation_errors += 1
                
            if extra_in_categories:
                print(f"  ERROR: Extra identifiers in categories: {len(extra_in_categories)}")
                validation_errors += 1
        
        if validation_errors == 0:
            print(f"  OK - All counts validated successfully")
        else:
            print(f"  FAILED - {validation_errors} validation errors found")
            
        total_validation_errors += validation_errors
    
    print(f"\n=== VALIDATION SUMMARY ===")
    if total_validation_errors == 0:
        print("OK - All brand counts are consistent across reports")
    else:
        print(f"FAILED - {total_validation_errors} total validation errors found")
        
    return total_validation_errors == 0

def brand_wise_export_xlsx(brand_name):
    base = os.path.dirname(__file__)
    output_root = os.path.join(base, "output")

    allow_df = _read_allow_brands()
    if allow_df.empty:
        return

    brand_row = allow_df[allow_df["brand"] == brand_name]
    if brand_row.empty:
        return
    brand_row = brand_row.iloc[0]

    if str(brand_row.get("allow", "")).strip().lower() != "yes":
        return

    brand = str(brand_row["brand"]).strip()
    folder_name = safe_folder_name(str(brand_row["folder"]))
    v9_file = os.path.join(output_root, folder_name, safe_folder_name(brand), "match-items-v9.csv")

    if not os.path.exists(v9_file):
        return

    raw_df = pd.read_csv(v9_file, dtype={"brand": str}, low_memory=False).fillna("")
    for col in get_col_map():
        if col not in raw_df.columns:
            raw_df[col] = ""
    df = raw_df[list(get_col_map().keys())].rename(columns=get_col_map())

    match_item_col = "Match Item"
    if match_item_col not in df.columns:
        return

    # Use the same logic as _compute_item_stats for consistency
    stats, ids, ident_col_name = _compute_item_stats(df, match_item_col)

    def rows_for(id_set):
        if not ident_col_name or not id_set:
            return pd.DataFrame(columns=df.columns)
        return df[df[ident_col_name].isin(id_set)].reset_index(drop=True)

    matched_df    = rows_for(ids["matched"])
    not_match_df  = rows_for(ids["not_matched"])
    partial_df    = rows_for(ids["partial"])
    missing_df    = rows_for(ids["missing"])
    archived_df   = rows_for(ids["archived"])
    xlsx_folder = os.path.join(output_root, "BRAND_WISE_XLSX")
    os.makedirs(xlsx_folder, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M")
    xlsx_file = os.path.join(xlsx_folder, f"{safe_folder_name(brand)}-{timestamp}.xlsx")

    with pd.ExcelWriter(xlsx_file, engine="xlsxwriter") as writer:
        wb = writer.book
        fmts = _make_formats(wb)

        ws_sum = wb.add_worksheet("SUMMARY")
        ws_sum.freeze_panes(1, 0)
        summary_headers = ["BRAND", "TOTAL", "MATCHED", "NOT MATCHED", "PARTIAL MATCH", "MISSING", "ARCHIVED", "SWAPPED"]
        for col_idx, h in enumerate(summary_headers):
            ws_sum.write(0, col_idx, h, fmts["header"])
        summary_vals = [brand, stats["total"], stats["matched"], stats["not_matched"], stats["partial"], stats["missing"], stats["archived"], stats["swapped"]]
        for col_idx, val in enumerate(summary_vals):
            ws_sum.write(1, col_idx, val, fmts["center"])

        def item_count(sheet_df):
            if sheet_df.empty:
                return 0
            b = next((c for c in ["Brand", "brand"] if c in sheet_df.columns), None)
            i = next((c for c in ["Identifier", "identifier"] if c in sheet_df.columns), None)
            return sheet_df.groupby([b, i]).ngroups if b and i else len(sheet_df)

        swapped_df = rows_for(ids["swapped"])
        for sheet_name, sheet_df in [
            ("MATCH ITEMS",       matched_df),
            ("NOT MATCHED ITEMS", not_match_df),
            ("SWAPPED ITEMS",     swapped_df),
            ("PARTIAL ITEMS",     partial_df),
            ("MISSING ITEMS",     missing_df),
            ("ARCHIVED ITEMS",    archived_df),
        ]:
            named = f"{sheet_name} ({item_count(sheet_df)})"
            _xls_write_sheet(wb, named[:31], sheet_df, CENTER_COLS, fmts)

    print(f"[{brand}] {os.path.basename(xlsx_file)} saved")

mfr_file_path = os.path.join(os.path.dirname(__file__), "input", "mfr-items.csv")
mfr_exists = os.path.exists(mfr_file_path)

regenerate = False
if mfr_exists:
    # Check if --force flag is provided
    if len(sys.argv) > 1 and sys.argv[1] == "--force":
        print("Force regeneration enabled via --force flag")
        regenerate = True
    else:
        regenerate = _ask_regenerate("mfr-items.csv")

# Returns True if file was generated/regenerated, False otherwise
mfr_generated = merge_csv_files(regenerate)

pending = allow_brands()
if not pending:
    print("No brands pending for execution.")
    print("All brands have been processed. To reprocess, set has_seperate_xls=No in allow_brands.csv")
else:
    # Only regenerate brand-wise files if mfr-items.csv was generated/regenerated
    if mfr_generated:
        brand_wise_files()
    else:
        print("Skipping brand-wise file generation (mfr-items.csv was not regenerated).")
    
    process_brands()
    export_brand_wise_summary_xlsx()

#merge_folder_wise_files()
#export_xlsx()
