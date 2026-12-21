"""CLI batch runner for the 3-XLSX-input, category-scoped extraction pipeline."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from product_name_parser.attribute_analyser import analyze_attribute_csv, build_attribute_dictionary
from product_name_parser.config import ExtractionConfig, OUTPUT_DIR
from product_name_parser.file_handler import load_attribute_master, load_product_master
from product_name_parser.pipeline import run_extraction_pipeline, save_all_outputs


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run Category-Scoped Product Name Attribute Extraction & Format Identification."
    )
    parser.add_argument("--products", required=True, help="Path to enabled_products.xlsx")
    parser.add_argument("--attributes", required=True, help="Path to attribute-option.xlsx (or CSV)")
    parser.add_argument("--category-attributes", required=True, help="Path to 1sb-category_attributes.xlsx (or CSV)")
    parser.add_argument("--output-dir", default=str(OUTPUT_DIR), help="Directory for output files")
    parser.add_argument("--fuzzy-threshold", type=float, default=70.0, help="RapidFuzz threshold (0-100)")
    parser.add_argument("--no-fuzzy", action="store_true", help="Disable RapidFuzz fuzzy matching")
    parser.add_argument("--limit", type=int, default=0, help="Optional row limit for quick testing (0 = all rows)")
    args = parser.parse_args()

    t0 = time.time()
    print(f"Loading Attribute Options: {args.attributes}")
    attributes_df = load_attribute_master(args.attributes)
    print(f"Loaded {len(attributes_df):,} attribute option rows.")

    print(f"Loading Category-Attributes Mapping: {args.category_attributes}")
    approved_df = load_attribute_master(args.category_attributes)
    print(f"Loaded {len(approved_df):,} category-attribute rows.")

    print(f"Loading Product Master: {args.products}")
    products_df, meta = load_product_master(args.products)
    if args.limit > 0:
        products_df = products_df.head(args.limit).copy()
    print(f"Loaded {len(products_df):,} product rows. Detected columns: {meta['detected_columns']}")

    cfg = ExtractionConfig(
        enable_fuzzy=not args.no_fuzzy,
        fuzzy_threshold=args.fuzzy_threshold,
    )

    t1 = time.time()
    analysis = analyze_attribute_csv(attributes_df, cfg)
    attr_dict = build_attribute_dictionary(attributes_df, analysis=analysis, config=cfg)
    print(f"Analyzed attributes & built dictionary in {time.time() - t1:.2f}s.")

    det = meta["detected_columns"]

    def on_progress(done: int, total: int, stats: dict) -> None:
        pct = (done / total * 100.0) if total else 100.0
        print(
            f"  Progress: {done:,}/{total:,} ({pct:.1f}%) | "
            f"Extracted={stats['extracted']:,} | Complete={stats['complete']:,} | Errors={stats['errors']}"
        )

    t2 = time.time()
    result = run_extraction_pipeline(
        products_df=products_df,
        attributes_df=attributes_df,
        name_col=det["name_col"],
        brand_col=det["brand_col"],
        category_col=det["category_col"],
        category_path_col=det.get("category_path_col"),
        web_id_col=det["web_id_col"],
        approved_df=approved_df,
        config=cfg,
        analysis=analysis,
        attr_dict=attr_dict,
        progress_callback=on_progress,
    )
    print(f"Extraction + format grouping finished in {time.time() - t2:.2f}s.")

    t3 = time.time()
    outputs = save_all_outputs(result, output_dir=args.output_dir)
    print(f"Saved {len(outputs)} output files in {time.time() - t3:.2f}s:")
    for name, path in outputs.items():
        print(f"  - {name}: {path}")

    print("\nSummary Statistics:")
    for k, v in result.extraction_stats.items():
        print(f"  {k}: {v}")
    print(f"Total elapsed time: {time.time() - t0:.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
