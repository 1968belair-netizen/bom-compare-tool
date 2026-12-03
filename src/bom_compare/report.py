"""Build the comparison and write the management workbook (plan section 5, Phase 4).

Sheet order (management reads the first two; the rest is detail and input for the next run):

    Summary             counts by status and severity, top findings, validation-gate status
    Side by side        Macola left, SAP right, indented by level, aligned on matched parts
    Parts compared      Layer 1: every part flattened through groups, one row per part
    Discrepancies       Layer 1 rows that are not a plain Match
    Group map           Layer 2: groups matched by contents (filled once Layer 2 is built in)
    Unmatched parts     parts on one side only, with suggested matches to confirm
    Anomalies           empty phantoms, qty 0, REPLACED BY, duplicates, repeated groups ...
    Inactive in Macola  inactive / out-of-date Macola lines (not compared, never dropped)
    All lines           every input line from both systems, exactly once
    Cross-reference     user-confirmed Macola <-> SAP numbers (edited, read back next run)
    Overrides           user phantom yes/no overrides (edited, read back next run)
    Unit map            unit conversions (edited, read back next run)
    Run info            settings, inputs, line checks, warnings

The no-silent-drops check (plan 9.4 step 4) runs on every comparison and stops
the run if any input line is missing or listed twice.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties

from . import __version__
from .anomalies import ANOMALY_COLUMNS, find_anomalies, structure_differences
from .compare import (
    CONVERTED_MATCH,
    INACTIVE_IN_MACOLA,
    LAYER1_COLUMNS,
    MATCH,
    MISSING_IN_MACOLA,
    MISSING_IN_SAP,
    QTY_DIFFERS,
    SEVERITY,
    UNIT_MISMATCH,
    compare_layer1,
    layer1_leaf_ids,
)
from . import order_issues
from .normalize import normalize_part
from .units import UNIT_MAP_COLUMNS, UnitMap

# ---------------------------------------------------------------- sheet names

SUMMARY = "Summary"
SIDE_BY_SIDE = "Side by side"
PARTS = "Parts compared"
DISCREPANCIES = "Discrepancies"
GROUP_MAP = "Group map"
UNMATCHED = "Unmatched parts"
ANOMALIES = "Anomalies"
INACTIVE = "Inactive in Macola"
ALL_LINES = "All lines"
CROSSREF = "Cross-reference"
OVERRIDES = "Overrides"
UNIT_MAP = "Unit map"
RUN_INFO = "Run info"

SHEET_ORDER = [SUMMARY, SIDE_BY_SIDE, PARTS, DISCREPANCIES, GROUP_MAP, UNMATCHED, ANOMALIES,
               INACTIVE, ALL_LINES, CROSSREF, OVERRIDES, UNIT_MAP, RUN_INFO]

SHEET_GUIDE = [
    (SIDE_BY_SIDE, "Both BOMs as trees: Macola left, SAP right, matched parts on the same row."),
    (PARTS, "Every part, flattened through groups and subassemblies, quantity per one model."),
    (DISCREPANCIES, "The rows of 'Parts compared' that are not a plain Match."),
    (GROUP_MAP, "Groups (phantoms) matched by their contents. Grouping differences are 'Review'."),
    (UNMATCHED, "Parts found on one side only, with suggested matches to confirm."),
    (ANOMALIES, "Data problems in either BOM: empty phantoms, qty 0, duplicates, repeated groups ..."),
    (INACTIVE, "Macola lines that are obsolete or out of date on the as-of date. Not compared."),
    (ALL_LINES, "Every input line from both systems, exactly once (the audit trail)."),
    (CROSSREF, "Confirmed Macola = SAP number pairs. Edit, then use this report as 'previous report'."),
    (OVERRIDES, "Phantom yes/no corrections. Edit, then use this report as 'previous report'."),
    (UNIT_MAP, "Allowed unit conversions. Edit, then use this report as 'previous report'."),
    (RUN_INFO, "Inputs, settings, line checks and warnings for this run."),
]

# ---------------------------------------------------------------- columns

ALL_LINES_COLUMNS = [
    "Source", "Line", "Input row", "Level", "Number as given", "Part (matching key)", "Description",
    "Qty on line", "Qty per model", "Unit", "Phantom", "Phantom evidence", "Has components",
    "Start date", "End date", "Inactive", "Inactive reason", "Path", "Role",
]

SIDE_COLUMNS = [
    "Lvl", "Macola number", "Macola description", "Macola qty on line", "Macola qty per model",
    "Macola unit", "Macola type",
    "Lvl ", "SAP number", "SAP description", "SAP qty on line", "SAP qty per model", "SAP unit", "SAP type",
    "Status", "Note", "Macola line", "SAP line",
]
SIDE_MACOLA = SIDE_COLUMNS[:7]
SIDE_SAP = SIDE_COLUMNS[7:14]

ANOMALY_SHEET_COLUMNS = ANOMALY_COLUMNS[:2] + ["Severity"] + ANOMALY_COLUMNS[2:]

INACTIVE_COLUMNS = [
    "Level", "Macola number", "Description", "Qty on line", "Unit", "Start date", "End date",
    "Reason", "In SAP (active)", "Finding", "Path", "Line",
]

GROUP_MAP_COLUMNS = [
    "Macola group", "Macola number", "SAP group", "SAP number", "Status", "Severity",
    "Macola type", "SAP type", "Detail",
]
PART_MATCH_COLUMNS = ["Macola part", "SAP part", "Method", "Confidence", "Status", "Detail"]

UNMATCHED_COLUMNS = [
    "Only in", "Part", "Number as given", "Description", "Qty per model", "Unit", "Category",
    "Suggested match", "Suggestion detail", "Confirm (Y/N)", "Paths",
]

# Default editable sheets. Layer 2 (overrides.py) may define its own; those win.
CROSSREF_COLUMNS = ["Macola part", "SAP part", "Confirmed", "Source", "Note"]
OVERRIDE_COLUMNS = ["Source", "Part", "Phantom", "Note"]

# Row status on 'Side by side' that are not Layer 1 statuses
GROUP_SAME = "Group – same number"
TYPE_DIFFERS = "Type differs – review"
GROUP_ONLY_MACOLA = "Group only in Macola"
GROUP_ONLY_SAP = "Group only in SAP"
EXTRA_LINE = "Extra line – review"

# ---------------------------------------------------------------- colours

GREEN, YELLOW, ORANGE, RED, BLUE, GREY = "C6EFCE", "FFF2CC", "F8CBAD", "FFC7CE", "DDEBF7", "E7E6E6"
HEADER_FILL = "1F4E78"
MACOLA_HEAD = "2F5597"
SAP_HEAD = "548235"
BANNER_RED = "C00000"
BANNER_GREEN = "375623"

STATUS_FILL = {
    MATCH: GREEN,
    CONVERTED_MATCH: YELLOW,
    UNIT_MISMATCH: ORANGE,
    QTY_DIFFERS: ORANGE,
    MISSING_IN_SAP: RED,
    MISSING_IN_MACOLA: RED,
    INACTIVE_IN_MACOLA: RED,
    order_issues.OTHER_MODEL: GREY,
    GROUP_SAME: BLUE,
    TYPE_DIFFERS: YELLOW,
    GROUP_ONLY_MACOLA: RED,
    GROUP_ONLY_SAP: RED,
    EXTRA_LINE: YELLOW,
}
SEVERITY_FILL = {"High": RED, "Review": YELLOW, "": GREEN}

LEGEND = [
    (GREEN, "Match", "Same part, same quantity per model (EA = PC)."),
    (YELLOW, "Review", "Converted unit, grouping or type difference: a person should look."),
    (ORANGE, "Quantity / unit differs", "Same part, different quantity, or units that can't be converted."),
    (RED, "Missing", "Part or group found in one system only."),
    (BLUE, "Group row", "Group / phantom / subassembly header; its parts are compared one by one."),
]

STATUS_MEANING = {
    MATCH: "Same part, same quantity per model.",
    CONVERTED_MATCH: "Same after a Unit map conversion (e.g. GA to L); flagged to check.",
    UNIT_MISMATCH: "Units can't be converted (e.g. KG vs GAL).",
    QTY_DIFFERS: "Same part, different quantity per model.",
    MISSING_IN_SAP: "In Macola only.",
    MISSING_IN_MACOLA: "In SAP only.",
    INACTIVE_IN_MACOLA: "In SAP, but inactive or out of date in Macola.",
}

NOT_VALIDATED = "NOT VALIDATED: not for management. The plan 9.4 validation gate has not been passed."


class NoSilentDropsError(AssertionError):
    """Raised when an input line does not appear exactly once in the output."""


@dataclass
class ComparisonRun:
    side_by_side: pd.DataFrame  # Layer 1 table (sheet 'Parts compared'); name kept for callers
    discrepancies: pd.DataFrame
    anomalies: pd.DataFrame
    all_lines: pd.DataFrame
    unit_map: UnitMap
    run_info: list = field(default_factory=list)  # (label, value)
    tree: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=SIDE_COLUMNS))
    inactive: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=INACTIVE_COLUMNS))
    group_map: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=GROUP_MAP_COLUMNS))
    unmatched: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=UNMATCHED_COLUMNS))
    crossref: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=CROSSREF_COLUMNS))
    overrides: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=OVERRIDE_COLUMNS))
    summary: dict = field(default_factory=dict)
    validation: str = NOT_VALIDATED
    validated: bool = False
    layer2_built: bool = False
    other_model: list = field(default_factory=list)  # order_issues.OtherModelPhantom

    @property
    def other_model_line_count(self) -> int:
        return sum(p.line_count for p in self.other_model)

    @property
    def layer1(self) -> pd.DataFrame:
        return self.side_by_side


# ---------------------------------------------------------------- helpers on the line table

def _get(r, name, default=""):
    """Read an optional line-table column (Package A adds some later)."""
    v = r.get(name, default) if hasattr(r, "get") else default
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return default
    try:
        if pd.isna(v):
            return default
    except (TypeError, ValueError):
        pass
    return v


def _number_as_given(r) -> str:
    return str(_get(r, "part_original", "") or _get(r, "part_raw", "") or r["part"])


def _date_text(v) -> str:
    if v in ("", None):
        return ""
    if isinstance(v, (_dt.date, _dt.datetime, pd.Timestamp)):
        return v.strftime("%Y-%m-%d")
    return str(v)


def inactive_line_ids(lines: pd.DataFrame) -> set:
    """Lines marked inactive, plus every line under an inactive parent."""
    if lines.empty:
        return set()
    flagged = set(lines.loc[lines["is_inactive"].astype(bool), "line_id"].astype(int))
    parent = {int(r["line_id"]): (None if r["parent_line_id"] is None or pd.isna(r["parent_line_id"])
                                  else int(r["parent_line_id"])) for _, r in lines.iterrows()}
    out = set()
    for lid in parent:
        cur = lid
        while cur is not None:
            if cur in flagged:
                out.add(lid)
                break
            cur = parent.get(cur)
    return out


def _tree_order(lines: pd.DataFrame) -> list:
    """Line ids depth-first: each parent followed by its children, children in input order."""
    kids: dict = {}
    roots = []
    for _, r in lines.sort_values("line_id").iterrows():
        p = r["parent_line_id"]
        if p is None or pd.isna(p):
            roots.append(int(r["line_id"]))
        else:
            kids.setdefault(int(p), []).append(int(r["line_id"]))
    order, known = [], set(lines["line_id"].astype(int))
    stack = list(reversed(roots))
    while stack:
        lid = stack.pop()
        order.append(lid)
        stack.extend(reversed(kids.get(lid, [])))
    # lines whose parent id is unknown (should not happen) still appear, at the end
    seen = set(order)
    order += [lid for lid in sorted(known) if lid not in seen]
    return order


def _macola_type(r) -> str:
    if r["has_children"]:
        return "Group" if r["is_phantom"] else "Subassembly"
    return "Phantom (empty)" if r["is_phantom"] else "Part"


def _sap_type(r) -> str:
    if r["is_phantom"]:
        return "Phantom" if r["has_children"] else "Phantom (empty)"
    return "Part"


# ---------------------------------------------------------------- Side by side (tree alignment)

def _accepted_pairs(part_matches: pd.DataFrame | None) -> dict:
    """Macola part -> SAP part for exact and user-confirmed cross-reference matches."""
    pairs: dict = {}
    if part_matches is None or part_matches.empty:
        return pairs
    for _, r in part_matches.iterrows():
        method = str(r.get("Method", "")).lower()
        status = str(r.get("Status", "")).lower()
        if not (method.startswith("exact") or method.startswith("cross")):
            continue
        if any(w in status for w in ("conflict", "suggest", "reject")):
            continue
        m, s = str(r.get("Macola part", "")), str(r.get("SAP part", ""))
        if m and s:
            pairs.setdefault(m, s)
    return pairs


def _group_pairs(group_map: pd.DataFrame | None) -> dict:
    """Macola group key -> (SAP group key, status, detail) for one-to-one rows of the Group map."""
    out: dict = {}
    if group_map is None or group_map.empty:
        return out
    for _, r in group_map.iterrows():
        m, s = str(r.get("Macola number", "") or ""), str(r.get("SAP number", "") or "")
        if not m or not s or ";" in m or ";" in s:
            continue
        mk = normalize_part(m, strip_dashes=True)
        sk = normalize_part(s, strip_dashes=True, strip_leading_zeros=True)
        out[mk] = (sk, str(r.get("Status", "")), str(r.get("Detail", "")))
    return out


def build_side_by_side(macola: pd.DataFrame, sap: pd.DataFrame, layer1: pd.DataFrame,
                       part_matches: pd.DataFrame | None = None,
                       macola_inactive: set | None = None,
                       group_map: pd.DataFrame | None = None,
                       other_model: list | None = None) -> pd.DataFrame:
    """Align the two trees on matched parts.

    Walks the Macola tree depth-first. Each Macola line is paired with an unused
    SAP line of the same part (exact number after normalizing, or a confirmed
    cross-reference), preferring one whose parent is paired with the Macola
    line's parent. Unpaired SAP lines are placed in SAP order next to their
    neighbours. Every active line of both BOMs appears exactly once.
    """
    macola_inactive = macola_inactive or set()
    m_lines = macola[~macola["line_id"].astype(int).isin(macola_inactive)]
    m_by_id = {int(r["line_id"]): r for _, r in m_lines.iterrows()}
    s_by_id = {int(r["line_id"]): r for _, r in sap.iterrows()}
    s_order = _tree_order(sap) if not sap.empty else []
    s_pos = {lid: i for i, lid in enumerate(s_order)}
    s_by_part: dict = {}
    other = {lid: p for p in (other_model or []) for lid in p.line_ids}
    for lid in s_order:
        if lid not in other:  # never pair a Macola line with a line from another model's phantom
            s_by_part.setdefault(str(s_by_id[lid]["part"]), []).append(lid)

    xref = _accepted_pairs(part_matches)
    gpairs = _group_pairs(group_map)
    for mk, (sk, _st, _d) in gpairs.items():
        xref.setdefault(mk, sk)
    l1_status = dict(zip(layer1["Part"].astype(str), layer1["Status"])) if not layer1.empty else {}
    l1_note = dict(zip(layer1["Part"].astype(str), layer1["Note"])) if not layer1.empty else {}

    pair: dict = {}  # macola line -> sap line
    used: set = set()
    m_order = [lid for lid in _tree_order(macola) if lid in m_by_id] if not macola.empty else []
    for mid in m_order:
        r = m_by_id[mid]
        key = str(r["part"])
        cands = [s for s in s_by_part.get(key, []) + s_by_part.get(xref.get(key, ""), []) if s not in used]
        if not cands:
            continue
        mp = r["parent_line_id"]
        want_parent = pair.get(int(mp)) if mp is not None and not pd.isna(mp) else None
        best = next((s for s in cands if _parent(s_by_id[s]) == want_parent), cands[0])
        pair[mid] = best
        used.add(best)

    rows = []
    j = 0  # next SAP position not yet passed
    emitted_sap: set = set()

    def emit_sap_only(upto: int):
        nonlocal j
        while j < upto:
            sid = s_order[j]
            if sid not in used and sid not in emitted_sap:
                row = _side_row(None, s_by_id[sid], l1_status, l1_note)
                if sid in other:
                    row[SIDE_COLUMNS.index("Status")] = order_issues.OTHER_MODEL
                    row[SIDE_COLUMNS.index("Note")] = (f"From phantom {other[sid].number} ({other[sid].model}); "
                                                       "not compared.")
                rows.append(row)
                emitted_sap.add(sid)
            j += 1

    for mid in m_order:
        sid = pair.get(mid)
        if sid is not None and s_pos[sid] >= j:
            emit_sap_only(s_pos[sid])
            j = s_pos[sid] + 1
        row = _side_row(m_by_id[mid], s_by_id[sid] if sid is not None else None, l1_status, l1_note)
        g = gpairs.get(str(m_by_id[mid]["part"]))
        if sid is not None and g and row[SIDE_COLUMNS.index("Status")] in (GROUP_SAME, TYPE_DIFFERS):
            row[SIDE_COLUMNS.index("Status")] = f"Group: {g[1]}" if g[1] else GROUP_SAME
            row[SIDE_COLUMNS.index("Note")] = g[2] or row[SIDE_COLUMNS.index("Note")]
        rows.append(row)
        if sid is not None:
            emitted_sap.add(sid)
    emit_sap_only(len(s_order))
    return pd.DataFrame(rows, columns=SIDE_COLUMNS)


def _parent(r):
    p = r["parent_line_id"]
    return None if p is None or pd.isna(p) else int(p)


def _side_row(m, s, l1_status: dict, l1_note: dict) -> list:
    row = {c: "" for c in SIDE_COLUMNS}
    if m is not None:
        row.update({
            "Lvl": int(m["level"]), "Macola number": _number_as_given(m), "Macola description": m["description"],
            "Macola qty on line": float(m["qty_per_parent"]), "Macola qty per model": float(m["qty_extended"]),
            "Macola unit": m["unit"], "Macola type": _macola_type(m), "Macola line": int(m["line_id"]),
        })
    if s is not None:
        row.update({
            "Lvl ": int(s["level"]), "SAP number": _number_as_given(s), "SAP description": s["description"],
            "SAP qty on line": float(s["qty_per_parent"]), "SAP qty per model": float(s["qty_extended"]),
            "SAP unit": s["unit"], "SAP type": _sap_type(s), "SAP line": int(s["line_id"]),
        })
    row["Status"], row["Note"] = _row_status(m, s, l1_status, l1_note)
    return [row[c] for c in SIDE_COLUMNS]


def _row_status(m, s, l1_status: dict, l1_note: dict) -> tuple:
    m_group = m is not None and bool(m["has_children"])
    s_group = s is not None and bool(s["has_children"])
    if m is not None and s is not None:
        if m_group and s_group:
            return GROUP_SAME, "Contents compared part by part (see 'Parts compared' / 'Group map')."
        if m_group != s_group:
            where = "Macola" if m_group else "SAP"
            other = "SAP" if m_group else "Macola"
            return TYPE_DIFFERS, f"Has components in {where}; single line in {other}."
        key = str(m["part"])
        note = l1_note.get(key, "")
        if abs(float(m["qty_extended"]) - float(s["qty_extended"])) > 1e-9 and m["unit"] == s["unit"]:
            note = ((note + " ") if note else "") + (
                "Quantities on these two lines differ; the part's total per model is judged on 'Parts compared'.")
        return l1_status.get(key, ""), note
    r = m if m is not None else s
    if m_group or s_group:
        return (GROUP_ONLY_MACOLA if m is not None else GROUP_ONLY_SAP), "No group with this number on the other side."
    key = str(r["part"])
    status = l1_status.get(key, "")
    if status in (MISSING_IN_SAP, MISSING_IN_MACOLA):
        return status, l1_note.get(key, "")
    side = "Macola" if m is not None else "SAP"
    return EXTRA_LINE, (f"{side} has more lines of this part than the other system; "
                        f"overall result for the part: {status or 'see Parts compared'}.")


# ---------------------------------------------------------------- other tables

def _all_lines(macola: pd.DataFrame, sap: pd.DataFrame, macola_inactive: set,
               other_model: list | None = None) -> pd.DataFrame:
    other = {lid: p for p in (other_model or []) for lid in p.line_ids}
    rows = []
    for _, r in pd.concat([macola, sap], ignore_index=True).iterrows():
        inactive = r["source"] == "Macola" and int(r["line_id"]) in macola_inactive
        if r["source"] == "SAP" and int(r["line_id"]) in other:
            role = f"{order_issues.OTHER_MODEL}: {other[int(r['line_id'])].model}"
        elif inactive:
            role = "Inactive in Macola (not compared)"
        elif r["has_children"]:
            role = "Group (flattened)"
        else:
            role = "Part (compared)"
        reason = _get(r, "inactive_reason", "")
        if inactive and not reason:
            reason = "Marked obsolete/inactive" if bool(r["is_inactive"]) else "Under an inactive parent"
        rows.append([
            r["source"], int(r["line_id"]), int(r["input_row"]), int(r["level"]), _number_as_given(r), r["part"],
            r["description"], r["qty_per_parent"], r["qty_extended"], r["unit"],
            "Yes" if r["is_phantom"] else "", r["phantom_evidence"], "Yes" if r["has_children"] else "",
            _date_text(_get(r, "start_date", "")), _date_text(_get(r, "end_date", "")),
            "Yes" if inactive or bool(r["is_inactive"]) else "", reason, r["path"], role,
        ])
    return pd.DataFrame(rows, columns=ALL_LINES_COLUMNS)


def _inactive_table(macola: pd.DataFrame, sap: pd.DataFrame, macola_inactive: set) -> pd.DataFrame:
    sap_parts = set(sap["part"].astype(str)) if not sap.empty else set()
    rows = []
    for _, r in macola[macola["line_id"].astype(int).isin(macola_inactive)].sort_values("line_id").iterrows():
        in_sap = str(r["part"]) in sap_parts
        reason = _get(r, "inactive_reason", "") or (
            "Marked obsolete/inactive" if bool(r["is_inactive"]) else "Under an inactive parent")
        rows.append([
            int(r["level"]), _number_as_given(r), r["description"], r["qty_per_parent"], r["unit"],
            _date_text(_get(r, "start_date", "")), _date_text(_get(r, "end_date", "")), reason,
            "Yes" if in_sap else "",
            "SAP uses a part that is inactive in Macola" if in_sap else "",
            r["path"], int(r["line_id"]),
        ])
    return pd.DataFrame(rows, columns=INACTIVE_COLUMNS)


def _unmatched(layer1: pd.DataFrame, macola: pd.DataFrame, sap: pd.DataFrame,
               part_matches: pd.DataFrame | None) -> pd.DataFrame:
    sugg: dict = {}
    if part_matches is not None and not part_matches.empty:
        for _, r in part_matches.iterrows():
            if "suggest" not in (str(r.get("Method", "")) + str(r.get("Status", ""))).lower():
                continue
            m, s = str(r.get("Macola part", "")), str(r.get("SAP part", ""))
            detail = str(r.get("Detail", ""))
            conf = r.get("Confidence", "")
            text = f"{detail} (confidence {conf})" if conf not in ("", None) else detail
            if m:
                sugg.setdefault(("Macola", m), []).append((s, text))
            if s:
                sugg.setdefault(("SAP", s), []).append((m, text))
    given = {}
    for frame in (macola, sap):
        for _, r in frame.iterrows():
            given.setdefault((r["source"], str(r["part"])), _number_as_given(r))
    rows = []
    for _, r in layer1[layer1["Status"].isin([MISSING_IN_SAP, MISSING_IN_MACOLA])].iterrows():
        side = "Macola" if r["Status"] == MISSING_IN_SAP else "SAP"
        part = str(r["Part"])
        s = sugg.get((side, part), [])
        rows.append([
            side, part, given.get((side, part), part), r[f"{side} description"], r[f"{side} qty"],
            r[f"{side} unit"], r["Category"], "; ".join(x for x, _ in s), "; ".join(t for _, t in s), "",
            r[f"{side} paths"],
        ])
    return pd.DataFrame(rows, columns=UNMATCHED_COLUMNS)


def _editable(previous: pd.DataFrame | None, columns: list) -> pd.DataFrame:
    """Carry a user-edited sheet forward from the previous report; keep any extra columns."""
    if previous is None or previous.empty:
        return pd.DataFrame(columns=columns)
    prev = previous.copy()
    for c in columns:
        if c not in prev.columns:
            prev[c] = ""
    extra = [c for c in prev.columns if c not in columns]
    prev = prev[columns + extra].fillna("")
    keep = prev.apply(lambda r: any(str(v).strip() for v in r.values), axis=1)
    return prev[keep].reset_index(drop=True)


# ---------------------------------------------------------------- run

def run_comparison(macola, sap, unit_map: UnitMap | None = None, *, as_of=None,
                   part_matches: pd.DataFrame | None = None, group_map: pd.DataFrame | None = None,
                   previous_sheets: dict | None = None, extra_info: list | None = None,
                   validated_by: str = "", layer2_built: bool | None = None,
                   extra_anomalies: list | None = None, unit_changes: dict | None = None,
                   crossref: pd.DataFrame | None = None, overrides: pd.DataFrame | None = None,
                   other_model: list | None = None) -> ComparisonRun:
    """Compare one Macola BOM with one SAP export. Stops (NoSilentDropsError) if a line goes missing.

    other_model: SAP phantoms of other models on the order (order_issues); found here when not given.
    Their lines are left out of the part comparison and reported as one High finding per phantom.
    """
    unit_map = unit_map or UnitMap()
    previous_sheets = previous_sheets or {}
    if other_model is None:
        other_model = detect_other_model(macola, sap)
    other_ids = order_issues.other_model_line_ids(other_model)
    sap_compared = sap.lines[~sap.lines["line_id"].astype(int).isin(other_ids)]
    layer1_table = apply_unit_changes(compare_layer1(macola.lines, sap_compared, unit_map).table, unit_changes)
    disc = layer1_table[layer1_table["Status"] != MATCH].reset_index(drop=True)

    anomalies = find_anomalies(pd.concat([macola.lines, sap.lines], ignore_index=True))
    anomalies += sap.anomalies
    anomalies += structure_differences(macola.lines, sap.lines)
    if extra_anomalies:
        # Layer 2 classifies empty phantoms (physical part = High); drop the generic duplicate entry
        if any("empty" in str(a.get("type", "")).lower() for a in extra_anomalies):
            anomalies = [a for a in anomalies if a.get("type") != "Phantom with no components"]
        anomalies += list(extra_anomalies)
    anomalies += order_issues.anomalies(other_model, sap.lines)
    anom = anomaly_frame(anomalies)

    m_inactive = inactive_line_ids(macola.lines)
    all_lines = _all_lines(macola.lines, sap.lines, m_inactive, other_model)
    tree = build_side_by_side(macola.lines, sap.lines, layer1_table, part_matches, m_inactive, group_map,
                              other_model=other_model)
    inactive = _inactive_table(macola.lines, sap_compared, m_inactive)
    unmatched = _unmatched(layer1_table, macola.lines, sap.lines, part_matches)
    gm = group_map if group_map is not None else pd.DataFrame(columns=GROUP_MAP_COLUMNS)

    checks = check_no_drops(macola, sap, all_lines, layer1_table, tree=tree, inactive=inactive,
                            sap_not_compared=other_ids)

    model = getattr(macola, "model", "") or ""
    info = [
        ("Tool version", __version__),
        ("Run at", _dt.datetime.now().strftime("%Y-%m-%d %H:%M")),
        ("Macola model", model),
        ("As-of date", _date_text(as_of) if as_of else "today (no date given)"),
    ]
    info += list(extra_info or [])
    for k, v in sap.header.items():
        info.append((f"SAP {k.replace('_', ' ')}", v))
    info += [
        ("Converted-unit tolerance", f"±{unit_map.tolerance:.1%}"),
        ("Layer 1 parts compared", len(layer1_table)),
    ]
    for status in [MATCH, CONVERTED_MATCH, UNIT_MISMATCH, QTY_DIFFERS, MISSING_IN_SAP, MISSING_IN_MACOLA,
                   INACTIVE_IN_MACOLA]:
        info.append((f"  {status}", int((layer1_table["Status"] == status).sum())))
    info.append(("Anomalies", len(anom)))
    info.append(("Inactive Macola lines (not compared)", len(inactive)))
    info.append((f"{order_issues.OTHER_MODEL}s", len(other_model)))
    info.append(("Lines moved out of Discrepancies", f"{len(other_ids)} SAP line(s) under other-model phantoms "
                 "(order issue, one High finding per phantom on 'Anomalies')" if other_ids else "0"))
    info += checks
    for w in macola.warnings + sap.warnings:
        info.append(("WARNING", w))
    built = layer2_built if layer2_built is not None else group_map is not None
    if not built:
        info.append(("Note", "Layer 2 (group matching) is not built into this version; "
                             "groups are listed on 'Side by side' and 'All lines'."))
    validated = bool(validated_by.strip())
    validation = (f"Validated (plan 9.4 gate signed off by {validated_by.strip()})" if validated
                  else NOT_VALIDATED)
    info.append(("Validation gate", validation))

    run = ComparisonRun(
        side_by_side=layer1_table, discrepancies=disc, anomalies=anom, all_lines=all_lines,
        unit_map=unit_map, run_info=info, tree=tree, inactive=inactive, group_map=gm,
        unmatched=unmatched,
        crossref=crossref if crossref is not None else _editable(previous_sheets.get(CROSSREF), CROSSREF_COLUMNS),
        overrides=(overrides if overrides is not None
                   else _editable(previous_sheets.get(OVERRIDES), OVERRIDE_COLUMNS)),
        validation=validation, validated=validated, layer2_built=built, other_model=list(other_model),
    )
    run.summary = _summary_facts(run, macola, sap, as_of)
    return run


def detect_other_model(macola, sap) -> list:
    """Other-model phantoms on the SAP order, judged against the Macola model and the SAP header text."""
    hdr = sap.header
    own = order_issues.own_models(getattr(macola, "model", ""), hdr.get("material_description", ""),
                                  hdr.get("file_model", ""))
    return order_issues.find_other_model_phantoms(sap.lines, own)


UNIT_CHANGE_NOTE = "Unit change across a phantom"


def apply_unit_changes(layer1: pd.DataFrame, unit_changes: dict | None) -> pd.DataFrame:
    """Parts flattened through a phantom with a different unit: 'Unit mismatch – review', never converted.

    unit_changes: {(source, line_id): detail} from Layer 2 (groups.unit_change_lines).
    Both original quantities stay on the row; the converted quantity and difference are cleared.
    """
    if not unit_changes or layer1.empty:
        return layer1
    t = layer1.copy()
    for i, r in t.iterrows():
        details = []
        for source, col in (("Macola", "Macola lines"), ("SAP", "SAP lines")):
            for x in str(r.get(col, "") or "").split(", "):
                if x.strip().isdigit() and (source, int(x)) in unit_changes:
                    details.append(f"{source} line {x}: {unit_changes[(source, int(x))]}")
        if details:
            t.at[i, "Status"] = UNIT_MISMATCH
            t.at[i, "Severity"] = SEVERITY[UNIT_MISMATCH]
            t.at[i, "SAP qty in Macola unit"] = ""
            t.at[i, "Difference"] = ""
            note = f"{UNIT_CHANGE_NOTE} (quantity per model not meaningful): " + " ".join(details)
            t.at[i, "Note"] = note + (" " + r["Note"] if r["Note"] else "")
    return t


def anomaly_frame(anomalies: list) -> pd.DataFrame:
    """Anomaly dicts -> sheet rows. A 'severity' key (Layer 2 adds some High ones) is shown when given."""
    rows = [[a.get("source", ""), a.get("type", ""), a.get("severity", "Review") or "Review", a.get("part", ""),
             a.get("description", ""), a.get("line_id", ""), a.get("detail", "")] for a in anomalies]
    frame = pd.DataFrame(rows, columns=ANOMALY_SHEET_COLUMNS)
    order = frame["Severity"].map({"High": 0}).fillna(1)
    return frame.assign(_o=order).sort_values("_o", kind="stable").drop(columns="_o").reset_index(drop=True)


def check_no_drops(macola, sap, all_lines: pd.DataFrame, side: pd.DataFrame,
                   tree: pd.DataFrame | None = None, inactive: pd.DataFrame | None = None,
                   sap_not_compared: set | None = None) -> list:
    """Plan 9.4 step 4: every input line appears exactly once in the output.

    - 'All lines' lists every input line of both systems exactly once.
    - Every part line (no components) is in Layer 1 exactly once, unless it is
      an inactive Macola line, which must then be on 'Inactive in Macola'.
    - 'Side by side' lists every active line exactly once; 'Inactive in Macola'
      lists every inactive Macola line exactly once.
    """
    results = []
    m_inactive = inactive_line_ids(macola.lines)
    for name, bom, col, tcol in (("Macola", macola, "Macola lines", "Macola line"),
                                 ("SAP", sap, "SAP lines", "SAP line")):
        listed = all_lines[all_lines["Source"] == name]["Line"].tolist()
        expected = list(range(1, bom.raw_row_count + 1))
        if sorted(listed) != expected:
            raise NoSilentDropsError(f"{name}: {len(listed)} lines in 'All lines', {bom.raw_row_count} in input")

        skip = m_inactive if name == "Macola" else set(sap_not_compared or ())
        leaf_ids = layer1_leaf_ids(bom.lines)
        in_layer1 = [int(x) for cell in side[col] if cell for x in str(cell).split(", ")]
        if len(in_layer1) != len(set(in_layer1)):
            raise NoSilentDropsError(f"{name}: a line is counted twice in Layer 1")
        if not set(in_layer1) <= leaf_ids:
            raise NoSilentDropsError(f"{name}: Layer 1 lists lines that are not part lines")
        left_out = leaf_ids - set(in_layer1)
        if left_out - skip:
            raise NoSilentDropsError(
                f"{name}: {len(left_out - skip)} part line(s) missing from Layer 1, e.g. line {min(left_out - skip)}")

        msg = f"OK: {bom.raw_row_count} input lines, {len(listed)} in 'All lines', {len(in_layer1)} part lines in Layer 1"
        if name == "SAP" and skip:
            msg += f", {len(skip)} lines under other-model phantoms (not compared)"
        if tree is not None:
            on_tree = [int(v) for v in tree[tcol] if v != "" and not pd.isna(v)]
            want = sorted(set(bom.lines["line_id"].astype(int)) - (m_inactive if name == "Macola" else set()))
            if sorted(on_tree) != want:
                raise NoSilentDropsError(
                    f"{name}: 'Side by side' has {len(on_tree)} lines, expected {len(want)} active lines")
            msg += f", {len(on_tree)} on 'Side by side'"
        if name == "Macola" and inactive is not None:
            on_sheet = sorted(int(v) for v in inactive["Line"])
            if on_sheet != sorted(m_inactive):
                raise NoSilentDropsError(
                    f"Macola: 'Inactive in Macola' has {len(on_sheet)} lines, expected {len(m_inactive)}")
            msg += f", {len(on_sheet)} on 'Inactive in Macola'"
        results.append((f"Line check {name}", msg))
    return results


def _summary_facts(run: ComparisonRun, macola, sap, as_of) -> dict:
    l1 = run.side_by_side
    sev = l1["Severity"].replace("", "OK (match)").value_counts().to_dict() if not l1.empty else {}
    hdr = sap.header
    return {
        "model": getattr(macola, "model", "") or "(model not given)",
        "sap_material": hdr.get("file_material", "") or hdr.get("material", ""),
        "sap_order": hdr.get("order", ""),
        "sap_plant": hdr.get("plant", "") or hdr.get("file_plant", ""),
        "sap_file": hdr.get("source_file", ""),
        "as_of": _date_text(as_of) if as_of else _dt.date.today().strftime("%Y-%m-%d"),
        "severity_counts": sev,
        "macola_lines": macola.raw_row_count,
        "sap_lines": sap.raw_row_count,
    }


# ---------------------------------------------------------------- Excel

THIN = Side(style="thin", color="BFBFBF")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WIDTHS = {
    "Part": 14, "Status": 22, "Severity": 9, "Category": 13, "Note": 42, "Detail": 55,
    "Path": 45, "Paths": 40, "Macola paths": 40, "SAP paths": 40, "Item": 34, "Value": 80,
    "Lvl": 4, "Lvl ": 4, "Macola number": 15, "SAP number": 20, "Macola description": 30,
    "SAP description": 30, "Description": 32, "Macola type": 13, "SAP type": 13,
    "Macola line": 7, "SAP line": 7, "Line": 7, "Level": 6, "Source": 8, "Input row": 7,
    "Macola lines": 10, "SAP lines": 10, "Phantom evidence": 30, "Suggestion detail": 40,
    "Reason": 24, "Finding": 30, "Role": 22, "Number as given": 15, "Part (matching key)": 14,
}
TEXT_COLUMNS = {"Part", "Number as given", "Part (matching key)", "Macola number", "SAP number",
                "Macola part", "SAP part", "Macola group", "SAP group", "Suggested match", "From unit",
                "To unit"}
QTY_COLUMNS_HINT = ("qty", "Qty", "Difference", "Factor")


def write_workbook(run: ComparisonRun, path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)
    s = run.summary or {}
    head = f"{s.get('model', '')} vs SAP {s.get('sap_material', '')}".strip()
    banner = "DRAFT – NOT VALIDATED" if not run.validated else "Validated"

    _summary_sheet(wb, run)
    _side_sheet(wb, run)
    _table(wb, PARTS, run.side_by_side, LAYER1_COLUMNS, status_col="Status")
    _table(wb, DISCREPANCIES, run.discrepancies, LAYER1_COLUMNS, status_col="Status")
    if run.other_model:
        ws = wb[DISCREPANCIES]
        note = (f"{run.other_model_line_count} SAP line(s) under {len(run.other_model)} other-model phantom(s) "
                f"were moved to 'Anomalies' as '{order_issues.OTHER_MODEL}' (one High finding per phantom): "
                "they belong to another model on the SAP order, so they are not BOM differences. "
                "They are still listed on 'All lines' and 'Side by side'.")
        ws.cell(row=ws.max_row + 2, column=1, value=note).font = Font(italic=True, color="7F7F7F")
    _table(wb, GROUP_MAP, run.group_map, list(run.group_map.columns) or GROUP_MAP_COLUMNS,
           status_col="Status" if "Status" in run.group_map.columns else None,
           empty_note=None if run.layer2_built else
           "Layer 2 (group matching by contents) is not built into this version yet.")
    _table(wb, UNMATCHED, run.unmatched, UNMATCHED_COLUMNS,
           empty_note="Every part has a number match on the other side.")
    _table(wb, ANOMALIES, run.anomalies, list(run.anomalies.columns), status_col="Severity",
           empty_note="No anomalies found.")
    _table(wb, INACTIVE, run.inactive, INACTIVE_COLUMNS, highlight=("Finding", RED),
           empty_note="No inactive Macola lines on the as-of date.")
    _table(wb, ALL_LINES, run.all_lines, ALL_LINES_COLUMNS)
    _table(wb, CROSSREF, run.crossref, list(run.crossref.columns), editable=True)
    _table(wb, OVERRIDES, run.overrides, list(run.overrides.columns), editable=True)
    _table(wb, UNIT_MAP, run.unit_map.to_frame(), UNIT_MAP_COLUMNS, editable=True)
    _table(wb, RUN_INFO, pd.DataFrame(run.run_info, columns=["Item", "Value"]), ["Item", "Value"])

    for ws in wb.worksheets:
        _print_setup(ws, head, banner, portrait=ws.title in (SUMMARY, RUN_INFO))
    wb.active = 0
    wb.save(path)
    return path


def _print_setup(ws, head: str, banner: str, portrait: bool = False) -> None:
    ws.page_setup.orientation = "portrait" if portrait else "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_LETTER
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.page_margins.top = ws.page_margins.bottom = 0.6
    ws.print_options.horizontalCentered = True
    ws.oddHeader.left.text = head.replace("&", "&&")
    ws.oddHeader.center.text = "&A"
    ws.oddHeader.right.text = banner
    ws.oddFooter.left.text = "BOM Comparison Tool"
    ws.oddFooter.right.text = "Page &P of &N"


def _header_cell(cell, fill: str = HEADER_FILL) -> None:
    cell.font = Font(bold=True, color="FFFFFF")
    cell.fill = PatternFill("solid", fgColor=fill)
    cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    cell.border = BOX


def _width(name: str) -> float:
    return WIDTHS.get(name, max(10, min(28, len(str(name)) + 2)))


def _fill_for(status: str, severity: str | None = None):
    color = STATUS_FILL.get(status)
    if color is None and severity is not None:
        color = SEVERITY_FILL.get(severity)
    return PatternFill("solid", fgColor=color) if color else None


def _table(wb, title: str, frame: pd.DataFrame, columns: list, status_col: str | None = None,
           editable: bool = False, empty_note: str | None = None, highlight: tuple | None = None) -> None:
    ws = wb.create_sheet(title)
    ws.append(columns)
    for cell in ws[1]:
        _header_cell(cell, fill="7F6000" if editable else HEADER_FILL)
    ws.row_dimensions[1].height = 30
    sev_idx = columns.index("Severity") if "Severity" in columns else None
    st_idx = columns.index(status_col) if status_col else None
    hl_idx = columns.index(highlight[0]) if highlight else None
    for values in frame[columns].itertuples(index=False):
        ws.append([_cell(v) for v in values])
        row = ws[ws.max_row]
        fill = None
        if st_idx is not None and not (status_col == "Severity" and row[st_idx].value != "High"):
            fill = _fill_for(row[st_idx].value, row[sev_idx].value if sev_idx is not None else None)
        if hl_idx is not None and row[hl_idx].value:
            fill = PatternFill("solid", fgColor=highlight[1])
        for c in row:
            if fill:
                c.fill = fill
            c.border = BOX
            c.alignment = Alignment(vertical="top", wrap_text=isinstance(c.value, str) and "\n" in c.value)
    if frame.empty and empty_note:
        ws.cell(row=2, column=1, value=empty_note).font = Font(italic=True, color="7F7F7F")
    ws.freeze_panes = "A2"
    if ws.max_row > 1 and not (frame.empty and empty_note):
        ws.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{ws.max_row}"
    for i, name in enumerate(columns, start=1):
        ws.column_dimensions[get_column_letter(i)].width = _width(name)
    _formats(ws, columns, first_row=2)
    ws.print_title_rows = "1:1"


def _formats(ws, columns: list, first_row: int) -> None:
    for i, name in enumerate(columns, start=1):
        if name in TEXT_COLUMNS:
            fmt = "@"  # part numbers stay text so Excel can't turn 0700... into a number
        elif any(h in name for h in QTY_COLUMNS_HINT):
            fmt = "#,##0.######"
        else:
            continue
        for row in ws.iter_rows(min_row=first_row, min_col=i, max_col=i):
            if fmt != "@" and not isinstance(row[0].value, (int, float)):
                continue
            row[0].number_format = fmt


def _side_sheet(wb, run: ComparisonRun) -> None:
    ws = wb.create_sheet(SIDE_BY_SIDE)
    cols = SIDE_COLUMNS
    nm, ns = len(SIDE_MACOLA), len(SIDE_SAP)
    # row 1: system headers
    ws.cell(row=1, column=1, value="MACOLA")
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=nm)
    ws.cell(row=1, column=nm + 1, value="SAP")
    ws.merge_cells(start_row=1, start_column=nm + 1, end_row=1, end_column=nm + ns)
    ws.cell(row=1, column=nm + ns + 1, value="RESULT")
    ws.merge_cells(start_row=1, start_column=nm + ns + 1, end_row=1, end_column=len(cols))
    for c, fill in ((1, MACOLA_HEAD), (nm + 1, SAP_HEAD), (nm + ns + 1, HEADER_FILL)):
        _header_cell(ws.cell(row=1, column=c), fill)
    # row 2: column headers (shortened; the system is in row 1)
    for i, name in enumerate(cols, start=1):
        label = name.replace("Macola ", "").replace("SAP ", "").strip()
        if name in ("Macola line", "SAP line"):
            label = name
        cell = ws.cell(row=2, column=i, value=label[:1].upper() + label[1:])
        _header_cell(cell, MACOLA_HEAD if i <= nm else SAP_HEAD if i <= nm + ns else HEADER_FILL)
    ws.row_dimensions[2].height = 30

    idx = {c: i for i, c in enumerate(cols)}
    divider = Side(style="medium", color="404040")
    for values in run.tree[cols].itertuples(index=False):
        ws.append([_cell(v) for v in values])
        r = ws.max_row
        row = ws[r]
        status = row[idx["Status"]].value or ""
        fill = _fill_for(status)
        if status == GROUP_SAME or (not fill and (row[idx["Macola type"]].value in ("Group", "Subassembly")
                                                 or row[idx["SAP type"]].value == "Phantom")):
            fill = PatternFill("solid", fgColor=BLUE)
        for c in row:
            if fill:
                c.fill = fill
            c.border = BOX
            c.alignment = Alignment(vertical="top")
        for lvl_col, num_col, desc_col, type_col in (("Lvl", "Macola number", "Macola description", "Macola type"),
                                                     ("Lvl ", "SAP number", "SAP description", "SAP type")):
            lvl = row[idx[lvl_col]].value
            if lvl:
                indent = min(int(lvl) - 1, 10) * 2
                row[idx[num_col]].alignment = Alignment(indent=indent, vertical="top")
                row[idx[desc_col]].alignment = Alignment(indent=indent, vertical="top", wrap_text=False)
            if row[idx[type_col]].value in ("Group", "Subassembly", "Phantom"):
                row[idx[num_col]].font = Font(bold=True)
                row[idx[desc_col]].font = Font(bold=True)
        # thick line between Macola and SAP blocks
        for c in (row[nm - 1], row[nm + ns - 1]):
            c.border = Border(left=THIN, right=divider, top=THIN, bottom=THIN)

    ws.freeze_panes = "B3"
    if ws.max_row > 2:
        ws.auto_filter.ref = f"A2:{get_column_letter(len(cols))}{ws.max_row}"
    for i, name in enumerate(cols, start=1):
        ws.column_dimensions[get_column_letter(i)].width = _width(name) if "qty" not in name else 10
    _formats(ws, cols, first_row=3)
    ws.print_title_rows = "1:2"


def _summary_sheet(wb, run: ComparisonRun) -> None:
    ws = wb.create_sheet(SUMMARY)
    s = run.summary or {}
    widths = [30, 22, 12, 16, 16, 40]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ncol = len(widths)
    r = 1

    def put(row, col, value, bold=False, fill=None, color=None, size=None, wrap=False, italic=False):
        c = ws.cell(row=row, column=col, value=_cell(value))
        c.font = Font(bold=bold, color=color, size=size, italic=italic)
        if fill:
            c.fill = PatternFill("solid", fgColor=fill)
        c.alignment = Alignment(vertical="top", wrap_text=wrap)
        return c

    def section(title):
        nonlocal r
        r += 1
        c = put(r, 1, title, bold=True, color="FFFFFF", fill=HEADER_FILL)
        for col in range(2, ncol + 1):
            ws.cell(row=r, column=col).fill = PatternFill("solid", fgColor=HEADER_FILL)
        r += 1
        return c

    put(r, 1, f"BOM comparison: Macola {s.get('model', '')} vs SAP {s.get('sap_material', '')}", bold=True, size=16)
    r += 1
    banner = put(r, 1, run.validation, bold=True, color="FFFFFF",
                 fill=BANNER_GREEN if run.validated else BANNER_RED, wrap=True)
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
    banner.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[r].height = 30
    r += 1

    section("Run")
    info = dict(run.run_info)
    for label, value in [
        ("Macola model", s.get("model", "")),
        ("Macola source", info.get("Macola source", "")),
        ("As-of date (Macola)", s.get("as_of", "")),
        ("SAP material", s.get("sap_material", "")),
        ("SAP order / plant", " / ".join(x for x in (s.get("sap_order", ""), s.get("sap_plant", "")) if x)),
        ("SAP file", s.get("sap_file", "")),
        ("Input lines (Macola / SAP)", f"{s.get('macola_lines', '')} / {s.get('sap_lines', '')}"),
        ("Run at / tool version", f"{info.get('Run at', '')} / {info.get('Tool version', '')}"),
    ]:
        put(r, 1, label, bold=True)
        put(r, 2, value)
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=ncol)
        r += 1

    section("Headline")
    real = int((run.side_by_side["Severity"] == "High").sum()) if not run.side_by_side.empty else 0
    for label, value, alarm in [
        ("Real differences (high-severity parts)", real, bool(real)),
        ("Other-model phantom lines (order issue)", run.other_model_line_count, bool(run.other_model)),
        ("Other-model phantoms (one High finding each)", len(run.other_model), bool(run.other_model)),
    ]:
        put(r, 1, label, bold=True)
        put(r, 3, value, bold=alarm, fill=RED if alarm else None)
        r += 1

    section("Parts compared (Layer 1: flattened through groups)")
    for col, h in enumerate(["Status", "Severity", "Parts", "Meaning"], start=1):
        _header_cell(ws.cell(row=r, column=col if col < 4 else 4), "595959")
    ws.merge_cells(start_row=r, start_column=4, end_row=r, end_column=ncol)
    r += 1
    l1 = run.side_by_side
    for status in [MISSING_IN_SAP, MISSING_IN_MACOLA, INACTIVE_IN_MACOLA, QTY_DIFFERS, UNIT_MISMATCH, CONVERTED_MATCH, MATCH]:
        n = int((l1["Status"] == status).sum()) if not l1.empty else 0
        fill = STATUS_FILL[status]
        put(r, 1, status, fill=fill)
        put(r, 2, SEVERITY.get(status, "") or "OK", fill=fill)
        put(r, 3, n, bold=bool(n) and SEVERITY.get(status) == "High", fill=fill)
        put(r, 4, STATUS_MEANING.get(status, ""), fill=fill)
        ws.merge_cells(start_row=r, start_column=4, end_row=r, end_column=ncol)
        r += 1
    other = l1[~l1["Status"].isin(STATUS_MEANING)] if not l1.empty else l1
    for status, n in (other["Status"].value_counts().items() if not other.empty else []):
        sev = other.loc[other["Status"] == status, "Severity"].iloc[0]
        put(r, 1, status, fill=SEVERITY_FILL.get(sev))
        put(r, 2, sev or "OK", fill=SEVERITY_FILL.get(sev))
        put(r, 3, int(n), fill=SEVERITY_FILL.get(sev))
        r += 1
    put(r, 1, "Total parts", bold=True)
    put(r, 3, len(l1), bold=True)
    r += 1
    sev = s.get("severity_counts", {})
    put(r, 1, "By severity", bold=True)
    put(r, 2, ", ".join(f"{k}: {v}" for k, v in sorted(sev.items())) or "none")
    ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=ncol)
    r += 1

    section("Order issues: phantoms of other models on the SAP order")
    if not run.other_model:
        put(r, 1, "None found.", italic=True)
        r += 1
    else:
        for col, h in enumerate(["SAP phantom", "Model", "Lines", "Description"], start=1):
            _header_cell(ws.cell(row=r, column=col, value=h), "595959")
        ws.merge_cells(start_row=r, start_column=4, end_row=r, end_column=ncol)
        r += 1
        for p in run.other_model:
            ws.cell(row=r, column=1, value=p.number).number_format = "@"
            ws.cell(row=r, column=1).fill = PatternFill("solid", fgColor=RED)
            put(r, 2, p.model, fill=RED)
            put(r, 3, p.line_count, fill=RED)
            put(r, 4, p.description, fill=RED)
            ws.merge_cells(start_row=r, start_column=4, end_row=r, end_column=ncol)
            r += 1
        put(r, 1, "Each is one High finding on 'Anomalies'. Their lines are not compared and not counted "
                  "in 'Discrepancies'.", italic=True)
        r += 1

    section("Groups (Layer 2: matched by contents)")
    gm = run.group_map
    if not run.layer2_built:
        put(r, 1, "Not built into this version yet. Group rows are shown on 'Side by side'.", italic=True)
        r += 1
    elif gm.empty:
        put(r, 1, "No groups found on either side.", italic=True)
        r += 1
    else:
        for status, n in gm["Status"].value_counts().items():
            sev_g = gm.loc[gm["Status"] == status, "Severity"].iloc[0] if "Severity" in gm else ""
            put(r, 1, status, fill=SEVERITY_FILL.get(sev_g))
            put(r, 2, sev_g or "OK", fill=SEVERITY_FILL.get(sev_g))
            put(r, 3, int(n), fill=SEVERITY_FILL.get(sev_g))
            r += 1

    section("Other checks")
    inactive_in_sap = int((run.inactive["In SAP (active)"] == "Yes").sum()) if not run.inactive.empty else 0
    for label, value in [
        ("Anomalies, high severity", int((run.anomalies.get("Severity", pd.Series(dtype=str)) == "High").sum())),
        ("Anomalies, review", int((run.anomalies.get("Severity", pd.Series(dtype=str)) != "High").sum())),
        ("Inactive Macola lines (not compared)", len(run.inactive)),
        ("SAP parts inactive in Macola", inactive_in_sap),
        ("Unmatched parts (see suggestions)", len(run.unmatched)),
    ]:
        put(r, 1, label, bold=True)
        alarm = bool(value) and label.startswith(("SAP parts", "Anomalies, high"))
        put(r, 3, value, bold=alarm, fill=RED if alarm else None)
        r += 1
    if not run.anomalies.empty:
        for kind, n in run.anomalies["Type"].value_counts().items():
            put(r, 1, f"   {kind}")
            put(r, 3, int(n))
            r += 1

    section("Top findings (high severity, first 20)")
    top = l1[l1["Severity"] == "High"].head(20) if not l1.empty else l1
    if top.empty:
        put(r, 1, "No high-severity part differences.", italic=True)
        r += 1
    else:
        for col, h in enumerate(["Status", "Part", "Macola qty / unit", "SAP qty / unit", "", "Description"],
                                start=1):
            if h:
                _header_cell(ws.cell(row=r, column=col, value=h), "595959")
        r += 1
        for _, t in top.iterrows():
            fill = _fill_for(t["Status"], t["Severity"]).fgColor.rgb[-6:]
            put(r, 1, t["Status"], fill=fill)
            ws.cell(row=r, column=2, value=str(t["Part"])).number_format = "@"
            put(r, 3, f"{_q(t['Macola qty'])} {t['Macola unit']}".strip())
            put(r, 4, f"{_q(t['SAP qty'])} {t['SAP unit']}".strip())
            put(r, 6, t["Macola description"] or t["SAP description"])
            r += 1
        more = int((l1["Severity"] == "High").sum()) - len(top)
        if more > 0:
            put(r, 1, f"... and {more} more on 'Discrepancies'.", italic=True)
            r += 1

    section("Line checks (every input line accounted for)")
    for label, value in run.run_info:
        if label.startswith("Line check"):
            put(r, 1, label, bold=True)
            put(r, 2, value, wrap=True)
            ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=ncol)
            ws.row_dimensions[r].height = 30
            r += 1
    warnings = [v for k, v in run.run_info if k == "WARNING"]
    if warnings:
        put(r, 1, f"{len(warnings)} warning(s): see 'Run info'.", color=BANNER_RED, bold=True)
        r += 1

    section("Colour legend")
    for color, name, meaning in LEGEND:
        put(r, 1, name, fill=color)
        put(r, 2, meaning)
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=ncol)
        r += 1

    section("Sheets in this workbook")
    for name, meaning in SHEET_GUIDE:
        c = put(r, 1, name, bold=True, color="0563C1")
        c.hyperlink = f"#'{name}'!A1"
        put(r, 2, meaning)
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=ncol)
        r += 1
    ws.sheet_view.showGridLines = False
    ws.print_area = f"A1:{get_column_letter(ncol)}{r}"


def _q(v):
    if v in ("", None):
        return ""
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def _cell(v):
    if v is None:
        return None
    if isinstance(v, float) and pd.isna(v):
        return None
    if isinstance(v, pd.Timestamp):
        return v.to_pydatetime()
    if hasattr(v, "item"):
        return v.item()
    return v
