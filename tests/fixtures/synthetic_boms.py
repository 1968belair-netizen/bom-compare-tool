"""Synthetic BOMs: FAKE part numbers, structure copied from the real exports.

No real BITZER data. Part numbers 7xxxxxxx and descriptions are invented.
SAP: production-order RawData layout (37 columns). Only the columns the loader
uses are confirmed from the real file; the other headers are illustrative
until checked against the real export on the laptop.
Macola: shaped like the draft multilevel SQL explosion (STEP 6), with
PLACEHOLDER column names (see bom_compare.macola_loader.MACOLA_COLUMNS).

Edge cases covered (plan sections 2, 4, 9):
- phantom with no components (SAP 70800200)
- extra unrelated phantoms (SAP housings 70800300, 70800310)
- qty 0 line (Macola 70000160)
- 'REPLACED BY' description (Macola 70000161)
- duplicate line in one group (Macola 70000122 twice under 70000120)
- EA vs PC (most lines), GA vs L (oil 70000140), GA vs GAL (70000155), KG (paint 70000150)
- leading-zero material numbers (SAP 000000000070000180)
- group in one system, single part in the other (70000102 subassembly in Macola,
  part in SAP; 70000110 GRP in Macola, single line in SAP)
- same contents, different group number (Macola 70000100 vs SAP 70800100),
  with a different screw number (70000106 vs 70000107)
- nested phantom in SAP (70800410 inside 70800400)
- qty differs (valve 70000170: 2 vs 3)
- Macola item numbers with dashes (700001-01 etc.), matched to SAP after stripping
- make/buy + stocked + obsolete columns (names are placeholders; only used with a
  custom column map until discovery confirms them)
"""

from __future__ import annotations

import pandas as pd

MACOLA_MODEL = "TST-100-SYN"
SAP_MATERIAL = "000000000900000100"
SAP_PLANT = "9999"
SAP_ORDER = "90000001"
SAP_FILE_NAME = f"{MACOLA_MODEL}_BoM_{SAP_MATERIAL[-9:]}_{SAP_PLANT}_20261203.xlsx"

SAP_RAWDATA_HEADERS = [
    "Order", "Material", "Material Description", "Plant", "Storage Location",
    "Requirement Date", "Requirement Quantity", "Base Unit of Measure", "Quantity withdrawn",
    "Item number of reservation", "Reservation", "BOM Item", "Item Category", "Phantom item",
    "Order level", "Order path", "Backflush", "Bulk Material", "Change Number",
    "Operation/Activity", "Sequence", "Batch", "Movement Type", "Deletion Indicator",
    "Final Issue", "Missing part", "Committed quantity", "Confirmed quantity",
    "Shortfall quantity", "Material Group", "MRP Controller", "Order Type",
    "Production Supervisor", "Special Stock", "Unit of Entry", "Quantity in Unit of Entry",
    "Item Text",
]
assert len(SAP_RAWDATA_HEADERS) == 37

# (material, description, qty, unit, phantom, order level, order path, BOM item)
_SAP_ROWS = [
    ("000000000070800100", "Housing TST-100 complete", "1", "PC", "X", "", "1", "0010"),
    ("000000000070000101", "Housing casting TST-100", "1", "PC", "", "1", "1", "0010"),
    ("000000000070000102", "Piston/rod assy", "4", "PC", "", "1", "1", "0020"),
    ("000000000070000107", "Screw M8x16-10.9", "8", "PC", "", "1", "1", "0030"),
    ("000000000070000110", "Cylinder head TST", "2", "PC", "", "", "", "0020"),
    ("000000000070800120", "Terminal box group", "1", "PC", "X", "", "2", "0030"),
    ("000000000070000121", "Terminal stud", "6", "PC", "", "1", "2", "0010"),
    ("000000000070000122", "Washer terminal", "4", "PC", "", "1", "2", "0020"),
    ("000000000070000123", "Label warning", "1", "PC", "", "1", "2", "0030"),
    ("000000000070000130", "Motor TST", "1", "PC", "", "", "", "0040"),
    ("000000000070000140", "Oil POE synthetic", "2,6", "L", "", "", "", "0050"),
    ("000000000070000150", "Paint top coat", "0.4", "KG", "", "", "", "0060"),
    ("000000000070000155", "Paint hardener", "0.05", "GAL", "", "", "", "0065"),
    ("000000000070000170", "Valve service", "3", "PC", "", "", "", "0070"),
    ("000000000070000180", "Bracket", "1", "PC", "", "", "", "0080"),
    ("000000000070000195", "Filter", "1", "PC", "", "", "", "0090"),
    ("000000000070800200", "Housing TST-100 D34", "1", "PC", "X", "", "3", "0100"),
    ("000000000070800300", "Housing TST-200", "1", "PC", "X", "", "4", "0110"),
    ("000000000070000301", "Piston TST-200", "4", "PC", "", "1", "4", "0010"),
    ("000000000070800310", "Housing TST-300", "1", "PC", "X", "", "5", "0120"),
    ("000000000070000311", "Piston TST-300", "4", "PC", "", "1", "5", "0010"),
    ("000000000070800400", "Nameplate group", "1", "PC", "X", "", "6", "0130"),
    ("000000000070000401", "Nameplate", "1", "PC", "", "1", "6", "0010"),
    ("000000000070800410", "Rivet set", "1", "PC", "X", "1", "6", "0020"),
    ("000000000070000411", "Rivet", "4", "PC", "", "2", "6", "0010"),
]


def sap_rawdata() -> pd.DataFrame:
    rows = []
    for i, (mat, desc, qty, unit, ph, lvl, path, bom_item) in enumerate(_SAP_ROWS, start=1):
        row = {h: "" for h in SAP_RAWDATA_HEADERS}
        row.update({
            "Order": SAP_ORDER, "Material": mat, "Material Description": desc, "Plant": SAP_PLANT,
            "Storage Location": "S001", "Requirement Date": "2026-12-03", "Requirement Quantity": qty,
            "Base Unit of Measure": unit, "Quantity withdrawn": "0",
            "Item number of reservation": str(i), "Reservation": "0099999999", "BOM Item": bom_item,
            "Item Category": "L", "Phantom item": ph, "Order level": lvl, "Order path": path,
            "Backflush": "X", "Order Type": "ZP01", "Unit of Entry": unit, "Quantity in Unit of Entry": qty,
        })
        rows.append(row)
    return pd.DataFrame(rows, columns=SAP_RAWDATA_HEADERS)


# (level, component, desc_1, desc_2, qty per parent, unit)
_MACOLA_TREE = [
    (1, "70000100", "GRP,HSG,TST-100,AIR", "", 1, "EA"),
    (2, "700001-01", "HOUSING", "TST-100", 1, "EA"),
    (2, "70000102", "ASSY,PSTN/ROD", "", 4, "EA"),
    (3, "700001-03", "PISTON", "", 1, "EA"),
    (3, "70000104", "ROD,CONNECTING", "", 1, "EA"),
    (3, "70000105", "WASHER,THRUST", "", 1, "EA"),
    (2, "70000106", "SCREW,M8X16-10.9", "", 8, "EA"),
    (1, "70000110", "GRP,CYL HEAD", "", 2, "EA"),
    (2, "70000111", "CYLINDER HEAD", "", 1, "EA"),
    (2, "70000112", "GASKET,CYL HEAD", "", 1, "EA"),
    (1, "70000120", "GRP,TERMINAL BOX", "", 1, "EA"),
    (2, "70000121", "TERMINAL STUD", "", 6, "EA"),
    (2, "70000122", "WASHER,TERMINAL", "", 2, "EA"),
    (2, "70000122", "WASHER,TERMINAL", "", 2, "EA"),
    (2, "70000123", "LABEL,WARNING", "", 1, "EA"),
    (1, "700001-30", "MOTOR", "", 1, "EA"),
    (1, "70000140", "OIL,POE", "", 0.7, "GA"),
    (1, "70000150", "PAINT,TOP COAT", "", 0.1, "GA"),
    (1, "70000155", "PAINT,HARDENER", "", 0.05, "GA"),
    (1, "70000160", "SEAL,OBSOLETE", "", 0, "EA"),
    (1, "70000161", "REPLACED BY 700001-62-2K", "", 0.085, "GA"),
    (1, "700001-70", "VALVE,SERVICE", "", 2, "EA"),
    (1, "70000180", "BRACKET", "", 1, "EA"),
    (1, "70000190", "BOX,PACKAGING", "", 1, "EA"),
    (1, "70000195", "FILTER", "", 1, "EA"),
]


_MANUFACTURED = {"70000100", "70000110", "70000120", "70000102"}


def macola_query_result() -> pd.DataFrame:
    """Shaped like the STEP 6 explosion: lvl, path, parent, component, ... (PLACEHOLDER names)."""
    rows, stack = [], {0: (MACOLA_MODEL, "", 1.0)}
    for lvl, comp, d1, d2, qty, unit in _MACOLA_TREE:
        parent, parent_path, parent_ext = stack[lvl - 1]
        path = f"{parent_path} > {comp}" if parent_path else comp
        ext = parent_ext * qty
        rows.append({
            "lvl": str(lvl), "path": path, "parent": parent, "component": comp,
            "desc_1": d1, "desc_2": d2, "qty_per_parent": str(qty), "qty_extended": f"{ext:g}",
            "uom": unit,
            # Placeholder item-master columns (see MACOLA_COLUMNS: not mapped by default)
            "make_buy": "M" if comp in _MANUFACTURED else "P",
            "stocked": "N" if comp in _MANUFACTURED else "Y",
            "obsolete": "Y" if comp == "70000160" else "N",
        })
        stack[lvl] = (comp, path, ext)
    return pd.DataFrame(rows)


# Expected Layer 1 status per part, used by the tests.
EXPECTED_STATUS = {
    "70000101": "Match", "70000121": "Match", "70000122": "Match", "70000123": "Match",
    "70000130": "Match", "70000180": "Match", "70000195": "Match",
    "70000140": "Converted match", "70000155": "Converted match",
    "70000150": "Unit mismatch – review",
    "70000170": "Qty differs",
    "70000103": "Missing in SAP", "70000104": "Missing in SAP", "70000105": "Missing in SAP",
    "70000106": "Missing in SAP", "70000111": "Missing in SAP", "70000112": "Missing in SAP",
    "70000160": "Missing in SAP", "70000161": "Missing in SAP", "70000190": "Missing in SAP",
    "70000102": "Missing in Macola", "70000107": "Missing in Macola", "70000110": "Missing in Macola",
    "70800200": "Missing in Macola", "70000301": "Missing in Macola", "70000311": "Missing in Macola",
    "70000401": "Missing in Macola", "70000411": "Missing in Macola",
}
