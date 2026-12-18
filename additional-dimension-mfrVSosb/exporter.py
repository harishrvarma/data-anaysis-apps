#!/usr/bin/env python3
"""
Report Exporter

Handles exporting processed comparison records to:
- Excel (.xlsx) using xlsxwriter with custom styling (1cm sticky header, steel-blue,
  0.7cm row heights, vertical and horizontal centering).
- CSV (.csv) using pandas.
"""

from typing import Any, Dict, List
import pandas as pd
import xlsxwriter

from config import (
    OUTPUT_COLUMNS,
    CENTER_COLS,
    HEADER_ROW_HEIGHT,
    DATA_ROW_HEIGHT,
    HEADER_BG_COLOR,
    HEADER_FONT_COLOR,
    PART_ALT_BG_COLOR,
    PRODUCT_BORDER_COLOR,
    SUMMARY_HEADERS,
    SUMMARY_KEYS,
)
from processor import generate_brand_summary


def write_excel_output(records: List[Dict[str, Any]], output_path: str) -> None:
    """
    Exports report records to an Excel file using xlsxwriter with custom styling:
    - First sheet 'Summary': Brand-wise summary with sticky header and Total row.
    - Second sheet 'Dimension Comparison': Full row-by-row comparison details:
      - Sticky header with steel-blue (#4682B4) background and white bold centered text (1cm height).
      - Data rows vertically centered with 0.7cm height.
      - Center alignment for 'index', 'web_id', 'osb_status', and boolean flags.
      - Light sky blue background (#D4EEFC) for alternate parts (part_group_id: 2, 4, 6...).
      - Black bottom border at the bottom of the last row of each unique web_id.
    """
    print(f"Writing Excel report with xlsxwriter to: {output_path} ...")
    workbook = xlsxwriter.Workbook(output_path, {'strings_to_numbers': False})

    # Header format
    header_format = workbook.add_format({
        'bold': True,
        'font_color': HEADER_FONT_COLOR,
        'bg_color': HEADER_BG_COLOR,
        'align': 'center',
        'valign': 'vcenter',
        'border': 1,
        'border_color': '#D3D3D3',
    })

    # ---------------------------------------------------------
    # 1. Summary Sheet (1st sheet in xlsx)
    # ---------------------------------------------------------
    summary_sheet = workbook.add_worksheet('Summary')

    # Sticky total and header rows (rows 0 and 1)
    summary_sheet.freeze_panes(2, 0)
    summary_sheet.set_row(0, HEADER_ROW_HEIGHT)
    summary_sheet.set_row(1, HEADER_ROW_HEIGHT)

    # Total row brand format (matches header style with left alignment)
    total_brand_format = workbook.add_format({
        'bold': True,
        'font_color': HEADER_FONT_COLOR,
        'bg_color': HEADER_BG_COLOR,
        'align': 'left',
        'valign': 'vcenter',
        'border': 1,
        'border_color': '#D3D3D3',
    })

    # Summary data formats
    summary_brand_format = workbook.add_format({
        'align': 'left',
        'valign': 'vcenter',
        'border': 1,
        'border_color': '#E0E0E0',
    })
    summary_num_format = workbook.add_format({
        'align': 'center',
        'valign': 'vcenter',
        'border': 1,
        'border_color': '#E0E0E0',
    })

    # Write summary header row (Row 0)
    for col_idx, h_text in enumerate(SUMMARY_HEADERS):
        summary_sheet.write(0, col_idx, h_text, header_format)

    # Compute brand-wise summary and total summary
    total_summary, brand_summaries = generate_brand_summary(records)

    # Write sticky Total row (Row 1) below header
    for col_idx, k in enumerate(SUMMARY_KEYS):
        val = total_summary[k]
        fmt = total_brand_format if k == 'brand' else header_format
        summary_sheet.write(1, col_idx, val, fmt)

    # Write individual brand rows (Row 2 onwards)
    for idx, b_sum in enumerate(brand_summaries):
        row_idx = idx + 2
        summary_sheet.set_row(row_idx, DATA_ROW_HEIGHT)
        for col_idx, k in enumerate(SUMMARY_KEYS):
            val = b_sum[k]
            fmt = summary_brand_format if k == 'brand' else summary_num_format
            summary_sheet.write(row_idx, col_idx, val, fmt)

    # Auto-fit column widths for Summary sheet
    for col_idx, (h_text, k) in enumerate(zip(SUMMARY_HEADERS, SUMMARY_KEYS)):
        max_w = len(h_text)
        total_w = len(str(total_summary.get(k, '')))
        if total_w > max_w:
            max_w = total_w
        for b_sum in brand_summaries:
            val_w = len(str(b_sum.get(k, '')))
            if val_w > max_w:
                max_w = val_w
        summary_sheet.set_column(col_idx, col_idx, max(max_w + 4, 15))

    # ---------------------------------------------------------
    # 2. Dimension Comparison Sheet
    # ---------------------------------------------------------
    worksheet = workbook.add_worksheet('Dimension Comparison')

    # Cache for dynamically generated cell formats
    format_cache = {}

    def get_cell_format(align: str, is_alt_part: bool, is_last_row: bool):
        key = (align, is_alt_part, is_last_row)
        if key not in format_cache:
            props = {
                'align': align,
                'valign': 'vcenter',
                'top': 1,
                'top_color': '#E0E0E0',
                'left': 1,
                'left_color': '#E0E0E0',
                'right': 1,
                'right_color': '#E0E0E0',
            }
            if is_alt_part:
                props['bg_color'] = PART_ALT_BG_COLOR

            if is_last_row:
                props['bottom'] = 2
                props['bottom_color'] = PRODUCT_BORDER_COLOR
            else:
                props['bottom'] = 1
                props['bottom_color'] = '#E0E0E0'

            format_cache[key] = workbook.add_format(props)
        return format_cache[key]

    # Freeze header (sticky header) and set height
    worksheet.freeze_panes(1, 0)
    worksheet.set_row(0, HEADER_ROW_HEIGHT)

    # Write headers (Upper case with '_' replaced by space)
    for col_idx, col_name in enumerate(OUTPUT_COLUMNS):
        header_text = col_name.replace('_', ' ').upper()
        worksheet.write(0, col_idx, header_text, header_format)

    # Compute column max widths for auto-sizing
    col_widths = {col_name: len(col_name.replace('_', ' ')) for col_name in OUTPUT_COLUMNS}
    num_records = len(records)

    # Write data rows
    for i, r in enumerate(records):
        row_idx = i + 1
        worksheet.set_row(row_idx, DATA_ROW_HEIGHT)

        # Check if part_group_id is even (2, 4, 6...)
        pid = r.get('part_group_id', 0)
        try:
            is_alt_part = (int(pid) % 2 == 0) if pid else False
        except (ValueError, TypeError):
            is_alt_part = False

        # Check if this is the last row of the unique web_id
        current_wid = r.get('web_id', '')
        is_last_row = (i == num_records - 1) or (records[i + 1].get('web_id', '') != current_wid)

        for col_idx, col_name in enumerate(OUTPUT_COLUMNS):
            val = r.get(col_name, '')
            val_str = str(val) if val is not None else ''

            if len(val_str) > col_widths[col_name]:
                col_widths[col_name] = len(val_str)

            align = 'center' if col_name.lower() in CENTER_COLS else 'left'
            fmt = get_cell_format(align, is_alt_part, is_last_row)
            worksheet.write(row_idx, col_idx, val, fmt)

    # Set appropriate column widths
    for col_idx, col_name in enumerate(OUTPUT_COLUMNS):
        w = max(col_widths[col_name] + 3, 10)
        worksheet.set_column(col_idx, col_idx, min(w, 50))

    workbook.close()
    print("Excel report successfully created.")


def write_csv_output(records: List[Dict[str, Any]], output_path: str) -> None:
    """Exports report records to a CSV file."""
    print(f"Writing CSV report to: {output_path} ...")
    df = pd.DataFrame(records)[OUTPUT_COLUMNS]
    df.to_csv(output_path, index=False, encoding='utf-8')
    print("CSV report successfully created.")
