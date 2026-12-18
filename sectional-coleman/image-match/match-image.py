import os
import re
import csv
from collections import defaultdict

# Suffix matching pattern for duplicate identifiers (e.g. _1, _2, _1_1, etc.)
DUPLICATE_PATTERN = re.compile(r'_\d{1,2}(?:_\d{1,2})*$')

SYNONYMS = {
    'choc': 'chocolate',
    'sect': 'sectional',
    'sectm': 'sectional',
    'sectional': 'sectional',
    'frnt': 'front',
    'front': 'front',
    'angl': 'angle',
    'angle': 'angle',
    'lvst': 'loveseat',
    'loveseat': 'loveseat',
    'cnsl': 'console',
    'console': 'console',
    'otto': 'ottoman',
    'ottoman': 'ottoman',
    'cktl': 'cocktail',
    'ckt': 'cocktail',
    'cocktail': 'cocktail',
    'dims': 'dim',
    'dim': 'dim',
    'dimensional': 'dim'
}

STOPWORDS = {
    'sectional', 'front', 'angle', 'loveseat', 'console', 'ottoman', 'sofa', 'chair',
    'room', 'dim', 'side', 'back', 'swatch', 'logo', 'pc', 'w', 'with',
    '1', '2', '3', '4', '5', '6', '7', '8', '9', '0'
}

def get_base_filename_and_suffix(filename):
    """
    Extracts the duplicate suffix and returns (base_filename, suffix).
    For example:
      'abcd_1.webp' -> ('abcd.webp', '_1')
      'abcd.webp'   -> ('abcd.webp', '')
    """
    name, ext = os.path.splitext(filename)
    match = DUPLICATE_PATTERN.search(name)
    if match:
        base_name = name[:match.start()]
        suffix = match.group()
        return base_name + ext, suffix
    return filename, ""

def clean_and_tokenize(filename):
    """
    Tokenizes filename for Jaccard-based fallback matching.
    Splits camelCase, PascalCase, and transitions between numbers/letters.
    """
    name = filename.rsplit('.', 1)[0]
    name = re.sub(r'([a-z])([A-Z])', r'\1 \2', name)
    name = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1 \2', name)
    name = re.sub(r'([0-9]+)', r' \1 ', name)
    name = name.lower()
    
    # Strip catalog and common suffix words
    name = re.sub(r'(?:\b|_)(?:jakcat|jak|cat)\s*\d+\b', '', name)
    name = re.sub(r'(?:\b|_)(?:rev|copy|rev\d+|copy\d+)\b', '', name)
    
    words = re.split(r'[^a-z0-9]+', name)
    tokens = set()
    for w in words:
        w = w.strip()
        if not w:
            continue
        tokens.add(SYNONYMS.get(w, w))
    return tokens

def normalize_base_name(filename):
    """
    Normalizes the base filename to extract its core semantic name.
    """
    s = filename.lower().strip()
    name, _ = os.path.splitext(s)
    
    # Strip common words at the end
    name = re.sub(r'\s+(?:rev|copy|rev\d+|copy\d+)\b', '', name)
    name = re.sub(r'_(?:rev|copy|rev\d+|copy\d+)\b', '', name)
    name = name.strip()
    
    # Strip duplicate suffixes
    base_file, _ = get_base_filename_and_suffix(name + ".ext")
    name, _ = os.path.splitext(base_file)
    
    # Strip catalog suffixes
    name = re.sub(r'_(?:jakcat|jak|cat)\d+', '', name)
    
    # Remove non-alphanumeric characters
    name = re.sub(r'[^a-z0-9]', '', name)
    return name

def main():
    # Set directories relative to this script
    script_dir = os.path.dirname(os.path.abspath(__file__))
    coleman_file = os.path.join(script_dir, "coleman-image.csv")
    mfr_file = os.path.join(script_dir, "mfr-image.csv")
    output_file = os.path.join(script_dir, "match-images.csv")
    
    print(f"Reading Coleman images: {coleman_file}")
    print(f"Reading Manufacturer images: {mfr_file}")
    print(f"Output matched report: {output_file}")
    
    if not os.path.exists(coleman_file) or not os.path.exists(mfr_file):
        print("Error: Required input CSV files are missing.")
        return
        
    # Read mfr-image.csv and index by brand, normalized base name, and duplicate suffix
    mfr_lookup = {}
    mfr_index = defaultdict(lambda: defaultdict(list))
    mfr_count = 0
    
    with open(mfr_file, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            brand = row.get("brand", "").lower().strip()
            image = row.get("image", "").strip()
            if not brand or not image:
                continue
                
            base_file, suffix = get_base_filename_and_suffix(image)
            norm_base = normalize_base_name(image)
            
            if brand not in mfr_lookup:
                mfr_lookup[brand] = {}
            if norm_base not in mfr_lookup[brand]:
                mfr_lookup[brand][norm_base] = {}
            
            # Map duplicate suffix to the original image filename
            if suffix not in mfr_lookup[brand][norm_base]:
                mfr_lookup[brand][norm_base][suffix] = image
                
            # Build inverted index for Jaccard-based fallback matching
            tokens = clean_and_tokenize(image)
            for token in tokens:
                if token not in STOPWORDS:
                    mfr_index[brand][token].append((image, tokens))
            mfr_count += 1
            
    print(f"Indexed {mfr_count} manufacturer images across {len(mfr_lookup)} brands.")

    # Process coleman-image.csv and find matches
    matched_count = 0
    total_count = 0
    output_rows = []
    
    with open(coleman_file, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames
        for row in reader:
            brand = row.get("brand", "").lower().strip()
            image = row.get("image", "").strip()
            
            matched_image = ""
            if image and brand:
                base_file, suffix = get_base_filename_and_suffix(image)
                norm_base = normalize_base_name(image)
                
                brand_matches = mfr_lookup.get(brand, {}).get(norm_base, {})
                if brand_matches:
                    # 1. Try matching the exact same duplicate suffix
                    if suffix in brand_matches:
                        matched_image = brand_matches[suffix]
                    # 2. Try matching the original base image (suffix = "")
                    elif "" in brand_matches:
                        matched_image = brand_matches[""]
                    # 3. Fall back to any first available suffix match in the family
                    else:
                        first_key = next(iter(brand_matches))
                        matched_image = brand_matches[first_key]
                else:
                    # 4. Fallback: Jaccard-based token matching
                    c_tokens = clean_and_tokenize(image)
                    non_common = c_tokens - STOPWORDS
                    
                    candidates = {}
                    for token in non_common:
                        for m_img, m_tokens in mfr_index[brand][token]:
                            candidates[m_img] = m_tokens
                            
                    best_match = None
                    best_score = 0
                    for m_img, m_tokens in candidates.items():
                        intersection = c_tokens.intersection(m_tokens)
                        union = c_tokens.union(m_tokens)
                        score = len(intersection) / len(union) if union else 0
                        
                        # Guard rails: Model numbers (digits) must match if present in both names
                        c_ids = {t for t in c_tokens if t.isdigit()}
                        m_ids = {t for t in m_tokens if t.isdigit()}
                        if c_ids and m_ids and not c_ids.intersection(m_ids):
                            continue
                            
                        if score > best_score:
                            best_score = score
                            best_match = m_img
                            
                    # Apply a robust threshold of 0.4 for fallback Jaccard matching
                    if best_score >= 0.4:
                        mfr_norm = normalize_base_name(best_match)
                        fam = mfr_lookup.get(brand, {}).get(mfr_norm, {})
                        # Preserve suffix structure if available in matched family
                        if suffix in fam:
                            matched_image = fam[suffix]
                        else:
                            matched_image = best_match
                        
            row["matched_image"] = matched_image
            if matched_image:
                matched_count += 1
            total_count += 1
            output_rows.append(row)

    # Write to final report match-images.csv
    out_fieldnames = fieldnames + ["matched_image"]
    try:
        with open(output_file, mode="w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=out_fieldnames)
            writer.writeheader()
            writer.writerows(output_rows)
        print(f"Successfully matched {matched_count} / {total_count} images ({matched_count/total_count:.1%}).")
        print(f"Wrote report to {output_file}")
    except Exception as e:
        print(f"Error writing output CSV: {e}")

if __name__ == "__main__":
    main()
