"""Replace risky generic single-word synonyms with title-safe compound/specific synonyms."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from openpyxl import Workbook, load_workbook

from _paths import ATTR_OPTIONS_XLSX as XLSX_PATH

CLEAN_MAP: dict[tuple[str, str], str] = {
    # back_style
    ("back_style", "Arrow Back"): "Arrow-Back, Arrowhead Back",
    ("back_style", "Biscuit Back"): "Biscuit-Back, Biscuit Tufted Back",
    ("back_style", "Camel Back"): "Camelback, Camel-Back",
    ("back_style", "Cross Back"): "Cross-Back, X-Back",
    ("back_style", "Cushion Back"): "Cushion-Back, Cushioned Back",
    ("back_style", "Ladder Back"): "Ladderback, Ladder-Back",
    ("back_style", "Loose Back"): "Loose-Back, Loose Cushion Back",
    ("back_style", "Open Back"): "Open-Back, Cutout Back",
    ("back_style", "Pillow Back"): "Pillow-Back, Pillowtop Back",
    ("back_style", "Queen Anne Back"): "Queen Anne Style Back",
    ("back_style", "Sewn Pillow Back"): "Sewn-Pillow Back, Attached Pillow Back",
    ("back_style", "Short Back"): "Short-Back, Low-Back",
    ("back_style", "Slat Back"): "Slat-Back, Slatted Back",
    ("back_style", "Solid Back"): "Solid-Back, Full Back",
    ("back_style", "Spindle Back"): "Spindleback, Spindle-Back",
    ("back_style", "Split Back"): "Split-Back",
    ("back_style", "Tight Back"): "Tight-Back, Fixed Back",
    ("back_style", "Tufted Back"): "Tufted-Back, Button Tufted Back",
    ("back_style", "Upholstered Back"): "Upholstered-Back, Fabric Back",
    ("back_style", "Wing Back"): "Wingback, Wing-Back",
    ("back_style", "Wood Back"): "Wood-Back, Wooden Back",
    ("back_style", "Channel Back"): "Channel-Back, Channel Tufted Back",
    ("back_style", "Low back"): "Low-Back, Low Profile Back",
    ("back_style", "Barrel Back"): "Barrel-Back, Curved Barrel Back",
    ("back_style", "Curved Back"): "Curved-Back, Rounded Back",
    ("back_style", "Square Back"): "Square-Back",

    # chair_design (same back-style options)
    ("chair_design", "Solid Back"): "Solid-Back, Full Back",
    ("chair_design", "Upholstered Back"): "Upholstered-Back, Fabric Back",
    ("chair_design", "Wood Back"): "Wood-Back, Wooden Back",
    ("chair_design", "Slat Back"): "Slat-Back, Slatted Back",
    ("chair_design", "Wing Back"): "Wingback, Wing-Back",
    ("chair_design", "Short Back"): "Short-Back, Low-Back",

    # chair_type
    ("chair_type", "Arm Chair"): "Armchair, Arm-Chair",
    ("chair_type", "Side Chair"): "Side-Chair, Dining Side Chair",

    # bed_type
    ("bed_type", "Panel Bed"): "Panel Bed Frame",
    ("bed_type", "Storage Bed"): "Bed with Storage, Captain Bed",
    ("bed_type", "Sleigh Bed"): "Sleigh-Bed, Sleigh Bed Frame",
    ("bed_type", "Platform Bed"): "Platform-Bed, Low Profile Bed",
    ("bed_type", "Poster Bed"): "4-Poster Bed, Four Poster Bed",
    ("bed_type", "Loft Bed"): "Loft-Bed, Elevated Bed",
    ("bed_type", "Bookcase Bed"): "Bookcase Headboard Bed",
    ("bed_type", "Bunk Bed"): "Bunkbed, Bunk-Bed",
    ("bed_type", "Canopy Bed"): "Canopy-Bed, Four Poster Canopy Bed",
    ("bed_type", "Futon Bed"): "Futon Sofa Bed, Convertible Futon",
    ("bed_type", "Murphy Bed"): "Wall Bed, Fold-Down Bed",
    ("bed_type", "Novelty Bed"): "Themed Bed, Kids Novelty Bed",
    ("bed_type", "Slat / Spindle Bed"): "Slat Bed, Spindle Bed",
    ("bed_type", "Trundle Bed"): "Bed with Trundle, Trundle",
    ("bed_type", "Metal Bed"): "Metal Bed Frame, Iron Bed",
    ("bed_type", "Upholstered Bed"): "Upholstered Bed Frame, Fabric Bed",
    ("bed_type", "Arch Bed"): "Arched Bed, Arched Headboard Bed",
    ("bed_type", "Shelter Bed"): "Shelter-Bed, Wingback Bed",
    ("bed_type", "Plank Bed"): "Plank-Bed, Wood Plank Bed",
    ("bed_type", "Wall Bed"): "Murphy Bed, Fold-Down Bed",

    # leg_style
    ("leg_style", "Block/Square Legs"): "Block Legs, Square Legs",
    ("leg_style", "Cabriole Legs"): "Cabriole, Queen Anne Legs",
    ("leg_style", "Flared/Angled Legs"): "Flared Legs, Angled Legs, Splayed Legs",
    ("leg_style", "No Visible Legs"): "Hidden Legs, Recessed Legs, Skirted Base",
    ("leg_style", "Straight Legs"): "Straight Leg",
    ("leg_style", "Tapered Legs"): "Tapered Leg",
    ("leg_style", "Turned/Decorative Legs"): "Turned Legs, Decorative Legs",
    ("leg_style", "Fluted Leg"): "Fluted Legs",
    ("leg_style", "Saber Leg"): "Saber Legs",

    # living_room_chair_type
    ("living_room_chair_type", "Accent Chairs"): "Accent Chair",
    ("living_room_chair_type", "Bean Bag Chairs"): "Bean Bag, Beanbag Chair",
    ("living_room_chair_type", "Rocking Chairs"): "Rocking Chair, Rocker",
    ("living_room_chair_type", "Massage Chairs"): "Massage Chair",
    ("living_room_chair_type", "Lift Chairs"): "Lift Chair, Power Lift Chair",
    ("living_room_chair_type", "Club Chair"): "Club Armchair",
    ("living_room_chair_type", "Lounge Chair"): "Lounger, Lounge Armchair",
    ("living_room_chair_type", "Barrel Chair"): "Barrel Back Chair",
    ("living_room_chair_type", "Wingback Chair"): "Wingback, Wing Chair",
    ("living_room_chair_type", "Egg Chair"): "Egg-Shaped Chair",
    ("living_room_chair_type", "Arm Chair"): "Armchair",
    ("living_room_chair_type", "Side Chair"): "Side-Chair",

    # number_of_drawers
    ("number_of_drawers", "No Drawers"): "No-Drawer, 0 Drawer, Without Drawers",
    ("number_of_drawers", "One Drawer"): "1-Drawer, 1 Drawer",
    ("number_of_drawers", "Two Drawers"): "2-Drawer, 2 Drawer, 2 Drawers",
    ("number_of_drawers", "Three Drawers"): "3-Drawer, 3 Drawer, 3 Drawers",
    ("number_of_drawers", "Four Drawers"): "4-Drawer, 4 Drawer, 4 Drawers",
    ("number_of_drawers", "Five Drawers"): "5-Drawer, 5 Drawer, 5 Drawers",
    ("number_of_drawers", "Six Drawers"): "6-Drawer, 6 Drawer, 6 Drawers",
    ("number_of_drawers", "Seven Drawers"): "7-Drawer, 7 Drawer, 7 Drawers",
    ("number_of_drawers", "Eight Drawers"): "8-Drawer, 8 Drawer, 8 Drawers",
    ("number_of_drawers", "Nine Drawers"): "9-Drawer, 9 Drawer, 9 Drawers",
    ("number_of_drawers", "Ten Drawers"): "10-Drawer, 10 Drawer, 10 Drawers",
    ("number_of_drawers", "Eleven Drawers"): "11-Drawer, 11 Drawer, 11 Drawers",
    ("number_of_drawers", "Twelve Drawers"): "12-Drawer, 12 Drawer, 12 Drawers",
    ("number_of_drawers", "Thirteen Drawers"): "13-Drawer, 13 Drawer, 13 Drawers",

    # product_design
    ("product_design", "Sleeper Sectionals"): "Sleeper Sectional, Sofa Bed Sectional",
    ("product_design", "Modular Sectionals"): "Modular Sectional",
    ("product_design", "Stationary Sectionals"): "Stationary Sectional",
    ("product_design", "Reclining Sectionals"): "Reclining Sectional, Recliner Sectional",

    # storage_options
    ("storage_options", "One Storage"): "1-Storage, Single Storage",
    ("storage_options", "Two Storage"): "2-Storage, Dual Storage",
    ("storage_options", "Three Storage"): "3-Storage",
    ("storage_options", "Four Storage"): "4-Storage",
    ("storage_options", "Six Storage"): "6-Storage",

    # table_top_shape
    ("table_top_shape", "D Shape"): "D-Shaped, D Shaped",
    ("table_top_shape", "Boat Shape"): "Boat-Shaped, Boat Shaped",
    ("table_top_shape", "L Shape"): "L-Shaped, L Shaped",
    ("table_top_shape", "U Shape"): "U-Shaped, U Shaped",

    # wood_tone
    ("wood_tone", "White Wood"): "Whitewashed Wood, White Wood Finish",
    ("wood_tone", "Espresso Wood"): "Dark Brown Wood, Espresso Finish",
    ("wood_tone", "Gray Wood"): "Grey Wood, Gray Wood Finish",
    ("wood_tone", "Light Wood"): "Light Wood Finish, Blonde Wood, Natural Wood",
    ("wood_tone", "Medium Wood"): "Medium Wood Finish, Warm Wood",
    ("wood_tone", "Red Wood"): "Reddish Wood, Cherry Wood Finish, Mahogany Finish",
}


def filter_synonyms(raw_syn: str, opt: str, existing_opts: set[str]) -> str | None:
    opt_low = opt.strip().lower()
    seen: set[str] = set()
    kept: list[str] = []
    for tok in raw_syn.split(","):
        t = tok.strip()
        if not t:
            continue
        tl = t.lower()
        if tl == opt_low or tl in existing_opts or tl in seen:
            continue
        seen.add(tl)
        kept.append(t)
    return ", ".join(kept) if kept else None


def main() -> None:
    wb_in = load_workbook(XLSX_PATH, read_only=True, data_only=True)
    ws_in = wb_in["in"]
    rows_in = ws_in.iter_rows(values_only=True)
    next(rows_in)
    all_rows = list(rows_in)
    wb_in.close()

    existing_opts_by_code: dict[str, set[str]] = defaultdict(set)
    for r in all_rows:
        if r[1] and r[3] is not None:
            existing_opts_by_code[str(r[1])].add(str(r[3]).strip().lower())

    wb_out = Workbook(write_only=True)
    ws_out = wb_out.create_sheet("in")
    ws_out.append(["ATTRIBUTE_ID", "ATTRIBUTE_CODE", "FRONTEND_LABEL", "OPTION", "SYNONYMS", "AI_ADDED_SYNONYMS"])

    updated_by_code: dict[str, int] = defaultdict(int)
    for r in all_rows:
        aid, code, label, opt = r[0], r[1], r[2], r[3]
        syn = r[4] if len(r) > 4 else None
        ai_flag = r[5] if len(r) > 5 and r[5] is not None else ""

        code_s = str(code) if code else ""
        opt_s = str(opt) if opt is not None else ""

        if (code_s, opt_s) in CLEAN_MAP:
            filtered = filter_synonyms(CLEAN_MAP[(code_s, opt_s)], opt_s, existing_opts_by_code[code_s])
            if filtered:
                syn = filtered
                ai_flag = "Yes"
                updated_by_code[code_s] += 1

        ws_out.append([aid, code, label, opt, syn, ai_flag])

    wb_out.save(XLSX_PATH)
    print(f"Saved {XLSX_PATH}. Cleaned {sum(updated_by_code.values())} rows across {len(updated_by_code)} attributes:")
    for k, v in sorted(updated_by_code.items()):
        print(f"  {k}: {v} rows")


if __name__ == "__main__":
    main()
