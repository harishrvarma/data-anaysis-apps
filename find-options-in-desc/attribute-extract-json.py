import argparse
import csv
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests

# Ollama Endpoint Configuration
OLLAMA_URL = "http://192.168.0.19:11434/api/generate"
MODEL_NAME = "gemma4-26b-64k"  # Default model for structured attribute extraction
NUM_WORKERS = 1            # Parallel worker threads (set to 1 to avoid VRAM overload and timeouts)
OLLAMA_TIMEOUT = 300       # HTTP request timeout in seconds (increased from 60 to prevent timeout errors)

# Directories & File Paths
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CA_YES_FILE = os.path.join(BASE_DIR, "c-a-yes.csv")
AO_FILE = os.path.join(BASE_DIR, "a-o.csv")
CAO_FILE = os.path.join(BASE_DIR, "c-a-o.csv")
A_FILE = os.path.join(BASE_DIR, "a.csv")
DESC_FILE = os.path.join(BASE_DIR, "description.csv")
OUTPUT_FILE = os.path.join(BASE_DIR, "attribute-extract-json.csv")

# Thread locks for output writing and logging
file_lock = threading.Lock()
print_lock = threading.Lock()

# Attribute name normalization mapping across files
ATTRIBUTE_ALIASES = {
    "color group": "color",
    "color": "color",
    "storage options": "storage",
    "storage": "storage",
    "wood type": "wood species",
    "wood species": "wood species",
}



def thread_safe_print(msg):
    """Thread-safe stdout printing."""
    with print_lock:
        print(msg)


def clean_concatenated_text(text):
    """Format and separate concatenated words missing spaces (e.g. 'coatBox' -> 'coat Box', 'requiredOptional' -> 'required Optional')."""
    if not text:
        return ""
    # Add space between a lowercase letter/digit and an uppercase letter
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    # Add space between punctuation/symbols and an adjacent letter if missing
    text = re.sub(r"([a-zA-Z0-9])([.,;:!])([a-zA-Z])", r"\1\2 \3", text)
    return text


def normalize_attr(name):
    """Normalize attribute name for consistent lookup."""
    clean = name.strip().lower()
    return ATTRIBUTE_ALIASES.get(clean, clean)


def load_category_attribute_selection(file_path):
    """
    Load category selection and category-specific enabled attributes from c-a-yes.csv.
    Categories where Check == 'Yes' are enabled.
    Returns:
        cat_attr_map: dict of category -> list of enabled attribute names
        valid_cats: set of enabled category names
    """
    cat_attr_map = {}
    valid_cats = set()
    if not os.path.exists(file_path):
        thread_safe_print(f"Error: Category attribute selection file not found at {file_path}")
        return cat_attr_map, valid_cats

    with open(file_path, mode="r", encoding="utf-8-sig", errors="replace") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames
        if not headers or "Category" not in headers or "Check" not in headers:
            thread_safe_print(f"Error: Invalid headers in {file_path}")
            return cat_attr_map, valid_cats

        attr_cols = [h for h in headers if h not in ("Category", "Check")]

        for row in reader:
            cat = row.get("Category", "").strip()
            check = row.get("Check", "").strip()
            if cat and check.lower() == "yes":
                valid_cats.add(cat)
                enabled_attrs = []
                for attr_col in attr_cols:
                    val = row.get(attr_col, "").strip()
                    if val.lower() == "yes":
                        enabled_attrs.append(attr_col)
                cat_attr_map[cat] = enabled_attrs
                cat_attr_map[cat.lower()] = enabled_attrs

    thread_safe_print(f"Loaded {len(valid_cats)} valid categories with Check='Yes' from {file_path}")
    for cat in valid_cats:
        attrs = cat_attr_map.get(cat, [])
        thread_safe_print(f" - Category '{cat}': {len(attrs)} enabled attributes: {attrs}")

    return cat_attr_map, valid_cats


def load_attribute_types(file_path):
    """Load attribute definitions and types (option, text, boolean) from a.csv."""
    attr_types = {}
    if not os.path.exists(file_path):
        thread_safe_print(f"Warning: Attribute definition file not found at {file_path}")
        return attr_types

    with open(file_path, mode="r", encoding="utf-8-sig", errors="replace") as f:
        reader = csv.DictReader(f)
        for row in reader:
            attr = row.get("attributes", "").strip()
            a_type = row.get("type", "").strip().lower()
            if attr and a_type:
                attr_types[normalize_attr(attr)] = a_type
                attr_types[attr] = a_type

    thread_safe_print(f"Loaded {len(attr_types)} attribute types from {file_path}")
    return attr_types


def load_attributes_and_options(file_path):
    """
    Load global attribute frontend_labels and their valid options from a-o.csv (Fallback / 2nd Priority).
    Returns:
        attribute_order: list of unique frontend_label names in order
        attribute_options_map: dict of attribute_norm -> list of allowed options
    """
    attribute_order = []
    attribute_options_map = {}

    if not os.path.exists(file_path):
        thread_safe_print(f"Error: Attribute-options file not found at {file_path}")
        return attribute_order, attribute_options_map

    with open(file_path, mode="r", encoding="utf-8-sig", errors="replace") as f:
        reader = csv.DictReader(f)
        for row in reader:
            label = row.get("frontend_label", "").strip()
            option = row.get("option", "").strip()

            if not label:
                continue

            norm_label = normalize_attr(label)
            if label not in attribute_order and norm_label not in [normalize_attr(x) for x in attribute_order]:
                attribute_order.append(label)

            if norm_label not in attribute_options_map:
                attribute_options_map[norm_label] = []

            if option and option not in attribute_options_map[norm_label]:
                attribute_options_map[norm_label].append(option)

    thread_safe_print(f"Loaded {len(attribute_order)} unique attributes from {file_path}")
    return attribute_order, attribute_options_map


def load_category_attribute_options(file_path):
    """
    Load category-specific attribute options from c-a-o.csv (1st Priority).
    Returns cao_map: dict of (category_lower, attribute_norm) -> list of unique option strings.
    """
    cao_map = {}
    if not os.path.exists(file_path):
        thread_safe_print(f"Warning: Category option file not found at {file_path}")
        return cao_map

    with open(file_path, mode="r", encoding="utf-8-sig", errors="replace") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames
        if not headers:
            return cao_map

        category_col = headers[0]
        attr_cols = headers[1:]

        for row in reader:
            cat = row.get(category_col, "").strip()
            if not cat:
                continue
            cat_key = cat.lower()

            for col in attr_cols:
                raw_val = row.get(col, "").strip()
                if not raw_val:
                    continue

                attr_key = normalize_attr(col)
                map_key = (cat_key, attr_key)

                if map_key not in cao_map:
                    cao_map[map_key] = []

                options_list = []
                if raw_val.startswith("[") and raw_val.endswith("]"):
                    try:
                        parsed = json.loads(raw_val)
                        if isinstance(parsed, list):
                            options_list = [str(x).strip() for x in parsed if str(x).strip()]
                    except Exception:
                        options_list = [x.strip() for x in raw_val.split(",") if x.strip()]
                else:
                    options_list = [x.strip() for x in raw_val.split(",") if x.strip()]

                for opt in options_list:
                    if opt and opt not in cao_map[map_key]:
                        cao_map[map_key].append(opt)

    thread_safe_print(f"Loaded category-specific options for {len(cao_map)} category-attribute pairs from {file_path}")
    return cao_map


def get_effective_attribute_options(category, attribute_name, cao_map, ao_map):
    """
    Determine attribute options using 2-tier priority cascade:
    1st Priority: Category-specific options from c-a-o.csv
    2nd Priority: Global options from a-o.csv
    """
    cat_key = category.strip().lower()
    attr_key = normalize_attr(attribute_name)

    # 1st Priority: c-a-o.csv
    cat_opts = cao_map.get((cat_key, attr_key), [])
    if cat_opts:
        return cat_opts

    # 2nd Priority: a-o.csv
    global_opts = ao_map.get(attr_key, [])
    return global_opts


def get_already_processed_web_ids(output_file):
    """Read already processed Web Id values from attribute-extract-json.csv to resume."""
    processed = set()
    if not os.path.exists(output_file):
        return processed

    try:
        with open(output_file, mode="r", encoding="utf-8", errors="replace") as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames:
                return processed

            web_id_key = None
            for key in reader.fieldnames:
                if key.lower().replace(" ", "").replace("_", "") == "webid":
                    web_id_key = key
                    break

            if not web_id_key:
                return processed

            for row in reader:
                val = row.get(web_id_key, "").strip()
                if val:
                    processed.add(val)
    except Exception as e:
        thread_safe_print(f"Warning: Error reading existing output file for resume: {e}")

    thread_safe_print(f"Resume check: Found {len(processed)} already processed Web Ids in {output_file}")
    return processed


def build_json_llm_prompt(short_desc, long_desc, category, attributes, cao_map, ao_map, attr_types_map):
    """Build structured LLM prompt strictly constrained to provided Short Description and Long Description."""
    attr_instructions = []
    for attr in attributes:
        a_type = attr_types_map.get(attr.lower(), attr_types_map.get(attr, "option"))
        if a_type == "boolean":
            attr_instructions.append(f"- '{attr}' (boolean): Options are ['Yes', 'No']. Determine strictly from description context.")
        elif a_type == "text":
            attr_instructions.append(f"- '{attr}' (text): Directly extract measurement with units/numbers from text.")
        else:
            opts = get_effective_attribute_options(category, attr, cao_map, ao_map)
            if opts:
                opts_str = ", ".join(opts[:20])
                if len(opts) > 20:
                    opts_str += f", +{len(opts) - 20} more"
                attr_instructions.append(f"- '{attr}' (option): Pre-defined [{opts_str}]. Select one or more matching predefined options ONLY if explicitly stated or unambiguously described in the product text. If no predefined option matches and the text explicitly describes another valid value for this attribute, return that value and set is_new='yes'. Do NOT invent, normalize, or infer new values from collection names, marketing language, or category knowledge.")
            else:
                attr_instructions.append(f"- '{attr}' (option): Extract/infer matching option string strictly supported by description text.")

    attr_block = "\n".join(attr_instructions)

    short_snippet = clean_concatenated_text(short_desc).strip()
    long_snippet = clean_concatenated_text(long_desc).strip()

    prompt = f"""You are an expert Furniture Product Attribute Extraction Engine specializing in furniture product catalogs.
Your task is to extract requested attributes for category '{category}' from product's 'Short Description' and 'Long Description'.

Product Information:
Short Description: {short_snippet}
Long Description: {long_snippet}

Requested Attributes:
{attr_block}

## STRICT SOURCE CONSTRAINTS (CRITICAL)
- Extract and infer values ONLY AND EXCLUSIVELY from the provided Short Description and Long Description text above.
- DO NOT use outside assumptions, general category knowledge, or unmentioned facts.
- If an attribute is NOT explicitly mentioned or clearly implied within the provided text, you MUST return "option": "NOT FOUND" and "reason": "".
- NEVER guess an option simply because a product belongs to a category (e.g., do NOT assume a bed has drawers or is made of wood unless the text specifically states or clearly implies it).
- The "reason" field MUST quote or directly summarize the specific supporting sentence from the provided description text. NEVER write reasons stating that an attribute was guessed or assumed from category knowledge.

## EVIDENCE VALIDATION (CRITICAL)

Every extracted option MUST be fully supported by the accompanying reason. The reason alone should be sufficient for another reviewer to verify the extracted value. If the reason does not directly support the value, return "option":"NOT FOUND"

Examples
GOOD
Text:
Storage footboard features cedar lining.

Result:
Storage Options = Storage

BAD
Text:
Part of Arch Salvage Collection

Result:
Style = Arch
(Collection names are not furniture styles.)

BAD
Text:
Parchment finish

Result:
Color = Parchment
(Finish is not necessarily Color.)

## Extraction Strategy
For every requested attribute:
1. Search for an explicit value in Short Description or Long Description.
2. If not found, identify synonyms, alternate spellings, abbreviations, and equivalent furniture terminology present in the text.
3. If still not found, understand the semantic meaning of surrounding sentences in the provided text and determine if attribute is clearly implied.
4. Use complete context of both descriptions instead of relying on isolated keywords.
5. Apply furniture domain knowledge ONLY to interpret provided descriptions. Never introduce unsupported facts.
6. If multiple values clearly apply from the text, return all distinct values.
7. If the value cannot be determined from the provided text with reasonable confidence, return "NOT FOUND".
8. Do NOT infer from category, collection names, marketing text, or product type.
   Examples:
   - Collection name ≠ Style
   - Finish ≠ Color
   - Bed Size ≠ Foundation Required
   - Veneer ≠ Solid Wood
   - Drawers mentioned ≠ Drawer count

## Semantic Understanding
Understand furniture terminology, synonyms, abbreviations, and implied meanings from text:
- Grey → Gray
- RAF → Right Arm Facing
- LAF → Left Arm Facing
- Hidden Storage → Storage
- Open Shelving → Shelves
- Button Tufting → Tufted
- Upholstered Headboard → Upholstered
- Includes Wooden Slats → With Slats = Yes
- Requires Box Spring → Box Spring Required = Yes
- No Foundation Needed → Foundation Required = No

## Attribute Rules
- boolean: Boolean attributes require explicit evidence. Return Yes only if explicitly supported. Return No only if explicitly states absence. Otherwise return NOT FOUND. Examples: Includes slats (Yes), No slats included (No), Nothing mentioned (NOT FOUND).
- text: Directly extract measurement or numeric value. Preserve measurements/units exactly as written in text. Never convert units.
- option: Take matching pre-defined options. If you are not able to find a pre-defined option for an attribute, provide another option related to attribute from description text understanding.
- Numeric attributes (Drawers, Shelves, Doors, Pieces) should return only numeric value.
- Weight should refer to product weight, not shipping weight.
- Wood Species should return specific wood species when available.

Output Format:
Return ONLY valid JSON mapping each requested attribute name to an object with keys "option", "reason", and "is_new":
{{
  "Attribute Name": {{
    "option": "extracted string or list of strings",
    "reason": "supporting sentence from description",
    "is_new": "yes/no/partial"
  }}
}}
- "is_new": 'yes' if option value is derived from outside input pre-defined options, 'no' if every option comes from input pre-defined attribute_options, 'partial' if some do.
- If no value found in the text for an attribute, set "option": "NOT FOUND", "reason": "", "is_new": "no".

JSON Output:
"""
    return prompt


def extract_partial_json_pairs(text):
    """Fallback extractor for key-value pairs if LLM JSON response cut off mid-generation."""
    results = {}
    if not text:
        return results

    pattern = re.compile(
        r'"([^"]+)":\s*\{\s*"(?:option|option_found|value)":\s*(?:"([^"]*)"|(\[[^\]]*\])),\s*"reason":\s*"([^"]*)"(?:,\s*"is_new":\s*"([^"]*)")?\s*\}',
        re.DOTALL,
    )
    for match in pattern.finditer(text):
        attr_name = match.group(1)
        opt_str = match.group(2) if match.group(2) is not None else match.group(3)
        reason_str = match.group(4) or ""
        is_new_str = match.group(5) or "no"
        results[attr_name] = {
            "option": opt_str,
            "reason": reason_str,
            "is_new": is_new_str,
        }

    return results


def parse_json_from_text(text):
    """Robustly parse JSON object from text even if truncated or wrapped in markdown."""
    text = text.strip()
    if not text:
        return None

    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except Exception:
        pass

    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(1))
            if isinstance(data, dict):
                return data
        except Exception:
            pass

    start_idx = text.find("{")
    end_idx = text.rfind("}")
    if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
        json_str = text[start_idx : end_idx + 1]
        try:
            data = json.loads(json_str)
            if isinstance(data, dict):
                return data
        except Exception:
            pass

    partial_data = extract_partial_json_pairs(text)
    if partial_data:
        return partial_data

    return None


def sanitize_extracted_option(opt):
    """
    Sanitize extracted option value.
    Filters out 'NOT FOUND', 'NONE', 'N/A', empty strings from strings or lists.
    Returns:
        cleaned_opt: string or list of valid option strings, or "NOT FOUND" if invalid/empty.
        is_valid: True if valid option(s) found, False if "NOT FOUND".
    """
    invalid_tokens = {"not found", "none", "n/a", "not specified", "null", "undefined", ""}

    if opt is None:
        return "NOT FOUND", False

    # First clean bracketed list strings if any
    opt = clean_option_value(opt)

    if isinstance(opt, list):
        valid_items = [str(x).strip() for x in opt if str(x).strip() and str(x).strip().lower() not in invalid_tokens]
        if not valid_items:
            return "NOT FOUND", False
        elif len(valid_items) == 1:
            return valid_items[0], True
        else:
            return valid_items, True
    else:
        val_str = str(opt).strip()
        if not val_str or val_str.lower() in invalid_tokens:
            return "NOT FOUND", False
        return val_str, True


def compute_is_new(extracted_val, pre_defined_options):
    """
    Calculate is_new flag:
    - 'yes' if option value comes from outside input attribute_options.
    - 'partial' if some options match and some do not.
    - 'no' if every option comes from input attribute_options or if value is 'NOT FOUND'.
    """
    if not extracted_val or extracted_val == "NOT FOUND":
        return "no"

    invalid_tokens = {"not found", "none", "n/a", "not specified", "null", "undefined", ""}

    if isinstance(extracted_val, list):
        clean_list = [x for x in extracted_val if str(x).strip() and str(x).strip().lower() not in invalid_tokens]
        if not clean_list:
            return "no"
        if not pre_defined_options:
            return "yes"
        norm_predefined = {opt.strip().lower() for opt in pre_defined_options if opt.strip()}
        matched_count = 0
        for item in clean_list:
            if str(item).strip().lower() in norm_predefined:
                matched_count += 1
        if matched_count == len(clean_list):
            return "no"
        elif matched_count == 0:
            return "yes"
        else:
            return "partial"
    else:
        val_str = str(extracted_val).strip()
        if not val_str or val_str.upper() == "NOT FOUND" or val_str.lower() in invalid_tokens:
            return "no"
        if not pre_defined_options:
            return "yes"
        norm_predefined = {opt.strip().lower() for opt in pre_defined_options if opt.strip()}
        if val_str.lower() in norm_predefined:
            return "no"
        else:
            return "yes"


def clean_option_value(opt):
    """If opt is a stringified JSON array or comma-separated bracketed string, convert it to a native Python list."""
    if isinstance(opt, str):
        opt_s = opt.strip()
        if opt_s.startswith("[") and opt_s.endswith("]"):
            try:
                parsed = json.loads(opt_s)
                if isinstance(parsed, list):
                    return [str(x).strip() for x in parsed if str(x).strip()]
            except Exception:
                inner = opt_s[1:-1].replace('"', '').replace("'", "")
                items = [x.strip() for x in inner.split(",") if x.strip()]
                if items:
                    return items
    return opt


def is_invalid_guess_reason(reason):
    """Check if the reasoning indicates an ungrounded guess or category assumption outside product text."""
    if not reason:
        return False
    r_lower = reason.lower()
    invalid_triggers = [
        "not mentioned", "not explicitly mentioned", "assumed from", "assumed based on",
        "category knowledge", "general knowledge", "guessed", "unspecified", "not specified",
        "not provided in text", "inferred from category"
    ]
    return any(trigger in r_lower for trigger in invalid_triggers)


def normalize_llm_json_response(raw_text, category, attributes, cao_map, ao_map):
    """
    Parse LLM response and ensure exact JSON schema for each attribute:
    {
      "option": value_or_array,
      "reason": reason_string,
      "is_new": "yes" | "partial" | "no"
    }
    """
    cleaned_response = {}
    found_count = 0

    parsed_data = parse_json_from_text(raw_text) or {}

    for attr in attributes:
        predefined_opts = get_effective_attribute_options(category, attr, cao_map, ao_map)
        item = parsed_data.get(attr)

        if item is None:
            cleaned_response[attr] = {
                "option": "NOT FOUND",
                "reason": "",
                "is_new": "no"
            }
        elif isinstance(item, dict):
            raw_opt = item.get("option") if "option" in item else (item.get("option_found") or item.get("value") or "NOT FOUND")
            reason = item.get("reason", "")

            # Guard against ungrounded guesses
            if is_invalid_guess_reason(reason):
                raw_opt = "NOT FOUND"
                reason = ""

            opt, is_valid = sanitize_extracted_option(raw_opt)
            if not is_valid:
                reason = ""
                is_new = "no"
            else:
                is_new = compute_is_new(opt, predefined_opts)
                found_count += 1

            cleaned_response[attr] = {
                "option": opt,
                "reason": reason,
                "is_new": is_new
            }
        elif isinstance(item, list):
            opt, is_valid = sanitize_extracted_option(item)
            if not is_valid:
                cleaned_response[attr] = {
                    "option": "NOT FOUND",
                    "reason": "",
                    "is_new": "no"
                }
            else:
                is_new = compute_is_new(opt, predefined_opts)
                found_count += 1
                cleaned_response[attr] = {
                    "option": opt,
                    "reason": "Extracted from description text",
                    "is_new": is_new
                }
        else:
            opt, is_valid = sanitize_extracted_option(item)
            if not is_valid:
                cleaned_response[attr] = {
                    "option": "NOT FOUND",
                    "reason": "",
                    "is_new": "no"
                }
            else:
                is_new = compute_is_new(opt, predefined_opts)
                found_count += 1
                cleaned_response[attr] = {
                    "option": opt,
                    "reason": "Extracted from description text",
                    "is_new": is_new
                }

    return cleaned_response, found_count


def call_ollama(ollama_url, model_name, prompt, timeout=OLLAMA_TIMEOUT):
    """Invoke Ollama API with timeout and error handling."""
    payload = {
        "model": model_name,
        "prompt": prompt,
        "format": "json",
        "stream": False,
        "system": "You are a furniture attribute extraction expert. Use only information explicitly supported by the description. Do not infer unsupported attributes. Return valid JSON only.",
        "options": {
            "temperature": 0,
            "top_k": 1,
            "top_p": 0.1,
            "repeat_penalty": 1.0,
            "seed": 42,
            "num_predict": 1024,
            "num_ctx": 4096,
        },
    }

    try:
        response = requests.post(ollama_url, json=payload, timeout=timeout)
        response.raise_for_status()
        result = response.json()
        raw_text = result.get("response", "").strip()
        return raw_text, "Success"
    except Exception as e:
        return "", f"Error: {e}"


def process_single_product(row, fieldnames, web_id_col, valid_categories, cat_attr_map, cao_map, ao_map, attr_types_map, writer, outfile, item_idx, model_name, timeout=OLLAMA_TIMEOUT):
    """Process a single product row into 1 output CSV row with request_prompt, response_json, and status."""
    cat = row.get("Category", "").strip()
    if cat not in valid_categories and cat.lower() not in cat_attr_map:
        return None

    attributes = cat_attr_map.get(cat, cat_attr_map.get(cat.lower(), []))
    if not attributes:
        return None

    prod_name = row.get("Product Name", "")
    short_desc = row.get("Original Short Description", "")
    long_desc = row.get("Original Long Description", "")
    web_id_val = row.get(web_id_col, "") if web_id_col else ""

    thread_safe_print(f"[{item_idx}] Processing product: {prod_name[:45]}... (Web ID: {web_id_val} | Category: {cat} | Attrs: {len(attributes)})")

    prompt = build_json_llm_prompt(short_desc, long_desc, cat, attributes, cao_map, ao_map, attr_types_map)

    start_t = time.time()
    raw_response, status_msg = call_ollama(OLLAMA_URL, model_name, prompt, timeout=timeout)
    elapsed = time.time() - start_t

    if status_msg == "Success":
        cleaned_json, found_count = normalize_llm_json_response(raw_response, cat, attributes, cao_map, ao_map)
        response_json_str = json.dumps(cleaned_json, indent=2)
        status_str = f"Success ({found_count}/{len(attributes)} mapped)"

        thread_safe_print(f"   -> Finished '{prod_name[:30]}' in {elapsed:.2f}s | Status: {status_str}")

        out_row = {col: row.get(col, "") for col in fieldnames}
        out_row["request_prompt"] = prompt
        out_row["response_json"] = response_json_str
        out_row["status"] = status_str

        with file_lock:
            writer.writerow(out_row)
            outfile.flush()

        return web_id_val
    else:
        status_str = f"Failure: {status_msg}"
        thread_safe_print(f"   -> Finished '{prod_name[:30]}' in {elapsed:.2f}s | Status: {status_str} (Not saved to CSV, will retry on next run)")
        return None


def main():
    parser = argparse.ArgumentParser(description="Furniture Product Attribute Extraction (JSON Single-Row Output Pipeline)")
    parser.add_argument("--test", type=int, default=0, help="Run in benchmark mode for N products.")
    parser.add_argument("--model", type=str, default=MODEL_NAME, help=f"Ollama model to use (default: {MODEL_NAME}).")
    parser.add_argument("--workers", type=int, default=NUM_WORKERS, help=f"Number of parallel worker threads (default: {NUM_WORKERS}).")
    parser.add_argument("--timeout", type=int, default=OLLAMA_TIMEOUT, help=f"Ollama HTTP request timeout in seconds (default: {OLLAMA_TIMEOUT}).")
    parser.add_argument("--output", type=str, default=OUTPUT_FILE, help=f"Output CSV path (default: {OUTPUT_FILE}).")
    args = parser.parse_args()

    model_name = args.model
    num_workers = args.workers
    request_timeout = args.timeout
    test_limit = args.test
    output_file = args.output

    thread_safe_print(f"Starting single-row JSON attribute extraction pipeline:")
    thread_safe_print(f" - Model: {model_name}")
    thread_safe_print(f" - Workers: {num_workers}")
    thread_safe_print(f" - Timeout: {request_timeout}s")
    thread_safe_print(f" - Output File: {output_file}")
    if test_limit > 0:
        thread_safe_print(f" - Mode: BENCHMARK TEST MODE (processing {test_limit} products)")

    cat_attr_map, valid_categories = load_category_attribute_selection(CA_YES_FILE)
    if not valid_categories:
        thread_safe_print("No valid categories loaded from c-a-yes.csv. Exiting.")
        return

    attr_types_map = load_attribute_types(A_FILE)
    _, attribute_options_map = load_attributes_and_options(AO_FILE)
    cao_map = load_category_attribute_options(CAO_FILE)

    if not os.path.exists(DESC_FILE):
        thread_safe_print(f"Error: Base description file not found at {DESC_FILE}")
        return

    processed_web_ids = get_already_processed_web_ids(output_file)
    file_exists = os.path.exists(output_file) and os.path.getsize(output_file) > 0

    with open(DESC_FILE, mode="r", encoding="utf-8-sig", errors="replace") as infile:
        reader = csv.DictReader(infile)
        fieldnames = reader.fieldnames
        if not fieldnames:
            thread_safe_print("Error: description.csv has no header.")
            return

        web_id_col = None
        for col in fieldnames:
            if col.lower().replace(" ", "").replace("_", "") == "webid":
                web_id_col = col
                break

        out_fieldnames = list(fieldnames) + ["request_prompt", "response_json", "status"]

        mode = "a" if file_exists else "w"
        with open(output_file, mode=mode, encoding="utf-8", newline="") as outfile:
            writer = csv.DictWriter(outfile, fieldnames=out_fieldnames)

            if not file_exists:
                writer.writeheader()
                outfile.flush()

            matched_products = []
            for row in reader:
                cat = row.get("Category", "").strip()
                if cat not in valid_categories and cat.lower() not in cat_attr_map:
                    continue

                web_id_val = row.get(web_id_col, "").strip() if web_id_col else ""
                if web_id_val and web_id_val in processed_web_ids:
                    continue

                matched_products.append(row)

                if test_limit > 0 and len(matched_products) >= test_limit:
                    break

            total_to_process = len(matched_products)
            thread_safe_print(f"Found {total_to_process} products to process.")

            start_batch_t = time.time()
            completed_count = 0

            with ThreadPoolExecutor(max_workers=num_workers) as executor:
                futures = [
                    executor.submit(
                        process_single_product,
                        row,
                        fieldnames,
                        web_id_col,
                        valid_categories,
                        cat_attr_map,
                        cao_map,
                        attribute_options_map,
                        attr_types_map,
                        writer,
                        outfile,
                        idx + 1,
                        model_name,
                        request_timeout,
                    )
                    for idx, row in enumerate(matched_products)
                ]

                for future in as_completed(futures):
                    try:
                        res = future.result()
                        if res:
                            completed_count += 1
                    except Exception as e:
                        thread_safe_print(f"Worker thread error: {e}")

            batch_elapsed = time.time() - start_batch_t

    thread_safe_print(f"\n================ STATS ================")
    thread_safe_print(f" - Model Used:        {model_name}")
    thread_safe_print(f" - Worker Threads:    {num_workers}")
    thread_safe_print(f" - Products Processed: {completed_count}")
    thread_safe_print(f" - Total Time Taken:  {batch_elapsed:.2f} seconds")
    if completed_count > 0:
        sec_per_prod = batch_elapsed / completed_count
        prod_per_min = (completed_count / batch_elapsed) * 60
        thread_safe_print(f" - Average Speed:     {sec_per_prod:.2f} sec/product")
        thread_safe_print(f" - Throughput Rate:   {prod_per_min:.1f} products/minute")
    thread_safe_print(f"=======================================\n")


if __name__ == "__main__":
    main()
