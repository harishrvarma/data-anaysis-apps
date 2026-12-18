"""Deterministic format identification and category attribute pattern builders."""

from __future__ import annotations

import json
from collections import Counter, OrderedDict
from dataclasses import dataclass
from typing import Any, Dict, FrozenSet, List, Set, Tuple

import pandas as pd

from .config import APPROVED_ATTR_TO_EXTRACTED_LABEL
from .extractor import ExtractionResult

# Canonical, human-friendly attribute display order for the `Attributes` column
GENERAL_ATTRIBUTE_ORDER: List[str] = [
    "Brand",
    "Collection",
    "PType",
    "Type Group",
    "Bed Type",
    "Chair Type",
    "Chair Type (Livingroom)",
    "Desk Type",
    "Clock Type",
    "Mattress Type",
    "Product Design",
    "Bed Size",
    "Bed Options",
    "Mattress Size",
    "Pillow Size",
    "Rug Size",
    "Size",
    "Mattress Thickness",
    "Height",
    "Seat Height",
    "Pieces in Set",
    "Number Of Drawers",
    "Seating Capacity",
    "Table Top Shape",
    "Table Base Style",
    "Back Style",
    "Arm Style",
    "Leg Style",
    "Chair Design",
    "Orientation",
    "Corner Type",
    "Layout",
    "Material",
    "Upholstery Material",
    "Frame Material",
    "Seat Material",
    "Material Group",
    "Material Features",
    "Fill",
    "Wood Tone",
    "Color",
    "Style",
    "Virtual Styles",
    "Key Features",
    "Storage",
    "Adjustability Features",
    "Comfort Level",
    "Seat Plushness",
    "Mattress Top",
    "Reclining Type",
    "Reclining Mechanism",
    "Fireplace Option",
    "Gift Card Type",
]
_GENERAL_ORDER_INDEX: Dict[str, int] = {name: i for i, name in enumerate(GENERAL_ATTRIBUTE_ORDER)}


def sort_attributes_general_order(attrs: FrozenSet[str] | List[str]) -> List[str]:
    """Sort attribute names in a consistent, logical general order for review."""
    return sorted(set(attrs), key=lambda a: (_GENERAL_ORDER_INDEX.get(a, 10_000), a.lower()))


@dataclass
class FormatAssignment:
    """Result of grouping all products into deterministic Format IDs."""

    format_ids: List[str]
    unique_formats_df: pd.DataFrame
    max_cols: int


def _format_id_from_index(idx: int) -> str:
    """Generate deterministic zero-padded Approved Format ID (F001, F002, ...)."""
    return f"F{idx:03d}"


def _missing_format_id_from_index(idx: int) -> str:
    """Generate deterministic zero-padded Missing Format ID (MF001, MF002, ...)."""
    return f"MF{idx:03d}"


def identify_unique_formats(
    extraction_results: List[ExtractionResult],
    categories: List[Any] | None = None,
    brands: List[Any] | None = None,
    web_ids: List[Any] | None = None,
) -> FormatAssignment:
    """
    Assign deterministic Format IDs by first-occurrence order of format signatures
    and construct the Unique Ordered Formats DataFrame with:
    Category, Product Name, Brand, WebID, Data, Format ID, Product Count, col_1..col_N.
    """
    sig_to_id: OrderedDict[str, str] = OrderedDict()
    sig_to_attr_seq: Dict[str, List[str]] = {}
    sig_to_count: Dict[str, int] = {}
    sig_to_example: Dict[str, Dict[str, str]] = {}

    assigned_ids: List[str] = []
    max_cols = 0

    for idx, res in enumerate(extraction_results):
        sig = res.format_signature
        attr_seq = [attr for attr, _ in res.format_sequence]
        if len(attr_seq) > max_cols:
            max_cols = len(attr_seq)

        if sig not in sig_to_id:
            fid = _format_id_from_index(len(sig_to_id) + 1)
            sig_to_id[sig] = fid
            sig_to_attr_seq[sig] = attr_seq
            sig_to_count[sig] = 0

            raw_cat = ""
            if categories is not None and idx < len(categories):
                c_val = categories[idx]
                raw_cat = "" if c_val is None or str(c_val).lower() == "nan" else str(c_val).strip()
            if not raw_cat:
                raw_cat = res.extracted_category

            raw_brand = ""
            if brands is not None and idx < len(brands):
                b_val = brands[idx]
                raw_brand = "" if b_val is None or str(b_val).lower() == "nan" else str(b_val).strip()
            if not raw_brand:
                raw_brand = res.extracted_brand

            raw_web_id = ""
            if web_ids is not None and idx < len(web_ids):
                w_val = web_ids[idx]
                raw_web_id = "" if w_val is None or str(w_val).lower() == "nan" else str(w_val).strip()

            sig_to_example[sig] = {
                "Category": raw_cat,
                "Product Name": res.original_name,
                "Brand": raw_brand,
                "WebID": raw_web_id,
                "Data": res.extracted_json,
            }

        sig_to_count[sig] += 1
        assigned_ids.append(sig_to_id[sig])

    max_cols = max(1, max_cols)
    dynamic_col_names = [f"col_{i}" for i in range(1, max_cols + 1)]

    unique_rows: List[Dict[str, Any]] = []
    for sig, fid in sig_to_id.items():
        attr_seq = sig_to_attr_seq[sig]
        ex = sig_to_example[sig]
        row: Dict[str, Any] = {
            "Category": ex["Category"],
            "Product Name": ex["Product Name"],
            "Brand": ex["Brand"],
            "WebID": ex["WebID"],
            "Data": ex["Data"],
            "Format ID": fid,
            "Product Count": sig_to_count[sig],
        }
        for col_idx, col_name in enumerate(dynamic_col_names):
            row[col_name] = attr_seq[col_idx] if col_idx < len(attr_seq) else ""
        unique_rows.append(row)

    unique_formats_df = pd.DataFrame(unique_rows)

    return FormatAssignment(
        format_ids=assigned_ids,
        unique_formats_df=unique_formats_df,
        max_cols=max_cols,
    )


def assign_global_format_ids(
    extraction_results: List[ExtractionResult],
    other_maps: List[Dict[str, str]] | None = None,
) -> Tuple[List[str], List[str], List[str], List[str], List[str], pd.DataFrame]:
    """
    Assign global deterministic Format IDs:
      - Approved Format IDs (`F001`, `F002`, ...) based on approved unique attributes.
      - Missing Format IDs (`MF001`, `MF002`, ...) for products with unapproved attributes
        (`other_maps`), combining approved + unapproved attributes.
    Returns:
      - per_product_format_ids: list of Approved Format IDs aligned with extraction_results
      - per_product_attr_strings: list of comma-separated approved `Attributes` strings
      - per_product_missing_format_ids: list of Missing Format IDs (`MF###` or `""`)
      - per_product_missing_attr_strings: list of comma-separated combined `Missing Attributes` (or `""`)
      - per_product_unapproved_attr_strings: list of comma-separated `Unapproved Attributes` (or `""`)
      - format_records_df: Output 3 (`Format ID`, `Format Type`, `Attributes`, `Unapproved Attributes`,
        `Attribute Used Count`, `Total Products`)
    """
    per_product_attrs: List[str] = []
    attr_counts: Counter[str] = Counter()
    attr_used_cnt_map: Dict[str, int] = {}

    per_product_missing_attrs: List[str] = []
    per_product_unapproved_attrs: List[str] = []
    missing_counts: Counter[str] = Counter()
    missing_used_cnt_map: Dict[str, int] = {}
    missing_unapproved_union: Dict[str, Set[str]] = {}

    for idx, res in enumerate(extraction_results):
        approved_list = [attr for attr, _ in res.format_sequence]
        ordered_unique = sort_attributes_general_order(approved_list)
        attr_str = ", ".join(ordered_unique)
        per_product_attrs.append(attr_str)
        attr_counts[attr_str] += 1
        attr_used_cnt_map[attr_str] = len(ordered_unique)

        omap = other_maps[idx] if (other_maps is not None and idx < len(other_maps)) else {}
        if omap:
            approved_lower = {a.lower() for a in ordered_unique}
            unapproved_only = sort_attributes_general_order(
                [k for k in omap.keys() if k and k.lower() not in approved_lower]
            )
            combined_unique = sort_attributes_general_order(ordered_unique + list(omap.keys()))
            m_str = ", ".join(combined_unique)
            u_str = ", ".join(unapproved_only)
            per_product_missing_attrs.append(m_str)
            per_product_unapproved_attrs.append(u_str)
            missing_counts[m_str] += 1
            missing_used_cnt_map[m_str] = len(combined_unique)
            missing_unapproved_union.setdefault(m_str, set()).update(unapproved_only)
        else:
            per_product_missing_attrs.append("")
            per_product_unapproved_attrs.append("")

    # Sort Approved deterministically by Total Products descending, then Attributes ascending
    sorted_attr_combos = sorted(
        attr_counts.keys(),
        key=lambda s: (-attr_counts[s], s),
    )
    combo_to_fid: Dict[str, str] = {
        combo: _format_id_from_index(idx + 1)
        for idx, combo in enumerate(sorted_attr_combos)
    }
    per_product_format_ids = [combo_to_fid[a_str] for a_str in per_product_attrs]

    # Sort Missing deterministically by Total Products descending, then Attributes ascending
    sorted_missing_combos = sorted(
        missing_counts.keys(),
        key=lambda s: (-missing_counts[s], s),
    )
    combo_to_mfid: Dict[str, str] = {
        combo: _missing_format_id_from_index(idx + 1)
        for idx, combo in enumerate(sorted_missing_combos)
    }
    per_product_missing_format_ids = [
        combo_to_mfid[m_str] if m_str else ""
        for m_str in per_product_missing_attrs
    ]

    record_rows: List[Dict[str, Any]] = [
        {
            "Format ID": combo_to_fid[combo],
            "Format Type": "Approved",
            "Attributes": combo,
            "Unapproved Attributes": "",
            "Attribute Used Count": attr_used_cnt_map[combo],
            "Total Products": attr_counts[combo],
        }
        for combo in sorted_attr_combos
    ]
    for combo in sorted_missing_combos:
        unapp_sorted = sort_attributes_general_order(list(missing_unapproved_union.get(combo, set())))
        record_rows.append(
            {
                "Format ID": combo_to_mfid[combo],
                "Format Type": "Missing",
                "Attributes": combo,
                "Unapproved Attributes": ", ".join(unapp_sorted),
                "Attribute Used Count": missing_used_cnt_map[combo],
                "Total Products": missing_counts[combo],
            }
        )

    format_records_df = pd.DataFrame(
        record_rows,
        columns=[
            "Format ID",
            "Format Type",
            "Attributes",
            "Unapproved Attributes",
            "Attribute Used Count",
            "Total Products",
        ],
    )
    return (
        per_product_format_ids,
        per_product_attrs,
        per_product_missing_format_ids,
        per_product_missing_attrs,
        per_product_unapproved_attrs,
        format_records_df,
    )


def _finalize_category_pattern_table(
    cat_totals: Counter[str],
    pattern_counts: Dict[Tuple[str, str, FrozenSet[str]], int],
    variant_counts: Dict[Tuple[str, str, FrozenSet[str], str], int],
    variant_example: Dict[Tuple[str, str, FrozenSet[str], str], Dict[str, Any]],
    pattern_row_freq: Counter[str],
    pattern_unapproved_union: Dict[Tuple[str, str, FrozenSet[str]], Set[str]] | None = None,
) -> pd.DataFrame:
    """Assemble a sorted Category Pattern DataFrame with sparse per-attribute columns."""
    include_type_cols = pattern_unapproved_union is not None

    best_variant_for_pattern: Dict[Tuple[str, str, FrozenSet[str]], Tuple[int, Dict[str, Any]]] = {}
    for vkey, v_cnt in variant_counts.items():
        pkey = (vkey[0], vkey[1], vkey[2])
        prev = best_variant_for_pattern.get(pkey)
        if prev is None or v_cnt > prev[0]:
            best_variant_for_pattern[pkey] = (v_cnt, variant_example[vkey])

    all_used_attrs: List[str] = [
        attr for attr, cnt in sorted(pattern_row_freq.items(), key=lambda item: (-item[1], item[0])) if cnt > 0
    ]

    sorted_keys = sorted(
        pattern_counts.keys(),
        key=lambda k: (k[0].lower(), -pattern_counts[k], -len(k[2])),
    )

    rows: List[Dict[str, Any]] = []
    for key in sorted_keys:
        cat_key, fmt_type, attr_set = key
        total_items = cat_totals[cat_key]
        match_items = pattern_counts[key]
        match_pct = round((match_items / total_items * 100.0), 2) if total_items > 0 else 0.0
        ordered_general = sort_attributes_general_order(attr_set)
        _, ex = best_variant_for_pattern[key]

        row: Dict[str, Any] = {
            "Category": cat_key,
            "Product Name": ex["Product Name"],
            "Product Brand": ex["Product Brand"],
            "WebID": ex["WebID"],
            "Data": ex["Data"],
            "Format ID": ex["Format ID"],
            "Total Items": total_items,
            "Match Pattern Items": match_items,
            "Match Pattern Percentage": match_pct,
            "Attribute Used Count": len(attr_set),
            "Attributes": ", ".join(ordered_general),
            "Sequence": ex["Sequence"],
        }
        if include_type_cols and pattern_unapproved_union is not None:
            unapp_list = sort_attributes_general_order(list(pattern_unapproved_union.get(key, set())))
            row["Format Type"] = fmt_type
            row["Unapproved Attributes"] = ", ".join(unapp_list) if fmt_type == "Missing" else ""
        for attr_name in all_used_attrs:
            row[attr_name] = attr_name if attr_name in attr_set else ""
        rows.append(row)

    base_cols = [
        "Category",
        "Product Name",
        "Product Brand",
        "WebID",
        "Data",
        "Format ID",
    ]
    if include_type_cols:
        base_cols.append("Format Type")
    base_cols.extend(
        [
            "Total Items",
            "Match Pattern Items",
            "Match Pattern Percentage",
            "Attribute Used Count",
            "Attributes",
        ]
    )
    if include_type_cols:
        base_cols.append("Unapproved Attributes")
    base_cols.append("Sequence")
    return pd.DataFrame(rows, columns=base_cols + all_used_attrs)


def build_category_attribute_patterns(
    extraction_results: List[ExtractionResult],
    categories: List[str],
    brands: List[str] | None = None,
    web_ids: List[str] | None = None,
    format_ids: List[str] | None = None,
) -> pd.DataFrame:
    """
    Build `category-wise-name-formats-mapped-attributes.xlsx`:
    Grouped per (Category, frozenset_of_approved_attributes) using Approved Format IDs (`F###`).
    """
    cat_totals: Counter[str] = Counter()
    pattern_counts: Dict[Tuple[str, str, FrozenSet[str]], int] = Counter()
    variant_counts: Dict[Tuple[str, str, FrozenSet[str], str], int] = Counter()
    variant_example: Dict[Tuple[str, str, FrozenSet[str], str], Dict[str, Any]] = {}
    pattern_row_freq: Counter[str] = Counter()

    for idx, res in enumerate(extraction_results):
        cat_key = categories[idx] if idx < len(categories) and categories[idx] else "(Uncategorized)"
        cat_totals[cat_key] += 1

        attr_seq = [attr for attr, _ in res.format_sequence]
        attr_set = frozenset(attr_seq)
        pkey = (cat_key, "Approved", attr_set)
        is_new_pattern = pkey not in pattern_counts
        pattern_counts[pkey] += 1
        if is_new_pattern:
            for a in attr_set:
                pattern_row_freq[a] += 1

        sig = res.format_signature
        vkey = (cat_key, "Approved", attr_set, sig)
        variant_counts[vkey] += 1
        if vkey not in variant_example:
            variant_example[vkey] = {
                "Category": cat_key,
                "Product Name": res.original_name,
                "Product Brand": brands[idx] if (brands is not None and idx < len(brands)) else res.extracted_brand,
                "WebID": web_ids[idx] if (web_ids is not None and idx < len(web_ids)) else "",
                "Data": res.extracted_json,
                "Format ID": format_ids[idx] if (format_ids is not None and idx < len(format_ids)) else "",
                "Sequence": " -> ".join(attr_seq),
            }

    return _finalize_category_pattern_table(
        cat_totals=cat_totals,
        pattern_counts=pattern_counts,
        variant_counts=variant_counts,
        variant_example=variant_example,
        pattern_row_freq=pattern_row_freq,
        pattern_unapproved_union=None,
    )


def build_category_all_attribute_patterns(
    extraction_results: List[ExtractionResult],
    categories: List[str],
    brands: List[str] | None = None,
    web_ids: List[str] | None = None,
    format_ids: List[str] | None = None,
    other_maps: List[Dict[str, str]] | None = None,
    missing_format_ids: List[str] | None = None,
) -> pd.DataFrame:
    """
    Build `category-wise-name-formats-all-attributes.xlsx`:
    Uses each product's Missing Format (`MF###` = approved + unapproved attributes) when it has
    unmapped attributes, and its Approved Format (`F###`) otherwise — mixed cleanly per Category.
    """
    cat_totals: Counter[str] = Counter()
    pattern_counts: Dict[Tuple[str, str, FrozenSet[str]], int] = Counter()
    variant_counts: Dict[Tuple[str, str, FrozenSet[str], str], int] = Counter()
    variant_example: Dict[Tuple[str, str, FrozenSet[str], str], Dict[str, Any]] = {}
    pattern_unapproved_union: Dict[Tuple[str, str, FrozenSet[str]], Set[str]] = {}
    pattern_row_freq: Counter[str] = Counter()

    for idx, res in enumerate(extraction_results):
        cat_key = categories[idx] if idx < len(categories) and categories[idx] else "(Uncategorized)"
        cat_totals[cat_key] += 1

        attr_seq = [attr for attr, _ in res.format_sequence]
        attr_set = frozenset(attr_seq)
        omap = other_maps[idx] if (other_maps is not None and idx < len(other_maps)) else {}

        if omap:
            fmt_type = "Missing"
            approved_lower = {a.lower() for a in attr_seq}
            unapproved_only = [k for k in omap.keys() if k and k.lower() not in approved_lower]
            effective_seq = attr_seq + [k for k in unapproved_only if k not in attr_set]
            effective_set = frozenset(effective_seq)
            fid = missing_format_ids[idx] if (missing_format_ids is not None and idx < len(missing_format_ids)) else ""
            sig = " > ".join(effective_seq) if effective_seq else "(Unmatched)"
            combined_data = dict(res.attributes_dict)
            for k, v in omap.items():
                if k not in combined_data:
                    combined_data[k] = v
            data_json = json.dumps(combined_data, ensure_ascii=False)
        else:
            fmt_type = "Approved"
            unapproved_only = []
            effective_seq = attr_seq
            effective_set = attr_set
            fid = format_ids[idx] if (format_ids is not None and idx < len(format_ids)) else ""
            sig = res.format_signature
            data_json = res.extracted_json

        pkey = (cat_key, fmt_type, effective_set)
        is_new_pattern = pkey not in pattern_counts
        pattern_counts[pkey] += 1
        if is_new_pattern:
            for a in effective_set:
                pattern_row_freq[a] += 1
        if unapproved_only:
            pattern_unapproved_union.setdefault(pkey, set()).update(unapproved_only)

        vkey = (cat_key, fmt_type, effective_set, sig)
        variant_counts[vkey] += 1
        if vkey not in variant_example:
            variant_example[vkey] = {
                "Category": cat_key,
                "Product Name": res.original_name,
                "Product Brand": brands[idx] if (brands is not None and idx < len(brands)) else res.extracted_brand,
                "WebID": web_ids[idx] if (web_ids is not None and idx < len(web_ids)) else "",
                "Data": data_json,
                "Format ID": fid,
                "Sequence": " -> ".join(effective_seq),
            }

    return _finalize_category_pattern_table(
        cat_totals=cat_totals,
        pattern_counts=pattern_counts,
        variant_counts=variant_counts,
        variant_example=variant_example,
        pattern_row_freq=pattern_row_freq,
        pattern_unapproved_union=pattern_unapproved_union,
    )


def build_approved_category_map(approved_df: pd.DataFrame) -> Dict[str, Set[str]]:
    """
    Parse 1sb-category_attributes.csv into a mapping:
      normalized_category_key -> set of approved extracted attribute labels.
    Supports both full path ('Bar & Game/Bar Tables and Pub Tables') and leaf ('Bar Tables and Pub Tables').
    """
    cols = {str(c).strip().lower(): str(c) for c in approved_df.columns}
    cat_col = cols.get("category") or list(approved_df.columns)[0]
    attr_col = cols.get("attribute") or list(approved_df.columns)[min(2, len(approved_df.columns) - 1)]

    approved_map: Dict[str, Set[str]] = {}
    for raw_cat, raw_attr in zip(approved_df[cat_col], approved_df[attr_col]):
        if pd.isna(raw_cat) or pd.isna(raw_attr):
            continue
        cat_s = str(raw_cat).strip()
        attr_s = str(raw_attr).strip()
        if not cat_s or not attr_s:
            continue
        mapped_attr = APPROVED_ATTR_TO_EXTRACTED_LABEL.get(attr_s.lower(), attr_s)
        approved_map.setdefault(cat_s.lower(), set()).add(mapped_attr.lower())

    return approved_map


def build_approved_category_patterns(
    extraction_results: List[ExtractionResult],
    categories: List[str],
    category_paths: List[str],
    brands: List[str],
    web_ids: List[str],
    format_ids: List[str],
    approved_df: pd.DataFrame,
) -> pd.DataFrame:
    """
    Build Output 3 (approved-category-wise-name-formats.xlsx):
    Keep ONLY categories present in 1sb-category_attributes.csv, filter each product's
    extracted attributes to ONLY those approved for its category, and format identically
    to category-wise-name-formats.xlsx.
    """
    approved_map = build_approved_category_map(approved_df)
    if not approved_map:
        return pd.DataFrame(
            columns=[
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
        )

    cat_totals: Counter[str] = Counter()
    pattern_counts: Dict[Tuple[str, FrozenSet[str]], int] = Counter()
    variant_counts: Dict[Tuple[str, FrozenSet[str], str], int] = Counter()
    variant_example: Dict[Tuple[str, FrozenSet[str], str], Dict[str, Any]] = {}
    pattern_row_freq: Counter[str] = Counter()

    for idx, res in enumerate(extraction_results):
        cat_path = category_paths[idx].strip() if idx < len(category_paths) and category_paths[idx] else ""
        cat_leaf = categories[idx].strip() if idx < len(categories) and categories[idx] else ""

        # Match against full category path first (112/112 match in 1sb-category_attributes.csv), fallback to leaf
        allowed_lower: Set[str] | None = None
        if cat_path and cat_path.lower() in approved_map:
            allowed_lower = approved_map[cat_path.lower()]
        elif cat_leaf and cat_leaf.lower() in approved_map:
            allowed_lower = approved_map[cat_leaf.lower()]

        if allowed_lower is None:
            continue

        cat_key = cat_leaf if cat_leaf else cat_path
        cat_totals[cat_key] += 1

        # Filter format_sequence and Data JSON to ONLY approved attributes for this category
        filtered_seq: List[Tuple[str, str]] = []
        for attr, val in res.format_sequence:
            if attr.lower() in allowed_lower:
                if filtered_seq and filtered_seq[-1][0] == attr:
                    prev_a, prev_v = filtered_seq[-1]
                    filtered_seq[-1] = (prev_a, f"{prev_v}, {val}")
                else:
                    filtered_seq.append((attr, val))

        filtered_data: Dict[str, str] = {
            k: v for k, v in res.attributes_dict.items() if k.lower() in allowed_lower
        }

        attr_seq = [a for a, _ in filtered_seq]
        attr_set = frozenset(attr_seq)
        sig = " > ".join(attr_seq) if attr_seq else "(Unmatched)"

        pkey = (cat_key, attr_set)
        is_new_pattern = pkey not in pattern_counts
        pattern_counts[pkey] += 1
        if is_new_pattern:
            for a in attr_set:
                pattern_row_freq[a] += 1

        vkey = (cat_key, attr_set, sig)
        variant_counts[vkey] += 1
        if vkey not in variant_example:
            variant_example[vkey] = {
                "Category": cat_key,
                "Product Name": res.original_name,
                "Product Brand": brands[idx] if idx < len(brands) else res.extracted_brand,
                "WebID": web_ids[idx] if idx < len(web_ids) else "",
                "Data": json.dumps(filtered_data, ensure_ascii=False),
                "Format ID": format_ids[idx] if idx < len(format_ids) else "",
                "Sequence": " -> ".join(attr_seq),
            }

    best_variant_for_pattern: Dict[Tuple[str, FrozenSet[str]], Tuple[int, Dict[str, Any]]] = {}
    for vkey, v_cnt in variant_counts.items():
        pkey = (vkey[0], vkey[1])
        prev = best_variant_for_pattern.get(pkey)
        if prev is None or v_cnt > prev[0]:
            best_variant_for_pattern[pkey] = (v_cnt, variant_example[vkey])

    all_used_attrs: List[str] = [
        attr for attr, cnt in sorted(pattern_row_freq.items(), key=lambda item: (-item[1], item[0])) if cnt > 0
    ]

    sorted_keys = sorted(
        pattern_counts.keys(),
        key=lambda k: (k[0].lower(), -pattern_counts[k], -len(k[1])),
    )

    rows: List[Dict[str, Any]] = []
    for key in sorted_keys:
        cat_key, attr_set = key
        total_items = cat_totals[cat_key]
        match_items = pattern_counts[key]
        match_pct = round((match_items / total_items * 100.0), 2) if total_items > 0 else 0.0
        ordered_general = sort_attributes_general_order(attr_set)
        _, ex = best_variant_for_pattern[key]

        row: Dict[str, Any] = {
            "Category": cat_key,
            "Product Name": ex["Product Name"],
            "Product Brand": ex["Product Brand"],
            "WebID": ex["WebID"],
            "Data": ex["Data"],
            "Format ID": ex["Format ID"],
            "Total Items": total_items,
            "Match Pattern Items": match_items,
            "Match Pattern Percentage": match_pct,
            "Attribute Used Count": len(attr_set),
            "Attributes": ", ".join(ordered_general),
            "Sequence": ex["Sequence"],
        }
        for attr_name in all_used_attrs:
            row[attr_name] = attr_name if attr_name in attr_set else ""
        rows.append(row)

    base_cols = [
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
    return pd.DataFrame(rows, columns=base_cols + all_used_attrs)


def build_category_unique_formats(
    extraction_results: List[ExtractionResult],
    categories: List[str],
    brands: List[str],
    web_ids: List[str],
    format_ids: List[str],
) -> pd.DataFrame:
    """
    Build ordered Category Formats sheet:
    Grouped per (Category, ordered format_signature) so ordering variants inside each Category
    can be inspected when needed, with `Attributes` in general canonical order.
    """
    cat_totals: Counter[str] = Counter()
    group_counts: Dict[Tuple[str, str], int] = Counter()
    group_example: Dict[Tuple[str, str], Dict[str, Any]] = {}
    row_attr_freq: Counter[str] = Counter()

    for idx, res in enumerate(extraction_results):
        cat_key = categories[idx] if idx < len(categories) and categories[idx] else "(Uncategorized)"
        sig = res.format_signature
        attr_seq = [attr for attr, _ in res.format_sequence]

        cat_totals[cat_key] += 1
        key = (cat_key, sig)
        group_counts[key] += 1

        if key not in group_example:
            attr_set = frozenset(attr_seq)
            ordered_general = sort_attributes_general_order(attr_set)
            for a in attr_set:
                row_attr_freq[a] += 1
            group_example[key] = {
                "Category": cat_key,
                "Product Name": res.original_name,
                "Product Brand": brands[idx] if idx < len(brands) else res.extracted_brand,
                "WebID": web_ids[idx] if idx < len(web_ids) else "",
                "Data": res.extracted_json,
                "Format ID": format_ids[idx] if idx < len(format_ids) else "",
                "Attribute Used Count": len(attr_set),
                "Attributes": ", ".join(ordered_general),
                "Sequence": " -> ".join(attr_seq),
                "_attr_set": attr_set,
            }

    all_used_attrs: List[str] = [
        attr for attr, cnt in sorted(row_attr_freq.items(), key=lambda item: (-item[1], item[0])) if cnt > 0
    ]

    sorted_keys = sorted(
        group_counts.keys(),
        key=lambda k: (k[0].lower(), -group_counts[k], k[1]),
    )

    rows: List[Dict[str, Any]] = []
    for key in sorted_keys:
        cat_key, _ = key
        total_items = cat_totals[cat_key]
        match_items = group_counts[key]
        match_pct = round((match_items / total_items * 100.0), 2) if total_items > 0 else 0.0
        ex = group_example[key]
        attr_set = ex["_attr_set"]

        row: Dict[str, Any] = {
            "Category": ex["Category"],
            "Product Name": ex["Product Name"],
            "Product Brand": ex["Product Brand"],
            "WebID": ex["WebID"],
            "Data": ex["Data"],
            "Format ID": ex["Format ID"],
            "Total Items": total_items,
            "Match Pattern Items": match_items,
            "Match Pattern Percentage": match_pct,
            "Attribute Used Count": ex["Attribute Used Count"],
            "Attributes": ex["Attributes"],
            "Sequence": ex["Sequence"],
        }
        for attr_name in all_used_attrs:
            row[attr_name] = attr_name if attr_name in attr_set else ""
        rows.append(row)

    base_cols = [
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
    return pd.DataFrame(rows, columns=base_cols + all_used_attrs)


def build_approved_category_map(approved_df: pd.DataFrame) -> Dict[str, Set[str]]:
    """
    Parse 1sb-category_attributes.csv into a mapping:
      normalized_category_key -> set of approved extracted attribute labels.
    Supports both full path ('Bar & Game/Bar Tables and Pub Tables') and leaf ('Bar Tables and Pub Tables').
    """
    cols = {str(c).strip().lower(): str(c) for c in approved_df.columns}
    cat_col = cols.get("category") or list(approved_df.columns)[0]
    attr_col = cols.get("attribute") or list(approved_df.columns)[min(2, len(approved_df.columns) - 1)]

    approved_map: Dict[str, Set[str]] = {}
    for raw_cat, raw_attr in zip(approved_df[cat_col], approved_df[attr_col]):
        if pd.isna(raw_cat) or pd.isna(raw_attr):
            continue
        cat_s = str(raw_cat).strip()
        attr_s = str(raw_attr).strip()
        if not cat_s or not attr_s:
            continue
        mapped_attr = APPROVED_ATTR_TO_EXTRACTED_LABEL.get(attr_s.lower(), attr_s)
        approved_map.setdefault(cat_s.lower(), set()).add(mapped_attr.lower())

    return approved_map


def build_approved_category_patterns(
    extraction_results: List[ExtractionResult],
    categories: List[str],
    category_paths: List[str],
    brands: List[str],
    web_ids: List[str],
    format_ids: List[str],
    approved_df: pd.DataFrame,
) -> pd.DataFrame:
    """
    Build Output 3 (approved-category-wise-name-formats.xlsx):
    Keep ONLY categories present in 1sb-category_attributes.csv, filter each product's
    extracted attributes to ONLY those approved for its category, and format identically
    to category-wise-name-formats.xlsx.
    """
    approved_map = build_approved_category_map(approved_df)
    if not approved_map:
        return pd.DataFrame(
            columns=[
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
        )

    cat_totals: Counter[str] = Counter()
    pattern_counts: Dict[Tuple[str, FrozenSet[str]], int] = Counter()
    variant_counts: Dict[Tuple[str, FrozenSet[str], str], int] = Counter()
    variant_example: Dict[Tuple[str, FrozenSet[str], str], Dict[str, Any]] = {}
    pattern_row_freq: Counter[str] = Counter()

    for idx, res in enumerate(extraction_results):
        cat_path = category_paths[idx].strip() if idx < len(category_paths) and category_paths[idx] else ""
        cat_leaf = categories[idx].strip() if idx < len(categories) and categories[idx] else ""

        # Match against full category path first (112/112 match in 1sb-category_attributes.csv), fallback to leaf
        allowed_lower: Set[str] | None = None
        if cat_path and cat_path.lower() in approved_map:
            allowed_lower = approved_map[cat_path.lower()]
        elif cat_leaf and cat_leaf.lower() in approved_map:
            allowed_lower = approved_map[cat_leaf.lower()]

        if allowed_lower is None:
            continue

        cat_key = cat_leaf if cat_leaf else cat_path
        cat_totals[cat_key] += 1

        # Filter format_sequence and Data JSON to ONLY approved attributes for this category
        filtered_seq: List[Tuple[str, str]] = []
        for attr, val in res.format_sequence:
            if attr.lower() in allowed_lower:
                if filtered_seq and filtered_seq[-1][0] == attr:
                    prev_a, prev_v = filtered_seq[-1]
                    filtered_seq[-1] = (prev_a, f"{prev_v}, {val}")
                else:
                    filtered_seq.append((attr, val))

        filtered_data: Dict[str, str] = {
            k: v for k, v in res.attributes_dict.items() if k.lower() in allowed_lower
        }

        attr_seq = [a for a, _ in filtered_seq]
        attr_set = frozenset(attr_seq)
        sig = " > ".join(attr_seq) if attr_seq else "(Unmatched)"

        pkey = (cat_key, attr_set)
        is_new_pattern = pkey not in pattern_counts
        pattern_counts[pkey] += 1
        if is_new_pattern:
            for a in attr_set:
                pattern_row_freq[a] += 1

        vkey = (cat_key, attr_set, sig)
        variant_counts[vkey] += 1
        if vkey not in variant_example:
            variant_example[vkey] = {
                "Category": cat_key,
                "Product Name": res.original_name,
                "Product Brand": brands[idx] if idx < len(brands) else res.extracted_brand,
                "WebID": web_ids[idx] if idx < len(web_ids) else "",
                "Data": json.dumps(filtered_data, ensure_ascii=False),
                "Format ID": format_ids[idx] if idx < len(format_ids) else "",
                "Sequence": " -> ".join(attr_seq),
            }

    best_variant_for_pattern: Dict[Tuple[str, FrozenSet[str]], Tuple[int, Dict[str, Any]]] = {}
    for vkey, v_cnt in variant_counts.items():
        pkey = (vkey[0], vkey[1])
        prev = best_variant_for_pattern.get(pkey)
        if prev is None or v_cnt > prev[0]:
            best_variant_for_pattern[pkey] = (v_cnt, variant_example[vkey])

    all_used_attrs: List[str] = [
        attr for attr, cnt in sorted(pattern_row_freq.items(), key=lambda item: (-item[1], item[0])) if cnt > 0
    ]

    sorted_keys = sorted(
        pattern_counts.keys(),
        key=lambda k: (k[0].lower(), -pattern_counts[k], -len(k[1])),
    )

    rows: List[Dict[str, Any]] = []
    for key in sorted_keys:
        cat_key, attr_set = key
        total_items = cat_totals[cat_key]
        match_items = pattern_counts[key]
        match_pct = round((match_items / total_items * 100.0), 2) if total_items > 0 else 0.0
        ordered_general = sort_attributes_general_order(attr_set)
        _, ex = best_variant_for_pattern[key]

        row: Dict[str, Any] = {
            "Category": cat_key,
            "Product Name": ex["Product Name"],
            "Product Brand": ex["Product Brand"],
            "WebID": ex["WebID"],
            "Data": ex["Data"],
            "Format ID": ex["Format ID"],
            "Total Items": total_items,
            "Match Pattern Items": match_items,
            "Match Pattern Percentage": match_pct,
            "Attribute Used Count": len(attr_set),
            "Attributes": ", ".join(ordered_general),
            "Sequence": ex["Sequence"],
        }
        for attr_name in all_used_attrs:
            row[attr_name] = attr_name if attr_name in attr_set else ""
        rows.append(row)

    base_cols = [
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
    return pd.DataFrame(rows, columns=base_cols + all_used_attrs)
