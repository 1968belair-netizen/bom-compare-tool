"""One call that runs a whole comparison: used by the command line and the Windows form.

    from bom_compare.pipeline import RunOptions, run
    out_path = run(RunOptions(sap_file="local/export.xlsx", live_model="4HTE-15-2NU-0K"))

Steps: load Macola (live read-only SQL or a saved query result) -> load the SAP
export -> read the previous report's editable sheets (Unit map, Cross-reference,
Overrides) -> Layer 1 + Layer 2 (when built) -> no-silent-drops check -> Excel.
No subprocess is used anywhere.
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

from .macola_loader import load_macola_frame
from .report import CROSSREF, OVERRIDES, UNIT_MAP, ComparisonRun, run_comparison, write_workbook
from .sap_loader import load_sap_file
from .units import DEFAULT_TOLERANCE, UnitMap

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
    order_qty: float = 1.0
    tolerance: float = DEFAULT_TOLERANCE
    out: Path | str | None = None  # .xlsx file or a folder; None = output\<model>_vs_SAP_<material>_<time>.xlsx
    model: str = ""  # Macola model label when reading a saved file (default: from the SAP file name)
    validated_by: str = ""  # name + date once the plan 9.4 gate is signed off; blank = NOT VALIDATED
    progress: Callable[[str], None] | None = None  # e.g. the form's status line


@dataclass
class RunResult:
    path: Path
    run: ComparisonRun


def run(opts: RunOptions) -> Path:
    """Run one comparison and write the workbook. Returns the workbook path."""
    return run_full(opts).path


def run_full(opts: RunOptions) -> RunResult:
    say = opts.progress or (lambda _msg: None)
    as_of = parse_date(opts.as_of) if opts.as_of else None

    sap_file = _existing(opts.sap_file, "SAP export")
    if bool(opts.macola_file) == bool(opts.live_model):
        raise PipelineError("Give either a Macola file or a live Macola model, not both and not neither.")

    say("Reading the SAP export ...")
    sap = load_sap_file(sap_file, order_qty=opts.order_qty)
    model = opts.live_model or opts.model or sap.header.get("file_model", "")

    say("Reading Macola ...")
    extra_info = []
    if opts.live_model:
        macola = _load_live(opts.live_model, as_of)
        extra_info.append(("Macola source", f"Live read-only SQL, model {opts.live_model}"))
    else:
        mac_file = _existing(opts.macola_file, "Macola file")
        macola = _call(load_macola_frame, read_table(mac_file), model=model, as_of=as_of)
        if not getattr(macola, "model", ""):
            macola.model = model
        extra_info.append(("Macola source", f"Saved query result: {mac_file.name}"))
        if as_of and "as_of" not in inspect.signature(load_macola_frame).parameters:
            macola.warnings.append("As-of date given, but this build's Macola file loader can't filter by date.")
    extra_info.append(("SAP file", sap_file.name))
    as_of = as_of or getattr(macola, "as_of", None)

    unit_map = UnitMap(tolerance=opts.tolerance)
    previous_sheets: dict = {}
    previous_obj = None
    if opts.previous_report:
        prev = _existing(opts.previous_report, "previous report")
        say("Reading the previous report ...")
        previous_sheets = read_previous_sheets(prev)
        if UNIT_MAP in previous_sheets:
            unit_map = UnitMap.from_frame(previous_sheets[UNIT_MAP], tolerance=opts.tolerance)
        previous_obj = _layer2_read_previous(prev)
        extra_info.append(("Previous report", prev.name))

    say("Comparing ...")
    part_matches, group_map, layer2_notes = _layer2(macola, sap, previous_obj, unit_map)
    extra_info += layer2_notes
    result = run_comparison(
        macola, sap, unit_map, as_of=as_of, part_matches=part_matches, group_map=group_map,
        previous_sheets=previous_sheets, extra_info=extra_info, validated_by=opts.validated_by,
        layer2_built=group_map is not None,
    )

    out = output_path(opts.out, model, sap.header)
    say(f"Writing {out.name} ...")
    try:
        path = write_workbook(result, out)
    except PermissionError as e:
        raise PipelineError(f"Can't write {out}. Is it open in Excel? Close it and try again.") from e
    say("Done.")
    return RunResult(path=path, run=result)


# ---------------------------------------------------------------- inputs

def read_table(path: Path) -> pd.DataFrame:
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path, dtype=str, keep_default_na=False)
    return pd.read_excel(path, dtype=str, keep_default_na=False)


def read_previous_sheets(path: Path) -> dict:
    """The user-edited sheets of an earlier report, as text frames (missing sheets are skipped)."""
    try:
        sheets = pd.read_excel(path, sheet_name=None, dtype=str, keep_default_na=False)
    except Exception as e:  # noqa: BLE001 - shown to the user
        raise PipelineError(f"Can't read the previous report {path.name}: {e}") from e
    return {name: frame for name, frame in sheets.items() if name in (UNIT_MAP, CROSSREF, OVERRIDES)}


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


def output_path(out, model: str, sap_header: dict) -> Path:
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M")
    material = sap_header.get("file_material", "") or ""
    name = "_".join(x for x in (_safe(model) or "BOM", "vs_SAP", _safe(material), stamp) if x) + ".xlsx"
    if out is None:
        return DEFAULT_OUTPUT_DIR / name
    out = Path(out)
    if out.suffix.lower() == ".xlsx":
        return out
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
    return sql.load_model(model, as_of)


def search_models(prefix: str) -> list:
    """Macola models starting with prefix: [(number, description)]. Live, read-only."""
    sql = _optional("macola_sql")
    if sql is None or not hasattr(sql, "search_models"):
        raise PipelineError("Live Macola model search is not in this build.")
    return sql.search_models(prefix)


# ---------------------------------------------------------------- Layer 2 (Package B), optional

def _layer2_read_previous(path: Path):
    ov = _optional("overrides")
    if ov is None or not hasattr(ov, "read_previous"):
        return None
    return ov.read_previous(path)


def _layer2(macola, sap, previous, unit_map):
    """Part matching and group matching when Layer 2 is built in; (None, None, notes) otherwise."""
    matching, groups = _optional("matching"), _optional("groups")
    if matching is None or groups is None:
        return None, None, []
    kw = dict(macola_lines=macola.lines, sap_lines=sap.lines, overrides=previous, previous=previous,
              unit_map=unit_map, macola=macola, sap=sap)
    part_matches = _call_named(matching.match_parts, kw, (macola.lines, sap.lines))
    group_map = _call_named(groups.match_groups, dict(kw, part_matches=part_matches),
                            (macola.lines, sap.lines, part_matches))
    return part_matches, group_map, [("Layer 2", "Group matching and part matching ran.")]


def _call_named(func, available: dict, positional: tuple):
    params = list(inspect.signature(func).parameters.values())
    if all(p.name in available or p.default is not p.empty for p in params
           if p.kind in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY)):
        return func(**{p.name: available[p.name] for p in params if p.name in available})
    return func(*positional)
