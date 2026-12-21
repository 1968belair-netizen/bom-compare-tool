"""Command line: python -m bom_compare --sap FILE (--macola FILE | --live-model MODEL) [options]
Two CS12 explosions of one material: python -m bom_compare --cs12-before FILE --cs12-after FILE [options]

The Windows form calls the same pipeline.run(). No subprocess is used.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .batch import BatchOptions, parse_only, run_batch
from .pipeline import PipelineError, RunOptions, TwoDateOptions, run_full, run_two_dates, search_models
from .report import NoSilentDropsError
from .corrections import OUTPUT_BOTH, OUTPUT_CORRECTIONS, OUTPUT_SIDE
from .units import DEFAULT_TOLERANCE

EXIT_OK, EXIT_ERROR, EXIT_DROPPED = 0, 1, 2


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="bom_compare",
        description="Compare a Macola BOM with an SAP export and write an Excel report.",
    )
    p.add_argument("--sap", type=Path,
                   help="SAP export: production order (.xlsx with a RawData sheet) or a CS12 multilevel BOM")
    p.add_argument("--sap-folder", type=Path, metavar="FOLDER",
                   help="Bulk mode: a folder of production-order exports named <ZMAV>_<Macola model>.xlsx; each is "
                        "compared with live Macola (read-only) and a Batch summary workbook is written at --out")
    p.add_argument("--only", type=Path, metavar="FILE",
                   help="With --sap-folder: a text file with one ZMAV or Macola model per line; only the matching "
                        "exports are compared, and a list entry with no file is reported in the Batch summary")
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
    p.add_argument("--output", choices=[OUTPUT_SIDE, OUTPUT_CORRECTIONS, OUTPUT_BOTH], default=OUTPUT_SIDE,
                   help="side = the simple Side by side workbook (default, written at --out); advanced: "
                        "corrections = the Corrections workbook only; both = Corrections + details")
    p.add_argument("--model-list", type=Path, metavar="FILE",
                   help="Macola model -> SAP material list (sheet Tabelle1; default: setting, else newest in local folder)")
    p.add_argument("--family-folder", type=Path, metavar="FOLDER",
                   help="Folder with other models' Corrections workbooks for the Family findings sheet "
                        "(default: the output folder)")
    p.add_argument("--master", type=Path, metavar="FILE",
                   help="CS12 export of the master (KMAT) with 'Assignment number': duplicate and extra lines say "
                        "which master item added them without a rule")
    p.add_argument("--previous-corrections", type=Path, metavar="FILE",
                   help="An earlier Corrections file whose Status / Notes you filled in (when --previous is a "
                        "Details report)")
    cfg = p.add_argument_group("configuration (SAP configurable materials)")
    cfg.add_argument("--configurable", "--configurable-material", dest="configurable", default="",
                     metavar="MATERIAL", help="SAP configurable material (super BOM) of the family")
    cfg.add_argument("--configured", "--configured-material", dest="configured", default="", metavar="MATERIAL",
                     help="SAP configured material (variant) for this model")
    two = p.add_argument_group("two-date comparison of CS12 exports (no Macola)")
    two.add_argument("--cs12-before", type=Path, metavar="FILE", help="CS12 export, earlier date (or before a fix)")
    two.add_argument("--cs12-after", type=Path, metavar="FILE", help="CS12 export, later date (or after a fix)")
    two.add_argument("--date-before", metavar="YYYY-MM-DD", help="Explosion date of --cs12-before "
                     "(default: a date in the file name)")
    two.add_argument("--date-after", metavar="YYYY-MM-DD", help="Explosion date of --cs12-after")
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
        if args.cs12_before or args.cs12_after:
            if not (args.cs12_before and args.cs12_after):
                parser.error("give both --cs12-before and --cs12-after")
            path, cmp = run_two_dates(TwoDateOptions(
                before_file=args.cs12_before, after_file=args.cs12_after, before_date=args.date_before,
                after_date=args.date_after, configurable_material=args.configurable,
                configured_material=args.configured, out=args.out, progress=print))
            print(f"Wrote {path}")
            for label, value in cmp.notes + (cmp.status.info if cmp.status else []):
                if label.startswith(("Line check", "WARNING", "NOTICE")):
                    print(f"{label}: {value}")
            print(f"Findings: {len(cmp.findings)}; lines ended/added/changed: {len(cmp.differences)}")
            return EXIT_OK
        if args.sap_folder:
            if args.sap or args.macola or args.live_model:
                parser.error("--sap-folder is used on its own (Macola is read live); drop --sap/--macola/--live-model")
            only = None
            if args.only:
                try:
                    only = parse_only(args.only.read_text(encoding="utf-8-sig"))
                except OSError as e:
                    parser.error(f"can't read --only file: {e}")
            res = run_batch(BatchOptions(folder=args.sap_folder, only=only, out=args.out, as_of=args.as_of,
                                         model_list=args.model_list, tolerance=args.tolerance, progress=print))
            print(f"Wrote {res.summary_path}")
            return EXIT_OK
        if args.only:
            parser.error("--only goes with --sap-folder")
        if not args.sap:
            parser.error("--sap is required (or --sap-folder for a folder of exports)")
        if not (args.macola or args.live_model):
            parser.error("give --macola FILE or --live-model MODEL")
        result = run_full(RunOptions(
            sap_file=args.sap, macola_file=args.macola, live_model=args.live_model, as_of=args.as_of,
            previous_report=args.previous, order_qty=args.order_qty, tolerance=args.tolerance,
            out=args.out, model=args.model, validated_by=args.validated_by, progress=print,
            configurable_material=args.configurable, configured_material=args.configured,
            output=args.output, previous_corrections=args.previous_corrections, model_list=args.model_list,
            family_folder=args.family_folder, master_file=args.master,
        ))
    except NoSilentDropsError as e:
        print(f"STOPPED: an input line is missing from the output ({e}). No report written.")
        return EXIT_DROPPED
    except PipelineError as e:
        print(f"ERROR: {e}")
        return EXIT_ERROR

    if getattr(result, "side_path", None):
        print(f"Wrote {result.side_path}")
    if result.details_path:
        print(f"Wrote {result.details_path}")
    if result.corrections_path:
        print(f"Wrote {result.corrections_path}")
        print(f"Summary: {result.corrections.sentence}")
    for label, value in result.run.run_info:
        if label.startswith(("Line check", "WARNING", "  ", "Validation")):
            print(f"{label}: {value}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
