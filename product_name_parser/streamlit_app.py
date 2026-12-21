"""2-Page Simple Table Streamlit Dashboard: (1) Input & Output Generation, (2) Category & Format Explorer."""

from __future__ import annotations

import io
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd
import streamlit as st

_PKG_ROOT = Path(__file__).resolve().parent
_PARENT_ROOT = _PKG_ROOT.parent
if str(_PARENT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PARENT_ROOT))

from product_name_parser.config import ExtractionConfig, OUTPUT_DIR
from product_name_parser.file_handler import detect_product_columns, load_attribute_master, load_product_master
from product_name_parser.pipeline import PipelineResult, run_extraction_pipeline, save_all_outputs

st.set_page_config(
    page_title="Product Name Attribute & Format Explorer",
    page_icon="📋",
    layout="wide",
)


@st.cache_data(show_spinner=False)
def _cached_load_products(file_bytes: bytes, filename: str):
    return load_product_master(io.BytesIO(file_bytes))


@st.cache_data(show_spinner=False)
def _cached_load_table(file_bytes: bytes, filename: str) -> pd.DataFrame:
    return load_attribute_master(io.BytesIO(file_bytes), filename=filename)


@st.cache_data(show_spinner=False)
def _load_saved_outputs(output_dir: str) -> Optional[Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]]:
    out = Path(output_dir)
    p1 = out / "all_products_extraction.csv"
    p2_mapped = out / "category-wise-name-formats-mapped-attributes.xlsx"
    p2 = p2_mapped if p2_mapped.exists() else (out / "category-wise-name-formats.xlsx")
    p3 = out / "format-records.xlsx"
    if not (p1.exists() and p2.exists() and p3.exists()):
        return None
    df_all = pd.read_csv(p1, dtype=str, keep_default_na=False)
    df_cat = pd.read_excel(p2, keep_default_na=False)
    df_rec = pd.read_excel(p3, keep_default_na=False)
    return df_all, df_cat, df_rec


@st.cache_data(show_spinner=False)
def _build_category_summary(df_all: pd.DataFrame, df_cat: pd.DataFrame) -> pd.DataFrame:
    """Build First Block table: Category, Items, Total Attributes, Total Formats."""
    # Total Formats & Items directly from category-wise-name-formats.xlsx
    cat_fmt_counts = df_cat.groupby("Category", as_index=False).agg(
        Items=("Total Items", "first"),
        **{"Total Formats": ("Format ID", "count")},
    )
    # Unique attributes used across all products in each category
    cat_attr_sets: Dict[str, set] = {}
    for cat, attr_str in zip(df_cat["Category"], df_cat["Attributes"]):
        s = cat_attr_sets.setdefault(cat, set())
        for part in str(attr_str).split(","):
            p = part.strip()
            if p:
                s.add(p)
    cat_fmt_counts["Total Attributes"] = [len(cat_attr_sets.get(c, set())) for c in cat_fmt_counts["Category"]]
    cat_fmt_counts["Items"] = pd.to_numeric(cat_fmt_counts["Items"], errors="coerce").fillna(0).astype(int)
    cat_fmt_counts["Total Attributes"] = cat_fmt_counts["Total Attributes"].astype(int)
    cat_fmt_counts["Total Formats"] = cat_fmt_counts["Total Formats"].astype(int)
    return cat_fmt_counts[["Category", "Items", "Total Attributes", "Total Formats"]]


def render_page_inputs_outputs() -> None:
    st.subheader("1. Upload Input Files & Generate Outputs")

    c1, c2, c3 = st.columns(3)
    with c1:
        prod_file = st.file_uploader("1. Product Master (enabled_products.xlsx)", type=["xlsx"])
    with c2:
        attr_file = st.file_uploader("2. Attribute Options (attribute-option.xlsx)", type=["xlsx", "csv"])
    with c3:
        cat_attr_file = st.file_uploader("3. Category Attributes (1sb-category_attributes.xlsx)", type=["xlsx", "csv"])

    local_prod = _PARENT_ROOT / "enabled_products.xlsx"
    local_attr = _PARENT_ROOT / "attribute-option.xlsx"
    local_cat_attr = _PARENT_ROOT / "1sb-category_attributes.xlsx"

    if (
        prod_file is None
        and attr_file is None
        and cat_attr_file is None
        and local_prod.exists()
        and local_attr.exists()
        and local_cat_attr.exists()
    ):
        if st.button("Use Local Workspace Files"):
            st.session_state["use_local_files"] = True

    products_df = None
    attributes_df = None
    cat_attrs_df = None

    if prod_file is not None and attr_file is not None and cat_attr_file is not None:
        st.session_state["use_local_files"] = False
        with st.spinner("Loading uploaded files..."):
            products_df, _ = _cached_load_products(prod_file.getvalue(), prod_file.name)
            attributes_df = _cached_load_table(attr_file.getvalue(), attr_file.name)
            cat_attrs_df = _cached_load_table(cat_attr_file.getvalue(), cat_attr_file.name)
    elif st.session_state.get("use_local_files"):
        with st.spinner("Loading workspace files..."):
            if "local_products_df" not in st.session_state:
                p_df, _ = load_product_master(local_prod)
                st.session_state["local_products_df"] = p_df
                st.session_state["local_attributes_df"] = load_attribute_master(local_attr)
                st.session_state["local_cat_attrs_df"] = load_attribute_master(local_cat_attr)
            products_df = st.session_state["local_products_df"]
            attributes_df = st.session_state["local_attributes_df"]
            cat_attrs_df = st.session_state["local_cat_attrs_df"]

    if products_df is not None and attributes_df is not None and cat_attrs_df is not None:
        st.info(
            f"Loaded **{len(products_df):,}** products, **{len(attributes_df):,}** attribute options, "
            f"and **{len(cat_attrs_df):,}** category-attribute mappings."
        )

        detected = detect_product_columns(products_df)
        c_thresh, c_btn = st.columns([2, 1])
        with c_thresh:
            fuzzy_threshold = st.slider("Match Threshold (%)", min_value=65, max_value=95, value=70)
        with c_btn:
            st.write("")
            st.write("")
            run_clicked = st.button("Process & Generate Outputs", type="primary", use_container_width=True)

        if run_clicked:
            cfg = ExtractionConfig(enable_fuzzy=True, fuzzy_threshold=float(fuzzy_threshold))
            progress_bar = st.progress(0.0)
            status_box = st.empty()

            def on_progress(done: int, total: int, stats: dict) -> None:
                progress_bar.progress(min(1.0, done / max(1, total)))
                status_box.text(f"Processing {done:,} / {total:,} products | Extracted: {stats['extracted']:,}")

            res = run_extraction_pipeline(
                products_df=products_df,
                attributes_df=attributes_df,
                name_col=detected["name_col"],
                brand_col=detected["brand_col"],
                category_col=detected["category_col"],
                category_path_col=detected.get("category_path_col"),
                web_id_col=detected["web_id_col"],
                approved_df=cat_attrs_df,
                config=cfg,
                progress_callback=on_progress,
            )
            paths = save_all_outputs(res, output_dir=OUTPUT_DIR)
            st.session_state["pipeline_result"] = res
            st.session_state["exported_paths"] = paths
            _load_saved_outputs.clear()
            _build_category_summary.clear()
            progress_bar.progress(1.0)
            status_box.success("All 3 output files generated.")

    # Show download buttons if outputs exist in session or on disk
    paths: Optional[Dict[str, Path]] = st.session_state.get("exported_paths")
    if paths is None:
        disk_paths = {
            "all_products_extraction.csv": OUTPUT_DIR / "all_products_extraction.csv",
            "category-wise-name-formats-mapped-attributes.xlsx": OUTPUT_DIR / "category-wise-name-formats-mapped-attributes.xlsx",
            "category-wise-name-formats-all-attributes.xlsx": OUTPUT_DIR / "category-wise-name-formats-all-attributes.xlsx",
            "format-records.xlsx": OUTPUT_DIR / "format-records.xlsx",
        }
        if all(p.exists() for p in disk_paths.values()):
            paths = disk_paths

    if paths:
        st.divider()
        st.subheader("Download Output Files")
        d1, d2, d3, d4 = st.columns(4)
        with d1:
            st.download_button(
                label="Download all_products_extraction.csv",
                data=paths["all_products_extraction.csv"].read_bytes(),
                file_name="all_products_extraction.csv",
                mime="text/csv",
                use_container_width=True,
            )
        with d2:
            st.download_button(
                label="Download category-wise-name-formats-mapped-attributes.xlsx",
                data=paths["category-wise-name-formats-mapped-attributes.xlsx"].read_bytes(),
                file_name="category-wise-name-formats-mapped-attributes.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )
        with d3:
            st.download_button(
                label="Download category-wise-name-formats-all-attributes.xlsx",
                data=paths["category-wise-name-formats-all-attributes.xlsx"].read_bytes(),
                file_name="category-wise-name-formats-all-attributes.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )
        with d4:
            st.download_button(
                label="Download format-records.xlsx",
                data=paths["format-records.xlsx"].read_bytes(),
                file_name="format-records.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )


def render_page_explorer() -> None:
    st.subheader("2. Category & Format Explorer")

    res: Optional[PipelineResult] = st.session_state.get("pipeline_result")
    if res is not None:
        df_all = res.all_products_df
        df_cat = res.category_patterns_df
    else:
        loaded = _load_saved_outputs(str(OUTPUT_DIR))
        if loaded is None:
            st.warning("No generated output files found yet. Please run Page 1 first.")
            return
        df_all, df_cat, _ = loaded

    summary_df = _build_category_summary(df_all, df_cat)

    # Reset state cleanly
    if "explorer_table_key" not in st.session_state:
        st.session_state["explorer_table_key"] = 0
    if "prod_limit" not in st.session_state:
        st.session_state["prod_limit"] = 10

    col_left, col_right = st.columns([1.05, 1.35], gap="large")

    # ------------------------------------------------------------------
    # FIRST BLOCK (Left Table): Category Summary + Filters + Sorting
    # ------------------------------------------------------------------
    with col_left:
        st.markdown("**Categories Overview**")
        all_categories = sorted(summary_df["Category"].astype(str).unique().tolist())

        f1, f2 = st.columns([1.4, 1])
        with f1:
            selected_cats = st.multiselect(
                "Filter Categories (Single / Multiple)",
                options=all_categories,
                default=[],
                key=f"cat_multi_{st.session_state['explorer_table_key']}",
            )
        with f2:
            cat_search = st.text_input(
                "Search Category",
                value="",
                key=f"cat_search_{st.session_state['explorer_table_key']}",
            )

        s1, s2, s3 = st.columns([1.2, 1, 0.8])
        with s1:
            sort_col = st.selectbox(
                "Sort By",
                options=["Items", "Total Formats", "Total Attributes", "Category"],
                index=0,
            )
        with s2:
            sort_dir = st.selectbox("Order", options=["Descending", "Ascending"], index=0)
        with s3:
            st.write("")
            st.write("")
            if st.button("Reset", use_container_width=True):
                st.session_state["explorer_table_key"] += 1
                st.session_state["prod_limit"] = 10
                st.rerun()

        view_summary = summary_df.copy()
        if selected_cats:
            view_summary = view_summary[view_summary["Category"].isin(selected_cats)]
        if cat_search.strip():
            view_summary = view_summary[
                view_summary["Category"].astype(str).str.contains(cat_search.strip(), case=False, na=False)
            ]

        view_summary = view_summary.sort_values(
            by=sort_col,
            ascending=(sort_dir == "Ascending"),
        ).reset_index(drop=True)

        sel_event = st.dataframe(
            view_summary,
            use_container_width=True,
            hide_index=True,
            height=540,
            on_select="rerun",
            selection_mode="single-row",
            key=f"cat_table_{st.session_state['explorer_table_key']}",
        )

    # Determine selected category from row click
    chosen_category: Optional[str] = None
    sel_rows = sel_event.selection.rows if sel_event and sel_event.selection else []
    if sel_rows:
        row_pos = sel_rows[0]
        if 0 <= row_pos < len(view_summary):
            chosen_category = str(view_summary.iloc[row_pos]["Category"])

    if st.session_state.get("last_chosen_category") != chosen_category:
        st.session_state["last_chosen_category"] = chosen_category
        st.session_state["prod_limit"] = 10

    # ------------------------------------------------------------------
    # SECOND BLOCK (Right Panel): Details for Clicked Category
    # ------------------------------------------------------------------
    with col_right:
        if not chosen_category:
            st.info("Click any row in the Category table on the left to view its Attributes, Formats, and Products.")
            return

        st.markdown(f"**Category Details: `{chosen_category}`**")

        cat_formats_df = df_cat[df_cat["Category"] == chosen_category].copy()
        cat_products_df = df_all[df_all["Category"] == chosen_category].copy()

        # A. Attributes used in this category
        cat_unique_attrs: List[str] = []
        seen_a = set()
        for attr_str in cat_formats_df["Attributes"]:
            for part in str(attr_str).split(","):
                p = part.strip()
                if p and p not in seen_a:
                    seen_a.add(p)
                    cat_unique_attrs.append(p)

        st.markdown("**Attributes Used**")
        st.dataframe(
            pd.DataFrame({"Attributes": [", ".join(cat_unique_attrs)], "Attribute Count": [len(cat_unique_attrs)]}),
            use_container_width=True,
            hide_index=True,
        )

        # B. Formats with multi-attribute AND / OR filter
        st.markdown("**Formats**")
        fa1, fa2 = st.columns([2.2, 1])
        with fa1:
            filter_attrs = st.multiselect(
                "Filter Formats by Attributes",
                options=cat_unique_attrs,
                default=[],
                key=f"fmt_attr_filter_{chosen_category}",
            )
        with fa2:
            filter_op = st.radio(
                "Condition",
                options=["AND", "OR"],
                horizontal=True,
                key=f"fmt_op_{chosen_category}",
            )

        filtered_formats = cat_formats_df.copy()
        if filter_attrs:
            sel_set = set(filter_attrs)

            def _matches_attrs(attr_csv: str) -> bool:
                row_set = {x.strip() for x in str(attr_csv).split(",") if x.strip()}
                return sel_set.issubset(row_set) if filter_op == "AND" else bool(sel_set & row_set)

            filtered_formats = filtered_formats[filtered_formats["Attributes"].apply(_matches_attrs)]

        fmt_display_cols = [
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
            if c in filtered_formats.columns
        ]
        st.dataframe(
            filtered_formats[fmt_display_cols],
            use_container_width=True,
            hide_index=True,
            height=220,
        )

        # C. Products under that category (limit 10 + Show More + Search)
        st.markdown("**Products**")
        prod_search = st.text_input(
            "Search Product",
            value="",
            key=f"prod_search_{chosen_category}",
        )
        filtered_prods = cat_products_df
        if prod_search.strip():
            q = prod_search.strip()
            mask = (
                filtered_prods["Product Name"].astype(str).str.contains(q, case=False, na=False)
                | filtered_prods["WebID"].astype(str).str.contains(q, case=False, na=False)
                | filtered_prods["Brand"].astype(str).str.contains(q, case=False, na=False)
                | filtered_prods["Format ID"].astype(str).str.contains(q, case=False, na=False)
            )
            filtered_prods = filtered_prods[mask]

        limit = st.session_state["prod_limit"]
        total_matching_prods = len(filtered_prods)
        st.caption(f"Showing {min(limit, total_matching_prods):,} of {total_matching_prods:,} products")

        prod_cols = [c for c in ["product ID", "Product Name", "WebID", "Brand", "Format ID", "Attributes", "Data"] if c in filtered_prods.columns]
        st.dataframe(
            filtered_prods[prod_cols].head(limit),
            use_container_width=True,
            hide_index=True,
            height=260,
        )

        b1, b2, _ = st.columns([1, 1, 2])
        with b1:
            if limit < total_matching_prods and st.button("Show More (+20)", use_container_width=True):
                st.session_state["prod_limit"] += 20
                st.rerun()
        with b2:
            if limit > 10 and st.button("Show Top 10", use_container_width=True):
                st.session_state["prod_limit"] = 10
                st.rerun()


def main() -> None:
    st.sidebar.title("Navigation")
    page = st.sidebar.radio(
        "Select Page",
        options=["1. Input & Outputs", "2. Category & Format Explorer"],
        index=0,
    )

    if page == "1. Input & Outputs":
        render_page_inputs_outputs()
    else:
        render_page_explorer()


if __name__ == "__main__":
    main()
