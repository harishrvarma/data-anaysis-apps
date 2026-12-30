"""Input file loading, column auto-detection, and CSV/XLSX output writers for all 3 deliverables."""

from __future__ import annotations

import csv
import logging
from pathlib import Path
from typing import Any, Dict, IO, List, Optional, Tuple, Union

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
import pandas as pd

from .config import (
    BRAND_COLUMN_CANDIDATES,
    CATEGORY_COLUMN_CANDIDATES,
    CATEGORY_PATH_COLUMN_CANDIDATES,
    NAME_COLUMN_CANDIDATES,
    URL_COLUMN_CANDIDATES,
    WEB_ID_COLUMN_CANDIDATES,
)

logger = logging.getLogger(__name__)

FileSource = Union[str, Path, IO[bytes]]


def detect_product_columns(df: pd.DataFrame) -> Dict[str, Optional[str]]:
    """Auto-detect key columns in the Product Master XLSX without hardcoding exact names."""
    cols = [str(c) for c in df.columns]
    lower_map = {c.strip().lower(): c for c in cols}

    def pick(candidates: List[str]) -> Optional[str]:
        for cand in candidates:
            if cand in lower_map:
                return lower_map[cand]
        for cand in candidates:
            for lc, orig in lower_map.items():
                if cand in lc:
                    return orig
        return None

    name_col = pick(NAME_COLUMN_CANDIDATES) or (cols[0] if cols else None)
    brand_col = pick(BRAND_COLUMN_CANDIDATES)
    category_path_col = pick(CATEGORY_PATH_COLUMN_CANDIDATES)
    # Match exact category column cleanly without picking category path first
    category_col = None
    for cand in CATEGORY_COLUMN_CANDIDATES:
        if cand in lower_map:
            category_col = lower_map[cand]
            break
    if category_col is None:
        category_col = pick(CATEGORY_COLUMN_CANDIDATES)
    web_id_col = pick(WEB_ID_COLUMN_CANDIDATES)
    url_col = pick(URL_COLUMN_CANDIDATES)

    return {
        "name_col": name_col,
        "brand_col": brand_col,
        "category_col": category_col,
        "category_path_col": category_path_col,
        "web_id_col": web_id_col,
        "url_col": url_col,
    }


def load_product_master(source: FileSource) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Load Product Master XLSX preserving original columns and identifiers."""
    df = pd.read_excel(source, engine="openpyxl")
    detected = detect_product_columns(df)
    meta = {
        "row_count": len(df),
        "column_count": len(df.columns),
        "columns": [str(c) for c in df.columns],
        "detected_columns": detected,
    }
    return df, meta


def load_attribute_master(source: FileSource, filename: str = "") -> pd.DataFrame:
    """Load Attribute Master or Category-Attribute table from CSV or XLSX."""
    name_hint = filename.lower() if filename else (str(source).lower() if isinstance(source, (str, Path)) else "")
    if name_hint.endswith((".xlsx", ".xls")):
        return pd.read_excel(source, engine="openpyxl", dtype=str)

    try:
        df = pd.read_csv(source, encoding="utf-8-sig", dtype=str, keep_default_na=True)
    except UnicodeDecodeError:
        if hasattr(source, "seek"):
            source.seek(0)
        df = pd.read_csv(source, encoding="latin-1", dtype=str, keep_default_na=True)
    return df


def export_all_products_csv(
    all_products_df: pd.DataFrame,
    output_path: Union[str, Path],
) -> Path:
    """
    Write Output 1 (all_products_extraction.csv) using Python's csv module with UTF-8 encoding:
    product ID, Category, Product Name, WebID, Brand, Data, Attributes, Format ID, other_attributes.
    """
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    df_export = all_products_df
    extra_defaults = {
        "other_attributes": "{}",
        "Unapproved Attributes": "",
        "Missing Attributes": "",
        "Missing Format ID": "",
        "UNIDENTIFIED": "",
    }
    missing_cols = [c for c in extra_defaults if c not in df_export.columns]
    if missing_cols:
        df_export = df_export.copy()
        for col_name in missing_cols:
            df_export[col_name] = extra_defaults[col_name]

    required_cols = [
        "product ID",
        "Category",
        "Product Name",
        "WebID",
        "Brand",
        "Data",
        "Attributes",
        "Format ID",
        "other_attributes",
        "Unapproved Attributes",
        "Missing Attributes",
        "Missing Format ID",
        "UNIDENTIFIED",
    ]
    with out.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, quoting=csv.QUOTE_MINIMAL)
        writer.writerow(required_cols)
        for row_tuple in df_export[required_cols].itertuples(index=False, name=None):
            writer.writerow(
                [
                    "{}" if (idx in (5, 8) and pd.isna(val)) else ("" if pd.isna(val) else str(val))
                    for idx, val in enumerate(row_tuple)
                ]
            )
    return out


def _sanitize_excel_cell(val: Any) -> Any:
    """Return None for empty/NaN cells so Excel treats them as truly blank, and strip illegal XML chars."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    if isinstance(val, (bool, int, float)):
        return val
    s = str(val)
    if s == "":
        return None
    if any(ord(ch) < 32 and ch not in ("\t", "\n", "\r") for ch in s):
        s = "".join(ch for ch in s if ord(ch) >= 32 or ch in ("\t", "\n", "\r"))
    return s if s != "" else None


def _append_styled_sheet(wb: openpyxl.Workbook, df: pd.DataFrame, sheet_name: str) -> None:
    """Append a cleanly styled worksheet to an OpenPyXL workbook."""
    ws = wb.create_sheet(title=sheet_name)

    headers = [str(c) for c in df.columns]
    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")

    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="left", vertical="center")

    for row_tuple in df.itertuples(index=False, name=None):
        ws.append([_sanitize_excel_cell(v) for v in row_tuple])

    ws.freeze_panes = "A2"
    for col_idx, col_name in enumerate(headers, start=1):
        sample_vals = (
            ["" if pd.isna(v) else str(v) for v in df.iloc[:100, col_idx - 1].tolist()]
            if len(df) > 0
            else []
        )
        max_len = max([len(col_name)] + [min(len(v), 55) for v in sample_vals])
        ws.column_dimensions[get_column_letter(col_idx)].width = min(max(max_len + 4, 12), 60)


def export_styled_xlsx(
    df: pd.DataFrame,
    sheet_name: str,
    output_path: Union[str, Path],
) -> Path:
    """Write a single-sheet styled Excel workbook (with truly None blanks)."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    wb = openpyxl.Workbook()
    if wb.active is not None:
        wb.remove(wb.active)

    _append_styled_sheet(wb, df, sheet_name)
    wb.save(out)
    return out


def export_formats_and_patterns_xlsx(
    category_patterns_df: pd.DataFrame,
    unique_formats_df: pd.DataFrame,
    output_path: Union[str, Path],
) -> Path:
    """
    Write combined Excel workbook (unique_product_name_formats.xlsx) with two sheets:
    1. Unique Category Patterns (deduplicated per Category + Attributes, general order)
    2. Unique Ordered Formats (global ordered formats with col_1..col_N)
    """
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    wb = openpyxl.Workbook()
    if wb.active is not None:
        wb.remove(wb.active)

    _append_styled_sheet(wb, category_patterns_df, "Unique Category Patterns")
    _append_styled_sheet(wb, unique_formats_df, "Unique Ordered Formats")

    wb.save(out)
    return out
