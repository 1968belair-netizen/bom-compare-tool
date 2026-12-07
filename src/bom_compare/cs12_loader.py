"""SAP CS12 loader: multilevel BOM explosion of a material (master BOM), as exported from SAP.

jacob 2026-12-04 (phase A item 1). Real export layout:

    rows 1-5   header block, one label and its value per row:
               Material, Plant/Usage/Alt., Description, Base Qty, Reqd Qty
    row 8      column headers: Explosion level, Item Number, Object, Component number,
               Object description, Component quantity, Component UoM, Item category,
               Assembly indicator, MRP Type, Special Procurement Type (Material Maste...,
               Change Number, Valid from, Change Number To, Valid to,
               Cross-Plant Material Status, Plant-Specific Material Status,
               Q-Info Record Status Text, Sort String
    row 9 on   one row per BOM item

The loader finds the header row by its "Explosion level" cell (row 8 in the real export, but a
row more or less is accepted) and reads the header block from the rows above it, label in one
cell and value in the next filled cell.

- Explosion level is ".1", "..2", "...3": the number is the level. The tree is built from the
  level order: a row's parent is the nearest row above it one level up.
- Quantities: qty_per_parent is Component quantity as given, which is per ONE parent (jacob
  2026-12-04: not a cumulative total). qty_extended multiplies down the path like Macola: level 1
  is Component quantity / header Base Qty, deeper levels are parent qty_extended x Component
  quantity (30805387 > 30227384 qty 2 > conrod 30213102 qty 1 = 2 per compressor). QUANTITY_BASIS
  says so on Run info. A CS12 list shows quantities for
  the Reqd Qty entered, so when Reqd Qty differs from Base Qty a warning says so
  (docs/questions.md P3).
- Special Procurement Type 50 = phantom. A row with components below it is a subassembly.
- Item number, change numbers, validity dates, item category and the object-dependency
  indicator (when the export has such a column, see OD_HEADERS) are kept per line in
  `Cs12Bom.items` for the two-date comparison and the selection-rule check.
- Rule 0: the raw data is never changed. The sheet is copied into the report as read: the
  rows from the header row down on 'SAP export (raw)', the header block above it on
  'SAP header (raw)'.

Nothing in here knows a compressor family, material number or characteristic.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from . import raw_sheets
from .model import finalize
from .normalize import header_key, normalize_part, normalize_unit, to_number, to_text
from .sap_loader import SapBom

FORMAT = "CS12"
HEADER_MARK = "explosion level"
MAX_HEADER_SEARCH = 25

# internal name -> accepted header prefixes (header_key, compared with startswith)
CS12_COLUMNS = {
    "level": ("explosion level",),
    "item": ("item number", "item"),
    "object": ("object",),
    "component": ("component number",),
    "description": ("object description", "component description", "description"),
    "qty": ("component quantity", "comp. qty", "quantity"),
    "unit": ("component uom", "component unit", "uom", "unit"),
    "item_category": ("item category", "itemcat"),
    "assembly": ("assembly indicator", "assembly"),
    "mrp_type": ("mrp type",),
    "special_procurement": ("special procurement",),
    "change_from": ("change number",),
    "valid_from": ("valid from",),
    "change_to": ("change number to", "change no. to"),
    "valid_to": ("valid to",),
    "xplant_status": ("cross-plant material status", "cross-plant"),
    "plant_status": ("plant-specific material status", "plant-specific"),
    "qinfo_status": ("q-info record status",),
    "sort_string": ("sort string",),
}
REQUIRED = ["level", "component", "qty"]

# Object-dependency indicator column. CS12 exports since 2026-12-07 end with "Assignment number" (the
# object-dependency link; 0 or blank = no selection rule). Older exports without it still load.
OD_HEADERS = ("assignment number", "object dependency", "object dependencies", "obj. dependency", "obj.dep", "dependency",
              "selection condition", "od")
OD_NO = {"", "-", "N", "NO", "FALSE", "0"}  # anything else (X, a dependency name) = has a dependency

# Header block labels (rows above the header row)
HEADER_LABELS = {
    "material": ("material",),
    "plant_usage_alt": ("plant/usage/alt", "plant / usage / alt", "plant"),
    "description": ("description",),
    "base_qty": ("base qty", "base quantity"),
    "reqd_qty": ("reqd qty", "required qty", "required quantity"),
}

QUANTITY_BASIS = ("CS12: Component quantity is per parent; multiplied down the path (level 1 divided by "
                  "Base Qty {base:g})")
PHANTOM_PROCUREMENT = "50"
DATE_YMD = re.compile(r"(?<!\d)(20\d{2})[-_.]?(\d{2})[-_.]?(\d{2})(?!\d)")
DATE_MDY = re.compile(r"(?<!\d)(\d{2})[-_.]?(\d{2})[-_.]?(20\d{2})(?!\d)")


@dataclass
class Cs12Bom(SapBom):
    """A CS12 explosion as a SAP line table (same shape as the RawData loader's) plus item data."""
    items: pd.DataFrame = field(default_factory=pd.DataFrame)  # one row per line_id, CS12 item fields
    has_od_column: bool = False
    format: str = FORMAT
    explosion_date: _dt.date | None = None

    @property
    def material(self) -> str:
        return self.header.get("material", "")


def is_cs12_file(path) -> bool:
    """True when some sheet of the workbook has an 'Explosion level' header cell near the top."""
    return find_header(path) is not None


def find_header(path) -> tuple[str, int] | None:
    """(sheet name, 1-based header row) of the CS12 column headers, or None."""
    from openpyxl import load_workbook

    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception:  # noqa: BLE001 - not an Excel file we can read: not CS12
        return None
    try:
        for ws in wb.worksheets:
            for r_i, row in enumerate(ws.iter_rows(max_row=MAX_HEADER_SEARCH, values_only=True), start=1):
                if any(header_key(v) == HEADER_MARK for v in row if v is not None):
                    return ws.title, r_i
    finally:
        wb.close()
    return None


def _match(headers: list, prefixes: tuple, taken: set) -> int | None:
    keys = [header_key(h) for h in headers]
    for p in prefixes:  # exact first, then prefix
        for i, k in enumerate(keys):
            if i not in taken and k == p:
                return i
    for p in prefixes:
        for i, k in enumerate(keys):
            if i not in taken and k.startswith(p):
                return i
    return None


def resolve_columns(headers: list) -> tuple[dict, list]:
    """internal name -> column index. Longer, more specific names are resolved first
    ('Change Number To' before 'Change Number', 'Object description' before 'Object')."""
    order = sorted(CS12_COLUMNS, key=lambda k: -max(len(p) for p in CS12_COLUMNS[k]))
    taken, cols = set(), {}
    for name in order:
        i = _match(headers, CS12_COLUMNS[name], taken)
        if i is not None:
            cols[name] = i
            taken.add(i)
    od = _match(headers, OD_HEADERS, taken)
    if od is not None:
        cols["od"] = od
    missing = [CS12_COLUMNS[k][0] for k in REQUIRED if k not in cols]
    return cols, missing


def parse_level(value) -> int:
    """'.1' -> 1, '..2' -> 2, '3' -> 3; dots only ('...') -> number of dots; blank -> 0."""
    text = to_text(value)
    if not text:
        return 0
    digits = re.sub(r"[^0-9]", "", text)
    if digits:
        return int(digits)
    return text.count(".")


def parse_date(value) -> _dt.date | None:
    if value is None or value == "":
        return None
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    if isinstance(value, pd.Timestamp):
        return None if pd.isna(value) else value.date()
    text = to_text(value)
    if not text:
        return None
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%d.%m.%Y", "%Y%m%d", "%m/%d/%y", "%Y-%m-%d %H:%M:%S"):
        try:
            return _dt.datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


def date_text(d) -> str:
    return d.strftime("%m/%d/%Y") if isinstance(d, (_dt.date, _dt.datetime)) else (to_text(d) if d else "")


def parse_header_block(rows: list) -> dict:
    """Label / value pairs from the rows above the column headers."""
    found = {}
    for row in rows:
        cells = [to_text(v) if not isinstance(v, (_dt.date, _dt.datetime)) else date_text(v) for v in row]
        for i, cell in enumerate(cells):
            key = header_key(cell).rstrip(":.").strip()
            if not key:
                continue
            inline = []
            if ":" in key:  # "Material: 123" in one cell
                key, _, value = key.partition(":")
                key = key.strip().rstrip(".")
                inline = [cell.partition(":")[2].strip()] if value.strip() else []
            name = next((n for n, labels in HEADER_LABELS.items() if key in labels), None)
            if name is None or name in found:
                continue
            rest = inline + [c for c in cells[i + 1:] if c]
            found[name] = rest
            break
    header = {}
    if found.get("material"):
        raw = found["material"][0]
        header["material_raw"] = raw
        header["material"] = normalize_part(raw, strip_leading_zeros=True)
        if len(found["material"]) > 1 and "description" not in found:
            header["material_description"] = " ".join(found["material"][1:])
    if found.get("plant_usage_alt"):
        text = " ".join(found["plant_usage_alt"])
        header["plant_usage_alt"] = text
        parts = [p.strip() for p in re.split(r"[/\s]+", text) if p.strip()]
        for k, v in zip(("plant", "usage", "alternative"), parts):
            header[k] = v
    if found.get("description"):
        header["material_description"] = " ".join(found["description"])
    for name in ("base_qty", "reqd_qty"):
        vals = found.get(name)
        if vals:
            num, _, unit = vals[0].partition(" ")
            try:
                header[name] = to_number(num)
            except ValueError:
                continue
            unit = unit.strip() or (vals[1] if len(vals) > 1 and not _is_num(vals[1]) else "")
            if unit:
                header[f"{name}_unit"] = unit
    return header


def _is_num(text: str) -> bool:
    try:
        to_number(text)
        return True
    except ValueError:
        return False


def date_from_name(name: str) -> _dt.date | None:
    """A date in a file name: 2026-07-15, 20260715, 07152026, 07-15-2026."""
    stem = Path(str(name)).stem
    for pattern, order in ((DATE_YMD, (1, 2, 3)), (DATE_MDY, (3, 1, 2))):
        for m in pattern.finditer(stem):
            try:
                return _dt.date(*(int(m.group(i)) for i in order))
            except ValueError:
                continue
    return None


def load_cs12_rows(header_rows: list, columns: list, rows: list, source_name: str = "",
                   formats: tuple | None = None) -> Cs12Bom:
    """Build the line table from the sheet's cells: rows above the header, header, data rows."""
    cols, missing = resolve_columns(columns)
    if missing:
        raise ValueError(f"CS12 export is missing required columns: {missing}")
    header = parse_header_block(header_rows)
    header["source_file"] = source_name
    header["format"] = FORMAT
    base = header.get("base_qty") or 1.0
    bom = Cs12Bom(lines=pd.DataFrame(), raw_row_count=len(rows), has_od_column="od" in cols)

    def cell(row, name):
        i = cols.get(name)
        return row[i] if i is not None and i < len(row) else None

    records, items, stack = [], [], []  # stack: [(level, record)]
    for i, row in enumerate(rows):
        line_id = i + 1
        level = parse_level(cell(row, "level"))
        raw_part = to_text(cell(row, "component"))
        sp = to_text(cell(row, "special_procurement"))
        rec = {
            "line_id": line_id,
            "input_row": i + 1,
            "part": normalize_part(raw_part, strip_leading_zeros=True),
            "part_raw": raw_part,
            "description": to_text(cell(row, "description")),
            "qty_per_parent": _qty(cell(row, "qty")),
            "unit": normalize_unit(cell(row, "unit")),
            "is_phantom": sp == PHANTOM_PROCUREMENT,
            "phantom_evidence": f"SAP special procurement {sp}" if sp == PHANTOM_PROCUREMENT else "",
            "source": "SAP",
        }
        parent = None
        if level > 0:
            while stack and stack[-1][0] >= level:
                stack.pop()
            if stack:
                parent = stack[-1][1]
                if parent["_level"] != level - 1:
                    bom.anomalies.append(_anomaly(rec, "Explosion level skips a level",
                                                  f"level {level} under level {parent['_level']}"))
            elif level > 1:
                bom.anomalies.append(_anomaly(rec, "Explosion level not resolved",
                                              f"level {level} with no parent above it; kept at level 1"))
            stack.append((level, rec))
        rec["_level"] = level
        rec["parent_line_id"] = parent["line_id"] if parent else None
        rec["level"] = (parent["level"] + 1) if parent else 1
        rec["path"] = f"{parent['path']} > {rec['part']}" if parent else rec["part"]
        # jacob 2026-12-04: CS12 Component quantity is per ONE parent, not a cumulative total, so
        # flattening multiplies down the path exactly as for Macola (level 1 is per Base Qty).
        rec["qty_extended"] = (parent["qty_extended"] if parent else 1.0 / base) * rec["qty_per_parent"]
        item_no = to_text(cell(row, "item"))
        items.append({
            "line_id": line_id,
            "explosion_level": to_text(cell(row, "level")),
            "level": rec["level"],
            "item": item_no,
            "item_path": (items[parent["line_id"] - 1]["item_path"] + " > " + item_no) if parent else item_no,
            "parent_part": parent["part"] if parent else "",
            "parent_path": parent["path"] if parent else "",
            "parent_line_id": rec["parent_line_id"],
            "part": rec["part"],
            "part_original": raw_part,
            "description": rec["description"],
            "qty": rec["qty_per_parent"],
            "unit": rec["unit"],
            "is_phantom": rec["is_phantom"],
            "item_category": to_text(cell(row, "item_category")),
            "assembly": to_text(cell(row, "assembly")),
            "mrp_type": to_text(cell(row, "mrp_type")),
            "special_procurement": sp,
            "change_from": to_text(cell(row, "change_from")),
            "valid_from": parse_date(cell(row, "valid_from")),
            "change_to": to_text(cell(row, "change_to")),
            "valid_to": parse_date(cell(row, "valid_to")),
            "xplant_status": to_text(cell(row, "xplant_status")),
            "plant_status": to_text(cell(row, "plant_status")),
            "sort_string": to_text(cell(row, "sort_string")),
            "od": to_text(cell(row, "od")) if "od" in cols else "",
            "has_od": "od" in cols and to_text(cell(row, "od")).upper() not in OD_NO,  # X or a dependency name
        })
        records.append(rec)
    for r in records:
        r.pop("_level", None)
    bom.lines = finalize(pd.DataFrame(records))
    has_children = dict(zip(bom.lines["line_id"], bom.lines["has_children"]))
    for it in items:
        it["has_children"] = bool(has_children.get(it["line_id"], False))
    bom.items = pd.DataFrame(items)
    reqd = header.get("reqd_qty")
    if reqd and abs(reqd - base) > 1e-9:
        bom.warnings.append(f"CS12 Reqd Qty {reqd:g} differs from Base Qty {base:g}. Quantities were divided by "
                            "Base Qty; CS12 shows them for the Reqd Qty, so check them (docs/questions.md P3).")
    bom.header = header
    return bom


def _qty(value) -> float:
    try:
        return to_number(value)
    except ValueError:
        return 0.0


def _anomaly(rec: dict, kind: str, detail: str) -> dict:
    return {"source": "SAP", "type": kind, "part": rec["part"], "description": rec["description"],
            "line_id": rec["line_id"], "detail": detail}


def load_cs12_file(path, as_of=None) -> Cs12Bom:
    """Load a CS12 export. as_of: the explosion date (else a date in the file name, else blank)."""
    path = Path(path)
    where = find_header(path)
    if where is None:
        raise ValueError(f"{path.name} is not a CS12 export: no 'Explosion level' header found.")
    sheet, header_row = where
    whole = raw_sheets.read_sheet(path, sheet, raw_sheets.SAP_RAW, header=False)
    values, fmts = whole.rows, whole.formats
    head_rows = values[:header_row - 1]
    columns = ["" if v is None else str(v) for v in (values[header_row - 1] if len(values) >= header_row else [])]
    data = values[header_row:]
    bom = load_cs12_rows(head_rows, columns, data, source_name=path.name)
    explosion = parse_date(as_of) if as_of else date_from_name(path.name)
    bom.header["explosion_date"] = date_text(explosion) if explosion else ""
    bom.header["explosion_date_source"] = ("given" if as_of else "file name") if explosion else "not known"
    bom.explosion_date = explosion
    modified = raw_sheets.file_date(path)
    raw = raw_sheets.RawSheet(title=raw_sheets.SAP_RAW, columns=columns, rows=data,
                              formats=fmts[header_row:])
    shift = header_row - (raw_sheets.HEADER_ROW)
    raw.notes = [
        f"Source: SAP CS12 export {path.name}, sheet '{sheet}', file date {modified}. Copied as read from the "
        f"column header row (row {header_row} in the file) down: every row and column, values unchanged. "
        f"The header block above it is on '{raw_sheets.SAP_HEADER_RAW}'.",
        f"{raw.row_count} rows below the header row. Line number on the other sheets = row on this tab minus "
        f"{raw.first_data_row - 1}; row in the SAP file = row on this tab {'plus' if shift >= 0 else 'minus'} "
        f"{abs(shift)}.",
    ]
    bom.raw_sheet = raw
    head = raw_sheets.RawSheet(title=raw_sheets.SAP_HEADER_RAW, columns=None, rows=head_rows,
                               formats=fmts[:header_row - 1])
    head.notes = [f"Source: SAP CS12 export {path.name}, sheet '{sheet}', rows 1-{header_row - 1} (header block), "
                  "copied as read.",
                  f"{head.row_count} rows. Row in the SAP file = row on this tab minus {head.first_data_row - 1}."]
    bom.raw_header_sheet = head
    return bom

