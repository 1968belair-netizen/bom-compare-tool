"""Write the synthetic fixtures as files, for a demo run or to open in Excel.

    python tests\\fixtures\\make_fixture_files.py

Files go to output\\synthetic\\ (gitignored).
"""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from synthetic_boms import SAP_FILE_NAME, macola_query_result, sap_rawdata  # noqa: E402

out = Path("output") / "synthetic"
out.mkdir(parents=True, exist_ok=True)
sap_path = out / SAP_FILE_NAME
sap_rawdata().to_excel(sap_path, sheet_name="RawData", index=False)
macola_path = out / "macola_TST-100-SYN.csv"
macola_query_result().to_csv(macola_path, index=False)
print(f"Wrote {sap_path}\nWrote {macola_path}")
