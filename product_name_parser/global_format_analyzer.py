"""Fast weighted-consensus Global Format analyzer from Sequence Present formats."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pandas as pd

from product_name_parser.file_handler import export_styled_xlsx


def _dedupe_preserve_order(items: Sequence[str]) -> List[str]:
    seen = set()
    out: List[str] = []
    for x in items:
        s = str(x or "").strip()
        if not s:
            continue
        low = s.lower()
        if low in seen:
            continue
        seen.add(low)
        out.append(s)
    return out


def analyze_category_global_format(
    category: str,
    seq_formats: List[Dict[str, Any]],
    min_occ_pct: float = 2.0,
) -> Dict[str, Any]:
    """Compute one consensus Global Format for `category` using Occurrence, WP_norm, and NW."""
    total_products = sum(int(f.get("count", 0) or 0) for f in seq_formats)
    if total_products <= 0 or not seq_formats:
        return {
            "Category": category,
            "Global Format": "",
            "Global Format (Either)": "",
            "Core Attributes": "",
            "Optional Attributes": "",
            "Order Agreement (%)": 0.0,
            "Total Products": 0,
            "Total Seq Formats": len(seq_formats),
            "Attribute Stats JSON": "[]",
        }

    occ: Dict[str, float] = {}
    wp_num: Dict[str, float] = {}
    prec: Dict[Tuple[str, str], float] = {}
    nw: Dict[Tuple[str, str], float] = {}
    cooccur: Dict[Tuple[str, str], float] = {}

    for f in seq_formats:
        cnt = int(f.get("count", 0) or 0)
        if cnt <= 0:
            continue
        w = (cnt / total_products) * 100.0
        attrs = _dedupe_preserve_order(str(f.get("attributes") or "").split(","))
        n = len(attrs)
        if n == 0:
            continue

        for idx, a in enumerate(attrs):
            occ[a] = occ.get(a, 0.0) + w
            norm_pos = (idx / (n - 1)) if n > 1 else 0.5
            wp_num[a] = wp_num.get(a, 0.0) + (w * norm_pos)

        for i in range(n):
            a = attrs[i]
            if i + 1 < n:
                b_next = attrs[i + 1]
                nw[(a, b_next)] = nw.get((a, b_next), 0.0) + w
            for j in range(i + 1, n):
                b = attrs[j]
                prec[(a, b)] = prec.get((a, b), 0.0) + w
                cooccur[(a, b)] = cooccur.get((a, b), 0.0) + w
                cooccur[(b, a)] = cooccur.get((b, a), 0.0) + w

    if not occ:
        return {
            "Category": category,
            "Global Format": "",
            "Global Format (Either)": "",
            "Core Attributes": "",
            "Optional Attributes": "",
            "Order Agreement (%)": 0.0,
            "Total Products": total_products,
            "Total Seq Formats": len(seq_formats),
            "Attribute Stats JSON": "[]",
        }

    wp_norm: Dict[str, float] = {a: (wp_num[a] / occ[a]) for a in occ if occ[a] > 0}

    # Filter meaningful attributes (default >= min_occ_pct%, fallback to top 6 if none)
    kept = [a for a, pct in occ.items() if pct >= min_occ_pct]
    if not kept:
        kept = [a for a, _ in sorted(occ.items(), key=lambda x: (-x[1], wp_norm.get(x[0], 0.5), x[0]))[:6]]
    elif len(kept) > 14:
        kept = [a for a, _ in sorted(((a, occ[a]) for a in kept), key=lambda x: (-x[1], wp_norm.get(x[0], 0.5)))[:14]]

    # Initial sequence sorted by normalized position, tie-broken by higher occurrence
    order = sorted(kept, key=lambda a: (wp_norm.get(a, 0.5), -occ[a], a))
    k = len(order)

    def _score_seq(seq: List[str]) -> float:
        m = len(seq)
        if m <= 1:
            return 0.0
        s = 0.0
        for i in range(m):
            ai = seq[i]
            target_pos = i / (m - 1)
            s -= 5.0 * abs(target_pos - wp_norm.get(ai, 0.5)) * (occ.get(ai, 0.0) / 100.0)
            if i + 1 < m:
                s += 0.35 * nw.get((ai, seq[i + 1]), 0.0)
            for j in range(i + 1, m):
                aj = seq[j]
                s += prec.get((ai, aj), 0.0) - prec.get((aj, ai), 0.0)
        return s

    # Fast local search (swap + insertion moves)
    if k > 1:
        best_seq = list(order)
        best_score = _score_seq(best_seq)
        improved = True
        iters = 0
        while improved and iters < 25:
            improved = False
            iters += 1
            for i in range(k):
                for j in range(i + 1, k):
                    cand = list(best_seq)
                    cand[i], cand[j] = cand[j], cand[i]
                    sc = _score_seq(cand)
                    if sc > best_score + 1e-9:
                        best_seq = cand
                        best_score = sc
                        improved = True
            for i in range(k):
                item = best_seq[i]
                base = best_seq[:i] + best_seq[i + 1 :]
                for j in range(k):
                    if j == i:
                        continue
                    cand = base[:j] + [item] + base[j:]
                    sc = _score_seq(cand)
                    if sc > best_score + 1e-9:
                        best_seq = cand
                        best_score = sc
                        improved = True
        order = best_seq

    # Compute Order Agreement (%) across kept attributes
    agree_w = 0.0
    total_pair_w = 0.0
    for i in range(k):
        for j in range(i + 1, k):
            a, b = order[i], order[j]
            ab = prec.get((a, b), 0.0)
            ba = prec.get((b, a), 0.0)
            agree_w += ab
            total_pair_w += ab + ba
    agreement_pct = round((agree_w / total_pair_w * 100.0), 2) if total_pair_w > 0 else 100.0

    # Detect Either (mutually-exclusive fallback) groups for the Either view
    merged_into: Dict[str, str] = {}
    either_groups: Dict[str, List[str]] = {}
    for i in range(k):
        a = order[i]
        if a in merged_into or occ.get(a, 0.0) < 5.0:
            continue
        group = [a]
        for j in range(i + 1, k):
            b = order[j]
            if b in merged_into or occ.get(b, 0.0) < 5.0:
                continue
            if abs(wp_norm.get(a, 0.5) - wp_norm.get(b, 0.5)) <= 0.18:
                co = cooccur.get((a, b), 0.0)
                min_o = min(occ[a], occ[b])
                if min_o > 0 and (co / min_o) < 0.12:
                    group.append(b)
                    merged_into[b] = a
        if len(group) > 1:
            group.sort(key=lambda x: (-occ.get(x, 0.0), x))
            either_groups[a] = group

    either_seq: List[str] = []
    for a in order:
        if a in merged_into:
            continue
        if a in either_groups:
            either_seq.append(" Either ".join(either_groups[a]))
        else:
            either_seq.append(a)

    core_attrs = [a for a in order if occ.get(a, 0.0) >= 50.0]
    opt_attrs = [a for a in order if occ.get(a, 0.0) < 50.0]

    attr_stats = [
        {
            "attribute": a,
            "occurrence_pct": round(occ.get(a, 0.0), 2),
            "wp_norm": round(wp_norm.get(a, 0.5), 3),
            "tier": "Core" if occ.get(a, 0.0) >= 50.0 else "Optional",
        }
        for a in order
    ]

    return {
        "Category": category,
        "Global Format": ", ".join(order),
        "Global Format (Either)": ", ".join(either_seq),
        "Core Attributes": ", ".join(core_attrs),
        "Optional Attributes": ", ".join(opt_attrs),
        "Order Agreement (%)": agreement_pct,
        "Total Products": total_products,
        "Total Seq Formats": len(seq_formats),
        "Attribute Stats JSON": json.dumps(attr_stats, ensure_ascii=False),
    }


def analyze_categories_global_formats(
    cat_seq_modes: Dict[str, Dict[str, List[Dict[str, Any]]]],
    target_categories: Optional[List[str]] = None,
    min_occ_pct: float = 2.0,
) -> pd.DataFrame:
    """Analyze Sequence Present formats for `target_categories` (or all categories if empty)."""
    if target_categories:
        cats = [c for c in target_categories if c in cat_seq_modes]
    else:
        cats = sorted(cat_seq_modes.keys())

    rows: List[Dict[str, Any]] = []
    for cat in cats:
        seq_present = cat_seq_modes.get(cat, {}).get("present", [])
        rows.append(analyze_category_global_format(cat, seq_present, min_occ_pct=min_occ_pct))

    cols = [
        "Category",
        "Global Format",
        "Global Format (Either)",
        "Core Attributes",
        "Optional Attributes",
        "Order Agreement (%)",
        "Total Products",
        "Total Seq Formats",
        "Attribute Stats JSON",
    ]
    df = pd.DataFrame(rows, columns=cols)
    if not df.empty:
        df = df.sort_values(["Total Products", "Category"], ascending=[False, True]).reset_index(drop=True)
    return df


def save_global_formats_xlsx(
    df_new: pd.DataFrame,
    output_path: Path,
    merge_categories: Optional[List[str]] = None,
) -> Path:
    """Save `category-global-formats.xlsx`, preserving other categories when `merge_categories` is set."""
    if merge_categories and output_path.exists():
        try:
            df_ex = pd.read_excel(output_path, keep_default_na=False)
            if not df_ex.empty and "Category" in df_ex.columns:
                target_low = {c.strip().lower() for c in merge_categories if str(c).strip()}
                df_oth = df_ex[~df_ex["Category"].astype(str).str.strip().str.lower().isin(target_low)]
                df_out = pd.concat([df_oth, df_new], ignore_index=True).fillna("")
                if not df_out.empty and "Total Products" in df_out.columns:
                    df_out["Total Products"] = pd.to_numeric(df_out["Total Products"], errors="coerce").fillna(0).astype(int)
                    df_out = df_out.sort_values(["Total Products", "Category"], ascending=[False, True]).reset_index(drop=True)
                return export_styled_xlsx(df_out, "Global Formats", output_path)
        except Exception:
            pass
    return export_styled_xlsx(df_new, "Global Formats", output_path)
