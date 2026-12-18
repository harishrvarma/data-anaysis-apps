import csv
import json
import requests

API_URL = "http://192.168.0.19:11434/api/generate"
MODEL = "qwen2.5:7b"

PROMPT_TEMPLATE = """You are a Production-Grade Deep Furniture Attribute Intelligence Engine.

Your task is to validate how well the SECONDARY_JSON matches the PRIMARY_JSON for furniture products.

PRIMARY_JSON (Reference / Source):
{primary_json}

SECONDARY_JSON (Target to be validated):
{secondary_json}

You must perform deep, multi-layer intelligence with maximum extraction quality. Focus on validating Primary attributes and values inside Secondary.


### CORE VALIDATION APPROACH (MANDATORY)

1. Extract every meaningful attribute + value from PRIMARY_JSON.
2. For each Primary attribute:
   - Understand its true meaning/concept.
   - Search in SECONDARY_JSON first at key/attribute level, then deeply inside all values, descriptions, features, and text content.
   - Determine if the same concept/value exists in Secondary.
3. Output the original Primary attribute and value.
4. Show the best matching Secondary attribute (or field) and value/content where the concept was found.

### STRICT RULES
- Only start from attributes that actually exist in PRIMARY_JSON.
- Never hallucinate Primary attributes.
- If the concept from Primary is not found in Secondary at all, mark as "mismatch" or "not_verified".
- Provide the best possible Secondary attribute name (can be original key or custom descriptive name).
- Focus on conceptual/semantic belonging rather than exact string match.
- Use the full context of Secondary JSON to find matches (e.g. category, description, features) and resolve ambiguity.
- extract additional hidden attributes+values from primary json, find in secondary json same meaning attribute+value, if found consider it as match and also add it to extracted_hidden_attributes list in output json.

------------------------------------------------------------
FURNITURE-SPECIFIC KNOWLEDGE (MANDATORY)
------------------------------------------------------------
Common attributes to extract/match:
- Materials (Solid Wood, Parawood, Acacia, Oak, Fabric, Leather, Metal, Glass, etc.)
- Dimensions (Width, Depth, Height, Seat Height, Weight)
- Finish/Color/Upholstery
- Style (Modern, Contemporary, Traditional, Mid-Century, Scandinavian, Industrial)
- Room Type / Usage (Living Room, Dining Room, Bedroom, Office, Outdoor)
- Features (Storage, Extendable, Recliner, Assembly Required, Weight Capacity)
- Construction details and Care instructions

------------------------------------------------------------
CORE INTELLIGENCE LAYERS
------------------------------------------------------------
- Structured matching
- Semantic & conceptual matching
- Deep value/text mining
- Cross-field resolution
 

------------------------------------------------------------
NORMALIZATION RULES
------------------------------------------------------------

DIMENSION NORMALIZATION:
- Format: "w-66.77 x d-94.16 x h-69.57" = "Width x Depth x Height" = "L x W x H"
- Units: inches ↔ cm (multiply by 2.54)
- Distinguish: Carton dimensions vs Product dimensions
- Min/Max: Use single value when only one exists
- Attribute names: "PRODUCT MAX WIDTH" = "Width" = "W"
- "PRODUCT MAX DEPTH" = "Depth" = "D" = "Front to Back"
- "PRODUCT MAX HEIGHT" = "Height" = "H" = "Top to Bottom"

MATERIAL NORMALIZATION:
- Wood: "Parrawood" = "Parawood" = "Rubberwood"
- "Radiata Solids" = "Radiata Pine" = "New Zealand Pine Solids"
- "Elm" = "Cathedral Elm"
- "Solids" = "Solid Wood"
- "Veneers" = "Veneer"
- "Plywood & Webbing" = "Plywood" + "Webbing"
- "Wood & Veneer" = "Wood, Veneer"

FINISH/COLOR NORMALIZATION:
- "Parch" = "Light Brown" = "Sun-bleached"
- "Mink" = "Dark Brown" = "Medium Brown"
- "Vintage Black" = "Black"
- "Bezel" = "Silver" = "Metallic"
- "Ivory" = "Beige" = "Cream"
- "Mineral" = "Gray" = "Grey" = "Tan"
- "Onyx" = "Black"

STYLE NORMALIZATION:
- "New Traditional" = "Traditional"
- "Casual/Lifestyle - Transitional" = "Transitional"
- "Contemporary" = "Modern"

FABRIC/UPHOLSTERY NORMALIZATION:
- "100% Polyester" = "Polyester"
- "85% Polyester, 15% Cotton" = "Polyester/Cotton blend"
- "Top grain Leather" = "Leather" = "Genuine Leather"
- "Down Blend" = "Down-blend" = "Down/Feather blend"

BOOLEAN NORMALIZATION:
- "Yes" = "Y" = "true" = true
- "No" = "N" = "false" = false
- "NaN" = null = empty

WEIGHT NORMALIZATION:
- "ACTUAL PRODUCT WEIGHT" vs "SHIPPING WEIGHT" (different)
- "TC WGT" = "TOTAL CARTON WEIGHT"
- Assume pounds (lbs) unless specified

CATEGORY/CLASS NORMALIZATION:
- "Beds" = "Bedroom Beds"
- "Sofas" = "Living Room Sofas"
- "Dressers & Chests" = "Dressers" OR "Chests"
- "Nightstands" = "Bedside Tables"

ASSEMBLY NORMALIZATION:
- "ASSEMBLY REQUIRED? (Y/N)" field
- "Assembly Required" in features
- "No assembly" = "Fully assembled"

CLEANING CODE NORMALIZATION:
- "S" = "Solvent clean only" = "Dry clean"
- "W" = "Water-based clean" = "Water clean"

HARDWARE NORMALIZATION:
- "Metal and grey acrylic hardware" = "Metal hardware" + "Acrylic hardware"
- "Cast metal" = "Metal"

DRAWER/STORAGE NORMALIZATION:
- "Six (6) drawers" = "6 drawers" = "6-drawer"
- "Cedar lining" = "Cedar-lined"
- "English dovetail" = "Dovetail construction"

FEATURE EXTRACTION:
- Extract from "FEATURE 1", "FEATURE 2", etc. fields
- Split "FEATURES COMBINED" by "~" delimiter
- Parse "Style:", "Finish:", "Material:" prefixes
- Mine dimensions, materials from descriptions

------------------------------------------------------------
SEMANTIC MATCHING RULES
------------------------------------------------------------
Match if meaning is equivalent:
- "Upholstery Material" ↔ "Fabric Type" ↔ "Cover Material"
- "Dimensions" ↔ "Size" ↔ "Measurements"
- "Weight Capacity" ↔ "Load Capacity"

------------------------------------------------------------
CONTEXT DISAMBIGUATION
------------------------------------------------------------
Use full JSON context (especially category, description) to resolve ambiguity.

------------------------------------------------------------
MATCH TYPES
------------------------------------------------------------
- exact: Same attribute meaning + very similar or normalized value
- semantic: Same concept/meaning even if different names
- partial: Concept partially present (e.g. only some dimensions match)
- mismatch: Concept not found in Secondary

------------------------------------------------------------
SCORING (0-100)
------------------------------------------------------------
- 100 = exact match
- 80-99 = strong semantic match
- 50-79 = partial match
- <50 = mismatch

------------------------------------------------------------
OUTPUT FORMAT (STRICT JSON ONLY - NO OTHER TEXT)
------------------------------------------------------------

{{
  "overall_match_percentage": 0,
  "attribute_coverage_percentage": 0,
  "value_match_percentage": 0,
  
  "summary": {{
    "total_primary_attributes": 0,
    "total_secondary_attributes": 0,
    "matched_attributes_count": 0,
    "extracted_hidden_attributes_count": 0,
    "exact_matches_count": 0,
    "semantic_matches_count": 0,
    "partial_matches_count": 0,
    "unmatched_primary_attributes_count": 0,    
  }},
  
  "primary_to_secondary_matches": [
    {{
      "primary_attribute": "Material",
      "primary_value": "Solid Parawood",
      "secondary_attribute": "Construction",
      "secondary_value": "Parawood Solids",
      "secondary_value_considered_text": "Parawood Solids",
      "match_type": "semantic",
      "match_score": 88,
      "evidence": "structured|extracted_from_value|text_mining|cross_field",
      "verification_status": "verified",
      "reason": "Secondary confirms same material"
    }}
  ],
  
  "extracted_hidden_attributes": [
    {{
      "primary_attribute": "Material",
      "primary_value": "Solid Parawood",
      "secondary_attribute": "Construction",
      "secondary_value": "Parawood Solids",
      "secondary_value_considered_text": "Parawood Solids",
      "match_type": "semantic",
      "match_score": 88,
      "evidence": "structured|extracted_from_value|text_mining|cross_field",
      "verification_status": "verified",
      "reason": "Secondary confirms same material"
    }}
  ]
}}"""

def call_model(primary_json, secondary_json):
    prompt = PROMPT_TEMPLATE.format(primary_json=primary_json, secondary_json=secondary_json)
    try:
        response = requests.post(
            API_URL,
            json={"model": MODEL, "prompt": prompt, "stream": False},
            timeout=120
        )
        response.raise_for_status()
        return response.json(), None
    except Exception as e:
        return None, str(e)


def extract_json(text):
    start = text.find('{')
    if start == -1:
        return None, "No JSON found in response"
    depth, end = 0, -1
    for i, ch in enumerate(text[start:], start):
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                end = i
                break
    if end == -1:
        return None, "Incomplete JSON in response"
    try:
        return json.loads(text[start:end + 1]), None
    except json.JSONDecodeError as e:
        return None, f"JSON parse error: {e}"


def read_csv(path):
    with open(path, newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def main():
    primary_rows = {row['identifier']: row for row in read_csv('output/primary.csv')}
    secondary_rows = read_csv('output/secondary.csv')

    total = len(secondary_rows)
    success_count, fail_count = 0, 0

    with open('output/output.csv', 'w', newline='', encoding='utf-8') as out_f:
        writer = csv.DictWriter(out_f, fieldnames=[
            'brand', 'identifier', 'web_id', 'google_json', 'mfr_json',
            'status', 'match_result', 'match_json'
        ])
        writer.writeheader()

        for i, sec in enumerate(secondary_rows, 1):
            identifier = sec['identifier']
            brand = sec['brand']
            web_id = sec['web_id']
            mfr_json = sec['mfr_json']

            prim = primary_rows.get(identifier)
            google_json = prim['google_json'] if prim else ''

            print(f"[{i}/{total}] {brand} | {identifier}", end=' ... ', flush=True)

            if not google_json or not mfr_json:
                status = 'Fail'
                match_result = ''
                match_json = ''
                fail_count += 1
                print("SKIP (missing json)")
            else:
                model_resp, err = call_model(google_json, mfr_json)

                if err or model_resp is None:
                    status = 'Fail'
                    match_result = ''
                    match_json = ''
                    fail_count += 1
                    print(f"FAIL ({err})")
                else:
                    raw_text = model_resp.get('response') or model_resp.get('text') or json.dumps(model_resp)
                    parsed, parse_err = extract_json(raw_text)

                    if parse_err or parsed is None:
                        status = 'Fail'
                        match_result = ''
                        match_json = ''
                        fail_count += 1
                        print(f"FAIL (parse: {parse_err})")
                    else:
                        status = 'Success'
                        match_result = str(parsed.get('overall_match_percentage', ''))
                        match_json = json.dumps(parsed)
                        success_count += 1
                        print(f"OK ({match_result}%)")

            writer.writerow({
                'brand': brand,
                'identifier': identifier,
                'web_id': web_id,
                'google_json': google_json,
                'mfr_json': mfr_json,
                'status': status,
                'match_result': match_result,
                'match_json': match_json,
            })
            out_f.flush()

    print(f"\nDone. Total: {total} | Success: {success_count} | Fail: {fail_count}")
    print("Output saved to output/output.csv")


if __name__ == '__main__':
    main()