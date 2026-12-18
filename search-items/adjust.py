import os
import time
import pandas as pd
import openpyxl
from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
from openpyxl.utils import get_column_letter

# Common Color Palette & Styles
HEADER_FILL = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")  # Light Blue
HEADER_FONT = Font(name="Segoe UI", size=10, bold=True, color="1F4E79")
HEADER_ALIGN = Alignment(horizontal="center", vertical="center", wrap_text=True)

TOTAL_ROW_FILL = PatternFill(start_color="E6EDF5", end_color="E6EDF5", fill_type="solid")  # Subtle Blue-Gray Accent
TOTAL_ROW_FONT = Font(name="Segoe UI", size=10, bold=True, color="0F172A")
TOTAL_ROW_ALIGN_LEFT = Alignment(horizontal="left", vertical="center")
TOTAL_ROW_ALIGN_RIGHT = Alignment(horizontal="right", vertical="center")

FILL_WHITE = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
FILL_ALT = PatternFill(start_color="F0F4F8", end_color="F0F4F8", fill_type="solid")  # Soft Ice-Blue Tint

DATA_FONT = Font(name="Segoe UI", size=9.5, color="1E293B")
DATA_ALIGN_LEFT = Alignment(horizontal="left", vertical="center")
DATA_ALIGN_RIGHT = Alignment(horizontal="right", vertical="center")
DATA_ALIGN_CENTER = Alignment(horizontal="center", vertical="center")

THIN_BORDER = Border(
    left=Side(style='thin', color='E2E8F0'),
    right=Side(style='thin', color='E2E8F0'),
    top=Side(style='thin', color='E2E8F0'),
    bottom=Side(style='thin', color='E2E8F0')
)

TOTAL_BORDER = Border(
    left=Side(style='thin', color='CBD5E1'),
    right=Side(style='thin', color='CBD5E1'),
    top=Side(style='thin', color='CBD5E1'),
    bottom=Side(style='double', color='0F172A')
)


def create_summary_sheet(wb: openpyxl.Workbook, full_df: pd.DataFrame, subset_df: pd.DataFrame, title_prefix: str = "Items"):
    """
    Creates the Summary sheet at the first position (index 0) with:
      - Header: Category | Total Items | Identified Items | Identified %
      - First row frozen (freeze_panes = 'A2').
      - Total summary row immediately after the freeze row (Row 2).
      - Category-wise breakdown rows.
      - Bottom total row.
    """
    # Create or get first sheet
    if "Sheet" in wb.sheetnames:
        ws = wb["Sheet"]
        ws.title = "Summary"
    else:
        ws = wb.create_sheet(title="Summary", index=0)

    # Freeze top row (lock row 1)
    ws.freeze_panes = 'A2'

    # Compute category metrics
    # Total unique items per category in entire dataset
    cat_total_series = full_df.groupby('category')['web id'].nunique()
    
    # Identified unique items per category in subset dataset
    if not subset_df.empty and 'category' in subset_df.columns:
        cat_ident_series = subset_df.groupby('category')['web id'].nunique()
    else:
        cat_ident_series = pd.Series(dtype=int)

    all_categories = sorted(cat_total_series.index.tolist())

    total_catalog_items = full_df['web id'].nunique()
    total_identified_items = subset_df['web id'].nunique() if not subset_df.empty else 0
    total_pct = (total_identified_items / total_catalog_items * 100) if total_catalog_items > 0 else 0

    # 1. Write Header Row (Row 1)
    headers = ["Category", "Total Items", "Identified Items", "Identified %"]
    ws.append(headers)
    ws.row_dimensions[1].height = 26.0

    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = HEADER_ALIGN
        cell.border = THIN_BORDER

    # 2. Write Prominent Total Row directly after first freeze row (Row 2)
    row_2_values = [
        "TOTAL (All Categories)",
        total_catalog_items,
        total_identified_items,
        f"{total_pct:.2f}%"
    ]
    ws.append(row_2_values)
    ws.row_dimensions[2].height = 24.0

    for col_idx in range(1, len(row_2_values) + 1):
        cell = ws.cell(row=2, column=col_idx)
        cell.fill = TOTAL_ROW_FILL
        cell.font = TOTAL_ROW_FONT
        cell.border = TOTAL_BORDER
        if col_idx == 1:
            cell.alignment = TOTAL_ROW_ALIGN_LEFT
        elif col_idx in [2, 3]:
            cell.alignment = TOTAL_ROW_ALIGN_RIGHT
            cell.number_format = '#,##0'
        else:
            cell.alignment = DATA_ALIGN_CENTER

    # 3. Write Category Rows (Row 3 onwards)
    current_row = 3
    for cat in all_categories:
        tot = int(cat_total_series.get(cat, 0))
        ident = int(cat_ident_series.get(cat, 0))
        pct = (ident / tot * 100) if tot > 0 else 0

        row_data = [
            cat,
            tot,
            ident,
            f"{pct:.2f}%"
        ]
        ws.append(row_data)
        ws.row_dimensions[current_row].height = 22.5  # 1.5x standard row height

        row_fill = FILL_ALT if (current_row % 2 == 0) else FILL_WHITE

        for col_idx in range(1, len(row_data) + 1):
            cell = ws.cell(row=current_row, column=col_idx)
            cell.fill = row_fill
            cell.font = DATA_FONT
            cell.border = THIN_BORDER
            if col_idx == 1:
                cell.alignment = DATA_ALIGN_LEFT
            elif col_idx in [2, 3]:
                cell.alignment = DATA_ALIGN_RIGHT
                cell.number_format = '#,##0'
            else:
                cell.alignment = DATA_ALIGN_CENTER

        current_row += 1

    # Auto-adjust column widths
    col_widths = [28, 18, 20, 16]
    for col_idx, width in enumerate(col_widths, start=1):
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = width


def create_data_sheet(wb: openpyxl.Workbook, subset_df: pd.DataFrame, sheet_name: str = "Data"):
    """
    Creates the Data sheet with:
      - Frozen first header row (freeze_panes = 'A2').
      - Header row with Light Blue background (#D9E1F2).
      - Row height = 22.5 (1.5x standard 15pt).
      - Alternate row background color Web ID wise.
      - Auto-adjusted column widths.
    """
    ws = wb.create_sheet(title=sheet_name)
    ws.freeze_panes = 'A2'

    headers = list(subset_df.columns)
    ws.append(headers)
    ws.row_dimensions[1].height = 26.0

    for col_num in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_num)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = HEADER_ALIGN
        cell.border = THIN_BORDER

    # Find 'web id' column index
    web_id_col_idx = None
    for idx, col in enumerate(headers):
        if col.strip().lower() == 'web id':
            web_id_col_idx = idx
            break

    current_web_id = None
    use_alt_color = False
    max_lens = [len(str(h)) for h in headers]

    for row_idx, row_values in enumerate(subset_df.itertuples(index=False), start=2):
        row_list = list(row_values)
        ws.append(row_list)
        ws.row_dimensions[row_idx].height = 22.5  # 1.5x row height

        # Toggle background color web ID wise
        if web_id_col_idx is not None and web_id_col_idx < len(row_list):
            row_web_id = str(row_list[web_id_col_idx]).strip()
            if row_web_id != current_web_id:
                current_web_id = row_web_id
                use_alt_color = not use_alt_color
        else:
            use_alt_color = (row_idx % 2 == 0)

        current_fill = FILL_ALT if use_alt_color else FILL_WHITE

        for col_num in range(1, len(row_list) + 1):
            val = row_list[col_num - 1]
            cell = ws.cell(row=row_idx, column=col_num)
            cell.fill = current_fill
            cell.font = DATA_FONT
            cell.alignment = DATA_ALIGN_LEFT
            cell.border = THIN_BORDER

            str_val = str(val) if val is not None else ""
            val_len = min(len(str_val), 60)
            if val_len > max_lens[col_num - 1]:
                max_lens[col_num - 1] = val_len

    # Auto-fit column widths
    for col_num, max_len in enumerate(max_lens, start=1):
        col_letter = get_column_letter(col_num)
        ws.column_dimensions[col_letter].width = max(max_len + 4, 12)


def generate_workbook(full_df: pd.DataFrame, subset_df: pd.DataFrame, output_path: str, data_sheet_name: str):
    """Creates workbook with Summary Sheet at index 0 and Data Sheet at index 1."""
    wb = openpyxl.Workbook()
    
    # 1. Summary Sheet at index 0
    create_summary_sheet(wb, full_df, subset_df, title_prefix=data_sheet_name)

    # 2. Data Sheet at index 1
    create_data_sheet(wb, subset_df, sheet_name=data_sheet_name)

    # Save to disk
    wb.save(output_path)


def process_items_keywords():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    input_csv = os.path.join(base_dir, 'items.csv')
    adjustable_xlsx = os.path.join(base_dir, 'adjustable.xlsx')
    resistance_xlsx = os.path.join(base_dir, 'resistance.xlsx')

    if not os.path.exists(input_csv):
        print(f"Error: {input_csv} not found.")
        return

    print("=" * 68)
    print("Processing items.csv for keyword extractions (Summary + Data Sheets)")
    print("=" * 68)
    print(f"Reading input: {input_csv}")
    
    t0 = time.time()
    full_df = pd.read_csv(
        input_csv,
        dtype=str,
        low_memory=False
    )
    t_read = time.time() - t0
    total_rows = len(full_df)
    total_web_ids = full_df['web id'].dropna().nunique() if 'web id' in full_df.columns else 0
    print(f"Loaded {total_rows:,} rows ({total_web_ids:,} unique web IDs) in {t_read:.2f}s\n")

    val_series = full_df['value'].fillna('').astype(str)
    val_lower = val_series.str.lower()

    # -------------------------------------------------------------
    # 1. Filter for "adjustable" keyword in 'value' column
    # -------------------------------------------------------------
    print("-" * 68)
    print("Task 1: Generating adjustable.xlsx (Summary Sheet + Adjustable Items)...")
    t1 = time.time()
    adj_mask = val_lower.str.contains('adjustable', na=False)
    adj_df = full_df[adj_mask]
    adj_rows = len(adj_df)
    adj_web_ids = adj_df['web id'].nunique() if 'web id' in adj_df.columns else 0
    
    print(f"-> Found: {adj_rows:,} rows across {adj_web_ids:,} unique web IDs")
    print(f"-> Building Summary sheet and Data sheet...")
    generate_workbook(full_df, adj_df, adjustable_xlsx, data_sheet_name="Adjustable Items")
    t_adj = time.time() - t1
    print(f"-> Completed adjustable.xlsx in {t_adj:.2f}s\n")

    # -------------------------------------------------------------
    # 2. Filter for "resistance" OR "resistant" keyword in 'value' column
    # -------------------------------------------------------------
    print("-" * 68)
    print("Task 2: Generating resistance.xlsx (Summary Sheet + Resistance Items)...")
    t2 = time.time()
    res_mask = val_lower.str.contains(r'resistance|resistant', regex=True, na=False)
    res_df = full_df[res_mask]
    res_rows = len(res_df)
    res_web_ids = res_df['web id'].nunique() if 'web id' in res_df.columns else 0

    print(f"-> Found: {res_rows:,} rows across {res_web_ids:,} unique web IDs")
    print(f"-> Building Summary sheet and Data sheet...")
    generate_workbook(full_df, res_df, resistance_xlsx, data_sheet_name="Resistance Items")
    t_res = time.time() - t2
    print(f"-> Completed resistance.xlsx in {t_res:.2f}s\n")

    # -------------------------------------------------------------
    # Summary
    # -------------------------------------------------------------
    total_time = time.time() - t0
    print("=" * 68)
    print("Extraction Summary:")
    print(f"  • Total catalog items: {total_web_ids:,} unique items across 9 categories")
    print(f"  • adjustable.xlsx:     {adj_rows:,} rows ({adj_web_ids:,} unique items)")
    print(f"  • resistance.xlsx:     {res_rows:,} rows ({res_web_ids:,} unique items)")
    print(f"  • Both workbooks have 'Summary' sheet as starting position (index 0)")
    print(f"  • Total time elapsed:  {total_time:.2f}s")
    print("=" * 68)

if __name__ == '__main__':
    process_items_keywords()
