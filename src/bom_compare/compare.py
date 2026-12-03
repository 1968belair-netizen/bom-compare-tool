"""Layer 1 comparison (Phase 4): parts flattened through phantoms and subassemblies.

Every leaf line (a line with no components under it) of each BOM is summed per
part number and unit (extended quantity per one top model), then the two sides
are compared:

    Match                   same unit (or EA/PC) and same quantity
    Converted match         converted via the Unit map, within tolerance (flagged)
    Unit mismatch - review  units can't be converted (e.g. KG vs GA)
    Qty differs             quantities differ (after conversion if one applied)
    Missing in SAP          part only in Macola
    Missing in Macola       part only in SAP

A phantom with no components is a leaf, so it is compared like a part and
also listed as an anomaly. Non-leaf lines are not compared here (Layer 2) but
still appear in the 'All lines' sheet, so nothing is dropped.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .categories import categorize
from .units import KIND_EQUIVALENT, UnitMap, same_qty

MATCH = "Match"
CONVERTED_MATCH = "Converted match"
UNIT_MISMATCH = "Unit mismatch – review"
QTY_DIFFERS = "Qty differs"
MISSING_IN_SAP = "Missing in SAP"
MISSING_IN_MACOLA = "Missing in Macola"

STATUS_ORDER = [MISSING_IN_SAP, MISSING_IN_MACOLA, QTY_DIFFERS, UNIT_MISMATCH, CONVERTED_MATCH, MATCH]
SEVERITY = {
    MATCH: "",
    CONVERTED_MATCH: "Review",
    UNIT_MISMATCH: "High",
    QTY_DIFFERS: "High",
    MISSING_IN_SAP: "High",
    MISSING_IN_MACOLA: "High",
}

LAYER1_COLUMNS = [
    "Status",
    "Severity",
    "Part",
    "Category",
    "Macola description",
    "Macola qty",
    "Macola unit",
    "SAP description",
    "SAP qty",
    "SAP unit",
    "SAP qty in Macola unit",
    "Difference",
    "Note",
    "Macola paths",
    "SAP paths",
    "Macola lines",
    "SAP lines",
]


@dataclass
class Layer1Result:
    table: pd.DataFrame
    leaf_counts: dict = field(default_factory=dict)


def _side(lines: pd.DataFrame) -> dict:
    """part -> {'units': {unit: qty}, 'desc', 'paths', 'line_ids'} over leaf lines."""
    leaves = lines[~lines["has_children"]]
    out: dict = {}
    for _, r in leaves.iterrows():
        d = out.setdefault(
            r["part"], {"units": {}, "desc": r["description"], "paths": [], "line_ids": [], "inactive": 0}
        )
        d["inactive"] += bool(r["is_inactive"])
        d["units"][r["unit"]] = d["units"].get(r["unit"], 0.0) + float(r["qty_extended"])
        d["paths"].append(r["path"])
        d["line_ids"].append(int(r["line_id"]))
        if not d["desc"] and r["description"]:
            d["desc"] = r["description"]
    return out


def _fmt_units(units: dict) -> tuple:
    if len(units) == 1:
        (u, q), = units.items()
        return q, u
    return " + ".join(f"{q:g}" for q in units.values()), " + ".join(units)


def compare_layer1(macola: pd.DataFrame, sap: pd.DataFrame, unit_map: UnitMap | None = None) -> Layer1Result:
    unit_map = unit_map or UnitMap()
    m_side, s_side = _side(macola), _side(sap)
    rows = []
    for part in sorted(set(m_side) | set(s_side)):
        m, s = m_side.get(part), s_side.get(part)
        row = {c: "" for c in LAYER1_COLUMNS}
        row["Part"] = part
        if m:
            row["Macola qty"], row["Macola unit"] = _fmt_units(m["units"])
            row["Macola description"] = m["desc"]
            row["Macola paths"] = "\n".join(m["paths"])
            row["Macola lines"] = ", ".join(map(str, m["line_ids"]))
        if s:
            row["SAP qty"], row["SAP unit"] = _fmt_units(s["units"])
            row["SAP description"] = s["desc"]
            row["SAP paths"] = "\n".join(s["paths"])
            row["SAP lines"] = ", ".join(map(str, s["line_ids"]))
        row["Category"] = categorize(row["Macola description"] or row["SAP description"])

        if m and not s:
            row["Status"] = MISSING_IN_SAP
        elif s and not m:
            row["Status"] = MISSING_IN_MACOLA
        else:
            _judge(row, m["units"], s["units"], unit_map)
        if s and not m and any(sap.loc[sap["line_id"].isin(s["line_ids"]), "is_phantom"]):
            row["Note"] = (row["Note"] + " " if row["Note"] else "") + "SAP phantom with no components."
        for side_name, d in (("Macola", m), ("SAP", s)):
            if d and d["inactive"]:
                row["Note"] = (row["Note"] + " " if row["Note"] else "") + (
                    f"{d['inactive']} of {len(d['line_ids'])} {side_name} line(s) marked obsolete/inactive."
                )
        row["Severity"] = SEVERITY[row["Status"]]
        rows.append(row)

    table = pd.DataFrame(rows, columns=LAYER1_COLUMNS)
    table["_o"] = table["Status"].map(STATUS_ORDER.index)
    table = table.sort_values(["_o", "Part"], kind="stable").drop(columns="_o").reset_index(drop=True)
    counts = {
        "Macola leaf lines": int((~macola["has_children"]).sum()),
        "SAP leaf lines": int((~sap["has_children"]).sum()),
    }
    return Layer1Result(table=table, leaf_counts=counts)


def _judge(row: dict, m_units: dict, s_units: dict, unit_map: UnitMap) -> None:
    if len(m_units) > 1 or len(s_units) > 1:
        row["Status"] = UNIT_MISMATCH
        row["Note"] = "Same part appears in more than one unit on one side; can't sum."
        return
    (mu, mq), = m_units.items()
    (su, sq), = s_units.items()
    conv = unit_map.lookup(su, mu)  # SAP qty -> Macola unit
    if conv is None:
        row["Status"] = UNIT_MISMATCH
        row["Note"] = f"No allowed conversion between {su or '(blank)'} and {mu or '(blank)'}."
        return
    sq_conv = sq * conv.factor
    row["SAP qty in Macola unit"] = round(sq_conv, 6)
    row["Difference"] = round(sq_conv - mq, 6)
    if conv.kind == KIND_EQUIVALENT:
        row["Status"] = MATCH if same_qty(mq, sq_conv) else QTY_DIFFERS
        if mu != su:
            row["Note"] = f"{mu} = {su} (Unit map)."
        return
    note = f"Converted {su}→{mu} ×{conv.factor:g} (Unit map)."
    if same_qty(mq, sq_conv) or (mq and abs(sq_conv - mq) / abs(mq) <= unit_map.tolerance):
        row["Status"] = CONVERTED_MATCH
        row["Note"] = note + f" Within ±{unit_map.tolerance:.0%}."
    else:
        row["Status"] = QTY_DIFFERS
        row["Note"] = note + f" Outside ±{unit_map.tolerance:.0%}."
