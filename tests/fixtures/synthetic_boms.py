"""Synthetic BOMs: FAKE part numbers, structure copied from the real exports.

No real BITZER data. Part numbers 7xxxxxxx and descriptions are invented.
SAP: production-order export with the 37 real RawData headers
(sap_rawdata_headers.txt) and the real phantom-linking layout, plus a RawHeader sheet.
Macola: shaped like sql/macola_bom_explosion.sql (real column aliases, plan 9.6),
with item numbers stored WITH dashes as Macola does.

Edge cases covered (plan sections 2, 4, 9):
- phantom with no components (SAP 70800200)
- extra unrelated phantoms (SAP housings 70800300, 70800310)
- other-model housing whose contents match this model's housing group (SAP 70800500, TSTU-100)
- review of the first real report (jacob 2026-12-03): empty SAP phantom 'Name plate' for Macola
  nameplate 70000210; 70000185 obsolete by description, replaced by 70000186 on the same BOM, SAP
  still on 70000185; SAP carries 70000162, the replacement named in 70000161's description;
  shipping label 70000192 and box 70000190 are packaging; kits 70000102 / 70000110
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
- plan 9.6 cases: phantom rule + 'GRP' agree (70000100), GRP only (70000110),
  rule only (70000120), stocked subassembly (70000102); obsolete flag (70000160);
  inactive group and the line under it (70000165 > 70000166); not yet effective
  (70000175); same component active twice with different start dates (70000122);
  date-switched replacement where SAP still has the ended part (70000195 -> 70000196)
"""

from __future__ import annotations

import datetime as _dt
from pathlib import Path

import pandas as pd

MACOLA_MODEL = "TST-100-SYN"
SAP_MATERIAL = "000000000900000100"
SAP_PLANT = "9999"
SAP_ORDER = "90000001"
SAP_FILE_NAME = f"{MACOLA_MODEL}_BoM_{SAP_MATERIAL[-9:]}_{SAP_PLANT}_20261203.xlsx"

# The 37 real RawData headers, in order (checked on the laptop 2026-12-03).
# Kept inline so the packaged app's --self-test needs no data file;
# tests/test_sap_loader.py checks it equals sap_rawdata_headers.txt.
SAP_RAWDATA_HEADERS = [
    "BOM Item", "Material", "Material Description", "Requirement Quantity",
    "Base Unit of Measure", "Item Category", "Activity", "Plant",
    "Storage Location", "Bulk material", "Backflush", "Phantom item",
    "Sequence", "Batch", "Change indicator", "Change process type",
    "Change Number", "Alternative Item", "Special stock indic.", "Direct procurement",
    "Item Deleted", "Co-product", "Discontinuation Type", "Batch key",
    "Indicator: Additional component text", "Confirmed Quantity", "Quantity withdrawn", "Requirements date",
    "Time qty required", "Item number of reservation", "Purch. Order Exists", "Purchase Requisition",
    "Item of requisition", "Order level", "Order path", "Reservation/Purc.req",
    "Sort String",
]
assert len(SAP_RAWDATA_HEADERS) == 37

# Real phantom-linking layout (sap_loader docstring): a phantom row carries
# Order level 1 and Order path P; its components follow it with the SAME level
# and path. Direct order components have both blank. The real export pads them
# with a space (" 1"). The nested phantom (rivet set) is level 2 under path 6:
# not seen in the real export yet, it exercises the loader's fallback.
# (material, description, qty, unit, phantom, order level, order path, BOM item)
_SAP_ROWS = [
    ("000000000070800100", "Housing TST-100 complete", "1", "PC", "X", " 1", " 1", "0010"),
    ("000000000070000101", "Housing casting TST-100", "1", "PC", "", " 1", " 1", "0010"),
    ("000000000070000102", "Piston/rod assy", "4", "PC", "", " 1", " 1", "0020"),
    ("000000000070000107", "Screw M8x16-10.9", "8", "PC", "", " 1", " 1", "0030"),
    ("000000000070000110", "Cylinder head TST", "2", "PC", "", "", "", "0020"),
    ("000000000070800120", "Terminal box group", "1", "PC", "X", " 1", " 2", "0030"),
    ("000000000070000121", "Terminal stud", "6", "PC", "", " 1", " 2", "0010"),
    ("000000000070000122", "Washer terminal", "4", "PC", "", " 1", " 2", "0020"),
    ("000000000070000123", "Label warning", "1", "PC", "", " 1", " 2", "0030"),
    ("000000000070000130", "Motor TST", "1", "PC", "", "", "", "0040"),
    ("000000000070000140", "Oil POE synthetic", "2,6", "L", "", "", "", "0050"),
    ("000000000070000150", "Paint top coat", "0.4", "KG", "", "", "", "0060"),
    ("000000000070000155", "Paint hardener", "0.05", "GAL", "", "", "", "0065"),
    ("000000000070000170", "Valve service", "3", "PC", "", "", "", "0070"),
    ("000000000070000180", "Bracket", "1", "PC", "", "", "", "0080"),
    ("000000000070000195", "Filter", "1", "PC", "", "", "", "0090"),
    ("000000000070800200", "Housing TST-100 D34", "1", "PC", "X", " 1", " 3", "0100"),
    ("000000000070800300", "Housing TST-200", "1", "PC", "X", " 1", " 4", "0110"),
    ("000000000070000301", "Piston TST-200", "4", "PC", "", " 1", " 4", "0010"),
    ("000000000070800310", "Housing TST-300", "1", "PC", "X", " 1", " 5", "0120"),
    ("000000000070000311", "Piston TST-300", "4", "PC", "", " 1", " 5", "0010"),
    ("000000000070800400", "Nameplate group", "1", "PC", "X", " 1", " 6", "0130"),
    ("000000000070000401", "Nameplate", "1", "PC", "", " 1", " 6", "0010"),
    ("000000000070800410", "Rivet set", "1", "PC", "X", " 2", " 6", "0020"),
    ("000000000070000411", "Rivet", "4", "PC", "", " 2", " 6", "0010"),
    # Housing for the 'U' variant (a different model, jacob 2026-12-03) holding this model's
    # housing group except the screw: other-model phantom whose contents match Macola 70000100.
    ("000000000070800500", "Housing TSTU-100", "1", "PC", "X", " 1", " 7", "0140"),
    ("000000000070000101", "Housing casting TST-100", "1", "PC", "", " 1", " 7", "0010"),
    ("000000000070000103", "Piston", "4", "PC", "", " 1", " 7", "0020"),
    ("000000000070000104", "Rod, connecting", "4", "PC", "", " 1", " 7", "0030"),
    ("000000000070000105", "Washer, thrust", "4", "PC", "", " 1", " 7", "0040"),
    ("000000000070000108", "Screw M8x20", "8", "PC", "", " 1", " 7", "0050"),
    # jacob 2026-12-03 review cases:
    # empty phantom standing in for Macola's nameplate 70000210 -> one row "In SAP only as an empty phantom"
    ("000000000070800600", "Name plate", "1", "PC", "X", " 1", " 8", "0150"),
    # SAP still uses 70000185, which Macola replaced by 70000186 (description) -> "SAP uses a part obsolete in Macola"
    ("000000000070000185", "Gasket valve plate", "1", "PC", "", "", "", "0160"),
    # SAP has the replacement 70000162 named in Macola 70000161's description -> counted as a match
    ("000000000070000162", "Paint green DTM", "0.085", "GAL", "", "", "", "0170"),
]


def sap_rawdata() -> pd.DataFrame:
    """RawData sheet with the 37 real headers; columns the tool doesn't read are filled plausibly."""
    rows = []
    for i, (mat, desc, qty, unit, ph, lvl, path, bom_item) in enumerate(_SAP_ROWS, start=1):
        row = {h: "" for h in SAP_RAWDATA_HEADERS}
        row.update({
            "BOM Item": bom_item, "Material": mat, "Material Description": desc,
            "Requirement Quantity": qty, "Base Unit of Measure": unit, "Item Category": "L",
            "Activity": "0010", "Plant": SAP_PLANT, "Storage Location": "S001", "Backflush": "X",
            "Phantom item": ph, "Confirmed Quantity": "0", "Quantity withdrawn": "0",
            "Requirements date": "2026-12-03", "Item number of reservation": str(i),
            "Order level": lvl, "Order path": path, "Reservation/Purc.req": "0099999999",
        })
        rows.append(row)
    return pd.DataFrame(rows, columns=SAP_RAWDATA_HEADERS)


def sap_rawheader() -> pd.DataFrame:
    """RawHeader sheet: label in column B, value in column C (real layout, fake values)."""
    return pd.DataFrame([
        ["", "Order:", SAP_ORDER],
        ["", "Order Type:", "ZP01"],
        ["", "Plant:", SAP_PLANT],
        ["", "Material:", f"{SAP_MATERIAL} TST-100 FAKE MODEL,TEXT"],
        ["", "Quantity:", "                 1 PC"],
        ["", "Basic Finish Date:", "2026-12-03"],
    ])


def write_sap_file(path) -> Path:
    """Write a synthetic SAP export (RawHeader + RawData sheets) to `path`."""
    path = Path(path)
    with pd.ExcelWriter(path) as w:
        sap_rawheader().to_excel(w, sheet_name="RawHeader", index=False, header=False)
        sap_rawdata().to_excel(w, sheet_name="RawData", index=False)
    return path


# The as-of date the synthetic Macola query "ran" for.
AS_OF = _dt.date(2026, 12, 3)

# (level, component as stored in Macola, desc_1, desc_2, qty per parent, unit, extra)
# extra: pur_or_mfg / stocked_fg / prod_cat / activity_fg / effectivity_dt / obsolete_dt
_M_N_GRP = {"pur_or_mfg": "M", "stocked_fg": "N", "prod_cat": "099"}
_MACOLA_TREE = [
    (1, "70000100", "GRP,HSG,TST-100,AIR", "", 1, "EA", _M_N_GRP),             # rule + GRP: both
    (2, "700001-01", "HOUSING", "TST-100", 1, "EA", {}),
    (2, "70000102", "ASSY,PSTN/ROD", "", 4, "EA", {"pur_or_mfg": "M"}),         # stocked subassembly
    (3, "700001-03", "PISTON", "", 1, "EA", {}),
    (3, "70000104", "ROD,CONNECTING", "", 1, "EA", {}),
    (3, "70000105", "WASHER,THRUST", "", 1, "EA", {}),
    (2, "70000106", "SCREW,M8X16-10.9", "", 8, "EA", {}),
    (1, "70000110", "GRP,CYL HEAD", "", 2, "EA", {"pur_or_mfg": "M", "prod_cat": "099"}),  # GRP only
    (2, "70000111", "CYLINDER HEAD", "", 1, "EA", {}),
    (2, "70000112", "GASKET,CYL HEAD", "", 1, "EA", {}),
    (1, "70000120", "TERMINAL BOX,COMPLETE", "", 1, "EA", {"pur_or_mfg": "M", "stocked_fg": "N"}),  # rule only
    (2, "70000121", "TERMINAL STUD", "", 6, "EA", {}),
    # same component twice under one parent, both active on AS_OF: overlapping dates
    (2, "70000122", "WASHER,TERMINAL", "", 2, "EA", {"effectivity_dt": "2024-01-15"}),
    (2, "70000122", "WASHER,TERMINAL", "", 2, "EA", {"effectivity_dt": "2025-06-01"}),
    (2, "70000123", "LABEL,WARNING", "", 1, "EA", {}),
    (1, "700001-30", "MOTOR", "", 1, "EA", {}),
    (1, "70000140", "OIL,POE", "", 0.7, "GA", {}),
    (1, "70000150", "PAINT,TOP COAT", "", 0.1, "GA", {}),
    (1, "70000155", "PAINT,HARDENER", "", 0.05, "GA", {}),
    (1, "70000160", "SEAL,OBSOLETE", "", 0, "EA", {"activity_fg": "O"}),       # obsolete flag
    (1, "70000161", "REPLACED BY 700001-62-2K", "", 0.085, "GA", {}),
    (1, "70000165", "GRP,OLD BRACKET KIT", "", 1, "EA", dict(_M_N_GRP, activity_fg="O")),
    (2, "70000166", "BRACKET,OLD", "", 2, "EA", {}),                           # under inactive parent
    (1, "700001-70", "VALVE,SERVICE", "", 2, "EA", {}),
    (1, "70000175", "VALVE,NEXT YEAR", "", 1, "EA", {"effectivity_dt": "2099-01-01"}),  # not yet effective
    (1, "70000180", "BRACKET", "", 1, "EA", {}),
    (1, "70000190", "BOX,PACKAGING", "", 1, "EA", {}),
    # date-switched replacement: old filter ended, new one started; SAP still has the old one
    (1, "70000195", "FILTER", "", 1, "EA", {"obsolete_dt": "2026-06-01"}),
    (1, "70000196", "FILTER,NEW", "", 1, "EA", {"effectivity_dt": "2026-06-01"}),
    # jacob 2026-12-03 review cases (see the SAP rows above)
    (1, "70000210", "NPLT,TST-100", "", 1, "EA", {}),
    (1, "70000185", "OBS-REPLACED BY 700001-86 GSKT,VLV PLT", "", 1, "EA", {}),  # obsolete by description only
    (1, "70000186", "GSKT,VLV PLT", "", 1, "EA", {}),
    (1, "70000192", "LBL,SHIPPING", "", 1, "EA", {}),  # packaging label
]

MACOLA_COLUMNS_SQL = [
    "lvl", "sort_key", "path", "parent", "seq_no", "component", "desc_1", "desc_2",
    "qty_per_parent", "qty_extended", "line_uom", "item_uom", "activity_fg", "effectivity_dt",
    "obsolete_dt", "active_path", "active_same_component", "as_of", "backflush_fg", "bulk_issue_fg",
    "scrap_factor", "prod_cat", "pur_or_mfg", "stocked_fg", "controlled_fg", "item_activity_cd",
    "has_children", "missing_item_master", "line_id",
]


def _d(text):
    return _dt.datetime.fromisoformat(text) if text else None


def macola_query_result(as_of: _dt.date = AS_OF, model: str | None = None, tree: list | None = None) -> pd.DataFrame:
    """Shaped like sql/macola_bom_explosion.sql output (same aliases, same order).

    active_path / active_same_component / qty_extended are computed the way
    the SQL does, so the loader's own checks can be compared with them.
    """
    as_of_dt = _dt.datetime.combine(as_of, _dt.time())
    rows, stack = [], {0: (model or MACOLA_MODEL, "", "", 1.0, 1)}
    seq_counter: dict = {}
    for lvl, comp, d1, d2, qty, unit, extra in (tree if tree is not None else _MACOLA_TREE):
        parent, parent_path, parent_key, parent_ext, parent_active = stack[lvl - 1]
        seq = seq_counter[parent_key] = seq_counter.get(parent_key, 0) + 10
        key = f"{parent_key}.{seq:05d}" if parent_key else f"{seq:05d}"
        path = f"{parent_path} > {comp}" if parent_path else comp
        ext = parent_ext * qty
        eff, obs = _d(extra.get("effectivity_dt")), _d(extra.get("obsolete_dt"))
        flag = extra.get("activity_fg", "A")
        active = int(parent_active == 1 and flag == "A" and (eff is None or eff <= as_of_dt)
                     and (obs is None or obs > as_of_dt))
        rows.append({
            "lvl": lvl, "sort_key": key, "path": path, "parent": parent, "seq_no": seq,
            "component": comp, "desc_1": d1, "desc_2": d2, "qty_per_parent": qty,
            "qty_extended": round(ext, 6), "line_uom": unit, "item_uom": unit, "activity_fg": flag,
            "effectivity_dt": eff, "obsolete_dt": obs, "active_path": active,
            "active_same_component": None, "as_of": as_of_dt, "backflush_fg": "Y", "bulk_issue_fg": "N",
            "scrap_factor": 0.0, "prod_cat": extra.get("prod_cat", "100"),
            "pur_or_mfg": extra.get("pur_or_mfg", "P"), "stocked_fg": extra.get("stocked_fg", "Y"),
            "controlled_fg": "N", "item_activity_cd": "A", "has_children": 0, "missing_item_master": 0,
            "line_id": 1000 + len(rows),
        })
        stack[lvl] = (comp, path, key, ext, active)
    frame = pd.DataFrame(rows, columns=MACOLA_COLUMNS_SQL)
    parents = set(frame["parent"])
    frame["has_children"] = frame["component"].isin(parents).astype(int)
    parent_key = frame["sort_key"].str.rsplit(".", n=1).str[0].where(frame["lvl"] > 1, "")
    frame["active_same_component"] = (
        frame.groupby([frame["lvl"], parent_key, frame["component"]])["active_path"].transform("sum")
    )
    return frame


EXPECTED_PACKAGING = {"70000190": "Missing in SAP", "70000192": "Missing in SAP"}

# Expected Layer 1 status per part, used by the tests.
EXPECTED_STATUS = {
    "70000101": "Match", "70000121": "Match", "70000122": "Match", "70000123": "Match",
    "70000130": "Match", "70000180": "Match",
    "70000140": "Converted match", "70000155": "Match",  # GA = GAL (2026-12-16)
    "70000150": "Unit mismatch – review",
    "70000170": "Qty differs",
    # ended 2026-06-01; 70000196 starts that day on the same parent: case A (hand check 2026-12-04)
    "70000195": "SAP uses a part obsolete in Macola",
    "70000103": "Missing in SAP", "70000104": "Missing in SAP", "70000105": "Missing in SAP",
    "70000106": "Missing in SAP", "70000111": "Missing in SAP", "70000112": "Missing in SAP",
    "70000196": "Replacement not in SAP (SAP uses the old part)",
    # packaging (70000190 box, 70000192 shipping label) is on 'Packaging (separate review)': EXPECTED_PACKAGING
    # jacob 2026-12-03 review: SAP has 70000162, the replacement named in 70000161's description (GA vs GAL)
    "70000161": "Match",
    "70000185": "SAP uses a part obsolete in Macola", "70000186": "Replacement not in SAP (SAP uses the old part)",
    "70000210": "In SAP only as an empty phantom",  # joined with SAP's empty phantom 70800600 'Name plate'
    "70000102": "Missing in Macola", "70000107": "Missing in Macola", "70000110": "Missing in Macola",
    "70800200": "Missing in Macola",
    # 70000301 / 70000311 sit under the other-model housings TST-200 / TST-300 (order issue):
    # not compared, one High "Other-model phantom (order issue)" finding per housing instead.
    "70000401": "Missing in Macola", "70000411": "Missing in Macola",
}
