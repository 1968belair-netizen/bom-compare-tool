"""Command line entry: python -m bom_compare --sap FILE --macola FILE --out FILE

The Windows UI (Phase 6) will call the same functions. No subprocess is used.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

from .macola_loader import load_macola_frame
from .report import run_comparison, write_workbook
from .sap_loader import load_sap_file
from .units import DEFAULT_TOLERANCE, UnitMap


def read_table(path: Path) -> pd.DataFrame:
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path, dtype=str, keep_default_na=False)
    return pd.read_excel(path, dtype=str)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="bom_compare", description="Compare a Macola BOM with an SAP export.")
    p.add_argument("--sap", required=True, type=Path, help="SAP production-order export (.xlsx with RawData)")
    p.add_argument("--macola", required=True, type=Path,
                   help="Macola multilevel query result saved as .csv or .xlsx (until the live SQL is plugged in)")
    p.add_argument("--model", default="", help="Macola model number (for the report)")
    p.add_argument("--order-qty", type=float, default=1.0, help="SAP order quantity (default 1)")
    p.add_argument("--unit-map", type=Path, help="Workbook whose 'Unit map' sheet to use (e.g. a previous report)")
    p.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE, help="Converted-unit tolerance, 0.02 = 2%%")
    p.add_argument("--out", type=Path, default=Path("output") / "bom_compare.xlsx")
    args = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # Windows consoles can't print every character

    unit_map = UnitMap(tolerance=args.tolerance)
    if args.unit_map:
        unit_map = UnitMap.from_frame(pd.read_excel(args.unit_map, sheet_name="Unit map", dtype=str),
                                      tolerance=args.tolerance)

    macola = load_macola_frame(read_table(args.macola), model=args.model)
    sap = load_sap_file(args.sap, order_qty=args.order_qty)
    run = run_comparison(macola, sap, unit_map)
    out = write_workbook(run, args.out)
    print(f"Wrote {out}")
    for label, value in run.run_info:
        if label.startswith(("Line check", "WARNING", "  ")):
            print(f"{label}: {value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
