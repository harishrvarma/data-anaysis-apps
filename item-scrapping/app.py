import os
import re
import time
import requests
import pandas as pd
from bs4 import BeautifulSoup
import json
from markdownify import markdownify as md
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright

# -------------------------------
# Fetch Mode Configuration
# "requests" : simple HTTP fetch
# "js"        : headless browser via Playwright (for JS-rendered sites)
# "zyte"      : Zyte API (for heavily protected / bot-blocked sites)
# -------------------------------
ZYTE_API_KEY = "768bc72deb33498aa2afe38374248461"  # replace with your key

DOMAIN_FETCH_MODE = {
    "bisonoffice.com": "requests",
    "cymax.com": "zyte",
    "homesquare.com": "zyte",
    "diningroomsoutlet.com" :"requests",
    "bedroomfurniturediscounts.com" : "zyte",
    "emmamason.com" : "zyte",
    "homegallerystores.com": "zyte",
    "colemanfurniture.com" : "zyte",
    "walmart.com": "zyte"
}

# -------------------------------
# Domain Selector Configuration
# -------------------------------
DOMAIN_SELECTORS = {
    "bisonoffice.com": {
        "title": ["#app > div.product-main__info > div.product-main__info-name"],
        "price": ["#app > div.product-main__info > div.product-main__info-prices"],
        "description" : ["#app > div.product-main__info > div.products-main__filter > div:nth-child(1) > div.products-main__filter-item-content"],
        "specifications" : ["#app > div.product-main__info > div.products-main__filter > div:nth-child(2) > div.products-main__filter-item-content > ul"],
        "image" : ["#img-container"]
    },
    "cymax.com" : {
        "title": ["#product-title-review"], 
        "price": ["#product-price"], 
        "specifications" : ["#product-details","#product-dimensions > p"], 
        "image" : ["#product-image-gallery"]
    },
    "homesquare.com": {
        "title": ["#linkToTitle"], 
        "price": ["div.allMainPrices"], 
        "specifications" : ["#product-details","#product-dimensions > p"], 
        "image" : ["#galleryImagesNav > div > div"]
    },
    "diningroomsoutlet.com": {
        "title": ["div.Product.product-view > div.Product__main.col-2 > div.Product__main-details > div.Product__name"], 
        "price": ["div.Product__checkout-add-to-cart-price"], 
        "specifications" : [
            "div.product-view > div.Product.product-view > div.Product__main.col-2 > div.Product__main-details > div.std",
            "#product-details-wrapper > div.Product__additional"

            ], 
        "description" : ["#product-details-wrapper > div.Product__description"],
        "image" : ["div.Product__media >div.more-views"]
    },
    "bedroomfurniturediscounts.com" : {
        "title": ["div.Product.product-view > div.Product__main.col-2 > div.Product__main-details > div.Product__name"], 
        "price": ["div.Product__checkout-add-to-cart-price"], 
        "specifications" : [
            "div.product-view > div.Product.product-view > div.Product__main.col-2 > div.Product__main-details > div.std",
            "#product-details-wrapper > div.Product__additional"

            ], 
        "description" : ["#product-details-wrapper > div.Product__description"],
        "image" : ["div.Product__media >div.more-views"]
    },
    "emmamason.com" : {
        "title" : ["div.Product__info-main h1"],
        "price" : ["div.product-info-price >div.price-box"],
        "specifications" : [
            "div.Product__info-main.product-info-main-wrapper.product-info-main > div.product.attribute.overview",
            "#product-attribute-specs-table"
        ],
        "image" : ["div.Product__media > div.gallery-thumbnails-desktop.js-thumbnails-desktop"]
    },
    "homegallerystores.com" : {
        "title" : ["#ssr-shell-catalog-detail-containers-DetailPage .pdp-info .pdp-title"],
        "price" : ["#ssr-shell-catalog-detail-containers-DetailPage .pdp-info .pdp-price-content"],
        "specifications" : ["#ssr-shell-catalog-detail-containers-DetailPage .pdp-info .tab-content"],
        "image" : [".image-gallery-thumbnails-container"]
    },
    "colemanfurniture.com" : {
        "title" : ["div.pdp-info h1.pdp-title"],
        "price" : ["div.price-affirm-main"],
        "specifications" : [
            "div.pdp-info ul.accordion",
        ],
        "image" : ["div.image-gallery-thumbnails"]
    },
    "walmart.com" : {
        "title" : ["#main-title"],
        "price" : ["#maincontent > section > main > div.flex.flex-column.h-100 > div:nth-child(2) > div > div.GridColumn_gridColumn__a_mwP.GridColumn_gutter__wx4JI.GridColumn_small3__OOahY > div > div:nth-child(1) > div > div:nth-child(2) > div > div > div.flex.flex-wrap.items-center > section"],
        "description" : ["#item-product-details > div.Collapse_collapse__Ja6XL.expand-collapse-content > div > div > div:nth-child(1) > span > div > p"],
        "specifications" : [
            "#item-product-details > div.Collapse_collapse__Ja6XL.expand-collapse-content > div",
            "#maincontent > section > main > div.flex.flex-column.h-100 > div:nth-child(3) > div > div.GridColumn_gridColumn__a_mwP.GridColumn_gutter__wx4JI.GridColumn_small9__bUTRL > div > div > div:nth-child(6)",

        ],
        "image" : ["#maincontent > section > main > div.flex.flex-column.h-100 > div:nth-child(2) > div > div.GridColumn_gridColumn__a_mwP.GridColumn_gutter__wx4JI.GridColumn_small5__W1Pll > div > div > section > div:nth-child(1) > div.container.overflow-y-hidden.mb0"]
    }
}

# -------------------------------
# Helpers
# -------------------------------
def get_domain(url):
    host = urlparse(str(url)).netloc
    return host.replace("www.", "")

def get_domain_config(url):
    domain = get_domain(url)
    selectors, fetch_mode = None, "requests"
    for key in DOMAIN_SELECTORS:
        if key in domain:
            selectors = DOMAIN_SELECTORS[key]
            break
    for key in DOMAIN_FETCH_MODE:
        if key in domain:
            fetch_mode = DOMAIN_FETCH_MODE[key]
            break
    return selectors, fetch_mode

def fetch_html_requests(url):
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"}
    response = requests.get(url, headers=headers, timeout=15)
    response.raise_for_status()
    return response.text

def fetch_html_js(url):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 800},
            locale="en-US",
        )
        page = context.new_page()
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(3000)
        except Exception:
            pass
        html = page.content()
        browser.close()
    return html

def fetch_html_zyte(url, retries=2):
    import base64
    for attempt in range(retries):
        try:
            response = requests.post(
                "https://api.zyte.com/v1/extract",
                auth=(ZYTE_API_KEY, ""),
                json={"url": url, "browserHtml": True},
                timeout=60,
            )
            if response.status_code == 422:
                response = requests.post(
                    "https://api.zyte.com/v1/extract",
                    auth=(ZYTE_API_KEY, ""),
                    json={"url": url, "httpResponseBody": True},
                    timeout=60,
                )
                response.raise_for_status()
                return base64.b64decode(response.json()["httpResponseBody"]).decode("utf-8", errors="replace")
            response.raise_for_status()
            html = response.json().get("browserHtml", "")
            if html:
                return html
            print(f"[ZYTE empty response] attempt {attempt + 1}/{retries}")
        except requests.exceptions.Timeout:
            print(f"[ZYTE timeout] attempt {attempt + 1}/{retries}")
        except requests.exceptions.RequestException as e:
            print(f"[ZYTE error] attempt {attempt + 1}/{retries} — {e}")
    raise Exception(f"ZYTE failed after {retries} attempts for {url}")

def fetch_html(url, mode):
    if mode == "js":
        return fetch_html_js(url)
    elif mode == "zyte":
        return fetch_html_zyte(url)
    return fetch_html_requests(url)

def scrape_to_json(url, selectors, fetch_mode):
    html = fetch_html(url, fetch_mode)
    soup = BeautifulSoup(html, "html.parser")
    result = {}

    for key, css_list in selectors.items():
        elements = None
        for selector in css_list:
            found = soup.select(selector)
            if found:
                elements = found
                break

        if not elements:
            result[key] = ""
            continue

        if key == "image":
            for i, el in enumerate(elements):
                for j, img in enumerate(el.select("img")):
                    src = img.get("src") or img.get("data-src", "")
                    if src:
                        result[f"image_{i}_{j}" if len(elements) > 1 else f"image_{j}"] = src
        elif key == "specifications":
            for el in elements:
                for li in el.select("li"):
                    parts = [s.strip() for s in li.get_text(" ", strip=True).split(":", 1)]
                    if len(parts) == 2 and parts[0]:
                        result[parts[0]] = parts[1]
                    elif parts[0]:
                        result[parts[0]] = ""
        else:
            result[key] = md("".join(str(el) for el in elements)).strip()

    return result

# -------------------------------
# Load CSV
# -------------------------------
df = pd.read_csv("item.csv")
competitor_data_col = []

for _, row in df.iterrows():
    comp_url = row["comp_url"]
    selectors, fetch_mode = get_domain_config(comp_url)

    if not selectors:
        print(f"[SKIP] No config for domain: {get_domain(comp_url)}")
        competitor_data_col.append("")
        continue

    try:
        result = scrape_to_json(comp_url, selectors, fetch_mode)
        competitor_data_col.append(json.dumps(result, ensure_ascii=False))
        print(f"[OK] {row['web_id']} — {get_domain(comp_url)} — mode:{fetch_mode}")
    except Exception as e:
        competitor_data_col.append("")
        print(f"[FAIL] {row['web_id']} — {e}")

# -------------------------------
# Output CSV
# -------------------------------
df["competitor_data"] = competitor_data_col

output_file = "item_output.csv"
if os.path.exists(output_file):
    os.remove(output_file)

df.to_csv(output_file, index=False)
print(f"\nSaved to {output_file}")
