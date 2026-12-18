import csv
import json
import os
import time

def get_nested(d, path):
    for key in path:
        if isinstance(d, dict):
            d = d.get(key)
        else:
            return ""
    return d if d is not None else ""

def is_bundle_with_configurables(filename, data):
    """
    Checks if a product is a bundle and has product options in configurables.
    """
    is_bundle = filename.startswith("bundle-") or get_nested(data, ["productInfo", "type"]) == "bundle"
    if not is_bundle:
        return False
    
    configurables = data.get("configurables")
    if isinstance(configurables, list):
        for conf in configurables:
            if isinstance(conf, dict):
                options = conf.get("options")
                if isinstance(options, list) and len(options) > 0:
                    return True
    return False

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    
    # Define paths
    input_dir = os.path.abspath(os.path.join(script_dir, "..", "colleman-live"))
    output_file = os.path.join(script_dir, "bundle-simple.csv")
    
    print(f"Reading JSON files from: {input_dir}")
    print(f"Generating CSV report at: {output_file}")
    
    if not os.path.exists(input_dir):
        print(f"Error: Input directory does not exist: {input_dir}")
        return

    # Find all JSON files in the input directory
    json_files = [f for f in os.listdir(input_dir) if f.endswith(".json")]
    print(f"Found {len(json_files)} JSON files to process.")
    
    # CSV headers
    fieldnames = ["file_name", "product_id", "sku", "url", "brand", "collection", "category", "s_product_id", "s_name", "s_sku", "included", "short_name", "image_name"]
    
    start_time = time.time()
    processed_count = 0
    
    try:
        # First pass: collect all main product IDs
        main_product_ids = set()
        for filename in json_files:
            filepath = os.path.join(input_dir, filename)
            try:
                with open(filepath, mode="r", encoding="utf-8") as f:
                    data = json.load(f)
                if is_bundle_with_configurables(filename, data):
                    continue
                product_id = get_nested(data, ["productInfo", "ProductId"])
                if product_id:
                    main_product_ids.add(str(product_id))
            except Exception:
                pass

        with open(output_file, mode="w", encoding="utf-8", newline="") as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
            writer.writeheader()
            
            seen_product_ids = set()
            for filename in json_files:
                filepath = os.path.join(input_dir, filename)
                try:
                    with open(filepath, mode="r", encoding="utf-8") as f:
                        data = json.load(f)
                    
                    if is_bundle_with_configurables(filename, data):
                        continue
                    
                    product_id = get_nested(data, ["productInfo", "ProductId"])
                    if product_id:
                        product_id = str(product_id)
                        
                    sku = get_nested(data, ["productInfo", "sku"])
                    url = get_nested(data, ["productInfo", "url"])
                    brand = get_nested(data, ["accordion", "productDetail", "similarProducts", "manufacturer", "title"])
                    collection = get_nested(data, ["accordion", "productDetail", "similarProducts", "family", "name"])
                    category = get_nested(data, ["accordion", "productDetail", "similarProducts", "category", "name"])
                    
                    if not product_id or product_id not in seen_product_ids:
                        if product_id:
                            seen_product_ids.add(product_id)
                        
                        sub_items = []
                        
                        # Read setIncludes
                        set_includes = data.get("setIncludes")
                        if isinstance(set_includes, dict):
                            items = set_includes.get("items")
                            if isinstance(items, list):
                                for item in items:
                                    if isinstance(item, dict):
                                        sub_items.append((item, "Yes", False))
                                        # Read configurables under setIncludes
                                        configurables = item.get("configurables")
                                        if isinstance(configurables, list):
                                            for config in configurables:
                                                if isinstance(config, dict):
                                                    options = config.get("options")
                                                    if isinstance(options, list):
                                                        for option in options:
                                                            if isinstance(option, dict):
                                                                sub_items.append((option, "No", True))
                                        
                        # Read additionalItems
                        additional_items = data.get("additionalItems")
                        if isinstance(additional_items, dict):
                            items = additional_items.get("items")
                            if isinstance(items, list):
                                for item in items:
                                    if isinstance(item, dict):
                                        sub_items.append((item, "No", False))
                                        # Read configurables under additionalItems
                                        configurables = item.get("configurables")
                                        if isinstance(configurables, list):
                                            for config in configurables:
                                                if isinstance(config, dict):
                                                    options = config.get("options")
                                                    if isinstance(options, list):
                                                        for option in options:
                                                            if isinstance(option, dict):
                                                                sub_items.append((option, "No", True))
                                        
                        if not sub_items:
                            writer.writerow({
                                "file_name": filename,
                                "product_id": product_id if product_id else "",
                                "sku": sku,
                                "url": url,
                                "brand": brand,
                                "collection": collection,
                                "category": category,
                                "s_product_id": "",
                                "s_name": "",
                                "s_sku": "",
                                "included": "",
                                "image_name": "",
                                "short_name": ""
                            })
                        else:
                            for item, is_included, is_option in sub_items:
                                if is_option:
                                    s_name = item.get("selectionName", "")
                                else:
                                    s_name = item.get("title", "")
                                    
                                s_sku = item.get("sku", "")
                                s_product_id = item.get("productId", "")
                                image_name = item.get("imageName") if item.get("imageName") is not None else ""
                                
                                short_name = item.get("itemShortName", "")
                                if short_name is not None:
                                    short_name = str(short_name).strip()
                                else:
                                    short_name = ""
                                    
                                if not is_option and is_included == "Yes" and not short_name:
                                    if collection:
                                        col_lower = collection.lower()
                                        s_name_lower = s_name.lower()
                                        idx = s_name_lower.find(col_lower)
                                        if idx != -1:
                                            short_name = s_name[:idx] + s_name[idx + len(collection):]
                                        else:
                                            short_name = s_name
                                    else:
                                        short_name = s_name
                                    short_name = " ".join(short_name.strip().split())
                                    
                                writer.writerow({
                                    "file_name": filename,
                                    "product_id": product_id if product_id else "",
                                    "sku": sku,
                                    "url": url,
                                    "brand": brand,
                                    "collection": collection,
                                    "category": category,
                                    "s_product_id": s_product_id,
                                    "s_name": s_name,
                                    "s_sku": s_sku,
                                    "included": is_included,
                                    "image_name": image_name,
                                    "short_name": short_name
                                })
                                
                    # Now process root-level configurables (for simple & bundle products)
                    configurables = data.get("configurables")
                    if isinstance(configurables, list):
                        for config in configurables:
                            if isinstance(config, dict):
                                options = config.get("options")
                                if isinstance(options, list):
                                    for option in options:
                                        if isinstance(option, dict):
                                            opt_product_id = option.get("product_id_matched")
                                            if opt_product_id:
                                                opt_product_id = str(opt_product_id)
                                                if opt_product_id not in main_product_ids and opt_product_id not in seen_product_ids:
                                                    seen_product_ids.add(opt_product_id)
                                                    
                                                    opt_sku = option.get("sku", "")
                                                    opt_url = option.get("detail_link", "")
                                                    
                                                    writer.writerow({
                                                        "file_name": filename,
                                                        "product_id": opt_product_id,
                                                        "sku": opt_sku,
                                                        "url": opt_url,
                                                        "brand": brand,
                                                        "collection": collection,
                                                        "category": category,
                                                        "s_product_id": "",
                                                        "s_name": "",
                                                        "s_sku": "",
                                                        "included": "",
                                                        "image_name": "",
                                                        "short_name": ""
                                                    })
                                                    
                except Exception as file_err:
                    print(f"Error processing file {filename}: {file_err}")
                
                processed_count += 1
                if processed_count % 200 == 0:
                    print(f"Processed {processed_count}/{len(json_files)} files...")
                    
        end_time = time.time()
        print(f"Finished! Processed {processed_count} files in {end_time - start_time:.2f} seconds.")
        
    except Exception as e:
        print(f"An error occurred writing to CSV: {e}")

if __name__ == "__main__":
    main()
