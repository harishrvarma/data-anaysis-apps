import os
import json
import csv
import glob
import sys
import re

def main():
    # Set up directories relative to the script location
    script_dir = os.path.dirname(os.path.abspath(__file__))
    input_dir = os.path.join(script_dir, "..", "colleman-live")

    # Output file path relative to the script directory
    output_file = os.path.join(script_dir, "coleman_layout_report.csv")

    print(f"Input directory resolved to: {input_dir}")
    print(f"Output file path: {output_file}")

    if not os.path.exists(input_dir):
        print(f"Error: Input directory '{input_dir}' does not exist.", file=sys.stderr)
        sys.exit(1)

    # Read all JSON files in the path
    pattern = os.path.join(input_dir, "*.json")
    json_files = glob.glob(pattern)
    print(f"Found {len(json_files)} JSON files to process.")

    rows = []
    seen_keys = set()

    for file_path in sorted(json_files):
        # Resolve path safely to avoid directory traversal
        abs_file_path = os.path.abspath(file_path)
        if not abs_file_path.startswith(os.path.abspath(input_dir)):
            print(f"Skipping potentially malicious path: {file_path}", file=sys.stderr)
            continue

        filename = os.path.basename(file_path)

        try:
            with open(abs_file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            print(f"Error parsing JSON from {filename}: {e}", file=sys.stderr)
            continue

        # Extract productInfo details
        product_info = data.get("productInfo", {})
        product_id = ""
        product_sku = ""
        product_url = ""
        brand = ""
        category = ""

        if isinstance(product_info, dict):
            # product_id: productInfo > ProductId
            id_val = product_info.get("ProductId")
            if id_val is not None:
                product_id = str(id_val).strip()

            # product_sku: productInfo > sku
            sku_val = product_info.get("sku")
            if sku_val is not None:
                product_sku = str(sku_val).strip()

            # product_url: productInfo > url
            url_val = product_info.get("url")
            if url_val is not None:
                product_url = str(url_val).strip()

            # brand: productInfo > manufacturer > title
            manufacturer = product_info.get("manufacturer", {})
            if isinstance(manufacturer, dict):
                title_val = manufacturer.get("title")
                if title_val is not None:
                    brand = str(title_val).strip()

            # category: productInfo > categories (take first from array) > title
            categories = product_info.get("categories", [])
            if isinstance(categories, list) and len(categories) > 0:
                first_cat = categories[0]
                if isinstance(first_cat, dict):
                    cat_title = first_cat.get("title")
                    if cat_title is not None:
                        category = str(cat_title).strip()

        # Extract Collection:
        # collection: accordion > productDetail > aboutCollection > name
        collection = ""
        accordion = data.get("accordion", {})
        if isinstance(accordion, dict):
            product_detail = accordion.get("productDetail", {})
            if isinstance(product_detail, dict):
                about_collection = product_detail.get("aboutCollection", {})
                if isinstance(about_collection, dict):
                    name_val = about_collection.get("name")
                    if name_val is not None:
                        collection = str(name_val).strip()

        # Extract Layout details:
        # layout_sku: productLayouts > simpleItems (new row for each non-empty array element) > sku
        # layout_name: productLayouts > simpleItems (new row for each non-empty array element) > itemShortName
        # layout_url: productLayouts > simpleItems (new row for each non-empty array element) > url
        product_layouts = data.get("productLayouts", {})
        simple_items = []
        if isinstance(product_layouts, dict):
            simple_items = product_layouts.get("simpleItems", [])

        if isinstance(simple_items, list) and len(simple_items) > 0:
            for item in simple_items:
                if isinstance(item, dict) and item:  # non-empty item dict
                    sku = item.get("sku", "")
                    item_name = item.get("itemShortName", "")
                    url = item.get("url", "")

                    layout_sku = str(sku).strip() if sku is not None else ""
                    layout_name = str(item_name).strip() if item_name is not None else ""
                    layout_url = str(url).strip() if url is not None else ""

                    # Split layout_itemShortName by comma, for each separated value we will have a different row
                    if layout_name:
                        parts = [p.strip() for p in layout_name.split(",") if p.strip()]
                    else:
                        parts = [""]

                    # Check for '&' only in the last part
                    if parts and parts[-1]:
                        last_part = parts[-1]
                        if '&' in last_part:
                            idx = last_part.rfind('&')
                            part1 = last_part[:idx].strip()
                            part2 = last_part[idx+1:].strip()
                            # Replace the last part with the two split parts
                            parts_to_process = parts[:-1]
                            if part1:
                                parts_to_process.append(part1)
                            if part2:
                                parts_to_process.append(part2)
                            parts = parts_to_process

                    for part in parts:
                        # Clean up "<number>-" prefix from the layout item name if present
                        part_cleaned = re.sub(r'^\d+-', '', part).strip()
                        
                        group_key = (product_id, layout_sku, part_cleaned)
                        if group_key not in seen_keys:
                            seen_keys.add(group_key)
                            rows.append({
                                "product_id": product_id,
                                "product_sku": product_sku,
                                "product_url": product_url,
                                "brand": brand,
                                "collection": collection,
                                "category": category,
                                "layout_sku": layout_sku,
                                "layout_name": layout_name,
                                "layout_url": layout_url,
                                "layout_itemShortName": part_cleaned
                            })

    # Save rows to CSV
    fieldnames = [
        "product_id", "product_sku", "product_url", "brand", 
        "collection", "category", "layout_sku", "layout_name", "layout_url", "layout_itemShortName"
    ]
    try:
        with open(output_file, "w", newline="", encoding="utf-8") as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        print(f"Successfully processed {len(json_files)} files.")
        print(f"Wrote {len(rows)} layout rows to {output_file}")
    except Exception as e:
        print(f"Error writing to output CSV file '{output_file}': {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
