import os
import csv
import sys

def get_words_set(text):
    """
    Cleans text to alphanumeric characters, removes common noise/stop words,
    and returns a set of lowercase words.
    """
    clean = "".join([c if c.isalnum() or c.isspace() else " " for c in text.lower()])
    noise = {'and', 'or', 'with', 'in', 'of', 'for', 'the', 'a', 'an', '&'}
    return set([w for w in clean.split() if w not in noise])

def match_exact(target_lower, candidates):
    """
    Checks for exact match (case-insensitive) in candidates.
    """
    for cand in candidates:
        cand_name = cand.get("short_name", "").strip()
        if target_lower == cand_name.lower().strip():
            return cand
    return None

def match_word(target_words, candidates):
    """
    Checks for all-words match (case-insensitive, ignoring word order) in candidates.
    """
    for cand in candidates:
        cand_name = cand.get("short_name", "").strip()
        cand_words = get_words_set(cand_name)
        if target_words == cand_words and len(target_words) > 0:
            return cand
    return None

def match_by_split_ampersand(target_lower, target_words, candidates):
    """
    Checks if a candidate name has '&', splits it, and checks if either part matches target.
    """
    for cand in candidates:
        cand_name = cand.get("short_name", "").strip()
        if '&' not in cand_name:
            continue
        parts = [p.strip() for p in cand_name.split('&') if p.strip()]
        for part in parts:
            part_lower = part.lower().strip()
            # Check exact match
            if target_lower == part_lower:
                return cand
            # Check word match
            part_words = get_words_set(part)
            if target_words == part_words and len(target_words) > 0:
                return cand
    return None

def match_partial(target_words, candidates):
    """
    Checks for partial match (sharing at least one word) in candidates,
    selecting the candidate with the maximum overlapping word count.
    """
    best_cand = None
    max_overlap = 0
    for cand in candidates:
        cand_name = cand.get("short_name", "").strip()
        cand_words = get_words_set(cand_name)
        overlap = len(target_words & cand_words)
        if overlap > max_overlap:
            max_overlap = overlap
            best_cand = cand
    return best_cand

def compute_item_match(target_name, candidates):
    """
    Determines match type and matched candidate for a given target name against candidates.
    """
    if not target_name:
        return 'not_match', '', ''
        
    target_lower = target_name.lower().strip()
    target_words = get_words_set(target_name)
    
    # 1. Exact match
    cand = match_exact(target_lower, candidates)
    if cand is not None:
        return 'exact', cand.get("s_sku", "").strip(), cand.get("short_name", "").strip()
        
    # 2. Word match
    cand = match_word(target_words, candidates)
    if cand is not None:
        return 'word_match', cand.get("s_sku", "").strip(), cand.get("short_name", "").strip()
        
    # 3. Match by split &
    cand = match_by_split_ampersand(target_lower, target_words, candidates)
    if cand is not None:
        return 'match_by_split_&', cand.get("s_sku", "").strip(), cand.get("short_name", "").strip()
        
    # 4. Partial match
    cand = match_partial(target_words, candidates)
    if cand is not None:
        return 'partial_match', cand.get("s_sku", "").strip(), cand.get("short_name", "").strip()
        
    return 'not_match', '', ''

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    file1_path = os.path.join(script_dir, "coleman_layout_report.csv")
    file2_path = os.path.join(script_dir, "..", "bundle-simple", "bundle-simple.csv")
    output_path = os.path.join(script_dir, "layout_item_mapping.csv")
    
    print(f"Reading file1: {file1_path}")
    print(f"Reading file2: {file2_path}")
    print(f"Writing output to: {output_path}")
    
    if not os.path.exists(file1_path):
        print(f"Error: {file1_path} not found.", file=sys.stderr)
        sys.exit(1)
    if not os.path.exists(file2_path):
        print(f"Error: {file2_path} not found.", file=sys.stderr)
        sys.exit(1)
        
    # Load file2 data and group by product_id
    file2_by_product_id = {}
    with open(file2_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            p_id = row.get("product_id", "").strip()
            file2_by_product_id.setdefault(p_id, []).append(row)
            
    # Load file1 data
    file1_rows = []
    with open(file1_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames
        for row in reader:
            file1_rows.append(row)
            
    # Step 1: Compute item_match, match_item_sku, and match_item_name for each row
    group_statuses = {}  # (product_sku, layout_sku) -> list of item_match values
    
    for row in file1_rows:
        product_id = row.get("product_id", "").strip()
        target_name = row.get("layout_itemShortName", "").strip()
        
        candidates = file2_by_product_id.get(product_id, [])
        
        item_match, match_item_sku, match_item_name = compute_item_match(target_name, candidates)
        row["item_match"] = item_match
        row["match_item_sku"] = match_item_sku
        row["match_item_name"] = match_item_name
        
        p_sku = row.get("product_sku", "")
        l_sku = row.get("layout_sku", "")
        group_key = (p_sku, l_sku)
        group_statuses.setdefault(group_key, []).append(item_match)
        
    # Step 2: Compute layout_item_match for each row based on group items
    for row in file1_rows:
        p_sku = row.get("product_sku", "")
        l_sku = row.get("layout_sku", "")
        group_key = (p_sku, l_sku)
        statuses = group_statuses.get(group_key, [])
        
        if any(s in ('partial_match', 'not_match') for s in statuses):
            row["layout_item_match"] = "No"
        else:
            row["layout_item_match"] = "Yes"
            
    # Step 3: Write out to output file
    new_fieldnames = list(fieldnames) + ["item_match", "layout_item_match", "match_item_name", "match_item_sku"]
    try:
        with open(output_path, "w", newline="", encoding="utf-8") as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=new_fieldnames)
            writer.writeheader()
            writer.writerows(file1_rows)
        print(f"Successfully wrote {len(file1_rows)} rows to {output_path}")
    except Exception as e:
        print(f"Error writing to output CSV: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
