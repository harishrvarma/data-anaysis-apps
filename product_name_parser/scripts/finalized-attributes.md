# Finalized Attributes & Three-File Generation Specification

This document records all finalized decisions, attribute lists, label/synonym rules, and script pipelines used to generate the three Excel files in `product_name_parser/data/`:

1. `attribute-option.xlsx`
2. `enabled_products.xlsx`
3. `1sb-category_attributes.xlsx`

---

## 1. Attribute Scope (62 Total Attributes)

All **57** attributes from `layred-attributes.txt` plus **5** additional attributes:

- **From `layred-attributes.txt` (57):**
  `adjustable`, `arm_style`, `back_style`, `bed_size`, `bed_size_measure`, `bed_type`, `chair_design`, `chair_type`, `clock_type`, `collection_type`, `color`, `comfort_level`, `corner_type`, `desk_type`, `distress_finish`, `fill_material`, `fireplace_option`, `frame_material`, `key_features`, `leg_color`, `leg_style`, `living_room_chair_type`, `material_type`, `mattress_comfort`, `mattress_height`, `mattress_position`, `mattress_size`, `mattress_thickness`, `mattress_top`, `mattress_type`, `number_of_drawers`, `orientation`, `pillow_fill`, `pillow_size`, `power_option`, `product_design`, `ptype`, `reclining`, `reclining_mechanism`, `rug_size`, `seat_height`, `seat_material`, `seat_plushness`, `seating_capacity`, `set_of`, `size`, `storage_options`, `style`, `table_base_style`, `table_height`, `table_top_shape`, `table_top_style`, `television_fit_size`, `upholstery_color`, `upholstery_material`, `virtual_style`, `wood_tone`
- **5 Additional Attributes:**
  - `brand` (`133`)
  - `color_gen` (`390`)
  - `material_group` (`441`)
  - `number_of_blades` (`508`)
  - `piece_set` (`250`)

*(Note: `leg_color` (`493`), `table_top_style` (`215`), and `upholstery_color` (`492`) currently have 0 options and 0 enabled-product values in Magento.)*

---

## 2. Boolean & Yes/No Option Label Rules

Applied consistently in both `attribute-option.xlsx` and `enabled_products.xlsx`:

| Attribute | `attribute_id` | Original Value / Option | Final Label | Other Options |
|---|---:|---|---|---|
| `reclining` | `444` | `1` / `Yes` | `Reclining` | — |
| `reclining` | `444` | `0` / `No` | `No` | — |
| `distress_finish` | `239` | `1` / `Yes` | `Distress Finish` | — |
| `distress_finish` | `239` | `0` / `No` | `No` | — |
| `adjustable` | `504` | `Yes` | `Adjustable` | Kept as-is (`Adjustable Headrest`, `Adjustable Backrest`, `Adjustable Footrest`, `Adjustable Lumbar Support`, `Height`, `Adjustable Armrest`) |
| `adjustable` | `504` | `No` | `No` | — |
| `set_of` | `415` | `<n>` (e.g. `2`, `3`, `4`) | `Set of <n>` (e.g. `Set of 2`, `Set of 3`, `Set of 4`) | Synonyms: `Pack of <n>, <n>-Pack, Set of <Word>` (no `Piece` overlap with `piece_set`) |

---

## 3. File 1: `attribute-option.xlsx`

- **Sheet:** `in`
- **Columns:**
  `ATTRIBUTE_ID`, `ATTRIBUTE_CODE`, `FRONTEND_LABEL`, `OPTION`, `SYNONYMS`, `AI_ADDED_SYNONYMS`
- **Rules:**
  1. Include all options for the **62** attributes from Magento (`eav_attribute_option` / `eav_attribute_option_value`, `set_of` distinct values from `catalog_product_entity_varchar`, plus the boolean rules above for `reclining`, `distress_finish`, and `adjustable`).
  2. **Preserve existing `SYNONYMS`** (including `collection_type`, `bed_size_measure`, `television_fit_size`), comma-separated.
  3. **AI-added / cleaned `SYNONYMS`:**
     - Added comma-separated title-matching synonyms for `< 100`-option attributes (`add_synonyms.py`), plus `material_type`, `rug_size`, `size`, `color` (`add_large_synonyms_and_dedup.py`), plus remaining missing options excluding `collection_type` such as `ptype`, `brand`, `style`, `material_group`, `upholstery_material` (`upgrade_remaining_synonyms.py`).
     - Replaced risky generic single-word pre-existing synonyms on `back_style`, `bed_type`, `chair_design`, `chair_type`, `leg_style`, `living_room_chair_type`, `number_of_drawers`, `product_design`, `storage_options`, `table_top_shape`, and `wood_tone` with title-safe compound/specific synonyms (`clean_generic_synonyms.py`).
     - **Zero-collision rule:** No AI-added synonym may match any existing `OPTION` value (case-insensitive) of the same `ATTRIBUTE_CODE` or its own `OPTION`.
     - **Flag column:** `AI_ADDED_SYNONYMS` is set to `Yes` on every row where synonyms were added or updated by AI; blank otherwise.
     - **`collection_type`:** Skipped for AI synonym generation.

---

## 4. File 2: `enabled_products.xlsx`

- **Sheet:** `Enabled Products`
- **Columns (69 total):**
  - **8 Base Columns:** `PRODUCT ID`, `PRODUCT NAME`, `CATEGORY ID`, `PRODUCT CATEGORY`, `PRODUCT CATEGORY PATH`, `BRAND`, `WEB ID`, `PRODUCT URL`
  - **61 Attribute Columns:** all `REQUESTED_CODES` (`layred-attributes.txt` + `color_gen`, `material_group`, `number_of_blades`, `piece_set`; `brand` is in `BRAND`).
- **Rules:**
  - Built from enabled products (`status = 1`) in Magento (`158,738` rows).
  - Resolves `int`, `text` (comma-separated option IDs), and `varchar` (`set_of`, `fireplace_option`, `television_fit_size`, etc.) values to human-readable option labels.
  - Applies the Section 2 boolean/Yes-No label rules (`Reclining`, `Distress Finish`, `Adjustable`, `No`).

---

## 5. File 3: `1sb-category_attributes.xlsx`

- **Sheets:**
  - `attributes` (14 columns: `Index` + the 13 category-attribute columns)
  - `Sheet2` (13 columns without `Index`, filtered to `TYPE = 'specific'`)
- **Columns:**
  `Index`, `CATEGORY ID`, `CATEGORY`, `ITEM COUNT`, `ATTRIBUTE ID`, `ATTRIBUTE NAME`, `ATTRIBUTE ITEM COUNT`, `ATTRIBUTE ITEM %`, `TYPE`, `POSITION`, `TOLERATE`, `PLACEHOLDER ID`, `PLACEHOLDER`, `ALLOW SINGLE`
- **Rules:**
  - Computed from `enabled_products.xlsx` across all **62** attributes (`ATTRIBUTE ITEM COUNT > 0` per category; `ATTRIBUTE ITEM % = round(ATTRIBUTE ITEM COUNT / ITEM COUNT * 100, 2)`).
  - **`TYPE`:** Preserves existing `TYPE` (`general` vs `specific`); for newly added attributes, `general` if assigned across `>= max(30, 25% of categories)` categories, otherwise `specific`.
  - **`POSITION`:** Sequential category-wise position (`1, 2, 3, ...`), preserving existing relative order and appending new attributes ordered by `ATTRIBUTE ITEM COUNT` descending.
  - **`TOLERATE`:** `1` for `color` (`221`), `color_gen` (`390`), `material_type` (`220`), `material_group` (`441`), and `style` (`219`); `0` for all others.
  - **`PLACEHOLDER ID` / `PLACEHOLDER`:** For `ptype` (`217`), set to the matching `*_type` attribute present in the same category (`bed_type` `218`, `chair_type` `467`, `living_room_chair_type` `483`, `clock_type` `270`, `corner_type` `364`, `desk_type` `484`, `mattress_type` `292`); blank otherwise.
  - **`ALLOW SINGLE`:** `1` for single-select (`select` / `boolean`) attributes plus `bed_size` (`253`) and `bed_size_measure` (`240`); `0` for `multiselect`.

---

## 6. Regeneration Pipeline (Execution Order)

To regenerate all three files into `product_name_parser/data/` from Magento export `steps/` directories, run:

```bash
python product_name_parser/scripts/run_all.py \
  --old-steps-dir /path/to/primary/steps \
  --new-steps-dir /path/to/secondary/steps
```

Execution order inside `run_all.py`:

1. `product_name_parser/scripts/update_attribute_options.py`
2. `product_name_parser/scripts/add_synonyms.py`
3. `product_name_parser/scripts/add_large_synonyms_and_dedup.py`
4. `product_name_parser/scripts/upgrade_remaining_synonyms.py`
5. `product_name_parser/scripts/clean_generic_synonyms.py`
6. `product_name_parser/scripts/build_enabled_products.py`
7. `product_name_parser/scripts/update_category_attributes.py`

See [`README.md`](./README.md) for environment variables and partial-run options.
