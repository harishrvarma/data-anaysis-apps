"""Custom format builder, name generation engine, and sequential uniqueness processor."""

from __future__ import annotations

import hashlib
import html
import itertools
import json
import re
from collections import Counter
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from .config import APPROVED_ATTR_TO_EXTRACTED_LABEL

ALLOWED_CONNECTORS: Set[str] = {"in", "with", "of", "and"}
ALLOWED_RULE_CONNECTORS: Set[str] = {"in", "with", "of"}
MAX_COMPILED_RULE_FORMATS = 2000
_EMPTY_MARKERS: Set[str] = {"", "nan", "none", "null", "n/a", "na", "-"}
_MULTI_SPACE_RE = re.compile(r"\s+")
_MULTI_VAL_SPLIT_RE = re.compile(r"\s*,\s*|(?<!\d)\s*/\s*(?!\d)")
_AND_WORD_RE = re.compile(r"\band\b", re.IGNORECASE)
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


def _apply_multi_option_rule(text: str, parts: List[str]) -> str:
    """
    Rule for multi-option attribute values:
      - 1 value: use directly.
      - 2 values (split by '/' or ','): join with ' and ' only if neither option already
        contains the word 'and'; if an option contains 'and', use the raw text directly.
      - More than 2 values: ignore the value completely (return '').
    """
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        if any(_AND_WORD_RE.search(p) for p in parts):
            return text
        return f"{parts[0]} and {parts[1]}"
    return ""


def clean_collection_value(raw_val: Any) -> str:
    """
    Strip repeated boilerplate 'Collection' / 'Collectiion' suffixes from Collection values
    (aligned with attribute_analyser.py collection suffix stripping) and apply multi-option rules.
    """
    if raw_val is None:
        return ""
    text = _MULTI_SPACE_RE.sub(" ", html.unescape(str(raw_val)).strip())
    if not text or text.lower() in _EMPTY_MARKERS:
        return ""

    raw_parts = _MULTI_VAL_SPLIT_RE.split(text)
    cleaned_parts: List[str] = []
    for raw_part in raw_parts:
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

    if len(cleaned_parts) == 2 and not any(_AND_WORD_RE.search(p) for p in cleaned_parts):
        return f"{cleaned_parts[0]} and {cleaned_parts[1]}"
    if len(cleaned_parts) == 2:
        return " ".join(cleaned_parts).strip()
    if len(cleaned_parts) > 2:
        return ""
    return cleaned_parts[0] if cleaned_parts else ""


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

    parts = [
        _MULTI_SPACE_RE.sub(" ", p.strip())
        for p in _MULTI_VAL_SPLIT_RE.split(text)
        if p and p.strip() and p.strip().lower() not in _EMPTY_MARKERS
    ]
    if not parts:
        return ""
    if len(parts) == 1:
        return text
    return _apply_multi_option_rule(text, parts)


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


# ---------------------------------------------------------------------------
# Step-by-Step Rule Builder & Combination Compiler
# ---------------------------------------------------------------------------

def normalize_rule_row_tokens(raw_tokens: Any) -> List[Dict[str, str]]:
    """Canonicalize tokens inside a single step-by-step rule row."""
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
        elif t_type in {"either", "priority"}:
            out.append({"type": "either"})
        elif t_type == "or":
            out.append({"type": "or"})
        elif t_type == "connector":
            val = str(item.get("value") or "").strip().lower()
            if val in ALLOWED_RULE_CONNECTORS:
                out.append({"type": "connector", "value": val})
        elif t_type == "custom":
            val = _MULTI_SPACE_RE.sub(" ", str(item.get("value") or "").strip())
            out.append({"type": "custom", "value": val})
    return out


def validate_rule_row_tokens(raw_tokens: Any) -> Tuple[bool, str, List[Dict[str, str]]]:
    """
    Validate a single rule row:
      - Must have at least 1 attribute token.
      - Custom text tokens cannot be blank.
      - `Either` must sit strictly between two different attributes.
      - `OR` must separate non-empty segments containing at least one attribute.
    """
    if not isinstance(raw_tokens, list) or len(raw_tokens) == 0:
        return False, "Row cannot be empty. Select at least one attribute.", []

    tokens = normalize_rule_row_tokens(raw_tokens)
    if len(tokens) != len(raw_tokens):
        return False, "Row contains unsupported or empty elements.", []

    if not any(t["type"] == "attr" for t in tokens):
        return False, "Row must contain at least one attribute.", []

    for idx, tok in enumerate(tokens):
        tt = tok["type"]
        if tt == "custom" and not tok.get("value", "").strip():
            return False, "Custom text boxes cannot be empty.", []
        if tt == "either":
            if idx == 0 or idx == len(tokens) - 1:
                return False, "Either must be placed between two attributes.", []
            left = tokens[idx - 1]
            right = tokens[idx + 1]
            if left["type"] != "attr" or right["type"] != "attr":
                return False, "Either can only be placed between two attributes.", []
            if left["value"].strip().lower() == right["value"].strip().lower():
                return False, "Either must connect two different attributes.", []
        if tt == "or":
            if idx == 0 or idx == len(tokens) - 1:
                return False, "OR cannot be at the start or end of a row.", []
            if tokens[idx - 1]["type"] in {"or", "either"} or tokens[idx + 1]["type"] in {"or", "either"}:
                return False, "OR must separate two attributes/branches cleanly.", []

    # Verify every OR-separated branch contains at least one attribute
    branches = _split_tokens_by_or(tokens)
    for b in branches:
        if not b or not any(t["type"] == "attr" for t in b):
            return False, "Each OR branch must contain at least one attribute.", []

    return True, "", tokens


def _split_tokens_by_or(tokens: List[Dict[str, str]]) -> List[List[Dict[str, str]]]:
    branches: List[List[Dict[str, str]]] = [[]]
    for tok in tokens:
        if tok["type"] == "or":
            branches.append([])
        else:
            branches[-1].append(tok)
    return branches


def _parse_rule_row_structure(tokens: List[Dict[str, str]]) -> Tuple[str, List[List[Dict[str, str]]]]:
    """
    Split a row into `(row_connector, branches)`.
    If a row starts with a connector (e.g. `[in, Color, OR, Color Group]`) and no later OR
    branch supplies its own leading connector, that connector applies across all branches in the row
    (producing `in Color`, `in Color Group`, `in Color and Color Group` per Rule 3).
    """
    branches = _split_tokens_by_or(tokens)
    row_connector = ""
    if (
        len(branches) >= 1
        and branches[0]
        and branches[0][0]["type"] == "connector"
        and any(t["type"] == "attr" for t in branches[0][1:])
    ):
        other_has_leading_conn = any(b and b[0]["type"] == "connector" for b in branches[1:])
        if not other_has_leading_conn:
            row_connector = branches[0][0]["value"]
            branches = [branches[0][1:], *branches[1:]]
    return row_connector, branches


def _describe_branch_tokens(branch_tokens: List[Dict[str, str]]) -> str:
    parts: List[str] = []
    i = 0
    n = len(branch_tokens)
    while i < n:
        t = branch_tokens[i]
        if t["type"] == "attr":
            chain = [t["value"]]
            while i + 2 < n and branch_tokens[i + 1]["type"] == "either" and branch_tokens[i + 2]["type"] == "attr":
                chain.append(branch_tokens[i + 2]["value"])
                i += 2
            parts.append(" Either ".join(chain))
        elif t["type"] == "connector":
            parts.append(t["value"])
        elif t["type"] == "custom":
            parts.append(f'"{t["value"]}"')
        i += 1
    return " ".join(parts)


def validate_rule_config(raw_rule: Any) -> Tuple[bool, str, Dict[str, Any]]:
    """Validate and normalize an entire step-by-step rule configuration."""
    if not isinstance(raw_rule, dict):
        return False, "Invalid rule payload.", {}

    direction = str(raw_rule.get("direction") or "top_to_bottom").strip().lower()
    if direction not in {"bottom_to_top", "top_to_bottom"}:
        direction = "top_to_bottom"

    raw_rows = raw_rule.get("rows")
    if not isinstance(raw_rows, list) or len(raw_rows) == 0:
        return False, "Add at least one row with attributes to build formats.", {}

    clean_rows: List[Dict[str, Any]] = []
    seen_attrs_row: Dict[str, int] = {}
    opt_seq = 0
    for idx, raw_r in enumerate(raw_rows):
        if not isinstance(raw_r, dict):
            return False, f"Row {idx + 1} is invalid.", {}
        ok, err_msg, norm_tokens = validate_rule_row_tokens(raw_r.get("tokens"))
        if not ok:
            return False, f"Row {idx + 1}: {err_msg}", {}
        row_num = idx + 1
        for tok in norm_tokens:
            if tok["type"] == "attr":
                a_low = tok["value"].strip().lower()
                prev_row = seen_attrs_row.get(a_low)
                if prev_row is not None:
                    if prev_row != row_num:
                        return False, f"Row {row_num}: '{tok['value']}' is already used in Row {prev_row} and cannot be repeated in another row.", {}
                    return False, f"Row {row_num}: Duplicate attribute '{tok['value']}' in the same row.", {}
                seen_attrs_row[a_low] = row_num
        row_id = str(raw_r.get("id") or f"row_{row_num}").strip()
        required = bool(raw_r.get("required", True))
        if not required:
            opt_seq += 1
        try:
            pos = max(1, int(raw_r.get("position") or (opt_seq if not required else (idx + 1))))
        except (TypeError, ValueError):
            pos = opt_seq if not required else (idx + 1)
        clean_rows.append(
            {
                "id": row_id,
                "position": pos,
                "required": required,
                "tokens": norm_tokens,
            }
        )

    if not any(r["required"] for r in clean_rows):
        return False, "At least one row must be Mandatory.", {}

    return True, "", {
        "is_global": bool(raw_rule.get("is_global", False)),
        "direction": direction,
        "rows": clean_rows,
    }


def _row_to_branch_choices(row: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Expand a row into its ordered OR-subset choices:
      Single branches first `(0,), (1,), ...`, then pairs `(0, 1), ...`, then triples, etc.
    """
    row_connector, branches = _parse_rule_row_structure(row["tokens"])
    n_b = len(branches)
    choices: List[Dict[str, Any]] = []
    for k in range(1, n_b + 1):
        for comb in itertools.combinations(range(n_b), k):
            chosen_branches = [branches[idx] for idx in comb]
            b_labels = [_describe_branch_tokens(b) for b in chosen_branches]
            if row_connector:
                if len(b_labels) == 1:
                    disp = f"{row_connector} {b_labels[0]}"
                else:
                    disp = f"{row_connector} {' and '.join(b_labels)}"
            else:
                disp = " ".join(b_labels)
            choices.append(
                {
                    "row_id": row["id"],
                    "position": row["position"],
                    "required": row["required"],
                    "row_connector": row_connector,
                    "branches": chosen_branches,
                    "label": disp,
                }
            )
    return choices


def _format_rule_tokens_preview(slot_choices: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Build flat UI token chips (`attr`, `either`, `connector`, `custom`) representing a compiled format."""
    tokens_out: List[Dict[str, str]] = []
    for slot in slot_choices:
        if slot.get("skipped"):
            continue
        conn = slot.get("row_connector") or ""
        branches = slot.get("branches") or []
        if conn:
            tokens_out.append({"type": "connector", "value": conn})
        for b_idx, b_toks in enumerate(branches):
            if b_idx > 0 and conn:
                tokens_out.append({"type": "connector", "value": "and"})
            for tok in b_toks:
                if tok["type"] == "either":
                    tokens_out.append({"type": "either"})
                else:
                    tokens_out.append(dict(tok))
    return tokens_out


def _collect_either_chains_from_slots(active_slots: List[Dict[str, Any]]) -> List[List[str]]:
    """Collect every multi-attribute Either chain `[a0, a1, ...]` across active rule slots."""
    chains: List[List[str]] = []
    for slot in active_slots:
        for b_toks in (slot.get("branches") or []):
            bi = 0
            bn = len(b_toks)
            while bi < bn:
                tok = b_toks[bi]
                if tok["type"] == "attr":
                    chain = [tok["value"]]
                    while bi + 2 < bn and b_toks[bi + 1]["type"] == "either" and b_toks[bi + 2]["type"] == "attr":
                        chain.append(b_toks[bi + 2]["value"])
                        bi += 2
                    if len(chain) > 1:
                        chains.append(chain)
                bi += 1
    return chains


def _expand_either_visual_variants(
    valid_rows: List[Dict[str, Any]],
    slots_full: List[Dict[str, Any]],
    active_slots: List[Dict[str, Any]],
    label_parts: List[str],
    fmt_id: str,
    sig_str: str,
    is_mandatory_only: bool,
) -> List[Dict[str, Any]]:
    """
    Split a compiled rule pass containing `Either` chains (e.g. Collection Either Brand)
    into separate visual format entries while preserving `exec_slots` for shared execution.
    """
    chains = _collect_either_chains_from_slots(active_slots)
    if not chains:
        display_lbl = " + ".join(p for p in label_parts if p != "SKIP")
        return [
            {
                "id": fmt_id,
                "parent_id": fmt_id,
                "variant_key": [],
                "fallback_label": "",
                "label": display_lbl,
                "rule_label": " + ".join(label_parts),
                "signature": sig_str,
                "tokens": _format_rule_tokens_preview(slots_full),
                "compiled_slots": active_slots,
                "exec_slots": active_slots,
                "is_mandatory_only": is_mandatory_only,
            }
        ]

    parent_tokens = _format_rule_tokens_preview(slots_full)
    parent_label = " + ".join(p for p in label_parts if p != "SKIP")
    variants: List[Dict[str, Any]] = []
    for v_idx, choice_tuple in enumerate(itertools.product(*[range(len(c)) for c in chains])):
        chain_cursor = [0]
        fallback_notes: List[str] = []
        v_slots_full: List[Dict[str, Any]] = []
        v_label_parts: List[str] = []

        for slot in slots_full:
            if slot.get("skipped"):
                v_slots_full.append({"row_id": slot["row_id"], "skipped": True, "required": False})
                v_label_parts.append("SKIP")
                continue

            new_branches: List[List[Dict[str, str]]] = []
            for b_toks in (slot.get("branches") or []):
                nb: List[Dict[str, str]] = []
                bi = 0
                bn = len(b_toks)
                while bi < bn:
                    tok = b_toks[bi]
                    if tok["type"] == "attr":
                        chain = [tok["value"]]
                        while bi + 2 < bn and b_toks[bi + 1]["type"] == "either" and b_toks[bi + 2]["type"] == "attr":
                            chain.append(b_toks[bi + 2]["value"])
                            bi += 2
                        if len(chain) > 1:
                            c_idx = chain_cursor[0]
                            chain_cursor[0] += 1
                            picked_opt = choice_tuple[c_idx]
                            if picked_opt > 0:
                                fallback_notes.append(f"If {chain[0]} missing")
                            nb.append({"type": "attr", "value": chain[picked_opt]})
                        else:
                            nb.append(dict(tok))
                    else:
                        nb.append(dict(tok))
                    bi += 1
                new_branches.append(nb)

            row_conn = slot.get("row_connector") or ""
            b_labels = [_describe_branch_tokens(b) for b in new_branches]
            if row_conn:
                disp = f"{row_conn} {b_labels[0]}" if len(b_labels) == 1 else f"{row_conn} {' and '.join(b_labels)}"
            else:
                disp = " ".join(b_labels)
            v_label_parts.append(disp)
            v_slots_full.append(
                {
                    "row_id": slot["row_id"],
                    "position": slot["position"],
                    "required": slot["required"],
                    "row_connector": row_conn,
                    "branches": new_branches,
                    "label": disp,
                }
            )

        v_active_slots = [s for s in v_slots_full if not s.get("skipped")]
        v_display_lbl = " + ".join(p for p in v_label_parts if p != "SKIP")
        variants.append(
            {
                "id": f"{fmt_id}_e{v_idx}",
                "parent_id": fmt_id,
                "parent_label": parent_label,
                "parent_tokens": parent_tokens,
                "variant_key": list(choice_tuple),
                "fallback_label": ", ".join(dict.fromkeys(fallback_notes)),
                "label": v_display_lbl,
                "rule_label": " + ".join(v_label_parts),
                "signature": f"{sig_str}::e{','.join(str(x) for x in choice_tuple)}",
                "tokens": _format_rule_tokens_preview(v_slots_full),
                "compiled_slots": v_active_slots,
                "exec_slots": active_slots,
                "is_mandatory_only": is_mandatory_only,
            }
        )
    return variants


def compile_rule_formats(
    rule_config: Optional[Dict[str, Any]],
    max_formats: int = MAX_COMPILED_RULE_FORMATS,
) -> Dict[str, Any]:
    """
    Compile a step-by-step rule into ordered format definitions:
      1. Optional rows introduce incrementally sorted by lowest numeric position first:
         Stage 0 = Mandatory only (SKIP optional);
         Stage 1 = + Optional[0];
         Stage 2 = + Optional[1], then + (Optional[0] + Optional[1]); etc.
      2. Within each stage, OR branches generate combinations (singles, then pairs, etc.)
         in `top_to_bottom` (default: upper row varies fastest) or `bottom_to_top` order.
      3. `Either` chains (e.g. `Collection Either Brand`) execute in one shared backend pass
         while expanding visually into separated format cards (`Collection`, then fallback `Brand`).
    """
    if not rule_config or not isinstance(rule_config.get("rows"), list) or not rule_config["rows"]:
        return {"formats": [], "truncated": False, "total_possible": 0}

    direction = str(rule_config.get("direction") or "top_to_bottom").strip().lower()
    if direction not in {"bottom_to_top", "top_to_bottom"}:
        direction = "top_to_bottom"

    # Preserve exact row list order as the real position in the generated name;
    # only sort Optional rows by their `position` (introduction order).
    valid_rows: List[Dict[str, Any]] = []
    for idx, r in enumerate(rule_config["rows"]):
        ok, _, norm_toks = validate_rule_row_tokens(r.get("tokens"))
        if ok:
            valid_rows.append(
                {
                    "id": str(r.get("id") or f"row_{idx + 1}"),
                    "position": int(r.get("position") or 1),
                    "required": bool(r.get("required", True)),
                    "tokens": norm_toks,
                }
            )
    if not valid_rows:
        return {"formats": [], "truncated": False, "total_possible": 0}

    mandatory_rows = [r for r in valid_rows if r["required"]]
    optional_rows_indexed = [(idx, r) for idx, r in enumerate(valid_rows) if not r["required"]]
    optional_rows_indexed.sort(key=lambda pair: (int(pair[1].get("position") or 1), pair[0]))
    optional_rows = [r for _idx, r in optional_rows_indexed]
    if not mandatory_rows:
        mandatory_rows = list(valid_rows)
        optional_rows = []

    row_choices_by_id: Dict[str, List[Dict[str, Any]]] = {
        r["id"]: _row_to_branch_choices(r) for r in valid_rows
    }

    def _row_either_factor(row: Dict[str, Any]) -> int:
        # Count max factor conservatively per OR subset expansion for total_possible count
        return 1

    # Build incremental Optional row subsets ordered by lower position first
    opt_subsets: List[List[str]] = [[]]
    for opt_r in optional_rows:
        new_subsets = [s + [opt_r["id"]] for s in opt_subsets]
        opt_subsets.extend(new_subsets)

    total_possible = 0
    for opt_ids in opt_subsets:
        opt_set = set(opt_ids)
        active = [r for r in valid_rows if r["required"] or r["id"] in opt_set]
        prod_sz = 1
        for r in active:
            choices = row_choices_by_id[r["id"]]
            r_tot = 0
            for ch in choices:
                chains = _collect_either_chains_from_slots([ch])
                ef = 1
                for c in chains:
                    ef *= len(c)
                r_tot += ef
            prod_sz *= r_tot
        total_possible += prod_sz

    compiled: List[Dict[str, Any]] = []
    truncated = False

    for opt_ids in opt_subsets:
        opt_set = set(opt_ids)
        active_rows = [r for r in valid_rows if r["required"] or r["id"] in opt_set]
        skipped_ids = {r["id"] for r in valid_rows if not r["required"] and r["id"] not in opt_set}

        choice_lists = [row_choices_by_id[r["id"]] for r in active_rows]
        if direction == "top_to_bottom":
            combo_iter = (tuple(reversed(c)) for c in itertools.product(*reversed(choice_lists)))
        else:
            combo_iter = itertools.product(*choice_lists)

        for combo in combo_iter:
            if len(compiled) >= max_formats:
                truncated = True
                break

            combo_by_id = {ch["row_id"]: ch for ch in combo}
            label_parts: List[str] = []
            slots_full: List[Dict[str, Any]] = []
            for r in valid_rows:
                rid = r["id"]
                if rid in skipped_ids:
                    label_parts.append("SKIP")
                    slots_full.append({"row_id": rid, "skipped": True, "required": False})
                else:
                    ch = combo_by_id[rid]
                    label_parts.append(ch["label"])
                    slots_full.append(ch)

            active_slots = [s for s in slots_full if not s.get("skipped")]
            # Canonical deterministic format ID from active slots
            sig_payload = [
                {
                    "row_id": s["row_id"],
                    "row_connector": s["row_connector"],
                    "branches": s["branches"],
                }
                for s in active_slots
            ]
            sig_str = json.dumps(sig_payload, sort_keys=True, ensure_ascii=False)
            fmt_id = "rfmt_" + hashlib.sha1(sig_str.encode("utf-8")).hexdigest()[:12]

            expanded_variants = _expand_either_visual_variants(
                valid_rows=valid_rows,
                slots_full=slots_full,
                active_slots=active_slots,
                label_parts=label_parts,
                fmt_id=fmt_id,
                sig_str=sig_str,
                is_mandatory_only=(len(opt_ids) == 0),
            )
            compiled.extend(expanded_variants)
        if truncated:
            break

    return {
        "formats": compiled,
        "truncated": truncated,
        "total_possible": total_possible,
    }


def _eval_compiled_format_with_variant(
    specs_lower: Dict[str, Tuple[str, str]],
    slots: List[Dict[str, Any]],
    strict_missing: bool = True,
) -> Tuple[str, List[Dict[str, Any]], bool, Tuple[int, ...]]:
    """
    Evaluate compiled rule slots against one product's specs, also tracking the chosen
    Either-chain option indices `variant_key` so shared Either passes report under the exact
    visual format variant (`Collection` vs fallback `Brand`).
    """
    emitted_parts: List[str] = []
    placed_items: List[Dict[str, Any]] = []
    missing_any = False
    chosen_vkey_parts: List[int] = []

    def _eval_branch(b_toks: List[Dict[str, str]]) -> Tuple[str, List[Dict[str, Any]], bool]:
        # Collapse `attr -> either -> attr` chains inside branch
        b_emitted: List[str] = []
        b_placed: List[Dict[str, Any]] = []
        b_missing = False
        last_val_norm = ""
        last_conn = False

        bi = 0
        bn = len(b_toks)
        while bi < bn:
            tok = b_toks[bi]
            tt = tok["type"]
            if tt == "attr":
                chain = [tok["value"]]
                while bi + 2 < bn and b_toks[bi + 1]["type"] == "either" and b_toks[bi + 2]["type"] == "attr":
                    chain.append(b_toks[bi + 2]["value"])
                    bi += 2
                chosen_idx: Optional[int] = None
                chosen_text = ""
                resolved: List[Tuple[str, str, str]] = []
                for ai, aname in enumerate(chain):
                    rv, cv = resolve_product_attr_value(specs_lower, aname)
                    resolved.append((aname, rv, cv))
                    if chosen_idx is None and cv:
                        chosen_idx = ai
                        chosen_text = cv

                if len(chain) > 1:
                    chosen_vkey_parts.append(chosen_idx if chosen_idx is not None else (len(chain) - 1))

                if chosen_idx is None:
                    b_missing = True
                for ai, (aname, rv, cv) in enumerate(resolved):
                    if chosen_idx is None:
                        st = "empty"
                    elif ai == chosen_idx:
                        st = "fallback_used" if (len(chain) > 1 and ai > 0) else "used"
                    elif ai < chosen_idx:
                        st = "empty"
                    else:
                        st = "skipped_priority" if cv else "empty"
                    b_placed.append(
                        {
                            "type": "attr",
                            "attribute": aname,
                            "raw_value": rv,
                            "value": cv,
                            "status": st,
                            "is_priority_chain": len(chain) > 1,
                        }
                    )
                if chosen_text:
                    cn = chosen_text.lower()
                    if (not last_conn) and last_val_norm and cn == last_val_norm:
                        for p_it in b_placed[-len(resolved):]:
                            if p_it["status"] in {"used", "fallback_used"}:
                                p_it["status"] = "deduplicated"
                    else:
                        b_emitted.append(chosen_text)
                        last_val_norm = cn
                        last_conn = False
            elif tt == "custom":
                txt = _MULTI_SPACE_RE.sub(" ", str(tok.get("value") or "").strip())
                if txt:
                    b_emitted.append(txt)
                    b_placed.append({"type": "custom", "attribute": "Custom Text", "raw_value": txt, "value": txt, "status": "fixed"})
                    last_val_norm = ""
                    last_conn = False
            elif tt == "connector":
                cv_str = str(tok.get("value") or "").strip().lower()
                if cv_str:
                    b_emitted.append(cv_str)
                    b_placed.append({"type": "connector", "attribute": "Connector", "raw_value": cv_str, "value": cv_str, "status": "fixed"})
                    last_conn = True
                    last_val_norm = ""
            bi += 1

        # Clean dangling connector if no value followed in fallback mode
        while b_emitted and b_emitted[-1] in ALLOWED_CONNECTORS and b_placed and b_placed[-1]["type"] == "connector":
            b_emitted.pop()
            b_placed.pop()

        return " ".join(b_emitted).strip(), b_placed, b_missing

    last_global_norm = ""
    for slot in slots:
        row_conn = str(slot.get("row_connector") or "").strip().lower()
        branches = slot.get("branches") or []
        branch_texts: List[str] = []
        row_missing = False

        for b_toks in branches:
            bt, bp, bm = _eval_branch(b_toks)
            placed_items.extend(bp)
            if bm:
                row_missing = True
                missing_any = True
            if bt:
                branch_texts.append(bt)

        if not row_missing and strict_missing:
            pass

        if not branch_texts:
            continue

        if strict_missing and row_missing:
            continue

        if row_conn:
            joined_branches = " and ".join(branch_texts) if len(branch_texts) > 1 else branch_texts[0]
            if emitted_parts:
                emitted_parts.append(row_conn)
                placed_items.append({"type": "connector", "attribute": "Connector", "raw_value": row_conn, "value": row_conn, "status": "fixed"})
                emitted_parts.append(joined_branches)
            else:
                emitted_parts.append(joined_branches)
            last_global_norm = joined_branches.lower()
        else:
            joined_branches = " ".join(branch_texts)
            jb_norm = joined_branches.lower()
            if last_global_norm and jb_norm == last_global_norm:
                continue
            emitted_parts.append(joined_branches)
            last_global_norm = jb_norm

    if strict_missing and missing_any:
        return "", placed_items, True, tuple(chosen_vkey_parts)

    generated_name = _MULTI_SPACE_RE.sub(" ", " ".join(emitted_parts)).strip()
    return generated_name, placed_items, False, tuple(chosen_vkey_parts)


def generate_name_for_compiled_format(
    specs_lower: Dict[str, Tuple[str, str]],
    compiled_fmt: Dict[str, Any],
    strict_missing: bool = True,
) -> Tuple[str, List[Dict[str, Any]], bool]:
    """
    Evaluate a compiled rule format against a single product's specs.
    When `strict_missing=True`: if ANY active attribute/either-slot or branch is missing a value,
    skip this product for this format pass (`returns ("", placements, True)`).
    When `strict_missing=False`: best-effort fallback skipping empty rows & connectors.
    """
    slots = compiled_fmt.get("compiled_slots") or []
    gen_name, placed_items, missing, _vkey = _eval_compiled_format_with_variant(
        specs_lower, slots, strict_missing=strict_missing
    )
    return gen_name, placed_items, missing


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

    # Group consecutive visual formats that belong to the same Either execution pass (`parent_id`)
    pass_groups: List[List[Dict[str, Any]]] = []
    for fmt in formats:
        pid = fmt.get("parent_id")
        if pid and pass_groups and pass_groups[-1][0].get("parent_id") == pid and fmt.get("exec_slots") is not None:
            pass_groups[-1].append(fmt)
        else:
            pass_groups.append([fmt])

    processed_vf_count = 0
    for grp in pass_groups:
        if cancel_check and cancel_check():
            raise NameGenCancelledError("Name generation stopped by user.")

        is_shared_either_group = len(grp) > 1 and grp[0].get("exec_slots") is not None
        first_vf = grp[0]
        fid = str(first_vf["id"])
        flabel = first_vf.get("label") or format_display_label(first_vf["tokens"])
        came_for_process = len(remaining)

        if progress_callback:
            progress_callback(
                {
                    "active_format_id": fid,
                    "processed_formats": processed_vf_count,
                    "total_formats": len(formats),
                    "processed": 0,
                    "total": came_for_process,
                    "message": f"Processing {flabel} ({came_for_process:,} products)...",
                    "format_reports": list(format_reports),
                }
            )

        if came_for_process == 0:
            for vf in grp:
                vf_id = str(vf["id"])
                vf_lbl = vf.get("label") or format_display_label(vf["tokens"])
                format_reports.append(
                    {
                        "format_id": vf_id,
                        "format_label": vf_lbl,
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
                )
            processed_vf_count += len(grp)
            continue

        # Each entry: (prod, gen_name, norm, placed, target_vf_dict)
        batch_generated: List[Tuple[Dict[str, Any], str, str, List[Dict[str, Any]], Dict[str, Any]]] = []
        norm_counts: Counter[str] = Counter()
        vk_to_vf: Dict[Tuple[int, ...], Dict[str, Any]] = {
            tuple(vf.get("variant_key") or ()): vf for vf in grp
        }
        report_step = max(500, came_for_process // 10 if came_for_process >= 10 else 1)

        for row_i, prod in enumerate(remaining):
            if cancel_check and (row_i % 500 == 0) and cancel_check():
                raise NameGenCancelledError("Name generation stopped by user.")

            if is_shared_either_group:
                exec_slots = grp[0]["exec_slots"]
                gen_name, placed, _missing, vkey = _eval_compiled_format_with_variant(
                    prod["specs_lower"], exec_slots, strict_missing=True
                )
                target_vf = vk_to_vf.get(vkey, first_vf)
            elif "compiled_slots" in first_vf:
                gen_name, placed, _missing = generate_name_for_compiled_format(prod["specs_lower"], first_vf, strict_missing=True)
                target_vf = first_vf
            else:
                gen_name, placed = generate_name_for_product(prod["specs_lower"], first_vf["tokens"])
                target_vf = first_vf

            norm = normalize_name_key(gen_name)
            batch_generated.append((prod, gen_name, norm, placed, target_vf))
            if norm:
                norm_counts[norm] += 1

            if progress_callback and row_i > 0 and (row_i % report_step == 0):
                progress_callback(
                    {
                        "active_format_id": fid,
                        "processed_formats": processed_vf_count,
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
        per_vf_stats: Dict[str, Dict[str, Any]] = {
            str(vf["id"]): {
                "came": 0,
                "unique": 0,
                "duplicates": 0,
                "colliding_norms": set(),
                "cross_collisions": 0,
                "empty_count": 0,
            }
            for vf in grp
        }

        for prod, gen_name, norm, placed, target_vf in batch_generated:
            p_idx = prod["idx"]
            vf_id = str(target_vf["id"])
            vf_lbl = target_vf.get("label") or format_display_label(target_vf["tokens"])
            vst = per_vf_stats[vf_id]
            vst["came"] += 1

            if norm:
                last_non_empty[p_idx] = {
                    "idx": p_idx,
                    "generated_name": gen_name,
                    "norm_name": norm,
                    "format_id": vf_id,
                    "format_label": vf_lbl,
                    "placed": placed,
                }

            if not norm:
                vst["empty_count"] += 1
                vst["duplicates"] += 1
                next_remaining.append(prod)
            elif norm in used_unique_norms:
                vst["cross_collisions"] += 1
                vst["colliding_norms"].add(norm)
                vst["duplicates"] += 1
                next_remaining.append(prod)
            elif norm_counts[norm] == 1:
                vst["unique"] += 1
                newly_unique_norms.add(norm)
                assignments[p_idx] = {
                    "idx": p_idx,
                    "generated_name": gen_name,
                    "norm_name": norm,
                    "format_id": vf_id,
                    "format_label": vf_lbl,
                    "is_unique": True,
                    "duplicate_count": 1,
                    "placed": placed,
                }
            else:
                vst["colliding_norms"].add(norm)
                vst["duplicates"] += 1
                next_remaining.append(prod)

        used_unique_norms.update(newly_unique_norms)
        for vf in grp:
            vf_id = str(vf["id"])
            vf_lbl = vf.get("label") or format_display_label(vf["tokens"])
            vst = per_vf_stats[vf_id]
            cumulative_unique += vst["unique"]
            format_reports.append(
                {
                    "format_id": vf_id,
                    "format_label": vf_lbl,
                    "came_for_process": vst["came"],
                    "unique_count": vst["unique"],
                    "duplicates_count": vst["duplicates"],
                    "same_names_count": len(vst["colliding_norms"]),
                    "cross_collisions_count": vst["cross_collisions"],
                    "empty_count": vst["empty_count"],
                    "cumulative_unique": cumulative_unique,
                    "total_products": total_products,
                    "status": "completed",
                }
            )

        remaining = next_remaining
        processed_vf_count += len(grp)

        # If this was the final pass group, store final assignments for any remaining duplicates/empties
        if grp is pass_groups[-1] and remaining:
            last_map: Dict[int, Tuple[str, str, List[Dict[str, Any]], Dict[str, Any]]] = {
                prod["idx"]: (gen_name, norm, placed, target_vf)
                for prod, gen_name, norm, placed, target_vf in batch_generated
            }
            fallback_fmt = next((f for f in formats if "compiled_slots" in f and f.get("is_mandatory_only")), formats[0] if (formats and "compiled_slots" in formats[0]) else None)
            for prod in remaining:
                p_idx = prod["idx"]
                g_name, n_name, pl, t_vf = last_map.get(p_idx, ("", "", [], first_vf))
                t_fid = str(t_vf["id"])
                t_flbl = t_vf.get("label") or format_display_label(t_vf["tokens"])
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
                elif not n_name and fallback_fmt is not None:
                    fb_slots = fallback_fmt.get("exec_slots") or fallback_fmt.get("compiled_slots") or []
                    fb_name, fb_placed, _, fb_vk = _eval_compiled_format_with_variant(prod["specs_lower"], fb_slots, strict_missing=False)
                    fb_norm = normalize_name_key(fb_name)
                    assignments[p_idx] = {
                        "idx": p_idx,
                        "generated_name": fb_name,
                        "norm_name": fb_norm,
                        "format_id": str(fallback_fmt["id"]),
                        "format_label": fallback_fmt.get("label") or format_display_label(fallback_fmt.get("tokens") or []),
                        "is_unique": False,
                        "duplicate_count": 1,
                        "placed": fb_placed,
                    }
                else:
                    assignments[p_idx] = {
                        "idx": p_idx,
                        "generated_name": g_name,
                        "norm_name": n_name,
                        "format_id": t_fid,
                        "format_label": t_flbl,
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
