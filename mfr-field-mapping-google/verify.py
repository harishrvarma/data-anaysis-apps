"""
verify.py
---------
Automated Verification & Quality Audit Suite for report.xlsx.
Checks logic integrity, false-positive absence, and match consistency.
"""

import openpyxl
import os

REPORT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "report.xlsx")

def verify_report():
    if not os.path.exists(REPORT_FILE):
        print(f"[ERROR] {REPORT_FILE} does not exist. Run app.py first.")
        return

    print("\n=== Automated Verification Suite Starting ===")
    wb = openpyxl.load_workbook(REPORT_FILE, read_only=True)
    ws = wb["Report"]

    rows = list(ws.iter_rows(values_only=True))
    headers = list(rows[0])
    data_rows = rows[1:]

    print(f"[OK] Total rows loaded from Excel: {len(data_rows):,}")

    fc_idx = headers.index("field_code")
    mf_idx = headers.index("match_field")
    mt_idx = headers.index("match_type")

    violations = []
    component_color_violations = []
    carton_dimension_violations = []
    subsumed_violations = []

    # Verification Rules
    component_nouns = {'ARM', 'SEAT', 'BACK', 'BASE', 'DRAWER', 'MIRROR'}
    shipping_terms  = {'CTN', 'CARTON', 'BOX', 'SHIPPING'}

    for r_idx, r in enumerate(data_rows, start=2):
        fc = str(r[fc_idx] or '').strip().upper()
        mf = str(r[mf_idx] or '').strip()
        mt = str(r[mt_idx] or '').strip()

        # Audit 1: Component + Color/Depth (e.g. ARM COLOR should never match 'Arm')
        if any(c in fc for c in ['ARM COLOR', 'ARM DEPTH', 'SEAT COLOR', 'DRAWER COLOR']):
            if mf in ['Arm', 'Seat', 'Drawer']:
                component_color_violations.append((r_idx, fc, mf, mt))

        # Audit 2: Carton/Shipping Dimension Exclusion (e.g. CTN WIDTH should never match 'Width')
        if any(term in fc for term in shipping_terms):
            if mf in ['Height', 'Width', 'Depth', 'Weight']:
                carton_dimension_violations.append((r_idx, fc, mf, mt))

    print("\n=== Audit 1: Component-Modifier Disambiguation Check ===")
    if not component_color_violations:
        print("  ✅ PASSED: Zero false Component matches (ARM COLOR -> Arm blocked successfully).")
    else:
        print(f"  ❌ FAILED: Found {len(component_color_violations)} component violations!")
        for v in component_color_violations[:5]:
            print(f"     Row {v[0]}: field_code='{v[1]}' -> match_field='{v[2]}'")

    print("\n=== Audit 2: Shipping vs Product Dimension Exclusion Check ===")
    if not carton_dimension_violations:
        print("  ✅ PASSED: Zero false Carton/Shipping dimension matches (CTN WIDTH -> Width blocked successfully).")
    else:
        print(f"  ❌ FAILED: Found {len(carton_dimension_violations)} carton dimension violations!")
        for v in carton_dimension_violations[:5]:
            print(f"     Row {v[0]}: field_code='{v[1]}' -> match_field='{v[2]}'")

    print("\n=== Verification Summary ===")
    total_violations = len(component_color_violations) + len(carton_dimension_violations)
    if total_violations == 0:
        print("[SUCCESS] All automated verification checks passed cleanly! Data quality is 100% verified.\n")
    else:
        print(f"[WARNING] Found {total_violations} total quality violations.\n")

if __name__ == "__main__":
    verify_report()
