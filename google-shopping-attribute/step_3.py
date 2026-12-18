import pandas as pd
from pathlib import Path

def save_dataframe_to_csv(df: pd.DataFrame, path: Path, **kwargs):
    try:
        df.to_csv(path, **kwargs)
    except PermissionError as e:
        print(f"\n[ERROR] Permission denied when writing to: {path}")
        print("Please close the file if it is open in Microsoft Excel or another program, then run again.\n")
        raise e

# Inputs
INPUT_FILE = Path(__file__).parent / "output" / "step_2" / "cao_step_2.csv"
INPUT_ATTR_2 = Path(__file__).parent / "output" / "step_2" / "attribute-2.csv"

# Outputs
OUTPUT_FILE_ATTR_3 = Path(__file__).parent / "output" / "step_3" / "attribute-3.csv"
OUTPUT_FILE_CAO_STEP_3 = Path(__file__).parent / "output" / "step_3" / "cao_step_3.csv"

def main():
    print("Running Step 3 (Pass-through for manually mapped attributes)...")
    
    OUTPUT_FILE_ATTR_3.parent.mkdir(parents=True, exist_ok=True)
    
    if not INPUT_FILE.exists():
        print(f"[ERROR] Step 2 output ({INPUT_FILE.name}) not found. Please run step 2 first.")
        return
    if not INPUT_ATTR_2.exists():
        print(f"[ERROR] Step 2 attribute log ({INPUT_ATTR_2.name}) not found. Please run step 2 first.")
        return

    # Direct pass-through
    df_cao = pd.read_csv(INPUT_FILE)
    df_attr = pd.read_csv(INPUT_ATTR_2)
    
    save_dataframe_to_csv(df_cao, OUTPUT_FILE_CAO_STEP_3, index=False)
    save_dataframe_to_csv(df_attr, OUTPUT_FILE_ATTR_3, index=False)
    
    print(f"Carried forward {len(df_cao)} CAO rows and {len(df_attr)} attribute definitions.")
    print("Step 3 Finished.")

if __name__ == "__main__":
    main()
