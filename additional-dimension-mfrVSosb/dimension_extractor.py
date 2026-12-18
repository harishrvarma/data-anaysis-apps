#!/usr/bin/env python3
"""
Dimension Extractor & Normalizer

Handles parsing of numeric dimensions from structured and unstructured
text fields, units conversion (feet to inches), fraction resolution,
range evaluation, furniture dimension swapping rules, and formatted string generation.
"""

import argparse
import json
import re
from typing import Any, Dict, Optional


def convert_fractions(text: str) -> str:
    """
    Converts mixed fractions (e.g. '1 1/2' -> '1.5') and simple fractions
    (e.g. '1/2' -> '0.5') to decimal representations in a string.
    """
    def mix_repl(m: re.Match) -> str:
        prefix = m.group(1)
        w, n, d = float(m.group(2)), float(m.group(3)), float(m.group(4))
        val = w + (n / d)
        return f"{prefix}{val:g}"

    def frac_repl(m: re.Match) -> str:
        prefix = m.group(1)
        n, d = float(m.group(2)), float(m.group(3))
        val = n / d
        return f"{prefix}{val:g}"

    text = re.sub(r'(^|[\s"\'\-])(\d+)\s+(\d+)/(\d+)', mix_repl, text)
    text = re.sub(r'(^|[\s"\'\-])(\d+)/([1-9]\d*)\b', frac_repl, text)
    return text


def parse_num_token(token: str) -> Optional[float]:
    """
    Parses a single dimension token, handling feet (e.g. 2' -> 24),
    inches (14" -> 14), and decimals (.75 -> 0.75).
    """
    token = token.strip()
    if not token:
        return None

    # Check feet notation: e.g. 2', 2 ft, 2' 6", 2 ft. 6 in.
    m_ft = re.match(r'^(\d+(?:\.\d+)?)\s*(?:\'|\b(?:feet|ft)\b\.?)\s*(?:(\d+(?:\.\d+)?)\s*(?:\"|\b(?:inches?|in)\b\.?)?)?$', token, re.I)
    if m_ft:
        ft = float(m_ft.group(1))
        inch = float(m_ft.group(2)) if m_ft.group(2) else 0.0
        return ft * 12.0 + inch

    # Clean punctuation and units (e.g. 23.7 in. -> 23.7)
    t_clean = re.sub(r'[\"\'\s]|\b(?:feet|ft|inches?|in)\b\.?', '', token, flags=re.I).rstrip('.')
    m_num = re.search(r'(\d*\.?\d+)', t_clean)
    if m_num and m_num.group(1) not in ('', '.'):
        return float(m_num.group(1))

    return None


def parse_max_val(val_str: Any) -> Optional[float]:
    """
    Parses a numeric value or a range/list of numbers separated by '/' or '-'
    (e.g. '61.5-68.5', '84"/123.5"', '17.5 - 27.5') and returns the maximum value.
    """
    if val_str is None:
        return None
    s = str(val_str).strip()
    if not s or s.lower() == 'nan':
        return None

    s = convert_fractions(s)
    parts = re.split(r'\s*/\s*|\s*-\s*', s)
    nums = [parse_num_token(p) for p in parts]
    valid_nums = [n for n in nums if n is not None]
    if valid_nums:
        return max(valid_nums)
    return None


def extract_dimensions(data_str: Any, label_str: Any = '') -> Dict[str, Any]:
    """
    Extracts height, width, depth, length, diameter, and weight from a dimension
    string (e.g. 'other' or 'Value') using pattern matching and label context.
    """
    res: Dict[str, Any] = {
        'height': '',
        'width': '',
        'depth': '',
        'length': '',
        'diameter': '',
        'weight': '',
        'other_val': '',
        'raw_text': '',
    }
    if not data_str or (isinstance(data_str, float) and str(data_str) == 'nan'):
        return res

    raw = str(data_str).strip()
    raw = (raw.replace("''", '"')
              .replace('”', '"')
              .replace('“', '"')
              .replace('″', '"')
              .replace('’', "'")
              .replace('‘', "'")
              .replace('×', 'x')
              .replace('*', 'x'))

    # Normalize 'x' or 'X' separator when immediately attached to units/digits (e.g. 35Wx17Dx70H -> 35W x 17D x 70H)
    raw = re.sub(
        r'(\d|[\"\'\"]|\b(?:[whdlt]|dia|depth|deep|width|wide|height|high|tall|thick|thickness|length|long))\s*[xX]\s*(\d)',
        r'\1 x \2',
        raw,
        flags=re.I
    )
    label = str(label_str).lower().strip() if label_str else ''

    # 1. Extract Weight
    m_wt = re.search(
        r'(?:weight\s*[:\-]?\s*|wt\s*[:\-]?\s*|-\s*)?(\d+(?:\.\d+)?)\s*(?:lbs?|#|\bpounds?\b)\.?',
        raw,
        re.I
    )
    if m_wt:
        res['weight'] = float(m_wt.group(1))
        raw = raw[:m_wt.start()] + ' ' + raw[m_wt.end():]
    elif 'weight' in label or 'lbs' in label:
        val = parse_max_val(raw)
        if val is not None:
            res['weight'] = val
            return res

    raw_conv = convert_fractions(raw)

    # 2. Check Prefix Format (e.g., H-35" x W-50" x D-20" or H: 35 W: 50 or Length: 23.7 in.)
    prefix_matches = list(re.finditer(
        r'\b([HWDLT]|Dia|Diameter|Width|Wide|Height|High|Tall|Depth|Deep|Length|Long|Thick|Thickness)\s*[:\-]?\s*'
        r'(\d*\.?\d+(?:\s*(?:/|-)\s*\d*\.?\d+)*\s*(?:\"|\'|\b(?:feet|ft|inches?|in)\b\.?)?)(?![a-zA-Z0-9])',
        raw_conv,
        re.I
    ))
    if prefix_matches and len(prefix_matches) >= 2:
        for pm in prefix_matches:
            dim_key = pm.group(1).upper()
            val = parse_max_val(pm.group(2))
            if 'THICK' in dim_key or dim_key in ('D', 'T') or 'DEP' in dim_key or 'DEEP' in dim_key:
                res['depth'] = val
            elif 'W' in dim_key:
                res['width'] = val
            elif 'L' in dim_key and 'TALL' not in dim_key:
                res['length'] = val
            elif 'H' in dim_key or 'TALL' in dim_key:
                res['height'] = val
            elif 'DIA' in dim_key:
                res['diameter'] = val
        return res

    # 3. Check Postfix Format (e.g., 14.125" W x .75" D x 14.125" H or 23.7 in. Length, 37.8 in. Height, 21 in. Depth)
    postfix_matches = list(re.finditer(
        r'(\d*\.?\d+(?:\s*(?:/|-)\s*\d*\.?\d+)*\s*(?:\"|\'|\b(?:feet|ft|inches?|in)\b\.?)?)\s*'
        r'([HWDLT]|Dia|Diameter|Width|Wide|Height|High|Tall|Depth|Deep|Length|Long|Thick|Thickness)(?![a-wy-zA-WY-Z0-9]|x(?!\d))',
        raw_conv,
        re.I
    ))
    if postfix_matches:
        for pm in postfix_matches:
            val_str = pm.group(1)
            dim_key = pm.group(2).upper()
            val = parse_max_val(val_str)
            if 'THICK' in dim_key or dim_key in ('D', 'T') or 'DEP' in dim_key or 'DEEP' in dim_key:
                res['depth'] = val
            elif 'W' in dim_key:
                res['width'] = val
            elif 'L' in dim_key and 'TALL' not in dim_key:
                res['length'] = val
            elif 'H' in dim_key or 'TALL' in dim_key:
                res['height'] = val
            elif 'DIA' in dim_key:
                res['diameter'] = val
        return res

    # 4. Check Unlabeled Dimensions separated by 'x' (e.g. 12" x 12" x 8.5")
    x_parts = re.split(r'\s*[xX]\s*', raw_conv)
    if len(x_parts) >= 2:
        vals = [parse_max_val(p) for p in x_parts]
        vals = [v for v in vals if v is not None]
        if len(vals) == 3:
            res['width'], res['depth'], res['height'] = vals[0], vals[1], vals[2]
            return res
        elif len(vals) == 2:
            if 'dia' in label or 'diameter' in label:
                res['diameter'], res['height'] = vals[0], vals[1]
            else:
                res['width'], res['depth'] = vals[0], vals[1]
            return res

    # 5. Single Value with Label Fallback
    val = parse_max_val(raw_conv)
    if val is not None:
        if any(k in label for k in ['width', 'wide']):
            res['width'] = val
        elif any(k in label for k in ['height', 'high', 'tall', 'floor', 'armrest', 'cushion to top']):
            res['height'] = val
        elif any(k in label for k in ['depth', 'deep', 'thick', 'thickness']):
            res['depth'] = val
        elif any(k in label for k in ['length', 'long']):
            res['length'] = val
        elif any(k in label for k in ['diameter', 'dia']):
            res['diameter'] = val
        elif 'weight' in label or 'lbs' in label:
            res['weight'] = val
        else:
            # Store generic measurement for matching (e.g. Distance between recliner and wall: 3)
            res['other_val'] = val
    elif raw_conv:
        res['raw_text'] = raw_conv.strip().lower()

    return res


def normalize_width_length(dims: Dict[str, Any]) -> Dict[str, Any]:
    """
    Applies furniture dimension width and length normalization rules:
    - If width and length are present but depth is missing:
      consider length as width and width as depth.
    - If width is missing but length is present:
      use length as width.
    - If width, length, and depth are all present: keep as is.
    """
    w = dims.get('width')
    l = dims.get('length')
    d = dims.get('depth')

    has_w = w not in ('', None)
    has_l = l not in ('', None)
    has_d = d not in ('', None)

    if has_w and has_l and not has_d:
        dims['depth'] = w
        dims['width'] = l
        dims['length'] = ''
    elif not has_w and has_l:
        dims['width'] = l
        dims['length'] = ''

    return dims


def format_osb_dimension(dims: Dict[str, Any], raw_fallback: str = '') -> str:
    """
    Combines extracted OSB dimensions into a standard formatted string:
    e.g. 39"W x 40"D x 32"H - 24 Lbs.
    If no dimension values could be extracted and raw_fallback is provided,
    returns raw_fallback.
    """
    linear_parts = []
    w = dims.get('width')
    d = dims.get('depth')
    h = dims.get('height')
    l = dims.get('length')
    dia = dims.get('diameter')
    wt = dims.get('weight')

    if w not in ('', None):
        linear_parts.append(f'{float(w):g}"W')
    if d not in ('', None):
        linear_parts.append(f'{float(d):g}"D')
    if h not in ('', None):
        linear_parts.append(f'{float(h):g}"H')
    if l not in ('', None):
        linear_parts.append(f'{float(l):g}"L')
    if dia not in ('', None):
        linear_parts.append(f'{float(dia):g}"Dia')

    dim_str = ' x '.join(linear_parts)

    if wt not in ('', None):
        wt_str = f'{float(wt):g} Lbs.'
        if dim_str:
            return f'{dim_str} - {wt_str}'
        return wt_str

    if not dim_str and raw_fallback:
        return raw_fallback.strip()

    return dim_str


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Test dimension string extraction.")
    parser.add_argument('--test', type=str, help="Dimension string to parse (e.g. '14.125\" W x .75\" D x 14.125\" H')")
    parser.add_argument('--label', type=str, default='', help="Optional label (e.g. 'DIMENSIONS')")
    args = parser.parse_args()

    if args.test:
        raw_dims = extract_dimensions(args.test, args.label)
        norm_dims = normalize_width_length(dict(raw_dims))
        formatted = format_osb_dimension(norm_dims)
        print("Raw Extracted:   ", json.dumps(raw_dims))
        print("Normalized:      ", json.dumps(norm_dims))
        print("Formatted String:", formatted)
    else:
        # Self-checks for common dimension formats
        d1 = normalize_width_length(extract_dimensions('23.7 in. Length, 37.8 in. Height, 21 in. Depth'))
        assert d1['width'] == 23.7, f"Expected width 23.7, got {d1['width']}"
        assert d1['height'] == 37.8, f"Expected height 37.8, got {d1['height']}"
        assert d1['depth'] == 21.0, f"Expected depth 21.0, got {d1['depth']}"

        d2 = normalize_width_length(extract_dimensions('23.7"W x 21"D x 37.8"H'))
        assert d2['width'] == 23.7
        assert d2['depth'] == 21.0
        assert d2['height'] == 37.8

        print("Self-checks passed! Provide --test '<dimension string>' [--label '<label>'] to test specific strings.")
