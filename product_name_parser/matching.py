"""Shared comparison helpers between Extracted attribute values and 1SB Data specifications."""

from __future__ import annotations

import re
from typing import Any, Dict, FrozenSet, List, Set


_NUM_WORD_MAP: Dict[str, str] = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
    "ten": "10", "eleven": "11", "twelve": "12", "thirteen": "13", "fourteen": "14",
    "fifteen": "15", "sixteen": "16", "seventeen": "17", "eighteen": "18", "nineteen": "19",
    "twenty": "20", "thirty": "30", "forty": "40", "fifty": "50",
}

_MATCH_GLUE_WORDS: FrozenSet[str] = frozenset(
    {"and", "with", "in", "of", "for", "the", "a", "an", "on", "to", "by", "at", "or"}
)


def canon_norm_key(text: str) -> str:
    """Normalize special characters (periods, apostrophes, punctuation) for internal option/synonym comparison."""
    s = str(text or "").strip().lower()
    if not s:
        return ""
    s = re.sub(r"(?<!\d)['’]", "", s)
    s = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", s)
    s = re.sub(r'(?<!\d)"', " ", s)
    s = re.sub(r"[-_/,&:;!?*()\[\]{}`~@#$%^*+=|\\]+", " ", s)
    return " ".join(s.split())


def normalize_match_phrase(text: str) -> str:
    """Normalize punctuation, number words (three -> 3), and trailing plurals (drawers -> drawer) for matching."""
    cleaned = canon_norm_key(text)
    parts: List[str] = []
    for tok in cleaned.split():
        t = _NUM_WORD_MAP.get(tok, tok)
        if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]
        parts.append(t)
    return " ".join(parts)


def extract_norm_words(text: str, canon_map: Dict[str, str]) -> Set[str]:
    """Extract normalized content words (expanding phrase synonyms, ignoring special chars and glue words)."""
    segments = [seg.strip() for seg in re.split(r"[,/]+", str(text or "").strip()) if seg.strip()]
    if not segments:
        segments = [str(text or "").strip()]
    expanded_segs: List[str] = []
    for seg in segments:
        seg_k = canon_norm_key(seg)
        mapped = (canon_map.get(seg.lower()) or canon_map.get(seg_k)) if canon_map else None
        expanded_segs.append(mapped or seg)
    cleaned = canon_norm_key(" ".join(expanded_segs))
    all_toks: List[str] = []
    for t in cleaned.split():
        if canon_map:
            mapped = canon_map.get(t, t)
            if " " not in mapped:
                t = mapped.lower()
        t = _NUM_WORD_MAP.get(t, t)
        if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]
        if t:
            all_toks.append(t)
    content = {t for t in all_toks if t not in _MATCH_GLUE_WORDS}
    return content if content else set(all_toks)


def values_match_with_synonyms(
    ident_val: Any,
    spec_val: Any,
    attr_key: str,
    canon_by_label: Dict[str, Dict[str, str]],
    tolerate: bool = False,
) -> bool:
    """Return True when Identified value matches 1sb data (exact, synonym, special-char normalized, unordered same words, or tolerate overlap)."""
    ident_s = str(ident_val or "").strip()
    spec_s = str(spec_val or "").strip()
    if not ident_s or not spec_s:
        return False
    if ident_s.lower() == spec_s.lower():
        return True
    ident_ck = canon_norm_key(ident_s)
    spec_ck = canon_norm_key(spec_s)
    if ident_ck and ident_ck == spec_ck:
        return True
    k_low = str(attr_key or "").strip().lower()
    canon_map = (
        canon_by_label.get(k_low)
        or (canon_by_label.get("product type") if k_low == "ptype" else None)
        or (canon_by_label.get("ptype") if k_low == "product type" else None)
        or {}
    )
    if canon_map:
        c_ident_v = canon_map.get(ident_s.lower()) or canon_map.get(ident_ck) or ident_ck
        c_spec_v = canon_map.get(spec_s.lower()) or canon_map.get(spec_ck) or spec_ck
        if canon_norm_key(c_ident_v) == canon_norm_key(c_spec_v):
            return True
    ident_parts = [p.strip() for p in ident_s.split(",") if p.strip()]
    spec_parts = [p.strip() for p in spec_s.split(",") if p.strip()]
    t_ident = {
        canon_norm_key(canon_map.get(p.lower()) or canon_map.get(canon_norm_key(p)) or p)
        for p in ident_parts
    }
    t_spec = {
        canon_norm_key(canon_map.get(p.lower()) or canon_map.get(canon_norm_key(p)) or p)
        for p in spec_parts
    }
    t_ident.discard("")
    t_spec.discard("")
    if t_ident and t_spec and (t_ident & t_spec):
        return True
    n_ident = {normalize_match_phrase(p) for p in ident_parts}
    n_spec = {normalize_match_phrase(p) for p in spec_parts}
    n_ident.discard("")
    n_spec.discard("")
    if n_ident and n_spec and (n_ident & n_spec):
        return True
    c_ident = {x.replace(" ", "") for x in n_ident if x.replace(" ", "")}
    c_spec = {x.replace(" ", "") for x in n_spec if x.replace(" ", "")}
    if c_ident and c_spec and (c_ident & c_spec):
        return True

    # Same words in any order (e.g. "White/Gold" <-> "Gold and White") matches regardless of tolerate
    w_ident = extract_norm_words(ident_s, canon_map)
    w_spec = extract_norm_words(spec_s, canon_map)
    if w_ident and w_spec and w_ident == w_spec:
        return True
    wi_parts = [extract_norm_words(p, canon_map) for p in ident_parts]
    ws_parts = [extract_norm_words(p, canon_map) for p in spec_parts]
    if any(wi and ws and wi == ws for wi in wi_parts for ws in ws_parts):
        return True

    # When TOLERATE=1, matching any content word is sufficient (e.g. "Grey" <-> "Dark Grey")
    if tolerate and w_ident and w_spec and bool(w_ident & w_spec):
        return True
    return False
