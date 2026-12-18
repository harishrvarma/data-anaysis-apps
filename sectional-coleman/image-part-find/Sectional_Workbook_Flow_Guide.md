# Sectional Furniture Data Flow & Workbook Guide
**File Reference:** `Final-Sectionals.xlsx`

---

## 1. Executive Summary & Objective

The primary objective of the **Sectional Furniture Mapping System** represented in `Final-Sectionals.xlsx` is to model, validate, and catalog **modular sectional sofa configurations (Sets)** across multiple furniture brands and collections (e.g., Jackson, Catnapper).

A **sectional sofa** is made up of multiple individual modular pieces (e.g., LSF Chaise, RSF Loveseat, Armless Recliner, Wedge, Console). 

This workbook connects raw catalog items to complete sectional sets, verifies set validity, attaches imagery, and provides an executive completion report.

---

## 2. Overall Sequence & Data Architecture Flow

The workbook is structured into **5 distinct tabs** that follow a logical hierarchy from bottom-level master items up to top-level executive reporting:

```
+-----------------------------------------------------------------------------------+
|                                 1. MFR Items                                      |
|                       (Master SKU Catalog & Inventory)                            |
+-----------------------------------------------------------------------------------+
                                          |
                                          | SKU Mapping
                                          v
+-----------------------------------------------------------------------------------+
|                                3. Layout Parts                                    |
|                   (Component-level breakdown for each Set)                        |
+-----------------------------------------------------------------------------------+
                                          |
                                          | (Brand, Collection, Set Number)
                                          v
+------------------------------------+          +-----------------------------------+
|           2. Layout Items          |          |          4. Layout Images         |
|   (Sectional Set Header / Info)    | <------->|     (Image Gallery & Assets)      |
+------------------------------------+          +-----------------------------------+
                  |                                               |
                  +-----------------------+-----------------------+
                                          |
                                          | Aggregated Metrics
                                          v
+-----------------------------------------------------------------------------------+
|                                   5. Report                                       |
|                  (Executive Audit & Collection Progress Summary)                  |
+-----------------------------------------------------------------------------------+
```

---

## 3. Tab-by-Tab Breakdown & Data Linkages

### Tab 1: `MFR Items` (Master SKU Catalog)
* **Purpose:** Serves as the master catalog/inventory of all single furniture items supplied by the manufacturer for each Brand and Collection.
* **Granularity:** 1 row = 1 individual SKU item (e.g., single LSF Chaise, RSF Loveseat, Recliner).
* **Key Columns:**
  * `SKU` (Primary Key)
  * `Brand`, `Collection`, `UPC`, `Name`, `Color`, `Power Option`
  * `Used In Set` (`Yes`/`No` status flag)
  * `Used Collection` (`Yes`/`No` status flag)
* **Linking:**
  * Links to **`Layout Parts`** via `SKU`.
  * Used in **`Report`** to calculate total items available versus items configured into sectional sets (`Items Used In Set` vs. `Items Not Used In Set`).

---

### Tab 2: `Layout Items` (Sectional Set Header)
* **Purpose:** Represents complete, configured Sectional Sets (e.g., Set #1, Set #2 for a given Brand & Collection).
* **Granularity:** 1 row = 1 Sectional Configuration Set.
* **Key Columns:**
  * `(Brand, Collection, Set Number)` (Composite Primary Key)
  * `Valid Set` (`Yes`/`No` flag indicating if the set combination is valid)
  * `Layout Shared` (`Yes`/`No`)
  * `Color`, `Power Options`
  * `Total Parts` (Number of pieces in this set)
  * `Total Images` (Count of associated image assets)
  * `Layout Identified By` (Identification method: `Logically`, `Manually`, `Manually Prepared`)
  * `Actual Image URL`, `Image Downloaded`, `Folder Path`, `File Name` (Reference layout diagram image)
* **Linking:**
  * Parent table for **`Layout Parts`** and **`Layout Images`** using `(Brand, Collection, Set Number)`.
  * Aggregated in **`Report`** to compute `Total Set Count`, `Valid Set Count`, and `Invalid Set Count`.

---

### Tab 3: `Layout Parts` (Sectional Configuration Components)
* **Purpose:** Details the specific individual parts/pieces that make up each Sectional Set.
* **Granularity:** 1 row = 1 component piece inside a Sectional Set.
* **Key Columns:**
  * `(Brand, Collection, Set Number, Part Number)` (Composite Primary Key)
  * `Part Number` (Sequence order: 1, 2, 3...)
  * `Part Name` (e.g., LSF Section, RSF Loveseat)
  * `SKU` (Foreign Key -> links to `MFR Items.SKU`)
  * `Default` (`Yes`/`No`)
  * `Note`, `Actual Image URL`, `Manual Review`
* **Linking:**
  * Links to **`Layout Items`** via `(Brand, Collection, Set Number)`.
  * Links to **`MFR Items`** via `SKU`.
  * Explains exactly how a set in `Layout Items` is assembled piece-by-piece from `MFR Items`.

---

### Tab 4: `Layout Images` (Sectional Image Gallery & Assets)
* **Purpose:** Catalog of all dimension charts, lifestyle images, and multi-angle photos assigned to each Sectional Set.
* **Granularity:** 1 row = 1 image asset for a Sectional Set (1-to-many relationship with `Layout Items`).
* **Key Columns:**
  * `(Brand, Collection, Set Number)` (Foreign Key)
  * `Match Type` (e.g., `Scenario 1`, `Scenario 2 (Multiple PCS)`)
  * `Folder Path`, `File Name`
  * `Actual Image URL` (Direct link)
  * `Preview URL` (Dropbox thumbnail/preview link)
  * `Download URL` (Direct download link)
* **Linking:**
  * Links to **`Layout Items`** via `(Brand, Collection, Set Number)`.
  * Provides image links for display, download, and verification of sectional configurations.

---

### Tab 5: `Report` (Executive Audit & Progress Summary)
* **Purpose:** Provides a high-level status dashboard for project managers and auditors to evaluate collection completion.
* **Granularity:** 1 row = 1 Collection per Brand.
* **Key Columns:**
  * `Brand`, `Collection`
  * `Layout Identified By` (Method used for collection set matching)
  * `Images Available` (`Yes`/`No`)
  * `Total Image Count`, `Layout Image Count`
  * `Total Set Count`, `Valid Set Count`, `Invalid Set Count`
  * `Total Items`, `Items Used In Set`, `Items Not Used In Set`
* **Linking:**
  * Aggregates data from `Layout Items`, `Layout Images`, and `MFR Items`.
  * Serves as the first tab a user reviews to assess data health and progress.

---

## 4. Key Workflows & Common Operations

1. **How to verify if a SKU is part of a Sectional Set:**
   * Find the `SKU` in **`MFR Items`**. Check the `Used In Set` column.
   * Search for that `SKU` in **`Layout Parts`** to see which `Set Number` and `Collection` it belongs to.

2. **How to view what pieces make up a specific Sectional Set:**
   * Go to **`Layout Items`** to identify the `Brand`, `Collection`, and `Set Number`.
   * Filter **`Layout Parts`** by that `(Brand, Collection, Set Number)` to see the complete list of constituent parts and their SKUs.

3. **How to retrieve images for a Sectional Set:**
   * Filter **`Layout Images`** by `(Brand, Collection, Set Number)` to get all associated image links (`Actual Image URL`, `Preview URL`, `Download URL`).

4. **How to audit Collection data completeness:**
   * Open the **`Report`** tab. Check `Invalid Set Count` and `Items Not Used In Set` to identify missing or unconfigured catalog items.

---

## 5. Summary Table of Relationships

| Tab Name | Level of Detail | Primary Key | Linked To | Foreign Key / Relationship |
| :--- | :--- | :--- | :--- | :--- |
| **`MFR Items`** | Single Catalog Item | `SKU` | `Layout Parts`, `Report` | Referenced by `Layout Parts.SKU` |
| **`Layout Items`** | Sectional Set | `(Brand, Collection, Set Number)` | `Layout Parts`, `Layout Images`, `Report` | Parent header for Parts and Images |
| **`Layout Parts`** | Component Piece | `(Brand, Collection, Set Number, Part Number)` | `Layout Items`, `MFR Items` | FK: `(Brand, Collection, Set Number)` & `SKU` |
| **`Layout Images`** | Set Image Asset | `(Brand, Collection, Set Number, File Name)` | `Layout Items` | FK: `(Brand, Collection, Set Number)` |
| **`Report`** | Brand / Collection | `(Brand, Collection)` | All Tabs | Aggregates stats from all 4 tabs |
