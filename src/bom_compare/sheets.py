"""Workbook layout shared by the report writer and everything that reads a report back.

Every sheet starts with a title band (sheet title in capitals, logo on the right) and a
one-line description; the table header follows (row 3, or row 4 on 'Side by side' with
its Macola / SAP / Result band). Column headers are plain, full labels for management;
the code works with short internal names. `read_report_sheet` finds the header row and
turns labels back into internal names, and also reads reports written before this layout
(header in row 1, internal names).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

TITLE_ROW, DESCRIPTION_ROW = 1, 2
HEADER_ROW = 3

# Internal column name -> label shown in the workbook (same label on every sheet unless overridden).
LABELS = {
    # Layer 1 (Parts compared, Discrepancies)
    "Part": "Part number (matching key)",
    "Macola number": "Part number – Macola",
    "SAP number": "Part number – SAP",
    "Macola description": "Description – Macola",
    "SAP description": "Description – SAP",
    "Macola qty": "Qty per compressor – Macola",
    "SAP qty": "Qty per compressor – SAP",
    "Macola unit": "Unit – Macola",
    "SAP unit": "Unit – SAP",
    "SAP qty in Macola unit": "SAP qty converted to Macola unit",
    "Difference": "Difference (SAP minus Macola)",
    "Macola paths": "Where used – Macola",
    "SAP paths": "Where used – SAP",
    "Macola lines": "Line numbers – Macola",
    "SAP lines": "Line numbers – SAP",
    "Macola inactive lines": "Inactive line numbers – Macola",
    # Side by side
    # All lines, Anomalies, Inactive, Unmatched
    "Source": "System",
    "Line": "Line number",
    "Input row": "Row in the input file",
    "Number as given": "Part number as given",
    "Qty on line": "Qty per parent",
    "Qty per model": "Qty per compressor",
    "Phantom": "Phantom (group)",
    "Phantom evidence": "Why it counts as a phantom",
    "Has components": "Has components",
    "Inactive": "Inactive in Macola",
    "Inactive reason": "Why inactive",
    "Path": "Path from the top level",
    "Role": "How this line is used",
    "In SAP (active)": "Used in SAP",
    "Only in": "Found only in",
    "Suggested match": "Suggested match in the other system",
    "Suggestion detail": "Why it was suggested",
    "Confirm (Y/N)": "Confirm the match (Y/N)",
    "Paths": "Where used",
    "Part type": "Part type (read from the description)",
    "Replaced by (from description)": "Replaced by (read from the description)",
    # Run info
    "Item": "Item",
    "Value": "Value",
}

# Sheet-specific labels (the same internal name means something else there).
SHEET_LABELS = {
    "Side by side": {
        "Lvl": "Level – Macola",
        "Lvl ": "Level – SAP",
        "Macola qty on line": "Qty per parent – Macola",
        "Macola qty per model": "Qty per compressor – Macola",
        "Macola type": "Type – Macola",
        "SAP qty on line": "Qty on order line – SAP",
        "SAP qty per model": "Qty per compressor – SAP",
        "SAP type": "Type – SAP",
        "Macola line": "Line number – Macola",
        "SAP line": "Line number – SAP",
    },
    "All lines": {"Part (matching key)": "Part number (matching key)"},
    "Group map": {
        "Macola group": "Group description – Macola",
        "Macola number": "Group number – Macola",
        "SAP group": "Group description – SAP",
        "SAP number": "Group number – SAP",
        "Macola type": "Group type – Macola",
        "SAP type": "Group type – SAP",
    },
    "Inactive in Macola": {"Reason": "Why inactive", "Finding": "Finding"},
    "Anomalies": {"Type": "Finding"},
    # Edited by the user and read back: keep the short headers people already type against.
    "Cross-reference": {}, "Overrides": {}, "Unit map": {}, "Part types": {}, "Abbreviations": {},
    "US-specific parts": {}, "Rejected matches": {}, "Findings for SAP team": {},
}
EDITABLE = {"Cross-reference", "Overrides", "Unit map", "Part types", "Abbreviations", "US-specific parts",
            "Rejected matches", "Findings for SAP team"}


def label(sheet: str, column: str) -> str:
    if sheet in EDITABLE:
        return column
    return SHEET_LABELS.get(sheet, {}).get(column) or LABELS.get(column, column)


def internal(sheet: str, text) -> str:
    """Label (or an internal name) -> internal name for that sheet."""
    text = "" if text is None else str(text).strip()
    if sheet in EDITABLE:
        return text
    for name, lab in SHEET_LABELS.get(sheet, {}).items():
        if lab == text:
            return name
    own = SHEET_LABELS.get(sheet, {})
    for name, lab in LABELS.items():
        if lab == text and name not in own:
            return name
    return text


def header_row_index(rows: list, sheet: str) -> int:
    """0-based index of the header row: after the title band in this layout, else row 1 (older reports)."""
    if rows and rows[0] and isinstance(rows[0][0], str) and rows[0][0].strip() == title(sheet):
        return HEADER_ROW if sheet == "Side by side" else HEADER_ROW - 1
    return 0


def title(sheet: str) -> str:
    return sheet.upper()


def read_report_sheet(path, sheet: str, as_text: bool = False) -> pd.DataFrame | None:
    """One sheet of a report as a frame with internal column names; None if the sheet is missing."""
    from openpyxl import load_workbook

    wb = load_workbook(Path(path), read_only=True, data_only=True)
    try:
        if sheet not in wb.sheetnames:
            return None
        rows = list(wb[sheet].iter_rows(values_only=True))
    finally:
        wb.close()
    return _frame(rows, sheet, as_text)


def read_report_sheets(path, names, as_text: bool = False) -> dict:
    """{sheet: frame} for the named sheets that exist."""
    from openpyxl import load_workbook

    wb = load_workbook(Path(path), read_only=True, data_only=True)
    try:
        out = {n: _frame(list(wb[n].iter_rows(values_only=True)), n, as_text) for n in names if n in wb.sheetnames}
    finally:
        wb.close()
    return out


def _frame(rows: list, sheet: str, as_text: bool) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    h = header_row_index(rows, sheet)
    if h >= len(rows):
        h = 0
    header = [internal(sheet, c) for c in rows[h]]
    width = len(header)
    while width and not header[width - 1]:
        width -= 1
    body = [list(r[:width]) + [None] * (width - len(r)) for r in rows[h + 1:]]
    body = [r for r in body if any(v not in (None, "") for v in r)]
    frame = pd.DataFrame(body, columns=header[:width])
    if as_text:
        frame = frame.map(_text) if hasattr(frame, "map") else frame.applymap(_text)
    return frame


def _text(v) -> str:
    if v is None or (isinstance(v, float) and v != v):
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)
