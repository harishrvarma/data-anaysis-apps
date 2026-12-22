"""Configuration settings and defaults for the Product Name Attribute Extraction System."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Set

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _resolve_app_dir(env_name: str, default: str) -> Path:
    """Resolve a configured directory relative to BASE_DIR and keep it inside BASE_DIR."""
    raw = (os.getenv(env_name) or default).strip()
    resolved = (BASE_DIR / raw).resolve()
    if resolved != BASE_DIR and not resolved.is_relative_to(BASE_DIR):
        raise ValueError(f"{env_name} must stay within the application directory.")
    return resolved


DATA_DIR = _resolve_app_dir("DATA_DIR", "data")
OUTPUT_DIR = _resolve_app_dir("OUTPUT_DIR", "output")
LOGS_DIR = _resolve_app_dir("LOGS_DIR", "logs")

DEFAULT_STOPWORDS: Set[str] = {
    "in",
    "with",
    "for",
    "and",
    "of",
    "by",
    "on",
    "to",
    "at",
    "from",
    "the",
    "a",
    "an",
    "or",
    "&",
    "/",
    "-",
}

# Attributes that represent internal e-commerce metadata, boolean flags, or ratings
# rather than descriptive tokens found inside customer-facing product names.
DEFAULT_METADATA_ATTRIBUTE_CODES: Set[str] = {
    "also_available",
    "assembly_required",
    "availability",
    "call_price",
    "customer_sales_rating",
    "delete_flag",
    "google_best_selling_product",
    "gtin_reason",
    "layout_icon",
    "map_violation",
    "mfr_shipping_type",
    "price_source",
    "price_status",
    "priority",
    "product_config",
    "reference",
    "shipping_method",
    "shipping_type",
    "tailoring",
    "top_seller",
    "unit",
}

# Semantic priority used to resolve ties when multiple attribute codes share an identical
# value (higher score = stronger default preference before context boosts are added).
DEFAULT_ATTRIBUTE_PRIORITY: Dict[str, int] = {
    "brand": 100,
    "ptype": 90,
    "bed_type": 85,
    "chair_type": 84,
    "living_room_chair_type": 83,
    "desk_type": 83,
    "clock_type": 83,
    "mattress_type": 82,
    "color": 80,
    "color_gen": 75,
    "wood_tone": 74,
    "material_type": 72,
    "upholstery_material": 70,
    "frame_material": 69,
    "seat_material": 69,
    "fill_material": 68,
    "pillow_fill": 68,
    "material_group": 65,
    "bed_size_measure": 64,
    "bed_size": 62,
    "mattress_size": 63,
    "pillow_size": 63,
    "rug_size": 62,
    "size": 60,
    "mattress_thickness": 59,
    "mattress_height": 58,
    "number_of_drawers": 58,
    "piece_set": 58,
    "seating_capacity": 57,
    "table_top_shape": 56,
    "table_base_style": 55,
    "table_height": 55,
    "seat_height": 55,
    "back_style": 55,
    "arm_style": 55,
    "leg_style": 55,
    "chair_design": 54,
    "style": 54,
    "virtual_style": 50,
    "key_features": 53,
    "storage_options": 53,
    "orientation": 52,
    "corner_type": 52,
    "power_option": 52,
    "reclining_mechanism": 52,
    "fireplace_option": 52,
    "mattress_top": 52,
    "comfort_level": 51,
    "mattress_comfort": 50,
    "seat_plushness": 50,
    "material_features": 50,
    "adjustable": 48,
    "collection_type": 45,
    "type_group": 40,
    "also_available": 10,
}

# Candidate column names for automatic detection across uploaded spreadsheets
NAME_COLUMN_CANDIDATES: List[str] = [
    "product name",
    "product_name",
    "name",
    "title",
    "product title",
    "item name",
]
BRAND_COLUMN_CANDIDATES: List[str] = [
    "brand",
    "brand name",
    "brand_name",
    "manufacturer",
    "vendor",
]
CATEGORY_COLUMN_CANDIDATES: List[str] = [
    "product category",
    "product_category",
    "category",
    "ptype",
    "product type",
]
CATEGORY_PATH_COLUMN_CANDIDATES: List[str] = [
    "product category path",
    "product_category_path",
    "category path",
    "category_path",
]
WEB_ID_COLUMN_CANDIDATES: List[str] = [
    "web id",
    "web_id",
    "webid",
    "sku",
    "product id",
    "product_id",
    "id",
]
URL_COLUMN_CANDIDATES: List[str] = [
    "product url",
    "product_url",
    "url",
    "product link",
    "link",
]

ATTR_CODE_CANDIDATES: List[str] = [
    "attribute_code",
    "attr_code",
    "code",
    "attribute_key",
]
ATTR_LABEL_CANDIDATES: List[str] = [
    "frontend_label",
    "attribute_name",
    "attribute",
    "label",
    "name",
    "attribute_label",
]
ATTR_OPTION_CANDIDATES: List[str] = [
    "option",
    "option_value",
    "value",
    "attribute_value",
    "options",
]
ATTR_ID_CANDIDATES: List[str] = [
    "attribute_id",
    "attr_id",
    "id",
]
ATTR_SYNONYM_CANDIDATES: List[str] = [
    "synonyms",
    "synonym",
    "aliases",
    "alias",
]

# Synonym mapping from 1sb-category_attributes.csv `Attribute` names -> extracted `frontend_label` names
APPROVED_ATTR_TO_EXTRACTED_LABEL: Dict[str, str] = {
    "product type": "PType",
    "living room chair type": "Chair Type (Livingroom)",
    "adjustable": "Adjustability Features",
    "additional features": "Key Features",
    "color group": "Color",
    "table height": "Height",
    "table height (inch)": "Height",
    "reclining": "Reclining Type",
}


DEFAULT_IGNORED_DERIVED_WORDS: List[str] = ["Furniture"]


@dataclass
class ExtractionConfig:
    """Runtime configuration for attribute dictionary building and name extraction."""

    enable_fuzzy: bool = True
    fuzzy_threshold: float = 70.0
    review_confidence_threshold: float = 75.0
    ambiguous_handling: str = "context_else_review"  # context_else_review | flag_all | priority_first
    enable_collection_suffix_stripping: bool = True
    max_collections_per_product: int = 5
    collapse_consecutive_same_attr: bool = True
    include_ref_brand_in_json: bool = False
    max_ngram_size: int = 8
    stopwords: Set[str] = field(default_factory=lambda: set(DEFAULT_STOPWORDS))
    excluded_attribute_codes: Set[str] = field(default_factory=lambda: set(DEFAULT_METADATA_ATTRIBUTE_CODES))
    attribute_priority: Dict[str, int] = field(default_factory=lambda: dict(DEFAULT_ATTRIBUTE_PRIORITY))
    custom_included_codes: Set[str] = field(default_factory=set)
    ignored_derived_words: Set[str] = field(default_factory=lambda: {w.lower() for w in DEFAULT_IGNORED_DERIVED_WORDS})

    def effective_excluded_codes(self) -> Set[str]:
        """Return attribute codes excluded from matching, honoring explicit overrides."""
        return self.excluded_attribute_codes - self.custom_included_codes
