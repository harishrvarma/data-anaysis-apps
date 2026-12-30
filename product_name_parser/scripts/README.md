# Primary Input XLSX Generator Scripts

Scripts to generate and update the 3 primary input Excel files inside `product_name_parser/data/`:

1. `data/attribute-option.xlsx`
2. `data/enabled_products.xlsx`
3. `data/1sb-category_attributes.xlsx`

See [`finalized-attributes.md`](./finalized-attributes.md) for the full 62-attribute specification, boolean/label rules, synonym rules, and sheet schemas.

## Files

| File | Role | Output |
|---|---|---|
| `run_all.py` | Orchestrator that runs all steps (or one stage) in sequence | All 3 files below |
| `_paths.py` | Shared path & env var configuration (defaults to `../data/`) | — |
| `update_attribute_options.py` | Builds options & boolean rules for all 62 attributes (preserves existing synonyms) | `data/attribute-option.xlsx` |
| `add_synonyms.py` | Adds AI synonyms for `< 100`-option attributes + `AI_ADDED_SYNONYMS` flag | `data/attribute-option.xlsx` |
| `add_large_synonyms_and_dedup.py` | Adds synonyms for `material_type`, `rug_size`, `size`, `color` + zero-collision dedup | `data/attribute-option.xlsx` |
| `upgrade_remaining_synonyms.py` | Adds synonyms for remaining missing options (excluding `collection_type`) | `data/attribute-option.xlsx` |
| `clean_generic_synonyms.py` | Replaces risky generic single-word synonyms with title-safe synonyms | `data/attribute-option.xlsx` |
| `build_enabled_products.py` | Assembles enabled products (`status = 1`) with resolved labels | `data/enabled_products.xlsx` |
| `update_category_attributes.py` | Computes category-wise attribute stats, `TYPE`, `POSITION`, `TOLERATE`, `PLACEHOLDER`, `ALLOW SINGLE` | `data/1sb-category_attributes.xlsx` |
| `finalized-attributes.md` | Specification document for attributes, labels, synonyms, and schemas | Docs |

## Environment Variables

All outputs default to `product_name_parser/data/`. Scripts that read exported Magento JSON step files require:

| Variable | CLI Flag on `run_all.py` | Required By | Description |
|---|---|---|---|
| `PNP_OLD_STEPS_DIR` | `--old-steps-dir` | Steps 1, 6, 7 | Primary Magento export `steps/` directory |
| `PNP_NEW_STEPS_DIR` | `--new-steps-dir` | Steps 1, 6 | Secondary Magento export `steps/` directory |
| `PNP_DATA_DIR` | `--data-dir` | Optional (all) | Override output/input directory (default: `../data`) |
| `PNP_LAYERED_TXT` | `--layered-txt` | Optional (1, 7) | Override optional `layred-attributes.txt` (falls back to built-in 62-attribute list) |

## Usage

### Full pipeline (recommended)
```bash
python product_name_parser/scripts/run_all.py \
  --old-steps-dir /path/to/primary/steps \
  --new-steps-dir /path/to/secondary/steps
```

### Partial runs
```bash
# Regenerate attribute-option.xlsx only (steps 1-5)
python product_name_parser/scripts/run_all.py --only attributes \
  --old-steps-dir /path/to/primary/steps \
  --new-steps-dir /path/to/secondary/steps

# Regenerate attribute-option.xlsx and 1sb-category_attributes.xlsx (skip 40 MB enabled_products.xlsx)
python product_name_parser/scripts/run_all.py --skip-products \
  --old-steps-dir /path/to/primary/steps \
  --new-steps-dir /path/to/secondary/steps

# Regenerate enabled_products.xlsx only (step 6)
python product_name_parser/scripts/run_all.py --only products \
  --old-steps-dir /path/to/primary/steps \
  --new-steps-dir /path/to/secondary/steps

# Regenerate 1sb-category_attributes.xlsx only (step 7)
python product_name_parser/scripts/run_all.py --only categories \
  --old-steps-dir /path/to/primary/steps

# Dry-run / test into a separate directory without overwriting data/
python product_name_parser/scripts/run_all.py \
  --data-dir /tmp/pnp_test_data \
  --old-steps-dir /path/to/primary/steps \
  --new-steps-dir /path/to/secondary/steps
```

## Notes
- No database credentials are stored in these scripts; they operate on exported Magento step JSON files (`<step>/output.txt`).
- Re-running `update_attribute_options.py` preserves existing `SYNONYMS` already present in `data/attribute-option.xlsx`.
- Re-running `update_category_attributes.py` preserves existing `TYPE` and relative `POSITION` order already present in `data/1sb-category_attributes.xlsx`.
