import csv

with open('sectional-coleman/image-part-find/images.csv', mode='r', encoding='utf-8-sig') as f:
    reader = csv.DictReader(f)
    print("Columns in images.csv:", reader.fieldnames)
    for idx, row in enumerate(reader):
        fn = row.get("file_name", "")
        fp = row.get("folder_path", "")
        if "arlo" in fn.lower() or "arlo" in fp.lower() or "4045" in fn or "4045" in fp:
            print(f"Row {idx+1}:")
            print(f"  Brand: {row.get('brand')}")
            print(f"  Collection: {row.get('collection')}")
            print(f"  Folder Path: {fp}")
            print(f"  File Name: {fn}")
            print(f"  URL: {row.get('actual_image_url')}")
