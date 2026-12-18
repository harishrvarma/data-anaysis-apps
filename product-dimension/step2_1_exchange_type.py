import pandas as pd
from dimension_cleaner import extract_dimension
from swap_issue_detector import is_close
from step3_compare import ROUND_DIFF_THRESHOLD

MFR_COLS = ["m_height", "m_width", "m_depth", "identifier"]


def exchange_by_dimension(dc):
    if "exchange_type" not in dc.columns:
        dc["exchange_type"] = ""

    dc["exchange_type"] = dc["exchange_type"].fillna("").astype(object)

    for _, group in dc.groupby("web_id", sort=False):
        indices = group.index.tolist()
        locked = set()

        for i in indices:
            if i in locked:
                continue
            if str(dc.at[i, "exchange_type"]).strip().lower() not in ("", "nan"):
                continue

            h = extract_dimension(dc.at[i, "height"])
            w = extract_dimension(dc.at[i, "width"])
            d = extract_dimension(dc.at[i, "depth"])
            if h is None:
                continue

            exact_j = threshold_j = None

            for j in indices:
                if str(dc.at[j, "exchange_type"]).strip().lower() not in ("", "nan"):
                    continue
                mh = extract_dimension(dc.at[j, "m_height"])
                mw = extract_dimension(dc.at[j, "m_width"])
                md = extract_dimension(dc.at[j, "m_depth"])
                if mh is None:
                    continue
                if h == mh and w == mw and d == md:
                    exact_j = j
                    break

            if exact_j is None:
                for j in indices:
                    if str(dc.at[j, "exchange_type"]).strip().lower() not in ("", "nan"):
                        continue
                    mh = extract_dimension(dc.at[j, "m_height"])
                    mw = extract_dimension(dc.at[j, "m_width"])
                    md = extract_dimension(dc.at[j, "m_depth"])
                    if mh is None:
                        continue
                    if is_close(h, mh, ROUND_DIFF_THRESHOLD) and is_close(w, mw, ROUND_DIFF_THRESHOLD) and is_close(d, md, ROUND_DIFF_THRESHOLD):
                        threshold_j = j
                        break

            if exact_j is not None:
                j, label = exact_j, "dimension"
            elif threshold_j is not None:
                j, label = threshold_j, "threshold_dimension"
            else:
                continue

            if i != j:
                for col in MFR_COLS:
                    dc.at[i, col], dc.at[j, col] = dc.at[j, col], dc.at[i, col]
            dc.at[i, "exchange_type"] = label
            locked.add(i)

    return dc


def exchange_by_dimension_partially(dc):
    if "exchange_type" not in dc.columns:
        dc["exchange_type"] = ""

    dc["exchange_type"] = dc["exchange_type"].fillna("").astype(object)

    for _, group in dc.groupby("web_id", sort=False):
        indices = group.index.tolist()
        locked = set()

        for i in indices:
            if i in locked:
                continue
            if str(dc.at[i, "exchange_type"]).strip().lower() not in ("", "nan"):
                continue

            h = extract_dimension(dc.at[i, "height"])
            w = extract_dimension(dc.at[i, "width"])
            d = extract_dimension(dc.at[i, "depth"])
            if h is None:
                continue

            exact_j = threshold_j = None

            for j in indices:
                if j == i:
                    continue
                if str(dc.at[j, "exchange_type"]).strip().lower() not in ("", "nan"):
                    continue
                mh = extract_dimension(dc.at[j, "m_height"])
                mw = extract_dimension(dc.at[j, "m_width"])
                md = extract_dimension(dc.at[j, "m_depth"])
                if mh is None:
                    continue
                if h == mh and w == mw and d == md:
                    exact_j = j
                    break

            if exact_j is None:
                for j in indices:
                    if j == i:
                        continue
                    if str(dc.at[j, "exchange_type"]).strip().lower() not in ("", "nan"):
                        continue
                    mh = extract_dimension(dc.at[j, "m_height"])
                    mw = extract_dimension(dc.at[j, "m_width"])
                    md = extract_dimension(dc.at[j, "m_depth"])
                    if mh is None:
                        continue
                    if is_close(h, mh, ROUND_DIFF_THRESHOLD) and is_close(w, mw, ROUND_DIFF_THRESHOLD) and is_close(d, md, ROUND_DIFF_THRESHOLD):
                        threshold_j = j
                        break

            if exact_j is not None:
                j, label = exact_j, "dimension_partial"
            elif threshold_j is not None:
                j, label = threshold_j, "threshold_dimension_partial"
            else:
                continue

            if i != j:
                for col in MFR_COLS:
                    dc.at[i, col], dc.at[j, col] = dc.at[j, col], dc.at[i, col]
            dc.at[i, "exchange_type"] = label
            locked.add(i)

    return dc


def drop_unmatched_rows(dc):
    drop_indices = []
    is_empty = dc["exchange_type"].astype(str).str.strip().str.lower().isin(("", "nan"))

    for _, group in dc.groupby("web_id", sort=False):
        if len(group) == 1:
            continue
        non_empty_idx = group.index[~is_empty[group.index]]
        empty_idx = group.index[is_empty[group.index]]
        if len(non_empty_idx) > 0 and len(empty_idx) > 0:
            drop_indices.extend(empty_idx.tolist())

    return dc.drop(index=drop_indices).reset_index(drop=True)


def main():
    dc = pd.read_csv("output/dimension_compare.csv", low_memory=False, dtype={"web_id": str})
    dc["exchange_type"] = ""
    dc = exchange_by_dimension(dc)
    dc = exchange_by_dimension_partially(dc)
    dc = drop_unmatched_rows(dc)
    dc.to_csv("output/dimension_compare.csv", index=False)
    print(f"Done. exchange_type column added. {len(dc)} rows.")


if __name__ == "__main__":
    main()
