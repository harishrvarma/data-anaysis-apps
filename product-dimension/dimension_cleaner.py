import math
import pandas as pd
import re


# -----------------------------
# Fraction Parser
# -----------------------------
def parse_fraction(value):
    """
    Convert:
    61.3/4 -> 61.75
    18.1/4 -> 18.25
    """
    try:
        if '/' in value:
            if '.' in value:
                whole, frac = value.split('.')
                num, denom = frac.split('/')
                return float(whole) + (float(num) / float(denom))
            else:
                num, denom = value.split('/')
                return float(num) / float(denom)
        return float(value)
    except:
        return None


def round1(x): return math.floor(x * 10 + 0.5) / 10


def extract_dimension(val):
    """
    Extract max numeric value from messy dimension string
    and round to 1 decimal

    FIXED CASES:
    - 18.1/4H -> 18.25
    - 18 1/4 -> 18.25
    - Keeps 16/22.5 unchanged behavior
    """
    if val is None or str(val).strip() == "":
        return None

    val = str(val)

    # Normalize unwanted text
    val = val.replace('"', ' ')
    val = val.replace('In.', ' ')
    val = val.replace('in', ' ')
    val = val.replace('H', ' ')
    val = val.replace('W', ' ')
    val = val.replace('D', ' ')

    values = []

    # -----------------------------
    # FIX 1: Handle decimal-style fractions (61.3/4, 18.1/4)
    # -----------------------------
    pattern_decimal_fraction = r'(\d+)\.(\d+)/(\d+)'
    for match in re.finditer(pattern_decimal_fraction, val):
        whole = float(match.group(1))
        num = float(match.group(2))
        denom = float(match.group(3))

        values.append(whole + (num / denom))

    val = re.sub(pattern_decimal_fraction, ' ', val)

    # -----------------------------
    # FIX 2: Handle whole + fraction (18 1/4)
    # -----------------------------
    pattern_whole_fraction = r'(\d+)\s+(\d+)/(\d+)'
    for match in re.finditer(pattern_whole_fraction, val):
        whole = float(match.group(1))
        num = float(match.group(2))
        denom = float(match.group(3))
        values.append(whole + (num / denom))

    val = re.sub(pattern_whole_fraction, ' ', val)

    # -----------------------------
    # EXISTING LOGIC (unchanged behavior)
    # -----------------------------

    # Replace separators
    val = re.sub(r'[-/~]', ' ', val)

    # Extract numeric tokens
    tokens = re.findall(r'\d+\.\d+|\d+/\d+|\d+', val)

    for token in tokens:
        parsed = parse_fraction(token)
        if parsed is not None:
            values.append(parsed)

    values = [v for v in values if v not in (None, 0, 0.0)]

    if not values:
        return None

    return round1(max(values))


# -----------------------------
# MAIN
# -----------------------------
def main():
    # 👉 Replace this list with your actual values
    input_values = [
        "45 - 49",
        '34.80"',
        "45 In.",
        "9H",
        "61.3/4H",
        "18.1/4H",
        "18 1/4",
        "22.343/ 24",
        "16/22.5 In.",
        "27/35",
        "Table:29.60 Chairs:19",
        "",
        None,
        60,
        21.26,
        21.22,
        21.25,
        21.2,
        21.3,
        '48~66',
        '48.23~66.45'
    ]

    results = []

    for val in input_values:
        cleaned = extract_dimension(val)
        results.append({
            "input_value": val,
            "cleaned_value": cleaned
        })

    df = pd.DataFrame(results)
    df.to_csv("output.csv", index=False)

    print("✅ output.csv generated")


if __name__ == "__main__":
    main()