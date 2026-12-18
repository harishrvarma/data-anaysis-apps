"""
image.py
--------
Scrapes a PUBLIC Dropbox shared folder (no API token required).

Generates a CSV file with:
    folder_path     Relative path of the folder  (e.g. /Alden - 2152)
    folder_url      Dropbox web URL for the folder
    file_url        Direct download URL  (dl=1 appended)
    file_name       File name  (e.g. front.jpg)
    file_extension  File extension  (e.g. .jpg)

How it works:
  - Uses Playwright (headless Chromium) to render the JavaScript-heavy
    Dropbox pages — no login or API token required.
  - Handles Dropbox's virtualised / lazy-loading lists by scrolling until
    no new items appear.
  - Recursively follows all sub-folders found in each folder.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
ONE-TIME SETUP
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    pip install playwright
    playwright install chromium

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
USAGE
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    python image.py
    python image.py --url "DROPBOX_SHARED_URL"
    python image.py --output dropbox_files.csv
    python image.py --all           # include ALL file types (not just images)
    python image.py --visible       # show browser window (non-headless)
"""

import csv
import re
import argparse
import asyncio
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlparse, parse_qs, urlencode, urlunparse

# ── Default shared folder URL ──────────────────────────────────────────────
DEFAULT_URL = (
    "https://www.dropbox.com/scl/fo/6yerub6cpqki51jq78khm/"
    "ANXp-n08RRQwEy6yow_eOYE?rlkey=a9jywmj9g2phsbe17qg7p29wh"
    "&st=wtxcl3bz&e=1&dl=0"
)

# ── Image extensions (used when --all is NOT set) ──────────────────────────
IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".webp",
    ".gif", ".bmp", ".tiff", ".tif",
    ".svg", ".heic", ".avif",
}

# ── Playwright selectors (confirmed from live DOM inspection) ───────────────
LINK_SELECTOR  = "a.dig-Link.dig-Link--primary"

# ── CSV columns ────────────────────────────────────────────────────────────
FIELDNAMES = [
    "folder_path",
    "folder_name",
    "folder_url",
    "file_url",
    "file_name",
    "file_name_without_ext",
    "file_extension",
    "scraped_at",
]

# ── Scroll settings ────────────────────────────────────────────────────────────
SCROLL_STEP_PX    = 800     # pixels per scroll step
SCROLL_PAUSE_MS   = 700     # wait (ms) after each scroll for items to render
MAX_STALE_SCROLLS = 2       # stop if item count unchanged for this many scrolls


# ───────────────────────────────────────────────────────────────────────────
# Helpers
# ───────────────────────────────────────────────────────────────────────────

def _file_ext(name: str) -> str:
    """Return lowercase file extension including the dot, or ''."""
    return Path(name).suffix.lower()


def _extract_folder_id(root_url: str) -> str:
    """
    Extract the shared-folder ID segment from the root Dropbox URL.
    URL format: /scl/fo/<folder_id>/<key>
    """
    path = urlparse(root_url).path
    parts = [p for p in path.strip("/").split("/") if p]
    # parts = ['scl', 'fo', '<folder_id>', '<key>']
    return parts[2] if len(parts) >= 3 else ""


def _is_valid_folder_link(href: str, folder_id: str) -> bool:
    """
    Return True only if *href* is a full https Dropbox URL that sits
    inside the same shared folder (identified by *folder_id*).
    This rejects anchors (#privacy-page), relative paths, and
    links to other Dropbox pages.
    """
    if not href:
        return False
    parsed = urlparse(href)
    # Must be an absolute http(s) URL
    if parsed.scheme not in ("http", "https"):
        return False
    # Must be on dropbox.com
    if "dropbox.com" not in (parsed.netloc or ""):
        return False
    # Must belong to this shared folder
    if folder_id not in parsed.path:
        return False
    return True


def _is_file(href: str) -> bool:
    """
    Decide whether an href points to a file or a folder.
    Dropbox encodes both as the same URL structure; files always have an
    extension in the last URL path segment.
    """
    # Strip query string, decode, get last path segment
    path = urlparse(href).path
    last_seg = unquote(path.rstrip("/").split("/")[-1])
    return bool(_file_ext(last_seg))


def _make_download_url(href: str) -> str:
    """Replace dl=0 with dl=1 in the URL to force a direct download."""
    parsed = urlparse(href)
    params = parse_qs(parsed.query, keep_blank_values=True)
    params["dl"] = ["1"]
    # Remove 'e' and 'st' tracking params for a cleaner URL
    params.pop("e",  None)
    params.pop("st", None)
    new_query = urlencode({k: v[0] for k, v in params.items()})
    return urlunparse(parsed._replace(query=new_query))


def _folder_path_from_url(href: str, root_url: str) -> str:
    """
    Derive the relative folder path from the href.
    The path segments after the root folder's base path are the sub-path.

    Example:
      href      = .../6yerub6cpqki51jq78khm/ACu2_.../Alden%20-%202152?...
      returns   /Alden - 2152
    """
    root_path_parts = urlparse(root_url).path.strip("/").split("/")
    href_path_parts = urlparse(href).path.strip("/").split("/")

    # The root shared folder occupies the first N path segments.
    # Everything after is the relative path inside the shared folder.
    # Dropbox URL: /scl/fo/<folder_id>/<item_id>/<name>
    # The <item_id> at root level is the shared folder ID itself;
    # sub-items introduce a new <item_id> and then names.
    # We simply decode the path segments that look like names (not IDs).
    # IDs in Dropbox URLs are alphanumeric, ~20+ chars, mixed case/underscore.
    id_pattern = re.compile(r'^[A-Za-z0-9_\-]{15,}$')

    name_parts = [
        unquote(seg)
        for seg in href_path_parts
        if seg and not id_pattern.match(seg) and seg not in ("scl", "fo", "sh")
    ]

    return "/" + "/".join(name_parts) if name_parts else "/"


# ───────────────────────────────────────────────────────────────────────────
# Playwright page scraper
# ───────────────────────────────────────────────────────────────────────────

async def collect_all_links(page, folder_id: str) -> list[dict]:
    """
    Scroll through the current Dropbox page, collecting all unique
    item links that belong to the shared folder.
    Returns a list of {'href': ..., 'text': ...} dicts.

    Links that are anchors (#...), relative paths, or links outside
    the shared folder are silently ignored.
    """
    seen_hrefs: set[str] = set()
    items: list[dict]    = []
    stale_count          = 0

    while stale_count < MAX_STALE_SCROLLS:
        links = await page.query_selector_all(LINK_SELECTOR)
        prev_count = len(seen_hrefs)

        for link in links:
            href = await link.get_attribute("href") or ""
            text = (await link.inner_text()).strip()

            # ── Only keep valid Dropbox shared-folder links ─────────────
            if not _is_valid_folder_link(href, folder_id):
                continue

            if href not in seen_hrefs:
                seen_hrefs.add(href)
                items.append({"href": href, "text": text})

        if len(seen_hrefs) == prev_count:
            stale_count += 1
        else:
            stale_count = 0

        # Scroll down inside the page
        await page.evaluate(f"window.scrollBy(0, {SCROLL_STEP_PX})")
        await page.wait_for_timeout(SCROLL_PAUSE_MS)

    return items


async def scrape_folder(
    page,
    folder_url:  str,
    root_url:    str,
    all_files:   bool,
    folder_id:   str,
    depth:       int = 0,
    visited:     set | None = None,
) -> list[dict]:
    """
    Navigate to *folder_url* and collect all file/folder entries.
    Recurse into sub-folders.  Returns a list of CSV row dicts.

    *visited* tracks already-processed URLs to prevent infinite loops.
    """
    if visited is None:
        visited = set()

    # ── Guard: skip already-visited URLs ───────────────────────────────────
    # Normalise by stripping query-string tracking params for comparison
    norm_url = urlparse(folder_url)._replace(query="").geturl()
    if norm_url in visited:
        return []
    visited.add(norm_url)

    indent = "  " * depth
    folder_path = _folder_path_from_url(folder_url, root_url)
    print(f"{indent}📂  {folder_path or '/'}")

    # ── Safety: only navigate to valid http(s) URLs ─────────────────────────
    if not folder_url.startswith(("http://", "https://")):
        print(f"{indent}  ⚠️  Skipping invalid URL: {folder_url!r}")
        return []

    try:
        await page.goto(folder_url, wait_until="load", timeout=20000)
    except Exception as e:
        print(f"{indent}  ⚠️  Navigation failed: {e}")
        return []

    # Wait for the item list to appear
    try:
        await page.wait_for_selector(LINK_SELECTOR, timeout=8000)
    except Exception:
        print(f"{indent}  ⚠️  No items found (timeout or empty folder)")
        return []

    items = await collect_all_links(page, folder_id)
    rows: list[dict] = []
    sub_folder_urls: list[str] = []

    for item in items:
        href = item["href"]
        name = item["text"] or unquote(urlparse(href).path.rstrip("/").split("/")[-1])
        ext  = _file_ext(name)

        # ── Folder ─────────────────────────────────────────────────────────
        if not _is_file(href):
            sub_folder_urls.append(href)
            continue

        # ── File ────────────────────────────────────────────────────────────
        if not all_files and ext not in IMAGE_EXTENSIONS:
            continue

        file_url = _make_download_url(href)

        print(f"{indent}  📄  {name}")

        # folder_name = last non-empty segment of folder_path
        folder_name = folder_path.rstrip("/").split("/")[-1] if folder_path and folder_path != "/" else "/"

        rows.append({
            "folder_path":          folder_path,
            "folder_name":          folder_name,
            "folder_url":           folder_url,
            "file_url":             file_url,
            "file_name":            name,
            "file_name_without_ext": Path(name).stem,
            "file_extension":       ext,
            "scraped_at":           datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })

    # ── Recurse into sub-folders ────────────────────────────────────────────
    for sf_url in sub_folder_urls:
        sub_rows = await scrape_folder(
            page, sf_url, root_url, all_files,
            folder_id=folder_id, depth=depth + 1, visited=visited,
        )
        rows.extend(sub_rows)

    return rows


# ───────────────────────────────────────────────────────────────────────────
# Main
# ───────────────────────────────────────────────────────────────────────────

async def main_async(shared_url: str, output: str, all_files: bool, visible: bool) -> None:
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        print(
            "\n❌  Playwright is not installed.\n"
            "   Run:  pip install playwright\n"
            "         playwright install chromium\n"
        )
        return

    print("\n" + "=" * 60)
    print("Dropbox Folder Scraper  (no API token needed)")
    print("=" * 60)
    print(f"URL    : {shared_url[:72]}...")
    print(f"Output : {output}")
    print(f"Mode   : {'images only' if not all_files else 'all files'}")
    print("=" * 60 + "\n")

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=not visible)
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1280, "height": 900},
        )
        page = await context.new_page()

        folder_id = _extract_folder_id(shared_url)
        print(f"Folder ID : {folder_id}\n")

        rows = await scrape_folder(
            page,
            folder_url=shared_url,
            root_url=shared_url,
            all_files=all_files,
            folder_id=folder_id,
        )

        await browser.close()

    # ── Write CSV ───────────────────────────────────────────────────────────
    if not rows:
        print("\n❌  No files collected. Check the URL or try --all flag.")
        return

    with open(output, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)

    print(f"\n✅  CSV saved  →  {output}  ({len(rows)} files)")

    # ── Summary ─────────────────────────────────────────────────────────────
    folder_counts: dict[str, int] = {}
    for row in rows:
        folder_counts[row["folder_path"]] = folder_counts.get(row["folder_path"], 0) + 1

    print("\nFiles per folder:")
    for fp, cnt in sorted(folder_counts.items()):
        print(f"  {fp:<55}  {cnt:>4} file(s)")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Scrape a public Dropbox shared folder and export file info to CSV.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--url",
        default=DEFAULT_URL,
        help="Dropbox shared folder URL  (default: pre-configured Jackson folder)",
    )
    parser.add_argument(
        "--output",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "dropbox_files.csv"),
        help="Output CSV file  (default: dropbox_files.csv)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        dest="all_files",
        help="Include ALL file types, not just images",
    )
    parser.add_argument(
        "--visible",
        action="store_true",
        help="Show the browser window while scraping (non-headless mode)",
    )
    args = parser.parse_args()

    asyncio.run(main_async(args.url, args.output, args.all_files, args.visible))


if __name__ == "__main__":
    main()
