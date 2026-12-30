"""Shared path configuration for product_name_parser input-generation scripts.

All output files default to ``product_name_parser/data/`` relative to this
module. Source Magento export directories can be supplied via environment
variables (or via ``run_all.py`` CLI flags):

- ``PNP_DATA_DIR``: override output/input data directory (default: ``../data``)
- ``PNP_OLD_STEPS_DIR``: path to the primary Magento export ``steps/`` directory
- ``PNP_NEW_STEPS_DIR``: path to the secondary Magento export ``steps/`` directory
- ``PNP_LAYERED_TXT``: optional path to ``layred-attributes.txt``
"""

from __future__ import annotations

import os
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("PNP_DATA_DIR") or (SCRIPTS_DIR.parent / "data")).resolve()

ATTR_OPTIONS_XLSX = DATA_DIR / "attribute-option.xlsx"
ENABLED_PRODUCTS_XLSX = DATA_DIR / "enabled_products.xlsx"
CATEGORY_ATTRS_XLSX = DATA_DIR / "1sb-category_attributes.xlsx"
LAYERED_TXT = Path(os.environ.get("PNP_LAYERED_TXT") or (SCRIPTS_DIR / "layred-attributes.txt"))


def get_steps_dir(env_name: str) -> Path:
    """Return a validated Magento export steps directory from ``env_name``."""
    raw = os.environ.get(env_name, "").strip()
    if not raw:
        raise SystemExit(
            f"Missing required environment variable {env_name}. "
            f"Set {env_name} to the Magento export steps/ directory "
            f"(or pass the matching flag to run_all.py)."
        )
    path = Path(raw).expanduser().resolve()
    if not path.is_dir():
        raise SystemExit(f"Directory for {env_name} does not exist: {path}")
    return path
