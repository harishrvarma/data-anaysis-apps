"""Unit tests for category-scoped attribute_id extraction, global Format IDs, and all 3 outputs."""

from __future__ import annotations

import csv
import importlib
import json
from pathlib import Path

import openpyxl
import pandas as pd

_PKG = Path(__file__).resolve().parent.parent.name
ExtractionConfig = importlib.import_module(f"{_PKG}.config").ExtractionConfig
_pipeline_mod = importlib.import_module(f"{_PKG}.pipeline")
run_extraction_pipeline = _pipeline_mod.run_extraction_pipeline
save_all_outputs = _pipeline_mod.save_all_outputs


def test_category_scoped_attribute_id_and_three_outputs(tmp_path: Path) -> None:
    products_df = pd.DataFrame(
        {
            "PRODUCT ID": ["101", "102", "103"],
            "PRODUCT NAME": [
                'ACME Estrella 32" Chest, in "White"',
                "ACME Estrella Chest in White",
                "Nordic Table in Black",
            ],
            "CATEGORY ID": ["10", "20", "30"],
            "PRODUCT CATEGORY": ["Chests", "Beds", "Tables"],
            "PRODUCT CATEGORY PATH": ["Bedroom/Chests", "Bedroom/Beds", "Dining/Tables"],
            "BRAND": ["ACME", "ACME", "IKEA"],
            "WEB ID": ["qb101", "qb102", "qb103"],
        }
    )
    attributes_df = pd.DataFrame(
        [
            ("133", "brand", "Brand", "ACME"),
            ("133", "brand", "Brand", "IKEA"),
            ("224", "collection_type", "Collection", "Estrella Collection"),
            ("224", "collection_type", "Collection", "Nordic Collection"),
            ("217", "ptype", "PType", "Chest"),
            ("217", "ptype", "PType", "Table"),
            ("221", "color", "Color", "White"),
            ("221", "color", "Color", "Black"),
            ("453", "size", "Size", '32"'),
        ],
        columns=["ATTRIBUTE_ID", "ATTRIBUTE_CODE", "FRONTEND_LABEL", "OPTION"],
    )
    # Category 10 (Chests) allows 133, 224, 217, 221 (does NOT allow 453 Size -> 32" must NOT match!)
    # Category 20 (Beds) allows 133, 224, 217, 221 -> same 4 attributes as 101 -> MUST share same Format ID!
    # Category 30 (Tables) allows 224, 217, 221
    cat_attrs_df = pd.DataFrame(
        [
            ("10", "Bedroom/Chests", "133", "Brand"),
            ("10", "Bedroom/Chests", "224", "Collection"),
            ("10", "Bedroom/Chests", "217", "PType"),
            ("10", "Bedroom/Chests", "221", "Color"),
            ("20", "Bedroom/Beds", "133", "Brand"),
            ("20", "Bedroom/Beds", "224", "Collection"),
            ("20", "Bedroom/Beds", "217", "PType"),
            ("20", "Bedroom/Beds", "221", "Color"),
            ("30", "Dining/Tables", "224", "Collection"),
            ("30", "Dining/Tables", "217", "PType"),
            ("30", "Dining/Tables", "221", "Color"),
        ],
        columns=["CATEGORY ID", "CATEGORY", "ATTRIBUTE ID", "ATTRIBUTE NAME"],
    )

    cfg = ExtractionConfig(enable_fuzzy=False, include_ref_brand_in_json=False)
    res = run_extraction_pipeline(
        products_df=products_df,
        attributes_df=attributes_df,
        name_col="PRODUCT NAME",
        brand_col="BRAND",
        category_col="PRODUCT CATEGORY",
        category_path_col="PRODUCT CATEGORY PATH",
        category_id_col="CATEGORY ID",
        product_id_col="PRODUCT ID",
        web_id_col="WEB ID",
        approved_df=cat_attrs_df,
        config=cfg,
    )
    outputs = save_all_outputs(res, output_dir=tmp_path)

    # 1. Verify Output 1: all_products_extraction.csv
    with outputs["all_products_extraction.csv"].open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0] == [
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
    assert len(rows) == 4
    # Size (453) is NOT mapped to Category 10 -> must NOT appear in Data or Attributes, MUST appear in other_attributes & Missing Format
    assert "Size" not in json.loads(rows[1][5])
    assert json.loads(rows[1][8]) == {"Size": '32"'}
    assert rows[1][6] == "Brand, Collection, PType, Color"
    assert rows[1][9] == "Size"
    assert rows[1][10] == "Brand, Collection, PType, Size, Color"
    assert rows[1][11] == "MF001"
    assert rows[1][12] == ""
    assert rows[2][12] == ""
    assert rows[3][12] == ""
    # Rows 102 & 103 have no unapproved attributes -> Missing Format ID is empty
    assert rows[2][11] == ""
    assert rows[3][11] == ""
    # Rows 101 and 102 have identical approved Attributes -> MUST have identical global Approved Format ID
    assert rows[1][7] == rows[2][7] == "F001"
    assert rows[3][7] == "F002"

    # 2a. Verify Output 2a: category-wise-name-formats-mapped-attributes.xlsx (approved only, exact original columns)
    wb2 = openpyxl.load_workbook(outputs["category-wise-name-formats-mapped-attributes.xlsx"])
    assert wb2.sheetnames == ["Category Mapped Formats"]
    ws2 = wb2["Category Mapped Formats"]
    hdr2 = [c.value for c in ws2[1]]
    assert hdr2[:12] == [
        "Category",
        "Product Name",
        "Product Brand",
        "WebID",
        "Data",
        "Format ID",
        "Total Items",
        "Match Pattern Items",
        "Match Pattern Percentage",
        "Attribute Used Count",
        "Attributes",
        "Sequence",
    ]
    assert "Size" not in hdr2[12:]
    mapped_fids = [ws2.cell(row=r, column=6).value for r in range(2, ws2.max_row + 1)]
    assert all(fid.startswith("F") and not fid.startswith("MF") for fid in mapped_fids)
    wb2.close()

    # 2b. Verify Output 2b: category-wise-name-formats-all-attributes.xlsx (mixed Missing MF### + Approved F###)
    wb2a = openpyxl.load_workbook(outputs["category-wise-name-formats-all-attributes.xlsx"])
    assert wb2a.sheetnames == ["Category All Formats"]
    ws2a = wb2a["Category All Formats"]
    hdr2a = [c.value for c in ws2a[1]]
    assert hdr2a[:14] == [
        "Category",
        "Product Name",
        "Product Brand",
        "WebID",
        "Data",
        "Format ID",
        "Format Type",
        "Total Items",
        "Match Pattern Items",
        "Match Pattern Percentage",
        "Attribute Used Count",
        "Attributes",
        "Unapproved Attributes",
        "Sequence",
    ]
    assert ws2a.max_row == 4  # 3 products: Chests (MF001), Beds (F001), Tables (F002)
    rows_by_cat = {
        ws2a.cell(row=r, column=1).value: [ws2a.cell(row=r, column=c).value for c in range(1, 15)]
        for r in range(2, ws2a.max_row + 1)
    }
    assert rows_by_cat["Chests"][5] == "MF001"
    assert rows_by_cat["Chests"][6] == "Missing"
    assert rows_by_cat["Chests"][11] == "Brand, Collection, PType, Size, Color"
    assert rows_by_cat["Chests"][12] == "Size"
    assert rows_by_cat["Beds"][5] == "F001"
    assert rows_by_cat["Beds"][6] == "Approved"
    assert rows_by_cat["Tables"][5] == "F002"
    assert rows_by_cat["Tables"][6] == "Approved"
    assert "Size" in hdr2a[14:]
    wb2a.close()

    # 3. Verify Output 3: format-records.xlsx
    wb3 = openpyxl.load_workbook(outputs["format-records.xlsx"])
    assert wb3.sheetnames == ["Format Records"]
    ws3 = wb3["Format Records"]
    hdr3 = [c.value for c in ws3[1]]
    assert hdr3 == ["Format ID", "Format Type", "Attributes", "Unapproved Attributes", "Attribute Used Count", "Total Products"]
    assert ws3.cell(row=2, column=1).value == "F001"
    assert ws3.cell(row=2, column=2).value == "Approved"
    assert ws3.cell(row=2, column=6).value == 2  # 2 products across Chests & Beds share F001
    assert ws3.cell(row=3, column=1).value == "F002"
    assert ws3.cell(row=3, column=6).value == 1
    assert ws3.cell(row=4, column=1).value == "MF001"
    assert ws3.cell(row=4, column=2).value == "Missing"
    assert ws3.cell(row=4, column=4).value == "Size"
    assert ws3.cell(row=4, column=6).value == 1
    wb3.close()
