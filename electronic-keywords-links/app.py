# -*- coding: utf-8 -*-
"""
Electronics and Hardware Keyword Clustering System
Author: Antigravity AI
Date: June 2026
"""

import os
import re
import csv
import time
import json
import logging
import collections
from functools import cmp_to_key

import numpy as np
import pandas as pd
from tqdm import tqdm
from rapidfuzz import fuzz
from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity

# =====================================================================
# CONFIGURATION & CONSTANTS
# =====================================================================
FUZZY_THRESHOLD = 85
SEMANTIC_THRESHOLD = 0.80
MIN_GROUP_SIZE = 2
MIN_QUALITY_SCORE = 1.0  # Configurable threshold

# Output directory and file paths
OUTPUT_DIR = "output"
CLUSTERS_FILE = os.path.join(OUTPUT_DIR, "keyword_clusters.csv")
SUMMARY_FILE = os.path.join(OUTPUT_DIR, "keyword_summary.csv")
REVIEW_FILE = os.path.join(OUTPUT_DIR, "keyword_review.csv")
LOG_FILE = os.path.join(OUTPUT_DIR, "keyword_processing.log")

# Ensure output directory exists
os.makedirs(OUTPUT_DIR, exist_ok=True)

# Logging Setup
for handler in logging.root.handlers[:]:
    logging.root.removeHandler(handler)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8", mode="w"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("keyword_clustering")

# Noise Blacklist Terms (Pre-normalized comparison forms)
BLACKLIST_WORDS = {
    # Navigation terms
    "product", "products", "category", "categories", "catalog", "catalogue", 
    "browse", "shop", "store", "collection", "collections", "department", "departments",
    # Marketing terms
    "best seller", "best sellers", "featured", "trending", "popular", "top rated", 
    "new arrival", "new arrivals", "sale", "clearance", "promotion", "promotions",
    # Meaningless terms
    "other", "others", "misc", "miscellaneous", "general", "standard", "default", 
    "unknown", "uncategorized", "n/a", "na",
    # Hierarchy placeholders
    "home", "homepage", "root", "main", "menu",
    # General non-technical terms
    "accessories", "accessory", "connectivity", "electronics", "electronic",
    "equipment", "components", "component", "hardware", "systems", "system",
    "parts", "part", "devices", "device", "supplies", "supply", "tools", "tool",
    "items", "item", "utilities", "utility", "services", "service", "solutions",
    "solution"
}

# Electronics and Hardware Boost Terms
TECH_TERMS = {
    "laptop", "desktop", "computer", "notebook", "ssd", "hdd", "drive", "disk", 
    "cpu", "processor", "gpu", "graphics", "card", "motherboard", "ram", "memory", 
    "router", "switch", "modem", "hub", "network", "networking", "server", "rack", 
    "cabinet", "power", "supply", "battery", "charger", "cable", "wire", "connector", 
    "adapter", "usb", "hdmi", "monitor", "screen", "display", "led", "lcd", "oled", 
    "keyboard", "mouse", "headset", "headphone", "speaker", "audio", "video", "camera", 
    "lens", "sensor", "chip", "controller", "board", "hardware", "software", "device", 
    "gadget", "phone", "mobile", "tablet", "accessory", "accessories", "printer", 
    "scanner", "ink", "toner", "storage", "nas", "san", "wireless", "wifi", "bluetooth", 
    "ethernet", "chassis", "case", "fan", "cooler", "heatsink", "thermal", "console", 
    "gaming", "vr", "optics", "fiber", "antenna", "electronics", "electronic"
}

# 3-Level Categorization Taxonomy
TAXONOMY = {
    "Computing": {
        "Laptops": ["Laptops", "Gaming Laptops", "Notebooks", "Ultrabooks", "Chromebooks"],
        "Desktops": ["Desktops", "Tower PCs", "All-in-One PCs", "Mini PCs"],
        "Workstations": ["High Performance Workstations", "Rugged Workstations"],
        "Servers": ["Rackmount Servers", "GPU Servers", "AI Servers", "Blade Servers", "Tower Servers"],
        "Storage": ["SSD", "NVMe SSD", "SATA SSD", "External SSD", "NAS Storage", "HDD", "Flash Drives", "Memory Cards"],
        "Memory": ["RAM", "DDR4 Memory", "DDR5 Memory", "SO-DIMM Memory", "ECC Memory"]
    },
    "Networking": {
        "Switches": ["Network Switches", "Managed Switches", "Unmanaged Switches", "PoE Switches"],
        "Routers": ["Wireless Routers", "Enterprise Routers", "VPN Routers"],
        "Cables": ["Ethernet Cables", "Fiber Optic Cables", "Patch Cables", "HDMI Cables"],
        "Adapters": ["Wireless Adapters", "Ethernet Adapters", "Bluetooth Adapters"],
        "Access Points": ["Wireless Access Points", "PoE Access Points"]
    },
    "Consumer Electronics": {
        "Phones": ["Smartphones", "Mobile Phones", "Refurbished Phones"],
        "Tablets": ["Tablets", "iPad", "Android Tablets"],
        "Batteries": ["Rechargeable Batteries", "Lithium Ion Batteries", "Alkaline Batteries"],
        "Chargers": ["Wall Chargers", "Wireless Chargers", "Car Chargers", "Power Banks"]
    },
    "Industrial Electronics": {
        "Controllers": ["PLC Controllers", "Industrial Controllers", "Relay Modules"],
        "Sensors": ["Temperature Sensors", "Pressure Sensors", "Proximity Sensors"],
        "Enclosures": ["Industrial Enclosures", "PCB Boxes", "DIN Rail Enclosures"]
    },
    "Power & Energy": {
        "Power Supplies": ["AC-DC Power Supplies", "DC-DC Converters", "Linear Power Supplies"],
        "PDU": ["Power Distribution Units", "Rackmount PDUs", "Metered PDUs"],
        "UPS": ["Uninterruptible Power Supplies", "Standby UPS", "Online Double-Conversion UPS"],
        "Batteries": ["UPS Batteries", "Lead Acid Batteries"]
    },
    "Security & Surveillance": {
        "Cameras": ["IP Cameras", "CCTV Cameras", "Dome Cameras", "Bullet Cameras"],
        "Recording Devices": ["Network Video Recorders", "Digital Video Recorders"],
        "Access Control": ["Keypads", "RFID Readers", "Smart Locks", "Biometric Scanners"]
    },
    "Automation & IoT": {
        "Smart Devices": ["Smart Plugs", "Smart Thermostats", "Smart Lights"],
        "Modules": ["IoT Modules", "Wi-Fi Modules", "RF Modules"],
        "Gateways": ["IoT Gateways", "Smart Hubs"]
    },
    "Gaming Technology": {
        "Consoles": ["PlayStation", "Xbox", "Nintendo Switch"],
        "Controllers": ["Gamepads", "Joysticks", "Steering Wheels"],
        "Headsets": ["Gaming Headsets", "Wireless Gaming Headsets"]
    },
    "Audio & Video": {
        "Displays": ["Monitors", "Projectors", "LED Displays", "LCD Panels"],
        "Speakers": ["Bookshelf Speakers", "Soundbars", "Subwoofers"],
        "Headphones": ["Over-Ear Headphones", "In-Ear Earbuds", "Noise Cancelling Headphones"],
        "Microphones": ["USB Microphones", "Condenser Microphones", "Lavalier Microphones"]
    },
    "Office Technology": {
        "Printers": ["Laser Printers", "Inkjet Printers", "3D Printers"],
        "Scanners": ["Document Scanners", "Flatbed Scanners", "Barcode Scanners"],
        "Toners & Ink": ["Toner Cartridges", "Ink Cartridges"]
    },
    "Automotive Technology": {
        "GPS Navigation": ["GPS Units", "Navigation Systems"],
        "Car Audio": ["Car Speakers", "Car Amplifiers", "Receivers"],
        "Dashcams": ["Dash Cameras", "Rear View Cameras"]
    }
}

# =====================================================================
# HELPER FUNCTIONS
# =====================================================================
def singularize(word):
    """Simple rule-based English singularizer."""
    w = word.lower()
    if w.endswith('ies'):
        return w[:-3] + 'y'
    elif w.endswith('es'):
        # e.g., switches -> switch, boxes -> box, processes -> process
        for ending in ['shes', 'ches', 'xes', 'zes', 'sses']:
            if w.endswith(ending):
                return w[:-2]
        if w.endswith('ves'):
            return w[:-3] + 'fe'
        return w[:-1]
    elif w.endswith('s') and not w.endswith('ss'):
        return w[:-1]
    return w

def clean_for_comparison(text):
    """Normalize text for comparison purposes without modifying exported value."""
    # Lowercase
    t = text.lower()
    # Punctuation cleanup (replace punctuation with spaces)
    t = re.sub(r'[^a-z0-9\s]', ' ', t)
    # Tokenize and normalize singular/plural
    tokens = t.split()
    normalized_tokens = [singularize(tok) for tok in tokens if tok]
    return " ".join(normalized_tokens)

def is_noise_keyword(keyword, blacklist_set):
    """Check if the keyword is noise based on size, symbols, numbers, and blacklist."""
    raw_stripped = keyword.strip()
    if not raw_stripped:
        return True
    
    # Check single character (excluding symbols)
    alphanumeric_only = re.sub(r'[^a-zA-Z0-9]', '', raw_stripped)
    if len(alphanumeric_only) <= 1:
        return True
        
    # Check symbol-only values
    if re.match(r'^[^a-zA-Z0-9]+$', raw_stripped):
        return True
        
    # Check pure numbers
    if raw_stripped.isdigit():
        return True
        
    # Check normalized blacklist
    cleaned = clean_for_comparison(raw_stripped)
    if cleaned in blacklist_set:
        return True
        
    return False

# =====================================================================
# MAIN PIPELINE
# =====================================================================
def main():
    start_time = time.time()
    logger.info("Initializing Keyword Clustering Engine...")
    logger.info(f"Parameters: FUZZY_THRESHOLD={FUZZY_THRESHOLD}, SEMANTIC_THRESHOLD={SEMANTIC_THRESHOLD}, MIN_GROUP_SIZE={MIN_GROUP_SIZE}, MIN_QUALITY_SCORE={MIN_QUALITY_SCORE}")

    # Build blacklist normalized forms
    normalized_blacklist = {clean_for_comparison(w) for w in BLACKLIST_WORDS}

    # 1. PARSE CSV AND EXTRACT KEYWORDS
    logger.info("Stage 1: Parsing basic.csv and extracting keyword statistics...")
    raw_keywords = set()
    keyword_stats = {}
    
    # Parents and children tracking
    parents_freq_map = collections.defaultdict(collections.Counter)
    children_map = collections.defaultdict(set)
    # Track paths/rows a keyword occurs in (unique row indices)
    paths_map = collections.defaultdict(set)
    
    total_rows = 0
    total_paths = 0

    with open('basic.csv', 'r', encoding='utf-8', errors='ignore') as f:
        reader = csv.reader(f)
        try:
            header = next(reader)
        except StopIteration:
            logger.error("basic.csv is empty!")
            return

        for row_idx, row in enumerate(reader):
            total_rows += 1
            # Column 0 is sitename (ignored). Columns 1 to 8 are category paths.
            cats = [col.strip().replace('\ufffd', '') for col in row[1:] if col and col.strip()]
            cats = [c for c in cats if c]
            if not cats:
                continue
            
            total_paths += 1
            
            # Extract unique keywords in this path for path_count
            unique_in_path = set(cats)
            for cat in unique_in_path:
                raw_keywords.add(cat)
                if cat not in keyword_stats:
                    keyword_stats[cat] = {
                        'occurrence_count': 0,
                        'path_count': 0,
                        'level_distribution': {lvl: 0 for lvl in range(1, 9)}
                    }
                keyword_stats[cat]['path_count'] += 1
                paths_map[cat].add(row_idx)

            # Record occurrences and level distributions
            for i, cat in enumerate(cats):
                lvl = i + 1
                if lvl <= 8:
                    keyword_stats[cat]['occurrence_count'] += 1
                    keyword_stats[cat]['level_distribution'][lvl] += 1
                
                # Parent-child tracking
                if i > 0:
                    parents_freq_map[cat][cats[i - 1]] += 1
                if i < len(cats) - 1:
                    children_map[cat].add(cats[i + 1])

    logger.info(f"Parsed {total_rows} rows from basic.csv. Discovered {len(raw_keywords)} unique raw keywords.")

    # Calculate average level for each raw keyword
    for cat, stats in keyword_stats.items():
        lvl_dist = stats['level_distribution']
        total_occurrences = sum(lvl_dist.values())
        weighted_sum = sum(lvl * count for lvl, count in lvl_dist.items())
        stats['average_level'] = weighted_sum / total_occurrences if total_occurrences > 0 else 0.0
        stats['unique_parent_count'] = len(parents_freq_map[cat])
        stats['unique_child_count'] = len(children_map[cat])

    # 2. NOISE FILTERING
    logger.info("Stage 2: Filtering noise keywords...")
    noise_keywords = set()
    filtered_keywords = []

    for kw in sorted(raw_keywords):
        if is_noise_keyword(kw, normalized_blacklist):
            noise_keywords.add(kw)
        else:
            filtered_keywords.append(kw)

    logger.info(f"Noise filtering removed {len(noise_keywords)} keywords. Remaining candidates: {len(filtered_keywords)}.")

    # 3. KEYWORD QUALITY SCORING
    logger.info("Stage 3: Calculating keyword quality scores...")
    for kw in filtered_keywords:
        stats = keyword_stats[kw]
        
        # Calculate individual score components
        occur_factor = min(3.0, np.log1p(stats['occurrence_count']))
        path_factor = min(3.0, np.log1p(stats['path_count']))
        
        # Favor keywords appearing at higher levels (Level 1, 2, 3)
        depth_factor = 2.0 / (stats['average_level'] + 1.0)
        
        # Specificity and category structure support
        child_factor = min(2.0, np.log1p(stats['unique_child_count']))
        parent_factor = min(1.0, np.log1p(stats['unique_parent_count']))
        
        # Tech boost
        cleaned = clean_for_comparison(kw)
        tokens = cleaned.split()
        tech_boost = 3.0 if any(tok in TECH_TERMS for tok in tokens) else 0.0
        
        # Long-tail word penalty (penalize keyword phrase length > 4 words)
        length_penalty = -1.5 if len(tokens) > 4 else 0.0
        
        quality = occur_factor + path_factor + depth_factor + child_factor + parent_factor + tech_boost + length_penalty
        stats['quality_score'] = max(0.1, round(quality, 4))

    # Remove keywords below MIN_QUALITY_SCORE
    quality_filtered_keywords = []
    low_quality_count = 0
    for kw in filtered_keywords:
        if keyword_stats[kw]['quality_score'] >= MIN_QUALITY_SCORE:
            quality_filtered_keywords.append(kw)
        else:
            low_quality_count += 1
            noise_keywords.add(kw)

    logger.info(f"Quality score filtering removed {low_quality_count} keywords with score < {MIN_QUALITY_SCORE}. Active clustering keywords: {len(quality_filtered_keywords)}.")

    # 4. EXACT MATCH CONSOLIDATION
    logger.info("Stage 4: Grouping identical case/spacing comparison keywords...")
    norm_to_kws = collections.defaultdict(list)
    for kw in quality_filtered_keywords:
        key = clean_for_comparison(kw)
        norm_to_kws[key].append(kw)

    representative_map = {}  # raw_keyword -> consolidated_representative
    clean_keywords = []      # unique representative raw keywords
    clean_kw_stats = {}      # aggregated stats for clean representatives

    for key, kws in norm_to_kws.items():
        # Select the best representative raw keyword from spelling variations
        sorted_kws = sorted(kws, key=lambda k: (
            -keyword_stats[k]['occurrence_count'],
            -keyword_stats[k]['path_count'],
            len(k),
            k
        ))
        rep = sorted_kws[0]
        clean_keywords.append(rep)
        
        for k in kws:
            representative_map[k] = rep

        # Aggregate stats
        total_occur = sum(keyword_stats[k]['occurrence_count'] for k in kws)
        total_path = sum(keyword_stats[k]['path_count'] for k in kws)
        
        # Aggregate level distribution
        combined_lvl_dist = {lvl: 0 for lvl in range(1, 9)}
        for k in kws:
            for lvl, cnt in keyword_stats[k]['level_distribution'].items():
                combined_lvl_dist[lvl] += cnt
        
        weighted_sum = sum(lvl * count for lvl, count in combined_lvl_dist.items())
        avg_level = weighted_sum / total_occur if total_occur > 0 else 0.0
        
        # Aggregate parents, children, and paths
        combined_parent_freq = collections.Counter()
        combined_children = set()
        combined_paths = set()
        for k in kws:
            for p, count in parents_freq_map[k].items():
                if p:
                    rep_p = representative_map.get(p, p)
                    combined_parent_freq[rep_p] += count
            combined_children.update(children_map[k])
            combined_paths.update(paths_map[k])

        clean_kw_stats[rep] = {
            'occurrence_count': total_occur,
            'path_count': total_path,
            'level_distribution': combined_lvl_dist,
            'average_level': avg_level,
            'parent_frequencies': combined_parent_freq,
            'unique_parents': set(combined_parent_freq.keys()),
            'unique_children': {representative_map.get(c, c) for c in combined_children if c},
            'paths': combined_paths,
            'quality_score': max(keyword_stats[k]['quality_score'] for k in kws),
            'members': kws
        }

    logger.info(f"Consolidated spelling variations: {len(quality_filtered_keywords)} keywords consolidated to {len(clean_keywords)} clean representatives.")

    # 5. MULTI-TECHNIQUE SIMILARITY CALCULATIONS
    logger.info("Stage 5: Computing keyword similarities...")
    
    # A. Generate embeddings for semantic similarity
    logger.info("Loading SentenceTransformer ('all-MiniLM-L6-v2')...")
    model = SentenceTransformer('all-MiniLM-L6-v2')
    logger.info("Generating semantic embeddings for representatives...")
    embeddings = model.encode(clean_keywords, show_progress_bar=True, batch_size=256)
    
    # Normalize embeddings for cosine similarity
    embeddings = embeddings / np.linalg.norm(embeddings, axis=1, keepdims=True)

    # Pre-encode taxonomy nodes for zero-shot classification
    logger.info("Encoding taxonomy nodes for hierarchical classification...")
    l1_names = list(TAXONOMY.keys())
    l1_embs = model.encode(l1_names)
    l1_embs = l1_embs / np.linalg.norm(l1_embs, axis=1, keepdims=True)
    l1_emb_dict = {name: emb for name, emb in zip(l1_names, l1_embs)}

    l2_emb_dict = {}
    l3_emb_dict = {}

    for l1, l2_dict in TAXONOMY.items():
        l2_names = list(l2_dict.keys())
        if l2_names:
            l2_embs = model.encode(l2_names)
            l2_embs = l2_embs / np.linalg.norm(l2_embs, axis=1, keepdims=True)
            for name, emb in zip(l2_names, l2_embs):
                l2_emb_dict[(l1, name)] = emb
                
        for l2, l3_list in l2_dict.items():
            if l3_list:
                l3_embs = model.encode(l3_list)
                l3_embs = l3_embs / np.linalg.norm(l3_embs, axis=1, keepdims=True)
                for name, emb in zip(l3_list, l3_embs):
                    l3_emb_dict[(l1, l2, name)] = emb

    # Classify all clean categories
    logger.info("Classifying all category representatives into the 3-level taxonomy...")
    representative_taxonomy = {}
    for idx, kw in enumerate(clean_keywords):
        kw_emb = embeddings[idx]
        
        # Level 1 classification
        best_l1 = max(l1_names, key=lambda name: float(np.dot(kw_emb, l1_emb_dict[name])))
        
        # Level 2 classification
        l2_candidates = list(TAXONOMY[best_l1].keys())
        best_l2 = max(l2_candidates, key=lambda name: float(np.dot(kw_emb, l2_emb_dict[(best_l1, name)])))
        
        # Level 3 classification
        l3_candidates = TAXONOMY[best_l1][best_l2]
        best_l3 = max(l3_candidates, key=lambda name: float(np.dot(kw_emb, l3_emb_dict[(best_l1, best_l2, name)])))
        
        representative_taxonomy[kw] = (best_l1, best_l2, best_l3)

    # B. NLP-based Generalized Keyword Filtering
    logger.info("Running NLP-based semantic analysis to filter out generalized keywords...")
    GENERAL_ANCHORS = [
        "general accessories", 
        "connectivity options", 
        "miscellaneous items", 
        "general electronics", 
        "equipment", 
        "hardware components", 
        "parts", 
        "general devices", 
        "services and solutions", 
        "other items", 
        "utility tools",
        "general supplies"
    ]
    anchor_embeddings = model.encode(GENERAL_ANCHORS)
    anchor_embeddings = anchor_embeddings / np.linalg.norm(anchor_embeddings, axis=1, keepdims=True)
    
    # Calculate similarity to anchors
    anchor_sims = cosine_similarity(embeddings, anchor_embeddings)
    max_anchor_sims = np.max(anchor_sims, axis=1)
    
    # Filter keywords based on generalization threshold
    GENERALIZE_NLP_THRESHOLD = 0.65
    active_indices = []
    nlp_filtered_count = 0
    
    for idx, (kw, max_sim) in enumerate(zip(clean_keywords, max_anchor_sims)):
        if max_sim >= GENERALIZE_NLP_THRESHOLD:
            nlp_filtered_count += 1
            # Add its raw members to noise list
            for raw_m in clean_kw_stats[kw]['members']:
                noise_keywords.add(raw_m)
            logger.info(f"NLP Filtered Generalized Keyword: '{kw}' (Sim: {max_sim:.4f})")
        else:
            active_indices.append(idx)
            
    logger.info(f"NLP semantic analysis identified and removed {nlp_filtered_count} generalized category representatives.")
    
    # Rebuild active clean keywords and embeddings
    clean_keywords = [clean_keywords[idx] for idx in active_indices]
    embeddings = embeddings[active_indices]
    n_clean = len(clean_keywords)
    clean_to_idx = {rep: idx for idx, rep in enumerate(clean_keywords)}

    # C. Compute pairwise similarities
    similarity_edges = collections.defaultdict(list)
    
    # Pre-parse tokens for token blocking
    rep_tokens = []
    token_pattern = re.compile(r'\w+')
    for kw in clean_keywords:
        tokens = set(token_pattern.findall(clean_for_comparison(kw)))
        rep_tokens.append(tokens)

    # Word document frequency
    word_df = collections.Counter()
    for tokens in rep_tokens:
        for token in tokens:
            if len(token) >= 2:
                word_df[token] += 1
                
    # Inverted index for word tokens, excluding extremely common terms (DF > 300)
    word_to_indices = collections.defaultdict(list)
    for idx, tokens in enumerate(rep_tokens):
        for token in tokens:
            if len(token) >= 2 and word_df[token] <= 300:
                word_to_indices[token].append(idx)

    # Keep track of checked pairs to avoid duplicate calculations
    checked_pairs = set()

    # Helper function to evaluate and add a similarity edge
    def check_and_add_edge(idx_a, idx_b, sem_sim=None):
        pair = (idx_a, idx_b) if idx_a < idx_b else (idx_b, idx_a)
        if pair in checked_pairs:
            return
        checked_pairs.add(pair)
        
        name_a = clean_keywords[idx_a]
        name_b = clean_keywords[idx_b]
        
        tokens_a = rep_tokens[idx_a]
        tokens_b = rep_tokens[idx_b]
        
        union_tok = tokens_a | tokens_b
        token_jaccard = len(tokens_a & tokens_b) / len(union_tok) if union_tok else 0.0
        
        # Calculate fuzzy sort ratio
        ratio = fuzz.token_sort_ratio(name_a, name_b)
        fuzz_score = ratio / 100.0
        
        # Calculate semantic similarity on-demand if not provided
        if sem_sim is None:
            sem_sim = float(np.dot(embeddings[idx_a], embeddings[idx_b]))
            
        p_a = clean_kw_stats[name_a]['unique_parents']
        p_b = clean_kw_stats[name_b]['unique_parents']
        union_p = p_a | p_b
        p_jaccard = len(p_a & p_b) / len(union_p) if union_p else 0.0
        
        c_a = clean_kw_stats[name_a]['unique_children']
        c_b = clean_kw_stats[name_b]['unique_children']
        union_c = c_a | c_b
        c_jaccard = len(c_a & c_b) / len(union_c) if union_c else 0.0
        
        paths_a = clean_kw_stats[name_a]['paths']
        paths_b = clean_kw_stats[name_b]['paths']
        union_paths = paths_a | paths_b
        path_overlap = len(paths_a & paths_b) / len(union_paths) if union_paths else 0.0
        
        is_match = False
        confidence = 0.0
        method = ""
        
        if token_jaccard >= 0.80:
            is_match = True
            confidence = token_jaccard
            method = "token"
        elif ratio >= FUZZY_THRESHOLD:
            is_match = True
            confidence = fuzz_score
            method = "rapidfuzz"
        elif sem_sim >= SEMANTIC_THRESHOLD:
            is_match = True
            confidence = sem_sim
            method = "semantic"
        elif p_jaccard >= 0.50 and (fuzz_score >= 0.70 or sem_sim >= 0.70):
            is_match = True
            confidence = max(fuzz_score, sem_sim, p_jaccard)
            method = "parent_context"
        elif c_jaccard >= 0.50 and (fuzz_score >= 0.70 or sem_sim >= 0.70):
            is_match = True
            confidence = max(fuzz_score, sem_sim, c_jaccard)
            method = "child_context"
        elif path_overlap >= 0.30 and (fuzz_score >= 0.70 or sem_sim >= 0.70):
            is_match = True
            confidence = max(fuzz_score, sem_sim, path_overlap)
            method = "hierarchy_similarity"
        elif token_jaccard >= 0.60 and sem_sim >= 0.75:
            is_match = True
            confidence = sem_sim
            method = "token_semantic"
            
        if is_match:
            similarity_edges[idx_a].append((idx_b, confidence, method))
            similarity_edges[idx_b].append((idx_a, confidence, method))

    # Phase 1: Token & Fuzzy blocking matching
    logger.info("Running Token & Fuzzy similarity matching...")
    for r in tqdm(range(n_clean), desc="Token & Fuzzy similarity"):
        tokens_r = rep_tokens[r]
        candidates = set()
        for token in tokens_r:
            if len(token) >= 2 and word_df[token] <= 300:
                candidates.update(word_to_indices[token])
                
        for c in candidates:
            if r < c:
                # Length ratio filter
                len_a = len(clean_keywords[r])
                len_b = len(clean_keywords[c])
                len_ratio = min(len_a, len_b) / max(len_a, len_b)
                if len_ratio >= 0.60:
                    check_and_add_edge(r, c)

    # Phase 2: Vectorized semantic similarity matching
    logger.info("Running Semantic similarity matching...")
    block_size = 2000
    for i in tqdm(range(0, n_clean, block_size), desc="Semantic similarity blocks"):
        end_i = min(i + block_size, n_clean)
        block_emb = embeddings[i:end_i]
        
        sims = cosine_similarity(block_emb, embeddings)
        
        # Check any pairs with semantic similarity >= 0.70
        rows, cols = np.where(sims >= 0.70)
        for r, c in zip(rows, cols):
            global_r = i + r
            if global_r < c:
                check_and_add_edge(global_r, c, sem_sim=float(sims[r, c]))

    # 6. LEADER-BASED CLUSTERING
    logger.info("Stage 6: Running leader-based clustering on representatives...")
    # Sort representatives to pick strong leaders: occurrence desc, path count desc, quality desc, length asc, name asc
    sorted_reps = sorted(clean_keywords, key=lambda rep: (
        -clean_kw_stats[rep]['occurrence_count'],
        -clean_kw_stats[rep]['path_count'],
        -clean_kw_stats[rep]['quality_score'],
        len(rep),
        rep
    ))

    mapped_leader = {}  # rep -> leader rep
    initial_clusters = collections.defaultdict(list)  # leader -> list of members (reps)
    cluster_edge_info = {}  # member rep -> (leader, score, method)

    for rep in sorted_reps:
        if rep in mapped_leader:
            continue
            
        # Create a new cluster with this representative as leader
        mapped_leader[rep] = rep
        initial_clusters[rep].append(rep)
        cluster_edge_info[rep] = (rep, 1.0, "exact")
        
        # Find neighbors that are ungrouped
        idx = clean_to_idx[rep]
        neighbors = similarity_edges[idx]
        
        # Sort neighbors by similarity confidence descending
        sorted_neighbors = sorted(neighbors, key=lambda x: -x[1])
        for neigh_idx, score, method in sorted_neighbors:
            neigh_rep = clean_keywords[neigh_idx]
            if neigh_rep not in mapped_leader:
                mapped_leader[neigh_rep] = rep
                initial_clusters[rep].append(neigh_rep)
                cluster_edge_info[neigh_rep] = (rep, score, method)

    logger.info(f"Clustering generated {len(initial_clusters)} initial keyword groups.")

    # 7. REFINE LEADER & SELECT PRIMARY KEYWORD FOR EACH CLUSTER
    logger.info("Stage 7: Selecting final primary keyword and group name for each cluster...")
    final_clusters = {}             # primary_keyword -> list of member raw categories
    raw_to_primary_map = {}         # raw_category -> final primary keyword
    rep_to_primary_map = {}         # representative -> final primary keyword
    final_cluster_edge_info = {}    # raw_keyword -> (primary_keyword, score, method)

    for leader, member_reps in initial_clusters.items():
        # If group size < MIN_GROUP_SIZE, handle later as singletons/uncertain mappings
        if len(member_reps) < MIN_GROUP_SIZE:
            continue
            
        # Compute cluster centrality for each member
        # Centrality is the average similarity of the member to other members in the cluster
        member_centrality = {}
        for m in member_reps:
            if len(member_reps) <= 1:
                member_centrality[m] = 1.0
                continue
                
            m_idx = clean_to_idx[m]
            edges = similarity_edges[m_idx]
            edges_dict = {clean_keywords[neigh_idx]: score for neigh_idx, score, _ in edges}
            
            sim_sum = 0.0
            for other in member_reps:
                if other == m:
                    continue
                # If they are spelling variations of each other, similarity is 1.0.
                # If they have an edge, get the edge score. Otherwise 0.0.
                if clean_for_comparison(m) == clean_for_comparison(other):
                    sim_sum += 1.0
                else:
                    sim_sum += edges_dict.get(other, 0.0)
            member_centrality[m] = sim_sum / (len(member_reps) - 1)

        # Sort members by primary keyword priority: occurrence desc, path count desc, quality desc, centrality desc, length asc, name asc
        sorted_members = sorted(member_reps, key=lambda m: (
            -clean_kw_stats[m]['occurrence_count'],
            -clean_kw_stats[m]['path_count'],
            -clean_kw_stats[m]['quality_score'],
            -member_centrality[m],
            len(m),
            m
        ))
        
        primary_kw = sorted_members[0]
        
        # Group name is the primary keyword
        group_name = primary_kw
        
        # Collect all raw keyword strings belonging to this cluster's representatives
        raw_members = []
        for m in member_reps:
            rep_to_primary_map[m] = primary_kw
            raw_members.extend(clean_kw_stats[m]['members'])
            
        final_clusters[primary_kw] = raw_members
        
        for m in member_reps:
            # Map raw categories to primary keyword
            for raw_m in clean_kw_stats[m]['members']:
                raw_to_primary_map[raw_m] = primary_kw
                
                # Fetch similarity score and method relative to the final primary keyword
                if m == primary_kw:
                    score = 1.0
                    method = "exact"
                else:
                    # Check similarity between m and primary_kw
                    m_idx = clean_to_idx[m]
                    prim_idx = clean_to_idx[primary_kw]
                    edges = similarity_edges[m_idx]
                    match_edge = next((x for x in edges if x[0] == prim_idx), None)
                    if match_edge:
                        score = match_edge[1]
                        method = match_edge[2]
                    else:
                        # Fallback for exact normalized duplicates
                        if clean_for_comparison(m) == clean_for_comparison(primary_kw):
                            score = 1.0
                            method = "exact"
                        else:
                            score = 0.50
                            method = "indirect_grouping"
                            
                final_cluster_edge_info[raw_m] = (primary_kw, score, method)

    logger.info(f"Retained {len(final_clusters)} clusters meeting MIN_GROUP_SIZE={MIN_GROUP_SIZE}.")

    # 8. HANDLE UNMAPPED SINGLETONS / UNCERTAIN MAPPINGS
    logger.info("Stage 8: Extracting and mapping singletons for review...")
    review_items = []
    
    # Helper function to get parent context and contextual query
    def get_parent_and_query(kw):
        rep = representative_map.get(kw, kw)
        stats = clean_kw_stats.get(rep, {})
        freq = stats.get('parent_frequencies', collections.Counter())
        most_common = freq.most_common(1)
        parent = most_common[0][0] if most_common else ""
        query = f"{parent} {kw}".strip()
        return parent, query

    # Find representatives that did not end up in any group of size >= MIN_GROUP_SIZE
    all_grouped_reps = set(rep_to_primary_map.keys())
    singleton_reps = [rep for rep in clean_keywords if rep not in all_grouped_reps]
    
    if singleton_reps and final_clusters:
        # Vectorized semantic similarity to find the best suggested group among valid primary keywords
        primary_kws_list = list(final_clusters.keys())
        primary_indices = [clean_to_idx[p] for p in primary_kws_list]
        primary_embs = embeddings[primary_indices]
        
        singleton_indices = [clean_to_idx[s] for s in singleton_reps]
        singleton_embs = embeddings[singleton_indices]
        
        # Batch dot product (cosine similarity)
        sim_matrix = np.dot(singleton_embs, primary_embs.T)
        
        for idx, s_rep in enumerate(singleton_reps):
            best_idx = np.argmax(sim_matrix[idx])
            best_score = float(sim_matrix[idx, best_idx])
            suggested_primary = primary_kws_list[best_idx]
            
            # Extract raw words represented by this singleton
            for raw_kw in clean_kw_stats[s_rep]['members']:
                parent, query = get_parent_and_query(raw_kw)
                if best_score >= 0.50:
                    review_items.append({
                        'keyword': raw_kw,
                        'suggested_group': suggested_primary,
                        'parent_context': parent,
                        'contextual_query': query,
                        'confidence_score': round(best_score, 4),
                        'reason': f"Singleton with moderate similarity ({best_score:.2f}) to primary keyword"
                    })
                else:
                    review_items.append({
                        'keyword': raw_kw,
                        'suggested_group': '',
                        'parent_context': parent,
                        'contextual_query': query,
                        'confidence_score': 0.0,
                        'reason': "No similar group found (similarity < 0.50)"
                    })
    else:
        # Fallback if no valid groups exist or no singletons
        for s_rep in singleton_reps:
            for raw_kw in clean_kw_stats[s_rep]['members']:
                parent, query = get_parent_and_query(raw_kw)
                review_items.append({
                    'keyword': raw_kw,
                    'suggested_group': '',
                    'parent_context': parent,
                    'contextual_query': query,
                    'confidence_score': 0.0,
                    'reason': "No similar group found (no valid clusters created)"
                })

    # Add noise keywords to review list or log them?
    # The requirement: keyword_review contains uncertain mappings. Noise words are excluded completely from clusters.
    # We will log the noise words separately and output singletons and low confidence items to review.

    # 9. ASSIGN KEYWORD HIERARCHY LEVELS
    # Level 1: Primary Keyword
    # Level 2: Supporting Keyword
    # Level 3: Long-tail Keyword
    keyword_levels = {}
    for primary_kw, raw_members in final_clusters.items():
        primary_stats = clean_kw_stats[primary_kw]
        primary_occur = primary_stats['occurrence_count']
        primary_quality = primary_stats['quality_score']
        
        for raw_m in raw_members:
            if raw_m == primary_kw:
                keyword_levels[raw_m] = "Level 1"
            else:
                m_stats = keyword_stats[raw_m]
                word_count = len(raw_m.split())
                
                # Supporting criteria:
                # - Represents substantial frequency compared to primary (>= 15% or >= 5 occurrences)
                # - OR represents high quality relative to primary (>= 50%)
                # - OR is a short search term (<= 2 words)
                is_supporting = (
                    (m_stats['occurrence_count'] >= 0.15 * primary_occur) or
                    (m_stats['occurrence_count'] >= 5) or
                    (m_stats['quality_score'] >= 0.50 * primary_quality) or
                    (word_count <= 2)
                )
                if is_supporting:
                    keyword_levels[raw_m] = "Level 2"
                else:
                    keyword_levels[raw_m] = "Level 3"

    # 10. GENERATE DATA FRAMES
    logger.info("Stage 10: Generating output data frames...")
    
    # Helper to get taxonomy levels
    def get_taxonomy_levels(kw):
        rep = representative_map.get(kw, kw)
        return representative_taxonomy.get(rep, ("Other", "Other", "Other"))

    # A. clusters_df
    clusters_data = []
    group_id_counter = 1
    primary_kw_to_group_id = {}
    
    # Sort groups alphabetically by primary_keyword for deterministic output
    for primary_kw in sorted(final_clusters.keys()):
        group_id = f"G{group_id_counter:05d}"
        primary_kw_to_group_id[primary_kw] = group_id
        group_id_counter += 1
        
        # Sort members: primary keyword first, then by level, then alphabetically
        raw_members = final_clusters[primary_kw]
        sorted_raw_members = sorted(raw_members, key=lambda m: (
            m != primary_kw,
            keyword_levels.get(m, "Level 3"),
            m
        ))
        
        for m in sorted_raw_members:
            _, score, _ = final_cluster_edge_info[m]
            parent, query = get_parent_and_query(m)
            l1, l2, l3 = get_taxonomy_levels(m)
            clusters_data.append({
                'group_id': group_id,
                'group_name': primary_kw,
                'primary_keyword': primary_kw,
                'keyword': m,
                'keyword_level': keyword_levels.get(m, "Level 3"),
                'occurrence_count': keyword_stats[m]['occurrence_count'],
                'path_count': keyword_stats[m]['path_count'],
                'quality_score': keyword_stats[m]['quality_score'],
                'parent_context': parent,
                'contextual_query': query,
                'taxonomy_level1': l1,
                'taxonomy_level2': l2,
                'taxonomy_level3': l3,
                'confidence_score': round(score, 4),
                'needs_review': False
            })
            
    # Append singleton/review items to clusters_data
    for item in review_items:
        s_kw = item['keyword']
        s_group = item['suggested_group']
        s_score = item['confidence_score']
        
        if s_group:
            g_id = primary_kw_to_group_id.get(s_group, '')
            g_name = s_group
            p_kw = s_group
            kw_lvl = "Level 3"
        else:
            g_id = ""
            g_name = ""
            p_kw = ""
            kw_lvl = ""
            
        l1, l2, l3 = get_taxonomy_levels(s_kw)
        clusters_data.append({
            'group_id': g_id,
            'group_name': g_name,
            'primary_keyword': p_kw,
            'keyword': s_kw,
            'keyword_level': kw_lvl,
            'occurrence_count': keyword_stats[s_kw]['occurrence_count'],
            'path_count': keyword_stats[s_kw]['path_count'],
            'quality_score': keyword_stats[s_kw]['quality_score'],
            'parent_context': item['parent_context'],
            'contextual_query': item['contextual_query'],
            'taxonomy_level1': l1,
            'taxonomy_level2': l2,
            'taxonomy_level3': l3,
            'confidence_score': round(s_score, 4),
            'needs_review': True
        })
        
    clusters_df = pd.DataFrame(clusters_data)

    # B. summary_df
    summary_data = []
    group_id_counter = 1
    for primary_kw in sorted(final_clusters.keys()):
        group_id = f"G{group_id_counter:05d}"
        group_id_counter += 1
        
        # Aggregate stats
        raw_members = final_clusters[primary_kw]
        total_keywords = len(raw_members)
        total_occurrences = sum(keyword_stats[m]['occurrence_count'] for m in raw_members)
        
        # Average confidence of members
        confidences = [final_cluster_edge_info[m][1] for m in raw_members]
        avg_confidence = sum(confidences) / len(confidences) if confidences else 1.0
        
        parent, query = get_parent_and_query(primary_kw)
        l1, l2, l3 = get_taxonomy_levels(primary_kw)
        summary_data.append({
            'group_id': group_id,
            'group_name': primary_kw,
            'primary_keyword': primary_kw,
            'parent_context': parent,
            'contextual_query': query,
            'taxonomy_level1': l1,
            'taxonomy_level2': l2,
            'taxonomy_level3': l3,
            'total_keywords': total_keywords,
            'total_occurrences': total_occurrences,
            'average_confidence': round(avg_confidence, 4),
            'needs_review': False
        })
        
    # Append singleton/review items to summary_data
    for item in review_items:
        s_kw = item['keyword']
        s_score = item['confidence_score']
        l1, l2, l3 = get_taxonomy_levels(s_kw)
        summary_data.append({
            'group_id': "",
            'group_name': s_kw,
            'primary_keyword': s_kw,
            'parent_context': item['parent_context'],
            'contextual_query': item['contextual_query'],
            'taxonomy_level1': l1,
            'taxonomy_level2': l2,
            'taxonomy_level3': l3,
            'total_keywords': 1,
            'total_occurrences': keyword_stats[s_kw]['occurrence_count'],
            'average_confidence': round(s_score, 4),
            'needs_review': True
        })
        
    summary_df = pd.DataFrame(summary_data)

    # 11. VALIDATION CHECK
    logger.info("Stage 11: Performing strict keyword validation...")
    try:
        # Validate that every keyword, group_name, primary_keyword, and parent_context in output exists in the raw CSV input
        # Validate clusters_df
        for idx, row in clusters_df.iterrows():
            g_name = row['group_name']
            p_kw = row['primary_keyword']
            kw = row['keyword']
            parent = row['parent_context']
            if g_name and g_name not in raw_keywords:
                logger.error(f"Validation failed: Group Name '{g_name}' does not exist in source CSV!")
                raise ValueError("ERROR: Generated keyword detected")
            if p_kw and p_kw not in raw_keywords:
                logger.error(f"Validation failed: Primary Keyword '{p_kw}' does not exist in source CSV!")
                raise ValueError("ERROR: Generated keyword detected")
            if kw not in raw_keywords:
                logger.error(f"Validation failed: Keyword '{kw}' does not exist in source CSV!")
                raise ValueError("ERROR: Generated keyword detected")
            if parent and parent not in raw_keywords:
                logger.error(f"Validation failed: Parent Context '{parent}' does not exist in source CSV!")
                raise ValueError("ERROR: Generated keyword detected")

        # Validate summary_df
        for idx, row in summary_df.iterrows():
            g_name = row['group_name']
            p_kw = row['primary_keyword']
            parent = row['parent_context']
            if g_name not in raw_keywords:
                logger.error(f"Validation failed in summary: Group Name '{g_name}' does not exist in source CSV!")
                raise ValueError("ERROR: Generated keyword detected")
            if p_kw not in raw_keywords:
                logger.error(f"Validation failed in summary: Primary Keyword '{p_kw}' does not exist in source CSV!")
                raise ValueError("ERROR: Generated keyword detected")
            if parent and parent not in raw_keywords:
                logger.error(f"Validation failed in summary: Parent Context '{parent}' does not exist in source CSV!")
                raise ValueError("ERROR: Generated keyword detected")
                
        logger.info("Validation successful: All outputs strictly exist in source CSV category columns.")
    except ValueError as e:
        logger.critical(f"Aborting pipeline due to generation check failure: {e}")
        raise e

    # 12. EXPORT FILES
    logger.info(f"Stage 12: Exporting files to '{OUTPUT_DIR}' directory...")
    clusters_df.to_csv(CLUSTERS_FILE, index=False, encoding='utf-8')
    summary_df.to_csv(SUMMARY_FILE, index=False, encoding='utf-8')
    logger.info("File exports completed.")

    processing_time = time.time() - start_time
    logger.info(f"Pipeline completed in {processing_time:.2f} seconds.")

    # 13. FINAL CONSOLE SUMMARY
    print("\n" + "="*50)
    print("             FINAL CONSOLE SUMMARY")
    print("="*50)
    print(f"Total rows processed:         {total_rows}")
    print(f"Unique keywords discovered:   {len(raw_keywords)}")
    print(f"Keywords removed as noise:    {len(noise_keywords)}")
    print(f"Keyword groups created:       {len(final_clusters)}")
    print(f"Primary keywords selected:    {len(final_clusters)}")
    print(f"Keywords requiring review:    {len(review_items)}")
    print(f"Processing time:              {processing_time:.2f} seconds")
    print("="*50 + "\n")

if __name__ == "__main__":
    main()
