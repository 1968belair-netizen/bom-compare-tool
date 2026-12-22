"""One call that runs a whole comparison: used by the command line and the Windows form.

    from bom_compare.pipeline import RunOptions, run
    out_path = run(RunOptions(sap_file="local/export.xlsx", live_model="4HTE-15-2NU-0K"))

Steps: load Macola (live read-only SQL or a saved query result) -> load the SAP
export -> read the previous report's editable sheets (Unit map, Cross-reference,
Overrides) -> Layer 1 + Layer 2 (when built) -> no-silent-drops check -> Excel.

Output (jacob 2026-12-04): the Corrections workbook "<model>_<SAP material>_CORRECTIONS_<date>.xlsx" (corrections.py),
and with output "both" also the Details workbook (today's report, at `out`). With "Corrections only" the
Details workbook is still written, to a temporary folder, so the line check (plan 9.4.4) runs on it, and
then deleted. No subprocess is used anywhere.
"""

from __future__ import annotations

import datetime as _dt
import importlib
import inspect
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pandas as pd

from . import configuration, corrections, cs12_compare, cs12_loader, order_issues, raw_sheets, simple
from .cs12_loader import is_cs12_file, load_cs12_file
from .macola_loader import load_macola_frame
from . import parttypes
from .report import (ABBREVIATIONS, CROSSREF, FINDINGS_SHEET, OVERRIDES, PART_TYPES, PARTS, REJECTED, RUN_INFO, UNIT_MAP, US_SPECIFIC,
                     ComparisonRun, detect_other_model, rejected_frame, rejected_pairs, run_comparison,
                     write_workbook, write_check_workbook)
from .sap_loader import load_sap_file
from .sheets import read_report_sheets
from .units import DEFAULT_TOLERANCE, UnitMap
from .validation import check_workbook_lines

DEFAULT_OUTPUT_DIR = Path("output")


class PipelineError(RuntimeError):
    """A problem the user can fix (missing file, bad option). The message says what to do."""


@dataclass
class RunOptions:
    sap_file: Path | str
    macola_file: Path | str | None = None  # saved Macola query result (.csv / .xlsx)
    live_model: str | None = None  # Macola model to pull live (read-only SQL, work laptop)
    as_of: _dt.date | str | None = None  # Macola as-of date; None = today
    previous_report: Path | str | None = None  # earlier report: Unit map, Cross-reference, Overrides
    order_qty: float | None = None  # None = from the export's RawHeader sheet (1 if it has none)
    tolerance: float = DEFAULT_TOLERANCE
    out: Path | str | None = None  # .xlsx file or a folder; None = output\<model>_vs_SAP_<material>_<time>.xlsx
    model: str = ""  # Macola model label when reading a saved file (default: from the SAP file name)
    validated_by: str = ""  # name + date once the plan 9.4 gate is signed off; blank = NOT VALIDATED
    progress: Callable[[str], None] | None = None  # e.g. the form's status line
    configurable_material: str = ""  # SAP configurable material (super BOM) of the family, e.g. from the form
    configured_material: str = ""  # SAP configured material (variant) for this Macola model
    # "both" = Corrections + details (the API default, so callers keep getting the Details workbook at `out`);
    # the form and the command line default to "corrections" (Corrections only)
    output: str = corrections.OUTPUT_BOTH
    previous_corrections: Path | str | None = None  # earlier Corrections file (Status / Notes read back)
    model_list: Path | str | None = None  # Macola model -> SAP material list; None = setting / newest in the local folder
    master_file: Path | str | None = None  # CS12 of the master (KMAT) with Assignment number (v0.9.9)
    family_folder: Path | str | None = None  # other models' Corrections workbooks; None = the output folder
    # batch mode: (model, as_of) -> (MacolaBom, Run info rows), so one Macola connection serves every file
    macola_loader: Callable | None = None


@dataclass
class RunResult:
    path: Path  # the Details workbook when written, else the Corrections workbook
    run: ComparisonRun
    corrections_path: Path | None = None
    details_path: Path | None = None
    corrections: corrections.Corrections | None = None
    side_path: Path | None = None  # the simple Side by side workbook (output "side")
    counts: dict | None = None  # Different / Check / Explained / Match ... (output "side")


def run(opts: RunOptions) -> Path:
    """Run one comparison and write the workbook(s). Returns the main workbook path (see RunResult.path)."""
    return run_full(opts).path


def run_full(opts: RunOptions) -> RunResult:
    say = opts.progress or (lambda _msg: None)
    as_of = parse_date(opts.as_of) if opts.as_of else None
    if opts.output not in (corrections.OUTPUT_SIDE, corrections.OUTPUT_CORRECTIONS, corrections.OUTPUT_BOTH):
        raise PipelineError(f"Output '{opts.output}' not understood: use 'side', 'corrections' or 'both'.")

    sap_file = _existing(opts.sap_file, "SAP export")
    if bool(opts.macola_file) == bool(opts.live_model):
        raise PipelineError("Give either a Macola file or a live Macola model, not both and not neither.")

    say("Reading the SAP export ...")
    sap = load_sap_any(sap_file, order_qty=opts.order_qty)
    model = opts.live_model or opts.model or sap.header.get("file_model", "")
    model_context: dict = {}
    configured = opts.configured_material
    entry, ml_info = _model_list_entry(opts.model_list, model, sap)
    if entry is not None:
        model = model or entry.model
        if not configured and entry.material:
            configured = entry.material  # filled in from the model list (item a)
        exported = _strip0(sap.header.get("material", "") or sap.header.get("file_material", ""))
        is_master = bool(exported and entry.material and exported != entry.material
                         and getattr(sap, "has_od_column", False))
        model_context = {"family": entry.family,
                         "variant_type": "master (KMAT) export" if is_master else entry.type_text}

    say("Reading Macola ...")
    extra_info = []
    if opts.live_model:
        macola, settings = (opts.macola_loader or _load_live)(opts.live_model, as_of)
        extra_info.append(("Macola source", f"Live read-only SQL, model {opts.live_model}"))
        extra_info += settings
    else:
        mac_file = _existing(opts.macola_file, "Macola file")
        macola = _call(load_macola_frame, read_table(mac_file), model=model, as_of=as_of)
        if not getattr(macola, "model", ""):
            macola.model = model
        extra_info.append(("Macola source", f"Saved query result: {mac_file.name}"))
        if as_of and "as_of" not in inspect.signature(load_macola_frame).parameters:
            macola.warnings.append("As-of date given, but this build's Macola file loader can't filter by date.")
    extra_info.append(("SAP file", sap_file.name))
    extra_info += ml_info
    export_date = sap_export_date(sap, sap_file)
    extra_info.append(("SAP export date", export_date))
    status = configuration.classify(sap, opts.configurable_material, configured)
    extra_info += status.info
    if getattr(sap, "format", "") == "CS12":
        base = sap.header.get("base_qty")
        extra_info.append(("SAP quantity basis", cs12_loader.QUANTITY_BASIS.format(base=base if base else 1)))
    elif opts.order_qty is not None:
        qty_source = "given by the user"
    elif sap.header.get("order_qty_header"):
        qty_source = "from the export's RawHeader sheet"
    else:
        qty_source = "default 1 (no RawHeader quantity found)"
    if getattr(sap, "format", "") != "CS12":
        extra_info.append(("SAP order quantity used", f"{sap.header.get('order_qty', '')} ({qty_source})"))
        extra_info.append(("SAP quantity basis", "Production order: each line's quantity is already the total for "
                                                 "the order; divided by the order quantity, not multiplied down"))
    as_of = as_of or getattr(macola, "as_of", None)
    raw_tabs = _raw_tabs(macola, sap, opts, extra_info, as_of)

    unit_map = UnitMap(tolerance=opts.tolerance)
    previous_sheets: dict = {}
    if opts.previous_report:
        prev = _existing(opts.previous_report, "previous report")
        say("Reading the previous report ...")
        previous_sheets = read_previous_sheets(prev)
        if UNIT_MAP in previous_sheets:
            unit_map = UnitMap.from_frame(previous_sheets[UNIT_MAP], tolerance=opts.tolerance)
        extra_info.append(("Previous report", prev.name))

    say("Comparing ...")
    equivalences = order_issues.equivalences_from_run_info(previous_sheets.get(RUN_INFO))
    if equivalences:
        extra_info.append(("Model equivalences used", "; ".join(f"{a} = {b}" for a, b in equivalences)))
    vocab = parttypes.from_frames(previous_sheets.get(PART_TYPES), previous_sheets.get(ABBREVIATIONS))
    rejected = rejected_pairs(rejected_frame(previous_sheets.get(REJECTED)))
    l2 = _layer2(macola, sap, Path(opts.previous_report) if opts.previous_report else None, unit_map,
                 equivalences, vocab, rejected)
    extra_info += l2.notes
    l2.anomalies = list(l2.anomalies or []) + configuration.optional_without_rule(sap, status, macola.lines)
    result = run_comparison(
        macola, sap, unit_map, as_of=as_of, part_matches=l2.part_matches, group_map=l2.group_map,
        previous_sheets=previous_sheets, extra_info=extra_info, validated_by=opts.validated_by,
        layer2_built=l2.group_map is not None, extra_anomalies=l2.anomalies, unit_changes=l2.unit_changes,
        crossref=l2.crossref, overrides=l2.overrides, other_model=l2.other_model,
        model_equivalences=equivalences, vocab=vocab, raw_sheets=raw_tabs, notices=status.notices,
    )

    if opts.output == corrections.OUTPUT_SIDE:
        return _side_output(opts, result, macola, sap, model, say)

    say("Finding the corrections ...")
    previous_corr, previous_name = None, ""
    for prev in (opts.previous_report, opts.previous_corrections):
        if prev and previous_corr is None:
            try:
                previous_corr = corrections.read_sheet(_existing(prev, "previous Corrections file"))
                previous_name = Path(prev).name
            except PipelineError:
                raise
            except Exception as e:  # noqa: BLE001 - shown to the user
                raise PipelineError(f"Can't read the previous Corrections file {Path(prev).name}: {e}") from e
    prev_model = corrections.previous_model(previous_corr)
    if prev_model and model and order_issues.model_key(prev_model) != order_issues.model_key(model):
        raise PipelineError(f"The previous Corrections file {previous_name} is for model {prev_model}, not {model}. "
                            "Pick the previous Corrections file of the same model.")
    context = {"sap_export_date": export_date, "previous_name": previous_name}
    context.update(model_context or {})
    from . import master as master_mod
    if status.is_configurable_explosion and getattr(sap, "has_od_column", False):
        context["master_export"] = master_mod.from_cs12(sap)  # this export is the master: rule-less items
    if opts.master_file:
        try:
            context["master"] = master_mod.load(opts.master_file)
        except Exception as e:  # noqa: BLE001
            raise PipelineError(f"Can't read the master export {Path(opts.master_file).name}: {e}") from e
        result.run_info.append(("Master export", f"{Path(opts.master_file).name} (material "
                                                 f"{context['master'].material})"))
    try:
        corr = corrections.build(result, macola, sap, previous_corr, l2.part_matches, context=context)
    except corrections.CorrectionsError as e:
        raise PipelineError(f"Corrections check failed, a difference is not explained exactly once: {e}") from e

    out = output_path(opts.out, model, sap.header, opts.configured_material, say)
    both = opts.output == corrections.OUTPUT_BOTH
    tmp = None
    if both:
        details = out
    else:
        import tempfile
        tmp = tempfile.TemporaryDirectory(prefix="bomcompare_")
        details = Path(tmp.name) / out.name
    try:
        say(f"Writing {details.name} ..." if both else "Writing the details for the line check ...")
        try:
            path = write_workbook(result, details)
        except PermissionError as e:
            raise PipelineError(f"Can't write {details}. Is it open in Excel? Close it and try again.") from e
        say("Checking that every line is in the report ...")
        check = check_workbook_lines(path, macola, sap)  # plan 9.4.4, read back independently of report.py
        if not check.ok:
            failed = "; ".join(f"{c}: {d}" for c, r, d in check.checks if r == "FAIL")
            raise PipelineError(f"Line check failed, the report is not complete (plan 9.4.4): {failed}. "
                                f"Do not use {path.name}.")
    finally:
        if tmp is not None:
            tmp.cleanup()
    corr_path = corrections_path(out, model, sap_material_for_name(sap.header, opts.configured_material))
    _family_view(corr, Path(opts.family_folder) if opts.family_folder else corr_path.parent, model,
                 model_context.get("family", ""), say)
    say(f"Writing {corr_path.name} ...")
    try:
        corrections.write_workbook(corr, corr_path)
    except PermissionError as e:
        raise PipelineError(f"Can't write {corr_path}. Is it open in Excel? Close it and try again.") from e
    say(corr.sentence)
    say("Done.")
    return RunResult(path=path if both else corr_path, run=result, corrections_path=corr_path,
                     details_path=path if both else None, corrections=corr)


def _side_output(opts, result, macola, sap, model: str, say) -> RunResult:
    """jacob 2026-12-14: the simple Side by side workbook only. The details are still written to a temporary
    folder for the line check (plan 9.4.4), then deleted; the simple table has its own every-line check."""
    import tempfile

    out = output_path(opts.out, model, sap.header, opts.configured_material, say)
    with tempfile.TemporaryDirectory(prefix="bomcompare_") as tmp:
        say("Writing the details for the line check ...")
        details = write_check_workbook(result, Path(tmp) / out.name)  # only the sheets the check reads
        say("Checking that every line is in the report ...")
        check = check_workbook_lines(details, macola, sap)
        if not check.ok:
            failed = "; ".join(f"{c}: {d}" for c, r, d in check.checks if r == "FAIL")
            raise PipelineError(f"Line check failed, the report is not complete (plan 9.4.4): {failed}.")
    say("Building the Side by side ...")
    try:
        table = simple.build(result, macola, sap)
    except simple.SimpleCheckError as e:
        raise PipelineError(f"Side by side check failed, a line is missing or listed twice: {e}") from e
    keep = ("Macola", "SAP", "As-of", "Previous report", "Tool version")
    info = [(k, v) for k, v in result.run_info if str(k).startswith(keep) and k != "Tool version"]
    s = result.summary or {}
    say(f"Writing {out.name} ...")
    try:
        simple.write_workbook(table, out, model=s.get("model", model), sap_material=s.get("sap_material", ""),
                              info=info, validated=result.validated)
    except PermissionError as e:
        raise PipelineError(f"Can't write {out}. Is it open in Excel? Close it and try again.") from e
    n = simple.counts(table)
    say(f"{n[simple.DIFFERENT]} Different, {n[simple.CHECK]} Check, {n[simple.EXPLAINED]} Explained, "
        f"{n[simple.SAME]} Match.")
    say("Done.")
    return RunResult(path=out, run=result, side_path=out, counts=n)


def _family_view(corr, folder: Path, model: str, family_name: str, say) -> None:
    """Family findings (items k, q): this model's findings that other models' Corrections workbooks share."""
    from . import family
    say("Looking for other models of the family ...")
    others = family.read_runs(folder, exclude_model=model)
    if not others:
        say("No other models' Corrections workbooks found: no Family findings sheet.")
        return
    corr.family_rows = family.build(corr, model, family_name, others)
    fams = sorted({o.family for o in others if o.family})
    corr.family_note = (f"Read {len(others)} other model(s) from {folder}: "
                        + (", ".join(sorted(f"{o.model} ({o.family or 'family?'}, {o.run_date})" for o in others))
                           or "none") + (f". Families: {', '.join(fams)}." if fams else ".")
                        + f" This model: {model} (family {family_name or 'not known'}).")


def corrections_path(out: Path, model: str, material: str = "") -> Path:
    """<model>_<SAP material>_CORRECTIONS_<date>.xlsx next to the Details workbook; a time is added if that name is taken."""
    path = out.parent / corrections.file_name(model, material=material)
    if path.exists():
        path = path.with_name(f"{path.stem}_{_dt.datetime.now().strftime('%H%M%S')}.xlsx")
    return path


# ---------------------------------------------------------------- inputs

def _model_list_entry(given, model: str, sap):
    """(model_list.Entry or None, Run info rows). Never stops the run: the list is optional."""
    from . import model_list

    try:
        ml = model_list.load(given)
    except Exception as e:  # noqa: BLE001 - shown on Run info
        if given:
            raise PipelineError(f"Can't read the model list {Path(given).name}: {e}") from e
        return None, [("WARNING", f"Model list not read: {e}")]
    if ml is None:
        return None, [("Model list", "none found (optional)")]
    material = _strip0(sap.header.get("material", "") or sap.header.get("file_material", ""))
    entry = ml.find(model) if model else ml.find_material(material)
    info = [("Model list", f"{ml.path.name}, {len(ml.entries)} models")]
    info += [("WARNING", f"Model list: {p}") for p in ml.problems]
    if entry is None:
        info.append(("SAP material from the model list", f"{model or material or 'this model'} is not on the list"))
        return None, info
    how = f"{entry.material or 'none yet (#N/A)'}" + (f" ({entry.type_text})" if entry.type_text else "")
    info.append(("SAP material from the model list", f"{entry.model} -> {how}"))
    if entry.type_text:
        info.append(("SAP material type", entry.type_text))
    info.append(("Family (rtg_no)", entry.family or "not on the schedule"))
    if material and entry.material and material != entry.material:
        info.append(("WARNING", f"The SAP export is for material {material}, but the model list gives "
                                f"{entry.material} for {entry.model}."))
    return entry, info


def _strip0(text) -> str:
    from .normalize import normalize_part
    return normalize_part(str(text or ""), strip_leading_zeros=True) if text else ""


def sap_export_date(sap, path: Path) -> str:
    """When the SAP data was pulled: the CS12 explosion date, else a date in the file name
    (BOM_6010_100034797_20261204.xlsx), else the date the file was saved ("file saved")."""
    d = getattr(sap, "explosion_date", None) or cs12_loader.date_from_name(Path(path).name)
    if d:
        return d.strftime("%Y-%m-%d")
    saved = raw_sheets.file_date(path)
    return f"{saved[:10]} (file saved)" if saved != "unknown" else "unknown"


def load_sap_any(path: Path, order_qty: float | None = None):
    """SAP input of either kind: a CS12 explosion (found by its 'Explosion level' header) or a
    production-order export (RawData sheet)."""
    if is_cs12_file(path):
        try:
            return load_cs12_file(path)
        except ValueError as e:
            raise PipelineError(f"Can't read the CS12 export {path.name}: {e}") from e
    return load_sap_file(path, order_qty=order_qty)


# ---------------------------------------------------------------- two-date CS12 comparison

@dataclass
class TwoDateOptions:
    before_file: Path | str  # CS12 export, earlier explosion date (order is fixed by the dates when known)
    after_file: Path | str  # CS12 export of the same material, later date (or after a correction)
    before_date: _dt.date | str | None = None  # explosion dates; None = a date in the file name
    after_date: _dt.date | str | None = None
    configurable_material: str = ""
    configured_material: str = ""
    out: Path | str | None = None  # .xlsx or folder; None = output\SAP_<material>_CS12_<date>-vs-<date>_<time>.xlsx
    progress: Callable[[str], None] | None = None


def run_two_dates(opts: TwoDateOptions):
    """Compare two CS12 exports of one material. Returns (workbook path, cs12_compare.DateComparison)."""
    from .change_report import write_change_workbook

    say = opts.progress or (lambda _msg: None)
    files = [_existing(opts.before_file, "earlier CS12 export"), _existing(opts.after_file, "later CS12 export")]
    boms = []
    for f, d in zip(files, (opts.before_date, opts.after_date)):
        if not is_cs12_file(f):
            raise PipelineError(f"{f.name} is not a CS12 export (no 'Explosion level' column header found).")
        say(f"Reading {f.name} ...")
        try:
            boms.append(load_cs12_file(f, as_of=parse_date(d) if d else None))
        except ValueError as e:
            raise PipelineError(f"Can't read the CS12 export {f.name}: {e}") from e
    say("Comparing the two explosions ...")
    try:
        cmp = cs12_compare.compare_dates(boms[0], boms[1], opts.configurable_material, opts.configured_material)
    except AssertionError as e:
        raise PipelineError(f"Line check failed, the comparison is not complete: {e}") from e
    material = cmp.after.material or cmp.before.material
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M")
    d1, d2 = (_safe(cmp.before.header.get("explosion_date", "").replace("/", "")) or "before",
              _safe(cmp.after.header.get("explosion_date", "").replace("/", "")) or "after")
    name = f"SAP_{_safe(material) or 'material'}_CS12_{d1}-vs-{d2}_{stamp}.xlsx"
    out = opts.out
    if out is None:
        out = DEFAULT_OUTPUT_DIR / name
    else:
        out = Path(out)
        if out.suffix.lower() != ".xlsx":
            out = out / name
    say(f"Writing {out.name} ...")
    try:
        path = write_change_workbook(cmp, out, run_info=[("Files", f"{files[0].name}; {files[1].name}")])
    except PermissionError as e:
        raise PipelineError(f"Can't write {out}. Is it open in Excel? Close it and try again.") from e
    say("Done.")
    return path, cmp


def _raw_tabs(macola, sap, opts: RunOptions, extra_info: list, as_of) -> list:
    """The raw source tabs: Macola query result, SAP sheet read, SAP RawHeader (when present)."""
    tabs = []
    frame = getattr(macola, "raw_frame", None)
    if frame is not None:
        info = dict(extra_info)
        run_at = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        as_of_text = as_of.strftime("%Y-%m-%d") if hasattr(as_of, "strftime") else (str(as_of) if as_of else "today")
        model = getattr(macola, "model", "") or opts.live_model or opts.model
        if opts.live_model:
            source = (f"Source: live read-only SQL, server {info.get('Macola server', '?')}, "
                      f"database {info.get('Macola database', '?')}")
        else:
            source = f"Source: saved Macola query result {Path(opts.macola_file).name}"
        raw = raw_sheets.from_frame(frame, raw_sheets.MACOLA_RAW)
        raw.notes = [
            f"{source}, model {model}, as-of {as_of_text}, run {run_at}. Every row the query returned "
            "(inactive and obsolete lines included), its columns and names, values exactly as returned.",
            f"{raw.row_count} rows. Line number on the other sheets = row on this tab minus "
            f"{raw.first_data_row - 1}.",
        ]
        tabs.append(raw)
    for raw in (getattr(sap, "raw_sheet", None), getattr(sap, "raw_header_sheet", None)):
        if raw is not None:
            tabs.append(raw)
    return tabs


def read_table(path: Path) -> pd.DataFrame:
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path, dtype=str, keep_default_na=False)
    return pd.read_excel(path, dtype=str, keep_default_na=False)


def read_previous_sheets(path: Path) -> dict:
    """The user-edited sheets of an earlier report (and Run info, for its Model equivalences), as text frames.
    Missing sheets are skipped."""
    try:
        return read_report_sheets(path, (UNIT_MAP, CROSSREF, OVERRIDES, RUN_INFO, PART_TYPES, ABBREVIATIONS,
                                         US_SPECIFIC, REJECTED, PARTS, FINDINGS_SHEET),
                                  as_text=True)
    except Exception as e:  # noqa: BLE001 - shown to the user
        raise PipelineError(f"Can't read the previous report {path.name}: {e}") from e


def parse_date(value) -> _dt.date:
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y%m%d"):
        try:
            return _dt.datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    raise PipelineError(f"As-of date '{text}' not understood. Use YYYY-MM-DD, e.g. 2026-12-03.")


NO_ZMAV = "NOZMAV"


def sap_material_for_name(sap_header: dict, fallback: str = "") -> str:
    """The SAP variant (ZMAV) material shown in Run info; empty when it can't be determined."""
    return (sap_header.get("file_material", "") or sap_header.get("material", "") or fallback or "").strip()


def output_name(model: str, material: str, now=None) -> str:
    """BOM_compare_<Macola model>_<SAP material>_<date>_<time>.xlsx (jacob 2026-12-18); NOZMAV when unknown."""
    stamp = (now or _dt.datetime.now()).strftime("%Y%m%d_%H%M%S")
    return f"BOM_compare_{_safe(model) or 'NOMODEL'}_{_safe(material) or NO_ZMAV}_{stamp}.xlsx"


def output_path(out, model: str, sap_header: dict, fallback_material: str = "", say=None) -> Path:
    material = sap_material_for_name(sap_header, fallback_material)
    if not material and say:
        say(f"WARNING: the SAP material (ZMAV) could not be determined; the file name uses {NO_ZMAV}.")
    name = output_name(model, material)
    if out is None:
        return DEFAULT_OUTPUT_DIR / name
    out = Path(out)
    if out.suffix.lower() == ".xlsx":
        return out  # a file name given on purpose is kept as given
    return out / name  # a folder


def _safe(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", str(text or "")).strip("-")


def _existing(path, what: str) -> Path:
    if not path:
        raise PipelineError(f"No {what} given.")
    p = Path(path)
    if not p.is_file():
        raise PipelineError(f"{what[0].upper() + what[1:]} not found: {p}")
    return p


def _call(func, *args, **kwargs):
    """Call func with only the keyword arguments it accepts (other packages add options later)."""
    params = inspect.signature(func).parameters
    if not any(p.kind is p.VAR_KEYWORD for p in params.values()):
        kwargs = {k: v for k, v in kwargs.items() if k in params}
    return func(*args, **kwargs)


def _optional(module: str):
    try:
        return importlib.import_module(f"{__package__}.{module}")
    except ModuleNotFoundError as e:
        if e.name and e.name.endswith(module):
            return None
        raise


def _load_live(model: str, as_of):
    sql = _optional("macola_sql")
    if sql is None or not hasattr(sql, "load_model"):
        raise PipelineError("Live Macola access is not in this build. Save the Macola query result "
                            "as .csv or .xlsx and use it as the Macola file instead.")
    if not hasattr(sql, "read_config"):
        return sql.load_model(model, as_of), []
    cfg = sql.read_config()
    bom = sql.load_model(model, as_of, cfg=cfg)
    return bom, sql.settings_lines(cfg)


def search_models(prefix: str) -> list:
    """Macola models starting with prefix: [(number, description)]. Live, read-only."""
    sql = _optional("macola_sql")
    if sql is None or not hasattr(sql, "search_models"):
        raise PipelineError("Live Macola model search is not in this build.")
    return sql.search_models(prefix)


# ---------------------------------------------------------------- Layer 2 (Package B), optional

@dataclass
class Layer2Out:
    part_matches: pd.DataFrame | None = None
    group_map: pd.DataFrame | None = None
    anomalies: list | None = None
    unit_changes: dict | None = None
    crossref: pd.DataFrame | None = None
    overrides: pd.DataFrame | None = None
    notes: list | None = None
    other_model: list | None = None


def _has_rows(obj, attr: str) -> bool:
    frame = getattr(obj, attr, None)
    return frame is not None and not frame.empty


def _layer2(macola, sap, previous_report, unit_map, equivalences=(), vocab=None, rejected=None) -> Layer2Out:
    """Layer 2 when built in (overrides -> part matching -> group map -> anomalies); empty otherwise."""
    ov_mod, matching, groups = _optional("overrides"), _optional("matching"), _optional("groups")
    out = Layer2Out(notes=[])
    ov = None
    if ov_mod is not None:
        ov = ov_mod.read_previous(previous_report) if previous_report else ov_mod.Overrides()
        for problem in getattr(ov, "problems", []) if previous_report else []:
            out.notes.append(("WARNING", f"Previous report: {problem}"))
        if hasattr(ov_mod, "apply_phantom_overrides"):
            macola.lines = ov_mod.apply_phantom_overrides(macola.lines, ov)
            sap.lines = ov_mod.apply_phantom_overrides(sap.lines, ov)
        out.overrides = ov.phantom
    # Lines under phantoms of other models on the order (order issue) are not matched either
    out.other_model = detect_other_model(macola, sap, equivalences, vocab)
    other_ids = order_issues.other_model_line_ids(out.other_model)
    sap_l2 = sap.lines[~sap.lines["line_id"].astype(int).isin(other_ids)]
    if matching is None or groups is None:
        return out
    if hasattr(matching, "run_layer2"):
        res = _call(matching.run_layer2, macola.lines, sap_l2,
                    crossref=ov if _has_rows(ov, "crossref") else None, unit_map=unit_map, sap_all_lines=sap.lines,
                    vocab=vocab, rejected=rejected)
        out.part_matches, out.group_map = res.parts, res.groups
        layer2_findings = list(getattr(res, "findings", None) or [])
    else:
        layer2_findings = []
        out.part_matches = matching.match_parts(macola.lines, sap_l2)
        out.group_map = groups.match_groups(macola.lines, sap_l2, out.part_matches)
    if hasattr(groups, "group_anomalies"):
        out.anomalies = _call(groups.group_anomalies, macola.lines, sap_l2, unit_map, sap_all_lines=sap.lines)
    out.anomalies = list(out.anomalies or []) + layer2_findings
    if hasattr(groups, "unit_change_lines"):
        out.unit_changes = {(lines["source"].iloc[0], int(lid)): detail
                            for lines in (macola.lines, sap_l2) if not lines.empty
                            for lid, detail in groups.unit_change_lines(lines, unit_map).items()}
    if out.other_model and hasattr(groups, "other_model_group_matches"):
        # jacob 2026-12-03: other-model phantoms stay out of the comparison, but their contents are
        # still matched against this model's groups (a wrongly named housing phantom shows up here).
        # variant groups are this model's own (a different kind): not matched as another model's housing
        rows, found = groups.other_model_group_matches(macola.lines, sap.lines,
                                                       [p for p in out.other_model
                                                        if p.kind != order_issues.KIND_VARIANT],
                                                       out.part_matches, unit_map)
        if rows:
            out.group_map = pd.concat([pd.DataFrame(rows, columns=out.group_map.columns), out.group_map],
                                      ignore_index=True)
            out.anomalies = list(out.anomalies or []) + found
    if ov_mod is not None and hasattr(ov_mod, "crossref_for_report"):
        out.crossref = ov_mod.crossref_for_report(ov, out.part_matches)
    out.notes.append(("Layer 2", "Group matching and part matching ran."))
    return out
