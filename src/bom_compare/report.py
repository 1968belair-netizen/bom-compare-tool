"""Run a full comparison and write the Excel workbook.

Sheet order: Side by side, Discrepancies, Anomalies, All lines, Unit map, Run info.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import __version__
from .anomalies import ANOMALY_COLUMNS, find_anomalies, structure_differences
from .compare import (
    CONVERTED_MATCH,
    LAYER1_COLUMNS,
    MATCH,
    MISSING_IN_MACOLA,
    MISSING_IN_SAP,
    QTY_DIFFERS,
    UNIT_MISMATCH,
    compare_layer1,
)
from .macola_loader import MacolaBom
from .sap_loader import SapBom
from .units import UNIT_MAP_COLUMNS, UnitMap

STATUS_FILL = {
    MATCH: "C6EFCE",
    CONVERTED_MATCH: "FFF2CC",
    UNIT_MISMATCH: "F8CBAD",
    QTY_DIFFERS: "F8CBAD",
    MISSING_IN_SAP: "FFC7CE",
    MISSING_IN_MACOLA: "FFC7CE",
}
HEADER_FILL = "1F4E78"

ALL_LINES_COLUMNS = [
    "Source", "Line", "Input row", "Level", "Part", "Part as given", "Description",
    "Qty on line", "Qty per model", "Unit", "Phantom", "Phantom evidence", "Has components",
    "Path", "Inactive", "Role in Layer 1",
]


class NoSilentDropsError(AssertionError):
    """Raised when an input line does not appear exactly once in the output."""


@dataclass
class ComparisonRun:
    side_by_side: pd.DataFrame
    discrepancies: pd.DataFrame
    anomalies: pd.DataFrame
    all_lines: pd.DataFrame
    unit_map: UnitMap
    run_info: list = field(default_factory=list)  # (label, value)


def run_comparison(macola: MacolaBom, sap: SapBom, unit_map: UnitMap | None = None) -> ComparisonRun:
    unit_map = unit_map or UnitMap()
    layer1 = compare_layer1(macola.lines, sap.lines, unit_map)
    side = layer1.table
    disc = side[side["Status"] != MATCH].reset_index(drop=True)

    anomalies = find_anomalies(pd.concat([macola.lines, sap.lines], ignore_index=True))
    anomalies += sap.anomalies
    anomalies += structure_differences(macola.lines, sap.lines)
    anom = pd.DataFrame(
        [[a["source"], a["type"], a["part"], a.get("description", ""), a["line_id"], a["detail"]] for a in anomalies],
        columns=ANOMALY_COLUMNS,
    )

    all_lines = _all_lines(macola.lines, sap.lines)
    checks = check_no_drops(macola, sap, all_lines, side)

    info = [
        ("Tool version", __version__),
        ("Run at", _dt.datetime.now().strftime("%Y-%m-%d %H:%M")),
        ("Macola model", macola.model),
    ]
    for k, v in sap.header.items():
        info.append((f"SAP {k.replace('_', ' ')}", v))
    info += [
        ("Converted-unit tolerance", f"±{unit_map.tolerance:.1%}"),
        ("Layer 1 parts compared", len(side)),
    ]
    for status in [MATCH, CONVERTED_MATCH, UNIT_MISMATCH, QTY_DIFFERS, MISSING_IN_SAP, MISSING_IN_MACOLA]:
        info.append((f"  {status}", int((side["Status"] == status).sum())))
    info.append(("Anomalies", len(anom)))
    info += checks
    for w in macola.warnings + sap.warnings:
        info.append(("WARNING", w))
    info.append(("Note", "Layer 2 (group matching) is not built yet; groups appear in 'All lines'."))
    return ComparisonRun(side, disc, anom, all_lines, unit_map, info)


def _all_lines(macola: pd.DataFrame, sap: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for _, r in pd.concat([macola, sap], ignore_index=True).iterrows():
        role = "Group (flattened)" if r["has_children"] else "Part (compared)"
        rows.append([
            r["source"], int(r["line_id"]), int(r["input_row"]), int(r["level"]), r["part"], r["part_raw"],
            r["description"], r["qty_per_parent"], r["qty_extended"], r["unit"],
            "Yes" if r["is_phantom"] else "", r["phantom_evidence"], "Yes" if r["has_children"] else "",
            r["path"], "Yes" if r["is_inactive"] else "", role,
        ])
    return pd.DataFrame(rows, columns=ALL_LINES_COLUMNS)


def check_no_drops(macola: MacolaBom, sap: SapBom, all_lines: pd.DataFrame, side: pd.DataFrame) -> list:
    """Plan 9.4 step 4: every input line appears exactly once in the output."""
    results = []
    for name, bom, col in (("Macola", macola, "Macola lines"), ("SAP", sap, "SAP lines")):
        listed = all_lines[all_lines["Source"] == name]["Line"].tolist()
        expected = list(range(1, bom.raw_row_count + 1))
        if sorted(listed) != expected:
            raise NoSilentDropsError(f"{name}: {len(listed)} lines in output, {bom.raw_row_count} in input")
        leaf_ids = set(bom.lines.loc[~bom.lines["has_children"], "line_id"].astype(int))
        in_layer1 = [int(x) for cell in side[col] if cell for x in str(cell).split(", ")]
        if sorted(in_layer1) != sorted(leaf_ids):
            raise NoSilentDropsError(f"{name}: leaf lines in Layer 1 don't match the input leaves")
        results.append((f"Line check {name}", f"OK: {bom.raw_row_count} input lines, "
                        f"{len(listed)} in 'All lines', {len(leaf_ids)} part lines in Layer 1"))
    return results


# ---------------------------------------------------------------- Excel

def write_workbook(run: ComparisonRun, path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)
    _sheet(wb, "Side by side", run.side_by_side, LAYER1_COLUMNS, status_col="Status")
    _sheet(wb, "Discrepancies", run.discrepancies, LAYER1_COLUMNS, status_col="Status")
    _sheet(wb, "Anomalies", run.anomalies, ANOMALY_COLUMNS)
    _sheet(wb, "All lines", run.all_lines, ALL_LINES_COLUMNS)
    _sheet(wb, "Unit map", run.unit_map.to_frame(), UNIT_MAP_COLUMNS)
    _sheet(wb, "Run info", pd.DataFrame(run.run_info, columns=["Item", "Value"]), ["Item", "Value"])
    wb.save(path)
    return path


WIDTHS = {"Part": 16, "Status": 22, "Severity": 10, "Category": 14, "Note": 45, "Detail": 60,
          "Path": 50, "Macola paths": 45, "SAP paths": 45, "Item": 30, "Value": 80}


def _sheet(wb, title: str, frame: pd.DataFrame, columns: list, status_col: str | None = None) -> None:
    ws = wb.create_sheet(title)
    ws.append(columns)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=HEADER_FILL)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    for values in frame[columns].itertuples(index=False):
        ws.append([_cell(v) for v in values])
    ws.freeze_panes = "A2"
    if ws.max_row > 1:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{ws.max_row}"
    for i, name in enumerate(columns, start=1):
        ws.column_dimensions[get_column_letter(i)].width = WIDTHS.get(name, max(12, min(30, len(name) + 2)))
    if status_col:
        idx = columns.index(status_col) + 1
        for row in ws.iter_rows(min_row=2):
            color = STATUS_FILL.get(row[idx - 1].value)
            if color:
                fill = PatternFill("solid", fgColor=color)
                for c in row:
                    c.fill = fill
            for c in row:
                c.alignment = Alignment(vertical="top", wrap_text=isinstance(c.value, str) and "\n" in c.value)
    # Part numbers stay text so Excel can't turn 0700... into a number
    for i, name in enumerate(columns, start=1):
        if name in ("Part", "Part as given"):
            for row in ws.iter_rows(min_row=2, min_col=i, max_col=i):
                row[0].number_format = "@"


def _cell(v):
    if v is None:
        return None
    if isinstance(v, float) and pd.isna(v):
        return None
    if hasattr(v, "item"):
        return v.item()
    return v
