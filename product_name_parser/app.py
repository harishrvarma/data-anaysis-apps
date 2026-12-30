"""Pure Starlette + HTML web application with persistent background job status and 2 pages."""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import os
import re
import sqlite3
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

if __package__ is None or __package__ == "":
    _pkg_dir = Path(__file__).resolve().parent
    sys.path.insert(0, str(_pkg_dir.parent))
    __package__ = _pkg_dir.name

import numpy as np
import openpyxl
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
import pandas as pd
import uvicorn
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates

from .attribute_analyser import _parse_synonyms, analyze_attribute_csv, build_attribute_dictionary
from .config import (
    APPROVED_ATTR_TO_EXTRACTED_LABEL,
    ATTR_CODE_CANDIDATES,
    ATTR_LABEL_CANDIDATES,
    ATTR_OPTION_CANDIDATES,
    ATTR_SYNONYM_CANDIDATES,
    BASE_DIR,
    DATA_DIR,
    DEFAULT_IGNORED_DERIVED_WORDS,
    DEFAULT_STOPWORDS,
    ExtractionConfig,
    LOGS_DIR,
    OUTPUT_DIR,
)
from .extractor import ProductAttributeExtractor, compute_unidentified_words_and_spans, find_value_spans_in_name
from .file_handler import (
    _sanitize_excel_cell,
    detect_product_columns,
    export_all_products_csv,
    export_styled_xlsx,
    load_attribute_master,
    load_product_master,
)
from .format_identifier import _missing_format_id_from_index, sort_attributes_general_order
from .matching import (
    _MATCH_GLUE_WORDS,
    _NUM_WORD_MAP,
    canon_norm_key as _canon_norm_key,
    extract_norm_words as _extract_norm_words,
    normalize_match_phrase as _normalize_match_phrase,
    values_match_with_synonyms as _values_match_with_synonyms,
)
from .name_generator import (
    NameGenCancelledError,
    build_grouped_products_view,
    clean_attribute_value,
    compile_rule_formats,
    format_display_label,
    format_signature,
    generate_name_for_product,
    normalize_name_key,
    process_formats_sequence,
    resolve_product_attr_value,
    validate_format_tokens,
    validate_rule_config,
)
from .pipeline import (
    PipelineCancelledError,
    build_category_attr_rules,
    build_category_single_attr_rules,
    build_category_tolerate_attr_rules,
    compute_other_attributes_map,
    resolve_category_scope,
    resolve_category_tolerate_ids,
    run_extraction_pipeline,
    save_all_outputs,
)

_PKG_DIR = BASE_DIR
_PARENT_DIR = BASE_DIR.parent
_TEMPLATES = Jinja2Templates(directory=str(_PKG_DIR / "templates"))
_STATIC_DIR = _PKG_DIR / "static"
_STATUS_FILE = OUTPUT_DIR / "job_status.json"
_JOB_LOCK = threading.Lock()
_ACTIVE_JOB_THREAD: Optional[threading.Thread] = None
_ACTIVE_STOP_EVENT: Optional[threading.Event] = None
_ACTIVE_JOB_ID: int = 0
_CACHE_LOCK = threading.Lock()
_DETAIL_LOCK = threading.Lock()
_ATTR_OPT_LOCK = threading.Lock()
_PROD_MASTER_LOCK = threading.Lock()
_NAMEGEN_CATALOG_LOCK = threading.Lock()
_NAMEGEN_FORMATS_LOCK = threading.Lock()
_NAMEGEN_DB_LOCK = threading.Lock()
_NAMEGEN_JOB_LOCK = threading.Lock()
_ATTR_OPTIONS_CACHE_FILE = DATA_DIR / "attr_options_cache.json"
_IGNORED_WORDS_FILE = OUTPUT_DIR / "ignored_collection_words.json"
_IGNORED_WORDS_LOCK = threading.Lock()


def _normalize_ignored_words_list(raw_items: Iterable[str]) -> List[str]:
    """Normalize and deduplicate ignored derived words case-insensitively while preserving order."""
    seen: Set[str] = set()
    out: List[str] = []
    for raw in raw_items:
        for part in re.split(r"[,;\n]+", str(raw or "")):
            w = " ".join(part.strip().split())
            if not w:
                continue
            wl = w.lower()
            if wl not in seen:
                seen.add(wl)
                out.append(w)
    return out


def _load_ignored_derived_words() -> List[str]:
    """Load persisted ignored derived Collection words, defaulting to ['Furniture']."""
    with _IGNORED_WORDS_LOCK:
        if _IGNORED_WORDS_FILE.exists():
            try:
                data = json.loads(_IGNORED_WORDS_FILE.read_text(encoding="utf-8"))
                words = data.get("words") if isinstance(data, dict) else data
                if isinstance(words, list):
                    return _normalize_ignored_words_list(words)
            except Exception:
                pass
        return list(DEFAULT_IGNORED_DERIVED_WORDS)


def _save_ignored_derived_words(words: List[str]) -> List[str]:
    """Persist ignored derived Collection words and invalidate cached detail matchers."""
    cleaned = _normalize_ignored_words_list(words)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with _IGNORED_WORDS_LOCK:
        tmp = _IGNORED_WORDS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"words": cleaned}, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(_IGNORED_WORDS_FILE)
    with _DETAIL_LOCK:
        _DETAIL_CACHE["mtime_key"] = None
        _DETAIL_CACHE["extractor"] = None
    return cleaned

# Cached explorer DataFrames keyed by file mtimes so Page 2 stays instant
_EXPLORER_CACHE: Dict[str, Any] = {
    "mtime_key": None,
    "df_all": None,
    "df_cat": None,
    "df_rec": None,
    "summary_df": None,
    "bundle": None,
}

# Cached attribute/category dictionary matcher for showing filtered-out product options
_DETAIL_CACHE: Dict[str, Any] = {
    "mtime_key": None,
    "extractor": None,
    "cat_id_map": None,
    "cat_path_map": None,
    "cat_leaf_map": None,
    "cat_id_pcts": None,
    "cat_path_pcts": None,
    "cat_leaf_pcts": None,
    "webid_meta": None,
}

# Cached attribute -> sorted unique options index built from attribute-option.xlsx
_ATTR_OPTIONS_CACHE: Dict[str, Any] = {
    "mtime_key": None,
    "index": None,
}

# Cached enabled_products.xlsx rows keyed by WebID and product ID for URL links & XLSX exports
_PRODUCT_MASTER_CACHE: Dict[str, Any] = {
    "mtime_key": None,
    "master": None,
}

# Cached lightweight Name Generator catalog indexed by category
_NAMEGEN_CATALOG_CACHE: Dict[str, Any] = {
    "mtime_key": None,
    "catalog": None,
}

# Background job tracking for Name Generator batch execution
_NAMEGEN_JOB_THREAD: Optional[threading.Thread] = None
_NAMEGEN_STOP_EVENT: Optional[threading.Event] = None
_NAMEGEN_JOB_ID: int = 0
_NAMEGEN_JOB_STATE: Dict[str, Any] = {
    "running": False,
    "job_id": 0,
    "scope": "global",
    "category": "",
    "active_format_id": None,
    "queued_format_ids": [],
    "completed_format_ids": [],
    "processed": 0,
    "total": 0,
    "message": "Ready.",
    "error": "",
    "format_reports": [],
}


def _default_idle_status(message: str = "Ready.") -> Dict[str, Any]:
    """Return a clean zeroed job status payload."""
    return {
        "status": "idle",
        "processed": 0,
        "total": 0,
        "percent": 0.0,
        "extracted": 0,
        "complete": 0,
        "errors": 0,
        "message": message,
        "stats": {},
    }


def _read_job_status() -> Dict[str, Any]:
    if _STATUS_FILE.exists():
        try:
            return json.loads(_STATUS_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return _default_idle_status()


def _write_job_status(payload: Dict[str, Any]) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    tmp = _STATUS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_STATUS_FILE)


def _invalidate_explorer_cache() -> None:
    with _CACHE_LOCK:
        _EXPLORER_CACHE["mtime_key"] = None
        _EXPLORER_CACHE["df_all"] = None
        _EXPLORER_CACHE["df_cat"] = None
        _EXPLORER_CACHE["df_rec"] = None
        _EXPLORER_CACHE["summary_df"] = None
        _EXPLORER_CACHE["bundle"] = None
    with _DETAIL_LOCK:
        _DETAIL_CACHE["mtime_key"] = None
        _DETAIL_CACHE["extractor"] = None
    with _ATTR_OPT_LOCK:
        _ATTR_OPTIONS_CACHE["mtime_key"] = None
        _ATTR_OPTIONS_CACHE["index"] = None
        try:
            if _ATTR_OPTIONS_CACHE_FILE.exists():
                _ATTR_OPTIONS_CACHE_FILE.unlink()
        except Exception:
            pass
    with _PROD_MASTER_LOCK:
        _PRODUCT_MASTER_CACHE["mtime_key"] = None
        _PRODUCT_MASTER_CACHE["master"] = None
    with _NAMEGEN_CATALOG_LOCK:
        _NAMEGEN_CATALOG_CACHE["mtime_key"] = None
        _NAMEGEN_CATALOG_CACHE["catalog"] = None


def _find_detail_source_files() -> Tuple[Optional[Path], Optional[Path], Optional[Path]]:
    """Locate attribute-option, category-attributes, and optional products master files."""
    status = _read_job_status()
    attr_path: Optional[Path] = None
    cat_attr_path: Optional[Path] = None
    prod_path: Optional[Path] = None

    for key, target in (("attributes_path", "attr"), ("cat_attrs_path", "cat"), ("products_path", "prod")):
        raw = status.get(key)
        if raw and Path(raw).exists():
            if target == "attr":
                attr_path = Path(raw)
            elif target == "cat":
                cat_attr_path = Path(raw)
            else:
                prod_path = Path(raw)

    def _pick_first(candidates: List[Path]) -> Optional[Path]:
        for c in candidates:
            if c.exists():
                return c
        return None

    uploads_dir = DATA_DIR / "uploads"
    if attr_path is None:
        attr_path = _pick_first([
            uploads_dir / "attribute-option.xlsx",
            uploads_dir / "attribute-option.csv",
            DATA_DIR / "attribute-option.xlsx",
            DATA_DIR / "attribute-option.csv",
            _PARENT_DIR / "attribute-option.xlsx",
            _PARENT_DIR / "attribute-option.csv",
            BASE_DIR / "attribute-option.xlsx",
            BASE_DIR / "attribute-option.csv",
        ])
    if cat_attr_path is None:
        cat_attr_path = _pick_first([
            uploads_dir / "1sb-category_attributes.xlsx",
            DATA_DIR / "1sb-category_attributes.xlsx",
            _PARENT_DIR / "1sb-category_attributes.xlsx",
            BASE_DIR / "1sb-category_attributes.xlsx",
        ])
    if prod_path is None:
        prod_path = _pick_first([
            uploads_dir / "enabled_products.xlsx",
            DATA_DIR / "enabled_products.xlsx",
            _PARENT_DIR / "enabled_products.xlsx",
            BASE_DIR / "enabled_products.xlsx",
        ])
    return attr_path, cat_attr_path, prod_path


def _get_detail_matcher() -> Optional[Dict[str, Any]]:
    """Load and cache unscoped/scoped extractor and category attribute mappings."""
    attr_path, cat_attr_path, prod_path = _find_detail_source_files()
    if attr_path is None or cat_attr_path is None:
        return None

    ignored_words = tuple(sorted(w.lower() for w in _load_ignored_derived_words()))
    mtime_key = (
        str(attr_path),
        attr_path.stat().st_mtime,
        str(cat_attr_path),
        cat_attr_path.stat().st_mtime,
        str(prod_path) if prod_path else "",
        prod_path.stat().st_mtime if prod_path and prod_path.exists() else 0.0,
        ignored_words,
    )
    with _DETAIL_LOCK:
        if _DETAIL_CACHE["mtime_key"] == mtime_key and _DETAIL_CACHE["extractor"] is not None:
            return _DETAIL_CACHE

        attributes_df = load_attribute_master(attr_path)
        cat_attrs_df = load_attribute_master(cat_attr_path)
        cfg = ExtractionConfig(enable_fuzzy=True, fuzzy_threshold=70.0, ignored_derived_words=set(ignored_words))
        analysis = analyze_attribute_csv(attributes_df, cfg)
        attr_dict = build_attribute_dictionary(attributes_df, analysis=analysis, config=cfg)
        extractor = ProductAttributeExtractor(attr_dict, cfg)
        cat_id_map, cat_path_map, cat_leaf_map, cat_id_pcts, cat_path_pcts, cat_leaf_pcts = build_category_attr_rules(
            cat_attrs_df
        )
        cat_id_singles, cat_path_singles, cat_leaf_singles = build_category_single_attr_rules(cat_attrs_df)
        cat_id_tol, cat_path_tol, cat_leaf_tol = build_category_tolerate_attr_rules(cat_attrs_df)

        webid_meta: Dict[str, Tuple[str, str]] = {}
        if prod_path and prod_path.exists():
            try:
                wb = openpyxl.load_workbook(prod_path, read_only=True, data_only=True)
                ws = wb.active
                rows_iter = ws.iter_rows(values_only=True)
                hdr = next(rows_iter, None)
                if hdr:
                    hdr_idx = {str(h).strip().lower(): idx for idx, h in enumerate(hdr) if h is not None}
                    w_i = hdr_idx.get("web id") or hdr_idx.get("webid") or hdr_idx.get("web_id")
                    c_i = hdr_idx.get("category id") or hdr_idx.get("category_id")
                    p_i = hdr_idx.get("product category path") or hdr_idx.get("category path")
                    if w_i is not None:
                        for row in rows_iter:
                            wid = row[w_i] if w_i < len(row) else None
                            if wid is None:
                                continue
                            wid_s = str(wid).strip()
                            if not wid_s:
                                continue
                            cid_val = str(row[c_i]).strip() if (c_i is not None and c_i < len(row) and row[c_i] is not None) else ""
                            path_val = str(row[p_i]).strip().lower() if (p_i is not None and p_i < len(row) and row[p_i] is not None) else ""
                            webid_meta[wid_s] = (cid_val, path_val)
                wb.close()
            except Exception:
                pass

        _DETAIL_CACHE["mtime_key"] = mtime_key
        _DETAIL_CACHE["extractor"] = extractor
        _DETAIL_CACHE["cat_id_map"] = cat_id_map
        _DETAIL_CACHE["cat_path_map"] = cat_path_map
        _DETAIL_CACHE["cat_leaf_map"] = cat_leaf_map
        _DETAIL_CACHE["cat_id_pcts"] = cat_id_pcts
        _DETAIL_CACHE["cat_path_pcts"] = cat_path_pcts
        _DETAIL_CACHE["cat_leaf_pcts"] = cat_leaf_pcts
        _DETAIL_CACHE["cat_id_singles"] = cat_id_singles
        _DETAIL_CACHE["cat_path_singles"] = cat_path_singles
        _DETAIL_CACHE["cat_leaf_singles"] = cat_leaf_singles
        _DETAIL_CACHE["cat_id_tol"] = cat_id_tol
        _DETAIL_CACHE["cat_path_tol"] = cat_path_tol
        _DETAIL_CACHE["cat_leaf_tol"] = cat_leaf_tol
        _DETAIL_CACHE["master"] = _get_product_master_lookup()
        _DETAIL_CACHE["webid_meta"] = webid_meta
        return _DETAIL_CACHE


_CAT_PLACEHOLDER_CACHE: Dict[str, Any] = {"mtime_key": None, "map": {}, "tol_map": {}, "assigned_exact": {}, "assigned_leaf": {}}
_CAT_PLACEHOLDER_LOCK = threading.Lock()


def _get_category_attr_rules_meta() -> Tuple[Dict[str, Dict[str, str]], Dict[str, Dict[str, bool]]]:
    """Return cached (placeholder_map, tolerate_map) from 1sb-category_attributes.xlsx."""
    _, cat_attr_path, _ = _find_detail_source_files()
    if cat_attr_path is None or not cat_attr_path.exists():
        return {}, {}
    attr_idx = _get_attribute_options_index()
    if attr_idx is not None:
        id_to_label: Dict[str, str] = attr_idx.get("id_to_label") or {}
    else:
        id_to_label = {}
    mtime_key = (str(cat_attr_path), cat_attr_path.stat().st_mtime, len(id_to_label))
    with _CAT_PLACEHOLDER_LOCK:
        if _CAT_PLACEHOLDER_CACHE["mtime_key"] == mtime_key:
            return _CAT_PLACEHOLDER_CACHE["map"], _CAT_PLACEHOLDER_CACHE["tol_map"]

        ph_map: Dict[str, Dict[str, str]] = {}
        tol_map: Dict[str, Dict[str, bool]] = {}
        assigned_exact: Dict[str, Set[str]] = {}
        assigned_leaf: Dict[str, Set[str]] = {}
        try:
            wb = openpyxl.load_workbook(cat_attr_path, read_only=True, data_only=True)
            try:
                ws = wb.active
                rows_iter = ws.iter_rows(values_only=True)
                hdr = next(rows_iter, None)
                if hdr:
                    hdr_low = {str(h).strip().lower(): i for i, h in enumerate(hdr) if h is not None}
                    cat_i = hdr_low.get("category")
                    aid_i = hdr_low.get("attribute id", hdr_low.get("attribute_id"))
                    aname_i = hdr_low.get("attribute name", hdr_low.get("attribute_name"))
                    phid_i = hdr_low.get("placeholder id", hdr_low.get("placeholder_id"))
                    ph_i = hdr_low.get("placeholder")
                    tol_i = hdr_low.get("tolerate")
                    if cat_i is not None:
                        for row in rows_iter:
                            if not row or cat_i >= len(row):
                                continue
                            cat_raw = "" if row[cat_i] is None else str(row[cat_i]).strip()
                            if not cat_raw or cat_raw.lower() == "nan":
                                continue
                            aid_s = ""
                            if aid_i is not None and aid_i < len(row) and row[aid_i] is not None:
                                aid_s = str(row[aid_i]).strip()
                                if aid_s.endswith(".0"):
                                    aid_s = aid_s[:-2]
                            aname_s = ""
                            if aname_i is not None and aname_i < len(row) and row[aname_i] is not None:
                                aname_s = str(row[aname_i]).strip()
                            target_keys: Set[str] = set()
                            if aid_s and aid_s in id_to_label:
                                target_keys.add(id_to_label[aid_s].strip().lower())
                            if aname_s and aname_s.lower() != "nan":
                                target_keys.add(aname_s.lower())
                                mapped_lbl = APPROVED_ATTR_TO_EXTRACTED_LABEL.get(aname_s.lower())
                                if mapped_lbl:
                                    target_keys.add(mapped_lbl.lower())
                            if not target_keys:
                                continue

                            cat_low = cat_raw.lower()
                            cat_leaf = cat_raw.split("/")[-1].strip().lower() if "/" in cat_raw else cat_low
                            assigned_exact.setdefault(cat_low, set()).update(target_keys)
                            assigned_leaf.setdefault(cat_leaf, set()).update(target_keys)

                            cat_keys = {cat_low}
                            if "/" in cat_raw:
                                cat_keys.add(cat_leaf)

                            # Parse TOLERATE flag (1 / true / yes)
                            tol_val = False
                            if tol_i is not None and tol_i < len(row) and row[tol_i] is not None:
                                raw_tol_s = str(row[tol_i]).strip().lower()
                                tol_val = raw_tol_s in {"1", "1.0", "true", "yes"}
                            if tol_val:
                                for ck in cat_keys:
                                    tb = tol_map.setdefault(ck, {})
                                    for tk in target_keys:
                                        tb[tk] = True

                            # Parse PLACEHOLDER mapping when configured
                            if phid_i is not None and ph_i is not None and max(phid_i, ph_i) < len(row):
                                raw_ph = row[ph_i]
                                raw_phid = row[phid_i]
                                if raw_ph is not None and raw_phid is not None:
                                    ph_s = str(raw_ph).strip()
                                    phid_s = str(raw_phid).strip()
                                    if phid_s.endswith(".0"):
                                        phid_s = phid_s[:-2]
                                    if ph_s and ph_s.lower() != "nan" and phid_s and phid_s.lower() != "nan":
                                        ph_label = id_to_label.get(phid_s, ph_s)
                                        for ck in cat_keys:
                                            bucket = ph_map.setdefault(ck, {})
                                            for tk in target_keys:
                                                bucket.setdefault(tk, ph_label)
            finally:
                wb.close()
        except Exception:
            ph_map = {}
            tol_map = {}
            assigned_exact = {}
            assigned_leaf = {}

        _CAT_PLACEHOLDER_CACHE["mtime_key"] = mtime_key
        _CAT_PLACEHOLDER_CACHE["map"] = ph_map
        _CAT_PLACEHOLDER_CACHE["tol_map"] = tol_map
        _CAT_PLACEHOLDER_CACHE["assigned_exact"] = assigned_exact
        _CAT_PLACEHOLDER_CACHE["assigned_leaf"] = assigned_leaf
        return ph_map, tol_map


def _get_category_attr_positions_map(category: str) -> Dict[str, int]:
    """Return `{attr_name_lower: int_position}` for `category` from `1sb-category_attributes.xlsx`."""
    cat_s = str(category or "").strip()
    if not cat_s:
        return {}
    _attr_p, cat_attrs_path, _prod_p = _find_detail_source_files()
    if cat_attrs_path is None or not cat_attrs_path.exists():
        return {}
    try:
        df = load_attribute_master(cat_attrs_path)
    except Exception:
        return {}
    if df is None or df.empty:
        return {}

    cols = {str(c).strip().lower(): str(c) for c in df.columns}
    cat_col = cols.get("category") or cols.get("category path")
    aname_col = cols.get("attribute name") or cols.get("attribute_name")
    pos_col = cols.get("position")
    if not (cat_col and aname_col and pos_col):
        return {}

    cat_low = cat_s.lower()
    cat_leaf = cat_low.split("/")[-1].strip()
    exact_map: Dict[str, int] = {}
    leaf_map: Dict[str, int] = {}

    for raw_c, raw_a, raw_p in zip(df[cat_col].tolist(), df[aname_col].tolist(), df[pos_col].tolist()):
        c_val = str(raw_c or "").strip().lower()
        a_val = str(raw_a or "").strip()
        if not c_val or not a_val or raw_p is None or pd.isna(raw_p) or str(raw_p).strip() == "":
            continue
        try:
            pos_int = int(float(raw_p))
        except (TypeError, ValueError):
            continue
        a_low = a_val.lower()
        mapped_lbl = APPROVED_ATTR_TO_EXTRACTED_LABEL.get(a_low, "").strip().lower()
        if c_val == cat_low:
            if a_low not in exact_map or pos_int < exact_map[a_low]:
                exact_map[a_low] = pos_int
            if mapped_lbl and (mapped_lbl not in exact_map or pos_int < exact_map[mapped_lbl]):
                exact_map[mapped_lbl] = pos_int
        elif c_val.split("/")[-1].strip() == cat_leaf:
            if a_low not in leaf_map or pos_int < leaf_map[a_low]:
                leaf_map[a_low] = pos_int
            if mapped_lbl and (mapped_lbl not in leaf_map or pos_int < leaf_map[mapped_lbl]):
                leaf_map[mapped_lbl] = pos_int

    return exact_map if exact_map else leaf_map


_EXPLORER_RERUN_LOCK = threading.Lock()
_EXPLORER_RERUN_JOB_ID = 0
_EXPLORER_RERUN_STATE: Dict[str, Any] = {
    "running": False,
    "job_id": 0,
    "category": "",
    "message": "",
    "error": "",
    "finished_at": "",
}


def _run_explorer_single_category_thread(category: str, job_id: int) -> None:
    """Re-run attribute extraction for ONLY `category`, preserving all other categories untouched."""
    try:
        attributes_path, cat_attrs_path, products_path = _find_detail_source_files()
        if not (attributes_path and attributes_path.exists() and products_path and products_path.exists()):
            raise RuntimeError("Missing attributes or enabled_products source file.")

        attributes_df = load_attribute_master(attributes_path)
        cat_attrs_df = load_attribute_master(cat_attrs_path) if (cat_attrs_path and cat_attrs_path.exists()) else None
        products_df, meta = load_product_master(products_path)
        det = meta["detected_columns"]

        cat_col = det["category_col"]
        cat_path_col = det.get("category_path_col")
        target_low = category.strip().lower()
        target_leaf = target_low.split("/")[-1].strip()

        def _row_matches_cat(row_cat: Any, row_path: Any) -> bool:
            c1 = str(row_cat or "").strip().lower()
            c2 = str(row_path or "").strip().lower()
            return (c1 == target_low) or (c2 == target_low) or (c1.split("/")[-1].strip() == target_leaf)

        cat_vals = products_df[cat_col].tolist() if (cat_col and cat_col in products_df.columns) else [""] * len(products_df)
        path_vals = products_df[cat_path_col].tolist() if (cat_path_col and cat_path_col in products_df.columns) else [""] * len(products_df)
        mask = [_row_matches_cat(rc, rp) for rc, rp in zip(cat_vals, path_vals)]
        cat_prods_df = products_df[mask].reset_index(drop=True)
        if cat_prods_df.empty:
            raise RuntimeError(f"No products found for category '{category}'.")

        ignored_words = {w.lower() for w in _load_ignored_derived_words()}
        cfg = ExtractionConfig(enable_fuzzy=True, fuzzy_threshold=0.86, ignored_derived_words=ignored_words)

        res = run_extraction_pipeline(
            products_df=cat_prods_df,
            attributes_df=attributes_df,
            name_col=det["name_col"],
            brand_col=det["brand_col"],
            category_col=det["category_col"],
            category_path_col=cat_path_col,
            web_id_col=det["web_id_col"],
            approved_df=cat_attrs_df,
            config=cfg,
        )

        p_all = OUTPUT_DIR / "all_products_extraction.csv"
        p_mapped = OUTPUT_DIR / "category-wise-name-formats-mapped-attributes.xlsx"
        p_all_attrs = OUTPUT_DIR / "category-wise-name-formats-all-attributes.xlsx"
        p_fmt_rec = OUTPUT_DIR / "format-records.xlsx"

        if p_all.exists():
            df_existing = pd.read_csv(p_all, dtype=str, keep_default_na=False)
            other_mask = df_existing["Category"].astype(str).str.strip().str.lower() != target_low
            df_others = df_existing[other_mask].copy()

            # Preserve existing global Format ID / Missing Format ID mappings from other categories
            app_sig_to_fid: Dict[str, str] = {}
            miss_sig_to_mfid: Dict[str, str] = {}
            max_f = 0
            max_mf = 0
            for fid_v, attr_v in zip(df_others["Format ID"].tolist(), df_others["Attributes"].tolist()):
                f_s = str(fid_v or "").strip()
                a_s = str(attr_v or "").strip()
                if f_s and a_s not in app_sig_to_fid:
                    app_sig_to_fid[a_s] = f_s
                if f_s.startswith("F") and f_s[1:].isdigit():
                    max_f = max(max_f, int(f_s[1:]))
            if "Missing Format ID" in df_others.columns and "Missing Attributes" in df_others.columns:
                for mfid_v, mattr_v in zip(df_others["Missing Format ID"].tolist(), df_others["Missing Attributes"].tolist()):
                    mf_s = str(mfid_v or "").strip()
                    ma_s = str(mattr_v or "").strip()
                    if mf_s and ma_s not in miss_sig_to_mfid:
                        miss_sig_to_mfid[ma_s] = mf_s
                    if mf_s.startswith("MF") and mf_s[2:].isdigit():
                        max_mf = max(max_mf, int(mf_s[2:]))

            df_new_cat = res.all_products_df.copy()
            fid_remap: Dict[str, str] = {}
            new_fids: List[str] = []
            for old_fid, attr_v in zip(df_new_cat["Format ID"].tolist(), df_new_cat["Attributes"].tolist()):
                old_s = str(old_fid or "").strip()
                a_s = str(attr_v or "").strip()
                if a_s in app_sig_to_fid:
                    new_fid = app_sig_to_fid[a_s]
                else:
                    max_f += 1
                    new_fid = f"F{max_f:03d}"
                    app_sig_to_fid[a_s] = new_fid
                fid_remap[old_s] = new_fid
                new_fids.append(new_fid)
            df_new_cat["Format ID"] = new_fids

            mfid_remap: Dict[str, str] = {}
            if "Missing Format ID" in df_new_cat.columns and "Missing Attributes" in df_new_cat.columns:
                new_mfids: List[str] = []
                for old_mfid, mattr_v in zip(df_new_cat["Missing Format ID"].tolist(), df_new_cat["Missing Attributes"].tolist()):
                    old_ms = str(old_mfid or "").strip()
                    if not old_ms:
                        new_mfids.append("")
                        continue
                    ma_s = str(mattr_v or "").strip()
                    if ma_s in miss_sig_to_mfid:
                        new_mfid = miss_sig_to_mfid[ma_s]
                    else:
                        max_mf += 1
                        new_mfid = f"MF{max_mf:03d}"
                        miss_sig_to_mfid[ma_s] = new_mfid
                    mfid_remap[old_ms] = new_mfid
                    new_mfids.append(new_mfid)
                df_new_cat["Missing Format ID"] = new_mfids

            combined_all = pd.concat([df_others, df_new_cat], ignore_index=True)
            export_all_products_csv(combined_all, p_all)

            # Update category-wise-name-formats-mapped-attributes.xlsx (only target category)
            new_cat_mapped = res.category_patterns_df.copy()
            if not new_cat_mapped.empty and "Format ID" in new_cat_mapped.columns:
                new_cat_mapped["Format ID"] = new_cat_mapped["Format ID"].map(lambda x: fid_remap.get(str(x).strip(), str(x).strip()))
            if p_mapped.exists():
                df_m_ex = pd.read_excel(p_mapped, keep_default_na=False)
                df_m_oth = df_m_ex[df_m_ex["Category"].astype(str).str.strip().str.lower() != target_low]
                df_m_out = pd.concat([df_m_oth, new_cat_mapped], ignore_index=True)
            else:
                df_m_out = new_cat_mapped
            export_styled_xlsx(df_m_out, "Category Mapped Formats", p_mapped)

            # Update category-wise-name-formats-all-attributes.xlsx (only target category)
            new_cat_all = res.category_all_patterns_df.copy()
            if not new_cat_all.empty and "Format ID" in new_cat_all.columns:
                new_cat_all["Format ID"] = new_cat_all["Format ID"].map(
                    lambda x: mfid_remap.get(str(x).strip(), fid_remap.get(str(x).strip(), str(x).strip()))
                )
            if p_all_attrs.exists():
                df_a_ex = pd.read_excel(p_all_attrs, keep_default_na=False)
                df_a_oth = df_a_ex[df_a_ex["Category"].astype(str).str.strip().str.lower() != target_low]
                df_a_out = pd.concat([df_a_oth, new_cat_all], ignore_index=True).fillna("")
            else:
                df_a_out = new_cat_all.fillna("")
            export_styled_xlsx(df_a_out, "Category All Formats", p_all_attrs)

            # Rebuild format-records.xlsx totals cleanly from updated combined_all
            rec_rows: List[Dict[str, Any]] = []
            app_counts = combined_all.groupby(["Format ID", "Attributes"], as_index=False).size()
            for _, rr in app_counts.iterrows():
                attrs_str = str(rr["Attributes"]).strip()
                attr_cnt = len([a for a in attrs_str.split(" + ") if a.strip()]) if attrs_str else 0
                rec_rows.append({
                    "Format ID": rr["Format ID"],
                    "Format Type": "Approved",
                    "Attributes": attrs_str,
                    "Unapproved Attributes": "",
                    "Attribute Used Count": attr_cnt,
                    "Total Products": int(rr["size"]),
                })
            if "Missing Format ID" in combined_all.columns and "Missing Attributes" in combined_all.columns:
                df_m_sub = combined_all[combined_all["Missing Format ID"].astype(str).str.strip() != ""]
                if not df_m_sub.empty:
                    group_cols = ["Missing Format ID", "Missing Attributes"]
                    has_unapp = "Unapproved Attributes" in df_m_sub.columns
                    if has_unapp:
                        m_counts = df_m_sub.groupby(group_cols, as_index=False).agg(
                            size=("Missing Format ID", "size"),
                            unapp=("Unapproved Attributes", "first"),
                        )
                    else:
                        m_counts = df_m_sub.groupby(group_cols, as_index=False).size()
                    for _, rr in m_counts.iterrows():
                        m_attrs_str = str(rr["Missing Attributes"]).strip()
                        m_attr_cnt = len([a for a in m_attrs_str.split(" + ") if a.strip()]) if m_attrs_str else 0
                        unapp_str = str(rr["unapp"]).strip() if has_unapp else ""
                        rec_rows.append({
                            "Format ID": rr["Missing Format ID"],
                            "Format Type": "Missing",
                            "Attributes": m_attrs_str,
                            "Unapproved Attributes": unapp_str,
                            "Attribute Used Count": m_attr_cnt,
                            "Total Products": int(rr["size"]),
                        })
            df_rec_out = pd.DataFrame(
                rec_rows,
                columns=["Format ID", "Format Type", "Attributes", "Unapproved Attributes", "Attribute Used Count", "Total Products"],
            )
            if not df_rec_out.empty:
                df_rec_out = df_rec_out.sort_values(["Format Type", "Total Products", "Format ID"], ascending=[True, False, True]).reset_index(drop=True)
            export_styled_xlsx(df_rec_out, "Format Records", p_fmt_rec)
        else:
            save_all_outputs(res, output_dir=OUTPUT_DIR)

        _invalidate_explorer_cache()
        with _EXPLORER_RERUN_LOCK:
            if _EXPLORER_RERUN_STATE["job_id"] == job_id:
                _EXPLORER_RERUN_STATE.update(
                    {
                        "running": False,
                        "message": f"Re-extracted {len(cat_prods_df):,} products for '{category}'.",
                        "error": "",
                        "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                    }
                )
    except Exception as exc:
        with _EXPLORER_RERUN_LOCK:
            if _EXPLORER_RERUN_STATE["job_id"] == job_id:
                _EXPLORER_RERUN_STATE.update(
                    {
                        "running": False,
                        "error": str(exc),
                        "message": f"Error: {exc}",
                    }
                )


def _get_category_assigned_attrs_map() -> Tuple[Dict[str, Set[str]], Dict[str, Set[str]]]:
    """Return cached (assigned_exact, assigned_leaf) attribute sets per category."""
    _get_category_attr_rules_meta()
    with _CAT_PLACEHOLDER_LOCK:
        return (
            dict(_CAT_PLACEHOLDER_CACHE.get("assigned_exact") or {}),
            dict(_CAT_PLACEHOLDER_CACHE.get("assigned_leaf") or {}),
        )


def _get_category_placeholder_map() -> Dict[str, Dict[str, str]]:
    """Return cached {cat_lower: {target_attr_lower: placeholder_label}} from 1sb-category_attributes.xlsx."""
    ph_map, _ = _get_category_attr_rules_meta()
    return ph_map


def _get_category_tolerate_map() -> Dict[str, Dict[str, bool]]:
    """Return cached {cat_lower: {target_attr_lower: bool}} for TOLERATE=1 from 1sb-category_attributes.xlsx."""
    _, tol_map = _get_category_attr_rules_meta()
    return tol_map


def _get_product_master_lookup() -> Optional[Dict[str, Any]]:
    """Return cached enabled_products.xlsx headers, URL column index, and row lookup keyed by WebID / PRODUCT ID."""
    _, _, prod_path = _find_detail_source_files()
    if prod_path is None or not prod_path.exists():
        return None

    mtime_key = (str(prod_path), prod_path.stat().st_mtime)
    with _PROD_MASTER_LOCK:
        if _PRODUCT_MASTER_CACHE["mtime_key"] == mtime_key and _PRODUCT_MASTER_CACHE["master"] is not None:
            return _PRODUCT_MASTER_CACHE["master"]

        headers: List[str] = []
        by_webid: Dict[str, Tuple[Any, ...]] = {}
        by_pid: Dict[str, Tuple[Any, ...]] = {}
        url_idx: Optional[int] = None
        wid_idx: Optional[int] = None
        pid_idx: Optional[int] = None
        cat_idx: Optional[int] = None
        cat_path_idx: Optional[int] = None
        name_idx: Optional[int] = None
        brand_idx: Optional[int] = None
        cat_to_paths: Dict[str, Set[str]] = {}
        spec_cols: List[Tuple[int, str]] = []
        all_rows: List[Tuple[Any, ...]] = []

        try:
            wb = openpyxl.load_workbook(prod_path, read_only=True, data_only=True)
            try:
                ws = wb.active
                rows_iter = ws.iter_rows(values_only=True)
                hdr = next(rows_iter, None)
                if hdr:
                    headers = [str(h).strip() if h is not None else f"Column_{i + 1}" for i, h in enumerate(hdr)]
                    hdr_lower = {h.lower(): idx for idx, h in enumerate(headers)}
                    for cand in ("web id", "webid", "web_id", "sku"):
                        if cand in hdr_lower:
                            wid_idx = hdr_lower[cand]
                            break
                    for cand in ("product id", "product_id", "id"):
                        if cand in hdr_lower:
                            pid_idx = hdr_lower[cand]
                            break
                    for cand in ("product category", "product_category", "category"):
                        if cand in hdr_lower:
                            cat_idx = hdr_lower[cand]
                            break
                    for cand in ("product category path", "product_category_path", "category path", "category_path"):
                        if cand in hdr_lower:
                            cat_path_idx = hdr_lower[cand]
                            break
                    for cand in ("product name", "product_name", "name", "title", "product title", "item name"):
                        if cand in hdr_lower:
                            name_idx = hdr_lower[cand]
                            break
                    for cand in ("brand", "brand name", "brand_name", "manufacturer", "vendor"):
                        if cand in hdr_lower:
                            brand_idx = hdr_lower[cand]
                            break
                    for cand in ("product url", "product_url", "url", "product link", "link"):
                        if cand in hdr_lower:
                            url_idx = hdr_lower[cand]
                            break
                    if url_idx is None:
                        for lc, idx in hdr_lower.items():
                            if "url" in lc:
                                url_idx = idx
                                break
                    if url_idx is not None:
                        for idx in range(url_idx + 1, len(headers)):
                            h_name = headers[idx]
                            if h_name and not h_name.startswith("Column_"):
                                spec_cols.append((idx, h_name))
                    else:
                        meta_idxs = {wid_idx, pid_idx, cat_idx, cat_path_idx, name_idx, brand_idx}
                        for idx, h_name in enumerate(headers):
                            if idx in meta_idxs:
                                continue
                            if h_name and not h_name.startswith("Column_") and h_name.strip().lower() not in {"category id", "category_id"}:
                                spec_cols.append((idx, h_name))

                    n_cols = len(headers)
                    for row in rows_iter:
                        if not row:
                            continue
                        row_t = tuple(row[:n_cols]) if len(row) >= n_cols else tuple(row) + (None,) * (n_cols - len(row))
                        all_rows.append(row_t)
                        if wid_idx is not None and row_t[wid_idx] is not None:
                            wid_s = str(row_t[wid_idx]).strip()
                            if wid_s:
                                by_webid[wid_s] = row_t
                        if pid_idx is not None and row_t[pid_idx] is not None:
                            pid_s = str(row_t[pid_idx]).strip()
                            if pid_s:
                                by_pid[pid_s] = row_t
                        if cat_idx is not None and cat_path_idx is not None:
                            raw_c = row_t[cat_idx]
                            raw_cp = row_t[cat_path_idx]
                            c_s = "" if raw_c is None else str(raw_c).strip()
                            cp_s = "" if raw_cp is None else str(raw_cp).strip()
                            if c_s and cp_s and c_s.lower() != "nan" and cp_s.lower() != "nan":
                                cat_to_paths.setdefault(c_s, set()).add(cp_s)
            finally:
                wb.close()
        except Exception:
            return None

        cat_to_path = {c: " | ".join(sorted(paths)) for c, paths in cat_to_paths.items() if paths}
        master = {
            "headers": headers,
            "url_idx": url_idx,
            "wid_idx": wid_idx,
            "pid_idx": pid_idx,
            "cat_idx": cat_idx,
            "cat_path_idx": cat_path_idx,
            "name_idx": name_idx,
            "brand_idx": brand_idx,
            "spec_cols": spec_cols,
            "by_webid": by_webid,
            "by_pid": by_pid,
            "cat_to_path": cat_to_path,
            "all_rows": all_rows,
        }
        _PRODUCT_MASTER_CACHE["mtime_key"] = mtime_key
        _PRODUCT_MASTER_CACHE["master"] = master
        return master


def _lookup_product_url(master: Optional[Dict[str, Any]], web_id: str, prod_id: str = "") -> str:
    """Resolve the Product URL for a product row from the cached Product Master."""
    if not master:
        return ""
    url_idx = master.get("url_idx")
    if url_idx is None:
        return ""
    row = master["by_webid"].get(str(web_id or "").strip())
    if row is None and prod_id:
        row = master["by_pid"].get(str(prod_id).strip())
    if row is None or url_idx >= len(row) or row[url_idx] is None:
        return ""
    val = str(row[url_idx]).strip()
    return "" if val.lower() == "nan" else val


def _lookup_product_specs(
    master: Optional[Dict[str, Any]],
    web_id: str,
    prod_id: str = "",
    code_to_label: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    """Resolve specification key-values (columns after PRODUCT URL) from the cached Product Master, mapped via ATTRIBUTE_CODE -> FRONTEND_LABEL."""
    if not master:
        return {}
    spec_cols: List[Tuple[int, str]] = master.get("spec_cols") or []
    if not spec_cols:
        return {}
    row = master["by_webid"].get(str(web_id or "").strip())
    if row is None and prod_id:
        row = master["by_pid"].get(str(prod_id).strip())
    if row is None:
        return {}
    if code_to_label is None:
        attr_idx = _get_attribute_options_index()
        code_to_label = (attr_idx.get("code_to_label") or {}) if attr_idx else {}
    specs: Dict[str, str] = {}
    for idx, col_name in spec_cols:
        if idx < len(row) and row[idx] is not None:
            val_s = str(row[idx]).strip()
            if val_s and val_s.lower() not in {"nan", "none"}:
                label = code_to_label.get(col_name.strip().lower(), col_name)
                if label not in specs:
                    specs[label] = val_s
    return specs


def _attach_category_paths(cat_records: List[Dict[str, Any]], master: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Attach `Category Path` from enabled_products.xlsx (`PRODUCT CATEGORY PATH`) to each category summary row."""
    if master is None:
        master = _get_product_master_lookup()
    cat_to_path: Dict[str, str] = master.get("cat_to_path", {}) if master else {}
    for rec in cat_records:
        cat_name = str(rec.get("Category", "") or "").strip()
        rec["Category Path"] = cat_to_path.get(cat_name, "") or cat_name
    return cat_records


def _ensure_missing_format_columns(df_all: pd.DataFrame, persist_path: Optional[Path] = None) -> pd.DataFrame:
    """Ensure Unapproved Attributes, Missing Attributes, Missing Format ID, UNIDENTIFIED, and 1sb comparison columns exist on df_all."""
    dirty = False
    has_all_cols = all(
        c in df_all.columns for c in ("Unapproved Attributes", "Missing Attributes", "Missing Format ID")
    )
    if not has_all_cols:
        dirty = True
        other_col = df_all["other_attributes"].tolist() if "other_attributes" in df_all.columns else ["{}"] * len(df_all)
        attr_col = df_all["Attributes"].tolist() if "Attributes" in df_all.columns else [""] * len(df_all)

        unapp_list: List[str] = []
        miss_attr_list: List[str] = []
        miss_counts: Dict[str, int] = {}

        for app_s, raw_other in zip(attr_col, other_col):
            raw_o = str(raw_other or "").strip()
            if not raw_o or raw_o in {"{}", "null", "None", "nan"}:
                unapp_list.append("")
                miss_attr_list.append("")
                continue
            try:
                omap = json.loads(raw_o)
            except Exception:
                omap = {}
            if not isinstance(omap, dict) or not omap:
                unapp_list.append("")
                miss_attr_list.append("")
                continue

            approved_parts = [p.strip() for p in str(app_s or "").split(",") if p.strip()]
            approved_lower = {a.lower() for a in approved_parts}
            unapp_sorted = sort_attributes_general_order(
                [str(k).strip() for k in omap.keys() if str(k).strip() and str(k).strip().lower() not in approved_lower]
            )
            comb_sorted = sort_attributes_general_order(approved_parts + [str(k).strip() for k in omap.keys() if str(k).strip()])
            m_str = ", ".join(comb_sorted)
            unapp_list.append(", ".join(unapp_sorted))
            miss_attr_list.append(m_str)
            miss_counts[m_str] = miss_counts.get(m_str, 0) + 1

        sorted_combos = sorted(miss_counts.keys(), key=lambda s: (-miss_counts[s], s))
        combo_to_mfid = {combo: _missing_format_id_from_index(i + 1) for i, combo in enumerate(sorted_combos)}
        df_all["Unapproved Attributes"] = unapp_list
        df_all["Missing Attributes"] = miss_attr_list
        df_all["Missing Format ID"] = [combo_to_mfid[m] if m else "" for m in miss_attr_list]

    has_missing = df_all["Missing Format ID"].astype(str).str.strip() != ""
    df_all["_has_missing"] = has_missing
    df_all["_effective_fid"] = df_all["Missing Format ID"].where(has_missing, df_all["Format ID"])
    df_all["_effective_attrs"] = df_all["Missing Attributes"].where(has_missing, df_all["Attributes"])

    if "UNIDENTIFIED" not in df_all.columns:
        dirty = True
        pnames_col = df_all["Product Name"].tolist() if "Product Name" in df_all.columns else [""] * len(df_all)
        data_col = df_all["Data"].tolist() if "Data" in df_all.columns else ["{}"] * len(df_all)
        other_col_u = df_all["other_attributes"].tolist() if "other_attributes" in df_all.columns else ["{}"] * len(df_all)
        unid_list: List[str] = []
        for pn, raw_d, raw_o in zip(pnames_col, data_col, other_col_u):
            assigned_vals: List[str] = []
            for raw_j in (raw_d, raw_o):
                s_j = str(raw_j or "").strip()
                if not s_j or s_j in {"{}", "null", "None", "nan"}:
                    continue
                try:
                    parsed = json.loads(s_j)
                except Exception:
                    parsed = {}
                if isinstance(parsed, dict):
                    assigned_vals.extend(str(v) for v in parsed.values() if v is not None)
            u_words, _sp, _un = compute_unidentified_words_and_spans(pn, assigned_vals, stopwords=DEFAULT_STOPWORDS)
            unid_list.append(", ".join(u_words))
        df_all["UNIDENTIFIED"] = unid_list

    df_all["_has_unidentified"] = df_all["UNIDENTIFIED"].astype(str).str.strip() != ""

    placeholder_map, tolerate_map = _get_category_attr_rules_meta()
    ph_sig = json.dumps({"v": 3, "ph": placeholder_map, "tol": tolerate_map}, sort_keys=True, ensure_ascii=False)
    ph_sig_file = persist_path.parent / ".placeholder_match_sig" if persist_path is not None else None
    stored_ph_sig = ""
    if ph_sig_file is not None and ph_sig_file.exists():
        try:
            stored_ph_sig = ph_sig_file.read_text(encoding="utf-8")
        except Exception:
            stored_ph_sig = ""
    ph_sig_changed = bool(ph_sig_file is not None and stored_ph_sig != ph_sig)

    comp_cols = ("1sb Data", "Match Map", "Matched Score", "Matched Count", "Matched Total", "All Matched")
    if (not all(c in df_all.columns for c in comp_cols)) or ph_sig_changed:
        dirty = True
        master = _get_product_master_lookup()
        attr_idx = _get_attribute_options_index()
        code_to_label: Dict[str, str] = (attr_idx.get("code_to_label") or {}) if attr_idx else {}
        canon_by_label: Dict[str, Dict[str, str]] = (attr_idx.get("canon_by_label") or {}) if attr_idx else {}

        pids_c = df_all["product ID"].tolist() if "product ID" in df_all.columns else [""] * len(df_all)
        wids_c = df_all["WebID"].tolist() if "WebID" in df_all.columns else [""] * len(df_all)
        brands_c = df_all["Brand"].tolist() if "Brand" in df_all.columns else [""] * len(df_all)
        cats_c = df_all["Category"].tolist() if "Category" in df_all.columns else [""] * len(df_all)
        data_c = df_all["Data"].tolist() if "Data" in df_all.columns else ["{}"] * len(df_all)
        other_c = df_all["other_attributes"].tolist() if "other_attributes" in df_all.columns else ["{}"] * len(df_all)

        sb_data_list: List[str] = []
        match_map_list: List[str] = []
        score_list: List[str] = []
        mcnt_list: List[str] = []
        mtot_list: List[str] = []
        all_m_list: List[str] = []

        for pid_v, wid_v, brand_v, cat_v, raw_d, raw_o in zip(pids_c, wids_c, brands_c, cats_c, data_c, other_c):
            specs = _lookup_product_specs(master, str(wid_v or ""), str(pid_v or ""), code_to_label=code_to_label)
            spec_low = {k.strip().lower(): v for k, v in specs.items()}
            brand_s = str(brand_v or "").strip()
            cat_s = str(cat_v or "").strip()
            if brand_s and "brand" not in spec_low:
                spec_low["brand"] = brand_s
            if cat_s and "category" not in spec_low:
                spec_low["category"] = cat_s
            cat_ph_map = placeholder_map.get(cat_s.lower()) or {}
            cat_tol_map = tolerate_map.get(cat_s.lower()) or {}
            try:
                d_obj = json.loads(str(raw_d or "{}").strip() or "{}")
            except Exception:
                d_obj = {}
            if not isinstance(d_obj, dict):
                d_obj = {}
            try:
                o_obj = json.loads(str(raw_o or "{}").strip() or "{}")
            except Exception:
                o_obj = {}
            if not isinstance(o_obj, dict):
                o_obj = {}

            d_keys_low = {str(dk or "").strip().lower() for dk in d_obj.keys() if str(dk or "").strip()}
            def _match_attr_entry(k_s: str, v: Any) -> bool:
                k_l = k_s.lower()
                sv = spec_low.get(k_l)
                if sv is None and k_l == "ptype":
                    sv = spec_low.get("product type")
                tol_flag = bool(
                    cat_tol_map.get(k_l)
                    or (cat_tol_map.get("product type") if k_l == "ptype" else False)
                )
                ph_label = cat_ph_map.get(k_l) or (cat_ph_map.get("product type") if k_l == "ptype" else None)
                if ph_label and ph_label.strip().lower() not in d_keys_low:
                    # Placeholder active (e.g. Bed Type missing in identifier) -> do not apply tolerate rule
                    ph_val = spec_low.get(ph_label.strip().lower())
                    if ph_val is not None and str(ph_val).strip():
                        return (
                            _values_match_with_synonyms(v, ph_val, ph_label, canon_by_label, tolerate=False)
                            or _values_match_with_synonyms(v, ph_val, k_s, canon_by_label, tolerate=False)
                        )
                    return _values_match_with_synonyms(v, sv, k_s, canon_by_label, tolerate=False)
                # No placeholder active (none configured OR placeholder attr already present in identifier) -> apply tolerate rule
                return _values_match_with_synonyms(v, sv, k_s, canon_by_label, tolerate=tol_flag)

            m_map: Dict[str, bool] = {}
            m_cnt = 0
            m_tot = 0
            for k, v in d_obj.items():
                k_s = str(k or "").strip()
                if not k_s:
                    continue
                is_m = _match_attr_entry(k_s, v)

                m_map[k_s] = is_m
                m_tot += 1
                if is_m:
                    m_cnt += 1

            for k, v in o_obj.items():
                k_s = str(k or "").strip()
                if not k_s or k_s in m_map:
                    continue
                m_map[k_s] = _match_attr_entry(k_s, v)

            sb_data_list.append(json.dumps(specs, ensure_ascii=False))
            match_map_list.append(json.dumps(m_map, ensure_ascii=False))
            score_list.append(f"{m_cnt}/{m_tot}")
            mcnt_list.append(str(m_cnt))
            mtot_list.append(str(m_tot))
            all_m_list.append("1" if (m_tot > 0 and m_cnt == m_tot) else "0")

        df_all["1sb Data"] = sb_data_list
        df_all["Match Map"] = match_map_list
        df_all["Matched Score"] = score_list
        df_all["Matched Count"] = mcnt_list
        df_all["Matched Total"] = mtot_list
        df_all["All Matched"] = all_m_list

    df_all["_matched_count"] = pd.to_numeric(df_all["Matched Count"], errors="coerce").fillna(0).astype(int)
    df_all["_matched_total"] = pd.to_numeric(df_all["Matched Total"], errors="coerce").fillna(0).astype(int)
    df_all["_unmatched_count"] = (df_all["_matched_total"] - df_all["_matched_count"]).clip(lower=0)
    df_all["_all_matched"] = df_all["All Matched"].astype(str).str.strip() == "1"

    if dirty and persist_path is not None and persist_path.exists():
        try:
            save_cols = [c for c in df_all.columns if not str(c).startswith("_")]
            tmp_csv = persist_path.with_suffix(".tmp.csv")
            df_all[save_cols].to_csv(tmp_csv, index=False, encoding="utf-8")
            tmp_csv.replace(persist_path)
            if ph_sig_file is not None:
                ph_sig_file.write_text(ph_sig, encoding="utf-8")
        except Exception:
            pass

    return df_all


def _ordered_seq_attrs(
    pname: str,
    d_obj: Optional[Dict[str, Any]],
    o_obj: Optional[Dict[str, Any]],
    fallback_str: str,
) -> List[str]:
    """Return attribute names in their original left-to-right appearance order in `Product Name`."""
    pairs: List[Tuple[str, str]] = []
    seen_k: Set[str] = set()
    for obj in (d_obj, o_obj):
        if not isinstance(obj, dict):
            continue
        for k, v in obj.items():
            ks = str(k or "").strip()
            if not ks:
                continue
            kl = ks.lower()
            if kl in seen_k:
                continue
            seen_k.add(kl)
            pairs.append((ks, str(v or "").strip()))

    if not pairs:
        return [p.strip() for p in str(fallback_str or "").split(",") if p.strip()]

    if not o_obj:
        # Data dict alone is already extracted in left-to-right sequence
        return [k for k, _v in pairs]

    pname_low = html.unescape(str(pname or "")).lower()
    total_len = len(pname_low) + 1000
    indexed: List[Tuple[int, int, str]] = []
    for idx, (ks, vs) in enumerate(pairs):
        v_low = html.unescape(vs).lower()
        pos = pname_low.find(v_low) if v_low else -1
        if pos < 0 and v_low:
            # Fallback to first word match if multi-word value was normalized
            first_w = v_low.split()[0] if v_low.split() else ""
            if first_w:
                pos = pname_low.find(first_w)
        indexed.append((pos if pos >= 0 else total_len + idx, idx, ks))
    indexed.sort(key=lambda item: (item[0], item[1]))
    return [ks for _p, _i, ks in indexed]


def _build_explorer_bundle(df_all: pd.DataFrame) -> Dict[str, Any]:
    """Single-pass aggregation building instant lookup tables for all 3 format modes (clubbed & sequence)."""
    cat_mode_buckets: Dict[str, Dict[str, Dict[str, Dict[str, Any]]]] = {}
    glob_mode_buckets: Dict[str, Dict[str, Dict[str, Any]]] = {
        "present": {},
        "contains_missing": {},
        "missing": {},
    }
    cat_seq_buckets: Dict[str, Dict[str, Dict[str, Dict[str, Any]]]] = {}
    glob_seq_buckets: Dict[str, Dict[str, Dict[str, Any]]] = {
        "present": {},
        "contains_missing": {},
        "missing": {},
    }
    cat_approved_attrs: Dict[str, Set[str]] = {}
    cat_unapproved_attrs: Dict[str, Set[str]] = {}
    glob_approved_attrs: Set[str] = set()
    cat_missing_count: Dict[str, int] = {}
    glob_missing_count = 0
    attr_green_lists: Dict[str, List[int]] = {}
    attr_red_lists: Dict[str, List[int]] = {}

    cats_iter = df_all["Category"].tolist()
    pnames_iter = df_all["Product Name"].tolist() if "Product Name" in df_all.columns else [""] * len(df_all)
    fids_iter = df_all["Format ID"].tolist()
    attrs_iter = df_all["Attributes"].tolist()
    mfids_iter = df_all["Missing Format ID"].tolist()
    mattrs_iter = df_all["Missing Attributes"].tolist()
    uattrs_iter = df_all["Unapproved Attributes"].tolist()
    has_miss_iter = df_all["_has_missing"].tolist()
    data_iter = df_all["Data"].tolist() if "Data" in df_all.columns else ["{}"] * len(df_all)
    other_iter = df_all["other_attributes"].tolist() if "other_attributes" in df_all.columns else ["{}"] * len(df_all)
    mm_iter = df_all["Match Map"].tolist() if "Match Map" in df_all.columns else ["{}"] * len(df_all)

    seq_present_fids: List[str] = []
    seq_miss_fids: List[str] = []
    seq_effective_fids: List[str] = []

    for pos, (cat, pname, fid, attr_s, mfid, mattr_s, uattr_s, is_miss, raw_d, raw_o, raw_mm) in enumerate(zip(
        cats_iter, pnames_iter, fids_iter, attrs_iter, mfids_iter, mattrs_iter, uattrs_iter, has_miss_iter, data_iter, other_iter, mm_iter
    )):
        s_d = str(raw_d or "").strip()
        d_obj: Optional[Dict[str, Any]] = None
        if s_d and s_d not in {"{}", "null", "None", "nan"}:
            try:
                parsed_d = json.loads(s_d)
                if isinstance(parsed_d, dict):
                    d_obj = parsed_d
            except Exception:
                d_obj = None

        s_o = str(raw_o or "").strip()
        o_obj: Optional[Dict[str, Any]] = None
        if s_o and s_o not in {"{}", "null", "None", "nan"}:
            try:
                parsed_o = json.loads(s_o)
                if isinstance(parsed_o, dict):
                    o_obj = parsed_o
            except Exception:
                o_obj = None

        s_mm = str(raw_mm or "").strip()
        if d_obj is not None and s_mm and s_mm not in {"{}", "null", "None", "nan"}:
            try:
                mm_obj = json.loads(s_mm)
                if isinstance(mm_obj, dict):
                    d_keys_low = {str(k).strip().lower() for k in d_obj.keys() if str(k).strip()}
                    for mk, mv in mm_obj.items():
                        mkl = str(mk).strip().lower()
                        if mkl in d_keys_low:
                            if mv is True:
                                attr_green_lists.setdefault(mkl, []).append(pos)
                            elif mv is False:
                                attr_red_lists.setdefault(mkl, []).append(pos)
            except Exception:
                pass
        cat_s = str(cat or "")
        fid_s = str(fid or "")
        attr_str = str(attr_s or "")

        c_buckets = cat_mode_buckets.get(cat_s)
        if c_buckets is None:
            c_buckets = {"present": {}, "contains_missing": {}, "missing": {}}
            cat_mode_buckets[cat_s] = c_buckets
            cat_seq_buckets[cat_s] = {"present": {}, "contains_missing": {}, "missing": {}}
            cat_approved_attrs[cat_s] = set()
            cat_unapproved_attrs[cat_s] = set()
            cat_missing_count[cat_s] = 0
        cs_buckets = cat_seq_buckets[cat_s]

        app_parts = [p.strip() for p in attr_str.split(",") if p.strip()]
        cat_approved_attrs[cat_s].update(app_parts)
        glob_approved_attrs.update(app_parts)

        # Sequence format keys (unclubbed left-to-right attribute order)
        seq_pres_list = _ordered_seq_attrs(pname, d_obj, None, attr_str)
        seq_pres_str = ", ".join(seq_pres_list)
        seq_pres_fid = "SEQ_" + hashlib.sha1(("P::" + seq_pres_str).encode("utf-8")).hexdigest()[:10]
        seq_present_fids.append(seq_pres_fid)

        # 1. Present mode (always uses approved Format ID)
        for bucket in (c_buckets["present"], glob_mode_buckets["present"]):
            entry = bucket.get(fid_s)
            if entry is None:
                bucket[fid_s] = {
                    "format_id": fid_s,
                    "format_type": "Approved",
                    "attributes": attr_str,
                    "unapproved_set": set(),
                    "count": 1,
                }
            else:
                entry["count"] += 1

        for bucket in (cs_buckets["present"], glob_seq_buckets["present"]):
            entry = bucket.get(seq_pres_fid)
            if entry is None:
                bucket[seq_pres_fid] = {
                    "format_id": seq_pres_fid,
                    "format_type": "Approved",
                    "attributes": seq_pres_str,
                    "unapproved_set": set(),
                    "count": 1,
                }
            else:
                entry["count"] += 1

        # 2. Contains Missing & Missing modes
        if is_miss:
            glob_missing_count += 1
            cat_missing_count[cat_s] += 1
            mfid_s = str(mfid or "")
            mattr_str = str(mattr_s or "")
            u_parts = [p.strip() for p in str(uattr_s or "").split(",") if p.strip()]
            cat_unapproved_attrs[cat_s].update(u_parts)

            seq_miss_list = _ordered_seq_attrs(pname, d_obj, o_obj, mattr_str)
            seq_miss_str = ", ".join(seq_miss_list)
            seq_miss_fid = "SEQM_" + hashlib.sha1(("M::" + seq_miss_str).encode("utf-8")).hexdigest()[:10]
            seq_miss_fids.append(seq_miss_fid)
            seq_effective_fids.append(seq_miss_fid)

            for bucket in (
                c_buckets["contains_missing"],
                c_buckets["missing"],
                glob_mode_buckets["contains_missing"],
                glob_mode_buckets["missing"],
            ):
                entry = bucket.get(mfid_s)
                if entry is None:
                    bucket[mfid_s] = {
                        "format_id": mfid_s,
                        "format_type": "Missing",
                        "attributes": mattr_str,
                        "unapproved_set": set(u_parts),
                        "count": 1,
                    }
                else:
                    entry["count"] += 1
                    if u_parts:
                        entry["unapproved_set"].update(u_parts)

            for bucket in (
                cs_buckets["contains_missing"],
                cs_buckets["missing"],
                glob_seq_buckets["contains_missing"],
                glob_seq_buckets["missing"],
            ):
                entry = bucket.get(seq_miss_fid)
                if entry is None:
                    bucket[seq_miss_fid] = {
                        "format_id": seq_miss_fid,
                        "format_type": "Missing",
                        "attributes": seq_miss_str,
                        "unapproved_set": set(u_parts),
                        "count": 1,
                    }
                else:
                    entry["count"] += 1
                    if u_parts:
                        entry["unapproved_set"].update(u_parts)
        else:
            seq_miss_fids.append("")
            seq_effective_fids.append(seq_pres_fid)
            for bucket in (c_buckets["contains_missing"], glob_mode_buckets["contains_missing"]):
                entry = bucket.get(fid_s)
                if entry is None:
                    bucket[fid_s] = {
                        "format_id": fid_s,
                        "format_type": "Approved",
                        "attributes": attr_str,
                        "unapproved_set": set(),
                        "count": 1,
                    }
                else:
                    entry["count"] += 1
            for bucket in (cs_buckets["contains_missing"], glob_seq_buckets["contains_missing"]):
                entry = bucket.get(seq_pres_fid)
                if entry is None:
                    bucket[seq_pres_fid] = {
                        "format_id": seq_pres_fid,
                        "format_type": "Approved",
                        "attributes": seq_pres_str,
                        "unapproved_set": set(),
                        "count": 1,
                    }
                else:
                    entry["count"] += 1

    df_all["_seq_present_fid"] = seq_present_fids
    df_all["_seq_miss_fid"] = seq_miss_fids
    df_all["_seq_effective_fid"] = seq_effective_fids

    def _finalize_bucket(bucket: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
        rows = []
        for item in bucket.values():
            rows.append(
                {
                    "format_id": item["format_id"],
                    "format_type": item["format_type"],
                    "attributes": item["attributes"],
                    "unapproved_attributes": sort_attributes_general_order(list(item["unapproved_set"])),
                    "count": item["count"],
                }
            )
        rows.sort(key=lambda r: (-r["count"], r["format_id"]))
        return rows

    global_modes = {m: _finalize_bucket(b) for m, b in glob_mode_buckets.items()}
    cat_modes = {
        cat_s: {m: _finalize_bucket(b) for m, b in m_dict.items()}
        for cat_s, m_dict in cat_mode_buckets.items()
    }
    global_seq_modes = {m: _finalize_bucket(b) for m, b in glob_seq_buckets.items()}
    cat_seq_modes = {
        cat_s: {m: _finalize_bucket(b) for m, b in m_dict.items()}
        for cat_s, m_dict in cat_seq_buckets.items()
    }
    for cat_s, app_set in cat_approved_attrs.items():
        app_lower = {a.lower() for a in app_set}
        cat_unapproved_attrs[cat_s] = {
            u for u in cat_unapproved_attrs[cat_s] if u.lower() not in app_lower
        }

    return {
        "global_modes": global_modes,
        "cat_modes": cat_modes,
        "global_seq_modes": global_seq_modes,
        "cat_seq_modes": cat_seq_modes,
        "cat_approved_attrs": cat_approved_attrs,
        "cat_unapproved_attrs": cat_unapproved_attrs,
        "glob_approved_attrs": glob_approved_attrs,
        "cat_missing_count": cat_missing_count,
        "glob_missing_count": glob_missing_count,
        "attr_green_pos": {k: np.array(v, dtype=np.int32) for k, v in attr_green_lists.items()},
        "attr_red_pos": {k: np.array(v, dtype=np.int32) for k, v in attr_red_lists.items()},
    }


def _get_explorer_bundle() -> Optional[Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, Dict[str, Any]]]:
    p1 = OUTPUT_DIR / "all_products_extraction.csv"
    p2_mapped = OUTPUT_DIR / "category-wise-name-formats-mapped-attributes.xlsx"
    p2 = p2_mapped if p2_mapped.exists() else (OUTPUT_DIR / "category-wise-name-formats.xlsx")
    p3 = OUTPUT_DIR / "format-records.xlsx"
    if not (p1.exists() and p2.exists() and p3.exists()):
        return None

    mtime_key = (p1.stat().st_mtime, p2.stat().st_mtime, p3.stat().st_mtime)
    with _CACHE_LOCK:
        if _EXPLORER_CACHE["mtime_key"] == mtime_key and _EXPLORER_CACHE["bundle"] is not None:
            return (
                _EXPLORER_CACHE["df_all"],
                _EXPLORER_CACHE["df_cat"],
                _EXPLORER_CACHE["df_rec"],
                _EXPLORER_CACHE["summary_df"],
                _EXPLORER_CACHE["bundle"],
            )

        df_all = pd.read_csv(p1, dtype=str, keep_default_na=False)
        df_all = _ensure_missing_format_columns(df_all, persist_path=p1)
        mtime_key = (p1.stat().st_mtime, p2.stat().st_mtime, p3.stat().st_mtime)
        df_cat = pd.read_excel(p2, keep_default_na=False)
        df_rec = pd.read_excel(p3, keep_default_na=False)

        # Ensure numeric columns on df_cat and df_rec
        df_cat["Total Items"] = pd.to_numeric(df_cat["Total Items"], errors="coerce").fillna(0).astype(int)
        df_cat["Match Pattern Items"] = pd.to_numeric(df_cat["Match Pattern Items"], errors="coerce").fillna(0).astype(int)
        df_rec["Total Products"] = pd.to_numeric(df_rec["Total Products"], errors="coerce").fillna(0).astype(int)

        df_cat_approved = df_cat[df_cat["Format Type"] == "Approved"] if "Format Type" in df_cat.columns else df_cat

        summary = df_cat_approved.groupby("Category", as_index=False).agg(
            Items=("Total Items", "first"),
            **{"Total Formats": ("Format ID", "count")},
        )
        cat_attr_sets: Dict[str, set] = {}
        for cat, attr_str in zip(df_cat_approved["Category"], df_cat_approved["Attributes"]):
            s = cat_attr_sets.setdefault(str(cat), set())
            for part in str(attr_str).split(","):
                p = part.strip()
                if p:
                    s.add(p)
        summary["Total Attributes"] = [len(cat_attr_sets.get(str(c), set())) for c in summary["Category"]]
        summary["Items"] = pd.to_numeric(summary["Items"], errors="coerce").fillna(0).astype(int)
        summary["Total Attributes"] = summary["Total Attributes"].astype(int)
        summary["Total Formats"] = summary["Total Formats"].astype(int)
        summary = summary[["Category", "Items", "Total Attributes", "Total Formats"]].sort_values("Items", ascending=False).reset_index(drop=True)

        bundle = _build_explorer_bundle(df_all)

        _EXPLORER_CACHE["mtime_key"] = mtime_key
        _EXPLORER_CACHE["df_all"] = df_all
        _EXPLORER_CACHE["df_cat"] = df_cat
        _EXPLORER_CACHE["df_rec"] = df_rec
        _EXPLORER_CACHE["summary_df"] = summary
        _EXPLORER_CACHE["bundle"] = bundle
        return df_all, df_cat, df_rec, summary, bundle


def _get_explorer_data() -> Optional[Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]]:
    res = _get_explorer_bundle()
    if res is None:
        return None
    df_all, df_cat, df_rec, summary, _ = res
    return df_all, df_cat, df_rec, summary


def _is_current_job_active(job_id: int, stop_event: threading.Event) -> bool:
    """Return True only when this thread matches the active job ID and was not stopped."""
    return (not stop_event.is_set()) and (job_id == _ACTIVE_JOB_ID)


def _write_if_current_job(job_id: int, stop_event: threading.Event, payload: Dict[str, Any]) -> bool:
    """Persist job status only if this thread has not been stopped or superseded."""
    with _JOB_LOCK:
        if not _is_current_job_active(job_id, stop_event):
            return False
        _write_job_status(payload)
        return True


def _run_job_thread(
    products_path: Path,
    attributes_path: Path,
    cat_attrs_path: Path,
    threshold: float,
    job_id: int,
    stop_event: threading.Event,
) -> None:
    global _ACTIVE_JOB_THREAD, _ACTIVE_STOP_EVENT
    try:
        if not _write_if_current_job(
            job_id,
            stop_event,
            {
                "status": "running",
                "processed": 0,
                "total": 0,
                "percent": 0.0,
                "extracted": 0,
                "complete": 0,
                "errors": 0,
                "message": "Loading input files...",
                "stats": {},
            },
        ):
            raise PipelineCancelledError("Processing stopped by user.")

        attributes_df = load_attribute_master(attributes_path)
        if not _is_current_job_active(job_id, stop_event):
            raise PipelineCancelledError("Processing stopped by user.")
        cat_attrs_df = load_attribute_master(cat_attrs_path)
        if not _is_current_job_active(job_id, stop_event):
            raise PipelineCancelledError("Processing stopped by user.")
        products_df, meta = load_product_master(products_path)
        if not _is_current_job_active(job_id, stop_event):
            raise PipelineCancelledError("Processing stopped by user.")

        det = meta["detected_columns"]
        ignored_words = {w.lower() for w in _load_ignored_derived_words()}
        cfg = ExtractionConfig(enable_fuzzy=True, fuzzy_threshold=threshold, ignored_derived_words=ignored_words)

        def on_progress(done: int, total: int, stats: dict) -> None:
            if not _is_current_job_active(job_id, stop_event):
                return
            pct = round((done / total * 100.0), 1) if total else 100.0
            _write_if_current_job(
                job_id,
                stop_event,
                {
                    "status": "running",
                    "processed": done,
                    "total": total,
                    "percent": pct,
                    "extracted": stats["extracted"],
                    "complete": stats["complete"],
                    "errors": stats["errors"],
                    "message": f"Processing {done:,} / {total:,} ({pct}%)",
                    "stats": {},
                },
            )

        res = run_extraction_pipeline(
            products_df=products_df,
            attributes_df=attributes_df,
            name_col=det["name_col"],
            brand_col=det["brand_col"],
            category_col=det["category_col"],
            category_path_col=det.get("category_path_col"),
            web_id_col=det["web_id_col"],
            approved_df=cat_attrs_df,
            config=cfg,
            progress_callback=on_progress,
            cancel_check=lambda: not _is_current_job_active(job_id, stop_event),
        )

        if not _write_if_current_job(
            job_id,
            stop_event,
            {
                "status": "running",
                "processed": len(products_df),
                "total": len(products_df),
                "percent": 99.0,
                "extracted": res.extraction_stats["Products Extracted"],
                "complete": res.extraction_stats["Full Coverage (No Unmatched Words)"],
                "errors": res.error_count,
                "message": "Writing output CSV & XLSX files...",
                "stats": {},
            },
        ):
            raise PipelineCancelledError("Processing stopped by user.")

        save_all_outputs(res, output_dir=OUTPUT_DIR)
        _invalidate_explorer_cache()

        _write_if_current_job(
            job_id,
            stop_event,
            {
                "status": "completed",
                "processed": len(products_df),
                "total": len(products_df),
                "percent": 100.0,
                "extracted": res.extraction_stats["Products Extracted"],
                "complete": res.extraction_stats["Full Coverage (No Unmatched Words)"],
                "errors": res.error_count,
                "message": f"Completed {len(products_df):,} products.",
                "stats": res.extraction_stats,
                "products_path": str(products_path),
                "attributes_path": str(attributes_path),
                "cat_attrs_path": str(cat_attrs_path),
                "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            },
        )
    except PipelineCancelledError:
        # Stop endpoint already reset job_status.json cleanly to idle with zeroed counters.
        return
    except Exception as exc:
        _write_if_current_job(
            job_id,
            stop_event,
            {
                "status": "failed",
                "processed": 0,
                "total": 0,
                "percent": 0.0,
                "extracted": 0,
                "complete": 0,
                "errors": 1,
                "message": f"Error: {exc}",
                "stats": {},
            },
        )
    finally:
        with _JOB_LOCK:
            if job_id == _ACTIVE_JOB_ID:
                _ACTIVE_JOB_THREAD = None
                _ACTIVE_STOP_EVENT = None


def _start_background_job(
    products_path: Path,
    attributes_path: Path,
    cat_attrs_path: Path,
    threshold: float,
) -> Tuple[bool, str]:
    global _ACTIVE_JOB_THREAD, _ACTIVE_STOP_EVENT, _ACTIVE_JOB_ID
    with _JOB_LOCK:
        if _ACTIVE_JOB_THREAD is not None and _ACTIVE_JOB_THREAD.is_alive():
            return False, "A job is already running."
        _ACTIVE_JOB_ID += 1
        job_id = _ACTIVE_JOB_ID
        stop_event = threading.Event()
        _ACTIVE_STOP_EVENT = stop_event
        t = threading.Thread(
            target=_run_job_thread,
            args=(products_path, attributes_path, cat_attrs_path, threshold, job_id, stop_event),
            daemon=True,
        )
        _ACTIVE_JOB_THREAD = t
        t.start()
        return True, "Started."


def _stop_and_reset_job() -> Dict[str, Any]:
    """Stop any running extraction thread and reset persistent job status counters."""
    global _ACTIVE_JOB_THREAD, _ACTIVE_STOP_EVENT, _ACTIVE_JOB_ID
    with _JOB_LOCK:
        cur_status = _read_job_status().get("status")
        was_running = (_ACTIVE_JOB_THREAD is not None and _ACTIVE_JOB_THREAD.is_alive()) or (
            cur_status == "running"
        )
        if _ACTIVE_STOP_EVENT is not None:
            _ACTIVE_STOP_EVENT.set()
        _ACTIVE_JOB_ID += 1
        _ACTIVE_JOB_THREAD = None
        _ACTIVE_STOP_EVENT = None
        msg = "Process stopped and counter reset." if was_running else "Counter reset. Ready."
        payload = _default_idle_status(message=msg)
        _write_job_status(payload)
        return payload


_EXPECTED_DATA_FILENAMES: Dict[str, str] = {
    "products_file": "enabled_products.xlsx",
    "attributes_file": "attribute-option.xlsx",
    "category_attributes_file": "1sb-category_attributes.xlsx",
}


def _scan_data_dir_exact_files() -> Dict[str, Optional[Path]]:
    """Return exact-filename matches inside DATA_DIR for the 3 expected input slots."""
    matched: Dict[str, Optional[Path]] = {}
    for slot, fname in _EXPECTED_DATA_FILENAMES.items():
        candidate = DATA_DIR / fname
        if candidate.is_file() and candidate.name == fname:
            matched[slot] = candidate
        else:
            matched[slot] = None
    return matched


def _find_local_workspace_files() -> Optional[Tuple[Path, Path, Path]]:
    """Locate the 3 standard input XLSX files in DATA_DIR, DATA_DIR/uploads, or _PARENT_DIR."""
    names = ("enabled_products.xlsx", "attribute-option.xlsx", "1sb-category_attributes.xlsx")
    for base in (DATA_DIR, DATA_DIR / "uploads", _PARENT_DIR, BASE_DIR):
        paths = tuple(base / n for n in names)
        if all(p.exists() for p in paths):
            return paths[0], paths[1], paths[2]
    return None


async def page_upload(request: Request) -> HTMLResponse:
    local_ready = _find_local_workspace_files() is not None
    return _TEMPLATES.TemplateResponse(
        request,
        "upload.html",
        {"active_page": "upload", "local_ready": local_ready},
    )


async def page_explorer(request: Request) -> HTMLResponse:
    return _TEMPLATES.TemplateResponse(
        request,
        "explorer.html",
        {"active_page": "explorer"},
    )


def _outputs_ready_map() -> Dict[str, bool]:
    return {
        fname: (OUTPUT_DIR / fname).exists()
        for fname in (
            "all_products_extraction.csv",
            "category-wise-name-formats-mapped-attributes.xlsx",
            "category-wise-name-formats-all-attributes.xlsx",
            "format-records.xlsx",
        )
    }


async def api_status(request: Request) -> JSONResponse:
    st_data = _read_job_status()
    st_data["outputs_ready"] = _outputs_ready_map()
    return JSONResponse(st_data)


async def api_process_stop(request: Request) -> JSONResponse:
    """Stop any running pipeline job and reset the persisted progress counter."""
    payload = _stop_and_reset_job()
    payload["outputs_ready"] = _outputs_ready_map()
    return JSONResponse({"ok": True, **payload})


async def api_local_data_files(request: Request) -> JSONResponse:
    """List which of the 3 expected input files exist by exact filename inside DATA_DIR."""
    matched = _scan_data_dir_exact_files()
    files_info: Dict[str, Any] = {}
    for slot, fname in _EXPECTED_DATA_FILENAMES.items():
        fpath = matched.get(slot)
        files_info[slot] = {
            "found": fpath is not None,
            "filename": fname,
            "size": fpath.stat().st_size if fpath is not None else 0,
        }
    return JSONResponse({"ok": True, "data_dir": DATA_DIR.name, "files": files_info})


async def api_local_data_file(request: Request) -> FileResponse | JSONResponse:
    """Serve an exact-matched input file from DATA_DIR so the browser can populate the file input."""
    slot = request.path_params.get("slot", "")
    if slot not in _EXPECTED_DATA_FILENAMES:
        return JSONResponse({"error": "Invalid file slot"}, status_code=404)
    fpath = _scan_data_dir_exact_files().get(slot)
    if fpath is None or not fpath.is_file():
        return JSONResponse({"error": "File not found in data directory"}, status_code=404)
    return FileResponse(path=str(fpath), filename=fpath.name)


async def api_process(request: Request) -> JSONResponse:
    form = await request.form()
    threshold = float(form.get("threshold", 70.0))

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    uploads_dir = DATA_DIR / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)

    local_matches = _scan_data_dir_exact_files()
    resolved_paths: Dict[str, Path] = {}

    for slot, expected_name in _EXPECTED_DATA_FILENAMES.items():
        up = form.get(slot)
        up_name = (getattr(up, "filename", None) or "").strip() if up is not None else ""
        if up is not None and up_name:
            dest = uploads_dir / Path(up_name).name
            dest.write_bytes(await up.read())
            resolved_paths[slot] = dest
        elif str(form.get(f"use_local_{slot}", "")).strip() == "1" and local_matches.get(slot) is not None:
            resolved_paths[slot] = local_matches[slot]  # type: ignore[assignment]
        else:
            return JSONResponse(
                {"ok": False, "message": f"Please upload or load {expected_name}."},
                status_code=400,
            )

    started, msg = _start_background_job(
        resolved_paths["products_file"],
        resolved_paths["attributes_file"],
        resolved_paths["category_attributes_file"],
        threshold,
    )
    return JSONResponse({"ok": started, "message": msg})


async def api_process_local(request: Request) -> JSONResponse:
    body = await request.json() if request.headers.get("content-type", "").startswith("application/json") else {}
    threshold = float(body.get("threshold", 70.0))
    found = _find_local_workspace_files()
    if found is None:
        return JSONResponse({"ok": False, "message": "Local input files not found."}, status_code=404)
    p_path, a_path, c_path = found
    started, msg = _start_background_job(p_path, a_path, c_path, threshold)
    return JSONResponse({"ok": started, "message": msg})


async def api_categories(request: Request) -> JSONResponse:
    data = _get_explorer_data()
    if data is None:
        return JSONResponse({"ready": False, "categories": [], "all_category_names": []})

    _, _, _, summary_df = data
    all_names = sorted(summary_df["Category"].astype(str).unique().tolist())

    q = request.query_params.get("q", "").strip()
    selected = [s for s in request.query_params.getlist("selected") if s]
    sort_by = request.query_params.get("sort_by", "Items")
    order = request.query_params.get("order", "desc")

    view = summary_df.copy()
    if selected:
        view = view[view["Category"].isin(selected)]
    if q:
        view = view[view["Category"].astype(str).str.contains(q, case=False, na=False)]

    if sort_by not in {"Category", "Items", "Total Attributes", "Total Formats"}:
        sort_by = "Items"
    view = view.sort_values(by=sort_by, ascending=(order == "asc")).reset_index(drop=True)

    return JSONResponse(
        {
            "ready": True,
            "all_category_names": all_names,
            "rows": _attach_category_paths(view.to_dict(orient="records")),
        }
    )


async def api_category_detail(request: Request) -> JSONResponse:
    data = _get_explorer_data()
    if data is None:
        return JSONResponse({"ready": False}, status_code=404)

    df_all, df_cat, _, _ = data
    category = request.query_params.get("category", "")
    if not category:
        return JSONResponse({"ready": False, "message": "Missing category"}, status_code=400)

    filter_attrs = [a.strip() for a in request.query_params.getlist("attr") if a.strip()]
    op = request.query_params.get("op", "AND").upper().replace("_", " ").strip()
    only_missing = request.query_params.get("missing", "").strip().lower() in {"1", "true", "yes", "on"}
    prod_q = request.query_params.get("q", "").strip()
    limit = max(1, int(request.query_params.get("limit", "10")))

    cat_formats = df_cat[(df_cat["Category"] == category) & (df_cat["Format Type"] == "Approved")].copy() if "Format Type" in df_cat.columns else df_cat[df_cat["Category"] == category].copy()
    cat_prods = df_all[df_all["Category"] == category].copy()

    # All unique attributes used in this category
    unique_attrs: List[str] = []
    seen = set()
    for attr_str in cat_formats["Attributes"]:
        for part in str(attr_str).split(","):
            p = part.strip()
            if p and p not in seen:
                seen.add(p)
                unique_attrs.append(p)

    # Filter formats by multi-attribute AND / OR
    if filter_attrs:
        sel_set = set(filter_attrs)

        def _match(attr_csv: str) -> bool:
            rset = {x.strip() for x in str(attr_csv).split(",") if x.strip()}
            return sel_set.issubset(rset) if op == "AND" else bool(sel_set & rset)

        cat_formats = cat_formats[cat_formats["Attributes"].apply(_match)]

    fmt_cols = [
        c
        for c in [
            "Format ID",
            "Match Pattern Items",
            "Match Pattern Percentage",
            "Attribute Used Count",
            "Attributes",
            "Sequence",
            "Product Name",
        ]
        if c in cat_formats.columns
    ]

    # Filter products by search bar
    if only_missing:
        cat_prods = cat_prods[cat_prods["_has_missing"]]

    if prod_q:
        mask = (
            cat_prods["Product Name"].astype(str).str.contains(prod_q, case=False, na=False)
            | cat_prods["WebID"].astype(str).str.contains(prod_q, case=False, na=False)
            | cat_prods["Brand"].astype(str).str.contains(prod_q, case=False, na=False)
            | cat_prods["Format ID"].astype(str).str.contains(prod_q, case=False, na=False)
        )
        cat_prods = cat_prods[mask]

    total_prods = len(cat_prods)
    prod_cols = [c for c in ["product ID", "Product Name", "WebID", "Brand", "Format ID", "Attributes", "Data"] if c in cat_prods.columns]
    prods_slice = cat_prods[prod_cols].head(limit).to_dict(orient="records")

    return JSONResponse(
        {
            "ready": True,
            "category": category,
            "attributes": unique_attrs,
            "formats": cat_formats[fmt_cols].to_dict(orient="records"),
            "products": prods_slice,
            "total_products": total_prods,
            "showing_products": len(prods_slice),
        }
    )


_OP_DISPLAY_LABELS: Dict[str, str] = {
    "AND": "Contains (AND)",
    "OR": "Contains (OR)",
    "CONTAINS (OR)": "Contains (OR)",
    "EXACT": "EXACT",
    "NOT AND": "Not Contains (AND)",
    "NOT CONTAINS (AND)": "Not Contains (AND)",
    "NOT OR": "Not Contains (OR)",
    "NOT CONTAINS (OR)": "Not Contains (OR)",
}


def _parse_tri_filter_mode(raw: str) -> str:
    """Parse 3-state filter param (`all` | `only` | `none`), keeping `1`/`true` compatible with `only`."""
    val = str(raw or "").strip().lower()
    if val in {"only", "1", "true", "yes", "on"}:
        return "only"
    if val in {"none", "0", "false", "no", "exclude"}:
        return "none"
    return "all"


def _compute_explorer_filtered_data(query_params: Any) -> Optional[Dict[str, Any]]:
    """Shared filtering pipeline used by both `/api/explorer-view` and `/api/export-products`."""
    res = _get_explorer_bundle()
    if res is None:
        return None

    df_all, _, _, summary_df, bundle = res

    selected_cats = [c for c in query_params.getlist("category") if c]
    selected_attrs = [a.strip() for a in query_params.getlist("attr") if a.strip()]
    selected_format_ids = [f.strip() for f in query_params.getlist("format_id") if f.strip()]
    op = query_params.get("op", "AND").upper().replace("_", " ").strip()
    fmt_mode = query_params.get("fmt_mode", "present").strip().lower()
    if fmt_mode not in {"present", "contains_missing", "missing"}:
        fmt_mode = "present"
    fmt_seq = query_params.get("fmt_seq", "0").strip().lower() in {"1", "true", "yes"}
    missing_mode = _parse_tri_filter_mode(query_params.get("missing", ""))
    unidentified_mode = _parse_tri_filter_mode(query_params.get("unidentified", ""))
    matched_mode = query_params.get("matched", "").strip().lower()
    if matched_mode not in {"all", "some", "none", "custom"}:
        matched_mode = "default"
    matched_op = query_params.get("matched_op", "").strip().lower()
    if matched_op not in {"gt", "lt", "eq", "range"}:
        matched_op = "gt"

    def _parse_opt_int(raw_v: Any) -> Optional[int]:
        s_v = str(raw_v or "").strip()
        if not s_v:
            return None
        try:
            return int(s_v)
        except Exception:
            return None

    matched_val = _parse_opt_int(query_params.get("matched_val", ""))
    matched_min = _parse_opt_int(query_params.get("matched_min", ""))
    matched_max = _parse_opt_int(query_params.get("matched_max", ""))

    unmatched_op = query_params.get("unmatched_op", "").strip().lower()
    if unmatched_op not in {"gt", "lt", "eq", "range"}:
        unmatched_op = "gt"
    unmatched_val = _parse_opt_int(query_params.get("unmatched_val", ""))
    unmatched_min = _parse_opt_int(query_params.get("unmatched_min", ""))
    unmatched_max = _parse_opt_int(query_params.get("unmatched_max", ""))
    fmt_match_rules: List[Tuple[str, str]] = []
    seen_fmt_m: Set[str] = set()
    for raw_fm in query_params.getlist("fmt_match"):
        s_fm = str(raw_fm or "").strip()
        if ":" not in s_fm:
            continue
        attr_part, color_part = s_fm.rsplit(":", 1)
        a_clean = attr_part.strip()
        c_clean = color_part.strip().lower()
        if a_clean and c_clean in {"green", "red"} and a_clean.lower() not in seen_fmt_m:
            seen_fmt_m.add(a_clean.lower())
            fmt_match_rules.append((a_clean, c_clean))
    prod_q = query_params.get("q", "").strip()

    cat_view = summary_df
    all_category_names = sorted(summary_df["Category"].astype(str).unique().tolist())

    def _merge_cat_formats(cats: List[str], mode_name: str, use_seq: bool = False) -> List[Dict[str, Any]]:
        modes_key = "cat_seq_modes" if use_seq else "cat_modes"
        if len(cats) == 1:
            return list(bundle[modes_key].get(cats[0], {}).get(mode_name, []))
        merged: Dict[str, Dict[str, Any]] = {}
        for c in cats:
            for row in bundle[modes_key].get(c, {}).get(mode_name, []):
                fid = row["format_id"]
                cur = merged.get(fid)
                if cur is None:
                    merged[fid] = {
                        "format_id": fid,
                        "format_type": row["format_type"],
                        "attributes": row["attributes"],
                        "unapproved_set": set(row["unapproved_attributes"]),
                        "count": row["count"],
                    }
                else:
                    cur["count"] += row["count"]
                    cur["unapproved_set"].update(row["unapproved_attributes"])
        out = [
            {
                "format_id": v["format_id"],
                "format_type": v["format_type"],
                "attributes": v["attributes"],
                "unapproved_attributes": sort_attributes_general_order(list(v["unapproved_set"])),
                "count": v["count"],
            }
            for v in merged.values()
        ]
        out.sort(key=lambda r: (-r["count"], r["format_id"]))
        return out

    if selected_cats:
        base_formats = _merge_cat_formats(selected_cats, fmt_mode, use_seq=fmt_seq)
        approved_in_scope: Set[str] = set()
        unapproved_in_scope: Set[str] = set()
        for c in selected_cats:
            approved_in_scope.update(bundle["cat_approved_attrs"].get(c, set()))
            unapproved_in_scope.update(bundle["cat_unapproved_attrs"].get(c, set()))
        app_lower = {a.lower() for a in approved_in_scope}
        unapproved_in_scope = {u for u in unapproved_in_scope if u.lower() not in app_lower}
    else:
        glob_key = "global_seq_modes" if fmt_seq else "global_modes"
        base_formats = list(bundle[glob_key].get(fmt_mode, []))
        approved_in_scope = set(bundle["glob_approved_attrs"])
        unapproved_in_scope = set()

    total_scope_items = sum(int(f["count"]) for f in base_formats)
    total_scope_formats = len(base_formats)

    attr_fmt_counter: Dict[str, int] = {}
    attr_prod_counter: Dict[str, int] = {}
    for f in base_formats:
        parts = [p.strip() for p in str(f["attributes"]).split(",") if p.strip()]
        seen_in_fmt = set()
        for p in parts:
            if p not in seen_in_fmt:
                seen_in_fmt.add(p)
                attr_fmt_counter[p] = attr_fmt_counter.get(p, 0) + 1
                attr_prod_counter[p] = attr_prod_counter.get(p, 0) + int(f["count"])

    pos_map = _get_category_attr_positions_map(selected_cats[0]) if len(selected_cats) == 1 else {}
    approved_lower = {a.lower() for a in approved_in_scope}
    attributes_list: List[Dict[str, Any]] = [
        {
            "name": name,
            "format_count": cnt,
            "total_formats": total_scope_formats,
            "product_count": attr_prod_counter.get(name, 0),
            "is_unapproved": False,
            "position": pos_map.get(name.lower()),
        }
        for name, cnt in sorted(
            attr_fmt_counter.items(),
            key=lambda x: (-attr_prod_counter.get(x[0], 0), -x[1], x[0]),
        )
        if name.lower() in approved_lower
    ]

    if selected_cats and unapproved_in_scope:
        if fmt_mode == "present":
            red_ref_formats = _merge_cat_formats(selected_cats, "contains_missing")
            red_total_fmts = len(red_ref_formats)
            red_fmt_counter: Dict[str, int] = {}
            red_prod_counter: Dict[str, int] = {}
            for f in red_ref_formats:
                parts = [p.strip() for p in str(f["attributes"]).split(",") if p.strip()]
                seen_in_fmt = set()
                for p in parts:
                    if p not in seen_in_fmt:
                        seen_in_fmt.add(p)
                        red_fmt_counter[p] = red_fmt_counter.get(p, 0) + 1
                        red_prod_counter[p] = red_prod_counter.get(p, 0) + int(f["count"])
        else:
            red_total_fmts = total_scope_formats
            red_fmt_counter = attr_fmt_counter
            red_prod_counter = attr_prod_counter

        red_rows = [
            {
                "name": u_name,
                "format_count": red_fmt_counter.get(u_name, 0),
                "total_formats": red_total_fmts,
                "product_count": red_prod_counter.get(u_name, 0),
                "is_unapproved": True,
            }
            for u_name in unapproved_in_scope
            if (fmt_mode != "missing" or red_fmt_counter.get(u_name, 0) > 0)
        ]
        red_rows.sort(key=lambda r: (-r["product_count"], -r["format_count"], r["name"]))
        attributes_list.extend(red_rows)

    filtered_formats = base_formats
    if selected_attrs:
        sel_set = set(selected_attrs)

        def _fmt_attr_set(fmt_row: Dict[str, Any]) -> Set[str]:
            return {x.strip() for x in str(fmt_row["attributes"]).split(",") if x.strip()}

        if op in {"OR", "CONTAINS (OR)"}:
            filtered_formats = [f for f in base_formats if bool(sel_set & _fmt_attr_set(f))]
        elif op == "EXACT":
            filtered_formats = [f for f in base_formats if sel_set == _fmt_attr_set(f)]
        elif op in {"NOT OR", "NOT CONTAINS (OR)"}:
            filtered_formats = [f for f in base_formats if not (sel_set & _fmt_attr_set(f))]
        elif op in {"NOT AND", "NOT CONTAINS (AND)"}:
            filtered_formats = [f for f in base_formats if not sel_set.issubset(_fmt_attr_set(f))]
        else:
            filtered_formats = [f for f in base_formats if sel_set.issubset(_fmt_attr_set(f))]

    has_fmt_rows = False
    fmt_rows_raw = query_params.get("fmt_rows", "").strip()
    if fmt_rows_raw:
        try:
            parsed_rows = json.loads(fmt_rows_raw)
            if isinstance(parsed_rows, list):
                known_norm = {re.sub(r"[^a-z0-9]+", "", str(a["name"]).lower()) for a in attributes_list if a.get("name")}
                active_rows = []
                for r in parsed_rows:
                    if not isinstance(r, dict):
                        continue
                    r_op = str(r.get("op") or "AND").upper().strip()
                    r_attrs = [re.sub(r"[^a-z0-9]+", "", str(x).lower()) for x in (r.get("attrs") or []) if str(x).strip()]
                    r_text = str(r.get("text") or "").strip()
                    if r_text:
                        for part in r_text.split(","):
                            pn = re.sub(r"[^a-z0-9]+", "", part.strip().lower())
                            if pn:
                                r_attrs.append(pn)
                    r_attrs = [x for x in r_attrs if x]
                    if r_attrs:
                        active_rows.append((r_op, r_attrs))

                if active_rows:
                    has_fmt_rows = True

                    def _row_matches_fmt(fmt_row: Dict[str, Any]) -> bool:
                        f_list = [re.sub(r"[^a-z0-9]+", "", x.strip().lower()) for x in str(fmt_row["attributes"]).split(",") if x.strip()]
                        f_set = set(f_list)
                        for r_op, r_norms in active_rows:
                            def _match_term(t: str) -> bool:
                                if t in f_set:
                                    return True
                                if t not in known_norm:
                                    return any(t in a for a in f_set)
                                return False

                            if r_op == "AND":
                                if not all(_match_term(t) for t in r_norms):
                                    return False
                            elif r_op == "OR":
                                if not any(_match_term(t) for t in r_norms):
                                    return False
                            elif r_op == "EXACT":
                                if fmt_seq:
                                    if len(f_list) != len(r_norms):
                                        return False
                                    for a_f, t_r in zip(f_list, r_norms):
                                        if not (a_f == t_r or (t_r not in known_norm and t_r in a_f)):
                                            return False
                                else:
                                    if len(f_set) != len(set(r_norms)) or not all(_match_term(t) for t in r_norms):
                                        return False
                            elif r_op == "NOT AND":
                                if all(_match_term(t) for t in r_norms):
                                    return False
                            elif r_op == "NOT OR":
                                if any(_match_term(t) for t in r_norms):
                                    return False
                        return True

                    filtered_formats = [f for f in filtered_formats if _row_matches_fmt(f)]
        except Exception:
            pass

    format_rows = [
        {
            "format_id": f["format_id"],
            "format_type": f["format_type"],
            "attributes": f["attributes"],
            "unapproved_attributes": f["unapproved_attributes"],
            "count": int(f["count"]),
            "total": total_scope_items,
        }
        for f in filtered_formats
    ]

    prod_mask = pd.Series(True, index=df_all.index)
    if selected_cats:
        prod_mask &= df_all["Category"].isin(selected_cats)

    if fmt_mode == "missing":
        prod_mask &= df_all["_has_missing"]
        fid_col = "_seq_miss_fid" if fmt_seq else "Missing Format ID"
        scope_total_products = (
            bundle["glob_missing_count"]
            if not selected_cats
            else sum(bundle["cat_missing_count"].get(c, 0) for c in selected_cats)
        )
    elif fmt_mode == "contains_missing":
        fid_col = "_seq_effective_fid" if fmt_seq else "_effective_fid"
        scope_total_products = (
            len(df_all)
            if not selected_cats
            else int(summary_df.loc[summary_df["Category"].isin(selected_cats), "Items"].sum())
        )
    else:
        fid_col = "_seq_present_fid" if fmt_seq else "Format ID"
        scope_total_products = (
            len(df_all)
            if not selected_cats
            else int(summary_df.loc[summary_df["Category"].isin(selected_cats), "Items"].sum())
        )

    if selected_format_ids:
        prod_mask &= df_all[fid_col].isin(selected_format_ids)
    elif selected_attrs or has_fmt_rows:
        allowed_fids = {f["format_id"] for f in filtered_formats}
        prod_mask &= df_all[fid_col].isin(allowed_fids)

    if fmt_match_rules:
        n_rows = len(df_all)
        green_map = bundle.get("attr_green_pos") or {}
        red_map = bundle.get("attr_red_pos") or {}
        for attr_name, color_val in fmt_match_rules:
            pos_arr = green_map.get(attr_name.lower()) if color_val == "green" else red_map.get(attr_name.lower())
            m_arr = np.zeros(n_rows, dtype=bool)
            if pos_arr is not None and len(pos_arr) > 0:
                m_arr[pos_arr] = True
            prod_mask &= m_arr

    scope_df = df_all[prod_mask]

    if prod_q:
        q_mask = (
            scope_df["Product Name"].astype(str).str.contains(prod_q, case=False, na=False)
            | scope_df["WebID"].astype(str).str.contains(prod_q, case=False, na=False)
        )
        scope_df = scope_df[q_mask]

    m_miss = scope_df["_has_missing"]
    m_unid = scope_df["_has_unidentified"]
    m_all_m = scope_df["_all_matched"]
    m_some_m = (scope_df["_matched_count"] >= 1) & (~m_all_m)
    m_none_m = scope_df["_matched_count"] == 0

    def _num_mask(col_name: str, n_op: str, n_val: Optional[int], n_min: Optional[int], n_max: Optional[int]) -> pd.Series:
        s_col = scope_df[col_name]
        if n_op == "gt" and n_val is not None:
            return s_col > n_val
        if n_op == "lt" and n_val is not None:
            return s_col < n_val
        if n_op == "eq" and n_val is not None:
            return s_col == n_val
        if n_op == "range":
            out_m = pd.Series(True, index=scope_df.index)
            if n_min is not None:
                out_m &= s_col >= n_min
            if n_max is not None:
                out_m &= s_col <= n_max
            return out_m
        return pd.Series(True, index=scope_df.index)

    m_miss_active = m_miss if missing_mode == "only" else (~m_miss if missing_mode == "none" else pd.Series(True, index=scope_df.index))
    m_unid_active = m_unid if unidentified_mode == "only" else (~m_unid if unidentified_mode == "none" else pd.Series(True, index=scope_df.index))
    if matched_mode == "all":
        m_matched_active = m_all_m
    elif matched_mode == "some":
        m_matched_active = m_some_m
    elif matched_mode == "none":
        m_matched_active = m_none_m
    elif matched_mode == "custom":
        m_matched_active = (
            _num_mask("_matched_count", matched_op, matched_val, matched_min, matched_max)
            & _num_mask("_unmatched_count", unmatched_op, unmatched_val, unmatched_min, unmatched_max)
        )
    else:
        m_matched_active = pd.Series(True, index=scope_df.index)

    ctx_attr = m_unid_active & m_matched_active
    ctx_words = m_miss_active & m_matched_active
    ctx_matched = m_miss_active & m_unid_active

    filter_counts = {
        "attribute": {
            "all": int(ctx_attr.sum()),
            "only": int((ctx_attr & m_miss).sum()),
            "none": int((ctx_attr & (~m_miss)).sum()),
        },
        "words": {
            "all": int(ctx_words.sum()),
            "only": int((ctx_words & m_unid).sum()),
            "none": int((ctx_words & (~m_unid)).sum()),
        },
        "matched": {
            "default": int(ctx_matched.sum()),
            "all": int((ctx_matched & m_all_m).sum()),
            "some": int((ctx_matched & m_some_m).sum()),
            "none": int((ctx_matched & m_none_m).sum()),
        },
    }

    filtered_prods = scope_df[m_miss_active & m_unid_active & m_matched_active]

    return {
        "df_all": df_all,
        "cat_view": cat_view,
        "all_category_names": all_category_names,
        "attributes_list": attributes_list,
        "total_scope_formats": total_scope_formats,
        "format_rows": format_rows,
        "filtered_prods": filtered_prods,
        "scope_total_products": scope_total_products,
        "filter_counts": filter_counts,
        "filters": {
            "selected_cats": selected_cats,
            "selected_attrs": selected_attrs,
            "selected_format_ids": selected_format_ids,
            "selected_format_labels": [
                next((f["attributes"] for f in format_rows if f["format_id"] == fid), fid)
                for fid in selected_format_ids
            ],
            "op": op,
            "fmt_mode": fmt_mode,
            "missing_mode": missing_mode,
            "unidentified_mode": unidentified_mode,
            "matched_mode": matched_mode,
            "matched_op": matched_op,
            "matched_val": matched_val,
            "matched_min": matched_min,
            "matched_max": matched_max,
            "unmatched_op": unmatched_op,
            "unmatched_val": unmatched_val,
            "unmatched_min": unmatched_min,
            "unmatched_max": unmatched_max,
            "fmt_match_rules": fmt_match_rules,
            "prod_q": prod_q,
        },
    }


def _build_filter_description(filters: Dict[str, Any]) -> str:
    """Format active Explorer filter criteria (excluding category name) for the exported XLSX `Filter` column."""
    parts: List[str] = []
    if filters["selected_attrs"]:
        op_lbl = _OP_DISPLAY_LABELS.get(filters["op"], "Contains (AND)")
        parts.append(f"{op_lbl} {', '.join(filters['selected_attrs'])}")
    if filters["fmt_mode"] == "present":
        parts.append("Format Mode: Present")
    elif filters["fmt_mode"] == "missing":
        parts.append("Format Mode: Missing")
    if filters.get("selected_format_labels"):
        parts.append("Format: " + "; ".join(filters["selected_format_labels"]))
    elif filters["selected_format_ids"]:
        parts.append("Format: " + ", ".join(filters["selected_format_ids"]))
    if filters.get("missing_mode") == "only":
        parts.append("Missing Only")
    elif filters.get("missing_mode") == "none":
        parts.append("No Missing")
    if filters.get("unidentified_mode") == "only":
        parts.append("Unidentified Only")
    elif filters.get("unidentified_mode") == "none":
        parts.append("No Unidentified")
    if filters.get("matched_mode") == "all":
        parts.append("Matched: All")
    elif filters.get("matched_mode") == "some":
        parts.append("Matched: Some")
    elif filters.get("matched_mode") == "none":
        parts.append("Matched: None")
    elif filters.get("matched_mode") == "custom":
        def _fmt_num_desc(lbl: str, op_k: Optional[str], v: Optional[int], mn: Optional[int], mx: Optional[int]) -> Optional[str]:
            if op_k == "gt" and v is not None:
                return f"{lbl}: > {v}"
            if op_k == "lt" and v is not None:
                return f"{lbl}: < {v}"
            if op_k == "eq" and v is not None:
                return f"{lbl}: = {v}"
            if op_k == "range":
                if mn is not None and mx is not None:
                    return f"{lbl}: {mn}-{mx}"
                if mn is not None:
                    return f"{lbl}: >= {mn}"
                if mx is not None:
                    return f"{lbl}: <= {mx}"
            return None

        c_m = _fmt_num_desc("Matched", filters.get("matched_op"), filters.get("matched_val"), filters.get("matched_min"), filters.get("matched_max"))
        c_u = _fmt_num_desc("Not Matched", filters.get("unmatched_op"), filters.get("unmatched_val"), filters.get("unmatched_min"), filters.get("unmatched_max"))
        if c_m:
            parts.append(c_m)
        if c_u:
            parts.append(c_u)
    if filters.get("fmt_match_rules"):
        fm_txt = ", ".join(
            f"{a} ({'Matched' if c == 'green' else 'Not Matched'})"
            for a, c in filters["fmt_match_rules"]
        )
        parts.append(f"Format Match: {fm_txt}")
    if filters["prod_q"]:
        parts.append(f"Search: {filters['prod_q']}")
    if parts:
        return " | ".join(parts)
    return "All Products" if filters["selected_cats"] else "Global (All Products)"


def _slugify_part(text: str, max_len: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", str(text or "").strip().lower()).strip("_")
    return slug[:max_len].strip("_") or "item"


def _build_export_filename(filters: Dict[str, Any], suffix: str = "") -> str:
    """Build a unique XLSX filename from category (or global), active filters, and timestamp."""
    cats = filters["selected_cats"]
    if not cats:
        cat_part = "global"
    elif len(cats) <= 2:
        cat_part = "_".join(_slugify_part(c, 28) for c in cats)
    else:
        cat_part = f"{_slugify_part(cats[0], 24)}_{_slugify_part(cats[1], 24)}_plus{len(cats) - 2}"

    filter_parts: List[str] = []
    if filters["selected_attrs"]:
        op_lbl = _OP_DISPLAY_LABELS.get(filters["op"], "Contains (AND)")
        attrs_slug = "_".join(_slugify_part(a, 24) for a in filters["selected_attrs"][:4])
        if len(filters["selected_attrs"]) > 4:
            attrs_slug += f"_plus{len(filters['selected_attrs']) - 4}"
        filter_parts.append(f"{_slugify_part(op_lbl, 24)}_{attrs_slug}")
    if filters["fmt_mode"] == "present":
        filter_parts.append("mode_present")
    elif filters["fmt_mode"] == "missing":
        filter_parts.append("mode_missing")
    if filters["selected_format_ids"]:
        filter_parts.append("fmt_" + "_".join(_slugify_part(f, 16) for f in filters["selected_format_ids"][:4]))
    if filters.get("missing_mode") == "only":
        filter_parts.append("missing_only")
    elif filters.get("missing_mode") == "none":
        filter_parts.append("no_missing")
    if filters.get("unidentified_mode") == "only":
        filter_parts.append("unidentified_only")
    elif filters.get("unidentified_mode") == "none":
        filter_parts.append("no_unidentified")
    if filters.get("matched_mode") == "all":
        filter_parts.append("matched_all")
    elif filters.get("matched_mode") == "some":
        filter_parts.append("matched_some")
    elif filters.get("matched_mode") == "none":
        filter_parts.append("matched_none")
    elif filters.get("matched_mode") == "custom":
        for prefix, op_k, v, mn, mx in (
            ("matched", filters.get("matched_op"), filters.get("matched_val"), filters.get("matched_min"), filters.get("matched_max")),
            ("unmatched", filters.get("unmatched_op"), filters.get("unmatched_val"), filters.get("unmatched_min"), filters.get("unmatched_max")),
        ):
            if op_k in {"gt", "lt", "eq"} and v is not None:
                filter_parts.append(f"{prefix}_{op_k}_{v}")
            elif op_k == "range":
                r_parts = [prefix]
                if mn is not None:
                    r_parts.append(f"min{mn}")
                if mx is not None:
                    r_parts.append(f"max{mx}")
                if len(r_parts) > 1:
                    filter_parts.append("_".join(r_parts))
    if filters.get("fmt_match_rules"):
        fm_slug = "_".join(
            f"{_slugify_part(a, 16)}_{'matched' if c == 'green' else 'not_matched'}"
            for a, c in filters["fmt_match_rules"][:3]
        )
        if len(filters["fmt_match_rules"]) > 3:
            fm_slug += f"_plus{len(filters['fmt_match_rules']) - 3}"
        filter_parts.append(f"fmtm_{fm_slug}")
    if filters["prod_q"]:
        filter_parts.append("q_" + _slugify_part(filters["prod_q"], 24))
    if suffix:
        filter_parts.append(_slugify_part(suffix, 28))

    filter_slug = "_".join(filter_parts) if filter_parts else "all_products"
    base_name = f"{cat_part}_{filter_slug}"[:110].strip("_")
    ts = time.strftime("%Y%m%d_%H%M%S")
    return f"{base_name}_{ts}.xlsx"


def _cleanup_temp_file(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
    except Exception:
        pass


async def api_explorer_view(request: Request) -> JSONResponse:
    """
    Unified 3-panel explorer endpoint supporting global/category view,
    3 format modes (`present`, `contains_missing`, `missing`),
    category-scoped unapproved red attributes, 5 operators, and product filters.
    """
    computed = _compute_explorer_filtered_data(request.query_params)
    if computed is None:
        return JSONResponse({"ready": False})

    df_all = computed["df_all"]
    filtered_prods = computed["filtered_prods"]
    limit = max(1, int(request.query_params.get("limit", "50")))

    total_matching_prods = len(filtered_prods)
    prod_cols = [
        c
        for c in [
            "product ID",
            "WebID",
            "Product Name",
            "Data",
            "other_attributes",
            "Category",
            "Brand",
            "Format ID",
            "Missing Format ID",
            "Unapproved Attributes",
            "UNIDENTIFIED",
            "1sb Data",
            "Match Map",
            "Matched Score",
            "Matched Count",
            "Matched Total",
            "All Matched",
        ]
        if c in filtered_prods.columns
    ]
    prods_slice = filtered_prods[prod_cols].head(limit).to_dict(orient="records")
    master = _get_product_master_lookup()
    missing_mode = computed["filters"]["missing_mode"]
    unidentified_mode = computed["filters"]["unidentified_mode"]
    need_unid_spans = unidentified_mode == "only"
    need_miss_spans = missing_mode == "only"

    for p in prods_slice:
        wid_val = p.get("WebID", "")
        pid_val = p.get("product ID", "")
        p["Product URL"] = _lookup_product_url(master, wid_val, pid_val) if master is not None else ""
        raw_sb = str(p.get("1sb Data") or "").strip()
        if raw_sb and raw_sb not in {"{}", "null", "None", "nan"}:
            try:
                parsed_sb = json.loads(raw_sb)
                p["Product Specs"] = parsed_sb if isinstance(parsed_sb, dict) else {}
            except Exception:
                p["Product Specs"] = _lookup_product_specs(master, wid_val, pid_val) if master is not None else {}
        else:
            p["Product Specs"] = _lookup_product_specs(master, wid_val, pid_val) if master is not None else {}
        raw_mm = str(p.get("Match Map") or "").strip()
        if raw_mm and raw_mm not in {"{}", "null", "None", "nan"}:
            try:
                parsed_mm = json.loads(raw_mm)
                p["Match Map"] = parsed_mm if isinstance(parsed_mm, dict) else {}
            except Exception:
                p["Match Map"] = {}
        else:
            p["Match Map"] = {}

        pname_raw = p.get("Product Name", "")
        disp_name = html.unescape(str(pname_raw or ""))
        u_spans: List[List[int]] = []
        m_spans: List[List[int]] = []

        if need_unid_spans or need_miss_spans:
            data_vals: List[str] = []
            other_vals: List[str] = []
            for col_k, dest in (("Data", data_vals), ("other_attributes", other_vals)):
                raw_j = str(p.get(col_k) or "").strip()
                if not raw_j or raw_j in {"{}", "null", "None", "nan"}:
                    continue
                try:
                    parsed = json.loads(raw_j)
                except Exception:
                    parsed = {}
                if isinstance(parsed, dict):
                    dest.extend(str(v) for v in parsed.values() if v is not None)

            if need_unid_spans:
                _uw, raw_u_spans, disp_name = compute_unidentified_words_and_spans(
                    pname_raw,
                    data_vals + other_vals,
                    stopwords=DEFAULT_STOPWORDS,
                )
                u_spans = [[s, e] for s, e in raw_u_spans]
            if need_miss_spans and other_vals:
                raw_m_spans, disp_name = find_value_spans_in_name(
                    pname_raw,
                    other_vals,
                    stopwords=DEFAULT_STOPWORDS,
                )
                m_spans = [[s, e] for s, e in raw_m_spans]

        p["_display_name"] = disp_name
        p["_unidentified_spans"] = u_spans
        p["_missing_spans"] = m_spans

    return JSONResponse(
        {
            "ready": True,
            "all_category_names": computed["all_category_names"],
            "categories": _attach_category_paths(computed["cat_view"].to_dict(orient="records"), master),
            "attributes": computed["attributes_list"],
            "total_scope_formats": computed["total_scope_formats"],
            "filtered_formats_count": len(computed["format_rows"]),
            "formats": computed["format_rows"],
            "global_formats": _get_explorer_global_formats(computed["filters"]["selected_cats"]),
            "products": prods_slice,
            "showing_products": len(prods_slice),
            "filtered_total_products": total_matching_prods,
            "scope_total_products": computed["scope_total_products"],
            "global_total_products": len(df_all),
            "filter_counts": computed["filter_counts"],
            "placeholder_map": _get_category_placeholder_map(),
        }
    )


def _format_missing_words(other_raw: Any) -> str:
    """Extract comma-separated missing attribute values from an other_attributes JSON string or dict."""
    if not other_raw:
        return ""
    if isinstance(other_raw, dict):
        obj = other_raw
    else:
        try:
            obj = json.loads(str(other_raw))
        except Exception:
            return ""
    if not isinstance(obj, dict) or not obj:
        return ""
    words: List[str] = []
    seen: Set[str] = set()
    for val in obj.values():
        items = val if isinstance(val, list) else str(val or "").split(",")
        for item in items:
            w = str(item).strip()
            if w and w.lower() not in seen:
                seen.add(w.lower())
                words.append(w)
    return ", ".join(words)


async def api_export_products(request: Request) -> FileResponse | JSONResponse:
    """Export all currently filtered Explorer products to a styled XLSX file with enabled_products fields, Data JSON, and Filter info."""
    computed = _compute_explorer_filtered_data(request.query_params)
    if computed is None:
        return JSONResponse({"ok": False, "error": "No processed output found yet."}, status_code=404)

    filtered_prods = computed["filtered_prods"]
    filters = computed["filters"]
    filter_desc = _build_filter_description(filters)
    export_filename = _build_export_filename(filters)

    master = _get_product_master_lookup()
    if master is not None and master["headers"]:
        raw_master_headers = list(master["headers"])
        valid_master_indices = [
            i for i, h in enumerate(raw_master_headers)
            if h and not str(h).strip().startswith("Column_")
        ]
        master_headers = [raw_master_headers[i] for i in valid_master_indices]
        by_webid = master["by_webid"]
        by_pid = master["by_pid"]
    else:
        master_headers = ["PRODUCT ID", "PRODUCT NAME", "PRODUCT CATEGORY", "BRAND", "WEB ID"]
        valid_master_indices = list(range(len(master_headers)))
        by_webid = {}
        by_pid = {}

    extra_headers = [
        "Format ID",
        "Missing Format ID",
        "Data",
        "other_attributes",
        "Missing Word",
        "1sb Data",
        "Matched Score",
        "All Matched",
        "Filter",
    ]
    all_headers = master_headers + [h for h in extra_headers if h not in master_headers]

    fd, tmp_name = tempfile.mkstemp(prefix="explorer_export_", suffix=".xlsx")
    os.close(fd)
    tmp_path = Path(tmp_name)

    try:
        wb = openpyxl.Workbook(write_only=True)
        ws = wb.create_sheet(title="Filtered Products")
        header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF")
        header_align = Alignment(horizontal="left", vertical="center")

        header_cells = []
        for h in all_headers:
            cell = WriteOnlyCell(ws, value=h)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = header_align
            header_cells.append(cell)
        ws.append(header_cells)

        pids = filtered_prods["product ID"].tolist() if "product ID" in filtered_prods.columns else [""] * len(filtered_prods)
        wids = filtered_prods["WebID"].tolist() if "WebID" in filtered_prods.columns else [""] * len(filtered_prods)
        pnames = filtered_prods["Product Name"].tolist() if "Product Name" in filtered_prods.columns else [""] * len(filtered_prods)
        pcats = filtered_prods["Category"].tolist() if "Category" in filtered_prods.columns else [""] * len(filtered_prods)
        pbrands = filtered_prods["Brand"].tolist() if "Brand" in filtered_prods.columns else [""] * len(filtered_prods)
        fids = filtered_prods["Format ID"].tolist() if "Format ID" in filtered_prods.columns else [""] * len(filtered_prods)
        mfids = filtered_prods["Missing Format ID"].tolist() if "Missing Format ID" in filtered_prods.columns else [""] * len(filtered_prods)
        pdata = filtered_prods["Data"].tolist() if "Data" in filtered_prods.columns else ["{}"] * len(filtered_prods)
        pother = filtered_prods["other_attributes"].tolist() if "other_attributes" in filtered_prods.columns else ["{}"] * len(filtered_prods)
        psb = filtered_prods["1sb Data"].tolist() if "1sb Data" in filtered_prods.columns else ["{}"] * len(filtered_prods)
        pmscore = filtered_prods["Matched Score"].tolist() if "Matched Score" in filtered_prods.columns else [""] * len(filtered_prods)
        pallm = filtered_prods["All Matched"].tolist() if "All Matched" in filtered_prods.columns else ["0"] * len(filtered_prods)

        has_master = master is not None and bool(master["headers"])
        for pid, wid, pname, pcat, pbrand, fid, mfid, data_j, other_j, sb_j, mscore, allm in zip(
            pids, wids, pnames, pcats, pbrands, fids, mfids, pdata, pother, psb, pmscore, pallm
        ):
            wid_s = str(wid or "").strip()
            pid_s = str(pid or "").strip()
            m_row = by_webid.get(wid_s) or (by_pid.get(pid_s) if pid_s else None)
            if has_master and m_row is not None:
                base_vals = [_sanitize_excel_cell(m_row[i]) for i in valid_master_indices]
            elif has_master:
                fallback_map = {
                    "product id": pid_s,
                    "product name": pname,
                    "product category": pcat,
                    "brand": pbrand,
                    "web id": wid_s,
                    "webid": wid_s,
                }
                base_vals = [_sanitize_excel_cell(fallback_map.get(h.lower(), "")) for h in master_headers]
            else:
                base_vals = [
                    _sanitize_excel_cell(pid_s),
                    _sanitize_excel_cell(pname),
                    _sanitize_excel_cell(pcat),
                    _sanitize_excel_cell(pbrand),
                    _sanitize_excel_cell(wid_s),
                ]

            extra_map = {
                "Format ID": _sanitize_excel_cell(fid),
                "Missing Format ID": _sanitize_excel_cell(mfid),
                "Data": _sanitize_excel_cell(data_j or "{}"),
                "other_attributes": _sanitize_excel_cell(other_j or "{}"),
                "Missing Word": _sanitize_excel_cell(_format_missing_words(other_j)),
                "1sb Data": _sanitize_excel_cell(sb_j or "{}"),
                "Matched Score": _sanitize_excel_cell(mscore),
                "All Matched": _sanitize_excel_cell("Yes" if str(allm).strip() == "1" else "No"),
                "Filter": filter_desc,
            }
            extra_vals = [extra_map[h] for h in extra_headers if h not in master_headers]
            ws.append(base_vals + extra_vals)

        wb.save(tmp_path)
    except Exception:
        _cleanup_temp_file(tmp_path)
        raise

    return FileResponse(
        path=str(tmp_path),
        filename=export_filename,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        background=BackgroundTask(_cleanup_temp_file, tmp_path),
    )


async def api_export_unidentified(request: Request) -> FileResponse | JSONResponse:
    """Export unique unidentified words (not associated with any attribute) across currently filtered Explorer products."""
    computed = _compute_explorer_filtered_data(request.query_params)
    if computed is None:
        return JSONResponse({"ok": False, "error": "No processed output found yet."}, status_code=404)

    filtered_prods = computed["filtered_prods"]
    filters = computed["filters"]
    filter_desc = _build_filter_description(filters)
    export_filename = _build_export_filename(filters, suffix="unidentified_words")

    word_counts: Dict[str, int] = {}
    word_display: Dict[str, str] = {}
    unid_col = filtered_prods["UNIDENTIFIED"].tolist() if "UNIDENTIFIED" in filtered_prods.columns else []
    for raw_u in unid_col:
        s_u = str(raw_u or "").strip()
        if not s_u:
            continue
        seen_in_row: Set[str] = set()
        for part in s_u.split(","):
            w = part.strip()
            if not w:
                continue
            low = w.lower()
            if low not in seen_in_row:
                seen_in_row.add(low)
                word_counts[low] = word_counts.get(low, 0) + 1
                word_display.setdefault(low, w)

    sorted_words = sorted(word_counts.keys(), key=lambda k: (-word_counts[k], word_display[k].lower()))

    fd, tmp_name = tempfile.mkstemp(prefix="unidentified_export_", suffix=".xlsx")
    os.close(fd)
    tmp_path = Path(tmp_name)

    try:
        wb = openpyxl.Workbook(write_only=True)
        ws = wb.create_sheet(title="Unidentified Words")
        header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF")
        header_align = Alignment(horizontal="left", vertical="center")

        headers = ["Unidentified Word", "Product Count", "Filter"]
        header_cells = []
        for h in headers:
            cell = WriteOnlyCell(ws, value=h)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = header_align
            header_cells.append(cell)
        ws.append(header_cells)

        for low in sorted_words:
            ws.append([_sanitize_excel_cell(word_display[low]), int(word_counts[low]), filter_desc])

        wb.save(tmp_path)
    except Exception:
        _cleanup_temp_file(tmp_path)
        raise

    return FileResponse(
        path=str(tmp_path),
        filename=export_filename,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        background=BackgroundTask(_cleanup_temp_file, tmp_path),
    )


async def api_product_detail(request: Request) -> JSONResponse:
    """
    Inspect a single clicked product and return options that exist in the product name & attribute-option
    dictionary but were filtered out by the category's 1sb-category_attributes mapping.
    """
    web_id = request.query_params.get("web_id", "").strip()
    product_name = request.query_params.get("product_name", "").strip()
    category = request.query_params.get("category", "").strip()
    brand = request.query_params.get("brand", "").strip()

    if not product_name:
        return JSONResponse({"ok": True, "filtered_out": {}})

    # Fast path: use precomputed `other_attributes` column from all_products_extraction.csv when available
    explorer_data = _get_explorer_data()
    if explorer_data is not None:
        df_all = explorer_data[0]
        if "other_attributes" in df_all.columns:
            match_rows = df_all[(df_all["WebID"] == web_id) & (df_all["Product Name"] == product_name)] if web_id else df_all[df_all["Product Name"] == product_name]
            if not match_rows.empty:
                raw_other = str(match_rows.iloc[0]["other_attributes"] or "{}")
                try:
                    parsed_other = json.loads(raw_other)
                    if isinstance(parsed_other, dict):
                        return JSONResponse({"ok": True, "filtered_out": parsed_other})
                except Exception:
                    pass

    matcher = _get_detail_matcher()
    if matcher is None:
        return JSONResponse({"ok": True, "filtered_out": {}, "source_missing": True})

    extractor: ProductAttributeExtractor = matcher["extractor"]
    cat_id_map: Dict[str, Set[str]] = matcher["cat_id_map"]
    cat_path_map: Dict[str, Set[str]] = matcher["cat_path_map"]
    cat_leaf_map: Dict[str, Set[str]] = matcher["cat_leaf_map"]
    cat_id_pcts: Dict[str, Dict[str, float]] = matcher["cat_id_pcts"]
    cat_path_pcts: Dict[str, Dict[str, float]] = matcher["cat_path_pcts"]
    cat_leaf_pcts: Dict[str, Dict[str, float]] = matcher["cat_leaf_pcts"]
    cat_id_singles: Dict[str, Set[str]] = matcher.get("cat_id_singles") or {}
    cat_path_singles: Dict[str, Set[str]] = matcher.get("cat_path_singles") or {}
    cat_leaf_singles: Dict[str, Set[str]] = matcher.get("cat_leaf_singles") or {}
    cat_id_tol: Dict[str, Set[str]] = matcher.get("cat_id_tol") or {}
    cat_path_tol: Dict[str, Set[str]] = matcher.get("cat_path_tol") or {}
    cat_leaf_tol: Dict[str, Set[str]] = matcher.get("cat_leaf_tol") or {}
    webid_meta: Dict[str, Tuple[str, str]] = matcher["webid_meta"]

    cid_s, path_s = webid_meta.get(web_id, ("", ""))
    cat_s = category.lower()

    allowed_ids, allowed_pcts, single_ids, scope_key = resolve_category_scope(
        cid_s, path_s, cat_s,
        cat_id_map, cat_path_map, cat_leaf_map,
        cat_id_pcts, cat_path_pcts, cat_leaf_pcts,
        cat_id_singles, cat_path_singles, cat_leaf_singles,
    )
    tol_ids = resolve_category_tolerate_ids(cid_s, path_s, cat_s, cat_id_tol, cat_path_tol, cat_leaf_tol)
    row_specs = _lookup_product_specs(matcher.get("master") or _get_product_master_lookup(), web_id)
    row_specs_low = {k.strip().lower(): v for k, v in row_specs.items()} if row_specs else None

    res_scoped = extractor.extract(
        product_name,
        ref_brand=brand,
        ref_category=category,
        allowed_attr_ids=allowed_ids,
        attr_priority_pcts=allowed_pcts,
        scope_key=scope_key,
        single_value_attr_ids=single_ids,
        ref_specs=row_specs_low,
        tolerate_attr_ids=tol_ids,
    )
    filtered_out = res_scoped.other_attributes_dict or {}
    return JSONResponse({"ok": True, "filtered_out": filtered_out})


def _iter_attribute_option_rows(attr_path: Path) -> Iterable[Tuple[Any, ...]]:
    """Stream rows from an attribute-option XLSX/CSV file with minimal memory overhead."""
    suffix = attr_path.suffix.lower()
    if suffix in {".xlsx", ".xls"}:
        wb = openpyxl.load_workbook(attr_path, read_only=True, data_only=True)
        try:
            ws = wb.active
            for row in ws.iter_rows(values_only=True):
                yield row
        finally:
            wb.close()
        return

    for enc in ("utf-8-sig", "latin-1"):
        try:
            with attr_path.open("r", encoding=enc, newline="") as f:
                reader = csv.reader(f)
                for row in reader:
                    yield tuple(row)
            return
        except UnicodeDecodeError:
            continue


def _add_option_synonyms(target: Dict[str, Dict[str, List[str]]], key: str, opt_val: str, syn_terms: List[str]) -> None:
    """Record unique synonym terms in insertion order for a given attribute key and option."""
    if not syn_terms:
        return
    opt_map = target.setdefault(key, {})
    existing = opt_map.setdefault(opt_val, [])
    seen_low = {s.lower() for s in existing}
    for term in syn_terms:
        low = term.lower()
        if low not in seen_low:
            seen_low.add(low)
            existing.append(term)


def _build_attribute_options_index(attr_path: Path) -> Dict[str, Any]:
    """Single-pass streaming scan to group unique sorted options and their synonyms by attribute label & code."""
    rows_iter = iter(_iter_attribute_option_rows(attr_path))
    header = next(rows_iter, None)
    if not header:
        return {"by_label": {}, "by_code": {}, "syn_by_label": {}, "syn_by_code": {}}

    hdr_lower = {str(h).strip().lower(): idx for idx, h in enumerate(header) if h is not None}

    def _pick_idx(candidates: List[str]) -> Optional[int]:
        for cand in candidates:
            if cand in hdr_lower:
                return hdr_lower[cand]
        return None

    id_idx = _pick_idx(["attribute_id", "attribute id", "attr_id", "id"])
    code_idx = _pick_idx(ATTR_CODE_CANDIDATES)
    label_idx = _pick_idx(ATTR_LABEL_CANDIDATES)
    opt_idx = _pick_idx(ATTR_OPTION_CANDIDATES)
    syn_idx = _pick_idx(ATTR_SYNONYM_CANDIDATES)
    if opt_idx is None:
        opt_idx = len(header) - 1
    if label_idx is None:
        label_idx = code_idx if code_idx is not None else 0

    sets_by_label: Dict[str, Set[str]] = {}
    sets_by_code: Dict[str, Set[str]] = {}
    syn_by_label: Dict[str, Dict[str, List[str]]] = {}
    syn_by_code: Dict[str, Dict[str, List[str]]] = {}
    code_to_label: Dict[str, str] = {}
    id_to_label: Dict[str, str] = {}
    canon_by_label: Dict[str, Dict[str, str]] = {}

    for row in rows_iter:
        if not row:
            continue
        if (
            id_idx is not None
            and label_idx is not None
            and id_idx < len(row)
            and label_idx < len(row)
            and row[id_idx] is not None
            and row[label_idx] is not None
        ):
            raw_id = str(row[id_idx]).strip()
            if raw_id.endswith(".0"):
                raw_id = raw_id[:-2]
            l_val = str(row[label_idx]).strip()
            if raw_id and raw_id.lower() != "nan" and l_val and l_val.lower() != "nan":
                id_to_label.setdefault(raw_id, l_val)
        if (
            code_idx is not None
            and label_idx is not None
            and code_idx < len(row)
            and label_idx < len(row)
            and row[code_idx] is not None
            and row[label_idx] is not None
        ):
            c_key = str(row[code_idx]).strip().lower()
            l_val = str(row[label_idx]).strip()
            if c_key and c_key != "nan" and l_val and l_val.lower() != "nan":
                code_to_label.setdefault(c_key, l_val)
        if opt_idx >= len(row):
            continue
        raw_opt = row[opt_idx]
        if raw_opt is None:
            continue
        opt_val = str(raw_opt).strip()
        if not opt_val or opt_val.lower() == "nan":
            continue

        syn_terms: List[str] = []
        if syn_idx is not None and syn_idx < len(row) and row[syn_idx] is not None:
            syn_terms = _parse_synonyms(str(row[syn_idx]))

        if label_idx is not None and label_idx < len(row) and row[label_idx] is not None:
            lbl_key = str(row[label_idx]).strip().lower()
            if lbl_key and lbl_key != "nan":
                sets_by_label.setdefault(lbl_key, set()).add(opt_val)
                cmap = canon_by_label.setdefault(lbl_key, {})
                opt_low = opt_val.lower()
                opt_ck = _canon_norm_key(opt_val)
                cmap.setdefault(opt_low, opt_low)
                if opt_ck:
                    cmap.setdefault(opt_ck, opt_ck)
                if syn_terms:
                    _add_option_synonyms(syn_by_label, lbl_key, opt_val, syn_terms)
                    for st in syn_terms:
                        st_low = str(st or "").strip().lower()
                        if st_low and st_low != "nan":
                            cmap.setdefault(st_low, opt_low)
                            st_ck = _canon_norm_key(st)
                            if st_ck:
                                cmap.setdefault(st_ck, opt_ck or opt_low)

        if code_idx is not None and code_idx < len(row) and row[code_idx] is not None:
            code_key = str(row[code_idx]).strip().lower()
            if code_key and code_key != "nan":
                sets_by_code.setdefault(code_key, set()).add(opt_val)
                if syn_terms:
                    _add_option_synonyms(syn_by_code, code_key, opt_val, syn_terms)

    by_label = {k: sorted(v, key=lambda s: (s.lower(), s)) for k, v in sets_by_label.items()}
    by_code = {k: sorted(v, key=lambda s: (s.lower(), s)) for k, v in sets_by_code.items()}
    return {
        "by_label": by_label,
        "by_code": by_code,
        "syn_by_label": syn_by_label,
        "syn_by_code": syn_by_code,
        "code_to_label": code_to_label,
        "id_to_label": id_to_label,
        "canon_by_label": canon_by_label,
    }


def _get_attribute_options_index() -> Optional[Dict[str, Any]]:
    """Return cached attribute->options index, using in-memory and disk JSON caches."""
    attr_path, _, _ = _find_detail_source_files()
    if attr_path is None or not attr_path.exists():
        return None

    mtime_key = (str(attr_path), attr_path.stat().st_mtime)
    with _ATTR_OPT_LOCK:
        if _ATTR_OPTIONS_CACHE["mtime_key"] == mtime_key and _ATTR_OPTIONS_CACHE["index"] is not None:
            return _ATTR_OPTIONS_CACHE["index"]

        # Fast disk cache hit across server restarts
        if _ATTR_OPTIONS_CACHE_FILE.exists():
            try:
                cached = json.loads(_ATTR_OPTIONS_CACHE_FILE.read_text(encoding="utf-8"))
                if (
                    cached.get("source_path") == mtime_key[0]
                    and cached.get("source_mtime") == mtime_key[1]
                    and cached.get("canon_v") == 2
                    and isinstance(cached.get("by_label"), dict)
                    and isinstance(cached.get("by_code"), dict)
                    and isinstance(cached.get("syn_by_label"), dict)
                    and isinstance(cached.get("syn_by_code"), dict)
                    and isinstance(cached.get("code_to_label"), dict)
                    and isinstance(cached.get("id_to_label"), dict)
                    and isinstance(cached.get("canon_by_label"), dict)
                ):
                    idx = {
                        "by_label": cached["by_label"],
                        "by_code": cached["by_code"],
                        "syn_by_label": cached["syn_by_label"],
                        "syn_by_code": cached["syn_by_code"],
                        "code_to_label": cached["code_to_label"],
                        "id_to_label": cached["id_to_label"],
                        "canon_by_label": cached["canon_by_label"],
                    }
                    _ATTR_OPTIONS_CACHE["mtime_key"] = mtime_key
                    _ATTR_OPTIONS_CACHE["index"] = idx
                    return idx
            except Exception:
                pass

        idx = _build_attribute_options_index(attr_path)
        _ATTR_OPTIONS_CACHE["mtime_key"] = mtime_key
        _ATTR_OPTIONS_CACHE["index"] = idx

        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            tmp = _ATTR_OPTIONS_CACHE_FILE.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(
                    {
                        "source_path": mtime_key[0],
                        "source_mtime": mtime_key[1],
                        "canon_v": 2,
                        "by_label": idx["by_label"],
                        "by_code": idx["by_code"],
                        "syn_by_label": idx["syn_by_label"],
                        "syn_by_code": idx["syn_by_code"],
                        "code_to_label": idx["code_to_label"],
                        "id_to_label": idx["id_to_label"],
                        "canon_by_label": idx["canon_by_label"],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            tmp.replace(_ATTR_OPTIONS_CACHE_FILE)
        except Exception:
            pass

        return idx


def _resolve_options_for_attr(idx: Dict[str, Any], attr_name: str) -> List[str]:
    """Resolve sorted option list for an attribute label/code from the cached index."""
    key = attr_name.lower()
    by_label = idx["by_label"]
    by_code = idx["by_code"]

    options = by_label.get(key)
    if options is None:
        mapped_lbl = APPROVED_ATTR_TO_EXTRACTED_LABEL.get(key, "").lower()
        if mapped_lbl:
            options = by_label.get(mapped_lbl)
    if options is None:
        options = by_code.get(key, [])
    return options


def _resolve_synonyms_for_attr(idx: Dict[str, Any], attr_name: str) -> Dict[str, List[str]]:
    """Resolve option -> synonyms mapping for an attribute label/code from the cached index."""
    key = attr_name.lower()
    syn_by_label = idx.get("syn_by_label", {})
    syn_by_code = idx.get("syn_by_code", {})
    by_label = idx.get("by_label", {})

    if key in by_label:
        return syn_by_label.get(key, {})
    mapped_lbl = APPROVED_ATTR_TO_EXTRACTED_LABEL.get(key, "").lower()
    if mapped_lbl and mapped_lbl in by_label:
        return syn_by_label.get(mapped_lbl, {})
    return syn_by_code.get(key, {})


async def api_attribute_options(request: Request) -> JSONResponse:
    """Return all unique sorted options (and any option synonyms) from attribute-option.xlsx for a single attribute."""
    attr_name = request.query_params.get("attr", "").strip()
    if not attr_name:
        return JSONResponse({"ok": True, "attribute": "", "count": 0, "options": [], "synonyms": {}, "used_options": []})

    idx = _get_attribute_options_index()
    if idx is None:
        return JSONResponse(
            {"ok": True, "attribute": attr_name, "count": 0, "options": [], "synonyms": {}, "used_options": [], "source_missing": True}
        )

    options = _resolve_options_for_attr(idx, attr_name)
    synonyms = _resolve_synonyms_for_attr(idx, attr_name)

    # Compute which options are actually used in extracted products (including via synonyms)
    used_options: List[str] = []
    cats_param = request.query_params.get("categories", "").strip()
    cat_filter = {c.strip() for c in cats_param.split(",") if c.strip()} if cats_param else set()
    try:
        bundle = _get_explorer_bundle()
        df_all = bundle[0] if bundle else None
    except Exception:
        df_all = None

    if df_all is not None and not df_all.empty and options:
        if cat_filter and "Category" in df_all.columns:
            df_sub = df_all[df_all["Category"].astype(str).isin(cat_filter)]
        else:
            df_sub = df_all

        target_keys = {attr_name.lower()}
        mapped_lbl = APPROVED_ATTR_TO_EXTRACTED_LABEL.get(attr_name.lower())
        if mapped_lbl:
            target_keys.add(mapped_lbl.lower())

        used_vals_low: Set[str] = set()
        used_vals_norm: Set[str] = set()

        def _record_used_val(val_raw: Any) -> None:
            s = str(val_raw or "").strip()
            if not s or s in {"-", "nan", "None"}:
                return
            parts = [s]
            if "," in s or "/" in s:
                parts.extend([p.strip() for p in re.split(r"[,/]", s) if p.strip()])
            for p in parts:
                pl = p.lower()
                used_vals_low.add(pl)
                pn = re.sub(r"[^a-z0-9]+", "", pl)
                if pn:
                    used_vals_norm.add(pn)

        for col_name in ("Data", "other_attributes"):
            if col_name not in df_sub.columns:
                continue
            for raw_json in df_sub[col_name].tolist():
                s_j = str(raw_json or "").strip()
                if not s_j or s_j in {"{}", "null", "None", "nan"}:
                    continue
                try:
                    obj = json.loads(s_j)
                except Exception:
                    continue
                if not isinstance(obj, dict):
                    continue
                for k, v in obj.items():
                    if str(k).strip().lower() in target_keys:
                        _record_used_val(v)

        for opt in options:
            opt_l = opt.lower()
            opt_n = re.sub(r"[^a-z0-9]+", "", opt_l)
            is_used = (opt_l in used_vals_low) or (opt_n and opt_n in used_vals_norm)
            if not is_used:
                for syn in synonyms.get(opt, ()):
                    syn_l = str(syn).strip().lower()
                    syn_n = re.sub(r"[^a-z0-9]+", "", syn_l)
                    if (syn_l in used_vals_low) or (syn_n and syn_n in used_vals_norm):
                        is_used = True
                        break
            if is_used:
                used_options.append(opt)

    return JSONResponse(
        {
            "ok": True,
            "attribute": attr_name,
            "count": len(options),
            "options": options,
            "synonyms": synonyms,
            "used_options": used_options,
        }
    )


async def api_attribute_option_search(request: Request) -> JSONResponse:
    """Search options (and synonyms) across attributes in attribute-option.xlsx and return matching attributes + counts."""
    raw_q = request.query_params.get("q", "").strip()
    q_low = raw_q.lower()
    if not q_low:
        return JSONResponse({"ok": True, "q": "", "counts": {}, "matches": {}, "synonyms": {}})

    idx = _get_attribute_options_index()
    if idx is None:
        return JSONResponse(
            {"ok": True, "q": raw_q, "counts": {}, "matches": {}, "synonyms": {}, "source_missing": True}
        )

    counts: Dict[str, int] = {}
    matches: Dict[str, List[str]] = {}
    syn_matches: Dict[str, Dict[str, List[str]]] = {}
    by_label = idx["by_label"]
    by_code = idx["by_code"]
    syn_by_label = idx.get("syn_by_label", {})
    syn_by_code = idx.get("syn_by_code", {})

    def _collect_matches(opts: List[str], syn_map: Dict[str, List[str]]) -> Tuple[List[str], Dict[str, List[str]]]:
        matched_opts = [
            opt
            for opt in opts
            if q_low in opt.lower() or any(q_low in s.lower() for s in syn_map.get(opt, ()))
        ]
        sliced = matched_opts[:200]
        sliced_syns = {opt: syn_map[opt] for opt in sliced if opt in syn_map}
        return matched_opts, sliced_syns

    for lbl_key, opts in by_label.items():
        syn_map = syn_by_label.get(lbl_key, {})
        matched, sliced_syns = _collect_matches(opts, syn_map)
        if matched:
            counts[lbl_key] = len(matched)
            matches[lbl_key] = matched[:200]
            if sliced_syns:
                syn_matches[lbl_key] = sliced_syns

    for approved_key, extracted_lbl in APPROVED_ATTR_TO_EXTRACTED_LABEL.items():
        ex_low = extracted_lbl.lower()
        if ex_low in counts and approved_key not in counts:
            counts[approved_key] = counts[ex_low]
            matches[approved_key] = matches[ex_low]
            if ex_low in syn_matches:
                syn_matches[approved_key] = syn_matches[ex_low]

    for code_key, opts in by_code.items():
        if code_key not in counts:
            syn_map = syn_by_code.get(code_key, {})
            matched, sliced_syns = _collect_matches(opts, syn_map)
            if matched:
                counts[code_key] = len(matched)
                matches[code_key] = matched[:200]
                if sliced_syns:
                    syn_matches[code_key] = sliced_syns

    return JSONResponse(
        {
            "ok": True,
            "q": raw_q,
            "counts": counts,
            "matches": matches,
            "synonyms": syn_matches,
        }
    )


def _merge_synonym_lists(existing: List[str], incoming: List[str], mode: str) -> List[str]:
    """Compute deduplicated synonym terms in order for `set`, `add`, or `remove`."""
    if mode == "remove":
        drop = {x.lower() for x in incoming}
        return [s for s in existing if s.lower() not in drop]

    base = list(existing) if mode == "add" else []
    seen = {s.lower() for s in base}
    for term in incoming:
        low = term.lower()
        if low not in seen:
            seen.add(low)
            base.append(term)
    return base


def _rewrite_synonyms_in_file(
    file_path: Path,
    target_attr_keys: Set[str],
    option_val: str,
    incoming_syns: List[str],
    mode: str,
) -> Tuple[int, List[str]]:
    """Update SYNONYMS for matching (attribute, option) rows atomically in attribute-option XLSX/CSV."""
    suffix = file_path.suffix.lower()
    rows_updated = 0
    final_syns: List[str] = []

    def _find_col(hdr_lower: Dict[str, int], candidates: List[str]) -> Optional[int]:
        for cand in candidates:
            if cand in hdr_lower:
                return hdr_lower[cand]
        return None

    def _transform_rows(rows_iter: Iterable[Tuple[Any, ...]]) -> Tuple[List[str], List[List[Any]]]:
        nonlocal rows_updated, final_syns
        it = iter(rows_iter)
        hdr = next(it, None)
        if not hdr:
            raise ValueError("Attribute-option file has no header row.")
        headers = [str(h) if h is not None else "" for h in hdr]
        hdr_lower = {h.strip().lower(): idx for idx, h in enumerate(headers) if h}
        code_idx = _find_col(hdr_lower, ATTR_CODE_CANDIDATES)
        label_idx = _find_col(hdr_lower, ATTR_LABEL_CANDIDATES)
        opt_idx = _find_col(hdr_lower, ATTR_OPTION_CANDIDATES)
        syn_idx = _find_col(hdr_lower, ATTR_SYNONYM_CANDIDATES)
        if opt_idx is None:
            opt_idx = len(headers) - 1
        if label_idx is None:
            label_idx = code_idx if code_idx is not None else 0
        if syn_idx is None:
            headers.append("SYNONYMS")
            syn_idx = len(headers) - 1

        width = len(headers)
        out_rows: List[List[Any]] = []
        for row in it:
            row_list = list(row)
            if len(row_list) < width:
                row_list.extend([None] * (width - len(row_list)))
            raw_opt = row_list[opt_idx] if opt_idx < len(row_list) else None
            opt_s = "" if raw_opt is None else str(raw_opt).strip()
            lbl_s = (
                ""
                if (label_idx is None or label_idx >= len(row_list) or row_list[label_idx] is None)
                else str(row_list[label_idx]).strip().lower()
            )
            code_s = (
                ""
                if (code_idx is None or code_idx >= len(row_list) or row_list[code_idx] is None)
                else str(row_list[code_idx]).strip().lower()
            )
            if opt_s == option_val and (lbl_s in target_attr_keys or code_s in target_attr_keys):
                raw_syn = row_list[syn_idx]
                cur_syns = _parse_synonyms("" if raw_syn is None else str(raw_syn))
                updated = _merge_synonym_lists(cur_syns, incoming_syns, mode)
                syn_str = ", ".join(updated)
                row_list[syn_idx] = (syn_str if syn_str else None) if suffix in {".xlsx", ".xls"} else syn_str
                rows_updated += 1
                final_syns = updated
            out_rows.append(row_list)
        return headers, out_rows

    if suffix in {".xlsx", ".xls"}:
        src_wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        try:
            ws_in = src_wb.active
            sheet_title = ws_in.title or "in"
            headers, out_rows = _transform_rows(ws_in.iter_rows(values_only=True))
        finally:
            src_wb.close()

        if rows_updated == 0:
            return 0, []

        wb_out = openpyxl.Workbook(write_only=True)
        ws_out = wb_out.create_sheet(title=sheet_title)
        ws_out.append(headers)
        for row_list in out_rows:
            ws_out.append(row_list)
        fd, tmp_name = tempfile.mkstemp(prefix="attr_opt_", suffix=suffix, dir=str(file_path.parent))
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            wb_out.save(tmp_path)
            tmp_path.replace(file_path)
        except Exception:
            _cleanup_temp_file(tmp_path)
            raise
        return rows_updated, final_syns

    raw_rows = list(_iter_attribute_option_rows(file_path))
    headers, out_rows = _transform_rows(raw_rows)
    if rows_updated == 0:
        return 0, []

    fd, tmp_name = tempfile.mkstemp(prefix="attr_opt_", suffix=".csv", dir=str(file_path.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        with tmp_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(headers)
            for row_list in out_rows:
                writer.writerow(["" if v is None else v for v in row_list])
        tmp_path.replace(file_path)
    except Exception:
        _cleanup_temp_file(tmp_path)
        raise
    return rows_updated, final_syns


async def api_update_option_synonyms(request: Request) -> JSONResponse:
    """Add, edit, or remove SYNONYMS for a specific attribute option in attribute-option.xlsx."""
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "Invalid JSON body."}, status_code=400)

    attr_name = str((payload or {}).get("attr") or "").strip()
    option_val = str((payload or {}).get("option") or "").strip()
    mode = str((payload or {}).get("mode") or "set").strip().lower()
    raw_syns = (payload or {}).get("synonyms")

    if not attr_name or not option_val:
        return JSONResponse({"ok": False, "error": "Missing attribute or option."}, status_code=400)
    if mode not in {"set", "add", "remove"}:
        return JSONResponse({"ok": False, "error": "Invalid mode (expected set, add, or remove)."}, status_code=400)

    if isinstance(raw_syns, list):
        incoming_syns: List[str] = []
        for item in raw_syns:
            incoming_syns.extend(_parse_synonyms(str(item)))
    else:
        incoming_syns = _parse_synonyms("" if raw_syns is None else str(raw_syns))

    if mode in {"add", "remove"} and not incoming_syns:
        return JSONResponse({"ok": False, "error": "Please enter at least one synonym."}, status_code=400)

    attr_path, _, _ = _find_detail_source_files()
    original_data_candidates = [
        p for p in (DATA_DIR / "attribute-option.xlsx", DATA_DIR / "attribute-option.csv") if p.exists()
    ]
    if not original_data_candidates and (attr_path is None or not attr_path.exists()):
        return JSONResponse({"ok": False, "error": "attribute-option.xlsx not found."}, status_code=404)

    # Always prioritize the original file inside data/ as primary target, plus active/uploads copies
    targets: List[Path] = []
    seen_resolved: Set[Path] = set()
    for candidate in (
        *original_data_candidates,
        attr_path,
        DATA_DIR / "uploads" / "attribute-option.xlsx",
        DATA_DIR / "uploads" / "attribute-option.csv",
    ):
        if candidate is None or not candidate.exists():
            continue
        resolved = candidate.resolve()
        if resolved not in seen_resolved:
            seen_resolved.add(resolved)
            targets.append(candidate)

    primary_target = targets[0]
    key_low = attr_name.lower()
    target_keys: Set[str] = {key_low}
    mapped_lbl = APPROVED_ATTR_TO_EXTRACTED_LABEL.get(key_low, "").lower()
    if mapped_lbl:
        target_keys.add(mapped_lbl)

    updated_files: List[str] = []
    try:
        with _ATTR_OPT_LOCK:
            rows_updated, final_syns = _rewrite_synonyms_in_file(
                primary_target,
                target_attr_keys=target_keys,
                option_val=option_val,
                incoming_syns=incoming_syns,
                mode=mode,
            )
            if rows_updated == 0:
                return JSONResponse(
                    {"ok": False, "error": f'Option "{option_val}" under "{attr_name}" was not found.'},
                    status_code=404,
                )
            updated_files.append(str(primary_target))

            for sib in targets[1:]:
                sib_updated, _ = _rewrite_synonyms_in_file(
                    sib,
                    target_attr_keys=target_keys,
                    option_val=option_val,
                    incoming_syns=final_syns,
                    mode="set",
                )
                if sib_updated > 0:
                    updated_files.append(str(sib))

            _ATTR_OPTIONS_CACHE["mtime_key"] = None
            _ATTR_OPTIONS_CACHE["index"] = None
            try:
                if _ATTR_OPTIONS_CACHE_FILE.exists():
                    _ATTR_OPTIONS_CACHE_FILE.unlink()
            except Exception:
                pass
    except Exception as exc:
        return JSONResponse({"ok": False, "error": f"Failed to update synonyms: {exc}"}, status_code=500)

    with _DETAIL_LOCK:
        _DETAIL_CACHE["mtime_key"] = None
        _DETAIL_CACHE["extractor"] = None

    return JSONResponse(
        {
            "ok": True,
            "attribute": attr_name,
            "option": option_val,
            "synonyms": final_syns,
            "synonyms_str": ", ".join(final_syns),
            "rows_updated": rows_updated,
            "updated_files": updated_files,
        }
    )


async def download_output(request: Request) -> FileResponse | JSONResponse:
    fname = request.path_params["filename"]
    allowed = {
        "all_products_extraction.csv",
        "category-wise-name-formats-mapped-attributes.xlsx",
        "category-wise-name-formats-all-attributes.xlsx",
        "category-wise-name-formats.xlsx",
        "format-records.xlsx",
    }
    if fname not in allowed:
        return JSONResponse({"error": "Invalid file"}, status_code=404)
    fpath = OUTPUT_DIR / fname
    if not fpath.exists():
        return JSONResponse({"error": "File not generated yet"}, status_code=404)
    return FileResponse(path=str(fpath), filename=fname)


# ==============================================================================
# PAGE 3: PRODUCT NAME GENERATOR (CUSTOM FORMATS + SEQUENTIAL UNIQUENESS)
# ==============================================================================


def _clean_cell_str(val: Any) -> str:
    """Format a spreadsheet cell cleanly as string (stripping '.0' on whole floats)."""
    if val is None:
        return ""
    if isinstance(val, bool):
        return "Yes" if val else "No"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if pd.isna(val):
            return ""
        if val.is_integer():
            return str(int(val))
        return str(val)
    s = str(val).strip()
    if s.lower() in {"nan", "none", "null"}:
        return ""
    return s


def _get_namegen_catalog() -> Optional[Dict[str, Any]]:
    """
    Build and cache normalized product records, category summaries, and full attribute list
    directly from `enabled_products.xlsx` (plus attribute labels from `attribute-option.xlsx`).
    """
    master = _get_product_master_lookup()
    if master is None:
        return None

    _, _, prod_path = _find_detail_source_files()
    attr_idx = _get_attribute_options_index()
    code_to_label: Dict[str, str] = (attr_idx.get("code_to_label") or {}) if attr_idx else {}
    mtime_key = (
        str(prod_path) if prod_path else "",
        prod_path.stat().st_mtime if prod_path and prod_path.exists() else 0.0,
        len(code_to_label),
    )

    with _NAMEGEN_CATALOG_LOCK:
        if _NAMEGEN_CATALOG_CACHE["mtime_key"] == mtime_key and _NAMEGEN_CATALOG_CACHE["catalog"] is not None:
            return _NAMEGEN_CATALOG_CACHE["catalog"]

        all_rows: List[Tuple[Any, ...]] = master.get("all_rows") or []
        spec_cols: List[Tuple[int, str]] = master.get("spec_cols") or []
        wid_idx = master.get("wid_idx")
        pid_idx = master.get("pid_idx")
        cat_idx = master.get("cat_idx")
        cat_path_idx = master.get("cat_path_idx")
        name_idx = master.get("name_idx")
        brand_idx = master.get("brand_idx")
        url_idx = master.get("url_idx")
        cat_to_path: Dict[str, str] = master.get("cat_to_path") or {}

        products: List[Dict[str, Any]] = []
        by_category: Dict[str, List[Dict[str, Any]]] = {}
        global_attr_counts: Dict[str, int] = {}
        category_attr_counts: Dict[str, Dict[str, int]] = {}
        seen_spec_labels: Set[str] = {"Brand"}
        for lbl in code_to_label.values():
            if lbl:
                seen_spec_labels.add(lbl)
        for _sidx, col_name in spec_cols:
            lbl = code_to_label.get(col_name.strip().lower(), col_name.strip())
            if lbl:
                seen_spec_labels.add(lbl)

        for idx, row_t in enumerate(all_rows):
            n_len = len(row_t)
            pid = _clean_cell_str(row_t[pid_idx]) if (pid_idx is not None and pid_idx < n_len) else str(idx + 1)
            wid = _clean_cell_str(row_t[wid_idx]) if (wid_idx is not None and wid_idx < n_len) else ""
            orig_name = _clean_cell_str(row_t[name_idx]) if (name_idx is not None and name_idx < n_len) else ""
            cat = _clean_cell_str(row_t[cat_idx]) if (cat_idx is not None and cat_idx < n_len) else ""
            if not cat:
                cat = "(Uncategorized)"
            cat_path = _clean_cell_str(row_t[cat_path_idx]) if (cat_path_idx is not None and cat_path_idx < n_len) else ""
            if not cat_path:
                cat_path = cat_to_path.get(cat, "") or cat
            brand = _clean_cell_str(row_t[brand_idx]) if (brand_idx is not None and brand_idx < n_len) else ""
            url = _clean_cell_str(row_t[url_idx]) if (url_idx is not None and url_idx < n_len) else ""

            specs: Dict[str, str] = {}
            specs_lower: Dict[str, Tuple[str, str]] = {}
            if brand:
                specs_lower["brand"] = ("Brand", brand)
            if cat and cat != "(Uncategorized)":
                specs_lower["category"] = ("Category", cat)

            for s_idx, col_name in spec_cols:
                if s_idx < n_len and row_t[s_idx] is not None:
                    val_s = _clean_cell_str(row_t[s_idx])
                    if val_s:
                        lbl = code_to_label.get(col_name.strip().lower(), col_name)
                        if lbl not in specs:
                            specs[lbl] = val_s
                        lbl_low = lbl.strip().lower()
                        if lbl_low not in specs_lower:
                            specs_lower[lbl_low] = (lbl, val_s)

            rec = {
                "idx": idx,
                "pid": pid,
                "wid": wid,
                "name": orig_name,
                "category": cat,
                "category_path": cat_path,
                "brand": brand,
                "url": url,
                "specs": specs,
                "specs_lower": specs_lower,
            }
            products.append(rec)
            by_category.setdefault(cat, []).append(rec)
            cat_attr_bucket = category_attr_counts.setdefault(cat, {})
            for lbl_low in specs_lower.keys():
                global_attr_counts[lbl_low] = global_attr_counts.get(lbl_low, 0) + 1
                cat_attr_bucket[lbl_low] = cat_attr_bucket.get(lbl_low, 0) + 1

        categories: List[Dict[str, Any]] = []
        for cat_name, plist in by_category.items():
            c_path = cat_to_path.get(cat_name, "") or (plist[0]["category_path"] if plist else cat_name)
            categories.append(
                {
                    "Category": cat_name,
                    "Category Path": c_path,
                    "Items": len(plist),
                }
            )
        categories.sort(key=lambda r: (-r["Items"], r["Category"].lower()))

        all_attributes = sort_attributes_general_order(list(seen_spec_labels))
        catalog = {
            "products": products,
            "by_category": by_category,
            "categories": categories,
            "all_attributes": all_attributes,
            "global_attr_counts": global_attr_counts,
            "category_attr_counts": category_attr_counts,
            "total_products": len(products),
        }
        _NAMEGEN_CATALOG_CACHE["mtime_key"] = mtime_key
        _NAMEGEN_CATALOG_CACHE["catalog"] = catalog
        return catalog


def _namegen_formats_path() -> Path:
    return OUTPUT_DIR / "name_gen_formats.json"


def _namegen_db_path() -> Path:
    return OUTPUT_DIR / "name_gen_results.db"


def _load_namegen_formats() -> Dict[str, Any]:
    fpath = _namegen_formats_path()
    default_rule = {"is_global": False, "direction": "top_to_bottom", "rows": []}
    with _NAMEGEN_FORMATS_LOCK:
        if fpath.exists():
            try:
                data = json.loads(fpath.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    g_rule = data.get("global_rule")
                    if not isinstance(g_rule, dict):
                        g_rule = dict(default_rule)
                    return {
                        "global_formats": list(data.get("global_formats") or []),
                        "category_formats": dict(data.get("category_formats") or {}),
                        "global_rule": g_rule,
                        "category_rules": dict(data.get("category_rules") or {}),
                    }
            except Exception:
                pass
    return {
        "global_formats": [],
        "category_formats": {},
        "global_rule": dict(default_rule),
        "category_rules": {},
    }


def _save_namegen_formats(data: Dict[str, Any]) -> None:
    fpath = _namegen_formats_path()
    fpath.parent.mkdir(parents=True, exist_ok=True)
    with _NAMEGEN_FORMATS_LOCK:
        tmp = fpath.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(fpath)


def _open_namegen_db() -> sqlite3.Connection:
    db_path = _namegen_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS category_stats (
            category TEXT PRIMARY KEY,
            unique_count INTEGER NOT NULL,
            total_products INTEGER NOT NULL,
            last_scope TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS format_runs (
            scope_key TEXT NOT NULL,
            format_id TEXT NOT NULL,
            format_label TEXT NOT NULL,
            seq_order INTEGER NOT NULL,
            came_for_process INTEGER NOT NULL,
            unique_count INTEGER NOT NULL,
            duplicates_count INTEGER NOT NULL,
            same_names_count INTEGER NOT NULL,
            cross_collisions_count INTEGER NOT NULL,
            empty_count INTEGER NOT NULL,
            cumulative_unique INTEGER NOT NULL,
            total_products INTEGER NOT NULL,
            status TEXT NOT NULL,
            PRIMARY KEY (scope_key, format_id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS product_results (
            scope_key TEXT NOT NULL,
            prod_idx INTEGER NOT NULL,
            category TEXT NOT NULL,
            web_id TEXT NOT NULL,
            generated_name TEXT NOT NULL,
            norm_name TEXT NOT NULL,
            format_id TEXT NOT NULL,
            format_label TEXT NOT NULL,
            is_unique INTEGER NOT NULL,
            duplicate_count INTEGER NOT NULL,
            placed_json TEXT NOT NULL,
            PRIMARY KEY (scope_key, prod_idx)
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pr_scope_cat ON product_results(scope_key, category)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pr_scope_fmt ON product_results(scope_key, format_id, is_unique)")
    return conn


def _read_namegen_summary_state() -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Dict[str, Any]]]]:
    """Return `(category_stats_map, format_runs_by_scope)` from SQLite if present."""
    db_path = _namegen_db_path()
    if not db_path.exists():
        return {}, {}
    with _NAMEGEN_DB_LOCK:
        conn = _open_namegen_db()
        try:
            cat_stats: Dict[str, Dict[str, Any]] = {}
            for row in conn.execute("SELECT category, unique_count, total_products, last_scope, updated_at FROM category_stats"):
                cat_stats[row["category"]] = {
                    "unique_count": int(row["unique_count"]),
                    "total_products": int(row["total_products"]),
                    "last_scope": row["last_scope"],
                    "updated_at": row["updated_at"],
                }
            fmt_runs: Dict[str, Dict[str, Dict[str, Any]]] = {}
            for row in conn.execute(
                """
                SELECT scope_key, format_id, format_label, seq_order, came_for_process,
                       unique_count, duplicates_count, same_names_count, cross_collisions_count,
                       empty_count, cumulative_unique, total_products, status
                FROM format_runs ORDER BY seq_order ASC
                """
            ):
                fmt_runs.setdefault(row["scope_key"], {})[row["format_id"]] = {
                    "format_id": row["format_id"],
                    "format_label": row["format_label"],
                    "seq_order": int(row["seq_order"]),
                    "came_for_process": int(row["came_for_process"]),
                    "unique_count": int(row["unique_count"]),
                    "duplicates_count": int(row["duplicates_count"]),
                    "same_names_count": int(row["same_names_count"]),
                    "cross_collisions_count": int(row["cross_collisions_count"]),
                    "empty_count": int(row["empty_count"]),
                    "cumulative_unique": int(row["cumulative_unique"]),
                    "total_products": int(row["total_products"]),
                    "status": row["status"],
                }
            return cat_stats, fmt_runs
        finally:
            conn.close()


def _clear_format_run_record(scope_key: str, format_id: str, clear_all_for_scope: bool = False, category: str = "") -> None:
    db_path = _namegen_db_path()
    if not db_path.exists():
        return
    with _NAMEGEN_DB_LOCK:
        conn = _open_namegen_db()
        try:
            if clear_all_for_scope:
                conn.execute("DELETE FROM format_runs WHERE scope_key = ?", (scope_key,))
                conn.execute("DELETE FROM product_results WHERE scope_key = ?", (scope_key,))
                if category:
                    glob_row = conn.execute(
                        "SELECT COUNT(*) AS u_cnt FROM product_results WHERE scope_key = 'global' AND category = ? AND is_unique = 1",
                        (category,),
                    ).fetchone()
                    has_glob = conn.execute(
                        "SELECT 1 FROM product_results WHERE scope_key = 'global' AND category = ? LIMIT 1",
                        (category,),
                    ).fetchone()
                    if has_glob and glob_row:
                        tot_row = conn.execute(
                            "SELECT total_products FROM category_stats WHERE category = ?",
                            (category,),
                        ).fetchone()
                        tot_c = int(tot_row["total_products"]) if tot_row else 0
                        conn.execute(
                            "UPDATE category_stats SET unique_count = ?, last_scope = 'global' WHERE category = ?",
                            (int(glob_row["u_cnt"]), category),
                        )
                    else:
                        conn.execute("DELETE FROM category_stats WHERE category = ?", (category,))
            else:
                conn.execute("DELETE FROM format_runs WHERE scope_key = ? AND format_id = ?", (scope_key, format_id))
            conn.commit()
        finally:
            conn.close()


def _persist_namegen_run_results(
    scope_key: str,
    scope_type: str,
    category: str,
    catalog: Dict[str, Any],
    products: List[Dict[str, Any]],
    run_out: Dict[str, Any],
) -> None:
    now_str = time.strftime("%Y-%m-%d %H:%M:%S")
    assignments: Dict[int, Dict[str, Any]] = run_out["assignments"]
    format_reports: List[Dict[str, Any]] = run_out["format_reports"]
    prod_lookup = {p["idx"]: p for p in products}

    with _NAMEGEN_DB_LOCK:
        conn = _open_namegen_db()
        try:
            conn.execute("DELETE FROM format_runs WHERE scope_key = ?", (scope_key,))
            for seq_i, rep in enumerate(format_reports):
                conn.execute(
                    """
                    INSERT INTO format_runs (
                        scope_key, format_id, format_label, seq_order, came_for_process,
                        unique_count, duplicates_count, same_names_count, cross_collisions_count,
                        empty_count, cumulative_unique, total_products, status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        scope_key,
                        rep["format_id"],
                        rep["format_label"],
                        seq_i,
                        int(rep["came_for_process"]),
                        int(rep["unique_count"]),
                        int(rep["duplicates_count"]),
                        int(rep["same_names_count"]),
                        int(rep["cross_collisions_count"]),
                        int(rep["empty_count"]),
                        int(rep["cumulative_unique"]),
                        int(rep["total_products"]),
                        rep["status"],
                    ),
                )

            conn.execute("DELETE FROM product_results WHERE scope_key = ?", (scope_key,))
            rows_to_insert = []
            cat_unique_counts: Dict[str, int] = {}
            for p_idx, assn in assignments.items():
                prod = prod_lookup[p_idx]
                p_cat = prod["category"]
                is_u = 1 if assn["is_unique"] else 0
                if is_u:
                    cat_unique_counts[p_cat] = cat_unique_counts.get(p_cat, 0) + 1
                rows_to_insert.append(
                    (
                        scope_key,
                        int(p_idx),
                        p_cat,
                        prod["wid"],
                        assn["generated_name"],
                        assn["norm_name"],
                        assn["format_id"],
                        assn["format_label"],
                        is_u,
                        int(assn["duplicate_count"]),
                        json.dumps(assn["placed"], ensure_ascii=False),
                    )
                )
            conn.executemany(
                """
                INSERT INTO product_results (
                    scope_key, prod_idx, category, web_id, generated_name, norm_name,
                    format_id, format_label, is_unique, duplicate_count, placed_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows_to_insert,
            )

            if scope_type == "global":
                for c_info in catalog["categories"]:
                    c_name = c_info["Category"]
                    u_cnt = cat_unique_counts.get(c_name, 0)
                    tot_c = int(c_info["Items"])
                    conn.execute(
                        """
                        INSERT INTO category_stats (category, unique_count, total_products, last_scope, updated_at)
                        VALUES (?, ?, ?, 'global', ?)
                        ON CONFLICT(category) DO UPDATE SET
                            unique_count=excluded.unique_count,
                            total_products=excluded.total_products,
                            last_scope=excluded.last_scope,
                            updated_at=excluded.updated_at
                        """,
                        (c_name, u_cnt, tot_c, now_str),
                    )
            else:
                conn.execute(
                    """
                    INSERT INTO category_stats (category, unique_count, total_products, last_scope, updated_at)
                    VALUES (?, ?, ?, 'category', ?)
                    ON CONFLICT(category) DO UPDATE SET
                        unique_count=excluded.unique_count,
                        total_products=excluded.total_products,
                        last_scope=excluded.last_scope,
                        updated_at=excluded.updated_at
                    """,
                    (category, int(run_out["unique_count"]), len(products), now_str),
                )
            conn.commit()
        finally:
            conn.close()


def _resolve_scope_run_results(category: str) -> Tuple[Optional[str], Dict[int, Dict[str, Any]]]:
    """
    Resolve persisted generated results for a category (or global view) as `{prod_idx: result_dict}`.
    Prefers `cat:<category>` when present, falling back to `global`.
    """
    db_path = _namegen_db_path()
    if not db_path.exists():
        return None, {}
    with _NAMEGEN_DB_LOCK:
        conn = _open_namegen_db()
        try:
            used_scope: Optional[str] = None
            if category:
                cat_scope = f"cat:{category}"
                has_cat = conn.execute(
                    "SELECT 1 FROM product_results WHERE scope_key = ? LIMIT 1", (cat_scope,)
                ).fetchone()
                if has_cat:
                    used_scope = cat_scope
                else:
                    has_glob = conn.execute(
                        "SELECT 1 FROM product_results WHERE scope_key = 'global' AND category = ? LIMIT 1",
                        (category,),
                    ).fetchone()
                    if has_glob:
                        used_scope = "global"
            else:
                has_glob = conn.execute(
                    "SELECT 1 FROM product_results WHERE scope_key = 'global' LIMIT 1"
                ).fetchone()
                if has_glob:
                    used_scope = "global"

            if not used_scope:
                return None, {}

            if category and used_scope == "global":
                cur = conn.execute(
                    """
                    SELECT prod_idx, generated_name, norm_name, format_id, format_label, is_unique, duplicate_count, placed_json
                    FROM product_results WHERE scope_key = ? AND category = ?
                    """,
                    (used_scope, category),
                )
            else:
                cur = conn.execute(
                    """
                    SELECT prod_idx, generated_name, norm_name, format_id, format_label, is_unique, duplicate_count, placed_json
                    FROM product_results WHERE scope_key = ?
                    """,
                    (used_scope,),
                )

            out: Dict[int, Dict[str, Any]] = {}
            for row in cur:
                try:
                    placed = json.loads(row["placed_json"] or "[]")
                except Exception:
                    placed = []
                out[int(row["prod_idx"])] = {
                    "generated_name": row["generated_name"],
                    "norm_name": row["norm_name"],
                    "format_id": row["format_id"],
                    "format_label": row["format_label"],
                    "is_unique": bool(row["is_unique"]),
                    "duplicate_count": int(row["duplicate_count"]),
                    "placed": placed if isinstance(placed, list) else [],
                }
            return used_scope, out
        finally:
            conn.close()


def _namegen_effective_formats(formats_data: Dict[str, Any], category: str) -> Tuple[List[Dict[str, Any]], bool]:
    """
    Return `(formats_list, is_inherited_global)` for the given category (or global view).
    When a category has no custom formats yet, it inherits the Global Format(s).
    """
    global_list: List[Dict[str, Any]] = list(formats_data.get("global_formats") or [])
    if not category:
        return global_list, False
    cat_list: List[Dict[str, Any]] = list((formats_data.get("category_formats") or {}).get(category) or [])
    if cat_list:
        return cat_list, False
    inherited = [dict(f, inherited_global=True) for f in global_list if f.get("is_global")]
    return inherited, True


def _namegen_effective_rule(formats_data: Dict[str, Any], category: str) -> Tuple[Dict[str, Any], bool]:
    """Return `(rule_config, is_inherited_global)` for the given category or global scope."""
    empty_rule: Dict[str, Any] = {"is_global": False, "direction": "top_to_bottom", "rows": []}
    g_rule = formats_data.get("global_rule") if isinstance(formats_data.get("global_rule"), dict) else dict(empty_rule)
    if not category:
        return g_rule, False
    c_rules = formats_data.get("category_rules") if isinstance(formats_data.get("category_rules"), dict) else {}
    c_rule = c_rules.get(category)
    if isinstance(c_rule, dict) and c_rule.get("rows"):
        return c_rule, False
    if g_rule.get("is_global") and g_rule.get("rows"):
        return dict(g_rule, inherited_global=True), True
    return dict(empty_rule), False


def _serialize_compiled_rule_summary(compiled_res: Dict[str, Any]) -> Dict[str, Any]:
    """Strip internal evaluation slots before returning compiled rule formats to the frontend."""
    fmts = []
    for f in (compiled_res.get("formats") or []):
        fmts.append(
            {
                "id": f.get("id", ""),
                "parent_id": f.get("parent_id", ""),
                "parent_label": f.get("parent_label", ""),
                "parent_tokens": f.get("parent_tokens") or [],
                "variant_key": f.get("variant_key") or [],
                "fallback_label": f.get("fallback_label", ""),
                "label": f.get("label", ""),
                "rule_label": f.get("rule_label", ""),
                "tokens": f.get("tokens") or [],
                "is_mandatory_only": bool(f.get("is_mandatory_only", False)),
            }
        )
    return {
        "formats": fmts,
        "truncated": bool(compiled_res.get("truncated", False)),
        "total_possible": int(compiled_res.get("total_possible", len(fmts))),
    }


_EXPLORER_NG_LOOKUP_CACHE: Dict[str, Any] = {"mtime_key": None, "by_wid": {}, "by_name": {}}
_EXPLORER_NG_LOOKUP_LOCK = threading.Lock()


def _get_explorer_namegen_lookup() -> Tuple[Dict[str, Tuple[str, str]], Dict[str, Tuple[str, str]]]:
    """Return cached ({wid: (data_json, other_json)}, {name_lower: (data_json, other_json)}) from all_products_extraction.csv."""
    p1 = OUTPUT_DIR / "all_products_extraction.csv"
    if not p1.exists():
        return {}, {}
    mtime_key = (str(p1), p1.stat().st_mtime)
    with _EXPLORER_NG_LOOKUP_LOCK:
        if _EXPLORER_NG_LOOKUP_CACHE["mtime_key"] == mtime_key:
            return _EXPLORER_NG_LOOKUP_CACHE["by_wid"], _EXPLORER_NG_LOOKUP_CACHE["by_name"]

        by_wid: Dict[str, Tuple[str, str]] = {}
        by_name: Dict[str, Tuple[str, str]] = {}
        explorer_bundle = _get_explorer_bundle()
        if explorer_bundle is not None:
            df_all = explorer_bundle[0]
            wids = df_all["WebID"].tolist() if "WebID" in df_all.columns else [""] * len(df_all)
            names = df_all["Product Name"].tolist() if "Product Name" in df_all.columns else [""] * len(df_all)
            datas = df_all["Data"].tolist() if "Data" in df_all.columns else ["{}"] * len(df_all)
            others = df_all["other_attributes"].tolist() if "other_attributes" in df_all.columns else ["{}"] * len(df_all)
            for w, nm, d_s, o_s in zip(wids, names, datas, others):
                w_s = str(w or "").strip()
                nm_s = str(nm or "").strip().lower()
                pair = (str(d_s or "{}"), str(o_s or "{}"))
                if w_s and w_s not in by_wid:
                    by_wid[w_s] = pair
                if nm_s and nm_s not in by_name:
                    by_name[nm_s] = pair

        _EXPLORER_NG_LOOKUP_CACHE["mtime_key"] = mtime_key
        _EXPLORER_NG_LOOKUP_CACHE["by_wid"] = by_wid
        _EXPLORER_NG_LOOKUP_CACHE["by_name"] = by_name
        return by_wid, by_name


def _build_explorer_compare_ctx() -> Dict[str, Any]:
    by_wid, by_name = _get_explorer_namegen_lookup()
    attr_idx = _get_attribute_options_index()
    canon_by_label: Dict[str, Dict[str, str]] = (attr_idx.get("canon_by_label") or {}) if attr_idx else {}
    tol_map = _get_category_tolerate_map()
    return {
        "by_wid": by_wid,
        "by_name": by_name,
        "has_explorer": bool(by_wid or by_name),
        "canon_by_label": canon_by_label,
        "tol_map": tol_map,
    }


def _compute_product_compare_rows(
    wid: str,
    orig_name: str,
    cat_str: str,
    placed: List[Dict[str, Any]],
    ctx: Dict[str, Any],
) -> Tuple[str, Dict[str, str], List[Dict[str, str]]]:
    by_wid = ctx["by_wid"]
    by_name = ctx["by_name"]
    canon_by_label = ctx["canon_by_label"]
    tol_map = ctx["tol_map"]

    wid_s = str(wid or "").strip()
    orig_name_low = str(orig_name or "").strip().lower()
    pair = by_wid.get(wid_s) if wid_s else None
    if pair is None and orig_name_low:
        pair = by_name.get(orig_name_low)
    if pair is None:
        return "", {}, []

    data_raw, other_raw = pair
    combined: Dict[str, str] = {}
    try:
        d_obj = json.loads(data_raw) if data_raw else {}
        if isinstance(d_obj, dict):
            for k, v in d_obj.items():
                ks = str(k or "").strip()
                vs = str(v or "").strip()
                if ks and vs:
                    combined[ks] = vs
    except Exception:
        pass
    try:
        o_obj = json.loads(other_raw) if other_raw else {}
        if isinstance(o_obj, dict):
            for k, v in o_obj.items():
                ks = str(k or "").strip()
                vs = str(v or "").strip()
                if ks and vs and ks not in combined:
                    combined[ks] = vs
    except Exception:
        pass

    ordered_attrs: List[str] = []
    seen_keys: Set[str] = set()
    new_val_by_key: Dict[str, str] = {}
    orig_val_by_key: Dict[str, str] = {}

    def _add_key(raw_k: str) -> None:
        ks = str(raw_k or "").strip()
        if not ks:
            return
        kl = ks.lower()
        if kl not in seen_keys:
            seen_keys.add(kl)
            ordered_attrs.append(ks)

    for item in placed:
        if not isinstance(item, dict) or item.get("status") == "fixed":
            continue
        attr_s = str(item.get("attribute") or "").strip()
        if not attr_s:
            continue
        _add_key(attr_s)
        if item.get("status") in {"used", "fallback_used"} and item.get("value"):
            kl = attr_s.lower()
            if kl not in new_val_by_key:
                new_val_by_key[kl] = str(item["value"]).strip()

    for k_s, v_s in combined.items():
        _add_key(k_s)
        orig_val_by_key[k_s.lower()] = v_s

    cat_s = str(cat_str or "").strip().lower()
    cat_leaf = cat_s.split("/")[-1].strip() if "/" in cat_s else cat_s
    cat_tol_map = tol_map.get(cat_s) or tol_map.get(cat_leaf) or {}

    compare_rows: List[Dict[str, str]] = []
    for attr_lbl in ordered_attrs:
        kl = attr_lbl.lower()
        nv = new_val_by_key.get(kl, "")
        ov = orig_val_by_key.get(kl, "")
        if not nv and not ov:
            continue
        if not nv or not ov:
            st = "missing"
        else:
            tol_flag = bool(
                cat_tol_map.get(kl)
                or (cat_tol_map.get("product type") if kl == "ptype" else False)
            )
            matched = _values_match_with_synonyms(nv, ov, attr_lbl, canon_by_label, tolerate=tol_flag)
            st = "matched" if matched else "unmatched"
        compare_rows.append(
            {
                "attribute": attr_lbl,
                "new_val": nv,
                "orig_val": ov,
                "status": st,
            }
        )
    return " + ".join(combined.keys()), combined, compare_rows


def _attach_explorer_compare_fields(items: List[Dict[str, Any]]) -> None:
    """Attach `explorer_original_format`, `explorer_original_data`, and `explorer_compare_rows` to serialized items."""
    if not items:
        return
    ctx = _build_explorer_compare_ctx()
    if not ctx["has_explorer"]:
        return

    def _populate_one(row: Dict[str, Any]) -> None:
        placed = row.get("placed") if isinstance(row.get("placed"), list) else []
        orig_fmt, combined, compare_rows = _compute_product_compare_rows(
            wid=str(row.get("WebID") or ""),
            orig_name=str(row.get("Original Name") or ""),
            cat_str=str(row.get("Category") or ""),
            placed=placed,
            ctx=ctx,
        )
        if combined or orig_fmt:
            row["explorer_original_format"] = orig_fmt
            row["explorer_original_data"] = combined
            row["explorer_compare_rows"] = compare_rows

    for entry in items:
        if entry.get("is_group"):
            for ch in (entry.get("children") or []):
                _populate_one(ch)
        else:
            _populate_one(entry)


def _serialize_namegen_product_row(prod: Dict[str, Any], res_entry: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    gen_name = res_entry["generated_name"] if res_entry else ""
    disp_name = gen_name if res_entry is not None else prod["name"]
    return {
        "idx": prod["idx"],
        "product_id": prod["pid"],
        "WebID": prod["wid"],
        "Category": prod["category"],
        "Brand": prod["brand"],
        "Product URL": prod["url"],
        "Original Name": prod["name"],
        "Generated Name": gen_name,
        "display_name": disp_name or prod["name"],
        "is_unique": res_entry["is_unique"] if res_entry else False,
        "duplicate_count": res_entry["duplicate_count"] if res_entry else 1,
        "format_id": res_entry["format_id"] if res_entry else "",
        "format_label": res_entry["format_label"] if res_entry else "",
        "placed": res_entry["placed"] if res_entry else [],
        "Product Specs": prod["specs"],
        "has_generated": res_entry is not None,
    }


def _namegen_is_job_active(job_id: int, stop_event: threading.Event) -> bool:
    return (not stop_event.is_set()) and (job_id == _NAMEGEN_JOB_ID)


def _run_namegen_job_thread(
    job_id: int,
    stop_event: threading.Event,
    scope_type: str,
    category: str,
    ordered_formats: List[Dict[str, Any]],
) -> None:
    global _NAMEGEN_JOB_THREAD, _NAMEGEN_STOP_EVENT
    try:
        catalog = _get_namegen_catalog()
        if catalog is None:
            raise RuntimeError("enabled_products.xlsx not found.")
        if not _namegen_is_job_active(job_id, stop_event):
            raise NameGenCancelledError("Stopped by user.")

        products = catalog["products"] if scope_type == "global" else list(catalog["by_category"].get(category, []))
        scope_key = "global" if scope_type == "global" else f"cat:{category}"
        all_fmt_ids = [str(f["id"]) for f in ordered_formats]

        def on_progress(info: Dict[str, Any]) -> None:
            if not _namegen_is_job_active(job_id, stop_event):
                return
            active_id = info.get("active_format_id")
            completed_reps = list(info.get("format_reports") or [])
            completed_ids = [r["format_id"] for r in completed_reps]
            queued_ids = [fid for fid in all_fmt_ids if fid != active_id and fid not in completed_ids]
            with _NAMEGEN_JOB_LOCK:
                if not _namegen_is_job_active(job_id, stop_event):
                    return
                _NAMEGEN_JOB_STATE.update(
                    {
                        "running": True,
                        "job_id": job_id,
                        "scope": scope_type,
                        "category": category,
                        "active_format_id": active_id,
                        "queued_format_ids": queued_ids,
                        "completed_format_ids": completed_ids,
                        "processed": int(info.get("processed", 0)),
                        "total": int(info.get("total", len(products))),
                        "message": str(info.get("message") or "Processing..."),
                        "error": "",
                        "format_reports": completed_reps,
                    }
                )

        if scope_type == "global":
            formats_data = _load_namegen_formats()
            g_rule_cfg = formats_data.get("global_rule") or {}
            cat_rules_map = formats_data.get("category_rules") or {}
            has_rule_mode = bool((g_rule_cfg.get("rows")) or any(
                isinstance(cr, dict) and cr.get("rows") for cr in cat_rules_map.values()
            ))
            if has_rule_mode:
                combined_assignments: Dict[int, Dict[str, Any]] = {}
                global_rep_acc: Dict[str, Dict[str, Any]] = {
                    str(f["id"]): {
                        "format_id": str(f["id"]),
                        "format_label": f.get("label") or format_display_label(f.get("tokens") or []),
                        "came_for_process": 0,
                        "unique_count": 0,
                        "duplicates_count": 0,
                        "same_names_count": 0,
                        "cross_collisions_count": 0,
                        "empty_count": 0,
                        "cumulative_unique": 0,
                        "total_products": 0,
                        "status": "completed",
                    }
                    for f in ordered_formats
                }
                total_global_prods = len(products)
                cats_list = catalog["categories"]
                done_prods = 0
                for cat_i, c_info in enumerate(cats_list):
                    if not _namegen_is_job_active(job_id, stop_event):
                        raise NameGenCancelledError("Stopped by user.")
                    c_name = c_info["Category"]
                    cat_prods = list(catalog["by_category"].get(c_name, []))
                    if not cat_prods:
                        continue
                    c_rule = cat_rules_map.get(c_name)
                    has_personal = isinstance(c_rule, dict) and bool(c_rule.get("rows"))
                    cat_fmts = compile_rule_formats(c_rule)["formats"] if has_personal else ordered_formats
                    if not cat_fmts:
                        done_prods += len(cat_prods)
                        continue

                    def cat_progress(info: Dict[str, Any], _cn: str = c_name, _base: int = done_prods) -> None:
                        if not _namegen_is_job_active(job_id, stop_event):
                            return
                        with _NAMEGEN_JOB_LOCK:
                            if not _namegen_is_job_active(job_id, stop_event):
                                return
                            _NAMEGEN_JOB_STATE.update(
                                {
                                    "running": True,
                                    "job_id": job_id,
                                    "scope": scope_type,
                                    "category": "",
                                    "active_format_id": info.get("active_format_id"),
                                    "processed": _base + int(info.get("processed", 0)),
                                    "total": total_global_prods,
                                    "message": f"[{_cn}] {info.get('message') or 'Processing...'}",
                                }
                            )

                    cat_run_out = process_formats_sequence(
                        products=cat_prods,
                        formats=cat_fmts,
                        cancel_check=lambda: not _namegen_is_job_active(job_id, stop_event),
                        progress_callback=cat_progress,
                    )
                    _persist_namegen_run_results(
                        scope_key=f"cat:{c_name}",
                        scope_type="category",
                        category=c_name,
                        catalog=catalog,
                        products=cat_prods,
                        run_out=cat_run_out,
                    )
                    combined_assignments.update(cat_run_out["assignments"])
                    if not has_personal:
                        for rep in cat_run_out["format_reports"]:
                            fid = str(rep["format_id"])
                            if fid in global_rep_acc:
                                g_acc = global_rep_acc[fid]
                                g_acc["came_for_process"] += int(rep["came_for_process"])
                                g_acc["unique_count"] += int(rep["unique_count"])
                                g_acc["duplicates_count"] += int(rep["duplicates_count"])
                                g_acc["same_names_count"] += int(rep["same_names_count"])
                                g_acc["cross_collisions_count"] += int(rep["cross_collisions_count"])
                                g_acc["empty_count"] += int(rep["empty_count"])
                                g_acc["total_products"] += int(rep["total_products"])
                    done_prods += len(cat_prods)

                running_cum = 0
                global_reports: List[Dict[str, Any]] = []
                for f in ordered_formats:
                    fid = str(f["id"])
                    g_acc = global_rep_acc[fid]
                    running_cum += int(g_acc["unique_count"])
                    g_acc["cumulative_unique"] = running_cum
                    if g_acc["total_products"] == 0:
                        g_acc["total_products"] = total_global_prods
                    global_reports.append(g_acc)

                total_unique_all = sum(1 for a in combined_assignments.values() if a.get("is_unique"))
                run_out = {
                    "total_products": total_global_prods,
                    "unique_count": total_unique_all,
                    "format_reports": global_reports,
                    "assignments": combined_assignments,
                }
            else:
                run_out = process_formats_sequence(
                    products=products,
                    formats=ordered_formats,
                    cancel_check=lambda: not _namegen_is_job_active(job_id, stop_event),
                    progress_callback=on_progress,
                )
        else:
            run_out = process_formats_sequence(
                products=products,
                formats=ordered_formats,
                cancel_check=lambda: not _namegen_is_job_active(job_id, stop_event),
                progress_callback=on_progress,
            )

        if not _namegen_is_job_active(job_id, stop_event):
            raise NameGenCancelledError("Stopped by user.")

        _persist_namegen_run_results(
            scope_key=scope_key,
            scope_type=scope_type,
            category=category,
            catalog=catalog,
            products=products,
            run_out=run_out,
        )

        with _NAMEGEN_JOB_LOCK:
            if _namegen_is_job_active(job_id, stop_event):
                _NAMEGEN_JOB_STATE.update(
                    {
                        "running": False,
                        "job_id": job_id,
                        "scope": scope_type,
                        "category": category,
                        "active_format_id": None,
                        "queued_format_ids": [],
                        "completed_format_ids": all_fmt_ids,
                        "processed": len(products),
                        "total": len(products),
                        "message": f"Completed {run_out['unique_count']:,} / {len(products):,} unique names.",
                        "error": "",
                        "format_reports": run_out["format_reports"],
                    }
                )
    except NameGenCancelledError:
        with _NAMEGEN_JOB_LOCK:
            _NAMEGEN_JOB_STATE.update(
                {
                    "running": False,
                    "active_format_id": None,
                    "queued_format_ids": [],
                    "message": "Processing stopped by user.",
                }
            )
    except Exception as exc:
        with _NAMEGEN_JOB_LOCK:
            _NAMEGEN_JOB_STATE.update(
                {
                    "running": False,
                    "active_format_id": None,
                    "queued_format_ids": [],
                    "error": str(exc),
                    "message": f"Error: {exc}",
                }
            )
    finally:
        with _NAMEGEN_JOB_LOCK:
            if job_id == _NAMEGEN_JOB_ID:
                _NAMEGEN_JOB_THREAD = None
                _NAMEGEN_STOP_EVENT = None


async def page_name_generator(request: Request) -> HTMLResponse:
    return _TEMPLATES.TemplateResponse(
        request,
        "name_generator.html",
        {"active_page": "name_generator"},
    )


def _build_namegen_init_payload() -> Dict[str, Any]:
    catalog = _get_namegen_catalog()
    formats_data = _load_namegen_formats()
    cat_stats, fmt_runs = _read_namegen_summary_state()
    g_rule = formats_data.get("global_rule") or {"is_global": False, "direction": "bottom_to_top", "rows": []}
    cat_rules_map = formats_data.get("category_rules") or {}
    g_compiled_summary = _serialize_compiled_rule_summary(compile_rule_formats(g_rule))
    cat_compiled_map: Dict[str, Any] = {
        c_name: _serialize_compiled_rule_summary(compile_rule_formats(c_rule))
        for c_name, c_rule in cat_rules_map.items()
        if isinstance(c_rule, dict) and c_rule.get("rows")
    }

    if catalog is None:
        return {
            "ready": False,
            "attributes": [],
            "categories": [],
            "global_formats": formats_data["global_formats"],
            "category_formats": formats_data["category_formats"],
            "global_rule": g_rule,
            "category_rules": cat_rules_map,
            "global_compiled": g_compiled_summary,
            "category_compiled": cat_compiled_map,
            "format_runs": fmt_runs,
            "total_products": 0,
        }

    cat_fmts_map = formats_data["category_formats"]
    cat_rows = []
    for c in catalog["categories"]:
        c_name = c["Category"]
        tot = int(c["Items"])
        if c_name in cat_compiled_map:
            custom_cnt = len(cat_compiled_map[c_name]["formats"])
        else:
            custom_cnt = len(cat_fmts_map.get(c_name) or [])
        st = cat_stats.get(c_name)
        unique_cnt = int(st["unique_count"]) if st else 0
        has_personal_rule = (c_name in cat_compiled_map) or bool(cat_fmts_map.get(c_name))
        cat_rows.append(
            {
                "Category": c_name,
                "Category Path": c["Category Path"],
                "Items": tot,
                "format_count": custom_cnt,
                "unique_count": min(unique_cnt, tot),
                "has_run": st is not None,
                "has_personal_rule": has_personal_rule,
            }
        )

    with _NAMEGEN_JOB_LOCK:
        job_state = dict(_NAMEGEN_JOB_STATE)

    assigned_exact, assigned_leaf = _get_category_assigned_attrs_map()
    cat_assigned_out: Dict[str, List[str]] = {}
    if assigned_exact:
        for c in catalog["categories"]:
            c_name = c["Category"]
            c_path = str(c.get("Category Path") or "").strip().lower()
            matched_set = (
                assigned_exact.get(c_name.lower())
                or (assigned_exact.get(c_path) if c_path else None)
                or assigned_leaf.get(c_name.split("/")[-1].strip().lower())
            )
            cat_assigned_out[c_name] = sorted(matched_set) if matched_set else []

    return {
        "ready": True,
        "attributes": catalog["all_attributes"],
        "global_attr_counts": catalog.get("global_attr_counts") or {},
        "category_attr_counts": catalog.get("category_attr_counts") or {},
        "categories": cat_rows,
        "category_assigned_attributes": cat_assigned_out,
        "has_category_attr_rules": bool(assigned_exact),
        "global_formats": formats_data["global_formats"],
        "category_formats": cat_fmts_map,
        "global_rule": g_rule,
        "category_rules": cat_rules_map,
        "global_compiled": g_compiled_summary,
        "category_compiled": cat_compiled_map,
        "format_runs": fmt_runs,
        "total_products": catalog["total_products"],
        "job_state": job_state,
    }


async def api_namegen_init(request: Request) -> JSONResponse:
    return JSONResponse(_build_namegen_init_payload())


async def api_namegen_formats(request: Request) -> JSONResponse:
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "Invalid JSON body."}, status_code=400)

    action = str((payload or {}).get("action") or "").strip().lower()
    scope = str((payload or {}).get("scope") or "global").strip().lower()
    category = str((payload or {}).get("category") or "").strip()

    if scope not in {"global", "category"}:
        return JSONResponse({"ok": False, "error": "Invalid scope."}, status_code=400)
    if scope == "category" and not category:
        return JSONResponse({"ok": False, "error": "Category is required for category scope."}, status_code=400)

    formats_data = _load_namegen_formats()
    now_str = time.strftime("%Y-%m-%d %H:%M:%S")
    scope_key = "global" if scope == "global" else f"cat:{category}"

    # --- Step-by-step Rule actions ---
    if action == "save_rule":
        raw_rule = payload.get("rule") if isinstance(payload.get("rule"), dict) else payload
        raw_rows = raw_rule.get("rows") if isinstance(raw_rule, dict) else None
        if isinstance(raw_rows, list) and len(raw_rows) == 0:
            dir_val = str(raw_rule.get("direction") or "top_to_bottom").strip().lower()
            if dir_val not in {"bottom_to_top", "top_to_bottom"}:
                dir_val = "top_to_bottom"
            if scope == "global":
                formats_data["global_rule"] = {"is_global": False, "direction": dir_val, "rows": []}
                _save_namegen_formats(formats_data)
                _clear_format_run_record(scope_key, "", clear_all_for_scope=True)
                return JSONResponse({"ok": True, "rule": formats_data["global_rule"], "state": _build_namegen_init_payload()})
            formats_data.setdefault("category_rules", {}).pop(category, None)
            _save_namegen_formats(formats_data)
            _clear_format_run_record(scope_key, "", clear_all_for_scope=True, category=category)
            return JSONResponse({"ok": True, "rule": None, "state": _build_namegen_init_payload()})

        ok, err_msg, clean_rule = validate_rule_config(raw_rule)
        if not ok:
            return JSONResponse({"ok": False, "error": err_msg}, status_code=400)
        if scope == "global":
            clean_rule["is_global"] = bool(payload.get("is_global", True))
            formats_data["global_rule"] = clean_rule
        else:
            clean_rule["is_global"] = False
            formats_data.setdefault("category_rules", {})[category] = clean_rule
        _save_namegen_formats(formats_data)
        _clear_format_run_record(scope_key, "", clear_all_for_scope=True, category=category)
        return JSONResponse({"ok": True, "rule": clean_rule, "state": _build_namegen_init_payload()})

    if action == "set_direction":
        direction = str(payload.get("direction") or "top_to_bottom").strip().lower()
        if direction not in {"bottom_to_top", "top_to_bottom"}:
            return JSONResponse({"ok": False, "error": "Invalid combination direction."}, status_code=400)
        if scope == "global":
            g_rule = formats_data.setdefault("global_rule", {"is_global": False, "direction": direction, "rows": []})
            g_rule["direction"] = direction
        else:
            eff_rule, inherited = _namegen_effective_rule(formats_data, category)
            if not eff_rule.get("rows"):
                return JSONResponse({"ok": False, "error": "Add rule rows before setting combination direction."}, status_code=400)
            cat_rule = {
                "is_global": False,
                "direction": direction,
                "rows": [dict(r) for r in eff_rule["rows"]],
            }
            formats_data.setdefault("category_rules", {})[category] = cat_rule
        _save_namegen_formats(formats_data)
        return JSONResponse({"ok": True, "state": _build_namegen_init_payload()})

    if action == "set_global_rule":
        if scope != "global":
            return JSONResponse(
                {"ok": False, "error": "Cannot make a rule global from a category view."},
                status_code=400,
            )
        g_rule = formats_data.get("global_rule") or {}
        if not (g_rule.get("rows")):
            return JSONResponse({"ok": False, "error": "Save at least one rule row before setting Global."}, status_code=400)
        g_rule["is_global"] = bool(payload.get("is_global", True))
        formats_data["global_rule"] = g_rule
        _save_namegen_formats(formats_data)
        return JSONResponse({"ok": True, "state": _build_namegen_init_payload()})

    if action == "reset_category_rule":
        if scope != "category":
            return JSONResponse({"ok": False, "error": "Reset category rule applies to category scope only."}, status_code=400)
        formats_data.setdefault("category_rules", {}).pop(category, None)
        _save_namegen_formats(formats_data)
        _clear_format_run_record(scope_key, "", clear_all_for_scope=True, category=category)
        return JSONResponse({"ok": True, "state": _build_namegen_init_payload()})

    if scope == "global":
        target_list: List[Dict[str, Any]] = formats_data["global_formats"]
    else:
        target_list = formats_data["category_formats"].setdefault(category, [])

    if action == "create":
        ok, err_msg, norm_tokens = validate_format_tokens(payload.get("tokens"))
        if not ok:
            return JSONResponse({"ok": False, "error": err_msg}, status_code=400)
        sig = format_signature(norm_tokens)
        if any(f.get("signature") == sig for f in target_list):
            return JSONResponse({"ok": False, "error": "Duplicate format: this exact format already exists."}, status_code=400)
        new_id = f"fmt_{uuid.uuid4().hex[:10]}"
        new_fmt: Dict[str, Any] = {
            "id": new_id,
            "tokens": norm_tokens,
            "label": format_display_label(norm_tokens),
            "signature": sig,
            "is_global": bool(payload.get("is_global")) if scope == "global" else False,
            "created_at": now_str,
            "updated_at": now_str,
        }
        target_list.append(new_fmt)
        _save_namegen_formats(formats_data)
        return JSONResponse({"ok": True, "format": new_fmt, "state": _build_namegen_init_payload()})

    if action == "update":
        fmt_id = str(payload.get("format_id") or "").strip()
        ok, err_msg, norm_tokens = validate_format_tokens(payload.get("tokens"))
        if not ok:
            return JSONResponse({"ok": False, "error": err_msg}, status_code=400)
        sig = format_signature(norm_tokens)

        existing = next((f for f in target_list if f.get("id") == fmt_id), None)
        if existing is None:
            # Editing an inherited global template from inside a category clones it into a category format
            if scope == "category" and len(target_list) == 0 and any(
                gf.get("id") == fmt_id for gf in formats_data["global_formats"]
            ):
                new_id = f"fmt_{uuid.uuid4().hex[:10]}"
                cloned_fmt: Dict[str, Any] = {
                    "id": new_id,
                    "tokens": norm_tokens,
                    "label": format_display_label(norm_tokens),
                    "signature": sig,
                    "is_global": False,
                    "created_at": now_str,
                    "updated_at": now_str,
                }
                target_list.append(cloned_fmt)
                _save_namegen_formats(formats_data)
                return JSONResponse({"ok": True, "format": cloned_fmt, "state": _build_namegen_init_payload()})
            return JSONResponse({"ok": False, "error": "Format not found."}, status_code=404)

        if any(f.get("id") != fmt_id and f.get("signature") == sig for f in target_list):
            return JSONResponse({"ok": False, "error": "Duplicate format: this exact format already exists."}, status_code=400)

        existing["tokens"] = norm_tokens
        existing["label"] = format_display_label(norm_tokens)
        existing["signature"] = sig
        existing["updated_at"] = now_str
        _save_namegen_formats(formats_data)
        _clear_format_run_record(scope_key, fmt_id)
        return JSONResponse({"ok": True, "format": existing, "state": _build_namegen_init_payload()})

    if action == "delete":
        fmt_id = str(payload.get("format_id") or "").strip()
        before_len = len(target_list)
        remaining_list = [f for f in target_list if f.get("id") != fmt_id]
        if len(remaining_list) == before_len:
            return JSONResponse({"ok": False, "error": "Format not found."}, status_code=404)
        if scope == "global":
            formats_data["global_formats"] = remaining_list
            _save_namegen_formats(formats_data)
            _clear_format_run_record(scope_key, fmt_id, clear_all_for_scope=(len(remaining_list) == 0))
        else:
            if remaining_list:
                formats_data["category_formats"][category] = remaining_list
                _save_namegen_formats(formats_data)
                _clear_format_run_record(scope_key, fmt_id)
            else:
                formats_data["category_formats"].pop(category, None)
                _save_namegen_formats(formats_data)
                _clear_format_run_record(scope_key, fmt_id, clear_all_for_scope=True, category=category)
        return JSONResponse({"ok": True, "state": _build_namegen_init_payload()})

    if action == "set_global":
        if scope != "global":
            return JSONResponse(
                {"ok": False, "error": "Cannot make a format global from a category view."},
                status_code=400,
            )
        req_ids = [str(fid).strip() for fid in (payload.get("format_ids") or []) if str(fid).strip()]
        if not req_ids:
            return JSONResponse({"ok": False, "error": "Select at least one format to set as Global."}, status_code=400)
        req_set = set(req_ids)
        if not any(f.get("id") in req_set for f in target_list):
            return JSONResponse({"ok": False, "error": "Selected format not found."}, status_code=404)
        for f in target_list:
            f["is_global"] = f.get("id") in req_set
        _save_namegen_formats(formats_data)
        return JSONResponse({"ok": True, "state": _build_namegen_init_payload()})

    if action == "reorder":
        req_ids = [str(fid).strip() for fid in (payload.get("format_ids") or []) if str(fid).strip()]
        by_id = {f["id"]: f for f in target_list}
        reordered = [by_id[fid] for fid in req_ids if fid in by_id]
        for f in target_list:
            if f["id"] not in req_ids:
                reordered.append(f)
        if scope == "global":
            formats_data["global_formats"] = reordered
        else:
            formats_data["category_formats"][category] = reordered
        _save_namegen_formats(formats_data)
        return JSONResponse({"ok": True, "state": _build_namegen_init_payload()})

    return JSONResponse({"ok": False, "error": f"Unknown action: {action}"}, status_code=400)


async def api_namegen_run(request: Request) -> JSONResponse:
    global _NAMEGEN_JOB_THREAD, _NAMEGEN_STOP_EVENT, _NAMEGEN_JOB_ID
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "Invalid JSON body."}, status_code=400)

    scope = str((payload or {}).get("scope") or "global").strip().lower()
    category = str((payload or {}).get("category") or "").strip()
    selected_ids = [str(fid).strip() for fid in ((payload or {}).get("format_ids") or []) if str(fid).strip()]

    if scope not in {"global", "category"}:
        return JSONResponse({"ok": False, "error": "Invalid scope."}, status_code=400)
    if scope == "category" and not category:
        return JSONResponse({"ok": False, "error": "Missing category."}, status_code=400)

    formats_data = _load_namegen_formats()
    eff_rule, _ = _namegen_effective_rule(formats_data, "" if scope == "global" else category)
    compiled_rule_formats = compile_rule_formats(eff_rule)["formats"] if eff_rule.get("rows") else []
    if compiled_rule_formats:
        if selected_ids:
            selected_set = set(selected_ids)
            ordered_formats = [f for f in compiled_rule_formats if f.get("id") in selected_set]
            if not ordered_formats:
                ordered_formats = compiled_rule_formats
        else:
            ordered_formats = compiled_rule_formats
    else:
        if not selected_ids:
            return JSONResponse({"ok": False, "error": "Please build at least one rule row or select format(s) to run."}, status_code=400)
        avail_formats, _ = _namegen_effective_formats(formats_data, "" if scope == "global" else category)
        selected_set = set(selected_ids)
        ordered_formats = [f for f in avail_formats if f.get("id") in selected_set]
    if not ordered_formats:
        return JSONResponse({"ok": False, "error": "Selected formats were not found."}, status_code=404)

    with _NAMEGEN_JOB_LOCK:
        if _NAMEGEN_JOB_THREAD is not None and _NAMEGEN_JOB_THREAD.is_alive():
            return JSONResponse({"ok": False, "error": "A name generation process is already running."}, status_code=409)
        _NAMEGEN_JOB_ID += 1
        job_id = _NAMEGEN_JOB_ID
        stop_event = threading.Event()
        _NAMEGEN_STOP_EVENT = stop_event
        ordered_ids = [str(f["id"]) for f in ordered_formats]
        _NAMEGEN_JOB_STATE.update(
            {
                "running": True,
                "job_id": job_id,
                "scope": scope,
                "category": category,
                "active_format_id": ordered_ids[0],
                "queued_format_ids": ordered_ids[1:],
                "completed_format_ids": [],
                "processed": 0,
                "total": 0,
                "message": "Loading product data...",
                "error": "",
                "format_reports": [],
            }
        )
        t = threading.Thread(
            target=_run_namegen_job_thread,
            args=(job_id, stop_event, scope, category, ordered_formats),
            daemon=True,
        )
        _NAMEGEN_JOB_THREAD = t
        t.start()

    return JSONResponse({"ok": True, "job_id": job_id})


async def api_namegen_status(request: Request) -> JSONResponse:
    with _NAMEGEN_JOB_LOCK:
        job_state = dict(_NAMEGEN_JOB_STATE)
    cat_stats, fmt_runs = _read_namegen_summary_state()
    return JSONResponse(
        {
            "ok": True,
            "job_state": job_state,
            "category_stats": cat_stats,
            "format_runs": fmt_runs,
        }
    )


async def api_namegen_stop(request: Request) -> JSONResponse:
    global _NAMEGEN_JOB_THREAD, _NAMEGEN_STOP_EVENT, _NAMEGEN_JOB_ID
    with _NAMEGEN_JOB_LOCK:
        if _NAMEGEN_STOP_EVENT is not None:
            _NAMEGEN_STOP_EVENT.set()
        _NAMEGEN_JOB_ID += 1
        _NAMEGEN_JOB_THREAD = None
        _NAMEGEN_STOP_EVENT = None
        _NAMEGEN_JOB_STATE.update(
            {
                "running": False,
                "active_format_id": None,
                "queued_format_ids": [],
                "message": "Processing stopped by user.",
            }
        )
        job_state = dict(_NAMEGEN_JOB_STATE)
    return JSONResponse({"ok": True, "job_state": job_state})


def _parse_missing_attr_rules(query_params) -> List[Tuple[str, str]]:
    """Parse `missing_attr=AttrName:green|red|grey` query params into (attr_lower, color) pairs."""
    rules: List[Tuple[str, str]] = []
    for raw in query_params.getlist("missing_attr"):
        s = str(raw or "").strip()
        if ":" not in s:
            continue
        attr_name, color = s.rsplit(":", 1)
        attr_lower = attr_name.strip().lower()
        color_norm = color.strip().lower()
        if attr_lower and color_norm in ("green", "red", "grey"):
            rules.append((attr_lower, color_norm))
    return rules


def _matches_missing_attr_rules(
    r: Optional[Dict[str, Any]],
    rules: List[Tuple[str, str]],
    prod: Optional[Dict[str, Any]] = None,
    compare_ctx: Optional[Dict[str, Any]] = None,
) -> bool:
    """Return True if product matches Attribute filter rules (`green` matched, `red` unmatched, `grey` missing)."""
    if not rules:
        return True
    if not r:
        return False

    if prod is not None and compare_ctx is not None and compare_ctx.get("has_explorer"):
        placed = r.get("placed") if isinstance(r.get("placed"), list) else []
        _, _, compare_rows = _compute_product_compare_rows(
            wid=str(prod.get("wid") or ""),
            orig_name=str(prod.get("name") or ""),
            cat_str=str(prod.get("category") or ""),
            placed=placed,
            ctx=compare_ctx,
        )
        if compare_rows:
            status_map: Dict[str, str] = {}
            for cr in compare_rows:
                kl = str(cr.get("attribute") or "").strip().lower()
                st = cr.get("status")
                if st == "matched":
                    status_map[kl] = "green"
                elif st == "unmatched":
                    status_map[kl] = "red"
                elif st == "missing":
                    status_map[kl] = "grey"
            for attr_lower, color in rules:
                if status_map.get(attr_lower) != color:
                    return False
            return True

    attr_has_val: Dict[str, bool] = {}
    for part in (r.get("placed") or []):
        if part.get("type") != "attr":
            continue
        a_key = str(part.get("attribute") or "").strip().lower()
        if not a_key:
            continue
        has_val = bool(str(part.get("value") or "").strip()) and part.get("status") != "empty"
        attr_has_val[a_key] = attr_has_val.get(a_key, False) or has_val

    for attr_lower, color in rules:
        if attr_lower not in attr_has_val:
            return False
        if color == "green" and not attr_has_val[attr_lower]:
            return False
        if color in ("red", "grey") and attr_has_val[attr_lower]:
            return False
    return True


def _parse_presence_attr_rules(query_params) -> List[Tuple[str, str]]:
    """Parse `presence_attr=AttrName:green|red` query params into (attr_lower, color) pairs."""
    rules: List[Tuple[str, str]] = []
    for raw in query_params.getlist("presence_attr"):
        s = str(raw or "").strip()
        if ":" not in s:
            continue
        attr_name, color = s.rsplit(":", 1)
        attr_lower = attr_name.strip().lower()
        color_norm = color.strip().lower()
        if attr_lower and color_norm in ("green", "red"):
            rules.append((attr_lower, color_norm))
    return rules


def _matches_presence_attr_rules(
    r: Optional[Dict[str, Any]],
    prod: Dict[str, Any],
    rules: List[Tuple[str, str]],
) -> bool:
    """
    Return True if product satisfies format-attribute Presence rules:
      - `green`: attribute was actually used in the generated name (`used` / `fallback_used` / `deduplicated`)
      - `red`: attribute is `empty` or `skipped_priority` (not used in the generated name)
    """
    if not rules:
        return True

    if r is not None:
        placed_map: Dict[str, bool] = {}
        for part in (r.get("placed") or []):
            if part.get("type") != "attr":
                continue
            a_key = str(part.get("attribute") or "").strip().lower()
            if not a_key:
                continue
            is_used = bool(str(part.get("value") or "").strip()) and part.get("status") in {"used", "fallback_used", "deduplicated"}
            placed_map[a_key] = placed_map.get(a_key, False) or is_used

        for attr_lower, color in rules:
            is_present = placed_map.get(attr_lower, False)
            if color == "green" and not is_present:
                return False
            if color == "red" and is_present:
                return False
        return True

    specs_lower = prod.get("specs_lower") or {}
    for attr_lower, color in rules:
        _, cv = resolve_product_attr_value(specs_lower, attr_lower)
        is_present = bool(cv)
        if color == "green" and not is_present:
            return False
        if color == "red" and is_present:
            return False
    return True


async def api_namegen_products(request: Request) -> JSONResponse:
    catalog = _get_namegen_catalog()
    if catalog is None:
        return JSONResponse({"ready": False, "items": []})

    category = request.query_params.get("category", "").strip()
    format_ids = [f.strip() for f in request.query_params.getlist("format_id") if f.strip()]
    missing_rules = _parse_missing_attr_rules(request.query_params)
    presence_rules = _parse_presence_attr_rules(request.query_params)
    dup_view = request.query_params.get("dup_view", "all").strip().lower()
    if dup_view not in {"all", "unique", "duplicate", "duplicate_group"}:
        dup_view = "all"
    q = request.query_params.get("q", "").strip().lower()
    limit = max(1, min(500, int(request.query_params.get("limit", "50"))))

    base_prods = catalog["by_category"].get(category, []) if category else catalog["products"]
    used_scope, res_map = _resolve_scope_run_results(category)
    has_run = used_scope is not None
    compare_ctx = _build_explorer_compare_ctx() if (missing_rules or has_run) else None

    used_attr_names: List[str] = []
    used_attr_seen: Set[str] = set()

    def _track_used_attrs(r_obj: Optional[Dict[str, Any]], prod_obj: Optional[Dict[str, Any]] = None) -> None:
        if r_obj:
            for part in (r_obj.get("placed") or []):
                if part.get("type") != "attr":
                    continue
                if part.get("status") in {"used", "fallback_used"} and str(part.get("value") or "").strip():
                    al = str(part.get("attribute") or "").strip()
                    if al and al.lower() not in used_attr_seen:
                        used_attr_seen.add(al.lower())
                        used_attr_names.append(al)
        if prod_obj is not None and compare_ctx is not None and compare_ctx.get("has_explorer"):
            wid_s = str(prod_obj.get("wid") or "").strip()
            orig_low = str(prod_obj.get("name") or "").strip().lower()
            pair = compare_ctx["by_wid"].get(wid_s) if wid_s else None
            if pair is None and orig_low:
                pair = compare_ctx["by_name"].get(orig_low)
            if pair is not None:
                for raw_json in pair:
                    if not raw_json or raw_json == "{}":
                        continue
                    try:
                        obj = json.loads(raw_json)
                        if isinstance(obj, dict):
                            for k, v in obj.items():
                                ks = str(k or "").strip()
                                if ks and str(v or "").strip() and ks.lower() not in used_attr_seen:
                                    used_attr_seen.add(ks.lower())
                                    used_attr_names.append(ks)
                    except Exception:
                        pass

    if format_ids:
        if not has_run:
            return JSONResponse(
                {
                    "ready": True,
                    "mode": "formats",
                    "has_run": False,
                    "format_not_run": True,
                    "total_items": 0,
                    "showing_items": 0,
                    "total_products_in_scope": len(base_prods),
                    "items": [],
                }
            )
        fmt_set = set(format_ids)
        _, all_fmt_runs = _read_namegen_summary_state()
        scope_ran_ids = set((all_fmt_runs.get(used_scope) or {}).keys())
        any_fmt_ran = bool(fmt_set & scope_ran_ids)
        filtered: List[Dict[str, Any]] = []
        matched_any_for_fmt = False
        for prod in base_prods:
            r = res_map.get(prod["idx"])
            if not r or r["format_id"] not in fmt_set:
                continue
            matched_any_for_fmt = True
            if not r["is_unique"]:
                continue
            if q:
                if (
                    q not in prod["wid"].lower()
                    and q not in r["generated_name"].lower()
                    and q not in prod["name"].lower()
                ):
                    continue
            _track_used_attrs(r, prod)
            if missing_rules and not _matches_missing_attr_rules(r, missing_rules, prod=prod, compare_ctx=compare_ctx):
                continue
            if presence_rules and not _matches_presence_attr_rules(r, prod, presence_rules):
                continue
            filtered.append(_serialize_namegen_product_row(prod, r))

        sliced = filtered[:limit]
        _attach_explorer_compare_fields(sliced)
        return JSONResponse(
            {
                "ready": True,
                "mode": "formats",
                "has_run": True,
                "format_not_run": (not any_fmt_ran) and (not matched_any_for_fmt) and (not q) and (not missing_rules) and (not presence_rules),
                "total_items": len(filtered),
                "showing_items": len(sliced),
                "total_products_in_scope": len(base_prods),
                "all_count": len(filtered),
                "unique_count": len(filtered),
                "duplicate_products_count": 0,
                "duplicate_group_count": 0,
                "dup_view": "unique",
                "used_filter_attributes": used_attr_names,
                "items": sliced,
            }
        )

    # No format selected
    serialized_all: List[Dict[str, Any]] = []
    for prod in base_prods:
        r = res_map.get(prod["idx"]) if has_run else None
        if has_run and (category or len(base_prods) <= 20000):
            _track_used_attrs(r, prod)
        if missing_rules and not _matches_missing_attr_rules(r, missing_rules, prod=prod, compare_ctx=compare_ctx):
            continue
        if presence_rules and not _matches_presence_attr_rules(r, prod, presence_rules):
            continue
        item = _serialize_namegen_product_row(prod, r)
        if q:
            if (
                q not in prod["wid"].lower()
                and q not in item["display_name"].lower()
                and q not in prod["name"].lower()
            ):
                continue
        serialized_all.append(item)

    all_count = len(serialized_all)

    def _filter_grouped_entries(entries_list: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if dup_view == "unique":
            return [e for e in entries_list if not e.get("is_group")]
        if dup_view in {"duplicate", "duplicate_group"}:
            return [e for e in entries_list if e.get("is_group")]
        return entries_list

    if category or dup_view != "all":
        entries, unique_cnt, dup_group_cnt = build_grouped_products_view(serialized_all, children_preview_limit=50)
        dup_prod_cnt = sum(int(e.get("count") or 0) for e in entries if e.get("is_group"))
        visible_entries = _filter_grouped_entries(entries)
        sliced_entries = visible_entries[:limit]
        _attach_explorer_compare_fields(sliced_entries)
        return JSONResponse(
            {
                "ready": True,
                "mode": "grouped",
                "has_run": has_run,
                "total_items": len(visible_entries),
                "showing_items": len(sliced_entries),
                "total_products_in_scope": len(base_prods),
                "all_count": all_count,
                "unique_count": unique_cnt,
                "duplicate_products_count": dup_prod_cnt,
                "duplicate_group_count": dup_group_cnt,
                "dup_view": dup_view,
                "used_filter_attributes": used_attr_names,
                "items": sliced_entries,
            }
        )

    sliced_glob = serialized_all[:limit]
    _attach_explorer_compare_fields(sliced_glob)
    unique_glob = 0
    dup_prod_glob = 0
    dup_grp_glob = 0
    if has_run:
        key_cnts: Dict[str, int] = {}
        for x in serialized_all:
            disp_s = str(x.get("display_name") or "").strip()
            gk = normalize_name_key(disp_s) if disp_s else "__empty__"
            key_cnts[gk] = key_cnts.get(gk, 0) + 1
        for cnt_v in key_cnts.values():
            if cnt_v == 1:
                unique_glob += 1
            else:
                dup_grp_glob += 1
                dup_prod_glob += cnt_v
    return JSONResponse(
        {
            "ready": True,
            "mode": "global",
            "has_run": has_run,
            "total_items": all_count,
            "showing_items": len(sliced_glob),
            "total_products_in_scope": len(base_prods),
            "all_count": all_count,
            "unique_count": unique_glob,
            "duplicate_products_count": dup_prod_glob,
            "duplicate_group_count": dup_grp_glob,
            "dup_view": dup_view,
            "used_filter_attributes": used_attr_names,
            "items": sliced_glob,
        }
    )


async def api_namegen_group_items(request: Request) -> JSONResponse:
    """Return paginated items inside a specific duplicate name group for a category."""
    catalog = _get_namegen_catalog()
    if catalog is None:
        return JSONResponse({"ok": False, "items": []}, status_code=404)

    category = request.query_params.get("category", "").strip()
    group_key = request.query_params.get("group_key", "").strip()
    missing_rules = _parse_missing_attr_rules(request.query_params)
    presence_rules = _parse_presence_attr_rules(request.query_params)
    q = request.query_params.get("q", "").strip().lower()
    offset = max(0, int(request.query_params.get("offset", "0")))
    limit = max(1, min(500, int(request.query_params.get("limit", "100"))))

    base_prods = catalog["by_category"].get(category, [])
    used_scope, res_map = _resolve_scope_run_results(category)
    has_run = used_scope is not None
    compare_ctx = _build_explorer_compare_ctx() if missing_rules else None

    matched_items: List[Dict[str, Any]] = []
    for prod in base_prods:
        r = res_map.get(prod["idx"]) if has_run else None
        if missing_rules and not _matches_missing_attr_rules(r, missing_rules, prod=prod, compare_ctx=compare_ctx):
            continue
        if presence_rules and not _matches_presence_attr_rules(r, prod, presence_rules):
            continue
        item = _serialize_namegen_product_row(prod, r)
        if q:
            if (
                q not in prod["wid"].lower()
                and q not in item["display_name"].lower()
                and q not in prod["name"].lower()
            ):
                continue
        disp = str(item.get("display_name") or "").strip()
        item_gkey = normalize_name_key(disp) if disp else "__empty__"
        if item_gkey == group_key:
            matched_items.append(item)

    sliced = matched_items[offset : offset + limit]
    _attach_explorer_compare_fields(sliced)
    return JSONResponse(
        {
            "ok": True,
            "total": len(matched_items),
            "offset": offset,
            "items": sliced,
            "has_more": (offset + len(sliced)) < len(matched_items),
        }
    )


async def api_namegen_export(request: Request) -> FileResponse | JSONResponse:
    """Export products with generated names, uniqueness, format used, and all enabled_products fields to XLSX."""
    catalog = _get_namegen_catalog()
    if catalog is None:
        return JSONResponse({"ok": False, "error": "enabled_products.xlsx not found."}, status_code=404)

    category = request.query_params.get("category", "").strip()
    format_ids = [f.strip() for f in request.query_params.getlist("format_id") if f.strip()]
    missing_rules = _parse_missing_attr_rules(request.query_params)
    presence_rules = _parse_presence_attr_rules(request.query_params)
    dup_view = request.query_params.get("dup_view", "all").strip().lower()
    if dup_view not in {"all", "unique", "duplicate", "duplicate_group"}:
        dup_view = "all"
    q = request.query_params.get("q", "").strip().lower()

    base_prods = catalog["by_category"].get(category, []) if category else catalog["products"]
    used_scope, res_map = _resolve_scope_run_results(category)
    has_run = used_scope is not None
    fmt_set = set(format_ids)
    compare_ctx = _build_explorer_compare_ctx() if missing_rules else None

    master = _get_product_master_lookup()
    cat_id_idx: Optional[int] = None
    all_rows: List[Tuple[Any, ...]] = []
    if master is not None and master["headers"]:
        hdr_low = {str(h).strip().lower(): i for i, h in enumerate(master["headers"]) if h}
        cat_id_idx = hdr_low.get("category id") if hdr_low.get("category id") is not None else hdr_low.get("category_id")
        all_rows = master.get("all_rows") or []

    all_headers = [
        "PRODUCT ID",
        "PRODUCT NAME",
        "CATEGORY ID",
        "PRODUCT CATEGORY",
        "PRODUCT CATEGORY PATH",
        "BRAND",
        "WEB ID",
        "PRODUCT URL",
        "GENERATED PRODUCT NAME",
        "IS UNIQUE",
        "DUPLICATE COUNT",
        "FORMAT USED",
        "FORMAT ATTRIBUTES USED",
        "DUPLICATE ID",
    ]

    cat_slug = _slugify_part(category, 32) if category else "global"
    ts = time.strftime("%Y%m%d_%H%M%S")
    export_filename = f"name_gen_{cat_slug}_{ts}.xlsx"

    fd, tmp_name = tempfile.mkstemp(prefix="namegen_export_", suffix=".xlsx")
    os.close(fd)
    tmp_path = Path(tmp_name)

    try:
        wb = openpyxl.Workbook(write_only=True)
        ws = wb.create_sheet(title="Generated Product Names")
        header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF")
        header_align = Alignment(horizontal="left", vertical="center")
        grey_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
        white_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")

        header_cells = []
        for h in all_headers:
            cell = WriteOnlyCell(ws, value=h)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = header_align
            header_cells.append(cell)
        ws.append(header_cells)

        groups_by_key: Dict[str, List[Tuple[Dict[str, Any], Optional[Dict[str, Any]]]]] = {}
        order_keys: List[str] = []
        for prod in base_prods:
            r = res_map.get(prod["idx"]) if has_run else None
            if fmt_set:
                if not r or r["format_id"] not in fmt_set or not r["is_unique"]:
                    continue
            if missing_rules and not _matches_missing_attr_rules(r, missing_rules, prod=prod, compare_ctx=compare_ctx):
                continue
            if presence_rules and not _matches_presence_attr_rules(r, prod, presence_rules):
                continue
            gen_name = r["generated_name"] if r else ""
            disp_name = gen_name if r is not None else prod["name"]
            if q:
                if (
                    q not in prod["wid"].lower()
                    and q not in disp_name.lower()
                    and q not in prod["name"].lower()
                ):
                    continue
            ds = str(disp_name or "").strip()
            gk = normalize_name_key(ds) if ds else "__empty__"
            if gk not in groups_by_key:
                groups_by_key[gk] = []
                order_keys.append(gk)
            groups_by_key[gk].append((prod, r))

        dup_id_seq = 0
        for gk in order_keys:
            bucket = groups_by_key[gk]
            if not fmt_set:
                if dup_view == "unique" and len(bucket) > 1:
                    continue
                if dup_view in {"duplicate", "duplicate_group"} and len(bucket) <= 1:
                    continue
            dup_id_seq += 1
            row_fill = grey_fill if (dup_id_seq % 2 == 1) else white_fill

            for prod, r in bucket:
                gen_name = r["generated_name"] if r else ""
                p_idx = prod["idx"]
                cat_id_val = ""
                if cat_id_idx is not None and all_rows and p_idx < len(all_rows) and cat_id_idx < len(all_rows[p_idx]):
                    cat_id_val = _clean_cell_str(all_rows[p_idx][cat_id_idx])

                placed_str = ""
                if r and r["placed"]:
                    placed_parts = []
                    for p_item in r["placed"]:
                        st = p_item.get("status")
                        if st in {"used", "fallback_used"}:
                            placed_parts.append(f"{p_item.get('attribute')}: {p_item.get('value')}")
                        elif st == "fixed":
                            placed_parts.append(f"[{p_item.get('value')}]")
                    placed_str = " | ".join(placed_parts)

                row_vals = [
                    _sanitize_excel_cell(prod["pid"]),
                    _sanitize_excel_cell(prod["name"]),
                    _sanitize_excel_cell(cat_id_val),
                    _sanitize_excel_cell("" if prod["category"] == "(Uncategorized)" else prod["category"]),
                    _sanitize_excel_cell(prod["category_path"]),
                    _sanitize_excel_cell(prod["brand"]),
                    _sanitize_excel_cell(prod["wid"]),
                    _sanitize_excel_cell(prod["url"]),
                    _sanitize_excel_cell(gen_name),
                    "Yes" if (r and r["is_unique"]) else ("No" if r else ""),
                    int(r["duplicate_count"]) if r else len(bucket),
                    _sanitize_excel_cell(r["format_label"] if r else ""),
                    _sanitize_excel_cell(placed_str),
                    dup_id_seq,
                ]
                styled_row = []
                for v in row_vals:
                    c = WriteOnlyCell(ws, value=v)
                    c.fill = row_fill
                    styled_row.append(c)
                ws.append(styled_row)

        wb.save(tmp_path)
    except Exception:
        _cleanup_temp_file(tmp_path)
        raise

    return FileResponse(
        path=str(tmp_path),
        filename=export_filename,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        background=BackgroundTask(_cleanup_temp_file, tmp_path),
    )


async def api_get_ignored_words(_request: Request) -> JSONResponse:
    """Return current and default ignored derived Collection words."""
    return JSONResponse(
        {
            "ok": True,
            "words": _load_ignored_derived_words(),
            "default_words": list(DEFAULT_IGNORED_DERIVED_WORDS),
        }
    )


async def api_save_ignored_words(request: Request) -> JSONResponse:
    """Save custom ignored derived words or reset to default ('Furniture')."""
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    action = str(payload.get("action") or "save").strip().lower()
    if action == "default":
        saved = _save_ignored_derived_words(list(DEFAULT_IGNORED_DERIVED_WORDS))
        return JSONResponse(
            {
                "ok": True,
                "words": saved,
                "default_words": list(DEFAULT_IGNORED_DERIVED_WORDS),
                "message": "Reset to default ignored words.",
            }
        )
    raw_words = payload.get("words")
    if isinstance(raw_words, list):
        items = [str(x) for x in raw_words]
    else:
        items = [str(payload.get("text") or "")]
    saved = _save_ignored_derived_words(items)
    return JSONResponse(
        {
            "ok": True,
            "words": saved,
            "default_words": list(DEFAULT_IGNORED_DERIVED_WORDS),
            "message": f"Saved {len(saved)} ignored word(s).",
        }
    )


async def api_explorer_attr_positions(request: Request) -> JSONResponse:
    """Save updated `POSITION` values for a category into `1sb-category_attributes.xlsx`."""
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "Invalid JSON body."}, status_code=400)

    category = str((payload or {}).get("category") or "").strip()
    ordered_attrs = [str(a).strip() for a in ((payload or {}).get("ordered_attributes") or []) if str(a).strip()]
    if not category:
        return JSONResponse({"ok": False, "error": "Category is required."}, status_code=400)
    if not ordered_attrs:
        return JSONResponse({"ok": False, "error": "No attributes provided to save."}, status_code=400)

    _attr_p, cat_attrs_path, _prod_p = _find_detail_source_files()
    if cat_attrs_path is None or not cat_attrs_path.exists():
        return JSONResponse({"ok": False, "error": "1sb-category_attributes.xlsx not found."}, status_code=404)

    order_rank: Dict[str, int] = {}
    for idx, a_name in enumerate(ordered_attrs):
        al = a_name.lower()
        if al not in order_rank:
            order_rank[al] = idx + 1
        # Also map reverse label -> attribute name if applicable
        for k_code, lbl in APPROVED_ATTR_TO_EXTRACTED_LABEL.items():
            if lbl.strip().lower() == al and k_code not in order_rank:
                order_rank[k_code] = idx + 1

    cat_low = category.lower()
    cat_leaf = cat_low.split("/")[-1].strip()
    updated_rows = 0

    with _CAT_PLACEHOLDER_LOCK:
        wb = openpyxl.load_workbook(cat_attrs_path)
        ws = wb.active
        headers = [str(ws.cell(1, c).value or "").strip() for c in range(1, ws.max_column + 1)]
        hdr_low = {h.lower(): idx + 1 for idx, h in enumerate(headers) if h}
        cat_col_i = hdr_low.get("category") or hdr_low.get("category path")
        aname_col_i = hdr_low.get("attribute name") or hdr_low.get("attribute_name")
        pos_col_i = hdr_low.get("position")
        if not (cat_col_i and aname_col_i):
            wb.close()
            return JSONResponse({"ok": False, "error": "Required columns (CATEGORY, ATTRIBUTE NAME) missing in xlsx."}, status_code=400)
        if not pos_col_i:
            pos_col_i = ws.max_column + 1
            ws.cell(1, pos_col_i, value="POSITION")

        exact_row_indices: List[int] = []
        leaf_row_indices: List[int] = []
        for r_i in range(2, ws.max_row + 1):
            c_val = str(ws.cell(r_i, cat_col_i).value or "").strip().lower()
            if not c_val:
                continue
            if c_val == cat_low:
                exact_row_indices.append(r_i)
            elif c_val.split("/")[-1].strip() == cat_leaf:
                leaf_row_indices.append(r_i)

        target_rows = exact_row_indices if exact_row_indices else leaf_row_indices
        for r_i in target_rows:
            a_val = str(ws.cell(r_i, aname_col_i).value or "").strip().lower()
            if a_val in order_rank:
                ws.cell(r_i, pos_col_i, value=int(order_rank[a_val]))
                updated_rows += 1

        tmp_xlsx = cat_attrs_path.with_suffix(".tmp.xlsx")
        wb.save(tmp_xlsx)
        wb.close()
        tmp_xlsx.replace(cat_attrs_path)
        _CAT_PLACEHOLDER_CACHE["mtime_key"] = None
    return JSONResponse(
        {
            "ok": True,
            "updated_rows": updated_rows,
            "message": f"Saved attribute positions for '{category}'. Click Run in header to re-process this category.",
        }
    )


async def api_explorer_rerun_category(request: Request) -> JSONResponse:
    """Trigger a single-category extraction rerun without modifying other categories."""
    global _EXPLORER_RERUN_JOB_ID
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "Invalid JSON body."}, status_code=400)

    category = str((payload or {}).get("category") or "").strip()
    if not category:
        return JSONResponse({"ok": False, "error": "Select a single category to rerun."}, status_code=400)

    with _EXPLORER_RERUN_LOCK:
        if _EXPLORER_RERUN_STATE["running"]:
            return JSONResponse({"ok": False, "error": "A category rerun is already in progress."}, status_code=409)
        _EXPLORER_RERUN_JOB_ID += 1
        job_id = _EXPLORER_RERUN_JOB_ID
        _EXPLORER_RERUN_STATE.update(
            {
                "running": True,
                "job_id": job_id,
                "category": category,
                "message": f"Re-processing '{category}'...",
                "error": "",
                "finished_at": "",
            }
        )
        t = threading.Thread(
            target=_run_explorer_single_category_thread,
            args=(category, job_id),
            daemon=True,
        )
        t.start()
    return JSONResponse({"ok": True, "job_id": job_id, "category": category})


_GLOBAL_FORMATS_CACHE: Dict[str, Any] = {"mtime": None, "rows": []}


def _get_explorer_global_formats(selected_cats: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """Load cached Global Formats from `category-global-formats.xlsx`, optionally filtered by `selected_cats`."""
    p_gf = OUTPUT_DIR / "category-global-formats.xlsx"
    if not p_gf.exists():
        return []
    mtime = p_gf.stat().st_mtime
    with _CACHE_LOCK:
        if _GLOBAL_FORMATS_CACHE["mtime"] != mtime:
            try:
                df_gf = pd.read_excel(p_gf, keep_default_na=False)
                rows_out: List[Dict[str, Any]] = []
                for _, rr in df_gf.iterrows():
                    rows_out.append(
                        {
                            "category": str(rr.get("Category", "")).strip(),
                            "global_format": str(rr.get("Global Format", "")).strip(),
                            "global_format_either": str(rr.get("Global Format (Either)", "")).strip(),
                            "core_attributes": str(rr.get("Core Attributes", "")).strip(),
                            "optional_attributes": str(rr.get("Optional Attributes", "")).strip(),
                            "agreement_pct": float(rr.get("Order Agreement (%)", 0) or 0),
                            "total_products": int(float(rr.get("Total Products", 0) or 0)),
                            "total_seq_formats": int(float(rr.get("Total Seq Formats", 0) or 0)),
                        }
                    )
                _GLOBAL_FORMATS_CACHE["mtime"] = mtime
                _GLOBAL_FORMATS_CACHE["rows"] = rows_out
            except Exception:
                return []
        all_rows = list(_GLOBAL_FORMATS_CACHE["rows"])
    if selected_cats:
        sel_low = {c.strip().lower() for c in selected_cats if str(c).strip()}
        return [r for r in all_rows if r["category"].lower() in sel_low]
    return all_rows


async def api_explorer_analyze_formats(request: Request) -> JSONResponse:
    """Analyze Sequence Present formats and generate Global Formats for selected or all categories."""
    try:
        payload = await request.json()
    except Exception:
        payload = {}

    cats = [str(c).strip() for c in ((payload or {}).get("categories") or []) if str(c).strip()]
    res = _get_explorer_bundle()
    if res is None:
        return JSONResponse({"ok": False, "error": "No processed extraction data found."}, status_code=404)

    cat_seq_modes = res[4].get("cat_seq_modes", {})
    from product_name_parser.global_format_analyzer import (
        analyze_categories_global_formats,
        save_global_formats_xlsx,
    )

    df_new = analyze_categories_global_formats(cat_seq_modes, target_categories=cats or None)
    p_gf = OUTPUT_DIR / "category-global-formats.xlsx"
    save_global_formats_xlsx(df_new, p_gf, merge_categories=cats or None)
    with _CACHE_LOCK:
        _GLOBAL_FORMATS_CACHE["mtime"] = None

    scope_desc = ", ".join(cats) if cats else f"all {len(df_new)} categories"
    return JSONResponse(
        {
            "ok": True,
            "count": len(df_new),
            "message": f"Analyzed Global Formats for {scope_desc}.",
        }
    )


async def api_explorer_rerun_status(request: Request) -> JSONResponse:
    with _EXPLORER_RERUN_LOCK:
        return JSONResponse({"ok": True, "job": dict(_EXPLORER_RERUN_STATE)})


routes = [
    Route("/", page_explorer, methods=["GET"]),
    Route("/upload", page_upload, methods=["GET"]),
    Route("/explorer", page_explorer, methods=["GET"]),
    Route("/product-name-generator", page_name_generator, methods=["GET"]),
    Route("/api/status", api_status, methods=["GET"]),
    Route("/api/local-data-files", api_local_data_files, methods=["GET"]),
    Route("/api/local-data-file/{slot}", api_local_data_file, methods=["GET"]),
    Route("/api/process", api_process, methods=["POST"]),
    Route("/api/process/stop", api_process_stop, methods=["POST"]),
    Route("/api/process-local", api_process_local, methods=["POST"]),
    Route("/api/ignored-words", api_get_ignored_words, methods=["GET"]),
    Route("/api/ignored-words", api_save_ignored_words, methods=["POST"]),
    Route("/api/categories", api_categories, methods=["GET"]),
    Route("/api/category-detail", api_category_detail, methods=["GET"]),
    Route("/api/explorer-view", api_explorer_view, methods=["GET"]),
    Route("/api/explorer-attr-positions", api_explorer_attr_positions, methods=["POST"]),
    Route("/api/explorer-rerun-category", api_explorer_rerun_category, methods=["POST"]),
    Route("/api/explorer-rerun-status", api_explorer_rerun_status, methods=["GET"]),
    Route("/api/explorer-analyze-formats", api_explorer_analyze_formats, methods=["POST"]),
    Route("/api/export-products", api_export_products, methods=["GET"]),
    Route("/api/export-unidentified", api_export_unidentified, methods=["GET"]),
    Route("/api/product-detail", api_product_detail, methods=["GET"]),
    Route("/api/attribute-options", api_attribute_options, methods=["GET"]),
    Route("/api/attribute-option-search", api_attribute_option_search, methods=["GET"]),
    Route("/api/attribute-option-synonyms", api_update_option_synonyms, methods=["POST"]),
    Route("/api/name-gen/init", api_namegen_init, methods=["GET"]),
    Route("/api/name-gen/formats", api_namegen_formats, methods=["POST"]),
    Route("/api/name-gen/run", api_namegen_run, methods=["POST"]),
    Route("/api/name-gen/status", api_namegen_status, methods=["GET"]),
    Route("/api/name-gen/stop", api_namegen_stop, methods=["POST"]),
    Route("/api/name-gen/products", api_namegen_products, methods=["GET"]),
    Route("/api/name-gen/group-items", api_namegen_group_items, methods=["GET"]),
    Route("/api/name-gen/export", api_namegen_export, methods=["GET"]),
    Route("/download/{filename}", download_output, methods=["GET"]),
    Mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static"),
]

app = Starlette(routes=routes)


def _env_port(default: int = 5053) -> int:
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


def main() -> None:
    """Run server using HOST, PORT, and DEBUG loaded from .env (with optional CLI overrides)."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)

    default_host = (os.getenv("HOST") or "127.0.0.1").strip()
    default_port = _env_port(5053)
    default_debug = _env_bool("DEBUG", False)

    parser = argparse.ArgumentParser(description="Product Name Attribute Extraction & Category Explorer Server")
    parser.add_argument("--host", default=default_host, help=f"Host to bind to (default: {default_host})")
    parser.add_argument("--port", type=int, default=default_port, help=f"Port to listen on (default: {default_port})")
    args = parser.parse_args()

    if default_debug:
        reload_pkg = __package__ or _PKG_DIR.name
        uvicorn.run(
            f"{reload_pkg}.app:app",
            host=args.host,
            port=args.port,
            reload=True,
            app_dir=str(_PARENT_DIR),
            log_level="debug",
        )
    else:
        uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
