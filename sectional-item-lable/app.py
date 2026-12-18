import os
import pandas as pd
import re
import json
import xlsxwriter
from difflib import SequenceMatcher

def load_config(json_path='mappings.json'):
    """
    Load normalization mappings and noise words.
    """

    try:
        with open(json_path, 'r') as f:
            config = json.load(f)

    except FileNotFoundError:
        print(f"Error: {json_path} missing.")
        return {}, []

    manual_mappings = config.get('manual_mappings', {})
    noise_words = [
        word.upper()
        for word in config.get('noise_words', [])
    ]

    flat_mappings = {}

    for target, synonyms in manual_mappings.items():

        for syn in synonyms:
            flat_mappings[syn.upper()] = target.upper()

    # longest synonym first
    sorted_mappings = {
        k: flat_mappings[k]
        for k in sorted(flat_mappings.keys(), key=len, reverse=True)
    }

    return sorted_mappings, noise_words


JSON_MAPPINGS, NOISE_WORDS = load_config()


def load_options(csv_path='files/new_part_type_options.csv'):
    """
    Load options dynamically from new_part_type_options.csv.
    """
    try:
        df = pd.read_csv(csv_path)
        # Normalize column names to uppercase to match the CSV's uppercase headers
        df.columns = [str(c).strip().upper() for c in df.columns]
        if 'BASE POSITION' in df.columns:
            df['BASE POSITION'] = df['BASE POSITION'].ffill()
        df = df.dropna(subset=['BASE POSITION', 'PART TYPE OPTIONS'])
        
        non_generalize = []
        generalize = []
        
        for _, row in df.iterrows():
            opt = str(row['PART TYPE OPTIONS']).strip()
            base_pos = str(row['BASE POSITION']).strip()
            if base_pos.upper() == 'GENERALIZE':
                generalize.append(opt)
            else:
                non_generalize.append(opt)
                
        def unique_list(seq):
            seen = set()
            return [x for x in seq if not (x in seen or seen.add(x))]
            
        return unique_list(non_generalize), unique_list(generalize)
    except Exception as e:
        print(f"Error loading options from {csv_path}: {e}")
        return [], []


OPTIONS_NON_GENERALIZE, OPTIONS_GENERALIZE = load_options()
OPTIONS = OPTIONS_NON_GENERALIZE + OPTIONS_GENERALIZE


def normalize_text(text):
    """
    Normalize furniture text for matching.
    """

    if pd.isna(text):
        return ""

    text = str(text).upper().strip()

    if not text:
        return ""

    # remove numbering
    text = re.sub(
        r'[\(\[\{]?\d+\s*/\s*\d+[\)\]\}]?',
        ' ',
        text
    )

    # normalize separators
    text = text.replace('-', ' ')
    text = text.replace('/', ' ')

    # remove symbols
    text = re.sub(r'[^A-Z0-9\s]', ' ', text)

    # apply mappings
    for synonym, target in JSON_MAPPINGS.items():

        pattern = r'\b' + re.escape(synonym) + r'\b'

        text = re.sub(pattern, target, text)

    # remove noise words
    for noise in NOISE_WORDS:

        pattern = r'\b' + re.escape(noise) + r'\b'

        text = re.sub(pattern, ' ', text)

    # cleanup spaces
    text = re.sub(r'\s+', ' ', text).strip()

    return text


def get_non_noise_words(text):
    if not isinstance(text, str):
        return []
    # Remove numbering like (5/6)
    text = re.sub(r'[\(\[\{]?\d+\s*/\s*\d+[\)\]\}]?', ' ', text)
    # Normalize separators
    text = text.replace('-', ' ').replace('/', ' ')
    # Remove non-alphanumeric symbols
    text = re.sub(r'[^A-Z0-9\s]', ' ', text.upper())
    return [w for w in text.split() if w and w not in NOISE_WORDS]


def get_raw_tokens(text):
    return set(get_non_noise_words(text))


def preprocess_options(options_list):
    """
    Preprocess options for matching.
    """

    processed = {}

    for opt in options_list:

        normalized = normalize_text(opt)

        processed[opt] = {
            'normalized': normalized,
            'tokens': set(normalized.split()),
            'non_noise_word_count': len(get_non_noise_words(opt)),
            'raw_tokens': get_raw_tokens(opt)
        }

    return processed


OPTIONS_PROCESSED = preprocess_options(OPTIONS)

OPTIONS_SORTED_PRECOMPUTED_NON_GENERALIZE = []
for opt in sorted(OPTIONS_NON_GENERALIZE, key=lambda x: (len(normalize_text(x).split()), len(x)), reverse=True):
    norm = normalize_text(opt)
    OPTIONS_SORTED_PRECOMPUTED_NON_GENERALIZE.append((opt, norm, norm.split()))

OPTIONS_SORTED_PRECOMPUTED_GENERALIZE = []
for opt in sorted(OPTIONS_GENERALIZE, key=lambda x: (len(normalize_text(x).split()), len(x)), reverse=True):
    norm = normalize_text(opt)
    OPTIONS_SORTED_PRECOMPUTED_GENERALIZE.append((opt, norm, norm.split()))


def _find_best_match_internal(part_name, cleaned_input, input_words, input_tokens, has_laf_raf, precomputed_list, processed_dict):
    candidates = []

    # 1. Contiguous Subphrase Matches
    for opt, opt_normalized, opt_words in precomputed_list:
        if has_laf_raf and 'corner' in opt.lower() and not ('laf' in opt.lower() or 'raf' in opt.lower()):
            continue
        if not opt_normalized:
            continue
        
        # Check if opt_words is a contiguous sublist of input_words
        is_contiguous = False
        for i in range(len(input_words) - len(opt_words) + 1):
            if input_words[i:i+len(opt_words)] == opt_words:
                is_contiguous = True
                break
        
        if is_contiguous:
            option_tokens = set(opt_words)
            overlap_count = len(option_tokens)
            overlap_ratio = 1.0  # perfect contiguous match
            similarity = SequenceMatcher(None, cleaned_input, opt_normalized).ratio()
            is_single_word = len(option_tokens) == 1

            candidates.append({
                'option': opt,
                'overlap_count': overlap_count,
                'overlap_ratio': overlap_ratio,
                'similarity': similarity,
                'token_count': len(option_tokens),
                'is_single_word': is_single_word,
                'is_contiguous': True
            })

    # 2. Token Subset Matches (if not already matched contiguously)
    matched_options = {c['option'] for c in candidates}
    for opt, opt_normalized, opt_words in precomputed_list:
        if opt in matched_options:
            continue
        if has_laf_raf and 'corner' in opt.lower() and not ('laf' in opt.lower() or 'raf' in opt.lower()):
            continue

        metadata = processed_dict.get(opt)
        if not metadata:
            continue

        option_tokens = metadata['tokens']

        # Option tokens must be a subset of input tokens (subset rule)
        if not option_tokens.issubset(input_tokens):
            continue

        common_tokens = input_tokens.intersection(option_tokens)
        overlap_count = len(common_tokens)
        overlap_ratio = overlap_count / len(option_tokens)

        # require minimum overlap quality
        if overlap_ratio < 0.60:
            continue

        similarity = SequenceMatcher(
            None,
            cleaned_input,
            metadata['normalized']
        ).ratio()

        is_single_word = len(option_tokens) == 1

        candidates.append({
            'option': opt,
            'overlap_count': overlap_count,
            'overlap_ratio': overlap_ratio,
            'similarity': similarity,
            'token_count': len(option_tokens),
            'is_single_word': is_single_word,
            'is_contiguous': False
        })

    if not candidates:
        return ''

    # Sorting priority:
    # 1. Multi-word first
    # 2. Higher overlap count (more matched tokens)
    # 3. Higher option token count (more specific)
    # 4. Contiguous matches first
    # 5. Better similarity
    candidates = sorted(
        candidates,
        key=lambda x: (
            not x['is_single_word'],
            x['overlap_count'],
            x['token_count'],
            x['is_contiguous'],
            x['similarity']
        ),
        reverse=True
    )

    best = candidates[0]

    # weak confidence reject
    if best['overlap_ratio'] < 0.75:
        return ''

    return best['option']


def find_best_match(part_name):
    # Call normalize_text ONCE and reuse throughout the function
    cleaned_input = normalize_text(part_name)
    if not cleaned_input:
        return ''

    input_words = cleaned_input.split()
    input_tokens = set(input_words)

    # Check if LAF or RAF (or common synonyms) is present in simple_part_name
    raw_upper = str(part_name).upper()
    has_laf_raf = False
    if (any(x in raw_upper for x in ["LAF", "RAF", "LF", "RF", "LSF", "RSF", "LEFT", "RIGHT", "L A F", "R A F"]) or
        "LAF" in input_tokens or "RAF" in input_tokens):
        has_laf_raf = True

    # First attempt: Match against non-generalize options
    match = _find_best_match_internal(
        part_name, cleaned_input, input_words, input_tokens, has_laf_raf,
        OPTIONS_SORTED_PRECOMPUTED_NON_GENERALIZE, OPTIONS_PROCESSED
    )
    if match:
        return match

    # Second attempt: Fallback to generalize options
    return _find_best_match_internal(
        part_name, cleaned_input, input_words, input_tokens, has_laf_raf,
        OPTIONS_SORTED_PRECOMPUTED_GENERALIZE, OPTIONS_PROCESSED
    )
def compute_row_status(row):
    s = row.get('simple_part_type_label')
    m = row.get('mapped_option')
    
    s_empty = pd.isna(s) or str(s).strip() == ""
    m_empty = pd.isna(m) or str(m).strip() == ""
    
    if s_empty and m_empty:
        return 'Empty'
    
    s_val = str(s).strip() if not s_empty else ""
    m_val = str(m).strip() if not m_empty else ""
    
    if not s_empty and not m_empty:
        if s_val == m_val:
            return 'Matched'
        else:
            return 'Not Matched - Exists'
    elif not s_empty and m_empty:
        return 'Not Matched - Exists From Data Team'
    else:  # s_empty and not m_empty
        return 'Not Matched - Exists From Script'


def compute_script_option_word_count(row):
    s = row.get('simple_part_type_label')
    m = row.get('mapped_option')
    
    s_empty = pd.isna(s) or str(s).strip() == ""
    m_empty = pd.isna(m) or str(m).strip() == ""
    
    s_words = len(str(s).strip().split()) if not s_empty else 0
    m_words = len(str(m).strip().split()) if not m_empty else 0
    
    if m_words > s_words:
        return 'Higher'
    elif m_words < s_words:
        return 'Lower'
    else:
        return 'Equal'


def write_to_excel(df, excel_path='sectional-products-report.xlsx'):
    """
    Write dataframe to Excel using xlsxwriter with frozen, styled headers
    and alternating gray item groups. Includes a summary sheet at the beginning.
    """
    print(f"Generating styled Excel file: {excel_path}...")
    
    # Calculate summary data
    unique_parts = df.dropna(subset=['simple_brand_name', 'simple_link_part_number']).drop_duplicates(subset=['simple_brand_name', 'simple_link_part_number'])
    
    summary_data = []
    brands = sorted(df['simple_brand_name'].dropna().unique())
    
    status_columns = [
        'Matched', 'Not Matched - Exists', 
        'Not Matched - Exists From Data Team', 
        'Not Matched - Exists From Script', 'Empty'
    ]
    
    for brand in brands:
        brand_parts = unique_parts[unique_parts['simple_brand_name'] == brand]
        
        row = {'brand': brand}
        total = 0
        for status in status_columns:
            count = int((brand_parts['row_status'] == status).sum())
            row[status] = count
            total += count
            
        row['total'] = total
        summary_data.append(row)
        
    summary_df = pd.DataFrame(summary_data)
    summary_cols = ['brand', 'total'] + status_columns
    if not summary_df.empty:
        summary_df = summary_df[summary_cols]
    else:
        summary_df = pd.DataFrame(columns=summary_cols)

    workbook = xlsxwriter.Workbook(excel_path)
    
    # 1. SUMMARY worksheet (added first)
    summary_worksheet = workbook.add_worksheet('SUMMARY')
    summary_worksheet.hide_gridlines(0)
    summary_worksheet.freeze_panes(1, 0)
    
    # 2. BUNDLE + SIMPLE worksheet
    worksheet = workbook.add_worksheet('BUNDLE + SIMPLE')
    worksheet.hide_gridlines(0)
    worksheet.freeze_panes(1, 0)
    
    # Alignments and colors configurations for BUNDLE + SIMPLE
    center_cols = {c.lower() for c in [
        'index', 'unique_item_key', 'item_row_count', 'required', 'is_default', 'row_status', 'item_status', 'script_option_word_count'
    ]}
    
    # Alignments and colors configurations for SUMMARY
    summary_center_cols = {c.lower() for c in [
        'total', 'matched', 'not matched - exists', 
        'not matched - exists from data team', 'not matched - exists from script', 'empty'
    ]}
    
    # Formats
    header_left = workbook.add_format({
        'bold': True,
        'bg_color': '#87CEEB',  # Sky Blue
        'border': 1,
        'border_color': '#D3D3D3',
        'align': 'left',
        'valign': 'vcenter'
    })
    
    header_center = workbook.add_format({
        'bold': True,
        'bg_color': '#87CEEB',  # Sky Blue
        'border': 1,
        'border_color': '#D3D3D3',
        'align': 'center',
        'valign': 'vcenter'
    })
    
    gray_left = workbook.add_format({
        'bg_color': '#E0E0E0',  # Gray
        'border': 1,
        'border_color': '#C0C0C0',
        'align': 'left',
        'valign': 'vcenter'
    })
    
    gray_center = workbook.add_format({
        'bg_color': '#E0E0E0',  # Gray
        'border': 1,
        'border_color': '#C0C0C0',
        'align': 'center',
        'valign': 'vcenter'
    })
    
    white_left = workbook.add_format({
        'bg_color': '#FFFFFF',
        'border': 1,
        'border_color': '#E0E0E0',
        'align': 'left',
        'valign': 'vcenter'
    })
    
    white_center = workbook.add_format({
        'bg_color': '#FFFFFF',
        'border': 1,
        'border_color': '#E0E0E0',
        'align': 'center',
        'valign': 'vcenter'
    })
    
    # Write SUMMARY headers
    summary_headers = list(summary_df.columns)
    for col_num, header in enumerate(summary_headers):
        is_center = header.lower() in summary_center_cols
        summary_worksheet.write(0, col_num, header.upper(), header_center if is_center else header_left)
    summary_worksheet.set_row(0, 24)
    
    # Write SUMMARY rows
    for row_num, (_, row) in enumerate(summary_df.iterrows(), start=1):
        summary_worksheet.set_row(row_num, 20)
        for col_num, header in enumerate(summary_headers):
            val = row[header]
            if pd.isna(val):
                val = ""
            is_center = header.lower() in summary_center_cols
            active_format = white_center if is_center else white_left
            summary_worksheet.write(row_num, col_num, val, active_format)
            
    # Auto-adjust SUMMARY column widths dynamically
    for col_num, col_name in enumerate(summary_headers):
        max_len = len(col_name)
        if not summary_df.empty:
            max_val_len = summary_df[col_name].map(lambda x: len(str(x)) if pd.notna(x) else 0).max()
            if pd.notna(max_val_len):
                max_len = max(max_len, int(max_val_len))
        
        col_width = min(max(max_len + 3, 10), 50)
        summary_worksheet.set_column(col_num, col_num, col_width)
        
    # Write BUNDLE + SIMPLE headers
    headers = list(df.columns)
    for col_num, header in enumerate(headers):
        is_center = header.lower() in center_cols
        worksheet.write(0, col_num, header.upper(), header_center if is_center else header_left)
    worksheet.set_row(0, 24)  # Comfortable header row height
    
    current_group_key = None
    group_color_flag = False  # Alternates color groups
    
    # Write BUNDLE + SIMPLE rows
    for row_num, (_, row) in enumerate(df.iterrows(), start=1):
        b_id = row.get('bundle_web_id') if 'bundle_web_id' in row else None
        s_id = row.get('simple_web_id') if 'simple_web_id' in row else None
        
        # Determine item group
        is_bundle = False
        if pd.notna(b_id):
            b_id_str = str(b_id).strip()
            if b_id_str != '' and b_id_str.lower() != 'nan':
                is_bundle = True
                
        if is_bundle:
            g_key = f"bundle_{b_id_str}"
        else:
            s_id_str = str(s_id).strip() if pd.notna(s_id) else ''
            g_key = f"simple_{s_id_str}"
            
        if g_key != current_group_key:
            group_color_flag = not group_color_flag
            current_group_key = g_key
            
        worksheet.set_row(row_num, 20)  # Comfortable row height
        
        for col_num, header in enumerate(headers):
            val = row[header]
            # Clean up NaNs to keep Excel empty/clean
            if pd.isna(val):
                val = ""
            
            is_center = header.lower() in center_cols
            if group_color_flag:
                active_format = gray_center if is_center else gray_left
            else:
                active_format = white_center if is_center else white_left
                
            worksheet.write(row_num, col_num, val, active_format)
            
    # Auto-adjust BUNDLE + SIMPLE column widths dynamically
    for col_num, col_name in enumerate(headers):
        max_len = len(col_name)
        if not df.empty:
            max_val_len = df[col_name].map(lambda x: len(str(x)) if pd.notna(x) else 0).max()
            if pd.notna(max_val_len):
                max_len = max(max_len, int(max_val_len))
        
        col_width = min(max(max_len + 3, 10), 50)
        worksheet.set_column(col_num, col_num, col_width)
        
    workbook.close()
    print("Excel file generated successfully!")


def main():

    csv_path = 'files/sectional-products.csv'
    bundle_path = 'files/bundle.csv'
    simple_path = 'files/simple.csv'

    if not os.path.exists(csv_path):
        if os.path.exists(bundle_path) and os.path.exists(simple_path):
            print(f"sectional-products.csv not found. Combining {bundle_path} and {simple_path}...")
            try:
                bundle_df = pd.read_csv(bundle_path)
                simple_df = pd.read_csv(simple_path)
                df = pd.concat([bundle_df, simple_df], ignore_index=True)
                df.to_csv(csv_path, index=False)
                
                print("Successfully combined source CSV files.")
            except Exception as e:
                print(f"Error combining CSV files: {e}")
                return
        else:
            print("Error: sectional-products.csv and source bundle/simple CSVs are missing.")
            return
    else:
        print("Reading sectional-products.csv...")
        try:
            df = pd.read_csv(csv_path)
        except Exception as e:
            print(f"Error reading sectional-products.csv: {e}")
            return

    # Check that required sorting columns exist in df before computing sort_key
    required_cols = ['bundle_brand_id', 'bundle_web_id', 'simple_brand_id', 'simple_web_id']
    missing_cols = [c for c in required_cols if c not in df.columns]
    if missing_cols:
        print(f"Warning: Missing columns {missing_cols} for bundle sorting. Skipping sort_key calculation.")
    else:
        df['has_bundle'] = df['bundle_web_id'].notna() & (df['bundle_web_id'].astype(str).str.strip() != '')
        # Highly optimized vectorised sort key calculation (avoiding slow row-wise apply)
        bundle_part = '0_' + df['bundle_brand_id'].astype(str) + '_' + df['bundle_web_id'].astype(str) + '_' + df['simple_brand_id'].astype(str) + '_' + df['simple_web_id'].astype(str)
        simple_part = '1_' + df['simple_brand_id'].astype(str) + '_' + df['simple_web_id'].astype(str)
        df['sort_key'] = bundle_part.where(df['has_bundle'], simple_part)
        df = df.sort_values('sort_key')

    # Safe drop ignoring missing columns to prevent KeyError crashes
    columns_to_drop = [
        'query_type', 'has_bundle', 'sort_key', 'bundle_product_id', 'bundle_product_name',
        'bundle_brand_id', 'bundle_sku', 'simple_brand_id', 'simple_product_id', 'simple_sku',
        'simple_part_type'
    ]
    df = df.drop(columns=columns_to_drop, errors='ignore')

    if 'simple_part_name' not in df.columns:
        print("Error: simple_part_name column missing.")
        return

    print("Executing matching pipeline...")

    df.insert(0, 'index', range(1, len(df) + 1))

    df['mapped_option'] = df['simple_part_name'].apply(
        find_best_match
    )

    # Compute row_status and script_option_word_count columns
    df['row_status'] = df.apply(compute_row_status, axis=1)
    df['script_option_word_count'] = df.apply(compute_script_option_word_count, axis=1)

    # Highly optimized vectorised group key construction
    b_id = df['bundle_web_id'].fillna('').astype(str).str.strip()
    s_id = df['simple_web_id'].fillna('').astype(str).str.strip()
    
    has_b = (b_id != '') & (b_id.str.lower() != 'nan')
    df['_group_key'] = ('bundle_' + b_id).where(has_b, 'simple_' + s_id)

    # Compute unique_item_key and item_row_count per group
    df['unique_item_key'] = df.groupby('_group_key', sort=False).ngroup() + 1
    df['item_row_count'] = df.groupby('_group_key')['_group_key'].transform('count')

    # Fast vectorized checking of all Matched or all Empty per group
    is_match = df.groupby('_group_key')['row_status'].transform(lambda x: (x == 'Matched').all())
    is_empty = df.groupby('_group_key')['row_status'].transform(lambda x: (x == 'Empty').all())
    
    df['item_status'] = pd.Series('Not Match', index=df.index).where(~is_empty, 'Empty').where(~is_match, 'Match')
    df = df.drop(columns=['_group_key'])

    # Filter and order columns as requested
    desired_cols = [
        'index', 'unique_item_key', 'item_row_count', 'bundle_brand_name', 'bundle_web_id', 'required', 'is_default',
        'bundle_image', 'simple_brand_name', 'simple_web_id', 'simple_image',
        'simple_product_name', 'simple_part_number', 'simple_link_part_number',
        'layout_icon', 'simple_part_name', 'simple_part_type_label', 'mapped_option',
        'row_status', 'item_status', 'script_option_word_count'
    ]
    df = df[[col for col in desired_cols if col in df.columns]]

    # Generate sectional-products-report.xlsx
    write_to_excel(df, 'sectional-products-report.xlsx')

    print("Done!")


if __name__ == "__main__":
    main()