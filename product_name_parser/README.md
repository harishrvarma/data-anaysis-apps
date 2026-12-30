# Product Name Attribute Extraction & Category Explorer

A modular Python 3.11+ & Starlette web application (plus optional `streamlit_app.py`) that takes **3 XLSX inputs**:
1. `enabled_products.xlsx`
2. `attribute-option.xlsx`
3. `1sb-category_attributes.xlsx`

For each product, it maps `CATEGORY ID` / `PRODUCT CATEGORY PATH` to `1sb-category_attributes.xlsx`, selects **only the `ATTRIBUTE ID`s mapped to that category**, matches options from `attribute-option.xlsx` by `ATTRIBUTE_ID`, assigns deterministic global `Format ID`s (`F###` for approved attributes and `MF###` for missing/unmapped formats), and generates **4 outputs**:

1. **`all_products_extraction.csv`** — `product ID`, `Category`, `Product Name`, `WebID`, `Brand`, `Data`, `Attributes`, `Format ID`, `other_attributes`, `Unapproved Attributes`, `Missing Attributes`, `Missing Format ID`
2. **`category-wise-name-formats-mapped-attributes.xlsx`** — `Category`, `Product Name`, `Product Brand`, `WebID`, `Data`, `Format ID` (`F###`), `Total Items`, `Match Pattern Items`, `Match Pattern Percentage`, `Attribute Used Count`, `Attributes`, `Sequence`, plus sorted non-empty per-attribute columns
3. **`category-wise-name-formats-all-attributes.xlsx`** — `Category`, `Product Name`, `Product Brand`, `WebID`, `Data`, `Format ID` (`MF###` when unmapped attributes are present, `F###` otherwise), `Format Type` (`Missing` / `Approved`), `Total Items`, `Match Pattern Items`, `Match Pattern Percentage`, `Attribute Used Count`, `Attributes`, `Unapproved Attributes`, `Sequence`, plus sorted non-empty per-attribute columns
4. **`format-records.xlsx`** — `Format ID` (`F###` and `MF###`), `Format Type`, `Attributes`, `Unapproved Attributes`, `Attribute Used Count`, `Total Products`

## Setup & Running

1. Copy `.env.example` to `.env` and adjust `HOST` / `PORT` / `DEBUG` as needed (defaults: `HOST=127.0.0.1`, `PORT=5053`, `DEBUG=false`):
   ```bash
   cp product_name_parser/.env.example product_name_parser/.env
   ```

2. Run using the shared virtual environment (`/var/www/html/python_projects/applications/venv`):
```bash
# Launch 2-page HTML dashboard (reads HOST/PORT/DEBUG from .env)
/var/www/html/python_projects/applications/venv/bin/python product_name_parser/app.py

# Or launch with explicit host/port overrides
/var/www/html/python_projects/applications/venv/bin/uvicorn product_name_parser.app:app --host 192.168.0.19 --port 5053

# Or run batch CLI
/var/www/html/python_projects/applications/venv/bin/python product_name_parser/run_cli.py \
  --products enabled_products.xlsx \
  --attributes attribute-option.xlsx \
  --category-attributes 1sb-category_attributes.xlsx \
  --output-dir product_name_parser/output \
  --fuzzy-threshold 80

# Run unit tests
/var/www/html/python_projects/applications/venv/bin/pytest product_name_parser/tests -v
```

## Regenerating Primary Input XLSX Files

See [`scripts/README.md`](./scripts/README.md) (and [`scripts/finalized-attributes.md`](./scripts/finalized-attributes.md)) for the full pipeline and `scripts/run_all.py` runner that builds `data/attribute-option.xlsx`, `data/enabled_products.xlsx`, and `data/1sb-category_attributes.xlsx`.