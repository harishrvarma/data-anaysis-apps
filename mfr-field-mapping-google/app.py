"""
app.py
------
Qwen-8B LLM Powered Field Mapping & Verification Engine with Target Value Type Inference & Brand Name Lookup.

Stage 1: Fast Rule Engine (Exact Match, Substring Match, Alias Match, Disambiguation, Type Compatibility)
Stage 2: Qwen-8B LLM Reasoning Engine (transformers Qwen/Qwen3-8B-Instruct)
Stage 3: No Match Fallback

Outputs: report.xlsx (Sorted by match_field ascending, Light Yellow Header, Fixed Freeze Panes, 1.5 Row Height)
Columns: FIELD ID, BRAND NAME, FIELD CODE, POSITION,
         MATCH FIELD, MATCH TYPE, MATCH CONFIDENCE, ATTRIBUTE TYPE, REVIEW STATUS, ATTRIBUTE DESCRIPTION, REASONING
"""

import csv
import json
import os
import re
import openpyxl
from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
from openpyxl.utils import get_column_letter

# Try importing transformers and torch for Qwen-8B LLM
try:
    import torch
    from transformers import AutoTokenizer, AutoModelForCausalLM
    TRANSFORMERS_AVAILABLE = True
except ImportError:
    TRANSFORMERS_AVAILABLE = False

# ─────────────────────────────────────────────────────────────────────────────
# PATHS & CONFIG
# ─────────────────────────────────────────────────────────────────────────────
BASE_DIR       = os.path.dirname(os.path.abspath(__file__))
ATTRIBUTE_FILE = os.path.join(BASE_DIR, "attribute.csv")
VERSION_FILE   = os.path.join(BASE_DIR, "version-field.csv")
BRANDS_FILE    = os.path.join(BASE_DIR, "brands.csv")
REPORT_FILE    = os.path.join(BASE_DIR, "report.xlsx")
C_A_FILE       = os.path.join(BASE_DIR, "c-a.csv")
OUTPUT_DIR     = os.path.join(BASE_DIR, "output")
LLM_MODEL_NAME = "Qwen/Qwen3-8B-Instruct"

# Component Nouns, Material Qualifiers, and Modifier Keywords for Disambiguation
COMPONENT_NOUNS   = {
    'ARM', 'SEAT', 'BACK', 'BASE', 'DRAWER', 'MIRROR', 'TABLE', 'HEADBOARD',
    'FOOTREST', 'CUSHION', 'FRAME', 'HANDLE', 'TOP', 'RAIL', 'PILE', 'STORAGE',
    'WOOD', 'METAL', 'GLASS', 'FABRIC', 'LEATHER', 'MARBLE', 'BRASS', 'GOLD',
    'CHROME', 'PLASTIC', 'FOAM', 'VENEER', 'STEEL', 'IRON', 'STONE', 'ACRYLIC',
    'RATTAN', 'WICKER', 'PINE', 'OAK', 'WALNUT', 'MAHOGANY'
}
MODIFIER_KEYWORDS = {
    'COLOR', 'DEPTH', 'HEIGHT', 'WIDTH', 'MATERIAL', 'FINISH', 'TYPE', 'SIZE',
    'STYLE', 'THICKNESS', 'WEIGHT', 'DESIGN', 'SUPPORT', 'CARE', 'CLEANING'
}


def sanitize_filename(name: str) -> str:
    if not name:
        return "unnamed_brand"
    sanitized = re.sub(r'[\\/*?:"<>|]', '_', str(name)).strip()
    return sanitized if sanitized else "unnamed_brand"


def strip_suffix(text: str) -> str:
    if not text:
        return ""
    return re.sub(r'[_#\s-]+[0-9]+$', '', str(text).strip())


def normalize(text: str) -> str:
    if not text:
        return ""
    cleaned = strip_suffix(text)
    return re.sub(r'[^a-zA-Z0-9]', '', cleaned).upper()


def clean_words(text: str) -> str:
    if not text:
        return ""
    cleaned = strip_suffix(text)
    return re.sub(r'[^a-zA-Z0-9]+', ' ', cleaned).strip().upper()


def infer_target_type(field_code: str) -> str:
    fc_upper = str(field_code).upper().strip()
    if re.search(r'\?|\(Y/N\)|\(YES/NO\)|Y/N|YES/NO|\bIS\b|\bHAS\b|\bWITH\b', fc_upper) or fc_upper.endswith(('INCLUDED', 'REQUIRED', 'SUPPORT')):
        return "boolean"
    if re.search(r'\bNUMBER\s+OF\b|#\s*OF|\bQTY\b|\bQUANTITY\b|\bCOUNT\b|\bNO\s+OF\b|\bNUM\s+OF\b|\bPCS\b', fc_upper):
        return "count"
    if re.search(r'\(IN\)|\bINCHES\b|\bCM\b|\bFT\b|\bMM\b|\bLBS\b|\bKG\b|\bCUFT\b|\bOZ\b|\bHEIGHT\b|\bWIDTH\b|\bDEPTH\b|\bLENGTH\b|\bWEIGHT\b|\bDIMENSION\b', fc_upper):
        return "metric"
    return "text"


def is_type_mismatch(inferred_type: str, attr_obj: dict) -> bool:
    attr_field = attr_obj["field"].upper()

    if inferred_type == "count":
        if not attr_field.startswith("NUMBER OF") and attr_field not in ["NUMBER OF PIECES", "NUMBER OF CHAIRS"]:
            return True

    if inferred_type == "boolean":
        if any(dim in attr_field for dim in ["HEIGHT", "WIDTH", "DEPTH", "LENGTH", "WEIGHT", "THICKNESS"]):
            return True

    return False


def is_whole_word_match(target_text: str, attr_field: str) -> bool:
    target_words = re.findall(r'[A-Za-z0-9]+', strip_suffix(target_text).upper())
    attr_words   = re.findall(r'[A-Za-z0-9]+', strip_suffix(attr_field).upper())
    if not target_words or not attr_words:
        return False
    target_str = ' '.join(target_words)
    attr_str   = ' '.join(attr_words)
    pattern    = r'\b' + re.escape(attr_str) + r'\b'
    return bool(re.search(pattern, target_str))


def is_component_only_mismatch(fc_norm: str, field_norm: str) -> bool:
    if field_norm in COMPONENT_NOUNS:
        has_modifier = any(mod in fc_norm for mod in MODIFIER_KEYWORDS)
        if has_modifier:
            return True
    return False


def load_attributes():
    attributes = []
    attr_map = {}
    with open(ATTRIBUTE_FILE, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            field = row.get("field", "").strip()
            if not field:
                continue
            aliases   = [a.strip() for a in row.get("aliases", "").split(",") if a.strip()]
            excludes  = [e.strip() for e in row.get("exclude", "").split(",") if e.strip()]
            attr_type = row.get("type", "string").strip().lower()
            desc      = row.get("description", "").strip()
            
            attr_obj = {
                "field"      : field,
                "aliases"    : aliases,
                "exclude"    : excludes,
                "type"       : attr_type,
                "description": desc
            }
            attributes.append(attr_obj)
            attr_map[field] = attr_obj
    return attributes, attr_map


def load_brands():
    brand_map = {}
    if os.path.exists(BRANDS_FILE):
        with open(BRANDS_FILE, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                b_id   = row.get("brand_id", "").strip()
                b_name = row.get("brand_name", "").strip()
                if b_id:
                    brand_map[b_id] = b_name
    return brand_map


def load_qwen_model():
    if not TRANSFORMERS_AVAILABLE:
        print("[WARNING] transformers/torch not installed. Qwen LLM reasoning will be skipped.")
        return None, None
    try:
        print(f"\n=== Loading Qwen LLM Model ({LLM_MODEL_NAME}) ===")
        tokenizer = AutoTokenizer.from_pretrained(LLM_MODEL_NAME, trust_remote_code=True)
        model = AutoModelForCausalLM.from_pretrained(
            LLM_MODEL_NAME,
            torch_dtype=torch.float16 if torch.cuda.is_available() else torch.float32,
            device_map="auto" if torch.cuda.is_available() else None,
            trust_remote_code=True
        )
        print("[OK] Qwen LLM Model loaded successfully!")
        return tokenizer, model
    except Exception as e:
        print(f"[WARNING] Could not load Qwen model ({e}). Skipping LLM reasoning.")
        return None, None


def evaluate_with_qwen(tokenizer, model, field_code, candidate_attributes):
    if not tokenizer or not model:
        return None, "Rule evaluation"

    candidates_str = ", ".join([f'"{c}"' for c in candidate_attributes])
    prompt = f"""You are an expert E-Commerce Product Data Taxonomist.
Map the target field_code to the single best matching attribute from the candidate list.

Target field_code: "{field_code}"
Candidate Attributes: [{candidates_str}]

Rules:
- Select the single best attribute that represents the true meaning of "{field_code}".
- If "{field_code}" specifies a component color/depth/weight (e.g. ARM COLOR) and "Arm Color" is not in candidates, map to "Color", NOT "Arm".
- If no candidate matches, respond with "NO_MATCH".

Respond in JSON format only:
{{"match_field": "<selected_attribute>", "reasoning": "<short 1-sentence explanation>"}}"""

    try:
        messages = [{"role": "user", "content": prompt}]
        text = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        inputs = tokenizer([text], return_tensors="pt")
        if torch.cuda.is_available():
            inputs = inputs.to("cuda")

        outputs = model.generate(**inputs, max_new_tokens=128, temperature=0.1)
        response_text = tokenizer.decode(outputs[0][inputs.input_ids.shape[1]:], skip_special_tokens=True)

        json_match = re.search(r'\{.*\}', response_text, re.DOTALL)
        if json_match:
            data = json.loads(json_match.group(0))
            mf = data.get("match_field")
            reasoning = data.get("reasoning", "Qwen LLM decision.")
            if mf and mf in candidate_attributes:
                return mf, reasoning
    except Exception:
        pass

    return None, "LLM evaluation fallback"


def run_stage_1_rules(field_code, attributes):
    fc_raw  = str(field_code).strip()
    fc_norm = normalize(fc_raw)

    if not fc_norm:
        return [{
            "match_field"     : "",
            "match_type"      : "No Match",
            "match_confidence": "0%",
            "review_status"   : "NEEDS_REVIEW",
            "reasoning"       : "Empty field_code"
        }]

    inferred_type = infer_target_type(fc_raw)

    raw_segments  = [s.strip() for s in re.split(r'[,;/]', fc_raw) if s.strip()]
    norm_segments = [normalize(s) for s in raw_segments]

    matches = []

    for attr in attributes:
        field      = attr["field"]
        field_norm = normalize(field)
        aliases    = attr["aliases"]
        excludes   = attr["exclude"]

        # 1. Exclude filter check
        if any(normalize(ex) and normalize(ex) in fc_norm for ex in excludes):
            continue

        # 2. Type Compatibility check
        if is_type_mismatch(inferred_type, attr):
            continue

        # 3. Exact Match
        if fc_norm == field_norm or any(norm_seg == field_norm for norm_seg in norm_segments):
            matches.append({
                "match_field"     : field,
                "match_type"      : "Exact Match",
                "match_confidence": "100%",
                "review_status"   : "AUTO_APPROVED",
                "reasoning"       : "Exact normalized string match"
            })
            continue

        # 4. Substring Match (Whole Word Boundary Only)
        matched_word = is_whole_word_match(fc_raw, field) or any(is_whole_word_match(seg, field) for seg in raw_segments)
        if matched_word:
            if is_component_only_mismatch(fc_norm, field_norm):
                continue
            matches.append({
                "match_field"     : field,
                "match_type"      : "Match",
                "match_confidence": "90%",
                "review_status"   : "AUTO_APPROVED",
                "reasoning"       : f"Whole word containment match (inferred type: {inferred_type})"
            })
            continue

        # 5. Alias Match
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
                "match_field"     : field,
                "match_type"      : "Alias Match",
                "match_confidence": "85%",
                "review_status"   : "AUTO_APPROVED",
                "reasoning"       : f"Alias term match '{best_alias}'"
            })

    if matches:
        if len(matches) > 1:
            filtered = []
            for m in matches:
                m_norm = normalize(m["match_field"])
                if any(m_norm != normalize(other["match_field"]) and m_norm in normalize(other["match_field"]) for other in matches):
                    continue
                filtered.append(m)
            matches = filtered
        return matches

    return None  # Pass to Stage 2 / LLM


def generate_report(attributes, attr_map, brand_map, tokenizer, model):
    print("\n=== Step 3: Reading version-field.csv & running Stage 1 rules ===")
    with open(VERSION_FILE, newline="", encoding="utf-8-sig") as f_in:
        reader = csv.DictReader(f_in)
        raw_src_fields = list(reader.fieldnames or [])
        
        # Replace brand_id with brand_name in output fields
        src_fields = []
        for col in raw_src_fields:
            if col == "brand_id":
                src_fields.append("brand_name")
            else:
                src_fields.append(col)

        out_fields = src_fields + [
            "match_field",
            "match_type",
            "match_confidence",
            "attribute_type",
            "review_status",
            "attribute_description",
            "reasoning"
        ]
        all_source_rows = list(reader)

    unique_field_codes = list(set(r.get("field_code", "") for r in all_source_rows if r.get("field_code", "").strip()))
    print(f"[OK] Total source rows: {len(all_source_rows):,}, Unique field_codes: {len(unique_field_codes):,}")

    match_cache = {}
    unmatched_codes = []

    for fc in unique_field_codes:
        stage1_res = run_stage_1_rules(fc, attributes)
        if stage1_res is not None:
            match_cache[fc] = stage1_res
        else:
            unmatched_codes.append(fc)

    print(f"[OK] Stage 1 Rules matched {len(match_cache):,} unique field_codes. {len(unmatched_codes):,} remaining for Stage 2 LLM/Verification.")

    all_attr_names = [a["field"] for a in attributes]

    if unmatched_codes and tokenizer and model:
        print(f"\n=== Step 4: Qwen-8B LLM Reasoning Engine for {len(unmatched_codes):,} field_codes ===")
        for idx, fc in enumerate(unmatched_codes, 1):
            selected_field, reasoning = evaluate_with_qwen(tokenizer, model, fc, all_attr_names)
            if selected_field:
                match_cache[fc] = [{
                    "match_field"     : selected_field,
                    "match_type"      : "Semantic Match",
                    "match_confidence": "75%",
                    "review_status"   : "NEEDS_REVIEW",
                    "reasoning"       : f"Qwen-8B AI Reasoning: {reasoning}"
                }]
            else:
                match_cache[fc] = [{
                    "match_field"     : "",
                    "match_type"      : "No Match",
                    "match_confidence": "0%",
                    "review_status"   : "NEEDS_REVIEW",
                    "reasoning"       : "Evaluated by Qwen-8B (No attribute match)"
                }]
            if idx % 100 == 0 or idx == len(unmatched_codes):
                print(f"  ... processed {idx:,}/{len(unmatched_codes):,} field_codes with Qwen-8B")
    else:
        for fc in unmatched_codes:
            match_cache[fc] = [{
                "match_field"     : "",
                "match_type"      : "No Match",
                "match_confidence": "0%",
                "review_status"   : "NEEDS_REVIEW",
                "reasoning"       : "No Rule Match"
            }]

    print("\n=== Step 5: Assembling and sorting final output rows by match_field ascending ===")
    output_rows = []
    counts = {"Exact Match": 0, "Match": 0, "Alias Match": 0, "Semantic Match": 0, "No Match": 0}
    multi_matched_source_rows = 0

    for row in all_source_rows:
        field_code = row.get("field_code", "")
        matches = match_cache.get(field_code, [{
            "match_field"     : "",
            "match_type"      : "No Match",
            "match_confidence": "0%",
            "review_status"   : "NEEDS_REVIEW",
            "reasoning"       : ""
        }])

        if len(matches) > 1:
            multi_matched_source_rows += 1

        for m in matches:
            out_row = dict(row)

            # Map brand_id to brand_name
            b_id = str(row.get("brand_id", "")).strip()
            if "brand_id" in out_row:
                del out_row["brand_id"]
            out_row["brand_name"] = brand_map.get(b_id, b_id)

            mf = m["match_field"]
            attr_info = attr_map.get(mf, {})

            out_row["match_field"]           = mf
            out_row["match_type"]            = m["match_type"]
            out_row["match_confidence"]      = m.get("match_confidence", "")
            out_row["attribute_type"]        = attr_info.get("type", "")
            out_row["review_status"]         = m.get("review_status", "")
            out_row["attribute_description"] = attr_info.get("description", "")
            out_row["reasoning"]             = m.get("reasoning", "")
            output_rows.append(out_row)

            mt = m["match_type"]
            counts[mt] = counts.get(mt, 0) + 1

    # Sort ascending by match_field, then field_code
    output_rows.sort(key=lambda r: (r["match_field"].lower(), r.get("field_code", "").lower()))

    print("\n=== Step 6: Writing formatted report.xlsx ===")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Report"

    # Freeze header row
    ws.freeze_panes = "A2"

    # Styles
    yellow_fill   = PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")  # Light Yellow
    bold_font     = Font(bold=True, name="Calibri", size=11)
    center_valign = Alignment(vertical="center", horizontal="left")

    # Format headers: UPPERCASE with spaces instead of underscores
    formatted_headers = [col.replace("_", " ").upper() for col in out_fields]
    ws.append(formatted_headers)
    ws.row_dimensions[1].height = 25

    for col_idx in range(1, len(formatted_headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = yellow_fill
        cell.font = bold_font
        cell.alignment = center_valign

    # Write data rows with 1.5 row height (22.5 pt) & vertical center alignment
    for row_idx, r_dict in enumerate(output_rows, start=2):
        row_data = [r_dict.get(col, "") for col in out_fields]
        ws.append(row_data)
        ws.row_dimensions[row_idx].height = 22.5
        for col_idx in range(1, len(out_fields) + 1):
            ws.cell(row=row_idx, column=col_idx).alignment = center_valign

    for col_idx, col_name in enumerate(out_fields, start=1):
        max_len = max(len(str(r_dict.get(col_name, ""))) for r_dict in output_rows[:5000])
        max_len = max(max_len, len(col_name))
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 60)

    wb.save(REPORT_FILE)

    print(f"\n[OK] report.xlsx generated -> {REPORT_FILE}")
    print(f"\n== Summary =======================")
    print(f"  Source rows read       : {len(all_source_rows):,}")
    print(f"  Report rows written    : {len(output_rows):,}")
    print(f"  Multi-match source rows: {multi_matched_source_rows:,}")
    print(f"  ---------------------------------")
    print(f"  Exact Match rows       : {counts['Exact Match']:,}")
    print(f"  Match rows             : {counts['Match']:,}")
    print(f"  Alias Match rows       : {counts['Alias Match']:,}")
    print(f"  Semantic Match rows    : {counts['Semantic Match']:,}")
    print(f"  No Match rows          : {counts['No Match']:,}")
    print(f"==================================\n")


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("\n=== Step 1: Loading attributes from attribute.csv & brands from brands.csv ===")
    attributes, attr_map = load_attributes()
    brand_map = load_brands()
    print(f"[OK] Loaded {len(attributes)} attributes and {len(brand_map)} brands.")

    tokenizer, model = load_qwen_model()

    generate_report(attributes, attr_map, brand_map, tokenizer, model)

    print("Done.")

