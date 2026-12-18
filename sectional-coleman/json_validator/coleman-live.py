import csv
import json
import os
import sys
import time

# Increase CSV field limit to handle large JSON strings
csv.field_size_limit(100 * 1024 * 1024)  # 100 MB

def is_valid_json(value):
    if not value or not value.strip():
        return "No"
    try:
        json.loads(value)
        return "Yes"
    except Exception:
        return "No"

def export_product_jsons(input_file, export_dir):
    print(f"Exporting individual product JSON files to: {export_dir}")
    os.makedirs(export_dir, exist_ok=True)
    
    start_time = time.time()
    processed_count = 0
    
    try:
        with open(input_file, mode="r", encoding="utf-8") as infile:
            reader = csv.DictReader(infile)
            for row in reader:
                product_id = row.get("Ref Product ID", "").strip()
                product_type = row.get("Product Type", "").strip()
                row_json = row.get("Row JSON", "")
                
                if not product_id:
                    continue
                
                filename = f"{product_type}-{product_id}.json"
                filepath = os.path.join(export_dir, filename)
                
                try:
                    # Parse JSON to write formatted json
                    json_data = json.loads(row_json)
                    with open(filepath, mode="w", encoding="utf-8") as outfile:
                        json.dump(json_data, outfile, indent=4)
                except Exception:
                    # Write as raw if it's not valid JSON
                    with open(filepath, mode="w", encoding="utf-8") as outfile:
                        outfile.write(row_json)
                
                processed_count += 1
                if processed_count % 1000 == 0:
                    print(f"Exported {processed_count} JSON files...")
                    
        end_time = time.time()
        print(f"Finished! Exported {processed_count} JSON files in {end_time - start_time:.2f} seconds.")
    except Exception as e:
        print(f"An error occurred during JSON export: {e}", file=sys.stderr)
        sys.exit(1)

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    input_file = os.path.join(script_dir, "coleman-live.csv")
    output_file = os.path.join(script_dir, "coleman-live-report.csv")
    export_dir = os.path.join(script_dir, "..", "colleman-live")

    if not os.path.exists(input_file):
        print(f"Error: Input file not found at {input_file}")
        sys.exit(1)

    print(f"Reading input file: {input_file}")
    print(f"Generating report at: {output_file}")

    start_time = time.time()
    processed_count = 0

    try:
        with open(input_file, mode="r", encoding="utf-8") as infile:
            reader = csv.DictReader(infile)
            
            # Define target output fields
            fieldnames = ["Ref Product ID", "Product Type", "Ref Dimensions", "Ref Highlights", "Row JSON"]
            
            with open(output_file, mode="w", encoding="utf-8", newline="") as outfile:
                writer = csv.DictWriter(outfile, fieldnames=fieldnames)
                writer.writeheader()
                
                for row in reader:
                    product_id = row.get("Ref Product ID", "").strip()
                    product_type = row.get("Product Type", "").strip()
                    ref_dimensions = row.get("Ref Dimensions", "")
                    ref_highlights = row.get("Ref Highlights", "")
                    row_json = row.get("Row JSON", "")

                    # Check JSON validity for the target columns
                    dimensions_valid = is_valid_json(ref_dimensions)
                    highlights_valid = is_valid_json(ref_highlights)
                    row_json_valid = is_valid_json(row_json)
                    
                    # Check Product Type validity (must be "bundle" or "simple")
                    product_type_valid = "Yes" if product_type in ("bundle", "simple") else "No"

                    writer.writerow({
                        "Ref Product ID": product_id,
                        "Product Type": product_type_valid,
                        "Ref Dimensions": dimensions_valid,
                        "Ref Highlights": highlights_valid,
                        "Row JSON": row_json_valid
                    })

                    processed_count += 1
                    if processed_count % 1000 == 0:
                        print(f"Processed {processed_count} rows...")

        end_time = time.time()
        duration = end_time - start_time
        print(f"Finished report generation! Processed {processed_count} rows in {duration:.2f} seconds.")

        # Export individual JSON files
        export_product_jsons(input_file, export_dir)

    except Exception as e:
        print(f"An error occurred: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
