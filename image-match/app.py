import os
import time
import torch
import clip
import pandas as pd
from PIL import Image
from tabulate import tabulate
from openpyxl import Workbook
from openpyxl.styles import PatternFill, Font
from openpyxl.utils import get_column_letter

# -------------------------------
# Load CLIP Model
# -------------------------------
model, preprocess = clip.load("ViT-B/32")

# -------------------------------
# Embedding Function
# -------------------------------
def get_image_dimension(image_path):
    with Image.open(image_path) as img:
        w, h = img.size
    return f"{w}x{h}"

def get_file_size(image_path):
    size = os.path.getsize(image_path)
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.2f} MB"
    return f"{size / 1024:.2f} KB"

def get_embedding(image_path):
    image = preprocess(Image.open(image_path)).unsqueeze(0)

    with torch.no_grad():
        emb = model.encode_image(image)

    return emb / emb.norm(dim=-1, keepdim=True)

# -------------------------------
# Load Mapping CSV
# -------------------------------
df = pd.read_csv("mapping.csv")

# -------------------------------
# Cache embeddings (IMPORTANT)
# -------------------------------
embedding_cache = {}

def get_cached_embedding(path):
    if path not in embedding_cache:
        embedding_cache[path] = get_embedding(path)
    return embedding_cache[path]

# -------------------------------
# Process Grouped Matching
# -------------------------------
results = []

grouped = df.groupby("id")

for my_id, group in grouped:
    my_name = group.iloc[0]["name"]
    my_image = group.iloc[0]["image"]

    if not os.path.exists(my_image):
        continue

    my_emb = get_cached_embedding(my_image)

    for _, row in group.iterrows():
        comp_image = row["comp_image"]

        if not os.path.exists(comp_image):
            continue

        t_start = time.time()
        comp_emb = get_cached_embedding(comp_image)
        score = torch.cosine_similarity(my_emb, comp_emb).item()
        elapsed = round(time.time() - t_start, 4)

        results.append({
            "id": my_id,
            "comp_id": row["comp_id"],
            "image_dimension": get_image_dimension(my_image),
            "image_size": get_file_size(my_image),
            "comp_image_dimension": get_image_dimension(comp_image),
            "comp_image_size": get_file_size(comp_image),
            "similarity": round(score, 4),
            "analyzed_time": elapsed
        })

# -------------------------------
# Merge similarity back to original df & sort
# -------------------------------
results_df = pd.DataFrame(results)
final_df = df.merge(results_df, on=["id", "comp_id"], how="left")
final_df = final_df.sort_values(by=["id", "similarity"], ascending=[True, False]).reset_index(drop=True)

final_output = final_df.to_dict("records")

# -------------------------------
# Summary
# -------------------------------
total_items = final_df["id"].nunique()
total_rows = len(final_df)
total_time = round(final_df["analyzed_time"].sum(), 4)

comp_count = final_df.groupby("id")["comp_id"].count().rename("competitor_items")
top_matches = final_df.sort_values("similarity", ascending=False).drop_duplicates("id").copy()
top_matches = top_matches.merge(comp_count, on="id", how="left")
strong = (top_matches["similarity"] >= 0.85).sum()
weak = (top_matches["similarity"] < 0.85).sum()

print(f"\nSummary:")
print(f"  Total Items          : {total_items}")
print(f"  Total Rows Processed : {total_rows}")
print(f"  Total Time Consumed  : {total_time}s")
print(f"  Strong Matched Items : {strong} (similarity >= 85%)")
print(f"  Weak Matched Items   : {weak} (similarity < 85%)")

# -------------------------------
# Display
# -------------------------------
print("\nTop 10 Best Match Results:\n")
display_cols = ["id", "name", "comp_id", "comp_name", "similarity", "analyzed_time"]
print(tabulate(top_matches[display_cols].head(10).to_dict("records"), headers="keys", tablefmt="grid"))

# -------------------------------
# Export to XLSX
# -------------------------------
output_file = "output.xlsx"
if os.path.exists(output_file):
    try:
        os.remove(output_file)
    except PermissionError:
        print(f"Error: '{output_file}' is open in another process. Please close it and retry.")
        exit(1)

wb = Workbook()

# --- SUMMARY sheet ---
ws_summary = wb.active
ws_summary.title = "SUMMARY"
summary_data = [
    ("Total Items", total_items),
    ("Total Rows Processed", total_rows),
    ("Total Time Consumed", f"{total_time}s"),
    ("Strong Matched Items (similarity >= 85%)", strong),
    ("Weak Matched Items (similarity < 85%)", weak),
]
header_fill = PatternFill(fill_type="solid", fgColor="ADD8E6")
bold_font = Font(bold=True)
for col, heading in enumerate(["METRIC", "VALUE"], start=1):
    cell = ws_summary.cell(row=1, column=col, value=heading)
    cell.fill = header_fill
    cell.font = bold_font
for r, (metric, value) in enumerate(summary_data, start=2):
    ws_summary.cell(row=r, column=1, value=metric)
    ws_summary.cell(row=r, column=2, value=value)

# --- DATA sheet ---
ws_data = wb.create_sheet(title="DATA")
cols = list(final_df.columns)
for col, header in enumerate(cols, start=1):
    cell = ws_data.cell(row=1, column=col, value=header.upper())
    cell.fill = header_fill
    cell.font = bold_font
for r, record in enumerate(final_df.itertuples(index=False), start=2):
    for col, value in enumerate(record, start=1):
        ws_data.cell(row=r, column=col, value=value)

# --- BEST MATCH sheet ---
ws_best = wb.create_sheet(title="BEST MATCH")
best_cols = list(top_matches.columns)
for col, header in enumerate(best_cols, start=1):
    cell = ws_best.cell(row=1, column=col, value=header.upper())
    cell.fill = header_fill
    cell.font = bold_font
for r, record in enumerate(top_matches.itertuples(index=False), start=2):
    for col, value in enumerate(record, start=1):
        ws_best.cell(row=r, column=col, value=value)

wb.save(output_file)
print(f"\nResults saved to {output_file}")
