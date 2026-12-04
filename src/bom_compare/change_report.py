"""Excel workbook for the two-date CS12 comparison (cs12_compare.py).

Sheets: Summary, Findings, Changes (lines ended / added / changed / re-issued), All lines
(every line of both exports, unchanged ones included, for the line check), the four raw tabs
(each export's rows as read and its header block), Run info. Same style as the main report.
"""

from __future__ import annotations

import datetime as _dt
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import __version__, raw_sheets, sheets
from .cs12_compare import CHANGE_COLUMNS, CHANGE_TYPES, FINDING_COLUMNS, SUMMARY_COLUMNS, DateComparison
from .report import (BANNER_RED, FONT, HEADER_FILL, LINK_FONT_COLOR, NOT_VALIDATED, ORANGE, RED, _apply_font,
                     _cell, _header_cell, _logo_bytes, _place_logo, _print_setup, _table, _title_band)

SUMMARY = "Summary"
FINDINGS = "Findings"
CHANGES = "Changes"
ALL = "All lines"
RUN_INFO = "Run info"
RAW_TITLES = {"before": ("CS12 before (raw)", "CS12 before header (raw)"),
              "after": ("CS12 after (raw)", "CS12 after header (raw)")}

GUIDE = {
    FINDINGS: "Findings from the two explosions: phantoms emptied by a change, optional items without a "
              "selection rule. High = check with the SAP team.",
    CHANGES: "Lines ended, added, changed or re-issued between the two explosions, matched by parent path + item "
             "number. Change numbers and dates come from the exports.",
    ALL: "Every line of both exports, unchanged ones included: each line is on exactly one row (line check).",
    RUN_INFO: "Files, explosion dates, configuration and line checks.",
}


def _retitle(raw, title: str):
    if raw is None:
        return None
    copy = raw_sheets.RawSheet(title=title, columns=raw.columns, rows=raw.rows, notes=list(raw.notes),
                               formats=raw.formats)
    return copy


def write_change_workbook(cmp: DateComparison, path, run_info: list | None = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)
    material = cmp.after.material or cmp.before.material
    dates = (cmp.before.header.get("explosion_date") or "?", cmp.after.header.get("explosion_date") or "?")
    head = f"SAP {material} CS12 {dates[0]} vs {dates[1]}"
    info = [("Tool version", __version__), ("Run at", _dt.datetime.now().strftime("%Y-%m-%d %H:%M")),
            ("Material", material),
            ("Material description", cmp.after.header.get("material_description", ""))]
    info += list(run_info or []) + list(cmp.notes)
    if cmp.status is not None:
        info += cmp.status.info
    for side, bom in (("before", cmp.before), ("after", cmp.after)):
        for w in bom.warnings:
            info.append(("WARNING", f"{side}: {w}"))
        for a in bom.anomalies:
            info.append(("WARNING", f"{side}: line {a['line_id']} {a['type']}: {a['detail']}"))
    info.append(("Validation gate", NOT_VALIDATED))

    _summary(wb, cmp, head, info)
    _table(wb, FINDINGS, cmp.findings, FINDING_COLUMNS, GUIDE[FINDINGS], status_col="Severity",
           empty_note="No findings.")
    _table(wb, CHANGES, cmp.differences, CHANGE_COLUMNS, GUIDE[CHANGES], empty_note="No differences.")
    _fill_changes(wb[CHANGES])
    _table(wb, ALL, cmp.changes, CHANGE_COLUMNS, GUIDE[ALL])
    raws = {}
    for side, bom in (("before", cmp.before), ("after", cmp.after)):
        data_title, head_title = RAW_TITLES[side]
        for raw, title in ((bom.raw_sheet, data_title), (bom.raw_header_sheet, head_title)):
            r = _retitle(raw, title)
            if r is not None:
                raw_sheets.write_sheet(wb, r, FONT)
                raws[title] = r
    for name in (FINDINGS, CHANGES, ALL):
        _link_lines(wb[name], raws)
    _table(wb, RUN_INFO, pd.DataFrame(info, columns=["Item", "Value"]), ["Item", "Value"], GUIDE[RUN_INFO])

    logo = _logo_bytes()
    for ws in wb.worksheets:
        _print_setup(ws, head, "Draft – not validated", portrait=ws.title in (SUMMARY, RUN_INFO))
        _apply_font(ws)
        if logo and ws.title not in raws:
            _place_logo(ws, logo)
    wb.active = 0
    wb.save(path)
    return path


def _fill_changes(ws) -> None:
    h = sheets.HEADER_ROW
    header = [c.value for c in ws[h]]
    if "Change type" not in header:
        return
    col = header.index("Change type")
    for row in ws.iter_rows(min_row=h + 1):
        if row[col].value in CHANGE_TYPES:
            row[col].fill = PatternFill("solid", fgColor=ORANGE)


def _link_lines(ws, raws: dict) -> None:
    h = sheets.HEADER_ROW
    header = [c.value for c in ws[h]]
    for label, side in (("Line before", "before"), ("Line after", "after")):
        raw = raws.get(RAW_TITLES[side][0])
        if label not in header or raw is None:
            continue
        col = header.index(label) + 1
        for r in range(h + 1, ws.max_row + 1):
            cell = ws.cell(row=r, column=col)
            if not str(cell.value or "").isdigit():
                continue
            row = raw.tab_row(int(cell.value))
            if row is None:
                continue
            cell.hyperlink = f"#'{raw.title}'!A{row}"
            cell.font = Font(name=FONT, size=10, color=LINK_FONT_COLOR, underline="single")


def _summary(wb, cmp: DateComparison, head: str, info: list) -> None:
    ws = wb.create_sheet(SUMMARY)
    widths = [22, 14, 10, 10, 10, 10, 22, 10, 40]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ncol = len(widths)
    _title_band(ws, f"{head}. Lines ended, added and changed between the two explosions, grouped by change "
                    "number. Start here.", ncol)
    r = sheets.HEADER_ROW

    def put(row, col, value, bold=False, fill=None, color=None, size=None, wrap=False):
        c = ws.cell(row=row, column=col, value=_cell(value))
        c.font = Font(name=FONT, bold=bold, color=color, size=size or 10)
        if fill:
            c.fill = PatternFill("solid", fgColor=fill)
        c.alignment = Alignment(vertical="top", wrap_text=wrap)
        return c

    def merged(row, text, **kw):
        c = put(row, 1, text, wrap=True, **kw)
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=ncol)
        ws.row_dimensions[row].height = 30
        return c

    def section(title):
        nonlocal r
        r += 1
        put(r, 1, title, bold=True, size=11, fill=HEADER_FILL)
        for col in range(2, ncol + 1):
            ws.cell(row=r, column=col).fill = PatternFill("solid", fgColor=HEADER_FILL)
        r += 1

    merged(r, NOT_VALIDATED, bold=True, size=11, color="FFFFFF", fill=BANNER_RED)
    r += 1
    for notice in (cmp.status.notices if cmp.status else []):
        merged(r, notice, bold=True, fill=ORANGE)
        r += 1

    section("Findings")
    for col, text in enumerate(["Finding", "Severity", "Count"], start=1):
        _header_cell(ws.cell(row=r, column=col, value=text))
    r += 1
    f = cmp.findings
    kinds = f["Finding"].map(lambda t: "Phantom emptied by change" if str(t).startswith("Phantom emptied") else t)
    for kind in ("Phantom emptied by change", "Optional item without selection rule"):
        n = int((kinds == kind).sum()) if not f.empty else 0
        fill = RED if n else None
        put(r, 1, kind, bold=bool(n), fill=fill)
        put(r, 2, "High" if n else "None", fill=fill)
        put(r, 3, n, bold=bool(n), fill=fill)
        r += 1
    for _, row in f.iterrows():
        if str(row["Finding"]).startswith("Phantom emptied"):
            merged(r, f"{row['Finding']}: {row['Part']} {row['Description']}")
            r += 1

    section("By change number")
    for col, text in enumerate(SUMMARY_COLUMNS, start=1):
        _header_cell(ws.cell(row=r, column=col, value=text))
    r += 1
    for values in cmp.by_change[SUMMARY_COLUMNS].itertuples(index=False):
        for col, v in enumerate(values, start=1):
            put(r, col, v, wrap=col == len(SUMMARY_COLUMNS))
        r += 1
    if cmp.by_change.empty:
        merged(r, "No differences between the two explosions.")
        r += 1

    section("Lines")
    counts = cmp.changes["Change type"].value_counts().to_dict()
    for label in CHANGE_TYPES + ["Unchanged"]:
        put(r, 1, label, bold=True)
        put(r, 2, int(counts.get(label, 0)))
        r += 1

    section("Run")
    for label, value in info:
        if label in ("Before", "After", "Material", "Configuration", "Line check before", "Line check after") \
                or label.startswith("WARNING"):
            put(r, 1, label, bold=True)
            put(r, 2, value, wrap=True)
            ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=ncol)
            r += 1
