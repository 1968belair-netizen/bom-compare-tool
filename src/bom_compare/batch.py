"""Bulk mode: point the tool at a folder of SAP production-order exports (jacob 2026-12-21).

Files are named `<ZMAV>_<Macola model>.xlsx`, e.g. `100034639_2CES-3-2DU-0D.xlsx`. For every export the tool
finds the Macola model, runs the usual Side by side comparison against live Macola (one connection for the
whole batch) and writes one workbook per pair, plus one `Batch summary` workbook with a row per file.

Matching (the SAP export is the independent truth, nothing from the migration is trusted by default):
1. ZMAV = the Material in the export's own RawHeader when it has one; the typed file name is only a cross-check
   (a mismatch is flagged and the export wins).
2. Model = the model in the file name when Macola has a BOM for it ("file name").
3. Otherwise the model list (Tabelle1: Material -> Macola model, optional) gives the model for that ZMAV
   ("mapping"). The schedule sheet's "Use -0DH model" lines are only shown as a note, never swapped in.
4. Otherwise the file is listed as "Not matched" and the batch carries on. One file failing never stops the rest.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .normalize import normalize_part, to_text

NAME_PATTERN = re.compile(r"^(?P<zmav>\d{6,18})[_ ]+(?P<model>.+?)\s*(\(\d+\))?$")

DONE, NOT_MATCHED, SKIPPED, ERROR = "Done", "Not matched", "Skipped", "Error"
NOT_RUN = "Not run"  # the batch was stopped (Stop button) or Macola dropped before this file


class MacolaLookupError(Exception):
    """Macola could not answer (connection lost, timeout, query error). Different from 'the model has no
    lines', which is a normal answer: after this the batch stops, and no file falls back to another model."""
NO_FILE = "No file in folder"
BY_NAME, BY_MAPPING, NONE = "file name", "mapping", "not matched"


@dataclass
class BatchOptions:
    folder: Path | str
    out: Path | str | None = None  # output folder; a "Batch <time>" folder is made inside it
    as_of: _dt.date | str | None = None
    model_list: Path | str | None = None
    tolerance: float | None = None
    progress: Callable[[str], None] | None = None
    macola_loader: Callable | None = None  # (model, as_of) -> (MacolaBom, info rows); None = one live connection
    only: list | None = None  # pasted list of ZMAVs / Macola models; None or empty = the whole folder
    should_stop: Callable[[], bool] | None = None  # Stop button: checked between files; the current file finishes


@dataclass
class BatchRow:
    file: str
    status: str = ""
    zmav_name: str = ""
    zmav_export: str = ""
    model: str = ""
    how: str = ""
    counts: dict = field(default_factory=dict)
    output: Path | None = None
    notes: list = field(default_factory=list)

    @property
    def zmav(self) -> str:
        return self.zmav_export or self.zmav_name


@dataclass
class BatchResult:
    rows: list
    summary_path: Path
    out_folder: Path

    def count(self, status: str) -> int:
        return sum(1 for r in self.rows if r.status == status)


def parse_name(path) -> tuple[str, str]:
    """(ZMAV without leading zeros, Macola model) from `<ZMAV>_<model>.xlsx`; "" for a part that isn't there."""
    m = NAME_PATTERN.match(Path(path).stem.strip())
    if not m:
        return "", ""
    return normalize_part(m.group("zmav"), strip_leading_zeros=True), m.group("model").strip().upper()


def entry_key(text) -> str:
    """Key for a pasted list entry, a file's model or a ZMAV: trimmed, upper case, no spaces or dashes.
    Dots stay and a K suffix is NOT stripped (2DME-5-4SU-0K and 2DME-5-4SU-00 are different models).
    An all-digit entry is a ZMAV: leading zeros go (000000000100034662 = 100034662)."""
    key = re.sub(r"[\s\-\u2010-\u2015]+", "", str(text or "")).upper()
    return key.lstrip("0") if key.isdigit() else key


def parse_only(text) -> list[str]:
    """One entry per line (or a list), pasted from an Excel column. Blank lines and duplicates are ignored;
    a tab or a trailing cell after the first is dropped. Returns the trimmed entries in the order given."""
    lines = text.splitlines() if isinstance(text, str) else [str(t) for t in (text or [])]
    out, seen = [], set()
    for line in lines:
        entry = line.split("\t")[0].strip().strip('"').strip()
        key = entry_key(entry)
        if key and key not in seen:
            seen.add(key)
            out.append(entry)
    return out


def _file_keys(f: Path, mlist) -> set[str]:
    """Keys that a list entry can match without opening the file: ZMAV and model from the file name, and the
    fallback-mapping model for that ZMAV."""
    zmav, model = parse_name(f)
    keys = set()
    if zmav:
        keys.add(entry_key(zmav))
        entry = mlist.find_material(zmav) if mlist else None
        if entry and entry.model:
            keys.add(entry_key(entry.model))
    if model:
        keys.add(entry_key(model))
    return keys


def filter_exports(files, only, mlist, say=None):
    """Keep only the files that a list entry matches. Returns (kept files, entries with no file)."""
    wanted = {entry_key(e): e for e in only}
    hit: set[str] = set()
    kept = []
    for f, skip in files:
        keys = _file_keys(f, mlist)
        if not keys and not skip:  # unparseable name: the ZMAV is in the export's own header
            try:
                from .pipeline import load_sap_any
                mat = (load_sap_any(f).header.get("material") or "")
                keys = {entry_key(mat)} if mat else set()
                if keys and mlist:
                    entry = mlist.find_material(mat)
                    if entry and entry.model:
                        keys.add(entry_key(entry.model))
            except Exception:  # noqa: BLE001 - a file we can't read can't be on the list
                keys = set()
        match = keys & wanted.keys()
        if match:
            hit |= match
            kept.append((f, skip))
    return kept, [e for k, e in wanted.items() if k not in hit]


def list_exports(folder: Path) -> list[tuple[Path, str]]:
    """[(file, reason it is skipped or "")], every .xlsx/.xlsm in the folder (not Excel's ~$ lock files)."""
    from openpyxl import load_workbook
    out = []
    for f in sorted(Path(folder).iterdir(), key=lambda p: p.name.lower()):
        if not f.is_file() or f.name.startswith("~$") or f.suffix.lower() not in (".xlsx", ".xlsm"):
            continue
        try:
            wb = load_workbook(f, read_only=True)
            try:
                names = list(wb.sheetnames)
            finally:
                wb.close()
        except Exception as e:  # noqa: BLE001 - shown in the summary
            out.append((f, f"can't be opened as an Excel file ({type(e).__name__})"))
            continue
        out.append((f, "" if "RawData" in names else
                    "not a production-order list (no RawData sheet); sheets: " + ", ".join(names[:5])))
    return out


def schedule_replacements(path) -> dict:
    """Schedule sheet lines like 'Use -0DH model': {old model upper: (text, replacement model)}. Notes only."""
    from openpyxl import load_workbook
    out: dict = {}
    if not path:
        return out
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception:  # noqa: BLE001
        return out
    try:
        if "Sheet1" not in wb.sheetnames:
            return out
        rows = list(wb["Sheet1"].iter_rows(values_only=True))
    finally:
        wb.close()
    for r in rows[1:]:
        if len(r) < 4 or not to_text(r[0]) or not to_text(r[1]).lower().startswith("use"):
            continue
        out[to_text(r[0]).upper()] = (to_text(r[1]), to_text(r[3]).upper())
    return out


def _live_loader():
    from . import macola_sql
    cfg = macola_sql.read_config()
    conn = macola_sql.connect(cfg)

    def load(model, as_of):
        return macola_sql.load_model(model, as_of, connection=conn, cfg=cfg), macola_sql.settings_lines(cfg)

    return load, conn


def run_batch(opts: BatchOptions) -> BatchResult:
    from . import model_list as ml_mod
    from . import pipeline
    from .pipeline import PipelineError, RunOptions, load_sap_any, parse_date, run_full

    say = opts.progress or (lambda _m: None)
    folder = Path(opts.folder)
    if not folder.is_dir():
        raise PipelineError(f"Folder not found: {folder}")
    as_of = parse_date(opts.as_of) if opts.as_of else None
    try:
        mlist = ml_mod.load(opts.model_list)
    except Exception as e:  # noqa: BLE001
        raise PipelineError(f"Can't read the model list: {e}") from e
    replacements = schedule_replacements(mlist.path if mlist else None)
    files = list_exports(folder)
    if not files:
        raise PipelineError(f"No Excel files in {folder}.")
    only = parse_only(opts.only) if opts.only else []
    missing: list = []
    if only:
        say(f"Limited to {len(only)} items from the pasted list")
        files, missing = filter_exports(files, only, mlist)

    conn = None
    loader = opts.macola_loader
    if loader is None and files:
        try:
            loader, conn = _live_loader()
        except Exception as e:  # noqa: BLE001
            from . import macola_sql
            raise PipelineError(f"Can't connect to Macola: {macola_sql.plain_reason(e)}") from e

    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M")
    base = Path(opts.out) if opts.out else Path("output")
    out_folder = base / f"Batch {_dt.datetime.now():%Y%m%d-%H%M%S}"
    out_folder.mkdir(parents=True, exist_ok=True)
    rows: list[BatchRow] = []
    for entry in missing:
        r = BatchRow(file="(no file)", status=NO_FILE)
        if entry_key(entry).isdigit():
            r.zmav_name = entry_key(entry)
        else:
            r.model = entry.upper()
        r.notes.append(f"Nothing in the folder matches '{entry}'; pull this export from SAP")
        rows.append(r)
    cache: dict = {}

    def macola_for(model: str):
        key = model.upper()
        if key not in cache:
            try:
                bom, info = loader(model, as_of)
            except Exception as e:  # noqa: BLE001 - never cached, never a reason to try another model
                from . import macola_sql
                raise MacolaLookupError(f"Macola lookup failed for {model}: {macola_sql.plain_reason(e)}") from e
            cache[key] = (bom, info, "" if len(bom.lines) else "Macola has no BOM lines for this model")
        return cache[key]

    halt = ""  # why the batch ended early; every file not reached becomes a "Not run" row
    try:
        for n, (f, skip) in enumerate(files, start=1):
            if halt:
                r = BatchRow(file=f.name, status=NOT_RUN)
                r.zmav_name = parse_name(f)[0]
                r.notes.append(halt)
                rows.append(r)
                continue
            if opts.should_stop is not None and opts.should_stop():
                halt = "Stopped by the Stop button before this file was compared"
                say(halt)
                r = BatchRow(file=f.name, status=NOT_RUN)
                r.zmav_name = parse_name(f)[0]
                r.notes.append(halt)
                rows.append(r)
                continue
            row = BatchRow(file=f.name)
            rows.append(row)
            say(f"[{n}/{len(files)}] {f.name}")
            try:
                _one(row, f, skip, mlist, replacements, macola_for, out_folder, stamp, as_of, opts, say,
                     RunOptions, load_sap_any, run_full, pipeline)
            except MacolaLookupError as e:  # Macola is not answering: stop instead of mislabelling the rest
                row.status = ERROR
                row.notes.append(_short(e))
                halt = f"Not run: the batch stopped because Macola did not answer ({_short(e)}). Run it again."
                say(f"  Error: {_short(e)}")
                say("Stopping the batch: Macola is not answering. Finished files are kept.")
            except Exception as e:  # noqa: BLE001 - one file never stops the batch
                row.status = ERROR
                row.notes.append(_short(e))
                say(f"  Error: {_short(e)}")
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
    summary = out_folder / f"Batch_summary_{stamp}.xlsx"
    write_summary(rows, summary, folder=folder, as_of=as_of, model_list=mlist.path if mlist else None,
                  only=len(only))
    res = BatchResult(rows=rows, summary_path=summary, out_folder=out_folder)
    extra = f", {res.count(NO_FILE)} on the list with no file" if only else ""
    if res.count(NOT_RUN):
        extra += f", {res.count(NOT_RUN)} not run"
    say(f"Batch done: {res.count(DONE)} compared, {res.count(NOT_MATCHED)} not matched, "
        f"{res.count(SKIPPED)} skipped, {res.count(ERROR)} errors{extra}.")
    return res


def _short(e: BaseException) -> str:
    text = str(e).strip().splitlines()
    return (text[0] if text else type(e).__name__)[:300]


def _one(row, f, skip, mlist, replacements, macola_for, out_folder, stamp, as_of, opts, say,
         RunOptions, load_sap_any, run_full, pipeline) -> None:
    row.zmav_name, name_model = parse_name(f)
    if skip:
        row.status = SKIPPED
        row.notes.append(skip[0].upper() + skip[1:])
        return
    sap = load_sap_any(f)
    row.zmav_export = (sap.header.get("material") or "").lstrip("0")
    if row.zmav_export and row.zmav_name and row.zmav_export != row.zmav_name:
        row.notes.append(f"File name says ZMAV {row.zmav_name}, the export is for {row.zmav_export}; "
                         "the export is used")
    elif not row.zmav_export:
        row.notes.append("No material in the export's RawHeader; the ZMAV is from the file name")

    entry = mlist.find_material(row.zmav) if mlist and row.zmav else None
    mapped = entry.model if entry else ""
    model, how, bom = "", NONE, None
    if name_model:
        b, info, problem = macola_for(name_model)
        if not problem:
            model, how, bom = name_model, BY_NAME, (b, info)
            if mapped and mapped.upper() != name_model:
                row.notes.append(f"Model list has {mapped} for ZMAV {row.zmav}; the file name model is used")
        else:
            row.notes.append(f"File name model {name_model}: {problem}")
    else:
        row.notes.append("No model in the file name")
    if not model and mapped:
        b, info, problem = macola_for(mapped)
        if not problem:
            model, how, bom = mapped, BY_MAPPING, (b, info)
        else:
            row.notes.append(f"Model list model {mapped}: {problem}")
    elif not model and mlist and row.zmav:
        row.notes.append(f"ZMAV {row.zmav} is not on the model list")
    row.model, row.how = model, how
    if name_model and name_model.upper() in replacements:
        text, repl = replacements[name_model.upper()]
        row.notes.append(f"Schedule list: {text} ({repl}); not used automatically")
    if not model:
        row.status = NOT_MATCHED
        return
    out = out_folder / pipeline.output_name(model, row.zmav)  # BOM_compare_<model>_<ZMAV>_<date>_<time>.xlsx
    base, n = out, 2
    while out.exists():  # two files for the same pair: keep both
        out = base.with_name(f"{base.stem}_{n}.xlsx")
        n += 1
    kwargs = {"tolerance": opts.tolerance} if opts.tolerance else {}
    result = run_full(RunOptions(
        sap_file=f, live_model=model, as_of=as_of, out=out, output="side", model_list=opts.model_list,
        progress=None, macola_loader=lambda _m, _a, _b=bom: _b, **kwargs))
    row.status, row.output, row.counts = DONE, result.side_path, result.counts or {}


# ---------------------------------------------------------------- Batch summary workbook

COLUMNS = ["File", "Status", "ZMAV", "Macola model", "How matched", "Different", "Check", "Explained", "Match",
           "Result workbook", "Notes / error"]
FILLS = {NOT_RUN: "BDD7EE", NO_FILE: "FFD966", DONE: "C6E0B4", NOT_MATCHED: "FFB347", SKIPPED: "D9D9D9", ERROR: "FF6F6F"}


def write_summary(rows, path: Path, folder: Path, as_of, model_list, only: int = 0) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Batch summary"
    ws["A1"] = "BATCH SUMMARY: SAP production-order exports vs Macola"
    ws["A1"].font = Font(name="Tahoma", size=14, bold=True)
    done = sum(1 for r in rows if r.status == DONE)
    ws["A2"] = (f"Folder: {folder}   Macola as of: {as_of or _dt.date.today()}   Model list: "
                f"{Path(model_list).name if model_list else 'none'}   {len(rows) - sum(r.status == NO_FILE for r in rows)} files: {done} compared, "
                f"{sum(r.status == NOT_MATCHED for r in rows)} not matched, "
                f"{sum(r.status == SKIPPED for r in rows)} skipped, {sum(r.status == ERROR for r in rows)} errors"
                + (f", {sum(r.status == NOT_RUN for r in rows)} NOT RUN (stopped early, see Notes)"
                   if any(r.status == NOT_RUN for r in rows) else "")
                + (f"   Limited to {only} pasted items, {sum(r.status == NO_FILE for r in rows)} with no file"
                   if only else ""))
    ws["A2"].font = Font(name="Tahoma", size=10)
    for c, name in enumerate(COLUMNS, start=1):
        cell = ws.cell(row=4, column=c, value=name)
        cell.font = Font(name="Tahoma", size=11, bold=True)
        cell.fill = PatternFill("solid", fgColor="D9D9D9")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    # worst first: problems at the top, then the compared files with the most Different lines
    order = {NO_FILE: -1, NOT_MATCHED: 0, ERROR: 1, NOT_RUN: 1, DONE: 2, SKIPPED: 3}
    for i, r in enumerate(sorted(rows, key=lambda r: (order.get(r.status, 9), -(r.counts.get("Different", 0)),
                                                      r.file.lower())), start=5):
        vals = [r.file, r.status, r.zmav, r.model, r.how, r.counts.get("Different"), r.counts.get("Check"),
                r.counts.get("Explained"), r.counts.get("Match"), None, "; ".join(r.notes)]
        for c, v in enumerate(vals, start=1):
            cell = ws.cell(row=i, column=c, value=v)
            cell.font = Font(name="Tahoma", size=10)
            cell.alignment = Alignment(wrap_text=c == len(COLUMNS), vertical="top")
        ws.cell(row=i, column=2).fill = PatternFill("solid", fgColor=FILLS.get(r.status, "FFFFFF"))
        if r.output:
            link = ws.cell(row=i, column=10, value=Path(r.output).name)
            link.hyperlink = Path(r.output).name  # relative: the workbooks sit next to this one
            link.font = Font(name="Tahoma", size=10, color="0563C1", underline="single")
    widths = [38, 13, 12, 20, 13, 10, 8, 10, 8, 52, 80]
    for c, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(c)].width = w
    ws.freeze_panes = "A5"
    ws.auto_filter.ref = f"A4:{get_column_letter(len(COLUMNS))}{4 + len(rows)}"
    wb.save(path)
    return path
