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
INPUT_FILE = Path(__file__).parent / "output" / "step_1" / "cao_step_1.csv"
INPUT_ATTR_1 = Path(__file__).parent / "output" / "step_1" / "attribute-1.csv"

# Outputs
OUTPUT_FILE_4 = Path(__file__).parent / "output" / "step_2" / "semantic-similar-attributes.csv"
OUTPUT_FILE_ATTR_2 = Path(__file__).parent / "output" / "step_2" / "attribute-2.csv"
OUTPUT_FILE_CAO_STEP_2 = Path(__file__).parent / "output" / "step_2" / "cao_step_2.csv"

def main():
    print("Running Step 2 (Pass-through for manually consolidated attributes)...")
    
    OUTPUT_FILE_ATTR_2.parent.mkdir(parents=True, exist_ok=True)
    
    if not INPUT_FILE.exists():
        print(f"[ERROR] Step 1 output ({INPUT_FILE.name}) not found. Please run step 1 first.")
        return
    if not INPUT_ATTR_1.exists():
        print(f"[ERROR] Step 1 attribute log ({INPUT_ATTR_1.name}) not found. Please run step 1 first.")
        return

    # Direct pass-through
    df_cao = pd.read_csv(INPUT_FILE)
    df_attr = pd.read_csv(INPUT_ATTR_1)
    
    save_dataframe_to_csv(df_cao, OUTPUT_FILE_CAO_STEP_2, index=False)
    save_dataframe_to_csv(df_attr, OUTPUT_FILE_ATTR_2, index=False)
    
    # Placeholder for semantic clustered attributes
    sim_df = pd.DataFrame(columns=["attribute_1", "classification_1", "options_1"])
    save_dataframe_to_csv(sim_df, OUTPUT_FILE_4, index=False)
    
    print(f"Carried forward {len(df_cao)} CAO rows and {len(df_attr)} attribute definitions.")
    print("Step 2 Finished.")

if __name__ == "__main__":
    main()
