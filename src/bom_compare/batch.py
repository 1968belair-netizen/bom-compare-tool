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


def output_name(zmav: str, model: str, stamp: str) -> str:
    safe = lambda t: re.sub(r"[^A-Za-z0-9._-]+", "-", str(t or "")).strip("-")  # noqa: E731
    return "_".join(x for x in (safe(zmav), safe(model) or "BOM", "vs_SAP", stamp) if x) + ".xlsx"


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

    conn = None
    loader = opts.macola_loader
    if loader is None:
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
    cache: dict = {}

    def macola_for(model: str):
        key = model.upper()
        if key not in cache:
            try:
                bom, info = loader(model, as_of)
                cache[key] = (bom, info, "" if len(bom.lines) else "Macola has no BOM lines for this model")
            except Exception as e:  # noqa: BLE001
                cache[key] = (None, [], f"Macola lookup failed: {e}")
        return cache[key]

    try:
        for n, (f, skip) in enumerate(files, start=1):
            row = BatchRow(file=f.name)
            rows.append(row)
            say(f"[{n}/{len(files)}] {f.name}")
            try:
                _one(row, f, skip, mlist, replacements, macola_for, out_folder, stamp, as_of, opts, say,
                     RunOptions, load_sap_any, run_full)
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
    write_summary(rows, summary, folder=folder, as_of=as_of, model_list=mlist.path if mlist else None)
    res = BatchResult(rows=rows, summary_path=summary, out_folder=out_folder)
    say(f"Batch done: {res.count(DONE)} compared, {res.count(NOT_MATCHED)} not matched, "
        f"{res.count(SKIPPED)} skipped, {res.count(ERROR)} errors.")
    return res


def _short(e: BaseException) -> str:
    text = str(e).strip().splitlines()
    return (text[0] if text else type(e).__name__)[:300]


def _one(row, f, skip, mlist, replacements, macola_for, out_folder, stamp, as_of, opts, say,
         RunOptions, load_sap_any, run_full) -> None:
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
    out = out_folder / output_name(row.zmav, model, stamp)
    n = 2
    while out.exists():  # two files for the same pair: keep both
        out = out.with_name(f"{output_name(row.zmav, model, stamp)[:-5]}_{n}.xlsx")
        n += 1
    kwargs = {"tolerance": opts.tolerance} if opts.tolerance else {}
    result = run_full(RunOptions(
        sap_file=f, live_model=model, as_of=as_of, out=out, output="side", model_list=opts.model_list,
        progress=None, macola_loader=lambda _m, _a, _b=bom: _b, **kwargs))
    row.status, row.output, row.counts = DONE, result.side_path, result.counts or {}


# ---------------------------------------------------------------- Batch summary workbook

COLUMNS = ["File", "Status", "ZMAV", "Macola model", "How matched", "Different", "Check", "Explained", "Match",
           "Result workbook", "Notes / error"]
FILLS = {DONE: "C6E0B4", NOT_MATCHED: "FFB347", SKIPPED: "D9D9D9", ERROR: "FF6F6F"}


def write_summary(rows, path: Path, folder: Path, as_of, model_list) -> Path:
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
                f"{Path(model_list).name if model_list else 'none'}   {len(rows)} files: {done} compared, "
                f"{sum(r.status == NOT_MATCHED for r in rows)} not matched, "
                f"{sum(r.status == SKIPPED for r in rows)} skipped, {sum(r.status == ERROR for r in rows)} errors")
    ws["A2"].font = Font(name="Tahoma", size=10)
    for c, name in enumerate(COLUMNS, start=1):
        cell = ws.cell(row=4, column=c, value=name)
        cell.font = Font(name="Tahoma", size=11, bold=True)
        cell.fill = PatternFill("solid", fgColor="D9D9D9")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    # worst first: problems at the top, then the compared files with the most Different lines
    order = {NOT_MATCHED: 0, ERROR: 1, DONE: 2, SKIPPED: 3}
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
