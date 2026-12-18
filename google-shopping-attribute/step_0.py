import pandas as pd
import re
from pathlib import Path

# Paths
INPUT_ORI = Path(__file__).parent / "input" / "cao-ori.csv"
OUTPUT_CAO = Path(__file__).parent / "output" / "step_0" / "cao.csv"

def normalize_option_text(text: str) -> str:
    # 1. Lowercase and strip spaces
    s = str(text).lower().strip()
    # 2. Replace special character separators (hyphens, underscores, slashes) with space
    s = re.sub(r'[-_/]+', ' ', s)
    # 3. Remove other non-alphanumeric punctuation (except spaces)
    s = re.sub(r'[^\w\s]', '', s)
    # 4. Normalize multiple spaces
    s = re.sub(r'\s+', ' ', s)
    s = s.strip()
    
    # 5. Singular/plural normalization using simple rules
    words = s.split()
    for i, w in enumerate(words):
        # Handle some common irregular plurals
        if w == "shelves":
            words[i] = "shelf"
        elif w == "feet":
            words[i] = "foot"
        elif w == "pcs" or w == "pieces":
            words[i] = "pc"
        # Standard plural patterns (ends in 's')
        elif w.endswith("s") and not w.endswith("ss") and len(w) > 3:
            if w.endswith("ies") and len(w) > 5:
                # accessories -> accessory
                words[i] = w[:-3] + "y"
            elif w.endswith("es") and len(w) > 4:
                # boxes -> box, glasses -> glass
                if any(w.endswith(x) for x in ["ches", "shes", "xes", "zes"]):
                    words[i] = w[:-2]
                else:
                    words[i] = w[:-1]
            else:
                words[i] = w[:-1]
                
    return " ".join(words)

def main():
    print("Reading cao-ori.csv...")
    df = pd.read_csv(INPUT_ORI)
    
    print("Normalizing options for grouping...")
    df['norm_option'] = df['option'].fillna("").astype(str).map(normalize_option_text)
    
    print("Finding the canonical display name for each group...")
    # Sort descending by count, then ascending by name as tie-breaker, then drop duplicates
    df_sorted = df.sort_values(by=['category', 'attribute', 'norm_option', 'option_product_count', 'option'], ascending=[True, True, True, False, True])
    canonical_names = df_sorted.drop_duplicates(subset=['category', 'attribute', 'norm_option'], keep='first')
    canonical_map = canonical_names.set_index(['category', 'attribute', 'norm_option'])['option'].to_dict()
    
    print("Grouping and summing product counts...")
    grouped = df.groupby(['category', 'attribute', 'norm_option']).agg({
        'option_product_count': 'sum',
        'category_product_count': 'first',
        'attribute_product_count': 'first'
    }).reset_index()
    
    grouped['option'] = grouped.apply(
        lambda r: canonical_map.get((r['category'], r['attribute'], r['norm_option']), r['norm_option']),
        axis=1
    )
    
    print("Calculating option percentiles, option share, and selection status...")
    grouped['option_percentile'] = (
        grouped.groupby(['category', 'attribute'])['option_product_count']
        .rank(method='min', pct=True) * 100
    ).round(2)
    
    # Option share = option_product_count / attribute_product_count * 100
    grouped['option_share'] = (grouped['option_product_count'] / grouped['attribute_product_count'] * 100).round(2)
    
    # Rearrange columns
    final_cols = [
        'category', 'attribute', 'option', 
        'category_product_count', 'attribute_product_count', 'option_product_count', 
        'option_percentile', 'option_share'
    ]
    grouped = grouped[final_cols]
    
    # Sort for predictability (category asc, attribute asc, option_percentile desc, option asc)
    grouped = grouped.sort_values(by=['category', 'attribute', 'option_percentile', 'option'], ascending=[True, True, False, True])
    
    print(f"Saving enriched dataset to {OUTPUT_CAO}...")
    OUTPUT_CAO.parent.mkdir(parents=True, exist_ok=True)
    grouped.to_csv(OUTPUT_CAO, index=False)
    print("Done!")
    
    # Display preview for category "Bar & Game/Bar Stools & Counter Stools"
    target_category = "Bar & Game/Bar Stools & Counter Stools"
    preview = grouped[grouped['category'] == target_category].head(30)
    print("\n--- Preview for Category: Bar & Game/Bar Stools & Counter Stools ---")
    print(preview.to_string(index=False))

if __name__ == "__main__":
    main()
