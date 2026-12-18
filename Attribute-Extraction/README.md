# Attribute Extraction

Screen for selecting attributes, choosing a product JSON file, filtering brands, extracting matching attribute options, and exporting the result to Excel.

## Folders

- `option-lists/` — pre-uploaded attribute option files (`.xlsx`, `.csv`)
- `json-files/` — designated folder for product JSON files used on this screen

Place additional attribute option lists in `option-lists/`. Upload product JSON files from the screen; they are stored in `json-files/`.

## Run

```bash
/var/www/html/python_projects/applications/venv/bin/python app.py --host 0.0.0.0 --port 5054
```

Open `http://127.0.0.1:5054`.

## Screen flow

1. Select one or more attributes on the left.
2. Choose or upload a JSON file on the right.
3. Review brand-wise item counts and select brands.
4. Click **Execute** to extract matching options.
5. Click **Export** to download Brand, MPN, Category, each selected attribute, and the JSON field that value was extracted from.
