"""
app.py
------
Reads attribute-extract-json.csv, parses response_json column (JSON dictionary),
expands each attribute key-value into a separate row, and writes to both final.xlsx and final.csv.

Updates & Customizations:
  - Row Height: 22.5pt (1.5 * standard 15pt height).
  - ATTRIBUTE column is LEFT ALIGNED.
  - IS NEW column values are CAPITALIZED (e.g., 'no' -> 'No', 'partial' -> 'Partial', 'yes' -> 'Yes').
  - Excluded columns: 'response_json', 'Original Short Description', 'Original Long Description', 'Type'.
  - 'Original Short Description' and 'Original Long Description' are combined into 'Description'.
  - PRODUCT URL: Clickable hyperlink in Excel, formatted with light blue text (#2563EB) & single underline.
  - Freeze Panes: Top header row (Row 1) and main metadata columns (Columns A-H) are frozen (freeze_panes = 'I2').
  - Header: UPPERCASE, underscore replaced with space. Fill: Light neutral (#F2F4F7).
  - Vertical Alignment: Center.
  - Main product metadata is written ONLY on the first attribute row for each product.
"""

import csv
import json
import os
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

BASE_DIR    = os.path.dirname(os.path.abspath(__file__))
INPUT_FILE  = os.path.join(BASE_DIR, "attribute-extract-json.csv")
OUTPUT_CSV  = os.path.join(BASE_DIR, "final.csv")
OUTPUT_XLSX = os.path.join(BASE_DIR, "final.xlsx")

EXCLUDE_COLS = {"response_json", "Original Short Description", "Original Long Description", "Type"}


def process():
    try:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Final Attributes"
        ws.views.sheetView[0].showGridLines = True

        # Freeze top header row and main metadata columns (A to H) -> Freeze cell I2
        ws.freeze_panes = "I2"

        with open(INPUT_FILE, newline="", encoding="utf-8-sig") as f_in:
            reader = csv.DictReader(f_in)
            src_fields = list(reader.fieldnames or [])

            # Build metadata columns list, replacing Original Short/Long Description with 'Description' and excluding 'Type'
            meta_cols = []
            desc_inserted = False

            for col in src_fields:
                if col in ("Original Short Description", "Original Long Description"):
                    if not desc_inserted:
                        meta_cols.append("Description")
                        desc_inserted = True
                elif col not in EXCLUDE_COLS:
                    meta_cols.append(col)

            if not desc_inserted:
                meta_cols.append("Description")

            out_fields = meta_cols + ["attribute", "option", "reason", "is_new"]

            # Header Display Names: UPPERCASE & '_' replaced with space
            header_display_names = [col.replace("_", " ").upper() for col in out_fields]

            # 1. Header Styling
            ws.append(header_display_names)
            ws.row_dimensions[1].height = 28.0

            header_fill   = PatternFill(start_color="F2F4F7", end_color="F2F4F7", fill_type="solid")
            header_font   = Font(name="Segoe UI", size=10, bold=True, color="1E293B")
            header_align  = Alignment(horizontal="center", vertical="center", wrap_text=True)
            header_border = Border(
                left=Side(style="thin", color="CBD5E1"),
                right=Side(style="thin", color="CBD5E1"),
                top=Side(style="thin", color="CBD5E1"),
                bottom=Side(style="medium", color="64748B")
            )

            for col_idx in range(1, len(header_display_names) + 1):
                cell = ws.cell(row=1, column=col_idx)
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = header_align
                cell.border = header_border

            # 2. Content Row Styling
            cell_font         = Font(name="Segoe UI", size=9.5, color="0F172A")
            url_font          = Font(name="Segoe UI", size=9.5, color="2563EB", underline="single")
            cell_align_center = Alignment(horizontal="center", vertical="center")
            cell_align_left   = Alignment(horizontal="left", vertical="center", wrap_text=True)
            cell_border       = Border(
                left=Side(style="thin", color="E2E8F0"),
                right=Side(style="thin", color="E2E8F0"),
                top=Side(style="thin", color="E2E8F0"),
                bottom=Side(style="thin", color="E2E8F0")
            )

            blank_base = {col: "" for col in meta_cols}
            row_idx = 1  # Row 1 is header
            total_src = 0
            total_out = 0

            # Open CSV output writer simultaneously
            csv_f = open(OUTPUT_CSV, "w", newline="", encoding="utf-8")
            csv_writer = csv.DictWriter(csv_f, fieldnames=out_fields)
            csv_writer.writeheader()

            for row in reader:
                total_src += 1
                response_json_raw = row.get("response_json", "")

                # Combine Short Description and Long Description
                short_desc = str(row.get("Original Short Description", "") or "").strip()
                long_desc  = str(row.get("Original Long Description", "") or "").strip()

                if short_desc and long_desc:
                    combined_desc = f"{short_desc}\n\n{long_desc}"
                elif short_desc:
                    combined_desc = short_desc
                elif long_desc:
                    combined_desc = long_desc
                else:
                    combined_desc = ""

                # Build first base row with combined Description
                first_base_row = {}
                for col in meta_cols:
                    if col == "Description":
                        first_base_row["Description"] = combined_desc
                    else:
                        first_base_row[col] = row.get(col, "")

                data = None
                if response_json_raw:
                    try:
                        data = json.loads(response_json_raw)
                    except Exception:
                        pass

                if isinstance(data, dict) and data:
                    first_attr = True
                    for attr_name, attr_data in data.items():
                        total_out += 1
                        row_idx += 1

                        out_row = dict(first_base_row) if first_attr else dict(blank_base)
                        first_attr = False

                        out_row["attribute"] = attr_name

                        if isinstance(attr_data, dict):
                            opt = attr_data.get("option", "")
                            if isinstance(opt, list):
                                opt_str = " | ".join(str(x) for x in opt)
                            else:
                                opt_str = str(opt) if opt is not None else ""

                            raw_is_new = str(attr_data.get("is_new", "") or "").strip()

                            out_row["option"] = opt_str
                            out_row["reason"] = str(attr_data.get("reason", ""))
                            out_row["is_new"] = raw_is_new.capitalize() if raw_is_new else ""
                        else:
                            out_row["option"] = str(attr_data)
                            out_row["reason"] = ""
                            out_row["is_new"] = ""

                        # Write to CSV
                        csv_writer.writerow(out_row)

                        # Write to Excel
                        row_values = [out_row[col] for col in out_fields]
                        ws.append(row_values)
                        ws.row_dimensions[row_idx].height = 22.5  # Row height: 1.5 * 15pt = 22.5pt

                        # Style cells (valign: center)
                        for c_idx in range(1, len(out_fields) + 1):
                            c_cell = ws.cell(row=row_idx, column=c_idx)
                            col_name = out_fields[c_idx - 1]

                            c_cell.border = cell_border

                            # Hyperlink formatting for Product Url
                            if col_name == "Product Url" and c_cell.value:
                                url_val = str(c_cell.value).strip()
                                c_cell.hyperlink = url_val
                                c_cell.font = url_font
                                c_cell.alignment = cell_align_left
                            else:
                                c_cell.font = cell_font
                                if col_name in ["Web Id", "status", "is_new", "Category", "Brand"]:
                                    c_cell.alignment = cell_align_center
                                else:
                                    c_cell.alignment = cell_align_left
                else:
                    total_out += 1
                    row_idx += 1
                    out_row = dict(first_base_row)
                    out_row.update({"attribute": "", "option": "", "reason": "", "is_new": ""})
                    csv_writer.writerow(out_row)
                    ws.append([out_row[col] for col in out_fields])
                    ws.row_dimensions[row_idx].height = 22.5

                    for c_idx in range(1, len(out_fields) + 1):
                        c_cell = ws.cell(row=row_idx, column=c_idx)
                        col_name = out_fields[c_idx - 1]

                        c_cell.border = cell_border
                        if col_name == "Product Url" and c_cell.value:
                            url_val = str(c_cell.value).strip()
                            c_cell.hyperlink = url_val
                            c_cell.font = url_font
                            c_cell.alignment = cell_align_left
                        else:
                            c_cell.font = cell_font
                            c_cell.alignment = cell_align_left

            csv_f.close()

            # Set Column Widths
            for col in ws.columns:
                col_letter = get_column_letter(col[0].column)
                header_name = header_display_names[col[0].column - 1]

                if "DESCRIPTION" in header_name or "PROMPT" in header_name or "REASON" in header_name:
                    ws.column_dimensions[col_letter].width = 45
                elif "URL" in header_name:
                    ws.column_dimensions[col_letter].width = 35
                elif "NAME" in header_name:
                    ws.column_dimensions[col_letter].width = 32
                elif "OPTION" in header_name:
                    ws.column_dimensions[col_letter].width = 25
                else:
                    ws.column_dimensions[col_letter].width = max(len(header_name) + 4, 16)

        wb.save(OUTPUT_XLSX)
        print(f"\n[OK] final.xlsx generated successfully -> {OUTPUT_XLSX}")
        print(f"[OK] final.csv generated successfully -> {OUTPUT_CSV}")
        print(f"\n== Summary =======================")
        print(f"  Source rows read   : {total_src:,}")
        print(f"  Final rows written : {total_out:,}")
        print(f"==================================\n")

    except PermissionError:
        print(f"\n[ERROR] Permission denied for '{OUTPUT_XLSX}' or '{OUTPUT_CSV}'. Please close Excel/CSV file if it is open and re-run the script.\n")


if __name__ == "__main__":
    process()
