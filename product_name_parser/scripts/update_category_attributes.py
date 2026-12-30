"""Update 1sb-category_attributes.xlsx with all 62 attributes from enabled_products.xlsx."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook

from _paths import (
    CATEGORY_ATTRS_XLSX as CAT_XLSX,
    ENABLED_PRODUCTS_XLSX as ENABLED_XLSX,
    LAYERED_TXT,
    get_steps_dir,
)

EXTRA_CODES = ["brand", "color_gen", "material_group", "number_of_blades", "piece_set"]

EXTRA_ATTR_META = {
    "table_top_style": {"attribute_id": 215, "frontend_label": "Table Top Style", "frontend_input": "select"},
    "distress_finish": {"attribute_id": 239, "frontend_label": "Distress Finish", "frontend_input": "boolean"},
    "color_gen": {"attribute_id": 390, "frontend_label": "Color", "frontend_input": "multiselect"},
    "set_of": {"attribute_id": 415, "frontend_label": "Set Of", "frontend_input": "select"},
    "material_group": {"attribute_id": 441, "frontend_label": "Material Group", "frontend_input": "multiselect"},
    "reclining": {"attribute_id": 444, "frontend_label": "Reclining", "frontend_input": "boolean"},
    "upholstery_color": {"attribute_id": 492, "frontend_label": "Upholstery Color", "frontend_input": "multiselect"},
    "leg_color": {"attribute_id": 493, "frontend_label": "Leg Color", "frontend_input": "multiselect"},
    "number_of_blades": {"attribute_id": 508, "frontend_label": "Number Of Blades", "frontend_input": "select"},
}

TOLERATE_AIDS = {219, 220, 221, 390, 441}  # style, material_type, color, color_gen, material_group

# *_type attributes that serve as placeholder for ptype (217) when present in the same category
TYPE_PLACEHOLDER_AIDS = [218, 467, 483, 270, 364, 484, 292]  # bed_type, chair_type, living_room_chair_type, clock_type, corner_type, desk_type, mattress_type


def load_step(steps_dir: Path, step_num: int) -> list[dict[str, Any]]:
    text = (steps_dir / str(step_num) / "output.txt").read_text(encoding="utf-8")
    marker = "\nQuery execution time:"
    if marker in text:
        text = text[: text.rfind(marker)]
    return json.loads(text.strip())


ALL_CODES = [
    "adjustable", "arm_style", "back_style", "bed_size", "bed_size_measure", "bed_type",
    "chair_design", "chair_type", "clock_type", "collection_type", "color", "comfort_level",
    "corner_type", "desk_type", "distress_finish", "fill_material", "fireplace_option",
    "frame_material", "key_features", "leg_color", "leg_style", "living_room_chair_type",
    "material_type", "mattress_comfort", "mattress_height", "mattress_position",
    "mattress_size", "mattress_thickness", "mattress_top", "mattress_type",
    "number_of_drawers", "orientation", "pillow_fill", "pillow_size", "power_option",
    "product_design", "ptype", "reclining", "reclining_mechanism", "rug_size",
    "seat_height", "seat_material", "seat_plushness", "seating_capacity", "set_of",
    "size", "storage_options", "style", "table_base_style", "table_height",
    "table_top_shape", "table_top_style", "television_fit_size", "upholstery_color",
    "upholstery_material", "virtual_style", "wood_tone",
    "brand", "color_gen", "material_group", "number_of_blades", "piece_set",
]


def main() -> None:
    OLD_STEPS_DIR = get_steps_dir("PNP_OLD_STEPS_DIR")
    CAT_XLSX.parent.mkdir(parents=True, exist_ok=True)
    if LAYERED_TXT.exists():
        requested = [l.strip() for l in LAYERED_TXT.read_text(encoding="utf-8").splitlines() if l.strip()]
        for c in EXTRA_CODES:
            if c not in requested:
                requested.append(c)
    else:
        requested = list(ALL_CODES)

    meta_by_code = {
        r["attribute_code"]: r
        for r in load_step(OLD_STEPS_DIR, 224)
        if r["attribute_code"] in requested
    }
    for code, m in EXTRA_ATTR_META.items():
        if code in requested and code not in meta_by_code:
            meta_by_code[code] = m

    code_to_aid = {c: int(meta_by_code[c]["attribute_id"]) for c in requested}
    aid_to_label = {int(m["attribute_id"]): m["frontend_label"] for m in meta_by_code.values()}
    aid_to_input = {int(m["attribute_id"]): m["frontend_input"] for m in meta_by_code.values()}

    # Read existing 1sb-category_attributes.xlsx for existing TYPE and POSITION
    existing_type_by_aid: dict[int, str] = {}
    existing_pos: dict[tuple[int, int], int] = {}
    if CAT_XLSX.exists():
        wb_old = load_workbook(CAT_XLSX, read_only=True, data_only=True)
        ws_old = wb_old["attributes"]
        rows_old = ws_old.iter_rows(values_only=True)
        hdr = list(next(rows_old))
        i_cid = hdr.index("CATEGORY ID")
        i_aid = hdr.index("ATTRIBUTE ID")
        i_type = hdr.index("TYPE")
        i_pos = hdr.index("POSITION")
        for r in rows_old:
            cid = r[i_cid] if i_cid < len(r) else None
            aid = r[i_aid] if i_aid < len(r) else None
            try:
                cid_i, aid_i = int(cid), int(aid)
            except (TypeError, ValueError):
                continue
            if i_type < len(r) and r[i_type]:
                existing_type_by_aid.setdefault(aid_i, str(r[i_type]).strip())
            if i_pos < len(r) and r[i_pos] is not None:
                try:
                    existing_pos[(cid_i, aid_i)] = int(r[i_pos])
                except (TypeError, ValueError):
                    pass
        wb_old.close()

    # Scan enabled_products.xlsx to compute category item counts and attribute item counts
    print("Scanning enabled_products.xlsx...")
    wb_p = load_workbook(ENABLED_XLSX, read_only=True, data_only=True)
    ws_p = wb_p["Enabled Products"]
    rows_p = ws_p.iter_rows(values_only=True)
    hdr_p = list(next(rows_p))

    idx_cid = hdr_p.index("CATEGORY ID")
    idx_cpath = hdr_p.index("PRODUCT CATEGORY PATH")
    idx_cname = hdr_p.index("PRODUCT CATEGORY")

    col_to_aid: list[tuple[int, int]] = []
    for c in requested:
        col_name = "BRAND" if c == "brand" else c
        if col_name in hdr_p:
            col_to_aid.append((hdr_p.index(col_name), code_to_aid[c]))

    cat_item_count: dict[int, int] = defaultdict(int)
    cat_label: dict[int, str] = {}
    cat_attr_count: dict[int, dict[int, int]] = defaultdict(lambda: defaultdict(int))

    for r in rows_p:
        cid = r[idx_cid]
        if cid is None or str(cid).strip() == "":
            continue
        cid_i = int(cid)
        cat_item_count[cid_i] += 1
        if cid_i not in cat_label:
            cpath = str(r[idx_cpath] or "").strip()
            cname = str(r[idx_cname] or "").strip()
            cat_label[cid_i] = cpath if cpath else cname
        for col_idx, aid in col_to_aid:
            val = r[col_idx]
            if val is not None and str(val).strip() != "":
                cat_attr_count[cid_i][aid] += 1
    wb_p.close()

    # Determine TYPE ('general' vs 'specific') for each attribute
    attr_cat_presence: dict[int, int] = defaultdict(int)
    for cid_i, counts in cat_attr_count.items():
        for aid, cnt in counts.items():
            if cnt > 0:
                attr_cat_presence[aid] += 1

    total_cats = len(cat_item_count)
    type_by_aid: dict[int, str] = {}
    for aid in aid_to_label:
        if aid in existing_type_by_aid:
            type_by_aid[aid] = existing_type_by_aid[aid]
        else:
            # Commonly assigned across categories (>= 25% of categories or >= 30 categories) -> general
            type_by_aid[aid] = "general" if attr_cat_presence.get(aid, 0) >= max(30, total_cats * 0.25) else "specific"

    # Build rows per category
    out_rows: list[list[Any]] = []
    for cid_i in sorted(cat_item_count):
        item_cnt = cat_item_count[cid_i]
        cname = cat_label.get(cid_i, "")
        attr_counts = {aid: cnt for aid, cnt in cat_attr_count[cid_i].items() if cnt > 0}
        if not attr_counts:
            continue

        # Placeholder for ptype (217): pick matching *_type attribute in the same category
        ptype_ph_aid: int | None = None
        for cand_aid in TYPE_PLACEHOLDER_AIDS:
            if attr_counts.get(cand_aid, 0) > 0:
                if ptype_ph_aid is None or attr_counts[cand_aid] > attr_counts[ptype_ph_aid]:
                    ptype_ph_aid = cand_aid

        # Sort attributes in this category: existing position first, then by count desc
        def sort_key(aid: int) -> tuple[int, int, int, int]:
            pos = existing_pos.get((cid_i, aid))
            return (0 if pos is not None else 1, pos if pos is not None else 999999, -attr_counts[aid], aid)

        sorted_aids = sorted(attr_counts.keys(), key=sort_key)
        for pos_idx, aid in enumerate(sorted_aids, start=1):
            a_cnt = attr_counts[aid]
            pct = round(a_cnt / item_cnt * 100, 2) if item_cnt else 0.0
            a_type = type_by_aid[aid]
            tol = 1 if aid in TOLERATE_AIDS else 0
            allow_single = 1 if (aid_to_input.get(aid) in ("select", "boolean") or aid in (240, 253)) else 0
            if aid == 217 and ptype_ph_aid is not None:
                ph_id = ptype_ph_aid
                ph_name = aid_to_label[ptype_ph_aid]
            else:
                ph_id = None
                ph_name = None

            out_rows.append([
                cid_i,
                cname,
                item_cnt,
                aid,
                aid_to_label[aid],
                a_cnt,
                pct,
                a_type,
                pos_idx,
                tol,
                ph_id,
                ph_name,
                allow_single,
            ])

    wb_out = Workbook(write_only=True)
    ws1 = wb_out.create_sheet("attributes")
    hdr1 = [
        "Index", "CATEGORY ID", "CATEGORY", "ITEM COUNT", "ATTRIBUTE ID",
        "ATTRIBUTE NAME", "ATTRIBUTE ITEM COUNT", "ATTRIBUTE ITEM %",
        "TYPE", "POSITION", "TOLERATE", "PLACEHOLDER ID", "PLACEHOLDER", "ALLOW SINGLE",
    ]
    ws1.append(hdr1)
    for idx, row in enumerate(out_rows, start=1):
        ws1.append([idx] + row)

    ws2 = wb_out.create_sheet("Sheet2")
    hdr2 = hdr1[1:]
    ws2.append(hdr2)
    for row in out_rows:
        if row[7] == "specific":
            ws2.append(row)

    wb_out.save(CAT_XLSX)
    distinct_aids = {r[3] for r in out_rows}
    print(f"Saved {CAT_XLSX} with {len(out_rows)} rows in 'attributes' covering {len(distinct_aids)} distinct attributes across {len(cat_item_count)} categories.")


if __name__ == "__main__":
    main()
