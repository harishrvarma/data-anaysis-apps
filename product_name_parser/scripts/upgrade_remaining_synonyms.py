"""Upgrade remaining options (excluding collection_type) with AI-suggested synonyms, ensuring zero option collisions."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from openpyxl import Workbook, load_workbook

from _paths import ATTR_OPTIONS_XLSX as XLSX_PATH

PTYPE_MAP: dict[str, str] = {
    "Bar Stool": "Barstool, Pub Stool, Bar Chair",
    "Counter Stool": "Counter Height Stool, Kitchen Stool",
    "Nightstand": "Night Stand, Bedside Table, Bedside Cabinet",
    "Dresser": "Chest of Drawers, Double Dresser, Drawer Dresser",
    "Chest": "Chest of Drawers, Tall Chest, Drawer Chest",
    "Loveseat": "Love Seat, 2-Seater Sofa, Two Seater",
    "TV Stand": "Media Console, Entertainment Center, TV Console, Media Stand",
    "Sectional": "Sectional Sofa, Corner Sofa, L-Shaped Sofa",
    "Sofa": "Couch, 3-Seater Sofa, Living Room Sofa",
    "Sleeper Sofa": "Sofa Bed, Pull-Out Sofa, Hide-a-Bed",
    "Dining Table": "Kitchen Table, Dining Room Table",
    "Coffee Table": "Cocktail Table, Center Table",
    "End Table": "Side Table, Accent Table, Lamp Table",
    "Console Table": "Sofa Table, Entryway Table, Hall Table",
    "Dining Chair": "Side Chair, Kitchen Chair",
    "Accent Chair": "Armchair, Lounge Chair, Living Room Chair",
    "Recliner": "Reclining Chair, Lounge Recliner",
    "Bookcase": "Bookshelf, Book Shelf, Display Shelf",
    "Desk": "Writing Desk, Computer Desk, Office Desk, Home Office Desk",
    "Office Chair": "Desk Chair, Task Chair, Swivel Chair",
    "Bed": "Bed Frame, Platform Bed, Panel Bed",
    "Bunk Bed": "Bunkbed, Double Decker Bed",
    "Daybed": "Day Bed, Trundle Bed",
    "Headboard": "Bed Headboard",
    "Mirror": "Wall Mirror, Vanity Mirror, Dresser Mirror",
    "Ottoman": "Footstool, Foot Rest, Pouf",
    "Bench": "Entryway Bench, Dining Bench, Bedroom Bench",
    "Sideboard": "Buffet, Credenza, Buffet Server",
    "Buffet": "Sideboard, Credenza, Server",
    "Credenza": "Sideboard, Buffet, Media Credenza",
    "China Cabinet": "Curio Cabinet, Hutch, Display Cabinet",
    "Bar Cart": "Serving Cart, Drinks Trolley",
    "Bedroom Set": "Bedroom Suite, Bedroom Group",
    "Dining Set": "Dining Room Set, Dinette Set",
    "Living Room Set": "Sofa Set, Living Room Suite",
    "Area Rug": "Floor Rug, Carpet",
    "Table Lamp": "Desk Lamp, Bedside Lamp",
    "Floor Lamp": "Standing Lamp, Pole Lamp",
    "Chandelier": "Hanging Light, Pendant Chandelier",
    "Pendant": "Pendant Light, Hanging Lamp",
    "Wall Art": "Canvas Art, Framed Art, Wall Decor",
    "Throw Pillow": "Accent Pillow, Cushion, Decorative Pillow",
    "Mattress": "Bed Mattress, Sleeping Mattress",
    "Box Spring": "Foundation, Mattress Foundation",
    "Vanity": "Makeup Vanity, Dressing Table",
    "Coat Rack": "Hall Tree, Coat Stand",
    "Shoe Cabinet": "Shoe Rack, Shoe Storage",
    "Wine Rack": "Wine Cabinet, Wine Storage",
}

EXTRA_EXACT: dict[tuple[str, str], str] = {
    ("style", "Architectural"): "Modern Architectural, Structural",
    ("style", "Geometric"): "Geo, Geometric Pattern",
    ("style", "Modern / Contemporary"): "Mod Contemporary, Modern-Contemporary",
    ("style", "Country / Farmhouse"): "Country Farmhouse, Country-Farmhouse",
    ("material_group", "Cork"): "Natural Cork",
    ("material_group", "Metal"): "Metallic",
    ("material_group", "Silicone"): "Silicone Rubber",
    ("material_group", "Silk"): "Pure Silk, Mulberry Silk",
    ("material_group", "Twill"): "Cotton Twill, Twill Weave",
    ("upholstery_material", "Nylon"): "Polyamide",
    ("upholstery_material", "Silk"): "Silk Blend, Mulberry Silk",
    ("upholstery_material", "Teak"): "Teak Wood",
    ("upholstery_material", "Twill"): "Twill Weave, Cotton Twill",
    ("upholstery_material", "Textured"): "Textured Fabric, Textured Weave",
    ("material_type", "Bi-cast Leather"): "Bicast Leather, Bonded Leather",
    ("material_type", "Bi-cast Vinyl"): "Bicast Vinyl",
    ("material_type", "Polypropylene"): "Olefin, PP",
    ("material_type", "Steel"): "Tubular Steel, Powder Coated Steel",
    ("material_type", "Microfiber"): "Microsuede, Micro-Fiber",
    ("material_type", "Engineered Wood"): "Manufactured Wood, MDF, Particle Board",
    ("material_type", "MDF"): "Medium Density Fiberboard, Engineered Wood",
    ("material_type", "Particle Board"): "Chipboard, Engineered Wood",
    ("material_type", "Cherry"): "Cherry Wood",
    ("material_type", "Birch"): "Birch Wood",
    ("material_type", "Mahogany"): "Mahogany Wood",
    ("material_type", "Maple"): "Maple Wood",
    ("material_type", "Ash"): "Ash Wood",
    ("material_type", "Elm"): "Elm Wood",
    ("material_type", "Hickory"): "Hickory Wood",
    ("material_type", "Iron"): "Wrought Iron, Cast Iron",
    ("material_type", "Brass"): "Brushed Brass, Antique Brass",
    ("material_type", "Chrome"): "Polished Chrome, Brushed Chrome",
    ("material_type", "Nickel"): "Brushed Nickel, Satin Nickel",
    ("material_type", "Bronze"): "Oil Rubbed Bronze, Antique Bronze",
    ("material_type", "Ceramic"): "Stoneware, Earthenware",
    ("material_type", "Porcelain"): "Fine China",
    ("material_type", "Foam"): "Polyurethane Foam, Cushion Foam",
}


def gen_ptype(opt: str) -> str | None:
    if opt in PTYPE_MAP:
        return PTYPE_MAP[opt]
    syns: list[str] = []
    if "/" in opt:
        parts = [p.strip() for p in opt.split("/") if p.strip()]
        if len(parts) >= 2:
            syns.append(" and ".join(parts))
            syns.append(" & ".join(parts))
    if "&" in opt:
        syns.append(opt.replace("&", "and"))
    if "-" in opt:
        syns.append(opt.replace("-", " "))
    if opt.endswith(" Set"):
        syns.append(opt[:-4] + " Group")
    elif opt.endswith(" Table"):
        syns.append(opt[:-6] + " Desk" if "Writing" in opt else opt)
    elif opt.endswith(" Chair"):
        syns.append(opt[:-6] + " Seat")
    elif opt.endswith(" Cabinet"):
        syns.append(opt[:-8] + " Cupboard")
    elif opt.endswith(" Stool"):
        syns.append(opt.replace(" Stool", "stool"))
    return ", ".join(syns) if syns else None


def gen_color_extra(opt: str) -> str | None:
    syns: list[str] = []
    if opt.startswith("Antique "):
        syns.append(opt.replace("Antique ", "Antiqued ", 1))
        syns.append(opt.replace("Antique ", "Vintage ", 1))
    elif opt.startswith("Distressed "):
        syns.append(opt.replace("Distressed ", "Weathered ", 1))
    elif opt.startswith("Brushed "):
        syns.append(opt.replace("Brushed ", "Satin ", 1))
    elif opt.startswith("Matte "):
        syns.append(opt.replace("Matte ", "Flat ", 1))
    elif opt.startswith("Dark "):
        syns.append(opt.replace("Dark ", "Deep ", 1))
    elif opt.startswith("Light "):
        syns.append(opt.replace("Light ", "Pale ", 1))
    elif opt.startswith("Off "):
        syns.append(opt.replace("Off ", "Off-", 1))
    elif "-" in opt:
        syns.append(opt.replace("-", " "))
    if "Espresso" in opt:
        syns.append(opt.replace("Espresso", "Dark Brown"))
    if "Ivory" in opt:
        syns.append(opt.replace("Ivory", "Cream"))
    if "Cream" in opt:
        syns.append(opt.replace("Cream", "Ivory"))
    if "Charcoal" in opt:
        syns.append(opt.replace("Charcoal", "Dark Gray"))
    return ", ".join(syns) if syns else None


def gen_material_extra(opt: str) -> str | None:
    syns: list[str] = []
    if "-" in opt:
        syns.append(opt.replace("-", " "))
    if "Blend" in opt:
        syns.append(opt.replace(" Blend", ""))
    if "Veneer" in opt:
        syns.append(opt.replace("Veneer", "Wood Veneer"))
    if "Steel" in opt and "Stainless" not in opt:
        syns.append(opt.replace("Steel", "Metal"))
    return ", ".join(syns) if syns else None


def gen_brand(opt: str) -> str | None:
    syns: list[str] = []
    if "&" in opt:
        syns.append(opt.replace("&", "and"))
    if " and " in opt.lower():
        syns.append(re.sub(r"\band\b", "&", opt, flags=re.I))
    if "-" in opt:
        syns.append(opt.replace("-", " "))
    return ", ".join(syns) if syns else None


def gen_rug_size_extra(opt: str) -> str | None:
    # e.g. 10' or 2'1"
    m = re.match(r"^(\d+)'(?:(\d+)\")?$", opt.strip())
    if m:
        f, i = m.group(1), m.group(2)
        if i:
            return f"{f}ft {i}in, {f}' {i}\""
        return f"{f} ft, {f} Foot"
    return None


def gen_size_extra(opt: str) -> str | None:
    m = re.match(r'^(\d+)"\s*x\s*(\d+)$', opt.strip(), re.I)
    if m:
        a, b = m.group(1), m.group(2)
        return f'{a}x{b}, {a} x {b}, {a}" x {b}"'
    return None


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

    added_by_code: dict[str, int] = defaultdict(int)
    for r in all_rows:
        aid, code, label, opt = r[0], r[1], r[2], r[3]
        syn = r[4] if len(r) > 4 else None
        ai_flag = r[5] if len(r) > 5 and r[5] is not None else ""

        code_s = str(code) if code else ""
        opt_s = str(opt) if opt is not None else ""
        has_syn = syn is not None and str(syn).strip() != ""

        if not has_syn and code_s != "collection_type":
            cand: str | None = EXTRA_EXACT.get((code_s, opt_s))
            if not cand:
                if code_s == "ptype":
                    cand = gen_ptype(opt_s)
                elif code_s == "color":
                    cand = gen_color_extra(opt_s)
                elif code_s == "material_type":
                    cand = gen_material_extra(opt_s)
                elif code_s == "brand":
                    cand = gen_brand(opt_s)
                elif code_s == "rug_size":
                    cand = gen_rug_size_extra(opt_s)
                elif code_s == "size":
                    cand = gen_size_extra(opt_s)
            if cand:
                filtered = filter_synonyms(cand, opt_s, existing_opts_by_code[code_s])
                if filtered:
                    syn = filtered
                    ai_flag = "Yes"
                    added_by_code[code_s] += 1

        ws_out.append([aid, code, label, opt, syn, ai_flag])

    wb_out.save(XLSX_PATH)
    print(f"Saved {XLSX_PATH}. Newly upgraded rows: {sum(added_by_code.values())}")
    for k, v in sorted(added_by_code.items(), key=lambda x: -x[1]):
        print(f"  {k}: +{v} rows")


if __name__ == "__main__":
    main()
