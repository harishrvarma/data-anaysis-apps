import pandas as pd
import os
from dimension_cleaner import extract_dimension

def load_all_mfr():
    return pd.read_csv("output/all_mfr.csv")

def load_matched_data():
    return pd.read_csv("input/mfritem-product.csv", usecols=["brand_id", "identifier", "system_web_id", "system_product_id"])

def add_system_ids(all_mfr, matched):
    return all_mfr.merge(matched, on=["brand_id", "identifier"], how="left")

def add_dimension_count(all_mfr):
    def dim_count(row):
        return sum(1 for v in [row["height"], row["width"], row["depth"]] if extract_dimension(v) is not None)
    all_mfr["count"] = all_mfr.apply(dim_count, axis=1)
    return all_mfr.sort_values("count", ascending=False)

def load_live_data():
    brand_data = pd.read_csv("input/brand_data.csv", usecols=["brand_name", "brand_id", "mfg_id"]).rename(columns={"brand_name": "brand"})
    live = pd.read_csv("input/product_export.csv", usecols=["entity_id", "sku", "brand", "height", "width", "depth", "visibility", "mpn", "part_number", "type_id"], low_memory=False)
    live = live[live["type_id"] == "simple"].drop(columns=["type_id"])
    return live.merge(brand_data, on="brand", how="left")

def merge_dimensions(live, mfr_valid):
    merged = live.merge(mfr_valid[["brand_id", "system_product_id", "system_web_id", "identifier", "height", "width", "depth"]],
                        left_on=["brand_id", "entity_id"], right_on=["brand_id", "system_product_id"],
                        how="left", suffixes=("", "_m"))

    unmatched_entity_ids = merged.loc[merged["system_product_id"].isna(), "entity_id"].unique()
    if len(unmatched_entity_ids) > 0:
        live_unmatched = live[live["entity_id"].isin(unmatched_entity_ids)]
        fallback = live_unmatched.merge(
            mfr_valid[["mfg_id", "system_product_id", "system_web_id", "identifier", "height", "width", "depth"]],
            left_on=["mfg_id", "entity_id"], right_on=["mfg_id", "system_product_id"],
            how="left", suffixes=("", "_m"))
        merged = pd.concat([merged[merged["system_product_id"].notna()], fallback], ignore_index=True)

    return merged

def create_dimension_compare(merged):
    return merged.rename(columns={"system_web_id": "web_id", "height_m": "m_height", "width_m": "m_width", "depth_m": "m_depth"})[
        ["sku", "mpn", "part_number", "identifier", "visibility", "brand", "web_id", "mfg_id", "height", "m_height", "width", "m_width", "depth", "m_depth"]
    ]

def clean_output():
    for f in ["output/all_mfr_with_mapping.csv", "output/product_export.csv", "output/dimension_compare.csv"]:
        if os.path.exists(f):
            os.remove(f)

def main():
    clean_output()

    all_mfr = load_all_mfr()
    matched = load_matched_data()
    all_mfr = add_system_ids(all_mfr, matched)
    all_mfr = add_dimension_count(all_mfr)
    all_mfr.to_csv("output/all_mfr_with_mapping.csv", index=False)
    print(f"Added output/all_mfr_with_mapping.csv with system_product_id & system_web_id. {len(all_mfr)} rows.")

    live = load_live_data()
    live.to_csv("output/product_export.csv", index=False)
    print(f"Created output/product_export.csv with brand_id and mfg_id. {len(live)} rows.")

    mfr_valid = all_mfr.dropna(subset=["system_product_id"])
    merged = merge_dimensions(live, mfr_valid)
    dimension_compare = create_dimension_compare(merged)
    dimension_compare.to_csv("output/dimension_compare.csv", index=False)
    print(f"Done. {len(dimension_compare)} rows written to output/dimension_compare.csv")

if __name__ == "__main__":
    main()
