"""Known cases (plan 9.4.3 and 9.6): small SYNTHETIC BOMs, each with the finding the tool must report.

FAKE part numbers (7xxxxxxx) and descriptions. Only the shape of each case is
taken from what jacob found by hand on the real data.

Macola frames use whatever column names bom_compare.macola_loader.MACOLA_COLUMNS
maps to today, so they keep working when the real names land. Columns the
loader doesn't map yet are written under their real Macola names from
discovery (pur_or_mfg, stocked_fg, activity_fg, effectivity_dt, obsolete_dt,
active_same_component).

SAP frames follow the RawData layout confirmed on the real export
(2026-12-03): a phantom row and its components share Order level 1 and the
same Order path, components follow the phantom, direct components have both
blank, no nested phantoms.

`needs` names the work a case waits for; its test is xfail(strict=True)
until then:
    "A"         discovery integration (inactive lines, as-of date, phantom signals)
    "B"         Layer 2 (group and part matching)
    "SAP rule"  sap_loader.py using the confirmed RawData phantom rule (laptop thread)
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from bom_compare.macola_loader import MACOLA_COLUMNS
from bom_compare.sap_loader import SAP_COLUMNS

MODEL = "TST-KC"
# Real Macola names (discovery summary) for columns the loader may not map yet.
REAL_MACOLA_NAMES = {
    "make_buy": "pur_or_mfg",
    "stocked": "stocked_fg",
    "obsolete": "activity_fg",
    "start_date": "effectivity_dt",
    "end_date": "obsolete_dt",
    "active_same_component": "active_same_component",
}


@dataclass
class KnownCase:
    id: str
    title: str
    plan_ref: str
    expected: str  # the finding, in words
    macola: list  # (level, item, desc, qty per parent, unit, extras dict)
    sap: list  # (material, desc, qty, unit, phantom 'X'/'' , order level, order path)
    needs: str | None = None
    notes: str = ""
    extra: dict = field(default_factory=dict)


def M(level, item, desc, qty, unit="EA", **extras):
    return (level, item, desc, qty, unit, extras)


def S(material, desc, qty, unit="PC", phantom="", level="", path=""):
    return (material, desc, qty, unit, phantom, level, path)


def _col(internal: str) -> str:
    return MACOLA_COLUMNS.get(internal) or REAL_MACOLA_NAMES.get(internal, internal)


def macola_frame(rows: list) -> pd.DataFrame:
    """Shaped like the multilevel SQL explosion, using the loader's current column names."""
    out, stack = [], {0: (MODEL, "", 1.0)}
    for level, item, desc, qty, unit, extras in rows:
        parent, parent_path, parent_ext = stack[level - 1]
        path = f"{parent_path} > {item}" if parent_path else item
        ext = parent_ext * qty
        row = {
            _col("level"): str(level), _col("path"): path, _col("parent"): parent,
            _col("component"): item, _col("desc_1"): desc, _col("desc_2"): "",
            _col("qty_per_parent"): f"{qty:g}", _col("unit"): unit,
        }
        if MACOLA_COLUMNS.get("qty_extended"):
            row[MACOLA_COLUMNS["qty_extended"]] = f"{ext:g}"
        defaults = {"make_buy": "P", "stocked": "Y", "obsolete": "A", "start_date": "2020-01-01",
                    "end_date": "", "active_same_component": "1"}
        for key, value in {**defaults, **extras}.items():
            row[_col(key)] = value
        out.append(row)
        stack[level] = (item, path, ext)
    return pd.DataFrame(out)


def sap_frame(rows: list) -> pd.DataFrame:
    out = []
    for i, (mat, desc, qty, unit, ph, lvl, path) in enumerate(rows, start=1):
        out.append({
            "Order": "90000099", SAP_COLUMNS["material"]: mat.zfill(18) if mat.isdigit() else mat,
            SAP_COLUMNS["description"]: desc, "Plant": "9999", SAP_COLUMNS["qty"]: str(qty),
            SAP_COLUMNS["unit"]: unit, SAP_COLUMNS["reservation_item"]: str(i),
            SAP_COLUMNS["bom_item"]: f"{i * 10:04d}", SAP_COLUMNS["phantom"]: ph,
            SAP_COLUMNS["order_level"]: lvl, SAP_COLUMNS["order_path"]: path,
        })
    return pd.DataFrame(out)


# Lines shared by most cases so each BOM has some plain matches around the case.
_COMMON_M = [M(1, "70009001", "MOTOR", 1), M(1, "70009002", "BRACKET", 2)]
_COMMON_S = [S("70009001", "Motor", 1), S("70009002", "Bracket", 2)]

_HOUSINGS = []
for n in range(13):
    _HOUSINGS += [S(f"7081{n:04d}", f"Housing TST-{n:02d}", 1, phantom="X", level="1", path=str(n + 1)),
                  S(f"7001{n:04d}", f"Piston TST-{n:02d}", 4, level="1", path=str(n + 1))]

CASES = [
    KnownCase(
        "housings_13", "13 housing phantoms on one SAP order", "9.4.3",
        "Anomaly 'Same group type repeated' naming 13 housing phantoms",
        macola=_COMMON_M + [M(1, "70010000", "GRP,HSG,TST", 1, make_buy="M", stocked="N"),
                            M(2, "70010001", "HOUSING", 1), M(2, "70010002", "PISTON", 4)],
        sap=_COMMON_S + _HOUSINGS,
    ),
    KnownCase(
        "empty_phantom", "Expected phantom with no components in SAP", "9.4.3",
        "Anomaly 'Phantom with no components' for 70820000",
        macola=_COMMON_M,
        sap=_COMMON_S + [S("70820000", "Housing TST D34", 1, phantom="X", level="1", path="1"),
                         S("70009003", "Gasket", 1)],
    ),
    KnownCase(
        "empty_phantom_only", "Only the empty phantom is flagged, not a phantom with components", "9.4.3",
        "70820000 flagged empty; 70820100 (two components, same Order level/path) not flagged",
        macola=_COMMON_M,
        sap=_COMMON_S + [S("70820100", "Terminal box group", 1, phantom="X", level="1", path="1"),
                         S("70020101", "Terminal stud", 6, level="1", path="1"),
                         S("70020102", "Washer", 4, level="1", path="1"),
                         S("70820000", "Housing TST D34", 1, phantom="X", level="1", path="2")],
        needs="SAP rule",
    ),
    KnownCase(
        "phantom_linking", "SAP phantom components hang under their phantom", "9.4.1",
        "Components of 70820100 are level 2 under it; nothing 'Order path not resolved'",
        macola=_COMMON_M,
        sap=_COMMON_S + [S("70820100", "Terminal box group", 1, phantom="X", level="1", path="1"),
                         S("70020101", "Terminal stud", 6, level="1", path="1"),
                         S("70020102", "Washer", 4, level="1", path="1"),
                         S("70009003", "Gasket", 1)],
        needs="SAP rule",
    ),
    KnownCase(
        "empty_phantom_physical_part", "Empty SAP phantom on a physical part (nameplate, valve, label, paint)",
        "jacob 2026-12-03 / Layer 2",
        "High-severity anomaly for 70821000 (nameplate) separate from the empty housing phantom 70820000",
        macola=_COMMON_M + [M(1, "70021000", "NAMEPLATE", 1)],
        sap=_COMMON_S + [S("70821000", "Nameplate TST", 1, phantom="X", level="1", path="1"),
                         S("70820000", "Housing TST D34", 1, phantom="X", level="1", path="2")],
        needs="B",
    ),
    KnownCase(
        "piston_subassembly", "Piston/rod subassembly in Macola, single part in SAP", "9.4.3",
        "Anomaly 'Group in one system, single part in the other' for 70030000",
        macola=_COMMON_M + [M(1, "70030000", "ASSY,PSTN/ROD", 4, make_buy="M", stocked="Y"),
                            M(2, "70030001", "PISTON", 1), M(2, "70030002", "ROD,CONNECTING", 1)],
        sap=_COMMON_S + [S("70030000", "Piston/rod assy", 4)],
    ),
    KnownCase(
        "cylinder_head_grp", "Cylinder head GRP in Macola, one line in SAP", "9.4.3",
        "Anomaly 'Group in one system, single part in the other' for 70040000",
        macola=_COMMON_M + [M(1, "70040000", "GRP,CYL HEAD", 2, make_buy="M", stocked="N"),
                            M(2, "70040001", "CYLINDER HEAD", 1), M(2, "70040002", "GASKET,CYL HEAD", 1)],
        sap=_COMMON_S + [S("70040000", "Cylinder head TST", 2)],
    ),
    KnownCase(
        "screw_number", "M8x16 screw: different number, same place and qty", "9.4.3",
        "Layer 1: 70050006 Missing in SAP and 70050007 Missing in Macola",
        macola=_COMMON_M + [M(1, "70050000", "GRP,HSG", 1, make_buy="M", stocked="N"),
                            M(2, "70050001", "HOUSING", 1), M(2, "70050006", "SCREW,M8X16-10.9", 8)],
        sap=_COMMON_S + [S("70850000", "Housing complete", 1, phantom="X", level="1", path="1"),
                         S("70050001", "Housing casting", 1, level="1", path="1"),
                         S("70050007", "Screw M8x16-10.9", 8, level="1", path="1")],
    ),
    KnownCase(
        "screw_suggestion", "M8x16 screw pair offered as a suggestion (never auto-accepted)", "9.4.3 / B.3",
        "Part matching suggests 70050006 <-> 70050007; status is a suggestion, not a match",
        macola=_COMMON_M + [M(1, "70050000", "GRP,HSG", 1, make_buy="M", stocked="N"),
                            M(2, "70050001", "HOUSING", 1), M(2, "70050006", "SCREW,M8X16-10.9", 8)],
        sap=_COMMON_S + [S("70850000", "Housing complete", 1, phantom="X", level="1", path="1"),
                         S("70050001", "Housing casting", 1, level="1", path="1"),
                         S("70050007", "Screw M8x16-10.9", 8, level="1", path="1")],
        needs="B",
    ),
    KnownCase(
        "same_contents_group", "Same group contents under a different group number", "9.4.3 / B.1",
        "Group map: 70050000 vs 70850000 'Same contents, different number'",
        macola=_COMMON_M + [M(1, "70050000", "GRP,HSG", 1, make_buy="M", stocked="N"),
                            M(2, "70050001", "HOUSING", 1), M(2, "70050002", "GASKET", 2)],
        sap=_COMMON_S + [S("70850000", "Housing complete", 1, phantom="X", level="1", path="1"),
                         S("70050001", "Housing casting", 1, level="1", path="1"),
                         S("70050002", "Gasket", 2, level="1", path="1")],
        needs="B",
    ),
    KnownCase(
        "oil_ga_l", "Oil 0.7 GA in Macola vs 2.6 L in SAP", "9.4.3 / 9.2",
        "Layer 1: 70060000 'Converted match' (flagged, within 2 %)",
        macola=_COMMON_M + [M(1, "70060000", "OIL,POE", 0.7, "GA")],
        sap=_COMMON_S + [S("70060000", "Oil POE", "2,6", "L")],
    ),
    KnownCase(
        "dash_strip", "Macola number with a dash matches SAP number without", "9.6.1",
        "Layer 1: 70807235 'Match' (708072-35 vs 000000000070807235)",
        macola=_COMMON_M + [M(1, "708072-35", "VALVE", 1)],
        sap=_COMMON_S + [S("70807235", "Valve", 1)],
    ),
    KnownCase(
        "original_numbers_shown", "Both original numbers shown on the Layer 1 table", "9.6.1 / A.3",
        "Layer 1 row for 70807235 shows '708072-35' (Macola) and '000000000070807235' (SAP)",
        macola=_COMMON_M + [M(1, "708072-35", "VALVE", 1)],
        sap=_COMMON_S + [S("70807235", "Valve", 1)],
        needs="A",
    ),
    KnownCase(
        "overlapping_dates", "Same component active twice under one parent (overlapping dates)", "9.6.4",
        "Anomaly about overlapping effective dates for 70070001 under 70070000",
        macola=_COMMON_M + [M(1, "70070000", "GRP,TERMINAL", 1, make_buy="M", stocked="N"),
                            M(2, "70070001", "STUD", 2, start_date="2021-01-01", active_same_component="2"),
                            M(2, "70070001", "STUD", 2, start_date="2024-06-01", active_same_component="2")],
        sap=_COMMON_S + [S("70870000", "Terminal group", 1, phantom="X", level="1", path="1"),
                         S("70070001", "Stud", 2, level="1", path="1")],
        needs="A",
    ),
    KnownCase(
        "sap_part_inactive_in_macola", "SAP uses a part that is obsolete in Macola", "9.6.3",
        "Finding (not Match) for 70080000 that says it is inactive/obsolete in Macola",
        macola=_COMMON_M + [M(1, "70080000", "SEAL,OLD", 1, obsolete="O", end_date="2023-01-01")],
        sap=_COMMON_S + [S("70080000", "Seal", 1)],
        needs="A",
    ),
    KnownCase(
        "inactive_not_compared", "Obsolete Macola line kept but not compared in Layer 1", "9.6.3",
        "70080001 in 'All lines', not in Layer 1 (so no 'Missing in SAP')",
        macola=_COMMON_M + [M(1, "70080001", "SEAL,OLD", 1, obsolete="O", end_date="2023-01-01")],
        sap=_COMMON_S,
        needs="A",
    ),
    KnownCase(
        "grp_rule_disagree", "'GRP' in description but the phantom rule says no", "9.6.2",
        "Anomaly that the GRP signal and the M+N+components rule disagree for 70090000",
        macola=_COMMON_M + [M(1, "70090000", "GRP,SIGHT GLASS", 1, make_buy="M", stocked="Y"),
                            M(2, "70090001", "SIGHT GLASS", 1)],
        sap=_COMMON_S + [S("70090001", "Sight glass", 1)],
        needs="A",
    ),
]

BY_ID = {c.id: c for c in CASES}
