"""End-to-end orchestration pipeline for category-scoped attribute_id extraction and 3 outputs."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

import pandas as pd

from .attribute_analyser import AttributeAnalysis, AttributeDictionary, analyze_attribute_csv, build_attribute_dictionary
from .config import ExtractionConfig, LOGS_DIR, OUTPUT_DIR
from .extractor import ExtractionResult, ProductAttributeExtractor, compute_unidentified_words_and_spans
from .file_handler import export_all_products_csv, export_styled_xlsx
from .format_identifier import (
    assign_global_format_ids,
    build_category_all_attribute_patterns,
    build_category_attribute_patterns,
)

logger = logging.getLogger(__name__)


class PipelineCancelledError(Exception):
    """Raised when a running extraction pipeline is stopped by cancellation."""


@dataclass
class PipelineResult:
    """Container for all 4 outputs and run statistics."""

    all_products_df: pd.DataFrame
    category_patterns_df: pd.DataFrame
    category_all_patterns_df: pd.DataFrame
    format_records_df: pd.DataFrame
    analysis: AttributeAnalysis
    extraction_stats: Dict[str, Any]
    extraction_results: List[ExtractionResult]
    error_count: int
    errors: List[str] = field(default_factory=list)


def setup_logging(log_dir: Path = LOGS_DIR) -> Path:
    """Configure file logging cleanly without duplicating handlers."""
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "extraction.log"
    root = logging.getLogger("product_name_parser")
    if not root.handlers:
        root.setLevel(logging.INFO)
        fh = logging.FileHandler(log_path, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        root.addHandler(fh)
    return log_path


def build_category_attr_rules(
    category_attrs_df: pd.DataFrame,
) -> Tuple[
    Dict[str, Set[str]],
    Dict[str, Set[str]],
    Dict[str, Set[str]],
    Dict[str, Dict[str, float]],
    Dict[str, Dict[str, float]],
    Dict[str, Dict[str, float]],
]:
    """
    Build mappings and category priority maps from `1sb-category_attributes.xlsx`:
      - cat_id_map / cat_id_pcts: CATEGORY ID -> allowed ATTRIBUTE IDs / priority score
      - cat_path_map / cat_path_pcts: CATEGORY.lower() -> allowed ATTRIBUTE IDs / priority score
      - cat_leaf_map / cat_leaf_pcts: leaf category lower -> allowed ATTRIBUTE IDs / priority score
    Uses `POSITION` (smaller number = higher priority: `1_000_000 - position`) when present,
    falling back to `ATTRIBUTE ITEM %` when `POSITION` is absent.
    """
    cols = {str(c).strip().lower(): str(c) for c in category_attrs_df.columns}
    cid_col = cols.get("category id") or cols.get("category_id")
    cat_col = cols.get("category") or cols.get("category path")
    aid_col = cols.get("attribute id") or cols.get("attribute_id")
    pct_col = cols.get("attribute item %") or cols.get("attribute_item_%") or cols.get("attribute item pct")
    pos_col = cols.get("position")

    cat_id_map: Dict[str, Set[str]] = {}
    cat_path_map: Dict[str, Set[str]] = {}
    cat_leaf_map: Dict[str, Set[str]] = {}
    cat_id_pcts: Dict[str, Dict[str, float]] = {}
    cat_path_pcts: Dict[str, Dict[str, float]] = {}
    cat_leaf_pcts: Dict[str, Dict[str, float]] = {}

    if not aid_col:
        return cat_id_map, cat_path_map, cat_leaf_map, cat_id_pcts, cat_path_pcts, cat_leaf_pcts

    cids = category_attrs_df[cid_col].tolist() if cid_col else [""] * len(category_attrs_df)
    cats = category_attrs_df[cat_col].tolist() if cat_col else [""] * len(category_attrs_df)
    aids = category_attrs_df[aid_col].tolist()
    pcts = category_attrs_df[pct_col].tolist() if pct_col else [0.0] * len(category_attrs_df)
    poss = category_attrs_df[pos_col].tolist() if pos_col else [None] * len(category_attrs_df)

    for raw_cid, raw_cat, raw_aid, raw_pct, raw_pos in zip(cids, cats, aids, pcts, poss):
        if pd.isna(raw_aid):
            continue
        aid = str(raw_aid).strip()
        if not aid:
            continue
        prio_val: Optional[float] = None
        if pos_col is not None and raw_pos is not None and not pd.isna(raw_pos) and str(raw_pos).strip() != "":
            try:
                prio_val = 1_000_000.0 - float(raw_pos)
            except (TypeError, ValueError):
                prio_val = None
        if prio_val is None:
            try:
                prio_val = 0.0 if raw_pct is None or pd.isna(raw_pct) or str(raw_pct).strip() == "" else float(raw_pct)
            except (TypeError, ValueError):
                prio_val = 0.0

        if raw_cid is not None and not pd.isna(raw_cid):
            cid_s = str(raw_cid).strip()
            if cid_s:
                cat_id_map.setdefault(cid_s, set()).add(aid)
                d_id = cat_id_pcts.setdefault(cid_s, {})
                if aid not in d_id or prio_val > d_id[aid]:
                    d_id[aid] = prio_val

        if raw_cat is not None and not pd.isna(raw_cat):
            cat_s = str(raw_cat).strip().lower()
            if cat_s:
                cat_path_map.setdefault(cat_s, set()).add(aid)
                d_path = cat_path_pcts.setdefault(cat_s, {})
                if aid not in d_path or prio_val > d_path[aid]:
                    d_path[aid] = prio_val

                leaf = cat_s.split("/")[-1].strip()
                if leaf:
                    cat_leaf_map.setdefault(leaf, set()).add(aid)
                    d_leaf = cat_leaf_pcts.setdefault(leaf, {})
                    if aid not in d_leaf or prio_val > d_leaf[aid]:
                        d_leaf[aid] = prio_val

    return cat_id_map, cat_path_map, cat_leaf_map, cat_id_pcts, cat_path_pcts, cat_leaf_pcts


def _build_flag_attr_rules(
    category_attrs_df: pd.DataFrame,
    flag_candidates: Tuple[str, ...],
) -> Tuple[Dict[str, Set[str]], Dict[str, Set[str]], Dict[str, Set[str]]]:
    """Build `{category_key: set_of_attr_ids}` where any candidate boolean column equals 1/true."""
    cols = {str(c).strip().lower(): str(c) for c in category_attrs_df.columns}
    cid_col = cols.get("category id") or cols.get("category_id")
    cat_col = cols.get("category") or cols.get("category path")
    aid_col = cols.get("attribute id") or cols.get("attribute_id")
    flag_col: Optional[str] = None
    for cand in flag_candidates:
        if cand in cols:
            flag_col = cols[cand]
            break

    cat_id_flags: Dict[str, Set[str]] = {}
    cat_path_flags: Dict[str, Set[str]] = {}
    cat_leaf_flags: Dict[str, Set[str]] = {}

    if not aid_col or not flag_col:
        return cat_id_flags, cat_path_flags, cat_leaf_flags

    cids = category_attrs_df[cid_col].tolist() if cid_col else [""] * len(category_attrs_df)
    cats = category_attrs_df[cat_col].tolist() if cat_col else [""] * len(category_attrs_df)
    aids = category_attrs_df[aid_col].tolist()
    flags = category_attrs_df[flag_col].tolist()

    for raw_cid, raw_cat, raw_aid, raw_flag in zip(cids, cats, aids, flags):
        if pd.isna(raw_aid) or raw_flag is None or pd.isna(raw_flag):
            continue
        aid = str(raw_aid).strip()
        if not aid:
            continue
        if str(raw_flag).strip().lower() not in {"1", "1.0", "true", "yes"}:
            continue

        if raw_cid is not None and not pd.isna(raw_cid):
            cid_s = str(raw_cid).strip()
            if cid_s:
                cat_id_flags.setdefault(cid_s, set()).add(aid)

        if raw_cat is not None and not pd.isna(raw_cat):
            cat_s = str(raw_cat).strip().lower()
            if cat_s:
                cat_path_flags.setdefault(cat_s, set()).add(aid)
                leaf = cat_s.split("/")[-1].strip()
                if leaf:
                    cat_leaf_flags.setdefault(leaf, set()).add(aid)

    return cat_id_flags, cat_path_flags, cat_leaf_flags


def build_category_single_attr_rules(
    category_attrs_df: pd.DataFrame,
) -> Tuple[Dict[str, Set[str]], Dict[str, Set[str]], Dict[str, Set[str]]]:
    """Build `{category_key: set_of_allow_single_attr_ids}` where `ALLOW SINGLE` == 1."""
    return _build_flag_attr_rules(category_attrs_df, ("allow single", "allow_single"))


def build_category_tolerate_attr_rules(
    category_attrs_df: pd.DataFrame,
) -> Tuple[Dict[str, Set[str]], Dict[str, Set[str]], Dict[str, Set[str]]]:
    """Build `{category_key: set_of_tolerate_attr_ids}` where `TOLERATE` == 1."""
    return _build_flag_attr_rules(category_attrs_df, ("tolerate",))


def resolve_category_tolerate_ids(
    cid_s: str,
    path_s: str,
    cat_s: str,
    cat_id_tol: Dict[str, Set[str]],
    cat_path_tol: Dict[str, Set[str]],
    cat_leaf_tol: Dict[str, Set[str]],
) -> Set[str]:
    """Resolve tolerate_attr_ids for a product category matching resolve_category_scope order."""
    cid_parts = [p.strip() for p in cid_s.split("|") if p.strip() in cat_id_tol] if cid_s else []
    if cid_parts:
        return set().union(*(cat_id_tol[p] for p in cid_parts))
    path_parts = [p.strip() for p in path_s.split("|") if p.strip() in cat_path_tol] if path_s else []
    if path_parts:
        return set().union(*(cat_path_tol[p] for p in path_parts))
    if cat_s and cat_s in cat_path_tol:
        return cat_path_tol[cat_s]
    if cat_s and cat_s in cat_leaf_tol:
        return cat_leaf_tol[cat_s]
    return set()


def resolve_category_scope(
    cid_s: str,
    path_s: str,
    cat_s: str,
    cat_id_map: Dict[str, Set[str]],
    cat_path_map: Dict[str, Set[str]],
    cat_leaf_map: Dict[str, Set[str]],
    cat_id_pcts: Dict[str, Dict[str, float]],
    cat_path_pcts: Dict[str, Dict[str, float]],
    cat_leaf_pcts: Dict[str, Dict[str, float]],
    cat_id_singles: Optional[Dict[str, Set[str]]] = None,
    cat_path_singles: Optional[Dict[str, Set[str]]] = None,
    cat_leaf_singles: Optional[Dict[str, Set[str]]] = None,
) -> Tuple[Set[str], Dict[str, float], Set[str], str]:
    """Resolve allowed_ids, priority scores, single_value_attr_ids, and scope_key for a product category."""
    cid_parts = [p.strip() for p in cid_s.split("|") if p.strip() in cat_id_map] if cid_s else []
    path_parts = [p.strip() for p in path_s.split("|") if p.strip() in cat_path_map] if path_s else []

    if cid_parts:
        if len(cid_parts) == 1:
            p0 = cid_parts[0]
            allowed_ids = cat_id_map[p0]
            allowed_pcts = cat_id_pcts.get(p0) or {}
            single_ids = (cat_id_singles or {}).get(p0, set())
        else:
            allowed_ids = set().union(*(cat_id_map[p] for p in cid_parts))
            allowed_pcts = {}
            for p in cid_parts:
                for k_aid, v_pct in cat_id_pcts.get(p, {}).items():
                    if k_aid not in allowed_pcts or v_pct > allowed_pcts[k_aid]:
                        allowed_pcts[k_aid] = v_pct
            single_ids = set().union(*((cat_id_singles or {}).get(p, set()) for p in cid_parts))
        return allowed_ids, allowed_pcts, single_ids, f"cid:{'|'.join(cid_parts)}"

    if path_parts:
        if len(path_parts) == 1:
            p0 = path_parts[0]
            allowed_ids = cat_path_map[p0]
            allowed_pcts = cat_path_pcts.get(p0) or {}
            single_ids = (cat_path_singles or {}).get(p0, set())
        else:
            allowed_ids = set().union(*(cat_path_map[p] for p in path_parts))
            allowed_pcts = {}
            for p in path_parts:
                for k_aid, v_pct in cat_path_pcts.get(p, {}).items():
                    if k_aid not in allowed_pcts or v_pct > allowed_pcts[k_aid]:
                        allowed_pcts[k_aid] = v_pct
            single_ids = set().union(*((cat_path_singles or {}).get(p, set()) for p in path_parts))
        return allowed_ids, allowed_pcts, single_ids, f"path:{'|'.join(path_parts)}"

    if cat_s and cat_s in cat_path_map:
        return (
            cat_path_map[cat_s],
            cat_path_pcts.get(cat_s) or {},
            (cat_path_singles or {}).get(cat_s, set()),
            f"cat:{cat_s}",
        )
    if cat_s and cat_s in cat_leaf_map:
        return (
            cat_leaf_map[cat_s],
            cat_leaf_pcts.get(cat_s) or {},
            (cat_leaf_singles or {}).get(cat_s, set()),
            f"leaf:{cat_s}",
        )
    return set(), {}, set(), "unmapped"


def build_category_allowed_attr_ids(
    category_attrs_df: pd.DataFrame,
) -> Tuple[Dict[str, Set[str]], Dict[str, Set[str]]]:
    """
    Backwards-compatible helper returning only:
      - cat_id_to_attr_ids: CATEGORY ID -> set of allowed ATTRIBUTE IDs
      - cat_path_to_attr_ids: CATEGORY.lower() -> set of allowed ATTRIBUTE IDs
    """
    cat_id_map, cat_path_map, _leaf, _id_p, _path_p, _leaf_p = build_category_attr_rules(category_attrs_df)
    return cat_id_map, cat_path_map


def compute_other_attributes_map(
    res_scoped: ExtractionResult,
    res_global: ExtractionResult,
    allowed_ids: Optional[Set[str]],
) -> Dict[str, str]:
    """
    Identify attributes present in product name & attribute-option master
    that were filtered out because their attribute_id is not in allowed_ids,
    ensuring no token span or value already assigned to another key is reused.
    """
    if allowed_ids is None:
        return {}
    scoped_spans = [(m.start_tok, m.end_tok) for m in res_scoped.matches]
    assigned_val_to_key: Dict[str, str] = {}
    for m in res_scoped.matches:
        vn = m.extracted_value.strip().lower()
        if vn:
            assigned_val_to_key.setdefault(vn, m.attribute_name)
    for attr_k, attr_v in (res_scoped.attributes_dict or {}).items():
        for part in str(attr_v or "").split(","):
            vn = part.strip().lower()
            if vn:
                assigned_val_to_key.setdefault(vn, attr_k)

    filtered_map: Dict[str, List[str]] = {}
    seen_vals_per_attr: Dict[str, Set[str]] = {}
    for gm in res_global.matches:
        if gm.match_type == "Reference":
            continue
        if gm.attribute_id and gm.attribute_id in allowed_ids:
            continue
        if any(not (gm.end_tok <= s or gm.start_tok >= e) for s, e in scoped_spans):
            continue
        vn = gm.extracted_value.strip().lower()
        if vn and vn in assigned_val_to_key and assigned_val_to_key[vn] != gm.attribute_name:
            continue
        if vn:
            assigned_val_to_key[vn] = gm.attribute_name
        vals = filtered_map.setdefault(gm.attribute_name, [])
        seen_set = seen_vals_per_attr.setdefault(gm.attribute_name, set())
        if vn not in seen_set:
            seen_set.add(vn)
            vals.append(gm.extracted_value)
    return {k: ", ".join(v) for k, v in filtered_map.items()}


def _detect_col(df: pd.DataFrame, candidates: List[str]) -> Optional[str]:
    lower_map = {str(c).strip().lower(): str(c) for c in df.columns}
    for cand in candidates:
        if cand in lower_map:
            return lower_map[cand]
    return None


def run_extraction_pipeline(
    products_df: pd.DataFrame,
    attributes_df: pd.DataFrame,
    name_col: str,
    brand_col: Optional[str] = None,
    category_col: Optional[str] = None,
    category_path_col: Optional[str] = None,
    category_id_col: Optional[str] = None,
    product_id_col: Optional[str] = None,
    web_id_col: Optional[str] = None,
    approved_df: Optional[pd.DataFrame] = None,
    config: Optional[ExtractionConfig] = None,
    analysis: Optional[AttributeAnalysis] = None,
    attr_dict: Optional[AttributeDictionary] = None,
    progress_callback: Optional[Callable[[int, int, Dict[str, Any]], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> PipelineResult:
    """
    Execute category-scoped attribute_id extraction across all products and generate:
      1. all_products_extraction.csv
      2. category-wise-name-formats-mapped-attributes.xlsx
      3. category-wise-name-formats-all-attributes.xlsx
      4. format-records.xlsx
    """
    setup_logging()
    cfg = config or ExtractionConfig()

    if analysis is None:
        analysis = analyze_attribute_csv(attributes_df, cfg)
    if attr_dict is None:
        attr_dict = build_attribute_dictionary(attributes_df, analysis=analysis, config=cfg)

    extractor = ProductAttributeExtractor(attr_dict, cfg)

    cat_id_map: Dict[str, Set[str]] = {}
    cat_path_map: Dict[str, Set[str]] = {}
    cat_leaf_map: Dict[str, Set[str]] = {}
    cat_id_pcts: Dict[str, Dict[str, float]] = {}
    cat_path_pcts: Dict[str, Dict[str, float]] = {}
    cat_leaf_pcts: Dict[str, Dict[str, float]] = {}
    cat_id_singles: Dict[str, Set[str]] = {}
    cat_path_singles: Dict[str, Set[str]] = {}
    cat_leaf_singles: Dict[str, Set[str]] = {}
    cat_id_tol: Dict[str, Set[str]] = {}
    cat_path_tol: Dict[str, Set[str]] = {}
    cat_leaf_tol: Dict[str, Set[str]] = {}
    has_category_scope = approved_df is not None and not approved_df.empty
    if has_category_scope and approved_df is not None:
        cat_id_map, cat_path_map, cat_leaf_map, cat_id_pcts, cat_path_pcts, cat_leaf_pcts = build_category_attr_rules(approved_df)
        cat_id_singles, cat_path_singles, cat_leaf_singles = build_category_single_attr_rules(approved_df)
        cat_id_tol, cat_path_tol, cat_leaf_tol = build_category_tolerate_attr_rules(approved_df)

    if product_id_col is None:
        product_id_col = _detect_col(products_df, ["product id", "product_id", "id"])
    if category_id_col is None:
        category_id_col = _detect_col(products_df, ["category id", "category_id"])

    total = len(products_df)
    prod_ids_list = products_df[product_id_col].tolist() if (product_id_col and product_id_col in products_df.columns) else list(range(1, total + 1))
    names_list = products_df[name_col].tolist() if name_col in products_df.columns else [""] * total
    brands_list = products_df[brand_col].tolist() if (brand_col and brand_col in products_df.columns) else [""] * total
    cats_list = products_df[category_col].tolist() if (category_col and category_col in products_df.columns) else [""] * total
    cat_paths_list = products_df[category_path_col].tolist() if (category_path_col and category_path_col in products_df.columns) else [""] * total
    cat_ids_list = products_df[category_id_col].tolist() if (category_id_col and category_id_col in products_df.columns) else [""] * total
    web_ids_list = products_df[web_id_col].tolist() if (web_id_col and web_id_col in products_df.columns) else [""] * total

    # Pre-extract 1SB spec columns (mapped via ATTRIBUTE_CODE -> FRONTEND_LABEL) for ALLOW SINGLE & Material->Color resolution
    meta_cols_lower = {
        str(c).strip().lower()
        for c in (name_col, brand_col, category_col, category_path_col, category_id_col, product_id_col, web_id_col)
        if c
    } | {"product id", "product_id", "id", "category id", "category_id", "web id", "web_id", "webid", "sku", "product url", "product_url", "url", "product link", "link"}
    spec_col_entries: List[Tuple[str, List[Any]]] = []
    for col_name in products_df.columns:
        col_low = str(col_name).strip().lower()
        if not col_low or col_low in meta_cols_lower or col_low.startswith("column_"):
            continue
        label_low = attr_dict.code_to_label.get(col_low, str(col_name).strip()).strip().lower()
        if label_low:
            spec_col_entries.append((label_low, products_df[col_name].tolist()))

    extraction_results: List[ExtractionResult] = []
    other_maps_list: List[Dict[str, str]] = []
    other_attrs_json_list: List[str] = []
    errors: List[str] = []

    success_count = 0
    complete_count = 0
    fuzzy_count = 0

    report_interval = max(1, min(2000, total // 40 if total >= 40 else 1))

    for idx in range(total):
        if cancel_check and cancel_check():
            raise PipelineCancelledError("Processing stopped by user.")

        pname = names_list[idx]
        pbrand = brands_list[idx]
        pcat = cats_list[idx]
        ppath = cat_paths_list[idx]
        pcid = cat_ids_list[idx]

        # Determine allowed ATTRIBUTE_IDs, priority map, ALLOW SINGLE, and TOLERATE attr IDs for this product's category
        allowed_ids: Optional[Set[str]] = None
        allowed_pcts: Optional[Dict[str, float]] = None
        single_ids: Optional[Set[str]] = None
        tol_ids: Optional[Set[str]] = None
        scope_key = ""
        if has_category_scope:
            cid_s = "" if pcid is None or str(pcid).lower() == "nan" else str(pcid).strip()
            path_s = "" if ppath is None or str(ppath).lower() == "nan" else str(ppath).strip().lower()
            cat_s = "" if pcat is None or str(pcat).lower() == "nan" else str(pcat).strip().lower()
            allowed_ids, allowed_pcts, single_ids, scope_key = resolve_category_scope(
                cid_s, path_s, cat_s,
                cat_id_map, cat_path_map, cat_leaf_map,
                cat_id_pcts, cat_path_pcts, cat_leaf_pcts,
                cat_id_singles, cat_path_singles, cat_leaf_singles,
            )
            tol_ids = resolve_category_tolerate_ids(cid_s, path_s, cat_s, cat_id_tol, cat_path_tol, cat_leaf_tol)

        row_specs: Dict[str, str] = {}
        for s_lbl, s_vals in spec_col_entries:
            rv = s_vals[idx]
            if rv is not None and not pd.isna(rv):
                sv = str(rv).strip()
                if sv and sv.lower() not in {"nan", "none"} and s_lbl not in row_specs:
                    row_specs[s_lbl] = sv
        if pbrand is not None and not pd.isna(pbrand):
            bs = str(pbrand).strip()
            if bs and bs.lower() != "nan" and "brand" not in row_specs:
                row_specs["brand"] = bs

        try:
            res = extractor.extract(
                pname,
                ref_brand=pbrand,
                ref_category=pcat,
                allowed_attr_ids=allowed_ids,
                attr_priority_pcts=allowed_pcts,
                scope_key=scope_key,
                single_value_attr_ids=single_ids,
                ref_specs=row_specs or None,
                tolerate_attr_ids=tol_ids,
            )
            if has_category_scope and allowed_ids is not None:
                other_map = res.other_attributes_dict or {}
                other_json = json.dumps(other_map, ensure_ascii=False)
            else:
                other_map = {}
                other_json = "{}"
        except Exception as exc:
            err_msg = f"Row {idx} (name={pname!r}): {exc}"
            errors.append(err_msg)
            logger.exception("Error extracting row %d", idx)
            other_map = {}
            other_json = "{}"
            res = ExtractionResult(
                original_name="" if pname is None else str(pname),
                ref_brand="" if pbrand is None else str(pbrand),
                ref_category="" if pcat is None else str(pcat),
                extracted_brand="",
                extracted_collection="",
                extracted_category="",
                matches=[],
                attributes_dict={},
                extracted_json="{}",
                unmatched_words=[],
                extraction_status="Error",
                confidence_score=0.0,
                review_required=True,
                review_reasons=[f"Extraction error: {exc}"],
                format_signature="(Error)",
                format_sequence=[],
            )

        extraction_results.append(res)
        other_maps_list.append(other_map)
        other_attrs_json_list.append(other_json)
        if res.matches:
            success_count += 1
        if res.extraction_status == "Complete":
            complete_count += 1
        if any(m.match_type == "Fuzzy" for m in res.matches):
            fuzzy_count += 1

        if progress_callback and ((idx + 1) % report_interval == 0 or (idx + 1) == total):
            progress_callback(
                idx + 1,
                total,
                {
                    "processed": idx + 1,
                    "extracted": success_count,
                    "complete": complete_count,
                    "errors": len(errors),
                },
            )

    clean_prod_ids: List[str] = []
    clean_cats: List[str] = []
    clean_brands: List[str] = []
    clean_web_ids: List[str] = []
    for pid, pcat, pbrand, pwid, res in zip(prod_ids_list, cats_list, brands_list, web_ids_list, extraction_results):
        clean_prod_ids.append("" if pid is None or str(pid).lower() == "nan" else str(pid).strip())

        orig_cat = "" if pcat is None or str(pcat).lower() == "nan" else str(pcat).strip()
        clean_cats.append(orig_cat if orig_cat else res.extracted_category)

        orig_brand = "" if pbrand is None or str(pbrand).lower() == "nan" else str(pbrand).strip()
        clean_brands.append(orig_brand if orig_brand else res.extracted_brand)

        orig_wid = "" if pwid is None or str(pwid).lower() == "nan" else str(pwid).strip()
        clean_web_ids.append(orig_wid)

    if cancel_check and cancel_check():
        raise PipelineCancelledError("Processing stopped by user.")

    # Assign global Approved Format IDs (F###) and Missing Format IDs (MF###)
    (
        format_ids,
        per_product_attrs,
        missing_format_ids,
        per_product_missing_attrs,
        per_product_unapproved_attrs,
        format_records_df,
    ) = assign_global_format_ids(extraction_results, other_maps=other_maps_list)

    # Compute UNIDENTIFIED column (comma-separated words not assigned to any attribute in Data or other_attributes)
    unidentified_list: List[str] = []
    for res, omap in zip(extraction_results, other_maps_list):
        if not res.unmatched_words:
            unidentified_list.append("")
            continue
        claimed_toks = {tok_i for m in res.matches for tok_i in range(m.start_tok, m.end_tok)}
        assigned_vals = list(res.attributes_dict.values()) + list((omap or {}).values())
        u_words, _spans, _unesc = compute_unidentified_words_and_spans(
            res.original_name,
            assigned_vals,
            stopwords=cfg.stopwords,
            claimed_tok_indices=claimed_toks,
        )
        unidentified_list.append(", ".join(u_words))

    # Output 1: all_products_extraction.csv
    all_products_df = pd.DataFrame(
        {
            "product ID": clean_prod_ids,
            "Category": clean_cats,
            "Product Name": [r.original_name for r in extraction_results],
            "WebID": clean_web_ids,
            "Brand": clean_brands,
            "Data": [r.extracted_json for r in extraction_results],
            "Attributes": per_product_attrs,
            "Format ID": format_ids,
            "other_attributes": other_attrs_json_list,
            "Unapproved Attributes": per_product_unapproved_attrs,
            "Missing Attributes": per_product_missing_attrs,
            "Missing Format ID": missing_format_ids,
            "UNIDENTIFIED": unidentified_list,
        }
    )

    # Output 2a: category-wise-name-formats-mapped-attributes.xlsx (Approved attributes only)
    category_patterns_df = build_category_attribute_patterns(
        extraction_results=extraction_results,
        categories=clean_cats,
        brands=clean_brands,
        web_ids=clean_web_ids,
        format_ids=format_ids,
    )

    # Output 2b: category-wise-name-formats-all-attributes.xlsx (Missing formats MF### + Approved-only F### mixed)
    category_all_patterns_df = build_category_all_attribute_patterns(
        extraction_results=extraction_results,
        categories=clean_cats,
        brands=clean_brands,
        web_ids=clean_web_ids,
        format_ids=format_ids,
        other_maps=other_maps_list,
        missing_format_ids=missing_format_ids,
    )

    success_pct = round((success_count / total * 100.0), 2) if total > 0 else 0.0
    complete_pct = round((complete_count / total * 100.0), 2) if total > 0 else 0.0

    approved_fmt_cnt = int((format_records_df["Format Type"] == "Approved").sum()) if not format_records_df.empty else 0
    missing_fmt_cnt = int((format_records_df["Format Type"] == "Missing").sum()) if not format_records_df.empty else 0

    extraction_stats: Dict[str, Any] = {
        "Total Products": total,
        "Products Extracted": success_count,
        "Full Coverage (No Unmatched Words)": complete_count,
        "Fuzzy Matched Products": fuzzy_count,
        "Global Format IDs": approved_fmt_cnt,
        "Missing Format IDs": missing_fmt_cnt,
        "Category Wise Mapped Formats": len(category_patterns_df),
        "Category Wise All Formats": len(category_all_patterns_df),
        "Total Categories": int(category_patterns_df["Category"].nunique()) if not category_patterns_df.empty else 0,
        "Extraction Success (%)": success_pct,
        "Full Coverage (%)": complete_pct,
        "Errors": len(errors),
    }

    return PipelineResult(
        all_products_df=all_products_df,
        category_patterns_df=category_patterns_df,
        category_all_patterns_df=category_all_patterns_df,
        format_records_df=format_records_df,
        analysis=analysis,
        extraction_stats=extraction_stats,
        extraction_results=extraction_results,
        error_count=len(errors),
        errors=errors,
    )


def save_all_outputs(pipeline_result: PipelineResult, output_dir: Union[str, Path] = OUTPUT_DIR) -> Dict[str, Path]:
    """Export all 4 deliverable files to output_dir."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    p_all = export_all_products_csv(
        pipeline_result.all_products_df,
        out / "all_products_extraction.csv",
    )
    p_cat_mapped = export_styled_xlsx(
        pipeline_result.category_patterns_df,
        "Category Mapped Formats",
        out / "category-wise-name-formats-mapped-attributes.xlsx",
    )
    p_cat_all = export_styled_xlsx(
        pipeline_result.category_all_patterns_df,
        "Category All Formats",
        out / "category-wise-name-formats-all-attributes.xlsx",
    )
    p_fmt_rec = export_styled_xlsx(
        pipeline_result.format_records_df,
        "Format Records",
        out / "format-records.xlsx",
    )

    from product_name_parser.global_format_analyzer import (
        analyze_categories_global_formats,
        save_global_formats_xlsx,
    )

    cat_seq_modes: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
    df_p = pipeline_result.all_products_df
    if df_p is not None and not df_p.empty and "Category" in df_p.columns and "Sequence" in df_p.columns:
        has_miss = (
            df_p["Missing Format ID"].astype(str).str.strip() != ""
            if "Missing Format ID" in df_p.columns
            else pd.Series(False, index=df_p.index)
        )
        df_pres = df_p[~has_miss]
        if not df_pres.empty:
            grp = df_pres.groupby(["Category", "Sequence"], as_index=False).size()
            for _, rr in grp.iterrows():
                cat_s = str(rr["Category"]).strip()
                seq_s = str(rr["Sequence"]).strip()
                if not cat_s or not seq_s:
                    continue
                cat_seq_modes.setdefault(cat_s, {"present": []})["present"].append(
                    {"attributes": seq_s, "count": int(rr["size"])}
                )
    df_gf = analyze_categories_global_formats(cat_seq_modes)
    p_global_fmts = save_global_formats_xlsx(df_gf, out / "category-global-formats.xlsx")

    return {
        "all_products_extraction.csv": p_all,
        "category-wise-name-formats-mapped-attributes.xlsx": p_cat_mapped,
        "category-wise-name-formats-all-attributes.xlsx": p_cat_all,
        "format-records.xlsx": p_fmt_rec,
        "category-global-formats.xlsx": p_global_fmts,
    }
