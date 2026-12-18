import csv

with open('sectional-coleman/image-part-find/images.csv', mode='r', encoding='utf-8-sig') as f:
    reader = csv.DictReader(f)
    for idx, row in enumerate(reader):
        fn = row.get("file_name", "").lower()
        fp = row.get("folder_path", "").lower()
        if "dims" in fn and "arlo" in fn:
            print(f"Row {idx+1}:")
            print(f"  Folder Path: {row.get('folder_path')}")
            print(f"  File Name: {row.get('file_name')}")
            print(f"  URL: {row.get('actual_image_url')}")
