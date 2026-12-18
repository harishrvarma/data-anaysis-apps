import subprocess
import sys
import time
from pathlib import Path

def run_step(step_file: str) -> bool:
    print("=" * 60)
    print(f"Starting {step_file}...")
    print("=" * 60)
    
    start_time = time.time()
    # Run using the current virtual environment's python interpreter
    result = subprocess.run([sys.executable, step_file], cwd=Path(__file__).parent)
    end_time = time.time()
    
    elapsed = end_time - start_time
    if result.returncode == 0:
        print(f"\n[SUCCESS] {step_file} finished in {elapsed:.2f} seconds.\n")
        return True
    else:
        print(f"\n[ERROR] {step_file} failed with exit code {result.returncode} after {elapsed:.2f} seconds.\n")
        return False

def main():
    steps = [
        "step_0.py",
        "step_1.py",
        "step_2.py",
        "step_3.py",
        "step_4.py",
        "step_5.py"
    ]
    
    pipeline_start = time.time()
    
    for step in steps:
        if not run_step(step):
            print("=" * 60)
            print("[PIPELINE HALTED] Pipeline execution failed. Resolving step issues required.")
            print("=" * 60)
            sys.exit(1)
            
    pipeline_end = time.time()
    total_elapsed = pipeline_end - pipeline_start
    
    print("=" * 60)
    print(f"[PIPELINE SUCCESS] All steps executed successfully in {total_elapsed:.2f} seconds!")
    print("=" * 60)

if __name__ == "__main__":
    main()
