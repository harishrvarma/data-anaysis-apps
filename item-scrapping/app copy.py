import os
import re
import time
import requests
import pandas as pd
from bs4 import BeautifulSoup
from markdownify import markdownify as md
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright

# -------------------------------
# Fetch Mode Configuration
# "requests" : simple HTTP fetch
# "js"        : headless browser via Playwright (for JS-rendered sites)
# "zyte"      : Zyte API (for heavily protected / bot-blocked sites)
# -------------------------------
ZYTE_API_KEY = "YOUR_ZYTE_API_KEY"  # replace with your key

DOMAIN_FETCH_MODE = {
    "bisonoffice.com": "requests"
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
    headers = {"User-Agent": "Mozilla/5.0"}
    response = requests.get(url, headers=headers, timeout=15)
    response.raise_for_status()
    return response.text

def fetch_html_js(url):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(url, wait_until="networkidle", timeout=30000)
        html = page.content()
        browser.close()
    return html

def fetch_html_zyte(url):
    response = requests.post(
        "https://api.zyte.com/v1/extract",
        auth=(ZYTE_API_KEY, ""),
        json={"url": url, "httpResponseBody": True, "browserHtml": True},
        timeout=30,
    )
    response.raise_for_status()
    return response.json().get("browserHtml", "")

def fetch_html(url, mode):
    if mode == "js":
        return fetch_html_js(url)
    elif mode == "zyte":
        return fetch_html_zyte(url)
    return fetch_html_requests(url)

def scrape_to_markdown(url, selectors, fetch_mode):
    html = fetch_html(url, fetch_mode)
    soup = BeautifulSoup(html, "html.parser")
    result = {}

    for key, css_list in selectors.items():
        parts = []
        for selector in css_list:
            elements = soup.select(selector)
            if elements:
                parts = [str(el) for el in elements]
                break
        result[key] = md("".join(parts)).strip() if parts else ""

    return result

# -------------------------------
# Load CSV
# -------------------------------
df = pd.read_csv("item.csv")
all_keys = {key for s in DOMAIN_SELECTORS.values() for key in s}
rows_data = {key: [] for key in all_keys}

for _, row in df.iterrows():
    comp_url = row["comp_url"]
    selectors, fetch_mode = get_domain_config(comp_url)

    if not selectors:
        print(f"[SKIP] No config for domain: {get_domain(comp_url)}")
        for key in all_keys:
            rows_data[key].append("")
        continue

    try:
        result = scrape_to_markdown(comp_url, selectors, fetch_mode)
        for key in all_keys:
            rows_data[key].append(result.get(key, ""))
        print(f"[OK] {row['web_id']} — {get_domain(comp_url)} — mode:{fetch_mode}")
    except Exception as e:
        for key in all_keys:
            rows_data[key].append("")
        print(f"[FAIL] {row['web_id']} — {e}")

# -------------------------------
# Output CSV
# -------------------------------
for key, values in rows_data.items():
    df[key] = values

output_file = "item_output.csv"
if os.path.exists(output_file):
    os.remove(output_file)

df.to_csv(output_file, index=False)
print(f"\nSaved to {output_file}")
