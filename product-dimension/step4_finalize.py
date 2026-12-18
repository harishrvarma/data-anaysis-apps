import pandas as pd
import os
import glob
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill, Alignment
from datetime import datetime

COLUMN_MAP = {
    "index": "INDEX", "web_id": "WEB ID", "duplicate_count": "DUPLICATE COUNT", "brand": "BRAND", "mfg_id": "MFG ID",
    "sku": "SKU", "mpn": "MPN", "part_number": "PART NUMBER", "identifier": "IDENTIFIER", "visibility": "VISIBILITY",
    "height": "HEIGHT", "m_height": "M HEIGHT",
    "width": "WIDTH", "m_width": "M WIDTH", "depth": "DEPTH", "m_depth": "M DEPTH",
    "system_dimension_missing": "SYSTEM MISSING", "mfr_dimension_missing": "MFR MISSING",
    "is_match": "MATCHED", "item_match": "ITEM MATCH", "height_issue": "HEIGHT ISSUE",
    "width_issue": "WIDTH ISSUE", "depth_issue": "DEPTH ISSUE",
    "height_swap_issue": "HEIGHT SWAPPED", "width_swap_issue": "WIDTH SWAPPED",
    "depth_swap_issue": "DEPTH SWAPPED",
}
MFR_COLS = {"m_height", "m_width", "m_depth"}

def load_dimension_compare():
    dc = pd.read_csv("output/dimension_compare.csv", dtype=str)
    return dc[dc["identifier"].notna() & (dc["identifier"].str.strip() != "")]

def add_missing_flags(dc):
    def is_missing(val):
        return pd.isna(val) or str(val).strip() in ("", "0", "0.0")

    dc["system_dimension_missing"] = dc[["height", "width", "depth"]].apply(lambda row: "Yes" if any(is_missing(v) for v in row) else "", axis=1)
    dc["mfr_dimension_missing"] = dc[["m_height", "m_width", "m_depth"]].apply(lambda row: "Yes" if any(is_missing(v) for v in row) else "", axis=1)
    return dc

def add_duplicate_count(dc):
    dc["duplicate_count"] = dc["web_id"].map(dc["web_id"].value_counts())
    return dc

def reorder_and_index(dc):
    dc = dc[list(COLUMN_MAP.keys())[1:]]
    dc.insert(0, "index", range(1, len(dc) + 1))
    return dc

def save_csv(dc):
    dc.rename(columns=COLUMN_MAP).to_csv("output/dimension_compare.csv", index=False)
    print(f"Done. {len(dc)} rows written to output/dimension_compare.csv")

def create_xlsx(dc):
    dc_xlsx = dc.rename(columns=COLUMN_MAP)
    LABEL_TO_KEY = {v: k for k, v in COLUMN_MAP.items()}
    dc_xlsx["MFG ID"] = pd.to_numeric(dc_xlsx["MFG ID"], errors="coerce").astype("Int64")

    timestamp = datetime.now().strftime("%Y%m%d-%H%M")
    xlsx_path = f"output/DIMENSION-REPORT-{timestamp}.xlsx"

    dc_xlsx.to_excel(xlsx_path, index=False)

    wb = load_workbook(xlsx_path)
    ws = wb.active
    ws.title = "DATA"

    CENTER_COLS = {"INDEX", "MFG ID", "DUPLICATE COUNT", "HEIGHT", "M HEIGHT", "WIDTH", "M WIDTH", "DEPTH", "M DEPTH",
                   "SYSTEM MISSING", "MFR MISSING", "MATCHED", "ITEM MATCH",
                   "HEIGHT ISSUE", "WIDTH ISSUE", "DEPTH ISSUE",
                   "HEIGHT SWAPPED", "WIDTH SWAPPED", "DEPTH SWAPPED"}
    center = Alignment(horizontal="center")
    fill_green = PatternFill(fill_type="solid", fgColor="90EE90")
    fill_blue = PatternFill(fill_type="solid", fgColor="87CEEB")

    for cell in ws[1]:
        key = LABEL_TO_KEY.get(cell.value, "")
        cell.font = Font(bold=True)
        cell.fill = fill_green if key in MFR_COLS else fill_blue
        if cell.value in CENTER_COLS:
            cell.alignment = center

    center_col_indices = {cell.column for cell in ws[1] if cell.value in CENTER_COLS}
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            if cell.column in center_col_indices:
                cell.alignment = center

    wb.save(xlsx_path)
    print(f"Done. {xlsx_path} written with styled headers.")
    return xlsx_path, dc_xlsx

def add_summary_sheet(xlsx_path, dc_xlsx):
    # deduplicate to item level (one row per web_id) for item-wise counts
    items = dc_xlsx.drop_duplicates(subset="WEB ID")
    summary = items.groupby("BRAND").agg(
        TOTAL=("BRAND", "count"),
        MATCHED=("ITEM MATCH", lambda x: (x == "Yes").sum()),
    ).reset_index()
    summary["NOT MATCHED"] = summary["TOTAL"] - summary["MATCHED"]

    wb = load_workbook(xlsx_path)
    ws_summary = wb.create_sheet("SUMMARY")

    headers = ["BRAND", "TOTAL", "MATCHED", "NOT MATCHED"]
    fmt_bold_blue = PatternFill(fill_type="solid", fgColor="87CEEB")
    SUMMARY_CENTER_COLS = {"TOTAL", "MATCHED", "NOT MATCHED"}
    center = Alignment(horizontal="center")

    for col_num, header in enumerate(headers, start=1):
        cell = ws_summary.cell(row=1, column=col_num, value=header)
        cell.font = Font(bold=True)
        cell.fill = fmt_bold_blue
        if header in SUMMARY_CENTER_COLS:
            cell.alignment = center

    for row_num, row in enumerate(summary.itertuples(index=False), start=2):
        for col_num, val in enumerate(row, start=1):
            cell = ws_summary.cell(row=row_num, column=col_num, value=val)
            if headers[col_num - 1] in SUMMARY_CENTER_COLS:
                cell.alignment = center

    wb.save(xlsx_path)
    print(f"Done. SUMMARY sheet added to {xlsx_path}.")


def main():
    dc = load_dimension_compare()
    dc = add_missing_flags(dc)
    dc = add_duplicate_count(dc)
    dc = reorder_and_index(dc)
    save_csv(dc)
    xlsx_path, dc_xlsx = create_xlsx(dc)
    add_summary_sheet(xlsx_path, dc_xlsx)

if __name__ == "__main__":
    main()
