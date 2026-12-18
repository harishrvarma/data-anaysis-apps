import csv
import re
import os
import sys
import xlsxwriter

# Target columns to match against Product Name
TARGET_COLUMNS = [
    "Brand",
    "Collection",
    "Bed Size",
    "Bed Type",
    "Product Type",
    "Chair Type",
    "Color",
    "Style",
    "Set Of",
    "Fireplace Option",
    "Material",
    "Reclining Type",
    "Rug Size",
    "Table Base Style",
    "Table Top Shape",
    "Mattress Size",
    "Mattress Thickness",
    "Mattress Top"
]

# Common prepositions / conjunctions / connectors
SUPPORT_KEYWORDS = {
    "in", "with", "and", "for", "of", "by", "to", "on", "at", 
    "from", "the", "a", "an", "or", "without", "via", "plus", 
    "including", "includes"
}

def split_and_trim_words(text):
    """
    Splits text by spaces, slashes (/), hyphens (-), commas, and other punctuation.
    Trims each token and returns a list of non-empty words.
    """
    if not text:
        return []
    raw_tokens = re.split(r'[\s\/\-,;:\(\)\[\]{}"]+', text)
    cleaned = [t.strip('.,;:!?\'"') for t in raw_tokens]
    return [t for t in cleaned if t]

def get_word_variants(word):
    """
    Returns a set containing the lowercased word and its singular/plural variants.
    """
    w = word.lower()
    variants = {w}
    if len(w) <= 2:
        return variants

    # Singularization rules
    if w.endswith("ies") and len(w) > 4:
        variants.add(w[:-3] + "y")
    elif w.endswith("ves") and len(w) > 4:
        variants.add(w[:-3] + "f")
        variants.add(w[:-3] + "fe")
    elif w.endswith("es") and len(w) > 4:
        variants.add(w[:-2])
        variants.add(w[:-1])
    elif w.endswith("s") and not w.endswith("ss"):
        variants.add(w[:-1])

    # Pluralization rules
    if w.endswith("y") and len(w) > 3:
        variants.add(w[:-1] + "ies")
    elif w.endswith("f") and len(w) > 3:
        variants.add(w[:-1] + "ves")
    elif w.endswith("fe") and len(w) > 4:
        variants.add(w[:-2] + "ves")
    elif w.endswith(("s", "x", "z", "ch", "sh")):
        variants.add(w + "es")
    else:
        variants.add(w + "s")

    return variants

def process_items(input_file, output_file):
    print(f"Reading {input_file}...")
    if not os.path.exists(input_file):
        print(f"Error: Input file '{input_file}' not found.")
        sys.exit(1)

    # Create XLSX workbook with low memory streaming
    workbook = xlsxwriter.Workbook(output_file, {'constant_memory': True})
    worksheet = workbook.add_worksheet("Report")

    # 1 row locked (freeze top header row)
    worksheet.freeze_panes(1, 0)

    # Row height set to 1.5x standard height (1.5 * 15pt = 22.5pt)
    worksheet.set_default_row(22.5)

    # Header Format (Light blue, bold, no border)
    header_format = workbook.add_format({
        'bold': True,
        'bg_color': '#BDD7EE',  # Light Blue color
        'border': 0,
        'valign': 'vcenter',
        'align': 'left'
    })

    # Standard Cell Format
    cell_format = workbook.add_format({
        'border': 0,
        'valign': 'vcenter'
    })

    # Matched Column Cell Format (Light Yellow highlight)
    matched_cell_format = workbook.add_format({
        'border': 0,
        'valign': 'vcenter',
        'bg_color': '#FFF2CC'  # Light Yellow Highlight
    })

    with open(input_file, mode='r', encoding='utf-8', errors='replace') as infile:
        reader = csv.DictReader(infile)
        fieldnames = list(reader.fieldnames)
        
        matched_col = "Matched keywords"
        support_col = "Support keywords"
        not_matched_col = "Not Matched Keywords"
        
        new_fieldnames = list(fieldnames)
        if matched_col not in new_fieldnames:
            new_fieldnames.append(matched_col)
        if support_col not in new_fieldnames:
            new_fieldnames.append(support_col)
        if not_matched_col not in new_fieldnames:
            new_fieldnames.append(not_matched_col)

        # Write Light Blue Header Row
        worksheet.write_row(0, 0, new_fieldnames, header_format)

        row_idx = 1
        for row in reader:
            product_name = row.get("Product Name", "") or ""
            product_tokens = split_and_trim_words(product_name)

            # Collect product name word variants (excluding support keywords)
            product_word_variants = set()
            for token in product_tokens:
                if token.lower() not in SUPPORT_KEYWORDS:
                    product_word_variants.update(get_word_variants(token))

            # Check target columns and track which columns matched
            matched_columns = set()
            target_words_set = set()

            for col in TARGET_COLUMNS:
                val = row.get(col, "") or ""
                if val:
                    col_words = split_and_trim_words(val)
                    col_has_match = False
                    for w in col_words:
                        w_variants = get_word_variants(w)
                        target_words_set.update(w_variants)
                        if any(v in product_word_variants for v in w_variants):
                            col_has_match = True
                    if col_has_match:
                        matched_columns.add(col)

            # Classify Product Name tokens into Matched, Support, Not Matched
            matched_keywords = []
            support_keywords = []
            not_matched_keywords = []

            for token in product_tokens:
                token_lower = token.lower()
                token_variants = get_word_variants(token)
                
                if token_lower in SUPPORT_KEYWORDS:
                    support_keywords.append(token)
                elif any(v in target_words_set for v in token_variants):
                    matched_keywords.append(token)
                else:
                    not_matched_keywords.append(token)

            row[matched_col] = " | ".join(matched_keywords)
            row[support_col] = " | ".join(support_keywords)
            row[not_matched_col] = " | ".join(not_matched_keywords)

            # Write row cells (highlighting matched target columns in Light Yellow)
            for col_idx, field in enumerate(new_fieldnames):
                cell_value = row.get(field, "") or ""
                if field in matched_columns:
                    worksheet.write(row_idx, col_idx, cell_value, matched_cell_format)
                else:
                    worksheet.write(row_idx, col_idx, cell_value, cell_format)

            row_idx += 1
            if (row_idx - 1) % 25000 == 0:
                print(f"Processed {row_idx - 1} rows...")

    workbook.close()
    print(f"Successfully finished processing {row_idx - 1} rows.")
    print(f"Output report generated at: {output_file}")

if __name__ == "__main__":
    base_dir = os.path.dirname(os.path.abspath(__file__))
    input_path = os.path.join(base_dir, "items.csv")
    output_path = os.path.join(base_dir, "report.xlsx")
    process_items(input_path, output_path)
