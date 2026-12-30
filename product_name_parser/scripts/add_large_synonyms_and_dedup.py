"""Add synonyms for material_type, size, color, rug_size and filter out any AI-added synonym that matches an existing option of the same attribute."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from openpyxl import Workbook, load_workbook

from _paths import ATTR_OPTIONS_XLSX as XLSX_PATH

MATERIAL_SYN_MAP: dict[str, str] = {
    "Wood": "Timber, Wooden",
    "Glass": "Tempered Glass, Clear Glass",
    "Memory Foam": "Viscoelastic Foam, Gel Memory Foam",
    "Upholstered": "Fabric Upholstered, Padded",
    "Metal": "Metallic, Metal Frame",
    "Leather": "Real Leather, Top Grain Leather",
    "Fabric": "Cloth, Textile, Woven",
    "Faux Marble": "Simulated Marble, Cultured Marble, Marble Look",
    "Faux Leather": "PU Leather, Vegan Leather, Leatherette, Bonded Leather",
    "Solid Wood": "Hardwood, Real Wood",
    "Manufactured Wood": "Engineered Wood, MDF, Particle Board, Composite Wood",
    "Velvet": "Performance Velvet, Crushed Velvet",
    "Linen": "Linen Blend, Flax",
    "Chenille": "Soft Chenille",
    "Microfiber": "Microsuede, Faux Suede",
    "Microsuede": "Microfiber, Faux Suede",
    "Suede": "Faux Suede",
    "Wicker": "Rattan, Woven Wicker",
    "Rattan": "Wicker, Cane",
    "Stainless Steel": "Brushed Stainless",
    "Aluminum": "Aluminium, Cast Aluminum",
    "Aluminium": "Aluminum, Cast Aluminum",
    "Wrought Iron": "Cast Iron, Forged Iron",
    "Acrylic": "Lucite, Plexiglass",
    "Polyester": "Polyester Blend, Poly",
    "Cotton": "100% Cotton, Cotton Blend",
    "Wool": "100% Wool, Wool Blend",
    "Marble": "Natural Marble, Genuine Marble",
    "Granite": "Natural Granite",
    "Rubberwood": "Rubber Wood, Malaysian Oak, Hevea",
    "Acacia": "Acacia Wood, Solid Acacia",
    "Teak": "Teak Wood, Solid Teak",
    "Oak": "Oak Wood, White Oak, Red Oak",
    "Walnut": "Walnut Wood, American Walnut",
    "Pine": "Pine Wood, Solid Pine",
    "Mango": "Mango Wood, Solid Mango",
    "Resin": "Polyresin, Cast Resin",
    "Vinyl": "PVC",
    "Boucle": "Bouclé, Teddy Fabric",
    "Corduroy": "Ribbed Corduroy",
}


def gen_material_type(opt: str) -> str | None:
    if opt in MATERIAL_SYN_MAP:
        return MATERIAL_SYN_MAP[opt]
    syns: list[str] = []
    if "/" in opt:
        parts = [p.strip() for p in opt.split("/") if p.strip()]
        if len(parts) >= 2:
            syns.append(" and ".join(parts))
            syns.append(" & ".join(parts))
            syns.append(", ".join(parts))
    if "&" in opt:
        syns.append(opt.replace("&", "and"))
        syns.append(opt.replace("&", "/"))
    if "Faux " in opt:
        syns.append(opt.replace("Faux ", "Simulated "))
    if "Wood" in opt and "Wooden" not in opt:
        syns.append(opt.replace("Wood", "Wooden"))
    return ", ".join(syns) if syns else None


def gen_rug_size(opt: str) -> str | None:
    syns: list[str] = []
    # e.g. 8' x 10' or 1'8" x 2'6"
    m = re.match(r"^\s*(\d+)'\s*(?:(\d+)\")?\s*x\s*(\d+)'\s*(?:(\d+)\")?\s*$", opt, re.I)
    if m:
        f1, i1, f2, i2 = m.group(1), m.group(2), m.group(3), m.group(4)
        p1 = f"{f1}'{i1}\"" if i1 else f"{f1}'"
        p2 = f"{f2}'{i2}\"" if i2 else f"{f2}'"
        syns.append(f"{p1}x{p2}")
        if not i1 and not i2:
            syns.extend([f"{f1}x{f2}", f"{f1} x {f2}", f"{f1} ft x {f2} ft"])
        else:
            d1 = f"{f1}ft {i1}in" if i1 else f"{f1}ft"
            d2 = f"{f2}ft {i2}in" if i2 else f"{f2}ft"
            syns.append(f"{d1} x {d2}")
    elif "Round" in opt:
        syns.append(opt.replace("Round", "Circular"))
    elif "Runner" in opt:
        syns.append(opt.replace("Runner", "Hallway Runner"))
    return ", ".join(syns) if syns else None


def gen_size(opt: str) -> str | None:
    syns: list[str] = []
    # Pure inches like 10"
    m1 = re.match(r'^(\d+(?:\.\d+)?)"$', opt.strip())
    if m1:
        n = m1.group(1)
        syns.extend([f"{n} Inch", f"{n}-Inch", f"{n} in"])
    # W" x H"
    m2 = re.match(r'^(\d+(?:\.\d+)?)"\s*x\s*(\d+(?:\.\d+)?)"$', opt.strip(), re.I)
    if m2:
        a, b = m2.group(1), m2.group(2)
        syns.extend([f"{a}x{b}", f"{a} x {b}", f'{a}"x{b}"'])
    # Feet x Feet
    m3 = re.match(r"^(\d+)'\s*x\s*(\d+)'$", opt.strip(), re.I)
    if m3:
        a, b = m3.group(1), m3.group(2)
        syns.extend([f"{a}x{b}", f"{a} x {b}", f"{a} ft x {b} ft"])
    if not syns:
        low = opt.strip().lower()
        if low == "queen":
            syns.append("Queen Size")
        elif low == "king":
            syns.extend(["Eastern King", "Standard King", "King Size"])
        elif low in ("cal king", "california king"):
            syns.extend(["Cal King", "California King", "Western King"])
        elif low == "twin":
            syns.extend(["Twin Size", "Single"])
        elif low == "twin xl":
            syns.extend(["Twin Extra Long", "Twin Long"])
        elif low == "full":
            syns.extend(["Full Size", "Double"])
    return ", ".join(syns) if syns else None


def gen_color(opt: str) -> str | None:
    syns: list[str] = []
    if "Gray" in opt:
        syns.append(opt.replace("Gray", "Grey"))
    elif "Grey" in opt:
        syns.append(opt.replace("Grey", "Gray"))
    if "/" in opt:
        parts = [p.strip() for p in opt.split("/") if p.strip()]
        if len(parts) >= 2:
            syns.append(" and ".join(parts))
            syns.append(" & ".join(parts))
    if "&" in opt:
        syns.append(opt.replace("&", "and"))
        syns.append(opt.replace("&", "/"))
    if "W/" in opt or "w/" in opt:
        syns.append(re.sub(r"\bw/", "with", opt, flags=re.I))
    return ", ".join(syns) if syns else None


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

    stats = defaultdict(int)
    removed_conflicts = 0

    for r in all_rows:
        aid, code, label, opt = r[0], r[1], r[2], r[3]
        syn = r[4] if len(r) > 4 else None
        ai_flag = r[5] if len(r) > 5 and r[5] is not None else ""

        code_s = str(code) if code else ""
        opt_s = str(opt) if opt is not None else ""
        has_syn = syn is not None and str(syn).strip() != ""

        if ai_flag == "Yes" and has_syn:
            filtered = filter_synonyms(str(syn), opt_s, existing_opts_by_code[code_s])
            if filtered != str(syn):
                removed_conflicts += 1
            syn = filtered
            ai_flag = "Yes" if filtered else ""
        elif not has_syn and code_s in ("material_type", "rug_size", "size", "color"):
            if code_s == "material_type":
                cand = gen_material_type(opt_s)
            elif code_s == "rug_size":
                cand = gen_rug_size(opt_s)
            elif code_s == "size":
                cand = gen_size(opt_s)
            else:
                cand = gen_color(opt_s)
            if cand:
                filtered = filter_synonyms(cand, opt_s, existing_opts_by_code[code_s])
                if filtered:
                    syn = filtered
                    ai_flag = "Yes"
                    stats[code_s] += 1

        ws_out.append([aid, code, label, opt, syn, ai_flag])

    wb_out.save(XLSX_PATH)
    print(f"Saved {XLSX_PATH}")
    print(f"Removed/cleaned conflicting synonyms on {removed_conflicts} previously AI-added rows.")
    for k in ("material_type", "rug_size", "size", "color"):
        print(f"  Added AI synonyms for {k}: {stats[k]} rows")


if __name__ == "__main__":
    main()
