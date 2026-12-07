"""SAP loader: production-order component list (RawData sheet).

Phase 3 of the plan. Reads the RawData sheet, normalizes part numbers
(text, SAP leading zeros stripped), builds the phantom tree from
Order level / Order path and marks phantoms (Phantom item = X).

PHANTOM LINKING (checked 2026-12-03 against a real export, 238 rows):
in the real RawData the phantom row itself carries Order level 1 and an
Order path number P, and its components carry the SAME Order level 1 and
Order path P, directly below it. Direct (non-phantom) order components have a
blank Order level and Order path. So a non-phantom row with level L and path P
belongs to the nearest preceding phantom with the same level L and path P.
A phantom row at level 1 with no such parent is a direct order component.

Fallbacks, kept for layouts not yet seen (the real export had no nested
phantoms): the nearest phantom one level up (L-1, blank = 0) with path P, then
P = the phantom's BOM Item, then P = the phantom's material number. A row that
still does not resolve stays in the output at level 1 and is listed as an
anomaly (never dropped).

SEQUENCE LAYOUT (jacob 2026-12-07, BOM_6010_<material>_<date>.xlsx, order type ZP01): no Order level and
no Order path columns. The direct order components come first; then each phantom row (Phantom item = X) is
followed by its own components, until the next phantom row. So a non-phantom row belongs to the nearest
phantom above it, and a phantom followed directly by another phantom is empty. Columns: BOM Item, Material,
Material Description, Requirement Quantity, Base Unit of Measure, Item Category, ..., Phantom item.
Run info says which layout was read.

Quantities: in a production order, Requirement Quantity of a phantom's
component is already the total for the order. qty_extended is therefore
Requirement Quantity / order quantity, not multiplied through the phantom.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from . import raw_sheets
from .model import finalize
from .normalize import header_key, normalize_part, normalize_unit, to_number, to_text

RAWDATA_SHEET = "RawData"

# Columns the loader uses. Keys are internal names, values the RawData header.
SAP_COLUMNS = {
    "material": "Material",
    "description": "Material Description",
    "qty": "Requirement Quantity",
    "unit": "Base Unit of Measure",
    "phantom": "Phantom item",
    "order_level": "Order level",
    "order_path": "Order path",
    "reservation_item": "Item number of reservation",
    "bom_item": "BOM Item",
}
REQUIRED = ["material", "qty", "unit", "phantom"]
TREE_COLUMNS = ["order_level", "order_path"]  # both, or neither (sequence layout)
LAYOUT_PATH = "Order level / Order path"
LAYOUT_SEQUENCE = "rows in sequence (each phantom followed by its components; no Order level / Order path)"
OPTIONAL_HEADER_COLUMNS = {"order": "Order", "plant": "Plant"}

FILE_NAME_PATTERN = re.compile(
    r"^(?P<model>.+?)_BoM_(?P<material>[^_]+)_(?P<plant>[^_]+)_(?P<date>\d{8})$", re.IGNORECASE
)
# production-order list as saved by the SAP team: BOM_6010_100034797_20261204.xlsx (no model in the name)
ORDER_LIST_PATTERN = re.compile(r"^BOM_(?P<plant>\d{4})_(?P<material>\d+)_(?P<date>\d{8})$", re.IGNORECASE)


@dataclass
class SapBom:
    lines: pd.DataFrame
    header: dict = field(default_factory=dict)
    anomalies: list = field(default_factory=list)  # list of dicts
    warnings: list = field(default_factory=list)
    raw_row_count: int = 0
    raw_sheet: object = None  # raw_sheets.RawSheet: the sheet read, as read ('SAP export (raw)')
    raw_header_sheet: object = None  # raw_sheets.RawSheet of RawHeader, when the file has one


def parse_file_name(path) -> dict:
    """<MacolaModel>_BoM_<SAPmaterial>_<plant>_<date>.xlsx -> pairing info."""
    stem = Path(path).stem
    m = FILE_NAME_PATTERN.match(stem) or ORDER_LIST_PATTERN.match(stem)
    if not m:
        return {}
    info = m.groupdict()
    info["material"] = normalize_part(info["material"], strip_leading_zeros=True)
    return info


def read_rawdata(path, sheet: str = RAWDATA_SHEET) -> pd.DataFrame:
    """Read the RawData sheet as text, so part numbers keep their form."""
    return pd.read_excel(path, sheet_name=sheet, dtype=str)


def _resolve_columns(frame: pd.DataFrame) -> tuple[dict, list]:
    by_key = {header_key(c): c for c in frame.columns}
    resolved, missing = {}, []
    for internal, header in {**SAP_COLUMNS, **OPTIONAL_HEADER_COLUMNS}.items():
        col = by_key.get(header_key(header))
        if col is not None:
            resolved[internal] = col
        elif internal in REQUIRED:
            missing.append(header)
    return resolved, missing


def _level(value) -> int:
    text = to_text(value)
    if not text:
        return 0
    return int(to_number(text))


def load_sap_rawdata(frame: pd.DataFrame, order_qty: float = 1.0, source_name: str = "") -> SapBom:
    """Build the normalized SAP line table from a RawData DataFrame."""
    cols, missing = _resolve_columns(frame)
    tree = [k for k in TREE_COLUMNS if k in cols]
    if len(tree) == 1:
        missing.append(SAP_COLUMNS[TREE_COLUMNS[1 - TREE_COLUMNS.index(tree[0])]])
    if missing:
        raise ValueError(f"RawData is missing required columns: {missing}")
    sequence = not tree
    if not order_qty:
        raise ValueError("order_qty must be non-zero")

    result = SapBom(lines=pd.DataFrame(), raw_row_count=len(frame),
                    raw_sheet=raw_sheets.from_frame(frame, raw_sheets.SAP_RAW))
    records = []
    current_phantom = None  # sequence layout: the phantom the following rows belong to
    for i, (_, row) in enumerate(frame.iterrows()):
        raw_material = to_text(row[cols["material"]])
        is_ph = to_text(row[cols["phantom"]]).upper() == "X"
        if sequence:
            if is_ph:
                current_phantom = f"P{i + 1}"
            level, path = (1, current_phantom) if current_phantom else (0, "")
        else:
            level, path = _level(row[cols["order_level"]]), to_text(row[cols["order_path"]])
        records.append(
            {
                "line_id": i + 1,
                "input_row": i + 2,  # +1 for header, +1 for 1-based
                "part": normalize_part(raw_material, strip_leading_zeros=True),
                "part_raw": raw_material,
                "description": to_text(row[cols["description"]]) if "description" in cols else "",
                "qty_per_parent": to_number(row[cols["qty"]]),
                "unit": normalize_unit(row[cols["unit"]]),
                "is_phantom": is_ph,
                "order_level": level,
                "order_path": path,
                "bom_item": to_text(row[cols["bom_item"]]) if "bom_item" in cols else "",
            }
        )

    by_id = {r["line_id"]: r for r in records}
    for r in records:
        r["parent_line_id"] = None
        if r["order_level"] == 0:
            continue
        parent = _find_parent(records, r)
        if parent is None and r["is_phantom"] and r["order_level"] <= 1:
            continue  # a phantom directly under the order (real layout)
        if parent is None:
            result.anomalies.append(
                {
                    "source": "SAP",
                    "type": "Order path not resolved",
                    "part": r["part"],
                    "line_id": r["line_id"],
                    "detail": f"Order level {r['order_level']}, Order path '{r['order_path']}': "
                    "no matching phantom; kept at level 1",
                }
            )
        else:
            r["parent_line_id"] = parent["line_id"]

    # level and path from the resolved tree
    for r in records:
        chain, cur = [], r
        while cur is not None:
            chain.append(cur["part"])
            cur = by_id.get(cur["parent_line_id"]) if cur["parent_line_id"] else None
        r["level"] = len(chain)
        r["path"] = " > ".join(reversed(chain))
        r["qty_extended"] = r["qty_per_parent"] / order_qty
        r["phantom_evidence"] = "SAP Phantom item = X" if r["is_phantom"] else ""
        r["source"] = "SAP"

    result.lines = finalize(pd.DataFrame(records))

    header = {"order_qty": order_qty, "source_file": source_name,
              "layout": LAYOUT_SEQUENCE if sequence else LAYOUT_PATH}
    for key in ("order", "plant"):
        if key in cols:
            vals = sorted({to_text(v) for v in frame[cols[key]] if to_text(v)})
            header[key] = ", ".join(vals)
    if source_name:
        header.update({f"file_{k}": v for k, v in parse_file_name(source_name).items()})
    result.header = header
    return result


def _find_parent(records: list, row: dict):
    """Phantom that owns this row (see the module docstring for the rule)."""
    path = row["order_path"]
    preceding = [r for r in records if r["line_id"] < row["line_id"]]
    if not row["is_phantom"]:
        # real layout: phantom and its components share Order level and Order path
        for p in reversed(preceding):
            if p["is_phantom"] and p["order_level"] == row["order_level"] and p["order_path"] == path:
                return p
    want_level = row["order_level"] - 1
    norm_path = normalize_part(path, strip_leading_zeros=True)
    following = [r for r in records if r["line_id"] > row["line_id"]]
    candidates_in_order = list(reversed(preceding)) + following
    for test in (
        lambda p: p["order_path"] == path,
        lambda p: p["bom_item"] and p["bom_item"] == path,
        lambda p: p["part"] == norm_path,
    ):
        for p in candidates_in_order:
            if p["is_phantom"] and p["order_level"] == want_level and test(p):
                return p
    return None


RAWHEADER_SHEET = "RawHeader"


def read_rawheader(path) -> dict:
    """Order header from the RawHeader sheet (label in column B, value in C).

    Real layout: 'Order:', 'Order Type:', 'Plant:', 'Material:' (number and
    description in one cell), 'Quantity:' (e.g. '1 PC'), 'Basic Finish Date:'.
    Returns {} when the sheet is missing.
    """
    try:
        raw = pd.read_excel(path, sheet_name=RAWHEADER_SHEET, header=None, dtype=str)
    except ValueError:
        return {}
    info = {}
    for _, row in raw.iterrows():
        cells = [to_text(v) for v in row.tolist()]
        for i, cell in enumerate(cells[:-1]):
            if cell.endswith(":"):
                info[cell[:-1].strip().lower()] = cells[i + 1]
                break
    header = {}
    for key in ("order", "order type", "plant", "basic finish date"):
        if info.get(key):
            header[key.replace(" ", "_")] = info[key]
    if info.get("material"):
        number, _, desc = info["material"].partition(" ")
        header["material_raw"] = number
        header["material"] = normalize_part(number, strip_leading_zeros=True)
        header["material_description"] = desc.strip()
    if info.get("quantity"):
        qty_text, _, unit = info["quantity"].strip().partition(" ")
        header["order_qty_header"] = to_number(qty_text)
        header["order_unit"] = unit.strip()
    return header


def load_sap_file(path, order_qty: float | None = None) -> SapBom:
    """Load RawData; order quantity comes from RawHeader unless given."""
    frame = read_rawdata(path)
    header = read_rawheader(path)
    if order_qty is None:
        order_qty = header.get("order_qty_header") or 1.0
    bom = load_sap_rawdata(frame, order_qty=order_qty, source_name=Path(path).name)
    bom.header.update(header)
    modified = raw_sheets.file_date(path)
    raw = raw_sheets.read_sheet(path, RAWDATA_SHEET, raw_sheets.SAP_RAW)
    if raw is not None:  # cell by cell from the file (values and number formats as stored)
        raw_sheets.sap_notes(raw, Path(path).name, RAWDATA_SHEET, modified)
        bom.raw_sheet = raw
    head = raw_sheets.read_sheet(path, RAWHEADER_SHEET, raw_sheets.SAP_HEADER_RAW, header=False)
    if head is not None:
        raw_sheets.sap_notes(head, Path(path).name, RAWHEADER_SHEET, modified)
        bom.raw_header_sheet = head
    return bom
