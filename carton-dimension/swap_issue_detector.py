import pandas as pd
from dimension_cleaner import extract_dimension

INPUT_FILE = "not_macthed_data.csv"
OUTPUT_FILE = "not_matched_with_swap_issues.csv"

DIMS = ["height", "width", "depth"]
M_DIMS = ["carton_height", "carton_width", "carton_length"]
ISSUE_COLS = ["height_issue", "width_issue", "depth_issue"]
SWAP_COLS = ["height_swap_issue", "width_swap_issue", "depth_swap_issue"]


def is_close(a, b, threshold=0.9):
    if a is None or b is None:
        return False
    return abs(a - b) <= threshold


def detect_swaps(row, round_diff_threshold=0.9):
    from itertools import permutations

    result = {"height_swap_issue": "", "width_swap_issue": "", "depth_swap_issue": ""}

    issue_count = sum(str(row.get(c, "")).strip().lower() == "yes" for c in ISSUE_COLS)
    if issue_count <= 1:
        return result

    vals = [extract_dimension(row.get(d)) for d in DIMS]
    m_vals = [extract_dimension(row.get(m)) for m in M_DIMS]

    valid = [i for i in range(3) if vals[i] is not None and m_vals[i] is not None and str(row.get(ISSUE_COLS[i], "")).strip().lower() == "yes"]
    if len(valid) < 2:
        return result

    v = [vals[i] for i in valid]
    mv = [m_vals[i] for i in valid]

    for perm in permutations(range(len(valid))):
        if perm == tuple(range(len(valid))):
            continue
        transformed = [mv[perm[k]] for k in range(len(valid))]
        if all(is_close(v[k], transformed[k], round_diff_threshold) for k in range(len(valid))):
            for k in range(len(valid)):
                if not is_close(v[k], mv[k], round_diff_threshold):
                    result[SWAP_COLS[valid[k]]] = "Yes"
            return result

    # Partial swap check: try all pairs within valid dims
    from itertools import combinations
    for i, j in combinations(range(len(valid)), 2):
        if is_close(v[i], mv[j], round_diff_threshold) and is_close(v[j], mv[i], round_diff_threshold):
            if not is_close(v[i], mv[i], round_diff_threshold) and not is_close(v[j], mv[j], round_diff_threshold):
                result[SWAP_COLS[valid[i]]] = "Yes"
                result[SWAP_COLS[valid[j]]] = "Yes"
                return result

    return result


def main():
    df = pd.read_csv(INPUT_FILE, dtype=str)
    df[SWAP_COLS] = ""

    for idx, row in df.iterrows():
        swap_result = detect_swaps(row)
        for col, val in swap_result.items():
            df.at[idx, col] = val

    df.to_csv(OUTPUT_FILE, index=False)
    print(f"✅ Output saved to {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
