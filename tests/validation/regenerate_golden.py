"""Rebuild the golden report snapshot from the synthetic fixtures.

Run from the repo root only after checking that the report change is intended:

    python tests/validation/regenerate_golden.py

Then review the diff of tests/validation/golden_synthetic_report.json in the PR.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
GOLDEN = HERE / "golden_synthetic_report.json"
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))


def build_snapshot(out_dir: Path) -> dict:
    import synthetic_boms as syn
    from bom_compare.macola_loader import load_macola_frame
    from bom_compare.report import run_comparison, write_workbook
    from bom_compare.sap_loader import load_sap_rawdata
    from bom_compare.validation import workbook_snapshot

    macola = load_macola_frame(syn.macola_query_result(), model=syn.MACOLA_MODEL)
    sap = load_sap_rawdata(syn.sap_rawdata(), source_name=syn.SAP_FILE_NAME)
    path = write_workbook(run_comparison(macola, sap), out_dir / "synthetic_report.xlsx")
    return workbook_snapshot(path)


def dump(snap: dict) -> str:
    """One JSON line per sheet row, so a PR diff shows exactly which rows changed."""
    out = ["{"]
    for n, (sheet, rows) in enumerate(snap.items()):
        out.append(f" {json.dumps(sheet, ensure_ascii=False)}: [")
        out += [f"  {json.dumps(r, ensure_ascii=False)}," for r in rows[:-1]]
        if rows:
            out.append(f"  {json.dumps(rows[-1], ensure_ascii=False)}")
        out.append(" ]" + ("," if n < len(snap) - 1 else ""))
    return "\n".join(out + ["}"]) + "\n"


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        snap = build_snapshot(Path(tmp))
    GOLDEN.write_text(dump(snap), encoding="utf-8")
    print(f"Wrote {GOLDEN}")


if __name__ == "__main__":
    main()
