"""Raw source tabs: the Macola query result and the SAP sheet, copied into the report as read.

jacob 2026-12-04: the report should work the way BOMs are reviewed by hand, with each export
on its own tab next to the comparison. A raw tab holds every row and every column of the input,
in the input's own column order with its own headers, values exactly as read (no trimming, no
dash removal, no reformatting). Part numbers and other code-like values are written as text, so
Excel can't drop leading zeros or show them in scientific notation. Plain formatting, no
formulas, frozen header row, filters.

Layout of a raw tab: row 1 = source note (where it came from, when), row 2 = row count,
row 3 = the input's header row, data from row 4 (input row n = tab row n + 2 for SAP, whose
own header is in row 1). A sheet without a header row (SAP RawHeader) is copied from row 3.
"""

from __future__ import annotations

import datetime as _dt
import decimal
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

MACOLA_RAW = "Macola export (raw)"
SAP_RAW = "SAP export (raw)"
SAP_HEADER_RAW = "SAP header (raw)"
RAW_TITLES = (MACOLA_RAW, SAP_RAW, SAP_HEADER_RAW)

NOTE_ROW, COUNT_ROW, HEADER_ROW = 1, 2, 3

# Words in a column header that make its values code-like (kept as text). Matched as whole
# words of the header, lower case, split on anything that is not a letter or digit.
CODE_WORDS = {
    "material", "item", "part", "component", "parent", "order", "plant", "path", "sort", "key",
    "batch", "storage", "location", "reservation", "requisition", "number", "no", "id", "code",
    "cat", "cd", "uom", "unit", "fg", "change", "purch", "vendor", "string", "category", "indicator",
    "indic", "type", "activity",
}
# ... unless the header names a quantity, level or date (those stay numbers / dates).
NOT_CODE_WORDS = {"qty", "quantity", "level", "lvl", "date", "dt", "factor", "time", "withdrawn"}


def is_code_column(header) -> bool:
    words = set(re.split(r"[^a-z0-9]+", str(header or "").lower())) - {""}
    return bool(words & CODE_WORDS) and not (words & NOT_CODE_WORDS)


@dataclass
class RawSheet:
    """One input sheet as read. `columns` is None for a sheet without a header row."""
    title: str
    columns: list | None
    rows: list  # list of lists, one per input data row, values as read
    notes: list = field(default_factory=list)  # [source note, row count note]
    formats: list | None = None  # number formats per cell from the source workbook (SAP), or None

    @property
    def row_count(self) -> int:
        return len(self.rows)

    @property
    def first_data_row(self) -> int:
        return HEADER_ROW + 1 if self.columns is not None else HEADER_ROW

    def tab_row(self, line_id: int) -> int | None:
        """Row on the raw tab of input line `line_id` (1 = first data row), or None if out of range."""
        if not 1 <= int(line_id) <= self.row_count:
            return None
        return self.first_data_row + int(line_id) - 1

    def code_columns(self) -> set:
        if self.columns is None:
            return set()  # header sheet: labels and values copied as they are
        return {i for i, c in enumerate(self.columns) if is_code_column(c)}


# ---------------------------------------------------------------- reading

def _plain(v):
    """A DataFrame / DB value as a plain Python value (None for blanks), otherwise unchanged."""
    if v is None:
        return None
    try:
        import pandas as pd
        if v is pd.NaT:
            return None
        if isinstance(v, pd.Timestamp):
            return v.to_pydatetime()
    except ImportError:  # pragma: no cover
        pass
    if isinstance(v, float) and math.isnan(v):
        return None
    if hasattr(v, "item") and type(v).__module__ == "numpy":
        v = v.item()
        if isinstance(v, float) and math.isnan(v):
            return None
    return v


def from_frame(frame, title: str, notes: list | None = None) -> RawSheet:
    """A raw tab from a DataFrame exactly as the query or file reader returned it."""
    columns = [str(c) for c in frame.columns]
    rows = [[_plain(v) for v in rec] for rec in frame.itertuples(index=False, name=None)]
    return RawSheet(title=title, columns=columns, rows=rows, notes=list(notes or []))


def read_sheet(path, sheet: str, title: str, header: bool = True) -> RawSheet | None:
    """Copy one sheet of an Excel file cell by cell (values and number formats), None if it is missing.

    Trailing empty rows and columns are left off (pandas does the same, so the row count equals the
    loader's line count); empty rows inside the data are kept.
    """
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet not in wb.sheetnames:
            return None
        ws = wb[sheet]
        values, formats = [], []
        for row in ws.iter_rows():
            values.append([getattr(c, "value", None) for c in row])
            formats.append([getattr(c, "number_format", None) or "General" for c in row])
    finally:
        wb.close()
    while values and all(v is None or (isinstance(v, str) and v == "") for v in values[-1]):
        values.pop()
        formats.pop()
    width = max((max((i + 1 for i, v in enumerate(r) if v is not None), default=0) for r in values), default=0)
    values = [(r + [None] * width)[:width] for r in values]
    formats = [(f + ["General"] * width)[:width] for f in formats]
    if header:
        if not values:
            return RawSheet(title=title, columns=[], rows=[], formats=[])
        columns = ["" if v is None else str(v) for v in values[0]]
        return RawSheet(title=title, columns=columns, rows=values[1:], formats=formats[1:])
    return RawSheet(title=title, columns=None, rows=values, formats=formats)


def file_date(path) -> str:
    try:
        return _dt.datetime.fromtimestamp(Path(path).stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    except OSError:
        return "unknown"


def sap_notes(raw: RawSheet, file_name: str, sheet: str, modified: str) -> None:
    raw.notes = [
        f"Source: SAP export file {file_name}, sheet '{sheet}', file date {modified}. "
        "Copied as read: every row and column, original order and headers, values unchanged.",
        (f"{raw.row_count} rows below the header row. Line number on the other sheets = row on this tab "
         f"minus {raw.first_data_row - 1}; row in the SAP file = row on this tab minus {raw.first_data_row - 2}."
         if raw.columns is not None else
         f"{raw.row_count} rows. Row in the SAP file = row on this tab minus {raw.first_data_row - 1}."),
    ]


# ---------------------------------------------------------------- writing

def _code_text(v):
    """A number in a code-like column as the text a person would type (no .0, no exponent)."""
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, (int,)):
        return str(v)
    if isinstance(v, decimal.Decimal):
        return str(int(v)) if v == v.to_integral_value() else format(v.normalize(), "f")
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else repr(v)
    return v


def excel_value(v, code: bool, fmt: str | None = None):
    """(value, number format) to write for one raw cell."""
    v = _plain(v)
    if v is None:
        return None, None
    if isinstance(v, str):
        return v, "@"
    if code and isinstance(v, (int, float, decimal.Decimal)) and not isinstance(v, bool):
        return _code_text(v), "@"
    if isinstance(v, (_dt.datetime, _dt.date, _dt.time)):
        if fmt and fmt != "General":
            return v, fmt
        if isinstance(v, _dt.datetime) and (v.hour, v.minute, v.second, v.microsecond) != (0, 0, 0, 0):
            return v, "yyyy-mm-dd hh:mm:ss"
        return v, "yyyy-mm-dd"
    if isinstance(v, (int, float, decimal.Decimal, bool)):
        return v, fmt if fmt and fmt != "@" else None
    return str(v), "@"  # anything else (bytes, uuid ...) as its text


def write_sheet(wb, raw: RawSheet, font_name: str = "Tahoma") -> None:
    """Plain tab: notes, header row, values; frozen header, filters, no colours, no formulas."""
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    ws = wb.create_sheet(raw.title)
    ws.cell(row=NOTE_ROW, column=1, value=raw.notes[0] if raw.notes else "").data_type = "s"
    ws.cell(row=COUNT_ROW, column=1, value=raw.notes[1] if len(raw.notes) > 1 else f"{raw.row_count} rows")
    ws.cell(row=NOTE_ROW, column=1).font = Font(name=font_name, size=10, italic=True)
    ws.cell(row=COUNT_ROW, column=1).font = Font(name=font_name, size=10, italic=True)
    code = raw.code_columns()
    width = len(raw.columns) if raw.columns is not None else max((len(r) for r in raw.rows), default=0)
    if raw.columns is not None:
        for i, name in enumerate(raw.columns, start=1):
            c = ws.cell(row=HEADER_ROW, column=i, value=name)
            c.data_type = "s"
            c.font = Font(name=font_name, size=10, bold=True)
    lengths = [len(str(n)) for n in (raw.columns or [""] * width)]
    for r_i, values in enumerate(raw.rows):
        row_no = raw.first_data_row + r_i
        fmts = raw.formats[r_i] if raw.formats is not None and r_i < len(raw.formats) else None
        for c_i, v in enumerate(values):
            value, fmt = excel_value(v, c_i in code, fmts[c_i] if fmts and c_i < len(fmts) else None)
            if value is None:
                continue
            if isinstance(value, str) and ILLEGAL_CHARACTERS_RE.search(value):
                value = ILLEGAL_CHARACTERS_RE.sub("?", value)  # Excel can't store control characters
            cell = ws.cell(row=row_no, column=c_i + 1, value=value)
            if isinstance(value, str):
                cell.data_type = "s"  # never a formula, even if the text starts with '='
            if fmt:
                cell.number_format = fmt
            if c_i < len(lengths):
                lengths[c_i] = max(lengths[c_i], len(str(value)))
    if raw.columns is not None:
        ws.freeze_panes = f"A{HEADER_ROW + 1}"
        if width:
            last = max(ws.max_row, HEADER_ROW)
            ws.auto_filter.ref = f"A{HEADER_ROW}:{get_column_letter(width)}{last}"
        ws.print_title_rows = f"{HEADER_ROW}:{HEADER_ROW}"
    else:
        ws.freeze_panes = f"A{HEADER_ROW}"
    for i, n in enumerate(lengths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = max(8, min(45, n + 2))
