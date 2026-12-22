"""Attribute Master CSV analyser and optimized lookup dictionary builder."""

from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

import pandas as pd

from .config import (
    ATTR_CODE_CANDIDATES,
    ATTR_ID_CANDIDATES,
    ATTR_LABEL_CANDIDATES,
    ATTR_OPTION_CANDIDATES,
    ATTR_SYNONYM_CANDIDATES,
    ExtractionConfig,
)
from .matching import canon_norm_key

logger = logging.getLogger(__name__)

_BOOLEAN_LIKE_VALUES: Set[str] = {
    "yes",
    "no",
    "true",
    "false",
    "y",
    "n",
    "1",
    "2",
    "3",
    "4",
    "5",
    "na",
    "n/a",
}

_PUNCT_SPACE_RE = re.compile(r"(?<=[a-z0-9])-(?=[a-z])|(?<=[a-z])-(?=[a-z0-9])")
_MULTI_SPACE_RE = re.compile(r"\s+")
_SPECIAL_CHAR_RE = re.compile(r"[^a-zA-Z0-9\s]")
_FEET_HYPHEN_RE = re.compile(r"'-(\d)")
_FEET_ZERO_INCH_RE = re.compile(r"'-?0\"")
_INCH_OPTION_RE = re.compile(r'^(\d+(?:\.\d+)?)"$')

_WORD_TO_NUM: Dict[str, str] = {
    "no": "0",
    "zero": "0",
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
    "thirteen": "13",
    "fourteen": "14",
    "fifteen": "15",
}
_NUM_TO_WORD: Dict[str, str] = {
    "0": "no",
    "1": "one",
    "2": "two",
    "3": "three",
    "4": "four",
    "5": "five",
    "6": "six",
    "7": "seven",
    "8": "eight",
    "9": "nine",
    "10": "ten",
    "11": "eleven",
    "12": "twelve",
    "13": "thirteen",
    "14": "fourteen",
    "15": "fifteen",
}


def normalize_phrase(text: str, hyphen_to_space: bool = False) -> str:
    """Normalize an attribute value or n-gram for deterministic lookup."""
    s = str(text).strip().lower()
    s = _FEET_ZERO_INCH_RE.sub("'", s)
    s = _FEET_HYPHEN_RE.sub(r"'\1", s)
    if hyphen_to_space:
        s = _PUNCT_SPACE_RE.sub(" ", s)
        s = s.replace(" - ", " ").replace("/", " ")
    s = _MULTI_SPACE_RE.sub(" ", s).strip()
    return s


def _plural_singular_variants(low: str) -> List[str]:
    """Generate singular/plural variants for the trailing word of any option or synonym phrase."""
    norm_low = _MULTI_SPACE_RE.sub(" ", str(low or "").strip().lower())
    if not norm_low:
        return []
    parts = norm_low.split()
    last = parts[-1]
    if not re.fullmatch(r"[a-z]{3,}", last):
        return []
    if re.fullmatch(r"[ivxlcdm]+", last) or last in {"the", "and", "for", "with", "not", "all", "one", "two", "six", "ten"}:
        return []
    prefix = " ".join(parts[:-1])
    out: List[str] = []
    if len(last) > 3 and not last.endswith(("ss", "us", "is")):
        if re.search(r"(?:ch|sh|x|z)es$", last):
            out.append(f"{prefix} {last[:-2]}".strip())
        elif last.endswith("ies") and len(last) > 4:
            out.append(f"{prefix} {last[:-3]}y".strip())
        elif last.endswith("s"):
            out.append(f"{prefix} {last[:-1]}".strip())
    if not last.endswith("s"):
        if re.search(r"(?:ch|sh|x|z)$", last):
            out.append(f"{prefix} {last}es".strip())
        elif re.search(r"[^aeiou]y$", last):
            out.append(f"{prefix} {last[:-1]}ies".strip())
        else:
            out.append(f"{prefix} {last}s".strip())
    return out


def _generate_meaning_aliases(code: str, opt: str) -> List[str]:
    """
    Generate meaning-equivalent normalized aliases from an actual CSV option
    (e.g., 'Eight Drawers' -> '8-drawer', '8 drawer'; '2 Piece' -> 'set of 2'; '48\"' -> '48 inch').
    """
    aliases: List[str] = []
    low = opt.strip().lower()
    parts = low.split()

    # 1. Numeric word <-> digit equivalence (e.g., Number Of Drawers, Pieces in Set)
    if parts and parts[0] in _WORD_TO_NUM:
        num = _WORD_TO_NUM[parts[0]]
        rest = " ".join(parts[1:])
        aliases.append(f"{num} {rest}")
        aliases.append(f"{num}-{rest}")
        if rest.endswith("s") and len(rest) > 2:
            sing = rest[:-1]
            aliases.append(f"{num} {sing}")
            aliases.append(f"{num}-{sing}")
            aliases.append(f"{parts[0]} {sing}")
    elif parts and parts[0] in _NUM_TO_WORD:
        word = _NUM_TO_WORD[parts[0]]
        rest = " ".join(parts[1:])
        aliases.append(f"{word} {rest}")
        aliases.append(f"{parts[0]}-{rest}")
        if rest == "piece":
            aliases.append(f"set of {parts[0]}")
            aliases.append(f"set of {word}")
            aliases.append(f"{parts[0]} pieces")
            aliases.append(f"{parts[0]}-pieces")
            aliases.append(f"{word} pieces")

    # 2. Inch dimension equivalence (e.g., 48" -> 48 inch, 48 inches, 48-inch)
    m_inch = _INCH_OPTION_RE.match(low)
    if m_inch:
        num = m_inch.group(1)
        aliases.extend([f"{num} inch", f"{num} inches", f"{num}-inch"])

    # 3. Slash & spaced-hyphen variants (e.g., 'Indoor/Outdoor' -> 'indoor outdoor', 'indoor and outdoor'; 'Mid - Century Modern' -> 'mid century modern')
    if "/" in low or " - " in low:
        aliases.append(_MULTI_SPACE_RE.sub(" ", low.replace("/", " ").replace(" - ", " ")).strip())
        if "/" in low and " " not in low:
            aliases.append(low.replace("/", " and "))

    # 4. Simple plural/singular and noun/adjective shape forms across options & synonyms
    if code == "table_top_shape" and low == "rectangular":
        aliases.append("rectangle")
    aliases.extend(_plural_singular_variants(low))

    return aliases


@dataclass
class CsvSchema:
    """Detected column mapping for the Attribute Master CSV."""

    code_col: Optional[str]
    label_col: str
    option_col: str
    id_col: Optional[str]
    all_columns: List[str]
    synonym_col: Optional[str] = None


@dataclass
class AttributeCandidate:
    """Single dictionary match candidate for a normalized phrase."""

    attribute_name: str
    attribute_code: str
    canonical_option: str
    attribute_id: str = ""
    is_derived_alias: bool = False
    is_synonym: bool = False
    priority: int = 50


@dataclass
class AttributeAnalysis:
    """Complete structural analysis of the Attribute Master CSV."""

    schema: CsvSchema
    total_rows: int
    exact_duplicate_rows: int
    missing_counts: Dict[str, int]
    distinct_attribute_codes: int
    distinct_attribute_names: int
    distinct_options_ci: int
    multi_word_option_count: int
    special_char_option_count: int
    attribute_summary_df: pd.DataFrame
    dictionary_table_df: pd.DataFrame
    duplicate_options_df: pd.DataFrame
    shared_labels_df: pd.DataFrame
    suffix_patterns: Dict[str, str] = field(default_factory=dict)


@dataclass
class AttributeDictionary:
    """Optimized in-memory lookup structures built once from the Attribute Master."""

    exact_lookup: Dict[str, List[AttributeCandidate]]
    hyphen_lookup: Dict[str, List[AttributeCandidate]]
    collapsed_lookup: Dict[str, List[AttributeCandidate]]
    fuzzy_choices_by_len: Dict[int, List[str]]
    fuzzy_norm_to_candidates: Dict[str, List[AttributeCandidate]]
    active_attribute_names: List[str]
    code_to_label: Dict[str, str]
    label_to_codes: Dict[str, Set[str]]
    known_brands_ci: Dict[str, str]
    known_ptype_ci: Dict[str, str]
    generic_color_norms: Set[str]
    material_norms: Set[str]
    max_ngram_tokens: int
    equivalent_code_groups: List[Set[str]] = field(default_factory=list)
    canon_by_label: Dict[str, Dict[str, str]] = field(default_factory=dict)
    label_to_ids: Dict[str, Set[str]] = field(default_factory=dict)


def detect_csv_schema(df: pd.DataFrame) -> CsvSchema:
    """Infer CSV columns dynamically without hardcoding a fixed schema."""
    cols = list(df.columns)
    lower_map = {str(c).strip().lower(): str(c) for c in cols}

    def pick(candidates: List[str]) -> Optional[str]:
        for cand in candidates:
            if cand in lower_map:
                return lower_map[cand]
        return None

    code_col = pick(ATTR_CODE_CANDIDATES)
    label_col = pick(ATTR_LABEL_CANDIDATES)
    option_col = pick(ATTR_OPTION_CANDIDATES)
    id_col = pick(ATTR_ID_CANDIDATES)
    synonym_col = pick(ATTR_SYNONYM_CANDIDATES)

    # Fallbacks for unfamiliar CSV headers
    if option_col is None and cols:
        # Prefer the column with highest unique cardinality that isn't id/code
        non_id = [c for c in cols if c not in {code_col, label_col, id_col, synonym_col}]
        if non_id:
            option_col = max(non_id, key=lambda c: df[c].nunique(dropna=True))
        else:
            option_col = cols[-1]

    if label_col is None:
        label_col = code_col if code_col is not None else cols[0]

    return CsvSchema(
        code_col=code_col,
        label_col=label_col,
        option_col=option_col,
        id_col=id_col,
        all_columns=[str(c) for c in cols],
        synonym_col=synonym_col,
    )


def _detect_dominant_suffix(options: List[str]) -> Optional[str]:
    """Detect if a majority of options in an attribute end with a constant word suffix like ' Collection'."""
    if not options:
        return None
    tail_counts: Counter[str] = Counter()
    for opt in options:
        parts = opt.strip().split()
        if len(parts) >= 2:
            tail_counts[parts[-1].lower()] += 1
    if not tail_counts:
        return None
    top_tail, top_count = tail_counts.most_common(1)[0]
    if top_tail == "collection" and top_count / len(options) >= 0.5:
        return "Collection"
    return None


def analyze_attribute_csv(df: pd.DataFrame, config: Optional[ExtractionConfig] = None) -> AttributeAnalysis:
    """Perform a complete structural analysis of the Attribute Master CSV."""
    cfg = config or ExtractionConfig()
    schema = detect_csv_schema(df)

    total_rows = len(df)
    missing_counts = {}
    for c in df.columns:
        ser = df[c]
        nulls = int(ser.isna().sum())
        blanks = int((~ser.isna() & (ser.astype(str).str.strip() == "")).sum())
        missing_counts[str(c)] = nulls + blanks

    exact_duplicate_rows = int(df.duplicated().sum())

    code_col = schema.code_col or schema.label_col
    label_col = schema.label_col
    opt_col = schema.option_col
    id_col = schema.id_col

    work = df.copy()
    work["_code"] = work[code_col].fillna("").astype(str).str.strip()
    work["_label"] = work[label_col].fillna("").astype(str).str.strip()
    work["_opt"] = work[opt_col].fillna("").astype(str).str.strip()
    work["_id"] = work[id_col].fillna("").astype(str).str.strip() if id_col else ""

    valid = work[(work["_code"] != "") & (work["_opt"] != "")].copy()
    valid["_opt_ci"] = valid["_opt"].str.lower()

    # Shared frontend labels across multiple attribute_codes
    label_codes = valid.groupby("_label")["_code"].unique()
    shared_rows = []
    for lbl, codes in label_codes.items():
        if len(codes) > 1:
            shared_rows.append({"Attribute Name (Label)": lbl, "Attribute Codes": ", ".join(sorted(codes)), "Code Count": len(codes)})
    shared_labels_df = pd.DataFrame(shared_rows)

    # Per-attribute summary
    summary_rows = []
    dict_rows = []
    suffix_patterns: Dict[str, str] = {}
    excluded_set = cfg.effective_excluded_codes()

    for code, grp in valid.groupby("_code", sort=True):
        opts = grp["_opt"].tolist()
        uniq_opts = list(dict.fromkeys(opts))
        uniq_ci = {o.lower() for o in uniq_opts}
        lbl = grp["_label"].iloc[0] or code
        aid = grp["_id"].iloc[0] if id_col else ""

        multi_word = sum(1 for o in uniq_opts if len(o.split()) > 1)
        special_char = sum(1 for o in uniq_opts if _SPECIAL_CHAR_RE.search(o))

        is_bool_like = len(uniq_ci) > 0 and uniq_ci.issubset(_BOOLEAN_LIKE_VALUES)
        is_excluded = (code in excluded_set) or is_bool_like
        exclusion_reason = ""
        if code in excluded_set:
            exclusion_reason = "Metadata / System attribute"
        elif is_bool_like:
            exclusion_reason = "Boolean / numeric rating values"

        dom_suffix = _detect_dominant_suffix(uniq_opts)
        if dom_suffix:
            suffix_patterns[code] = dom_suffix

        summary_rows.append(
            {
                "Attribute ID": aid,
                "Attribute Code": code,
                "Attribute Name": lbl,
                "Total Rows": len(grp),
                "Unique Options": len(uniq_opts),
                "Multi-Word Options": multi_word,
                "Special Char Options": special_char,
                "Dominant Suffix": dom_suffix or "",
                "Active for Matching": not is_excluded,
                "Notes": exclusion_reason,
                "Sample Options": ", ".join(uniq_opts[:8]),
            }
        )

        # Group dictionary summary with Excel-safe option string (<=32,000 chars)
        joined_opts = " | ".join(uniq_opts)
        if len(joined_opts) > 32000:
            joined_opts = joined_opts[:31950] + f" ... (+{len(uniq_opts)} total options)"

        dict_rows.append(
            {
                "Attribute Name": lbl,
                "Attribute Code": code,
                "Number of Options": len(uniq_opts),
                "Available Options": joined_opts,
                "Active for Matching": not is_excluded,
                "Notes": exclusion_reason,
            }
        )

    attribute_summary_df = pd.DataFrame(summary_rows).sort_values("Total Rows", ascending=False).reset_index(drop=True)
    dictionary_table_df = pd.DataFrame(dict_rows).sort_values("Number of Options", ascending=False).reset_index(drop=True)

    # Duplicate / overlapping options across different attributes
    opt_to_attrs: Dict[str, Set[Tuple[str, str]]] = defaultdict(set)
    opt_display: Dict[str, str] = {}
    for code, lbl, opt, opt_ci in zip(valid["_code"], valid["_label"], valid["_opt"], valid["_opt_ci"]):
        opt_to_attrs[opt_ci].add((code, lbl))
        opt_display.setdefault(opt_ci, opt)

    dup_rows = []
    for opt_ci, pairs in opt_to_attrs.items():
        if len(pairs) > 1:
            sorted_pairs = sorted(pairs)
            codes = [p[0] for p in sorted_pairs]
            labels = list(dict.fromkeys(p[1] for p in sorted_pairs))
            dup_rows.append(
                {
                    "Attribute Value": opt_display[opt_ci],
                    "Normalized Value": opt_ci,
                    "Attribute Codes": ", ".join(codes),
                    "Attribute Names": ", ".join(labels),
                    "Number of Occurrences": len(pairs),
                    "Same Semantic Label": len(labels) == 1,
                }
            )
    duplicate_options_df = (
        pd.DataFrame(dup_rows).sort_values(["Number of Occurrences", "Attribute Value"], ascending=[False, True]).reset_index(drop=True)
        if dup_rows
        else pd.DataFrame(columns=["Attribute Value", "Normalized Value", "Attribute Codes", "Attribute Names", "Number of Occurrences", "Same Semantic Label"])
    )

    all_uniq_ci = set(valid["_opt_ci"])
    multi_word_total = sum(1 for o in valid["_opt"].unique() if len(o.split()) > 1)
    special_total = sum(1 for o in valid["_opt"].unique() if _SPECIAL_CHAR_RE.search(o))

    return AttributeAnalysis(
        schema=schema,
        total_rows=total_rows,
        exact_duplicate_rows=exact_duplicate_rows,
        missing_counts=missing_counts,
        distinct_attribute_codes=int(valid["_code"].nunique()),
        distinct_attribute_names=int(valid["_label"].nunique()),
        distinct_options_ci=len(all_uniq_ci),
        multi_word_option_count=multi_word_total,
        special_char_option_count=special_total,
        attribute_summary_df=attribute_summary_df,
        dictionary_table_df=dictionary_table_df,
        duplicate_options_df=duplicate_options_df,
        shared_labels_df=shared_labels_df,
        suffix_patterns=suffix_patterns,
    )


def _parse_synonyms(raw_syn: str) -> List[str]:
    """Parse comma-separated synonym terms for a row, ignoring blanks."""
    if not raw_syn:
        return []
    out: List[str] = []
    for part in str(raw_syn).split(","):
        cleaned = part.strip()
        if cleaned and cleaned.lower() != "nan":
            out.append(cleaned)
    return out


def build_attribute_dictionary(
    df: pd.DataFrame,
    analysis: Optional[AttributeAnalysis] = None,
    config: Optional[ExtractionConfig] = None,
) -> AttributeDictionary:
    """Build optimized lookup tables and caches from the Attribute Master CSV."""
    cfg = config or ExtractionConfig()
    if analysis is None:
        analysis = analyze_attribute_csv(df, cfg)

    schema = analysis.schema
    code_col = schema.code_col or schema.label_col
    label_col = schema.label_col
    opt_col = schema.option_col
    id_col = schema.id_col
    syn_col = schema.synonym_col

    active_codes = set(
        analysis.attribute_summary_df.loc[
            analysis.attribute_summary_df["Active for Matching"], "Attribute Code"
        ].tolist()
    )

    cols_to_read = [code_col, label_col, opt_col]
    col_names = ["code", "label", "option"]
    if id_col:
        cols_to_read.append(id_col)
        col_names.append("attr_id")
    if syn_col:
        cols_to_read.append(syn_col)
        col_names.append("synonyms")

    work = df[cols_to_read].copy()
    work.columns = col_names
    if not id_col:
        work["attr_id"] = ""
    else:
        work["attr_id"] = work["attr_id"].fillna("").astype(str).str.strip()
    if not syn_col:
        work["synonyms"] = ""
    else:
        work["synonyms"] = work["synonyms"].fillna("").astype(str).str.strip()

    work["code"] = work["code"].fillna("").astype(str).str.strip()
    work["label"] = work["label"].fillna("").astype(str).str.strip()
    work["option"] = work["option"].fillna("").astype(str).str.strip()
    work = work[(work["code"].isin(active_codes)) & ((work["option"] != "") | (work["synonyms"] != ""))]

    exact_lookup: Dict[str, List[AttributeCandidate]] = defaultdict(list)
    hyphen_lookup: Dict[str, List[AttributeCandidate]] = defaultdict(list)
    collapsed_lookup: Dict[str, List[AttributeCandidate]] = defaultdict(list)
    fuzzy_norm_to_candidates: Dict[str, List[AttributeCandidate]] = defaultdict(list)

    code_to_label: Dict[str, str] = {}
    label_to_codes: Dict[str, Set[str]] = defaultdict(set)
    known_brands_ci: Dict[str, str] = {}
    known_ptype_ci: Dict[str, str] = {}
    generic_color_norms: Set[str] = set()
    material_norms: Set[str] = set()
    canon_by_label: Dict[str, Dict[str, str]] = {}
    label_to_ids: Dict[str, Set[str]] = defaultdict(set)
    seen_entry: Set[Tuple[str, str, str, bool]] = set()
    max_tokens = 1

    suffix_re_cache: Dict[str, re.Pattern[str]] = {}
    for code, suffix in analysis.suffix_patterns.items():
        if cfg.enable_collection_suffix_stripping:
            suffix_re_cache[code] = re.compile(rf"\s+{re.escape(suffix)}$", re.IGNORECASE)

    codes_list = work["code"].tolist()
    labels_list = work["label"].tolist()
    options_list = work["option"].tolist()
    aids_list = work["attr_id"].tolist()
    syns_list = work["synonyms"].tolist()

    # Pass 1: Index primary OPTION column (and its derived aliases) across all rows
    for code, lbl, opt, aid in zip(codes_list, labels_list, options_list, aids_list):
        attr_name = lbl or code
        code_to_label[code] = attr_name
        label_to_codes[attr_name].add(code)
        if aid:
            label_to_ids[attr_name.lower()].add(aid)
        if not opt:
            continue
        lbl_low = attr_name.lower()
        cmap = canon_by_label.setdefault(lbl_low, {})
        opt_low = opt.lower()
        opt_ck = canon_norm_key(opt)
        cmap.setdefault(opt_low, opt_low)
        if opt_ck:
            cmap.setdefault(opt_ck, opt_ck)
        prio = cfg.attribute_priority.get(code, 50)

        if code == "brand" or attr_name.lower() == "brand":
            known_brands_ci[opt.lower()] = opt
        if code in {"ptype", "type_group"} or attr_name.lower() in {"ptype", "category"}:
            known_ptype_ci.setdefault(opt.lower(), opt)

        norm = normalize_phrase(opt, hyphen_to_space=False)
        if not norm:
            continue
        if code == "color_gen":
            generic_color_norms.add(norm)
        if code in {"material_type", "upholstery_material", "frame_material", "seat_material"}:
            material_norms.add(norm)
        tok_cnt = len(norm.split())
        if tok_cnt <= cfg.max_ngram_size:
            max_tokens = max(max_tokens, tok_cnt)

        key_exact = (norm, code, attr_name, False)
        if key_exact not in seen_entry:
            seen_entry.add(key_exact)
            cand = AttributeCandidate(
                attribute_name=attr_name,
                attribute_code=code,
                canonical_option=opt,
                attribute_id=aid,
                is_derived_alias=False,
                is_synonym=False,
                priority=prio,
            )
            exact_lookup[norm].append(cand)
            h_norm = normalize_phrase(opt, hyphen_to_space=True)
            if h_norm != norm:
                hyphen_lookup[h_norm].append(cand)
            if len(norm) >= 4 and code != "collection_type":
                fuzzy_norm_to_candidates[norm].append(cand)
            if code in {"ptype", "type_group", "bed_type", "chair_type", "desk_type", "clock_type"} and " " not in norm and len(norm) >= 7:
                collapsed_lookup[norm].append(cand)

            # Index meaning-equivalent aliases (8-Drawer <-> Eight Drawers, Set of 2 <-> 2 Piece, 48 Inch <-> 48", plural/singular)
            for alias_str in _generate_meaning_aliases(code, opt):
                a_norm = normalize_phrase(alias_str, hyphen_to_space=False)
                if not a_norm:
                    continue
                a_tok_cnt = len(a_norm.split())
                if a_tok_cnt <= cfg.max_ngram_size:
                    max_tokens = max(max_tokens, a_tok_cnt)
                a_key = (a_norm, code, attr_name, False)
                if a_key not in seen_entry:
                    seen_entry.add(a_key)
                    exact_lookup[a_norm].append(cand)
                ah_norm = normalize_phrase(alias_str, hyphen_to_space=True)
                if ah_norm and ah_norm != a_norm:
                    hyphen_lookup[ah_norm].append(cand)

        # Suffix-stripped alias (e.g., "Estrella Collection" -> "Estrella")
        if code in suffix_re_cache:
            stripped = suffix_re_cache[code].sub("", opt).strip()
            if stripped and stripped.lower() != opt.lower():
                s_norm = normalize_phrase(stripped, hyphen_to_space=False)
                if s_norm and len(s_norm) >= 2:
                    s_tok_cnt = len(s_norm.split())
                    if s_tok_cnt <= cfg.max_ngram_size:
                        max_tokens = max(max_tokens, s_tok_cnt)
                    key_alias = (s_norm, code, attr_name, True)
                    if key_alias not in seen_entry:
                        seen_entry.add(key_alias)
                        alias_cand = AttributeCandidate(
                            attribute_name=attr_name,
                            attribute_code=code,
                            canonical_option=stripped,
                            attribute_id=aid,
                            is_derived_alias=True,
                            is_synonym=False,
                            priority=max(1, prio - 15),
                        )
                        exact_lookup[s_norm].append(alias_cand)
                        sh_norm = normalize_phrase(stripped, hyphen_to_space=True)
                        if sh_norm != s_norm:
                            hyphen_lookup[sh_norm].append(alias_cand)
                        for p_var in _plural_singular_variants(stripped):
                            p_norm = normalize_phrase(p_var, hyphen_to_space=False)
                            if p_norm and (p_norm, code, attr_name, True) not in seen_entry:
                                seen_entry.add((p_norm, code, attr_name, True))
                                exact_lookup[p_norm].append(alias_cand)
                            ph_norm = normalize_phrase(p_var, hyphen_to_space=True)
                            if ph_norm and ph_norm != p_norm:
                                hyphen_lookup[ph_norm].append(alias_cand)

    # Pass 2: Index SYNONYMS column per row at the exact same level as OPTION
    if syn_col:
        for code, lbl, opt, aid, syn_raw in zip(codes_list, labels_list, options_list, aids_list, syns_list):
            if not syn_raw:
                continue
            attr_name = lbl or code
            prio = cfg.attribute_priority.get(code, 50)
            syn_prio = prio

            for syn_str in _parse_synonyms(syn_raw):
                syn_low = syn_str.strip().lower()
                if syn_low:
                    cmap_s = canon_by_label.setdefault(attr_name.lower(), {})
                    opt_low_s = opt.strip().lower() if opt else syn_low
                    opt_ck_s = canon_norm_key(opt) if opt else canon_norm_key(syn_str)
                    cmap_s.setdefault(syn_low, opt_low_s)
                    syn_ck_s = canon_norm_key(syn_str)
                    if syn_ck_s:
                        cmap_s.setdefault(syn_ck_s, opt_ck_s or opt_low_s)
                syn_norm = normalize_phrase(syn_str, hyphen_to_space=False)
                if not syn_norm:
                    continue
                # If this attribute already matches this normalized term as a primary OPTION, keep OPTION first
                if (syn_norm, code, attr_name, False) in seen_entry:
                    continue
                syn_key = (syn_norm, code, attr_name, False)
                if syn_key in seen_entry:
                    continue
                seen_entry.add(syn_key)

                s_tok_cnt = len(syn_norm.split())
                if s_tok_cnt <= cfg.max_ngram_size:
                    max_tokens = max(max_tokens, s_tok_cnt)

                syn_cand = AttributeCandidate(
                    attribute_name=attr_name,
                    attribute_code=code,
                    canonical_option=opt or syn_str,
                    attribute_id=aid,
                    is_derived_alias=False,
                    is_synonym=True,
                    priority=syn_prio,
                )
                exact_lookup[syn_norm].append(syn_cand)
                sh_norm = normalize_phrase(syn_str, hyphen_to_space=True)
                if sh_norm and sh_norm != syn_norm:
                    hyphen_lookup[sh_norm].append(syn_cand)
                # Also allow abbreviated periods like "Est. King" to match tokenized "Est King"
                if "." in syn_str:
                    dotless_norm = normalize_phrase(re.sub(r"(?<!\d)\.(?!\d)", "", syn_str), hyphen_to_space=True)
                    if dotless_norm and dotless_norm != syn_norm and dotless_norm != sh_norm:
                        hyphen_lookup[dotless_norm].append(syn_cand)
                if len(syn_norm) >= 4 and code != "collection_type":
                    fuzzy_norm_to_candidates[syn_norm].append(syn_cand)
                for s_alias in _generate_meaning_aliases(code, syn_str):
                    sa_norm = normalize_phrase(s_alias, hyphen_to_space=False)
                    if sa_norm and (sa_norm, code, attr_name, False) not in seen_entry:
                        seen_entry.add((sa_norm, code, attr_name, False))
                        sa_tok_cnt = len(sa_norm.split())
                        if sa_tok_cnt <= cfg.max_ngram_size:
                            max_tokens = max(max_tokens, sa_tok_cnt)
                        exact_lookup[sa_norm].append(syn_cand)
                    sah_norm = normalize_phrase(s_alias, hyphen_to_space=True)
                    if sah_norm and sah_norm != sa_norm:
                        hyphen_lookup[sah_norm].append(syn_cand)

    # Group fuzzy pool by string length for ultra-fast length-windowed RapidFuzz lookup
    fuzzy_choices_by_len: Dict[int, List[str]] = defaultdict(list)
    for norm_opt in fuzzy_norm_to_candidates:
        fuzzy_choices_by_len[len(norm_opt)].append(norm_opt)

    active_attribute_names = sorted(label_to_codes.keys())

    # Equivalent semantic groups that should auto-resolve to the higher-priority member
    equivalent_groups: List[Set[str]] = [
        {"ptype", "type_group"},
        {"color", "color_gen", "also_available"},
        {"material_type", "material_group"},
        {"style", "virtual_style"},
        {"bed_size_measure", "bed_size"},
        {"comfort_level", "mattress_comfort"},
        {"layout_navigate", "layout_icon"},
    ]

    logger.info(
        "Built attribute dictionary: %d active labels, %d exact phrases, %d fuzzy phrases, max_ngram=%d",
        len(active_attribute_names),
        len(exact_lookup),
        len(fuzzy_norm_to_candidates),
        max_tokens,
    )

    return AttributeDictionary(
        exact_lookup=dict(exact_lookup),
        hyphen_lookup=dict(hyphen_lookup),
        collapsed_lookup=dict(collapsed_lookup),
        fuzzy_choices_by_len=dict(fuzzy_choices_by_len),
        fuzzy_norm_to_candidates=dict(fuzzy_norm_to_candidates),
        active_attribute_names=active_attribute_names,
        code_to_label=code_to_label,
        label_to_codes=dict(label_to_codes),
        known_brands_ci=known_brands_ci,
        known_ptype_ci=known_ptype_ci,
        generic_color_norms=generic_color_norms,
        material_norms=material_norms,
        max_ngram_tokens=min(max_tokens, cfg.max_ngram_size),
        equivalent_code_groups=equivalent_groups,
        canon_by_label=canon_by_label,
        label_to_ids={k: set(v) for k, v in label_to_ids.items()},
    )
