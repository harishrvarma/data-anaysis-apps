"""Integration tests for the 2-page Starlette HTML web application (server copy)."""

from __future__ import annotations

import asyncio
import importlib
import json
from pathlib import Path
from typing import Dict, Tuple
from urllib.parse import urlencode

import pandas as pd

_PKG = Path(__file__).resolve().parent.parent.name
ExtractionConfig = importlib.import_module(f"{_PKG}.config").ExtractionConfig
run_extraction_pipeline = importlib.import_module(f"{_PKG}.pipeline").run_extraction_pipeline
app = importlib.import_module(f"{_PKG}.app").app


async def _call_asgi_raw(
    method: str,
    path: str,
    query_string: str = "",
    body: bytes = b"",
    headers: list | None = None,
) -> Tuple[int, Dict[str, str], bytes]:
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("utf-8"),
        "query_string": query_string.encode("utf-8"),
        "headers": headers or [],
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 5053),
    }
    status_code = 500
    resp_headers: Dict[str, str] = {}
    chunks = []

    received_body = False

    async def receive():
        nonlocal received_body
        if not received_body:
            received_body = True
            return {"type": "http.request", "body": body, "more_body": False}
        await asyncio.sleep(0.05)
        return {"type": "http.disconnect"}

    async def send(message: Dict):
        nonlocal status_code, resp_headers
        if message["type"] == "http.response.start":
            status_code = message["status"]
            resp_headers = {
                k.decode("latin-1").lower(): v.decode("latin-1")
                for k, v in message.get("headers", [])
            }
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    await app(scope, receive, send)
    return status_code, resp_headers, b"".join(chunks)


async def _call_asgi(
    method: str,
    path: str,
    query_string: str = "",
    body: bytes = b"",
    headers: list | None = None,
) -> Tuple[int, str]:
    status_code, _headers, resp_body = await _call_asgi_raw(
        method, path, query_string, body=body, headers=headers
    )
    return status_code, resp_body.decode("utf-8", errors="replace")


def test_html_pages_and_api_endpoints() -> None:
    s_root, b_root = asyncio.run(_call_asgi("GET", "/"))
    assert s_root == 200
    assert "Product Name Format &amp; Attribute Explorer" in b_root
    assert 'href="/upload"' in b_root

    s1, b1 = asyncio.run(_call_asgi("GET", "/upload"))
    assert s1 == 200
    assert "Upload Input Files" in b1
    assert 'id="btnLoadLocal"' in b1
    assert "Load from Local" in b1
    assert 'id="dlLocal_products_file"' in b1
    assert 'id="dlLocal_attributes_file"' in b1
    assert 'id="dlLocal_category_attributes_file"' in b1
    assert "/api/local-data-file/products_file" in b1
    assert 'id="btnStopReset"' in b1
    assert "Stop &amp; Reset" in b1
    assert 'href="/"' in b1

    s2, b2 = asyncio.run(_call_asgi("GET", "/explorer"))
    assert s2 == 200
    assert "Product Name Format &amp; Attribute Explorer" in b2
    assert 'id="catSearchInput"' in b2
    assert 'id="btnClearCatSearch"' in b2
    assert 'id="attrSearchInput"' in b2
    assert 'id="btnClearAttrSearch"' in b2
    assert "btnClearAttrOptFilter" in b2
    assert 'id="prodSearchInput"' in b2
    assert 'id="btnClearProdSearch"' in b2
    assert 'id="catMultiToggle"' in b2
    assert 'id="catSelectedName"' not in b2
    assert 'id="btnExportProducts"' in b2
    assert "shouldIgnoreClickForSelection" in b2
    assert "renderWebIdBadgeHtml" in b2
    assert 'id="btnAttrModeName"' in b2
    assert 'id="btnAttrModeOption"' in b2
    assert 'id="btnResetAttrs"' in b2
    assert "runAttrOptionSearch" in b2
    assert 'id="fmtModeDdBtn"' in b2
    assert 'id="fmtModeDdMenu"' in b2
    for mode_lbl in ("Present", "All", "Missing"):
        assert mode_lbl in b2
    assert 'id="opDdBtn"' in b2
    assert 'id="opDdMenu"' in b2
    for op_label in ("Contains (AND)", "Contains (OR)", "EXACT", "Not Contains (AND)", "Not Contains (OR)"):
        assert op_label in b2
    assert "Not Contains (EXACT)" not in b2
    assert 'id="attrFilterDdBtn"' in b2
    assert 'id="wordsFilterDdBtn"' in b2
    assert 'id="matchedFilterDdBtn"' in b2
    assert "getProductFilterMeta" in b2
    assert "handleProductFilterAction" in b2
    assert "expandedProductKey" in b2
    assert "expandedProductIdx" not in b2
    assert "attr-info-btn" in b2
    assert 'id="prodListBody"' in b2
    # Heading dropdown filters should be removed
    assert 'id="catDdBtn"' not in b2
    assert 'id="attrDdBtn"' not in b2
    assert 'id="fmtDdBtn"' not in b2

    s_st, b_st = asyncio.run(_call_asgi("GET", "/api/status"))
    assert s_st == 200
    st = json.loads(b_st)
    assert "status" in st
    assert "outputs_ready" in st

    s_cats, b_cats = asyncio.run(_call_asgi("GET", "/api/categories", "sort_by=Items&order=desc"))
    assert s_cats == 200
    cats = json.loads(b_cats)
    assert cats["ready"] is True
    assert len(cats["rows"]) >= 116

    first_cat = cats["rows"][0]["Category"]
    qs = urlencode({"category": first_cat, "limit": 10, "op": "AND"})
    s_det, b_det = asyncio.run(_call_asgi("GET", "/api/category-detail", qs))
    assert s_det == 200
    det = json.loads(b_det)
    assert det["ready"] is True
    assert det["showing_products"] <= 10
    assert len(det["attributes"]) >= 1
    assert len(det["formats"]) >= 1


def test_explorer_view_global_filtered_exact_and_product_data() -> None:
    # 1. Global unfiltered load (limit=50)
    s_glob, b_glob = asyncio.run(_call_asgi("GET", "/api/explorer-view", "limit=50"))
    assert s_glob == 200
    glob = json.loads(b_glob)
    assert glob["ready"] is True
    assert len(glob["categories"]) >= 116
    assert glob["showing_products"] == 50
    assert glob["filtered_total_products"] == glob["global_total_products"]
    assert glob["total_scope_formats"] == len(glob["formats"])
    assert len(glob["attributes"]) > 0
    assert "format_count" in glob["attributes"][0]
    assert "total_formats" in glob["attributes"][0]
    assert "WebID" in glob["products"][0]
    assert "Product Name" in glob["products"][0]
    assert "Data" in glob["products"][0]
    assert "other_attributes" in glob["products"][0]

    # 2. Category filter keeps all 117 categories visible and scopes attributes/formats/products
    first_cat = glob["categories"][0]["Category"]
    qs_cat = urlencode({"category": first_cat, "limit": 50})
    s_cat, b_cat = asyncio.run(_call_asgi("GET", "/api/explorer-view", qs_cat))
    assert s_cat == 200
    cat_view = json.loads(b_cat)
    assert cat_view["ready"] is True
    assert len(cat_view["categories"]) == len(glob["categories"])
    assert cat_view["scope_total_products"] == glob["categories"][0]["Items"]
    assert cat_view["filtered_total_products"] == cat_view["scope_total_products"]
    assert len(cat_view["attributes"]) > 0
    assert len(cat_view["formats"]) > 0

    # 3. Attribute filter with AND
    first_attr = cat_view["attributes"][0]["name"]
    qs_attr = urlencode([("category", first_cat), ("attr", first_attr), ("op", "AND"), ("limit", 50)])
    s_attr, b_attr = asyncio.run(_call_asgi("GET", "/api/explorer-view", qs_attr))
    assert s_attr == 200
    attr_view = json.loads(b_attr)
    assert attr_view["ready"] is True
    assert all(first_attr in f["attributes"] for f in attr_view["formats"])

    # 4. EXACT operator returns only formats whose attribute set matches selected attributes identically
    target_fmt = next((f for f in cat_view["formats"] if "," in str(f["attributes"])), cat_view["formats"][0])
    exact_attrs = [a.strip() for a in str(target_fmt["attributes"]).split(",") if a.strip()]
    qs_exact = urlencode([("category", first_cat)] + [("attr", a) for a in exact_attrs] + [("op", "EXACT"), ("limit", 50)])
    s_exact, b_exact = asyncio.run(_call_asgi("GET", "/api/explorer-view", qs_exact))
    assert s_exact == 200
    exact_view = json.loads(b_exact)
    assert exact_view["ready"] is True
    assert len(exact_view["formats"]) >= 1
    expected_set = set(exact_attrs)
    for f in exact_view["formats"]:
        got_set = {x.strip() for x in str(f["attributes"]).split(",") if x.strip()}
        assert got_set == expected_set

    # 5. Format filter + product search + JSON Data presence
    first_fmt = attr_view["formats"][0]["format_id"]
    qs_fmt = urlencode([
        ("category", first_cat),
        ("attr", first_attr),
        ("format_id", first_fmt),
        ("limit", 50),
    ])
    s_fmt, b_fmt = asyncio.run(_call_asgi("GET", "/api/explorer-view", qs_fmt))
    assert s_fmt == 200
    fmt_view = json.loads(b_fmt)
    assert fmt_view["ready"] is True
    assert fmt_view["filtered_total_products"] == attr_view["formats"][0]["count"]
    assert fmt_view["showing_products"] <= 50
    assert "Data" in fmt_view["products"][0]
    parsed_data = json.loads(fmt_view["products"][0]["Data"] or "{}")
    assert isinstance(parsed_data, dict)

    sample_webid = fmt_view["products"][0]["WebID"]
    qs_q = urlencode([("category", first_cat), ("q", sample_webid), ("limit", 50)])
    s_q, b_q = asyncio.run(_call_asgi("GET", "/api/explorer-view", qs_q))
    assert s_q == 200
    q_view = json.loads(b_q)
    assert q_view["filtered_total_products"] >= 1
    assert any(p["WebID"] == sample_webid for p in q_view["products"])

    # 6. Not Contains (AND) / Not Contains (OR) complement filters + missing=1 toggle
    all_cat_fmts = len(cat_view["formats"])
    pair = exact_attrs[:2] if len(exact_attrs) >= 2 else exact_attrs
    pair_set = set(pair)
    for op_name, pred in [
        ("NOT AND", lambda s: not pair_set.issubset(s)),
        ("NOT OR", lambda s: not bool(pair_set & s)),
    ]:
        qs_not = urlencode([("category", first_cat)] + [("attr", a) for a in pair] + [("op", op_name), ("limit", 50)])
        s_n, b_n = asyncio.run(_call_asgi("GET", "/api/explorer-view", qs_not))
        assert s_n == 200
        n_view = json.loads(b_n)
        assert n_view["ready"] is True
        assert len(n_view["formats"]) <= all_cat_fmts
        for f in n_view["formats"]:
            got_set = {x.strip() for x in str(f["attributes"]).split(",") if x.strip()}
            assert pred(got_set)

    # 7. Missing toggle (only products with non-empty other_attributes)
    s_m, b_m = asyncio.run(_call_asgi("GET", "/api/explorer-view", "missing=1&limit=25"))
    assert s_m == 200
    m_view = json.loads(b_m)
    assert m_view["ready"] is True
    assert 0 < m_view["filtered_total_products"] < m_view["global_total_products"]
    for p in m_view["products"]:
        parsed_other = json.loads(p["other_attributes"] or "{}")
        assert isinstance(parsed_other, dict) and len(parsed_other) > 0

    # 8. Format modes: global hides red attrs; category shows red attrs; contains_missing/missing work end-to-end
    assert all(not a.get("is_unapproved") for a in glob["attributes"])

    # Use a category known to have unapproved attributes (e.g. Bar Stools & Counter Stools with qb1184599)
    cat_m = "Bar Stools & Counter Stools"
    s_pres, b_pres = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"category": cat_m, "fmt_mode": "present", "limit": 20})))
    assert s_pres == 200
    pres_view = json.loads(b_pres)
    assert all(f["format_type"] == "Approved" and f["format_id"].startswith("F") for f in pres_view["formats"])
    red_attrs = [a for a in pres_view["attributes"] if a.get("is_unapproved")]
    assert len(red_attrs) > 0

    s_cm, b_cm = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"category": cat_m, "fmt_mode": "contains_missing", "limit": 20})))
    assert s_cm == 200
    cm_view = json.loads(b_cm)
    assert any(f["format_type"] == "Missing" and f["format_id"].startswith("MF") for f in cm_view["formats"])
    assert any(f["format_type"] == "Approved" and f["format_id"].startswith("F") for f in cm_view["formats"])
    assert sum(f["count"] for f in cm_view["formats"]) == cm_view["scope_total_products"]

    s_only_m, b_only_m = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"category": cat_m, "fmt_mode": "missing", "limit": 20})))
    assert s_only_m == 200
    only_m_view = json.loads(b_only_m)
    assert len(only_m_view["formats"]) > 0
    assert all(f["format_type"] == "Missing" and f["format_id"].startswith("MF") for f in only_m_view["formats"])
    assert all(p.get("Missing Format ID", "").startswith("MF") for p in only_m_view["products"])

    # Clicking a red attribute filters formats & products in contains_missing mode
    red_name = red_attrs[0]["name"]
    qs_red = urlencode([("category", cat_m), ("fmt_mode", "contains_missing"), ("attr", red_name), ("op", "AND"), ("limit", 20)])
    s_red, b_red = asyncio.run(_call_asgi("GET", "/api/explorer-view", qs_red))
    assert s_red == 200
    red_view = json.loads(b_red)
    assert len(red_view["formats"]) > 0
    assert all(red_name in f["attributes"] for f in red_view["formats"])
    assert all(p.get("Missing Format ID", "").startswith("MF") for p in red_view["products"])


def test_attribute_item_pct_priority_and_product_detail_filtered_out() -> None:
    products_df = pd.DataFrame(
        {
            "PRODUCT ID": ["1", "2"],
            "PRODUCT NAME": [
                "Kiu Upholstered Panel Bed",
                "Glory Upholstered Bed Cherry",
            ],
            "CATEGORY ID": ["10", "10"],
            "PRODUCT CATEGORY": ["Beds", "Beds"],
            "PRODUCT CATEGORY PATH": ["Bedroom/Beds", "Bedroom/Beds"],
            "BRAND": ["ESF", "Glory"],
            "WEB ID": ["qb1", "qb2"],
        }
    )
    attributes_df = pd.DataFrame(
        [
            ("217", "ptype", "PType", "Panel Bed"),
            ("217", "ptype", "PType", "Upholstered Bed"),
            ("218", "bed_type", "Bed Type", "Panel Bed"),
            ("218", "bed_type", "Bed Type", "Upholstered Bed"),
            ("220", "material_type", "Material", "Upholstered"),
            ("221", "color", "Color", "Cherry"),
            ("224", "collection_type", "Collection", "Cherry"),
        ],
        columns=["ATTRIBUTE_ID", "ATTRIBUTE_CODE", "FRONTEND_LABEL", "OPTION"],
    )
    cat_attrs_df = pd.DataFrame(
        [
            ("10", "Bedroom/Beds", "217", "Product Type", 99.96),
            ("10", "Bedroom/Beds", "218", "Bed Type", 99.94),
            ("10", "Bedroom/Beds", "220", "Material", 99.82),
            ("10", "Bedroom/Beds", "221", "Color", 99.92),
            ("10", "Bedroom/Beds", "224", "Collection", 95.68),
        ],
        columns=["CATEGORY ID", "CATEGORY", "ATTRIBUTE ID", "ATTRIBUTE NAME", "ATTRIBUTE ITEM %"],
    )
    res = run_extraction_pipeline(
        products_df=products_df,
        attributes_df=attributes_df,
        name_col="PRODUCT NAME",
        brand_col="BRAND",
        category_col="PRODUCT CATEGORY",
        category_path_col="PRODUCT CATEGORY PATH",
        category_id_col="CATEGORY ID",
        product_id_col="PRODUCT ID",
        web_id_col="WEB ID",
        approved_df=cat_attrs_df,
        config=ExtractionConfig(enable_fuzzy=False, include_ref_brand_in_json=False),
    )
    d0 = res.extraction_results[0].attributes_dict
    assert d0["Bed Type"] == "Panel Bed"
    assert d0["Material"] == "Upholstered"

    d1 = res.extraction_results[1].attributes_dict
    assert d1["Bed Type"] == "Upholstered Bed"
    assert "Material" not in d1
    assert d1["Color"] == "Cherry"

    # /api/product-detail detects attributes filtered out by category mapping on real catalog item
    s_miss, b_miss = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"missing": "only", "limit": 2})))
    assert s_miss == 200
    miss_prods = json.loads(b_miss)["products"]
    assert len(miss_prods) >= 1
    mp0 = miss_prods[0]
    qs_pd = urlencode(
        {
            "web_id": mp0["WebID"],
            "product_name": mp0["Product Name"],
            "category": mp0["Category"],
        }
    )
    s_pd, b_pd = asyncio.run(_call_asgi("GET", "/api/product-detail", qs_pd))
    assert s_pd == 200
    pd_res = json.loads(b_pd)
    assert pd_res["ok"] is True
    assert len(pd_res["filtered_out"]) >= 1

    # Also verify precomputed other_attributes in /api/explorer-view and no duplicate key-value assignment
    for item in miss_prods:
        data_dict = json.loads(item["Data"])
        other_dict = json.loads(item["other_attributes"])
        assert len(other_dict) >= 1
        data_vals = {x.strip().lower() for v in data_dict.values() for x in str(v).split(",") if x.strip()}
        other_vals = {x.strip().lower() for v in other_dict.values() for x in str(v).split(",") if x.strip()}
        assert not (data_vals & other_vals)

    # With SYNONYMS active ("Storage" -> Bed Type: Storage Bed), qb1170979 matches Storage in Bed Type without duplicating in other_attributes
    s_sb, b_sb = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"q": "qb1170979", "limit": 5})))
    assert s_sb == 200
    sb_view = json.loads(b_sb)
    sb_matched = [p for p in sb_view["products"] if p["WebID"] == "qb1170979"]
    assert sb_matched
    sb_data = json.loads(sb_matched[0]["Data"])
    sb_other = json.loads(sb_matched[0]["other_attributes"])
    assert "Storage" in sb_data.get("Bed Type", "")
    assert "Table Base Style" not in sb_other


def test_attribute_options_endpoint_and_cache(tmp_path, monkeypatch) -> None:
    import openpyxl

    web_mod = importlib.import_module(f"{_PKG}.app")

    xlsx_path = tmp_path / "attribute-option.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["ATTRIBUTE_ID", "ATTRIBUTE_CODE", "FRONTEND_LABEL", "OPTION"])
    ws.append(["10", "color", "Color", "Walnut"])
    ws.append(["10", "color", "Color", "Black"])
    ws.append(["10", "color", "Color", "Walnut"])  # duplicate
    ws.append(["11", "material_type", "Material", "Solid Wood"])
    wb.save(xlsx_path)

    cache_file = tmp_path / "attr_options_cache.json"
    orig_find_sources = web_mod._find_detail_source_files
    monkeypatch.setattr(web_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(web_mod, "_find_detail_source_files", lambda: (xlsx_path, None, None))
    monkeypatch.setattr(web_mod, "_ATTR_OPTIONS_CACHE_FILE", cache_file)
    monkeypatch.setitem(web_mod._ATTR_OPTIONS_CACHE, "mtime_key", None)
    monkeypatch.setitem(web_mod._ATTR_OPTIONS_CACHE, "index", None)

    build_calls = {"n": 0}
    orig_build = web_mod._build_attribute_options_index

    def _counting_build(path):
        build_calls["n"] += 1
        return orig_build(path)

    monkeypatch.setattr(web_mod, "_build_attribute_options_index", _counting_build)

    # First call builds index and persists JSON cache
    s1, b1 = asyncio.run(_call_asgi("GET", "/api/attribute-options", urlencode({"attr": "Color"})))
    assert s1 == 200
    d1 = json.loads(b1)
    assert d1["ok"] is True
    assert d1["options"] == ["Black", "Walnut"]
    assert d1["count"] == 2
    assert build_calls["n"] == 1
    assert cache_file.exists()

    # Second call hits in-memory cache (no XLSX rescan)
    s2, b2 = asyncio.run(_call_asgi("GET", "/api/attribute-options", urlencode({"attr": "Material"})))
    assert s2 == 200
    d2 = json.loads(b2)
    assert d2["options"] == ["Solid Wood"]
    assert build_calls["n"] == 1

    # Simulated server restart (clear in-memory cache) hits disk JSON cache (no XLSX rescan)
    monkeypatch.setitem(web_mod._ATTR_OPTIONS_CACHE, "mtime_key", None)
    monkeypatch.setitem(web_mod._ATTR_OPTIONS_CACHE, "index", None)
    s3, b3 = asyncio.run(_call_asgi("GET", "/api/attribute-options", urlencode({"attr": "Color"})))
    assert s3 == 200
    assert json.loads(b3)["options"] == ["Black", "Walnut"]
    assert build_calls["n"] == 1

    # Option search across attributes returns only attributes with matching options
    ws.append(["11", "material_type", "Material", "Walnut Wood"])
    wb.save(xlsx_path)
    monkeypatch.setitem(web_mod._ATTR_OPTIONS_CACHE, "mtime_key", None)
    monkeypatch.setitem(web_mod._ATTR_OPTIONS_CACHE, "index", None)
    s_opt, b_opt = asyncio.run(_call_asgi("GET", "/api/attribute-option-search", urlencode({"q": "wal"})))
    assert s_opt == 200
    opt_res = json.loads(b_opt)
    assert opt_res["ok"] is True
    assert opt_res["counts"]["color"] == 1
    assert opt_res["counts"]["material"] == 1
    assert opt_res["matches"]["color"] == ["Walnut"]
    assert opt_res["matches"]["material"] == ["Walnut Wood"]
    assert "Black" not in opt_res["matches"]["color"]
    assert "Solid Wood" not in opt_res["matches"]["material"]

    # Option synonyms are returned in /api/attribute-options and searchable via /api/attribute-option-search
    wb_syn = openpyxl.Workbook()
    ws_syn = wb_syn.active
    ws_syn.append(["ATTRIBUTE_ID", "ATTRIBUTE_CODE", "FRONTEND_LABEL", "OPTION", "SYNONYMS"])
    ws_syn.append(["240", "bed_size_measure", "Bed Size", "California King", "Cal King, Cal. King, Cal-King"])
    ws_syn.append(["240", "bed_size_measure", "Bed Size", "Queen", None])
    wb_syn.save(xlsx_path)
    monkeypatch.setitem(web_mod._ATTR_OPTIONS_CACHE, "mtime_key", None)
    monkeypatch.setitem(web_mod._ATTR_OPTIONS_CACHE, "index", None)

    s_bs, b_bs = asyncio.run(_call_asgi("GET", "/api/attribute-options", urlencode({"attr": "Bed Size"})))
    assert s_bs == 200
    d_bs = json.loads(b_bs)
    assert d_bs["options"] == ["California King", "Queen"]
    assert d_bs["synonyms"] == {"California King": ["Cal King", "Cal. King", "Cal-King"]}

    s_syn_q, b_syn_q = asyncio.run(_call_asgi("GET", "/api/attribute-option-search", urlencode({"q": "cal-king"})))
    assert s_syn_q == 200
    syn_q = json.loads(b_syn_q)
    assert syn_q["counts"]["bed size"] == 1
    assert syn_q["matches"]["bed size"] == ["California King"]
    assert syn_q["synonyms"]["bed size"] == {"California King": ["Cal King", "Cal. King", "Cal-King"]}

    # Add synonyms to an option with no synonyms ("Queen"), then edit and remove via POST /api/attribute-option-synonyms
    json_hdr = [(b"content-type", b"application/json")]
    s_add, b_add = asyncio.run(
        _call_asgi(
            "POST",
            "/api/attribute-option-synonyms",
            body=json.dumps({"attr": "Bed Size", "option": "Queen", "mode": "add", "synonyms": "Q-Size, Queen Size"}).encode("utf-8"),
            headers=json_hdr,
        )
    )
    assert s_add == 200
    assert json.loads(b_add)["synonyms"] == ["Q-Size", "Queen Size"]

    # Edit California King synonyms
    s_edit, b_edit = asyncio.run(
        _call_asgi(
            "POST",
            "/api/attribute-option-synonyms",
            body=json.dumps({"attr": "Bed Size", "option": "California King", "mode": "set", "synonyms": "Cal King, Cal-King"}).encode("utf-8"),
            headers=json_hdr,
        )
    )
    assert s_edit == 200
    assert json.loads(b_edit)["synonyms"] == ["Cal King", "Cal-King"]

    # Remove single synonym from Queen
    s_rem, b_rem = asyncio.run(
        _call_asgi(
            "POST",
            "/api/attribute-option-synonyms",
            body=json.dumps({"attr": "Bed Size", "option": "Queen", "mode": "remove", "synonyms": "Q-Size"}).encode("utf-8"),
            headers=json_hdr,
        )
    )
    assert s_rem == 200
    assert json.loads(b_rem)["synonyms"] == ["Queen Size"]

    # Re-fetch /api/attribute-options after cache invalidation to verify persisted state
    s_bs2, b_bs2 = asyncio.run(_call_asgi("GET", "/api/attribute-options", urlencode({"attr": "Bed Size"})))
    assert s_bs2 == 200
    d_bs2 = json.loads(b_bs2)
    assert d_bs2["synonyms"] == {
        "California King": ["Cal King", "Cal-King"],
        "Queen": ["Queen Size"],
    }

    # Explorer HTML includes both plus (+) and info/remove/edit controls
    s_ex_html, b_ex_html = asyncio.run(_call_asgi("GET", "/explorer"))
    assert s_ex_html == 200
    assert "attr-opt-add-btn" in b_ex_html
    assert "attr-opt-info-btn" in b_ex_html
    assert "/api/attribute-option-synonyms" in b_ex_html

    # Edits must persist to the original data/attribute-option.xlsx even when job_status points to a separate uploaded copy
    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir(exist_ok=True)
    custom_upload = uploads_dir / "custom-attr-upload.xlsx"
    wb_syn.save(custom_upload)
    monkeypatch.setattr(web_mod, "_find_detail_source_files", orig_find_sources)
    monkeypatch.setattr(web_mod, "_read_job_status", lambda: {"attributes_path": str(custom_upload)})
    s_orig, b_orig = asyncio.run(
        _call_asgi(
            "POST",
            "/api/attribute-option-synonyms",
            body=json.dumps({"attr": "Bed Size", "option": "Queen", "mode": "add", "synonyms": "Std Queen"}).encode("utf-8"),
            headers=json_hdr,
        )
    )
    assert s_orig == 200
    orig_payload = json.loads(b_orig)
    assert str(xlsx_path) in orig_payload["updated_files"]
    assert str(custom_upload) in orig_payload["updated_files"]

    wb_check = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    rows_check = list(wb_check.active.iter_rows(values_only=True))
    wb_check.close()
    queen_row = next(r for r in rows_check[1:] if r[3] == "Queen")
    assert queen_row[4] == "Queen Size, Std Queen"


def test_local_data_files_exact_match_only(tmp_path, monkeypatch) -> None:
    web_mod = importlib.import_module(f"{_PKG}.app")

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "enabled_products.xlsx").write_bytes(b"prod")
    (data_dir / "other_unrelated.xlsx").write_bytes(b"ignore")
    (data_dir / "attribute-option-copy.xlsx").write_bytes(b"ignore")

    monkeypatch.setattr(web_mod, "DATA_DIR", data_dir)

    status, body = asyncio.run(_call_asgi("GET", "/api/local-data-files"))
    assert status == 200
    payload = json.loads(body)
    assert payload["ok"] is True
    assert payload["files"]["products_file"]["found"] is True
    assert payload["files"]["products_file"]["filename"] == "enabled_products.xlsx"
    assert payload["files"]["attributes_file"]["found"] is False
    assert payload["files"]["category_attributes_file"]["found"] is False

    s_file, _ = asyncio.run(_call_asgi("GET", "/api/local-data-file/products_file"))
    assert s_file == 200
    s_miss, _ = asyncio.run(_call_asgi("GET", "/api/local-data-file/attributes_file"))
    assert s_miss == 404


def test_stop_process_and_reset_counter(tmp_path, monkeypatch) -> None:
    web_mod = importlib.import_module(f"{_PKG}.app")
    pipeline_mod = importlib.import_module(f"{_PKG}.pipeline")
    import pytest

    status_file = tmp_path / "job_status.json"
    monkeypatch.setattr(web_mod, "_STATUS_FILE", status_file)
    status_file.write_text(
        json.dumps(
            {
                "status": "running",
                "processed": 12000,
                "total": 158738,
                "percent": 7.6,
                "extracted": 11990,
                "complete": 5792,
                "errors": 0,
                "message": "Processing 12,000 / 158,738 (7.6%)",
                "stats": {"Total Products": 158738},
            }
        ),
        encoding="utf-8",
    )

    s_stop, b_stop = asyncio.run(_call_asgi("POST", "/api/process/stop"))
    assert s_stop == 200
    stopped = json.loads(b_stop)
    assert stopped["ok"] is True
    assert stopped["status"] == "idle"
    assert stopped["processed"] == 0
    assert stopped["total"] == 0
    assert stopped["percent"] == 0.0
    assert stopped["extracted"] == 0
    assert stopped["complete"] == 0
    assert stopped["errors"] == 0
    assert stopped["stats"] == {}
    assert "stopped" in stopped["message"].lower()

    s_st, b_st = asyncio.run(_call_asgi("GET", "/api/status"))
    assert s_st == 200
    st = json.loads(b_st)
    assert st["status"] == "idle"
    assert st["processed"] == 0
    assert st["percent"] == 0.0

    # Pipeline cancel_check aborts cleanly with PipelineCancelledError
    p_df = pd.DataFrame([{"PRODUCT NAME": "Black Chair", "BRAND": "Acme", "PRODUCT CATEGORY": "Chairs"}])
    a_df = pd.DataFrame([{"attribute_id": "23", "attribute_label": "Color", "option_label": "Black"}])
    with pytest.raises(pipeline_mod.PipelineCancelledError):
        pipeline_mod.run_extraction_pipeline(
            products_df=p_df,
            attributes_df=a_df,
            name_col="PRODUCT NAME",
            brand_col="BRAND",
            category_col="PRODUCT CATEGORY",
            config=ExtractionConfig(enable_fuzzy=False),
            cancel_check=lambda: True,
        )


def test_product_url_multi_category_and_export_products() -> None:
    import io
    import openpyxl

    # 1. Product URL is returned in /api/explorer-view from enabled_products.xlsx
    s_u, b_u = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"q": "qb95512", "limit": 5})))
    assert s_u == 200
    view_u = json.loads(b_u)
    hit = [p for p in view_u["products"] if p["WebID"] == "qb95512"]
    assert hit
    assert hit[0]["Product URL"].startswith("https://")

    # 2. Multi-category filter merges products across selected categories
    qs_multi = urlencode([("category", "Chests"), ("category", "Daybeds"), ("limit", "10")])
    s_m, b_m = asyncio.run(_call_asgi("GET", "/api/explorer-view", qs_multi))
    assert s_m == 200
    view_m = json.loads(b_m)
    assert view_m["filtered_total_products"] > 0

    # 3. Export filtered products globally with Not Contains (AND) Color -> filename uses `global_` and `Filter` column matches
    qs_exp1 = urlencode([("attr", "Color"), ("op", "NOT AND"), ("q", "qb95512")])
    s_e1, hdrs1, raw1 = asyncio.run(_call_asgi_raw("GET", "/api/export-products", qs_exp1))
    assert s_e1 == 200
    disp1 = hdrs1.get("content-disposition", "")
    assert "global_not_contains_and_color_" in disp1
    assert ".xlsx" in disp1

    # 4. Export filtered products for Chests + Contains (AND) Brand + q=qb95512
    qs_exp2 = urlencode([("category", "Chests"), ("attr", "Brand"), ("op", "AND"), ("q", "qb95512")])
    s_e2, hdrs2, raw2 = asyncio.run(_call_asgi_raw("GET", "/api/export-products", qs_exp2))
    assert s_e2 == 200
    disp2 = hdrs2.get("content-disposition", "")
    assert "chests_contains_and_brand_" in disp2
    wb = openpyxl.load_workbook(io.BytesIO(raw2))
    ws = wb["Filtered Products"]
    hdr = [c.value for c in ws[1]]
    for col_name in ("PRODUCT ID", "PRODUCT NAME", "PRODUCT URL", "WEB ID", "Data", "other_attributes", "Missing Word", "1sb Data", "Matched Score", "All Matched", "Filter"):
        assert col_name in hdr
    assert not any(str(h).startswith("Column_") for h in hdr if h is not None)
    assert ws.max_row == 2
    row_map = dict(zip(hdr, [c.value for c in ws[2]]))
    assert row_map["WEB ID"] == "qb95512"
    assert row_map["PRODUCT URL"].startswith("https://")
    assert json.loads(row_map["Data"])["Brand"] == "ACME"
    assert row_map["Filter"] == "Contains (AND) Brand | Search: qb95512"
    wb.close()

    # 5. Export with missing_only=1 verifies `Missing Word` column is populated from other_attributes
    s_e3, _, raw3 = asyncio.run(_call_asgi_raw("GET", "/api/export-products", urlencode([("missing_only", "1"), ("q", "qb955")])))
    assert s_e3 == 200
    wb3 = openpyxl.load_workbook(io.BytesIO(raw3))
    ws3 = wb3["Filtered Products"]
    hdr3 = [c.value for c in ws3[1]]
    assert "Missing Word" in hdr3
    assert not any(str(h).startswith("Column_") for h in hdr3 if h is not None)
    if ws3.max_row >= 2:
        row3 = dict(zip(hdr3, [c.value for c in ws3[2]]))
        other3 = json.loads(row3["other_attributes"] or "{}")
        if other3:
            assert row3["Missing Word"]
    wb3.close()


def test_category_path_displayed_in_explorer_and_categories_api() -> None:
    s_cats, b_cats = asyncio.run(_call_asgi("GET", "/api/categories", "sort_by=Items&order=desc"))
    assert s_cats == 200
    cats = json.loads(b_cats)
    chests = next((c for c in cats["rows"] if c["Category"] == "Chests"), None)
    assert chests is not None
    assert chests["Category Path"] == "Bedroom/Chests"

    s_exp, b_exp = asyncio.run(_call_asgi("GET", "/api/explorer-view", "limit=5"))
    assert s_exp == 200
    exp = json.loads(b_exp)
    exp_chests = next((c for c in exp["categories"] if c["Category"] == "Chests"), None)
    assert exp_chests is not None
    assert exp_chests["Category Path"] == "Bedroom/Chests"

    s_html, b_html = asyncio.run(_call_asgi("GET", "/explorer"))
    assert s_html == 200
    assert 'c["Category Path"]' in b_html
    assert "attrFilterDdBtn" in b_html
    assert "wordsFilterDdBtn" in b_html
    assert "matchedFilterDdBtn" in b_html
    assert "formatMatchDdBtn" in b_html
    assert "formatMatchEyeBtn" in b_html
    assert "formatMatchSummaryPop" in b_html
    assert "btnFmtMatchAllGreen" in b_html
    assert "btnFmtMatchAllRed" in b_html
    assert "btnClearFormatMatch" in b_html
    assert "fmtMatchAttrSearch" in b_html
    assert "<th>Attribute</th>" in b_html
    assert "dd-opt-count" in b_html
    assert "Product Export" in b_html
    assert "Unidentified Word Export" in b_html
    assert "unidentified-word" in b_html
    assert "missing-word" in b_html
    assert "prod-spec-btn" in b_html
    assert "spec-open" not in b_html
    assert "Specification" in b_html
    assert 'data-spec-search="1"' in b_html
    assert "wireSpecSearch" in b_html
    assert "prod-compare-table" in b_html
    assert "spec-table" in b_html
    assert "webid-matched" in b_html
    assert "Matched ${esc(matchedScore)}" in b_html
    assert '<div class="kv-filtered-title">' not in b_html
    assert 'id="btnResetProducts"' in b_html
    assert '<span id="fmtModeDdLabel">All</span>' in b_html

    # Default format mode (no fmt_mode param) uses `contains_missing` (All)
    s_def, b_def = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"category": "Bar Stools & Counter Stools", "limit": 5})))
    assert s_def == 200
    def_fmts = json.loads(b_def)["formats"]
    assert any(f["format_type"] == "Missing" and f["format_id"].startswith("MF") for f in def_fmts)


def test_unidentified_filter_spans_and_word_export() -> None:
    import io
    import openpyxl

    # Default (all) has no unidentified or missing spans highlighted
    s_all, b_all = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"limit": 5})))
    assert s_all == 200
    view_all = json.loads(b_all)
    assert all(p.get("_unidentified_spans") == [] for p in view_all["products"])
    assert all(p.get("_missing_spans") == [] for p in view_all["products"])

    # Unidentified: only -> products with UNIDENTIFIED + non-empty spans
    s_u, b_u = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"unidentified": "only", "limit": 5})))
    assert s_u == 200
    view_u = json.loads(b_u)
    assert view_u["ready"] is True
    assert view_u["filtered_total_products"] > 0
    assert len(view_u["products"]) >= 1

    first_p = view_u["products"][0]
    assert first_p["UNIDENTIFIED"].strip() != ""
    assert len(first_p["_unidentified_spans"]) >= 1
    disp = first_p["_display_name"]
    highlighted = [disp[s:e] for s, e in first_p["_unidentified_spans"]]
    assert highlighted

    # Unidentified: none -> products with no UNIDENTIFIED words
    s_un, b_un = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"unidentified": "none", "limit": 5})))
    assert s_un == 200
    view_un = json.loads(b_un)
    assert view_un["filtered_total_products"] > 0
    assert all((p.get("UNIDENTIFIED") or "").strip() == "" for p in view_un["products"])

    # Missing: only -> products with other_attributes + non-empty _missing_spans
    s_mo, b_mo = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"missing": "only", "limit": 5})))
    assert s_mo == 200
    view_mo = json.loads(b_mo)
    assert view_mo["filtered_total_products"] > 0
    assert all((p.get("other_attributes") or "{}") not in ("{}", "") for p in view_mo["products"])
    assert any(len(p.get("_missing_spans") or []) > 0 for p in view_mo["products"])

    # Missing: none -> products without other_attributes
    s_mn, b_mn = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"missing": "none", "limit": 5})))
    assert s_mn == 200
    view_mn = json.loads(b_mn)
    assert view_mn["filtered_total_products"] > 0
    assert all((p.get("other_attributes") or "{}") in ("{}", "") for p in view_mn["products"])

    # Product Specs from enabled_products.xlsx (qb95512)
    s_sp, b_sp = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"q": "qb95512", "limit": 5})))
    assert s_sp == 200
    view_sp = json.loads(b_sp)
    assert len(view_sp["products"]) >= 1
    specs = view_sp["products"][0].get("Product Specs", {})
    assert isinstance(specs, dict) and len(specs) >= 1
    assert not any("_" in k for k in specs.keys())
    s_css, b_css = asyncio.run(_call_asgi("GET", "/static/style.css"))
    assert s_css == 200
    assert ".product-spec-drawer .kv-grid" in b_css

    # Unidentified Word Export returns XLSX with Unidentified Word, Product Count, Filter columns
    qs_exp = urlencode({"category": first_p["Category"], "unidentified": "1", "q": first_p["WebID"]})
    s_e, hdrs, raw = asyncio.run(_call_asgi_raw("GET", "/api/export-unidentified", qs_exp))
    assert s_e == 200
    disp_hdr = hdrs.get("content-disposition", "")
    assert "unidentified_words_" in disp_hdr
    assert ".xlsx" in disp_hdr

    wb = openpyxl.load_workbook(io.BytesIO(raw))
    ws = wb["Unidentified Words"]
    hdr = [c.value for c in ws[1]]
    assert hdr == ["Unidentified Word", "Product Count", "Filter"]
    assert ws.max_row >= 2
    exported_words = [ws.cell(row=r, column=1).value for r in range(2, ws.max_row + 1)]
    assert len(exported_words) == len([w for w in first_p["UNIDENTIFIED"].split(",") if w.strip()])
    assert "Unidentified Only" in ws.cell(row=2, column=3).value
    wb.close()

    # Matched filter: all, some, and none
    s_ma, b_ma = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"matched": "all", "limit": 5})))
    assert s_ma == 200
    view_ma = json.loads(b_ma)
    assert all(str(p.get("All Matched")) == "1" for p in view_ma["products"])

    s_ms, b_ms = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"matched": "some", "limit": 5})))
    assert s_ms == 200
    view_ms = json.loads(b_ms)
    assert all(int(p.get("Matched Count") or 0) >= 1 and str(p.get("All Matched")) != "1" for p in view_ms["products"])

    s_mno, b_mno = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"matched": "none", "limit": 5})))
    assert s_mno == 200
    view_mno = json.loads(b_mno)
    assert all(int(p.get("Matched Count") or 0) == 0 for p in view_mno["products"])

    # Matched custom numeric filters (gt, lt, eq, range)
    s_mgt, b_mgt = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"matched": "custom", "matched_op": "gt", "matched_val": "3", "limit": 5})))
    assert s_mgt == 200
    assert all(int(p.get("Matched Count") or 0) > 3 for p in json.loads(b_mgt)["products"])

    s_mr, b_mr = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"matched": "custom", "matched_op": "range", "matched_min": "2", "matched_max": "4", "limit": 5})))
    assert s_mr == 200
    assert all(2 <= int(p.get("Matched Count") or 0) <= 4 for p in json.loads(b_mr)["products"])

    s_mu, b_mu = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"matched": "custom", "matched_op": "eq", "matched_val": "3", "unmatched_op": "eq", "unmatched_val": "1", "limit": 5})))
    assert s_mu == 200
    u_prods = json.loads(b_mu)["products"]
    assert all(int(p.get("Matched Count") or 0) == 3 and (int(p.get("Matched Total") or 0) - int(p.get("Matched Count") or 0)) == 1 for p in u_prods)

    # Dropdown pre-apply filter_counts + Format attribute match (Green/Red) + export Filter column
    fc = json.loads(b_all).get("filter_counts", {})
    assert fc.get("attribute", {}).get("only", 0) > 0
    assert fc.get("attribute", {}).get("none", 0) > 0
    assert fc.get("words", {}).get("only", 0) > 0
    assert fc.get("matched", {}).get("all", 0) > 0

    s_fm, b_fm = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode([("fmt_match", "Brand:green"), ("fmt_match", "Color:red"), ("limit", "5")])))
    assert s_fm == 200
    fm_prods = json.loads(b_fm)["products"]
    assert len(fm_prods) > 0
    for fp in fm_prods:
        mm = fp.get("Match Map", {})
        assert mm.get("Brand") is True
        assert mm.get("Color") is False

    s_fme, _, raw_fme = asyncio.run(_call_asgi_raw("GET", "/api/export-products", urlencode([("fmt_match", "Brand:green"), ("format_id", fm_prods[0]["Format ID"]), ("q", fm_prods[0]["WebID"])])))
    assert s_fme == 200
    wb_fme = openpyxl.load_workbook(io.BytesIO(raw_fme))
    ws_fme = wb_fme["Filtered Products"]
    hdr_fme = [c.value for c in ws_fme[1]]
    row_fme = dict(zip(hdr_fme, [c.value for c in ws_fme[2]]))
    assert "Format Match: Brand (Matched)" in row_fme["Filter"]
    assert "Format: " in row_fme["Filter"]
    assert "Format ID:" not in row_fme["Filter"]
    wb_fme.close()

    # Placeholder mapping from 1sb-category_attributes.xlsx (Beds: PType -> Bed Type)
    s_ph, b_ph = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"category": "Beds", "limit": 2})))
    assert s_ph == 200
    ph_map = json.loads(b_ph).get("placeholder_map", {})
    assert ph_map.get("beds", {}).get("ptype") == "Bed Type"
    s_exp_html, b_exp_html = asyncio.run(_call_asgi("GET", "/"))
    assert s_exp_html == 200
    assert "cmp-placeholder-val" in b_exp_html
    assert "Placeholder: " in b_exp_html

    # Partial multi-value match and numeric/plural match (3-Drawer <-> Three Drawers)
    _values_match_with_synonyms = importlib.import_module(f"{_PKG}.app")._values_match_with_synonyms
    assert _values_match_with_synonyms("Panel Bed, Button", "Panel Bed", "Bed Type", {}) is True
    assert _values_match_with_synonyms("3-Drawer", "Three Drawers", "Number Of Drawers", {}) is True
    assert _values_match_with_synonyms("Bar Stool", "Barstool", "PType", {}) is True
    s_dr, b_dr = asyncio.run(_call_asgi("GET", "/api/explorer-view", urlencode({"q": "qb08940", "limit": 5})))
    assert s_dr == 200
    view_dr = json.loads(b_dr)
    dr_hit = [p for p in view_dr["products"] if p["WebID"] == "qb08940"]
    if dr_hit:
        mm = dr_hit[0].get("Match Map", {})
        assert mm.get("Number Of Drawers") is True
        assert mm.get("PType") is True
        assert mm.get("Brand") is True


def test_tolerate_unordered_words_and_placeholder_rule(tmp_path: Path, monkeypatch) -> None:
    import openpyxl

    web_mod = importlib.import_module(f"{_PKG}.app")
    _values_match_with_synonyms = web_mod._values_match_with_synonyms
    ensure_fn = web_mod._ensure_missing_format_columns

    # TOLERATE, unordered exact words, and PLACEHOLDER + TOLERATE interaction
    assert _values_match_with_synonyms("White/Gold", "Gold and White", "Color", {}, tolerate=False) is True
    assert _values_match_with_synonyms("Grey", "Dark Grey", "Color", {}, tolerate=False) is False
    assert _values_match_with_synonyms("Grey", "Dark Grey", "Color", {}, tolerate=True) is True
    assert _values_match_with_synonyms("Tray, Side Table", "Accent Table", "PType", {}, tolerate=True) is True
    assert _values_match_with_synonyms("Brown", "Dark Grey", "Color", {}, tolerate=True) is False
    assert _values_match_with_synonyms(
        "St Francis",
        "St. Francis Collection",
        "Collection",
        {"collection": {"st. francis": "st. francis collection", "st francis": "st francis collection"}},
        tolerate=False,
    ) is True
    assert _values_match_with_synonyms("O'Brien's (Gold)", "OBriens Gold", "Collection", {}, tolerate=False) is True
    ph_test_cat = tmp_path / "1sb-category_attributes.xlsx"
    ph_wb = openpyxl.Workbook()
    ph_ws = ph_wb.active
    ph_ws.append(["CATEGORY ID", "CATEGORY", "ATTRIBUTE ID", "ATTRIBUTE NAME", "ATTRIBUTE ITEM %", "POSITION", "TOLERATE", "PLACEHOLDER ID", "PLACEHOLDER"])
    ph_ws.append([17, "Bedroom/Beds", 217, "Product Type", 99.96, 144, 1, 218, "Bed Type"])
    ph_ws.append([17, "Bedroom/Beds", 218, "Bed Type", 99.94, 143, 0, None, None])
    ph_ws.append([17, "Bedroom/Beds", 221, "Color", 99.92, 149, 1, None, None])
    ph_wb.save(ph_test_cat)

    ph_prod = tmp_path / "enabled_products.xlsx"
    pr_wb = openpyxl.Workbook()
    pr_ws = pr_wb.active
    pr_ws.append(["PRODUCT ID", "PRODUCT NAME", "CATEGORY ID", "PRODUCT CATEGORY", "PRODUCT CATEGORY PATH", "BRAND", "WEB ID", "PRODUCT URL", "ptype", "bed_type", "color"])
    pr_ws.append([1, "No BedType Product", 17, "Beds", "Bedroom/Beds", "ACME", "w_ph_active", "", "Storage Bed", "Panel Bed", "Dark Grey"])
    pr_ws.append([2, "Has BedType Product", 17, "Beds", "Bedroom/Beds", "ACME", "w_ph_bypass", "", "Platform Bed", "Panel Bed", "Dark Grey"])
    pr_wb.save(ph_prod)

    ph_attr = tmp_path / "attribute-option.xlsx"
    at_wb = openpyxl.Workbook()
    at_ws = at_wb.active
    at_ws.append(["ATTRIBUTE_ID", "ATTRIBUTE_CODE", "FRONTEND_LABEL", "OPTION"])
    at_ws.append([217, "ptype", "PType", "Bed"])
    at_ws.append([218, "bed_type", "Bed Type", "Panel Bed"])
    at_ws.append([221, "color", "Color", "Grey"])
    at_wb.save(ph_attr)

    monkeypatch.setattr(web_mod, "_find_detail_source_files", lambda: (ph_attr, ph_test_cat, ph_prod))
    monkeypatch.setitem(web_mod._PRODUCT_MASTER_CACHE, "mtime_key", None)
    monkeypatch.setitem(web_mod._ATTR_OPTIONS_CACHE, "mtime_key", None)
    monkeypatch.setitem(web_mod._CAT_PLACEHOLDER_CACHE, "mtime_key", None)

    test_df = pd.DataFrame([
        {
            "product ID": "1", "WebID": "w_ph_active", "Brand": "ACME", "Category": "Beds",
            "Format ID": "F1", "Attributes": "PType, Color", "Missing Format ID": "", "Missing Attributes": "",
            "Unapproved Attributes": "", "Product Name": "No BedType Product",
            "Data": json.dumps({"PType": "Bed", "Color": "Grey"}), "other_attributes": "{}",
        },
        {
            "product ID": "2", "WebID": "w_ph_bypass", "Brand": "ACME", "Category": "Beds",
            "Format ID": "F2", "Attributes": "Bed Type, PType, Color", "Missing Format ID": "", "Missing Attributes": "",
            "Unapproved Attributes": "", "Product Name": "Has BedType Product",
            "Data": json.dumps({"Bed Type": "Panel Bed", "PType": "Bed", "Color": "Grey"}), "other_attributes": "{}",
        },
    ])
    res_df = ensure_fn(test_df)
    mm0 = json.loads(res_df.iloc[0]["Match Map"])
    mm1 = json.loads(res_df.iloc[1]["Match Map"])
    assert mm0["Color"] is True   # Color has TOLERATE=1 -> Grey matches Dark Grey
    assert mm0["PType"] is False  # Bed Type absent -> PType uses placeholder Bed Type with tolerate=False ("Bed" != "Panel Bed")
    assert mm1["Bed Type"] is True
    assert mm1["PType"] is True   # Bed Type present -> PType applies TOLERATE=1 against Product Type ("Bed" matches "Platform Bed")


def test_ignored_words_api_and_upload_ui(tmp_path: Path, monkeypatch) -> None:
    web_mod = importlib.import_module(f"{_PKG}.app")
    monkeypatch.setattr(web_mod, "_IGNORED_WORDS_FILE", tmp_path / "ignored_collection_words.json")

    s_up, b_up = asyncio.run(_call_asgi("GET", "/upload"))
    assert s_up == 200
    assert 'id="ignoredWordsInput"' in b_up
    assert 'id="btnSaveIgnoredWords"' in b_up
    assert 'id="btnDefaultIgnoredWords"' in b_up

    s_g1, b_g1 = asyncio.run(_call_asgi("GET", "/api/ignored-words"))
    assert s_g1 == 200
    assert json.loads(b_g1)["words"] == ["Furniture"]

    s_p1, b_p1 = asyncio.run(
        _call_asgi(
            "POST",
            "/api/ignored-words",
            body=json.dumps({"action": "save", "text": "Furniture, Home, Living"}).encode("utf-8"),
            headers=[(b"content-type", b"application/json")],
        )
    )
    assert s_p1 == 200
    assert json.loads(b_p1)["words"] == ["Furniture", "Home", "Living"]

    s_def, b_def = asyncio.run(
        _call_asgi(
            "POST",
            "/api/ignored-words",
            body=json.dumps({"action": "default"}).encode("utf-8"),
            headers=[(b"content-type", b"application/json")],
        )
    )
    assert s_def == 200
    assert json.loads(b_def)["words"] == ["Furniture"]
