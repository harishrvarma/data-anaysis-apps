# Attribute Extraction

Screen for selecting attributes, choosing a product JSON file, filtering brands, extracting matching attribute options, and exporting the result to Excel.

## Folders

- `option-lists/` — pre-uploaded attribute option files (`.xlsx`, `.csv`)
- `json-files/` — designated folder for product JSON files used on this screen

Place additional attribute option lists in `option-lists/`. Upload product JSON files from the screen; they are stored in `json-files/`.

## Run

1. Copy `.env.example` to `.env` and adjust `HOST` / `PORT` / `DEBUG` as needed (defaults: `HOST=0.0.0.0`, `PORT=5054`, `DEBUG=false`):
   ```bash
   cp Attribute-Extraction/.env.example Attribute-Extraction/.env
   ```

2. Start the server (reads `HOST` / `PORT` / `DEBUG` from `.env`):
   ```bash
   /var/www/html/python_projects/applications/venv/bin/python Attribute-Extraction/app.py
   ```

Open `http://127.0.0.1:5054`. CLI `--host` / `--port` still override `.env` when passed.

## Screen flow

1. Select one or more attributes on the left.
2. Choose or upload a JSON file on the right.
3. Review brand-wise item counts and select brands.
4. Click **Execute** to extract matching options.
5. Click **Export** to download Brand, MPN, Category, each selected attribute, and the JSON field that value was extracted from.
