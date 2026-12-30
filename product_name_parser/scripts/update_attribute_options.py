"""Update attribute-option.xlsx with all 62 attributes and boolean label rules."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook

from _paths import ATTR_OPTIONS_XLSX as OUT_XLSX, LAYERED_TXT, get_steps_dir

EXTRA_CODES = ["brand", "color_gen", "material_group", "number_of_blades", "piece_set"]

EXTRA_ATTR_META = {
    "table_top_style": {"attribute_id": 215, "attribute_code": "table_top_style", "frontend_label": "Table Top Style"},
    "distress_finish": {"attribute_id": 239, "attribute_code": "distress_finish", "frontend_label": "Distress Finish"},
    "set_of": {"attribute_id": 415, "attribute_code": "set_of", "frontend_label": "Set Of"},
    "reclining": {"attribute_id": 444, "attribute_code": "reclining", "frontend_label": "Reclining"},
    "upholstery_color": {"attribute_id": 492, "attribute_code": "upholstery_color", "frontend_label": "Upholstery Color"},
    "leg_color": {"attribute_id": 493, "attribute_code": "leg_color", "frontend_label": "Leg Color"},
    "color_gen": {"attribute_id": 390, "attribute_code": "color_gen", "frontend_label": "Color"},
    "material_group": {"attribute_id": 441, "attribute_code": "material_group", "frontend_label": "Material Group"},
    "number_of_blades": {"attribute_id": 508, "attribute_code": "number_of_blades", "frontend_label": "Number Of Blades"},
}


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
    NEW_STEPS_DIR = get_steps_dir("PNP_NEW_STEPS_DIR")
    OUT_XLSX.parent.mkdir(parents=True, exist_ok=True)
    if LAYERED_TXT.exists():
        requested = [l.strip() for l in LAYERED_TXT.read_text(encoding="utf-8").splitlines() if l.strip()]
        for c in EXTRA_CODES:
            if c not in requested:
                requested.append(c)
    else:
        requested = list(ALL_CODES)

    # Preserve existing SYNONYMS keyed by (attribute_code, option_lower)
    existing_synonyms: dict[tuple[str, str], Any] = {}
    if OUT_XLSX.exists():
        wb_old = load_workbook(OUT_XLSX, read_only=True, data_only=True)
        ws_old = wb_old["in"]
        rows_old = ws_old.iter_rows(values_only=True)
        hdr = list(next(rows_old))
        c_idx = hdr.index("ATTRIBUTE_CODE")
        o_idx = hdr.index("OPTION")
        s_idx = hdr.index("SYNONYMS")
        for r in rows_old:
            code = r[c_idx] if c_idx < len(r) else None
            opt = r[o_idx] if o_idx < len(r) else None
            syn = r[s_idx] if s_idx < len(r) else None
            if code and opt and syn is not None and str(syn).strip() != "":
                existing_synonyms[(str(code).strip(), str(opt).strip().lower())] = syn
        wb_old.close()

    # Load attribute metadata
    meta_by_code = {
        r["attribute_code"]: r
        for r in load_step(OLD_STEPS_DIR, 224)
        if r["attribute_code"] in requested
    }
    for code, m in EXTRA_ATTR_META.items():
        if code in requested and code not in meta_by_code:
            meta_by_code[code] = m

    # Collect options per attribute_id
    opts_by_aid: dict[int, list[str]] = {}
    for o in load_step(OLD_STEPS_DIR, 229):
        aid = int(o["attribute_id"])
        val = o.get("value")
        if val is not None and str(val).strip() != "":
            opts_by_aid.setdefault(aid, []).append(str(val).strip())

    for o in load_step(NEW_STEPS_DIR, 80):
        aid = int(o["attribute_id"])
        val = o.get("option_value")
        if val is not None and str(val).strip() != "":
            opts_by_aid.setdefault(aid, []).append(str(val).strip())

    # set_of (415) distinct values from step 404 formatted as "Set of <n>"
    set_of_vals = sorted(
        {str(r["value"]).strip() for r in load_step(OLD_STEPS_DIR, 404) if r.get("value") is not None and str(r["value"]).strip() != ""},
        key=lambda x: (int(x) if x.isdigit() else 999999, x),
    )
    opts_by_aid[415] = [f"Set of {v}" if not v.lower().startswith("set of ") else v for v in set_of_vals]

    # Boolean / Yes-No custom rules
    opts_by_aid[239] = ["Distress Finish", "No"]  # distress_finish
    opts_by_aid[444] = ["Reclining", "No"]        # reclining

    # adjustable (504): Yes -> Adjustable, No -> No, rest as-is
    if 504 in opts_by_aid:
        adj_opts = []
        for v in opts_by_aid[504]:
            if v.lower() == "yes":
                adj_opts.append("Adjustable")
            elif v.lower() == "no":
                adj_opts.append("No")
            else:
                adj_opts.append(v)
        opts_by_aid[504] = adj_opts

    # Deduplicate preserving order
    for aid, vals in opts_by_aid.items():
        seen: set[str] = set()
        deduped: list[str] = []
        for v in vals:
            if v not in seen:
                seen.add(v)
                deduped.append(v)
        opts_by_aid[aid] = deduped

    wb = Workbook(write_only=True)
    ws = wb.create_sheet("in")
    headers = ["ATTRIBUTE_ID", "ATTRIBUTE_CODE", "FRONTEND_LABEL", "OPTION", "SYNONYMS"]
    ws.append(headers)

    total_rows = 0
    counts_by_code: dict[str, int] = {}
    for code in sorted(requested):
        m = meta_by_code[code]
        aid = int(m["attribute_id"])
        label = m["frontend_label"]
        vals = opts_by_aid.get(aid, [])
        counts_by_code[code] = len(vals)
        for v in vals:
            syn = existing_synonyms.get((code, v.lower()))
            if syn is None and code == "adjustable" and v == "Adjustable":
                syn = existing_synonyms.get((code, "yes"))
            ws.append([aid, code, label, v, syn])
            total_rows += 1

    wb.save(OUT_XLSX)
    print(f"Saved {OUT_XLSX} with {total_rows} option rows across {len(requested)} attributes.")
    zero_opts = [c for c, n in counts_by_code.items() if n == 0]
    print("Attributes with 0 options:", zero_opts)
    for c in ["adjustable", "distress_finish", "reclining", "set_of", "brand", "color_gen", "material_group", "number_of_blades", "piece_set"]:
        print(f"  {c}: {counts_by_code.get(c, 0)} options -> {opts_by_aid.get(int(meta_by_code[c]['attribute_id']), [])[:10]}")


if __name__ == "__main__":
    main()
