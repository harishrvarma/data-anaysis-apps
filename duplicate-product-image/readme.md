# Duplicate Product Image Tool

Python scripts to identify duplicate product images using SHA256 or MD5 hashes, generate replacement recommendations for product image attributes, mark redundant gallery images for deletion, and export structured reports (`report.csv` and multi-sheet `report.xlsx`).

### Available Scripts:
1. **`duplicate-product-image.py`**: SHA256 hash-based duplicate detection using `images.csv`, `metadata.csv`, and `products.csv`.
2. **`duplicate-product-image-md5.py`**: MD5 hash-based duplicate detection using `active_product_images_hash.csv` (or combining part files in `active_product_images_hash/` directory) and `products.csv`.

---

## 1. Database Info

- **phpMyAdmin DB Link**: [http://192.168.0.30/phpmyadmin/index.php?db=media_data_team&table=wb_images_metadata&target=sql.php](http://192.168.0.30/phpmyadmin/index.php?db=media_data_team&table=wb_images_metadata&target=sql.php)
- **Database Name**: `media_data_team`

---

## 2. Source Input Files & Required Columns

Place the required input files/folders in the working directory (or script directory):

### Common Input File (Required for Both Scripts)

#### `products.csv`
- **Source**: Magento Admin (`Reports > Product Export`, filter `status = 'Enabled'` only)
- **Required Attributes / Columns**:
  - `entity_id` - Product ID
  - `upc` - Web ID / UPC
  - `url_key` - URL key for product webpage link
  - `type_id` - Product type ID (e.g. `simple`, `configurable`)
  - `visibility` - Product catalog/search visibility
  - `brand` - Brand name
  - `image` - Base Image path
  - `small_image` - Small Image path
  - `thumbnail` - Thumbnail image path
  - `swatch_image` - Swatch Image path

---

### Input Files for SHA256 Script (`duplicate-product-image.py`)

#### 1. `images.csv`
- **Source**: Export from `media_data_team.catalog_product_entity_media_gallery` table.
- **Required Columns**:
  - `entity_id` - Product ID
  - `value_id` - Gallery image ID
  - `value` - Image file path

#### 2. `metadata.csv`
- **Source**: Export from `media_data_team.wb_images_metadata` table.
- **Required Columns**:
  - `image_value` - Image relative file path
  - `metadata` - JSON string containing `sha256` hash

---

### Input Files for MD5 Script (`duplicate-product-image-md5.py`)

#### `active_product_images_hash.csv` (or `active_product_images_hash/` folder)
- **Main Source**: Vendors > Brand Files > Brand Files AGG > Export Active Product Images With Hash Key.
- **Source**: Directory containing partitioned CSV files (`part*.csv`) with image MD5 hash data.
- **Required Columns in Part CSVs**:
  - `product_id` - Product ID (renamed to `entity_id` when generating `active_product_images_hash.csv`)
  - `image` - Image file path
  - `md5_hash` - MD5 hash of image content (records where `md5_hash = 'image_not_found'` are automatically excluded)
- **Automatic Combination**: If `active_product_images_hash.csv` is not already present, `duplicate-product-image-md5.py` will automatically read all `.csv` files under `active_product_images_hash/`, exclude records with `md5_hash = 'image_not_found'`, rename `product_id` to `entity_id`, and save `active_product_images_hash.csv` for use. If `active_product_images_hash.csv` already exists, this step is skipped.

---

## 3. Usage

### Running the SHA256 Script
```bash
python duplicate-product-image.py
```

### Running the MD5 Script
```bash
python duplicate-product-image-md5.py
```

> **Fast Path Note**: If `report.csv` is already present in the folder (and contains `md5_hash` when running the MD5 script), the script automatically skips reading raw CSVs and directly generates `report.xlsx`.

---

## 4. `report.xlsx` Sheet & Column Explanations

The scripts generate `report.xlsx` containing four structured sheets:

### Sheet 1: `SUMMARY`
*Brand-wise summary metrics of duplicate products and images.*

| Column | Description |
| :--- | :--- |
| **Index** | Row index number or `Total`. |
| **Brand** | Brand name (or total count of brands). |
| **Products** | Total products under the brand. |
| **Products With Duplicates** | Count of products with duplicate image groups. |
| **Update in Proucts** | Count of products having image replacement targets. |
| **Duplicate Images Groups** | Total count of duplicate image groups identified. |
| **Images To be Deleted** | Total gallery image rows marked for deletion (`is_deletable = Yes`). |

---

### Sheet 2: `FULL_REPORT`
*Detailed list of all gallery images for products containing duplicates.*

| Column | Description |
| :--- | :--- |
| **Index** | Row sequence number. |
| **Product Id** | Product entity ID (populated on first row of each product group). |
| **Web Id** | Product UPC / Web ID. |
| **Url** | Clickable link to product page on site. |
| **Type** | Product type ID. |
| **Visibility** | Product visibility status. |
| **Brand** | Brand name. |
| **Base Image** | Current Base Image path. |
| **Small Image** | Current Small Image path. |
| **Thumbnail** | Current Thumbnail image path. |
| **Swatch Image** | Current Swatch Image path. |
| **Value Id** | Gallery image `value_id`. |
| **Image** | Gallery image file path. |
| **SHA256 / MD5 Hash** | Cryptographic hash of image content (`SHA256` in SHA256 script / `MD5 Hash` in MD5 script). |
| **Duplicate Image Id** | ID grouping identical images within a product. |
| **Is Deletable** | `Yes` if this gallery image entry can be safely deleted. |
| **Replace Base Image** | New image path to replace Base Image attribute. |
| **Replace Small Image** | New image path to replace Small Image attribute. |
| **Replace Thumbnail** | New image path to replace Thumbnail attribute. |
| **Replace Swatch Image** | New image path to replace Swatch Image attribute. |

---

### Sheet 3: `REPLACE`
*Product-level list of required image attribute updates.*

| Column | Description |
| :--- | :--- |
| **Index** | Row sequence number. |
| **Product Id** | Product entity ID. |
| **Web Id** | Product UPC / Web ID. |
| **Url** | Product webpage URL. |
| **Type** | Product type. |
| **Visibility** | Product visibility. |
| **Brand** | Brand name. |
| **Base Image** | Current Base Image path. |
| **Small Image** | Current Small Image path. |
| **Thumbnail** | Current Thumbnail image path. |
| **Swatch Image** | Current Swatch Image path. |
| **Replace Base Image** | Target replacement path for Base Image. |
| **Replace Small Image** | Target replacement path for Small Image. |
| **Replace Thumbnail** | Target replacement path for Thumbnail. |
| **Replace Swatch Image** | Target replacement path for Swatch Image. |

---

### Sheet 4: `DELETE`
*List of media gallery entries (`value_id`) marked for deletion.*

| Column | Description |
| :--- | :--- |
| **Index** | Row sequence number. |
| **Product Id** | Product entity ID. |
| **Web Id** | Product UPC / Web ID. |
| **Url** | Product webpage URL. |
| **Type** | Product type. |
| **Visibility** | Product visibility. |
| **Brand** | Brand name. |
| **Value Id** | Media gallery entry `value_id` to delete. |
| **Image** | Gallery image path to remove. |
| **SHA256 / MD5 Hash** | Cryptographic hash of image content (`SHA256` or `MD5 Hash`). |
