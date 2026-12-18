#!/home/sahil.solanki/Python/applications/.venv/bin/python
import os
import csv
import json
import re
import sys
import warnings
from collections import defaultdict

# Suppress xlsxwriter URL limit UserWarnings to keep terminal clean and fast
warnings.filterwarnings("ignore", category=UserWarning, module="xlsxwriter")

# Excel specification limit for hyperlinks per worksheet
MAX_EXCEL_URLS_PER_SHEET = 65530


def find_input_file(filename, search_dirs):
    """Search for input file across potential directories."""
    for d in search_dirs:
        candidate = os.path.join(d, filename)
        if os.path.isfile(candidate):
            return candidate
    return None


def parse_int_safe(val):
    """Safely convert string to int for numeric sorting, falling back to original string."""
    try:
        return int(val)
    except (ValueError, TypeError):
        return val


def ensure_active_product_images_hash_csv(search_dirs):
    """
    1. Generate active_product_images_hash.csv from combining all csv files under 'active_product_images_hash/' path
       (columns: [product_id, image, md5_hash]), excluding records where md5_hash = 'image_not_found',
       and renaming product_id to entity_id.
    2. If active_product_images_hash.csv is already available then skip this step.
    """
    existing_hash_file = find_input_file("active_product_images_hash.csv", search_dirs)
    if existing_hash_file and os.path.exists(existing_hash_file):
        print(f"\n[1/5] Found existing active_product_images_hash.csv: {existing_hash_file}")
        print("  Skipping generation step.")
        return existing_hash_file

    # Locate active_product_images_hash directory
    active_hash_dir = None
    for d in search_dirs:
        candidate = os.path.join(d, "active_product_images_hash")
        if os.path.isdir(candidate):
            active_hash_dir = candidate
            break

    if not active_hash_dir:
        print("Error: Could not locate active_product_images_hash.csv or directory 'active_product_images_hash/'.")
        print(f"Searched directories: {search_dirs}")
        sys.exit(1)

    target_hash_file = os.path.join(os.path.dirname(active_hash_dir), "active_product_images_hash.csv")
    print(f"\n[1/5] Generating {target_hash_file} from CSV files in {active_hash_dir}...")

    csv_files = sorted([
        os.path.join(active_hash_dir, f) for f in os.listdir(active_hash_dir)
        if f.endswith(".csv")
    ])

    print(f"  Found {len(csv_files)} CSV part files to combine.")

    written_count = 0
    excluded_count = 0

    with open(target_hash_file, mode="w", encoding="utf-8", newline="") as out_f:
        writer = csv.DictWriter(out_f, fieldnames=["entity_id", "image", "md5_hash"])
        writer.writeheader()

        for idx, part_file in enumerate(csv_files, start=1):
            if idx % 20 == 0 or idx == len(csv_files):
                print(f"  Processing file {idx}/{len(csv_files)}: {os.path.basename(part_file)}...")
            with open(part_file, mode="r", encoding="utf-8", errors="replace") as in_f:
                reader = csv.DictReader(in_f)
                for row in reader:
                    md5 = row.get("md5_hash", "").strip()
                    if md5 == "image_not_found":
                        excluded_count += 1
                        continue
                    writer.writerow({
                        "entity_id": row.get("product_id", "").strip(),
                        "image": row.get("image", "").strip(),
                        "md5_hash": md5,
                    })
                    written_count += 1

    print(f"  Finished generating {target_hash_file}.")
    print(f"  Total valid records written: {written_count:,} (Excluded 'image_not_found': {excluded_count:,}).")
    return target_hash_file


def partition_records_by_product(records, max_rows_per_sheet=1000000):
    """Partition records into sheets of approximately equal size while ensuring no product_id is split across sheets."""
    total_records = len(records)
    if total_records <= max_rows_per_sheet:
        return [records]

    num_sheets = (total_records + max_rows_per_sheet - 1) // max_rows_per_sheet
    target_size = total_records // num_sheets

    sheets = []
    current_start = 0

    for s in range(num_sheets - 1):
        target_end = current_start + target_size

        while target_end < total_records and records[target_end]["product_id"] == records[target_end - 1]["product_id"]:
            target_end += 1

        if target_end >= total_records:
            target_end = current_start + target_size
            while target_end > current_start and records[target_end]["product_id"] == records[target_end - 1]["product_id"]:
                target_end -= 1

        sheets.append(records[current_start:target_end])
        current_start = target_end

    if current_start < total_records:
        sheets.append(records[current_start:])

    return sheets


def generate_summary_records(records):
    """Generate brand-wise summary metrics for the SUMMARY sheet (Total row first)."""
    brand_summary = defaultdict(lambda: {
        "products": set(),
        "products_with_duplicates": set(),
        "duplicates": set(),
        "replaceable_products": set(),
        "deletable": 0
    })

    for rec in records:
        brand = rec["brand"] if rec["brand"] else "(No Brand)"
        pid = rec["product_id"]
        dup_id = rec["duplicate_image_id"]
        is_del = rec["is_deletable"]
        rep_col = rec.get("replace_column", "")

        brand_summary[brand]["products"].add(pid)
        if dup_id:
            brand_summary[brand]["products_with_duplicates"].add(pid)
            brand_summary[brand]["duplicates"].add(dup_id)
        if rep_col:
            brand_summary[brand]["replaceable_products"].add(pid)
        if is_del == "Yes":
            brand_summary[brand]["deletable"] += 1

    summary_records = []

    # Total summary row right below header column
    total_products = len(set(r["product_id"] for r in records))
    total_products_with_dups = len(set(r["product_id"] for r in records if r["duplicate_image_id"]))
    total_duplicates = len(set(r["duplicate_image_id"] for r in records if r["duplicate_image_id"]))
    total_replaceable = len(set(r["product_id"] for r in records if r.get("replace_column")))
    total_deletable = sum(1 for r in records if r["is_deletable"] == "Yes")

    summary_records.append({
        "Index": "Total",
        "Brand": f"{len(brand_summary)} Brands",
        "Products": total_products,
        "Products With Duplicates": total_products_with_dups,
        "Update in Proucts": total_replaceable,
        "Duplicate Images Groups": total_duplicates,
        "Images To be Deleted": total_deletable,
    })

    # Individual brand rows
    sorted_brands = sorted(brand_summary.keys(), key=lambda b: str(b).lower())
    for idx, brand in enumerate(sorted_brands, start=1):
        stats = brand_summary[brand]
        summary_records.append({
            "Index": idx,
            "Brand": brand,
            "Products": len(stats["products"]),
            "Products With Duplicates": len(stats["products_with_duplicates"]),
            "Update in Proucts": len(stats["replaceable_products"]),
            "Duplicate Images Groups": len(stats["duplicates"]),
            "Images To be Deleted": stats["deletable"],
        })

    return summary_records


def main():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cwd = os.getcwd()

    search_dirs = [
        cwd,
        base_dir,
        os.path.join(cwd, "duplicate-product-image"),
        os.path.join(base_dir, "duplicate-product-image"),
    ]

    report_csv_file = find_input_file("report.csv", search_dirs)
    records = []

    # Check fast path for existing report.csv with md5_hash
    if report_csv_file and os.path.exists(report_csv_file):
        with open(report_csv_file, mode="r", encoding="utf-8", errors="replace") as f:
            reader = csv.DictReader(f)
            has_md5 = "md5_hash" in (reader.fieldnames or [])
        if not has_md5:
            report_csv_file = None

    if report_csv_file and os.path.exists(report_csv_file):
        print(f"\n[Fast Path] Existing report.csv found with md5_hash: {report_csv_file}")
        print("  Skipping data join & CSV creation. Proceeding directly to report.xlsx generation...")
        output_dir = os.path.dirname(report_csv_file)
        csv_output_file = report_csv_file
        xlsx_output_file = os.path.join(output_dir, "report.xlsx")

        with open(report_csv_file, mode="r", encoding="utf-8", errors="replace") as f:
            reader = csv.DictReader(f)
            for row in reader:
                records.append(row)
        print(f"  Loaded {len(records):,} records directly from {report_csv_file}.")
    else:
        # Step 1: Ensure active_product_images_hash.csv exists (combine part CSVs if missing)
        active_hash_file = ensure_active_product_images_hash_csv(search_dirs)

        products_file = find_input_file("products.csv", search_dirs)

        if not products_file or not active_hash_file:
            print("Error: Could not locate required input CSV files (products.csv and active_product_images_hash.csv / active_product_images_hash folder).")
            print(f"Searched directories: {search_dirs}")
            sys.exit(1)

        print(f"\nProducts file:           {products_file}")
        print(f"Active Images Hash file: {active_hash_file}")

        output_dir = os.path.dirname(products_file)
        csv_output_file = os.path.join(output_dir, "report.csv")
        xlsx_output_file = os.path.join(output_dir, "report.xlsx")
        print(f"CSV Output:              {csv_output_file}")
        print(f"Excel Output:            {xlsx_output_file}")

        # Step 2: Read products.csv and build entity_id -> product details mapping
        print("\n[2/5] Reading products.csv...")
        products = {}
        with open(products_file, mode="r", encoding="utf-8", errors="replace") as f:
            reader = csv.DictReader(f)
            for row in reader:
                entity_id = row.get("entity_id")
                if entity_id:
                    products[entity_id] = {
                        "upc": row.get("upc", ""),
                        "url_key": row.get("url_key", ""),
                        "type_id": row.get("type_id", ""),
                        "visibility": row.get("visibility", ""),
                        "brand": row.get("brand", ""),
                        "base_image": row.get("image", ""),
                        "small_image": row.get("small_image", ""),
                        "thumbnail": row.get("thumbnail", ""),
                        "swatch_image": row.get("swatch_image", ""),
                    }
        print(f"  Finished loading products. Total products: {len(products):,}")

        # Step 3: Read active_product_images_hash.csv (Inner joined with products; excluding empty brand and image_not_found)
        print("\n[3/5] Reading active_product_images_hash.csv and performing inner join...")

        with open(active_hash_file, mode="r", encoding="utf-8", errors="replace") as f:
            reader = csv.DictReader(f)
            hash_row_count = 0
            for row in reader:
                hash_row_count += 1
                if hash_row_count % 1000000 == 0:
                    print(f"  Processed {hash_row_count:,} hash rows...")

                entity_id = row.get("entity_id", "")
                img_val = row.get("image", "")
                md5_hash = row.get("md5_hash", "")

                if not md5_hash or md5_hash == "image_not_found":
                    continue

                if entity_id not in products:
                    continue

                prod = products[entity_id]
                brand_name = prod.get("brand", "").strip()

                # Exclude products with empty brand
                if not brand_name:
                    continue

                url_key = prod.get("url_key", "")
                url = f"https://www.1stopbedrooms.com/{url_key}" if url_key else "https://www.1stopbedrooms.com/"

                base_img = prod.get("base_image", "")
                small_img = prod.get("small_image", "")
                thumb_img = prod.get("thumbnail", "")
                swatch_img = prod.get("swatch_image", "")

                matched_cols = []
                if img_val:
                    if img_val == base_img:
                        matched_cols.append("base_image")
                    if img_val == small_img:
                        matched_cols.append("small_image")
                    if img_val == thumb_img:
                        matched_cols.append("thumbnail")
                    if img_val == swatch_img:
                        matched_cols.append("swatch_image")
                match_image_column = ", ".join(matched_cols)

                value_id = row.get("value_id", "")

                records.append({
                    "index": 0,
                    "product_id": entity_id,
                    "web_id": prod.get("upc", ""),
                    "url": url,
                    "type": prod.get("type_id", ""),
                    "visibility": prod.get("visibility", ""),
                    "brand": brand_name,
                    "base_image": base_img,
                    "small_image": small_img,
                    "thumbnail": thumb_img,
                    "swatch_image": swatch_img,
                    "value_id": value_id,
                    "image": img_val,
                    "match_image_column": match_image_column,
                    "md5_hash": md5_hash,
                    "duplicate_image_id": "",
                    "is_deletable": "",
                    "replace_column": "",
                    "replace_value_id": "",
                    "replace_image": "",
                })

        print(f"  Finished reading active_product_images_hash.csv. Total inner joined records: {len(records):,}")

        # Step 4: Sort records by product_id (entity_id) ASC & assign sequential index
        print("\n[4/5] Sorting records by product_id (entity_id) ASC & assigning index...")
        records.sort(key=lambda r: parse_int_safe(r["product_id"]))

        for idx, rec in enumerate(records, start=1):
            rec["index"] = idx

        # Group records by (product_id, md5_hash) after sorting
        product_md5_map = defaultdict(list)
        for idx, rec in enumerate(records):
            pid = rec["product_id"]
            md5 = rec["md5_hash"]
            if pid and md5:
                product_md5_map[(pid, md5)].append(idx)

        duplicate_counter = 0
        duplicate_record_count = 0

        dup_group_map = defaultdict(list)

        for (pid, md5), indices in product_md5_map.items():
            if len(indices) > 1:
                duplicate_counter += 1
                dup_id_str = str(duplicate_counter)

                # Check if any row in duplicate group has non-empty match_image_column
                has_matched_column = any(records[idx]["match_image_column"] for idx in indices)

                if has_matched_column:
                    for idx in indices:
                        records[idx]["duplicate_image_id"] = dup_id_str
                        if records[idx]["match_image_column"]:
                            records[idx]["is_deletable"] = ""
                        else:
                            records[idx]["is_deletable"] = "Yes"
                            duplicate_record_count += 1
                else:
                    for pos, idx in enumerate(indices):
                        records[idx]["duplicate_image_id"] = dup_id_str
                        if pos == 0:
                            records[idx]["is_deletable"] = ""
                        else:
                            records[idx]["is_deletable"] = "Yes"
                            duplicate_record_count += 1

                dup_group_map[dup_id_str] = indices

        # Logic for replacement columns (replace_column, replace_value_id, replace_image)
        for dup_id_str, indices in dup_group_map.items():
            # Strictly ignore is_deletable = 'Yes' rows
            valid_indices = [idx for idx in indices if records[idx]["is_deletable"] != "Yes"]

            # Case 1: if only one valid row then skip
            if len(valid_indices) <= 1:
                continue

            # Case 2: 1st valid row is treated as reference; update subsequent valid rows
            first_idx = valid_indices[0]
            first_value_id = records[first_idx]["value_id"]
            first_image = records[first_idx]["image"]

            for idx in valid_indices[1:]:
                records[idx]["replace_column"] = records[idx]["match_image_column"]
                records[idx]["replace_value_id"] = first_value_id
                records[idx]["replace_image"] = first_image
                # Is Deletable: if 'Replace Column' is non-empty then we will say 'Yes'
                if records[idx]["replace_column"]:
                    records[idx]["is_deletable"] = "Yes"

        # Sort records by product_id ASC + duplicate_image_id ASC & assign sequential index
        def sort_key_prod_dup(r):
            pid = parse_int_safe(r["product_id"])
            dup_str = r["duplicate_image_id"]
            dup_val = parse_int_safe(dup_str) if dup_str else 0
            pid_sort = (0, pid) if isinstance(pid, int) else (1, str(pid))
            dup_sort = (0, dup_val) if isinstance(dup_val, int) else (1, str(dup_val))
            return (pid_sort, dup_sort)

        records.sort(key=sort_key_prod_dup)

        for idx, rec in enumerate(records, start=1):
            rec["index"] = idx

        print(f"  Found {duplicate_counter:,} duplicate groups.")
        print(f"  Total deletable duplicate rows marked: {duplicate_record_count:,}")

        # Step 5: Write report.csv
        print(f"\n[5/5] Writing CSV report to {csv_output_file}...")
        fieldnames = [
            "index",
            "product_id",
            "web_id",
            "url",
            "type",
            "visibility",
            "brand",
            "base_image",
            "small_image",
            "thumbnail",
            "swatch_image",
            "value_id",
            "image",
            "match_image_column",
            "md5_hash",
            "duplicate_image_id",
            "is_deletable",
            "replace_column",
            "replace_value_id",
            "replace_image",
        ]

        with open(csv_output_file, mode="w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(records)

        print(f"Successfully generated {csv_output_file} ({len(records):,} rows).")

    summary_records = generate_summary_records(records)

    # Process Excel records for FULL_REPORT, REPLACE, and DELETE sheets
    excel_base_records = [r for r in records if r["duplicate_image_id"]]

    prod_to_records = defaultdict(list)
    for r in excel_base_records:
        prod_to_records[r["product_id"]].append(r)

    full_report_excel_records = []
    replace_excel_records = []
    excel_row_index = 1

    for pid, p_recs in prod_to_records.items():
        # Compute product-level replacement images
        rep_base = ""
        rep_small = ""
        rep_thumb = ""
        rep_swatch = ""

        for r in p_recs:
            rep_col = r["replace_column"]
            rep_img = r["replace_image"]
            if rep_col and rep_img:
                cols = [c.strip() for c in rep_col.split(",")]
                if "base_image" in cols:
                    rep_base = rep_img
                if "small_image" in cols:
                    rep_small = rep_img
                if "thumbnail" in cols:
                    rep_thumb = rep_img
                if "swatch_image" in cols:
                    rep_swatch = rep_img

        main_row_index = excel_row_index

        # FULL_REPORT: Non-repeating product columns (written only in 1st row of product)
        for pos, r in enumerate(p_recs):
            excel_r = dict(r)
            excel_r["_product_id"] = pid
            excel_r["index"] = excel_row_index
            if pos == 0:
                excel_r["replace_base_image"] = rep_base
                excel_r["replace_small_image"] = rep_small
                excel_r["replace_thumbnail"] = rep_thumb
                excel_r["replace_swatch_image"] = rep_swatch
            else:
                excel_r["product_id"] = ""
                excel_r["web_id"] = ""
                excel_r["url"] = ""
                excel_r["type"] = ""
                excel_r["visibility"] = ""
                excel_r["brand"] = ""
                excel_r["base_image"] = ""
                excel_r["small_image"] = ""
                excel_r["thumbnail"] = ""
                excel_r["swatch_image"] = ""
                excel_r["replace_base_image"] = ""
                excel_r["replace_small_image"] = ""
                excel_r["replace_thumbnail"] = ""
                excel_r["replace_swatch_image"] = ""

            full_report_excel_records.append(excel_r)
            excel_row_index += 1

        # REPLACE sheet: Single row per product if replacement exists
        if rep_base or rep_small or rep_thumb or rep_swatch:
            first_r = p_recs[0]
            replace_excel_records.append({
                "_product_id": pid,
                "index": main_row_index,
                "product_id": pid,
                "web_id": first_r["web_id"],
                "url": first_r["url"],
                "type": first_r["type"],
                "visibility": first_r["visibility"],
                "brand": first_r["brand"],
                "base_image": first_r["base_image"],
                "small_image": first_r["small_image"],
                "thumbnail": first_r["thumbnail"],
                "swatch_image": first_r.get("swatch_image", ""),
                "replace_base_image": rep_base,
                "replace_small_image": rep_small,
                "replace_thumbnail": rep_thumb,
                "replace_swatch_image": rep_swatch,
            })

    # DELETE sheet records
    delete_excel_records = []
    for excel_r in full_report_excel_records:
        if excel_r["is_deletable"] == "Yes" or excel_r["replace_column"]:
            del_r = dict(excel_r)
            pid = excel_r["_product_id"]
            first_r = prod_to_records[pid][0]
            del_r["product_id"] = pid
            del_r["web_id"] = first_r["web_id"]
            del_r["url"] = first_r["url"]
            del_r["type"] = first_r["type"]
            del_r["visibility"] = first_r["visibility"]
            del_r["brand"] = first_r["brand"]
            delete_excel_records.append(del_r)

    full_report_sheets = partition_records_by_product(full_report_excel_records, max_rows_per_sheet=1000000)
    replace_sheets = partition_records_by_product(replace_excel_records, max_rows_per_sheet=1000000)
    delete_sheets = partition_records_by_product(delete_excel_records, max_rows_per_sheet=1000000)

    full_report_cols = [
        "index",
        "product_id",
        "web_id",
        "url",
        "type",
        "visibility",
        "brand",
        "base_image",
        "small_image",
        "thumbnail",
        "swatch_image",
        "value_id",
        "image",
        "md5_hash",
        "duplicate_image_id",
        "is_deletable",
        "replace_base_image",
        "replace_small_image",
        "replace_thumbnail",
        "replace_swatch_image",
    ]
    replace_cols = [
        "index",
        "product_id",
        "web_id",
        "url",
        "type",
        "visibility",
        "brand",
        "base_image",
        "small_image",
        "thumbnail",
        "swatch_image",
        "replace_base_image",
        "replace_small_image",
        "replace_thumbnail",
        "replace_swatch_image",
    ]
    delete_cols = [
        "index",
        "product_id",
        "web_id",
        "url",
        "type",
        "visibility",
        "brand",
        "value_id",
        "image",
        "md5_hash",
    ]

    print(f"\nWriting Excel report to {xlsx_output_file} (SUMMARY, FULL_REPORT, REPLACE, DELETE)...")

    excel_written = False

    CENTER_COLS = {
        "index", "product_id", "web_id", "visibility", "value_id",
        "md5_hash", "duplicate_image_id", "is_deletable",
        "Index", "Products", "Products With Duplicates",
        "Update in Proucts", "Duplicate Images Groups", "Images To be Deleted"
    }

    # HIGH-SPEED OPTION 1: xlsxwriter (C-optimized streaming generator)
    try:
        import xlsxwriter

        print("  Using high-performance xlsxwriter engine...")
        wb = xlsxwriter.Workbook(xlsx_output_file, {"constant_memory": True})

        header_fmt_left = wb.add_format({"bold": True, "bg_color": "#BDD7EE", "valign": "vcenter", "align": "left"})
        header_fmt_center = wb.add_format({"bold": True, "bg_color": "#BDD7EE", "valign": "vcenter", "align": "center"})

        total_fmt_left = wb.add_format({"bold": True, "bg_color": "#EAEAEA", "valign": "vcenter", "align": "left"})
        total_fmt_center = wb.add_format({"bold": True, "bg_color": "#EAEAEA", "valign": "vcenter", "align": "center"})

        gray_left_fmt = wb.add_format({"bg_color": "#E0E0E0", "valign": "vcenter", "align": "left"})
        gray_center_fmt = wb.add_format({"bg_color": "#E0E0E0", "valign": "vcenter", "align": "center"})

        white_left_fmt = wb.add_format({"valign": "vcenter", "align": "left"})
        white_center_fmt = wb.add_format({"valign": "vcenter", "align": "center"})

        gray_link_fmt = wb.add_format({"bg_color": "#E0E0E0", "font_color": "#0563C1", "underline": 1, "valign": "vcenter", "align": "left"})
        white_link_fmt = wb.add_format({"font_color": "#0563C1", "underline": 1, "valign": "vcenter", "align": "left"})

        # 1. SUMMARY Sheet
        ws_sum = wb.add_worksheet("SUMMARY")
        ws_sum.freeze_panes(1, 0)
        ws_sum.set_default_row(22.5)
        sum_headers = ["Index", "Brand", "Products", "Products With Duplicates", "Update in Proucts", "Duplicate Images Groups", "Images To be Deleted"]

        for c_idx, h in enumerate(sum_headers):
            h_fmt = header_fmt_center if h in CENTER_COLS else header_fmt_left
            ws_sum.write(0, c_idx, h, h_fmt)

        for r_idx, s_rec in enumerate(summary_records, start=1):
            is_total = (s_rec["Index"] == "Total")
            for c_idx, h in enumerate(sum_headers):
                val = s_rec[h]
                is_center = h in CENTER_COLS
                if is_total:
                    cell_fmt = total_fmt_center if is_center else total_fmt_left
                else:
                    cell_fmt = white_center_fmt if is_center else white_left_fmt
                ws_sum.write(r_idx, c_idx, val, cell_fmt)

        def write_xlsxwriter_sheets(sheet_base_name, records_partition, cols):
            sheet_headers = ["MD5 Hash" if col == "md5_hash" else col.replace("_", " ").title() for col in cols]
            url_col_idx = cols.index("url") if "url" in cols else -1
            col_enum = list(enumerate(cols))

            for i, sheet_records in enumerate(records_partition, start=1):
                sheet_name = f"{sheet_base_name}_{i}" if len(records_partition) > 1 else sheet_base_name
                ws = wb.add_worksheet(sheet_name)
                ws.freeze_panes(1, 0)
                ws.set_default_row(22.5)

                for c_idx, (col, h) in enumerate(zip(cols, sheet_headers)):
                    h_fmt = header_fmt_center if col in CENTER_COLS else header_fmt_left
                    ws.write(0, c_idx, h, h_fmt)

                current_pid = None
                bg_toggle = False
                sheet_url_count = 0

                for r_idx, rec in enumerate(sheet_records, start=1):
                    pid = rec.get("_product_id", rec.get("product_id"))
                    if pid != current_pid:
                        current_pid = pid
                        bg_toggle = not bg_toggle

                    for c_idx, col in col_enum:
                        val = rec[col]
                        is_center = col in CENTER_COLS
                        if bg_toggle:
                            cell_fmt = gray_center_fmt if is_center else gray_left_fmt
                        else:
                            cell_fmt = white_center_fmt if is_center else white_left_fmt

                        if c_idx == url_col_idx and val:
                            link_fmt = gray_link_fmt if bg_toggle else white_link_fmt
                            if sheet_url_count < MAX_EXCEL_URLS_PER_SHEET:
                                ws.write_url(r_idx, c_idx, val, link_fmt, string=str(val))
                                sheet_url_count += 1
                            else:
                                ws.write_string(r_idx, c_idx, str(val), cell_fmt)
                        else:
                            ws.write(r_idx, c_idx, val, cell_fmt)

        # 2. FULL_REPORT Sheets
        write_xlsxwriter_sheets("FULL_REPORT", full_report_sheets, full_report_cols)

        # 3. REPLACE Sheets
        write_xlsxwriter_sheets("REPLACE", replace_sheets, replace_cols)

        # 4. DELETE Sheets
        write_xlsxwriter_sheets("DELETE", delete_sheets, delete_cols)

        wb.close()
        excel_written = True
        print(f"Successfully generated {xlsx_output_file} using xlsxwriter.")
    except ImportError:
        pass

    # OPTION 2: openpyxl (optimized WriteOnly mode)
    if not excel_written:
        try:
            import openpyxl
            from openpyxl.cell import WriteOnlyCell
            from openpyxl.styles import Alignment, Font, PatternFill

            print("  Using openpyxl write_only engine...")
            wb = openpyxl.Workbook(write_only=True)

            header_fill = PatternFill(start_color="BDD7EE", end_color="BDD7EE", fill_type="solid")
            header_font = Font(bold=True, name="Calibri", size=11)
            gray_fill = PatternFill(start_color="E0E0E0", end_color="E0E0E0", fill_type="solid")
            link_font = Font(color="0563C1", underline="single", name="Calibri", size=11)

            align_left = Alignment(vertical="center", horizontal="left")
            align_center = Alignment(vertical="center", horizontal="center")

            # 1. SUMMARY Sheet
            ws_sum = wb.create_sheet(title="SUMMARY")
            ws_sum.freeze_panes = "A2"
            ws_sum.sheet_format.defaultRowHeight = 22.5
            sum_headers = ["Index", "Brand", "Products", "Products With Duplicates", "Update in Proucts", "Duplicate Images Groups", "Images To be Deleted"]

            sum_h_cells = []
            for h in sum_headers:
                c = WriteOnlyCell(ws_sum, value=h)
                c.font = header_font
                c.fill = header_fill
                c.alignment = align_center if h in CENTER_COLS else align_left
                sum_h_cells.append(c)
            ws_sum.append(sum_h_cells)

            for s_rec in summary_records:
                row_cells = []
                is_total = (s_rec["Index"] == "Total")
                for h in sum_headers:
                    c = WriteOnlyCell(ws_sum, value=s_rec[h])
                    c.alignment = align_center if h in CENTER_COLS else align_left
                    if is_total:
                        c.font = Font(bold=True)
                        c.fill = PatternFill(start_color="EAEAEA", end_color="EAEAEA", fill_type="solid")
                    row_cells.append(c)
                ws_sum.append(row_cells)

            def write_openpyxl_sheets(sheet_base_name, records_partition, cols):
                sheet_headers = ["MD5 Hash" if col == "md5_hash" else col.replace("_", " ").title() for col in cols]

                for i, sheet_records in enumerate(records_partition, start=1):
                    sheet_name = f"{sheet_base_name}_{i}" if len(records_partition) > 1 else sheet_base_name
                    ws = wb.create_sheet(title=sheet_name)
                    ws.freeze_panes = "A2"
                    ws.sheet_format.defaultRowHeight = 22.5

                    h_cells = []
                    for col, h in zip(cols, sheet_headers):
                        c = WriteOnlyCell(ws, value=h)
                        c.font = header_font
                        c.fill = header_fill
                        c.alignment = align_center if col in CENTER_COLS else align_left
                        h_cells.append(c)
                    ws.append(h_cells)

                    current_pid = None
                    bg_toggle = False
                    sheet_url_count = 0

                    for rec in sheet_records:
                        pid = rec.get("_product_id", rec.get("product_id"))
                        if pid != current_pid:
                            current_pid = pid
                            bg_toggle = not bg_toggle

                        row_cells = []
                        for col in cols:
                            val = rec[col]
                            c = WriteOnlyCell(ws, value=val)
                            c.alignment = align_center if col in CENTER_COLS else align_left
                            if bg_toggle:
                                c.fill = gray_fill
                            if col == "url" and str(val).startswith("http"):
                                if sheet_url_count < MAX_EXCEL_URLS_PER_SHEET:
                                    c.hyperlink = val
                                    c.font = link_font
                                    sheet_url_count += 1
                            row_cells.append(c)
                        ws.append(row_cells)

            # 2. FULL_REPORT Sheets
            write_openpyxl_sheets("FULL_REPORT", full_report_sheets, full_report_cols)

            # 3. REPLACE Sheets
            write_openpyxl_sheets("REPLACE", replace_sheets, replace_cols)

            # 4. DELETE Sheets
            write_openpyxl_sheets("DELETE", delete_sheets, delete_cols)

            wb.save(xlsx_output_file)
            excel_written = True
            print(f"Successfully generated {xlsx_output_file} using openpyxl.")
        except ImportError:
            pass

    if not excel_written:
        print("Warning: Neither xlsxwriter nor openpyxl is installed. CSV generated successfully.")


if __name__ == "__main__":
    main()
