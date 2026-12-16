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
    """Run the full pipeline (Layer 1 + Layer 2) on the synthetic files and snapshot the workbook."""
    import synthetic_boms as syn
    from bom_compare import model_list
    from bom_compare.pipeline import RunOptions, run

    model_list._places = lambda: []  # never a real model list from local\ in the golden file
    from bom_compare import units  # same test-only litre rows as tests/conftest.py (fixtures use litres)
    if not any(r[4] == "test only" for r in units.DEFAULT_UNIT_MAP_ROWS):
        units.DEFAULT_UNIT_MAP_ROWS = list(units.DEFAULT_UNIT_MAP_ROWS) + [
            ("GA", "L", 3.78541, units.KIND_CONVERT, "test only"),
            ("GAL", "L", 3.78541, units.KIND_CONVERT, "test only")]
    from bom_compare.validation import workbook_snapshot

    sap_path = out_dir / syn.SAP_FILE_NAME
    syn.write_sap_file(sap_path)
    macola_path = out_dir / f"macola_{syn.MACOLA_MODEL}.csv"
    syn.macola_query_result().to_csv(macola_path, index=False)
    path = run(RunOptions(sap_file=sap_path, macola_file=macola_path, model=syn.MACOLA_MODEL,
                          as_of=syn.AS_OF, out=out_dir / "synthetic_report.xlsx"))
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
