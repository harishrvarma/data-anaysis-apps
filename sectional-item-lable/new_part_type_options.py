# new_part_type_options.py

import pandas as pd
import os
import xlsxwriter


def main():
    print("Loading files/new_part_type_options.csv...")
    if not os.path.exists('files/new_part_type_options.csv'):
        print("Error: files/new_part_type_options.csv not found.")
        return

    pos_df = pd.read_csv('files/new_part_type_options.csv')

    print("Loading sectional-products-report.xlsx...")
    if not os.path.exists('sectional-products-report.xlsx'):
        print("Error: sectional-products-report.xlsx not found.")
        return

    cols_to_use = [
        'MAPPED_OPTION', 'SIMPLE_PART_NAME', 'SIMPLE_PART_TYPE_LABEL',
        'BUNDLE_WEB_ID', 'BUNDLE_IMAGE', 'SIMPLE_WEB_ID', 'SIMPLE_IMAGE'
    ]
    out_df = pd.read_excel('sectional-products-report.xlsx', sheet_name='BUNDLE + SIMPLE', usecols=cols_to_use)

    # Drop duplicates in out_df to get the first match for each MAPPED_OPTION
    print("Filtering unique mapped options from sectional-products-report.xlsx...")
    out_df_unique = out_df.drop_duplicates(subset=['MAPPED_OPTION'], keep='first')

    # Convert merge keys to string type to avoid merge type conflicts
    pos_df['PART TYPE OPTIONS'] = pos_df['PART TYPE OPTIONS'].fillna('').astype(str).str.strip()
    out_df_unique = out_df_unique.copy()
    out_df_unique['MAPPED_OPTION'] = out_df_unique['MAPPED_OPTION'].fillna('').astype(str).str.strip()

    # Merge based on PART TYPE OPTIONS -> MAPPED_OPTION
    print("Merging datasets...")
    merged_df = pd.merge(
        pos_df,
        out_df_unique,
        left_on='PART TYPE OPTIONS',
        right_on='MAPPED_OPTION',
        how='left'
    )

    # Column mapping configuration
    column_mapping = {
        'INDEX': 'INDEX',
        'BASE POSITION': 'BASE POSITION',
        'PART TYPE OPTIONS': 'PART TYPE OPTIONS',
        'SIMPLE_PART_NAME': 'MFR PART NAME',
        'SIMPLE_PART_TYPE_LABEL': 'SYSTEM PART NAME',
        'BUNDLE_WEB_ID': 'BUNDLE WEB ID',
        'BUNDLE_IMAGE': 'BUNDLE IMAGE',
        'SIMPLE_WEB_ID': 'SIMPLE WEB ID',
        'SIMPLE_IMAGE': 'SIMPLE IMAGE'
    }

    # Select and rename columns
    print("Selecting and renaming final columns...")
    final_df = merged_df[list(column_mapping.keys())].rename(columns=column_mapping)

    # Write output Excel file
    output_excel = 'files/new_part_type_options_data.xlsx'
    os.makedirs('files', exist_ok=True)
    
    try:
        write_to_excel(final_df, output_excel)
        print("Done successfully!")
    except Exception as e:
        print(f"Error saving Excel file: {e}")


def write_to_excel(df, excel_path):
    """
    Write dataframe to Excel using xlsxwriter with frozen, styled headers.
    """
    print(f"Generating styled Excel file: {excel_path}...")
    
    workbook = xlsxwriter.Workbook(excel_path)
    worksheet = workbook.add_worksheet('Matched Options')
    
    # Enable grid lines explicitly
    worksheet.hide_gridlines(0)
    
    # Freeze the top row (headers)
    worksheet.freeze_panes(1, 0)
    
    # Alignments and colors configurations
    center_cols = {'index'}
    
    # Formats
    header_left = workbook.add_format({
        'bold': True,
        'bg_color': '#87CEEB',  # Sky Blue
        'border': 1,
        'border_color': '#D3D3D3',
        'align': 'left',
        'valign': 'vcenter'
    })
    
    header_center = workbook.add_format({
        'bold': True,
        'bg_color': '#87CEEB',  # Sky Blue
        'border': 1,
        'border_color': '#D3D3D3',
        'align': 'center',
        'valign': 'vcenter'
    })
    
    white_left = workbook.add_format({
        'bg_color': '#FFFFFF',
        'border': 1,
        'border_color': '#E0E0E0',
        'align': 'left',
        'valign': 'vcenter'
    })
    
    white_center = workbook.add_format({
        'bg_color': '#FFFFFF',
        'border': 1,
        'border_color': '#E0E0E0',
        'align': 'center',
        'valign': 'vcenter'
    })
    
    # Write headers
    headers = list(df.columns)
    for col_num, header in enumerate(headers):
        is_center = header.lower() in center_cols
        worksheet.write(0, col_num, header.upper(), header_center if is_center else header_left)
    worksheet.set_row(0, 24)  # Comfortable header row height
    
    # Write rows
    for row_num, (_, row) in enumerate(df.iterrows(), start=1):
        worksheet.set_row(row_num, 20)  # Comfortable row height
        
        for col_num, header in enumerate(headers):
            val = row[header]
            # Clean up NaNs to keep Excel empty/clean
            if pd.isna(val):
                val = ""
            
            is_center = header.lower() in center_cols
            active_format = white_center if is_center else white_left
                
            worksheet.write(row_num, col_num, val, active_format)
            
    # Auto-adjust column widths dynamically
    for col_num, col_name in enumerate(headers):
        max_len = len(col_name)
        if not df.empty:
            max_val_len = df[col_name].map(lambda x: len(str(x)) if pd.notna(x) else 0).max()
            if pd.notna(max_val_len):
                max_len = max(max_len, int(max_val_len))
        
        col_width = min(max(max_len + 3, 10), 50)
        worksheet.set_column(col_num, col_num, col_width)
        
    workbook.close()
    print("Excel file generated successfully!")


if __name__ == '__main__':
    main()
