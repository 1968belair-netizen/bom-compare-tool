"""Command line: python -m bom_compare --sap FILE (--macola FILE | --live-model MODEL) [options]

The Windows form calls the same pipeline.run(). No subprocess is used.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .pipeline import PipelineError, RunOptions, run_full, search_models
from .report import NoSilentDropsError
from .units import DEFAULT_TOLERANCE

EXIT_OK, EXIT_ERROR, EXIT_DROPPED = 0, 1, 2


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="bom_compare",
        description="Compare a Macola BOM with an SAP export and write an Excel report.",
    )
    p.add_argument("--sap", type=Path, help="SAP production-order export (.xlsx with a RawData sheet)")
    src = p.add_mutually_exclusive_group()
    src.add_argument("--macola", type=Path, help="Macola query result saved as .csv or .xlsx")
    src.add_argument("--live-model", metavar="MODEL",
                     help="Pull this Macola model live (read-only SQL, work laptop only)")
    src.add_argument("--search", metavar="PREFIX",
                     help="List Macola models starting with PREFIX (live, read-only) and stop")
    p.add_argument("--model", default="", help="Macola model name for the report (default: from the SAP file name)")
    p.add_argument("--as-of", metavar="YYYY-MM-DD", help="Macola as-of date (default: today)")
    p.add_argument("--previous", "--crossref", "--unit-map", dest="previous", type=Path, metavar="REPORT",
                   help="An earlier report whose Cross-reference, Overrides and Unit map sheets you edited")
    p.add_argument("--order-qty", type=float, default=None,
                   help="SAP order quantity (default: read from the export's RawHeader sheet, else 1)")
    p.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE,
                   help="Converted-unit tolerance, 0.02 = 2%% (default)")
    p.add_argument("--validated-by", default="",
                   help="Only after the plan 9.4 validation gate is signed off: name and date")
    p.add_argument("--out", type=Path, help="Output .xlsx file or folder (default: output\\)")
    return p


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # Windows consoles can't print every character

    try:
        if args.search:
            for number, description in search_models(args.search):
                print(f"{number}\t{description}")
            return EXIT_OK
        if not args.sap:
            parser.error("--sap is required")
        if not (args.macola or args.live_model):
            parser.error("give --macola FILE or --live-model MODEL")
        result = run_full(RunOptions(
            sap_file=args.sap, macola_file=args.macola, live_model=args.live_model, as_of=args.as_of,
            previous_report=args.previous, order_qty=args.order_qty, tolerance=args.tolerance,
            out=args.out, model=args.model, validated_by=args.validated_by, progress=print,
        ))
    except NoSilentDropsError as e:
        print(f"STOPPED: an input line is missing from the output ({e}). No report written.")
        return EXIT_DROPPED
    except PipelineError as e:
        print(f"ERROR: {e}")
        return EXIT_ERROR

    print(f"Wrote {result.path}")
    for label, value in result.run.run_info:
        if label.startswith(("Line check", "WARNING", "  ", "Validation")):
            print(f"{label}: {value}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
