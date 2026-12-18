"""
Configuration and constants for MFR vs OSB Dimension Comparison.
"""

from typing import Set, List, Dict, Tuple, Any, Optional

# Dimension indicator and common stop words used for label matching
DIM_STOPWORDS: Set[str] = {
    'height', 'high', 'tall', 'width', 'wide', 'depth', 'deep',
    'length', 'long', 'diameter', 'dimension', 'dimensions',
    'in', 'inch', 'inches', 'the', 'of', 'for', 'or',
    'and', 'to', 'from', 'with', 'unitfriendlydimensionsinches',
    'thick', 'thickness'
}

# Core dimension descriptor keywords
DIM_KEYWORDS: Set[str] = {
    'height', 'high', 'tall', 'width', 'wide', 'depth', 'deep',
    'length', 'long', 'diameter', 'thick', 'thickness'
}

# Priority-based Mapping Cases Specification (C1 to C12)
MAPPING_CASES: List[Dict[str, Any]] = [
    {
        "case": "C1",
        "part_number": "MATCH",
        "part_label": "MATCH",
        "dimension": "MATCH",
        "result": "MATCH",
        "mapped_by": "part_number, part_label, dimension",
        "priority": 1,
    },
    {
        "case": "C4",
        "part_number": "MATCH",
        "part_label": "NOT_MATCH",
        "dimension": "MATCH",
        "result": "MATCH",
        "mapped_by": "part_number, dimension",
        "priority": 2,
    },
    {
        "case": "C7",
        "part_number": "NOT_MATCH",
        "part_label": "MATCH",
        "dimension": "MATCH",
        "result": "MATCH",
        "mapped_by": "part_label, dimension",
        "priority": 3,
    },
    {
        "case": "C10",
        "part_number": "NOT_MATCH",
        "part_label": "NOT_MATCH",
        "dimension": "MATCH",
        "result": "MATCH",
        "mapped_by": "dimension",
        "priority": 4,
    },
    {
        "case": "C2",
        "part_number": "MATCH",
        "part_label": "MATCH",
        "dimension": "PARTIAL_MATCH",
        "result": "PARTIAL_MATCH",
        "mapped_by": "part_number, part_label",
        "priority": 5,
    },
    {
        "case": "C5",
        "part_number": "MATCH",
        "part_label": "NOT_MATCH",
        "dimension": "PARTIAL_MATCH",
        "result": "PARTIAL_MATCH",
        "mapped_by": "part_number",
        "priority": 6,
    },
    {
        "case": "C8",
        "part_number": "NOT_MATCH",
        "part_label": "MATCH",
        "dimension": "PARTIAL_MATCH",
        "result": "PARTIAL_MATCH",
        "mapped_by": "part_label",
        "priority": 7,
    },
    {
        "case": "C11",
        "part_number": "NOT_MATCH",
        "part_label": "NOT_MATCH",
        "dimension": "PARTIAL_MATCH",
        "result": "PARTIAL_MATCH",
        "mapped_by": "dimension",
        "priority": 8,
    },
    {
        "case": "C3",
        "part_number": "MATCH",
        "part_label": "MATCH",
        "dimension": "NOT_MATCH",
        "result": "NOT_MATCH",
        "mapped_by": "part_number, part_label",
        "priority": 9,
    },
    {
        "case": "C6",
        "part_number": "MATCH",
        "part_label": "NOT_MATCH",
        "dimension": "NOT_MATCH",
        "result": "NOT_MATCH",
        "mapped_by": "part_number",
        "priority": 10,
    },
    {
        "case": "C9",
        "part_number": "NOT_MATCH",
        "part_label": "MATCH",
        "dimension": "NOT_MATCH",
        "result": "NOT_MATCH",
        "mapped_by": "part_label",
        "priority": 11,
    },
    {
        "case": "C12",
        "part_number": "NOT_MATCH",
        "part_label": "NOT_MATCH",
        "dimension": "NOT_MATCH",
        "result": "NOT_MATCH",
        "mapped_by": None,
        "priority": 12,
    },
]

# Lookup dictionary mapping (pn_status, lbl_status, dim_status) -> case definition
CASE_LOOKUP: Dict[Tuple[str, str, str], Dict[str, Any]] = {
    (c["part_number"], c["part_label"], c["dimension"]): c
    for c in MAPPING_CASES
}

# Output report column specification in required order
OUTPUT_COLUMNS: List[str] = [
    'index',
    'web_id',
    'missing_1SB_item',
    '1SB_status',
    '1SB_visibility',
    'brand',
    'category',
    'item_group_id',
    'part_group_id',
    'item_part_count',
    'mfr_part_number',
    '1SB_part_number',
    'mfr_part_label',
    '1SB_part_label',
    'mfr_dimension',
    '1SB_dimension',
    'mapped_by',
    'extra_rows',
    'extra_parts',
    'duplicate_ignore',
    'row_match',
    'part_match',
    'item_match',
]

# Columns to horizontally center in the exported report
CENTER_COLS: Set[str] = {
    'index',
    'web_id',
    'product id',
    'missing_1sb_item',
    '1sb_status',
    'missing_osb_item',
    'osb_status',
    'product status',
    'item_group_id',
    'part_group_id',
    'item_part_count',
    'mapped_by',
    'match_type',
    'extra_rows',
    'extra_parts',
    'duplicate_ignore',
    'row_match',
    'part_match',
    'item_match',
}

# Summary sheet column headers and record keys
SUMMARY_HEADERS: List[str] = [
    'BRAND',
    'TOTAL ITEM',
    'MISSING 1SB ITEM',
    'EXTRA 1SB ROWS',
    'EXTRA MFR ROWS',
    'ROW MATCH',
    'ITEM MATCH',
]

SUMMARY_KEYS: List[str] = [
    'brand',
    'total_items',
    'missing_1sb_item',
    'extra_1sb_rows',
    'extra_mfr_rows',
    'row_match',
    'item_match',
]

# Excel formatting constants
HEADER_ROW_HEIGHT: float = 28.35  # 1 cm in points (1 in = 72 pt = 2.54 cm)
DATA_ROW_HEIGHT: float = 19.84    # 0.7 cm in points
HEADER_BG_COLOR: str = '#4682B4'  # Steel Blue
HEADER_FONT_COLOR: str = '#FFFFFF' # White
PART_ALT_BG_COLOR: str = '#D4EEFC' # Light Sky Blue for alternate parts (part_group_id: 2, 4, 6...)
PRODUCT_BORDER_COLOR: str = '#000000' # Black bottom border for last row of unique web_id

# Default tolerance for dimension matching (in inches)
DEFAULT_DIM_TOLERANCE: float = 0.2
