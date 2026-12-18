import pandas as pd
import glob
import re
import os

def load_brand_data():
    return pd.read_csv("input/brand_data.csv").rename(columns={"brand_prefix": "brand"}).set_index("brand")

def load_mfr_files(brand_lookup):
    dfs = []
    for f in glob.glob("input/mfr-files/*.csv"):
        brand_name = re.sub(r"-\d{6}-.*$", "", os.path.basename(f))
        df = pd.read_csv(f)
        if brand_name in brand_lookup.index:
            df["brand"] = brand_name
            df["brand_id"] = brand_lookup.loc[brand_name, "brand_id"]
            df["mfg_id"] = brand_lookup.loc[brand_name, "mfg_id"]
        dfs.append(df)
    return pd.concat(dfs, ignore_index=True)

def clean_output():
    if os.path.exists("output/all_mfr.csv"):
        os.remove("output/all_mfr.csv")

def save_combined_data(all_mfr):
    all_mfr.to_csv("output/all_mfr.csv", index=False)
    print(f"Done. {len(all_mfr)} rows written to output/all_mfr.csv")

def main():
    clean_output()
    brand_lookup = load_brand_data()
    all_mfr = load_mfr_files(brand_lookup)
    save_combined_data(all_mfr)

if __name__ == "__main__":
    main()
