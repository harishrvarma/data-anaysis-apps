#!/usr/bin/env python3
"""
Article URL Generator Script (Web Search Edition - High Scale Concurrent Fast Failover)
-----------------------------------------------------------
Reads keywords & categories from 'keyword_article_url.csv', searches online (rotating between
Yahoo and DuckDuckGo Lite with User-Agent rotation, local-IP first, and proxy rotation on blocks)
for the top 5 informational articles for each keyword, and updates the file immediately in real-time.
"""

import os
import sys
import time
import urllib.request
import urllib.parse
import urllib.error
import re
import random
import threading
import pandas as pd
import concurrent.futures
from collections import Counter

# Define file paths relative to script location
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SUMMARY_CSV = os.path.join(SCRIPT_DIR, 'output', 'keyword_summary.csv')
OUTPUT_CSV = os.path.join(SCRIPT_DIR, 'output', 'keyword_summary_link.csv')

SOURCE_COLS = [
    "group_id", "group_name", "primary_keyword", "parent_context",
    "contextual_query", "taxonomy_level1", "taxonomy_level2", "taxonomy_level3",
    "total_keywords", "total_occurrences", "average_confidence", "needs_review",
]
LINK_COLS = ["link 1", "link 2", "link 3", "link 4", "link 5"]
ALL_COLS = SOURCE_COLS + ["progress_status", "retry_limit", "urls_count"] + LINK_COLS

# Thread Lock for safe file writing and DataFrame updating
df_lock = threading.Lock()

# Logging Configuration
import logging
LOG_FILE = os.path.join(SCRIPT_DIR, 'output', 'scrape_keyword_links.log')
os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)

# Add custom IMP level (25)
IMP_LEVEL_NUM = 25
logging.addLevelName(IMP_LEVEL_NUM, "IMP")

def log_imp(message, *args, **kws):
    logging.getLogger("get_articles_search").log(IMP_LEVEL_NUM, message, *args, **kws)

logger = logging.getLogger("get_articles_search")
logger.setLevel(logging.DEBUG)

# Clear existing handlers to prevent duplicate output
if logger.hasHandlers():
    logger.handlers.clear()

# File handler for all detailed logs (DEBUG level)
file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8", mode="a")
file_handler.setLevel(logging.DEBUG)
file_formatter = logging.Formatter("%(asctime)s [%(levelname)s] [%(threadName)s] %(message)s")
file_handler.setFormatter(file_formatter)
logger.addHandler(file_handler)

# Console handler for IMP and higher levels (IMP, WARNING, ERROR, CRITICAL)
console_handler = logging.StreamHandler(sys.stdout)
console_handler.setLevel(IMP_LEVEL_NUM)
console_formatter = logging.Formatter("%(asctime)s %(message)s")
console_handler.setFormatter(console_formatter)
logger.addHandler(console_handler)

# List of rotating desktop User-Agents to avoid rate limiting
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/146.0.0.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/146.0.0.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:140.0) Gecko/20100101 Firefox/140.0",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/145.0.0.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/19.4 Safari/605.1.15"
]

# Shared proxy list scraped at startup
PROXIES = []
last_scrape_time = 0.0
tasks_since_last_scrape = 0
is_scraping_proxies = False


def scrape_proxies():
    """
    Scrapes public HTTP/HTTPS proxies from multiple GitHub lists and free-proxy-list.net
    to rotate IP addresses dynamically when blocked.
    """
    sources = [
        "https://raw.githubusercontent.com/monosans/proxy-list/master/proxies/http.txt",
        "https://raw.githubusercontent.com/TheSpeedX/SOCKS-List/master/http.txt",
        "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=http&timeout=5000&country=all&ssl=yes&anonymity=anonymous",
        "https://free-proxy-list.net/"
    ]
    
    proxies = []
    headers = {'User-Agent': random.choice(USER_AGENTS)}
    
    for url in sources:
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=5) as response:
                content = response.read().decode('utf-8', errors='ignore')
                
            if "free-proxy-list.net" in url:
                rows = re.findall(r'<tr>(.*?)</tr>', content, re.DOTALL)
                for row in rows:
                    cols = re.findall(r'<td>(.*?)</td>', row)
                    if len(cols) >= 7:
                        ip = cols[0].strip()
                        port = cols[1].strip()
                        https = cols[6].strip().lower()
                        if re.match(r'^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}$', ip) and https == 'yes':
                            proxies.append(f"http://{ip}:{port}")
            else:
                found = re.findall(r'(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}):(\d+)', content)
                for ip, port in found:
                    proxies.append(f"http://{ip}:{port}")
        except Exception as e:
            logger.debug(f"Failed to scrape proxies from {url}: {e}")
            
    unique_proxies = list(dict.fromkeys(proxies))
    logger.info(f"Scraped {len(unique_proxies)} unique public proxies for dynamic IP failover.")
    return unique_proxies


def check_and_refresh_proxies(force=False):
    """
    Checks if we need to refresh the proxy list and pulls a fresh set of IPs if so.
    Ensures thread-safe access and non-blocking network calls so performance isn't affected.
    """
    global PROXIES, last_scrape_time, tasks_since_last_scrape, is_scraping_proxies
    
    should_scrape = False
    with df_lock:
        if is_scraping_proxies:
            return
            
        current_time = time.time()
        # Refresh conditions:
        # 1. force is True (e.g. startup)
        # 2. PROXIES list is low (< 15 proxies left)
        # 3. We've completed a bunch of tasks (>= 20) and at least 30 seconds passed since last scrape
        if (force or 
            len(PROXIES) < 15 or 
            (tasks_since_last_scrape >= 20 and current_time - last_scrape_time > 30)):
            is_scraping_proxies = True
            should_scrape = True
            tasks_since_last_scrape = 0
            
    if should_scrape:
        try:
            log_imp("Refreshing proxy list dynamically to rotate IPs...")
            fresh_proxies = scrape_proxies()
            if fresh_proxies:
                with df_lock:
                    PROXIES = fresh_proxies
                    last_scrape_time = time.time()
                log_imp(f"Successfully refreshed proxy list. Available proxies: {len(PROXIES)}")
            else:
                log_imp("Fetched 0 proxies. Keeping existing proxy list.")
        except Exception as e:
            logger.warning(f"Error during dynamic proxy refresh: {e}")
        finally:
            with df_lock:
                is_scraping_proxies = False


def fetch_html(url, data=None, headers=None, timeout=5, reasons=None):
    """
    Fetches HTML page. First attempts to load directly from local IP for maximum speed.
    If blocked (429, 500 INKApi Error) or timed out, falls back to dynamic proxy rotation.
    """
    global PROXIES
    default_headers = get_browser_headers()
    if headers is not None:
        default_headers.update(headers)
    headers = default_headers
        
    # 1. Attempt requesting directly from local IP first for sub-second speed
    try:
        req = urllib.request.Request(url, data=data, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.read().decode('utf-8', errors='ignore')
    except urllib.error.HTTPError as e:
        if reasons is not None:
            reasons.append(f"Local IP blocked on {url} (HTTP {e.code})")
        # Trigger proxy fallback on rate limits (429) or gateway server errors (500 INKApi)
        if e.code in [429, 500]:
            pass
        else:
            raise e
    except Exception as e:
        if reasons is not None:
            reasons.append(f"Local IP connection failed on {url} ({type(e).__name__}: {e})")
        pass
        
    # 2. Trigger proxy IP rotation if local IP is blocked/timed out
    if PROXIES:
        attempts = 0
        max_attempts = min(5, len(PROXIES))
        failed_proxies = []
        while attempts < max_attempts:
            proxy = random.choice(PROXIES)
            proxy_handler = urllib.request.ProxyHandler({'http': proxy, 'https': proxy})
            opener = urllib.request.build_opener(proxy_handler)
            req = urllib.request.Request(url, data=data, headers=headers)
            try:
                # Tight 2.5-second timeout on proxies to prevent hanging
                with opener.open(req, timeout=2.5) as response:
                    return response.read().decode('utf-8', errors='ignore')
            except Exception as e:
                failed_proxies.append(f"{proxy} ({type(e).__name__}: {e})")
                # Thread-safe removal of dead proxy
                with df_lock:
                    if proxy in PROXIES:
                        try:
                            PROXIES.remove(proxy)
                        except ValueError:
                            pass
                attempts += 1
        if reasons is not None:
            reasons.append(f"Proxy attempts failed on {url} (Tried: {', '.join(failed_proxies)})")
    else:
        if reasons is not None:
            reasons.append(f"Proxy list is empty when trying to fetch {url}")
                
    return ""


def make_request_with_retry(url, max_retries=3, initial_backoff=2.0, timeout=10, headers=None):
    """
    Performs an HTTP request with exponential backoff on 429 (Too Many Requests) or connection errors.
    Used for verifying destination page accessibility.
    """
    if headers is None:
        headers = get_browser_headers()
        
    retries = 0
    backoff = initial_backoff
    
    while retries < max_retries:
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return response.read(), response.getcode()
        except urllib.error.HTTPError as e:
            if e.code == 429:
                retry_after = e.headers.get('Retry-After')
                try:
                    sleep_time = float(retry_after) if retry_after else backoff
                except ValueError:
                    sleep_time = backoff
                
                logger.warning(f"Rate limit (429) hit. Retrying in {sleep_time:.2f} seconds...")
                time.sleep(sleep_time)
                retries += 1
                backoff *= 2.0
            else:
                raise e
        except Exception:
            time.sleep(backoff)
            retries += 1
            backoff *= 2.0
            
    raise Exception(f"Max retries ({max_retries}) exceeded for URL: {url}")


def check_url_accessibility(url):
    """
    Verifies that the URL is active and accessible via a fast HTTP request.
    Returns True if response code is 200, False otherwise.
    """
    try:
        _, status = make_request_with_retry(url, max_retries=1, initial_backoff=1.0, timeout=3)
        return status == 200
    except Exception:
        return False


def get_domain(url):
    """
    Extracts the base domain from a URL to check for diversity.
    """
    try:
        parsed = urllib.parse.urlparse(url)
        return parsed.netloc.lower()
    except Exception:
        return ""


def is_basic_domain_url(url: str) -> bool:
    """Check if the URL is just a basic domain homepage with no deep content path."""
    try:
        parsed = urllib.parse.urlparse(url)
        path = parsed.path.strip("/")
        if not path or path.lower() in ("index.html", "index.php", "index.htm", "default.aspx"):
            query = parsed.query
            if not query:
                return True
            # If query only contains common generic tracking/locale params
            params = urllib.parse.parse_qs(query)
            meaningful_keys = [
                k for k in params.keys() 
                if k.lower() not in ("locale", "lang", "ref", "hl", "language", "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content")
            ]
            if not meaningful_keys:
                return True
        return False
    except Exception:
        return False


def get_browser_headers():
    """
    Generates standard browser headers with rotated user agent and appropriate referer
    to mimic a real human visitor and avoid bot-detection.
    """
    return {
        'User-Agent': random.choice(USER_AGENTS),
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.5',
        'Connection': 'keep-alive',
        'Upgrade-Insecure-Requests': '1',
        'Cache-Control': 'max-age=0'
    }


def clean_query_term(term: str) -> str:
    """
    Cleans a search query term by removing duplicate words, special characters,
    and limiting its length to avoid search engine WAF blocks and parser errors.
    """
    # Remove quotes and special symbols
    term = term.replace('"', '').replace("'", "").replace(">", " ").replace("<", " ").strip()
    
    # Split into words
    words = term.split()
    if not words:
        return ""
        
    # Remove duplicate words while preserving order
    seen = set()
    unique_words = []
    for w in words:
        w_lower = w.lower()
        if w_lower not in seen:
            seen.add(w_lower)
            unique_words.append(w)
            
    # Reconstruct the cleaned term
    cleaned = " ".join(unique_words)
    
    # If the term is still extremely long, truncate it
    if len(cleaned) > 80:
        cleaned = cleaned[:80].rsplit(' ', 1)[0]
        
    return cleaned


def load_and_initialize_dataframe() -> pd.DataFrame:
    """
    Loads output file if it exists, cleans duplicate or homepage links,
    and initializes it from summary file if it does not exist.
    """
    # If the output file already exists, read it
    if os.path.exists(OUTPUT_CSV):
        log_imp(f"Loading existing progress from: {OUTPUT_CSV}")
        df = pd.read_csv(OUTPUT_CSV)
        # Ensure all required columns exist and convert progress/link columns to string to avoid pandas dtype conflicts
        for col in ALL_COLS:
            if col not in df.columns:
                df[col] = ""
            else:
                if col in ["progress_status", "retry_limit", "urls_count"] or col.startswith("link "):
                    def to_clean_str(val):
                        if pd.isna(val):
                            return ""
                        try:
                            f = float(val)
                            if f.is_integer():
                                return str(int(f))
                        except (ValueError, TypeError):
                            pass
                        return str(val).strip()
                    df[col] = df[col].apply(to_clean_str)
                
        # Clean existing rows (remove duplicates / basic homepage URLs)
        cleaned_count = 0
        for idx, row in df.iterrows():
            # Extract non-empty links
            existing_links = []
            for i in range(1, 6):
                val = row.get(f"link {i}")
                if pd.isna(val):
                    val = ""
                val = str(val).strip()
                if val and val.lower() != "nan" and val.lower() != "unable to find":
                    existing_links.append(val)
                    
            unique_links = []
            for link in existing_links:
                if link not in unique_links:
                    unique_links.append(link)
                    
            non_basic_links = [l for l in unique_links if not is_basic_domain_url(l)]
            
            if len(existing_links) != len(unique_links) or len(unique_links) != len(non_basic_links):
                df.at[idx, "progress_status"] = ""  # reset to re-run
                df.at[idx, "retry_limit"] = "0"     # reset retry limit so it can re-run fully
                df.at[idx, "urls_count"] = str(len(non_basic_links))
                for i in range(1, 6):
                    df.at[idx, f"link {i}"] = non_basic_links[i-1] if i-1 < len(non_basic_links) else ""
                cleaned_count += 1
            else:
                if pd.isna(row.get("urls_count")) or row.get("urls_count") == "":
                    df.at[idx, "urls_count"] = str(len(unique_links))
                    
            # If progress_status is empty/blank, reset retry_limit to "0" to ensure it gets processed
            orig_status = row.get("progress_status")
            if pd.isna(orig_status) or str(orig_status).strip() == "":
                df.at[idx, "retry_limit"] = "0"
            elif pd.isna(row.get("retry_limit")) or row.get("retry_limit") == "":
                df.at[idx, "retry_limit"] = "0"
                
        if cleaned_count > 0:
            log_imp(f"Cleaned {cleaned_count} rows with duplicate or homepage links (reset status to re-run).")
            df[ALL_COLS].to_csv(OUTPUT_CSV, index=False)
            
        return df
        
    # If OUTPUT_CSV does not exist, let's create it
    log_imp(f"Output file {OUTPUT_CSV} not found. Initializing...")
    
    # Try reading keyword_summary.csv
    if os.path.exists(SUMMARY_CSV):
        logger.info(f"Reading source rows from summary: {SUMMARY_CSV}")
        source_df = pd.read_csv(SUMMARY_CSV)
    else:
        raise FileNotFoundError(f"Could not find {SUMMARY_CSV} to initialize output file.")
        
    # Normalize and sort source dataframe
    if 'needs_review' in source_df.columns:
        source_df['needs_review'] = source_df['needs_review'].astype(str).str.strip().str.upper()
        
    if 'total_occurrences' in source_df.columns:
        source_df['total_occurrences'] = pd.to_numeric(source_df['total_occurrences'], errors='coerce')
        
    # Sort: needs_review ascending (FALSE before TRUE), total_occurrences descending (DESC)
    sort_cols = []
    sort_ascending = []
    if 'needs_review' in source_df.columns:
        sort_cols.append('needs_review')
        sort_ascending.append(True)
    if 'total_occurrences' in source_df.columns:
        sort_cols.append('total_occurrences')
        sort_ascending.append(False)
        
    if sort_cols:
        source_df = source_df.sort_values(by=sort_cols, ascending=sort_ascending)
        
    source_df = source_df.reset_index(drop=True)
    
    # Build initial dataframe
    df = source_df.copy()
    for col in ["progress_status", "retry_limit", "urls_count"]:
        df[col] = ""
    for i in range(1, 6):
        df[f"link {i}"] = ""
        
    df["retry_limit"] = "0"
    df["urls_count"] = "0"
    
    # Save initial file so it exists from the start
    os.makedirs(os.path.dirname(OUTPUT_CSV), exist_ok=True)
    df[ALL_COLS].to_csv(OUTPUT_CSV, index=False)
    log_imp(f"Initialized {OUTPUT_CSV} with {len(df)} rows.")
    return df


def is_valid_article_url(url):
    """
    Filters out unwanted social platforms, search engines, and commercial storefronts.
    """
    url_lower = url.lower()
    
    # Filter out basic domain/homepage URLs to avoid saving invalid article links
    if is_basic_domain_url(url):
        return False
        
    blocked_domains = [
        'yahoo.com', 'yimg.com', 'doubleclick.net', 'google.com', 'amazon.com', 'amazon.in', 'amazon.',
        'ebay.com', 'ebay.', 'youtube.com', 'facebook.com', 'twitter.com', 'instagram.com',
        'pinterest.com', 'wikipedia.org', 'wiktionary.org', 'reddit.com', 'quora.com',
        'bing.com', 'uservoice.com', 'shopify.com', 'linkedin.com', 'linkedin', 'linked-in',
        'medium.com', 'freelancer.com', 'upwork.com', 'fiverr.com', 'indeed.com', 'glassdoor.com',
        'simplyhired.com', 'ziprecruiter.com', 'duckduckgo.com'
    ]
    
    for d in blocked_domains:
        if d in url_lower:
            return False
            
    if '/search' in url_lower or '/aclick' in url_lower or 'anomaly.js' in url_lower:
        return False
        
    unwanted_path_segments = [
        '/help-pages/', '/help/', '/support/', '/about/', '/privacy/', '/terms/',
        '/faq/', '/faqs/', '/contact/', '/careers/', '/jobs/', '/job-search/',
        '/policies/', '/cookie-policy/', '/legal/', '/signup/', '/login/'
    ]
    for seg in unwanted_path_segments:
        if seg in url_lower:
            return False
            
    return True


def is_informational_article(url):
    """
    Strictly filters out buyer lists, shopping recommendations, and review picks,
    prioritizing detailed technology guides, explanations, and vs comparisons.
    """
    url_lower = url.lower()
    
    # Block terms that explicitly indicate buyer guides or commercial shopping recommendations
    buyer_indicators = [
        '/picks/', '/deals/', 'best-deals', 'cheap-', 'under-', 'buy-',
        '/product/', '/shop/', 'discount', 'coupon', 'promo', 'gift-guide',
        'best-laptops', 'best-tablets', 'best-smartphones', 'best-scanners',
        'best-', '-best', 'review', 'top-', '/reviews/', '/compare/',
        '/store/', '/cart/', '/checkout/', 'pricing', 'price', '/price/',
        'how-much-is', 'cost-of', '/s?k=', 'job-search', '/careers/', '/jobs/'
    ]
    for term in buyer_indicators:
        if term in url_lower:
            return False
            
    return True


def is_google_blocked(html: str) -> bool:
    if not html:
        return True
    html_lower = html.lower()
    return any(sig in html_lower for sig in [
        "sorry/index", "captcha", "recaptcha", 
        "unusual traffic", "having trouble accessing google search"
    ])


def is_bing_blocked(html: str) -> bool:
    if not html:
        return True
    html_lower = html.lower()
    return any(sig in html_lower for sig in ["captcha", "blocked", "unusual traffic"])


def is_yahoo_blocked(html: str) -> bool:
    if not html:
        return True
    html_lower = html.lower()
    return any(sig in html_lower for sig in ["inkapi", "unusual activity", "robot", "captcha"])


def is_ddg_blocked(html: str) -> bool:
    if not html:
        return True
    html_lower = html.lower()
    return any(sig in html_lower for sig in ["ddg-lms", "captcha", "blocked"])


def is_mojeek_blocked(html: str) -> bool:
    if not html:
        return True
    html_lower = html.lower()
    return any(sig in html_lower for sig in ["captcha", "blocked"])


def search_online(query, reasons=None):
    """
    Queries search engines, prioritizing Google and Bing first, with Yahoo,
    DuckDuckGo Lite, and Mojeek as fallbacks, using custom headers and proxy rotation on blocks.
    """
    engines = ['google', 'bing', 'yahoo', 'duckduckgo', 'mojeek']
    
    for engine in engines:
        if engine == 'google':
            encoded_query = urllib.parse.quote(query)
            url = f"https://www.google.com/search?q={encoded_query}&gbv=1&hl=en"
            headers = get_browser_headers()
            try:
                html = fetch_html(url, headers=headers, timeout=5, reasons=reasons)
                if is_google_blocked(html):
                    if reasons is not None:
                        reasons.append("Google engine request blocked (captcha/unusual traffic)")
                    continue
                
                # Extract links
                matches = re.findall(r'href=["\']([^"\']+)["\']', html)
                extracted = []
                for href in matches:
                    clean_href = href.replace('&amp;', '&')
                    if '/url?q=' in clean_href:
                        parsed = urllib.parse.urlparse(clean_href)
                        params = urllib.parse.parse_qs(parsed.query)
                        if 'q' in params:
                            url_val = params['q'][0]
                            if url_val.startswith('http'):
                                extracted.append(url_val)
                    elif clean_href.startswith('http') and not any(d in clean_href for d in ['google.', 'gstatic.com', 'youtube.com', 'googleadservices.com']):
                        extracted.append(clean_href)
                
                if extracted:
                    return list(dict.fromkeys(extracted))
                else:
                    if reasons is not None:
                        reasons.append(f"Google found no organic link matches for query '{query}'")
            except Exception as e:
                if reasons is not None:
                    reasons.append(f"Google search error for query '{query}': {type(e).__name__}: {e}")
                pass

        elif engine == 'bing':
            encoded_query = urllib.parse.quote(query)
            url = f"https://www.bing.com/search?q={encoded_query}&setlang=en"
            headers = get_browser_headers()
            try:
                html = fetch_html(url, headers=headers, timeout=5, reasons=reasons)
                if is_bing_blocked(html):
                    if reasons is not None:
                        reasons.append("Bing engine request blocked (captcha/unusual traffic)")
                    continue
                
                # Extract links under h2 tags
                matches = re.findall(r'<h2><a\s+[^>]*href="([^"]+)"', html)
                extracted = []
                ignore_domains = ['microsoft.com', 'bing.com', 'live.com', 'msn.com', 'w3.org', 'schema.org']
                for link in matches:
                    if link.startswith('http') and not any(d in link for d in ignore_domains):
                        extracted.append(link)
                
                if extracted:
                    return list(dict.fromkeys(extracted))
                else:
                    if reasons is not None:
                        reasons.append(f"Bing found no organic link matches for query '{query}'")
            except Exception as e:
                if reasons is not None:
                    reasons.append(f"Bing search error for query '{query}': {type(e).__name__}: {e}")
                pass

        elif engine == 'mojeek':
            encoded_query = urllib.parse.quote(query)
            url = f"https://www.mojeek.com/search?q={encoded_query}"
            headers = get_browser_headers()
            try:
                html = fetch_html(url, headers=headers, timeout=5, reasons=reasons)
                if is_mojeek_blocked(html):
                    if reasons is not None:
                        reasons.append("Mojeek engine request blocked")
                    continue
                
                # Extract links matching class="title" or class="ob" in Mojeek search result structure
                matches = re.findall(r'href="([^"]+)"[^>]*class="(?:title|ob)"', html)
                matches += re.findall(r'class="(?:title|ob)"[^>]*href="([^"]+)"', html)
                
                extracted = []
                for link in matches:
                    if link.startswith('http'):
                        extracted.append(link)
                if extracted:
                    return list(dict.fromkeys(extracted))
                else:
                    if reasons is not None:
                        reasons.append(f"Mojeek found no link matches in HTML for query '{query}'")
            except Exception as e:
                if reasons is not None:
                    reasons.append(f"Mojeek search error for query '{query}': {type(e).__name__}: {e}")
                pass
                
        elif engine == 'duckduckgo':
            try:
                url = "https://lite.duckduckgo.com/lite/"
                data = urllib.parse.urlencode({'q': query}).encode('utf-8')
                
                # Use authentic browser headers for DuckDuckGo Lite post request
                headers = get_browser_headers()
                headers['Referer'] = 'https://lite.duckduckgo.com/'
                headers['Content-Type'] = 'application/x-www-form-urlencoded'
                
                # Fetch search results (local IP first, fallback to proxy)
                html = fetch_html(url, data=data, headers=headers, timeout=5, reasons=reasons)
                if is_ddg_blocked(html):
                    if reasons is not None:
                        reasons.append("DuckDuckGo engine request blocked")
                    continue
                
                # Extract links layout-agnostically: class="result-link" class='result-link'
                extracted = []
                for a_tag in re.findall(r'<a\s+[^>]+>', html):
                    if re.search(r'class=\s*[\'"]result-link[\'"]', a_tag):
                        href_match = re.search(r'href=\s*[\'"]([^\'"]+)[\'"]', a_tag)
                        if href_match:
                            link = href_match.group(1)
                            if '/l/?' in link:
                                parsed = urllib.parse.urlparse(link)
                                params = urllib.parse.parse_qs(parsed.query)
                                if 'uddg' in params:
                                    link = params['uddg'][0]
                            if link.startswith('http'):
                                extracted.append(link)
                if extracted:
                    return list(dict.fromkeys(extracted))
                else:
                    if reasons is not None:
                        reasons.append(f"DuckDuckGo found no link matches in HTML for query '{query}'")
            except Exception as e:
                if reasons is not None:
                    reasons.append(f"DuckDuckGo search error for query '{query}': {type(e).__name__}: {e}")
                pass
                
        elif engine == 'yahoo':
            encoded_query = urllib.parse.quote(query)
            url = f"https://search.yahoo.com/search?q={encoded_query}"
            
            # Use authentic browser headers for Yahoo search request
            headers = get_browser_headers()
            headers['Referer'] = 'https://search.yahoo.com/'
            
            try:
                # Fetch search results (local IP first, fallback to proxy)
                html = fetch_html(url, headers=headers, timeout=5, reasons=reasons)
                if is_yahoo_blocked(html):
                    if reasons is not None:
                        reasons.append("Yahoo engine request blocked (captcha/unusual traffic)")
                    continue
                
                matches = re.findall(r'RU=([^/&\"\'\s\>]+)', html)
                extracted_urls = []
                for m in matches:
                    decoded = urllib.parse.unquote(m)
                    if decoded.startswith('http'):
                        extracted_urls.append(decoded)
                if extracted_urls:
                    return list(dict.fromkeys(extracted_urls))
                else:
                    if reasons is not None:
                        reasons.append(f"Yahoo found no link matches in HTML for query '{query}'")
            except urllib.error.HTTPError as e:
                if reasons is not None:
                    reasons.append(f"Yahoo HTTPError {e.code} on query '{query}'")
                # Handle Yahoo gateway 500 internal server / INKApi Errors gracefully
                if e.code == 500 or "inkapi" in str(e).lower():
                    pass
            except Exception as e:
                if reasons is not None:
                    reasons.append(f"Yahoo search error for query '{query}': {type(e).__name__}: {e}")
                pass
                
    return []


def normalize_string(s: str) -> str:
    """Normalizes a string by converting to lowercase and stripping all whitespace."""
    return "".join(str(s).split()).lower()


def get_top_articles(keyword: str, category: str, taxonomy_level3: str = "", reasons=None) -> list:
    """
    Searches online for the top 5 informational articles for the keyword and category.
    """
    # 1. Clean and deduplicate the keyword and full category path
    clean_kw = clean_query_term(keyword)
    
    # Clean the full category by replacing '>' with space and cleaning
    cat_clean_string = category.replace(">", " ") if category else ""
    clean_cat_full = clean_query_term(cat_clean_string)
    
    # Construct combined base query by appending category to keyword, preventing word duplicates
    if clean_cat_full:
        combined_base = clean_query_term(f"{keyword} in '{cat_clean_string}'")
    else:
        combined_base = clean_kw
        
    # Standardize taxonomy_level3 fallback logic
    clean_t3 = clean_query_term(taxonomy_level3)
    
    # Formulate clean, human-like informational search queries combining both
    queries = []
    queries.append(f"what is {clean_kw} in {clean_t3} for hardware electronics or datacentre parts -software")
    queries.append(f"explain how {clean_kw} work in {clean_t3} for hardware electronics or datacentre parts -software")
    
    candidates = []
    seen_urls = set()
    
    # 2. Query search engines sequentially
    for query in queries:
        if len(candidates) >= 8:
            break
        search_results = search_online(query, reasons)
        if not search_results:
            if reasons is not None:
                reasons.append(f"Query '{query}' returned no candidate URLs")
        for url in search_results:
            if url not in seen_urls and is_valid_article_url(url):
                if not is_informational_article(url):
                    if reasons is not None:
                        reasons.append(f"Candidate URL '{url}' filtered out as non-informational")
                    continue
                seen_urls.add(url)
                candidates.append(url)
                
        # Sleep polite 1.0 second between search engine hits in this thread
        time.sleep(1.0)
        
    collected_urls = []
    domain_counts = Counter()

    # 3. Validate candidate links sequentially inside this thread
    for url in candidates:
        if check_url_accessibility(url):
            domain = get_domain(url)
            if domain_counts[domain] < 2:
                collected_urls.append(url)
                domain_counts[domain] += 1
                if len(collected_urls) >= 5:
                    break
        else:
            if reasons is not None:
                reasons.append(f"Candidate URL '{url}' failed accessibility check (not 200)")

    # 4. Fallback: If we don't have 5 URLs, relax and search with the combined base
    if len(collected_urls) < 5:
        query = combined_base
        search_results = search_online(query, reasons)
        if not search_results:
            if reasons is not None:
                reasons.append(f"Fallback query '{query}' returned no candidate URLs")
        fallback_candidates = []
        for url in search_results:
            if url not in seen_urls and is_valid_article_url(url):
                if not is_informational_article(url):
                    if reasons is not None:
                        reasons.append(f"Fallback candidate URL '{url}' filtered out as non-informational")
                    continue
                seen_urls.add(url)
                fallback_candidates.append(url)

        for url in fallback_candidates:
            if check_url_accessibility(url):
                domain = get_domain(url)
                if domain_counts[domain] < 2:
                    collected_urls.append(url)
                    domain_counts[domain] += 1
                    if len(collected_urls) >= 5:
                        break
            else:
                if reasons is not None:
                    reasons.append(f"Fallback candidate URL '{url}' failed accessibility check (not 200)")

    return collected_urls[:5]


def main():
    start_time = time.time()
    
    # Scrape fresh proxies for dynamic IP rotation failover at startup
    check_and_refresh_proxies(force=True)
    
    # 1. Load and initialize DataFrame
    df = load_and_initialize_dataframe()
    
    # Ensure all row columns have proper string representation for matching
    df['progress_status'] = df['progress_status'].fillna('').astype(str)
    df['retry_limit'] = df['retry_limit'].fillna('0').astype(str)
    df['urls_count'] = df['urls_count'].fillna('0').astype(str)
    for col in LINK_COLS:
        df[col] = df[col].fillna('').astype(str)

    # 2. Filter pending tasks
    # progress_status != 'Success' AND retry_limit < 3
    def get_retry_val(val):
        try:
            return int(float(val))
        except ValueError:
            return 0

    retry_limits_int = df['retry_limit'].apply(get_retry_val)
    mask_pending = (df['progress_status'] != 'Success') & (retry_limits_int < 3)
    pending_df = df[mask_pending]
    
    total_all = len(df)
    total_pending = len(pending_df)
    
    log_imp(f"Total rows in dataset: {total_all}")
    log_imp(f"Pending/Failed rows to process: {total_pending}")
    
    if total_pending == 0:
        log_imp("No pending or retryable rows found. All rows are already Success or retry limit is reached!")
        return

    # Check for CLI limit or env limit
    limit = int(os.environ.get("EXECUTE_LIMIT", 0))
    for i, arg in enumerate(sys.argv):
        if arg in ("--limit", "-l") and i + 1 < len(sys.argv):
            try:
                limit = int(sys.argv[i + 1])
            except ValueError:
                pass
            break
            
    if limit > 0:
        pending_df = pending_df.head(limit)
        log_imp(f"Applied limit of {limit} rows. Processing {len(pending_df)} tasks.")
        
    total_tasks = len(pending_df)
    processed_count = 0
    success_count = 0
    failed_count = 0
    
    # Prepare task list: (row_idx, keyword, category, taxonomy_level3, current_retries)
    tasks = []
    for idx, row in pending_df.iterrows():
        # Get contextual_query as keyword
        keyword = str(row.get('contextual_query', '')).strip()
        
        # Get category as taxonomy level path
        t1 = str(row.get('taxonomy_level1', '')).strip()
        t2 = str(row.get('taxonomy_level2', '')).strip()
        t3 = str(row.get('taxonomy_level3', '')).strip()
        
        levels = [l for l in [t1, t2, t3] if l]
        category = " > ".join(levels) if levels else "Hardware"
        
        # Fallback to deepest available taxonomy level if level 3 is empty
        taxonomy_level3 = t3 if t3 else (t2 if t2 else (t1 if t1 else "Hardware"))
        
        try:
            current_retries = int(float(row.get('retry_limit', '0')))
        except ValueError:
            current_retries = 0
            
        tasks.append((idx, keyword, category, taxonomy_level3, current_retries))

    def process_task(task):
        nonlocal processed_count, success_count, failed_count
        row_idx, keyword, category, taxonomy_level3, current_retries = task
        
        # Check if we need to dynamically refresh proxy IPs
        check_and_refresh_proxies()
        
        new_retries = current_retries + 1
        
        logger.info(f"  [Processing] Keyword: '{keyword}' | Category: '{category}' | Attempt: {new_retries}/3")
        
        # Fetch links
        reasons = []
        links = get_top_articles(keyword, category, taxonomy_level3, reasons)
        
        # Pad links to at least 5 elements with empty strings (blank)
        padded_links = list(links)
        while len(padded_links) < 5:
            padded_links.append("")
        padded_links = padded_links[:5]
        
        if len(links) >= 1:
            progress_status = "Success"
        else:
            progress_status = "Failed"
            # Log the reason for failure
            logger.info(f"  [Failure Info] Keyword: '{keyword}' failed to get any links. Reasons:\n  - " + "\n  - ".join(reasons))
            
        urls_count = len(links)
        
        # Thread-safe updates and instant in-place writing
        with df_lock:
            df.at[row_idx, 'progress_status'] = progress_status
            df.at[row_idx, 'retry_limit'] = str(new_retries)
            df.at[row_idx, 'urls_count'] = str(urls_count)
            for i in range(1, 6):
                df.at[row_idx, f"link {i}"] = padded_links[i-1]
                
            processed_count += 1
            if progress_status == "Success":
                success_count += 1
            else:
                failed_count += 1
                
            global tasks_since_last_scrape
            tasks_since_last_scrape += 1
                
            if progress_status == "Success":
                log_imp(f"  [Success] Finished: '{keyword}' -> {progress_status} | Links: {urls_count} ({processed_count}/{total_tasks})")
            else:
                log_imp(f"  [FAILED] Finished: '{keyword}' -> {progress_status} | Links: {urls_count} ({processed_count}/{total_tasks})")
            
            # Save immediately to CSV in real-time
            df[ALL_COLS].to_csv(OUTPUT_CSV, index=False)

    # Process tasks in parallel with a thread pool of 6 workers
    log_imp(f"Launching concurrent execution pool with 6 workers...")
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
        list(executor.map(process_task, tasks))
        
    elapsed_time = time.time() - start_time
    log_imp(f"\n[Success] Highly scaled concurrent pipeline completed successfully!")
    log_imp(f"Done. Success={success_count} | Failed={failed_count}")
    log_imp(f"Total processing time: {elapsed_time:.2f} seconds.")


if __name__ == '__main__':
    main()
