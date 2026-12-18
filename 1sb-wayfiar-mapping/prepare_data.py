"""Prepare and synchronize ID-keyed structured JSON datasets from raw CSV/Excel inputs.

Reads from var/input/:
  - 1sb-category_attributes.xlsx
  - 1sb-wayfair-category-mapping.xlsx
  - wayfair_category_attributes.xlsx

ID Rules:
  - 1SB Category: str(CATEGORY ID) / str(1SB CATEGORY ID), fallback hash sb_cat_<sha256[:12]>
  - 1SB Attribute: str(ATTRIBUTE ID), fallback hash sb_attr_<sha256[:12]>
  - Wayfair Category: -c<ID>.html from URL, fallback hash wf_cat_<sha256[:12]>
  - Wayfair Attribute: deterministic hash wf_<sha256[:12]> (since FILTER ID is non-unique)
  - Wayfair Option: str(ATTRIBUTE ID), fallback hash opt_<sha256[:12]>

Writes structured JSON files to DATA_DIR (default var/data/):
  - 1sb_category_attributes.json (keyed by 1sb_category_id)
  - wayfair_category_attributes.json (keyed by wf_category_id)
  - 1sb_wayfair_category_mapping.json (keyed by 1sb_category_id)
  - attribute_mappings.json (keyed by "<1sb_category_id>::<wf_category_id>")
  - sync_manifest.json
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

raw_data_dir = (os.getenv("DATA_DIR") or "var/data").strip()
DATA_DIR = (BASE_DIR / raw_data_dir).resolve()
if DATA_DIR != BASE_DIR and not DATA_DIR.is_relative_to(BASE_DIR):
    raise ValueError("DATA_DIR must stay within the application directory.")

INPUT_DIR = BASE_DIR / "var" / "input"

CATALOG_ATTRS_XLSX_PATH = INPUT_DIR / "catalog_attributes-layer-navigation.xlsx"
SB_OPTIONS_XLSX_PATH = INPUT_DIR / "attribute-option.xlsx"
SB_XLSX_PATH = INPUT_DIR / "1sb-category_attributes.xlsx"
SB_CSV_PATH = INPUT_DIR / "1sb-category_attributes.csv"
MAPPING_XLSX_PATH = INPUT_DIR / "1sb-wayfair-category-mapping.xlsx"
WF_XLSX_PATH = INPUT_DIR / "wayfair_category_attributes.xlsx"

SB_JSON_PATH = DATA_DIR / "1sb_category_attributes.json"
SB_OPTIONS_JSON_PATH = DATA_DIR / "1sb_attribute_options.json"
WF_JSON_PATH = DATA_DIR / "wayfair_category_attributes.json"
MAPPING_JSON_PATH = DATA_DIR / "1sb_wayfair_category_mapping.json"
DECISIONS_JSON_PATH = DATA_DIR / "attribute_mappings.json"
MANIFEST_JSON_PATH = DATA_DIR / "sync_manifest.json"
UI_SETTINGS_JSON_PATH = DATA_DIR / "ui_settings.json"

ALLOWED_STATUSES = frozenset({"normal", "mapped", "rejected"})
_SYNC_LOCK = threading.Lock()
_WF_URL_ID_RE = re.compile(r"-c(\d+)\.html", re.IGNORECASE)


def make_hash_id(prefix: str, value: str) -> str:
    """Generate a deterministic 12-char SHA-256 hash ID for a normalized string."""
    norm = value.strip().lower().encode("utf-8")
    return f"{prefix}_{hashlib.sha256(norm).hexdigest()[:12]}"


def make_1sb_category_id(raw_id: Any, cat_path: str) -> str:
    """Return 1SB Category ID as string, or deterministic hash fallback."""
    val = _safe_int(raw_id)
    if val is not None:
        return str(val)
    return make_hash_id("sb_cat", cat_path)


def make_1sb_attr_id(raw_id: Any, attr_name: str) -> str:
    """Return 1SB Attribute ID as string, or deterministic hash fallback."""
    val = _safe_int(raw_id)
    if val is not None:
        return str(val)
    return make_hash_id("sb_attr", attr_name)


def extract_wf_category_id(url: str, cat_name: str) -> str:
    """Extract Wayfair category numeric ID from '-c<id>.html' URL, or hash fallback."""
    if url:
        m = _WF_URL_ID_RE.search(url)
        if m:
            return m.group(1)
    return make_hash_id("wf_cat", url or cat_name)


def make_wf_attr_id(display_name: str) -> str:
    """Return deterministic hash ID for a Wayfair attribute display name."""
    return make_hash_id("wf", display_name)


def make_wf_option_id(raw_attr_id: Any, option_value: str) -> str:
    """Return Wayfair Option ID from ATTRIBUTE ID when available, else hash fallback."""
    val = _safe_int(raw_attr_id)
    if val is not None:
        return str(val)
    return make_hash_id("opt", option_value)


def atomic_write_json(path: Path, payload: Any) -> None:
    """Write JSON atomically using a temporary file in the target directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp_path, path)
    except Exception:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def load_json(path: Path, default: Any = None) -> Any:
    """Load JSON safely from disk."""
    if not path.exists():
        return {} if default is None else default
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def _clean_str(val: Any) -> str:
    """Convert cell value to trimmed string, treating NaN/None as empty."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    text = str(val).strip()
    return "" if text.lower() == "nan" else text


def _safe_int(val: Any) -> int | None:
    """Convert numeric cell value to int when present."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    return int(round(float(val)))


def _file_stat_meta(path: Path) -> dict[str, Any]:
    """Return quick stat metadata for an input file."""
    if not path.exists():
        return {"exists": False, "size": 0, "mtime_ns": 0}
    st = path.stat()
    return {"exists": True, "size": st.st_size, "mtime_ns": st.st_mtime_ns}


def _file_sha256(path: Path) -> str:
    """Compute SHA-256 hex digest of an input file."""
    if not path.exists():
        return ""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _input_files() -> dict[str, Path]:
    files = {
        "catalog_attrs_xlsx": CATALOG_ATTRS_XLSX_PATH,
        "1sb_xlsx": SB_XLSX_PATH if SB_XLSX_PATH.exists() else SB_CSV_PATH,
        "mapping_xlsx": MAPPING_XLSX_PATH,
        "wayfair_xlsx": WF_XLSX_PATH,
    }
    if SB_OPTIONS_XLSX_PATH.exists():
        files["sb_options_xlsx"] = SB_OPTIONS_XLSX_PATH
    return files


def _row_get(row: Any, *keys: str) -> Any:
    """Return first matching column value from row."""
    for k in keys:
        if k in row:
            return row.get(k)
    return None


def _normalize_yes_no(val: Any, default: str = "") -> str:
    """Normalize Yes/No string values."""
    text = _clean_str(val)
    if text.lower() == "yes":
        return "Yes"
    if text.lower() == "no":
        return "No"
    return text or default


def build_catalog_1sb_attributes() -> list[dict[str, Any]]:
    """Load master 1SB attributes from catalog_attributes-layer-navigation.xlsx."""
    df = pd.read_excel(CATALOG_ATTRS_XLSX_PATH)
    attrs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for _, row in df.iterrows():
        attr_name = _clean_str(_row_get(row, "attribute_name", "ATTRIBUTE NAME", "Attribute", "ATTRIBUTE"))
        if not attr_name:
            continue
        attr_id = make_1sb_attr_id(_row_get(row, "attribute_id", "ATTRIBUTE ID"), attr_name)
        if attr_id in seen_ids:
            continue
        seen_ids.add(attr_id)

        attr_code = _clean_str(_row_get(row, "attribute_code", "ATTRIBUTE CODE"))
        pattern_type = _clean_str(_row_get(row, "pattern_type", "PATTERN TYPE", "Pattern Type")) or "Unknown"
        input_type = _clean_str(_row_get(row, "input_type", "INPUT TYPE"))
        layer_nav = _normalize_yes_no(_row_get(row, "layer_navigation", "LAYER NAVIGATION"), default="No")

        attrs.append(
            {
                "id": attr_id,
                "attribute_id": attr_id,
                "name": attr_name,
                "attribute_code": attr_code,
                "pattern_type": pattern_type,
                "input_type": input_type,
                "layer_navigation": layer_nav,
            }
        )

    return attrs


def build_1sb_attribute_options() -> dict[str, list[str]]:
    """Load deduplicated 1SB attribute options from attribute-option.xlsx keyed by attribute_id."""
    if not SB_OPTIONS_XLSX_PATH.exists():
        return {}
    df = pd.read_excel(SB_OPTIONS_XLSX_PATH, dtype=str)
    id_col = next((c for c in ("ATTRIBUTE_ID", "attribute_id", "ATTRIBUTE ID") if c in df.columns), None)
    opt_col = next((c for c in ("OPTION", "option", "Option") if c in df.columns), None)
    if not id_col or not opt_col:
        return {}

    options_by_id: dict[str, list[str]] = {}
    seen_by_id: dict[str, set[str]] = {}
    for raw_id, raw_opt in zip(df[id_col].tolist(), df[opt_col].tolist()):
        attr_id = _clean_str(raw_id)
        opt_val = _clean_str(raw_opt)
        if not attr_id or not opt_val:
            continue
        attr_id = make_1sb_attr_id(attr_id, "")
        seen = seen_by_id.setdefault(attr_id, set())
        if opt_val in seen:
            continue
        seen.add(opt_val)
        options_by_id.setdefault(attr_id, []).append(opt_val)

    return options_by_id


def build_1sb_attributes(sb_options_map: dict[str, list[str]] | None = None) -> dict[str, Any]:
    """Load master 1SB attributes for every category, enriched with category-level stats from 1sb-category_attributes.xlsx."""
    if sb_options_map is None:
        sb_options_map = build_1sb_attribute_options()
    catalog_attrs = build_catalog_1sb_attributes()
    if SB_XLSX_PATH.exists():
        df = pd.read_excel(SB_XLSX_PATH)
    else:
        df = pd.read_csv(SB_CSV_PATH)

    category_meta: dict[str, dict[str, Any]] = {}
    cat_attr_stats: dict[tuple[str, str], dict[str, Any]] = {}

    for _, row in df.iterrows():
        cat = _clean_str(_row_get(row, "CATEGORY", "Category"))
        if not cat:
            continue

        cat_id = make_1sb_category_id(_row_get(row, "CATEGORY ID"), cat)
        item_count = _safe_int(_row_get(row, "ITEM COUNT", "Item Count")) or 0
        meta_entry = category_meta.setdefault(
            cat_id,
            {
                "category_id": cat_id,
                "category": cat,
                "item_count": item_count,
            },
        )
        if item_count and not meta_entry["item_count"]:
            meta_entry["item_count"] = item_count

        raw_attr_id = _row_get(row, "ATTRIBUTE ID")
        raw_attr_name = _clean_str(_row_get(row, "ATTRIBUTE NAME", "Attribute", "ATTRIBUTE"))
        if _clean_str(raw_attr_id) == "" and not raw_attr_name:
            continue
        attr_id = make_1sb_attr_id(raw_attr_id, raw_attr_name)

        stat_key = (cat_id, attr_id)
        if stat_key in cat_attr_stats:
            continue

        cat_attr_mapped = _normalize_yes_no(
            _row_get(row, "CATEGORY ATTRIBUTE MAPPED", "Category Attribute Mapped"),
            default="No",
        )
        cat_attr_stats[stat_key] = {
            "category_attribute_mapped": cat_attr_mapped,
            "item_count": _safe_int(_row_get(row, "ATTRIBUTE ITEM COUNT", "Attribute Item Count")) or 0,
            "item_pct": round(float(_row_get(row, "ATTRIBUTE ITEM %", "Attribute Item %") or 0.0), 2),
        }

    # Ensure mapped 1SB categories absent from 1sb-category_attributes.xlsx still receive all catalog attributes.
    if MAPPING_XLSX_PATH.exists():
        map_df = pd.read_excel(MAPPING_XLSX_PATH)
        for _, row in map_df.iterrows():
            sb_path = _clean_str(row.get("1SB CATEGORY PATH"))
            if not sb_path:
                continue
            sb_cat_id = make_1sb_category_id(row.get("1SB CATEGORY ID"), sb_path)
            category_meta.setdefault(
                sb_cat_id,
                {
                    "category_id": sb_cat_id,
                    "category": sb_path,
                    "item_count": 0,
                },
            )

    categories: dict[str, Any] = {}
    for cat_id, meta in category_meta.items():
        attrs_list: list[dict[str, Any]] = []
        for cat_attr in catalog_attrs:
            stats = cat_attr_stats.get((cat_id, cat_attr["attribute_id"]))
            attrs_list.append(
                {
                    "id": cat_attr["id"],
                    "attribute_id": cat_attr["attribute_id"],
                    "name": cat_attr["name"],
                    "attribute_code": cat_attr["attribute_code"],
                    "pattern_type": cat_attr["pattern_type"],
                    "input_type": cat_attr["input_type"],
                    "layer_navigation": cat_attr["layer_navigation"],
                    "category_attribute_mapped": stats["category_attribute_mapped"] if stats else "No",
                    "item_count": stats["item_count"] if stats else 0,
                    "item_pct": stats["item_pct"] if stats else 0.0,
                    "options_count": len(sb_options_map.get(cat_attr["attribute_id"], [])),
                }
            )
        categories[cat_id] = {
            "category_id": cat_id,
            "category": meta["category"],
            "item_count": meta["item_count"],
            "attributes": attrs_list,
        }

    return dict(sorted(categories.items(), key=lambda kv: kv[1]["category"].lower()))


def build_category_mapping() -> dict[str, Any]:
    """Load 1sb-wayfair-category-mapping.xlsx keyed by 1SB CATEGORY ID."""
    df = pd.read_excel(MAPPING_XLSX_PATH)
    mappings: dict[str, Any] = {}

    for _, row in df.iterrows():
        sb_path = _clean_str(row.get("1SB CATEGORY PATH"))
        wf_name = _clean_str(row.get("WAYFAIR CATEGORY NAME"))
        wf_url = _clean_str(row.get("WAYFAIR CATEGORY URL"))
        if not sb_path or not wf_name:
            continue

        sb_cat_id = make_1sb_category_id(row.get("1SB CATEGORY ID"), sb_path)
        wf_cat_id = extract_wf_category_id(wf_url, wf_name)

        entry = mappings.setdefault(
            sb_cat_id,
            {
                "category_id": sb_cat_id,
                "room_name": _clean_str(row.get("1SB ROOM NAME")),
                "category_path": sb_path,
                "category_name": _clean_str(row.get("1SB CATEGORY NAME")),
                "category": _clean_str(row.get("1SB CATEGORY")),
                "product_count": _safe_int(row.get("1SB PRODUCT COUNT")),
                "wayfair_categories": [],
                "_seen_wf_ids": set(),
            },
        )
        if wf_cat_id in entry["_seen_wf_ids"]:
            continue
        entry["_seen_wf_ids"].add(wf_cat_id)
        dup_val = _clean_str(row.get("DUPLICATE")).lower()
        entry["wayfair_categories"].append(
            {
                "category_id": wf_cat_id,
                "name": wf_name,
                "url": wf_url,
                "duplicate": dup_val == "yes",
                "index": _safe_int(row.get("INDEX")),
            }
        )

    for entry in mappings.values():
        entry.pop("_seen_wf_ids", None)

    return dict(sorted(mappings.items(), key=lambda kv: kv[1]["category_path"].lower()))


def _section_rank(section: str) -> int:
    s = section.lower()
    if s in ("filter", "filters"):
        return 0
    if "featured" in s:
        return 1
    return 2


def build_wayfair_attributes() -> dict[str, Any]:
    """Load wayfair_category_attributes.xlsx keyed by Wayfair Category ID."""
    df = pd.read_excel(WF_XLSX_PATH)
    df["_sheet_priority"] = df["SHEET NAME"].astype(str).str.startswith("Updated ").map(lambda x: 0 if x else 1)
    df["_sec_rank"] = df["SECTION"].astype(str).map(_section_rank)
    df = df.sort_values(["CATEGORY NAME", "_sec_rank", "_sheet_priority"], kind="stable")

    categories: dict[str, Any] = {}

    for _, row in df.iterrows():
        cat_name = _clean_str(row.get("CATEGORY NAME"))
        attr_raw = _clean_str(row.get("ATTRIBUTE"))
        cat_url = _clean_str(row.get("CATEGORY URL"))
        if not cat_name or not attr_raw:
            continue

        wf_cat_id = extract_wf_category_id(cat_url, cat_name)
        sub_raw = _clean_str(row.get("SUB ATTRIBUTE"))
        sub_norm = "" if sub_raw.lower() == "general" else sub_raw
        display_name = f"{attr_raw} > {sub_norm}" if sub_norm else attr_raw
        wf_attr_id = make_wf_attr_id(display_name)

        sheet_name = _clean_str(row.get("SHEET NAME"))
        section = _clean_str(row.get("SECTION"))
        option = _clean_str(row.get("OPTIONS"))
        filter_id = _clean_str(row.get("FILTER ID"))
        opt_attr_id = _safe_int(row.get("ATTRIBUTE ID"))

        cat_entry = categories.setdefault(
            wf_cat_id,
            {
                "category_id": wf_cat_id,
                "category_name": cat_name,
                "category_url": cat_url,
                "sheet_names": [],
                "attributes": [],
                "_attr_map": {},
            },
        )
        if sheet_name and sheet_name not in cat_entry["sheet_names"]:
            cat_entry["sheet_names"].append(sheet_name)

        attr_entry = cat_entry["_attr_map"].get(wf_attr_id)
        if attr_entry is None:
            attr_entry = {
                "id": wf_attr_id,
                "name": display_name,
                "attribute": attr_raw,
                "sub_attribute": sub_norm,
                "sections": [],
                "filter_ids": [],
                "attribute_ids": [],
                "options": [],
                "options_sample": [],
                "options_count": 0,
                "_options_seen": set(),
            }
            cat_entry["_attr_map"][wf_attr_id] = attr_entry
            cat_entry["attributes"].append(attr_entry)

        if section and section not in attr_entry["sections"]:
            attr_entry["sections"].append(section)
        if filter_id and filter_id not in attr_entry["filter_ids"]:
            attr_entry["filter_ids"].append(filter_id)
        if opt_attr_id is not None and opt_attr_id not in attr_entry["attribute_ids"]:
            attr_entry["attribute_ids"].append(opt_attr_id)
        if option:
            opt_id = make_wf_option_id(opt_attr_id, option)
            if opt_id not in attr_entry["_options_seen"]:
                attr_entry["_options_seen"].add(opt_id)
                attr_entry["options"].append(
                    {
                        "id": opt_id,
                        "value": option,
                        "section": section,
                        "attribute_id": opt_attr_id,
                        "filter_id": filter_id,
                    }
                )
                attr_entry["options_count"] += 1
                if len(attr_entry["options_sample"]) < 8:
                    attr_entry["options_sample"].append(option)

    for cat_entry in categories.values():
        cat_entry.pop("_attr_map", None)
        for attr_entry in cat_entry["attributes"]:
            attr_entry.pop("_options_seen", None)

    return dict(sorted(categories.items(), key=lambda kv: kv[1]["category_name"].lower()))


def compact_unmapped_columns(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ensure unmapped 1SB and Wayfair columns never contain blank slots in between."""
    working = [dict(r) for r in rows]
    unmapped_indices: list[int] = []
    sb_cells: list[dict[str, Any]] = []
    wf_cells: list[dict[str, Any]] = []

    for idx, row in enumerate(working):
        if row.get("is_mapped"):
            continue
        unmapped_indices.append(idx)
        if row.get("1sb") is not None:
            sb_cells.append(row["1sb"])
            row["1sb"] = None
        if row.get("wayfair") is not None:
            wf_cells.append(row["wayfair"])
            row["wayfair"] = None

    needed = max(len(sb_cells), len(wf_cells))
    while len(unmapped_indices) < needed:
        unmapped_indices.append(len(working))
        working.append(
            {
                "position": len(working),
                "1sb": None,
                "wayfair": None,
                "is_mapped": False,
                "mapped_1sb_id": None,
                "mapped_1sb": None,
            }
        )

    for k, cell in enumerate(sb_cells):
        working[unmapped_indices[k]]["1sb"] = cell
    for k, cell in enumerate(wf_cells):
        working[unmapped_indices[k]]["wayfair"] = cell

    compacted = [r for r in working if r.get("1sb") is not None or r.get("wayfair") is not None]
    for pos, r in enumerate(compacted):
        r["position"] = pos
    return compacted


def reconcile_saved_rows(
    saved_rows: list[dict[str, Any]],
    sb_attrs: list[dict[str, Any]],
    wf_attrs: list[dict[str, Any]],
    global_sb_ids: set[str] | None = None,
    global_wf_ids: set[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Reconcile saved rows (both paired and independent Default mode) by ID first, with name fallback."""
    sb_id_to_name = {a["id"]: a["name"] for a in sb_attrs}
    sb_name_to_id = {a["name"]: a["id"] for a in sb_attrs}
    wf_id_to_name = {a["id"]: a["name"] for a in wf_attrs}
    wf_name_to_id = {a["name"]: a["id"] for a in wf_attrs}

    valid_sb_ids = set(sb_id_to_name.keys())
    valid_wf_ids = set(wf_id_to_name.keys())
    seen_sb: set[str] = set()
    seen_wf: set[str] = set()
    reconciled: list[dict[str, Any]] = []
    removed_sb_attrs = 0
    removed_wf_attrs = 0
    active_group_sb: set[str] = set()
    default_mapped_sb: set[str] = set()
    orphaned_mapped_sb: list[str] = []

    def _resolve_sb_id(cell: dict[str, Any]) -> str | None:
        cid = cell.get("id")
        if cid is not None and str(cid) in valid_sb_ids:
            return str(cid)
        aid = cell.get("attribute_id")
        if aid is not None and str(aid) in valid_sb_ids:
            return str(aid)
        name = cell.get("attribute")
        if isinstance(name, str) and name in sb_name_to_id:
            return sb_name_to_id[name]
        return None

    def _resolve_wf_id(cell: dict[str, Any]) -> str | None:
        cid = cell.get("id")
        if cid is not None and str(cid) in valid_wf_ids:
            return str(cid)
        name = cell.get("attribute")
        if isinstance(name, str) and name in wf_name_to_id:
            return wf_name_to_id[name]
        return None

    for row in saved_rows:
        if not isinstance(row, dict):
            continue
        sb_raw = row.get("1sb")
        wf_raw = row.get("wayfair")

        sb_cell = None
        if isinstance(sb_raw, dict):
            sb_id = _resolve_sb_id(sb_raw)
            status = sb_raw.get("status", "normal")
            if sb_id and sb_id not in seen_sb and status in ALLOWED_STATUSES:
                seen_sb.add(sb_id)
                sb_cell = {"id": sb_id, "attribute": sb_id_to_name[sb_id], "status": status}
            elif not sb_id:
                removed_sb_attrs += 1

        wf_cell = None
        if isinstance(wf_raw, dict):
            wf_id = _resolve_wf_id(wf_raw)
            status = wf_raw.get("status", "normal")
            if wf_id and wf_id not in seen_wf and status in ALLOWED_STATUSES:
                seen_wf.add(wf_id)
                wf_cell = {"id": wf_id, "attribute": wf_id_to_name[wf_id], "status": status}
            elif not wf_id:
                removed_wf_attrs += 1

        raw_mapped_sb_id = row.get("mapped_1sb_id")
        if raw_mapped_sb_id is not None:
            raw_mapped_sb_id = str(raw_mapped_sb_id)
        elif isinstance(row.get("mapped_1sb"), str) and row["mapped_1sb"] in sb_name_to_id:
            raw_mapped_sb_id = sb_name_to_id[row["mapped_1sb"]]
        elif sb_cell and row.get("is_mapped"):
            raw_mapped_sb_id = sb_cell["id"]

        is_mapped = bool(
            row.get("is_mapped")
            and isinstance(raw_mapped_sb_id, str)
            and raw_mapped_sb_id in valid_sb_ids
            and wf_cell is not None
            and wf_cell["status"] == "mapped"
        )

        if is_mapped and raw_mapped_sb_id:
            if raw_mapped_sb_id not in active_group_sb:
                active_group_sb.add(raw_mapped_sb_id)
                if sb_cell is None and raw_mapped_sb_id not in seen_sb:
                    seen_sb.add(raw_mapped_sb_id)
                    sb_cell = {
                        "id": raw_mapped_sb_id,
                        "attribute": sb_id_to_name[raw_mapped_sb_id],
                        "status": "mapped",
                    }
                elif sb_cell:
                    sb_cell["status"] = "mapped"
            else:
                sb_cell = None
        else:
            if sb_cell and sb_cell["status"] == "mapped":
                if wf_cell is None and row.get("is_mapped"):
                    orphaned_mapped_sb.append(sb_cell["id"])
                    sb_cell["status"] = "normal"
            if wf_cell and wf_cell["status"] == "mapped":
                raw_to_id = wf_raw.get("mapped_to_id") if isinstance(wf_raw, dict) else None
                to_id: str | None = None
                if raw_to_id is not None and str(raw_to_id) in valid_sb_ids:
                    to_id = str(raw_to_id)
                elif isinstance(wf_raw, dict) and isinstance(wf_raw.get("mapped_to"), str) and wf_raw["mapped_to"] in sb_name_to_id:
                    to_id = sb_name_to_id[wf_raw["mapped_to"]]
                if to_id:
                    wf_cell["mapped_to_id"] = to_id
                    wf_cell["mapped_to"] = sb_id_to_name[to_id]
                    default_mapped_sb.add(to_id)
                else:
                    wf_cell["status"] = "normal"
            raw_mapped_sb_id = None

        if sb_cell is None and wf_cell is None:
            continue

        reconciled.append(
            {
                "position": len(reconciled),
                "1sb": sb_cell,
                "wayfair": wf_cell,
                "is_mapped": is_mapped,
                "mapped_1sb_id": raw_mapped_sb_id if is_mapped else None,
                "mapped_1sb": sb_id_to_name[raw_mapped_sb_id] if (is_mapped and raw_mapped_sb_id) else None,
            }
        )

    for sb_id in orphaned_mapped_sb:
        if sb_id in active_group_sb:
            for r in reconciled:
                if r.get("is_mapped") and r.get("mapped_1sb_id") == sb_id:
                    r["1sb"] = {"id": sb_id, "attribute": sb_id_to_name[sb_id], "status": "mapped"}
                    for r2 in reconciled:
                        if r2 is not r and r2["1sb"] and r2["1sb"]["id"] == sb_id:
                            r2["1sb"] = None
                    break

    all_mapped_sb = active_group_sb | default_mapped_sb
    for r in reconciled:
        if not r.get("is_mapped") and r["1sb"] and r["1sb"]["status"] == "mapped":
            if r["1sb"]["id"] not in all_mapped_sb:
                r["1sb"]["status"] = "normal"

    reconciled = [r for r in reconciled if r["1sb"] is not None or r["wayfair"] is not None]
    for idx, r in enumerate(reconciled):
        r["position"] = idx

    g_sb = global_sb_ids or set()
    g_wf = global_wf_ids or set()
    missing_sb = [a for a in sb_attrs if a["id"] not in seen_sb]
    missing_wf = [a for a in wf_attrs if a["id"] not in seen_wf]
    missing_sb_normal = [a for a in missing_sb if a["id"] not in g_sb]
    missing_sb_rej = [a for a in missing_sb if a["id"] in g_sb]
    missing_wf_normal = [a for a in missing_wf if a["id"] not in g_wf]
    missing_wf_rej = [a for a in missing_wf if a["id"] in g_wf]

    ordered_missing_sb = [(a, "normal") for a in missing_sb_normal] + [(a, "rejected") for a in missing_sb_rej]
    ordered_missing_wf = [(a, "normal") for a in missing_wf_normal] + [(a, "rejected") for a in missing_wf_rej]
    for idx in range(max(len(ordered_missing_sb), len(ordered_missing_wf))):
        sb_cell = (
            {"id": ordered_missing_sb[idx][0]["id"], "attribute": ordered_missing_sb[idx][0]["name"], "status": ordered_missing_sb[idx][1]}
            if idx < len(ordered_missing_sb) else None
        )
        wf_cell = (
            {"id": ordered_missing_wf[idx][0]["id"], "attribute": ordered_missing_wf[idx][0]["name"], "status": ordered_missing_wf[idx][1]}
            if idx < len(ordered_missing_wf) else None
        )
        if sb_cell is None and wf_cell is None:
            continue
        reconciled.append(
            {
                "position": len(reconciled),
                "1sb": sb_cell,
                "wayfair": wf_cell,
                "is_mapped": False,
                "mapped_1sb_id": None,
                "mapped_1sb": None,
            }
        )

    reconciled = compact_unmapped_columns(reconciled)

    return reconciled, {
        "removed_sb_attrs": removed_sb_attrs,
        "removed_wf_attrs": removed_wf_attrs,
        "added_sb_attrs": len(missing_sb),
        "added_wf_attrs": len(missing_wf),
    }


def build_saved_record(
    sb_category_id: str,
    sb_category: str,
    wf_category_id: str,
    wf_category: str,
    rows: list[dict[str, Any]],
    wf_category_url: str,
    updated_at: str | None = None,
) -> dict[str, Any]:
    """Construct canonical ID-based saved record (1-to-Many) for attribute_mappings.json."""
    mapped_pairs: list[dict[str, Any]] = []
    sb_attr_records: list[dict[str, Any]] = []
    wf_attr_records: list[dict[str, Any]] = []
    cleaned_rows: list[dict[str, Any]] = []
    sb_mapped_target_ids: dict[str, list[str]] = {}
    sb_mapped_target_names: dict[str, list[str]] = {}

    sb_id_name_lookup: dict[str, str] = {}
    for r in rows:
        sb_c = r.get("1sb")
        if isinstance(sb_c, dict) and sb_c.get("id") and sb_c.get("attribute"):
            sb_id_name_lookup[str(sb_c["id"])] = str(sb_c["attribute"])

    for row in rows:
        sb_cell = row.get("1sb")
        wf_cell = row.get("wayfair")
        if sb_cell is None and wf_cell is None:
            continue
        pos = len(cleaned_rows)

        is_mapped = bool(row.get("is_mapped") and wf_cell is not None)
        mapped_1sb_id = row.get("mapped_1sb_id") if is_mapped else None
        mapped_1sb_name = row.get("mapped_1sb") if is_mapped else None
        if is_mapped and not mapped_1sb_id and sb_cell:
            mapped_1sb_id = sb_cell["id"]
            mapped_1sb_name = sb_cell["attribute"]
        is_mapped = bool(is_mapped and mapped_1sb_id and wf_cell)

        wf_target_id: str | None = mapped_1sb_id if is_mapped else None
        wf_target_name: str | None = mapped_1sb_name if is_mapped else None
        if not is_mapped and isinstance(wf_cell, dict) and wf_cell.get("status") == "mapped" and wf_cell.get("mapped_to_id"):
            wf_target_id = str(wf_cell["mapped_to_id"])
            wf_target_name = str(wf_cell.get("mapped_to") or sb_id_name_lookup.get(wf_target_id, ""))

        cleaned_rows.append(
            {
                "position": pos,
                "1sb": sb_cell,
                "wayfair": wf_cell,
                "is_mapped": is_mapped,
                "mapped_1sb_id": mapped_1sb_id if is_mapped else None,
                "mapped_1sb": mapped_1sb_name if is_mapped else None,
            }
        )
        if wf_target_id and wf_cell:
            mapped_pairs.append(
                {
                    "position": pos,
                    "1sb_attribute_id": wf_target_id,
                    "1sb_attribute": wf_target_name,
                    "wayfair_attribute_id": wf_cell["id"],
                    "wayfair_attribute": wf_cell["attribute"],
                }
            )
            sb_mapped_target_ids.setdefault(wf_target_id, []).append(wf_cell["id"])
            sb_mapped_target_names.setdefault(wf_target_id, []).append(wf_cell["attribute"])
        if sb_cell:
            sb_attr_records.append(
                {
                    "id": sb_cell["id"],
                    "attribute": sb_cell["attribute"],
                    "position": pos,
                    "status": sb_cell["status"],
                    "mapped_to_ids": None,
                    "mapped_to": None,
                }
            )
        if wf_cell:
            wf_attr_records.append(
                {
                    "id": wf_cell["id"],
                    "attribute": wf_cell["attribute"],
                    "position": pos,
                    "status": wf_cell["status"],
                    "mapped_to_id": wf_target_id,
                    "mapped_to": wf_target_name,
                }
            )

    for rec in sb_attr_records:
        t_ids = sb_mapped_target_ids.get(rec["id"], [])
        t_names = sb_mapped_target_names.get(rec["id"], [])
        if len(t_ids) == 1:
            rec["mapped_to_ids"] = t_ids[0]
            rec["mapped_to"] = t_names[0]
        elif len(t_ids) > 1:
            rec["mapped_to_ids"] = t_ids
            rec["mapped_to"] = t_names

    summary = {
        "total_1sb": len(sb_attr_records),
        "total_wayfair": len(wf_attr_records),
        "mapped_count": len(mapped_pairs),
        "rejected_1sb_count": sum(1 for a in sb_attr_records if a["status"] == "rejected"),
        "rejected_wayfair_count": sum(1 for a in wf_attr_records if a["status"] == "rejected"),
        "normal_1sb_count": sum(1 for a in sb_attr_records if a["status"] == "normal"),
        "normal_wayfair_count": sum(1 for a in wf_attr_records if a["status"] == "normal"),
    }

    return {
        "pair_key": f"{sb_category_id}::{wf_category_id}",
        "1sb_category_id": sb_category_id,
        "1sb_category": sb_category,
        "wayfair_category_id": wf_category_id,
        "wayfair_category": wf_category,
        "wayfair_category_url": wf_category_url,
        "updated_at": updated_at or datetime.now(timezone.utc).isoformat(),
        "summary": summary,
        "mapped_pairs": mapped_pairs,
        "1sb_attributes": sb_attr_records,
        "wayfair_attributes": wf_attr_records,
        "rows": cleaned_rows,
    }


def reconcile_saved_mappings(
    sb_data: dict[str, Any],
    wf_data: dict[str, Any],
    cat_map: dict[str, Any],
) -> dict[str, Any]:
    """Reconcile & migrate attribute_mappings.json onto ID-based keys and ID-based attributes."""
    decisions = load_json(
        DECISIONS_JSON_PATH,
        {"version": 2, "updated_at": None, "global_rejections": {"1sb_attribute_ids": [], "wayfair_attribute_ids": []}, "mappings": {}},
    )
    old_mappings = decisions.get("mappings")
    if not isinstance(old_mappings, dict):
        old_mappings = {}
    global_rej = decisions.get("global_rejections")
    if not isinstance(global_rej, dict):
        global_rej = {"1sb_attribute_ids": [], "wayfair_attribute_ids": []}
    global_sb_ids = {str(x) for x in global_rej.get("1sb_attribute_ids", []) if x is not None}
    global_wf_ids = {str(x) for x in global_rej.get("wayfair_attribute_ids", []) if x is not None}

    valid_pairs: dict[tuple[str, str], dict[str, Any]] = {}
    name_pair_lookup: dict[tuple[str, str], tuple[str, str]] = {}

    for sb_cat_id, map_info in cat_map.items():
        sb_info = sb_data.get(sb_cat_id)
        if not sb_info or not sb_info.get("attributes"):
            continue
        sb_path = sb_info["category"]
        for wf in map_info.get("wayfair_categories", []):
            wf_cat_id = wf["category_id"]
            wf_info = wf_data.get(wf_cat_id)
            if not wf_info or not wf_info.get("attributes"):
                continue
            wf_name = wf_info["category_name"]
            wf_url = wf.get("url") or wf_info.get("category_url", "")
            valid_pairs[(sb_cat_id, wf_cat_id)] = {
                "sb_cat_name": sb_path,
                "wf_cat_name": wf_name,
                "wf_url": wf_url,
                "sb_attrs": sb_info["attributes"],
                "wf_attrs": wf_info["attributes"],
            }
            name_pair_lookup[(sb_path, wf_name)] = (sb_cat_id, wf_cat_id)

    new_mappings: dict[str, Any] = {}
    removed_pairs: list[str] = []
    migrated_pairs: list[str] = []
    updated_pairs: list[str] = []

    for old_key, entry in old_mappings.items():
        if not isinstance(entry, dict):
            continue

        raw_sb_id = entry.get("1sb_category_id")
        raw_wf_id = entry.get("wayfair_category_id")
        wf_url = entry.get("wayfair_category_url", "")

        sb_id_cand = str(raw_sb_id) if raw_sb_id is not None else ""
        wf_id_cand = str(raw_wf_id) if raw_wf_id is not None else (extract_wf_category_id(wf_url, entry.get("wayfair_category", "")) if wf_url else "")

        target_pair = (sb_id_cand, wf_id_cand)
        if target_pair not in valid_pairs:
            # Legacy name fallback
            sb_name = entry.get("1sb_category", "")
            wf_name = entry.get("wayfair_category", "")
            if (sb_name, wf_name) in name_pair_lookup:
                target_pair = name_pair_lookup[(sb_name, wf_name)]
            else:
                removed_pairs.append(old_key)
                continue

        meta = valid_pairs[target_pair]
        reconciled_rows, delta = reconcile_saved_rows(
            entry.get("rows", []),
            meta["sb_attrs"],
            meta["wf_attrs"],
            global_sb_ids=global_sb_ids,
            global_wf_ids=global_wf_ids,
        )
        new_key = f"{target_pair[0]}::{target_pair[1]}"
        if new_key != old_key:
            migrated_pairs.append(f"{old_key} -> {new_key}")

        changed = any(delta.values()) or new_key != old_key
        if changed:
            updated_pairs.append(new_key)

        new_mappings[new_key] = build_saved_record(
            sb_category_id=target_pair[0],
            sb_category=meta["sb_cat_name"],
            wf_category_id=target_pair[1],
            wf_category=meta["wf_cat_name"],
            rows=reconciled_rows,
            wf_category_url=meta["wf_url"],
            updated_at=datetime.now(timezone.utc).isoformat() if any(delta.values()) else entry.get("updated_at"),
        )

    now_iso = datetime.now(timezone.utc).isoformat()
    payload = {
        "version": 2,
        "updated_at": now_iso if (removed_pairs or updated_pairs or not DECISIONS_JSON_PATH.exists()) else decisions.get("updated_at"),
        "global_rejections": {
            "1sb_attribute_ids": sorted(global_sb_ids),
            "wayfair_attribute_ids": sorted(global_wf_ids),
        },
        "mappings": new_mappings,
    }
    atomic_write_json(DECISIONS_JSON_PATH, payload)

    return {
        "kept_pairs": len(new_mappings),
        "removed_pairs": removed_pairs,
        "migrated_pairs": migrated_pairs,
        "updated_pairs": updated_pairs,
    }


def sync_from_inputs(force: bool = False) -> dict[str, Any]:
    """Rebuild ID-keyed JSON datasets if input files changed (or force=True), and reconcile saved mappings."""
    with _SYNC_LOCK:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        files = _input_files()
        current_stats = {name: _file_stat_meta(path) for name, path in files.items()}
        manifest = load_json(MANIFEST_JSON_PATH, {})
        prev_stats = manifest.get("stats", {})

        json_missing = not (
            SB_JSON_PATH.exists()
            and SB_OPTIONS_JSON_PATH.exists()
            and WF_JSON_PATH.exists()
            and MAPPING_JSON_PATH.exists()
            and DECISIONS_JSON_PATH.exists()
        )

        if not force and not json_missing and current_stats == prev_stats and manifest.get("schema_version") == 5:
            return {"synced": False, "reason": "up_to_date"}

        current_hashes = {name: _file_sha256(path) for name, path in files.items()}
        prev_hashes = manifest.get("hashes", {})

        if not force and not json_missing and current_hashes == prev_hashes and manifest.get("schema_version") == 5:
            atomic_write_json(
                MANIFEST_JSON_PATH,
                {
                    "schema_version": 5,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                    "stats": current_stats,
                    "hashes": current_hashes,
                },
            )
            return {"synced": False, "reason": "unchanged_hash"}

        sb_options_map = build_1sb_attribute_options()
        sb_attrs = build_1sb_attributes(sb_options_map)
        cat_mapping = build_category_mapping()
        wf_attrs = build_wayfair_attributes()

        atomic_write_json(SB_JSON_PATH, sb_attrs)
        atomic_write_json(SB_OPTIONS_JSON_PATH, sb_options_map)
        atomic_write_json(MAPPING_JSON_PATH, cat_mapping)
        atomic_write_json(WF_JSON_PATH, wf_attrs)

        reconcile_summary = reconcile_saved_mappings(sb_attrs, wf_attrs, cat_mapping)

        atomic_write_json(
            MANIFEST_JSON_PATH,
            {
                "schema_version": 5,
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "stats": current_stats,
                "hashes": current_hashes,
            },
        )

        return {
            "synced": True,
            "sb_categories": len(sb_attrs),
            "mapped_1sb_categories": len(cat_mapping),
            "wayfair_categories": len(wf_attrs),
            "reconcile": reconcile_summary,
        }


def main() -> None:
    """CLI entry point to force-sync ID-keyed structured JSON datasets from input files."""
    result = sync_from_inputs(force=True)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
