"""Validation tools (plan 9.4): python -m bom_compare.validate <tool> ...

Tools:
  macola-load  SQL explosion vs a printed-report export (9.4.1)
  sap-load     SAP loader vs the RawData sheet it reads (9.4.1)
  report       read a written report back: every input line accounted for once (9.4.4)

Each tool writes a small workbook (Summary + detail) and prints the summary.
Exit code 0 = all checks OK, 1 = at least one FAIL. Everything runs in this process.
See docs/VALIDATION.md for when to run each one.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import sys
from pathlib import Path

import pandas as pd

from . import validation as v


def _read_table(path: Path) -> pd.DataFrame:
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path, dtype=str, keep_default_na=False)
    return pd.read_excel(path, dtype=str)


def _load_macola(args):
    """Macola BOM from a saved query result, or live (read-only) if the live loader exists."""
    from .macola_loader import load_macola_frame

    if getattr(args, "live_model", None):
        try:
            from . import macola_sql  # added by the discovery-integration work
        except ImportError as exc:
            raise SystemExit("Live Macola loading is not available in this version; use --macola FILE.") from exc
        return macola_sql.load_model(args.live_model, _parse_date(args.as_of))
    if not args.macola:
        raise SystemExit("Give --macola FILE or --live-model MODEL.")
    return load_macola_frame(_read_table(args.macola), model=args.model)


def _qty(args) -> dict:
    return {} if args.order_qty is None else {"order_qty": args.order_qty}


def _parse_date(text):
    return _dt.date.fromisoformat(text) if text else None


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="bom_compare.validate", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="tool", required=True)

    m = sub.add_parser("macola-load", help="SQL explosion vs printed-report export")
    m.add_argument("--macola", type=Path, help="Macola query result (.csv/.xlsx)")
    m.add_argument("--live-model", help="Load this model live from Macola (read-only) instead of --macola")
    m.add_argument("--as-of", help="As-of date for the live load, YYYY-MM-DD (default today)")
    m.add_argument("--model", default="")
    m.add_argument("--printed", required=True, type=Path, help="Printed report exported to .xlsx/.csv")
    m.add_argument("--printed-date", help="Date the printed report was run, YYYY-MM-DD")

    s = sub.add_parser("sap-load", help="SAP loader vs RawData")
    s.add_argument("--sap", required=True, type=Path)
    s.add_argument("--order-qty", type=float, help="Order quantity (default: from RawHeader, else 1)")

    r = sub.add_parser("report", help="No-silent-drops check on a written report")
    r.add_argument("--report", required=True, type=Path, help="Report workbook written by bom_compare")
    r.add_argument("--macola", required=True, type=Path)
    r.add_argument("--model", default="")
    r.add_argument("--sap", required=True, type=Path)
    r.add_argument("--order-qty", type=float, help="Order quantity (default: from RawHeader, else 1)")

    for sp in (m, s, r):
        sp.add_argument("--out", type=Path, help="Result workbook (default output/validation_<tool>_<time>.xlsx)")
    args = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    if args.tool == "macola-load":
        bom = _load_macola(args)
        printed = v.read_printed_report(_read_table(args.printed))
        results = [v.compare_macola_to_printed(bom.lines, printed, printed_date=_parse_date(args.printed_date),
                                               as_of=_parse_date(getattr(args, "as_of", None)))]
    elif args.tool == "sap-load":
        from .sap_loader import load_sap_file, read_rawdata

        bom = load_sap_file(args.sap, **_qty(args))
        results = [v.check_sap_load(read_rawdata(args.sap), bom)]
    else:
        from .macola_loader import load_macola_frame
        from .sap_loader import load_sap_file

        macola = load_macola_frame(_read_table(args.macola), model=args.model)
        sap = load_sap_file(args.sap, **_qty(args))
        results = [v.check_workbook_lines(args.report, macola, sap)]

    out = args.out or Path("output") / f"validation_{args.tool}_{_dt.datetime.now():%Y%m%d_%H%M%S}.xlsx"
    v.write_result(results, out)
    ok = all(res.ok for res in results)
    for res in results:
        print(res.title)
        for check, result, detail in res.checks:
            print(f"  [{result}] {check}: {detail}")
    print(f"Wrote {out}")
    print("RESULT: PASS" if ok else "RESULT: FAIL (see the workbook's detail sheet)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
