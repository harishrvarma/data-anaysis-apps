"""Run the product_name_parser primary input XLSX generation pipeline in sequence.

Pipeline order:
  1. update_attribute_options.py
  2. add_synonyms.py
  3. add_large_synonyms_and_dedup.py
  4. upgrade_remaining_synonyms.py
  5. clean_generic_synonyms.py
  6. build_enabled_products.py
  7. update_category_attributes.py

All scripts default to reading/writing inside ``product_name_parser/data/``.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent

ATTRIBUTE_STEPS = [
    ("update_attribute_options.py", True, True),
    ("add_synonyms.py", False, False),
    ("add_large_synonyms_and_dedup.py", False, False),
    ("upgrade_remaining_synonyms.py", False, False),
    ("clean_generic_synonyms.py", False, False),
]
PRODUCT_STEPS = [
    ("build_enabled_products.py", True, True),
]
CATEGORY_STEPS = [
    ("update_category_attributes.py", True, False),
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate primary input XLSX files in product_name_parser/data/."
    )
    parser.add_argument(
        "--only",
        choices=["all", "attributes", "products", "categories"],
        default="all",
        help="Run only one stage instead of the full pipeline (default: all).",
    )
    parser.add_argument(
        "--skip-products",
        action="store_true",
        help="Skip build_enabled_products.py (only valid with --only all).",
    )
    parser.add_argument(
        "--data-dir",
        help="Override target data directory (sets PNP_DATA_DIR; default: ../data).",
    )
    parser.add_argument(
        "--old-steps-dir",
        help="Override primary Magento export steps directory (sets PNP_OLD_STEPS_DIR).",
    )
    parser.add_argument(
        "--new-steps-dir",
        help="Override secondary Magento export steps directory (sets PNP_NEW_STEPS_DIR).",
    )
    parser.add_argument(
        "--layered-txt",
        help="Override optional layred-attributes.txt path (sets PNP_LAYERED_TXT).",
    )
    return parser.parse_args()


def select_steps(only: str, skip_products: bool) -> list[tuple[str, bool, bool]]:
    if only == "attributes":
        return list(ATTRIBUTE_STEPS)
    if only == "products":
        return list(PRODUCT_STEPS)
    if only == "categories":
        return list(CATEGORY_STEPS)
    steps = list(ATTRIBUTE_STEPS)
    if not skip_products:
        steps.extend(PRODUCT_STEPS)
    steps.extend(CATEGORY_STEPS)
    return steps


def validate_env(steps: list[tuple[str, bool, bool]], env: dict[str, str]) -> None:
    need_old = any(old for _, old, _ in steps)
    need_new = any(new for _, _, new in steps)
    missing: list[str] = []
    if need_old:
        val = env.get("PNP_OLD_STEPS_DIR", "").strip()
        if not val or not Path(val).expanduser().is_dir():
            missing.append("PNP_OLD_STEPS_DIR (use --old-steps-dir or env var)")
    if need_new:
        val = env.get("PNP_NEW_STEPS_DIR", "").strip()
        if not val or not Path(val).expanduser().is_dir():
            missing.append("PNP_NEW_STEPS_DIR (use --new-steps-dir or env var)")
    if missing:
        raise SystemExit(
            "Cannot start pipeline — missing or invalid source directory:\n  - "
            + "\n  - ".join(missing)
        )


def main() -> None:
    args = parse_args()
    env = os.environ.copy()
    if args.data_dir:
        env["PNP_DATA_DIR"] = str(Path(args.data_dir).expanduser().resolve())
    if args.old_steps_dir:
        env["PNP_OLD_STEPS_DIR"] = str(Path(args.old_steps_dir).expanduser().resolve())
    if args.new_steps_dir:
        env["PNP_NEW_STEPS_DIR"] = str(Path(args.new_steps_dir).expanduser().resolve())
    if args.layered_txt:
        env["PNP_LAYERED_TXT"] = str(Path(args.layered_txt).expanduser().resolve())

    steps = select_steps(args.only, args.skip_products)
    validate_env(steps, env)

    data_dir = env.get("PNP_DATA_DIR") or str((SCRIPTS_DIR.parent / "data").resolve())
    Path(data_dir).mkdir(parents=True, exist_ok=True)
    print(f"Target data directory: {data_dir}")
    print(f"Running {len(steps)} step(s)...")

    total_start = time.monotonic()
    for idx, (script_name, _, _) in enumerate(steps, start=1):
        script_path = SCRIPTS_DIR / script_name
        print(f"\n[{idx}/{len(steps)}] Running {script_name}...")
        step_start = time.monotonic()
        subprocess.run([sys.executable, str(script_path)], env=env, check=True)
        print(f"[{idx}/{len(steps)}] Finished {script_name} in {time.monotonic() - step_start:.2f}s")

    print(f"\nAll {len(steps)} step(s) completed in {time.monotonic() - total_start:.2f}s.")


if __name__ == "__main__":
    main()
