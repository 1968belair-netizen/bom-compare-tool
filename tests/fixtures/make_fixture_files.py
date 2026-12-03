"""Write the synthetic fixtures as files, and a sample report, for a demo run or to open in Excel.

    python tests\\fixtures\\make_fixture_files.py            (inputs to output\\synthetic\\)
    python tests\\fixtures\\make_fixture_files.py --sample   (also refresh docs\\samples\\)

Inputs go to output\\synthetic\\ (gitignored). The sample report in docs\\samples\\
holds FAKE data only and is the one workbook allowed in the repo.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "src"))
from synthetic_boms import MACOLA_MODEL, SAP_FILE_NAME, macola_query_result, sap_rawdata  # noqa: E402

out = Path("output") / "synthetic"
out.mkdir(parents=True, exist_ok=True)
sap_path = out / SAP_FILE_NAME
sap_rawdata().to_excel(sap_path, sheet_name="RawData", index=False)
macola_path = out / f"macola_{MACOLA_MODEL}.csv"
macola_query_result().to_csv(macola_path, index=False)
print(f"Wrote {sap_path}\nWrote {macola_path}")

if "--sample" in sys.argv:
    from bom_compare.pipeline import RunOptions, run  # noqa: E402

    sample = run(RunOptions(sap_file=sap_path, macola_file=macola_path,
                            out=ROOT / "docs" / "samples" / "sample_report_synthetic.xlsx"))
    print(f"Wrote {sample}")
