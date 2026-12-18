import re
import pandas as pd
import numpy as np
import torch
from pathlib import Path
from rapidfuzz import fuzz, process

class UnionFind:
    def __init__(self, items: list):
        self.parent = {x: x for x in items}

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, x, y):
        rx = self.find(x)
        ry = self.find(y)
        if rx != ry:
            self.parent[rx] = ry


def save_dataframe_to_csv(df: pd.DataFrame, path: Path, **kwargs):
    try:
        df.to_csv(path, **kwargs)
    except PermissionError as e:
        print(f"\n[ERROR] Permission denied when writing to: {path}")
        print("Please close the file if it is open in Microsoft Excel or another program, then run again.\n")
        raise e


# Inputs (from Step 3)
INPUT_FILE = Path(__file__).parent / "output" / "step_3" / "cao_step_3.csv"
INPUT_ATTR_3 = Path(__file__).parent / "output" / "step_3" / "attribute-3.csv"

# Outputs (for Step 4)
OUTPUT_FILE_ATTR_4 = Path(__file__).parent / "output" / "step_4" / "attribute-4.csv"
OUTPUT_FILE_CAO_STEP_4 = Path(__file__).parent / "output" / "step_4" / "cao_step_4.csv"


def get_polarity(text: str) -> str:
    text_lower = text.lower()
    words = set(re.findall(r'\b\w+\b', text_lower))
    negations = {"no", "not", "without", "none", "never", "false", "unneeded", "unnecessary", "non"}
    if any(neg in words for neg in negations):
        return "negative"
    return "positive"


def clean_option_for_similarity(text: str) -> str:
    # 1. Lowercase and strip
    text_lower = str(text).lower().strip()
    
    # 2. Remove parentheses and their contents
    text_lower = re.sub(r'\(.*?\)', '', text_lower).strip()
    
    # 3. Clean trailing colons/dashes
    text_lower = re.sub(r'[:\-]+$', '', text_lower).strip()
    
    # 4. Remove redundant suffixes/prefixes
    redundant_words = {
        "finish", "finishes", "finished",
        "color", "colour", "colors", "colours",
        "paint", "painted", "painting",
        "stain", "stained", "staining",
        "coat", "coating", "coated",
        "effect", "effects",
        "look", "looks",
        "veneer", "veneered",
        "plated", "plating",
        "brushed", "polished",
        "glaze", "glazed",
        "contrasting", "contrasted"
    }
    
    words = text_lower.split()
    if not words:
        return ""
        
    # Strip suffixes
    while words and re.sub(r'[^\w]', '', words[-1].lower()) in redundant_words:
        words.pop()
        
    # Strip prefixes
    while words and re.sub(r'[^\w]', '', words[0].lower()) in redundant_words:
        words.pop(0)
        
    cleaned = " ".join(words).strip()
    
    # Strip non-alphanumeric characters except spaces
    cleaned = re.sub(r'[^\w\s]', '', cleaned).strip()
    return cleaned


def merge_similar_options(df: pd.DataFrame) -> pd.DataFrame:
    print("Collecting candidate option pairs globally at the attribute level...")
    # Calculate global frequency counts for options under each attribute
    opt_counts = df.groupby(["attribute", "option"])["option_product_count"].sum().to_dict()
    
    unique_attributes = df["attribute"].dropna().astype(str).str.strip().unique().tolist()
    
    pairs_to_score = []
    direct_matches = []  # List of tuples: (attribute, opt1, opt2)
    
    for attr in unique_attributes:
        # Get all unique options for this attribute across all categories
        unique_opts = df[df["attribute"] == attr]["option"].dropna().astype(str).str.strip().unique().tolist()
        unique_opts = [o for o in unique_opts if o != "" and o.lower() != "nan"]
        if len(unique_opts) < 2:
            continue
            
        # Prioritize options by their global count
        unique_opts = sorted(unique_opts, key=lambda x: (-opt_counts.get((attr, x), 0), len(x), x))
        
        # Pre-clean option strings for rapidfuzz
        clean_opts_list = [clean_option_for_similarity(o) for o in unique_opts]
        
        # Compute pairwise fuzzy similarity matrix using multi-threaded C++ backend (extremely fast)
        scores = process.cdist(clean_opts_list, clean_opts_list, scorer=fuzz.token_sort_ratio)
        
        # Extract matches
        rows, cols = np.where(scores >= 75)
        for r, c in zip(rows, cols):
            if r < c:
                opt1, opt2 = unique_opts[r], unique_opts[c]
                if get_polarity(opt1) != get_polarity(opt2):
                    continue
                ratio = scores[r][c]
                if ratio >= 90:
                    direct_matches.append((attr, opt1, opt2))
                else:
                    # Score with Cross-Encoder for semantic synonyms (ratio between 75 and 90)
                    # BUT only if the attribute has <= 1000 options to prevent massive batching!
                    if len(unique_opts) <= 1000:
                        pairs_to_score.append(((attr, opt1, opt2), (opt1, opt2)))

    cross_matches = []
    if pairs_to_score:
        print(f"Embedding and scoring {len(pairs_to_score)} option pairs using Cross-Encoder...")
        from sentence_transformers import CrossEncoder
        
        device = "cuda" if torch.cuda.is_available() else "cpu"
        cross_model = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2", device=device)
        
        raw_pairs = [p[1] for p in pairs_to_score]
        scores = cross_model.predict(raw_pairs, batch_size=256, show_progress_bar=True).tolist()
        
        for idx, score in enumerate(scores):
            if score >= 5.5:
                meta = pairs_to_score[idx][0]  # (attr, opt1, opt2)
                cross_matches.append(meta)

    # Combine matches
    all_matches = direct_matches + cross_matches
    print(f"Total matched pairs (Fuzzy + Cross-Encoder): {len(all_matches)}")
    
    # Organize matches by attribute
    matches_by_attribute = {}
    for attr, opt1, opt2 in all_matches:
        matches_by_attribute.setdefault(attr, []).append((opt1, opt2))
        
    # Map options to canonical representation globally
    option_mapping = {} # Key: (attribute, option) -> canonical_option
    
    for attr in unique_attributes:
        unique_opts = df[df["attribute"] == attr]["option"].dropna().astype(str).str.strip().unique().tolist()
        unique_opts = [o for o in unique_opts if o != "" and o.lower() != "nan"]
        if len(unique_opts) < 2:
            continue
            
        uf = UnionFind(unique_opts)
        attr_matches = matches_by_attribute.get(attr, [])
        for opt1, opt2 in attr_matches:
            uf.union(opt1, opt2)
            
        # Group options by their root
        clusters = {}
        for opt in unique_opts:
            root = uf.find(opt)
            clusters.setdefault(root, []).append(opt)
            
        # Determine canonical name for each cluster (the one with highest count)
        for root, members in clusters.items():
            canonical = sorted(members, key=lambda x: (-opt_counts.get((attr, x), 0), len(x), x))[0]
            for m in members:
                if m != canonical:
                    option_mapping[(attr, m)] = canonical

    print(f"Mapped {len(option_mapping)} option/attribute combinations globally to canonical forms.")
    
    # Apply mapping globally
    def map_option(row):
        attr = row["attribute"]
        opt = str(row["option"]).strip()
        return option_mapping.get((attr, opt), row["option"])
        
    df_copy = df.copy()
    df_copy["option"] = df_copy.apply(map_option, axis=1)
    
    # Group and aggregate option counts
    print("Re-aggregating option product counts and recomputing metrics...")
    grouped = df_copy.groupby(["category", "attribute", "option"]).agg({
        "option_product_count": "sum",
        "category_product_count": "first"
    }).reset_index()
    
    # Re-calculate attribute_product_count for each (category, attribute) group
    attr_counts = grouped.groupby(["category", "attribute"])["option_product_count"].sum().to_dict()
    grouped["attribute_product_count"] = grouped.apply(lambda r: attr_counts.get((r["category"], r["attribute"]), r["option_product_count"]), axis=1)
    
    # Recompute option_share and option_percentile
    grouped["option_share"] = (grouped["option_product_count"] / grouped["attribute_product_count"] * 100).round(2)
    grouped["option_percentile"] = (
        grouped.groupby(["category", "attribute"])["option_product_count"]
        .rank(method="min", pct=True) * 100
    ).round(2)
    
    # Sort for predictability
    grouped = grouped.sort_values(by=["category", "attribute", "option_percentile", "option"], ascending=[True, True, False, True])
    
    final_cols = [
        "category", "attribute", "option", 
        "category_product_count", "attribute_product_count", "option_product_count", 
        "option_percentile", "option_share"
    ]
    grouped = grouped[final_cols]
    return grouped


def main():
    OUTPUT_FILE_ATTR_4.parent.mkdir(parents=True, exist_ok=True)
    if not INPUT_ATTR_3.exists():
        print(f"[ERROR] Step 3 output ({INPUT_ATTR_3.name}) not found. Please run step 3 first.")
        return
    if not INPUT_FILE.exists():
        print(f"[ERROR] Step 3 output ({INPUT_FILE.name}) not found. Please run step 3 first.")
        return
        
    print("Running Step 4...")
    df_cao = pd.read_csv(INPUT_FILE)
    df_attr3 = pd.read_csv(INPUT_ATTR_3)
    
    # Perform option deduplication globally
    df_cao_dedup = merge_similar_options(df_cao)
    
    # Save the deduplicated CAO file
    save_dataframe_to_csv(df_cao_dedup, OUTPUT_FILE_CAO_STEP_4, index=False)
    print(f"Created cao_step_4.csv with {len(df_cao_dedup)} rows (was {len(df_cao)} rows before option deduplication).")
    
    # Recalculate single_option and move_on_attribute for attribute-4.csv
    print("Recalculating unique option counts for attributes...")
    exploded = df_cao_dedup.copy()
    exploded["option"] = exploded["option"].astype(str).str.strip()
    exploded = exploded[exploded["option"].notna() & (exploded["option"] != "") & (exploded["option"].str.lower() != "nan")]
    
    # Identify active canonical attributes from Step 3
    active_canonicals = df_attr3["move_on_attribute"].dropna().astype(str).str.strip().unique()
    active_canonicals = [c for c in active_canonicals if c != ""]
    
    # Calculate decisions for active canonical attributes
    canonical_decisions = {}
    for attr in active_canonicals:
        opts = exploded[exploded["attribute"] == attr]["option"].unique()
        opts = [o for o in opts if o and str(o).lower() != "nan"]
        if len(opts) == 1:
            canonical_decisions[attr] = (attr, "Yes", "Active: Retained for final report")
        else:
            canonical_decisions[attr] = (attr, "No", "Active: Retained for final report")
            
    # Update df_attr3 rows
    print("Generating standardized attribute-4.csv...")
    attr4_records = []
    for _, row in df_attr3.iterrows():
        attr_name = str(row["attribute"])
        single_opt = str(row["single_option"])
        orig_move_on = str(row["move_on_attribute"]).strip() if pd.notna(row["move_on_attribute"]) else ""
        
        if not orig_move_on:
            attr4_records.append({
                "attribute": attr_name,
                "single_option": single_opt,
                "status_reason": row["status_reason"],
                "move_on_attribute": ""
            })
            continue
            
        new_move_on, single_val, reason = canonical_decisions.get(orig_move_on, ("", "No", "Dropped: Unknown"))
        if not new_move_on:
            # Dropped/ignored in this step (due to single option after deduplication)
            if attr_name == orig_move_on:
                status_reason = reason
            else:
                status_reason = f"{row['status_reason']} (Representative dropped: {reason})"
            attr4_records.append({
                "attribute": attr_name,
                "single_option": single_val,
                "status_reason": status_reason,
                "move_on_attribute": ""
            })
        else:
            # Still active
            attr4_records.append({
                "attribute": attr_name,
                "single_option": single_val,
                "status_reason": row["status_reason"],
                "move_on_attribute": orig_move_on
            })
            
    attr4_df = pd.DataFrame(attr4_records)
    save_dataframe_to_csv(attr4_df, OUTPUT_FILE_ATTR_4, index=False)
    print(f"Created attribute-4.csv with {len(attr4_df)} entries.")
    print("Step 4 Finished.")


if __name__ == "__main__":
    main()
