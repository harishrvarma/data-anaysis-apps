#!/usr/bin/env python3
"""
MFR vs OSB Additional Dimension Comparison Report Generator

Main CLI runner and entry point. Orchestrates loading datasets,
running the modular preprocessing and matching pipeline, and exporting
the formatted comparison report to Excel or CSV.
"""

import argparse
import os
import sys
import pandas as pd

from processor import generate_report_records
from exporter import write_excel_output, write_csv_output


def load_data(file_path: str) -> pd.DataFrame:
    """Loads a CSV or XLSX file into a pandas DataFrame as strings."""
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"File not found: {file_path}")

    ext = os.path.splitext(file_path)[1].lower()
    print(f"Loading {file_path} ...")
    if ext == '.csv':
        df = pd.read_csv(file_path, low_memory=False, dtype=str)
    elif ext in ('.xlsx', '.xls'):
        df = pd.read_excel(file_path, dtype=str)
    else:
        raise ValueError(f"Unsupported file format: {ext}. Expected .csv or .xlsx")
    return df


def parse_arguments() -> argparse.Namespace:
    """Configures and parses command-line arguments."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    default_osb = os.path.join(script_dir, 'osb-additional-dimension.csv')
    if not os.path.exists(default_osb):
        default_osb = os.path.join(script_dir, 'osb-additional-dimension.xlsx')

    default_mfr = os.path.join(script_dir, 'mfr-additional-dimension.xlsx')
    if not os.path.exists(default_mfr):
        default_mfr = os.path.join(script_dir, 'mfr-additional-dimension.csv')

    default_output = os.path.join(script_dir, 'report.xlsx')

    parser = argparse.ArgumentParser(
        description="Generate comparison report between OSB and MFR additional dimension data."
    )
    parser.add_argument(
        '--osb-data',
        dest='osb_data',
        default=default_osb if os.path.exists(default_osb) else None,
        required=not os.path.exists(default_osb),
        help="Path to OSB data file (.csv or .xlsx)"
    )
    parser.add_argument(
        '--mfr-data',
        dest='mfr_data',
        default=default_mfr if os.path.exists(default_mfr) else None,
        required=not os.path.exists(default_mfr),
        help="Path to MFR data file (.csv or .xlsx)"
    )
    parser.add_argument(
        '--output',
        dest='output',
        default=default_output,
        help="Path to output report file (.xlsx or .csv). Defaults to report.xlsx in script directory."
    )

    return parser.parse_args()


def main() -> None:
    """Main pipeline execution."""
    args = parse_arguments()

    print("=== OSB vs MFR Additional Dimension Comparison ===")
    print(f"OSB data input: {args.osb_data}")
    print(f"MFR data input: {args.mfr_data}")
    print(f"Output path:    {args.output}")

    # Load input data files
    df_osb = load_data(args.osb_data)
    df_mfr = load_data(args.mfr_data)

    # Generate comparison report records
    records = generate_report_records(df_mfr, df_osb)
    print(f"Generated {len(records)} comparison report rows.")

    # Write output in requested format
    out_ext = os.path.splitext(args.output)[1].lower()
    if out_ext == '.csv':
        write_csv_output(records, args.output)
    elif out_ext in ('.xlsx', '.xls'):
        write_excel_output(records, args.output)
    else:
        # Default to Excel with xlsxwriter
        write_excel_output(records, args.output)

    print("Report generation complete!")


if __name__ == '__main__':
    main()
