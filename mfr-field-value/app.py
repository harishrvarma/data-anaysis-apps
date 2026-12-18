#!/usr/bin/env python3
import os
import glob
import csv
import time
import re
import pandas as pd
import openpyxl
from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
from openpyxl.utils import get_column_letter

def sanitize_filename(name):
    if not name:
        return "unnamed_brand"
    # Replace invalid filename characters on Windows/Linux with underscores
    sanitized = re.sub(r'[\\/*?:"<>|]', '_', str(name)).strip()
    return sanitized if sanitized else "unnamed_brand"

def get_input_file_path(base_dir, filename):
    path1 = os.path.join(base_dir, "input", filename)
    if os.path.exists(path1):
        return path1
    path2 = os.path.join(base_dir, filename)
    if os.path.exists(path2):
        return path2
    return path1

def get_brand_files_dir(base_dir):
    dir1 = os.path.join(base_dir, "input", "brand-files")
    if os.path.exists(dir1):
        return dir1
    dir2 = os.path.join(base_dir, "brand-files")
    if os.path.exists(dir2):
        return dir2
    return dir1

def load_mapping_dict(filepath, id_col, val_col, label):
    mapping = {}
    if os.path.exists(filepath):
        print(f"Loading {label} from: {filepath}")
        try:
            df = pd.read_csv(filepath, dtype=str)
            if id_col in df.columns and val_col in df.columns:
                mapping = dict(zip(df[id_col].astype(str).str.strip(), df[val_col].astype(str).str.strip()))
                print(f"Loaded {len(mapping):,} {label} mappings.")
            else:
                print(f"Warning: {os.path.basename(filepath)} missing '{id_col}' or '{val_col}' column.")
        except Exception as e:
            print(f"Warning: Could not read {os.path.basename(filepath)}: {e}")
    else:
        print(f"Warning: File not found at {filepath}")
    return mapping

def load_matched_products_dict(filepath):
    mapping = {}
    if os.path.exists(filepath):
        print(f"Loading matched products from: {filepath}")
        try:
            df = pd.read_csv(filepath, dtype=str)
            if 'brand_id' in df.columns and 'identifier' in df.columns and 'system_web_id' in df.columns:
                b_ids = df['brand_id'].astype(str).str.strip()
                idents = df['identifier'].astype(str).str.strip()
                web_ids = df['system_web_id'].astype(str).str.strip()
                for b_id, ident, web_id in zip(b_ids, idents, web_ids):
                    if b_id and ident:
                        mapping[(b_id, ident)] = web_id
                print(f"Loaded {len(mapping):,} matched product mappings.")
            else:
                print(f"Warning: {os.path.basename(filepath)} missing required columns ('brand_id', 'identifier', 'system_web_id').")
        except Exception as e:
            print(f"Warning: Could not read matched products file: {e}")
    else:
        print(f"Warning: File not found at {filepath}")
    return mapping

def load_field_mapped_dict(filepath):
    mapping = {}
    if os.path.exists(filepath):
        print(f"Loading final field mapped from: {filepath}")
        try:
            df = pd.read_csv(filepath, dtype=str)
            if 'brand_id' in df.columns and 'field_code' in df.columns and 'match_field' in df.columns:
                b_ids = df['brand_id'].astype(str).str.strip()
                fcodes = df['field_code'].astype(str).str.strip()
                mfields = df['match_field'].astype(str).str.strip()
                for b_id, fcode, mfield in zip(b_ids, fcodes, mfields):
                    if b_id and fcode and mfield:
                        mapping[(b_id, fcode)] = mfield
                print(f"Loaded {len(mapping):,} field mappings.")
            else:
                print(f"Warning: {os.path.basename(filepath)} missing required columns ('brand_id', 'field_code', 'match_field').")
        except Exception as e:
            print(f"Warning: Could not read final field mapped file: {e}")
    else:
        print(f"Warning: File not found at {filepath}")
    return mapping

def get_match_field_for_code(field_mapped_map, brand_id, field_code):
    b_id = str(brand_id).strip()
    f_code = str(field_code).strip()
    # 1. Direct (brand_id, field_code) lookup
    if (b_id, f_code) in field_mapped_map:
        return field_mapped_map[(b_id, f_code)]
    # 2. Fallback search by field_code
    for (b, f), m in field_mapped_map.items():
        if f == f_code and m:
            return m
    return ""

def save_brand_excel(df, output_excel_path, brand_id, field_mapped_map):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Brand Data"

    # Freeze header rows (Rows 1 & 2)
    ws.freeze_panes = "A3"

    headers = list(df.columns)
    metadata_cols = ['brand_id', 'brand_name', 'Feed_type_id', 'Feed_type_name', 'version', 'version_created_at', 'identitifer', 'System Web Id']
    meta_count = len(metadata_cols)

    # Reverted Header Fill: Light Blue
    header_fill = PatternFill(start_color="BDD7EE", end_color="BDD7EE", fill_type="solid")  # Light Blue
    header_font = Font(name="Calibri", size=11, bold=True, color="000000")
    header_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    # Sharp Gray Border for Header Cells
    header_border = Border(
        left=Side(style='thin', color='A6A6A6'),
        right=Side(style='thin', color='A6A6A6'),
        top=Side(style='thin', color='A6A6A6'),
        bottom=Side(style='thin', color='A6A6A6')
    )

    data_border = Border(
        left=Side(style='thin', color='D9D9D9'),
        right=Side(style='thin', color='D9D9D9'),
        top=Side(style='thin', color='D9D9D9'),
        bottom=Side(style='thin', color='D9D9D9')
    )

    ws.row_dimensions[1].height = 26
    ws.row_dimensions[2].height = 26

    # 1. Metadata Columns: Vertical Merge (Row 1 & Row 2)
    for col_idx in range(1, meta_count + 1):
        col_name = headers[col_idx - 1]
        c1 = ws.cell(row=1, column=col_idx, value=col_name)
        c2 = ws.cell(row=2, column=col_idx, value="")
        
        ws.merge_cells(start_row=1, start_column=col_idx, end_row=2, end_column=col_idx)
        
        for r in range(1, 3):
            cell = ws.cell(row=r, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = header_alignment
            cell.border = header_border

    # 2. Field Code Columns: Level 1 (match_field) & Level 2 (field_code)
    match_field_list = []
    for col_idx in range(meta_count + 1, len(headers) + 1):
        fcode = headers[col_idx - 1]
        match_val = get_match_field_for_code(field_mapped_map, brand_id, fcode)
        match_field_list.append(match_val)
        
        c1 = ws.cell(row=1, column=col_idx, value=match_val if match_val else "")
        c2 = ws.cell(row=2, column=col_idx, value=fcode)
        
        for r in (1, 2):
            cell = ws.cell(row=r, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = header_alignment
            cell.border = header_border

    # Horizontal merge for Level 1 (match_field) & apply border across all merged cells
    start_col = meta_count + 1
    total_cols = len(headers)
    
    current_match = None
    group_start = None

    for idx, match_val in enumerate(match_field_list):
        col_idx = start_col + idx
        if match_val and match_val == current_match:
            pass
        else:
            if current_match and group_start and (col_idx - 1 > group_start):
                ws.merge_cells(start_row=1, start_column=group_start, end_row=1, end_column=col_idx - 1)
                for c in range(group_start, col_idx):
                    cell = ws.cell(row=1, column=c)
                    cell.border = header_border
                    cell.fill = header_fill
            current_match = match_val if match_val else None
            group_start = col_idx if match_val else None

    if current_match and group_start and (total_cols > group_start):
        ws.merge_cells(start_row=1, start_column=group_start, end_row=1, end_column=total_cols)
        for c in range(group_start, total_cols + 1):
            cell = ws.cell(row=1, column=c)
            cell.border = header_border
            cell.fill = header_fill

    # 3. Data Rows (Starts on Row 3)
    ident_col_idx = None
    for target in ['identitifer', 'identifier']:
        if target in headers:
            ident_col_idx = headers.index(target) + 1
            break

    gray_fill = PatternFill(start_color="F2F2F2", end_color="F2F2F2", fill_type="solid")   # Light Gray
    white_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")  # White

    current_ident = None
    color_toggle = False
    row_height_pts = 24
    data_alignment = Alignment(vertical="center")

    rows_data = df.to_numpy().tolist()

    for row_offset, row_data in enumerate(rows_data):
        row_idx = row_offset + 3
        ws.append(row_data)
        ws.row_dimensions[row_idx].height = row_height_pts

        if ident_col_idx is not None:
            ident_val = str(row_data[ident_col_idx - 1] or '').strip()
            if ident_val != current_ident:
                current_ident = ident_val
                color_toggle = not color_toggle
            row_fill = gray_fill if color_toggle else white_fill
        else:
            row_fill = white_fill

        for col_num in range(1, len(headers) + 1):
            cell = ws.cell(row=row_idx, column=col_num)
            cell.alignment = data_alignment
            cell.border = data_border
            cell.fill = row_fill

    # Auto-adjust column widths
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            val_str = str(cell.value or '')
            if len(val_str) > max_len:
                max_len = len(val_str)
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 50)

    wb.save(output_excel_path)

def process_brand_files_directly(brand_files_dir, output_dir, brands_file, feed_type_file, versions_file, matched_products_file, field_mapped_file, single_brand_only=False):
    print(f"Starting direct brand-wise Excel processing from: {brand_files_dir}")
    start_time = time.time()

    csv_files = glob.glob(os.path.join(brand_files_dir, "*.csv"))
    print(f"Found {len(csv_files)} input CSV files.")

    if not csv_files:
        print("No CSV files found to process.")
        return

    # Load lookup mappings
    brand_map = load_mapping_dict(brands_file, 'brand_id', 'brand_name', 'brand names')
    feed_type_map = load_mapping_dict(feed_type_file, 'feed_type_id', 'feed_type', 'feed types')
    version_map = load_mapping_dict(versions_file, 'version_id', 'created_date', 'version created dates')
    matched_products_map = load_matched_products_dict(matched_products_file)
    field_mapped_map = load_field_mapped_dict(field_mapped_file)

    # Read and group rows by brand_id directly
    brand_records = {}  # brand_id -> list of records
    total_raw_rows = 0

    for filepath in csv_files:
        filename = os.path.basename(filepath)
        if os.path.getsize(filepath) == 0:
            print(f"Skipping empty file: {filename}")
            continue

        print(f"Reading {filename}...")
        try:
            with open(filepath, 'r', encoding='utf-8-sig', errors='replace') as infile:
                reader = csv.reader(infile)
                try:
                    header = next(reader)
                except StopIteration:
                    continue

                for row in reader:
                    if not row:
                        continue
                    
                    # Normalize row to exactly 9 columns
                    if len(row) == 9:
                        fixed_row = row
                    elif len(row) > 9:
                        fixed_value = ",".join(row[7:-1])
                        fixed_row = row[:7] + [fixed_value, row[-1]]
                    else:
                        continue

                    # Extract core fields:
                    # 0: value_id, 1: field_id, 2: brand_id, 3: feed_type_id, 4: version_id, 5: identifier, 6: field_code, 7: value, 8: row_id
                    b_id = fixed_row[2].strip()
                    if not b_id:
                        continue

                    if b_id not in brand_records:
                        brand_records[b_id] = []

                    brand_records[b_id].append((
                        b_id,                       # brand_id
                        fixed_row[3].strip(),       # Feed_type_id
                        fixed_row[4].strip(),       # version
                        fixed_row[5].strip(),       # identitifer
                        fixed_row[6].strip(),       # field_code
                        fixed_row[7]                # value
                    ))
                    total_raw_rows += 1

        except Exception as e:
            print(f"Error reading {filename}: {e}")

    print(f"\nRead {total_raw_rows:,} total rows across {len(brand_records)} unique brand(s).")
    os.makedirs(output_dir, exist_ok=True)

    metadata_cols = ['brand_id', 'brand_name', 'Feed_type_id', 'Feed_type_name', 'version', 'version_created_at', 'identitifer', 'System Web Id']
    processed_brands = 0

    for b_id, records in brand_records.items():
        if not records:
            continue

        df = pd.DataFrame(records, columns=['brand_id', 'Feed_type_id', 'version', 'identitifer', 'field_code', 'value'])
        df = df[df['field_code'] != '']

        if df.empty:
            continue

        # Add mapped metadata
        df['brand_name'] = df['brand_id'].map(brand_map).fillna('')
        df['Feed_type_name'] = df['Feed_type_id'].map(feed_type_map).fillna('')
        df['version_created_at'] = df['version'].map(version_map).fillna('')
        
        # Map System Web Id using (brand_id, identitifer) composite key
        df['System Web Id'] = [
            matched_products_map.get((b, i), '')
            for b, i in zip(df['brand_id'].astype(str).str.strip(), df['identitifer'].astype(str).str.strip())
        ]

        b_name_raw = df['brand_name'].iloc[0]
        if not b_name_raw:
            b_name_raw = f"Brand_{b_id}"

        sanitized_name = sanitize_filename(b_name_raw)

        print(f"Pivoting data for brand '{sanitized_name}' (ID: {b_id})...")

        pivoted_df = df.groupby(metadata_cols + ['field_code'])['value'].apply(
            lambda x: ' | '.join(dict.fromkeys(x))
        ).unstack('field_code').reset_index()

        # Sort field columns by match_field, then field_code
        def field_sort_key(fc):
            mf = get_match_field_for_code(field_mapped_map, b_id, fc)
            return (0 if mf else 1, mf, fc)

        raw_field_cols = [c for c in pivoted_df.columns if c not in metadata_cols]
        field_cols = sorted(raw_field_cols, key=field_sort_key)
        ordered_cols = metadata_cols + field_cols
        pivoted_df = pivoted_df[ordered_cols]

        # Sort rows: identitifer ASC, version_created_at DESC, Feed_type_id ASC
        pivoted_df['_feed_type_num'] = pd.to_numeric(pivoted_df['Feed_type_id'], errors='coerce')
        pivoted_df['_version_date'] = pd.to_datetime(pivoted_df['version_created_at'], errors='coerce')

        pivoted_df = pivoted_df.sort_values(
            by=['identitifer', '_version_date', 'version_created_at', '_feed_type_num', 'Feed_type_id'],
            ascending=[True, False, False, True, True]
        ).drop(columns=['_feed_type_num', '_version_date'])

        brand_output_excel = os.path.join(output_dir, f"{sanitized_name}.xlsx")
        print(f"  -> Saving 2-Level Header Excel ({len(pivoted_df):,} rows, {len(pivoted_df.columns):,} cols) to {brand_output_excel}")
        
        save_brand_excel(pivoted_df, brand_output_excel, b_id, field_mapped_map)
        processed_brands += 1

        if single_brand_only:
            print("\n[Single Brand Mode] Processed 1 brand for verification as requested.")
            break

    elapsed_time = time.time() - start_time
    print("\n" + "=" * 50)
    print("Direct Brand Excel Processing Complete!")
    print(f"Brands Processed: {processed_brands}/{len(brand_records)}")
    print(f"Output Directory: {output_dir}")
    print(f"Time Elapsed: {elapsed_time:.2f} seconds")
    print("=" * 50)

def main():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    
    brand_files_dir = get_brand_files_dir(base_dir)
    brands_file = get_input_file_path(base_dir, "brands.csv")
    feed_type_file = get_input_file_path(base_dir, "feed_type.csv")
    versions_file = get_input_file_path(base_dir, "versions.csv")
    matched_products_file = get_input_file_path(base_dir, "matched-products.csv")
    field_mapped_file = get_input_file_path(base_dir, "final-field-mapped.csv")

    output_dir = os.path.join(base_dir, "output")

    # Process ALL brands (single_brand_only=False)
    process_brand_files_directly(
        brand_files_dir,
        output_dir,
        brands_file,
        feed_type_file,
        versions_file,
        matched_products_file,
        field_mapped_file,
        single_brand_only=False
    )

if __name__ == "__main__":
    main()
