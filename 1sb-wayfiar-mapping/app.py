"""Flask web application for 1SB & Wayfair category attribute mapping.

Uses unique IDs (1SB CATEGORY ID, 1SB ATTRIBUTE ID, Wayfair URL category ID,
and deterministic SHA-256 hashes for Wayfair attributes/options) across all
APIs and JSON persistence, while displaying human-readable labels in UI/Excel.
"""

from __future__ import annotations

import argparse
import difflib
import io
import logging
import os
import random
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from flask import Flask, Response, jsonify, render_template, request
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from prepare_data import (
    ALLOWED_STATUSES,
    DECISIONS_JSON_PATH,
    MAPPING_JSON_PATH,
    SB_JSON_PATH,
    SB_OPTIONS_JSON_PATH,
    UI_SETTINGS_JSON_PATH,
    WF_JSON_PATH,
    atomic_write_json,
    build_saved_record,
    compact_unmapped_columns,
    load_json,
    reconcile_saved_rows,
    sync_from_inputs,
)

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

MAX_ROWS = 4000
ALL_CATEGORIES_ID = "__all__"
COMPARE_DISPLAY_LIMIT = max(1, int((os.getenv("COMPARE_DISPLAY_LIMIT") or "50").strip() or "50"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

app = Flask(__name__, template_folder="templates", static_folder="static")
_DATA_LOCK = threading.Lock()


def _env_port(default: int = 5052) -> int:
    """Parse and validate PORT from environment."""
    raw = (os.getenv("PORT") or "").strip()
    if not raw:
        return default
    port = int(raw)
    if not (1 <= port <= 65535):
        raise ValueError("PORT must be between 1 and 65535.")
    return port


def _env_bool(name: str, default: bool = False) -> bool:
    """Parse a boolean environment variable."""
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _pair_key(sb_cat_id: str, wf_cat_id: str) -> str:
    """Build deterministic mapping storage key for a (1SB Category ID, Wayfair Category ID) pair."""
    return f"{sb_cat_id}::{wf_cat_id}"


def _load_datasets(auto_sync: bool = True) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Optionally sync changed input files, then load all ID-keyed local JSON datasets."""
    sync_info: dict[str, Any] = {"synced": False}
    if auto_sync:
        sync_info = sync_from_inputs(force=False)
    sb_data = load_json(SB_JSON_PATH, {})
    wf_data = load_json(WF_JSON_PATH, {})
    cat_map = load_json(MAPPING_JSON_PATH, {})
    decisions = load_json(
        DECISIONS_JSON_PATH,
        {"version": 2, "updated_at": None, "global_rejections": {"1sb_attribute_ids": [], "wayfair_attribute_ids": []}, "mappings": {}},
    )
    if "mappings" not in decisions or not isinstance(decisions["mappings"], dict):
        decisions = {"version": 2, "updated_at": None, "global_rejections": {"1sb_attribute_ids": [], "wayfair_attribute_ids": []}, "mappings": {}}
    global_rej = decisions.get("global_rejections")
    if not isinstance(global_rej, dict):
        decisions["global_rejections"] = {"1sb_attribute_ids": [], "wayfair_attribute_ids": []}
    else:
        global_rej.setdefault("1sb_attribute_ids", [])
        global_rej.setdefault("wayfair_attribute_ids", [])
    return sb_data, wf_data, cat_map, decisions, sync_info


def _get_global_rejection_sets(decisions: dict[str, Any]) -> tuple[set[str], set[str]]:
    """Return sets of globally rejected 1SB attribute IDs and Wayfair attribute IDs."""
    global_rej = decisions.get("global_rejections")
    if not isinstance(global_rej, dict):
        return set(), set()
    sb_ids = {str(x) for x in global_rej.get("1sb_attribute_ids", []) if x is not None}
    wf_ids = {str(x) for x in global_rej.get("wayfair_attribute_ids", []) if x is not None}
    return sb_ids, wf_ids


def _get_mapped_wf_entries(
    sb_cat_id: str,
    cat_map: dict[str, Any],
    wf_data: dict[str, Any],
) -> list[dict[str, Any]]:
    """Return mapped Wayfair category entries for a 1SB category ID (or all linked categories for __all__)."""
    if sb_cat_id == ALL_CATEGORIES_ID:
        seen_wf: set[str] = set()
        entries: list[dict[str, Any]] = []
        for cid in cat_map:
            for wf in cat_map[cid].get("wayfair_categories", []):
                wf_cat_id = str(wf.get("category_id", ""))
                if not wf_cat_id or wf_cat_id in seen_wf:
                    continue
                wf_info = wf_data.get(wf_cat_id)
                if wf_info and wf_info.get("attributes"):
                    seen_wf.add(wf_cat_id)
                    entries.append(wf)
        entries.sort(key=lambda w: wf_data[str(w["category_id"])]["category_name"].lower())
        return entries

    map_info = cat_map.get(sb_cat_id, {})
    valid = []
    for wf in map_info.get("wayfair_categories", []):
        wf_cat_id = str(wf.get("category_id", ""))
        wf_info = wf_data.get(wf_cat_id)
        if wf_info and wf_info.get("attributes"):
            valid.append(wf)
    return valid


def _resolve_sb_category_id(
    raw_id: str,
    raw_name: str,
    sb_data: dict[str, Any],
    cat_map: dict[str, Any],
) -> str | None:
    """Resolve 1SB category ID (including __all__) directly or via category path."""
    if raw_id == ALL_CATEGORIES_ID or (raw_name and raw_name.strip().lower() == "all categories"):
        return ALL_CATEGORIES_ID
    if raw_id and raw_id in cat_map and raw_id in sb_data:
        return raw_id
    if raw_name:
        for cid, info in cat_map.items():
            if info.get("category_path") == raw_name and cid in sb_data:
                return cid
    return None


def _build_all_categories_sb_info(
    sb_data: dict[str, Any],
    cat_map: dict[str, Any],
    wf_data: dict[str, Any],
) -> dict[str, Any]:
    """Aggregate deduplicated 1SB attributes across all mapped 1SB categories."""
    ordered_ids: list[str] = []
    agg_attrs: dict[str, dict[str, Any]] = {}
    total_items = 0

    sorted_sb_ids = sorted(
        cat_map.keys(),
        key=lambda cid: str(cat_map[cid].get("category_path", "")).lower(),
    )
    for sb_cat_id in sorted_sb_ids:
        sb_info = sb_data.get(sb_cat_id)
        if not sb_info or not sb_info.get("attributes"):
            continue
        if not _get_mapped_wf_entries(sb_cat_id, cat_map, wf_data):
            continue
        total_items += int(sb_info.get("item_count") or 0)
        for a in sb_info["attributes"]:
            aid = str(a["id"])
            if aid not in agg_attrs:
                ordered_ids.append(aid)
                agg_attrs[aid] = {
                    "id": a["id"],
                    "attribute_id": a.get("attribute_id", a["id"]),
                    "name": a["name"],
                    "attribute_code": a.get("attribute_code", ""),
                    "pattern_type": a.get("pattern_type", "Option"),
                    "input_type": a.get("input_type", ""),
                    "layer_navigation": a.get("layer_navigation", ""),
                    "category_attribute_mapped": "Yes" if a.get("category_attribute_mapped") == "Yes" else "No",
                    "item_count": int(a.get("item_count") or 0),
                    "item_pct": float(a.get("item_pct") or 0.0),
                    "options_count": int(a.get("options_count") or 0),
                }
            else:
                cur = agg_attrs[aid]
                if a.get("category_attribute_mapped") == "Yes":
                    cur["category_attribute_mapped"] = "Yes"
                cur["item_count"] += int(a.get("item_count") or 0)
                cur["item_pct"] = max(cur["item_pct"], float(a.get("item_pct") or 0.0))

    return {
        "category_id": ALL_CATEGORIES_ID,
        "category": "All Categories",
        "item_count": total_items,
        "attributes": [agg_attrs[aid] for aid in ordered_ids],
    }


def _collect_pattern_types(sb_data: dict[str, Any]) -> list[str]:
    """Return all distinct 1SB Pattern Type values, placing 'Option' first."""
    found: set[str] = set()
    for info in sb_data.values():
        for attr in info.get("attributes", []):
            pt = attr.get("pattern_type")
            if isinstance(pt, str) and pt.strip():
                found.add(pt.strip())
    return sorted(found, key=lambda x: (0 if x == "Option" else 1, x.lower()))


def _resolve_pattern_types(
    raw_value: str | list[str] | None,
    available: list[str],
) -> tuple[list[str] | None, str | None]:
    """Parse requested pattern_types; defaults to all available pattern types."""
    if raw_value is None:
        return list(available), None

    if isinstance(raw_value, str):
        items = [x.strip() for x in raw_value.split(",") if x.strip()]
    elif isinstance(raw_value, list):
        items = [x.strip() for x in raw_value if isinstance(x, str) and x.strip()]
    else:
        return None, "Invalid pattern_types parameter."

    if not items:
        return list(available), None

    avail_set = set(available)
    dedup: list[str] = []
    for pt in items:
        if pt not in avail_set:
            return None, f"Unknown pattern type: {pt}"
        if pt not in dedup:
            dedup.append(pt)
    return dedup, None


def _resolve_yes_no_filter(raw_value: Any, param_name: str) -> tuple[str | None, str | None]:
    """Parse optional single-select Yes/No filter ('Yes', 'No', or None for all)."""
    if raw_value is None:
        return None, None
    if not isinstance(raw_value, str):
        return None, f"Invalid {param_name} parameter."
    val = raw_value.strip().lower()
    if not val or val == "all":
        return None, None
    if val == "yes":
        return "Yes", None
    if val == "no":
        return "No", None
    return None, f"Invalid {param_name} value (expected 'Yes' or 'No')."


def _sb_attr_matches_global_filters(
    attr: dict[str, Any],
    active_pt_set: set[str],
    link_filter: str | None,
    layer_nav_filter: str | None = None,
) -> bool:
    """Return True if a 1SB attribute matches the active global pattern type, link, and layer navigation filters."""
    if attr.get("pattern_type", "Option") not in active_pt_set:
        return False
    if link_filter is not None and attr.get("category_attribute_mapped", "") != link_filter:
        return False
    if layer_nav_filter is not None and attr.get("layer_navigation", "") != layer_nav_filter:
        return False
    return True


@app.after_request
def apply_security_headers(response: Response) -> Response:
    """Apply strict security headers to every response."""
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self'; "
        "img-src 'self' data:; "
        "object-src 'none'; "
        "frame-ancestors 'self'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/", methods=["GET"])
def index() -> str:
    """Render main attribute mapping workspace."""
    return render_template("index.html")


@app.route("/api/categories", methods=["GET"])
def get_categories() -> tuple[Response, int] | Response:
    """Return ONLY 1SB-Wayfair mapped categories keyed by IDs with attributes filtered by pattern_types."""
    with _DATA_LOCK:
        sb_data, wf_data, cat_map, decisions, sync_info = _load_datasets(auto_sync=True)

    available_pts = _collect_pattern_types(sb_data)
    active_pts, pt_err = _resolve_pattern_types(request.args.get("pattern_types"), available_pts)
    if pt_err or active_pts is None:
        return jsonify({"error": pt_err or "Invalid pattern_types."}), 400
    active_pt_set = set(active_pts)

    link_filter, link_err = _resolve_yes_no_filter(request.args.get("category_attribute_mapped"), "category_attribute_mapped")
    if link_err:
        return jsonify({"error": link_err}), 400

    layer_nav_filter, ln_err = _resolve_yes_no_filter(request.args.get("layer_navigation"), "layer_navigation")
    if ln_err:
        return jsonify({"error": ln_err}), 400

    def _format_sb_attrs_summary(
        attrs_list: list[dict[str, Any]],
        mapped_counts: dict[str, int],
        max_wf_count: int,
    ) -> list[dict[str, Any]]:
        return [
            {
                "id": a["id"],
                "attribute_id": a.get("attribute_id", a["id"]),
                "name": a["name"],
                "attribute_code": a.get("attribute_code", ""),
                "pattern_type": a.get("pattern_type", "Option"),
                "input_type": a.get("input_type", ""),
                "layer_navigation": a.get("layer_navigation", ""),
                "category_attribute_mapped": a.get("category_attribute_mapped", ""),
                "item_pct": a.get("item_pct", 0),
                "options_count": a.get("options_count", 0),
                "mapped_count": min(mapped_counts.get(a["id"], 0), max_wf_count),
            }
            for a in attrs_list
        ]

    saved_mappings = decisions.get("mappings", {})
    sorted_sb_ids = sorted(
        cat_map.keys(),
        key=lambda cid: str(cat_map[cid].get("category_path", "")).lower(),
    )

    result = []
    all_wf_map: dict[str, dict[str, Any]] = {}
    all_attr_mapped_wf_ids: dict[str, set[str]] = {}

    for sb_cat_id in sorted_sb_ids:
        sb_info = sb_data.get(sb_cat_id)
        if not sb_info or not sb_info.get("attributes"):
            continue

        filtered_sb_attrs = [
            a for a in sb_info["attributes"]
            if _sb_attr_matches_global_filters(a, active_pt_set, link_filter, layer_nav_filter)
        ]

        mapped_wf = _get_mapped_wf_entries(sb_cat_id, cat_map, wf_data)
        if not mapped_wf:
            continue

        map_info = cat_map[sb_cat_id]
        wf_list = []
        attr_mapped_counts: dict[str, int] = {}

        for wf in mapped_wf:
            wf_cat_id = str(wf["category_id"])
            wf_info = wf_data[wf_cat_id]
            key = _pair_key(sb_cat_id, wf_cat_id)
            saved_entry = saved_mappings.get(key)
            if saved_entry:
                mapped_in_wf = {
                    str(p.get("1sb_attribute_id"))
                    for p in saved_entry.get("mapped_pairs", [])
                    if isinstance(p, dict) and p.get("1sb_attribute_id") is not None
                }
                for attr_id in mapped_in_wf:
                    attr_mapped_counts[attr_id] = attr_mapped_counts.get(attr_id, 0) + 1
                    all_attr_mapped_wf_ids.setdefault(attr_id, set()).add(wf_cat_id)

            wf_attr_count = len(wf_info["attributes"])
            wf_item = {
                "category_id": wf_cat_id,
                "name": wf_info["category_name"],
                "url": wf.get("url") or wf_info.get("category_url", ""),
                "duplicate": bool(wf.get("duplicate", False)),
                "attribute_count": wf_attr_count,
                "has_saved": saved_entry is not None,
                "summary": saved_entry.get("summary") if saved_entry else None,
                "updated_at": saved_entry.get("updated_at") if saved_entry else None,
            }
            wf_list.append(wf_item)
            if wf_cat_id not in all_wf_map:
                all_wf_map[wf_cat_id] = dict(wf_item)
            elif wf_item["has_saved"]:
                all_wf_map[wf_cat_id]["has_saved"] = True

        sb_attributes = _format_sb_attrs_summary(filtered_sb_attrs, attr_mapped_counts, len(wf_list))

        result.append(
            {
                "category_id": sb_cat_id,
                "category": sb_info["category"],
                "room_name": map_info.get("room_name", ""),
                "item_count": sb_info.get("item_count", 0),
                "attribute_count": len(filtered_sb_attrs),
                "attributes": sb_attributes,
                "wayfair_categories": wf_list,
            }
        )

    all_sb_info = _build_all_categories_sb_info(sb_data, cat_map, wf_data)
    all_filtered_sb_attrs = [
        a for a in all_sb_info["attributes"]
        if _sb_attr_matches_global_filters(a, active_pt_set, link_filter, layer_nav_filter)
    ]
    all_wf_list = sorted(all_wf_map.values(), key=lambda w: w["name"].lower())
    all_mapped_counts = {aid: len(wf_set) for aid, wf_set in all_attr_mapped_wf_ids.items()}
    all_categories_entry = {
        "category_id": ALL_CATEGORIES_ID,
        "category": "All Categories",
        "is_all": True,
        "room_name": "",
        "item_count": all_sb_info["item_count"],
        "attribute_count": len(all_filtered_sb_attrs),
        "attributes": _format_sb_attrs_summary(all_filtered_sb_attrs, all_mapped_counts, len(all_wf_list)),
        "wayfair_categories": all_wf_list,
    }

    return jsonify(
        {
            "categories": result,
            "all_categories": all_categories_entry,
            "pattern_types": available_pts,
            "selected_pattern_types": active_pts,
            "selected_category_attribute_mapped": link_filter or "",
            "selected_layer_navigation": layer_nav_filter or "",
            "sync_info": sync_info,
        }
    )


def _build_default_rows(
    sb_attrs: list[dict[str, Any]],
    wf_attr_ids: list[str],
    wf_meta: dict[str, Any],
    global_sb_ids: set[str] | None = None,
    global_wf_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Build initial aligned rows with IDs, placing globally rejected attributes at the bottom."""
    g_sb = global_sb_ids or set()
    g_wf = global_wf_ids or set()

    ordered_sb = (
        [(a, "normal") for a in sb_attrs if a["id"] not in g_sb]
        + [(a, "rejected") for a in sb_attrs if a["id"] in g_sb]
    )
    ordered_wf = (
        [(wid, "normal") for wid in wf_attr_ids if wid not in g_wf]
        + [(wid, "rejected") for wid in wf_attr_ids if wid in g_wf]
    )

    total = max(len(ordered_sb), len(ordered_wf))
    rows = []
    for idx in range(total):
        sb_cell = (
            {"id": ordered_sb[idx][0]["id"], "attribute": ordered_sb[idx][0]["name"], "status": ordered_sb[idx][1]}
            if idx < len(ordered_sb) else None
        )
        wf_cell = (
            {"id": ordered_wf[idx][0], "attribute": wf_meta[ordered_wf[idx][0]]["name"], "status": ordered_wf[idx][1]}
            if idx < len(ordered_wf) else None
        )
        if sb_cell is None and wf_cell is None:
            continue
        rows.append(
            {
                "position": len(rows),
                "1sb": sb_cell,
                "wayfair": wf_cell,
                "is_mapped": False,
                "mapped_1sb_id": None,
                "mapped_1sb": None,
            }
        )
    return rows


def _resolve_display_format(raw_value: Any) -> tuple[str, str | None]:
    """Parse requested display_format ('default' or 'mapped_pair')."""
    if raw_value is None:
        return "default", None
    if not isinstance(raw_value, str):
        return "default", "Invalid display_format parameter."
    val = raw_value.strip().lower()
    if not val or val == "default":
        return "default", None
    if val in ("mapped_pair", "mapped-pair", "mapped"):
        return "mapped_pair", None
    return "default", "Invalid display_format (expected 'default' or 'mapped_pair')."


def _format_single_rows_for_display(
    rows: list[dict[str, Any]],
    display_format: str,
) -> list[dict[str, Any]]:
    """Format single-category reconciled rows for 'default' (independent columns) or 'mapped_pair' view."""
    if display_format == "default":
        sb_cells: list[dict[str, Any]] = []
        wf_cells: list[dict[str, Any]] = []
        for row in rows:
            sb_c = row.get("1sb")
            wf_c = row.get("wayfair")
            if isinstance(sb_c, dict):
                sb_cells.append({"id": sb_c["id"], "attribute": sb_c["attribute"], "status": sb_c["status"]})
            if isinstance(wf_c, dict):
                item: dict[str, Any] = {"id": wf_c["id"], "attribute": wf_c["attribute"], "status": wf_c["status"]}
                if wf_c["status"] == "mapped":
                    m_id = row.get("mapped_1sb_id") if row.get("is_mapped") else wf_c.get("mapped_to_id")
                    m_name = row.get("mapped_1sb") if row.get("is_mapped") else wf_c.get("mapped_to")
                    if m_id:
                        item["mapped_to_id"] = m_id
                        item["mapped_to"] = m_name
                wf_cells.append(item)

        out: list[dict[str, Any]] = []
        for idx in range(max(len(sb_cells), len(wf_cells))):
            out.append(
                {
                    "position": idx,
                    "1sb": sb_cells[idx] if idx < len(sb_cells) else None,
                    "wayfair": wf_cells[idx] if idx < len(wf_cells) else None,
                    "is_mapped": False,
                    "mapped_1sb_id": None,
                    "mapped_1sb": None,
                }
            )
        return compact_unmapped_columns(out)

    # display_format == "mapped_pair"
    if any(r.get("is_mapped") for r in rows):
        return compact_unmapped_columns(rows)

    sb_by_id: dict[str, dict[str, Any]] = {}
    for r in rows:
        sb_c = r.get("1sb")
        if isinstance(sb_c, dict):
            sb_by_id[sb_c["id"]] = sb_c

    grouped_wf: dict[str, list[dict[str, Any]]] = {}
    group_order: list[str] = []
    normal_sb: list[dict[str, Any]] = []
    rejected_sb: list[dict[str, Any]] = []
    normal_wf: list[dict[str, Any]] = []
    rejected_wf: list[dict[str, Any]] = []

    for r in rows:
        wf_c = r.get("wayfair")
        if isinstance(wf_c, dict):
            if wf_c.get("status") == "mapped" and wf_c.get("mapped_to_id") and str(wf_c["mapped_to_id"]) in sb_by_id:
                sid = str(wf_c["mapped_to_id"])
                if sid not in grouped_wf:
                    grouped_wf[sid] = []
                    group_order.append(sid)
                grouped_wf[sid].append({"id": wf_c["id"], "attribute": wf_c["attribute"], "status": "mapped"})
            elif wf_c.get("status") == "rejected":
                rejected_wf.append({"id": wf_c["id"], "attribute": wf_c["attribute"], "status": "rejected"})
            else:
                normal_wf.append({"id": wf_c["id"], "attribute": wf_c["attribute"], "status": "normal"})

    mapped_sb_set = set(group_order)
    for r in rows:
        sb_c = r.get("1sb")
        if isinstance(sb_c, dict):
            if sb_c["id"] in mapped_sb_set:
                continue
            if sb_c.get("status") == "rejected":
                rejected_sb.append({"id": sb_c["id"], "attribute": sb_c["attribute"], "status": "rejected"})
            else:
                normal_sb.append({"id": sb_c["id"], "attribute": sb_c["attribute"], "status": "normal"})

    formatted: list[dict[str, Any]] = []
    for sid in group_order:
        s_name = sb_by_id[sid]["attribute"]
        for idx_in_grp, wf_item in enumerate(grouped_wf[sid]):
            formatted.append(
                {
                    "position": len(formatted),
                    "1sb": {"id": sid, "attribute": s_name, "status": "mapped"} if idx_in_grp == 0 else None,
                    "wayfair": wf_item,
                    "is_mapped": True,
                    "mapped_1sb_id": sid,
                    "mapped_1sb": s_name,
                }
            )

    all_unmapped_sb = normal_sb + rejected_sb
    all_unmapped_wf = normal_wf + rejected_wf
    for idx in range(max(len(all_unmapped_sb), len(all_unmapped_wf))):
        formatted.append(
            {
                "position": len(formatted),
                "1sb": all_unmapped_sb[idx] if idx < len(all_unmapped_sb) else None,
                "wayfair": all_unmapped_wf[idx] if idx < len(all_unmapped_wf) else None,
                "is_mapped": False,
                "mapped_1sb_id": None,
                "mapped_1sb": None,
            }
        )
    return compact_unmapped_columns(formatted)


def _combine_wayfair_metadata(
    selected_wf_ids: list[str],
    wf_data: dict[str, Any],
) -> tuple[list[str], dict[str, Any]]:
    """Combine unique Wayfair attributes (by ID) and options across selected Wayfair category IDs."""
    ordered_ids: list[str] = []
    combined: dict[str, Any] = {}
    option_lookup: dict[str, dict[str, dict[str, Any]]] = {}

    for wf_cat_id in selected_wf_ids:
        wf_info = wf_data[wf_cat_id]
        wf_cat_name = wf_info["category_name"]
        for attr in wf_info.get("attributes", []):
            wf_attr_id = attr["id"]
            if wf_attr_id not in combined:
                ordered_ids.append(wf_attr_id)
                combined[wf_attr_id] = {
                    "id": wf_attr_id,
                    "name": attr["name"],
                    "attribute": attr.get("attribute", attr["name"]),
                    "sub_attribute": attr.get("sub_attribute", ""),
                    "sections": [],
                    "filter_ids": [],
                    "attribute_ids": [],
                    "source_category_ids": [],
                    "source_categories": [],
                    "options": [],
                    "options_count": 0,
                }
                option_lookup[wf_attr_id] = {}

            entry = combined[wf_attr_id]
            if wf_cat_id not in entry["source_category_ids"]:
                entry["source_category_ids"].append(wf_cat_id)
                entry["source_categories"].append(wf_cat_name)

            for sec in attr.get("sections", []):
                if sec not in entry["sections"]:
                    entry["sections"].append(sec)
            for fid in attr.get("filter_ids", []):
                if fid not in entry["filter_ids"]:
                    entry["filter_ids"].append(fid)
            for aid in attr.get("attribute_ids", []):
                if aid not in entry["attribute_ids"]:
                    entry["attribute_ids"].append(aid)

            raw_options = attr.get("options")
            if not isinstance(raw_options, list):
                raw_options = [
                    {"id": v, "value": v, "section": (attr.get("sections") or ["Options"])[0]}
                    for v in attr.get("options_sample", [])
                ]

            opt_map = option_lookup[wf_attr_id]
            for opt in raw_options:
                if isinstance(opt, dict):
                    opt_id = str(opt.get("id") or opt.get("value") or "")
                    val = str(opt.get("value") or "")
                    sec = opt.get("section", "")
                    attr_id_val = opt.get("attribute_id")
                    filter_id_val = opt.get("filter_id", "")
                else:
                    opt_id = str(opt)
                    val = str(opt)
                    sec = ""
                    attr_id_val = None
                    filter_id_val = ""
                if not opt_id or not val:
                    continue
                if opt_id not in opt_map:
                    new_opt = {
                        "id": opt_id,
                        "value": val,
                        "section": sec,
                        "attribute_id": attr_id_val,
                        "filter_id": filter_id_val,
                        "category_ids": [wf_cat_id],
                        "categories": [wf_cat_name],
                    }
                    opt_map[opt_id] = new_opt
                    entry["options"].append(new_opt)
                else:
                    if wf_cat_id not in opt_map[opt_id]["category_ids"]:
                        opt_map[opt_id]["category_ids"].append(wf_cat_id)
                        opt_map[opt_id]["categories"].append(wf_cat_name)

    for entry in combined.values():
        entry["options_count"] = len(entry["options"])

    return ordered_ids, combined


def _build_combined_rows(
    sb_cat_id: str,
    selected_wf_ids: list[str],
    sb_attrs: list[dict[str, Any]],
    wf_attr_ids: list[str],
    wf_meta: dict[str, Any],
    decisions: dict[str, Any],
    display_format: str = "mapped_pair",
) -> tuple[list[dict[str, Any]], bool, str | None]:
    """Assemble combined 1-to-Many rows across multiple selected Wayfair category IDs."""
    global_sb_ids, global_wf_ids = _get_global_rejection_sets(decisions)
    saved_mappings = decisions.get("mappings", {})
    sb_id_to_name = {a["id"]: a["name"] for a in sb_attrs}
    sb_ids = [a["id"] for a in sb_attrs]
    sb_id_set = set(sb_ids)

    per_wf_sb_state: dict[str, list[dict[str, Any]]] = {sid: [] for sid in sb_ids}
    per_wf_wf_state: dict[str, list[dict[str, Any]]] = {wid: [] for wid in wf_attr_ids}
    saved_dates: list[str] = []
    any_saved = False

    for wf_cat_id in selected_wf_ids:
        saved = saved_mappings.get(_pair_key(sb_cat_id, wf_cat_id))
        if not saved:
            continue
        any_saved = True
        if saved.get("updated_at"):
            saved_dates.append(saved["updated_at"])

        for rec in saved.get("1sb_attributes", []):
            a_id = str(rec.get("id", ""))
            if a_id in per_wf_sb_state:
                per_wf_sb_state[a_id].append(
                    {
                        "wf_id": wf_cat_id,
                        "status": rec.get("status", "normal"),
                        "mapped_to_ids": rec.get("mapped_to_ids"),
                        "position": rec.get("position", 0),
                    }
                )
        for rec in saved.get("wayfair_attributes", []):
            w_id = str(rec.get("id", ""))
            if w_id in per_wf_wf_state:
                per_wf_wf_state[w_id].append(
                    {
                        "wf_id": wf_cat_id,
                        "status": rec.get("status", "normal"),
                        "mapped_to_id": str(rec["mapped_to_id"]) if rec.get("mapped_to_id") is not None else None,
                        "position": rec.get("position", 0),
                    }
                )

    if not any_saved:
        return _build_default_rows(sb_attrs, wf_attr_ids, wf_meta, global_sb_ids, global_wf_ids), False, None

    wf_mapped_target: dict[str, str] = {}
    for w_id in wf_attr_ids:
        owners = wf_meta[w_id]["source_category_ids"]
        recs = {r["wf_id"]: r for r in per_wf_wf_state.get(w_id, [])}
        if len(recs) == len(owners) and all(r["status"] == "mapped" and r["mapped_to_id"] for r in recs.values()):
            targets = {r["mapped_to_id"] for r in recs.values()}
            if len(targets) == 1:
                target_sb_id = next(iter(targets))
                if target_sb_id in sb_id_set:
                    wf_mapped_target[w_id] = target_sb_id

    sb_to_wf_candidates: dict[str, list[str]] = {}
    for w_id, sb_id in wf_mapped_target.items():
        sb_to_wf_candidates.setdefault(sb_id, []).append(w_id)

    confirmed_groups: list[tuple[str, list[str], float]] = []
    used_sb: set[str] = set()
    used_wf: set[str] = set()

    for sb_id, w_candidates in sb_to_wf_candidates.items():
        if not w_candidates:
            continue
        sb_recs = per_wf_sb_state.get(sb_id, [])
        w_cand_set = set(w_candidates)
        other_targets: set[str] = set()
        for r in sb_recs:
            if r["status"] == "mapped" and r["mapped_to_ids"]:
                mt = r["mapped_to_ids"]
                if isinstance(mt, list):
                    other_targets.update(str(x) for x in mt if x is not None)
                else:
                    other_targets.add(str(mt))
        if other_targets and not other_targets.issubset(w_cand_set):
            continue

        sorted_w = sorted(
            w_candidates,
            key=lambda wid: (sum(r["position"] for r in per_wf_wf_state[wid]) / len(per_wf_wf_state[wid]))
            if per_wf_wf_state.get(wid) else 0.0,
        )
        first_w = sorted_w[0]
        first_pos_list = [r["position"] for r in per_wf_wf_state.get(first_w, [])]
        avg_pos = sum(first_pos_list) / len(first_pos_list) if first_pos_list else 0.0
        confirmed_groups.append((sb_id, sorted_w, avg_pos))
        used_sb.add(sb_id)
        for wid in sorted_w:
            used_wf.add(wid)

    confirmed_groups.sort(key=lambda t: t[2])

    if display_format == "default":
        sb_ordered: list[tuple[str, str, float, int]] = []
        for idx, sb_id in enumerate(sb_ids):
            recs = per_wf_sb_state.get(sb_id, [])
            avg_pos = (sum(r["position"] for r in recs) / len(recs)) if recs else float(idx)
            if sb_id in used_sb:
                st = "mapped"
            elif recs:
                all_saved_rejected = all(r["status"] == "rejected" for r in recs)
                st = "rejected" if (all_saved_rejected and (len(recs) == len(selected_wf_ids) or sb_id in global_sb_ids)) else "normal"
            else:
                st = "rejected" if sb_id in global_sb_ids else "normal"
            sb_ordered.append((sb_id, st, avg_pos, idx))

        wf_ordered: list[tuple[str, str, str | None, float, int]] = []
        for idx, w_id in enumerate(wf_attr_ids):
            owners = wf_meta[w_id]["source_category_ids"]
            recs = per_wf_wf_state.get(w_id, [])
            avg_pos = (sum(r["position"] for r in recs) / len(recs)) if recs else float(idx)
            if w_id in used_wf:
                st = "mapped"
                target_id: str | None = wf_mapped_target[w_id]
            elif recs:
                all_saved_rejected = all(r["status"] == "rejected" for r in recs)
                st = "rejected" if (all_saved_rejected and (len(recs) == len(owners) or w_id in global_wf_ids)) else "normal"
                target_id = None
            else:
                st = "rejected" if w_id in global_wf_ids else "normal"
                target_id = None
            wf_ordered.append((w_id, st, target_id, avg_pos, idx))

        sb_ordered.sort(key=lambda t: (t[2], t[3]))
        wf_ordered.sort(key=lambda t: (t[3], t[4]))

        rows_def: list[dict[str, Any]] = []
        for idx_d in range(max(len(sb_ordered), len(wf_ordered))):
            s_cell = (
                {"id": sb_ordered[idx_d][0], "attribute": sb_id_to_name[sb_ordered[idx_d][0]], "status": sb_ordered[idx_d][1]}
                if idx_d < len(sb_ordered) else None
            )
            if idx_d < len(wf_ordered):
                w_id, w_st, w_tid, _, _ = wf_ordered[idx_d]
                w_cell: dict[str, Any] | None = {"id": w_id, "attribute": wf_meta[w_id]["name"], "status": w_st}
                if w_st == "mapped" and w_tid:
                    w_cell["mapped_to_id"] = w_tid
                    w_cell["mapped_to"] = sb_id_to_name[w_tid]
            else:
                w_cell = None
            rows_def.append(
                {
                    "position": idx_d,
                    "1sb": s_cell,
                    "wayfair": w_cell,
                    "is_mapped": False,
                    "mapped_1sb_id": None,
                    "mapped_1sb": None,
                }
            )
        rows_def = compact_unmapped_columns(rows_def)
        latest_update = max(saved_dates) if saved_dates else None
        return rows_def, True, latest_update

    normal_sb: list[tuple[str, float]] = []
    rejected_sb: list[tuple[str, float]] = []
    for idx, sb_id in enumerate(sb_ids):
        if sb_id in used_sb:
            continue
        recs = per_wf_sb_state.get(sb_id, [])
        avg_pos = (sum(r["position"] for r in recs) / len(recs)) if recs else float(idx)
        if recs:
            is_rej = all(r["status"] == "rejected" for r in recs) and (
                len(recs) == len(selected_wf_ids) or sb_id in global_sb_ids
            )
        else:
            is_rej = sb_id in global_sb_ids
        if is_rej:
            rejected_sb.append((sb_id, avg_pos))
        else:
            normal_sb.append((sb_id, avg_pos))

    normal_wf: list[tuple[str, float]] = []
    rejected_wf: list[tuple[str, float]] = []
    for idx, w_id in enumerate(wf_attr_ids):
        if w_id in used_wf:
            continue
        owners = wf_meta[w_id]["source_category_ids"]
        recs = per_wf_wf_state.get(w_id, [])
        avg_pos = (sum(r["position"] for r in recs) / len(recs)) if recs else float(idx)
        if recs:
            is_rej = all(r["status"] == "rejected" for r in recs) and (
                len(recs) == len(owners) or w_id in global_wf_ids
            )
        else:
            is_rej = w_id in global_wf_ids
        if is_rej:
            rejected_wf.append((w_id, avg_pos))
        else:
            normal_wf.append((w_id, avg_pos))

    normal_sb.sort(key=lambda t: t[1])
    normal_wf.sort(key=lambda t: t[1])
    rejected_sb.sort(key=lambda t: t[1])
    rejected_wf.sort(key=lambda t: t[1])

    rows: list[dict[str, Any]] = []
    for s_id, w_list, _ in confirmed_groups:
        s_name = sb_id_to_name[s_id]
        for idx_in_grp, w_id in enumerate(w_list):
            w_name = wf_meta[w_id]["name"]
            rows.append(
                {
                    "position": len(rows),
                    "1sb": {"id": s_id, "attribute": s_name, "status": "mapped"} if idx_in_grp == 0 else None,
                    "wayfair": {"id": w_id, "attribute": w_name, "status": "mapped"},
                    "is_mapped": True,
                    "mapped_1sb_id": s_id,
                    "mapped_1sb": s_name,
                }
            )

    for idx_n in range(max(len(normal_sb), len(normal_wf))):
        s_cell = (
            {"id": normal_sb[idx_n][0], "attribute": sb_id_to_name[normal_sb[idx_n][0]], "status": "normal"}
            if idx_n < len(normal_sb) else None
        )
        w_cell = (
            {"id": normal_wf[idx_n][0], "attribute": wf_meta[normal_wf[idx_n][0]]["name"], "status": "normal"}
            if idx_n < len(normal_wf) else None
        )
        rows.append(
            {
                "position": len(rows),
                "1sb": s_cell,
                "wayfair": w_cell,
                "is_mapped": False,
                "mapped_1sb_id": None,
                "mapped_1sb": None,
            }
        )

    for s_id, _ in rejected_sb:
        cell = {"id": s_id, "attribute": sb_id_to_name[s_id], "status": "rejected"}
        last_idx = max((i for i, r in enumerate(rows) if r["1sb"] is not None), default=-1)
        if last_idx + 1 < len(rows) and rows[last_idx + 1]["1sb"] is None and not rows[last_idx + 1]["is_mapped"]:
            rows[last_idx + 1]["1sb"] = cell
        else:
            rows.append(
                {"position": len(rows), "1sb": cell, "wayfair": None, "is_mapped": False, "mapped_1sb_id": None, "mapped_1sb": None}
            )

    for w_id, _ in rejected_wf:
        cell = {"id": w_id, "attribute": wf_meta[w_id]["name"], "status": "rejected"}
        last_idx = max((i for i, r in enumerate(rows) if r["wayfair"] is not None), default=-1)
        if last_idx + 1 < len(rows) and rows[last_idx + 1]["wayfair"] is None and not rows[last_idx + 1]["is_mapped"]:
            rows[last_idx + 1]["wayfair"] = cell
        else:
            rows.append(
                {"position": len(rows), "1sb": None, "wayfair": cell, "is_mapped": False, "mapped_1sb_id": None, "mapped_1sb": None}
            )

    rows = compact_unmapped_columns(rows)

    latest_update = max(saved_dates) if saved_dates else None
    return rows, True, latest_update


def _get_owner_pairs_for_wf_ids(
    dedup_wf_ids: list[str],
    sb_data: dict[str, Any],
    wf_data: dict[str, Any],
    cat_map: dict[str, Any],
) -> tuple[list[tuple[str, str]], dict[str, list[tuple[str, str]]]]:
    """Return (all_owner_pairs, wf_cat_to_sb_pairs) across selected Wayfair category IDs."""
    dedup_set = set(dedup_wf_ids)
    wf_cat_to_pairs: dict[str, list[tuple[str, str]]] = {}
    all_pairs: list[tuple[str, str]] = []
    seen_pairs: set[tuple[str, str]] = set()

    for sb_cat_id in sorted(cat_map.keys()):
        sb_info = sb_data.get(sb_cat_id)
        if not sb_info or not sb_info.get("attributes"):
            continue
        for wf in cat_map[sb_cat_id].get("wayfair_categories", []):
            wf_cat_id = str(wf.get("category_id", ""))
            if wf_cat_id not in dedup_set or wf_cat_id not in wf_data:
                continue
            pair = (sb_cat_id, wf_cat_id)
            if pair not in seen_pairs:
                seen_pairs.add(pair)
                all_pairs.append(pair)
                wf_cat_to_pairs.setdefault(wf_cat_id, []).append(pair)

    return all_pairs, wf_cat_to_pairs


def _build_all_categories_rows(
    dedup_wf_ids: list[str],
    sb_attrs: list[dict[str, Any]],
    wf_attr_ids: list[str],
    wf_meta: dict[str, Any],
    sb_data: dict[str, Any],
    wf_data: dict[str, Any],
    cat_map: dict[str, Any],
    decisions: dict[str, Any],
    display_format: str = "default",
) -> tuple[list[dict[str, Any]], bool, str | None]:
    """Assemble deduplicated rows across All Categories (all 1SB attributes and selected mapped Wayfair categories)."""
    global_sb_ids, global_wf_ids = _get_global_rejection_sets(decisions)
    saved_mappings = decisions.get("mappings", {})
    sb_id_to_name = {a["id"]: a["name"] for a in sb_attrs}
    sb_ids = [a["id"] for a in sb_attrs]
    sb_id_set = set(sb_ids)

    all_pairs, wf_cat_to_pairs = _get_owner_pairs_for_wf_ids(dedup_wf_ids, sb_data, wf_data, cat_map)
    if not all_pairs:
        return _build_default_rows(sb_attrs, wf_attr_ids, wf_meta, global_sb_ids, global_wf_ids), False, None

    pair_sb_map: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    pair_wf_map: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    saved_dates: list[str] = []

    for pair in all_pairs:
        saved = saved_mappings.get(_pair_key(pair[0], pair[1]))
        if not saved:
            continue
        if isinstance(saved.get("updated_at"), str):
            saved_dates.append(saved["updated_at"])
        pair_sb_map[pair] = {
            str(r["id"]): r for r in saved.get("1sb_attributes", []) if isinstance(r, dict) and r.get("id") is not None
        }
        pair_wf_map[pair] = {
            str(r["id"]): r for r in saved.get("wayfair_attributes", []) if isinstance(r, dict) and r.get("id") is not None
        }

    wf_mapped_target: dict[str, str] = {}
    wf_rejected_set: set[str] = set()
    wf_avg_pos: dict[str, float] = {}

    for idx_w, w_id in enumerate(wf_attr_ids):
        owner_wf_cats = wf_meta[w_id]["source_category_ids"]
        owner_pairs: list[tuple[str, str]] = []
        for wc in owner_wf_cats:
            owner_pairs.extend(wf_cat_to_pairs.get(wc, ()))

        positions: list[float] = []
        mapped_targets: list[str | None] = []
        all_rejected = bool(owner_pairs)

        for pair in owner_pairs:
            w_rec = pair_wf_map.get(pair, {}).get(w_id)
            if w_rec:
                positions.append(float(w_rec.get("position", idx_w)))
                st = w_rec.get("status", "normal")
                if st == "mapped" and w_rec.get("mapped_to_id"):
                    mapped_targets.append(str(w_rec["mapped_to_id"]))
                else:
                    mapped_targets.append(None)
                if st != "rejected":
                    all_rejected = False
            else:
                mapped_targets.append(None)
                if w_id not in global_wf_ids:
                    all_rejected = False

        wf_avg_pos[w_id] = (sum(positions) / len(positions)) if positions else float(idx_w)
        if owner_pairs and len(mapped_targets) == len(owner_pairs) and all(t is not None for t in mapped_targets):
            uniq_t = set(mapped_targets)
            if len(uniq_t) == 1:
                t_sb = next(iter(uniq_t))
                if t_sb in sb_id_set:
                    wf_mapped_target[w_id] = t_sb
                    continue
        if all_rejected:
            wf_rejected_set.add(w_id)

    used_sb = set(wf_mapped_target.values())
    sb_rejected_set: set[str] = set()
    sb_avg_pos: dict[str, float] = {}

    for idx_s, s_id in enumerate(sb_ids):
        positions_s: list[float] = []
        all_rej_s = bool(all_pairs)
        for pair in all_pairs:
            s_rec = pair_sb_map.get(pair, {}).get(s_id)
            if s_rec:
                positions_s.append(float(s_rec.get("position", idx_s)))
                if s_rec.get("status") != "rejected":
                    all_rej_s = False
            else:
                if s_id not in global_sb_ids:
                    all_rej_s = False
        sb_avg_pos[s_id] = (sum(positions_s) / len(positions_s)) if positions_s else float(idx_s)
        if s_id not in used_sb and all_rej_s:
            sb_rejected_set.add(s_id)

    if display_format == "default":
        sb_ordered = []
        for idx_s, s_id in enumerate(sb_ids):
            st = "mapped" if s_id in used_sb else ("rejected" if s_id in sb_rejected_set else "normal")
            sb_ordered.append((s_id, st, sb_avg_pos[s_id], idx_s))

        wf_ordered = []
        for idx_w, w_id in enumerate(wf_attr_ids):
            if w_id in wf_mapped_target:
                st = "mapped"
                tid: str | None = wf_mapped_target[w_id]
            elif w_id in wf_rejected_set:
                st = "rejected"
                tid = None
            else:
                st = "normal"
                tid = None
            wf_ordered.append((w_id, st, tid, wf_avg_pos[w_id], idx_w))

        sb_ordered.sort(key=lambda t: (t[2], t[3]))
        wf_ordered.sort(key=lambda t: (t[3], t[4]))

        rows_def: list[dict[str, Any]] = []
        for i in range(max(len(sb_ordered), len(wf_ordered))):
            s_cell = (
                {"id": sb_ordered[i][0], "attribute": sb_id_to_name[sb_ordered[i][0]], "status": sb_ordered[i][1]}
                if i < len(sb_ordered) else None
            )
            if i < len(wf_ordered):
                w_id, w_st, w_tid, _, _ = wf_ordered[i]
                w_cell: dict[str, Any] | None = {"id": w_id, "attribute": wf_meta[w_id]["name"], "status": w_st}
                if w_st == "mapped" and w_tid:
                    w_cell["mapped_to_id"] = w_tid
                    w_cell["mapped_to"] = sb_id_to_name[w_tid]
            else:
                w_cell = None
            rows_def.append(
                {"position": i, "1sb": s_cell, "wayfair": w_cell, "is_mapped": False, "mapped_1sb_id": None, "mapped_1sb": None}
            )
        rows_def = compact_unmapped_columns(rows_def)
        has_any_saved = bool(saved_dates) or bool(global_sb_ids) or bool(global_wf_ids)
        latest_update = max(saved_dates) if saved_dates else (decisions.get("updated_at") if has_any_saved else None)
        return rows_def, has_any_saved, latest_update

    # display_format == "mapped_pair"
    sb_to_wf: dict[str, list[str]] = {}
    for w_id, s_id in wf_mapped_target.items():
        sb_to_wf.setdefault(s_id, []).append(w_id)

    confirmed_groups: list[tuple[str, list[str], float]] = []
    for s_id, w_list in sb_to_wf.items():
        sorted_w = sorted(w_list, key=lambda wid: wf_avg_pos.get(wid, 0.0))
        confirmed_groups.append((s_id, sorted_w, wf_avg_pos.get(sorted_w[0], 0.0)))
    confirmed_groups.sort(key=lambda t: t[2])

    normal_sb = sorted([(s_id, sb_avg_pos[s_id]) for s_id in sb_ids if s_id not in used_sb and s_id not in sb_rejected_set], key=lambda t: t[1])
    rejected_sb = sorted([(s_id, sb_avg_pos[s_id]) for s_id in sb_ids if s_id not in used_sb and s_id in sb_rejected_set], key=lambda t: t[1])
    normal_wf = sorted([(w_id, wf_avg_pos[w_id]) for w_id in wf_attr_ids if w_id not in wf_mapped_target and w_id not in wf_rejected_set], key=lambda t: t[1])
    rejected_wf = sorted([(w_id, wf_avg_pos[w_id]) for w_id in wf_attr_ids if w_id not in wf_mapped_target and w_id in wf_rejected_set], key=lambda t: t[1])

    rows: list[dict[str, Any]] = []
    for s_id, w_list, _ in confirmed_groups:
        s_name = sb_id_to_name[s_id]
        for idx_in_grp, w_id in enumerate(w_list):
            rows.append(
                {
                    "position": len(rows),
                    "1sb": {"id": s_id, "attribute": s_name, "status": "mapped"} if idx_in_grp == 0 else None,
                    "wayfair": {"id": w_id, "attribute": wf_meta[w_id]["name"], "status": "mapped"},
                    "is_mapped": True,
                    "mapped_1sb_id": s_id,
                    "mapped_1sb": s_name,
                }
            )
    for i in range(max(len(normal_sb), len(normal_wf))):
        s_c = {"id": normal_sb[i][0], "attribute": sb_id_to_name[normal_sb[i][0]], "status": "normal"} if i < len(normal_sb) else None
        w_c = {"id": normal_wf[i][0], "attribute": wf_meta[normal_wf[i][0]]["name"], "status": "normal"} if i < len(normal_wf) else None
        rows.append({"position": len(rows), "1sb": s_c, "wayfair": w_c, "is_mapped": False, "mapped_1sb_id": None, "mapped_1sb": None})

    for s_id, _ in rejected_sb:
        rows.append({"position": len(rows), "1sb": {"id": s_id, "attribute": sb_id_to_name[s_id], "status": "rejected"}, "wayfair": None, "is_mapped": False, "mapped_1sb_id": None, "mapped_1sb": None})
    for w_id, _ in rejected_wf:
        rows.append({"position": len(rows), "1sb": None, "wayfair": {"id": w_id, "attribute": wf_meta[w_id]["name"], "status": "rejected"}, "is_mapped": False, "mapped_1sb_id": None, "mapped_1sb": None})

    rows = compact_unmapped_columns(rows)
    has_any_saved = bool(saved_dates) or bool(global_sb_ids) or bool(global_wf_ids)
    latest_update = max(saved_dates) if saved_dates else (decisions.get("updated_at") if has_any_saved else None)
    return rows, has_any_saved, latest_update


@app.route("/api/mapping-data", methods=["GET"])
def get_mapping_data() -> tuple[Response, int] | Response:
    """Return ID-keyed attributes and row layout for a 1SB category ID and selected Wayfair category IDs."""
    raw_sb_id = (request.args.get("sb_category_id") or "").strip()
    raw_sb_name = (request.args.get("sb_category") or "").strip()
    wf_id_args = [w.strip() for w in request.args.getlist("wf_category_id") if w.strip()]
    wf_name_args = [w.strip() for w in request.args.getlist("wf_category") if w.strip()]

    if not raw_sb_id and not raw_sb_name:
        return jsonify({"error": "Missing sb_category_id parameter."}), 400

    with _DATA_LOCK:
        sb_data, wf_data, cat_map, decisions, _ = _load_datasets(auto_sync=True)

    sb_cat_id = _resolve_sb_category_id(raw_sb_id, raw_sb_name, sb_data, cat_map)
    if not sb_cat_id:
        return jsonify({"error": "Unknown or unmapped 1SB category."}), 404

    sb_info = (
        _build_all_categories_sb_info(sb_data, cat_map, wf_data)
        if sb_cat_id == ALL_CATEGORIES_ID
        else sb_data.get(sb_cat_id)
    )
    if not sb_info or not sb_info.get("attributes"):
        return jsonify({"error": "Unknown or unmapped 1SB category."}), 404
    available_pts = _collect_pattern_types(sb_data)
    active_pts, pt_err = _resolve_pattern_types(request.args.get("pattern_types"), available_pts)
    if pt_err or active_pts is None:
        return jsonify({"error": pt_err or "Invalid pattern_types."}), 400
    active_pt_set = set(active_pts)

    link_filter, link_err = _resolve_yes_no_filter(request.args.get("category_attribute_mapped"), "category_attribute_mapped")
    if link_err:
        return jsonify({"error": link_err}), 400

    layer_nav_filter, ln_err = _resolve_yes_no_filter(request.args.get("layer_navigation"), "layer_navigation")
    if ln_err:
        return jsonify({"error": ln_err}), 400

    sb_attrs = [
        a for a in sb_info.get("attributes", [])
        if _sb_attr_matches_global_filters(a, active_pt_set, link_filter, layer_nav_filter)
    ]
    sb_meta = {item["id"]: item for item in sb_attrs}

    mapped_wf_entries = _get_mapped_wf_entries(sb_cat_id, cat_map, wf_data)
    if not mapped_wf_entries:
        return jsonify({"error": "No mapped Wayfair categories available for this 1SB category."}), 404

    mapped_wf_ids = [str(w["category_id"]) for w in mapped_wf_entries]
    wf_id_set = set(mapped_wf_ids)
    wf_name_to_id = {wf_data[str(w["category_id"])]["category_name"]: str(w["category_id"]) for w in mapped_wf_entries}

    if wf_id_args:
        requested_wf_ids = wf_id_args
    elif wf_name_args:
        requested_wf_ids = []
        for wn in wf_name_args:
            if wn not in wf_name_to_id:
                return jsonify({"error": "Selected Wayfair category is not mapped to this 1SB category."}), 404
            requested_wf_ids.append(wf_name_to_id[wn])
    else:
        requested_wf_ids = list(mapped_wf_ids)

    dedup_wf_ids: list[str] = []
    for wid in requested_wf_ids:
        if wid not in wf_id_set:
            return jsonify({"error": "Selected Wayfair category ID is not mapped to this 1SB category."}), 404
        if wid not in dedup_wf_ids:
            dedup_wf_ids.append(wid)

    wf_attr_ids, wf_meta = _combine_wayfair_metadata(dedup_wf_ids, wf_data)

    display_format, df_err = _resolve_display_format(request.args.get("display_format"))
    if df_err:
        return jsonify({"error": df_err}), 400

    global_sb_ids, global_wf_ids = _get_global_rejection_sets(decisions)

    if sb_cat_id == ALL_CATEGORIES_ID:
        wf_url = ""
        rows, is_saved, updated_at = _build_all_categories_rows(
            dedup_wf_ids,
            sb_attrs,
            wf_attr_ids,
            wf_meta,
            sb_data,
            wf_data,
            cat_map,
            decisions,
            display_format=display_format,
        )
    elif len(dedup_wf_ids) == 1:
        wf_cat_id = dedup_wf_ids[0]
        wf_url = wf_data[wf_cat_id].get("category_url", "")
        saved_entry = decisions.get("mappings", {}).get(_pair_key(sb_cat_id, wf_cat_id))
        if saved_entry and isinstance(saved_entry.get("rows"), list):
            rows, _ = reconcile_saved_rows(
                saved_entry["rows"],
                sb_attrs,
                wf_data[wf_cat_id]["attributes"],
                global_sb_ids=global_sb_ids,
                global_wf_ids=global_wf_ids,
            )
            rows = _format_single_rows_for_display(rows, display_format)
            is_saved = True
            updated_at = saved_entry.get("updated_at")
        else:
            rows = _build_default_rows(sb_attrs, wf_attr_ids, wf_meta, global_sb_ids, global_wf_ids)
            is_saved = False
            updated_at = None
    else:
        wf_url = ""
        rows, is_saved, updated_at = _build_combined_rows(
            sb_cat_id,
            dedup_wf_ids,
            sb_attrs,
            wf_attr_ids,
            wf_meta,
            decisions,
            display_format=display_format,
        )

    return jsonify(
        {
            "sb_category_id": sb_cat_id,
            "sb_category": sb_info["category"],
            "sb_item_count": sb_info.get("item_count", 0),
            "wf_category_ids": dedup_wf_ids,
            "wf_categories": [wf_data[wid]["category_name"] for wid in dedup_wf_ids],
            "wf_category_id": dedup_wf_ids[0] if len(dedup_wf_ids) == 1 else "",
            "wf_category": wf_data[dedup_wf_ids[0]]["category_name"] if len(dedup_wf_ids) == 1 else "",
            "wf_url": wf_url,
            "mapped_wayfair_categories": [
                {"id": wid, "name": wf_data[wid]["category_name"]} for wid in mapped_wf_ids
            ],
            "sb_metadata": sb_meta,
            "wf_metadata": wf_meta,
            "selected_pattern_types": active_pts,
            "selected_category_attribute_mapped": link_filter or "",
            "selected_layer_navigation": layer_nav_filter or "",
            "display_format": display_format,
            "rows": rows,
            "is_saved": is_saved,
            "updated_at": updated_at,
        }
    )


def _validate_save_payload(
    payload: Any,
    sb_data: dict[str, Any],
    wf_data: dict[str, Any],
    cat_map: dict[str, Any],
) -> tuple[str | None, list[str] | None, list[dict[str, Any]] | None, dict[str, str] | None, set[str] | None, tuple[str | None, str | None] | None, str | None]:
    """Validate incoming ID-based save payload for single or combined Wayfair categories."""
    if not isinstance(payload, dict):
        return None, None, None, None, None, None, "Invalid JSON payload."

    raw_sb_id = str(payload.get("sb_category_id") or "").strip()
    raw_sb_name = str(payload.get("sb_category") or "").strip()
    raw_wf_ids = payload.get("wf_category_ids")
    raw_wf_names = payload.get("wf_categories")
    raw_rows = payload.get("rows")
    raw_pts = payload.get("pattern_types")
    raw_link_filter = payload.get("category_attribute_mapped")
    raw_layer_nav_filter = payload.get("layer_navigation")

    sb_cat_id = _resolve_sb_category_id(raw_sb_id, raw_sb_name, sb_data, cat_map)
    if not sb_cat_id:
        return None, None, None, None, None, None, "Unknown or unmapped 1SB category."
    sb_info_for_val = (
        _build_all_categories_sb_info(sb_data, cat_map, wf_data)
        if sb_cat_id == ALL_CATEGORIES_ID
        else sb_data.get(sb_cat_id)
    )
    if not sb_info_for_val or not sb_info_for_val.get("attributes"):
        return None, None, None, None, None, None, "Unknown or unmapped 1SB category."

    mapped_wf_entries = _get_mapped_wf_entries(sb_cat_id, cat_map, wf_data)
    mapped_wf_map = {str(w["category_id"]): w for w in mapped_wf_entries}
    wf_name_to_id = {wf_data[str(w["category_id"])]["category_name"]: str(w["category_id"]) for w in mapped_wf_entries}

    selected_wf_ids: list[str] = []
    if isinstance(raw_wf_ids, list) and raw_wf_ids:
        for wid in raw_wf_ids:
            s = str(wid).strip()
            if s not in mapped_wf_map:
                return None, None, None, None, None, None, "Wayfair category ID is not mapped to this 1SB category."
            if s not in selected_wf_ids:
                selected_wf_ids.append(s)
    elif isinstance(raw_wf_names, list) and raw_wf_names:
        for wn in raw_wf_names:
            s = str(wn).strip()
            if s not in wf_name_to_id:
                return None, None, None, None, None, None, "Wayfair category is not mapped to this 1SB category."
            wid = wf_name_to_id[s]
            if wid not in selected_wf_ids:
                selected_wf_ids.append(wid)
    else:
        return None, None, None, None, None, None, "Select at least one Wayfair category."

    if not isinstance(raw_rows, list) or len(raw_rows) > MAX_ROWS:
        return None, None, None, None, None, None, "Invalid rows list."

    available_pts = _collect_pattern_types(sb_data)
    if raw_pts is not None:
        active_pts, pt_err = _resolve_pattern_types(raw_pts, available_pts)
        if pt_err or active_pts is None:
            return None, None, None, None, None, None, pt_err or "Invalid pattern_types."
        active_pt_set = set(active_pts)
    else:
        active_pt_set = set(available_pts)

    link_filter, link_err = _resolve_yes_no_filter(raw_link_filter, "category_attribute_mapped")
    if link_err:
        return None, None, None, None, None, None, link_err

    layer_nav_filter, ln_err = _resolve_yes_no_filter(raw_layer_nav_filter, "layer_navigation")
    if ln_err:
        return None, None, None, None, None, None, ln_err

    sb_filtered = [
        a for a in sb_info_for_val["attributes"]
        if _sb_attr_matches_global_filters(a, active_pt_set, link_filter, layer_nav_filter)
    ]
    sb_id_to_name = {a["id"]: a["name"] for a in sb_filtered}
    sb_name_to_id = {a["name"]: a["id"] for a in sb_filtered}
    sb_valid_ids = set(sb_id_to_name.keys())

    wf_ordered_ids, wf_meta = _combine_wayfair_metadata(selected_wf_ids, wf_data)
    wf_id_to_name = {wid: wf_meta[wid]["name"] for wid in wf_ordered_ids}
    wf_name_to_id_attr = {wf_meta[wid]["name"]: wid for wid in wf_ordered_ids}
    wf_valid_ids = set(wf_ordered_ids)

    seen_sb_ids: set[str] = set()
    seen_wf_ids: set[str] = set()
    cleaned_rows: list[dict[str, Any]] = []

    for row in raw_rows:
        if not isinstance(row, dict):
            return None, None, None, None, None, None, "Invalid row structure."

        sb_raw = row.get("1sb")
        wf_raw = row.get("wayfair")

        sb_cell = None
        if sb_raw is not None:
            if not isinstance(sb_raw, dict):
                return None, None, None, None, None, None, "Invalid 1SB cell."
            cid = sb_raw.get("id")
            sb_id = str(cid).strip() if cid is not None else sb_name_to_id.get(str(sb_raw.get("attribute") or "").strip(), "")
            status = sb_raw.get("status")
            if sb_id not in sb_valid_ids:
                return None, None, None, None, None, None, "Unknown 1SB attribute ID in payload."
            if sb_id in seen_sb_ids:
                return None, None, None, None, None, None, "Duplicate 1SB attribute ID in payload."
            if status not in ALLOWED_STATUSES:
                return None, None, None, None, None, None, "Invalid 1SB attribute status."
            seen_sb_ids.add(sb_id)
            sb_cell = {"id": sb_id, "attribute": sb_id_to_name[sb_id], "status": status}

        wf_cell = None
        if wf_raw is not None:
            if not isinstance(wf_raw, dict):
                return None, None, None, None, None, None, "Invalid Wayfair cell."
            cid = wf_raw.get("id")
            wf_id = str(cid).strip() if cid is not None else wf_name_to_id_attr.get(str(wf_raw.get("attribute") or "").strip(), "")
            status = wf_raw.get("status")
            if wf_id not in wf_valid_ids:
                return None, None, None, None, None, None, "Unknown Wayfair attribute ID in payload."
            if wf_id in seen_wf_ids:
                return None, None, None, None, None, None, "Duplicate Wayfair attribute ID in payload."
            if status not in ALLOWED_STATUSES:
                return None, None, None, None, None, None, "Invalid Wayfair attribute status."
            seen_wf_ids.add(wf_id)
            wf_cell = {"id": wf_id, "attribute": wf_id_to_name[wf_id], "status": status}

        if sb_cell is None and wf_cell is None:
            continue

        is_mapped = bool(row.get("is_mapped", False))
        raw_mapped_sb_id = row.get("mapped_1sb_id")
        if is_mapped:
            if raw_mapped_sb_id is not None:
                mapped_1sb_id = str(raw_mapped_sb_id).strip()
            elif isinstance(row.get("mapped_1sb"), str) and row["mapped_1sb"] in sb_name_to_id:
                mapped_1sb_id = sb_name_to_id[row["mapped_1sb"]]
            elif sb_cell is not None:
                mapped_1sb_id = sb_cell["id"]
            else:
                mapped_1sb_id = ""

            if mapped_1sb_id not in sb_valid_ids:
                return None, None, None, None, None, None, "Mapped row must reference a valid 1SB attribute ID."
            if wf_cell is None or wf_cell["status"] != "mapped":
                return None, None, None, None, None, None, "Mapped row must contain a mapped Wayfair attribute."
            if sb_cell is not None and (sb_cell["id"] != mapped_1sb_id or sb_cell["status"] != "mapped"):
                return None, None, None, None, None, None, "Mapped row 1SB attribute must match mapped_1sb_id with status 'mapped'."
            mapped_1sb_name = sb_id_to_name[mapped_1sb_id]
        else:
            mapped_1sb_id = None
            mapped_1sb_name = None
            if wf_cell and wf_cell["status"] == "mapped":
                raw_to_id = wf_raw.get("mapped_to_id") if isinstance(wf_raw, dict) else None
                to_id = str(raw_to_id).strip() if raw_to_id is not None else ""
                if not to_id and isinstance(wf_raw, dict) and isinstance(wf_raw.get("mapped_to"), str):
                    to_id = sb_name_to_id.get(wf_raw["mapped_to"].strip(), "")
                if to_id not in sb_valid_ids:
                    return None, None, None, None, None, None, "Mapped Wayfair attribute must reference a valid 1SB attribute ID."
                wf_cell["mapped_to_id"] = to_id
                wf_cell["mapped_to"] = sb_id_to_name[to_id]

        cleaned_rows.append(
            {
                "position": len(cleaned_rows),
                "1sb": sb_cell,
                "wayfair": wf_cell,
                "is_mapped": is_mapped,
                "mapped_1sb_id": mapped_1sb_id,
                "mapped_1sb": mapped_1sb_name,
            }
        )

    if seen_sb_ids != sb_valid_ids:
        return None, None, None, None, None, None, "Payload is missing one or more 1SB attributes."
    if seen_wf_ids != wf_valid_ids:
        return None, None, None, None, None, None, "Payload is missing one or more Wayfair attributes."

    mapped_sb_ids_in_payload: set[str] = set()
    sb_status_by_id: dict[str, str] = {}
    for r in cleaned_rows:
        if r["1sb"]:
            sb_status_by_id[r["1sb"]["id"]] = r["1sb"]["status"]
        if r["is_mapped"] and r["mapped_1sb_id"]:
            mapped_sb_ids_in_payload.add(r["mapped_1sb_id"])
        elif r["wayfair"] and r["wayfair"]["status"] == "mapped" and r["wayfair"].get("mapped_to_id"):
            mapped_sb_ids_in_payload.add(str(r["wayfair"]["mapped_to_id"]))

    for sb_id in mapped_sb_ids_in_payload:
        if sb_status_by_id.get(sb_id) != "mapped":
            return None, None, None, None, None, None, "Mapped 1SB attribute must have status 'mapped'."
    for sb_id, st in sb_status_by_id.items():
        if st == "mapped" and sb_id not in mapped_sb_ids_in_payload:
            return None, None, None, None, None, None, "Mapped 1SB attribute has no mapped Wayfair attributes."

    cleaned_rows = compact_unmapped_columns(cleaned_rows)

    wf_urls = {
        wid: (mapped_wf_map[wid].get("url") or wf_data[wid].get("category_url", ""))
        for wid in selected_wf_ids
    }
    return sb_cat_id, selected_wf_ids, cleaned_rows, wf_urls, active_pt_set, (link_filter, layer_nav_filter), None


def _project_rows_for_wayfair_category(
    combined_rows: list[dict[str, Any]],
    wf_attr_id_set: set[str],
) -> list[dict[str, Any]]:
    """Project combined ID-based rows (including paired and Default-mode mappings) onto a single Wayfair category."""
    projected: list[dict[str, Any]] = []
    attached_sb_groups: set[str] = set()
    mapped_sb_seen: dict[str, str] = {}
    default_mapped_sb_in_proj: set[str] = set()

    for row in combined_rows:
        sb_cell = row.get("1sb")
        wf_cell = row.get("wayfair")

        has_wf = wf_cell is not None and wf_cell["id"] in wf_attr_id_set
        proj_wf = None
        if has_wf and wf_cell is not None:
            proj_wf = {"id": wf_cell["id"], "attribute": wf_cell["attribute"], "status": wf_cell["status"]}
            if not row.get("is_mapped") and wf_cell["status"] == "mapped" and wf_cell.get("mapped_to_id"):
                proj_wf["mapped_to_id"] = wf_cell["mapped_to_id"]
                proj_wf["mapped_to"] = wf_cell.get("mapped_to", "")
                default_mapped_sb_in_proj.add(str(wf_cell["mapped_to_id"]))

        if row.get("is_mapped"):
            m_sb_id = row.get("mapped_1sb_id") or (sb_cell["id"] if sb_cell else None)
            m_sb_name = row.get("mapped_1sb") or (sb_cell["attribute"] if sb_cell else None)
            if m_sb_id and m_sb_name and m_sb_id not in mapped_sb_seen:
                mapped_sb_seen[m_sb_id] = m_sb_name
            if has_wf and m_sb_id and m_sb_name:
                if m_sb_id not in attached_sb_groups:
                    attached_sb_groups.add(m_sb_id)
                    proj_sb = {"id": m_sb_id, "attribute": m_sb_name, "status": "mapped"}
                else:
                    proj_sb = None
                projected.append(
                    {
                        "position": len(projected),
                        "1sb": proj_sb,
                        "wayfair": proj_wf,
                        "is_mapped": True,
                        "mapped_1sb_id": m_sb_id,
                        "mapped_1sb": m_sb_name,
                    }
                )
            continue

        proj_sb = (
            {"id": sb_cell["id"], "attribute": sb_cell["attribute"], "status": sb_cell["status"]}
            if sb_cell is not None else None
        )
        if proj_sb is None and proj_wf is None:
            continue

        projected.append(
            {
                "position": len(projected),
                "1sb": proj_sb,
                "wayfair": proj_wf,
                "is_mapped": False,
                "mapped_1sb_id": None,
                "mapped_1sb": None,
            }
        )

    for r in projected:
        if not r.get("is_mapped") and r["1sb"] and r["1sb"]["status"] == "mapped":
            if r["1sb"]["id"] not in default_mapped_sb_in_proj:
                r["1sb"]["status"] = "normal"

    for m_sb_id, m_sb_name in mapped_sb_seen.items():
        if m_sb_id not in attached_sb_groups:
            projected.append(
                {
                    "position": len(projected),
                    "1sb": {"id": m_sb_id, "attribute": m_sb_name, "status": "normal"},
                    "wayfair": None,
                    "is_mapped": False,
                    "mapped_1sb_id": None,
                    "mapped_1sb": None,
                }
            )

    return compact_unmapped_columns(projected)


def _extract_state_maps_from_rows(
    rows: list[dict[str, Any]],
) -> tuple[dict[str, str], dict[str, str], dict[str, str | None]]:
    """Extract per-attribute status and target 1SB ID maps from row list."""
    sb_status: dict[str, str] = {}
    wf_status: dict[str, str] = {}
    wf_target: dict[str, str | None] = {}
    for r in rows:
        sc = r.get("1sb")
        if isinstance(sc, dict) and sc.get("id") is not None:
            sb_status[str(sc["id"])] = str(sc.get("status", "normal"))
        wc = r.get("wayfair")
        if isinstance(wc, dict) and wc.get("id") is not None:
            wid = str(wc["id"])
            st = str(wc.get("status", "normal"))
            wf_status[wid] = st
            if st == "mapped":
                tid = r.get("mapped_1sb_id") if r.get("is_mapped") else wc.get("mapped_to_id")
                wf_target[wid] = str(tid) if tid is not None else None
            else:
                wf_target[wid] = None
    return sb_status, wf_status, wf_target


def _save_all_categories_diff(
    sb_data: dict[str, Any],
    wf_data: dict[str, Any],
    cat_map: dict[str, Any],
    decisions: dict[str, Any],
    selected_wf_ids: list[str],
    cleaned_rows: list[dict[str, Any]],
    active_pt_set: set[str],
    link_filter: str | None,
    layer_nav_filter: str | None,
    now_iso: str,
) -> None:
    """Apply only changed statuses/mappings from All Categories view onto selected (1SB, Wayfair) pairs."""
    all_sb_info = _build_all_categories_sb_info(sb_data, cat_map, wf_data)
    filtered_sb_attrs = [
        a for a in all_sb_info["attributes"]
        if _sb_attr_matches_global_filters(a, active_pt_set, link_filter, layer_nav_filter)
    ]
    wf_attr_ids, wf_meta = _combine_wayfair_metadata(selected_wf_ids, wf_data)

    base_rows, _, _ = _build_all_categories_rows(
        selected_wf_ids,
        filtered_sb_attrs,
        wf_attr_ids,
        wf_meta,
        sb_data,
        wf_data,
        cat_map,
        decisions,
        display_format="default",
    )
    base_sb, base_wf, base_wf_target = _extract_state_maps_from_rows(base_rows)
    new_sb, new_wf, new_wf_target = _extract_state_maps_from_rows(cleaned_rows)

    newly_mapped_wf = {
        wid: new_wf_target[wid]
        for wid, st in new_wf.items()
        if st == "mapped" and new_wf_target.get(wid) and (base_wf.get(wid) != "mapped" or base_wf_target.get(wid) != new_wf_target.get(wid))
    }
    newly_unmapped_wf = {wid for wid, st in new_wf.items() if st == "normal" and base_wf.get(wid) == "mapped"}
    newly_rejected_wf = {wid for wid, st in new_wf.items() if st == "rejected" and base_wf.get(wid) != "rejected"}
    newly_unrejected_wf = {wid for wid, st in new_wf.items() if st == "normal" and base_wf.get(wid) == "rejected"}

    newly_unmapped_sb = {sid for sid, st in new_sb.items() if st == "normal" and base_sb.get(sid) == "mapped"}
    newly_rejected_sb = {sid for sid, st in new_sb.items() if st == "rejected" and base_sb.get(sid) != "rejected"}
    newly_unrejected_sb = {sid for sid, st in new_sb.items() if st == "normal" and base_sb.get(sid) == "rejected"}

    if not any((
        newly_mapped_wf, newly_unmapped_wf, newly_rejected_wf, newly_unrejected_wf,
        newly_unmapped_sb, newly_rejected_sb, newly_unrejected_sb,
    )):
        return

    global_sb_ids, global_wf_ids = _get_global_rejection_sets(decisions)
    mappings = decisions.setdefault("mappings", {})
    sb_name_lookup = {a["id"]: a["name"] for a in all_sb_info["attributes"]}
    all_pairs, _ = _get_owner_pairs_for_wf_ids(selected_wf_ids, sb_data, wf_data, cat_map)
    has_sb_diff = bool(newly_unmapped_sb or newly_rejected_sb or newly_unrejected_sb)
    wf_touch_ids = set(newly_mapped_wf) | newly_unmapped_wf | newly_rejected_wf | newly_unrejected_wf

    for sc, wc in all_pairs:
        sb_info = sb_data[sc]
        wf_info = wf_data[wc]
        wf_attrs = wf_info["attributes"]
        wf_id_set = {str(w["id"]) for w in wf_attrs}
        if not has_sb_diff and not (wf_id_set & wf_touch_ids):
            continue

        pair_key = _pair_key(sc, wc)
        saved_entry = mappings.get(pair_key)
        work_rows, use_paired = _open_pair_work_rows(
            saved_entry,
            sb_info["attributes"],
            wf_attrs,
            wc,
            wf_data,
            global_sb_ids,
            global_wf_ids,
        )

        sb_cells = {
            str(r["1sb"]["id"]): r["1sb"]
            for r in work_rows
            if isinstance(r.get("1sb"), dict) and r["1sb"].get("id") is not None
        }
        changed = False

        for r in work_rows:
            wc_cell = r.get("wayfair")
            if not isinstance(wc_cell, dict) or wc_cell.get("id") is None:
                continue
            wid = str(wc_cell["id"])
            if wid in newly_mapped_wf and wc_cell.get("status") == "normal":
                tid = newly_mapped_wf[wid]
                if tid and tid in sb_cells and sb_cells[tid].get("status") != "rejected":
                    wc_cell["status"] = "mapped"
                    wc_cell["mapped_to_id"] = tid
                    wc_cell["mapped_to"] = sb_name_lookup.get(tid, sb_cells[tid]["attribute"])
                    sb_cells[tid]["status"] = "mapped"
                    changed = True
            elif wid in newly_unmapped_wf and wc_cell.get("status") == "mapped":
                wc_cell["status"] = "normal"
                wc_cell.pop("mapped_to_id", None)
                wc_cell.pop("mapped_to", None)
                changed = True
            elif wid in newly_rejected_wf and wc_cell.get("status") == "normal":
                wc_cell["status"] = "rejected"
                changed = True
            elif wid in newly_unrejected_wf and wc_cell.get("status") == "rejected":
                wc_cell["status"] = "normal"
                changed = True

            if wc_cell.get("status") == "mapped" and str(wc_cell.get("mapped_to_id") or "") in newly_unmapped_sb:
                wc_cell["status"] = "normal"
                wc_cell.pop("mapped_to_id", None)
                wc_cell.pop("mapped_to", None)
                changed = True

        for sid in newly_rejected_sb:
            if sid in sb_cells and sb_cells[sid].get("status") == "normal":
                sb_cells[sid]["status"] = "rejected"
                changed = True
        for sid in newly_unrejected_sb:
            if sid in sb_cells and sb_cells[sid].get("status") == "rejected":
                sb_cells[sid]["status"] = "normal"
                changed = True

        still_mapped_sb = {
            str(r["wayfair"].get("mapped_to_id") or "")
            for r in work_rows
            if isinstance(r.get("wayfair"), dict) and r["wayfair"].get("status") == "mapped"
        }
        for sid, s_cell in sb_cells.items():
            if s_cell.get("status") == "mapped" and sid not in still_mapped_sb:
                s_cell["status"] = "normal"
                changed = True

        if not changed:
            continue

        final_rows = (
            _format_single_rows_for_display(work_rows, "mapped_pair")
            if use_paired
            else compact_unmapped_columns(work_rows)
        )
        wf_url = str((saved_entry or {}).get("wayfair_category_url") or wf_info.get("category_url", "") or "")
        mappings[pair_key] = build_saved_record(
            sb_category_id=sc,
            sb_category=sb_info["category"],
            wf_category_id=wc,
            wf_category=wf_info["category_name"],
            rows=final_rows,
            wf_category_url=wf_url,
            updated_at=now_iso,
        )


@app.route("/api/mapping-data", methods=["POST"])
def save_mapping_data() -> tuple[Response, int] | Response:
    """Persist validated ID-based mapping, rejection, and ordering decisions."""
    payload = request.get_json(silent=True)

    with _DATA_LOCK:
        sb_data, wf_data, cat_map, decisions, _ = _load_datasets(auto_sync=False)
        sb_cat_id, selected_wf_ids, cleaned_rows, wf_urls, active_pt_set, extra_filters, err = _validate_save_payload(
            payload, sb_data, wf_data, cat_map
        )
        if err or sb_cat_id is None or selected_wf_ids is None or cleaned_rows is None or wf_urls is None or active_pt_set is None:
            return jsonify({"error": err or "Validation failed."}), 400

        link_filter, layer_nav_filter = extra_filters if isinstance(extra_filters, tuple) else (None, None)
        now_iso = datetime.now(timezone.utc).isoformat()

        if sb_cat_id == ALL_CATEGORIES_ID:
            _save_all_categories_diff(
                sb_data,
                wf_data,
                cat_map,
                decisions,
                selected_wf_ids,
                cleaned_rows,
                active_pt_set,
                link_filter,
                layer_nav_filter,
                now_iso,
            )
            decisions["version"] = 2
            decisions["updated_at"] = now_iso
            atomic_write_json(DECISIONS_JSON_PATH, decisions)
            return jsonify(
                {
                    "success": True,
                    "updated_at": now_iso,
                    "rows": cleaned_rows,
                    "saved_category_ids": selected_wf_ids,
                }
            )

        sb_info = sb_data[sb_cat_id]
        sb_cat_name = sb_info["category"]
        all_sb_attrs = sb_info["attributes"]
        hidden_sb_attrs = [
            a for a in all_sb_attrs
            if not _sb_attr_matches_global_filters(a, active_pt_set, link_filter, layer_nav_filter)
        ]

        for wf_cat_id in selected_wf_ids:
            wf_info = wf_data[wf_cat_id]
            wf_cat_name = wf_info["category_name"]
            wf_attrs = wf_info["attributes"]
            wf_attr_id_set = {a["id"] for a in wf_attrs}
            proj_rows = _project_rows_for_wayfair_category(cleaned_rows, wf_attr_id_set)

            if hidden_sb_attrs:
                global_sb_ids, global_wf_ids = _get_global_rejection_sets(decisions)
                existing = decisions["mappings"].get(_pair_key(sb_cat_id, wf_cat_id), {})
                existing_sb_status = {
                    str(rec.get("id")): rec.get("status", "normal")
                    for rec in existing.get("1sb_attributes", [])
                    if isinstance(rec, dict) and rec.get("id") is not None
                }
                for h_attr in hidden_sb_attrs:
                    default_st = "rejected" if h_attr["id"] in global_sb_ids else "normal"
                    prev_st = existing_sb_status.get(h_attr["id"], default_st)
                    safe_st = "rejected" if prev_st == "rejected" else "normal"
                    proj_rows.append(
                        {
                            "position": len(proj_rows),
                            "1sb": {"id": h_attr["id"], "attribute": h_attr["name"], "status": safe_st},
                            "wayfair": None,
                            "is_mapped": False,
                            "mapped_1sb_id": None,
                            "mapped_1sb": None,
                        }
                    )
                proj_rows, _ = reconcile_saved_rows(
                    proj_rows,
                    all_sb_attrs,
                    wf_attrs,
                    global_sb_ids=global_sb_ids,
                    global_wf_ids=global_wf_ids,
                )

            record = build_saved_record(
                sb_category_id=sb_cat_id,
                sb_category=sb_cat_name,
                wf_category_id=wf_cat_id,
                wf_category=wf_cat_name,
                rows=proj_rows,
                wf_category_url=wf_urls[wf_cat_id],
                updated_at=now_iso,
            )
            decisions["mappings"][_pair_key(sb_cat_id, wf_cat_id)] = record

        decisions["version"] = 2
        decisions["updated_at"] = now_iso
        atomic_write_json(DECISIONS_JSON_PATH, decisions)

    return jsonify(
        {
            "success": True,
            "updated_at": now_iso,
            "rows": cleaned_rows,
            "saved_category_ids": selected_wf_ids,
        }
    )


@app.route("/api/mapping-data/reset", methods=["POST"])
def reset_mapping_data() -> tuple[Response, int] | Response:
    """Delete saved mapping state for the selected (1SB ID, Wayfair IDs)."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON payload."}), 400

    raw_sb_id = str(payload.get("sb_category_id") or "").strip()
    raw_sb_name = str(payload.get("sb_category") or "").strip()
    raw_wf_ids = payload.get("wf_category_ids")

    if not raw_sb_id and not raw_sb_name:
        return jsonify({"error": "Invalid category parameters."}), 400
    if not isinstance(raw_wf_ids, list) or not raw_wf_ids:
        return jsonify({"error": "Invalid Wayfair category parameters."}), 400

    with _DATA_LOCK:
        sb_data, wf_data, cat_map, decisions, _ = _load_datasets(auto_sync=False)
        sb_cat_id = _resolve_sb_category_id(raw_sb_id, raw_sb_name, sb_data, cat_map)
        if not sb_cat_id:
            return jsonify({"error": "Unknown or unmapped 1SB category."}), 404

        mapped_wf_ids = {str(w["category_id"]) for w in _get_mapped_wf_entries(sb_cat_id, cat_map, wf_data)}
        selected_wf_ids = [str(wid).strip() for wid in raw_wf_ids if str(wid).strip()]
        for wid in selected_wf_ids:
            if wid not in mapped_wf_ids:
                return jsonify({"error": "Wayfair category ID is not mapped to this 1SB category."}), 404

        now_iso = datetime.now(timezone.utc).isoformat()
        if sb_cat_id == ALL_CATEGORIES_ID:
            all_pairs, _ = _get_owner_pairs_for_wf_ids(selected_wf_ids, sb_data, wf_data, cat_map)
            for sc, wc in all_pairs:
                decisions["mappings"].pop(_pair_key(sc, wc), None)
            if len(set(selected_wf_ids)) == len(mapped_wf_ids):
                decisions["global_rejections"] = {"1sb_attribute_ids": [], "wayfair_attribute_ids": []}
        else:
            for wid in selected_wf_ids:
                decisions["mappings"].pop(_pair_key(sb_cat_id, wid), None)
        decisions["updated_at"] = now_iso
        atomic_write_json(DECISIONS_JSON_PATH, decisions)

    return jsonify({"success": True})


def _open_pair_work_rows(
    saved_entry: dict[str, Any] | None,
    sb_attrs: list[dict[str, Any]],
    wf_attrs: list[dict[str, Any]],
    wf_cat_id: str,
    wf_data: dict[str, Any],
    global_sb_ids: set[str],
    global_wf_ids: set[str],
    default_display_format: str = "default",
) -> tuple[list[dict[str, Any]], bool]:
    """Load reconciled default-layout working rows for a (1SB, Wayfair) pair plus whether to save as mapped_pair."""
    if saved_entry and isinstance(saved_entry.get("rows"), list):
        base_rows, _ = reconcile_saved_rows(
            saved_entry["rows"],
            sb_attrs,
            wf_attrs,
            global_sb_ids=global_sb_ids,
            global_wf_ids=global_wf_ids,
        )
        had_paired = any(r.get("is_mapped") for r in base_rows)
        work_rows = (
            _format_single_rows_for_display(base_rows, "default")
            if had_paired
            else [dict(r) for r in base_rows]
        )
        return work_rows, had_paired

    wf_attr_ids, wf_meta = _combine_wayfair_metadata([wf_cat_id], wf_data)
    work_rows = _build_default_rows(
        sb_attrs,
        wf_attr_ids,
        wf_meta,
        global_sb_ids=global_sb_ids,
        global_wf_ids=global_wf_ids,
    )
    return work_rows, default_display_format == "mapped_pair"


@app.route("/api/map-global", methods=["POST"])
def map_global_attributes() -> tuple[Response, int] | Response:
    """Link selected Wayfair attribute IDs to a 1SB attribute ID across all linked categories containing them."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON payload."}), 400

    sb_attr_id = str(payload.get("sb_attribute_id") or "").strip()
    raw_wf_ids = payload.get("wf_attribute_ids")
    display_format, df_err = _resolve_display_format(payload.get("display_format"))
    if df_err:
        return jsonify({"error": df_err}), 400
    if not sb_attr_id:
        return jsonify({"error": "Missing sb_attribute_id."}), 400
    if not isinstance(raw_wf_ids, list) or not raw_wf_ids:
        return jsonify({"error": "Missing wf_attribute_ids."}), 400

    wf_attr_set = {str(x).strip() for x in raw_wf_ids if x is not None and str(x).strip()}
    if not wf_attr_set:
        return jsonify({"error": "Missing wf_attribute_ids."}), 400

    with _DATA_LOCK:
        sb_data, wf_data, cat_map, decisions, _ = _load_datasets(auto_sync=False)
        global_sb_ids, global_wf_ids = _get_global_rejection_sets(decisions)
        if sb_attr_id in global_sb_ids:
            return jsonify({"success": True, "updated_categories": 0, "linked_attributes": 0})

        mappings = decisions.setdefault("mappings", {})
        now_iso = datetime.now(timezone.utc).isoformat()
        updated_pairs = 0
        linked_attrs = 0

        for sb_cat_id in sorted(cat_map.keys()):
            sb_info = sb_data.get(sb_cat_id)
            if not sb_info or not sb_info.get("attributes"):
                continue
            sb_attrs = sb_info["attributes"]
            sb_attr_obj = next((a for a in sb_attrs if str(a["id"]) == sb_attr_id), None)
            if not sb_attr_obj:
                continue

            for wf_entry in _get_mapped_wf_entries(sb_cat_id, cat_map, wf_data):
                wf_cat_id = str(wf_entry["category_id"])
                wf_info = wf_data.get(wf_cat_id)
                if not wf_info or not wf_info.get("attributes"):
                    continue
                wf_attrs = wf_info["attributes"]
                if not any(str(w["id"]) in wf_attr_set for w in wf_attrs):
                    continue

                pair_key = _pair_key(sb_cat_id, wf_cat_id)
                work_rows, use_paired = _open_pair_work_rows(
                    mappings.get(pair_key),
                    sb_attrs,
                    wf_attrs,
                    wf_cat_id,
                    wf_data,
                    global_sb_ids,
                    global_wf_ids,
                    default_display_format=display_format,
                )

                sb_cell = next(
                    (r["1sb"] for r in work_rows if isinstance(r.get("1sb"), dict) and str(r["1sb"].get("id")) == sb_attr_id),
                    None,
                )
                if not sb_cell or sb_cell.get("status") == "rejected":
                    continue

                pair_linked = 0
                for r in work_rows:
                    wc = r.get("wayfair")
                    if not isinstance(wc, dict) or str(wc.get("id") or "") not in wf_attr_set:
                        continue
                    if wc.get("status") != "normal" or str(wc.get("id") or "") in global_wf_ids:
                        continue
                    sb_cell["status"] = "mapped"
                    wc["status"] = "mapped"
                    wc["mapped_to_id"] = sb_attr_id
                    wc["mapped_to"] = sb_attr_obj["name"]
                    pair_linked += 1

                if pair_linked == 0:
                    continue

                final_rows = (
                    _format_single_rows_for_display(work_rows, "mapped_pair")
                    if use_paired
                    else compact_unmapped_columns(work_rows)
                )
                wf_url = str(wf_entry.get("url") or wf_info.get("category_url", "") or "")
                mappings[pair_key] = build_saved_record(
                    sb_category_id=sb_cat_id,
                    sb_category=sb_info["category"],
                    wf_category_id=wf_cat_id,
                    wf_category=wf_info["category_name"],
                    rows=final_rows,
                    wf_category_url=wf_url,
                    updated_at=now_iso,
                )
                updated_pairs += 1
                linked_attrs += pair_linked

        if updated_pairs > 0:
            decisions["version"] = 2
            decisions["updated_at"] = now_iso
            atomic_write_json(DECISIONS_JSON_PATH, decisions)

    return jsonify({"success": True, "updated_categories": updated_pairs, "linked_attributes": linked_attrs})


@app.route("/api/unmap-global", methods=["POST"])
def unmap_global_attribute() -> tuple[Response, int] | Response:
    """Unmap a 1SB or Wayfair attribute globally across all saved category pairs."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON payload."}), 400

    side = str(payload.get("side") or "").strip()
    attr_id = str(payload.get("attribute_id") or "").strip()
    if side not in ("1sb", "wayfair"):
        return jsonify({"error": "Invalid side (expected '1sb' or 'wayfair')."}), 400
    if not attr_id:
        return jsonify({"error": "Missing attribute_id."}), 400

    with _DATA_LOCK:
        sb_data, wf_data, _, decisions, _ = _load_datasets(auto_sync=False)
        global_sb_ids, global_wf_ids = _get_global_rejection_sets(decisions)
        mappings = decisions.get("mappings", {})
        now_iso = datetime.now(timezone.utc).isoformat()
        updated_pairs = 0
        unmapped_links = 0

        for pair_key, entry in list(mappings.items()):
            if not isinstance(entry, dict) or not isinstance(entry.get("rows"), list):
                continue
            mapped_pairs = entry.get("mapped_pairs", [])
            if side == "1sb":
                has_target = any(isinstance(p, dict) and str(p.get("1sb_attribute_id")) == attr_id for p in mapped_pairs)
            else:
                has_target = any(isinstance(p, dict) and str(p.get("wayfair_attribute_id")) == attr_id for p in mapped_pairs)
            if not has_target:
                continue

            sb_cat_id = str(entry.get("1sb_category_id") or "")
            wf_cat_id = str(entry.get("wayfair_category_id") or "")
            sb_attrs = sb_data.get(sb_cat_id, {}).get("attributes", [])
            wf_attrs = wf_data.get(wf_cat_id, {}).get("attributes", [])

            if sb_attrs and wf_attrs and wf_cat_id in wf_data:
                work_rows, use_paired = _open_pair_work_rows(
                    entry,
                    sb_attrs,
                    wf_attrs,
                    wf_cat_id,
                    wf_data,
                    global_sb_ids,
                    global_wf_ids,
                )
            else:
                raw_rows = entry["rows"]
                use_paired = any(r.get("is_mapped") for r in raw_rows)
                work_rows = (
                    _format_single_rows_for_display(raw_rows, "default")
                    if use_paired
                    else [dict(r) for r in raw_rows]
                )

            affected_sb_ids: set[str] = set()
            pair_unmapped = 0
            for r in work_rows:
                wc = r.get("wayfair")
                if not isinstance(wc, dict) or wc.get("status") != "mapped":
                    continue
                target_sb_id = str(wc.get("mapped_to_id") or "")
                matches_target = (
                    (side == "1sb" and target_sb_id == attr_id)
                    or (side == "wayfair" and str(wc.get("id") or "") == attr_id)
                )
                if not matches_target:
                    continue
                wc["status"] = "normal"
                wc.pop("mapped_to_id", None)
                wc.pop("mapped_to", None)
                if target_sb_id:
                    affected_sb_ids.add(target_sb_id)
                pair_unmapped += 1

            if pair_unmapped == 0:
                continue

            still_mapped_sb_ids = {
                str(r["wayfair"].get("mapped_to_id") or "")
                for r in work_rows
                if isinstance(r.get("wayfair"), dict) and r["wayfair"].get("status") == "mapped"
            }
            for r in work_rows:
                sc = r.get("1sb")
                if isinstance(sc, dict) and sc.get("status") == "mapped":
                    sid = str(sc.get("id") or "")
                    if sid in affected_sb_ids and sid not in still_mapped_sb_ids:
                        sc["status"] = "normal"

            final_rows = (
                _format_single_rows_for_display(work_rows, "mapped_pair")
                if use_paired
                else compact_unmapped_columns(work_rows)
            )
            mappings[pair_key] = build_saved_record(
                sb_category_id=sb_cat_id,
                sb_category=str(entry.get("1sb_category", "")),
                wf_category_id=wf_cat_id,
                wf_category=str(entry.get("wayfair_category", "")),
                rows=final_rows,
                wf_category_url=str(entry.get("wayfair_category_url", "")),
                updated_at=now_iso,
            )
            updated_pairs += 1
            unmapped_links += pair_unmapped

        if updated_pairs > 0:
            decisions["version"] = 2
            decisions["updated_at"] = now_iso
            atomic_write_json(DECISIONS_JSON_PATH, decisions)

    return jsonify({"success": True, "updated_categories": updated_pairs, "unmapped_attributes": unmapped_links})


@app.route("/api/reject-global", methods=["POST"])
def reject_global_attribute() -> tuple[Response, int] | Response:
    """Reject or un-reject a 1SB or Wayfair attribute globally across all categories."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON payload."}), 400

    side = str(payload.get("side") or "").strip()
    attr_id = str(payload.get("attribute_id") or "").strip()
    action = str(payload.get("action") or "reject").strip().lower()

    if side not in ("1sb", "wayfair"):
        return jsonify({"error": "Invalid side (expected '1sb' or 'wayfair')."}), 400
    if not attr_id:
        return jsonify({"error": "Missing attribute_id."}), 400
    if action not in ("reject", "clear"):
        return jsonify({"error": "Invalid action (expected 'reject' or 'clear')."}), 400

    with _DATA_LOCK:
        _, _, _, decisions, _ = _load_datasets(auto_sync=False)
        global_rej = decisions.setdefault(
            "global_rejections",
            {"1sb_attribute_ids": [], "wayfair_attribute_ids": []},
        )
        list_key = "1sb_attribute_ids" if side == "1sb" else "wayfair_attribute_ids"
        id_list = [str(x) for x in global_rej.get(list_key, []) if x is not None]
        if action == "reject":
            if attr_id not in id_list:
                id_list.append(attr_id)
        else:
            id_list = [x for x in id_list if x != attr_id]
        global_rej[list_key] = id_list

        now_iso = datetime.now(timezone.utc).isoformat()
        updated_count = 0
        mappings = decisions.get("mappings", {})
        for pair_key, entry in list(mappings.items()):
            if not isinstance(entry, dict) or not isinstance(entry.get("rows"), list):
                continue
            rows = [dict(r) for r in entry["rows"]]
            modified = False

            if action == "reject":
                moved_cell = None
                for row in rows:
                    if row.get("is_mapped"):
                        continue
                    cell = row.get(side)
                    if isinstance(cell, dict) and str(cell.get("id")) == attr_id and cell.get("status") == "normal":
                        moved_cell = {"id": cell["id"], "attribute": cell["attribute"], "status": "rejected"}
                        row[side] = None
                        modified = True
                        break
                if modified and moved_cell is not None:
                    tail_row: dict[str, Any] = {
                        "position": len(rows),
                        "1sb": None,
                        "wayfair": None,
                        "is_mapped": False,
                        "mapped_1sb_id": None,
                        "mapped_1sb": None,
                    }
                    tail_row[side] = moved_cell
                    rows.append(tail_row)
                    rows = compact_unmapped_columns(rows)
            else:
                for row in rows:
                    if row.get("is_mapped"):
                        continue
                    cell = row.get(side)
                    if isinstance(cell, dict) and str(cell.get("id")) == attr_id and cell.get("status") == "rejected":
                        cell["status"] = "normal"
                        modified = True

            if modified:
                if action == "clear":
                    unmapped_cells = [
                        row[side]
                        for row in rows
                        if not row.get("is_mapped") and isinstance(row.get(side), dict)
                    ]
                    reordered_cells = [
                        c for c in unmapped_cells if c.get("status") != "rejected"
                    ] + [
                        c for c in unmapped_cells if c.get("status") == "rejected"
                    ]
                    cell_iter = iter(reordered_cells)
                    for row in rows:
                        if not row.get("is_mapped") and isinstance(row.get(side), dict):
                            row[side] = next(cell_iter)
                    rows = compact_unmapped_columns(rows)
                updated_count += 1
                mappings[pair_key] = build_saved_record(
                    sb_category_id=str(entry.get("1sb_category_id", "")),
                    sb_category=str(entry.get("1sb_category", "")),
                    wf_category_id=str(entry.get("wayfair_category_id", "")),
                    wf_category=str(entry.get("wayfair_category", "")),
                    rows=rows,
                    wf_category_url=str(entry.get("wayfair_category_url", "")),
                    updated_at=now_iso,
                )

        decisions["version"] = 2
        decisions["updated_at"] = now_iso
        atomic_write_json(DECISIONS_JSON_PATH, decisions)

    return jsonify({"success": True, "updated_categories": updated_count})


@app.route("/api/sync-inputs", methods=["POST"])
def sync_inputs_endpoint() -> Response:
    """Force-refresh ID-keyed JSON datasets from var/input/ and reconcile attribute_mappings.json."""
    with _DATA_LOCK:
        result = sync_from_inputs(force=True)
    return jsonify(result)


def _automap_wf_candidate_keys(wf_info_attr: dict[str, Any], fallback_label: str) -> list[str]:
    """Return trimmed lowercase exact-match candidate keys for a Wayfair attribute (splitting '/' as OR)."""
    sub_attr = str(wf_info_attr.get("sub_attribute") or "").strip()
    if sub_attr:
        raw_match = sub_attr
    else:
        base_attr = str(wf_info_attr.get("attribute") or "").strip()
        raw_match = base_attr if base_attr else fallback_label.strip()
    if not raw_match:
        return []
    keys: list[str] = []
    for part in raw_match.split("/"):
        norm = part.strip().lower()
        if norm and norm not in keys:
            keys.append(norm)
    return keys


@app.route("/api/automap", methods=["POST"])
def automap_same_name_attributes() -> Response:
    """Auto-link unmapped, non-rejected 1SB and Wayfair attributes with matching names (supports sub_attribute and '/' OR) across linked categories."""
    with _DATA_LOCK:
        sb_data, wf_data, cat_map, decisions, _ = _load_datasets(auto_sync=True)
        global_sb_ids, global_wf_ids = _get_global_rejection_sets(decisions)
        mappings = decisions.setdefault("mappings", {})
        now_iso = datetime.now(timezone.utc).isoformat()

        total_linked_attrs = 0
        updated_category_pairs = 0
        updated_sb_categories: set[str] = set()

        for sb_cat_id in sorted(cat_map.keys()):
            sb_info = sb_data.get(sb_cat_id)
            if not sb_info or not sb_info.get("attributes"):
                continue
            sb_attrs = sb_info["attributes"]
            sb_attr_meta = {str(a["id"]): a for a in sb_attrs}

            mapped_wf_entries = _get_mapped_wf_entries(sb_cat_id, cat_map, wf_data)
            for wf_entry in mapped_wf_entries:
                wf_cat_id = str(wf_entry["category_id"])
                wf_info = wf_data.get(wf_cat_id)
                if not wf_info or not wf_info.get("attributes"):
                    continue
                wf_attrs = wf_info["attributes"]
                wf_attr_meta = {str(a["id"]): a for a in wf_attrs}
                pair_key = _pair_key(sb_cat_id, wf_cat_id)
                saved_entry = mappings.get(pair_key)

                if saved_entry and isinstance(saved_entry.get("rows"), list):
                    base_rows, _ = reconcile_saved_rows(
                        saved_entry["rows"],
                        sb_attrs,
                        wf_attrs,
                        global_sb_ids=global_sb_ids,
                        global_wf_ids=global_wf_ids,
                    )
                    had_paired_rows = any(r.get("is_mapped") for r in base_rows)
                    work_rows = (
                        _format_single_rows_for_display(base_rows, "default")
                        if had_paired_rows
                        else [dict(r) for r in base_rows]
                    )
                else:
                    wf_attr_ids, wf_meta = _combine_wayfair_metadata([wf_cat_id], wf_data)
                    work_rows = _build_default_rows(
                        sb_attrs,
                        wf_attr_ids,
                        wf_meta,
                        global_sb_ids=global_sb_ids,
                        global_wf_ids=global_wf_ids,
                    )
                    had_paired_rows = False

                sb_cell_by_id: dict[str, dict[str, Any]] = {}
                for r in work_rows:
                    sc = r.get("1sb")
                    if isinstance(sc, dict) and sc.get("id") is not None:
                        sb_cell_by_id[str(sc["id"])] = sc

                # Build name -> best eligible (non-rejected) 1SB attribute lookup
                sb_by_name: dict[str, tuple[tuple[int, int, int, float, int, int], dict[str, Any]]] = {}
                for idx_a, a in enumerate(sb_attrs):
                    sid = str(a["id"])
                    sc = sb_cell_by_id.get(sid)
                    if not sc or sc.get("status") == "rejected" or sid in global_sb_ids:
                        continue
                    key = a["name"].strip().lower()
                    if not key:
                        continue
                    rank = (
                        1 if sc.get("status") == "mapped" else 0,
                        1 if a.get("category_attribute_mapped") == "Yes" else 0,
                        1 if a.get("layer_navigation") == "Yes" else 0,
                        float(a.get("item_pct") or 0.0),
                        int(a.get("item_count") or 0),
                        -idx_a,
                    )
                    if key not in sb_by_name or rank > sb_by_name[key][0]:
                        sb_by_name[key] = (rank, sc)

                pair_linked = 0
                for r in work_rows:
                    wc = r.get("wayfair")
                    if not isinstance(wc, dict) or wc.get("status") != "normal":
                        continue
                    wid = str(wc.get("id") or "")
                    if wid in global_wf_ids:
                        continue
                    wf_info_attr = wf_attr_meta.get(wid, {})
                    candidate_keys = _automap_wf_candidate_keys(wf_info_attr, str(wc.get("attribute") or ""))
                    match = None
                    for key in candidate_keys:
                        match = sb_by_name.get(key)
                        if match:
                            break
                    if not match:
                        continue
                    sb_cell = match[1]
                    sb_id = str(sb_cell["id"])
                    sb_name = sb_attr_meta.get(sb_id, {}).get("name") or sb_cell["attribute"]

                    sb_cell["status"] = "mapped"
                    wc["status"] = "mapped"
                    wc["mapped_to_id"] = sb_id
                    wc["mapped_to"] = sb_name
                    pair_linked += 1

                if pair_linked == 0:
                    continue

                final_rows = (
                    _format_single_rows_for_display(work_rows, "mapped_pair")
                    if had_paired_rows
                    else compact_unmapped_columns(work_rows)
                )
                wf_url = str(wf_entry.get("url") or wf_info.get("category_url", "") or "")
                mappings[pair_key] = build_saved_record(
                    sb_category_id=sb_cat_id,
                    sb_category=sb_info["category"],
                    wf_category_id=wf_cat_id,
                    wf_category=wf_info["category_name"],
                    rows=final_rows,
                    wf_category_url=wf_url,
                    updated_at=now_iso,
                )
                total_linked_attrs += pair_linked
                updated_category_pairs += 1
                updated_sb_categories.add(sb_cat_id)

        if total_linked_attrs > 0:
            decisions["version"] = 2
            decisions["updated_at"] = now_iso
            atomic_write_json(DECISIONS_JSON_PATH, decisions)

    return jsonify(
        {
            "success": True,
            "linked_attributes": total_linked_attrs,
            "updated_pairs": updated_category_pairs,
            "updated_sb_categories": len(updated_sb_categories),
        }
    )


def _sanitize_ui_settings(raw: Any) -> dict[str, Any]:
    """Validate and normalize persisted UI settings payload."""
    data = raw if isinstance(raw, dict) else {}

    def _clean_text(val: Any, max_len: int = 300) -> str:
        if not isinstance(val, str):
            return ""
        return val[:max_len]

    def _clean_id_list(val: Any, limit: int = 100) -> list[str]:
        if not isinstance(val, list):
            return []
        out: list[str] = []
        for item in val[:limit]:
            if item is None:
                continue
            s = str(item).strip()
            if s and s not in out:
                out.append(s)
        return out

    def _clean_yes_no(val: Any) -> str:
        raw_val = _clean_text(val, 16).strip().lower()
        return "Yes" if raw_val == "yes" else ("No" if raw_val == "no" else "")

    link_attr = _clean_yes_no(data.get("selectedCategoryLinkAttr"))
    layer_nav = _clean_yes_no(data.get("selectedLayerNavigation"))

    raw_df = _clean_text(data.get("displayFormat"), 32).strip().lower()
    display_format = "mapped_pair" if raw_df == "mapped_pair" else "default"

    suggest_on_sb_select = data.get("suggestOnSbSelect")
    if not isinstance(suggest_on_sb_select, bool):
        suggest_on_sb_select = True

    reject_globally = data.get("rejectGlobally")
    if not isinstance(reject_globally, bool):
        reject_globally = True

    allowed_global_actions = {"map", "unmap", "reject"}
    if "selectedGlobalActions" in data and isinstance(data.get("selectedGlobalActions"), list):
        global_actions = []
        for act in _clean_id_list(data.get("selectedGlobalActions"), 10):
            low = act.lower()
            if low in allowed_global_actions and low not in global_actions:
                global_actions.append(low)
    else:
        global_actions = ["reject"] if reject_globally else []

    allowed_statuses = {"normal", "mapped", "rejected"}
    status_filters = [
        s for s in _clean_id_list(data.get("selectedStatusFilters"), 10)
        if s.lower() in allowed_statuses
    ]
    status_filters = [s.lower() for s in status_filters]

    raw_opt_side = _clean_text(data.get("selectedOptionSide"), 16).strip().lower()
    opt_side = "1sb" if raw_opt_side == "1sb" else ("wayfair" if raw_opt_side == "wayfair" else "")

    return {
        "selectedSbId": _clean_text(data.get("selectedSbId"), 128).strip(),
        "selectedWfIds": _clean_id_list(data.get("selectedWfIds"), 100),
        "selectedPatternTypes": _clean_id_list(data.get("selectedPatternTypes"), 50),
        "selectedCategoryLinkAttr": link_attr,
        "selectedLayerNavigation": layer_nav,
        "displayFormat": display_format,
        "suggestOnSbSelect": suggest_on_sb_select,
        "selectedGlobalActions": global_actions,
        "rejectGlobally": "reject" in global_actions,
        "filterQuery": _clean_text(data.get("filterQuery"), 500),
        "selectedStatusFilters": status_filters,
        "leftSearchRaw": _clean_text(data.get("leftSearchRaw"), 300),
        "expandedLeftCatId": _clean_text(data.get("expandedLeftCatId"), 128).strip(),
        "selectedOptionSide": opt_side,
        "selectedOptionAttrId": _clean_text(data.get("selectedOptionAttrId"), 128).strip(),
        "rightOptionFilter": _clean_text(data.get("rightOptionFilter"), 300),
        "updated_at": _clean_text(data.get("updated_at"), 64) or None,
    }


@app.route("/api/1sb-options", methods=["GET"])
def get_1sb_attribute_options() -> tuple[Response, int] | Response:
    """Return deduplicated option list for a single 1SB attribute ID."""
    attr_id = (request.args.get("attribute_id") or "").strip()
    if not attr_id:
        return jsonify({"error": "Missing attribute_id parameter."}), 400

    with _DATA_LOCK:
        sync_from_inputs(force=False)
        options_map = load_json(SB_OPTIONS_JSON_PATH, {})

    opts = options_map.get(attr_id, [])
    if not isinstance(opts, list):
        opts = []
    return jsonify(
        {
            "attribute_id": attr_id,
            "options_count": len(opts),
            "options": opts,
        }
    )


@app.route("/api/settings", methods=["GET"])
def get_ui_settings() -> Response:
    """Return persisted UI filters, toggles, and view settings from ui_settings.json."""
    with _DATA_LOCK:
        raw = load_json(UI_SETTINGS_JSON_PATH, {})
    return jsonify(_sanitize_ui_settings(raw))


@app.route("/api/settings", methods=["POST"])
def save_ui_settings() -> tuple[Response, int] | Response:
    """Persist UI filters, toggles, and view settings to ui_settings.json."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON payload."}), 400

    cleaned = _sanitize_ui_settings(payload)
    cleaned["updated_at"] = datetime.now(timezone.utc).isoformat()
    with _DATA_LOCK:
        atomic_write_json(UI_SETTINGS_JSON_PATH, cleaned)
    return jsonify({"success": True, "settings": cleaned})


def _safe_excel_text(value: str) -> str:
    """Neutralize leading formula characters in text cells."""
    if value and value[0] in ("=", "+", "-", "@"):
        return "'" + value
    return value


@app.route("/api/export-excel", methods=["GET"])
def export_excel() -> Response:
    """Export all saved 1SB-Wayfair mapped attribute pairs as a formatted Excel workbook."""
    with _DATA_LOCK:
        sb_data, wf_data, cat_map, decisions, _ = _load_datasets(auto_sync=False)

    wb = Workbook()
    ws = wb.active
    ws.title = "1SB Wayfair Mapping"

    headers = [
        "INDEX",
        "MAPPING GROUP",
        "1SB CATEGORY",
        "1SB ATTRIBUTE",
        "1SB ATTRIBUTE POSITION",
        "WAYFAIR CATEGORY",
        "WAYFAIR CATEGORY URL",
        "WAYFAIR ATTRIBUTE",
        "WAYFAIR ATTRIBUTE POSITION",
    ]
    ws.append(headers)

    ws.row_dimensions[1].height = 28.35  # 1 cm
    ws.freeze_panes = "A2"

    steel_blue_fill = PatternFill(start_color="4682B4", end_color="4682B4", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    header_align = Alignment(horizontal="center", vertical="center")
    thin_side = Side(style="thin", color="CBD5E1")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = steel_blue_fill
        cell.font = header_font
        cell.alignment = header_align
        cell.border = cell_border

    mappings = decisions.get("mappings", {})
    entries_by_sb: dict[str, list[dict[str, Any]]] = {}
    for entry in mappings.values():
        if not isinstance(entry, dict):
            continue
        sb_cat_id = str(entry.get("1sb_category_id") or entry.get("1sb_category", ""))
        entries_by_sb.setdefault(sb_cat_id, []).append(entry)

    export_rows: list[dict[str, Any]] = []
    for sb_cat_id, sb_entries in entries_by_sb.items():
        grid_sb_pos: dict[str, int] = {}
        grid_wf_pos: dict[tuple[str, str], int] = {}

        if sb_cat_id in sb_data and sb_cat_id in cat_map:
            has_paired_rows = any(
                isinstance(r, dict) and r.get("is_mapped")
                for e in sb_entries
                for r in e.get("rows", [])
            )
            fmt = "mapped_pair" if has_paired_rows else "default"
            sb_attrs = sb_data[sb_cat_id].get("attributes", [])
            mapped_wf = _get_mapped_wf_entries(sb_cat_id, cat_map, wf_data)
            wf_ids = [str(w["category_id"]) for w in mapped_wf]
            if len(wf_ids) == 1:
                saved_entry = mappings.get(_pair_key(sb_cat_id, wf_ids[0]))
                if saved_entry and isinstance(saved_entry.get("rows"), list):
                    grid_rows, _ = reconcile_saved_rows(
                        saved_entry["rows"],
                        sb_attrs,
                        wf_data[wf_ids[0]]["attributes"],
                    )
                    grid_rows = _format_single_rows_for_display(grid_rows, fmt)
                else:
                    grid_rows = []
            elif len(wf_ids) > 1:
                wf_attr_ids, wf_meta = _combine_wayfair_metadata(wf_ids, wf_data)
                grid_rows, _, _ = _build_combined_rows(
                    sb_cat_id,
                    wf_ids,
                    sb_attrs,
                    wf_attr_ids,
                    wf_meta,
                    decisions,
                    display_format=fmt,
                )
            else:
                grid_rows = []

            for row in grid_rows:
                row_pos_one = int(row.get("position", 0)) + 1
                if row.get("is_mapped"):
                    m_sb_id = str(row.get("mapped_1sb_id") or "")
                    wf_cell = row.get("wayfair")
                    if m_sb_id and row.get("1sb") is not None and m_sb_id not in grid_sb_pos:
                        grid_sb_pos[m_sb_id] = row_pos_one
                    if m_sb_id and isinstance(wf_cell, dict) and wf_cell.get("id"):
                        grid_wf_pos[(m_sb_id, str(wf_cell["id"]))] = row_pos_one
                else:
                    sb_cell = row.get("1sb")
                    wf_cell = row.get("wayfair")
                    if isinstance(sb_cell, dict) and sb_cell.get("status") == "mapped":
                        sid = str(sb_cell["id"])
                        if sid not in grid_sb_pos:
                            grid_sb_pos[sid] = row_pos_one
                    if isinstance(wf_cell, dict) and wf_cell.get("status") == "mapped" and wf_cell.get("mapped_to_id"):
                        grid_wf_pos[(str(wf_cell["mapped_to_id"]), str(wf_cell["id"]))] = row_pos_one

        for entry in sb_entries:
            sb_cat = str(entry.get("1sb_category", ""))
            wf_cat_id = str(entry.get("wayfair_category_id", ""))
            wf_cat = str(entry.get("wayfair_category", ""))
            wf_cat_url = str(
                entry.get("wayfair_category_url")
                or wf_data.get(wf_cat_id, {}).get("category_url", "")
                or ""
            )
            sb_pos_map = {
                str(rec.get("id")): rec.get("position", 0)
                for rec in entry.get("1sb_attributes", [])
                if isinstance(rec, dict) and rec.get("id") is not None
            }
            for pair in entry.get("mapped_pairs", []):
                if not isinstance(pair, dict):
                    continue
                sb_attr_id = str(pair.get("1sb_attribute_id") or pair.get("1sb_attribute", ""))
                sb_attr = str(pair.get("1sb_attribute", ""))
                wf_attr_id = str(pair.get("wayfair_attribute_id") or pair.get("wayfair_attribute", ""))
                wf_attr = str(pair.get("wayfair_attribute", ""))

                sb_pos_one_based = grid_sb_pos.get(
                    sb_attr_id,
                    int(sb_pos_map.get(sb_attr_id, pair.get("position", 0))) + 1,
                )
                wf_pos_one_based = grid_wf_pos.get(
                    (sb_attr_id, wf_attr_id),
                    int(pair.get("position", 0)) + 1,
                )
                export_rows.append(
                    {
                        "sb_cat": sb_cat,
                        "sb_attr": sb_attr,
                        "sb_pos": sb_pos_one_based,
                        "wf_cat": wf_cat,
                        "wf_cat_url": wf_cat_url,
                        "wf_attr": wf_attr,
                        "wf_pos": wf_pos_one_based,
                    }
                )

    export_rows.sort(
        key=lambda r: (
            r["sb_cat"].lower(),
            r["sb_pos"],
            r["sb_attr"].lower(),
            r["wf_pos"],
            r["wf_cat"].lower(),
            r["wf_attr"].lower(),
        )
    )

    num_align = Alignment(horizontal="center", vertical="center")
    text_align = Alignment(horizontal="left", vertical="center")
    row_font = Font(name="Calibri", size=10, color="0F172A")
    alt_group_fill = PatternFill(start_color="E8F1FA", end_color="E8F1FA", fill_type="solid")

    mapping_group_ids: dict[tuple[str, str], int] = {}
    col_widths = [len(h) + 4 for h in headers]
    excel_row_num = 1

    for export_index, item in enumerate(export_rows, start=1):
        excel_row_num += 1
        group_key = (item["sb_cat"], item["sb_attr"])
        if group_key not in mapping_group_ids:
            mapping_group_ids[group_key] = len(mapping_group_ids) + 1
        mapping_group_id = mapping_group_ids[group_key]
        is_alt_group = mapping_group_id % 2 == 0

        row_values = [
            export_index,
            mapping_group_id,
            _safe_excel_text(item["sb_cat"]),
            _safe_excel_text(item["sb_attr"]),
            item["sb_pos"],
            _safe_excel_text(item["wf_cat"]),
            _safe_excel_text(item["wf_cat_url"]),
            _safe_excel_text(item["wf_attr"]),
            item["wf_pos"],
        ]
        ws.append(row_values)
        ws.row_dimensions[excel_row_num].height = 19.84  # 0.7 cm

        for col_idx, val in enumerate(row_values, start=1):
            cell = ws.cell(row=excel_row_num, column=col_idx)
            cell.font = row_font
            cell.border = cell_border
            if is_alt_group:
                cell.fill = alt_group_fill
            if col_idx in (1, 2, 5, 9):
                cell.alignment = num_align
            else:
                cell.alignment = text_align
                cell.number_format = "@"
            max_cap = 72 if col_idx == 7 else 52
            col_widths[col_idx - 1] = max(col_widths[col_idx - 1], min(len(str(val)) + 4, max_cap))

    for col_idx, width in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = max(width, 12)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    return Response(
        buf.getvalue(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="1sb_wayfair_attribute_mappings.xlsx"',
            "X-Content-Type-Options": "nosniff",
        },
    )


_OPT_PUNCT_RE = re.compile(r"[/\\|_,.;:()\[\]&+\-]+")
_OPT_SPACE_RE = re.compile(r"\s+")
_OPT_TOKEN_SYNONYMS: dict[str, str] = {
    "single": "1",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "ten": "10",
    "eleven": "11",
    "twelve": "12",
    "cal": "california",
    "grey": "gray",
    "aluminium": "aluminum",
    "rectangular": "rectangle",
    "triangular": "triangle",
    "octagonal": "octagon",
    "circular": "circle",
    "curved": "curve",
    "shaped": "shape",
    "rounded": "round",
    "buit": "built",
    "upholstered": "upholster",
}
_OPT_STOPWORDS = frozenset({"and", "or", "with", "for", "of", "in", "the", "a", "an", "on", "my", "to"})


def _stem_opt_token(tok: str) -> str:
    """Normalize synonyms and light plural/shape suffixes for option comparison."""
    tok = _OPT_TOKEN_SYNONYMS.get(tok, tok)
    if len(tok) > 4 and tok.endswith("ies"):
        tok = tok[:-3] + "y"
    elif len(tok) > 4 and tok.endswith(("ches", "shes", "sses", "xes", "zes")):
        tok = tok[:-2]
    elif len(tok) > 3 and tok.endswith("s") and not tok.endswith(("ss", "us", "is")):
        tok = tok[:-1]
    return _OPT_TOKEN_SYNONYMS.get(tok, tok)


def _normalize_option(text: str) -> tuple[str, str, tuple[str, ...], frozenset[str]]:
    """Return (norm_str, compact_str, stemmed_tokens, meaningful_token_set) for an option string."""
    s = (text or "").lower().replace("″", '"').replace("”", '"').replace("“", '"').replace("'", "")
    s = _OPT_PUNCT_RE.sub(" ", s)
    s = _OPT_SPACE_RE.sub(" ", s).strip()
    raw_tokens = [t for t in s.split(" ") if t]
    stemmed = tuple(_stem_opt_token(t) for t in raw_tokens)
    meaningful = frozenset(t for t in stemmed if t not in _OPT_STOPWORDS) or frozenset(stemmed)
    norm_str = " ".join(stemmed)
    return norm_str, norm_str.replace(" ", ""), stemmed, meaningful


def _build_wf_option_index(raw_options: list[Any]) -> dict[str, Any]:
    """Pre-index a Wayfair attribute's options for fast dynamic matching."""
    entries: list[dict[str, Any]] = []
    seen_vals: set[str] = set()
    exact_norm: dict[str, list[int]] = {}
    exact_compact: dict[str, list[int]] = {}
    token_set_map: dict[frozenset[str], list[int]] = {}
    token_index: dict[str, set[int]] = {}

    for opt in raw_options:
        val = str(opt.get("value", "") if isinstance(opt, dict) else opt).strip()
        if not val or val in seen_vals:
            continue
        seen_vals.add(val)
        norm_str, compact, _, mset = _normalize_option(val)
        idx = len(entries)
        entries.append(
            {
                "val": val,
                "norm": norm_str,
                "compact": compact,
                "mset": mset,
            }
        )
        if norm_str:
            exact_norm.setdefault(norm_str, []).append(idx)
        if compact:
            exact_compact.setdefault(compact, []).append(idx)
        if mset:
            token_set_map.setdefault(mset, []).append(idx)
        for tok in mset:
            token_index.setdefault(tok, set()).add(idx)

    return {
        "entries": entries,
        "exact_norm": exact_norm,
        "exact_compact": exact_compact,
        "token_set_map": token_set_map,
        "token_index": token_index,
    }


def _match_sb_option_to_wf(sb_opt: str, wf_idx: dict[str, Any]) -> str:
    """Match a 1SB option against indexed Wayfair options where the whole normalized Wayfair option appears in 1SB."""
    entries = wf_idx["entries"]
    if not entries:
        return ""

    norm_str, compact, _, mset = _normalize_option(sb_opt)
    if not norm_str:
        return ""

    # Tier 1: Exact normalized / compact / identical token-set match
    exact_hits: list[int] = []
    seen_exact: set[int] = set()
    for bucket in (
        wf_idx["exact_norm"].get(norm_str, ()),
        wf_idx["exact_compact"].get(compact, ()),
        wf_idx["token_set_map"].get(mset, ()),
    ):
        for i in bucket:
            if i not in seen_exact:
                seen_exact.add(i)
                exact_hits.append(i)
    if exact_hits:
        return ", ".join(entries[i]["val"] for i in exact_hits[:5])

    # Tier 2: Whole normalized Wayfair option contained inside the normalized 1SB option
    cand_indices: set[int] = set()
    for tok in mset:
        cand_indices.update(wf_idx["token_index"].get(tok, ()))

    padded_sb = f" {norm_str} "
    scored: list[tuple[float, int]] = []
    for i in cand_indices:
        e = entries[i]
        wf_mset = e["mset"]
        wf_norm = e["norm"]
        if not wf_mset or not wf_norm:
            continue
        if len(wf_mset) > len(mset):
            continue

        whole_phrase_in_sb = f" {wf_norm} " in padded_sb
        whole_tokens_in_sb = wf_mset.issubset(mset)
        if not (whole_phrase_in_sb or whole_tokens_in_sb):
            continue

        coverage = len(wf_mset) / len(mset) if mset else 0.0
        char_ratio = len(wf_norm) / len(norm_str) if norm_str else 0.0
        score = (1.0 if whole_phrase_in_sb else 0.85) + coverage + 0.25 * char_ratio
        scored.append((score, i))

    if scored:
        scored.sort(key=lambda t: (-t[0], t[1]))
        top_score = scored[0][0]
        picked = [entries[i]["val"] for sc, i in scored if sc >= top_score - 0.15][:5]
        return ", ".join(picked)

    return ""


def _parse_compare_search_terms(query: str) -> list[str]:
    """Parse search query into trimmed terms; preserve literal ',' when query is only commas."""
    raw = (query or "").strip()
    if not raw:
        return []
    if "," in raw:
        split_terms = [t.strip() for t in raw.split(",") if t.strip()]
        return split_terms if split_terms else [","]
    return [raw]


def _matches_dynamic_option_search(sb_opt: str, search_terms: list[str]) -> bool:
    """Dynamically match a 1SB option against search terms (substring, stemmed tokens, or close fuzzy match)."""
    if not search_terms:
        return True
    raw_low = (sb_opt or "").lower()
    norm_opt, compact_opt, opt_tokens, _ = _normalize_option(sb_opt)
    opt_token_set = set(opt_tokens)

    for term in search_terms:
        t_low = term.lower()
        if t_low in raw_low:
            return True
        t_norm, t_compact, t_tokens, _ = _normalize_option(term)
        if t_norm and t_norm in norm_opt:
            return True
        if t_compact and t_compact in compact_opt:
            return True
        if t_tokens and all(
            any(
                tok == ot
                or tok in ot
                or (len(tok) >= 4 and len(ot) >= 4 and difflib.SequenceMatcher(None, tok, ot).ratio() >= 0.8)
                for ot in opt_token_set
            )
            for tok in t_tokens
        ):
            return True
        if len(t_compact) >= 4 and len(compact_opt) >= 4 and difflib.SequenceMatcher(None, t_compact, compact_opt).ratio() >= 0.78:
            return True
    return False


def _prepare_compare_context(payload: Any) -> tuple[dict[str, Any] | None, tuple[Response, int] | None]:
    """Validate compare payload and compute candidate Wayfair columns, 1SB options, and filters."""
    if not isinstance(payload, dict):
        return None, (jsonify({"error": "Invalid JSON payload."}), 400)

    raw_sb_cat_id = str(payload.get("sb_category_id") or "").strip()
    raw_sb_attr_id = str(payload.get("sb_attribute_id") or "").strip()
    raw_wf_cat_ids = payload.get("wf_category_ids")
    raw_candidates = payload.get("candidate_wf_attrs")
    raw_selected_wf_ids = payload.get("selected_wf_attr_ids")
    raw_search = str(payload.get("search") or "")
    raw_match_exists = str(payload.get("match_exists") or "").strip().lower()
    raw_seed = payload.get("sample_seed")

    if raw_match_exists not in ("", "all", "yes", "no"):
        return None, (jsonify({"error": "Invalid match_exists value (expected All, Yes, or No)."}), 400)
    match_filter = "Yes" if raw_match_exists == "yes" else ("No" if raw_match_exists == "no" else "")

    with _DATA_LOCK:
        sb_data, wf_data, cat_map, decisions, _ = _load_datasets(auto_sync=False)
        options_map = load_json(SB_OPTIONS_JSON_PATH, {})

    sb_cat_id = _resolve_sb_category_id(raw_sb_cat_id, "", sb_data, cat_map)
    if not sb_cat_id:
        return None, (jsonify({"error": "Unknown or unmapped 1SB category."}), 404)

    sb_info = (
        _build_all_categories_sb_info(sb_data, cat_map, wf_data)
        if sb_cat_id == ALL_CATEGORIES_ID
        else sb_data.get(sb_cat_id)
    )
    if not sb_info or not sb_info.get("attributes"):
        return None, (jsonify({"error": "Unknown or unmapped 1SB category."}), 404)

    sb_attr_obj = next(
        (a for a in sb_info.get("attributes", []) if str(a.get("id")) == raw_sb_attr_id),
        None,
    )
    if not sb_attr_obj:
        return None, (jsonify({"error": "Unknown 1SB attribute ID."}), 404)

    mapped_wf_entries = _get_mapped_wf_entries(sb_cat_id, cat_map, wf_data)
    mapped_wf_id_set = {str(w["category_id"]) for w in mapped_wf_entries}
    if isinstance(raw_wf_cat_ids, list) and raw_wf_cat_ids:
        dedup_wf_cat_ids: list[str] = []
        for wid in raw_wf_cat_ids:
            s = str(wid).strip()
            if s not in mapped_wf_id_set:
                return None, (jsonify({"error": "Wayfair category ID is not mapped to this 1SB category."}), 400)
            if s not in dedup_wf_cat_ids:
                dedup_wf_cat_ids.append(s)
    else:
        dedup_wf_cat_ids = [str(w["category_id"]) for w in mapped_wf_entries]

    _, wf_meta = _combine_wayfair_metadata(dedup_wf_cat_ids, wf_data)

    # Also detect saved mapped Wayfair attribute IDs for this 1SB attribute so mapped attributes are always known.
    saved_mapped_wf_ids: set[str] = set()
    mappings = decisions.get("mappings", {})
    if sb_cat_id == ALL_CATEGORIES_ID:
        all_pairs, _ = _get_owner_pairs_for_wf_ids(dedup_wf_cat_ids, sb_data, wf_data, cat_map)
        for sc, wc in all_pairs:
            entry = mappings.get(_pair_key(sc, wc))
            if isinstance(entry, dict):
                for pair in entry.get("mapped_pairs", []):
                    if isinstance(pair, dict) and str(pair.get("1sb_attribute_id")) == raw_sb_attr_id:
                        wid = str(pair.get("wayfair_attribute_id") or "")
                        if wid in wf_meta:
                            saved_mapped_wf_ids.add(wid)
    else:
        for wf_cat_id in dedup_wf_cat_ids:
            entry = mappings.get(_pair_key(sb_cat_id, wf_cat_id))
            if isinstance(entry, dict):
                for pair in entry.get("mapped_pairs", []):
                    if isinstance(pair, dict) and str(pair.get("1sb_attribute_id")) == raw_sb_attr_id:
                        wid = str(pair.get("wayfair_attribute_id") or "")
                        if wid in wf_meta:
                            saved_mapped_wf_ids.add(wid)

    candidates: list[dict[str, Any]] = []
    seen_cand: set[str] = set()
    if isinstance(raw_candidates, list):
        for idx, item in enumerate(raw_candidates):
            if isinstance(item, dict):
                wid = str(item.get("id") or "").strip()
                is_mapped = bool(item.get("is_mapped", False))
            else:
                wid = str(item).strip()
                is_mapped = wid in saved_mapped_wf_ids
            if not wid or wid not in wf_meta or wid in seen_cand:
                continue
            seen_cand.add(wid)
            candidates.append(
                {
                    "id": wid,
                    "name": wf_meta[wid]["name"],
                    "is_mapped": is_mapped,
                    "options_count": wf_meta[wid].get("options_count", 0),
                    "source_categories": wf_meta[wid].get("source_categories", []),
                    "_order": idx,
                }
            )

    for wid in sorted(saved_mapped_wf_ids):
        if wid not in seen_cand and wid in wf_meta:
            seen_cand.add(wid)
            candidates.append(
                {
                    "id": wid,
                    "name": wf_meta[wid]["name"],
                    "is_mapped": True,
                    "options_count": wf_meta[wid].get("options_count", 0),
                    "source_categories": wf_meta[wid].get("source_categories", []),
                    "_order": len(candidates),
                }
            )

    if not candidates:
        return None, (jsonify({"error": "Select at least one Wayfair attribute to compare."}), 400)

    # Order unmapped candidates first, mapped Wayfair attributes at the end.
    candidates.sort(key=lambda c: (1 if c["is_mapped"] else 0, c["_order"]))
    for c in candidates:
        c.pop("_order", None)

    cand_id_set = {c["id"] for c in candidates}
    if raw_selected_wf_ids is None:
        selected_wf_attr_ids = [c["id"] for c in candidates]
    elif isinstance(raw_selected_wf_ids, list):
        sel_set = {str(x).strip() for x in raw_selected_wf_ids if str(x).strip() in cand_id_set}
        selected_wf_attr_ids = [c["id"] for c in candidates if c["id"] in sel_set]
    else:
        return None, (jsonify({"error": "Invalid selected_wf_attr_ids parameter."}), 400)

    active_columns = [c for c in candidates if c["id"] in set(selected_wf_attr_ids)]
    wf_indexes = {
        c["id"]: _build_wf_option_index(wf_meta[c["id"]].get("options", []))
        for c in active_columns
    }

    sb_options = options_map.get(raw_sb_attr_id, [])
    if not isinstance(sb_options, list):
        sb_options = []
    sb_options = [str(x) for x in sb_options if str(x).strip()]

    search_terms = _parse_compare_search_terms(raw_search)
    sample_seed = int(raw_seed) if isinstance(raw_seed, int) else 0

    return {
        "sb_category_id": sb_cat_id,
        "sb_category": sb_info["category"],
        "sb_attribute_id": raw_sb_attr_id,
        "sb_attribute_name": sb_attr_obj["name"],
        "sb_options": sb_options,
        "candidates": candidates,
        "active_columns": active_columns,
        "selected_wf_attr_ids": selected_wf_attr_ids,
        "wf_indexes": wf_indexes,
        "search_terms": search_terms,
        "match_filter": match_filter,
        "sample_seed": sample_seed,
    }, None


def _build_compare_rows(ctx: dict[str, Any], apply_limit: bool) -> dict[str, Any]:
    """Compute matched Wayfair option columns and match_exists for compare popup or export."""
    sb_options: list[str] = ctx["sb_options"]
    active_columns: list[dict[str, Any]] = ctx["active_columns"]
    wf_indexes: dict[str, dict[str, Any]] = ctx["wf_indexes"]
    search_terms: list[str] = ctx["search_terms"]
    match_filter: str = ctx["match_filter"]

    is_default_unfiltered = apply_limit and not search_terms and not match_filter
    if is_default_unfiltered:
        if len(sb_options) > COMPARE_DISPLAY_LIMIT:
            rng = random.Random(ctx["sample_seed"])
            sampled_indices = rng.sample(range(len(sb_options)), COMPARE_DISPLAY_LIMIT)
            candidate_options = [sb_options[i] for i in sampled_indices]
        else:
            candidate_options = list(sb_options)
        is_sampled = len(sb_options) > COMPARE_DISPLAY_LIMIT
        total_matching = len(sb_options)
    else:
        candidate_options = sb_options
        is_sampled = False
        total_matching = 0

    rows: list[dict[str, Any]] = []
    for sb_opt in candidate_options:
        if search_terms and not _matches_dynamic_option_search(sb_opt, search_terms):
            continue

        matches: dict[str, str] = {}
        has_match = False
        for col in active_columns:
            col_id = col["id"]
            matched_val = _match_sb_option_to_wf(sb_opt, wf_indexes[col_id])
            matches[col_id] = matched_val
            if matched_val:
                has_match = True

        match_exists = "Yes" if has_match else "No"
        if match_filter and match_exists != match_filter:
            continue

        if not is_default_unfiltered:
            total_matching += 1
        if apply_limit and len(rows) >= COMPARE_DISPLAY_LIMIT:
            if is_default_unfiltered:
                break
            continue

        rows.append(
            {
                "sb_option": sb_opt,
                "matches": matches,
                "match_exists": match_exists,
            }
        )

    return {
        "rows": rows,
        "total_sb_options": len(sb_options),
        "total_matching_options": total_matching,
        "displayed_count": len(rows),
        "is_sampled": is_sampled,
        "display_limit": COMPARE_DISPLAY_LIMIT,
    }


@app.route("/api/compare-options", methods=["POST"])
def compare_attribute_options() -> tuple[Response, int] | Response:
    """Compare a 1SB attribute's options dynamically against candidate Wayfair attributes."""
    ctx, err_resp = _prepare_compare_context(request.get_json(silent=True))
    if err_resp or ctx is None:
        return err_resp or (jsonify({"error": "Invalid compare request."}), 400)

    computed = _build_compare_rows(ctx, apply_limit=True)
    return jsonify(
        {
            "sb_category_id": ctx["sb_category_id"],
            "sb_category": ctx["sb_category"],
            "sb_attribute_id": ctx["sb_attribute_id"],
            "sb_attribute_name": ctx["sb_attribute_name"],
            "candidates": ctx["candidates"],
            "active_columns": ctx["active_columns"],
            "selected_wf_attr_ids": ctx["selected_wf_attr_ids"],
            "rows": computed["rows"],
            "total_sb_options": computed["total_sb_options"],
            "total_matching_options": computed["total_matching_options"],
            "displayed_count": computed["displayed_count"],
            "is_sampled": computed["is_sampled"],
            "display_limit": computed["display_limit"],
        }
    )


@app.route("/api/compare-options/export", methods=["POST"])
def export_compare_attribute_options() -> tuple[Response, int] | Response:
    """Export all matching 1SB attribute options and Wayfair comparisons with Match Exists to Excel."""
    ctx, err_resp = _prepare_compare_context(request.get_json(silent=True))
    if err_resp or ctx is None:
        return err_resp or (jsonify({"error": "Invalid compare export request."}), 400)

    computed = _build_compare_rows(ctx, apply_limit=False)
    active_columns: list[dict[str, Any]] = ctx["active_columns"]

    wb = Workbook()
    ws = wb.active
    ws.title = "Option Comparison"

    headers = [f"1SB: {ctx['sb_attribute_name']}"]
    for col in active_columns:
        suffix = " (Mapped)" if col["is_mapped"] else ""
        headers.append(f"WAYFAIR: {col['name']}{suffix}")
    headers.append("MATCH EXISTS")
    ws.append(headers)

    ws.row_dimensions[1].height = 28.35
    ws.freeze_panes = "A2"

    steel_blue_fill = PatternFill(start_color="4682B4", end_color="4682B4", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    thin_side = Side(style="thin", color="CBD5E1")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    row_font = Font(name="Calibri", size=10, color="0F172A")
    text_align = Alignment(horizontal="left", vertical="center")
    center_align = Alignment(horizontal="center", vertical="center")
    yes_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")

    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = steel_blue_fill
        cell.font = header_font
        cell.alignment = header_align
        cell.border = cell_border

    col_widths = [min(max(len(h) + 4, 14), 52) for h in headers]
    match_col_idx = len(headers)

    for row_idx, item in enumerate(computed["rows"], start=2):
        row_vals = [_safe_excel_text(item["sb_option"])]
        for col in active_columns:
            row_vals.append(_safe_excel_text(item["matches"].get(col["id"], "")))
        row_vals.append(item["match_exists"])
        ws.append(row_vals)
        ws.row_dimensions[row_idx].height = 19.84

        for c_idx, val in enumerate(row_vals, start=1):
            cell = ws.cell(row=row_idx, column=c_idx)
            cell.font = row_font
            cell.border = cell_border
            if c_idx == match_col_idx:
                cell.alignment = center_align
                if val == "Yes":
                    cell.fill = yes_fill
            else:
                cell.alignment = text_align
                cell.number_format = "@"
            col_widths[c_idx - 1] = max(col_widths[c_idx - 1], min(len(str(val)) + 4, 52))

    for col_idx, width in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = max(width, 14)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    safe_slug = re.sub(r"[^A-Za-z0-9]+", "_", ctx["sb_attribute_name"]).strip("_").lower() or "attribute"
    return Response(
        buf.getvalue(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="compare_{safe_slug}_options.xlsx"',
            "X-Content-Type-Options": "nosniff",
        },
    )


def main() -> None:
    """Run server using HOST, PORT, and DEBUG loaded from .env (with optional CLI overrides)."""
    # TODO(security): Add authentication and rate limiting before exposing beyond trusted local network.
    sync_from_inputs(force=False)
    default_host = (os.getenv("HOST") or "127.0.0.1").strip()
    default_port = _env_port(5052)
    default_debug = _env_bool("DEBUG", False)

    parser = argparse.ArgumentParser(description="1SB - Wayfair Category Attribute Mapping Server")
    parser.add_argument("--host", default=default_host, help=f"Host to bind to (default: {default_host})")
    parser.add_argument("--port", type=int, default=default_port, help=f"Port to listen on (default: {default_port})")
    args = parser.parse_args()
    app.run(host=args.host, port=args.port, debug=default_debug)


if __name__ == "__main__":
    main()
