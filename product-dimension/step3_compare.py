import pandas as pd
import os
from dimension_cleaner import extract_dimension
from swap_issue_detector import detect_swaps as _detect_swaps_row, SWAP_COLS, is_close

ROUND_DIFF_THRESHOLD = 1

def load_dimension_compare():
    return pd.read_csv("output/dimension_compare.csv", low_memory=False)

def detect_issues(dc):
    def issue(a, b):
        def compare(x, y):
            vx, vy = extract_dimension(x), extract_dimension(y)
            if vx is None and vy is None:
                return False

            if vx is None or vy is None:
                return True

            return True if not is_close(vx, vy, ROUND_DIFF_THRESHOLD) else False
        return pd.Series(["Yes" if compare(x, y) else "" for x, y in zip(a, b)])

    dc["height_issue"] = issue(dc["height"], dc["m_height"])
    dc["width_issue"] = issue(dc["width"], dc["m_width"])
    dc["depth_issue"] = issue(dc["depth"], dc["m_depth"])
    dc["is_match"] = ((dc[["height_issue", "width_issue", "depth_issue"]] == "Yes").any(axis=1)).map({True: "No", False: "Yes"})
    return dc

def add_item_match(dc):
    item_match = dc.groupby("web_id")["is_match"].transform(lambda x: "Yes" if (x == "Yes").all() else "No")
    dc["item_match"] = item_match
    return dc

def detect_swaps(dc):
    dc[SWAP_COLS] = dc.apply(lambda row: _detect_swaps_row(row, ROUND_DIFF_THRESHOLD), axis=1, result_type="expand")
    return dc

def reorder_columns(dc):
    return dc[["sku", "mpn", "part_number", "identifier", "visibility", "brand", "web_id", "mfg_id", "height", "m_height", "width", "m_width", "depth", "m_depth",
               "is_match", "item_match", "height_issue", "width_issue", "depth_issue", "height_swap_issue", "width_swap_issue", "depth_swap_issue"]]


def main():
    dc = load_dimension_compare()
    dc = detect_issues(dc)
    dc = add_item_match(dc)
    dc = detect_swaps(dc)
    dc = reorder_columns(dc)
    dc.to_csv("output/dimension_compare.csv", index=False)
    print(f"Done. output/dimension_compare.csv updated with is_match, issue and swap columns. {len(dc)} rows.")

if __name__ == "__main__":
    main()
