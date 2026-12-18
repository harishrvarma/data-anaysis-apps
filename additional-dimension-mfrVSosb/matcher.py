#!/usr/bin/env python3
"""
Matching Engine for MFR vs OSB Rows

Implements part-number-wise grouping and priority-based matching (Cases C1 to C12):
1. Identifies unique parts in a product by part_number (or part_label).
2. Within each part group, matches MFR and OSB rows using the 12 priority cases.
3. Ensures all rows (mapped and unmapped) of the same part share the same part_key
   (and thus the same part_group_id).
4. Unmapped rows or missing part rows are kept in the appropriate part group with blank
   counterpart columns.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from config import (
    DIM_STOPWORDS,
    DIM_KEYWORDS,
    DEFAULT_DIM_TOLERANCE,
    CASE_LOOKUP,
    MAPPING_CASES,
)


def label_words(lbl: Any) -> List[str]:
    """Extracts alphanumeric words from a label string."""
    words = re.findall(r'[a-zA-Z0-9]+', str(lbl).lower())
    return [w for w in words if w not in {'in'}]


def is_label_match(mfr_lbl: Any, osb_lbl: Any) -> bool:
    """
    Determines if MFR label and OSB part_label match via exact string or
    substantive word overlap, ignoring generic dimension stop-words.
    Prevents matching if both labels have conflicting dimension descriptors
    (e.g. 'Seat depth' vs 'Seat height').
    """
    if not mfr_lbl or not osb_lbl:
        return False
    m_str = str(mfr_lbl).strip().lower()
    o_str = str(osb_lbl).strip().lower()
    if not m_str or not o_str:
        return False
    if m_str == o_str:
        return True

    m_words = set(label_words(m_str))
    o_words = set(label_words(o_str))

    # Reject if both have conflicting dimension descriptor keywords (e.g. depth vs height)
    # Note: synonyms are normalized to canonical dimension descriptors
    def norm_dim_kw(words: set) -> set:
        kw = set()
        for w in words.intersection(DIM_KEYWORDS):
            if w in ('thick', 'thickness', 'deep'):
                kw.add('depth')
            elif w in ('high', 'tall'):
                kw.add('height')
            elif w == 'wide':
                kw.add('width')
            elif w == 'long':
                kw.add('length')
            else:
                kw.add(w)
        return kw

    m_dim_kw = norm_dim_kw(m_words)
    o_dim_kw = norm_dim_kw(o_words)
    if m_dim_kw and o_dim_kw and m_dim_kw != o_dim_kw:
        return False

    # Core non-stop words
    m_core = m_words - DIM_STOPWORDS
    o_core = o_words - DIM_STOPWORDS

    if m_core and o_core:
        if m_core.intersection(o_core):
            return True
        # Check prefix/stem match (e.g. pillow / pillows)
        for mw in m_core:
            for ow in o_core:
                if len(mw) >= 3 and len(ow) >= 3 and (mw.startswith(ow) or ow.startswith(mw)):
                    return True
        return False

    return bool(m_words.intersection(o_words))


def compare_dimension_values(
    dims1: Dict[str, Any],
    dims2: Dict[str, Any],
    tol: float = DEFAULT_DIM_TOLERANCE
) -> bool:
    """
    Compares two dimension dictionaries:
    - Linear dimensions are matched in an un-ordered fashion (all values must match).
    - Weight values are compared if present on both sides.
    - Other/generic measurement values (e.g. single numbers from 'other' or 'Value')
      are also compared.
    - Non-numeric text values in 'other' / 'Value' are compared if present.
    """
    ov1 = dims1.get('other_val')
    ov2 = dims2.get('other_val')
    has_ov1 = ov1 not in ('', None)
    has_ov2 = ov2 not in ('', None)

    linear1 = [dims1[k] for k in ['height', 'width', 'depth', 'length', 'diameter'] if dims1.get(k) not in ('', None)]
    linear2 = [dims2[k] for k in ['height', 'width', 'depth', 'length', 'diameter'] if dims2.get(k) not in ('', None)]

    # 1. If both have other_val (e.g. Distance between recliner and wall: 3 vs 3 inches)
    if has_ov1 and has_ov2:
        if abs(float(ov1) - float(ov2)) <= tol:
            return True
        return False

    # 2. If one side has other_val and the other has a single linear dimension
    if has_ov1 and len(linear2) == 1 and not linear1:
        if abs(float(ov1) - float(linear2[0])) <= tol:
            return True
        return False
    if has_ov2 and len(linear1) == 1 and not linear2:
        if abs(float(ov2) - float(linear1[0])) <= tol:
            return True
        return False

    # 3. Non-numeric raw text match (e.g. matching descriptions in other and Value)
    rt1 = dims1.get('raw_text')
    rt2 = dims2.get('raw_text')
    if rt1 and rt2 and str(rt1).strip().lower() == str(rt2).strip().lower():
        return True

    wt1 = dims1.get('weight')
    wt2 = dims2.get('weight')
    has_wt1 = wt1 not in ('', None)
    has_wt2 = wt2 not in ('', None)

    # Empty rows do not match
    if not linear1 and not linear2 and not has_wt1 and not has_wt2:
        return False
    if (not linear1 and not has_wt1) or (not linear2 and not has_wt2):
        return False

    # Check count of linear dimensions
    if len(linear1) != len(linear2):
        return False

    s1 = sorted([float(x) for x in linear1])
    s2 = sorted([float(x) for x in linear2])
    for v1, v2 in zip(s1, s2):
        if abs(v1 - v2) > tol:
            return False

    # Check weights
    if has_wt1 and has_wt2:
        if abs(float(wt1) - float(wt2)) > max(tol, 0.5):
            return False
    elif (has_wt1 != has_wt2) and not linear1:
        return False

    return True


def get_dimension_match_status(
    dims1: Dict[str, Any],
    dims2: Dict[str, Any],
    tol: float = DEFAULT_DIM_TOLERANCE
) -> str:
    """
    Evaluates dimension match status between two dimension dictionaries:
    - 'MATCH': Full match across all dimensions (and weights if present).
    - 'PARTIAL_MATCH': At least one dimension or weight matches within tolerance.
    - 'NOT_MATCH': No dimensions match or insufficient data.
    """
    if compare_dimension_values(dims1, dims2, tol):
        return 'MATCH'

    linear1: List[float] = []
    for k in ['height', 'width', 'depth', 'length', 'diameter']:
        val = dims1.get(k)
        if val not in ('', None):
            try:
                linear1.append(float(val))
            except (ValueError, TypeError):
                pass

    linear2: List[float] = []
    for k in ['height', 'width', 'depth', 'length', 'diameter']:
        val = dims2.get(k)
        if val not in ('', None):
            try:
                linear2.append(float(val))
            except (ValueError, TypeError):
                pass

    ov1 = dims1.get('other_val')
    ov2 = dims2.get('other_val')
    has_ov1 = ov1 not in ('', None)
    has_ov2 = ov2 not in ('', None)

    # 1. Any linear dimension match between linear1 and linear2
    if linear1 and linear2:
        for v1 in linear1:
            for v2 in linear2:
                if abs(v1 - v2) <= tol:
                    return 'PARTIAL_MATCH'

    # 2. Check if other_val matches any linear dimension
    if has_ov1 and linear2:
        try:
            val1 = float(ov1)
            for v2 in linear2:
                if abs(val1 - v2) <= tol:
                    return 'PARTIAL_MATCH'
        except (ValueError, TypeError):
            pass

    if has_ov2 and linear1:
        try:
            val2 = float(ov2)
            for v1 in linear1:
                if abs(v1 - val2) <= tol:
                    return 'PARTIAL_MATCH'
        except (ValueError, TypeError):
            pass

    # 3. Check matching weights
    wt1 = dims1.get('weight')
    wt2 = dims2.get('weight')
    if wt1 not in ('', None) and wt2 not in ('', None):
        try:
            if abs(float(wt1) - float(wt2)) <= max(tol, 0.5):
                return 'PARTIAL_MATCH'
        except (ValueError, TypeError):
            pass

    return 'NOT_MATCH'


def get_row_part_key(row: Dict[str, Any]) -> str:
    """
    Returns a unique part key for grouping rows by part_number (or part_label).
    If part_number contains duplicate part numbers separated by ';'
    (e.g. 'BS010-PW;BS010-PW'), duplicates are deduplicated so that identical
    repeated parts map to the same part group.
    """
    pn = str(row.get('pn_clean', '')).strip().lower()
    if not pn or pn == 'nan':
        pn = str(row.get('part_number', '')).strip().lower()

    if pn and pn != 'nan':
        tokens = [p.strip() for p in pn.split(';') if p.strip()]
        if tokens:
            unique_pns = sorted(set(tokens))
            return f"pn:{';'.join(unique_pns)}"
        return f"pn:{pn}"

    lbl = str(row.get('lbl_clean', '')).strip().lower()
    if not lbl or lbl == 'nan':
        lbl = str(row.get('part_label', '')).strip().lower()

    if lbl and lbl != 'nan':
        return f"lbl:{lbl}"

    return f"raw:{id(row)}"


def match_part_rows(
    mfr_part_rows: List[Dict[str, Any]],
    osb_part_rows: List[Dict[str, Any]],
    part_key: str
) -> List[Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]], str, str]]:
    """
    Matches MFR and OSB rows within a single part group using the 12 priority-based cases.
    All rows produced in this part group share the given part_key (and thus the same part_group_id).
    Returns list of (mfr_row, osb_row, mapped_by, part_key).
    """
    matched: List[Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]], str, str]] = []

    # 1. Part only exists in MFR (missing in OSB)
    if not osb_part_rows:
        for mr in mfr_part_rows:
            matched.append((mr, None, '', part_key))
        return matched

    # 2. Part only exists in OSB (missing in MFR)
    if not mfr_part_rows:
        for obr in osb_part_rows:
            matched.append((None, obr, '', part_key))
        return matched

    # 3. Part exists on both sides: evaluate all candidate pairs within this part
    candidates = []
    for mi, mr in enumerate(mfr_part_rows):
        pn_m = mr['pn_clean']
        lbl_m = mr['lbl_clean']
        dims_m = mr['dims']

        for oj, obr in enumerate(osb_part_rows):
            pn_o = obr['pn_clean']
            lbl_o = obr['lbl_clean']
            dims_o = obr['dims']

            # Evaluate part_number match
            is_pn_match = bool(pn_m and pn_o and pn_m == pn_o)
            pn_status = "MATCH" if is_pn_match else "NOT_MATCH"

            # Evaluate part_label match
            is_exact_lbl = bool(lbl_m and lbl_o and lbl_m == lbl_o)
            is_lbl_match = bool(lbl_m and lbl_o and is_label_match(lbl_m, lbl_o))
            lbl_status = "MATCH" if is_lbl_match else "NOT_MATCH"

            # Evaluate dimension match status
            dim_status = get_dimension_match_status(dims_m, dims_o)

            case_info = CASE_LOOKUP.get((pn_status, lbl_status, dim_status))
            if case_info:
                priority = case_info['priority']
                mapped_by = case_info['mapped_by'] or ''
                case_name = case_info['case']
            else:
                priority = 12
                mapped_by = ''
                case_name = 'C12'

            tiebreaker = 0 if is_exact_lbl else 1

            candidates.append({
                'priority': priority,
                'tiebreaker': tiebreaker,
                'mi': mi,
                'oj': oj,
                'mapped_by': mapped_by,
                'case': case_name,
            })

    # Sort candidates by priority ascending (1 to 12), then tiebreaker, then original indices
    candidates.sort(key=lambda c: (c['priority'], c['tiebreaker'], c['mi'], c['oj']))

    m_unmapped = set(range(len(mfr_part_rows)))
    o_unmapped = set(range(len(osb_part_rows)))

    # Greedy assignment for priority 1 to 11
    for cand in candidates:
        if cand['priority'] > 11:
            break
        mi = cand['mi']
        oj = cand['oj']
        if mi in m_unmapped and oj in o_unmapped:
            m_unmapped.remove(mi)
            o_unmapped.remove(oj)
            mr = mfr_part_rows[mi]
            obr = osb_part_rows[oj]
            matched.append((mr, obr, cand['mapped_by'], part_key))

    # Handle remaining unmapped rows on both sides under Case C12 (mapped_by is '')
    rem_m = sorted(list(m_unmapped))
    rem_o = sorted(list(o_unmapped))
    min_rem = min(len(rem_m), len(rem_o))

    for k in range(min_rem):
        mi = rem_m[k]
        oj = rem_o[k]
        m_unmapped.remove(mi)
        o_unmapped.remove(oj)
        matched.append((mfr_part_rows[mi], osb_part_rows[oj], '', part_key))

    # Excess MFR rows without OSB counterpart (same part_key)
    for mi in sorted(list(m_unmapped)):
        matched.append((mfr_part_rows[mi], None, '', part_key))

    # Excess OSB rows without MFR counterpart (same part_key)
    for oj in sorted(list(o_unmapped)):
        matched.append((None, osb_part_rows[oj], '', part_key))

    return matched


def match_product_rows(
    mfr_list: List[Dict[str, Any]],
    osb_list: List[Dict[str, Any]]
) -> List[Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]], str, str]]:
    """
    Connects MFR and OSB rows for a single product:
    - CASE 1: If we have at least one part_number in both MFR and 1SB, group by part_number as before.
    - CASE 2: If we don't have any part_number in 1SB or MFR side (or missing either side),
      match all item rows together and group into:
        - 'mapped' (part_group 1 for mapped 1sb-mfr rows)
        - 'unmapped' (part_group 2 for unmapped rows)
    Returns list of (mfr_row, osb_row, mapped_by, part_key).
    """
    if not mfr_list and not osb_list:
        return []

    # Check for CASE 1 vs CASE 2:
    has_mfr_pn = any(bool(r.get('pn_clean')) for r in mfr_list)
    has_osb_pn = any(bool(r.get('pn_clean')) for r in osb_list)

    if has_mfr_pn and has_osb_pn:
        # CASE 1: At least one part_number in both MFR and 1SB -> group by part_number as before
        mfr_by_part: Dict[str, List[Dict[str, Any]]] = {}
        for r in mfr_list:
            pkey = get_row_part_key(r)
            mfr_by_part.setdefault(pkey, []).append(r)

        osb_by_part: Dict[str, List[Dict[str, Any]]] = {}
        for r in osb_list:
            pkey = get_row_part_key(r)
            osb_by_part.setdefault(pkey, []).append(r)

        # Determine unique part keys in stable order: MFR parts first, then any extra OSB parts
        ordered_part_keys: List[str] = []
        for r in mfr_list:
            pkey = get_row_part_key(r)
            if pkey not in ordered_part_keys:
                ordered_part_keys.append(pkey)

        for r in osb_list:
            pkey = get_row_part_key(r)
            if pkey not in ordered_part_keys:
                ordered_part_keys.append(pkey)

        # Process each part group sequentially
        matched_pairs: List[Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]], str, str]] = []
        for pkey in ordered_part_keys:
            m_part_rows = mfr_by_part.get(pkey, [])
            o_part_rows = osb_by_part.get(pkey, [])
            part_pairs = match_part_rows(m_part_rows, o_part_rows, pkey)
            matched_pairs.extend(part_pairs)

        return matched_pairs
    else:
        # CASE 2: Missing part_number on at least one side (or missing either side).
        # Match all item rows together across dimension priority cases C1 to C12.
        raw_pairs = match_part_rows(mfr_list, osb_list, 'item')

        mfr_all_pn = len(mfr_list) > 0 and all(bool(r.get('pn_clean')) for r in mfr_list)
        osb_none_pn = not has_osb_pn

        osb_all_pn = len(osb_list) > 0 and all(bool(r.get('pn_clean')) for r in osb_list)
        mfr_none_pn = not has_mfr_pn

        matched_pairs = []
        if mfr_all_pn and osb_none_pn:
            # 1. Part_number in all rows of MFR item data, but missing in 1SB side completely:
            # Group based on MFR part_number
            for m_row, o_row, m_type, _ in raw_pairs:
                if m_row is not None:
                    pkey = get_row_part_key(m_row)
                else:
                    pkey = 'unmapped'
                matched_pairs.append((m_row, o_row, m_type, pkey))

        elif osb_all_pn and mfr_none_pn:
            # 2. Part_number in all rows of 1SB item data, but missing in MFR side completely:
            # Group based on 1SB part_number
            for m_row, o_row, m_type, _ in raw_pairs:
                if o_row is not None:
                    pkey = get_row_part_key(o_row)
                else:
                    pkey = 'unmapped'
                matched_pairs.append((m_row, o_row, m_type, pkey))

        else:
            # In other cases, work as before: mapped rows as group 1, unmapped as group 2
            for m_row, o_row, m_type, _ in raw_pairs:
                if m_row is not None and o_row is not None:
                    matched_pairs.append((m_row, o_row, m_type, 'mapped'))
                else:
                    matched_pairs.append((m_row, o_row, m_type, 'unmapped'))

        return matched_pairs


if __name__ == '__main__':
    print("Testing matcher module self-checks...")
    assert is_label_match("BACK HEIGHT", "Back") is True
    assert is_label_match("ARM HEIGHT", "Arm") is True
    assert is_label_match("BACK HEIGHT", "Seat") is False
    assert compare_dimension_values(
        {'height': 32, 'width': 39, 'depth': 40},
        {'height': 39, 'width': 40, 'depth': 32}
    ) is True
    assert get_dimension_match_status(
        {'height': 32, 'width': 39, 'depth': 40},
        {'height': 39, 'width': 40, 'depth': 32}
    ) == 'MATCH'
    assert get_dimension_match_status(
        {'height': 32, 'width': 39, 'depth': 40},
        {'height': 39, 'width': 40, 'depth': 35}
    ) == 'PARTIAL_MATCH'
    assert get_dimension_match_status(
        {'height': 32, 'width': 39, 'depth': 40},
        {'height': 10, 'width': 12, 'depth': 14}
    ) == 'NOT_MATCH'

    # Self-check Case 1: 2 rows in MFR and 3 in OSB for same part_number -> exactly 3 rows, same part_key
    m_test = [
        {'pn_clean': 'pn1', 'lbl_clean': 'arm', 'dims': {'height': 20}, 'dimension_str': '20H'},
        {'pn_clean': 'pn1', 'lbl_clean': 'back', 'dims': {'height': 30}, 'dimension_str': '30H'},
    ]
    o_test = [
        {'pn_clean': 'pn1', 'lbl_clean': 'arm', 'dims': {'height': 20}, 'dimension_str': '20H'},
        {'pn_clean': 'pn1', 'lbl_clean': 'back', 'dims': {'height': 30}, 'dimension_str': '30H'},
        {'pn_clean': 'pn1', 'lbl_clean': 'seat', 'dims': {'height': 18}, 'dimension_str': '18H'},
    ]
    res1 = match_product_rows(m_test, o_test)
    assert len(res1) == 3
    assert all(p[3] == 'pn:pn1' for p in res1)
    assert res1[0][0] is not None and res1[0][1] is not None
    assert res1[1][0] is not None and res1[1][1] is not None
    assert res1[2][0] is None and res1[2][1] is not None  # 3rd row MFR is None

    # Self-check Case 2: 3 parts in MFR and 4 parts in OSB -> 4 part groups
    m_test2 = [
        {'pn_clean': 'p1', 'lbl_clean': '', 'dims': {}, 'dimension_str': ''},
        {'pn_clean': 'p2', 'lbl_clean': '', 'dims': {}, 'dimension_str': ''},
        {'pn_clean': 'p3', 'lbl_clean': '', 'dims': {}, 'dimension_str': ''},
    ]
    o_test2 = [
        {'pn_clean': 'p1', 'lbl_clean': '', 'dims': {}, 'dimension_str': ''},
        {'pn_clean': 'p2', 'lbl_clean': '', 'dims': {}, 'dimension_str': ''},
        {'pn_clean': 'p3', 'lbl_clean': '', 'dims': {}, 'dimension_str': ''},
        {'pn_clean': 'p4', 'lbl_clean': '', 'dims': {}, 'dimension_str': ''},
    ]
    res2 = match_product_rows(m_test2, o_test2)
    assert len(res2) == 4
    keys = [p[3] for p in res2]
    assert keys == ['pn:p1', 'pn:p2', 'pn:p3', 'pn:p4']
    assert res2[3][0] is None and res2[3][1] is not None  # p4 MFR is None

    # Self-check Case 3: No part numbers in MFR or OSB -> CASE 2 ('mapped' and 'unmapped')
    m_test3 = [
        {'pn_clean': '', 'lbl_clean': 'arm', 'dims': {'height': 20}, 'dimension_str': '20H'},
        {'pn_clean': '', 'lbl_clean': 'back', 'dims': {'height': 30}, 'dimension_str': '30H'},
    ]
    o_test3 = [
        {'pn_clean': '', 'lbl_clean': 'arm', 'dims': {'height': 20}, 'dimension_str': '20H'},
        {'pn_clean': '', 'lbl_clean': 'seat', 'dims': {'height': 18}, 'dimension_str': '18H'},
    ]
    res3 = match_product_rows(m_test3, o_test3)
    # Row 0: arm-arm matched
    assert res3[0][3] == 'mapped'
    assert res3[0][0] is not None and res3[0][1] is not None
    # Remaining unmapped rows get 'unmapped'
    assert all(p[3] in ('mapped', 'unmapped') for p in res3)

    # Self-check Case 4: MFR has part_numbers in all rows but OSB does not -> grouped by MFR pn
    m_test4 = [
        {'pn_clean': 'pn1', 'lbl_clean': 'arm', 'dims': {'height': 20}, 'dimension_str': '20H'},
        {'pn_clean': 'pn2', 'lbl_clean': 'back', 'dims': {'height': 30}, 'dimension_str': '30H'},
    ]
    o_test4 = [
        {'pn_clean': '', 'lbl_clean': 'arm', 'dims': {'height': 20}, 'dimension_str': '20H'},
        {'pn_clean': '', 'lbl_clean': 'back', 'dims': {'height': 30}, 'dimension_str': '30H'},
    ]
    res4 = match_product_rows(m_test4, o_test4)
    assert len(res4) == 2
    assert res4[0][3] == 'pn:pn1'
    assert res4[1][3] == 'pn:pn2'

    # Self-check Case 4b: 1SB has part_numbers in all rows but MFR does not -> grouped by 1SB pn
    m_test4b = [
        {'pn_clean': '', 'lbl_clean': 'arm', 'dims': {'height': 20}, 'dimension_str': '20H'},
    ]
    o_test4b = [
        {'pn_clean': 'spn1', 'lbl_clean': 'arm', 'dims': {'height': 20}, 'dimension_str': '20H'},
        {'pn_clean': 'spn2', 'lbl_clean': 'extra', 'dims': {'height': 15}, 'dimension_str': '15H'},
    ]
    res4b = match_product_rows(m_test4b, o_test4b)
    assert len(res4b) == 2
    assert res4b[0][3] == 'pn:spn1'
    assert res4b[1][3] == 'pn:spn2'
    # Self-check Case 5: 'Thick' considered as depth
    from dimension_extractor import extract_dimensions, normalize_width_length
    d_mfr = normalize_width_length(extract_dimensions('41.70" W x 1.60" Thick x 29.00" H'))
    d_osb = normalize_width_length(extract_dimensions('41.7"W x 1.6"D x 29"H'))
    assert d_mfr['depth'] == 1.6
    assert d_osb['depth'] == 1.6
    assert compare_dimension_values(d_mfr, d_osb) is True

    # Self-check Case 6: Compact unspaced pattern (e.g. 35Wx17Dx70H)
    d_mfr2 = normalize_width_length(extract_dimensions('35Wx17Dx70H'))
    d_osb2 = normalize_width_length(extract_dimensions('35"W x 17"D x 70"H'))
    assert d_mfr2['width'] == 35.0
    assert d_mfr2['depth'] == 17.0
    assert d_mfr2['height'] == 70.0
    assert compare_dimension_values(d_mfr2, d_osb2) is True

    # Self-check Case 7: Wide, High, Thick pattern (e.g. 61.2" Wide x 50" High x 0.8" Thick)
    d_mfr3 = normalize_width_length(extract_dimensions('61.2" Wide x 50" High x 0.8" Thick'))
    d_osb3 = normalize_width_length(extract_dimensions('61.2"W x 0.8"D x 50"H'))
    assert d_mfr3['width'] == 61.2
    assert d_mfr3['height'] == 50.0
    assert d_mfr3['depth'] == 0.8
    assert compare_dimension_values(d_mfr3, d_osb3) is True

    # Self-check Case 8: in. Length, in. Height, in. Depth pattern vs 1SB W x D x H
    d_mfr4 = normalize_width_length(extract_dimensions('23.7 in. Length, 37.8 in. Height, 21 in. Depth'))
    d_osb4 = normalize_width_length(extract_dimensions('23.7"W x 21"D x 37.8"H'))
    assert d_mfr4['width'] == 23.7
    assert d_mfr4['height'] == 37.8
    assert d_mfr4['depth'] == 21.0
    assert compare_dimension_values(d_mfr4, d_osb4) is True

    m_test8 = [{'pn_clean': '', 'lbl_clean': '', 'dims': d_mfr4, 'dimension_str': '23.7 in. Length, 37.8 in. Height, 21 in. Depth'}]
    o_test8 = [{'pn_clean': '', 'lbl_clean': '', 'dims': d_osb4, 'dimension_str': '23.7"W x 21"D x 37.8"H'}]
    res8 = match_product_rows(m_test8, o_test8)
    assert len(res8) == 1
    assert res8[0][0] is not None and res8[0][1] is not None
    assert res8[0][2] == 'c10_dim_only'

    # Self-check Case 9: Duplicate semicolon-separated MFR part numbers in an item
    # e.g. web_id: qb13300642 with 'BS010-PW;BS010-PW' and 'BS010-PW;BS010-PW;BS010-PW'
    assert get_row_part_key({'pn_clean': 'BS010-PW;BS010-PW'}) == 'pn:bs010-pw'
    assert get_row_part_key({'pn_clean': 'BS010-PW;BS010-PW;BS010-PW'}) == 'pn:bs010-pw'
    assert get_row_part_key({'pn_clean': 'BS010-PW'}) == 'pn:bs010-pw'

    m_test9 = [
        {'pn_clean': 'bs010-pw;bs010-pw', 'lbl_clean': 'chair back width', 'dims': {'width': 16.34}, 'dimension_str': '16.34"W'},
        {'pn_clean': 'bs010-pw;bs010-pw;bs010-pw', 'lbl_clean': 'chair back height', 'dims': {'height': 12.6}, 'dimension_str': '12.6"H'},
    ]
    o_test9 = [
        {'pn_clean': '', 'lbl_clean': 'chair back width', 'dims': {'width': 16.34}, 'dimension_str': '16.34"W'},
        {'pn_clean': '', 'lbl_clean': 'chair back height', 'dims': {'height': 12.6}, 'dimension_str': '12.6"H'},
    ]
    res9 = match_product_rows(m_test9, o_test9)
    assert len(res9) == 2
    # Both rows must share the same part_key 'pn:bs010-pw'
    assert res9[0][3] == 'pn:bs010-pw'
    assert res9[1][3] == 'pn:bs010-pw'

    print("All matcher self-checks passed!")

