"""Custom format builder, name generation engine, and sequential uniqueness processor."""

from __future__ import annotations

import html
import json
import re
from collections import Counter
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from .config import APPROVED_ATTR_TO_EXTRACTED_LABEL

ALLOWED_CONNECTORS: Set[str] = {"in", "with", "and"}
_EMPTY_MARKERS: Set[str] = {"", "nan", "none", "null", "n/a", "na", "-"}
_MULTI_SPACE_RE = re.compile(r"\s+")
_COLLECTION_SUFFIX_RE = re.compile(r"(?:\s*[-–/]\s*|\s+)collecti+on\b\.?$", re.IGNORECASE)
_COLLECTION_ONLY_RE = re.compile(r"^collecti+on\b\.?$", re.IGNORECASE)

# Reverse & extended attribute-name aliases so format attributes resolve cleanly against enabled_products specs
_EXTRA_ATTR_ALIASES: Dict[str, List[str]] = {
    "ptype": ["Product Type", "ptype"],
    "product type": ["PType", "ptype"],
    "chair type (livingroom)": ["Living room chair type", "living_room_chair_type"],
    "living room chair type": ["Chair Type (Livingroom)", "living_room_chair_type"],
    "adjustability features": ["Adjustable", "adjustable"],
    "adjustable": ["Adjustability Features", "adjustable"],
    "key features": ["Additional Features", "key_features"],
    "additional features": ["Key Features", "key_features"],
    "height": ["Table Height Option", "Table Height", "table_height"],
    "table height option": ["Height", "table_height"],
    "seat height": ["Seat Height Option", "seat_height"],
    "seat height option": ["Seat Height", "seat_height"],
    "reclining type": ["Power Option", "power_option", "Reclining"],
    "fill": ["Pillow Fill", "pillow_fill"],
    "sleep position": ["Mattress Position", "mattress_position"],
    "storage": ["Storage Options", "storage_options"],
    "bed options": ["Bed Size", "bed_size"],
    "set_of": ["Set Of", "Pieces in Set", "set_of"],
    "reclining": ["Reclining", "Reclining Type", "reclining"],
}


class NameGenCancelledError(Exception):
    """Raised when a running name generation batch is stopped by the user."""


def normalize_name_key(text: str) -> str:
    """Normalize a product name for case-insensitive uniqueness and grouping comparisons."""
    return _MULTI_SPACE_RE.sub(" ", str(text or "").strip()).lower()


def clean_collection_value(raw_val: Any) -> str:
    """
    Strip repeated boilerplate 'Collection' / 'Collectiion' suffixes from Collection values
    (aligned with attribute_analyser.py collection suffix stripping).
    """
    if raw_val is None:
        return ""
    text = _MULTI_SPACE_RE.sub(" ", html.unescape(str(raw_val)).strip())
    if not text or text.lower() in _EMPTY_MARKERS:
        return ""

    cleaned_parts: List[str] = []
    for raw_part in text.split(","):
        part = _MULTI_SPACE_RE.sub(" ", raw_part.strip())
        if not part or part.lower() in _EMPTY_MARKERS:
            continue
        while True:
            updated = _COLLECTION_SUFFIX_RE.sub("", part).strip(" -–/,")
            if updated == part:
                break
            part = updated
        if not part or _COLLECTION_ONLY_RE.match(part) or part.lower() in _EMPTY_MARKERS:
            continue
        cleaned_parts.append(part)

    return " ".join(cleaned_parts).strip()


def clean_attribute_value(attr_name: str, raw_val: Any) -> str:
    """Clean a raw attribute value from enabled_products for human-readable name generation."""
    if raw_val is None:
        return ""
    text = _MULTI_SPACE_RE.sub(" ", html.unescape(str(raw_val)).strip())
    if not text or text.lower() in _EMPTY_MARKERS:
        return ""

    a_low = str(attr_name or "").strip().lower()
    if a_low in {"collection", "collection_type"}:
        return clean_collection_value(text)

    return text


def normalize_format_tokens(raw_tokens: Any) -> List[Dict[str, str]]:
    """Canonicalize raw token dictionaries received from client JSON."""
    if not isinstance(raw_tokens, list):
        return []
    out: List[Dict[str, str]] = []
    for item in raw_tokens:
        if not isinstance(item, dict):
            continue
        t_type = str(item.get("type") or "").strip().lower()
        if t_type == "attr":
            val = _MULTI_SPACE_RE.sub(" ", str(item.get("value") or "").strip())
            if val:
                out.append({"type": "attr", "value": val})
        elif t_type == "priority":
            out.append({"type": "priority"})
        elif t_type == "connector":
            val = str(item.get("value") or "").strip().lower()
            if val in ALLOWED_CONNECTORS:
                out.append({"type": "connector", "value": val})
        elif t_type == "custom":
            val = _MULTI_SPACE_RE.sub(" ", str(item.get("value") or "").strip())
            out.append({"type": "custom", "value": val})
    return out


def validate_format_tokens(raw_tokens: Any) -> Tuple[bool, str, List[Dict[str, str]]]:
    """
    Validate a format token sequence:
      - Must have at least 1 token and at least 1 attribute token.
      - Custom text tokens must not be blank.
      - Priority tokens must sit strictly between two different attribute tokens
        (never at start/end, never adjacent to connectors, custom text, or another priority).
    """
    if not isinstance(raw_tokens, list) or len(raw_tokens) == 0:
        return False, "Format cannot be empty. Select attributes to make a format.", []

    tokens = normalize_format_tokens(raw_tokens)
    if len(tokens) != len(raw_tokens):
        return False, "Format contains unsupported or empty elements.", []

    if not any(t["type"] == "attr" for t in tokens):
        return False, "Select at least one attribute to make a format.", []

    for idx, tok in enumerate(tokens):
        if tok["type"] == "custom" and not tok.get("value", "").strip():
            return False, "Custom text boxes cannot be empty. Type text and save or remove the empty box.", []
        if tok["type"] == "priority":
            if idx == 0 or idx == len(tokens) - 1:
                return False, "Priority must be placed between two attributes (not at the start or end).", []
            left = tokens[idx - 1]
            right = tokens[idx + 1]
            if left["type"] != "attr" or right["type"] != "attr":
                return (
                    False,
                    "Priority can only be used between two attributes, not with 'in', 'with', 'and', or custom text.",
                    [],
                )
            if left["value"].strip().lower() == right["value"].strip().lower():
                return False, "Priority must connect two different attributes.", []

    return True, "", tokens


def format_signature(tokens: List[Dict[str, str]]) -> str:
    """Return canonical signature string for exact duplicate format detection."""
    sig_parts = [
        (t["type"], _MULTI_SPACE_RE.sub(" ", str(t.get("value", "")).strip()).lower())
        for t in tokens
    ]
    return json.dumps(sig_parts, ensure_ascii=False)


def format_display_label(tokens: List[Dict[str, str]]) -> str:
    """Return a clean human-readable representation of a format sequence."""
    if not tokens:
        return ""
    parts: List[str] = []
    i = 0
    n = len(tokens)
    while i < n:
        t = tokens[i]
        if t["type"] == "attr":
            chain = [t["value"]]
            while i + 2 < n and tokens[i + 1]["type"] == "priority" and tokens[i + 2]["type"] == "attr":
                chain.append(tokens[i + 2]["value"])
                i += 2
            parts.append(" [Priority] ".join(chain))
        elif t["type"] == "connector":
            parts.append(t["value"])
        elif t["type"] == "custom":
            parts.append(f'"{t["value"]}"')
        elif t["type"] == "priority":
            parts.append("[Priority]")
        i += 1
    return " + ".join(parts)


def resolve_product_attr_value(
    specs_lower: Dict[str, Tuple[str, str]],
    attr_name: str,
) -> Tuple[str, str]:
    """
    Resolve `(raw_value, cleaned_value)` for `attr_name` from a product's pre-indexed
    lowercase spec map `{attr_lower: (original_key, raw_value)}`.
    """
    a_low = str(attr_name or "").strip().lower()
    if not a_low:
        return "", ""

    pair = specs_lower.get(a_low)
    if pair is None:
        mapped = APPROVED_ATTR_TO_EXTRACTED_LABEL.get(a_low, "").lower()
        if mapped:
            pair = specs_lower.get(mapped)
    if pair is None:
        for alias in _EXTRA_ATTR_ALIASES.get(a_low, ()):
            pair = specs_lower.get(alias.lower())
            if pair is not None:
                break

    if pair is None:
        return "", ""

    raw_val = str(pair[1] or "").strip()
    cleaned = clean_attribute_value(attr_name, raw_val)
    return raw_val, cleaned


def generate_name_for_product(
    specs_lower: Dict[str, Tuple[str, str]],
    tokens: List[Dict[str, str]],
) -> Tuple[str, List[Dict[str, Any]]]:
    """
    Generate a product name and attribute-placement breakdown for a single product
    using ordered format tokens (including Priority fallback chains, connectors, and custom text).
    """
    # Group tokens into slots (collapsing attr -> priority -> attr chains)
    slots: List[Dict[str, Any]] = []
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if tok["type"] == "attr":
            chain = [tok["value"]]
            while i + 2 < n and tokens[i + 1]["type"] == "priority" and tokens[i + 2]["type"] == "attr":
                chain.append(tokens[i + 2]["value"])
                i += 2
            slots.append({"kind": "priority_group", "attrs": chain})
        elif tok["type"] == "connector":
            slots.append({"kind": "connector", "value": tok["value"]})
        elif tok["type"] == "custom":
            slots.append({"kind": "custom", "value": _MULTI_SPACE_RE.sub(" ", tok.get("value", "").strip())})
        i += 1

    # Evaluate each slot
    eval_slots: List[Dict[str, Any]] = []
    for slot in slots:
        kind = slot["kind"]
        if kind == "priority_group":
            attrs = slot["attrs"]
            chosen_idx: Optional[int] = None
            chosen_text = ""
            resolved: List[Tuple[str, str, str]] = []
            for a_idx, attr_name in enumerate(attrs):
                raw_v, clean_v = resolve_product_attr_value(specs_lower, attr_name)
                resolved.append((attr_name, raw_v, clean_v))
                if chosen_idx is None and clean_v:
                    chosen_idx = a_idx
                    chosen_text = clean_v

            placements: List[Dict[str, Any]] = []
            for a_idx, (attr_name, raw_v, clean_v) in enumerate(resolved):
                if chosen_idx is None:
                    status = "empty"
                elif a_idx == chosen_idx:
                    status = "fallback_used" if (len(attrs) > 1 and a_idx > 0) else "used"
                elif a_idx < chosen_idx:
                    status = "empty"
                else:
                    status = "skipped_priority" if clean_v else "empty"
                placements.append(
                    {
                        "type": "attr",
                        "attribute": attr_name,
                        "raw_value": raw_v,
                        "value": clean_v,
                        "status": status,
                        "is_priority_chain": len(attrs) > 1,
                    }
                )
            eval_slots.append({"kind": "value", "text": chosen_text, "placements": placements, "dedup_check": True})
        elif kind == "custom":
            text = slot["value"]
            eval_slots.append(
                {
                    "kind": "value",
                    "text": text,
                    "placements": [{"type": "custom", "attribute": "Custom Text", "raw_value": text, "value": text, "status": "fixed"}],
                    "dedup_check": False,
                }
            )
        elif kind == "connector":
            eval_slots.append({"kind": "connector", "value": slot["value"]})

    # Assemble output text with smart connector handling & adjacent exact-phrase deduplication
    emitted_parts: List[str] = []
    placed_items: List[Dict[str, Any]] = []
    last_was_connector = False
    last_value_norm = ""

    def _has_upcoming_value_before_next_connector(start_idx: int) -> bool:
        for j in range(start_idx, len(eval_slots)):
            s = eval_slots[j]
            if s["kind"] == "connector" and s["value"] in {"in", "with"}:
                return False
            if s["kind"] == "value" and s["text"]:
                return True
        return False

    for idx, es in enumerate(eval_slots):
        if es["kind"] == "value":
            text = es["text"]
            for p_item in es["placements"]:
                placed_items.append(p_item)
            if not text:
                continue
            text_norm = text.lower()
            if es.get("dedup_check") and (not last_was_connector) and last_value_norm and text_norm == last_value_norm:
                # Mark the winning placement as deduplicated so UI explains why it wasn't repeated twice
                for p_item in es["placements"]:
                    if p_item["status"] in {"used", "fallback_used"}:
                        p_item["status"] = "deduplicated"
                continue
            emitted_parts.append(text)
            last_was_connector = False
            last_value_norm = text_norm
        elif es["kind"] == "connector":
            conn = es["value"]
            if not emitted_parts or last_was_connector:
                continue
            if conn == "and":
                prev_ok = idx > 0 and eval_slots[idx - 1]["kind"] == "value" and bool(eval_slots[idx - 1]["text"])
                next_ok = idx + 1 < len(eval_slots) and eval_slots[idx + 1]["kind"] == "value" and bool(eval_slots[idx + 1]["text"])
                if not (prev_ok and next_ok):
                    continue
            else:
                if not _has_upcoming_value_before_next_connector(idx + 1):
                    continue
            emitted_parts.append(conn)
            placed_items.append({"type": "connector", "attribute": "Connector", "raw_value": conn, "value": conn, "status": "fixed"})
            last_was_connector = True
            last_value_norm = ""

    # Clean up trailing connector if any edge case left one
    while emitted_parts and emitted_parts[-1] in ALLOWED_CONNECTORS and len(emitted_parts) >= 1:
        if eval_slots and eval_slots[-1]["kind"] == "connector":
            emitted_parts.pop()
        else:
            break

    generated_name = _MULTI_SPACE_RE.sub(" ", " ".join(emitted_parts)).strip()
    return generated_name, placed_items


def process_formats_sequence(
    products: List[Dict[str, Any]],
    formats: List[Dict[str, Any]],
    cancel_check: Optional[Callable[[], bool]] = None,
    progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """
    Process selected formats sequentially (first-come, first-serve):
      - Format 1 processes all products; unique names are locked in.
      - Format 2 processes ONLY products that did not get a unique name in Format 1
        (ensuring no collision with Format 1's locked unique names), and so on.
      - Any products still non-unique after the final format retain their last non-empty
        generated name (or final format output) marked `is_unique = False`.
    """
    total_products = len(products)
    remaining = list(products)
    used_unique_norms: Set[str] = set()
    assignments: Dict[int, Dict[str, Any]] = {}
    last_non_empty: Dict[int, Dict[str, Any]] = {}
    format_reports: List[Dict[str, Any]] = []
    cumulative_unique = 0

    for fmt_idx, fmt in enumerate(formats):
        if cancel_check and cancel_check():
            raise NameGenCancelledError("Name generation stopped by user.")

        fid = str(fmt["id"])
        tokens = fmt["tokens"]
        flabel = fmt.get("label") or format_display_label(tokens)
        came_for_process = len(remaining)

        if progress_callback:
            progress_callback(
                {
                    "active_format_id": fid,
                    "processed_formats": fmt_idx,
                    "total_formats": len(formats),
                    "processed": 0,
                    "total": came_for_process,
                    "message": f"Processing {flabel} ({came_for_process:,} products)...",
                    "format_reports": list(format_reports),
                }
            )

        if came_for_process == 0:
            rep = {
                "format_id": fid,
                "format_label": flabel,
                "came_for_process": 0,
                "unique_count": 0,
                "duplicates_count": 0,
                "same_names_count": 0,
                "cross_collisions_count": 0,
                "empty_count": 0,
                "cumulative_unique": cumulative_unique,
                "total_products": total_products,
                "status": "completed",
            }
            format_reports.append(rep)
            continue

        batch_generated: List[Tuple[Dict[str, Any], str, str, List[Dict[str, Any]]]] = []
        norm_counts: Counter[str] = Counter()
        report_step = max(500, came_for_process // 10 if came_for_process >= 10 else 1)

        for row_i, prod in enumerate(remaining):
            if cancel_check and (row_i % 500 == 0) and cancel_check():
                raise NameGenCancelledError("Name generation stopped by user.")

            gen_name, placed = generate_name_for_product(prod["specs_lower"], tokens)
            norm = normalize_name_key(gen_name)
            batch_generated.append((prod, gen_name, norm, placed))
            if norm:
                norm_counts[norm] += 1

            if progress_callback and row_i > 0 and (row_i % report_step == 0):
                progress_callback(
                    {
                        "active_format_id": fid,
                        "processed_formats": fmt_idx,
                        "total_formats": len(formats),
                        "processed": row_i,
                        "total": came_for_process,
                        "message": f"Processing {flabel} ({row_i:,}/{came_for_process:,})...",
                        "format_reports": list(format_reports),
                    }
                )

        if cancel_check and cancel_check():
            raise NameGenCancelledError("Name generation stopped by user.")

        next_remaining: List[Dict[str, Any]] = []
        newly_unique_norms: Set[str] = set()
        colliding_norms: Set[str] = set()
        unique_in_fmt = 0
        cross_collisions = 0
        empty_count = 0

        for prod, gen_name, norm, placed in batch_generated:
            p_idx = prod["idx"]
            if norm:
                last_non_empty[p_idx] = {
                    "idx": p_idx,
                    "generated_name": gen_name,
                    "norm_name": norm,
                    "format_id": fid,
                    "format_label": flabel,
                    "placed": placed,
                }

            if not norm:
                empty_count += 1
                next_remaining.append(prod)
            elif norm in used_unique_norms:
                cross_collisions += 1
                colliding_norms.add(norm)
                next_remaining.append(prod)
            elif norm_counts[norm] == 1:
                unique_in_fmt += 1
                newly_unique_norms.add(norm)
                assignments[p_idx] = {
                    "idx": p_idx,
                    "generated_name": gen_name,
                    "norm_name": norm,
                    "format_id": fid,
                    "format_label": flabel,
                    "is_unique": True,
                    "duplicate_count": 1,
                    "placed": placed,
                }
            else:
                colliding_norms.add(norm)
                next_remaining.append(prod)

        used_unique_norms.update(newly_unique_norms)
        cumulative_unique += unique_in_fmt
        duplicates_count = len(next_remaining)
        same_names_count = len(colliding_norms)

        rep = {
            "format_id": fid,
            "format_label": flabel,
            "came_for_process": came_for_process,
            "unique_count": unique_in_fmt,
            "duplicates_count": duplicates_count,
            "same_names_count": same_names_count,
            "cross_collisions_count": cross_collisions,
            "empty_count": empty_count,
            "cumulative_unique": cumulative_unique,
            "total_products": total_products,
            "status": "completed",
        }
        format_reports.append(rep)
        remaining = next_remaining

        # If this was the final format, store final assignments for any remaining duplicates/empties
        if fmt_idx == len(formats) - 1 and remaining:
            last_map: Dict[int, Tuple[str, str, List[Dict[str, Any]]]] = {
                prod["idx"]: (gen_name, norm, placed)
                for prod, gen_name, norm, placed in batch_generated
            }
            for prod in remaining:
                p_idx = prod["idx"]
                g_name, n_name, pl = last_map.get(p_idx, ("", "", []))
                if not n_name and p_idx in last_non_empty:
                    prev = last_non_empty[p_idx]
                    assignments[p_idx] = {
                        "idx": p_idx,
                        "generated_name": prev["generated_name"],
                        "norm_name": prev["norm_name"],
                        "format_id": prev["format_id"],
                        "format_label": prev["format_label"],
                        "is_unique": False,
                        "duplicate_count": 1,
                        "placed": prev["placed"],
                    }
                else:
                    assignments[p_idx] = {
                        "idx": p_idx,
                        "generated_name": g_name,
                        "norm_name": n_name,
                        "format_id": fid,
                        "format_label": flabel,
                        "is_unique": False,
                        "duplicate_count": 1,
                        "placed": pl,
                    }

    # Compute exact duplicate_count across all final assignments
    final_norm_counts: Counter[str] = Counter(
        a["norm_name"] if a["norm_name"] else "__empty__"
        for a in assignments.values()
    )
    for a in assignments.values():
        key = a["norm_name"] if a["norm_name"] else "__empty__"
        a["duplicate_count"] = int(final_norm_counts[key])

    return {
        "total_products": total_products,
        "unique_count": cumulative_unique,
        "format_reports": format_reports,
        "assignments": assignments,
    }


def build_grouped_products_view(
    items: Iterable[Dict[str, Any]],
    children_preview_limit: int = 50,
) -> Tuple[List[Dict[str, Any]], int, int]:
    """
    Group items with identical normalized display names:
      - Unique names (count == 1) stay individual product entries.
      - Duplicate/same names (count >= 2) collapse into a single group entry with `count`
        and inline preview children (up to `children_preview_limit`).
    Returns `(entries, unique_count, duplicate_group_count)`.
    """
    groups_map: Dict[str, List[Dict[str, Any]]] = {}
    order_keys: List[str] = []

    for item in items:
        disp_name = str(item.get("display_name") or "").strip()
        g_key = normalize_name_key(disp_name) if disp_name else "__empty__"
        if g_key not in groups_map:
            groups_map[g_key] = []
            order_keys.append(g_key)
        groups_map[g_key].append(item)

    entries: List[Dict[str, Any]] = []
    unique_count = 0
    dup_group_count = 0

    for g_key in order_keys:
        bucket = groups_map[g_key]
        if len(bucket) == 1:
            unique_count += 1
            row = dict(bucket[0])
            row["is_group"] = False
            entries.append(row)
        else:
            dup_group_count += 1
            rep_name = str(bucket[0].get("display_name") or "").strip() or "(Empty Generated Name)"
            entries.append(
                {
                    "is_group": True,
                    "group_key": g_key,
                    "group_name": rep_name,
                    "count": len(bucket),
                    "children": bucket[:children_preview_limit],
                    "has_more_children": len(bucket) > children_preview_limit,
                }
            )

    return entries, unique_count, dup_group_count
