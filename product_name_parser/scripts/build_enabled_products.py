"""Assemble enabled_products_with_attributes.xlsx from extracted Magento MCP step outputs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from _paths import ENABLED_PRODUCTS_XLSX as OUT_XLSX, get_steps_dir

STEP_ATTR_META = 224
STEP_OPTIONS = 229
STEP_NEW_OPTIONS = 80
STEP_CATEGORIES = 271
BASE_STEPS = [277, 288, 289, 290, 291, 292, 293]
INT_STEPS = [328, 329, 330, 331, 332, 333, 334]
TEXT_STEPS = [337, 338, 339, 340, 341, 342, 343]
STEP_EXTRA_INT = 403  # distress_finish (239), reclining (444)
STEP_EXTRA_SET_OF = 404  # set_of (415)
STEP_BLADES_INT = 85  # number_of_blades (508)
NEW_TEXT_STEPS = [88, 89, 90, 91]  # color_gen (390), material_group (441)

EXTRA_ATTR_META = {
    "table_top_style": {"attribute_id": 215, "backend_type": "int", "source_model": "eav/entity_attribute_source_table"},
    "distress_finish": {"attribute_id": 239, "backend_type": "int", "source_model": "eav/entity_attribute_source_boolean"},
    "color_gen": {"attribute_id": 390, "backend_type": "text", "source_model": None},
    "set_of": {"attribute_id": 415, "backend_type": "varchar", "source_model": "attributes/product_attribute_source_set"},
    "material_group": {"attribute_id": 441, "backend_type": "text", "source_model": None},
    "reclining": {"attribute_id": 444, "backend_type": "int", "source_model": "eav/entity_attribute_source_boolean"},
    "upholstery_color": {"attribute_id": 492, "backend_type": "text", "source_model": None},
    "leg_color": {"attribute_id": 493, "backend_type": "text", "source_model": None},
    "number_of_blades": {"attribute_id": 508, "backend_type": "int", "source_model": "eav/entity_attribute_source_table"},
}

REQUESTED_CODES = [
    "adjustable",
    "arm_style",
    "back_style",
    "bed_size",
    "bed_size_measure",
    "bed_type",
    "chair_design",
    "chair_type",
    "clock_type",
    "collection_type",
    "color",
    "color_gen",
    "comfort_level",
    "corner_type",
    "desk_type",
    "distress_finish",
    "fill_material",
    "fireplace_option",
    "frame_material",
    "key_features",
    "leg_color",
    "leg_style",
    "living_room_chair_type",
    "material_group",
    "material_type",
    "mattress_comfort",
    "mattress_height",
    "mattress_position",
    "mattress_size",
    "mattress_thickness",
    "mattress_top",
    "mattress_type",
    "number_of_blades",
    "number_of_drawers",
    "orientation",
    "piece_set",
    "pillow_fill",
    "pillow_size",
    "power_option",
    "product_design",
    "ptype",
    "reclining",
    "reclining_mechanism",
    "rug_size",
    "seat_height",
    "seat_material",
    "seat_plushness",
    "seating_capacity",
    "set_of",
    "size",
    "storage_options",
    "style",
    "table_base_style",
    "table_height",
    "table_top_shape",
    "table_top_style",
    "television_fit_size",
    "upholstery_color",
    "upholstery_material",
    "virtual_style",
    "wood_tone",
]

BASE_HEADERS = [
    "PRODUCT ID",
    "PRODUCT NAME",
    "CATEGORY ID",
    "PRODUCT CATEGORY",
    "PRODUCT CATEGORY PATH",
    "BRAND",
    "WEB ID",
    "PRODUCT URL",
]


def load_step(step_num: int, steps_dir: Path) -> list[dict[str, Any]]:
    text = (steps_dir / str(step_num) / "output.txt").read_text(encoding="utf-8")
    marker = "\nQuery execution time:"
    if marker in text:
        text = text[: text.rfind(marker)]
    return json.loads(text.strip())


def parse_kv(kv_str: str | None) -> dict[int, str]:
    out: dict[int, str] = {}
    if not kv_str:
        return out
    for part in kv_str.split("|"):
        if "=" in part:
            aid_s, val = part.split("=", 1)
            out[int(aid_s)] = val
    return out


def main() -> None:
    STEPS_DIR = get_steps_dir("PNP_OLD_STEPS_DIR")
    NEW_STEPS_DIR = get_steps_dir("PNP_NEW_STEPS_DIR")
    OUT_XLSX.parent.mkdir(parents=True, exist_ok=True)
    print("Loading metadata, options, and categories...")
    all_meta_rows = load_step(STEP_ATTR_META, STEPS_DIR)
    attr_meta = {
        r["attribute_code"]: r
        for r in all_meta_rows
        if r["attribute_code"] in REQUESTED_CODES or r["attribute_code"] == "brand"
    }
    for code, meta in EXTRA_ATTR_META.items():
        if code in REQUESTED_CODES and code not in attr_meta:
            attr_meta[code] = meta
    code_to_aid = {c: int(attr_meta[c]["attribute_id"]) for c in REQUESTED_CODES}
    aid_to_meta = {int(v["attribute_id"]): v for v in attr_meta.values()}

    opt_map: dict[str, str] = {
        str(r["option_id"]): str(r["value"]) for r in load_step(STEP_OPTIONS, STEPS_DIR) if r["value"] is not None
    }
    for r in load_step(STEP_NEW_OPTIONS, NEW_STEPS_DIR):
        if r.get("option_value") is not None:
            opt_map[str(r["option_id"])] = str(r["option_value"])

    cat_names: dict[str, str] = {}
    cat_paths: dict[str, str] = {}
    for c in load_step(STEP_CATEGORIES, STEPS_DIR):
        cid_s = str(c["entity_id"])
        cat_names[cid_s] = (c.get("name") or "").strip()
        cat_paths[cid_s] = c.get("path") or ""

    def resolve_cat(cid: int | None) -> tuple[str, str]:
        if cid is None:
            return ("", "")
        cid_s = str(cid)
        cname = cat_names.get(cid_s, "")
        raw_path = cat_paths.get(cid_s, "")
        parts = [cat_names.get(p, p) for p in raw_path.split("/") if p and p not in ("1", "2")]
        return (cname, "/".join(parts))

    def resolve_val(aid: int, raw: Any) -> str:
        if raw is None:
            return ""
        s = str(raw).strip()
        if not s:
            return ""
        meta = aid_to_meta[aid]
        btype = meta["backend_type"]
        smodel = meta.get("source_model")

        if btype == "int":
            if smodel == "eav/entity_attribute_source_boolean":
                if aid == 239:  # distress_finish
                    return "Distress Finish" if s == "1" else ("No" if s == "0" else "")
                if aid == 444:  # reclining
                    return "Reclining" if s == "1" else ("No" if s == "0" else "")
                if s == "1":
                    return "Yes"
                if s == "0":
                    return "No"
                return ""
            if s == "0":
                return ""
            return opt_map.get(s, s)

        if btype == "text":
            labels = []
            for tok in s.split(","):
                tok = tok.strip()
                if not tok or tok == "0":
                    continue
                if tok in opt_map:
                    lbl = opt_map[tok]
                    if aid == 504:  # adjustable
                        if lbl.lower() == "yes":
                            lbl = "Adjustable"
                        elif lbl.lower() == "no":
                            lbl = "No"
                    labels.append(lbl)
            return ", ".join(labels)

        # varchar
        if aid == 387:  # shipping_method stores raw code like 'ups_fedex', 'free_in_home'
            return s
        if aid == 415:  # set_of: format numeric value as "Set of <n>"
            return f"Set of {s}" if not s.lower().startswith("set of ") else s
        return opt_map.get(s, s)

    print("Loading int and text chunks...")
    int_by_pid: dict[int, dict[int, str]] = {}
    for step in INT_STEPS:
        for r in load_step(step, STEPS_DIR):
            int_by_pid[int(r["entity_id"])] = parse_kv(r["kv"])
    for r in load_step(STEP_EXTRA_INT, STEPS_DIR):
        int_by_pid.setdefault(int(r["entity_id"]), {})[int(r["attribute_id"])] = str(r["value"])
    for r in load_step(STEP_BLADES_INT, NEW_STEPS_DIR):
        int_by_pid.setdefault(int(r["entity_id"]), {})[508] = str(r["value"])

    set_of_by_pid: dict[int, str] = {
        int(r["entity_id"]): str(r["value"]) for r in load_step(STEP_EXTRA_SET_OF, STEPS_DIR)
    }

    text_by_pid: dict[int, dict[int, str]] = {}
    for step in TEXT_STEPS:
        for r in load_step(step, STEPS_DIR):
            text_by_pid[int(r["entity_id"])] = parse_kv(r["kv"])
    for step in NEW_TEXT_STEPS:
        for r in load_step(step, NEW_STEPS_DIR):
            text_by_pid.setdefault(int(r["entity_id"]), {}).update(parse_kv(r["kv"]))

    print("Streaming rows to Excel (write_only=True)...")
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("Enabled Products")
    ws.freeze_panes = "C2"

    all_headers = BASE_HEADERS + REQUESTED_CODES
    hdr_fill = PatternFill("solid", fgColor="1B365D")
    hdr_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    thin = Side(border_style="thin", color="CBD5E0")
    hdr_border = Border(left=thin, right=thin, top=thin, bottom=thin)
    hdr_align = Alignment(horizontal="center", vertical="center")

    header_cells = []
    for h in all_headers:
        c = WriteOnlyCell(ws, value=h)
        c.fill = hdr_fill
        c.font = hdr_font
        c.border = hdr_border
        c.alignment = hdr_align
        header_cells.append(c)
    ws.append(header_cells)

    # Set clean column widths
    for idx, h in enumerate(all_headers, start=1):
        w = 14 if idx == 1 else (42 if idx in (2, 8) else (28 if idx in (4, 5) else max(18, len(h) + 3)))
        ws.column_dimensions[get_column_letter(idx)].width = min(w, 48)

    total_written = 0
    for step in BASE_STEPS:
        for r in load_step(step, STEPS_DIR):
            pid = int(r["entity_id"])
            cid = r.get("category_id")
            cname, cpath = resolve_cat(cid)
            p_ints = int_by_pid.get(pid, {})
            p_texts = text_by_pid.get(pid, {})
            p_varchars = {
                209: r.get("a209"),
                228: r.get("a228"),
                376: r.get("a376"),
                387: r.get("a387"),
                415: set_of_by_pid.get(pid),
            }

            brand_label = resolve_val(133, p_ints.get(133))
            slug = (r.get("url_path") or r.get("url_key") or "").strip("/")
            prod_url = f"https://www.1stopbedrooms.com/{slug}" if slug else ""

            row_out: list[Any] = [
                pid,
                r.get("product_name") or "",
                cid if cid is not None else "",
                cname,
                cpath,
                brand_label,
                r.get("web_id") or "",
                prod_url,
            ]

            for code in REQUESTED_CODES:
                aid = code_to_aid[code]
                btype = aid_to_meta[aid]["backend_type"]
                if btype == "int":
                    raw_val = p_ints.get(aid)
                elif btype == "text":
                    raw_val = p_texts.get(aid)
                else:
                    raw_val = p_varchars.get(aid)
                row_out.append(resolve_val(aid, raw_val))

            ws.append(row_out)
            total_written += 1

    wb.save(OUT_XLSX)
    print(f"Done! Saved {OUT_XLSX} with {total_written} product rows and {len(all_headers)} columns.")


if __name__ == "__main__":
    main()
