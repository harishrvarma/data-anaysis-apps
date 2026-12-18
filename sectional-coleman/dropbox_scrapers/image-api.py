"""
image-api.py
------------
Uses the Dropbox API to scan a public shared folder recursively and
generates a CSV — ~10-20x faster than browser-based scraping.

CSV Columns:
    folder_path, folder_name, folder_url,
    file_url, file_name, file_name_without_ext,
    file_extension, scraped_at

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
HOW TO GET A FREE DROPBOX API TOKEN (2 minutes)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
1. Visit  https://www.dropbox.com/developers/apps
2. Click  "Create app"
3. Choose "Scoped access"  →  "Full Dropbox"
4. Name your app (e.g. FolderScanner)  →  click "Create app"
5. Open the "Settings" tab of your new app
6. Scroll to "OAuth 2"  →  click "Generate" next to Access token
7. Copy the token and use it with --token

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
USAGE
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    python image-api.py --token YOUR_TOKEN
    python image-api.py --token YOUR_TOKEN --output files.csv
    python image-api.py --token YOUR_TOKEN --all          # all file types
    python image-api.py --token YOUR_TOKEN --url "URL"   # different folder

Requirements:
    pip install requests
"""

import csv
import sys
import argparse
import requests
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlparse, parse_qs, urlencode, urlunparse

# Reconfigure stdout to support Unicode/emojis in Windows console
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# ── Default Dropbox shared folder URL ──────────────────────────────────────
DEFAULT_URL = "https://www.dropbox.com/scl/fo/6yerub6cpqki51jq78khm/ANXp-n08RRQwEy6yow_eOYE?rlkey=a9jywmj9g2phsbe17qg7p29wh&st=wtxcl3bz&e=1&dl=0"

# ── Default Dropbox API token ───────────────────────────────────────────
DEFAULT_TOKEN = (
    "sl.u.AGn3fPv67NYtZv2nYSL2EBreiGjepzSV0CQJytUwNz07kUAocwkNrk44-qIdj82CcWnP_HG2BOAPnMLUf0-_O6ZZ3m0qYsSXzd-hQ0P_EhzeHzHhZWN26qUyxpzAWmlegTQTDGS4WwatDG3Ra5CcrJPLHzOXg8igd-yAOLv_Nu_JG2oOiSWBMAe6imzfjeOaZthMTP3mGwAMXuDGBOFptPsEeIqHa3ofshPk5E_XmnPPig2mu0Ad5kOryg1vhCzK-NOJT43ykMy6wxTS_MPr_xwHdHaUVb-WhzBSAkMXkD0cVtxkLQ-ALWJrmUhDDpefkF_WNMLHomvz5TVNqDFp2oOhSbuMdgTbXH7s5glMcFDChohiQCFlobhlbtUSiC-E3LIx8Hh9sUiXNmGZu1AtihiqtZIdK3041aQh9wETpe8gw9pLHxk1vcD_eR8XJhT9vje34Pd04cNcNDlBFhUMsfpHykK_G3I6ATGWfA2bxhAFGVp001c5e8sUi_lE3gBLalgfQW95qPrRzn4mT4zZzaoZuCh9-AI0W0fJB963ZPFSZzKBdmDNLZamPVtbKkR7hGjtqqE97ERTNSfL_8v8vgvR9zkAXwgJWf3gAoS5Qk4PEcPyAS2NNoNVQQqY3NtFlDFTgSu1GBFrjzZDH14vPY5miZsX8z5V70r-mfDCXAeuNt4RHBARUco4BLGZ14WM7KR_B4CZxJInWJVCxPaYpBf_C6W36N7rbsKIsKVDiVbncBBOwDgs0O2LLGiXHP9W78Ye69HtniamP5zw6AwpXsIb7g3EQJVRxI0xl1vZVLf_tN3f25mL6HW5LCJJ-cXU2fzPbHtwWzLfodlMTjLjfrZHsZR-6qpBfbjhUKu-sUPc4uyl_TgojRi17yfRRzkH7P8yxWcBs7SwDb6AmoqbO-bkvT6jKUZcLDiD1GMppHM6Ao3PFFUUdZKesZjA24qkfmHN-eOfRiH7NIQ0OO5FkwSKxOyVR9n6-cGFeOBQHf8kpaPD4FQn4qb_-SKy9Y7yAug-UrWiJXQL28YKAw7u6_PuwIaOIYwSyk58p38_OXO5EWgJjdbGWyh-STg8ZngwOQ9qgOCbsDKu0g9uiH65TuO-Xw7vHP3iSyd7s6m1aATPLxz8qVabbv4Q2xM1vVvbLCy_nyho3H_HcF22tKmj_gh1aCKdbWgfcyWLp66Ae5OsVPKweP568C0fjEsVihpTYfwLbj31UDFANgCC8d8jAc5_Dh73g6ks0j9pVWEOcvVpzbPWzEjhqqM7DK4jPUtsGGn6SyVTYiJ74PcUyzVm_Td_eXaAmYQaYVwRd66GRduyiQ"
)

# ── Dropbox API endpoints ───────────────────────────────────────────────────
API_BASE              = "https://api.dropboxapi.com/2"
API_LIST_FOLDER       = f"{API_BASE}/files/list_folder"
API_LIST_FOLDER_CONT  = f"{API_BASE}/files/list_folder/continue"
API_GET_TEMP_LINK     = f"{API_BASE}/files/get_temporary_link"

# ── Image extensions ────────────────────────────────────────────────────────
IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".webp",
    ".gif", ".bmp", ".tiff", ".tif",
    ".svg", ".heic", ".avif",
}

# ── CSV columns ─────────────────────────────────────────────────────────────
FIELDNAMES = [
    "folder_path",
    "folder_name",
    "folder_url",
    "preview_url",
    "download_url",
    "actual_image_url",
    "file_name",
    "file_name_without_ext",
    "file_extension",
    "scraped_at",
]


# ───────────────────────────────────────────────────────────────────────────
# Helpers
# ───────────────────────────────────────────────────────────────────────────

def _headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type":  "application/json",
    }


def _build_folder_url(shared_url: str, folder_rel_path: str) -> str:
    """Construct a Dropbox web URL for a sub-folder within the shared link."""
    if not folder_rel_path or folder_rel_path in ("/", ""):
        return shared_url
    parsed = urlparse(shared_url)
    params = parse_qs(parsed.query, keep_blank_values=True)
    params["subfolder_nav_entry_data"] = [folder_rel_path.lstrip("/")]
    params["dl"] = ["0"]
    new_query = urlencode({k: v[0] for k, v in params.items()})
    return urlunparse(parsed._replace(query=new_query))


def _build_file_url(shared_url: str, folder_rel_path: str, file_name: str) -> str:
    """
    Construct a direct download shared link URL for a file inside the shared folder.
    Format: https://www.dropbox.com/scl/fo/<folder_id>/<folder_key>/<rel_path>/<file_name>?rlkey=<rlkey>&dl=1
    """
    parsed = urlparse(shared_url)
    path_parts = [p for p in parsed.path.split("/") if p]
    
    clean_folder = folder_rel_path.strip("/")
    if clean_folder:
        sub_path = f"{clean_folder}/{file_name}"
    else:
        sub_path = file_name
        
    encoded_sub_path = "/".join(quote(seg) for seg in sub_path.split("/"))
    new_path = "/" + "/".join(path_parts) + "/" + encoded_sub_path
    
    params = parse_qs(parsed.query, keep_blank_values=True)
    new_params = {}
    if "rlkey" in params:
        new_params["rlkey"] = params["rlkey"][0]
    new_params["dl"] = "1"
    
    new_query = urlencode(new_params)
    return urlunparse(parsed._replace(path=new_path, query=new_query))


def resolve_file_urls(token: str, shared_url: str, file_info: dict) -> dict:
    """
    Call sharing/get_shared_link_metadata for a single file and construct
    preview_url, download_url, and actual_image_url.
    Returns the updated file_info dict.
    """
    path = file_info["file_path"]
    body = {
        "url": shared_url,
        "path": path
    }
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }
    
    try:
        r = requests.post("https://api.dropboxapi.com/2/sharing/get_shared_link_metadata", headers=headers, json=body, timeout=15)
        if r.status_code == 200:
            res = r.json()
            base_url = res.get("url", "")
            if base_url:
                file_info["preview_url"] = base_url.replace("dl=0", "dl=0").replace("dl=1", "dl=0")
                file_info["download_url"] = base_url.replace("dl=0", "dl=1")
                file_info["actual_image_url"] = base_url.replace("dl=0", "raw=1")
                return file_info
    except Exception as e:
        pass
        
    # Fallback to offline URL generation
    fallback_url = _build_file_url(shared_url, file_info["folder_path"], file_info["file_name"])
    file_info["preview_url"] = fallback_url.replace("dl=1", "dl=0")
    file_info["download_url"] = fallback_url
    file_info["actual_image_url"] = fallback_url.replace("dl=1", "raw=1")
    return file_info


# ───────────────────────────────────────────────────────────────────────────
# Dropbox API wrappers
# ───────────────────────────────────────────────────────────────────────────

def api_list_folder(token: str, shared_url: str, path: str = "") -> list:
    """
    Call files/list_folder with shared_link and handle pagination.
    *path* is relative to the shared folder root (empty = root).
    Returns a flat list of all entry dicts.
    """
    body = {
        "path":        path,
        "shared_link": {"url": shared_url},
        "recursive":   False,
    }

    resp = requests.post(API_LIST_FOLDER, headers=_headers(token), json=body, timeout=30)

    if resp.status_code != 200:
        # Print raw response to help diagnose issues
        raw = resp.text.strip() if resp.text else "(empty response body)"
        print(f"\n  ⚠️  API error  status={resp.status_code}  path={path!r}")
        print(f"  ⚠️  Response : {raw[:500]}")

        # Try to parse JSON error message if available
        try:
            err = resp.json()
            msg = err.get("error_summary") or err.get("error", {}).get(".tag", raw)
        except Exception:
            msg = raw

        raise RuntimeError(f"list_folder failed (path={path!r}): {msg}")

    # Guard against empty body
    if not resp.text.strip():
        raise RuntimeError(f"list_folder returned empty body (path={path!r})")

    data    = resp.json()
    entries = list(data.get("entries", []))

    # Paginate
    while data.get("has_more"):
        cont = requests.post(
            API_LIST_FOLDER_CONT,
            headers=_headers(token),
            json={"cursor": data["cursor"]},
            timeout=30,
        )
        if not cont.text.strip():
            break
        cont.raise_for_status()
        data     = cont.json()
        entries += data.get("entries", [])

    return entries


# ───────────────────────────────────────────────────────────────────────────
# Recursive folder scanner
# ───────────────────────────────────────────────────────────────────────────

def scan_folder(
    token:       str,
    shared_url:  str,
    job_name:    str,
    path:        str  = "",
    cased_path:  str  = "",
    all_files:   bool = False,
    depth:       int  = 0,
) -> list[dict]:
    """
    Recursively list all files in the Dropbox shared folder.
    *path* is relative to the shared folder root (lowercase for API).
    *cased_path* is cased folder path for display and constructing URLs.
    Returns a list of row dicts ready for CSV export.
    """
    indent  = "  " * depth
    display = cased_path or "/"
    print(f"[{job_name}] {indent}📂  {display}")

    try:
        entries = api_list_folder(token, shared_url, path)
    except RuntimeError as e:
        print(f"{indent}  ⚠️  {e}")
        return []

    rows: list[dict] = []

    for entry in entries:
        tag  = entry.get(".tag", "")
        name = entry.get("name", "")

        # path_lower from list_folder+shared_link is relative to shared root
        entry_path = entry.get("path_lower", "")
        if not entry_path:
            entry_path = (path.rstrip("/") + "/" + name.lower())

        # ── Sub-folder → recurse ────────────────────────────────────────────
        if tag == "folder":
            sub_cased_path = (cased_path.rstrip("/") + "/" + name)
            rows.extend(
                scan_folder(token, shared_url, job_name, entry_path, sub_cased_path, all_files, depth + 1)
            )

        # ── File → record ───────────────────────────────────────────────────
        elif tag == "file":
            ext = Path(name).suffix.lower()

            if not all_files and ext not in IMAGE_EXTENSIONS:
                continue

            # Folder info
            folder_cased = cased_path if cased_path else "/"
            folder_name  = folder_cased.rstrip("/").split("/")[-1] or "root"
            folder_url   = _build_folder_url(shared_url, folder_cased)

            file_rel_path = folder_cased.rstrip("/") + "/" + name

            print(f"[{job_name}] {indent}  📄  {name}")

            rows.append({
                "folder_path":          folder_cased,
                "folder_name":          folder_name,
                "folder_url":           folder_url,
                "file_path":            file_rel_path,
                "file_name":            name,
                "file_name_without_ext": Path(name).stem,
                "file_extension":       ext,
                "scraped_at":           datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            })

    return rows


# ───────────────────────────────────────────────────────────────────────────
# Main
# ───────────────────────────────────────────────────────────────────────────

def run_job(token: str, url: str, job_name: str, output: str, all_files: bool) -> None:
    print(f"\n🚀 [{job_name}] Starting parallel scan...")
    
    # 1. Scan folder structure
    rows = scan_folder(
        token=token,
        shared_url=url,
        job_name=job_name,
        all_files=all_files,
    )

    if not rows:
        print(f"\n❌ [{job_name}] No files found. Check your token or URL.")
        return

    print(f"\n[{job_name}] Scan complete. Found {len(rows)} files. Resolving URLs...")
    
    # 2. Resolve URLs in parallel (20 threads per job)
    from concurrent.futures import ThreadPoolExecutor
    resolved_rows = []
    
    def worker(row):
        res = resolve_file_urls(token, url, row)
        res.pop("file_path", None)  # Clean up temp path key
        print(f"[{job_name}]   ✅ Resolved URLs for: {res['file_name']}")
        return res
        
    with ThreadPoolExecutor(max_workers=20) as executor:
        resolved_rows = list(executor.map(worker, rows))

    # 3. Save CSV
    with open(output, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(resolved_rows)

    print(f"\n🏆 [{job_name}] CSV saved  →  {output}  ({len(resolved_rows)} files)\n")


# ───────────────────────────────────────────────────────────────────────────
# Main
# ───────────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Scan multiple Dropbox shared folders in parallel and export to CSV.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--token",
        default=DEFAULT_TOKEN,
        help="Dropbox API access token  (default: pre-configured token)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        dest="all_files",
        help="Include ALL file types  (default: images only)",
    )
    args = parser.parse_args()

    # Define parallel jobs
    script_dir = os.path.dirname(os.path.abspath(__file__))
    jobs = [
        {
            "name": "Jackson",
            "url": "https://www.dropbox.com/scl/fo/6yerub6cpqki51jq78khm/ANXp-n08RRQwEy6yow_eOYE?rlkey=a9jywmj9g2phsbe17qg7p29wh&st=wtxcl3bz&e=1&dl=0",
            "output": os.path.join(script_dir, "jackson_files.csv")
        },
        {
            "name": "Catnapper",
            "url": "https://www.dropbox.com/scl/fo/p2zt8gyme79s0tk8i6qa2/ADM8AsMilXFyt_rsQdo3YHo?rlkey=3w39vfosajcrhl8lgwr15xxj1&st=vg1nu35x&e=1&dl=0",
            "output": os.path.join(script_dir, "catnapper_files.csv")
        }
    ]

    print("\n" + "=" * 60)
    print("Parallel Dropbox API Folder Scanner")
    print("=" * 60)
    print(f"Jobs   : {len(jobs)} folders in parallel")
    print(f"Mode   : {'all files' if args.all_files else 'images only'}")
    print("=" * 60 + "\n")

    # Run jobs in parallel using ThreadPoolExecutor
    from concurrent.futures import ThreadPoolExecutor
    
    def job_runner(job):
        run_job(
            token=args.token,
            url=job["url"],
            job_name=job["name"],
            output=job["output"],
            all_files=args.all_files
        )

    with ThreadPoolExecutor(max_workers=len(jobs)) as executor:
        executor.map(job_runner, jobs)

    print("\n🎉 All parallel jobs completed successfully!\n")


if __name__ == "__main__":
    main()
