import os
import sys
import csv
import re
import urllib.request
import urllib.parse
import argparse

# Ensure the shared venv site-packages are on the path so easyocr/cv2 can be found
# The shared venv lives at: <applications_root>/venv/
_SCRIPT_DIR   = os.path.dirname(os.path.abspath(__file__))          # …/sectional-coleman/image-part-find
_APP_ROOT     = os.path.dirname(os.path.dirname(_SCRIPT_DIR))        # …/applications
_VENV_SITE    = os.path.join(_APP_ROOT, 'venv', 'Lib', 'site-packages')
if os.path.isdir(_VENV_SITE) and _VENV_SITE not in sys.path:
    sys.path.insert(0, _VENV_SITE)

# Core item types used to find matching parts in image filenames
CORE_TYPES = {'loveseat', 'sofa', 'chaise', 'recliner', 'wedge', 'ottoman', 'chair', 'console', 'corner', 'section', 'cuddler'}

# Synonyms mapped to standard core types
SYNONYMS = {
    'lvst': 'loveseat',
    'recl': 'recliner',
    'sofa': 'sofa',
    'chair': 'chair',
    'wedge': 'wedge',
    'console': 'console',
    'cnsl': 'console',
    'otto': 'ottoman',
    'ott': 'ottoman',
    'ottoman': 'ottoman',
    'ckt': 'ottoman',
    'cktl': 'ottoman',
    'cktlott': 'ottoman',
    'chaise': 'chaise',
    'corner': 'corner',
    'sect': 'section',
    'sectional': 'section',
    'section': 'section',
    'cuddler': 'cuddler',
    'pwr': 'power',
    'love': 'loveseat',
    'rhs': 'rsf',
    'raf': 'rsf',
    'lhs': 'lsf',
    'laf': 'lsf'
}

def load_mfr_parts(mfr_path):
    """
    Reads the 'name', 'color', 'sku', and 'power_option' columns from mfr.csv
    grouped by (brand, collection).
    """
    mfr_parts = {}
    if not os.path.exists(mfr_path):
        return mfr_parts
        
    with open(mfr_path, mode="r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            brand = row.get("brand", "").strip().lower()
            collection = row.get("collection", "").strip().lower()
            name = row.get("name", "").strip()
            color = row.get("color", "").strip()
            sku = row.get("sku", "").strip()
            power_option = row.get("power_option", "").strip()
            if brand and collection and name:
                key = (brand, collection)
                if key not in mfr_parts:
                    mfr_parts[key] = []
                mfr_parts[key].append({"name": name, "color": color, "sku": sku, "power_option": power_option})
                
    return mfr_parts

def get_tokens(text):
    """
    Tokenizes and normalizes the input text, mapping synonyms and identifying core types and modifiers.
    """
    normalized = text.lower()
    normalized = normalized.replace("left side facing", "lsf")
    normalized = normalized.replace("right side facing", "rsf")
    normalized = normalized.replace("rhs", "rsf")
    normalized = normalized.replace("raf", "rsf")
    normalized = normalized.replace("lhs", "lsf")
    normalized = normalized.replace("laf", "lsf")
    
    words = re.split(r'[^a-z0-9]+', normalized)
    tokens = set()
    for w in words:
        if w:
            tokens.add(SYNONYMS.get(w, w))
            # Also handle combined words like 'lsfchaise' -> 'lsf' and 'chaise'
            for core in CORE_TYPES:
                if core in w:
                    tokens.add(core)
            # Handle modifiers in combined words (e.g. 'lsfchaise' -> 'lsf')
            for mod in ['lsf', 'rsf', 'power', 'manual', 'pwr', 'lhs', 'rhs', 'laf', 'raf']:
                if mod in w:
                    norm_mod = SYNONYMS.get(mod, mod)
                    tokens.add('power' if norm_mod == 'pwr' else norm_mod)
            # Handle synonyms as substrings inside combined words (e.g. 'love' or 'lvst' inside 'sofalove')
            for syn_key, syn_val in SYNONYMS.items():
                if syn_key in w:
                    tokens.add(syn_val)
    return tokens


def load_manual_layouts(manual_path):
    """
    Reads manual.csv and returns a dictionary of layouts indexed by (brand_lower, collection_lower, file_name_lower).
    """
    manual_data = {}
    if not os.path.exists(manual_path):
        return manual_data
    with open(manual_path, mode="r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            brand = row.get("brand", "").strip().lower()
            collection = row.get("collection", "").strip().lower()
            file_name = row.get("file_name", "").strip().lower()
            actual_image_url = row.get("actual_image_url", "").strip()
            parts_str = row.get("parts", "").strip()
            if brand and collection and file_name:
                key = (brand, collection, file_name)
                # Parse the comma-separated parts list
                parts_list = [p.strip() for p in parts_str.split(",") if p.strip()]
                manual_data[key] = {
                    "actual_image_url": actual_image_url,
                    "parts": parts_list
                }
    return manual_data


def map_manual_part_to_key(part_name):
    """
    Maps a clockwise part string from manual.csv to the standard internal template key.
    """
    part_lower = part_name.lower().strip()
    
    # Normalize synonyms
    part_lower = part_lower.replace("left side facing", "lsf")
    part_lower = part_lower.replace("right side facing", "rsf")
    part_lower = part_lower.replace("chiase", "chaise") # handle typo in manual.csv
    
    # Check keywords
    if 'lsf' in part_lower:
        if 'chaise' in part_lower:
            return 'LSF Chaise'
        elif 'loveseat' in part_lower or 'lvst' in part_lower:
            return 'LSF Loveseat'
        elif 'sofa' in part_lower:
            return 'LSF Sofa'
        elif 'recliner' in part_lower:
            return 'LSF Recliner'
        elif 'section' in part_lower:
            return 'LSF Section'
        elif 'cuddler' in part_lower:
            return 'LSF Cuddler'
        else:
            return 'LSF Section'
    elif 'rsf' in part_lower:
        if 'chaise' in part_lower:
            return 'RSF Chaise'
        elif 'loveseat' in part_lower or 'lvst' in part_lower:
            return 'RSF Loveseat'
        elif 'sofa' in part_lower:
            return 'RSF Sofa'
        elif 'recliner' in part_lower:
            return 'RSF Recliner'
        elif 'section' in part_lower:
            return 'RSF Section'
        elif 'cuddler' in part_lower:
            return 'RSF Cuddler'
        else:
            return 'RSF Section'
    elif 'armless' in part_lower:
        return 'Armless'
    elif 'corner' in part_lower or 'wedge' in part_lower:
        return 'Wedge'
    elif 'console' in part_lower or 'box' in part_lower:
        return 'Console'
    elif 'recliner' in part_lower:
        return 'Recliner'
    elif 'loveseat' in part_lower or 'lvst' in part_lower:
        return 'Loveseat'
    elif 'sofa' in part_lower:
        return 'Sofa'
    elif 'ottoman' in part_lower or 'otto' in part_lower:
        return 'Ottoman'
        
    # General fallback using word matching
    for core in ['chaise', 'loveseat', 'sofa', 'recliner', 'wedge', 'corner', 'console', 'ottoman', 'chair']:
        if core in part_lower:
            if core in ['wedge', 'corner']:
                return 'Wedge'
            elif core in ['console', 'box']:
                return 'Console'
            elif core in ['ottoman', 'otto']:
                return 'Ottoman'
            elif core in ['chair', 'armless']:
                return 'Armless'
            else:
                return core.capitalize()
    return part_name.strip()


# ─────────────────────────────────────────────────────────────────
#  Filename-based fallback rule engine
# ─────────────────────────────────────────────────────────────────

def resolve_sequence_from_filename(file_name, folder_path, image_url="", brand_name=""):
    """
    Fallback: Dynamically reconstructs the sectional layout sequence by parsing
    piece count and configuration modifiers directly from the filename, folder path, and image URL.
    """
    fn = file_name.lower()
    fp = folder_path.lower()
    url = urllib.parse.unquote(image_url).lower() if image_url else ""
    text = f"{fp} {fn} {url}"
    
    # 0. Look for Jackson model number 2-digit type codes in filename
    # e.g., _36_37_ for Cuddlers, _46_72_ for Loveseat/Section, _75_73_ for Chaise/Sofa
    tokens = re.split(r'[^a-zA-Z0-9]+', fn)
    digit_codes = [t for t in tokens if len(t) == 2 and t.isdigit()]
    is_jack = brand_name.lower() == 'jackson' or 'jackson' in text or any(c in text for c in ['trevor', 'arlo', 'denali', 'crawford', 'middleton', 'polaris', 'royce', 'glacier', 'galaxy', 'mammoth', 'harper', 'everest'])
    if digit_codes and is_jack:
        CODE_MAP = {
            '62': 'LSF Section',
            '72': 'RSF Section',
            '46': 'LSF Loveseat',
            '42': 'RSF Loveseat',
            '75': 'LSF Chaise',
            '76': 'RSF Chaise',
            '30': 'Armless',
            '29': 'Armless',
            '31': 'Armless',
            '59': 'Wedge',
            '36': 'LSF Cuddler',
            '37': 'RSF Cuddler',
            '73': 'RSF Sofa',
            '63': 'LSF Sofa',
            '10': 'Ottoman',
            '77': 'Ottoman',
            '12': 'Ottoman',
            '28': 'Ottoman'
        }
        pieces = []
        for code in digit_codes:
            if code in CODE_MAP:
                pieces.append(CODE_MAP[code])
        if len(pieces) >= 2:
            return pieces
            
    # 1. Look for explicit piece tokens in the filename/folder/url text
    # e.g., 1LSFSect, 1RSFLvst, 1Armless, 1CKTOtto, 1LSFChaise, 1Corner
    explicit_tokens = re.findall(r'(?i)(?:\b|_)(\d(?:lsf|rsf|armless|ckt|corner|wedge|console|box|sofa|lvst|chaise|sect|otto)[a-z0-9]*)', fn)
    if explicit_tokens:
        pieces = []
        for token in explicit_tokens:
            tok = token.lower()
            count_match = re.match(r'^(\d+)', tok)
            count = int(count_match.group(1)) if count_match else 1
            tok_core = tok[len(str(count)):]
            
            comp_key = None
            if 'lsf' in tok_core:
                if 'chaise' in tok_core:
                    comp_key = 'LSF Chaise'
                elif 'lvst' in tok_core:
                    comp_key = 'LSF Loveseat'
                elif 'sect' in tok_core:
                    comp_key = 'LSF Section'
                elif 'sofa' in tok_core:
                    comp_key = 'LSF Sofa'
                elif 'recliner' in tok_core:
                    comp_key = 'LSF Recliner'
                elif 'cuddler' in tok_core:
                    if 'mammoth' in text:
                        comp_key = 'LSF Piano Wedge'
                    else:
                        comp_key = 'LSF Cuddler'
                else:
                    comp_key = 'LSF Section'
            elif 'rsf' in tok_core:
                if 'chaise' in tok_core:
                    comp_key = 'RSF Chaise'
                elif 'lvst' in tok_core:
                    comp_key = 'RSF Loveseat'
                elif 'sect' in tok_core:
                    comp_key = 'RSF Section'
                elif 'sofa' in tok_core:
                    comp_key = 'RSF Sofa'
                elif 'recliner' in tok_core:
                    comp_key = 'RSF Recliner'
                elif 'cuddler' in tok_core:
                    if 'mammoth' in text:
                        comp_key = 'RSF Piano Wedge'
                    else:
                        comp_key = 'RSF Cuddler'
                else:
                    comp_key = 'RSF Section'
            elif 'armless' in tok_core:
                comp_key = 'Armless'
            elif 'corner' in tok_core or 'wedge' in tok_core:
                comp_key = 'Wedge'
            elif 'console' in tok_core or 'box' in tok_core:
                comp_key = 'Console'
            elif 'recliner' in tok_core:
                comp_key = 'Recliner'
            elif 'lvst' in tok_core or 'loveseat' in tok_core:
                comp_key = 'Loveseat'
            elif 'sofa' in tok_core:
                comp_key = 'Sofa'
            elif 'otto' in tok_core or 'ckt' in tok_core or 'ottoman' in tok_core:
                comp_key = 'Ottoman'
                
            if comp_key:
                for _ in range(count):
                    pieces.append(comp_key)
        
        explicit_pieces = pieces
    else:
        explicit_pieces = []
            
    # 2. Check if this represents a sectional/modular configuration
    pc_match = re.search(r'(\d)pc', text)
    if not pc_match:
        if len(explicit_pieces) >= 2:
            return explicit_pieces
        if 'sectional' in text or 'modular' in text:
            pc = 6
        else:
            if 'recliner' in text:
                return ['Recliner']
            elif 'loveseat' in text or 'lvst' in text:
                return ['Loveseat']
            elif 'sofa' in text:
                return ['Sofa']
            else:
                return []
    else:
        pc = int(pc_match.group(1))
        
    # If the explicit pieces sum up to the target piece count, return it directly!
    if len(explicit_pieces) == pc:
        return explicit_pieces
        
    # Determine left and right end types
    is_jackson = brand_name.lower() == 'jackson' or 'jackson' in text or any(c in text for c in ['trevor', 'arlo', 'denali', 'crawford', 'middleton', 'polaris', 'royce', 'glacier', 'galaxy', 'mammoth', 'harper', 'everest'])
    
    has_lsf_chaise = 'lsf chaise' in text or 'lsfchaise' in text or 'lsf_chaise' in text or ('sofa chaise' in text and 'rsf' not in text) or 'lvstchaise' in text
    has_rsf_chaise = 'rsf chaise' in text or 'rsfchaise' in text or 'rsf_chaise' in text or ('sofa chaise' in text and 'rsf' in text)
    
    left_end = 'LSF Chaise' if has_lsf_chaise else ('LSF Section' if is_jackson else 'LSF Recliner')
    right_end = 'RSF Chaise' if has_rsf_chaise else ('RSF Section' if is_jackson else 'RSF Recliner')
            
    has_otto = any(k in text for k in ['otto', 'ckt', 'ottoman'])
    
    # Consoles count
    num_consoles = 0
    clean_text = text.replace("dropbox", "")
    if '2console' in clean_text or '2 console' in clean_text:
        num_consoles = 2
    elif 'console' in clean_text or 'cnsl' in clean_text or 'box' in clean_text:
        num_consoles = 1
        
    # Wedges count
    num_wedges = 0
    if '2wedge' in text or '2 wedge' in text or '2corner' in text or '2 corner' in text:
        num_wedges = 2
    elif 'wedge' in text or 'corner' in text:
        num_wedges = 1
    elif pc >= 5 and 'no wedge' not in text and 'no_wedge' not in text:
        # Default to 1 wedge for sectionals of 5pc or more unless specified otherwise.
        # But if pc == 5 and both chaise and console are present, it is a linear layout (no wedge).
        if pc == 5 and (has_lsf_chaise or has_rsf_chaise) and num_consoles >= 1:
            num_wedges = 0
        else:
            num_wedges = 1
            
    # Cap wedges to what is physically possible
    num_wedges = min(num_wedges, max(0, pc - 2 - num_consoles))
    
    # Standard modular sectional layouts by piece count
    if pc == 2:
        if has_otto:
            if 'lsf' in text:
                return [left_end, 'Ottoman']
            elif 'rsf' in text:
                return ['Ottoman', right_end]
            else:
                return [left_end, 'Ottoman']
                
        # Default to LSF Section + RSF Loveseat (or vice versa depending on layout side)
        if left_end == 'LSF Chaise':
            if 'sofa' in text:
                return ['LSF Chaise', 'RSF Sofa']
            else:
                return ['LSF Chaise', 'RSF Loveseat']
        elif right_end == 'RSF Chaise':
            if 'sofa' in text:
                return ['LSF Sofa', 'RSF Chaise']
            else:
                return ['LSF Loveseat', 'RSF Chaise']
        
        if 'rsf sect' in text:
            return ['LSF Loveseat', 'RSF Section']
        else:
            return ['LSF Section', 'RSF Loveseat']
            
    if pc >= 3:
        if has_otto:
            # Ottoman goes at the end of the sequence
            mid_slots = pc - 3
            mid_pieces = ['Armless'] * mid_slots
            if num_wedges == 1 and mid_slots >= 1:
                mid_pieces[mid_slots // 2] = 'Wedge'
            return [left_end] + mid_pieces + [right_end, 'Ottoman']
            
        # Standard modular sectional layouts
        # Calculate middle slots (excluding Left End and Right End)
        mid_slots = pc - 2
        mid_pieces = ['Armless'] * mid_slots
        
        # Place wedges
        if num_wedges == 1:
            center_idx = mid_slots // 2
            mid_pieces[center_idx] = 'Wedge'
        elif num_wedges == 2:
            if mid_slots >= 2:
                # Place wedges symmetrically
                mid_pieces[1] = 'Wedge'
                mid_pieces[-2] = 'Wedge'
            else:
                mid_pieces = ['Wedge'] * mid_slots
                
        # Place consoles
        if num_consoles == 1:
            if num_wedges == 0:
                # In a linear layout, place next to the Recliner end rather than the Chaise end
                if 'chaise' in left_end.lower():
                    mid_pieces[-1] = 'Console'
                else:
                    mid_pieces[0] = 'Console'
            else:
                # In a corner/wedge layout, place console on the side of the chaise to balance wings
                if has_lsf_chaise:
                    mid_pieces[0] = 'Console'
                elif has_rsf_chaise:
                    mid_pieces[-1] = 'Console'
                else:
                    mid_pieces[-1] = 'Console'
        elif num_consoles == 2:
            if mid_slots >= 2:
                # Place one on LSF side and one on RSF side
                mid_pieces[0] = 'Console'
                mid_pieces[-1] = 'Console'
                
        return [left_end] + mid_pieces + [right_end]


def get_matching_parts_for_key(comp_key, parts_list, is_power_layout, file_name="", folder_path=""):
    """
    Matches parts from mfr.csv that correspond to the specific layout component slot.
    """
    matched = []
    for part in parts_list:
        p_tokens = get_tokens(part)
        p_cores = p_tokens.intersection(CORE_TYPES)
        
        # Power layout checks
        if is_power_layout and 'power' not in p_tokens:
            if any(c in p_cores for c in ['recliner', 'chaise', 'loveseat', 'sofa', 'section', 'cuddler']):
                continue
        if not is_power_layout and 'power' in p_tokens:
            if 'power' in p_tokens:
                continue
            
        # Core checks based on comp_key
        if comp_key == 'LSF Chaise':
            if 'lsf' in p_tokens and 'chaise' in p_cores:
                matched.append(part)
        elif comp_key == 'RSF Chaise':
            if 'rsf' in p_tokens and 'chaise' in p_cores:
                matched.append(part)
        elif comp_key == 'LSF Recliner':
            if 'lsf' in p_tokens and 'recliner' in p_cores:
                matched.append(part)
        elif comp_key == 'RSF Recliner':
            if 'rsf' in p_tokens and 'recliner' in p_cores:
                matched.append(part)
        elif comp_key == 'LSF Loveseat':
            if 'lsf' in p_tokens and 'loveseat' in p_cores:
                matched.append(part)
        elif comp_key == 'RSF Loveseat':
            if 'rsf' in p_tokens and 'loveseat' in p_cores:
                matched.append(part)
        elif comp_key in ['LSF Sofa', 'LSF Section']:
            if 'lsf' in p_tokens and ('sofa' in p_cores or 'section' in p_cores or 'chair' in p_cores):
                matched.append(part)
        elif comp_key in ['RSF Sofa', 'RSF Section']:
            if 'rsf' in p_tokens and ('sofa' in p_cores or 'section' in p_cores or 'chair' in p_cores):
                matched.append(part)
        elif comp_key == 'LSF Cuddler':
            if 'lsf' in p_tokens and 'cuddler' in p_cores:
                matched.append(part)
        elif comp_key == 'RSF Cuddler':
            if 'rsf' in p_tokens and 'cuddler' in p_cores:
                matched.append(part)
        elif comp_key == 'Armless':
            if 'armless' in p_tokens:
                matched.append(part)
        elif comp_key == 'Wedge':
            if ('wedge' in p_cores or 'corner' in p_cores) and 'piano' not in p_tokens:
                matched.append(part)
        elif comp_key == 'Console':
            if 'console' in p_cores or 'box' in p_cores:
                matched.append(part)
        elif comp_key == 'Recliner':
            if 'recliner' in p_cores and not any(mod in p_tokens for mod in ['lsf', 'rsf', 'armless']):
                matched.append(part)
        elif comp_key == 'Loveseat':
            if 'loveseat' in p_cores and not any(mod in p_tokens for mod in ['lsf', 'rsf', 'armless']):
                matched.append(part)
        elif comp_key == 'Sofa':
            if 'sofa' in p_cores and not any(mod in p_tokens for mod in ['lsf', 'rsf', 'armless']):
                matched.append(part)
        elif comp_key == 'Ottoman':
            if 'ottoman' in p_cores or 'otto' in p_tokens:
                matched.append(part)
                
    # Deduplicate
    matched = list(dict.fromkeys(matched))
    
    # Resolve Ottoman size from filename/folder (e.g. "40", "45", "47", "51")
    if comp_key == 'Ottoman' and len(matched) > 1:
        fn_text = (file_name + ' ' + folder_path).lower()
        # Pattern: size BEFORE keyword (e.g. "40\" Ckt Otto") or AFTER keyword (e.g. "Ckt 40\"")
        size_match = (
            re.search(r'(\d{2,3})["\u201d]?\s*(?:ckt|cocktail)?\s*(?:otto|ottoman)', fn_text) or
            re.search(r'(?:ckt|cocktail)\s*(?:otto|ottoman)\s*(\d{2,3})', fn_text) or
            re.search(r'w\s*(\d{2,3})["\u201d]?\s*(?:ckt|cocktail)', fn_text)
        )
        if size_match:
            size = size_match.group(1)
            sized_parts = [m for m in matched if size in m]
            if sized_parts:
                matched = sized_parts
        else:
            # Default: pick the smallest ottoman (sort by first number found in part name)
            def ottoman_size(name):
                m = re.search(r'(\d+)', name)
                return int(m.group(1)) if m else 999
            matched = [min(matched, key=ottoman_size)]
    
    # Resolve ambiguities programmatically
    if comp_key == 'Armless' and len(matched) > 1:
        # Prioritize Chair (1-seater) as standard
        chair_parts = [m for m in matched if 'chair' in m.lower()]
        if chair_parts:
            matched = chair_parts
        else:
            # Fallback to Sofa if no Chair
            sofa_parts = [m for m in matched if 'sofa' in m.lower()]
            if sofa_parts:
                matched = sofa_parts
                
    return matched


def main():
    parser = argparse.ArgumentParser(description="Filter and match layout image collections.")
    parser.add_argument("--brand", type=str, help="Specific brand to test/run (e.g., Catnapper)")
    parser.add_argument("--collection", type=str, help="Specific collection to test/run (e.g., Como)")
    parser.add_argument("--download", action="store_true", help="Download matching layout images to disk")
    args = parser.parse_args()
    
    script_dir = os.path.dirname(os.path.abspath(__file__))
    mfr_path = os.path.join(script_dir, "mfr.csv")
    catnapper_path = os.path.join(script_dir, "images.csv")
    report_path = os.path.join(script_dir, "report.csv")
    layout_read_path = os.path.join(script_dir, "layout-parts.xlsx")
    layout_path = os.path.join(script_dir, "layout-parts.xlsx")
    layout_image_path = os.path.join(script_dir, "layout-image.xlsx")
    final_sectionals_path = os.path.join(script_dir, "Final-Sectionals.xlsx")
    images_dir = os.path.join(script_dir, "images")
    
    # Load manual.csv mappings
    manual_path = os.path.join(script_dir, "manual.csv")
    manual_layouts = load_manual_layouts(manual_path)
    print(f"Loaded {len(manual_layouts)} manual layouts from manual.csv.")
    
    # Load and cache mfr part names grouped by brand and collection
    mfr_parts = load_mfr_parts(mfr_path)
    print(f"Cached part names for {len(mfr_parts)} brand+collection combinations.")
    
    # Read existing layout-parts.xlsx to preserve values of non-filtered rows
    existing_data = {}
    if os.path.exists(layout_read_path):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(layout_read_path, read_only=True)
            ws = wb.active
            rows_iter = ws.iter_rows(values_only=True)
            headers = next(rows_iter, None)
            if headers:
                col_indices = {h: i for i, h in enumerate(headers)}
                last_parent_key = None
                for row_vals in rows_iter:
                    if not any(row_vals):
                        continue
                    
                    def get_val(h):
                        idx = col_indices.get(h)
                        return str(row_vals[idx]).strip() if idx is not None and row_vals[idx] is not None else ""
                        
                    brand = get_val("brand")
                    col = get_val("collection")
                    folder_path = get_val("folder_path")
                    file_name = get_val("file_name")
                    
                    if not file_name and last_parent_key in existing_data:
                        part = get_val("part_name") or get_val("part_found")
                        if part:
                            existing_data[last_parent_key]["components"].append({
                                "part_name": part,
                                "manual_review": get_val("manual_review"),
                                "set_number": get_val("set_number"),
                                "power_options": get_val("power_options") or get_val("set_power_option"),
                                "valid_set": get_val("valid_set"),
                                "color": get_val("color"),
                                "sku": get_val("sku"),
                                "default": get_val("default"),
                                "part_number": get_val("part_number"),
                                "note": get_val("note")
                            })
                    elif file_name:
                        last_parent_key = (brand.lower(), col.lower(), folder_path.lower(), file_name.lower())
                        if last_parent_key not in existing_data:
                            existing_data[last_parent_key] = {
                                "brand": brand,
                                "collection": col,
                                "folder_path": folder_path,
                                "file_name": file_name,
                                "actual_image_url": get_val("actual_image_url"),
                                "image_downloaded": get_val("image_downloaded"),
                                "components": []
                            }
                        part = get_val("part_name") or get_val("part_found")
                        if part:
                            existing_data[last_parent_key]["components"].append({
                                "part_name": part,
                                "manual_review": get_val("manual_review"),
                                "set_number": get_val("set_number"),
                                "power_options": get_val("power_options") or get_val("set_power_option"),
                                "valid_set": get_val("valid_set"),
                                "color": get_val("color"),
                                "sku": get_val("sku"),
                                "default": get_val("default"),
                                "part_number": get_val("part_number"),
                                "note": get_val("note")
                            })
        except Exception as e:
            print(f"Warning: Could not read existing layout.xlsx: {e}")

    # Read unique (brand, collection) pairs and map from mfr.csv
    brand_collections = {}   # (brand_lower, col_lower) -> (brand, col)
    collection_to_brand = {} # col_lower -> brand (for fallback)
    brand_to_collections = {} # brand_lower -> set of collections
    with open(mfr_path, mode="r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            col_name   = row.get("collection", "").strip()
            brand_name = row.get("brand", "").strip()
            if col_name and brand_name:
                brand_collections[(brand_name.lower(), col_name.lower())] = (brand_name, col_name)
                collection_to_brand[col_name.lower()] = brand_name
                
                b_lower = brand_name.lower()
                if b_lower not in brand_to_collections:
                    brand_to_collections[b_lower] = set()
                brand_to_collections[b_lower].add(col_name)

    # Sort each brand's collections by length descending
    sorted_collections_by_brand = {}
    for b_lower, cols in brand_to_collections.items():
        sorted_collections_by_brand[b_lower] = sorted(list(cols), key=len, reverse=True)

    all_collections = set(col for _, col in brand_collections.values())
    sorted_all_collections = sorted(list(all_collections), key=len, reverse=True)
    
    # Load and cache mfr part names grouped by brand and collection
    mfr_parts = load_mfr_parts(mfr_path)
    print(f"Cached part names for {len(mfr_parts)} brand+collection combinations.")
    
    # Read files from images.csv and evaluate
    found_bc = set()   # set of (brand_lower, col_lower) found in images.csv
    total_image_count_dict = {}
    layout_image_count_dict = {}
    layout_rows = []
    all_scraped_files = set()
    db_filename_to_url = {}
    
    with open(catnapper_path, mode="r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            folder_path = row.get("folder_path", "").strip()
            actual_image_url = row.get("actual_image_url", "").strip()
            file_name   = row.get("file_name", "").strip()
            img_brand   = row.get("brand", "").strip()   # brand from images.csv
            if not folder_path:
                continue

            brand_lower = img_brand.lower() if img_brand else ""
            if brand_lower and brand_lower in sorted_collections_by_brand:
                candidates = sorted_collections_by_brand[brand_lower]
            else:
                candidates = sorted_all_collections

            for col in candidates:
                col_lower = col.lower()
                prefix = f"/{col_lower}"
                if folder_path.lower().startswith(prefix):
                    # Use brand from images.csv if available, else fall back to mfr lookup
                    brand = img_brand if img_brand else collection_to_brand.get(col_lower, "")
                    bc_key = (brand.lower(), col_lower)
                    
                    # Determine filename
                    if not file_name:
                        url_path = actual_image_url.split("?")[0]
                        fn_resolved = urllib.parse.unquote(os.path.basename(url_path))
                    else:
                        fn_resolved = file_name
                        
                    fn_lower = fn_resolved.lower().strip()
                    all_scraped_files.add((brand.lower().strip(), col_lower, fn_lower))
                    db_filename_to_url[(brand.lower().strip(), col_lower, fn_lower)] = actual_image_url
                    
                    # Register that images are available for this brand+collection
                    found_bc.add(bc_key)
                    total_image_count_dict[bc_key] = total_image_count_dict.get(bc_key, 0) + 1

                    url_dec = urllib.parse.unquote(actual_image_url.lower())
                    has_dim = any(x in url_dec for x in ["dims", "dim", "dimension"])
                    has_pc = re.search(r'(?<!\d)(?:[2-9]|10)pc', url_dec) is not None
                    
                    # Check if manually identified in manual.csv
                    manual_key = (brand.lower().strip(), col_lower, fn_lower)
                    is_manual = manual_key in manual_layouts
                    
                    if (has_dim and has_pc) or is_manual:
                        layout_image_count_dict[bc_key] = layout_image_count_dict.get(bc_key, 0) + 1
                        
                        # Use manual url mapping if available
                        if is_manual:
                            url_to_use = manual_layouts[manual_key]["actual_image_url"] or actual_image_url
                            identified_by = "Manually"
                        else:
                            url_to_use = actual_image_url
                            identified_by = "Logically"

                        layout_rows.append({
                            "brand": brand,
                            "collection": col,
                            "folder_path": folder_path,
                            "file_name": fn_resolved,
                            "actual_image_url": url_to_use,
                            "layout_identified_by": identified_by
                        })
                    break
                    
    # ── Scan local images/ directory for manual/existing images ────────────────
    local_images_found = 0
    if os.path.exists(images_dir):
        for root, dirs, files in os.walk(images_dir):
            # Check if there is an image.txt file in the current folder
            folder_mappings = {}
            image_txt_path = os.path.join(root, "image.txt")
            if os.path.exists(image_txt_path):
                try:
                    with open(image_txt_path, "r", encoding="utf-8") as tf:
                        for line in tf:
                            line = line.strip()
                            if not line or ":" not in line:
                                continue
                            parts = line.split(":", 1)
                            local_img = parts[0].strip()
                            actual_ref = parts[1].strip()
                            if local_img and actual_ref:
                                folder_mappings[local_img.lower()] = actual_ref
                except Exception as e:
                    print(f"Warning: Could not read {image_txt_path}: {e}")

            for file in files:
                file_lower = file.lower()
                # Skip the text mapping file itself
                if file_lower == "image.txt":
                    continue
                if file_lower.endswith(('.jpg', '.jpeg', '.png', '.gif', '.webp')):
                    # Reconstruct brand and collection from path
                    rel = os.path.relpath(root, images_dir)
                    parts = rel.split(os.sep)
                    if len(parts) >= 2:
                        brand_name_local = parts[0]
                        collection_name_local = parts[1]
                        
                        brand_l = brand_name_local.lower().strip()
                        col_l = collection_name_local.lower().strip()
                        fn_l = file_lower.strip()
                        
                        # Check if we already have this file in layout_rows (from images.csv)
                        already_present = any(
                            r["brand"].lower().strip() == brand_l and
                            r["collection"].lower().strip() == col_l and
                            r["file_name"].lower().strip() == fn_l
                            for r in layout_rows
                        )
                        
                        if not already_present:
                            manual_key = (brand_l, col_l, fn_l)
                            is_manual = manual_key in manual_layouts
                            
                            local_mapped = fn_l in folder_mappings
                            actual_ref = folder_mappings.get(fn_l, "")
                            resolved_url = ""
                            
                            if is_manual:
                                identified_by = "Manually"
                                resolved_url = manual_layouts[manual_key]["actual_image_url"]
                            elif local_mapped:
                                # Manually prepared with a reference mapping
                                identified_by = "Manually Prepared"
                                if actual_ref.lower().startswith(("http://", "https://")):
                                    resolved_url = actual_ref
                                else:
                                    # Split to extract filename from optional extra keywords
                                    ref_parts = actual_ref.split(None, 1)
                                    ref_fn = ref_parts[0].strip()
                                    ref_fn_lower = ref_fn.lower().strip()
                                    resolved_url = db_filename_to_url.get((brand_l, col_l, ref_fn_lower), "")
                            else:
                                # Not in image.txt. Check if the file exists in images.csv directly.
                                resolved_url = db_filename_to_url.get((brand_l, col_l, fn_l), "")
                                if resolved_url:
                                    identified_by = "Manually"
                                else:
                                    identified_by = "Manually Prepared"
                                
                            folder_path_local = f"/{collection_name_local.lower()}"
                            
                            # Ensure the brand and collection combination is registered
                            bc_key = (brand_l, col_l)
                            
                            # Update statistics
                            total_image_count_dict[bc_key] = total_image_count_dict.get(bc_key, 0) + 1
                            layout_image_count_dict[bc_key] = layout_image_count_dict.get(bc_key, 0) + 1
                            
                            layout_rows.append({
                                "brand": brand_name_local,
                                "collection": collection_name_local,
                                "folder_path": folder_path_local,
                                "file_name": file,
                                "actual_image_url": resolved_url, # Original source URL reference if matched
                                "layout_identified_by": identified_by,
                                "actual_ref": actual_ref # Raw actual_ref mapping for heuristic parser
                            })
                            local_images_found += 1
                            
    if local_images_found > 0:
        print(f"Scanned local images folder and added {local_images_found} manually placed drawings to the pipeline.")
        
    # Filter out duplicate _ALT images if the base image is also present in the collection
    rk_list = [r for r in layout_rows if "rockport" in r["collection"].lower()]
    print("ACTUAL LAYOUT ROWS FOR ROCKPORT:", rk_list)
    filtered_layout_rows = []
    existing_keys = set(
        (r["brand"].lower().strip(), r["collection"].lower().strip(), r["file_name"].lower().strip())
        for r in layout_rows
    )

    for r in layout_rows:
        fn = r["file_name"]
        brand_l = r["brand"].lower().strip()
        col_l = r["collection"].lower().strip()
        
        base, ext = os.path.splitext(fn)
        base_lower = base.lower()
        
        has_alt_suffix = False
        base_no_alt = base
        
        if base_lower.endswith("_alt"):
            has_alt_suffix = True
            base_no_alt = base[:-4]
        elif base_lower.endswith("-alt"):
            has_alt_suffix = True
            base_no_alt = base[:-4]
            
        if has_alt_suffix:
            base_fn = base_no_alt + ext
            base_key = (brand_l, col_l, base_fn.lower().strip())
            if base_key in existing_keys:
                # Decrement matching count in dictionary for report.csv consistency
                bc_key = (brand_l, col_l)
                if bc_key in layout_image_count_dict:
                    layout_image_count_dict[bc_key] = max(0, layout_image_count_dict[bc_key] - 1)
                continue
                
        filtered_layout_rows.append(r)
        
    layout_rows = filtered_layout_rows

    # Ensure images folder exists
    os.makedirs(images_dir, exist_ok=True)
    
    # Process layout downloads and match part names
    processed_count = 0
    global_set_counter = 0
    global_row_counter = 0
    csv_output_rows = []
    print(f"\nProcessing matching logic for layout images...")
    for idx, row in enumerate(layout_rows):
        file_name = row["file_name"]
        url = row["actual_image_url"]
        collection_name = row["collection"]
        brand_name = row["brand"]
        folder_path = row["folder_path"]
        layout_identified_by = row.get("layout_identified_by", "Logically")
        
        # Check if row is filtered by command line options
        is_filtered = False
        if args.brand and args.brand.lower() != brand_name.lower():
            is_filtered = True
        if args.collection and args.collection.lower() != collection_name.lower():
            is_filtered = True
            
        key = (brand_name.strip().lower(), collection_name.strip().lower(), folder_path.strip().lower(), file_name.strip().lower())
        
        if is_filtered:
            # Preserve existing row data
            if key in existing_data:
                saved = existing_data[key]
                comp_records = saved["components"]
            else:
                image_downloaded = "No"
                comp_records = []
        else:
            processed_count += 1
            col_dir = os.path.join(images_dir, brand_name, collection_name)
            os.makedirs(col_dir, exist_ok=True)
            dest_path = os.path.join(col_dir, file_name)
            
            # Check if it already exists in the dest path
            if os.path.exists(dest_path) and os.path.getsize(dest_path) > 0:
                image_downloaded = "Yes"
            else:
                image_downloaded = "No"
                # Move file from root folder if it exists there from previous runs
                root_path = os.path.join(images_dir, file_name)
                if os.path.exists(root_path) and os.path.getsize(root_path) > 0:
                    try:
                        os.rename(root_path, dest_path)
                        image_downloaded = "Yes"
                    except Exception as e:
                        print(f"Failed to move {file_name} to {brand_name}/{collection_name}: {e}")
            
                # Download only if --download parameter is passed
                if image_downloaded == "No" and args.download and url:
                    print(f"[{idx+1}/{len(layout_rows)}] Downloading to {brand_name}/{collection_name}: {file_name}")
                    try:
                        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
                        with urllib.request.urlopen(req, timeout=15) as response, open(dest_path, 'wb') as out_file:
                             out_file.write(response.read())
                        image_downloaded = "Yes"
                    except Exception as e:
                        print(f"Failed to download {file_name}: {e}")
                        image_downloaded = "No"
            
            parser_url = f"{url} {row.get('actual_ref', '')}".strip()
            
            # Check if this image has a manual sequence mapping in manual.csv
            key_manual = (brand_name.strip().lower(), collection_name.strip().lower(), file_name.strip().lower())
            raw_parts = None
            if key_manual in manual_layouts:
                raw_parts = manual_layouts[key_manual]["parts"]
                seq = [map_manual_part_to_key(p) for p in raw_parts]
                print(f"  Manual rules    -> {seq}")
                layout_identified_by = "Manually"
            else:
                # Step 1: Filename rule engine (primary - reliable)
                seq = resolve_sequence_from_filename(file_name, folder_path, parser_url, brand_name)
                if seq:
                    print(f"  Filename rules  -> {seq}")
            is_power_layout = any(p in file_name.lower() or p in folder_path.lower() or p in parser_url.lower() for p in ['power', 'pwr'])
            
            # Find parts in mfr.csv for this brand+collection
            key_mfr = (brand_name.lower().strip(), collection_name.lower().strip())
            parts_list = mfr_parts.get(key_mfr, [])
            
            comp_records = []
            
            # Find unique non-empty colors for this collection
            unique_colors = sorted(list(set(p["color"] for p in parts_list if p["color"])))
            if not unique_colors:
                unique_colors = [""] # Default fallback if no colors listed
                
            local_set_counter = 0
            for col in unique_colors:
                set_parts = []
                for part_idx, comp_key in enumerate((seq or []), start=1):
                    # Match using unique names in collection first
                    unique_names = list(dict.fromkeys(p["name"] for p in parts_list))
                    
                    # Check for exact case-insensitive match from manual.csv
                    exact_match_name = None
                    if raw_parts and (part_idx - 1) < len(raw_parts):
                        raw_p = raw_parts[part_idx - 1].strip().lower()
                        for uname in unique_names:
                            if uname.strip().lower() == raw_p:
                                exact_match_name = uname
                                break
                    
                    if exact_match_name:
                        default_names = [exact_match_name]
                        alt_names = []
                    else:
                        # Default match (based on actual layout power/manual type)
                        default_names = get_matching_parts_for_key(comp_key, unique_names, is_power_layout, file_name, folder_path)
                        
                        # Alternative match (opposite power/manual)
                        alt_names = get_matching_parts_for_key(comp_key, unique_names, not is_power_layout, file_name, folder_path)
                    # Only add alt rows if:
                    #   1. Alt names differ from default names (not a stationary part)
                    #   2. At least one alt name actually exists in the CURRENT color
                    # Filter default names to ONLY those that exist in the current color
                    default_names_in_color = [
                        name for name in default_names
                        if any(p["name"] == name and p["color"] == col for p in parts_list)
                    ]
                    # Filter alt names to ONLY those that exist in the current color AND are NOT already in default_names_in_color
                    alt_names_in_color = [
                        name for name in alt_names
                        if any(p["name"] == name and p["color"] == col for p in parts_list)
                        and name not in default_names_in_color
                    ]
                    has_alt = bool(alt_names_in_color)

                    if not default_names_in_color and not has_alt:
                        # For manually identified layouts, add a placeholder row with a note
                        # so the user knows this position has no matching part in mfr.csv
                        if layout_identified_by == "Manually":
                            set_parts.append({
                                "part_name": comp_key,
                                "sku": "",
                                "default": "Yes",
                                "manual_review": "No",
                                "color": col,
                                "note": f"Part not found in mfr.csv for {collection_name}",
                                "part_number": part_idx
                            })
                        continue
                    
                    def build_part_records(names, is_default, col=col, part_idx=part_idx):
                        """
                        Returns a LIST of records — one per matched name that exists in the current color.
                        - First name in list: default=Yes (is_default=True), manual_review=No
                        - Subsequent names: default=No, manual_review=Yes (human must pick the right one)
                        Parts that don't exist in the current color are excluded entirely.
                        """
                        records = []
                        for i, name in enumerate(names):
                            mp = next((p for p in parts_list if p["name"] == name and p["color"] == col), None)
                            if mp is None:
                                continue  # Skip names not in this color
                            sku = mp.get("sku", "")
                            is_first = (i == 0)
                            records.append({
                                "part_name": name,
                                "sku": sku,
                                # First match is default=Yes; all subsequent are default=No for human review
                                "default": "Yes" if (is_default and is_first) else "No",
                                "manual_review": "Yes" if (not is_first) else "No",
                                "color": col,
                                "note": "",
                                "part_number": part_idx
                            })
                        return records
                    
                    # Add default rows first (one row per matched name in current color)
                    set_parts.extend(build_part_records(default_names_in_color, is_default=True))
                    # Add alternative power/manual rows if different options exist in the current color
                    if has_alt:
                        set_parts.extend(build_part_records(alt_names_in_color, is_default=False))
                    
                # Derive set_power_option: only from default=Yes parts whose name contains
                # a recliner/reclining keyword — stationary parts are ignored even if they
                # happen to have a power_option value in mfr.csv
                RECLINER_KEYWORDS = ("recliner", "reclining")
                set_power_option = ""
                for sp in set_parts:
                    if sp["default"] != "Yes":
                        continue
                    for name in sp["part_name"].split(" | "):
                        name_lower = name.lower()
                        if not any(kw in name_lower for kw in RECLINER_KEYWORDS):
                            continue  # skip non-reclining parts
                        mp = next((p for p in parts_list if p["name"] == name and p["color"] == col), None)
                        if mp and mp.get("power_option", "").strip():
                            set_power_option = mp["power_option"].strip()
                            break
                    if set_power_option:
                        break
                # Fallback: N/A if no reclining part with a power_option is found in this set
                if not set_power_option:
                    set_power_option = "N/A"
                
                # Stamp power_options onto all rows in this set
                for sp in set_parts:
                    sp["power_options"] = set_power_option
                    
                # Skip generating this set entirely if not a single part is available in this color.
                # A part is "available" if it has no note error AND it is either:
                #   - default=Yes (unambiguous single match), OR
                #   - manual_review=Yes (multiple matches all marked default=No for human review)
                # For manual layouts: always generate the set (placeholder rows carry the note)
                has_any_available = any(
                    sp["note"] == "" and (sp["default"] == "Yes" or sp["manual_review"] == "Yes")
                    for sp in set_parts
                )
                if not has_any_available and seq and layout_identified_by != "Manually":
                    continue
                    
                # We have at least one available piece: generate the set
                local_set_counter += 1
                global_set_counter += 1
                # valid_set=Yes only if every unique part position has at least one available row
                valid_set = "Yes" if all(
                    sp["note"] == "" for sp in set_parts if sp["default"] == "Yes" or sp["manual_review"] == "Yes"
                ) else "No"
                
                for sp in set_parts:
                    sp["set_number"] = global_set_counter
                    sp["valid_set"] = valid_set
                    
                comp_records.extend(set_parts)
                
            print(f"  Matches Found for {collection_name} ({file_name}): {len(comp_records)} pieces ({local_set_counter} active color sets).")
            
        # Build the final Excel rows (repeating all metadata to avoid blank columns/cells)
        if not comp_records:
            global_row_counter += 1
            csv_output_rows.append({
                "index": global_row_counter,
                "valid_set": "",
                "brand": brand_name,
                "collection": collection_name,
                "folder_path": folder_path,
                "file_name": file_name,
                "actual_image_url": url,
                "image_downloaded": image_downloaded,
                "layout_identified_by": layout_identified_by,
                "set_number": "",
                "power_options": "",
                "color": "",
                "total_parts": 0,
                "part_number": "",
                "part_name": "",
                "default": "",
                "sku": "",
                "note": "",
                "manual_review": "No"
            })
        else:
            for comp in comp_records:
                global_row_counter += 1
                csv_output_rows.append({
                    "index": global_row_counter,
                    "valid_set": comp.get("valid_set", ""),
                    "brand": brand_name,
                    "collection": collection_name,
                    "folder_path": folder_path,
                    "file_name": file_name,
                    "actual_image_url": url,
                    "image_downloaded": image_downloaded,
                    "layout_identified_by": layout_identified_by,
                    "set_number": comp.get("set_number", ""),
                    "power_options": comp.get("power_options", ""),
                    "color": comp.get("color", ""),
                    "total_parts": len(seq) if seq else 0,
                    "part_number": comp.get("part_number", ""),
                    "part_name": comp.get("part_name", comp.get("part_found", "")),
                    "default": comp.get("default", "Yes"),
                    "sku": comp.get("sku", ""),
                    "note": comp.get("note", ""),
                    "manual_review": comp.get("manual_review", "")
                })
                
    # Skip writing layout-parts.xlsx file as we compile it directly into Final-Sectionals.xlsx
    excel_written = True
        
    # Generate layout-image.xlsx containing images matched from images.csv
    layout_image_rows = []
    # Generate layout image rows in memory (compiled into Final-Sectionals.xlsx)
    if excel_written:
        try:
            layout_image_rows = write_layout_image_excel(csv_output_rows, mfr_path, catnapper_path, layout_image_path)
        except Exception as e:
            print(f"Warning: Could not compile layout image rows: {e}")

    # Update mfr.csv used_in_set status
    update_mfr_used_status(mfr_path, csv_output_rows)

    # Generate report.csv at the end (brand | collection | found_collection | total_image_count | image_match_count | total_items | items_used_in_set | items_not_used_in_set | total_set_count)
    report_rows = []
    found_count = 0

    used_skus_by_bc = {}
    sets_by_bc = {}
    valid_sets_by_bc = {}
    invalid_sets_by_bc = {}
    for r in csv_output_rows:
        brand_l = r.get("brand", "").strip().lower()
        col_l = r.get("collection", "").strip().lower()
        sku = r.get("sku", "").strip()
        sn = r.get("set_number")
        valid = r.get("valid_set", "")
        if sku:
            used_skus_by_bc.setdefault((brand_l, col_l), set()).add(sku)
        if sn:
            sets_by_bc.setdefault((brand_l, col_l), set()).add(sn)
            if valid == "Yes":
                valid_sets_by_bc.setdefault((brand_l, col_l), set()).add(sn)
            elif valid == "No":
                invalid_sets_by_bc.setdefault((brand_l, col_l), set()).add(sn)

    # Collect layout_identified_by values per brand+collection from layout_rows
    layout_identified_by_bc = {}
    for r in layout_rows:
        brand_l = r.get("brand", "").strip().lower()
        col_l = r.get("collection", "").strip().lower()
        identified = r.get("layout_identified_by", "")
        if identified:
            layout_identified_by_bc.setdefault((brand_l, col_l), set()).add(identified)

    for (brand_lower, col_lower), (brand, col) in sorted(brand_collections.items(), key=lambda x: (x[1][0], x[1][1])):
        is_found = (brand_lower, col_lower) in found_bc
        status   = "Yes" if is_found else "No"
        if is_found:
            found_count += 1
            
        bc_key = (brand_lower, col_lower)
        tot_count = total_image_count_dict.get(bc_key, 0)
        layout_img_count = layout_image_count_dict.get(bc_key, 0)
        
        # Calculate items count from mfr.csv cache
        all_items = mfr_parts.get(bc_key, [])
        total_items = len(all_items)
        
        bc_used_skus = used_skus_by_bc.get(bc_key, set())
        items_used_in_set = 0
        for item in all_items:
            sku = item.get("sku", "").strip()
            if sku and sku in bc_used_skus:
                items_used_in_set += 1
                
        items_not_used_in_set = total_items - items_used_in_set
        total_set_count   = len(sets_by_bc.get(bc_key, set()))
        valid_set_count   = len(valid_sets_by_bc.get(bc_key, set()))
        invalid_set_count = len(invalid_sets_by_bc.get(bc_key, set()))

        # Derive layout_identified_by: prefer Manually if present, else Logically / Manually Prepared
        identified_vals = layout_identified_by_bc.get(bc_key, set())
        if "Manually" in identified_vals and "Logically" in identified_vals:
            identified_by_report = "Manually + Logically"
        elif identified_vals:
            identified_by_report = " + ".join(sorted(identified_vals))
        else:
            identified_by_report = ""

        report_rows.append({
            "brand":                 brand,
            "collection":            col,
            "layout_identified_by":  identified_by_report,
            "images_available":      status,
            "total_image_count":     tot_count,
            "layout_image_count":    layout_img_count,
            "total_set_count":       total_set_count,
            "valid_set_count":       valid_set_count,
            "invalid_set_count":     invalid_set_count,
            "total_items":           total_items,
            "items_used_in_set":     items_used_in_set,
            "items_not_used_in_set": items_not_used_in_set
        })

    # Skip writing report.csv standalone file as we compile it directly as the first sheet in Final-Sectionals.xlsx
    
    # Generate Final-Sectionals.xlsx compiling all 4 sheets
    try:
        write_final_sectionals_excel(final_sectionals_path, report_rows, mfr_path, csv_output_rows, layout_image_rows)
    except PermissionError:
        print(f"\n[ERROR] Permission Denied: Could not write Final-Sectionals.xlsx. Please close it in Excel and run again.")
    except Exception as e:
        print(f"Warning: Could not write Final-Sectionals.xlsx: {e}")
        
    print(f"\nProcessing complete! Processed {processed_count} rows.")
    print(f"Collections Found: {found_count} / {len(all_collections)}")


def update_mfr_used_status(mfr_path, rows):
    """
    Reads mfr.csv, checks if each part SKU is present in the final layout sets rows,
    and updates/adds 'used_in_set' and 'used_collection' columns (Yes/No) accordingly.
    """
    import os
    import csv
    if not os.path.exists(mfr_path):
        return
        
    used_skus = set()
    used_collections = set()
    for r in rows:
        sku = r.get("sku", "").strip()
        brand = r.get("brand", "").strip().lower()
        col = r.get("collection", "").strip().lower()
        if sku:
            used_skus.add(sku)
            used_collections.add((brand, col))
            
    mfr_rows = []
    fieldnames = []
    with open(mfr_path, mode="r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames)
        for row in reader:
            sku = row.get("sku", "").strip()
            brand = row.get("brand", "").strip().lower()
            col = row.get("collection", "").strip().lower()
            
            # used_in_set status
            if sku and sku in used_skus:
                row["used_in_set"] = "Yes"
            else:
                row["used_in_set"] = "No"
                
            # used_collection status
            if (brand, col) in used_collections:
                row["used_collection"] = "Yes"
            else:
                row["used_collection"] = "No"
                
            mfr_rows.append(row)
            
    if "used_in_set" not in fieldnames:
        fieldnames.append("used_in_set")
    if "used_collection" not in fieldnames:
        fieldnames.append("used_collection")
        
    try:
        with open(mfr_path, mode="w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(mfr_rows)
        print(f"Updated mfr.csv successfully: 'used_in_set' and 'used_collection' columns set.")
    except Exception as e:
        print(f"Warning: Could not update mfr.csv: {e}")


def write_excel_with_alternating_colors(rows, excel_path):
    """
    Saves the layout matching results to Excel, applying a modern theme
    and alternating fills dynamically based on similar/grouped image keys.
    """
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Layout Parts"
    headers = [
        "index", "valid_set", "brand", "collection", "folder_path", "file_name",
        "actual_image_url", "image_downloaded", "layout_identified_by", "power_options", "set_number", "color",
        "total_parts", "part_number", "part_name", "default", "sku", "note", "manual_review"
    ]
    center_cols = [
        "index", "set_number", "power_options", "valid_set", "total_parts", 
        "part_number", "default", "image_downloaded", "layout_identified_by", "manual_review", "color", "sku"
    ]
    style_and_write_sheet(ws, headers, rows, center_cols=center_cols)
    wb.save(excel_path)
    print(f"Layout Excel written to: {excel_path}")


def write_layout_image_excel(layout_rows, mfr_path, images_csv_path, excel_path):
    """
    Generates layout-image.xlsx by matching each set in layout-parts.xlsx (grouped by set_number)
    with corresponding images in images.csv, checking both layout path normalization and set color.
    """
    import os
    import csv
    import re
    import openpyxl

    if not os.path.exists(images_csv_path) or not os.path.exists(mfr_path):
        return []

    # 1. Load and clean colors from mfr.csv
    common_colors = {
        'ebony', 'domino', 'nutmeg', 'nature', 'steel', 'oyster', 'arctic', 
        'chocolate', 'smoke', 'charcoal', 'dove', 'granite', 'gray', 'grey', 
        'sugar', 'taupe', 'pepper', 'pewter', 'sand', 'beige', 'black', 'white', 
        'brown', 'blue', 'red', 'green', 'yellow', 'orange', 'pink', 'purple', 
        'gold', 'silver', 'cream', 'ivory', 'tan', 'linen', 'stone', 'ash', 
        'slate', 'nature', 'nutmeg', 'fog'
    }

    all_mfr_colors = set(common_colors)
    mfr_colors = {}
    with open(mfr_path, encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        for row in reader:
            brand = row.get('brand', '').strip().lower()
            col = row.get('collection', '').strip().lower()
            color = row.get('color', '').strip()
            if color:
                words = re.findall(r'[a-z]+', color.lower())
                for w in words:
                    if len(w) > 2:
                        all_mfr_colors.add(w)
            if brand and col and color:
                key = (brand, col)
                mfr_colors.setdefault(key, set()).add(color.lower())

    # 2. Load images.csv
    images_by_brand = {}
    with open(images_csv_path, encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        for row in reader:
            b = row.get('brand', '').strip().lower()
            images_by_brand.setdefault(b, []).append(row)

    # Load manual.csv to get the exact filenames mapped manually
    manual_path = os.path.join(os.path.dirname(excel_path), 'manual.csv')
    manual_layouts = {}
    if os.path.exists(manual_path):
        try:
            with open(manual_path, mode="r", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    brand_val = row.get("brand", "").strip().lower()
                    col_val = row.get("collection", "").strip().lower()
                    fn_val = row.get("file_name", "").strip().lower()
                    if brand_val and col_val and fn_val:
                        manual_layouts.setdefault((brand_val, col_val), set()).add(fn_val)
        except Exception as e:
            print(f"Warning: Could not load manual.csv inside write_layout_image_excel: {e}")

    # 3. Group layout rows by set_number
    sets = {}
    for r in layout_rows:
        sn = r.get("set_number")
        if sn:
            sets.setdefault(sn, []).append(r)

    # Count sets per brand + collection + color combination
    sets_per_color = {}
    sets_per_collection = {}
    collection_variations = {}
    for sn, set_rows in sets.items():
        first = set_rows[0]
        brand_lower = first.get('brand', '').strip().lower()
        col_lower = first.get('collection', '').strip().lower()
        color_lower = first.get('color', '').strip().lower()
        pcs = first.get('total_parts', 0)
        power_val = first.get('power_options', '').strip().lower()
        
        color_key = (brand_lower, col_lower, color_lower)
        sets_per_color[color_key] = sets_per_color.get(color_key, 0) + 1
        
        col_key = (brand_lower, col_lower)
        sets_per_collection[col_key] = sets_per_collection.get(col_key, 0) + 1

        vars_dict = collection_variations.setdefault(col_key, {
            "pcs": set(),
            "colors": set(),
            "powers": set()
        })
        if pcs:
            vars_dict["pcs"].add(pcs)
        if color_lower:
            vars_dict["colors"].add(color_lower)
        if power_val and power_val != 'n/a':
            vars_dict["powers"].add(power_val)

    def normalize_path(path, colors):
        p = path.lower()
        for c in colors:
            if c:
                p = p.replace(c.lower(), "")
        p = re.sub(r'[^a-z0-9]', '', p)
        return p

    # 4. Find matched images per set and build output rows
    output_rows = []
    global_row_counter = 0

    for sn in sorted(sets.keys()):
        set_rows = sets[sn]
        first = set_rows[0]
        brand = first.get('brand', '').strip()
        collection = first.get('collection', '').strip()
        color = first.get('color', '').strip()
        folder_path = first.get('folder_path', '').strip()
        power_options = first.get('power_options', '').strip()
        valid_set = first.get('valid_set', '').strip()
        total_parts = first.get('total_parts', 0)
        layout_identified_by = first.get("layout_identified_by", "Logically")

        brand_lower = brand.lower().strip()
        col_lower = collection.lower().strip()
        color_lower = color.lower().strip()
        color_key = (brand_lower, col_lower, color_lower)
        col_key = (brand_lower, col_lower)
        
        # Determine FDD match type
        vars_dict = collection_variations.get(col_key, {"pcs": set(), "colors": set(), "powers": set()})
        if len(vars_dict["powers"]) > 1:
            match_scenario = "Scenario 5 (Multiple Power)"
        elif len(vars_dict["pcs"]) > 1 and len(vars_dict["colors"]) > 1:
            match_scenario = "Scenario 4 (Multiple PCS & Colors)"
        elif len(vars_dict["colors"]) > 1:
            match_scenario = "Scenario 3 (Multiple Colors)"
        elif len(vars_dict["pcs"]) > 1:
            match_scenario = "Scenario 2 (Multiple PCS)"
        else:
            match_scenario = "Scenario 1 (Single Variant)"
        col_key = (brand_lower, col_lower)
        
        # If the collection has multiple sets in total, but only one set in this specific color
        has_only_one_set_in_color = (sets_per_collection.get(col_key, 0) > 1 and sets_per_color.get(color_key, 0) == 1)

        # Collect default set components (Default = Yes)
        default_comp_keys = set()
        for r in set_rows:
            if r.get("default", "") == "Yes" and r.get("part_name"):
                comp_key = map_manual_part_to_key(r["part_name"])
                default_comp_keys.add(comp_key)

        # Collect default skus and parts
        skus = [r.get("sku", "") for r in set_rows if r.get("sku", "")]
        default_skus = ", ".join(sorted(list(set(skus))))
        
        parts = [r.get("part_name", "") for r in set_rows if r.get("part_name", "")]
        default_parts = ", ".join(sorted(list(set(parts))))

        col_key = (brand.lower(), collection.lower())
        collection_colors = list(mfr_colors.get(col_key, set()))
        set_norm = normalize_path(folder_path, collection_colors)

        # Filter images
        brand_images = images_by_brand.get(brand.lower(), [])
        matched_images = []
        set_color_words = set(w for w in re.findall(r'[a-z]+', color.lower()) if len(w) > 2)

        # Pre-cache set characteristics
        has_console_in_set = 'console' in default_parts.lower()
        has_chaise_in_set = 'chaise' in default_parts.lower()
        has_lsf_chaise_in_set = 'lsf chaise' in default_parts.lower() or 'lsf reclining chaise' in default_parts.lower()
        has_rsf_chaise_in_set = 'rsf chaise' in default_parts.lower() or 'rsf reclining chaise' in default_parts.lower()

        manual_filenames = manual_layouts.get((brand.lower(), collection.lower()), set())

        for img in brand_images:
            img_fp = img.get('folder_path', '').strip()
            img_fn = img.get('file_name', '').strip()
            img_fn_lower = img_fn.lower()
            img_fp_lower = img_fp.lower()

            if collection.lower() not in img_fp_lower:
                continue

            # Direct check for manually identified layouts
            is_manual_override = False
            is_different_manual_drawing = False
            set_source_fn = first.get('file_name', '').strip().lower()

            if layout_identified_by == "Manually":
                if img_fn_lower == set_source_fn:
                    is_manual_override = True
                elif img_fn_lower in manual_filenames:
                    is_different_manual_drawing = True

            if is_different_manual_drawing:
                continue

            if not is_manual_override:
                # 1. Folder normalization matching
                img_norm = normalize_path(img_fp, collection_colors)
                if img_norm != set_norm:
                    if not (has_only_one_set_in_color and (img_norm.startswith(set_norm) or set_norm.startswith(img_norm))):
                        continue

            # Determine if collection has multiple variants (from pre-calculated vars_dict)
            has_multiple_colors_in_col = len(vars_dict.get("colors", set())) > 1
            has_multiple_pcs_in_col    = len(vars_dict.get("pcs", set())) > 1
            has_multiple_power_in_col  = len(vars_dict.get("powers", set())) > 1

            # 2. Folder color validation
            folder_has_color = False
            folder_matches_set_color = False
            for c in all_mfr_colors:
                pattern = r'(?:^|[^a-z])' + re.escape(c) + r'(?:[^a-z]|$)'
                if re.search(pattern, img_fp_lower):
                    folder_has_color = True
                    if c in set_color_words:
                        folder_matches_set_color = True

            # Reject if folder explicitly has wrong color
            if folder_has_color and not folder_matches_set_color:
                continue

            # 3. File color validation
            file_has_color = False
            file_matches_set_color = False
            for c in all_mfr_colors:
                pattern = r'(?:^|[^a-z])' + re.escape(c) + r'(?:[^a-z]|$)'
                if re.search(pattern, img_fn_lower):
                    file_has_color = True
                    if c in set_color_words:
                        file_matches_set_color = True

            # Reject if file explicitly has wrong color
            if file_has_color and not file_matches_set_color:
                continue

            # STRICT: If multiple colors exist in this collection, the image MUST
            # confirm the correct color in either its folder or filename.
            # Exception: if this color is the only set for this color (no ambiguity)
            if has_multiple_colors_in_col and not has_only_one_set_in_color:
                if not (folder_matches_set_color or file_matches_set_color):
                    continue

            # 4. Power / Manual Option check
            is_image_power  = any(kw in img_fn_lower or kw in img_fp_lower for kw in ['power', 'pwr', 'motor', 'lay flat', 'dual power'])
            is_image_manual = any(kw in img_fn_lower or kw in img_fp_lower for kw in ['manual', 'non-power'])

            if power_options.lower() == 'power':
                if is_image_manual and not is_image_power:
                    continue
            elif power_options.lower() == 'manual':
                if is_image_power and not is_image_manual:
                    continue

            # STRICT: If both power and manual variants exist, image MUST confirm
            # the correct variant — ambiguous images (no keyword) are rejected.
            if has_multiple_power_in_col:
                if power_options.lower() == 'power' and not is_image_power:
                    continue
                elif power_options.lower() == 'manual' and not is_image_manual:
                    continue

            # 5. Piece Count check
            pc_match = re.search(r'\b(\d+)\s*-?\s*pc\b', img_fn_lower) or re.search(r'\b(\d+)\s*-?\s*pc\b', img_fp_lower)
            if pc_match and total_parts:
                try:
                    image_pc_count = int(pc_match.group(1))
                    if image_pc_count != int(total_parts):
                        if not has_only_one_set_in_color:
                            continue
                except ValueError:
                    pass

            # STRICT: If multiple PCS sizes exist in this collection, the image MUST
            # contain a PC count that matches this set's part count.
            # Exception: only one set in this color (no cross-set ambiguity)
            if has_multiple_pcs_in_col and not has_only_one_set_in_color:
                if not pc_match:
                    continue  # No PCS info in image → cannot safely assign to a specific size

            # 6. Component matching (Priority 4)
            # Check for critical components in set parts
            has_console_in_set = any('console' in k.lower() or 'box' in k.lower() for k in default_comp_keys)
            has_chaise_in_set = any('chaise' in k.lower() for k in default_comp_keys)
            has_lsf_chaise_in_set = any('lsf chaise' in k.lower() or 'lsf reclining chaise' in k.lower() for k in default_comp_keys)
            has_rsf_chaise_in_set = any('rsf chaise' in k.lower() or 'rsf reclining chaise' in k.lower() for k in default_comp_keys)
            has_wedge_in_set = any('wedge' in k.lower() or 'corner' in k.lower() for k in default_comp_keys)
            has_ottoman_in_set = any('ottoman' in k.lower() or 'otto' in k.lower() for k in default_comp_keys)
            has_armless_in_set = any('armless' in k.lower() for k in default_comp_keys)

            # Check for critical components in image name/path using synonyms
            has_console_in_image = any(syn in img_fn_lower or syn in img_fp_lower for syn in ['console', 'cnsl', 'box'])
            is_explicit_no_console = 'no console' in img_fn_lower or 'no-console' in img_fn_lower or 'noconsole' in img_fn_lower
            if is_explicit_no_console:
                has_console_in_image = False

            has_chaise_in_image = 'chaise' in img_fn_lower or 'chaise' in img_fp_lower
            is_explicit_no_chaise = 'no chaise' in img_fn_lower or 'no-chaise' in img_fn_lower or 'nochaise' in img_fn_lower
            if is_explicit_no_chaise:
                has_chaise_in_image = False

            has_lsf_chaise_in_image = any(syn in img_fn_lower or syn in img_fp_lower for syn in ['lsf chaise', 'lsf-chaise', 'lsfchaise', 'laf chaise', 'laf-chaise', 'lafchaise'])
            has_rsf_chaise_in_image = any(syn in img_fn_lower or syn in img_fp_lower for syn in ['rsf chaise', 'rsf-chaise', 'rsfchaise', 'raf chaise', 'raf-chaise', 'rafchaise'])
            has_wedge_in_image = any(syn in img_fn_lower or syn in img_fp_lower for syn in ['wedge', 'corner'])
            has_ottoman_in_image = any(syn in img_fn_lower or syn in img_fp_lower for syn in ['ottoman', 'otto', 'ckt'])
            has_armless_in_image = 'armless' in img_fn_lower or 'armless' in img_fp_lower

            # Reject image if it explicitly contains a component not present in the set
            if has_console_in_image and not has_console_in_set:
                if not has_only_one_set_in_color:
                    continue

            if has_chaise_in_image and not has_chaise_in_set:
                if not has_only_one_set_in_color:
                    continue

            if has_lsf_chaise_in_image and not has_lsf_chaise_in_set:
                if not has_only_one_set_in_color:
                    continue

            if has_rsf_chaise_in_image and not has_rsf_chaise_in_set:
                if not has_only_one_set_in_color:
                    continue

            if has_wedge_in_image and not has_wedge_in_set:
                if not has_only_one_set_in_color:
                    continue

            if has_ottoman_in_image and not has_ottoman_in_set:
                if not has_only_one_set_in_color:
                    continue

            if has_armless_in_image and not has_armless_in_set:
                if not has_only_one_set_in_color:
                    continue

            matched_images.append(img)

        # Write output rows
        layout_identified_by = first.get("layout_identified_by", "Logically")
        if not matched_images:
            global_row_counter += 1
            output_rows.append({
                "index": global_row_counter,
                "set_number": sn,
                "brand": brand,
                "collection": collection,
                "color": color,
                "power_options": power_options,
                "valid_set": valid_set,
                "total_parts": total_parts,
                "layout_identified_by": layout_identified_by,
                "default_skus": default_skus,
                "default_parts": default_parts,
                "match_type": "Scenario 11 (No Match)",
                "folder_path": "",
                "file_name": "",
                "actual_image_url": "",
                "preview_url": "",
                "download_url": ""
            })
        else:
            for img in matched_images:
                global_row_counter += 1
                output_rows.append({
                    "index": global_row_counter,
                    "set_number": sn,
                    "brand": brand,
                    "collection": collection,
                    "color": color,
                    "power_options": power_options,
                    "valid_set": valid_set,
                    "total_parts": total_parts,
                    "layout_identified_by": layout_identified_by,
                    "default_skus": default_skus,
                    "default_parts": default_parts,
                    "match_type": match_scenario,
                    "folder_path": img.get("folder_path", ""),
                    "file_name": img.get("file_name", ""),
                    "actual_image_url": img.get("actual_image_url", ""),
                    "preview_url": img.get("preview_url", ""),
                    "download_url": img.get("download_url", "")
                })

    # 5. Write Excel workbook
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Layout Images"
    
    headers = [
        "index", "brand", "collection", "color", "power_options", "set_number",
        "valid_set", "total_parts", "match_type", "layout_identified_by", "default_skus", "default_parts",
        "folder_path", "file_name", "actual_image_url", "preview_url", "download_url"
    ]
    center_cols = ["index", "set_number", "power_options", "valid_set", "total_parts", "match_type", "layout_identified_by"]
    style_and_write_sheet(ws, headers, output_rows, center_cols=center_cols)
    # Skip saving layout-image.xlsx standalone file as we compile it directly into Final-Sectionals.xlsx
    # wb.save(excel_path)
    # print(f"Layout Image Excel written to: {excel_path}")
    return output_rows


def style_and_write_sheet(ws, headers, rows, center_cols=None, group_by_col=None):
    """
    Applies standard styling and structures a sheet inside the workbook.
    Headers are capitalized and underscores removed.
    """
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    import openpyxl.utils

    # Capitalization rules
    special = {"sku": "SKU", "upc": "UPC", "url": "URL", "mfr": "MFR"}
    def format_header_label(h):
        words = str(h).replace("_", " ").split()
        return " ".join(special.get(w.lower(), w.capitalize()) for w in words)

    ws.freeze_panes = 'A2'
    ws.views.sheetView[0].showGridLines = True
    
    display_headers = [format_header_label(h) for h in headers]
    ws.append(display_headers)

    # Theme Styling: Light Gray Slate header background with dark slate text
    header_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    header_font = Font(name="Segoe UI", size=11, bold=True, color="1E293B")
    
    ws.row_dimensions[1].height = 26
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        
        h = headers[col_idx - 1]
        align = "center" if (center_cols and h in center_cols) else "left"
        cell.alignment = Alignment(horizontal=align, vertical="center")

    thin_border = Border(
        left=Side(style='thin', color='CBD5E1'),
        right=Side(style='thin', color='CBD5E1'),
        top=Side(style='thin', color='CBD5E1'),
        bottom=Side(style='thin', color='CBD5E1')
    )

    fill_white = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
    fill_soft = PatternFill(start_color="EBF3FC", end_color="EBF3FC", fill_type="solid")
    font_data = Font(name="Segoe UI", size=10)

    current_group_val = None
    color_toggle = True

    for row_idx, r in enumerate(rows, start=2):
        if group_by_col and group_by_col in r:
            if group_by_col == "collection" and "brand" in r:
                group_val = (str(r.get("brand", "")).strip().lower(), str(r.get("collection", "")).strip().lower())
            elif group_by_col == "layout_shared":
                val = str(r.get("layout_shared", "")).strip().lower()
                if val.startswith("yes"):
                    group_val = val
                else:
                    group_val = row_idx
            else:
                group_val = str(r.get(group_by_col, "")).strip().lower()
        elif "set_number" in r and r["set_number"]:
            group_val = r["set_number"]
        elif "collection" in r and r["collection"]:
            group_val = (r.get("brand", "").strip().lower(), r["collection"].strip().lower())
        else:
            group_val = row_idx
            
        if group_val != current_group_val:
            current_group_val = group_val
            color_toggle = not color_toggle

        current_fill = fill_white if color_toggle else fill_soft
        ws.row_dimensions[row_idx].height = 22
        
        for col_idx, h in enumerate(headers, start=1):
            cell = ws.cell(row=row_idx, column=col_idx)
            val = r.get(h, "")
            cell.value = val
            cell.fill = current_fill
            cell.border = thin_border
            
            if val and (str(val).startswith("http://") or str(val).startswith("https://")):
                cell.hyperlink = str(val)
                cell.font = Font(name="Segoe UI", size=10, color="1A73E8", underline="single")
            else:
                cell.font = font_data
            
            if center_cols and h in center_cols:
                cell.alignment = Alignment(horizontal="center", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")

    for col in ws.columns:
        max_len = 0
        for cell in col:
            val_str = str(cell.value or '')
            if len(val_str) > max_len:
                max_len = len(val_str)
        col_letter = openpyxl.utils.get_column_letter(col[0].column)
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 10), 50)

    # Enable autofilter dropdowns for the sheet if we have rows
    if rows:
        ws.auto_filter.ref = f"A1:{openpyxl.utils.get_column_letter(len(headers))}{len(rows) + 1}"


def write_final_sectionals_excel(final_path, report_rows, mfr_path, csv_output_rows, layout_image_rows):
    """
    Generates Final-Sectionals.xlsx compiling Report, MFR Items, Layout Items, Layout Parts, and Layout Images
    as five separate beautifully styled sheets.
    """
    import os
    import csv
    import openpyxl

    wb = openpyxl.Workbook()

    # Sheet 1: Report
    ws_report = wb.active
    ws_report.title = "Report"
    report_headers = [
        "brand", "collection", "layout_identified_by", "images_available",
        "total_image_count", "layout_image_count",
        "total_set_count", "valid_set_count", "invalid_set_count",
        "total_items", "items_used_in_set", "items_not_used_in_set"
    ]
    report_center = [
        "layout_identified_by", "images_available", "total_image_count", "layout_image_count",
        "total_set_count", "valid_set_count", "invalid_set_count",
        "total_items", "items_used_in_set", "items_not_used_in_set"
    ]
    style_and_write_sheet(ws_report, report_headers, report_rows, center_cols=report_center)

    # Sheet 2: MFR Items
    ws_mfr = wb.create_sheet("MFR Items")
    mfr_rows = []
    mfr_headers = []
    if os.path.exists(mfr_path):
        with open(mfr_path, mode="r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            mfr_headers = list(reader.fieldnames)
            for row in reader:
                mfr_rows.append(row)
    mfr_center = ["index", "upc", "color", "power_option", "used_in_set", "used_collection"]
    style_and_write_sheet(ws_mfr, mfr_headers, mfr_rows, center_cols=mfr_center)

    # Build images_by_set lookup
    images_by_set = {}
    for r in layout_image_rows:
        sn = r.get("set_number")
        if sn is not None:
            # count only if file_name is not empty (i.e. an actual matched image exists)
            if r.get("file_name"):
                images_by_set[sn] = images_by_set.get(sn, 0) + 1

    # Detect sharing of drawing layout images across different set numbers
    drawing_to_sets = {}
    for r in csv_output_rows:
        fn = r.get("file_name")
        sn = r.get("set_number")
        if fn and fn.strip() and sn:
            drawing_to_sets.setdefault(fn.strip().lower(), set()).add(sn)

    # Inject layout_shared into each row of csv_output_rows for Layout Parts sheet
    for r in csv_output_rows:
        shared_val = "No"
        fn = r.get("file_name")
        if fn and fn.strip():
            sharing_sets = sorted(list(drawing_to_sets.get(fn.strip().lower(), set())))
            if len(sharing_sets) > 1:
                shared_val = f"Yes (Sets {', '.join(map(str, sharing_sets))})"
        r["layout_shared"] = shared_val

    # Compile Layout Items rows (one per set)
    layout_item_rows = []
    seen_sets = set()
    set_index = 0
    for r in csv_output_rows:
        sn = r.get("set_number")
        if sn not in seen_sets:
            seen_sets.add(sn)
            set_index += 1
            
            # Check if this set's layout drawing is shared with other sets
            shared_val = "No"
            fn = r.get("file_name")
            if fn and fn.strip():
                sharing_sets = sorted(list(drawing_to_sets.get(fn.strip().lower(), set())))
                if len(sharing_sets) > 1:
                    shared_val = f"Yes (Sets {', '.join(map(str, sharing_sets))})"
            
            layout_item_rows.append({
                "index": set_index,
                "set_number": sn,
                "brand": r.get("brand"),
                "collection": r.get("collection"),
                "layout_shared": shared_val,
                "color": r.get("color"),
                "power_options": r.get("power_options"),
                "valid_set": r.get("valid_set"),
                "total_parts": r.get("total_parts"),
                "total_images": images_by_set.get(sn, 0),
                "layout_identified_by": r.get("layout_identified_by"),
                "actual_image_url": r.get("actual_image_url"),
                "image_downloaded": r.get("image_downloaded"),
                "folder_path": r.get("folder_path"),
                "file_name": r.get("file_name")
            })

    # Sheet 3: Layout Items
    ws_items = wb.create_sheet("Layout Items")
    items_headers = [
        "index", "set_number", "brand", "collection", "valid_set", "layout_shared", "color", "power_options",
        "total_parts", "total_images", "layout_identified_by",
        "actual_image_url", "image_downloaded", "folder_path", "file_name"
    ]
    items_center = [
        "index", "set_number", "power_options", "valid_set", "total_parts", 
        "total_images", "image_downloaded", "layout_identified_by"
    ]
    style_and_write_sheet(ws_items, items_headers, layout_item_rows, center_cols=items_center, group_by_col="layout_shared")

    # Sheet 4: Layout Parts
    ws_parts = wb.create_sheet("Layout Parts")
    parts_headers = [
        "index", "brand", "collection", "set_number", "layout_shared", "color",
        "power_options", "total_parts",
        "part_number", "part_name", "default", "sku", "note", "actual_image_url", "manual_review"
    ]
    parts_center = [
        "index", "set_number", "color", "power_options", "total_parts", "part_number", "default", "manual_review"
    ]
    style_and_write_sheet(ws_parts, parts_headers, csv_output_rows, center_cols=parts_center)

    # Sheet 5: Layout Images
    ws_images = wb.create_sheet("Layout Images")
    images_headers = [
        "index", "brand", "collection", "set_number",
        "color", "power_options", "total_parts", "match_type",
        "folder_path", "file_name", "actual_image_url", "preview_url", "download_url"
    ]
    images_center = [
        "index", "set_number", "color", "power_options", "total_parts", "match_type"
    ]
    style_and_write_sheet(ws_images, images_headers, layout_image_rows, center_cols=images_center)

    # Add sheet-to-sheet navigation hyperlinks
    from openpyxl.styles import Font
    from openpyxl.worksheet.hyperlink import Hyperlink

    # 1. Map set_number to row index in Layout Parts sheet (where set_number is column D / column 4)
    set_number_to_parts_row = {}
    for r_idx in range(2, ws_parts.max_row + 1):
        val = ws_parts.cell(row=r_idx, column=4).value
        if val is not None:
            try:
                key = int(float(val))
            except (ValueError, TypeError):
                key = str(val).strip()
            if key not in set_number_to_parts_row:
                set_number_to_parts_row[key] = r_idx

    # 2. Map set_number to row index in Layout Images sheet (where set_number is column D / column 4)
    set_number_to_images_row = {}
    for r_idx in range(2, ws_images.max_row + 1):
        val = ws_images.cell(row=r_idx, column=4).value
        if val is not None:
            try:
                key = int(float(val))
            except (ValueError, TypeError):
                key = str(val).strip()
            if key not in set_number_to_images_row:
                set_number_to_images_row[key] = r_idx

    # 3. Add hyperlinks to Layout Items total_parts (Column I / Column 9) pointing to Layout Parts
    for r_idx in range(2, ws_items.max_row + 1):
        val = ws_items.cell(row=r_idx, column=2).value
        if val is not None:
            try:
                key = int(float(val))
            except (ValueError, TypeError):
                key = str(val).strip()
            
            if key in set_number_to_parts_row:
                target_row = set_number_to_parts_row[key]
                cell = ws_items.cell(row=r_idx, column=9)
                orig_val = cell.value if cell.value is not None else ""
                cell.hyperlink = Hyperlink(ref=cell.coordinate, location=f"'Layout Parts'!D{target_row}", display=str(orig_val))
                cell.font = Font(name="Segoe UI", size=10, color="1A73E8", underline="single")

    # 4. Add hyperlinks to Layout Items total_images (Column J / Column 10) pointing to Layout Images
    for r_idx in range(2, ws_items.max_row + 1):
        val = ws_items.cell(row=r_idx, column=2).value
        if val is not None:
            try:
                key = int(float(val))
            except (ValueError, TypeError):
                key = str(val).strip()
            
            if key in set_number_to_images_row:
                target_row = set_number_to_images_row[key]
                cell = ws_items.cell(row=r_idx, column=10)
                orig_val = cell.value if cell.value is not None else ""
                cell.hyperlink = Hyperlink(ref=cell.coordinate, location=f"'Layout Images'!D{target_row}", display=str(orig_val))
                cell.font = Font(name="Segoe UI", size=10, color="1A73E8", underline="single")

    # 5. Add hyperlinks to Layout Parts set_number (Column D / Column 4) pointing to Layout Images
    for r_idx in range(2, ws_parts.max_row + 1):
        val = ws_parts.cell(row=r_idx, column=4).value
        if val is not None:
            try:
                key = int(float(val))
            except (ValueError, TypeError):
                key = str(val).strip()
            
            if key in set_number_to_images_row:
                target_row = set_number_to_images_row[key]
                cell = ws_parts.cell(row=r_idx, column=4)
                orig_val = cell.value if cell.value is not None else ""
                cell.hyperlink = Hyperlink(ref=cell.coordinate, location=f"'Layout Images'!D{target_row}", display=str(orig_val))
                cell.font = Font(name="Segoe UI", size=10, color="1A73E8", underline="single")

    # 6. Map (brand, collection) to row index in Layout Items sheet (where brand is column 3 and collection is column 4)
    bc_to_items_row = {}
    for r_idx in range(2, ws_items.max_row + 1):
        brand_val = ws_items.cell(row=r_idx, column=3).value
        col_val = ws_items.cell(row=r_idx, column=4).value
        if brand_val and col_val:
            key = (str(brand_val).strip().lower(), str(col_val).strip().lower())
            if key not in bc_to_items_row:
                bc_to_items_row[key] = r_idx

    # 7. Add hyperlinks from Report (collection column B / column 2) pointing to Layout Items
    for r_idx in range(2, ws_report.max_row + 1):
        brand_val = ws_report.cell(row=r_idx, column=1).value
        col_val = ws_report.cell(row=r_idx, column=2).value
        if brand_val and col_val:
            key = (str(brand_val).strip().lower(), str(col_val).strip().lower())
            if key in bc_to_items_row:
                target_row = bc_to_items_row[key]
                cell = ws_report.cell(row=r_idx, column=2)
                orig_val = cell.value if cell.value is not None else ""
                cell.hyperlink = Hyperlink(ref=cell.coordinate, location=f"'Layout Items'!D{target_row}", display=str(orig_val))
                cell.font = Font(name="Segoe UI", size=10, color="1A73E8", underline="single")

    wb.save(final_path)
    print(f"Final Sectionals Excel written to: {final_path}")



if __name__ == "__main__":
    main()
