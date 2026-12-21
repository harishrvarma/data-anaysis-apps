"""Attribute Extraction screen.

Folders:
  option-lists/  pre-uploaded attribute option files (xlsx/xls/csv)
  json-files/    designated folder for product JSON files used in extraction
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import logging
import os
import re
import threading
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from flask import Flask, Response, jsonify, render_template, request, send_file
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
OPTION_DIR = BASE_DIR / "option-lists"
JSON_DIR = BASE_DIR / "json-files"
OPTION_EXTS = {".xlsx", ".csv"}
JSON_EXT = ".json"
MAX_UPLOAD_BYTES = 1024 * 1024 * 1024  # 1 GB
PREVIEW_LIMIT = 300
SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ ()+\-\[\]]{0,180}$")

ATTR_ID_CANDIDATES = ("attribute_id", "attr_id", "id")
ATTR_CODE_CANDIDATES = ("attribute_code", "attr_code", "code")
ATTR_LABEL_CANDIDATES = ("frontend_label", "attribute_name", "attribute", "label", "name")
ATTR_OPTION_CANDIDATES = ("option", "option_value", "value", "options")

FIELD_ALIASES: dict[str, list[str]] = {
    "adjustable": ["Adjustable", "Adjustability Features"],
    "also_available": ["Also Available"],
    "arm_style": ["Arm Style"],
    "assembly_required": ["Assembly Required"],
    "availability": ["Availability"],
    "back_style": ["Back Style"],
    "bed_size": ["Bed Options", "Bed Size"],
    "bed_size_measure": ["Bed Size"],
    "bed_type": ["Bed Type"],
    "brand": ["brand", "Brand", "BRAND", "MANUFACTURER/BRAND"],
    "call_price": ["Call For Pricing"],
    "chair_design": ["Chair Design"],
    "chair_type": ["Chair Type"],
    "clock_type": ["Clock Type"],
    "collection_type": ["Collection"],
    "color": ["Color"],
    "color_gen": ["Color Group", "Color"],
    "comfort_level": ["Comfort Level"],
    "corner_type": ["Corner Type"],
    "customer_sales_rating": ["Customer Sales Rating"],
    "desk_type": ["Desk Type"],
    "fill_material": ["Fill Material"],
    "fireplace_option": ["Fireplace Option"],
    "frame_material": ["Frame Material"],
    "google_best_selling_product": ["Google Best Selling Product"],
    "gtin_reason": ["GTIN Reason"],
    "key_features": ["Key Features"],
    "layout_icon": ["Layout"],
    "layout_navigate": ["Layout"],
    "leg_style": ["Leg Style"],
    "living_room_chair_type": ["Living room chair type", "Chair Type (Livingroom)"],
    "map_violation": ["Map Violation"],
    "material_features": ["Material Features"],
    "material_group": ["Material Group"],
    "material_type": ["Material"],
    "mattress_comfort": ["Comfort Level"],
    "mattress_height": ["Mattress Height"],
    "mattress_position": ["Sleep Position"],
    "mattress_size": ["Mattress Size"],
    "mattress_thickness": ["Mattress Thickness"],
    "mattress_top": ["Mattress Top"],
    "mattress_type": ["Mattress Type"],
    "mfr_shipping_type": ["Mfr Shipping Type"],
    "number_of_drawers": ["Number Of Drawers"],
    "orientation": ["Orientation"],
    "piece_set": ["Pieces in Set", "Set Of"],
    "pillow_fill": ["Fill", "Pillow Fill"],
    "pillow_size": ["Pillow Size"],
    "power_option": ["Reclining Type"],
    "price_source": ["Lowest Price Source"],
    "price_status": ["Price Update Status"],
    "priority": ["Priority"],
    "product_config": ["Product Config"],
    "product_design": ["Product Design"],
    "ptype": ["Product Type", "PType"],
    "reclining_mechanism": ["Reclining Mechanism"],
    "reference": ["Origin Website"],
    "rug_size": ["Rug Size"],
    "seating_capacity": ["Seating Capacity"],
    "seat_height": ["Seat Height"],
    "seat_material": ["Seat Material"],
    "seat_plushness": ["Seat Plushness"],
    "shipping_method": ["Shipping Method"],
    "shipping_type": ["Shipping Type"],
    "size": ["Size"],
    "storage_options": ["Storage", "Storage Options"],
    "style": ["Style"],
    "table_base_style": ["Table Base Style"],
    "table_height": ["Table Height", "Table Height (inch)"],
    "table_top_shape": ["Table Top Shape"],
    "tailoring": ["Tailoring"],
    "television_fit_size": ["Television Fit Size"],
    "top_seller": ["Top Seller"],
    "type_group": ["Type Group"],
    "unit": ["Unit"],
    "upholstery_material": ["Upholstery Material"],
    "virtual_style": ["Virtual Styles"],
    "wood_tone": ["Wood Tone"],
    "wts_gc_type": ["Gift Card Type"],
}

TEXT_FALLBACK_FIELDS = ("Name", "Short Description", "Description")

DETAIL_FIELD_PRIORITY = (
    "brand",
    "Brand",
    "Name",
    "mpn",
    "MPN",
    "Part Number",
    "part_number",
    "category",
    "Category",
    "Product Type",
    "Type Group",
    "Collection",
    "Style",
    "Color",
    "Color Group",
    "Material",
    "Material Group",
    "Upholstery Material",
    "Frame Material",
    "Bed Size",
    "Bed Type",
    "Back Style",
    "Arm Style",
    "Short Description",
    "Description",
    "SKU",
    "web_id",
)

# Size/type attributes should only be inferred from product text when the
# item category actually belongs to that product family.
CATEGORY_GATES: dict[str, tuple[str, ...]] = {
    "bed_size": ("bed",),
    "bed_size_measure": ("bed",),
    "bed_type": ("bed",),
    "mattress_size": ("mattress",),
    "mattress_height": ("mattress",),
    "mattress_thickness": ("mattress",),
    "mattress_top": ("mattress",),
    "mattress_type": ("mattress",),
    "mattress_comfort": ("mattress",),
    "mattress_position": ("mattress",),
    "pillow_size": ("pillow",),
    "pillow_fill": ("pillow",),
    "rug_size": ("rug",),
    "television_fit_size": ("tv", "television", "entertainment"),
    "table_top_shape": ("table",),
    "table_base_style": ("table",),
    "table_height": ("table", "desk"),
    "desk_type": ("desk",),
    "chair_type": ("chair", "stool"),
    "living_room_chair_type": ("chair",),
    "fireplace_option": ("fireplace", "media", "tv"),
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

app = Flask(__name__, template_folder="templates", static_folder="static")
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.jinja_env.auto_reload = True


@app.errorhandler(RequestEntityTooLarge)
def handle_request_too_large(_exc: RequestEntityTooLarge):
    limit_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
    return jsonify({
        "error": f"JSON file is too large. Max upload size is {limit_mb} MB.",
    }), 413


_LOCK = threading.Lock()
_OPTION_CACHE: dict[str, dict[str, Any]] = {}
_JSON_CACHE: dict[str, dict[str, Any]] = {}
_RESULT_CACHE: dict[str, dict[str, Any]] = {}


def _ensure_dirs() -> None:
    OPTION_DIR.mkdir(parents=True, exist_ok=True)
    JSON_DIR.mkdir(parents=True, exist_ok=True)


def _env_port(default: int = 5054) -> int:
    raw = (os.getenv("PORT") or "").strip()
    if not raw:
        return default
    port = int(raw)
    if not (1 <= port <= 65535):
        raise ValueError("PORT must be between 1 and 65535.")
    return port


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _safe_name(name: str) -> str:
    cleaned = Path(str(name or "")).name.strip()
    if not cleaned or not SAFE_NAME_RE.match(cleaned):
        raise ValueError("Invalid file name.")
    return cleaned


def _option_path(name: str) -> Path:
    path = (OPTION_DIR / _safe_name(name)).resolve()
    if path.parent != OPTION_DIR.resolve():
        raise ValueError("Invalid option-list path.")
    if path.suffix.lower() not in OPTION_EXTS:
        raise ValueError("Option list must be an Excel or CSV file.")
    return path


def _json_path(name: str) -> Path:
    path = (JSON_DIR / _safe_name(name)).resolve()
    if path.parent != JSON_DIR.resolve():
        raise ValueError("Invalid JSON file path.")
    if path.suffix.lower() != JSON_EXT:
        raise ValueError("Only JSON files are allowed.")
    return path


def _list_files(folder: Path, suffixes: set[str]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not folder.exists():
        return rows
    for path in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
        if not path.is_file() or path.suffix.lower() not in suffixes:
            continue
        stat = path.stat()
        rows.append(
            {
                "name": path.name,
                "size": stat.st_size,
                "modified": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            }
        )
    return rows


def _normalize(value: Any) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _iter_option_rows(path: Path):
    suffix = path.suffix.lower()
    if suffix in {".xlsx", ".xls"}:
        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            ws = wb.active
            for row in ws.iter_rows(values_only=True):
                yield row
        finally:
            wb.close()
        return

    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.reader(handle):
            yield tuple(row)


def _pick_header_index(header: tuple[Any, ...], candidates: tuple[str, ...]) -> int | None:
    mapping = {str(cell).strip().lower(): idx for idx, cell in enumerate(header) if cell is not None}
    for candidate in candidates:
        if candidate in mapping:
            return mapping[candidate]
    return None


def _load_option_index(path: Path) -> dict[str, Any]:
    cache_key = str(path)
    mtime = path.stat().st_mtime
    with _LOCK:
        cached = _OPTION_CACHE.get(cache_key)
        if cached and cached.get("mtime") == mtime:
            return cached

    rows_iter = iter(_iter_option_rows(path))
    header = next(rows_iter, None)
    if not header:
        payload = {"mtime": mtime, "attributes": [], "by_id": {}}
        with _LOCK:
            _OPTION_CACHE[cache_key] = payload
        return payload

    id_idx = _pick_header_index(header, ATTR_ID_CANDIDATES)
    code_idx = _pick_header_index(header, ATTR_CODE_CANDIDATES)
    label_idx = _pick_header_index(header, ATTR_LABEL_CANDIDATES)
    option_idx = _pick_header_index(header, ATTR_OPTION_CANDIDATES)
    if option_idx is None:
        option_idx = len(header) - 1
    if label_idx is None:
        label_idx = code_idx if code_idx is not None else 0

    attributes: dict[str, dict[str, Any]] = {}
    order: list[str] = []

    for row in rows_iter:
        if not row:
            continue
        option = ""
        if option_idx < len(row) and row[option_idx] is not None:
            option = str(row[option_idx]).strip()
        if not option or option.lower() == "nan":
            continue

        attr_id = ""
        if id_idx is not None and id_idx < len(row) and row[id_idx] is not None:
            attr_id = str(row[id_idx]).strip()
        code = ""
        if code_idx is not None and code_idx < len(row) and row[code_idx] is not None:
            code = str(row[code_idx]).strip()
        label = ""
        if label_idx is not None and label_idx < len(row) and row[label_idx] is not None:
            label = str(row[label_idx]).strip()
        if not label:
            label = code or attr_id or "Attribute"
        key = attr_id or code or label
        if key not in attributes:
            attributes[key] = {
                "id": key,
                "attribute_id": attr_id,
                "code": code,
                "label": label,
                "options": [],
                "option_set": set(),
                "norm_options": {},
                "max_words": 1,
            }
            order.append(key)
        bucket = attributes[key]
        if option not in bucket["option_set"]:
            bucket["option_set"].add(option)
            bucket["options"].append(option)
            norm = _normalize(option)
            if norm and norm not in bucket["norm_options"]:
                bucket["norm_options"][norm] = option
            bucket["max_words"] = max(bucket["max_words"], len(norm.split()) if norm else 1)

    label_counts = Counter(attributes[key]["label"] for key in order)
    public_attrs = []
    by_id: dict[str, Any] = {}
    for key in order:
        attr = attributes[key]
        display = attr["label"]
        if label_counts[attr["label"]] > 1 and attr["code"]:
            display = f"{attr['label']} ({attr['code']})"
        public = {
            "id": attr["id"],
            "attribute_id": attr["attribute_id"],
            "code": attr["code"],
            "label": attr["label"],
            "display": display,
            "option_count": len(attr["options"]),
        }
        public_attrs.append(public)
        by_id[attr["id"]] = {
            **public,
            "norm_options": attr["norm_options"],
            "max_words": min(attr["max_words"], 8),
            "short_options": {norm for norm in attr["norm_options"] if len(norm) < 3},
        }

    material_codes = {
        "material_type",
        "material_group",
        "upholstery_material",
        "frame_material",
        "seat_material",
        "fill_material",
        "material_features",
    }
    material_option_norms = set()
    for attr in by_id.values():
        if attr.get("code") in material_codes:
            material_option_norms.update(attr.get("norm_options") or {})
    payload = {
        "mtime": mtime,
        "attributes": public_attrs,
        "by_id": by_id,
        "material_option_norms": material_option_norms,
    }
    with _LOCK:
        _OPTION_CACHE[cache_key] = payload
    logger.info("Loaded %s attributes from %s", len(public_attrs), path.name)
    return payload


def _item_brand(item: dict[str, Any]) -> str:
    for key in ("brand", "Brand", "BRAND"):
        value = item.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return "Unknown"


def _item_mpn(item: dict[str, Any]) -> str:
    for key in ("mpn", "MPN", "part_number", "Part Number"):
        value = item.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return ""


def _item_category(item: dict[str, Any]) -> str:
    for key in ("category", "Category"):
        value = item.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return ""


def _coerce_items(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if isinstance(data, dict):
        for key in ("items", "products", "data", "rows", "records"):
            value = data.get(key)
            if isinstance(value, list):
                return [row for row in value if isinstance(row, dict)]
        if all(isinstance(v, dict) for v in data.values()):
            return list(data.values())
    raise ValueError("JSON file must contain a list of product items.")


def _load_json_items(path: Path) -> dict[str, Any]:
    cache_key = str(path)
    mtime = path.stat().st_mtime
    with _LOCK:
        cached = _JSON_CACHE.get(cache_key)
        if cached and cached.get("mtime") == mtime:
            return cached

    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    items = _coerce_items(data)
    brands: dict[str, int] = defaultdict(int)
    for item in items:
        brands[_item_brand(item)] += 1
    brand_rows = [
        {"brand": brand, "total_items": count}
        for brand, count in sorted(brands.items(), key=lambda kv: kv[0].lower())
    ]
    payload = {
        "mtime": mtime,
        "items": items,
        "item_count": len(items),
        "brands": brand_rows,
    }
    with _LOCK:
        _JSON_CACHE[cache_key] = payload
    logger.info("Loaded %s items / %s brands from %s", len(items), len(brand_rows), path.name)
    return payload


def _lookup_item_field(item: dict[str, Any], keys: list[str]) -> tuple[str, str]:
    lowered = {str(k).strip().lower(): k for k in item.keys()}
    for key in keys:
        actual = lowered.get(key.strip().lower())
        if actual is None:
            continue
        value = item.get(actual)
        if value in (None, ""):
            continue
        return str(actual), str(value).strip()
    return "", ""


def _lookup_item_value(item: dict[str, Any], keys: list[str]) -> str:
    return _lookup_item_field(item, keys)[1]


def _item_context_text(item: dict[str, Any]) -> str:
    parts = [
        _item_category(item),
        _lookup_item_value(item, ["Product Type", "Type Group", "Name"]),
    ]
    return " ".join(part for part in parts if part).lower()


def _category_allows_fallback(item: dict[str, Any], attr: dict[str, Any]) -> bool:
    gates = CATEGORY_GATES.get(str(attr.get("code") or ""))
    if not gates:
        return True
    hay = _item_context_text(item)
    return any(gate in hay for gate in gates)


def _attribute_mapped_field(item: dict[str, Any], attr: dict[str, Any]) -> tuple[str, str]:
    keys: list[str] = []
    code = str(attr.get("code") or "")
    label = str(attr.get("label") or "")
    keys.extend(FIELD_ALIASES.get(code, []))
    if label:
        keys.append(label)
    if code:
        keys.append(code)
        keys.append(code.replace("_", " "))
    return _lookup_item_field(item, keys)


def _fallback_field_ngrams(item: dict[str, Any]) -> list[tuple[str, dict[int, list[str]]]]:
    fields: list[tuple[str, dict[int, list[str]]]] = []
    for field in TEXT_FALLBACK_FIELDS:
        actual, text = _lookup_item_field(item, [field])
        if text:
            fields.append((actual, _ngrams_by_size(text)))
    return fields


def _split_parts(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"[,/;|]+", text) if part.strip()]


def _canonical_option(norm: str, norm_options: dict[str, str]) -> str:
    if not norm:
        return ""
    if norm in norm_options:
        return norm_options[norm]
    if norm.endswith("s") and norm[:-1] in norm_options:
        return norm_options[norm[:-1]]
    plural = f"{norm}s"
    if plural in norm_options:
        return norm_options[plural]
    return ""


def _match_options(
    text: str,
    attr: dict[str, Any],
    from_field: bool,
    blocked_norms: set[str] | None = None,
) -> list[str]:
    if not text:
        return []
    norm_options: dict[str, str] = attr["norm_options"]
    matches: list[str] = []
    seen: set[str] = set()

    blocked_norms = blocked_norms or set()

    def add(canonical: str) -> None:
        if not canonical or canonical in seen:
            return
        if not from_field and _normalize(canonical) in blocked_norms:
            return
        seen.add(canonical)
        matches.append(canonical)

    add(_canonical_option(_normalize(text), norm_options))

    max_words = max(1, int(attr.get("max_words") or 1))
    short_options = attr.get("short_options") or set()

    def match_chunk(chunk: str) -> None:
        add(_canonical_option(_normalize(chunk), norm_options))
        if _canonical_option(_normalize(chunk), norm_options):
            return
        tokens = [tok for tok in re.split(r"[^a-z0-9]+", chunk.lower()) if tok]
        found = False
        for size in range(min(max_words, len(tokens)), 0, -1):
            for idx in range(0, len(tokens) - size + 1):
                phrase = " ".join(tokens[idx : idx + size])
                canonical = _canonical_option(phrase, norm_options)
                if not canonical:
                    continue
                if not from_field and phrase in short_options:
                    continue
                add(canonical)
                found = True
            if found:
                break

    parts = _split_parts(text)
    if len(parts) > 1:
        for part in parts:
            match_chunk(part)
        if matches:
            return matches

    match_chunk(text)
    return matches


MATERIAL_ATTR_CODES = {
    "material_type",
    "material_group",
    "upholstery_material",
    "frame_material",
    "seat_material",
    "fill_material",
    "material_features",
}


def _ngrams_by_size(text: str, max_words: int = 8) -> dict[int, list[str]]:
    tokens = [tok for tok in re.split(r"[^a-z0-9]+", text.lower()) if tok]
    grouped: dict[int, list[str]] = {}
    limit = min(max_words, len(tokens))
    for size in range(1, limit + 1):
        grouped[size] = [" ".join(tokens[idx : idx + size]) for idx in range(0, len(tokens) - size + 1)]
    return grouped


def _match_fallback_ngrams(
    ngrams: dict[int, list[str]],
    attr: dict[str, Any],
    blocked_norms: set[str],
) -> list[str]:
    matches: list[str] = []
    seen: set[str] = set()
    short_options = attr.get("short_options") or set()
    max_words = max(1, int(attr.get("max_words") or 1))
    for size in range(max_words, 0, -1):
        for phrase in ngrams.get(size, []):
            canonical = _canonical_option(phrase, attr["norm_options"])
            if not canonical or canonical in seen:
                continue
            if phrase in short_options:
                continue
            if _normalize(canonical) in blocked_norms:
                continue
            seen.add(canonical)
            matches.append(canonical)
        if matches:
            break
    return matches


def _sort_matches_longest_first(matches: list[str]) -> list[str]:
    return sorted(matches, key=lambda value: (-len(value), value.lower()))


def _extract_attribute_value(
    item: dict[str, Any],
    attr: dict[str, Any],
    material_option_norms: set[str] | None = None,
    fallback_fields: list[tuple[str, dict[int, list[str]]]] | None = None,
) -> tuple[str, list[str]]:
    field_name, source = _attribute_mapped_field(item, attr)
    if source:
        matches = _match_options(source, attr, from_field=True)
        if matches:
            return ", ".join(_sort_matches_longest_first(matches)), [field_name]
        return "", []

    if not _category_allows_fallback(item, attr):
        return "", []

    blocked = set()
    if str(attr.get("code") or "") not in MATERIAL_ATTR_CODES:
        blocked = material_option_norms or set()

    matches: list[str] = []
    sources: list[str] = []
    seen: set[str] = set()
    for actual, ngrams in fallback_fields or []:
        found = _match_fallback_ngrams(ngrams, attr, blocked)
        new_matches = [value for value in found if value not in seen]
        if not new_matches:
            continue
        for value in new_matches:
            seen.add(value)
            matches.append(value)
        sources.append(actual)
    if matches:
        return ", ".join(_sort_matches_longest_first(matches)), sources
    return "", []


def _item_detail_fields(item: dict[str, Any], highlight_fields: set[str]) -> list[dict[str, str]]:
    ordered: list[dict[str, str]] = []
    seen: set[str] = set()

    def add_field(key: str) -> None:
        if key in seen or key not in item:
            return
        value = item.get(key)
        if value in (None, "", [], {}):
            if key not in highlight_fields:
                return
            text = ""
        else:
            text = str(value).strip()
            if not text and key not in highlight_fields:
                return
        seen.add(key)
        ordered.append({"field": key, "value": text})

    for key in DETAIL_FIELD_PRIORITY:
        add_field(key)
    for key in sorted(highlight_fields, key=str.lower):
        add_field(key)
    for key in sorted((str(k) for k in item.keys()), key=str.lower):
        if key in seen:
            continue
        value = item.get(key)
        if value in (None, "", [], {}):
            continue
        text = str(value).strip()
        if not text or len(text) > 1200:
            continue
        if key.lower() in {"product_id", "gtin", "price", "msrp", "map price", "weight", "depth", "width", "height"}:
            add_field(key)
            if len(ordered) >= 40:
                break
    return ordered


def _run_extraction(
    json_name: str,
    option_name: str,
    attribute_ids: list[str],
    brands: list[str],
) -> dict[str, Any]:
    option_index = _load_option_index(_option_path(option_name))
    json_data = _load_json_items(_json_path(json_name))
    selected_attrs = []
    for attr_id in attribute_ids:
        attr = option_index["by_id"].get(attr_id)
        if attr:
            selected_attrs.append(attr)
    if not selected_attrs:
        raise ValueError("Select at least one valid attribute.")

    brand_set = {brand.strip() for brand in brands if str(brand).strip()}
    if not brand_set:
        raise ValueError("Select at least one brand.")

    rows: list[dict[str, Any]] = []
    for item in json_data["items"]:
        brand = _item_brand(item)
        if brand not in brand_set:
            continue
        row = {
            "brand": brand,
            "mpn": _item_mpn(item),
            "category": _item_category(item),
            "attributes": {},
            "sources": {},
            "source_fields": {},
        }
        fallback_fields = _fallback_field_ngrams(item)
        material_norms = option_index.get("material_option_norms") or set()
        highlight: set[str] = set()
        for attr in selected_attrs:
            value, source_list = _extract_attribute_value(
                item,
                attr,
                material_norms,
                fallback_fields,
            )
            row["attributes"][attr["id"]] = value
            row["sources"][attr["id"]] = ", ".join(source_list)
            row["source_fields"][attr["id"]] = source_list
            highlight.update(source_list)
        row["fields"] = _item_detail_fields(item, highlight)
        rows.append(row)

    rows.sort(key=lambda row: (str(row["brand"]).lower(), str(row["mpn"]).lower(), str(row["category"]).lower()))

    result_id = uuid.uuid4().hex
    payload = {
        "result_id": result_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "json_file": json_name,
        "option_file": option_name,
        "attributes": [
            {
                "id": attr["id"],
                "label": attr["display"],
                "name": attr["label"],
                "code": attr["code"],
            }
            for attr in selected_attrs
        ],
        "brands": sorted(brand_set, key=str.lower),
        "total_items": len(rows),
        "rows": rows,
    }
    with _LOCK:
        _RESULT_CACHE[result_id] = payload
        if len(_RESULT_CACHE) > 8:
            oldest = sorted(_RESULT_CACHE.items(), key=lambda kv: kv[1]["created_at"])[0][0]
            _RESULT_CACHE.pop(oldest, None)
    return payload


def _workbook_from_result(result: dict[str, Any]) -> Workbook:
    wb = Workbook()
    ws = wb.active
    ws.title = "Extraction"
    headers = ["Brand", "MPN", "Category"]
    for attr in result["attributes"]:
        headers.append(attr["label"])
        headers.append(f"{attr['label']} Source")
    header_fill = PatternFill("solid", fgColor="1D4ED8")
    header_font = Font(color="FFFFFF", bold=True)
    for col, header in enumerate(headers, start=1):
        cell = ws.cell(1, col, header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for row_idx, row in enumerate(result["rows"], start=2):
        ws.cell(row_idx, 1, row["brand"])
        ws.cell(row_idx, 2, row["mpn"])
        ws.cell(row_idx, 3, row["category"])
        col_idx = 4
        sources = row.get("sources") or {}
        for attr in result["attributes"]:
            source_value = sources.get(attr["id"], "")
            if isinstance(source_value, list):
                source_value = ", ".join(str(part) for part in source_value if part)
            ws.cell(row_idx, col_idx, row["attributes"].get(attr["id"], ""))
            ws.cell(row_idx, col_idx + 1, source_value)
            col_idx += 2

    widths = [22, 20, 36] + [24, 22] * len(result["attributes"])
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(1, len(result['rows']) + 1)}"
    ws.freeze_panes = "A2"
    return wb


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/bootstrap")
def api_bootstrap():
    _ensure_dirs()
    option_files = _list_files(OPTION_DIR, OPTION_EXTS)
    json_files = _list_files(JSON_DIR, {JSON_EXT})
    attributes = []
    selected_option = option_files[0]["name"] if option_files else ""
    if selected_option:
        attributes = _load_option_index(_option_path(selected_option))["attributes"]
    return jsonify(
        {
            "option_files": option_files,
            "json_files": json_files,
            "selected_option_file": selected_option,
            "attributes": attributes,
        }
    )


@app.route("/api/attributes")
def api_attributes():
    try:
        name = request.args.get("file") or ""
        if not name:
            files = _list_files(OPTION_DIR, OPTION_EXTS)
            name = files[0]["name"] if files else ""
        if not name:
            return jsonify({"file": "", "attributes": []})
        path = _option_path(name)
        if not path.exists():
            return jsonify({"error": "Attribute option file not found."}), 404
        index = _load_option_index(path)
        return jsonify({"file": path.name, "attributes": index["attributes"]})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/json-files")
def api_json_files():
    return jsonify({"files": _list_files(JSON_DIR, {JSON_EXT})})


@app.route("/api/json-files/upload", methods=["POST"])
def api_upload_json():
    _ensure_dirs()
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        return jsonify({"error": "Choose a JSON file to upload."}), 400
    original = Path(uploaded.filename).name
    safe = secure_filename(original)
    if not safe.lower().endswith(JSON_EXT):
        return jsonify({"error": "Only .json files can be uploaded."}), 400
    try:
        dest = _json_path(safe)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    raw = uploaded.read()
    if not raw:
        return jsonify({"error": "Uploaded file is empty."}), 400
    try:
        parsed = json.loads(raw.decode("utf-8-sig"))
        _coerce_items(parsed)
    except Exception:
        return jsonify({"error": "Uploaded file is not valid product JSON."}), 400

    dest.write_bytes(raw)
    with _LOCK:
        _JSON_CACHE.pop(str(dest), None)
    files = _list_files(JSON_DIR, {JSON_EXT})
    return jsonify({"ok": True, "file": dest.name, "files": files})


@app.route("/api/json-files/<name>", methods=["DELETE"])
def api_delete_json(name: str):
    try:
        path = _json_path(name)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not path.exists():
        return jsonify({"error": "Selected file was not found."}), 404
    path.unlink()
    with _LOCK:
        _JSON_CACHE.pop(str(path), None)
    return jsonify({"ok": True, "files": _list_files(JSON_DIR, {JSON_EXT})})


@app.route("/api/json-files/<name>/brands")
def api_json_brands(name: str):
    try:
        path = _json_path(name)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not path.exists():
        return jsonify({"error": "Selected JSON file was not found."}), 404
    try:
        data = _load_json_items(path)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except json.JSONDecodeError:
        return jsonify({"error": "Selected file is not valid JSON."}), 400
    return jsonify(
        {
            "file": path.name,
            "item_count": data["item_count"],
            "brand_count": len(data["brands"]),
            "brands": data["brands"],
        }
    )


@app.route("/api/extract", methods=["POST"])
def api_extract():
    payload = request.get_json(silent=True) or {}
    json_name = str(payload.get("json_file") or "").strip()
    option_name = str(payload.get("option_file") or "").strip()
    attribute_ids = [str(v) for v in (payload.get("attributes") or []) if str(v).strip()]
    brands = [str(v) for v in (payload.get("brands") or []) if str(v).strip()]

    if not attribute_ids:
        return jsonify({"error": "Select at least one attribute from the left panel."}), 400
    if not json_name:
        return jsonify({"error": "Select one JSON file from the dropdown."}), 400
    if not brands:
        return jsonify({"error": "Select at least one brand from the brand listing."}), 400
    if not option_name:
        files = _list_files(OPTION_DIR, OPTION_EXTS)
        option_name = files[0]["name"] if files else ""
    if not option_name:
        return jsonify({"error": "No pre-uploaded attribute option list is available."}), 400

    try:
        result = _run_extraction(json_name, option_name, attribute_ids, brands)
    except FileNotFoundError:
        return jsonify({"error": "Selected file was not found."}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except json.JSONDecodeError:
        return jsonify({"error": "Selected file is not valid JSON."}), 400

    brand_ids = {attr["id"] for attr in result["attributes"] if attr.get("code") == "brand"}
    non_brand_selected = [attr for attr in result["attributes"] if attr["id"] not in brand_ids]

    def _row_has_match(row: dict[str, Any]) -> bool:
        if non_brand_selected:
            return any(row["attributes"].get(attr["id"]) for attr in non_brand_selected)
        return any(row["attributes"].values())

    matched_rows = [row for row in result["rows"] if _row_has_match(row)]
    preview = matched_rows[:PREVIEW_LIMIT]
    if len(preview) < PREVIEW_LIMIT:
        matched_ids = {id(row) for row in preview}
        for row in result["rows"]:
            if id(row) in matched_ids:
                continue
            preview.append(row)
            if len(preview) >= PREVIEW_LIMIT:
                break
    return jsonify(
        {
            "result_id": result["result_id"],
            "json_file": result["json_file"],
            "option_file": result["option_file"],
            "attributes": result["attributes"],
            "brands": result["brands"],
            "total_items": result["total_items"],
            "matched_items": len(matched_rows),
            "preview_count": len(preview),
            "rows": preview,
        }
    )


LLM_CSV_HEADERS = [
    "Source File",
    "Product ID",
    "Brand",
    "Attribute Key",
    "Attribute Name",
    "Status",
    "Confidence",
    "Exact Value",
    "Catalog Value",
    "Near Value",
    "Match Score",
    "Evidence Quote",
    "Evidence Key",
    "Reason",
    "Updated At",
    "Elapsed Seconds",
    "Time Breakdown",
]

EVIDENCE_QUOTE_MAX = 200


def _match_count(value: str) -> int:
    return len([part.strip() for part in str(value or "").split(",") if part.strip()])


def _truncate_evidence(text: str, limit: int = EVIDENCE_QUOTE_MAX) -> str:
    cleaned = " ".join(str(text or "").split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(0, limit - 3)].rstrip() + "..."


def _evidence_fields(row: dict[str, Any], attr_id: str) -> tuple[str, str]:
    source_fields = list((row.get("source_fields") or {}).get(attr_id) or [])
    if not source_fields:
        return "", ""
    field_map = {
        str(entry.get("field") or ""): str(entry.get("value") or "")
        for entry in (row.get("fields") or [])
        if isinstance(entry, dict)
    }
    quotes: list[str] = []
    keys: list[str] = []
    for field_name in source_fields:
        name = str(field_name or "").strip()
        if not name:
            continue
        keys.append(name)
        quotes.append(f"{name}: {_truncate_evidence(field_map.get(name, ''))}")
    return " | ".join(quotes), "; ".join(keys)


def _llm_csv_rows(result: dict[str, Any]) -> list[list[Any]]:
    source_file = str(result.get("json_file") or "")
    rows_out: list[list[Any]] = []
    for row in result.get("rows") or []:
        field_values = row.get("attributes") or {}
        for attr in result.get("attributes") or []:
            attr_id = str(attr.get("id") or "")
            value = str(field_values.get(attr_id) or "")
            count = _match_count(value)
            if count == 0:
                status = "NOT_FOUND"
                confidence: Any = ""
            elif count == 1:
                status = "FOUND"
                confidence = 100
            else:
                status = "REVIEW_REQUIRED"
                confidence = 50
            evidence_quote, evidence_key = _evidence_fields(row, attr_id)
            rows_out.append([
                source_file,
                row.get("mpn") or "",
                row.get("brand") or "",
                attr.get("code") or "",
                attr.get("name") or attr.get("label") or "",
                status,
                confidence,
                "",  # Exact Value
                value,  # Catalog Value
                "",  # Near Value
                confidence,
                evidence_quote,
                evidence_key,
                "",
                "",
                "",
                "",
            ])
    return rows_out


def _csv_from_result(result: dict[str, Any]) -> io.BytesIO:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(LLM_CSV_HEADERS)
    writer.writerows(_llm_csv_rows(result))
    encoded = io.BytesIO(buffer.getvalue().encode("utf-8-sig"))
    encoded.seek(0)
    return encoded


@app.route("/api/export")
def api_export():
    result_id = str(request.args.get("result_id") or "").strip()
    if not result_id:
        return jsonify({"error": "Run Execute before exporting results."}), 400
    with _LOCK:
        result = _RESULT_CACHE.get(result_id)
    if not result:
        return jsonify({"error": "Extraction results expired. Run Execute again."}), 404

    wb = _workbook_from_result(result)
    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    filename = f"attribute-extraction-{stamp}.xlsx"
    return send_file(
        buffer,
        as_attachment=True,
        download_name=filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.route("/api/export-llm")
def api_export_llm():
    result_id = str(request.args.get("result_id") or "").strip()
    if not result_id:
        return jsonify({"error": "Run Execute before exporting results."}), 400
    with _LOCK:
        result = _RESULT_CACHE.get(result_id)
    if not result:
        return jsonify({"error": "Extraction results expired. Run Execute again."}), 404

    buffer = _csv_from_result(result)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    filename = f"attribute-extraction-llm-{stamp}.csv"
    return send_file(
        buffer,
        as_attachment=True,
        download_name=filename,
        mimetype="text/csv",
    )


def main() -> None:
    """Run server using HOST, PORT, and DEBUG loaded from .env (with optional CLI overrides)."""
    _ensure_dirs()
    default_host = (os.getenv("HOST") or "0.0.0.0").strip()
    default_port = _env_port(5054)
    default_debug = _env_bool("DEBUG", False)
    parser = argparse.ArgumentParser(description="Attribute Extraction Screen")
    parser.add_argument("--host", default=default_host, help=f"Host to bind to (default: {default_host})")
    parser.add_argument("--port", type=int, default=default_port, help=f"Port to listen on (default: {default_port})")
    args = parser.parse_args()
    logger.info("Attribute Extraction running at http://%s:%s", args.host, args.port)
    app.run(host=args.host, port=args.port, debug=default_debug, threaded=True)


if __name__ == "__main__":
    main()
