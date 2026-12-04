"""Layer 1 comparison (Phase 4): parts flattened through phantoms and subassemblies.

Only ACTIVE lines are compared (plan 9.6.3). Every active leaf line (an active
line with no active components under it) of each BOM is summed per match key
(normalize.match_key) and unit (extended quantity per one top model), then the
two sides are compared:

    Match                   same unit (or EA/PC) and same quantity
    Converted match         converted via the Unit map, within tolerance (flagged)
    Unit mismatch - review  units can't be converted (e.g. KG vs GA)
    Qty differs             quantities differ (after conversion if one applied)
    Missing in SAP          part only in Macola
    Missing in Macola       part only in SAP
    Inactive in Macola      part in SAP, but every Macola line with it is inactive
                            (obsolete, out of date on the as-of date, or under an
                            inactive parent): a finding (plan 9.6.3)

A phantom with no components is a leaf, so it is compared like a part and
also listed as an anomaly. Non-leaf and inactive lines are not compared here
(groups: Layer 2; inactive: the "Inactive in Macola" sheet) but stay in the
line table, so nothing is dropped. `layer1_leaf_ids()` says which lines Layer 1
must account for; the no-drop check uses it.

"Part" is the match key. "Macola number" / "SAP number" show each system's
number as given (Macola with dashes, SAP with leading zeros).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from . import parttypes
from .categories import categorize
from .units import KIND_EQUIVALENT, UnitMap, same_qty

MATCH = "Match"
CONVERTED_MATCH = "Converted match"
UNIT_MISMATCH = "Unit mismatch – review"
QTY_DIFFERS = "Qty differs"
MISSING_IN_SAP = "Missing in SAP"
MISSING_IN_MACOLA = "Missing in Macola"
INACTIVE_IN_MACOLA = "Inactive in Macola"

STATUS_ORDER = [MISSING_IN_SAP, MISSING_IN_MACOLA, INACTIVE_IN_MACOLA, QTY_DIFFERS, UNIT_MISMATCH, CONVERTED_MATCH, MATCH]
SEVERITY = {
    MATCH: "",
    CONVERTED_MATCH: "Review",
    UNIT_MISMATCH: "High",
    QTY_DIFFERS: "High",
    MISSING_IN_SAP: "High",
    MISSING_IN_MACOLA: "High",
    INACTIVE_IN_MACOLA: "High",
}

LAYER1_COLUMNS = [
    "Status",
    "Severity",
    "Part",
    "Macola number",
    "SAP number",
    "Category",
    "Part type",
    "Macola description",
    "Replaced by (from description)",
    "Macola qty",
    "Macola unit",
    "SAP description",
    "SAP qty",
    "SAP unit",
    "SAP qty in Macola unit",
    "Difference",
    "Note",
    "Reason (Jacob)",  # editable on 'Parts compared' for obsolete-part findings, read back next run
    "Macola paths",
    "SAP paths",
    "Macola lines",
    "SAP lines",
    "Macola inactive lines",
]


@dataclass
class Layer1Result:
    table: pd.DataFrame
    leaf_counts: dict = field(default_factory=dict)


def layer1_leaves(lines: pd.DataFrame) -> pd.DataFrame:
    """Active lines with no active line under them: what Layer 1 compares."""
    active = lines[~lines["is_inactive"].astype(bool)]
    active_parents = set(active["parent_line_id"].dropna().astype(int))
    return active[~active["line_id"].astype(int).isin(active_parents)]


def layer1_leaf_ids(lines: pd.DataFrame) -> set:
    """Line ids Layer 1 must list exactly once (for the no-drop check)."""
    return set(layer1_leaves(lines)["line_id"].astype(int))


def _numbers(values) -> str:
    """Distinct original numbers in input order, joined."""
    return ", ".join(dict.fromkeys(str(v) for v in values if str(v)))


def _side(lines: pd.DataFrame) -> dict:
    """part -> {'units': {unit: qty}, 'desc', 'paths', 'line_ids', 'numbers'} over Layer 1 leaves."""
    out: dict = {}
    for _, r in layer1_leaves(lines).iterrows():
        d = out.setdefault(
            r["part"], {"units": {}, "desc": r["description"], "paths": [], "line_ids": [], "numbers": []}
        )
        d["numbers"].append(r["part_original"])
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


def compare_layer1(macola: pd.DataFrame, sap: pd.DataFrame, unit_map: UnitMap | None = None,
                   vocab: parttypes.Vocabulary | None = None) -> Layer1Result:
    """vocab: part types for the 'Part type' / 'Category' columns (matching aids only; descriptions
    are shown as given)."""
    unit_map = unit_map or UnitMap()
    vocab = vocab or parttypes.default()
    m_side, s_side = _side(macola), _side(sap)
    m_inactive = macola[macola["is_inactive"].astype(bool)]
    rows = []
    for part in sorted(set(m_side) | set(s_side)):
        m, s = m_side.get(part), s_side.get(part)
        row = {c: "" for c in LAYER1_COLUMNS}
        row["Part"] = part
        inactive = m_inactive[m_inactive["part"] == part]
        if m:
            row["Macola number"] = _numbers(m["numbers"])
        elif len(inactive):
            row["Macola number"] = _numbers(inactive["part_original"])
        if s:
            row["SAP number"] = _numbers(s["numbers"])
        if len(inactive):
            row["Macola inactive lines"] = ", ".join(map(str, inactive["line_id"].astype(int)))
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
        shown = row["Macola description"] or row["SAP description"]
        row["Part type"] = vocab.part_type(shown) or (vocab.part_type(row["SAP description"])
                                                       if row["SAP description"] else "")
        row["Category"] = categorize(shown, row["Part type"])

        if m and not s:
            row["Status"] = MISSING_IN_SAP
        elif s and not m and len(inactive):
            row["Status"] = INACTIVE_IN_MACOLA
            reasons = _numbers(inactive["inactive_reason"])
            row["Macola description"] = inactive.iloc[0]["description"]
            row["Note"] = f"In SAP, but inactive in Macola: {reasons}."
        elif s and not m:
            row["Status"] = MISSING_IN_MACOLA
        else:
            _judge(row, m["units"], s["units"], unit_map)
        repl = parttypes.obsolete_note(row["Macola description"]).replaced_by
        row["Replaced by (from description)"] = ", ".join(repl)
        if s and not m and any(sap.loc[sap["line_id"].isin(s["line_ids"]), "is_phantom"]):
            row["Note"] = (row["Note"] + " " if row["Note"] else "") + "SAP phantom with no components."
        if m and len(inactive):
            row["Note"] = (row["Note"] + " " if row["Note"] else "") + (
                f"{len(inactive)} more Macola line(s) inactive, not compared."
            )
        row["Severity"] = SEVERITY[row["Status"]]
        rows.append(row)

    table = pd.DataFrame(rows, columns=LAYER1_COLUMNS)
    table["_o"] = table["Status"].map(STATUS_ORDER.index)
    table = table.sort_values(["_o", "Part"], kind="stable").drop(columns="_o").reset_index(drop=True)
    counts = {
        "Macola leaf lines": len(layer1_leaf_ids(macola)),
        "SAP leaf lines": len(layer1_leaf_ids(sap)),
        "Macola inactive lines": int(macola["is_inactive"].astype(bool).sum()),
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
