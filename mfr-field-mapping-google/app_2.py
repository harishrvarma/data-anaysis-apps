"""
app_2.py
--------
Brand-Wise Excel Output Generator Engine.

Reads report.xlsx and c-a.csv to produce individual brand Excel files in output/.
Each brand file contains 3 sheets:
1. Category-Summary (Category metrics, totals & found ratios formatted as 0.00%)
2. Attribute-Summary (Unique attributes, category counts, mapped fields & counts)
3. Report (Exploded rows per mapped field with alternating Light Gray/White row shading)
"""

import csv
import os
import re
import openpyxl
from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
from openpyxl.utils import get_column_letter

# ─────────────────────────────────────────────────────────────────────────────
# PATHS & CONFIG
# ─────────────────────────────────────────────────────────────────────────────
BASE_DIR    = os.path.dirname(os.path.abspath(__file__))
REPORT_FILE = os.path.join(BASE_DIR, "report.xlsx")
C_A_FILE    = os.path.join(BASE_DIR, "c-a.csv")
OUTPUT_DIR  = os.path.join(BASE_DIR, "output")


def sanitize_filename(name: str) -> str:
    if not name:
        return "unnamed_brand"
    sanitized = re.sub(r'[\\/*?:"<>|]', '_', str(name)).strip()
    return sanitized if sanitized else "unnamed_brand"


def load_report_rows(report_file: str):
    if not os.path.exists(report_file):
        print(f"[ERROR] {report_file} not found. Run app.py first.")
        return []

    print(f"\n=== Step 1: Loading report records from {os.path.basename(report_file)} ===")
    wb = openpyxl.load_workbook(report_file, data_only=True)
    ws = wb["Report"]

    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        print("[ERROR] report.xlsx is empty.")
        return []

    # Standardize column headers to lowercase_with_underscores
    raw_headers = list(rows[0])
    headers = [str(h or '').strip().lower().replace(" ", "_") for h in raw_headers]

    output_rows = []
    for r in rows[1:]:
        row_dict = dict(zip(headers, r))
        output_rows.append(row_dict)

    print(f"[OK] Loaded {len(output_rows):,} rows from report.xlsx")
    return output_rows


def generate_brand_files(output_rows):
    print("\n=== Step 2: Preparing Brand-Wise Excel Files in output/ ===")
    if not os.path.exists(C_A_FILE):
        print(f"[WARNING] {C_A_FILE} not found. Skipping brand file generation.")
        return

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    # 1. Map (brand_name, match_field) -> set of matched field_codes
    brand_attr_to_codes = {}
    all_brands = set()

    for r in output_rows:
        b_name = str(r.get("brand_name", "") or "").strip()
        m_field = str(r.get("match_field", "") or "").strip()
        f_code = str(r.get("field_code", "") or "").strip()

        if b_name:
            all_brands.add(b_name)

        if b_name and m_field and f_code:
            key = (b_name, m_field)
            if key not in brand_attr_to_codes:
                brand_attr_to_codes[key] = set()
            brand_attr_to_codes[key].add(f_code)

    # 2. Read c-a.csv for base category-attribute rows
    c_a_by_brand = {}
    c_a_all_templates = []
    seen_templates = set()

    with open(C_A_FILE, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            b = str(row.get("BRAND", "") or "").strip()
            cat = str(row.get("CATEGORY", "") or "").strip()
            attr = str(row.get("ATTRIBUTE", "") or "").strip()
            t = str(row.get("TYPE", "") or "").strip()

            rec = {"category": cat, "attribute": attr, "type": t}

            if b:
                all_brands.add(b)
                if b not in c_a_by_brand:
                    c_a_by_brand[b] = []
                c_a_by_brand[b].append(rec)

            tpl = (cat, attr, t)
            if tpl not in seen_templates:
                seen_templates.add(tpl)
                c_a_all_templates.append(rec)

    sorted_brands = [b for b in sorted(all_brands) if b]
    total_brands = len(sorted_brands)
    print(f"[OK] Total unique brands identified: {total_brands:,}")

    # Openpyxl Styles
    yellow_fill = PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")  # Light Yellow
    gray_fill   = PatternFill(start_color="F2F2F2", end_color="F2F2F2", fill_type="solid")  # Light Gray
    white_fill  = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")  # White
    bold_font   = Font(bold=True, name="Calibri", size=11)
    left_valign = Alignment(vertical="center", horizontal="left")
    center_valign = Alignment(vertical="center", horizontal="center")
    right_valign = Alignment(vertical="center", horizontal="right")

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

    # Headers for Category-Summary, Attribute-Summary, and Report sheets (Title Case, '_' replaced with space)
    raw_cat_summary_headers = [
        "category", "general_total", "specific_total", "general_found", "specific_found",
        "general_not_found", "specific_not_found", "general_found_ratio", "specific_found_ratio", "total_found_ratio"
    ]
    cat_summary_headers = [col.replace("_", " ").title() for col in raw_cat_summary_headers]

    raw_attr_summary_headers = ["attribute", "type", "category_count", "mapped_fields", "mapped_fields_count"]
    attr_summary_headers = [col.replace("_", " ").title() for col in raw_attr_summary_headers]

    raw_report_headers = ["Brand", "category", "attribute", "type", "mapped_fields_count", "mapped_fields"]
    report_headers = [col.replace("_", " ").title() for col in raw_report_headers]

    generated_count = 0

    for idx, b_name in enumerate(sorted_brands, start=1):
        templates = c_a_by_brand.get(b_name, c_a_all_templates)

        wb = openpyxl.Workbook()

        # Sheet 1: Category-Summary
        ws_cat_summary = wb.active
        ws_cat_summary.title = "Category-Summary"
        ws_cat_summary.freeze_panes = "A2"

        # Sheet 2: Attribute-Summary
        ws_attr_summary = wb.create_sheet(title="Attribute-Summary")
        ws_attr_summary.freeze_panes = "A2"

        # Sheet 3: Report
        ws_report = wb.create_sheet(title="Report")
        ws_report.freeze_panes = "A2"

        # Format Category-Summary Headers
        ws_cat_summary.append(cat_summary_headers)
        ws_cat_summary.row_dimensions[1].height = 25
        for col_idx in range(1, len(cat_summary_headers) + 1):
            cell = ws_cat_summary.cell(row=1, column=col_idx)
            cell.fill = yellow_fill
            cell.font = bold_font
            cell.alignment = left_valign if col_idx == 1 else center_valign
            cell.border = header_border

        # Format Attribute-Summary Headers
        ws_attr_summary.append(attr_summary_headers)
        ws_attr_summary.row_dimensions[1].height = 25
        for col_idx in range(1, len(attr_summary_headers) + 1):
            cell = ws_attr_summary.cell(row=1, column=col_idx)
            cell.fill = yellow_fill
            cell.font = bold_font
            cell.alignment = left_valign if col_idx in [1, 4] else center_valign
            cell.border = header_border

        # Format Report Headers
        ws_report.append(report_headers)
        ws_report.row_dimensions[1].height = 25
        for col_idx in range(1, len(report_headers) + 1):
            cell = ws_report.cell(row=1, column=col_idx)
            cell.fill = yellow_fill
            cell.font = bold_font
            cell.alignment = left_valign if col_idx != 5 else center_valign
            cell.border = header_border

        # Process data rows for Report & aggregate Category & Attribute statistics
        cat_summary = {}
        attr_summary = {}
        report_row_counter = 1
        current_cat_attr = None
        color_toggle = False

        for tpl in templates:
            cat = tpl["category"]
            attr = tpl["attribute"]
            t_val = tpl["type"]

            # Toggle row fill color when (category, attribute) combination changes
            cat_attr_key = (cat, attr)
            if cat_attr_key != current_cat_attr:
                current_cat_attr = cat_attr_key
                color_toggle = not color_toggle

            row_fill = gray_fill if color_toggle else white_fill

            matched_codes = sorted(list(brand_attr_to_codes.get((b_name, attr), set())))
            mapped_fields_cnt = len(matched_codes)
            is_found = (mapped_fields_cnt > 0)

            # Write Report row(s) - repeat whole row for each matched field if > 1
            if matched_codes:
                for code in matched_codes:
                    report_row_counter += 1
                    report_row_values = [b_name, cat, attr, t_val, mapped_fields_cnt, code]
                    ws_report.append(report_row_values)
                    ws_report.row_dimensions[report_row_counter].height = 22.5

                    for col_idx in range(1, len(report_headers) + 1):
                        cell = ws_report.cell(row=report_row_counter, column=col_idx)
                        cell.alignment = left_valign if col_idx != 5 else center_valign
                        cell.border = data_border
                        cell.fill = row_fill
            else:
                report_row_counter += 1
                report_row_values = [b_name, cat, attr, t_val, 0, ""]
                ws_report.append(report_row_values)
                ws_report.row_dimensions[report_row_counter].height = 22.5

                for col_idx in range(1, len(report_headers) + 1):
                    cell = ws_report.cell(row=report_row_counter, column=col_idx)
                    cell.alignment = left_valign if col_idx != 5 else center_valign
                    cell.border = data_border
                    cell.fill = row_fill

            # Aggregate Category-Summary metrics
            if cat not in cat_summary:
                cat_summary[cat] = {
                    "general_total": 0,
                    "specific_total": 0,
                    "general_found": 0,
                    "specific_found": 0
                }

            if t_val.upper().startswith("GENERAL"):
                cat_summary[cat]["general_total"] += 1
                if is_found:
                    cat_summary[cat]["general_found"] += 1
            else:
                cat_summary[cat]["specific_total"] += 1
                if is_found:
                    cat_summary[cat]["specific_found"] += 1

            # Aggregate Attribute-Summary metrics
            if attr not in attr_summary:
                attr_summary[attr] = {
                    "type": t_val,
                    "categories": set()
                }
            attr_summary[attr]["categories"].add(cat)

        # Populate Category-Summary Sheet
        for s_idx, (cat, stats) in enumerate(cat_summary.items(), start=2):
            g_tot = stats["general_total"]
            s_tot = stats["specific_total"]
            g_fnd = stats["general_found"]
            s_fnd = stats["specific_found"]

            g_nfnd = g_tot - g_fnd
            s_nfnd = s_tot - s_fnd

            g_ratio = (g_fnd / g_tot) if g_tot > 0 else 0.0
            s_ratio = (s_fnd / s_tot) if s_tot > 0 else 0.0

            tot_fnd = g_fnd + s_fnd
            tot_all = g_tot + s_tot
            tot_ratio = (tot_fnd / tot_all) if tot_all > 0 else 0.0

            summary_row = [cat, g_tot, s_tot, g_fnd, s_fnd, g_nfnd, s_nfnd, g_ratio, s_ratio, tot_ratio]
            ws_cat_summary.append(summary_row)
            ws_cat_summary.row_dimensions[s_idx].height = 22.5

            for col_idx in range(1, len(cat_summary_headers) + 1):
                cell = ws_cat_summary.cell(row=s_idx, column=col_idx)
                cell.border = data_border

                if col_idx == 1:
                    cell.alignment = left_valign
                elif col_idx in [8, 9, 10]:
                    cell.alignment = right_valign
                    cell.number_format = '0.00%'
                else:
                    cell.alignment = center_valign

        # Populate Attribute-Summary Sheet
        for a_idx, (attr, a_info) in enumerate(attr_summary.items(), start=2):
            t_val = a_info["type"]
            cat_cnt = len(a_info["categories"])
            matched_codes = sorted(list(brand_attr_to_codes.get((b_name, attr), set())))
            mapped_fields_str = " || ".join(matched_codes) if matched_codes else ""
            mapped_fields_cnt = len(matched_codes)

            attr_summary_row = [attr, t_val, cat_cnt, mapped_fields_str, mapped_fields_cnt]
            ws_attr_summary.append(attr_summary_row)
            ws_attr_summary.row_dimensions[a_idx].height = 22.5

            for col_idx in range(1, len(attr_summary_headers) + 1):
                cell = ws_attr_summary.cell(row=a_idx, column=col_idx)
                cell.border = data_border
                if col_idx in [1, 4]:
                    cell.alignment = left_valign
                else:
                    cell.alignment = center_valign

        # Auto-adjust column widths for Category-Summary Sheet
        for col_idx, col_name in enumerate(cat_summary_headers, start=1):
            col_letter = get_column_letter(col_idx)
            max_len = len(col_name)
            for r_cell in ws_cat_summary.iter_rows(min_row=2, max_row=len(cat_summary) + 1, min_col=col_idx, max_col=col_idx, values_only=True):
                if r_cell and r_cell[0] is not None:
                    val_str = f"{r_cell[0]:.2%}" if isinstance(r_cell[0], float) else str(r_cell[0])
                    max_len = max(max_len, len(val_str))
            ws_cat_summary.column_dimensions[col_letter].width = min(max(max_len + 4, 14), 60)

        # Auto-adjust column widths for Attribute-Summary Sheet
        for col_idx, col_name in enumerate(attr_summary_headers, start=1):
            col_letter = get_column_letter(col_idx)
            max_len = len(col_name)
            for r_cell in ws_attr_summary.iter_rows(min_row=2, max_row=len(attr_summary) + 1, min_col=col_idx, max_col=col_idx, values_only=True):
                if r_cell and r_cell[0] is not None:
                    max_len = max(max_len, len(str(r_cell[0])))
            ws_attr_summary.column_dimensions[col_letter].width = min(max(max_len + 4, 14), 60)

        # Auto-adjust column widths for Report Sheet
        for col_idx, col_name in enumerate(report_headers, start=1):
            col_letter = get_column_letter(col_idx)
            max_len = len(col_name)
            for r_cell in ws_report.iter_rows(min_row=2, max_row=min(report_row_counter, 2000), min_col=col_idx, max_col=col_idx, values_only=True):
                if r_cell and r_cell[0] is not None:
                    max_len = max(max_len, len(str(r_cell[0])))
            ws_report.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 60)

        sanitized_bname = sanitize_filename(b_name)
        brand_file_path = os.path.join(OUTPUT_DIR, f"{sanitized_bname}.xlsx")
        wb.save(brand_file_path)
        generated_count += 1
        print(f"  ... [{generated_count}/{total_brands}] Created brand file: '{sanitized_bname}.xlsx'")

    print(f"\n[OK] Generated {generated_count} brand-wise Excel files in '{OUTPUT_DIR}'")


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    output_rows = load_report_rows(REPORT_FILE)
    if output_rows:
        generate_brand_files(output_rows)
    print("Done.")
