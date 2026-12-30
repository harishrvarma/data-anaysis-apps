"""Unit and integration tests for Product Name Generation page and engine."""

from __future__ import annotations

import asyncio
import importlib
import io
import json
import time
from pathlib import Path
from typing import Dict, Tuple
from urllib.parse import urlencode

import openpyxl
import pytest

_PKG = Path(__file__).resolve().parent.parent.name
ng_mod = importlib.import_module(f"{_PKG}.name_generator")
web_mod = importlib.import_module(f"{_PKG}.app")
app = web_mod.app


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


def test_clean_collection_and_validate_format_tokens() -> None:
    assert ng_mod.clean_collection_value("Estrella Collection") == "Estrella"
    assert ng_mod.clean_collection_value("Challenger Collectiion") == "Challenger"
    assert ng_mod.clean_collection_value("Elberta Collection Collection") == "Elberta"
    assert ng_mod.clean_collection_value("Collection") == ""
    assert ng_mod.clean_collection_value("Mercana Signature") == "Mercana Signature"
    # Multi-option rules (1 direct, 2 with 'and' unless 'and' exists, >2 ignored)
    assert ng_mod.clean_attribute_value("Color", "White") == "White"
    assert ng_mod.clean_attribute_value("Color", "White / Black") == "White and Black"
    assert ng_mod.clean_attribute_value("Color", "White, Gray") == "White and Gray"
    assert ng_mod.clean_attribute_value("Finish", "Black and White, Silver") == "Black and White, Silver"
    assert ng_mod.clean_attribute_value("Color", "White, Black, Gray") == ""
    assert ng_mod.clean_attribute_value("Bed Size", "Queen 1/2") == "Queen 1/2"
    assert ng_mod.clean_collection_value("Acme Collection, Freya Collection") == "Acme and Freya"
    assert ng_mod.clean_collection_value("A Collection, B Collection, C Collection") == ""

    # Valid Priority between two attributes
    ok, err, toks = ng_mod.validate_format_tokens([
        {"type": "attr", "value": "Collection"},
        {"type": "priority"},
        {"type": "attr", "value": "Brand"},
        {"type": "attr", "value": "Bed Type"},
        {"type": "connector", "value": "in"},
        {"type": "attr", "value": "Color"},
    ])
    assert ok is True
    assert err == ""
    assert len(toks) == 6

    # Invalid: Priority at start or end
    for bad in (
        [{"type": "priority"}, {"type": "attr", "value": "Brand"}],
        [{"type": "attr", "value": "Brand"}, {"type": "priority"}],
        [{"type": "attr", "value": "Collection"}, {"type": "priority"}, {"type": "connector", "value": "in"}, {"type": "attr", "value": "Color"}],
        [{"type": "attr", "value": "Collection"}, {"type": "priority"}, {"type": "custom", "value": "Set"}],
        [{"type": "attr", "value": "Collection"}, {"type": "priority"}, {"type": "priority"}, {"type": "attr", "value": "Brand"}],
        [{"type": "attr", "value": "Brand"}, {"type": "priority"}, {"type": "attr", "value": "Brand"}],
        [{"type": "custom", "value": "Only Custom"}],
        [{"type": "attr", "value": "Brand"}, {"type": "custom", "value": "   "}],
    ):
        ok_b, err_b, _ = ng_mod.validate_format_tokens(bad)
        assert ok_b is False
        assert err_b != ""


def test_generate_name_priority_connectors_and_dedup() -> None:
    tokens = [
        {"type": "attr", "value": "Collection"},
        {"type": "priority"},
        {"type": "attr", "value": "Brand"},
        {"type": "attr", "value": "Bed Type"},
        {"type": "connector", "value": "in"},
        {"type": "attr", "value": "Color"},
    ]

    # Collection present -> ignores Brand, strips "Collection"
    specs1 = {
        "collection": ("Collection", "Estrella Collection"),
        "brand": ("Brand", "ACME"),
        "bed type": ("Bed Type", "Panel Bed"),
        "color": ("Color", "White"),
    }
    name1, placed1 = ng_mod.generate_name_for_product(specs1, tokens)
    assert name1 == "Estrella Panel Bed in White"
    st_map1 = {p["attribute"]: p["status"] for p in placed1}
    assert st_map1["Collection"] == "used"
    assert st_map1["Brand"] == "skipped_priority"

    # Collection missing -> falls back to Brand
    specs2 = {
        "brand": ("Brand", "ACME"),
        "bed type": ("Bed Type", "Panel Bed"),
        "color": ("Color", "White"),
    }
    name2, placed2 = ng_mod.generate_name_for_product(specs2, tokens)
    assert name2 == "ACME Panel Bed in White"
    st_map2 = {p["attribute"]: p["status"] for p in placed2}
    assert st_map2["Collection"] == "empty"
    assert st_map2["Brand"] == "fallback_used"

    # Empty Color omits trailing 'in'; empty left/right around 'and' omits 'and'; adjacent identical phrases deduplicate
    tokens_conn = [
        {"type": "attr", "value": "Brand"},
        {"type": "attr", "value": "Bed Type"},
        {"type": "attr", "value": "PType"},
        {"type": "connector", "value": "with"},
        {"type": "attr", "value": "Material"},
        {"type": "connector", "value": "and"},
        {"type": "attr", "value": "Color"},
        {"type": "custom", "value": "Edition"},
    ]
    specs3 = {
        "brand": ("Brand", "ACME"),
        "bed type": ("Bed Type", "Panel Bed"),
        "ptype": ("PType", "Panel Bed"),
        "color": ("Color", "Black"),
    }
    name3, _ = ng_mod.generate_name_for_product(specs3, tokens_conn)
    assert name3 == "ACME Panel Bed with Black Edition"


def test_sequential_processing_and_collision_prevention() -> None:
    products = [
        {"idx": 0, "specs_lower": {"collection": ("Collection", "Estrella Collection"), "ptype": ("PType", "Bed"), "color": ("Color", "White"), "bed size": ("Bed Size", "Twin")}},
        {"idx": 1, "specs_lower": {"collection": ("Collection", "Estrella Collection"), "ptype": ("PType", "Bed"), "color": ("Color", "White"), "bed size": ("Bed Size", "Queen")}},
        {"idx": 2, "specs_lower": {"collection": ("Collection", "Freya Collection"), "ptype": ("PType", "Bed"), "color": ("Color", "Black"), "bed size": ("Bed Size", "King")}},
        {"idx": 3, "specs_lower": {"collection": ("Collection", "Madison Collection"), "ptype": ("PType", "Bed"), "color": ("Color", "Cherry"), "bed size": ("Bed Size", "Full"), "material": ("Material", "Wood")}},
        {"idx": 4, "specs_lower": {"collection": ("Collection", "Madison Collection"), "ptype": ("PType", "Bed"), "color": ("Color", "Cherry"), "bed size": ("Bed Size", "Full"), "material": ("Material", "Metal")}},
        {"idx": 5, "specs_lower": {"collection": ("Collection", "Unique Only"), "ptype": ("PType", "Bed")}},  # Same after F1+F2? Let's make a cross-format collision test too!
    ]
    # Add 2 products that test Format 2 collision with Format 1's locked name ("Freya Bed in Black")
    products.append({"idx": 6, "specs_lower": {"collection": ("Collection", "Freya Collection"), "ptype": ("PType", "Bed"), "color": ("Color", "Black"), "bed size": ("Bed Size", "Twin")}})
    # Now idx=2 and idx=6 collide in F1 ("Freya Bed in Black"), wait: let's add idx=7 unique in F1 as "Nordic Bed" and idx=8,9 colliding in F1 as "Nordic Collection" without Color -> in F2 (Collection + PType) idx=8 would produce "Nordic Bed", colliding with idx=7!
    products = [
        {"idx": 0, "specs_lower": {"collection": ("Collection", "Estrella Collection"), "ptype": ("PType", "Bed"), "color": ("Color", "White"), "bed size": ("Bed Size", "Twin")}},
        {"idx": 1, "specs_lower": {"collection": ("Collection", "Estrella Collection"), "ptype": ("PType", "Bed"), "color": ("Color", "White"), "bed size": ("Bed Size", "Queen")}},
        {"idx": 2, "specs_lower": {"collection": ("Collection", "Nordic Collection"), "ptype": ("PType", "Bed")}},
        {"idx": 3, "specs_lower": {"collection": ("Collection", "Nordic Collection"), "ptype": ("PType", "Bed"), "color": ("Color", "Gray"), "bed size": ("Bed Size", "Twin")}},
        {"idx": 4, "specs_lower": {"collection": ("Collection", "Nordic Collection"), "ptype": ("PType", "Bed"), "color": ("Color", "Gray"), "bed size": ("Bed Size", "King")}},
    ]
    # F1: Collection + PType + in + Color -> idx=2 gets "Nordic Bed" (unique!), idx=0,1 collide ("Estrella Bed in White"), idx=3,4 collide ("Nordic Bed in Gray")
    # F2: Collection + Bed Size + PType -> idx=0="Estrella Twin Bed" (unique), idx=1="Estrella Queen Bed" (unique), idx=3="Nordic Twin Bed" (unique), idx=4="Nordic King Bed" (unique)
    f1 = {
        "id": "f1",
        "tokens": [
            {"type": "attr", "value": "Collection"},
            {"type": "attr", "value": "PType"},
            {"type": "connector", "value": "in"},
            {"type": "attr", "value": "Color"},
        ],
    }
    f2 = {
        "id": "f2",
        "tokens": [
            {"type": "attr", "value": "Collection"},
            {"type": "attr", "value": "Bed Size"},
            {"type": "attr", "value": "PType"},
        ],
    }
    out = ng_mod.process_formats_sequence(products, [f1, f2])
    assert out["total_products"] == 5
    assert out["unique_count"] == 5
    r1, r2 = out["format_reports"]
    assert r1["came_for_process"] == 5
    assert r1["unique_count"] == 1
    assert r1["duplicates_count"] == 4
    assert r1["same_names_count"] == 2
    assert r1["cumulative_unique"] == 1

    assert r2["came_for_process"] == 4
    assert r2["unique_count"] == 4
    assert r2["duplicates_count"] == 0
    assert r2["cumulative_unique"] == 5

    # Also test cross-format collision guard: idx=10 unique "Nordic Bed" in F1, idx=11+12 collide in F1, then F2 drops Color and idx=11 becomes "Nordic Bed" -> blocked by F1's locked name!
    p_cross = [
        {"idx": 10, "specs_lower": {"collection": ("Collection", "Nordic"), "ptype": ("PType", "Bed")}},
        {"idx": 11, "specs_lower": {"collection": ("Collection", "Nordic"), "ptype": ("PType", "Bed"), "color": ("Color", "Gray")}},
        {"idx": 12, "specs_lower": {"collection": ("Collection", "Nordic"), "ptype": ("PType", "Bed"), "color": ("Color", "Gray")}},
    ]
    f_no_color = {"id": "f2", "tokens": [{"type": "attr", "value": "Collection"}, {"type": "attr", "value": "PType"}]}
    out_cross = ng_mod.process_formats_sequence(p_cross, [f1, f_no_color])
    assert out_cross["format_reports"][0]["unique_count"] == 1
    assert out_cross["format_reports"][1]["cross_collisions_count"] == 2
    assert out_cross["format_reports"][1]["unique_count"] == 0
    assert out_cross["assignments"][11]["is_unique"] is False

    # Test grouping helper
    grouped, u_cnt, g_cnt = ng_mod.build_grouped_products_view([
        {"idx": 1, "display_name": "Unique A"},
        {"idx": 2, "display_name": "Same Name"},
        {"idx": 3, "display_name": "same name"},
    ])
    assert u_cnt == 1
    assert g_cnt == 1
    assert len(grouped) == 2
    assert grouped[1]["is_group"] is True
    assert grouped[1]["count"] == 2

    # Test cancel_check
    with pytest.raises(ng_mod.NameGenCancelledError):
        ng_mod.process_formats_sequence(products, [f1], cancel_check=lambda: True)


def test_name_generator_web_routes_and_end_to_end_flow(tmp_path: Path, monkeypatch) -> None:
    # Build synthetic enabled_products.xlsx and attribute-option.xlsx in tmp_path
    prod_path = tmp_path / "enabled_products.xlsx"
    wb_p = openpyxl.Workbook()
    ws_p = wb_p.active
    ws_p.append([
        "PRODUCT ID", "PRODUCT NAME", "CATEGORY ID", "PRODUCT CATEGORY",
        "PRODUCT CATEGORY PATH", "BRAND", "WEB ID", "PRODUCT URL",
        "collection_type", "bed_size_measure", "bed_type", "ptype", "color",
    ])
    ws_p.append([101, "Acme Estrella Twin Panel Bed in White", 17, "Beds", "Bedroom/Beds", "ACME", "qb101", "https://example.com/101", "Estrella Collection", "Twin", "Panel Bed", "Panel Bed", "White"])
    ws_p.append([102, "Acme Estrella Queen Panel Bed in White", 17, "Beds", "Bedroom/Beds", "ACME", "qb102", "https://example.com/102", "Estrella Collection", "Queen", "Panel Bed", "Panel Bed", "White"])
    ws_p.append([103, "Acme Freya Bed in Black", 17, "Beds", "Bedroom/Beds", "ACME", "qb103", "https://example.com/103", "", "Full", "Storage Bed", "Storage Bed", "Black"])
    # Two rows that stay identical even after F1 and F2 (same Collection, Bed Size, Bed Type, Color)
    ws_p.append([104, "Acme Dupe Bed A", 17, "Beds", "Bedroom/Beds", "ACME", "qb104", "https://example.com/104", "Dupe Collection", "King", "Platform Bed", "Platform Bed", "Brown"])
    ws_p.append([105, "Acme Dupe Bed B", 17, "Beds", "Bedroom/Beds", "ACME", "qb105", "https://example.com/105", "Dupe Collection", "King", "Platform Bed", "Platform Bed", "Brown"])
    ws_p.append([201, "Ikea Nordic Chest in White", 38, "Chests", "Bedroom/Chests", "IKEA", "qb201", "https://example.com/201", "Nordic Collection", "", "", "Chest", "White"])
    wb_p.save(prod_path)

    attr_path = tmp_path / "attribute-option.xlsx"
    wb_a = openpyxl.Workbook()
    ws_a = wb_a.active
    ws_a.append(["ATTRIBUTE_ID", "ATTRIBUTE_CODE", "FRONTEND_LABEL", "OPTION"])
    ws_a.append(["133", "brand", "Brand", "ACME"])
    ws_a.append(["224", "collection_type", "Collection", "Estrella Collection"])
    ws_a.append(["240", "bed_size_measure", "Bed Size", "Twin"])
    ws_a.append(["218", "bed_type", "Bed Type", "Panel Bed"])
    ws_a.append(["217", "ptype", "PType", "Chest"])
    ws_a.append(["221", "color", "Color", "White"])
    wb_a.save(attr_path)

    cat_attr_path = tmp_path / "1sb-category_attributes.xlsx"
    wb_ca = openpyxl.Workbook()
    ws_ca = wb_ca.active
    ws_ca.append(["CATEGORY", "ATTRIBUTE ID", "ATTRIBUTE NAME"])
    ws_ca.append(["Beds", "224", "Collection"])
    ws_ca.append(["Beds", "240", "Bed Size"])
    ws_ca.append(["Beds", "218", "Bed Type"])
    ws_ca.append(["Beds", "221", "Color"])
    ws_ca.append(["Chests", "217", "PType"])
    wb_ca.save(cat_attr_path)

    out_dir = tmp_path / "output"
    out_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(web_mod, "OUTPUT_DIR", out_dir)
    monkeypatch.setattr(web_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(web_mod, "_ATTR_OPTIONS_CACHE_FILE", tmp_path / "attr_options_cache.json")
    monkeypatch.setattr(web_mod, "_find_detail_source_files", lambda: (attr_path, cat_attr_path, prod_path))
    monkeypatch.setitem(web_mod._CAT_PLACEHOLDER_CACHE, "mtime_key", None)
    monkeypatch.setitem(web_mod._PRODUCT_MASTER_CACHE, "mtime_key", None)
    monkeypatch.setitem(web_mod._PRODUCT_MASTER_CACHE, "master", None)
    monkeypatch.setitem(web_mod._NAMEGEN_CATALOG_CACHE, "mtime_key", None)
    monkeypatch.setitem(web_mod._NAMEGEN_CATALOG_CACHE, "catalog", None)
    monkeypatch.setitem(web_mod._ATTR_OPTIONS_CACHE, "mtime_key", None)
    monkeypatch.setitem(web_mod._ATTR_OPTIONS_CACHE, "index", None)

    # 1. Check HTML pages & nav links
    s_ng, b_ng = asyncio.run(_call_asgi("GET", "/product-name-generator"))
    assert s_ng == 200
    assert "Product Name Generation" in b_ng
    assert 'id="ngAttrSearchInput"' in b_ng
    assert 'id="ngCatListBody"' in b_ng
    assert 'id="btnNgAddFormat"' in b_ng
    assert 'id="ngOptsDdMenu"' in b_ng
    assert 'id="ngConnDdMenu"' in b_ng
    assert 'id="btnNgDirToggle"' not in b_ng
    assert 'id="btnNgEditRows"' in b_ng
    assert 'id="btnNgDeleteRow"' in b_ng
    assert 'id="btnNgSetGlobal"' in b_ng
    assert 'id="btnNgRunStop"' in b_ng
    assert 'id="btnNgClearFormats"' in b_ng
    assert 'id="btnNgExport"' in b_ng
    assert "ng-fmt-split-wrap" in b_ng

    s_exp, b_exp = asyncio.run(_call_asgi("GET", "/"))
    assert s_exp == 200
    assert 'href="/product-name-generator"' in b_exp
    s_up, b_up = asyncio.run(_call_asgi("GET", "/upload"))
    assert s_up == 200
    assert 'href="/product-name-generator"' in b_up

    # 2. Check /api/name-gen/init
    s_init, b_init = asyncio.run(_call_asgi("GET", "/api/name-gen/init"))
    assert s_init == 200
    init_d = json.loads(b_init)
    assert init_d["ready"] is True
    assert init_d["total_products"] == 6
    assert "Collection" in init_d["attributes"]
    assert "Brand" in init_d["attributes"]
    assert init_d["global_attr_counts"]["brand"] == 6
    assert init_d["global_attr_counts"]["collection"] == 5
    assert init_d["category_attr_counts"]["Beds"]["collection"] == 4
    assert init_d["category_attr_counts"]["Beds"]["bed size"] == 5
    assert init_d["category_attr_counts"]["Chests"].get("bed size", 0) == 0
    beds_cat = next(c for c in init_d["categories"] if c["Category"] == "Beds")
    assert beds_cat["Items"] == 5
    assert beds_cat["format_count"] == 0
    assert beds_cat["unique_count"] == 0
    assert init_d["has_category_attr_rules"] is True
    assert "bed size" in init_d["category_assigned_attributes"]["Beds"]
    assert "ptype" not in init_d["category_assigned_attributes"]["Beds"]
    assert "ptype" in init_d["category_assigned_attributes"]["Chests"]

    json_hdr = [(b"content-type", b"application/json")]

    # 3. Invalid priority placement rejected
    s_bad, b_bad = asyncio.run(_call_asgi(
        "POST", "/api/name-gen/formats",
        body=json.dumps({
            "action": "create",
            "scope": "global",
            "tokens": [{"type": "attr", "value": "Collection"}, {"type": "priority"}, {"type": "connector", "value": "in"}, {"type": "attr", "value": "Color"}],
        }).encode("utf-8"),
        headers=json_hdr,
    ))
    assert s_bad == 400
    assert json.loads(b_bad)["ok"] is False

    # 4. Create valid Global format: Collection [Priority] Brand + Bed Type + in + Color
    g_tokens = [
        {"type": "attr", "value": "Collection"},
        {"type": "priority"},
        {"type": "attr", "value": "Brand"},
        {"type": "attr", "value": "Bed Type"},
        {"type": "connector", "value": "in"},
        {"type": "attr", "value": "Color"},
    ]
    s_g1, b_g1 = asyncio.run(_call_asgi(
        "POST", "/api/name-gen/formats",
        body=json.dumps({"action": "create", "scope": "global", "tokens": g_tokens}).encode("utf-8"),
        headers=json_hdr,
    ))
    assert s_g1 == 200
    gf1 = json.loads(b_g1)["format"]

    # Duplicate format rejected
    s_dup, _ = asyncio.run(_call_asgi(
        "POST", "/api/name-gen/formats",
        body=json.dumps({"action": "create", "scope": "global", "tokens": g_tokens}).encode("utf-8"),
        headers=json_hdr,
    ))
    assert s_dup == 400

    # Set Global format from Global View succeeds, from Category View fails
    s_sg_cat, _ = asyncio.run(_call_asgi(
        "POST", "/api/name-gen/formats",
        body=json.dumps({"action": "set_global", "scope": "category", "category": "Beds", "format_ids": [gf1["id"]]}).encode("utf-8"),
        headers=json_hdr,
    ))
    assert s_sg_cat == 400

    s_sg, b_sg = asyncio.run(_call_asgi(
        "POST", "/api/name-gen/formats",
        body=json.dumps({"action": "set_global", "scope": "global", "format_ids": [gf1["id"]]}).encode("utf-8"),
        headers=json_hdr,
    ))
    assert s_sg == 200
    assert json.loads(b_sg)["state"]["global_formats"][0]["is_global"] is True

    # 5. Create 2 formats in Category "Beds" (F1: inherited copy / Collection Priority Brand + Bed Type + in + Color; F2: add Bed Size + Custom Text "Bed")
    s_c1, b_c1 = asyncio.run(_call_asgi(
        "POST", "/api/name-gen/formats",
        body=json.dumps({"action": "create", "scope": "category", "category": "Beds", "tokens": g_tokens}).encode("utf-8"),
        headers=json_hdr,
    ))
    assert s_c1 == 200
    cf1 = json.loads(b_c1)["format"]

    cf2_tokens = [
        {"type": "attr", "value": "Collection"},
        {"type": "priority"},
        {"type": "attr", "value": "Brand"},
        {"type": "attr", "value": "Bed Size"},
        {"type": "attr", "value": "Bed Type"},
        {"type": "connector", "value": "in"},
        {"type": "attr", "value": "Color"},
    ]
    s_c2, b_c2 = asyncio.run(_call_asgi(
        "POST", "/api/name-gen/formats",
        body=json.dumps({"action": "create", "scope": "category", "category": "Beds", "tokens": cf2_tokens}).encode("utf-8"),
        headers=json_hdr,
    ))
    assert s_c2 == 200
    cf2 = json.loads(b_c2)["format"]

    # 6. Run CF1 -> CF2 sequentially on Category "Beds"
    s_run, b_run = asyncio.run(_call_asgi(
        "POST", "/api/name-gen/run",
        body=json.dumps({"scope": "category", "category": "Beds", "format_ids": [cf1["id"], cf2["id"]]}).encode("utf-8"),
        headers=json_hdr,
    ))
    assert s_run == 200

    # Poll /api/name-gen/status until complete
    st_payload = {}
    for _ in range(50):
        s_st, b_st = asyncio.run(_call_asgi("GET", "/api/name-gen/status"))
        assert s_st == 200
        st_payload = json.loads(b_st)
        if not st_payload["job_state"]["running"]:
            break
        time.sleep(0.05)

    assert st_payload["job_state"]["running"] is False
    assert st_payload["category_stats"]["Beds"]["unique_count"] == 3
    assert st_payload["category_stats"]["Beds"]["total_products"] == 5
    cat_runs = st_payload["format_runs"]["cat:Beds"]
    # F1: qb103 ("ACME Storage Bed in Black") is unique (1); qb101/102 collide; qb104/105 collide -> 1 unique, 4 duplicates
    assert cat_runs[cf1["id"]]["came_for_process"] == 5
    assert cat_runs[cf1["id"]]["unique_count"] == 1
    assert cat_runs[cf1["id"]]["duplicates_count"] == 4
    assert cat_runs[cf1["id"]]["same_names_count"] == 2
    assert cat_runs[cf1["id"]]["cumulative_unique"] == 1
    # F2: receives 4 -> qb101 ("Estrella Twin Panel Bed in White") & qb102 ("Estrella Queen Panel Bed in White") unique (2); qb104/105 collide -> cumulative 3/5
    assert cat_runs[cf2["id"]]["came_for_process"] == 4
    assert cat_runs[cf2["id"]]["unique_count"] == 2
    assert cat_runs[cf2["id"]]["duplicates_count"] == 2
    assert cat_runs[cf2["id"]]["same_names_count"] == 1
    assert cat_runs[cf2["id"]]["cumulative_unique"] == 3

    # 7. Products endpoint with format_id selected shows unique names for that format
    s_pf1, b_pf1 = asyncio.run(_call_asgi("GET", "/api/name-gen/products", urlencode([("category", "Beds"), ("format_id", cf1["id"])])))
    assert s_pf1 == 200
    pf1 = json.loads(b_pf1)
    assert pf1["mode"] == "formats"
    assert pf1["total_items"] == 1
    assert pf1["items"][0]["WebID"] == "qb103"
    assert pf1["items"][0]["Generated Name"] == "ACME Storage Bed in Black"
    assert pf1["items"][0]["Original Name"] == "Acme Freya Bed in Black"
    assert pf1["items"][0]["format_label"] != ""

    # Products endpoint with NO format selected shows unique items + grouped duplicate items
    s_pg, b_pg = asyncio.run(_call_asgi("GET", "/api/name-gen/products", urlencode([("category", "Beds")])))
    assert s_pg == 200
    pg = json.loads(b_pg)
    assert pg["mode"] == "grouped"
    assert pg["all_count"] == 5
    assert pg["unique_count"] == 3
    assert pg["duplicate_products_count"] == 2
    assert pg["duplicate_group_count"] == 1
    grp = next(x for x in pg["items"] if x["is_group"])
    assert grp["count"] == 2
    assert grp["group_name"] == "Dupe King Platform Bed in Brown"
    assert {c["WebID"] for c in grp["children"]} == {"qb104", "qb105"}

    # Products endpoint dup_view filter modes: unique, duplicate, duplicate_group
    s_pu, b_pu = asyncio.run(_call_asgi("GET", "/api/name-gen/products", urlencode([("category", "Beds"), ("dup_view", "unique")])))
    assert s_pu == 200
    pu = json.loads(b_pu)
    assert pu["total_items"] == 3
    assert all(not x.get("is_group") for x in pu["items"])
    assert pu["duplicate_products_count"] == 2

    for dv in ("duplicate", "duplicate_group"):
        s_pd, b_pd = asyncio.run(_call_asgi("GET", "/api/name-gen/products", urlencode([("category", "Beds"), ("dup_view", dv)])))
        assert s_pd == 200
        pd_data = json.loads(b_pd)
        assert pd_data["dup_view"] == dv
        assert pd_data["total_items"] == 1
        assert len(pd_data["items"]) == 1
        assert pd_data["items"][0]["is_group"] is True
        assert pd_data["items"][0]["count"] == 2

    # Group items endpoint
    s_gi, b_gi = asyncio.run(_call_asgi("GET", "/api/name-gen/group-items", urlencode({"category": "Beds", "group_key": grp["group_key"]})))
    assert s_gi == 200
    assert json.loads(b_gi)["total"] == 2

    # 8. Export XLSX endpoint (exact 14 columns, DUPLICATE ID grouping, alternating grey/white fills)
    s_ex, hdrs_ex, raw_ex = asyncio.run(_call_asgi_raw("GET", "/api/name-gen/export", urlencode({"category": "Beds"})))
    assert s_ex == 200
    assert ".xlsx" in hdrs_ex.get("content-disposition", "")
    wb_ex = openpyxl.load_workbook(io.BytesIO(raw_ex))
    ws_ex = wb_ex["Generated Product Names"]
    hdr_ex = [c.value for c in ws_ex[1]]
    assert hdr_ex == [
        "PRODUCT ID", "PRODUCT NAME", "CATEGORY ID", "PRODUCT CATEGORY",
        "PRODUCT CATEGORY PATH", "BRAND", "WEB ID", "PRODUCT URL",
        "GENERATED PRODUCT NAME", "IS UNIQUE", "DUPLICATE COUNT",
        "FORMAT USED", "FORMAT ATTRIBUTES USED", "DUPLICATE ID",
    ]
    assert ws_ex.max_row == 6  # 1 header + 5 Beds products
    wid_col_i = hdr_ex.index("WEB ID") + 1
    did_col_i = hdr_ex.index("DUPLICATE ID") + 1
    row_dids = {ws_ex.cell(r_i, wid_col_i).value: ws_ex.cell(r_i, did_col_i).value for r_i in range(2, 7)}
    # Duplicate products qb104 & qb105 share the same DUPLICATE ID; unique products have distinct IDs
    assert row_dids["qb104"] == row_dids["qb105"]
    assert len({row_dids["qb101"], row_dids["qb102"], row_dids["qb103"], row_dids["qb104"]}) == 4
    # Duplicate group rows are contiguous and alternating grey/white fills match DUPLICATE ID parity
    for r_i in range(2, 7):
        did_val = ws_ex.cell(r_i, did_col_i).value
        fill_rgb = str(ws_ex.cell(r_i, 1).fill.start_color.rgb or "")
        expected_rgb = "00E2E8F0" if (did_val % 2 == 1) else "00FFFFFF"
        assert fill_rgb == expected_rgb
    wb_ex.close()

    # 8b. Missing attribute filter in products & export
    # In Beds: qb103 has Collection="" (processed by cf1) -> red for Collection.
    # qb101/qb102 (unique from cf2) & qb104/qb105 (grouped) have Collection -> green for Collection.
    s_m_red, b_m_red = asyncio.run(_call_asgi(
        "GET", "/api/name-gen/products",
        urlencode([("category", "Beds"), ("missing_attr", "Collection:red"), ("limit", 50)]),
    ))
    assert s_m_red == 200
    m_red_d = json.loads(b_m_red)
    m_red_wids = [x["WebID"] for x in m_red_d["items"] if not x.get("is_group")]
    assert m_red_wids == ["qb103"]

    s_m_grn, b_m_grn = asyncio.run(_call_asgi(
        "GET", "/api/name-gen/products",
        urlencode([("category", "Beds"), ("format_id", cf2["id"]), ("missing_attr", "Collection:green"), ("limit", 50)]),
    ))
    assert s_m_grn == 200
    m_grn_wids = sorted(x["WebID"] for x in json.loads(b_m_grn)["items"])
    assert m_grn_wids == ["qb101", "qb102"]

    # Attribute not in any applied format -> must not be visible
    s_m_none, b_m_none = asyncio.run(_call_asgi(
        "GET", "/api/name-gen/products",
        urlencode([("category", "Beds"), ("missing_attr", "Material:red"), ("limit", 50)]),
    ))
    assert s_m_none == 200
    assert json.loads(b_m_none)["total_items"] == 0

    # Export respects missing_attr filter & dup_view filter
    s_ex_m, _, raw_ex_m = asyncio.run(_call_asgi_raw(
        "GET", "/api/name-gen/export",
        urlencode([("category", "Beds"), ("missing_attr", "Collection:red")]),
    ))
    assert s_ex_m == 200
    wb_ex_m = openpyxl.load_workbook(io.BytesIO(raw_ex_m))
    ws_ex_m = wb_ex_m.active
    assert ws_ex_m.max_row == 2  # 1 header + 1 product (qb103)
    wb_ex_m.close()

    s_ex_u, _, raw_ex_u = asyncio.run(_call_asgi_raw(
        "GET", "/api/name-gen/export",
        urlencode([("category", "Beds"), ("dup_view", "unique")]),
    ))
    assert s_ex_u == 200
    wb_ex_u = openpyxl.load_workbook(io.BytesIO(raw_ex_u))
    assert wb_ex_u.active.max_row == 4  # 1 header + 3 unique products
    wb_ex_u.close()

    s_ex_d, _, raw_ex_d = asyncio.run(_call_asgi_raw(
        "GET", "/api/name-gen/export",
        urlencode([("category", "Beds"), ("dup_view", "duplicate")]),
    ))
    assert s_ex_d == 200
    wb_ex_d = openpyxl.load_workbook(io.BytesIO(raw_ex_d))
    assert wb_ex_d.active.max_row == 3  # 1 header + 2 duplicate products
    wb_ex_d.close()

    # Test Presence filter (presence_attr=Attr:green|red) on /api/name-gen/products
    # Skipped (Priority) attributes are NOT treated as Green (used); they match Red instead
    skipped_row = {"placed": [{"type": "attr", "attribute": "Collection", "value": "Freya", "status": "used"}, {"type": "attr", "attribute": "Brand", "value": "ACME", "status": "skipped_priority"}]}
    assert web_mod._matches_presence_attr_rules(skipped_row, {"specs_lower": {}}, [("brand", "green")]) is False
    assert web_mod._matches_presence_attr_rules(skipped_row, {"specs_lower": {}}, [("brand", "red")]) is True
    s_pr_g, b_pr_g = asyncio.run(_call_asgi(
        "GET", "/api/name-gen/products",
        urlencode({"category": "Beds", "presence_attr": "Collection:green"}),
    ))
    assert s_pr_g == 200
    assert json.loads(b_pr_g)["total_items"] >= 1
    s_pr_r, b_pr_r = asyncio.run(_call_asgi(
        "GET", "/api/name-gen/products",
        urlencode({"category": "Beds", "presence_attr": "Collection:red"}),
    ))
    assert s_pr_r == 200
    pr_r_wids = {it["WebID"] for it in json.loads(b_pr_r)["items"] if not it.get("is_group")}
    assert "qb103" in pr_r_wids and "qb101" not in pr_r_wids

    # 8c. HTML layout order, view dropdown, unassigned attribute & chip CSS (white attr chip, red unassigned container)
    s_pg_html, pg_txt = asyncio.run(_call_asgi("GET", "/product-name-generator"))
    assert s_pg_html == 200
    assert pg_txt.index('aria-label="Category Panel"') < pg_txt.index('aria-label="Attributes and Formats Panel"')
    assert 'id="ngMissingDdBtn"' in pg_txt
    assert 'id="ngMissingAllGrey"' in pg_txt
    assert 'id="ngProdViewDdBtn"' in pg_txt
    assert 'id="ngViewCntAll"' in pg_txt
    assert 'id="ngViewCntUnique"' in pg_txt
    assert 'id="ngViewCntDup"' in pg_txt
    assert 'id="ngViewCntDupGrp"' in pg_txt
    assert 'id="btnNgClearAttrFilter"' in pg_txt
    assert 'id="btnNgDirToggle"' not in pg_txt
    assert 'id="btnNgEditRows"' in pg_txt
    assert 'id="btnNgDeleteRow"' in pg_txt
    assert 'id="ngConnDdMenu"' in pg_txt
    assert 'id="btnNgSortFormats"' not in pg_txt
    assert "ng-row-status-dot" in pg_txt
    assert "ng-row-pos-inp" in pg_txt
    assert "ng-fallback-info-icon" in pg_txt
    assert "Boolean(f.is_mandatory_only)" in pg_txt
    assert "FORMATS :" in pg_txt
    assert "btnNgFilterUsefulFormats" in pg_txt
    assert "ngCompiledViewDdBtn" in pg_txt
    assert "<span>View</span>" in pg_txt
    assert "ngPresenceDdBtn" in pg_txt
    assert "ngCatHasRuleDdBtn" in pg_txt
    assert "has-personal-rule" in pg_txt
    assert "ngPresenceTbody" in pg_txt
    assert "<span>Presence</span>" in pg_txt
    assert "Group By Attribute" in pg_txt
    assert "Group By Format" in pg_txt
    assert "Sequence" in pg_txt
    assert "renderEitherTreeView" in pg_txt
    assert "btnNgExpandCloseGroups" in pg_txt
    assert "btnNgSelectAllFormats" in pg_txt
    assert "ng-either-group-card" in pg_txt
    assert "ng-either-group-children" in pg_txt
    assert "btnNgSortUnique" in pg_txt
    assert "ng-mandatory-dot" in pg_txt
    assert "is-no-unique" in pg_txt
    assert "Dup Groups:" not in pg_txt
    assert "tokens.unshift({ type: \"connector\", value: elemKind });" in pg_txt
    assert "tokens.splice(tokens.length - 1, 0, tokObj);" in pg_txt
    assert "row-draggable" in pg_txt
    assert "data-fmt-move" not in pg_txt
    assert "data-row-edit" not in pg_txt
    assert "data-row-del" not in pg_txt
    assert "ng-attr-pct" in pg_txt
    assert "isPartialFormatFilter" in pg_txt
    assert "getFormatPosLabel" in pg_txt
    assert "ng-orig-name-val" in pg_txt
    assert "renderWordDiffHtml" in pg_txt
    assert "getFixedConnectorWordSet" in pg_txt
    assert 'data-ng-info="1"' in pg_txt
    assert "renderCompareDrawerHtml" in pg_txt
    assert "explorer_compare_rows" in pg_txt
    assert "ng-cmp-dot-missing" in pg_txt
    assert "isAttrApprovedForProduct" in pg_txt
    assert "ng-miss-attr-unapproved" in pg_txt
    assert "baseList.filter((a) => isAttrAssignedToSelectedCat(a))" in pg_txt
    assert "Format Attributes" in pg_txt
    assert "fmt-match-sum-table" in pg_txt
    assert "ng-fmt-stats-bar" in pg_txt
    assert "if (aUnassigned !== bUnassigned) return aUnassigned - bUnassigned;" in pg_txt
    assert "return bCnt - aCnt;" in pg_txt
    assert "Duplicate Group`" in pg_txt
    assert "Total ·" in pg_txt
    s_css, css_txt = asyncio.run(_call_asgi("GET", "/static/style.css"))
    assert s_css == 200
    assert "#ngProdListBody .product-detail-drawer" in css_txt
    assert ".ng-tok-attr {" in css_txt
    attr_rule_idx = css_txt.index(".ng-tok-attr {")
    attr_rule_block = css_txt[attr_rule_idx:css_txt.index("}", attr_rule_idx)]
    assert "#ffffff" in attr_rule_block and "#0f172a" in attr_rule_block
    assert "#e2e8f0" not in attr_rule_block
    assert ".item-card.ng-attr-unassigned" in css_txt
    assert ".ng-tok-chip.ng-tok-attr.ng-attr-unassigned" in css_txt

    # 9. Reorder formats in Beds
    s_reo, b_reo = asyncio.run(_call_asgi(
        "POST", "/api/name-gen/formats",
        body=json.dumps({"action": "reorder", "scope": "category", "category": "Beds", "format_ids": [cf2["id"], cf1["id"]]}).encode("utf-8"),
        headers=json_hdr,
    ))
    assert s_reo == 200
    assert [f["id"] for f in json.loads(b_reo)["state"]["category_formats"]["Beds"]] == [cf2["id"], cf1["id"]]

    # 10. Edit inherited global template inside Chests -> creates category format in Chests, then delete reverts to 0
    s_inh_ed, b_inh_ed = asyncio.run(_call_asgi(
        "POST", "/api/name-gen/formats",
        body=json.dumps({
            "action": "update",
            "scope": "category",
            "category": "Chests",
            "format_id": gf1["id"],
            "tokens": [{"type": "attr", "value": "Collection"}, {"type": "attr", "value": "PType"}, {"type": "connector", "value": "in"}, {"type": "attr", "value": "Color"}],
        }).encode("utf-8"),
        headers=json_hdr,
    ))
    assert s_inh_ed == 200
    chests_fmts = json.loads(b_inh_ed)["state"]["category_formats"]["Chests"]
    assert len(chests_fmts) == 1
    assert chests_fmts[0]["id"] != gf1["id"]  # master global format stays untouched
    s_del_c, b_del_c = asyncio.run(_call_asgi(
        "POST", "/api/name-gen/formats",
        body=json.dumps({"action": "delete", "scope": "category", "category": "Chests", "format_id": chests_fmts[0]["id"]}).encode("utf-8"),
        headers=json_hdr,
    ))
    assert s_del_c == 200
    assert "Chests" not in json.loads(b_del_c)["state"]["category_formats"]

    # 11. Global View run updates global product results
    s_grun, _ = asyncio.run(_call_asgi(
        "POST", "/api/name-gen/run",
        body=json.dumps({"scope": "global", "format_ids": [gf1["id"]]}).encode("utf-8"),
        headers=json_hdr,
    ))
    assert s_grun == 200
    for _ in range(50):
        _, b_st_g = asyncio.run(_call_asgi("GET", "/api/name-gen/status"))
        if not json.loads(b_st_g)["job_state"]["running"]:
            break
        time.sleep(0.05)
    s_gp, b_gp = asyncio.run(_call_asgi("GET", "/api/name-gen/products", urlencode({"limit": 10})))
    assert s_gp == 200
    gp_d = json.loads(b_gp)
    assert gp_d["mode"] == "global"
    assert gp_d["has_run"] is True
    assert gp_d["total_items"] == 6

    # 12. Stop endpoint
    s_stop, b_stop = asyncio.run(_call_asgi("POST", "/api/name-gen/stop"))
    assert s_stop == 200
    assert json.loads(b_stop)["ok"] is True


def test_step_by_step_rule_compiler_and_sequential_execution(tmp_path: Path, monkeypatch) -> None:
    # Build user's demonstration rule:
    #   Row 1 (pos 1, Mandatory): Collection Either Brand
    #   Row 2 (pos 2, Optional): Material
    #   Row 3 (pos 3, Mandatory): Bed Size OR Bed Type
    #   Row 4 (pos 4, Mandatory): in Color OR Color Group
    rule_cfg = {
        "direction": "bottom_to_top",
        "rows": [
            {
                "id": "r1",
                "position": 1,
                "required": True,
                "tokens": [{"type": "attr", "value": "Collection"}, {"type": "either"}, {"type": "attr", "value": "Brand"}],
            },
            {
                "id": "r2",
                "position": 2,
                "required": False,
                "tokens": [{"type": "attr", "value": "Material"}],
            },
            {
                "id": "r3",
                "position": 3,
                "required": True,
                "tokens": [{"type": "attr", "value": "Bed Size"}, {"type": "or"}, {"type": "attr", "value": "Bed Type"}],
            },
            {
                "id": "r4",
                "position": 4,
                "required": True,
                "tokens": [
                    {"type": "connector", "value": "in"},
                    {"type": "attr", "value": "Color"},
                    {"type": "or"},
                    {"type": "attr", "value": "Finish"},
                ],
            },
        ],
    }

    ok, err, clean_rule = ng_mod.validate_rule_config(rule_cfg)
    assert ok is True, err

    # Default rule direction is top_to_bottom when omitted
    _, _, default_dir_rule = ng_mod.validate_rule_config({"rows": [{"id": "x1", "required": True, "tokens": [{"type": "attr", "value": "Collection"}]}]})
    assert default_dir_rule["direction"] == "top_to_bottom"

    # Reject repeated attribute across different rows
    dup_attr_rule = {
        "direction": "bottom_to_top",
        "rows": [
            {"id": "a1", "position": 1, "required": True, "tokens": [{"type": "attr", "value": "Collection"}]},
            {"id": "a2", "position": 2, "required": True, "tokens": [{"type": "attr", "value": "Collection"}, {"type": "or"}, {"type": "attr", "value": "Color"}]},
        ],
    }
    ok_dup, err_dup, _ = ng_mod.validate_rule_config(dup_attr_rule)
    assert ok_dup is False
    assert "Row 1" in err_dup
    comp = ng_mod.compile_rule_formats(clean_rule)
    fmts = comp["formats"]
    # Each pass splits Either (Collection Either Brand) into 2 separated visual formats:
    # (9 Mandatory-only passes + 9 +Optional Material passes) * 2 = 36 separated visual formats
    assert len(fmts) == 36
    assert not any(t.get("type") == "either" for f in fmts for t in f["tokens"])
    assert any(t.get("type") == "either" for t in fmts[0]["parent_tokens"])
    assert fmts[0]["rule_label"] == "Collection + SKIP + Bed Size + in Color"
    assert fmts[0]["fallback_label"] == ""
    assert fmts[1]["rule_label"] == "Brand + SKIP + Bed Size + in Color"
    assert fmts[1]["fallback_label"] == "If Collection missing"
    assert fmts[2]["rule_label"] == "Collection + SKIP + Bed Size + in Finish"
    assert fmts[3]["rule_label"] == "Brand + SKIP + Bed Size + in Finish"
    assert fmts[4]["rule_label"] == "Collection + SKIP + Bed Size + in Color and Finish"
    assert fmts[6]["rule_label"] == "Collection + SKIP + Bed Type + in Color"
    assert fmts[12]["rule_label"] == "Collection + SKIP + Bed Size Bed Type + in Color"
    assert fmts[18]["rule_label"] == "Collection + Material + Bed Size + in Color"

    # Top-to-bottom (default) varies upper rows first (Row 3 Bed Size -> Bed Type -> Bed Size Bed Type before Row 4 changes)
    comp_top = ng_mod.compile_rule_formats({**clean_rule, "direction": "top_to_bottom"})["formats"]
    assert comp_top[0]["rule_label"] == "Collection + SKIP + Bed Size + in Color"
    assert comp_top[1]["rule_label"] == "Brand + SKIP + Bed Size + in Color"
    assert comp_top[2]["rule_label"] == "Collection + SKIP + Bed Type + in Color"
    assert comp_top[4]["rule_label"] == "Collection + SKIP + Bed Size Bed Type + in Color"

    # Verify incremental Optional introduction order with 2 Optional rows:
    # Real name position comes from row list order (o1 Material stays before o2 Style),
    # while `position` controls ONLY Optional introduction order (pos=1 Style first, then pos=2 Material).
    two_opt_rule = {
        "direction": "bottom_to_top",
        "rows": [
            {"id": "m1", "position": 1, "required": True, "tokens": [{"type": "attr", "value": "Collection"}]},
            {"id": "o1", "position": 2, "required": False, "tokens": [{"type": "attr", "value": "Material"}]},
            {"id": "o2", "position": 1, "required": False, "tokens": [{"type": "attr", "value": "Style"}]},
        ],
    }
    two_opt_labels = [f["rule_label"] for f in ng_mod.compile_rule_formats(two_opt_rule)["formats"]]
    assert two_opt_labels == [
        "Collection + SKIP + SKIP",
        "Collection + SKIP + Style",
        "Collection + Material + SKIP",
        "Collection + Material + Style",
    ]

    # Verify Rule 3 & strict missing skipping on synthetic products:
    # P1 & P2 collide on F1 ("Freya Twin in White"), then P2 lacks Finish so skips F2 & F3,
    # P1 gets unique on F2 ("Freya Twin in Matte White"), and P2 wins F4 ("Freya Bunk Bed in White").
    products = [
        {
            "idx": 0, "wid": "qb1", "category": "Beds", "name": "Orig 1",
            "specs_lower": {
                "collection": ("Collection", "Freya"),
                "brand": ("Brand", "ACME"),
                "bed size": ("Bed Size", "Twin"),
                "bed type": ("Bed Type", "Panel Bed"),
                "material": ("Material", "Wood"),
                "color": ("Color", "White"),
                "finish": ("Finish", "Matte White"),
            },
        },
        {
            "idx": 1, "wid": "qb2", "category": "Beds", "name": "Orig 2",
            "specs_lower": {
                "collection": ("Collection", "Freya"),
                "brand": ("Brand", "ACME"),
                "bed size": ("Bed Size", "Twin"),
                "bed type": ("Bed Type", "Bunk Bed"),
                "material": ("Material", "Wood"),
                "color": ("Color", "White"),
                # No Finish -> F2/F3 must skip qb2 cleanly!
            },
        },
        {
            "idx": 2, "wid": "qb3", "category": "Beds", "name": "Orig 3",
            "specs_lower": {
                # No Collection -> falls back to Brand via Either!
                "brand": ("Brand", "ACME"),
                "bed size": ("Bed Size", "Twin"),
                "color": ("Color", "White"),
                "finish": ("Finish", "Matte White"),
            },
        },
    ]
    res = ng_mod.process_formats_sequence(products, fmts)
    assert res["unique_count"] == 3
    # qb3 falls back to Brand via Either and reports under separated Brand variant fmts[1]
    assert res["assignments"][2]["generated_name"] == "ACME Twin in White"
    assert res["assignments"][2]["format_id"] == fmts[1]["id"]

    # Verify early missing row (e.g. Material) before a 2nd Either chain still records full variant_key
    two_either_rule = ng_mod.compile_rule_formats({
        "direction": "top_to_bottom",
        "rows": [
            {"id": "e1", "required": True, "tokens": [{"type": "attr", "value": "Collection"}, {"type": "either"}, {"type": "attr", "value": "Brand"}]},
            {"id": "m1", "required": True, "tokens": [{"type": "attr", "value": "Material"}]},
            {"id": "e2", "required": True, "tokens": [{"type": "attr", "value": "Bed Type"}, {"type": "either"}, {"type": "attr", "value": "PType"}]},
        ],
    })["formats"]
    p_miss_mat = {
        "idx": 0, "wid": "qb_mm", "category": "Beds", "name": "Orig MM",
        "specs_lower": {
            "brand": ("Brand", "ACME"),
            "ptype": ("PType", "Panel Bed"),
            # Collection, Material, Bed Type missing -> full variant_key must be (1, 1) (Brand + PType), not partial (1,)
        },
    }
    res_mm = ng_mod.process_formats_sequence([p_miss_mat], two_either_rule)
    rep_by_id = {r["format_id"]: r for r in res_mm["format_reports"]}
    assert rep_by_id[two_either_rule[0]["id"]]["came_for_process"] == 0
    assert rep_by_id[two_either_rule[3]["id"]]["came_for_process"] == 1
    assert res["assignments"][0]["generated_name"] == "Freya Twin in Matte White"
    assert res["assignments"][0]["format_id"] == fmts[2]["id"]
    assert res["assignments"][1]["generated_name"] == "Freya Bunk Bed in White"
    assert res["assignments"][1]["format_id"] == fmts[6]["id"]

    # Test rule API routes save_rule / set_direction / set_global_rule (isolated to tmp_path)
    out_dir = tmp_path / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(web_mod, "OUTPUT_DIR", out_dir)
    monkeypatch.setattr(web_mod, "_find_detail_source_files", lambda: (tmp_path / "a.xlsx", None, tmp_path / "p.xlsx"))
    monkeypatch.setitem(web_mod._NAMEGEN_CATALOG_CACHE, "mtime_key", None)
    monkeypatch.setitem(web_mod._NAMEGEN_CATALOG_CACHE, "catalog", None)

    json_hdr = [(b"content-type", b"application/json")]
    s_sv, b_sv = asyncio.run(_call_asgi(
        "POST", "/api/name-gen/formats",
        body=json.dumps({"action": "save_rule", "scope": "global", "rule": rule_cfg}).encode("utf-8"),
        headers=json_hdr,
    ))
    assert s_sv == 200
    sv_d = json.loads(b_sv)
    assert len(sv_d["state"]["global_compiled"]["formats"]) == 36
    # Saving a global rule automatically marks is_global=True
    assert sv_d["state"]["global_rule"]["is_global"] is True

    s_dir, b_dir = asyncio.run(_call_asgi(
        "POST", "/api/name-gen/formats",
        body=json.dumps({"action": "set_direction", "scope": "global", "direction": "top_to_bottom"}).encode("utf-8"),
        headers=json_hdr,
    ))
    assert s_dir == 200
    dir_fmts = json.loads(b_dir)["state"]["global_compiled"]["formats"]
    assert dir_fmts[2]["rule_label"] == "Collection + SKIP + Bed Type + in Color"

    s_sg, b_sg = asyncio.run(_call_asgi(
        "POST", "/api/name-gen/formats",
        body=json.dumps({"action": "set_global_rule", "scope": "global", "is_global": True}).encode("utf-8"),
        headers=json_hdr,
    ))
    assert s_sg == 200
    assert json.loads(b_sg)["state"]["global_rule"]["is_global"] is True
