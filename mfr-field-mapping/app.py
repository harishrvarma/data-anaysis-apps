"""
app.py
------
Match each field_code in version-field.csv against attributes loaded from attribute.csv.

Suffix & Space Handling:
  - Trailing numeric suffixes (e.g. '_0', '_1', '_2', '-0', '#1') are stripped
    (e.g., 'FRAME MATERIAL_0' -> 'FRAME MATERIAL').
  - Spaces, underscores, hyphens, slashes, and punctuation are completely ignored in normalization
    (e.g., 'FRAME MATERIAL', 'FRAME_MATERIAL', 'Frame Material' -> 'FRAMEMATERIAL').

Separator / Segment Matching:
  Targets like 'BASE, FRAME MATERIAL_0' or 'COLOR / FINISH' are split by separators
  (comma, slash, semicolon) into individual segments.
  Both the full target string and individual segments are evaluated against attributes.

Multi-match row repetition:
  If a field_code matches N attributes, the row is repeated N times in report.csv.

Match Types:
  - Exact Match : normalized(target or segment) == normalized(field)
  - Match       : normalized(field) in normalized(target or segment)
  - Alias Match : normalized(alias) in normalized(target or segment)
  - No Match    : none of the above

Exclude filter:
  If normalized(exclude_term) in normalized(target), that attribute will be skipped.

Output: report.csv - copy of version-field.csv + match_field, match_string, match_type
"""

import csv
import os
import re

# ─────────────────────────────────────────────────────────────────────────────
# PATHS
# ─────────────────────────────────────────────────────────────────────────────
BASE_DIR       = os.path.dirname(os.path.abspath(__file__))
ATTRIBUTE_FILE = os.path.join(BASE_DIR, "attribute.csv")
VERSION_FILE   = os.path.join(BASE_DIR, "version-field.csv")
REPORT_FILE    = os.path.join(BASE_DIR, "report.csv")


def strip_suffix(text: str) -> str:
    """
    Strips trailing numeric suffixes like _0, _1, -0, -1, #1, etc.
    e.g., 'FRAME MATERIAL_0' -> 'FRAME MATERIAL'
    """
    if not text:
        return ""
    return re.sub(r'[_#\s-]+[0-9]+$', '', str(text).strip())


def normalize(text: str) -> str:
    """
    Strips trailing numeric suffixes, removes spaces, dashes, slashes,
    underscores, punctuation, and converts to UPPERCASE.
    e.g., 'FRAME MATERIAL_0' -> 'FRAMEMATERIAL'
          'Frame Material' -> 'FRAMEMATERIAL'
    """
    if not text:
        return ""
    cleaned = strip_suffix(text)
    return re.sub(r'[^a-zA-Z0-9]', '', cleaned).upper()


# ─────────────────────────────────────────────────────────────────────────────
# STEP 1 -- Load attributes from attribute.csv (Read-only)
# ─────────────────────────────────────────────────────────────────────────────

def load_attributes():
    """
    Reads attribute.csv and returns a list of dicts:
      { field, aliases:[str], exclude:[str], type }
    """
    attributes = []
    with open(ATTRIBUTE_FILE, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            field = row.get("field", "").strip()
            if not field:
                continue
            aliases  = [a.strip() for a in row.get("aliases", "").split(",") if a.strip()]
            excludes = [e.strip() for e in row.get("exclude", "").split(",") if e.strip()]
            attr_type = row.get("type", "string").strip().lower()
            attributes.append({
                "field"  : field,
                "aliases": aliases,
                "exclude": excludes,
                "type"   : attr_type,
            })
    return attributes


# ─────────────────────────────────────────────────────────────────────────────
# STEP 2 -- Multi-match logic with suffix, space & separator awareness
# ─────────────────────────────────────────────────────────────────────────────

def find_matches(field_code, attributes):
    """
    Returns a list of match dicts:
      [ {"match_field": f, "match_string": s, "match_type": t}, ... ]
    If no attribute matches, returns 1 dict with match_type = 'No Match'.
    """
    fc_raw  = str(field_code).strip()
    fc_norm = normalize(fc_raw)

    if not fc_norm:
        return [{"match_field": "", "match_string": "", "match_type": "No Match"}]

    # Split target by separators (comma, slash, semicolon)
    raw_segments = [s.strip() for s in re.split(r'[,;/]', fc_raw) if s.strip()]
    norm_segments = [normalize(s) for s in raw_segments]

    matches = []

    for attr in attributes:
        field      = attr["field"]
        field_norm = normalize(field)
        aliases    = attr["aliases"]
        excludes   = attr["exclude"]

        # ── 1. Exclude check ────────────────────────────────────────────────
        excluded = False
        for ex in excludes:
            ex_norm = normalize(ex)
            if ex_norm and ex_norm in fc_norm:
                excluded = True
                break
        if excluded:
            continue

        # ── 2. Exact Match (Full target OR any comma/slash segment) ─────────
        matched_exact = False
        if fc_norm == field_norm:
            matches.append({
                "match_field" : field,
                "match_string": strip_suffix(fc_raw),
                "match_type"  : "Exact Match",
            })
            matched_exact = True
        else:
            for raw_seg, norm_seg in zip(raw_segments, norm_segments):
                if norm_seg == field_norm:
                    matches.append({
                        "match_field" : field,
                        "match_string": strip_suffix(raw_seg),
                        "match_type"  : "Exact Match",
                    })
                    matched_exact = True
                    break

        if matched_exact:
            continue

        # ── 3. Match (field_code or any segment contains field name) ────────
        matched_field_contains = False
        if field_norm and field_norm in fc_norm:
            matches.append({
                "match_field" : field,
                "match_string": field,
                "match_type"  : "Match",
            })
            matched_field_contains = True
        else:
            for norm_seg in norm_segments:
                if field_norm and field_norm in norm_seg:
                    matches.append({
                        "match_field" : field,
                        "match_string": field,
                        "match_type"  : "Match",
                    })
                    matched_field_contains = True
                    break

        if matched_field_contains:
            continue

        # ── 4. Alias Match (field_code or any segment contains an alias) ─────
        best_alias = None
        best_len = 0

        all_targets_norm = [fc_norm] + norm_segments
        for alias in aliases:
            alias_norm = normalize(alias)
            if not alias_norm:
                continue
            for t_norm in all_targets_norm:
                if alias_norm in t_norm:
                    if len(alias_norm) > best_len:
                        best_alias = alias
                        best_len = len(alias_norm)

        if best_alias:
            matches.append({
                "match_field" : field,
                "match_string": best_alias,
                "match_type"  : "Alias Match",
            })

    if not matches:
        return [{"match_field": "", "match_string": "", "match_type": "No Match"}]

    return matches


# ─────────────────────────────────────────────────────────────────────────────
# STEP 3 -- Generate report.csv
# ─────────────────────────────────────────────────────────────────────────────

def generate_report(attributes):
    """Read version-field.csv, apply matching using attributes, write report.csv."""
    try:
        with open(VERSION_FILE, newline="", encoding="utf-8-sig") as f_in:
            reader = csv.DictReader(f_in)
            src_fields = list(reader.fieldnames or [])
            out_fields = src_fields + ["match_field", "match_string", "match_type"]

            total_src_rows = 0
            total_out_rows = 0
            multi_matched_source_rows = 0

            counts = {
                "Exact Match": 0,
                "Match"      : 0,
                "Alias Match": 0,
                "No Match"   : 0,
            }

            with open(REPORT_FILE, "w", newline="", encoding="utf-8") as f_out:
                writer = csv.DictWriter(f_out, fieldnames=out_fields)
                writer.writeheader()

                for row in reader:
                    total_src_rows += 1
                    field_code = row.get("field_code", "")
                    matches = find_matches(field_code, attributes)

                    if len(matches) > 1:
                        multi_matched_source_rows += 1

                    for m in matches:
                        total_out_rows += 1
                        out_row = dict(row)
                        out_row["match_field"]  = m["match_field"]
                        out_row["match_string"] = m["match_string"]
                        out_row["match_type"]   = m["match_type"]
                        writer.writerow(out_row)

                        mt = m["match_type"]
                        counts[mt] = counts.get(mt, 0) + 1

                    if total_src_rows % 2000 == 0:
                        print(f"  ... processed {total_src_rows:,} source rows")

        print(f"\n[OK] report.csv generated -> {REPORT_FILE}")
        print(f"\n== Summary =======================")
        print(f"  Source rows read       : {total_src_rows:,}")
        print(f"  Report rows written    : {total_out_rows:,}")
        print(f"  Multi-match source rows: {multi_matched_source_rows:,}")
        print(f"  ---------------------------------")
        print(f"  Exact Match rows       : {counts['Exact Match']:,}")
        print(f"  Match rows             : {counts['Match']:,}")
        print(f"  Alias Match rows       : {counts['Alias Match']:,}")
        print(f"  No Match rows          : {counts['No Match']:,}")
        print(f"==================================\n")

    except PermissionError:
        print(f"\n[ERROR] Permission denied for '{REPORT_FILE}'. Please close report.csv if it is open in Excel or another editor and re-run the script.\n")


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("\n=== Step 1: Loading attributes from attribute.csv ===")
    attributes = load_attributes()
    print(f"[OK] Loaded {len(attributes)} attributes directly from attribute.csv.")

    print("\n=== Step 2: Generating report.csv (Suffix & Space Aware) ===")
    generate_report(attributes)

    print("Done.")
