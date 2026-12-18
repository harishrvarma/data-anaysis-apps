import sys
import os
sys.path.insert(0, os.path.abspath("sectional-coleman/image-part-find"))

import re
import urllib.parse
from layout import resolve_sequence_from_filename, get_matching_parts_for_key, load_mfr_parts

script_dir = "sectional-coleman/image-part-find"
mfr_path = os.path.join(script_dir, "mfr.csv")
mfr_parts = load_mfr_parts(mfr_path)

parts_list = mfr_parts.get(("catnapper", "mcpherson"), [])
unique_names = list(dict.fromkeys(p["name"] for p in parts_list))

print("McPherson parts in mfr.csv:")
for p in parts_list:
    print(f"  {p['name']} ({p['color']}) - Power: {p['power_option']}")

files = [
    ("261_mcpherson_3pc Sofa-LSF Chaise Dimensions REV.jpg", "/mcpherson - 261/mcpherson 3pc sofa : lsf chaise/"),
    ("261_mcpherson_3pc Sofa-RSF Chaise Dimensions REV.jpg", "/mcpherson - 261/mcpherson 3pc sofa : rsf chaise/")
]

for file_name, folder_path in files:
    url = f"https://www.dropbox.com/.../{file_name}"
    seq = resolve_sequence_from_filename(file_name, folder_path, url, "Catnapper")
    print(f"\nFile: {file_name}")
    print(f"  Resolved sequence: {seq}")
    if seq:
        for idx, key in enumerate(seq, 1):
            default_names = get_matching_parts_for_key(key, unique_names, False, file_name, folder_path)
            alt_names = get_matching_parts_for_key(key, unique_names, True, file_name, folder_path)
            
            default_names_in_color = [n for n in default_names if any(p["name"] == n and p["color"] == "Buff" for p in parts_list)]
            alt_names_in_color = [n for n in alt_names if any(p["name"] == n and p["color"] == "Buff" for p in parts_list) and n not in default_names_in_color]
            
            print(f"  Pos {idx} ({key}):")
            print(f"    Default names in Buff: {default_names_in_color}")
            print(f"    Alt names in Buff: {alt_names_in_color}")
