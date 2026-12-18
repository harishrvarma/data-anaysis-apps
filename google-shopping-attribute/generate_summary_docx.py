import docx
from docx.shared import Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from pathlib import Path

# Output Path
OUTPUT_DOCX = Path(__file__).parent / "output" / "pipeline_overview.docx"


def main():
    print("Generating Pipeline Overview Word Document...")
    doc = docx.Document()

    # Set default font to Calibri
    style = doc.styles['Normal']
    font = style.font
    font.name = 'Calibri'
    font.size = Pt(11)

    # Document Title
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run_t = title.add_run("Google Shopping Attribute Pipeline Overview\n")
    run_t.bold = True
    run_t.font.size = Pt(18)
    run_t.font.color.rgb = RGBColor(0x1F, 0x49, 0x7D)  # Navy Blue

    # Subtitle
    subtitle = doc.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run_s = subtitle.add_run("A 6-Step Pipeline for Data Cleaning, Attribute Consolidation, Option Deduplication, and Excel Reporting")
    run_s.font.size = Pt(12)
    run_s.italic = True
    run_s.font.color.rgb = RGBColor(0x59, 0x59, 0x59)  # Dark Gray

    doc.add_paragraph("\n")

    # Introduction Section
    h_intro = doc.add_heading("Introduction", level=1)
    h_intro.runs[0].font.color.rgb = RGBColor(0x1F, 0x49, 0x7D)
    
    doc.add_paragraph(
        "This document provides a high-level overview of the 6-step data processing pipeline developed to clean, "
        "standardize, and deduplicate the Category-Attribute-Option (CAO) dataset from Google Shopping. The pipeline "
        "takes raw, noisy category-attribute-option mappings and transforms them into structured, highly consolidated, "
        "and mathematically consistent reports."
    )

    # Step Data
    steps = [
        {
            "title": "Step 0: Option Pre-deduplication",
            "goal": "Standardize and group raw option values before running the main pipeline.",
            "details": [
                "Normalizes options for grouping by converting to lowercase, replacing hyphens/underscores/slashes with spaces, removing punctuation, and applying singular/plural rules (e.g. mapping 'shelves' to 'shelf', 'pieces' to 'pc').",
                "Identifies the canonical display name for each option group based on the highest product count.",
                "Groups the raw 'cao-ori.csv' dataset, sums option product counts, and recalculates initial option percentiles and shares.",
                "Saves the enriched starting dataset to 'output/step_0/cao.csv'."
            ]
        },
        {
            "title": "Step 1: Dimension Filtering & Attribute Normalization",
            "goal": "Clean raw attribute names and isolate physical dimensions.",
            "details": [
                "Normalizes raw attribute names (casing normalization, trailing punctuation cleaning, and explicit mapping such as 'required' or 'assembly req' to 'Assembly Required').",
                "Drops generic attributes defined in a blacklist (e.g., 'solution for', 'shown in', 'department name').",
                "Detects dimension-related attributes using two methods: (1) keyword-based checking (e.g. 'height', 'width', 'depth', 'length', 'dimension'), and (2) option-value based check (ratio of options matching physical unit patterns like 'in', 'inch', 'cm', 'mm', 'ft', 'lbs', 'kg', 'oz', 'W', 'H', 'D', 'L' is >= 80% and not pure integers).",
                "Isolates these dimensions into 'dimension-attribute.csv' to filter them out of the main dataset.",
                "Outputs clean 'cao_step_1.csv' and 'attribute-1.csv'."
            ]
        },
        {
            "title": "Step 2: Attribute Consolidation",
            "goal": "Merge semantically similar and typo-variant attributes under a single canonical name.",
            "details": [
                "Uses Sentence Transformers ('all-MiniLM-L6-v2') to embed active attributes combined with a sample of their options, identifying candidate pairs with Bi-Encoder cosine similarity >= 0.70.",
                "Validates candidate pairs using a Cross-Encoder ('cross-encoder/ms-marco-MiniLM-L-6-v2') with a threshold score of >= 5.5 to ensure semantic equivalence, enforcing a dimension conflict safeguard.",
                "Performs name-based fuzzy matching using rapidfuzz (similarity >= 85) on cleaned attribute names, verified with the Cross-Encoder.",
                "Groups matched attributes using Union-Find and picks a furniture industry standard canonical name based on a heuristic scoring system.",
                "Saves semantic attribute clusters to 'semantic-similar-attributes.csv', and outputs updated 'cao_step_2.csv' and 'attribute-2.csv' with aggregated counts, recomputed percentiles, and shares."
            ]
        },
        {
            "title": "Step 3: Allowed Attributes Filtering",
            "goal": "Filter the dataset to keep only manually validated attributes.",
            "details": [
                "Loads the manually approved attributes list from 'manual.csv' (defining 60 allowed attributes).",
                "Filters the CAO dataset to keep only rows matching these allowed attributes, producing 'cao_step_3.csv'.",
                "Analyzes active attributes to identify if they have only a single unique option (marked 'Yes' for 'single_option').",
                "Outputs 'attribute-3.csv'."
            ]
        },
        {
            "title": "Step 4: Global Option-Level Deduplication",
            "goal": "Deduplicate and merge option values globally at the attribute level.",
            "details": [
                "Pre-cleans option values by normalizing casing, stripping parentheses and their contents, cleaning trailing punctuation, and removing redundant suffixes/prefixes (like 'finish', 'color', 'paint', 'veneer', 'brushed', 'polished').",
                "Computes a pairwise similarity matrix using rapidfuzz to find matches across all attributes.",
                "Directly merges spelling variations (similarity >= 90%) and runs a semantic Cross-Encoder for synonyms (similarity between 75% and 90% for attributes with <= 1000 options).",
                "Employs a Polarity Safeguard (checking negation words like 'no', 'not', 'without', 'none') to prevent opposite options from merging.",
                "Fully recalculates product counts, percentiles, and shares for 100% mathematical consistency, producing 'cao_step_4.csv' and 'attribute-4.csv'."
            ]
        },
        {
            "title": "Step 5: Multi-Tab Excel Report Generation",
            "goal": "Compile and present the cleaned and consolidated data in a professional spreadsheet.",
            "details": [
                "Loads the deduplicated dataset and generates a styled Excel file 'cao_step_4.xlsx' containing 7 sheets:",
                "  1. CAO-ORI: The original raw dataset from 'output/step_0/cao.csv' for side-by-side comparison.",
                "  2. CATEGORY-ATTRIBUTE-OPTION: The full cleaned and deduplicated category-attribute-option rows.",
                "  3. CATEGORY ATTRIBUTE: Unique category and attribute combinations, sorted with category-wise alternating background shading.",
                "  4. ATTRIBUTE-OPTIONS: Unique global attribute and option rows with category count and global product counts, sorted with attribute-wise shading.",
                "  5. CATEGORY: Unique list of categories and their respective unique attribute counts, sorted with row-wise shading.",
                "  6. ATTRIBUTE: Unique list of attributes and their global unique option counts, sorted with row-wise shading.",
                "  7. ATTRIBUTE-MAPPING: Full transparency mapping of original attribute names to canonical attribute names, showing the merge status (USED, DUPLICATE, IGNORED, or IGNORED - DIMENSION), used status (Yes/No), match method, original category count, and product count.",
                "Applies professional formatting including locked headers, Navy Blue header backgrounds, Calibri font, cell borders for grid lines, custom alternating row shading (#F2F5F9), and comfortable row heights."
            ]
        }
    ]

    # Add Steps to Document
    for step in steps:
        h = doc.add_heading(step["title"], level=1)
        h.runs[0].font.color.rgb = RGBColor(0x1F, 0x49, 0x7D)
        
        p = doc.add_paragraph()
        run_g = p.add_run("Goal: ")
        run_g.bold = True
        p.add_run(step["goal"])
        
        for detail in step["details"]:
            doc.add_paragraph(detail, style='List Bullet')

    # Save
    OUTPUT_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUTPUT_DOCX)
    print(f"Word document created successfully at: {OUTPUT_DOCX}")


if __name__ == "__main__":
    main()
