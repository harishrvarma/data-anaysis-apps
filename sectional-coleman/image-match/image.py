import os
import json
import csv
import re

def get_base_filename(filename, duplicate_pattern):
    name, ext = os.path.splitext(filename)
    match = duplicate_pattern.search(name)
    if match:
        # Strip the duplicate suffix from the name
        base_name = name[:match.start()]
        return base_name + ext
    return filename

def main():
    # Set directories relative to this script
    script_dir = os.path.dirname(os.path.abspath(__file__))
    input_dir = os.path.abspath(os.path.join(script_dir, "..", "colleman-live"))
    output_file = os.path.join(script_dir, "coleman-image.csv")
    
    print(f"Input directory: {input_dir}")
    print(f"Output CSV: {output_file}")
    
    if not os.path.exists(input_dir):
        print(f"Error: Input directory does not exist: {input_dir}")
        return

    # Find all JSON files
    json_files = [f for f in os.listdir(input_dir) if f.endswith(".json")]
    print(f"Found {len(json_files)} JSON files to process.")
    
    # Regex to identify duplicate image pattern (e.g. _1, _2, _3, _1_1 at the end of the filename base)
    duplicate_pattern = re.compile(r'_\d{1,2}(?:_\d{1,2})*$')
    
    seen_product_ids = set()
    rows = []
    
    for filename in json_files:
        filepath = os.path.join(input_dir, filename)
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            print(f"Error reading {filename}: {e}")
            continue
            
        product_info = data.get("productInfo")
        if not isinstance(product_info, dict):
            continue
            
        product_id = product_info.get("ProductId")
        if product_id is None:
            continue
            
        # Ensure if productInfo > ProductId is already considered, ignore the json file
        product_id_str = str(product_id).strip()
        if not product_id_str:
            continue
            
        if product_id_str in seen_product_ids:
            continue
        seen_product_ids.add(product_id_str)
        
        # Get brand
        manufacturer = product_info.get("manufacturer")
        brand = ""
        if isinstance(manufacturer, dict):
            brand = manufacturer.get("title", "")
        brand = str(brand).strip()
        
        # Get gallery image names
        gallery = data.get("gallery")
        image_names = []
        if isinstance(gallery, list):
            for item in gallery:
                if isinstance(item, dict):
                    image_name = item.get("imageName")
                    if image_name:
                        # Ensure we collect only the file name (basename)
                        file_name = os.path.basename(image_name).strip()
                        if file_name:
                            image_names.append(file_name)
                            
        image_count = len(image_names)
        
        # Append rows (without duplicate logic first)
        if image_count == 0:
            rows.append({
                "json_file_name": filename,
                "brand": brand,
                "product_id": product_id_str,
                "image": "",
                "image_count": 0,
                "duplicate_image": "No",
                "duplicate_index": ""
            })
        else:
            for img in image_names:
                rows.append({
                    "json_file_name": filename,
                    "brand": brand,
                    "product_id": product_id_str,
                    "image": img,
                    "image_count": image_count,
                    "duplicate_image": "No",
                    "duplicate_index": ""
                })

    # Single pass to set index, detect duplicate status and map duplicate_index based on prior occurrence
    seen_base_images = {}
    for idx, row in enumerate(rows, start=1):
        row["index"] = idx
        if not row["image"]:
            continue
            
        base_filename = get_base_filename(row["image"], duplicate_pattern)
        if base_filename in seen_base_images:
            # We have seen this base image family prior!
            row["duplicate_image"] = "Yes"
            row["duplicate_index"] = seen_base_images[base_filename]
        else:
            # First time seeing this image family
            row["duplicate_image"] = "No"
            row["duplicate_index"] = ""
            seen_base_images[base_filename] = idx

    # Write to CSV
    fieldnames = ["index", "json_file_name", "brand", "product_id", "image", "image_count", "duplicate_image", "duplicate_index"]
    try:
        with open(output_file, "w", encoding="utf-8", newline="") as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        print(f"Successfully processed {len(seen_product_ids)} unique products and wrote {len(rows)} rows to {output_file}.")
    except Exception as e:
        print(f"Error writing to output CSV: {e}")

if __name__ == "__main__":
    main()
