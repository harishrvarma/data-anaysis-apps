#!/usr/bin/env python3
"""
Data Processor & Pipeline Orchestrator

Handles preprocessing of OSB and MFR rows, grouping by Web ID,
executing matching logic across all products, assigning sequential
item_group_id and part_group_id identifiers, evaluating match flags
(row_match, part_match, item_match), and ordering final records.
"""

from typing import Any, Dict, List, Set, Tuple
import pandas as pd

from dimension_extractor import (
    extract_dimensions,
    normalize_width_length,
    format_osb_dimension,
    parse_max_val,
)
from matcher import match_product_rows, compare_dimension_values, get_row_part_key


def is_same_dimension(
    unmapped_dims: Dict[str, Any],
    unmapped_str: str,
    mapped_dims_1: Dict[str, Any],
    mapped_dims_2: Dict[str, Any],
    mapped_str_1: str,
    mapped_str_2: str,
) -> bool:
    """
    Checks if an unmapped row's dimension data matches either side of a mapped row.
    """
    u_str = (unmapped_str or '').strip()
    m_str_1 = (mapped_str_1 or '').strip()
    m_str_2 = (mapped_str_2 or '').strip()

    # 1. Exact string match if non-empty
    if u_str and (u_str == m_str_1 or u_str == m_str_2):
        return True

    # 2. Value-level dimension comparison
    if unmapped_dims:
        if mapped_dims_1 and compare_dimension_values(unmapped_dims, mapped_dims_1):
            return True
        if mapped_dims_2 and compare_dimension_values(unmapped_dims, mapped_dims_2):
            return True

    return False


def preprocess_osb_rows(df_osb: pd.DataFrame, target_web_ids: set) -> Dict[str, List[Dict[str, Any]]]:
    """
    Preprocesses OSB rows for target web_ids, extracting dimensions,
    applying width/length normalization, and formatting osb_dimension.
    """
    osb_by_web_id: Dict[str, List[Dict[str, Any]]] = {}

    # Filter to relevant web_ids only for performance
    df_filtered = df_osb[df_osb['web_id'].isin(target_web_ids)].copy()

    for _, row in df_filtered.iterrows():
        wid = str(row.get('web_id', '')).strip()
        if not wid:
            continue

        raw_pn = str(row.get('part_number', '')).strip() if pd.notna(row.get('part_number')) else ''
        raw_lbl = str(row.get('part_label', '')).strip() if pd.notna(row.get('part_label')) else ''
        pn_clean = raw_pn.lower() if raw_pn and raw_pn.lower() != 'nan' else ''
        lbl_clean = raw_lbl.lower() if raw_lbl and raw_lbl.lower() != 'nan' else ''

        # Extract dimensions: if 'other' is populated, ignore separated columns
        raw_other = str(row.get('other', '')).strip() if pd.notna(row.get('other')) else ''
        if raw_other and raw_other.lower() != 'nan':
            dims = extract_dimensions(raw_other, raw_lbl)
            fallback = raw_other
        else:
            dims = {
                'height': parse_max_val(row.get('height')),
                'width': parse_max_val(row.get('width')),
                'depth': parse_max_val(row.get('depth')),
                'length': parse_max_val(row.get('length')),
                'diameter': parse_max_val(row.get('diameter')),
                'weight': parse_max_val(row.get('weight')),
                'other_val': '',
                'raw_text': '',
            }
            fallback = ''

        dims = normalize_width_length(dims)
        formatted_dim = format_osb_dimension(dims, raw_fallback=fallback)

        record = {
            'status': str(row.get('status', '')).strip() if pd.notna(row.get('status')) else '',
            'visibility': str(row.get('visibility', '')).strip() if pd.notna(row.get('visibility')) else '',
            'brand': str(row.get('brand', '')).strip() if pd.notna(row.get('brand')) else '',
            'category': str(row.get('category', '')).strip() if pd.notna(row.get('category')) else '',
            'part_number': raw_pn if raw_pn.lower() != 'nan' else '',
            'part_label': raw_lbl if raw_lbl.lower() != 'nan' else '',
            'pn_clean': pn_clean,
            'lbl_clean': lbl_clean,
            'dims': dims,
            'dimension_str': formatted_dim,
        }

        if wid not in osb_by_web_id:
            osb_by_web_id[wid] = []
        osb_by_web_id[wid].append(record)

    return osb_by_web_id


def preprocess_mfr_rows(df_mfr: pd.DataFrame) -> Dict[str, List[Dict[str, Any]]]:
    """
    Preprocesses MFR rows, extracting dimensions from the 'Value' column
    and normalizing width/length.
    """
    mfr_by_web_id: Dict[str, List[Dict[str, Any]]] = {}

    for _, row in df_mfr.iterrows():
        wid = str(row.get('Web ID', '')).strip()
        if not wid or wid.lower() == 'nan':
            continue

        raw_pn = str(row.get('part_number', '')).strip() if pd.notna(row.get('part_number')) else ''
        raw_lbl = str(row.get('Label', '')).strip() if pd.notna(row.get('Label')) else ''
        raw_val = str(row.get('Value', '')).strip() if pd.notna(row.get('Value')) else ''

        pn_clean = raw_pn.lower() if raw_pn and raw_pn.lower() != 'nan' else ''
        lbl_clean = raw_lbl.lower() if raw_lbl and raw_lbl.lower() != 'nan' else ''

        dims = extract_dimensions(raw_val, raw_lbl)
        dims = normalize_width_length(dims)

        record = {
            'brand': str(row.get('Brand', '')).strip() if pd.notna(row.get('Brand')) else '',
            'category': str(row.get('Category', '')).strip() if pd.notna(row.get('Category')) else '',
            'part_number': raw_pn if raw_pn.lower() != 'nan' else '',
            'part_label': raw_lbl if raw_lbl.lower() != 'nan' else '',
            'dimension_str': raw_val if raw_val.lower() != 'nan' else '',
            'pn_clean': pn_clean,
            'lbl_clean': lbl_clean,
            'dims': dims,
        }

        if wid not in mfr_by_web_id:
            mfr_by_web_id[wid] = []
        mfr_by_web_id[wid].append(record)

    return mfr_by_web_id


def generate_report_records(
    df_mfr: pd.DataFrame,
    df_osb: pd.DataFrame
) -> List[Dict[str, Any]]:
    """
    Main processing routine that pairs MFR and OSB records, establishes IDs,
    evaluates match flags, and sorts the dataset into final report records.
    """
    # 1. Preprocess data
    target_web_ids = set(df_mfr['Web ID'].dropna().str.strip().unique())
    print(f"Pre-processing OSB records for {len(target_web_ids)} MFR Web IDs ...")
    osb_data_by_wid = preprocess_osb_rows(df_osb, target_web_ids)

    print("Pre-processing MFR records ...")
    mfr_data_by_wid = preprocess_mfr_rows(df_mfr)

    # 2. Sort products by brand ascending, category ascending, Web ID
    product_keys = []
    for wid, rows in mfr_data_by_wid.items():
        brand = rows[0]['brand'] if rows else ''
        category = rows[0]['category'] if rows else ''
        product_keys.append((brand.lower(), category.lower(), wid, brand, category))

    product_keys.sort(key=lambda x: (x[0], x[1], x[2]))

    raw_records: List[Dict[str, Any]] = []
    current_item_id = 0
    current_part_id = 0

    print("Matching product parts and dimensions ...")
    for _, _, wid, mfr_brand, mfr_category in product_keys:
        current_item_id += 1
        mfr_rows = mfr_data_by_wid.get(wid, [])
        osb_rows = osb_data_by_wid.get(wid, [])

        is_missing_osb = len(osb_rows) == 0

        # Retrieve default OSB status & visibility if available
        osb_status_val = osb_rows[0]['status'] if osb_rows else ''
        osb_visibility_val = osb_rows[0]['visibility'] if osb_rows else ''

        if is_missing_osb:
            # All MFR rows are preserved with missing_1SB_item = 'Yes'
            # If all MFR rows have part_number, group by MFR part_number; otherwise single part group
            mfr_all_pn = len(mfr_rows) > 0 and all(bool(r.get('pn_clean')) for r in mfr_rows)
            part_map = {}
            if not mfr_all_pn:
                current_part_id += 1

            for m_row in mfr_rows:
                if mfr_all_pn:
                    pkey = get_row_part_key(m_row)
                    if pkey not in part_map:
                        current_part_id += 1
                        part_map[pkey] = current_part_id
                    row_part_id = part_map[pkey]
                else:
                    row_part_id = current_part_id

                rec = {
                    'web_id': wid,
                    'missing_1SB_item': 'Yes',
                    '1SB_status': '',
                    '1SB_visibility': '',
                    'brand': mfr_brand,
                    'category': mfr_category,
                    'item_group_id': current_item_id,
                    'part_group_id': row_part_id,
                    'item_part_count': 0,
                    'mfr_part_number': m_row['part_number'],
                    '1SB_part_number': '',
                    'mfr_part_label': m_row['part_label'],
                    '1SB_part_label': '',
                    'mfr_dimension': m_row['dimension_str'],
                    '1SB_dimension': '',
                    'mapped_by': '',
                    'extra_rows': '',
                    'extra_parts': '',
                    'duplicate_ignore': '',
                    'row_match': 'No',
                    'part_match': 'No',
                    'item_match': 'No',
                    'm_dims': m_row['dims'],
                    'o_dims': {},
                }
                raw_records.append(rec)
        else:
            # Sets of cleaned part numbers for this item to determine extra parts
            mfr_pns = {r['pn_clean'] for r in mfr_rows if r.get('pn_clean')}
            osb_pns = {r['pn_clean'] for r in osb_rows if r.get('pn_clean')}

            pairs = match_product_rows(mfr_rows, osb_rows)
            part_map = {}
            for m_row, o_row, m_type, pkey in pairs:
                if pkey not in part_map:
                    current_part_id += 1
                    part_map[pkey] = current_part_id

                # Evaluate row_match
                row_match = 'No'
                m_dims = m_row['dims'] if m_row else {}
                o_dims = o_row['dims'] if o_row else {}

                if m_row and o_row:
                    if compare_dimension_values(m_dims, o_dims):
                        row_match = 'Yes'

                extra_rows_val = '1SB' if (m_row is None and o_row is not None) else ('MFR' if (o_row is None and m_row is not None) else '')

                # Evaluate extra_parts:
                # Within same ITEM GROUP ID:
                # If part_number is available in MFR but missing in 1SB side -> extra_parts: MFR
                # If missing in MFR but available in 1SB -> extra_parts: 1SB
                extra_parts_val = ''
                m_pn = m_row.get('pn_clean', '') if m_row else ''
                o_pn = o_row.get('pn_clean', '') if o_row else ''
                if m_pn and m_pn not in osb_pns:
                    extra_parts_val = 'MFR'
                elif o_pn and o_pn not in mfr_pns:
                    extra_parts_val = '1SB'

                rec = {
                    'web_id': wid,
                    'missing_1SB_item': '',
                    '1SB_status': o_row['status'] if o_row and o_row['status'] else osb_status_val,
                    '1SB_visibility': o_row['visibility'] if o_row and o_row['visibility'] else osb_visibility_val,
                    'brand': mfr_brand,
                    'category': mfr_category,
                    'item_group_id': current_item_id,
                    'part_group_id': part_map[pkey],
                    'item_part_count': 0,
                    'mfr_part_number': m_row['part_number'] if m_row else '',
                    '1SB_part_number': o_row['part_number'] if o_row else '',
                    'mfr_part_label': m_row['part_label'] if m_row else '',
                    '1SB_part_label': o_row['part_label'] if o_row else '',
                    'mfr_dimension': m_row['dimension_str'] if m_row else '',
                    '1SB_dimension': o_row['dimension_str'] if o_row else '',
                    'mapped_by': m_type,
                    'extra_rows': extra_rows_val,
                    'extra_parts': extra_parts_val,
                    'duplicate_ignore': '',
                    'row_match': row_match,
                    'part_match': 'No',
                    'item_match': 'No',
                    'm_dims': m_dims,
                    'o_dims': o_dims,
                }
                raw_records.append(rec)

    # 3. Identify duplicate unmapped rows per item part (part_group_id)
    # If a part group has a mapped row (row_match == 'Yes') and an unmapped row (row_match == 'No')
    # with identical dimension data, mark duplicate_ignore = 'Yes' on the unmapped row.
    records_by_part: Dict[int, List[Dict[str, Any]]] = {}
    for r in raw_records:
        records_by_part.setdefault(r['part_group_id'], []).append(r)

    for pid, p_rows in records_by_part.items():
        mapped_rows = [r for r in p_rows if r['row_match'] == 'Yes']
        if not mapped_rows:
            continue

        for r in p_rows:
            if r['row_match'] == 'Yes':
                continue

            # Check unmapped 1SB row (MFR side is blank)
            is_1sb_only = not (r.get('mfr_part_number') or r.get('mfr_part_label') or r.get('mfr_dimension'))
            if is_1sb_only:
                for m in mapped_rows:
                    if is_same_dimension(
                        r.get('o_dims', {}),
                        r.get('1SB_dimension', ''),
                        m.get('o_dims', {}),
                        m.get('m_dims', {}),
                        m.get('1SB_dimension', ''),
                        m.get('mfr_dimension', ''),
                    ):
                        r['duplicate_ignore'] = 'Yes'
                        break

            # Check unmapped MFR row (1SB side is blank)
            is_mfr_only = not (r.get('1SB_part_number') or r.get('1SB_part_label') or r.get('1SB_dimension'))
            if is_mfr_only:
                for m in mapped_rows:
                    if is_same_dimension(
                        r.get('m_dims', {}),
                        r.get('mfr_dimension', ''),
                        m.get('m_dims', {}),
                        m.get('o_dims', {}),
                        m.get('mfr_dimension', ''),
                        m.get('1SB_dimension', ''),
                    ):
                        r['duplicate_ignore'] = 'Yes'
                        break

    # 4. Calculate part_match (Yes if all non-ignored rows for this part_group_id have row_match == 'Yes')
    part_group_results: Dict[int, bool] = {}
    for r in raw_records:
        if r.get('duplicate_ignore') == 'Yes':
            continue
        pid = r['part_group_id']
        is_yes = (r['row_match'] == 'Yes')
        if pid not in part_group_results:
            part_group_results[pid] = is_yes
        else:
            part_group_results[pid] = part_group_results[pid] and is_yes

    for r in raw_records:
        r['part_match'] = 'Yes' if part_group_results.get(r['part_group_id'], False) else 'No'

    # 5. Calculate item_part_count and item_match
    # item_part_count is the count of unique parts (part_group_id) for that item
    item_parts_map: Dict[int, Set[int]] = {}
    for r in raw_records:
        item_parts_map.setdefault(r['item_group_id'], set()).add(r['part_group_id'])

    item_group_results: Dict[int, bool] = {}
    for iid, pids in item_parts_map.items():
        # Item matches if all unique parts in this item match
        item_group_results[iid] = all(part_group_results.get(pid, False) for pid in pids)

    for r in raw_records:
        iid = r['item_group_id']
        r['item_part_count'] = len(item_parts_map[iid])
        r['item_match'] = 'Yes' if item_group_results.get(iid, False) else 'No'

    # 6. Sort records according to output order specification:
    # brand ascending, category ascending, item_group_id, part_group_id
    raw_records.sort(key=lambda x: (
        x['brand'].lower(),
        x['category'].lower(),
        x['item_group_id'],
        x['part_group_id']
    ))

    # 7. Assign 1-indexed row number
    for idx, r in enumerate(raw_records, start=1):
        r['index'] = idx

    return raw_records


def generate_brand_summary(
    records: List[Dict[str, Any]]
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """
    Generates a brand-wise summary and overall total summary from comparison records.
    Returns:
        total_summary: Dict with aggregated metrics across all brands
        brand_summaries: List of Dicts with metrics per brand, sorted alphabetically
    """
    records_by_brand: Dict[str, List[Dict[str, Any]]] = {}
    brand_display_names: Dict[str, str] = {}

    for r in records:
        brand = str(r.get('brand', '')).strip()
        brand_key = brand.lower()
        if brand_key not in brand_display_names:
            brand_display_names[brand_key] = brand
        records_by_brand.setdefault(brand_key, []).append(r)

    brand_summaries: List[Dict[str, Any]] = []

    for b_key in sorted(records_by_brand.keys()):
        b_records = records_by_brand[b_key]
        display_brand = brand_display_names[b_key]

        total_items = len({r['item_group_id'] for r in b_records if r.get('item_group_id') is not None})
        missing_1sb_items = len({
            r['item_group_id'] for r in b_records
            if (r.get('missing_1SB_item') or r.get('missing_1sb_item')) == 'Yes' and r.get('item_group_id') is not None
        })
        extra_1sb_rows = sum(1 for r in b_records if r.get('extra_rows') == '1SB')
        extra_mfr_rows = sum(1 for r in b_records if r.get('extra_rows') == 'MFR')
        row_matches = sum(1 for r in b_records if r.get('row_match') == 'Yes')
        item_matches = len({
            r['item_group_id'] for r in b_records
            if r.get('item_match') == 'Yes' and r.get('item_group_id') is not None
        })

        brand_summaries.append({
            'brand': display_brand,
            'total_items': total_items,
            'missing_1sb_item': missing_1sb_items,
            'extra_1sb_rows': extra_1sb_rows,
            'extra_mfr_rows': extra_mfr_rows,
            'row_match': row_matches,
            'item_match': item_matches,
        })

    total_items_all = len({r['item_group_id'] for r in records if r.get('item_group_id') is not None})
    missing_1sb_all = len({
        r['item_group_id'] for r in records
        if (r.get('missing_1SB_item') or r.get('missing_1sb_item')) == 'Yes' and r.get('item_group_id') is not None
    })
    extra_1sb_all = sum(1 for r in records if r.get('extra_rows') == '1SB')
    extra_mfr_all = sum(1 for r in records if r.get('extra_rows') == 'MFR')
    row_matches_all = sum(1 for r in records if r.get('row_match') == 'Yes')
    item_matches_all = len({
        r['item_group_id'] for r in records
        if r.get('item_match') == 'Yes' and r.get('item_group_id') is not None
    })

    total_summary = {
        'brand': 'Total',
        'total_items': total_items_all,
        'missing_1sb_item': missing_1sb_all,
        'extra_1sb_rows': extra_1sb_all,
        'extra_mfr_rows': extra_mfr_all,
        'row_match': row_matches_all,
        'item_match': item_matches_all,
    }

    return total_summary, brand_summaries
