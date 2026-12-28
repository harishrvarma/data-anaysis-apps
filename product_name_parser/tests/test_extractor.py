"""Unit tests for ProductAttributeExtractor covering exact, multi-word, context, fuzzy, and edge cases."""

from __future__ import annotations

import json
import pandas as pd
import pytest

from product_name_parser.attribute_analyser import analyze_attribute_csv, build_attribute_dictionary
from product_name_parser.config import ExtractionConfig
from product_name_parser.extractor import ProductAttributeExtractor


@pytest.fixture()
def sample_attr_df() -> pd.DataFrame:
    rows = [
        ("133", "4", "brand", "Brand", "ACME"),
        ("133", "4", "brand", "Brand", "IKEA"),
        ("224", "4", "collection_type", "Collection", "Estrella Collection"),
        ("224", "4", "collection_type", "Collection", "Louis Philippe Iii Collection"),
        ("224", "4", "collection_type", "Collection", "Nordic Collection"),
        ("224", "4", "collection_type", "Collection", "Youth Collection"),
        ("217", "4", "ptype", "PType", "Chest"),
        ("217", "4", "ptype", "PType", "Dresser"),
        ("217", "4", "ptype", "PType", "Table"),
        ("217", "4", "ptype", "PType", "Mirror"),
        ("218", "4", "bed_type", "Bed Type", "Panel Bed"),
        ("217", "4", "ptype", "PType", "Panel Bed"),
        ("221", "4", "color", "Color", "White"),
        ("221", "4", "color", "Color", "Black"),
        ("221", "4", "color", "Color", "Cherry Oak"),
        ("221", "4", "color", "Color", "Oil Rubbed Bronze"),
        ("221", "4", "color", "Color", "Gold"),
        ("221", "4", "color", "Color", "Metal"),
        ("221", "4", "color", "Color", "Mirror"),
        ("390", "4", "color_gen", "Color", "White"),
        ("390", "4", "color_gen", "Color", "Black"),
        ("390", "4", "color_gen", "Color", "Gold"),
        ("220", "4", "material_type", "Material", "Metal"),
        ("220", "4", "material_type", "Material", "Glass"),
        ("220", "4", "material_type", "Material", "Mirror"),
        ("240", "4", "bed_size_measure", "Bed Size", "Queen"),
        ("276", "4", "mattress_size", "Mattress Size", "Queen"),
        ("282", "4", "pillow_size", "Pillow Size", "Queen"),
        ("468", "4", "number_of_drawers", "Number Of Drawers", "Two Drawers"),
        ("453", "4", "size", "Size", '32"'),
        ("219", "4", "style", "Style", "Modern"),
    ]
    return pd.DataFrame(rows, columns=["attribute_id", "entity_type_id", "attribute_code", "frontend_label", "option"])


@pytest.fixture()
def extractor(sample_attr_df: pd.DataFrame) -> ProductAttributeExtractor:
    cfg = ExtractionConfig(enable_fuzzy=True, fuzzy_threshold=90.0)
    analysis = analyze_attribute_csv(sample_attr_df, cfg)
    attr_dict = build_attribute_dictionary(sample_attr_df, analysis, cfg)
    return ProductAttributeExtractor(attr_dict, cfg)


def test_exact_and_multiword_and_unmatched(extractor: ProductAttributeExtractor) -> None:
    res = extractor.extract("ACME Estrella Youth Chest in White", ref_brand="ACME", ref_category="Chests")
    assert res.extracted_brand == "ACME"
    assert res.extracted_collection == "Estrella, Youth"
    assert res.attributes_dict["PType"] == "Chest"
    assert res.attributes_dict["Color"] == "White"
    assert res.unmatched_words == []
    assert res.format_signature == "Brand > Collection > PType > Color"
    parsed = json.loads(res.extracted_json)
    assert parsed["Brand"] == "ACME"
    assert parsed["Collection"] == "Estrella, Youth"


def test_casing_and_multiword_collection_and_color(extractor: ProductAttributeExtractor) -> None:
    res = extractor.extract("  acme  louis philippe iii  Dresser  in  Cherry Oak  ", ref_brand="ACME", ref_category="Dressers")
    assert res.attributes_dict["Brand"] == "acme"
    assert res.attributes_dict["Collection"] == "louis philippe iii"
    assert res.attributes_dict["PType"] == "Dresser"
    assert res.attributes_dict["Color"] == "Cherry Oak"
    assert res.extraction_status == "Complete"


def test_punctuation_and_html_entities_and_slashes(extractor: ProductAttributeExtractor) -> None:
    res = extractor.extract("IKEA Nordic 32&quot; Oil-Rubbed Bronze Table in White/Gold", ref_brand="IKEA", ref_category="Tables")
    assert res.attributes_dict["Size"] == '32"'
    assert "Oil-Rubbed Bronze" in res.attributes_dict["Color"]
    assert "White" in res.attributes_dict["Color"]
    assert "Gold" in res.attributes_dict["Color"]
    assert res.attributes_dict["PType"] == "Table"


def test_duplicate_attribute_context_disambiguation(extractor: ProductAttributeExtractor) -> None:
    # Queen under Beds -> Bed Size
    res_bed = extractor.extract("ACME Estrella Queen Panel Bed in White", ref_brand="ACME", ref_category="Beds")
    assert res_bed.attributes_dict["Bed Size"] == "Queen"
    assert "Mattress Size" not in res_bed.attributes_dict

    # Queen under Mattresses -> Mattress Size
    res_mat = extractor.extract("ACME Estrella Queen in White", ref_brand="ACME", ref_category="Mattresses")
    assert res_mat.attributes_dict["Mattress Size"] == "Queen"

    # Mirror under Dresser Mirrors -> PType (not Material/Color)
    res_mir = extractor.extract("ACME Estrella Mirror in Black", ref_brand="ACME", ref_category="Dresser Mirrors")
    assert res_mir.attributes_dict["PType"] == "Mirror"


def test_material_vs_color_disambiguation(extractor: ProductAttributeExtractor) -> None:
    res = extractor.extract("Nordic Black Metal and Glass Table", ref_brand="IKEA", ref_category="Tables")
    assert res.attributes_dict["Color"] == "Black"
    assert res.attributes_dict["Material"] == "Metal, Glass"
    assert res.attributes_dict["PType"] == "Table"


def test_fuzzy_two_drawer_match(extractor: ProductAttributeExtractor) -> None:
    res = extractor.extract("ACME Estrella Two Drawer Chest in Chery Oak", ref_brand="ACME", ref_category="Chests")
    assert res.attributes_dict["Number Of Drawers"] == "Two Drawer"
    assert res.attributes_dict["Color"] == "Chery Oak"
    assert any(m.match_type == "Fuzzy" and m.canonical_option == "Cherry Oak" for m in res.matches)


def test_missing_brand_category_and_empty_name(extractor: ProductAttributeExtractor) -> None:
    res_missing = extractor.extract("Nordic Table in Black", ref_brand=None, ref_category=None)
    assert res_missing.extracted_brand == ""
    assert res_missing.format_signature == "Collection > PType > Color"

    res_empty = extractor.extract("", ref_brand="ACME", ref_category="Beds")
    assert res_empty.extraction_status == "Empty Name"
    assert res_empty.review_required is True


def test_compound_ptype_slash_and_color_fuzzy_guard() -> None:
    rows = [
        ("224", "4", "collection_type", "Collection", "Mandura Collection"),
        ("224", "4", "collection_type", "Collection", "Cerelia Collection"),
        ("217", "4", "ptype", "PType", "Nightstand"),
        ("217", "4", "ptype", "PType", "Pendant Lighting"),
        ("217", "4", "ptype", "PType", "Area Rugs"),
        ("219", "4", "style", "Style", "Indoor/Outdoor"),
        ("221", "4", "color", "Color", "Cherry"),
        ("221", "4", "color", "Color", "Night"),
        ("221", "4", "color", "Color", "Sand"),
        ("221", "4", "color", "Color", "Dovetail"),
    ]
    df = pd.DataFrame(rows, columns=["attribute_id", "entity_type_id", "attribute_code", "frontend_label", "option"])
    cfg = ExtractionConfig(enable_fuzzy=True, fuzzy_threshold=80.0)
    analysis = analyze_attribute_csv(df, cfg)
    attr_dict = build_attribute_dictionary(df, analysis, cfg)
    ext = ProductAttributeExtractor(attr_dict, cfg)

    # Space-collapsed compound "Night Stand" -> PType instead of Color "Night" + fuzzy "Sand"
    r1 = ext.extract("Mandura Night Stand In Cherry", ref_brand="ACME", ref_category="Nightstands")
    assert r1.attributes_dict["PType"] == "Night Stand"
    assert r1.attributes_dict["Color"] == "Cherry"

    # "Indoor and Outdoor" -> Style "Indoor/Outdoor"
    r2 = ext.extract("Cerelia Indoor and Outdoor Area Rug", ref_brand="Nourison", ref_category="Rugs")
    assert r2.attributes_dict["Style"] == "Indoor and Outdoor"
    assert r2.attributes_dict["PType"] == "Area Rug"

    # "Details" must NOT fuzzy-match "Dovetail" at 80%
    r3 = ext.extract("Mandura Night Stand with Details in Cherry", ref_brand="ACME", ref_category="Nightstands")
    assert r3.attributes_dict["Color"] == "Cherry"
    assert "Details" in r3.unmatched_words

    # "Pendant Light" -> PType (from "Pendant Lighting")
    r4 = ext.extract("Mandura Pendant Light in Cherry", ref_brand="Modway", ref_category="Chandeliers")
    assert r4.attributes_dict["PType"] == "Pendant Light"


def test_rug_zero_inch_rectangle_shape_light_count_and_trailing_collection_guard() -> None:
    rows = [
        ("224", "4", "collection_type", "Collection", "Kona Grove Collection"),
        ("224", "4", "collection_type", "Collection", "Venture Collection"),
        ("224", "4", "collection_type", "Collection", "Push Collection"),
        ("224", "4", "collection_type", "Collection", "Lift Collection"),
        ("224", "4", "collection_type", "Collection", "Skye Collection"),
        ("435", "4", "rug_size", "Rug Size", "2'6\" x 12'"),
        ("135", "4", "table_top_shape", "Table Top Shape", "Rectangular"),
        ("217", "4", "ptype", "PType", "Coffee Table"),
        ("217", "4", "ptype", "PType", "Umbrella"),
        ("217", "4", "ptype", "PType", "Pendant"),
        ("221", "4", "color", "Color", "Rectangle"),
        ("221", "4", "color", "Color", "Dark Brown"),
        ("221", "4", "color", "Color", "Light"),
        ("453", "4", "size", "Size", "9'"),
    ]
    df = pd.DataFrame(rows, columns=["attribute_id", "entity_type_id", "attribute_code", "frontend_label", "option"])
    cfg = ExtractionConfig(enable_fuzzy=True, fuzzy_threshold=80.0)
    analysis = analyze_attribute_csv(df, cfg)
    attr_dict = build_attribute_dictionary(df, analysis, cfg)
    ext = ProductAttributeExtractor(attr_dict, cfg)

    # 1. -0" in Rug Size
    r1 = ext.extract("Skye 2'-6\" x 12'-0\"", ref_brand="Loloi Rugs", ref_category="Rugs")
    assert r1.attributes_dict["Rug Size"] == "2'-6\" x 12'-0\""

    # 2. "Rectangle" in Coffee Table -> Table Top Shape, not Color
    r2 = ext.extract("Kona Grove Rectangle Coffee Table In Dark Brown", ref_brand="Jofran", ref_category="Coffee Tables")
    assert r2.attributes_dict["Table Top Shape"] == "Rectangle"
    assert r2.attributes_dict["Color"] == "Dark Brown"

    # 3. "4 Light Pendant" -> Light must NOT match Color
    r3 = ext.extract("Kona Grove 4 Light Pendant", ref_brand="Elegant", ref_category="Pendants")
    assert "Color" not in r3.attributes_dict

    # 4. Trailing Push/Lift after Size/PType must NOT become secondary Collection
    r4 = ext.extract("Venture 9' Umbrella Push Lift", ref_brand="Cal", ref_category="Outdoor Accessories")
    assert r4.attributes_dict["Collection"] == "Venture"


def test_single_key_per_value_and_no_derived_collection_hijack() -> None:
    """One word/value may never be assigned to two keys, while one key can hold multiple values."""
    from product_name_parser.pipeline import compute_other_attributes_map, run_extraction_pipeline

    attr_df = pd.DataFrame(
        [
            ("224", "4", "collection_type", "Collection", "Storage Collection"),
            ("224", "4", "collection_type", "Collection", "Estrella Collection"),
            ("221", "4", "color", "Color", "Sandy Beach"),
            ("221", "4", "color", "Color", "Cream White"),
            ("221", "4", "color", "Color", "Hide"),
            ("220", "4", "material_type", "Material", "Hide"),
            ("240", "4", "bed_size_measure", "Bed Size", "Eastern King"),
            ("218", "4", "bed_type", "Bed Type", "Sleigh Bed"),
            ("134", "4", "table_base_style", "Table Base Style", "Storage"),
        ],
        columns=["attribute_id", "entity_type_id", "attribute_code", "frontend_label", "option"],
    )
    approved_df = pd.DataFrame(
        [
            ("17", "Bedroom/Beds", "224", "Collection", 95.68),
            ("17", "Bedroom/Beds", "221", "Color", 99.92),
            ("17", "Bedroom/Beds", "240", "Bed Size", 99.50),
            ("17", "Bedroom/Beds", "218", "Bed Type", 99.94),
            ("17", "Bedroom/Beds", "220", "Material", 99.82),
        ],
        columns=["CATEGORY ID", "CATEGORY", "ATTRIBUTE ID", "ATTRIBUTE NAME", "ATTRIBUTE ITEM %"],
    )
    products_df = pd.DataFrame(
        [
            {
                "PRODUCT ID": "1",
                "CATEGORY ID": "17",
                "PRODUCT CATEGORY": "Beds",
                "PRODUCT CATEGORY PATH": "Bedroom/Beds",
                "BRAND": "Coaster",
                "WEB ID": "qb1170979",
                "PRODUCT NAME": "Sandy Beach Eastern King Storage Sleigh Bed Cream White",
            },
            {
                "PRODUCT ID": "2",
                "CATEGORY ID": "17",
                "PRODUCT CATEGORY": "Beds",
                "PRODUCT CATEGORY PATH": "Bedroom/Beds",
                "BRAND": "Coaster",
                "WEB ID": "qb_dup",
                "PRODUCT NAME": "Hide Sleigh Bed Hide",
            },
        ]
    )
    res = run_extraction_pipeline(
        products_df=products_df,
        attributes_df=attr_df,
        name_col="PRODUCT NAME",
        brand_col="BRAND",
        category_col="PRODUCT CATEGORY",
        category_path_col="PRODUCT CATEGORY PATH",
        category_id_col="CATEGORY ID",
        product_id_col="PRODUCT ID",
        web_id_col="WEB ID",
        approved_df=approved_df,
        config=ExtractionConfig(enable_fuzzy=False),
    )

    # Multiple values for one key allowed (Sandy Beach, Cream White -> Color),
    # while "Storage" is assigned ONLY once (to Table Base Style, NOT also Collection).
    d0 = json.loads(res.all_products_df.iloc[0]["Data"])
    o0 = json.loads(res.all_products_df.iloc[0]["other_attributes"])
    assert d0["Color"] == "Sandy Beach, Cream White"
    assert "Collection" not in d0
    assert o0 == {"Table Base Style": "Storage"}

    # Duplicate occurrences of "Hide" must NOT be assigned to two keys in Data
    d1 = res.extraction_results[1].attributes_dict
    hide_keys = [k for k, v in d1.items() if "hide" in [x.strip().lower() for x in v.split(",")]]
    assert len(hide_keys) == 1

    # Even if a derived scoped match exists, compute_other_attributes_map must never reuse its span or value
    r_sc = res.extraction_results[0]
    from product_name_parser.extractor import ExtractedMatch
    fake_scoped = res.extraction_results[0]
    fake_scoped.matches.append(
        ExtractedMatch(
            attribute_name="Collection",
            attribute_code="collection_type",
            extracted_value="Storage",
            canonical_option="Storage",
            start_char=25,
            end_char=32,
            start_tok=3,
            end_tok=4,
            match_type="Exact",
            confidence=100.0,
            attribute_id="224",
            is_derived_alias=True,
        )
    )
    fake_global = res.extraction_results[0]
    r_glob_only = ProductAttributeExtractor(
        build_attribute_dictionary(attr_df, analyze_attribute_csv(attr_df, ExtractionConfig(enable_fuzzy=False)), ExtractionConfig(enable_fuzzy=False)),
        ExtractionConfig(enable_fuzzy=False),
    ).extract("Sandy Beach Eastern King Storage Sleigh Bed Cream White", ref_category="Beds")
    assert compute_other_attributes_map(fake_scoped, r_glob_only, {"224", "221", "240", "218"}) == {}


def test_synonyms_column_matching_and_option_priority() -> None:
    attr_df = pd.DataFrame(
        [
            {
                "ATTRIBUTE_ID": "240",
                "ATTRIBUTE_CODE": "bed_size_measure",
                "FRONTEND_LABEL": "Bed Size",
                "OPTION": "California King",
                "SYNONYMS": "Cal King, Cal. King, Cal-King",
            },
            {
                "ATTRIBUTE_ID": "240",
                "ATTRIBUTE_CODE": "bed_size_measure",
                "FRONTEND_LABEL": "Bed Size",
                "OPTION": "Eastern King",
                "SYNONYMS": "Est. King, Est King, East King",
            },
            {
                "ATTRIBUTE_ID": "218",
                "ATTRIBUTE_CODE": "bed_type",
                "FRONTEND_LABEL": "Bed Type",
                "OPTION": "Sleigh Bed",
                "SYNONYMS": "Sleigh",
            },
            {
                "ATTRIBUTE_ID": "220",
                "ATTRIBUTE_CODE": "material_type",
                "FRONTEND_LABEL": "Material",
                "OPTION": "Upholstered",
                "SYNONYMS": "",
            },
            {
                "ATTRIBUTE_ID": "502",
                "ATTRIBUTE_CODE": "chair_design",
                "FRONTEND_LABEL": "Chair Design",
                "OPTION": "Upholstered Back",
                "SYNONYMS": "Upholstered",
            },
            {
                "ATTRIBUTE_ID": "224",
                "ATTRIBUTE_CODE": "collection_type",
                "FRONTEND_LABEL": "Collection",
                "OPTION": "Storage Collection",
                "SYNONYMS": "Storage",
            },
            {
                "ATTRIBUTE_ID": "400",
                "ATTRIBUTE_CODE": "table_base_style",
                "FRONTEND_LABEL": "Table Base Style",
                "OPTION": "Storage",
                "SYNONYMS": "",
            },
            {
                "ATTRIBUTE_ID": "501",
                "ATTRIBUTE_CODE": "bed_options",
                "FRONTEND_LABEL": "Bed Options",
                "OPTION": "Cal King",
                "SYNONYMS": None,
            },
        ]
    )

    cfg = ExtractionConfig(enable_fuzzy=False)
    analysis = analyze_attribute_csv(attr_df, cfg)
    assert analysis.schema.synonym_col == "SYNONYMS"
    attr_dict = build_attribute_dictionary(attr_df, analysis=analysis, config=cfg)
    extractor = ProductAttributeExtractor(attr_dict, cfg)

    # 1. Comma-separated multi-word SYNONYMS match when OPTION does not match; primary OPTION beats SYNONYM on ties
    res_unscoped = extractor.extract("Upholstered Est. King Sleigh Bed")
    assert res_unscoped.attributes_dict["Material"] == "Upholstered"
    assert "Chair Design" not in res_unscoped.attributes_dict
    assert res_unscoped.attributes_dict["Bed Size"] == "Est King"
    assert res_unscoped.attributes_dict["Bed Type"] == "Sleigh Bed"

    # 2. Single-word SYNONYM ("Sleigh") matches Bed Type, and Collection SYNONYMS ("Storage") matches at the same level as OPTION (no guard)
    res_syn = extractor.extract(
        "Cal-King Sleigh Storage",
        allowed_attr_ids={"240", "218", "224", "501"},
        attr_priority_pcts={"240": 99.98, "218": 99.94, "224": 95.68, "501": 0.03},
    )
    assert res_syn.attributes_dict["Bed Size"] == "Cal-King"
    assert res_syn.attributes_dict["Bed Type"] == "Sleigh"
    assert "Bed Options" not in res_syn.attributes_dict
    assert res_syn.attributes_dict["Collection"] == "Storage"

    # 3. With POSITION priority, Collection SYNONYMS beat lower-position Table Base Style OPTION with no synonym penalty
    res_pos_syn = extractor.extract(
        "Storage Sleigh",
        allowed_attr_ids={"224", "400", "218"},
        attr_priority_pcts={"224": 999999.0, "400": 999998.0, "218": 999997.0},
    )
    assert res_pos_syn.attributes_dict["Collection"] == "Storage"
    assert "Table Base Style" not in res_pos_syn.attributes_dict


def test_unidentified_words_and_spans_exclude_stopwords_and_other_attrs() -> None:
    from product_name_parser.extractor import compute_unidentified_words_and_spans
    from product_name_parser.pipeline import run_extraction_pipeline

    attr_df = pd.DataFrame(
        [
            ("133", "brand", "Brand", "ACME"),
            ("217", "ptype", "PType", "Bed"),
            ("221", "color", "Color", "White"),
            ("453", "size", "Size", "Queen"),
        ],
        columns=["ATTRIBUTE_ID", "ATTRIBUTE_CODE", "FRONTEND_LABEL", "OPTION"],
    )
    approved_df = pd.DataFrame(
        [("17", "Bedroom/Beds", "133", "Brand", 100.0), ("17", "Bedroom/Beds", "217", "Product Type", 99.0), ("17", "Bedroom/Beds", "221", "Color", 99.0)],
        columns=["CATEGORY ID", "CATEGORY", "ATTRIBUTE ID", "ATTRIBUTE NAME", "ATTRIBUTE ITEM %"],
    )
    products_df = pd.DataFrame(
        [
            {
                "PRODUCT ID": "1",
                "CATEGORY ID": "17",
                "PRODUCT CATEGORY": "Beds",
                "PRODUCT CATEGORY PATH": "Bedroom/Beds",
                "BRAND": "ACME",
                "WEB ID": "qb_u1",
                "PRODUCT NAME": "The ACME Velvet Queen Bed with Brass in White on Sale",
            },
            {
                "PRODUCT ID": "2",
                "CATEGORY ID": "17",
                "PRODUCT CATEGORY": "Beds",
                "PRODUCT CATEGORY PATH": "Bedroom/Beds",
                "BRAND": "ACME",
                "WEB ID": "qb_u2",
                "PRODUCT NAME": "ACME Bed in White",
            },
        ]
    )
    res = run_extraction_pipeline(
        products_df=products_df,
        attributes_df=attr_df,
        name_col="PRODUCT NAME",
        brand_col="BRAND",
        category_col="PRODUCT CATEGORY",
        category_path_col="PRODUCT CATEGORY PATH",
        category_id_col="CATEGORY ID",
        product_id_col="PRODUCT ID",
        web_id_col="WEB ID",
        approved_df=approved_df,
        config=ExtractionConfig(enable_fuzzy=False),
    )

    # Row 0: ACME (Brand), Bed (PType), White (Color), Queen (Size in other_attributes)
    # Stopwords: The, with, in, on -> MUST NOT appear in UNIDENTIFIED
    # Remaining unidentified words -> Velvet, Brass, Sale
    assert res.all_products_df.iloc[0]["UNIDENTIFIED"] == "Velvet, Brass, Sale"
    assert res.all_products_df.iloc[1]["UNIDENTIFIED"] == ""

    words, spans, disp = compute_unidentified_words_and_spans(
        "The ACME Velvet Queen Bed with Brass in White on Sale",
        ["ACME", "Bed", "White", "Queen"],
    )
    assert words == ["Velvet", "Brass", "Sale"]
    assert [disp[s:e] for s, e in spans] == ["Velvet", "Brass", "Sale"]


def test_hyphenated_fuzzy_partial_match_trims_to_matched_word() -> None:
    attr_df = pd.DataFrame(
        [
            ("240", "bed_size_measure", "Bed Size", "Twin"),
            ("217", "ptype", "PType", "Trundle"),
            ("218", "bed_type", "Bed Type", "Bunk Bed"),
        ],
        columns=["ATTRIBUTE_ID", "ATTRIBUTE_CODE", "FRONTEND_LABEL", "OPTION"],
    )
    ad = build_attribute_dictionary(attr_df)
    ext = ProductAttributeExtractor(ad, ExtractionConfig(enable_fuzzy=True))

    name1 = "Bunk Bed W-Twin"
    r1 = ext.extract(name1, ref_category="Beds")
    bed_size = [m for m in r1.matches if m.attribute_name == "Bed Size"]
    assert len(bed_size) == 1
    assert bed_size[0].extracted_value == "Twin"
    assert name1[bed_size[0].start_char : bed_size[0].end_char] == "Twin"

    name2 = "Bunk Bed W-Trundle"
    r2 = ext.extract(name2, ref_category="Beds")
    ptype = [m for m in r2.matches if m.attribute_name == "PType"]
    assert len(ptype) == 1
    assert ptype[0].extracted_value == "Trundle"
    assert name2[ptype[0].start_char : ptype[0].end_char] == "Trundle"


def test_category_position_priority_sorts_small_to_large() -> None:
    from product_name_parser.pipeline import run_extraction_pipeline

    attr_df = pd.DataFrame(
        [
            ("217", "ptype", "PType", "Accent Chair"),
            ("467", "chair_type", "Chair Type", "Accent Chair"),
            ("221", "color", "Color", "Azure"),
            ("224", "collection_type", "Collection", "Azure"),
        ],
        columns=["ATTRIBUTE_ID", "ATTRIBUTE_CODE", "FRONTEND_LABEL", "OPTION"],
    )
    # Give Chair Type smaller POSITION (1 < 2), and Collection smaller POSITION (3 < 4) even though ITEM % is reversed
    approved_df = pd.DataFrame(
        [
            ("10", "Living Room/Chairs", "467", "Chair Type", 50.0, 1),
            ("10", "Living Room/Chairs", "217", "Product Type", 99.0, 2),
            ("10", "Living Room/Chairs", "224", "Collection", 10.0, 3),
            ("10", "Living Room/Chairs", "221", "Color", 99.0, 4),
        ],
        columns=["CATEGORY ID", "CATEGORY", "ATTRIBUTE ID", "ATTRIBUTE NAME", "ATTRIBUTE ITEM %", "POSITION"],
    )
    products_df = pd.DataFrame(
        [
            {
                "PRODUCT ID": "1",
                "CATEGORY ID": "10",
                "PRODUCT CATEGORY": "Chairs",
                "PRODUCT CATEGORY PATH": "Living Room/Chairs",
                "BRAND": "ACME",
                "WEB ID": "qb_pos1",
                "PRODUCT NAME": "Azure Accent Chair",
            }
        ]
    )
    res = run_extraction_pipeline(
        products_df=products_df,
        attributes_df=attr_df,
        name_col="PRODUCT NAME",
        brand_col="BRAND",
        category_col="PRODUCT CATEGORY",
        category_path_col="PRODUCT CATEGORY PATH",
        category_id_col="CATEGORY ID",
        product_id_col="PRODUCT ID",
        web_id_col="WEB ID",
        approved_df=approved_df,
        config=ExtractionConfig(enable_fuzzy=False),
    )
    d0 = json.loads(res.all_products_df.iloc[0]["Data"])
    assert d0.get("Chair Type") == "Accent Chair"
    assert "PType" not in d0
    assert d0.get("Collection") == "Azure"
    assert "Color" not in d0


def test_allow_single_and_plural_option_synonym_matching() -> None:
    from product_name_parser.pipeline import run_extraction_pipeline

    attr_df = pd.DataFrame(
        [
            ("224", "collection_type", "Collection", "Russian Hills Collection", ""),
            ("224", "collection_type", "Collection", "Bayside", "Cedar Creeks"),
            ("219", "style", "Style", "Modern", ""),
            ("219", "style", "Style", "Classic", ""),
            ("219", "style", "Style", "Coastal", ""),
            ("411", "virtual_style", "Virtual Styles", "Classic", ""),
            ("601", "product_design", "Product Design", "Coastal", ""),
            ("221", "color", "Color", "Black", ""),
            ("221", "color", "Color", "White", ""),
            ("217", "ptype", "PType", "Sofas", ""),
        ],
        columns=["ATTRIBUTE_ID", "ATTRIBUTE_CODE", "FRONTEND_LABEL", "OPTION", "SYNONYMS"],
    )
    approved_df = pd.DataFrame(
        [
            ("17", "Living Room/Sofas", "224", "Collection", 95.0, 1, 1),
            ("17", "Living Room/Sofas", "219", "Style", 90.0, 2, 1),
            ("17", "Living Room/Sofas", "411", "Virtual Styles", 50.0, 3, 0),
            ("17", "Living Room/Sofas", "217", "PType", 99.0, 4, 1),
            ("17", "Living Room/Sofas", "221", "Color", 99.0, 5, 0),
        ],
        columns=["CATEGORY ID", "CATEGORY", "ATTRIBUTE ID", "ATTRIBUTE NAME", "ATTRIBUTE ITEM %", "POSITION", "ALLOW SINGLE"],
    )
    products_df = pd.DataFrame(
        [
            {
                "PRODUCT ID": "1",
                "CATEGORY ID": "17",
                "PRODUCT CATEGORY": "Sofas",
                "PRODUCT CATEGORY PATH": "Living Room/Sofas",
                "BRAND": "",
                "WEB ID": "qb_as1",
                "PRODUCT NAME": "Russian Hill Modern Classic Coastal Sofa in Black White",
            },
            {
                "PRODUCT ID": "2",
                "CATEGORY ID": "17",
                "PRODUCT CATEGORY": "Sofas",
                "PRODUCT CATEGORY PATH": "Living Room/Sofas",
                "BRAND": "",
                "WEB ID": "qb_as2",
                "PRODUCT NAME": "Cedar Creek Sofa",
            },
        ]
    )
    res = run_extraction_pipeline(
        products_df=products_df,
        attributes_df=attr_df,
        name_col="PRODUCT NAME",
        brand_col="BRAND",
        category_col="PRODUCT CATEGORY",
        category_path_col="PRODUCT CATEGORY PATH",
        category_id_col="CATEGORY ID",
        product_id_col="PRODUCT ID",
        web_id_col="WEB ID",
        approved_df=approved_df,
        config=ExtractionConfig(enable_fuzzy=False),
    )
    d0 = json.loads(res.all_products_df.iloc[0]["Data"])
    o0 = json.loads(res.all_products_df.iloc[0]["other_attributes"])
    # Plural option "Russian Hills Collection" -> suffix stripped -> singular "Russian Hill"
    assert d0["Collection"] == "Russian Hill"
    # Style has ALLOW SINGLE=1 -> takes only first value ("Modern"); "Classic" falls back to Virtual Styles;
    # "Coastal" has no other approved attr -> falls through to other_attributes ("Product Design")
    assert d0["Style"] == "Modern"
    assert d0["Virtual Styles"] == "Classic"
    assert o0.get("Product Design") == "Coastal"
    # Plural option "Sofas" -> matches "Sofa"
    assert d0["PType"] == "Sofa"
    # Color has ALLOW SINGLE=0 -> allows multiple values
    assert d0["Color"] == "Black, White"

    # Plural synonym "Cedar Creeks" -> matches "Cedar Creek"
    d1 = json.loads(res.all_products_df.iloc[1]["Data"])
    assert d1["Collection"] == "Cedar Creek"
    assert d1["PType"] == "Sofa"


def test_exact_mapped_then_unmapped_before_partial_and_fuzzy_fixes_slat_back() -> None:
    from product_name_parser.pipeline import run_extraction_pipeline

    attr_df = pd.DataFrame(
        [
            ("217", "ptype", "PType", "Bar Stool", ""),
            ("217", "ptype", "PType", "Slat", ""),
            ("224", "collection_type", "Collection", "Back Collection", ""),
            ("220", "material_type", "Material", "Metal", ""),
            ("500", "back_style", "Back Style", "Slat Back", ""),
        ],
        columns=["ATTRIBUTE_ID", "ATTRIBUTE_CODE", "FRONTEND_LABEL", "OPTION", "SYNONYMS"],
    )
    approved_df = pd.DataFrame(
        [
            ("8", "Dining & Kitchen/Bar Stools & Counter Stools", "217", "Product Type", 100.0, 2, 1),
            ("8", "Dining & Kitchen/Bar Stools & Counter Stools", "224", "Collection", 95.0, 4, 1),
            ("8", "Dining & Kitchen/Bar Stools & Counter Stools", "220", "Material", 98.0, 6, 0),
        ],
        columns=["CATEGORY ID", "CATEGORY", "ATTRIBUTE ID", "ATTRIBUTE NAME", "ATTRIBUTE ITEM %", "POSITION", "ALLOW SINGLE"],
    )
    products_df = pd.DataFrame(
        [
            {
                "PRODUCT ID": "1",
                "CATEGORY ID": "8",
                "PRODUCT CATEGORY": "Bar Stools & Counter Stools",
                "PRODUCT CATEGORY PATH": "Dining & Kitchen/Bar Stools & Counter Stools",
                "BRAND": "",
                "WEB ID": "qb1169123",
                "PRODUCT NAME": "B1-101-30W Frame Slat Back Bar Stool",
            }
        ]
    )
    res = run_extraction_pipeline(
        products_df=products_df,
        attributes_df=attr_df,
        name_col="PRODUCT NAME",
        brand_col="BRAND",
        category_col="PRODUCT CATEGORY",
        category_path_col="PRODUCT CATEGORY PATH",
        category_id_col="CATEGORY ID",
        product_id_col="PRODUCT ID",
        web_id_col="WEB ID",
        approved_df=approved_df,
        config=ExtractionConfig(enable_fuzzy=True),
    )
    d0 = json.loads(res.all_products_df.iloc[0]["Data"])
    o0 = json.loads(res.all_products_df.iloc[0]["other_attributes"])
    assert d0["PType"] == "Bar Stool"
    assert "Collection" not in d0
    assert o0["Back Style"] == "Slat Back"


def test_left_to_right_longest_match_prefers_slat_back_over_back_side_chair() -> None:
    from product_name_parser.pipeline import run_extraction_pipeline

    attr_df = pd.DataFrame(
        [
            ("224", "collection_type", "Collection", "Summerville Collection", ""),
            ("221", "color", "Color", "Soft White", ""),
            ("500", "back_style", "Back Style", "Slat Back", "Slat"),
            ("217", "ptype", "PType", "Back Side Chair", ""),
            ("217", "ptype", "PType", "Side Chair", ""),
            ("467", "chair_type", "Chair Type", "Side Chair", ""),
        ],
        columns=["ATTRIBUTE_ID", "ATTRIBUTE_CODE", "FRONTEND_LABEL", "OPTION", "SYNONYMS"],
    )
    approved_df = pd.DataFrame(
        [
            ("54", "Dining & Kitchen/Dining Chairs", "500", "Back Style", 90.0, 3, 1),
            ("54", "Dining & Kitchen/Dining Chairs", "467", "Chair Type", 95.0, 5, 1),
            ("54", "Dining & Kitchen/Dining Chairs", "217", "Product Type", 100.0, 6, 1),
            ("54", "Dining & Kitchen/Dining Chairs", "224", "Collection", 95.0, 8, 1),
            ("54", "Dining & Kitchen/Dining Chairs", "221", "Color", 99.0, 15, 0),
        ],
        columns=["CATEGORY ID", "CATEGORY", "ATTRIBUTE ID", "ATTRIBUTE NAME", "ATTRIBUTE ITEM %", "POSITION", "ALLOW SINGLE"],
    )
    products_df = pd.DataFrame(
        [
            {
                "PRODUCT ID": "1",
                "CATEGORY ID": "54",
                "PRODUCT CATEGORY": "Dining Chairs",
                "PRODUCT CATEGORY PATH": "Dining & Kitchen/Dining Chairs",
                "BRAND": "Liberty",
                "WEB ID": "qb1269782",
                "PRODUCT NAME": "Summerville Soft White Wash Slat Back Side Chair Set of 2",
            }
        ]
    )
    res = run_extraction_pipeline(
        products_df=products_df,
        attributes_df=attr_df,
        name_col="PRODUCT NAME",
        brand_col="BRAND",
        category_col="PRODUCT CATEGORY",
        category_path_col="PRODUCT CATEGORY PATH",
        category_id_col="CATEGORY ID",
        product_id_col="PRODUCT ID",
        web_id_col="WEB ID",
        approved_df=approved_df,
        config=ExtractionConfig(enable_fuzzy=False),
    )
    d0 = json.loads(res.all_products_df.iloc[0]["Data"])
    assert d0["Collection"] == "Summerville"
    assert d0["Color"] == "Soft White"
    assert d0["Back Style"] == "Slat Back"
    assert d0["Chair Type"] == "Side Chair"
    assert "Back Side Chair" not in d0.values()


def test_ignored_derived_words_ignores_furniture_unless_exact_collection() -> None:
    attr_df = pd.DataFrame(
        [
            ("133", "brand", "Brand", "Glory", ""),
            ("224", "collection_type", "Collection", "Furniture Collection", ""),
            ("217", "ptype", "PType", "Chest", ""),
            ("221", "color", "Color", "White", ""),
        ],
        columns=["ATTRIBUTE_ID", "ATTRIBUTE_CODE", "FRONTEND_LABEL", "OPTION", "SYNONYMS"],
    )
    cfg = ExtractionConfig(enable_fuzzy=False)
    ad = build_attribute_dictionary(attr_df, analyze_attribute_csv(attr_df, cfg), cfg)
    ext = ProductAttributeExtractor(ad, cfg)

    # Derived "Furniture" is ignored by default
    r1 = ext.extract("Glory Furniture G1570 Chest in White", ref_brand="Glory", ref_category="Media Chests")
    assert "Collection" not in r1.attributes_dict

    # Full exact "Furniture Collection" still matches
    r2 = ext.extract("Glory Furniture Collection Chest in White", ref_brand="Glory", ref_category="Media Chests")
    assert r2.attributes_dict["Collection"] == "Furniture Collection"


def test_allow_single_resolves_with_1sb_and_cascades_metal_bunk_bed() -> None:
    from product_name_parser.pipeline import run_extraction_pipeline

    attr_df = pd.DataFrame(
        [
            ("224", "collection_type", "Collection", "Clapton Collection", "Clapton"),
            ("224", "collection_type", "Collection", "Metal Collection", "Metal"),
            ("240", "bed_size_measure", "Bed Size", "Twin Over Full", "Twin-Full"),
            ("218", "bed_type", "Bed Type", "Metal Bed", "Metal"),
            ("218", "bed_type", "Bed Type", "Bunk Bed", "Bunk"),
            ("217", "ptype", "PType", "Bunk Bed", ""),
            ("220", "material_type", "Material", "Metal", ""),
            ("221", "color", "Color", "Metal", ""),
        ],
        columns=["ATTRIBUTE_ID", "ATTRIBUTE_CODE", "FRONTEND_LABEL", "OPTION", "SYNONYMS"],
    )
    approved_df = pd.DataFrame(
        [
            ("17", "Bedroom/Beds", "218", "Bed Type", 99.9, 3, 0, 1),
            ("17", "Bedroom/Beds", "240", "Bed Size", 99.9, 4, 0, 0),
            ("17", "Bedroom/Beds", "217", "Product Type", 99.9, 5, 1, 1),
            ("17", "Bedroom/Beds", "224", "Collection", 95.0, 7, 0, 1),
            ("17", "Bedroom/Beds", "220", "Material", 99.0, 9, 0, 0),
            ("17", "Bedroom/Beds", "221", "Color", 99.0, 11, 1, 0),
        ],
        columns=["CATEGORY ID", "CATEGORY", "ATTRIBUTE ID", "ATTRIBUTE NAME", "ATTRIBUTE ITEM %", "POSITION", "TOLERATE", "ALLOW SINGLE"],
    )
    products_df = pd.DataFrame(
        [
            {
                "PRODUCT ID": "1",
                "CATEGORY ID": "17",
                "PRODUCT CATEGORY": "Beds",
                "PRODUCT CATEGORY PATH": "Bedroom/Beds",
                "BRAND": "Furniture of America",
                "WEB ID": "qb1164296",
                "PRODUCT NAME": "Clapton Twin Over Full Metal Bunk Bed",
                "collection_type": "Clapton Collection",
                "bed_size_measure": "Twin Over Full",
                "bed_type": "Bunk Bed",
                "ptype": "Bunk Bed",
                "material_type": "Metal",
                "color": "",
            },
            {
                "PRODUCT ID": "2",
                "CATEGORY ID": "17",
                "PRODUCT CATEGORY": "Beds",
                "PRODUCT CATEGORY PATH": "Bedroom/Beds",
                "BRAND": "Furniture of America",
                "WEB ID": "qb_fallback_first",
                "PRODUCT NAME": "Clapton Twin Over Full Metal Bunk Bed",
                "collection_type": "Clapton Collection",
                "bed_size_measure": "Twin Over Full",
                "bed_type": "Panel Bed",  # Neither Metal nor Bunk Bed matches -> keep first ("Metal") on Bed Type, cascade Bunk Bed to PType
                "ptype": "Bunk Bed",
                "material_type": "Wood",
                "color": "",
            },
        ]
    )
    res = run_extraction_pipeline(
        products_df=products_df,
        attributes_df=attr_df,
        name_col="PRODUCT NAME",
        brand_col="BRAND",
        category_col="PRODUCT CATEGORY",
        category_path_col="PRODUCT CATEGORY PATH",
        category_id_col="CATEGORY ID",
        product_id_col="PRODUCT ID",
        web_id_col="WEB ID",
        approved_df=approved_df,
        config=ExtractionConfig(enable_fuzzy=False),
    )
    d0 = json.loads(res.all_products_df.iloc[0]["Data"])
    assert d0["Collection"] == "Clapton"
    assert d0["Bed Size"] == "Twin Over Full"
    assert d0["Bed Type"] == "Bunk Bed"
    assert d0["Material"] == "Metal"

    d1 = json.loads(res.all_products_df.iloc[1]["Data"])
    assert d1["Bed Type"] == "Metal"
    assert d1["PType"] == "Bunk Bed"


def test_material_runtime_color_fallback_and_existing_color_guard() -> None:
    from product_name_parser.pipeline import run_extraction_pipeline

    attr_df = pd.DataFrame(
        [
            ("217", "ptype", "PType", "Chest", ""),
            ("220", "material_type", "Material", "Cherry", ""),
            ("220", "material_type", "Material", "Wood", ""),
            ("221", "color", "Color", "White", ""),
            ("221", "color", "Color", "Black", ""),
        ],
        columns=["ATTRIBUTE_ID", "ATTRIBUTE_CODE", "FRONTEND_LABEL", "OPTION", "SYNONYMS"],
    )
    approved_df = pd.DataFrame(
        [
            ("38", "Bedroom/Chests", "217", "Product Type", 99.0, 2, 1, 1),
            ("38", "Bedroom/Chests", "220", "Material", 98.0, 5, 0, 0),
            ("38", "Bedroom/Chests", "221", "Color", 99.0, 8, 1, 0),
        ],
        columns=["CATEGORY ID", "CATEGORY", "ATTRIBUTE ID", "ATTRIBUTE NAME", "ATTRIBUTE ITEM %", "POSITION", "TOLERATE", "ALLOW SINGLE"],
    )
    products_df = pd.DataFrame(
        [
            {
                "PRODUCT ID": "1",
                "CATEGORY ID": "38",
                "PRODUCT CATEGORY": "Chests",
                "PRODUCT CATEGORY PATH": "Bedroom/Chests",
                "BRAND": "",
                "WEB ID": "qb_m1",
                "PRODUCT NAME": "Chest in Cherry",
                "material_type": "Wood",
                "color": "Cherry",  # Mismatches Material, matches Color, Color not already matched -> move Cherry to Color
            },
            {
                "PRODUCT ID": "2",
                "CATEGORY ID": "38",
                "PRODUCT CATEGORY": "Chests",
                "PRODUCT CATEGORY PATH": "Bedroom/Chests",
                "BRAND": "",
                "WEB ID": "qb_m2",
                "PRODUCT NAME": "White Chest in Cherry",
                "material_type": "Wood",
                "color": "White",  # Color already has "White" matching 1SB Color -> keep Cherry in Material
            },
            {
                "PRODUCT ID": "3",
                "CATEGORY ID": "38",
                "PRODUCT CATEGORY": "Chests",
                "PRODUCT CATEGORY PATH": "Bedroom/Chests",
                "BRAND": "",
                "WEB ID": "qb_m3",
                "PRODUCT NAME": "Wood Chest in Black",
                "material_type": "",
                "color": "Black",  # Wood doesn't match Color -> keep Wood in Material
            },
        ]
    )
    res = run_extraction_pipeline(
        products_df=products_df,
        attributes_df=attr_df,
        name_col="PRODUCT NAME",
        brand_col="BRAND",
        category_col="PRODUCT CATEGORY",
        category_path_col="PRODUCT CATEGORY PATH",
        category_id_col="CATEGORY ID",
        product_id_col="PRODUCT ID",
        web_id_col="WEB ID",
        approved_df=approved_df,
        config=ExtractionConfig(enable_fuzzy=False),
    )
    d0 = json.loads(res.all_products_df.iloc[0]["Data"])
    assert "Material" not in d0
    assert d0["Color"] == "Cherry"

    d1 = json.loads(res.all_products_df.iloc[1]["Data"])
    assert d1["Material"] == "Cherry"
    assert d1["Color"] == "White"

    d2 = json.loads(res.all_products_df.iloc[2]["Data"])
    assert d2["Material"] == "Wood"
    assert d2["Color"] == "Black"


def test_reference_brand_first_prevents_collection_swallow() -> None:
    from product_name_parser.pipeline import run_extraction_pipeline

    attr_df = pd.DataFrame(
        [
            ("133", "brand", "Brand", "ACME", ""),
            ("224", "collection_type", "Collection", "ACME Madison Collection", ""),
            ("224", "collection_type", "Collection", "Madison Collection", ""),
            ("218", "bed_type", "Bed Type", "Panel Bed", "Panel"),
            ("217", "ptype", "PType", "Bedroom Set", ""),
            ("221", "color", "Color", "Espresso", ""),
        ],
        columns=["ATTRIBUTE_ID", "ATTRIBUTE_CODE", "FRONTEND_LABEL", "OPTION", "SYNONYMS"],
    )
    approved_df = pd.DataFrame(
        [
            ("10", "Bedroom/Bedroom Sets", "133", "Brand", 100.0, 1, 1),
            ("10", "Bedroom/Bedroom Sets", "224", "Collection", 99.8, 2, 1),
            ("10", "Bedroom/Bedroom Sets", "218", "Bed Type", 99.8, 3, 1),
            ("10", "Bedroom/Bedroom Sets", "217", "PType", 100.0, 4, 1),
            ("10", "Bedroom/Bedroom Sets", "221", "Color", 100.0, 5, 0),
        ],
        columns=["CATEGORY ID", "CATEGORY", "ATTRIBUTE ID", "ATTRIBUTE NAME", "ATTRIBUTE ITEM %", "POSITION", "ALLOW SINGLE"],
    )
    products_df = pd.DataFrame(
        [
            {
                "PRODUCT ID": "16657",
                "CATEGORY ID": "10",
                "PRODUCT CATEGORY": "Bedroom Sets",
                "PRODUCT CATEGORY PATH": "Bedroom/Bedroom Sets",
                "BRAND": "ACME",
                "WEB ID": "qb16657",
                "PRODUCT NAME": "Acme Madison Panel Bedroom Set in Espresso",
            },
            {
                "PRODUCT ID": "16658",
                "CATEGORY ID": "10",
                "PRODUCT CATEGORY": "Bedroom Sets",
                "PRODUCT CATEGORY PATH": "Bedroom/Bedroom Sets",
                "BRAND": "Ashley",
                "WEB ID": "qb16658",
                "PRODUCT NAME": "Acme Madison Panel Bedroom Set in Espresso",
            },
        ]
    )
    res = run_extraction_pipeline(
        products_df=products_df,
        attributes_df=attr_df,
        name_col="PRODUCT NAME",
        brand_col="BRAND",
        category_col="PRODUCT CATEGORY",
        category_path_col="PRODUCT CATEGORY PATH",
        category_id_col="CATEGORY ID",
        product_id_col="PRODUCT ID",
        web_id_col="WEB ID",
        approved_df=approved_df,
        config=ExtractionConfig(enable_fuzzy=False, include_ref_brand_in_json=False),
    )
    # Row 0: BRAND=ACME -> Reference-Brand-First claims "Acme" as Brand, leaving "Madison" for Collection
    d0 = json.loads(res.all_products_df.iloc[0]["Data"])
    assert d0["Brand"] == "Acme"
    assert d0["Collection"] == "Madison"
    assert d0["Bed Type"] == "Panel"
    assert d0["PType"] == "Bedroom Set"
    assert d0["Color"] == "Espresso"

    # Row 1: BRAND=Ashley -> "Acme" is not ref_brand, so longest-match fallback still works without stealing unrelated words
    d1 = json.loads(res.all_products_df.iloc[1]["Data"])
    assert d1["Collection"] == "Acme Madison"
