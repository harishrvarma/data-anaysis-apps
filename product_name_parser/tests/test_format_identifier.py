"""Unit tests for deterministic Format ID assignment and order-independent Category Attribute Patterns."""

from __future__ import annotations

import json
import pandas as pd

from product_name_parser.attribute_analyser import analyze_attribute_csv, build_attribute_dictionary
from product_name_parser.config import ExtractionConfig
from product_name_parser.extractor import ProductAttributeExtractor
from product_name_parser.format_identifier import (
    build_category_attribute_patterns,
    build_category_unique_formats,
    identify_unique_formats,
)


def _make_extractor() -> ProductAttributeExtractor:
    rows = [
        ("133", "4", "brand", "Brand", "ACME"),
        ("133", "4", "brand", "Brand", "IKEA"),
        ("224", "4", "collection_type", "Collection", "Estrella Collection"),
        ("224", "4", "collection_type", "Collection", "Modern Collection"),
        ("224", "4", "collection_type", "Collection", "Nordic Collection"),
        ("224", "4", "collection_type", "Collection", "Premium Collection"),
        ("217", "4", "ptype", "PType", "Chest"),
        ("217", "4", "ptype", "PType", "Cabinet"),
        ("217", "4", "ptype", "PType", "Table"),
        ("217", "4", "ptype", "PType", "Chair"),
        ("221", "4", "color", "Color", "White"),
        ("221", "4", "color", "Color", "Black"),
        ("221", "4", "color", "Color", "Brown"),
        ("240", "4", "bed_size_measure", "Bed Size", "Twin"),
        ("240", "4", "bed_size_measure", "Bed Size", "Queen"),
    ]
    df = pd.DataFrame(rows, columns=["attribute_id", "entity_type_id", "attribute_code", "frontend_label", "option"])
    cfg = ExtractionConfig(enable_fuzzy=False, include_ref_brand_in_json=False)
    analysis = analyze_attribute_csv(df, cfg)
    attr_dict = build_attribute_dictionary(df, analysis, cfg)
    return ProductAttributeExtractor(attr_dict, cfg)


def test_identical_sequences_share_format_id_and_different_create_new() -> None:
    ext = _make_extractor()
    samples = [
        ("ACME Estrella Twin Chest in White", "ACME", "Chests", "W1"),
        ("ACME Modern Queen Cabinet in Black", "ACME", "Cabinets", "W2"),
        ("IKEA Nordic Table in Brown", "IKEA", "Tables", "W3"),
        ("IKEA Premium Chair in White", "IKEA", "Chairs", "W4"),
    ]
    results = [ext.extract(n, b, c) for n, b, c, _ in samples]
    fmt = identify_unique_formats(
        results,
        categories=[c for _, _, c, _ in samples],
        brands=[b for _, b, _, _ in samples],
        web_ids=[w for _, _, _, w in samples],
    )

    assert fmt.format_ids == ["F001", "F001", "F002", "F002"]
    assert len(fmt.unique_formats_df) == 2

    f1_row = fmt.unique_formats_df.loc[fmt.unique_formats_df["Format ID"] == "F001"].iloc[0]
    assert f1_row["Category"] == "Chests"
    assert f1_row["Product Name"] == "ACME Estrella Twin Chest in White"
    assert f1_row["Brand"] == "ACME"
    assert f1_row["WebID"] == "W1"
    assert json.loads(f1_row["Data"])["Bed Size"] == "Twin"
    assert f1_row["Product Count"] == 2
    assert [f1_row[f"col_{i}"] for i in range(1, 6)] == ["Brand", "Collection", "Bed Size", "PType", "Color"]


def test_category_attribute_patterns_order_independent_and_sparse_columns() -> None:
    ext = _make_extractor()
    # Two Beds products with SAME 5 unique attributes in DIFFERENT orders + one Beds product without Brand in name
    samples = [
        ("ACME Estrella Twin Chest in White", "ACME", "Beds"),
        ("Black Queen Cabinet Modern ACME", "ACME", "Beds"),  # different order, same 5 unique attributes
        ("Nordic Twin Chest in White", "ACME", "Beds"),       # Brand absent from name -> 4 attributes
        ("IKEA Nordic Table in Brown", "IKEA", "Tables"),
    ]
    results = [ext.extract(n, b, c) for n, b, c in samples]

    # Verify Brand is omitted from Data JSON when absent from name
    assert "Brand" not in json.loads(results[2].extracted_json)
    assert json.loads(results[0].extracted_json)["Brand"] == "ACME"

    pat_df = build_category_attribute_patterns(
        results,
        categories=[c for _, _, c in samples],
        brands=["ACME", "ACME", "ACME", "IKEA"],
        web_ids=["W1", "W2", "W3", "W4"],
        format_ids=["F001", "F002", "F003", "F004"],
    )

    beds_rows = pat_df[pat_df["Category"] == "Beds"].reset_index(drop=True)
    assert len(beds_rows) == 2
    assert beds_rows.iloc[0]["Total Items"] == 3
    assert beds_rows.iloc[0]["Match Pattern Items"] == 2
    assert beds_rows.iloc[0]["Match Pattern Percentage"] == 66.67
    assert beds_rows.iloc[0]["Attribute Used Count"] == 5
    # Verify `Attributes` is sorted in canonical general order (Brand, Collection, PType, Bed Size, Color)
    assert beds_rows.iloc[0]["Attributes"] == "Brand, Collection, PType, Bed Size, Color"
    assert beds_rows.iloc[0]["Brand"] == "Brand"
    assert beds_rows.iloc[0]["Color"] == "Color"
    assert beds_rows.iloc[0]["Product Brand"] == "ACME"

    # Second Beds pattern lacks Brand -> Brand attribute column must be blank
    assert beds_rows.iloc[1]["Match Pattern Items"] == 1
    assert beds_rows.iloc[1]["Match Pattern Percentage"] == 33.33
    assert beds_rows.iloc[1]["Attribute Used Count"] == 4
    assert beds_rows.iloc[1]["Brand"] == ""
    assert beds_rows.iloc[1]["Collection"] == "Collection"

    # Every category appears at least once
    assert set(pat_df["Category"]) == {"Beds", "Tables"}

    # Verify attribute columns are sorted by non-blank pattern row count descending & none are empty
    attr_cols = list(pat_df.columns[12:])
    row_counts = [int((pat_df[c] != "").sum()) for c in attr_cols]
    assert all(cnt > 0 for cnt in row_counts)
    assert row_counts == sorted(row_counts, reverse=True)


def test_category_unique_formats_sheet3_schema() -> None:
    ext = _make_extractor()
    samples = [
        ("ACME Estrella Twin Chest in White", "ACME", "Beds", "W1"),
        ("ACME Modern Queen Cabinet in Black", "ACME", "Beds", "W2"),   # same ordered format as W1
        ("Black Queen Cabinet Modern ACME", "ACME", "Beds", "W3"),     # different ordered format in Beds
        ("ACME Estrella Twin Chest in White", "ACME", "Chests", "W4"), # same format as W1, different Category
    ]
    results = [ext.extract(n, b, c) for n, b, c, _ in samples]
    cats = [c for _, _, c, _ in samples]
    brands = [b for _, b, _, _ in samples]
    wids = [w for _, _, _, w in samples]
    fmt = identify_unique_formats(results, categories=cats, brands=brands, web_ids=wids)
    df_s3 = build_category_unique_formats(results, cats, brands, wids, fmt.format_ids)

    assert "Product Count" not in df_s3.columns
    assert "col_1" not in df_s3.columns
    for col in ["Product Brand", "Total Items", "Match Pattern Items", "Match Pattern Percentage", "Attribute Used Count", "Attributes", "Sequence", "Brand", "Color"]:
        assert col in df_s3.columns
    assert set(df_s3["Category"]) == {"Beds", "Chests"}
    beds = df_s3[df_s3["Category"] == "Beds"].reset_index(drop=True)
    assert len(beds) == 2
    assert beds.iloc[0]["Total Items"] == 3
    assert beds.iloc[0]["Match Pattern Items"] == 2
    assert beds.iloc[0]["Match Pattern Percentage"] == 66.67
    assert beds.iloc[0]["Sequence"] == "Brand -> Collection -> Bed Size -> PType -> Color"
    assert beds.iloc[0]["Brand"] == "Brand"
    # Verify attribute columns in Sheet 3 are sorted descending by non-blank row count
    s3_attr_cols = list(df_s3.columns[12:])
    s3_counts = [int((df_s3[c] != "").sum()) for c in s3_attr_cols]
    assert all(c > 0 for c in s3_counts)
    assert s3_counts == sorted(s3_counts, reverse=True)
