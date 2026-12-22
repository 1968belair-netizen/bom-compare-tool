"""Build the comparison and write the management workbook (plan section 5, Phase 4).

Sheet order (management reads the first two; the rest is detail and input for the next run):

    Summary             counts by status and severity, top findings, validation-gate status
    Findings for SAP team  one row per issue for the SAP team (Status / Reason / Notes read back next run)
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

import re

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
from . import findings, order_issues, parttypes, raw_sheets, sap_findings, sheets
from .categories import PACKAGING
from .normalize import match_key, normalize_part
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
PART_TYPES = parttypes.PART_TYPES
ABBREVIATIONS = parttypes.ABBREVIATIONS
RUN_INFO = "Run info"
PACKAGING_SHEET = "Packaging (separate review)"
FINDINGS_SHEET = sap_findings.SHEET
US_SPECIFIC = findings.US_SPECIFIC
REJECTED = "Rejected matches"
REJECTED_COLUMNS = ["Macola part", "SAP part", "Reason"]
REJECTED_SEED = [  # jacob's hand check, 2026-12-03
    ("36200101", "36201003", "Different parts: Macola strainer vs SAP suction gas filter (Jacob)"),
    ("36111408", "36611421", "Different parts: pressure relief valve vs sealing screw"),
]
# Hand-check items still open, per Macola model (jacob, 2026-12-04); listed on Run info.
OPEN_HAND_CHECK = {
    "4HTE152NU0K": [
        "M10x30 screw counts: SHC 380306-32 2 vs 14; HHC 380156-06 28 vs 30.",
        "Is Macola PLT,INSUL the same as SAP 'Insulating foil without any text' 37590405 (likely yes)?",
        "Meaning of OCR (PIPE,OCR) and T/P/N (skid).",
        "Boss to confirm: pistons 302700-43 and rods 302114-51 (4 each), wrist pin, paint quantity "
        "(Macola 0.085 gal vs SAP 1 GAL under a 0.328 KG top-coat phantom).",
        "Strainer 36200101: its Macola description names other models (2T.2N); is it the right strainer "
        "for this model?",
    ],
}

MACOLA_RAW, SAP_RAW, SAP_HEADER_RAW = raw_sheets.MACOLA_RAW, raw_sheets.SAP_RAW, raw_sheets.SAP_HEADER_RAW

# jacob 2026-12-04: Discrepancies right after Side by side; raw source tabs last, before Run info.
SHEET_ORDER = [SUMMARY, SIDE_BY_SIDE, DISCREPANCIES, PARTS, GROUP_MAP, UNMATCHED, ANOMALIES,
               INACTIVE, ALL_LINES, CROSSREF, OVERRIDES, UNIT_MAP, PART_TYPES, ABBREVIATIONS,
               MACOLA_RAW, SAP_RAW, SAP_HEADER_RAW, RUN_INFO]
SHEET_ORDER[SHEET_ORDER.index(PARTS) + 1:SHEET_ORDER.index(PARTS) + 1] = [PACKAGING_SHEET]
SHEET_ORDER[SHEET_ORDER.index(ABBREVIATIONS) + 1:SHEET_ORDER.index(ABBREVIATIONS) + 1] = [US_SPECIFIC, REJECTED]
SHEET_ORDER.insert(1, FINDINGS_SHEET)

SHEET_GUIDE = [
    (FINDINGS_SHEET, "One row per issue for the SAP team, with evidence and a suggested check. Fill in Status, "
                     "Reason and Notes, then use this report as 'previous report' to carry them forward."),
    (SIDE_BY_SIDE, "Both BOMs as trees: Macola left, SAP right, matched parts on the same row. "
                   "Line numbers link to the raw source tabs."),
    (DISCREPANCIES, "The rows of 'Parts compared' that are not a plain Match. Line numbers link to the raw "
                    "source tabs (the first line when there are several)."),
    (PARTS, "Every part, flattened through groups and subassemblies, quantity per one model."),
    (PACKAGING_SHEET, "Packaging (boxes, skids, bags, shipping / field labels), kept out of the main comparison. "
                      "SAP likely keeps packaging on separate BOMs (structure not yet confirmed): Review."),
    (GROUP_MAP, "Groups (phantoms) matched by their contents. Grouping differences are 'Review'."),
    (UNMATCHED, "Parts found on one side only, with suggested matches to confirm."),
    (ANOMALIES, "Data problems in either BOM: empty phantoms, qty 0, duplicates, repeated groups ..."),
    (INACTIVE, "Macola lines that are obsolete or out of date on the as-of date. Not compared."),
    (ALL_LINES, "Every input line from both systems, exactly once (the audit trail). Line numbers link to "
                "the raw source tabs."),
    (CROSSREF, "Confirmed Macola = SAP number pairs. Edit, then use this report as 'previous report'."),
    (OVERRIDES, "Phantom yes/no corrections. Edit, then use this report as 'previous report'."),
    (UNIT_MAP, "Allowed unit conversions. Edit, then use this report as 'previous report'."),
    (PART_TYPES, "How descriptions are read into part types (matching only). Edit, then use this report "
                 "as 'previous report'."),
    (ABBREVIATIONS, "Abbreviations written out before descriptions are compared (matching only). Edit, then "
                    "use this report as 'previous report'."),
    (US_SPECIFIC, "Parts BITZER US uses instead of the German part (part number, note). Only parts on this list "
                  "make an obsolete-part finding say 'US-specific'. Edit, then use this report as 'previous report'."),
    (REJECTED, "Macola / SAP pairs that are different parts: never suggested or paired again. Edit, then use "
               "this report as 'previous report'."),
    (MACOLA_RAW, "Every row the Macola query returned for this model, all columns, original column order "
                 "and names, values exactly as returned (inactive and obsolete lines included)."),
    (SAP_RAW, "The SAP sheet the tool read (RawData), copied as-is: all columns, original headers and "
              "order, every row, values unchanged."),
    (SAP_HEADER_RAW, "The SAP export's RawHeader sheet, copied as-is (only when the file has one)."),
    (RUN_INFO, "Inputs, settings, line checks and warnings for this run."),
]

# ---------------------------------------------------------------- columns

ALL_LINES_COLUMNS = [
    "Source", "Line", "Input row", "Level", "Number as given", "Part (matching key)", "Description",
    "Part type", "Replaced by (from description)", "Qty on line", "Qty per model", "Unit", "Phantom", "Phantom evidence", "Has components",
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
    "Only in", "Part", "Number as given", "Description", "Qty per model", "Unit", "Category", "Part type",
    "Suggested match", "Suggestion detail", "Confirm (Y/N)", "Paths",
]

# Default editable sheets. Layer 2 (overrides.py) may define its own; those win.
CROSSREF_COLUMNS = ["Macola part", "SAP part", "Confirmed", "Source", "Note"]
OVERRIDE_COLUMNS = ["Source", "Part", "Phantom", "Note", "Compare old part"]

# Row status on 'Side by side' that are not Layer 1 statuses
GROUP_SAME = "Group – same number"
TYPE_DIFFERS = "Type differs – review"
GROUP_ONLY_MACOLA = "Group only in Macola"
GROUP_ONLY_SAP = "Group only in SAP"
EXTRA_LINE = "Extra line – review"

# ---------------------------------------------------------------- colours

# Readability first (jacob, 2026-12-03): strong red / orange / green, always next to a text status,
# so the meaning survives black-and-white printing. These are not BITZER shades on purpose.
GREEN = "8FD18F"   # Match
ORANGE = "FFB347"  # Review
RED = "FF6F6F"     # High
YELLOW = ORANGE    # older name for Review
BLUE = "DCE6F1"    # group / phantom header rows on 'Side by side'
GREY = "D9D9D9"    # not compared (other-model phantom lines)
HEADER_FILL = "D9D9D9"  # grey column headers, black bold text
BAND_FILL = "A6A6A6"    # Macola / SAP / Result band on 'Side by side'
TITLE_COLOR = "14231E"  # BITZER logo colour, used for sheet titles
BANNER_RED = "C00000"
BANNER_GREEN = "375623"
FONT = "Tahoma"

STATUS_FILL = {
    MATCH: GREEN,
    CONVERTED_MATCH: YELLOW,
    UNIT_MISMATCH: RED,
    QTY_DIFFERS: RED,
    MISSING_IN_SAP: RED,
    MISSING_IN_MACOLA: RED,
    INACTIVE_IN_MACOLA: RED,
    order_issues.OTHER_MODEL: GREY,
    order_issues.OTHER_MODEL_GROUP: GREY,
    order_issues.VARIANT_GROUP: GREY,
    GROUP_SAME: BLUE,
    TYPE_DIFFERS: YELLOW,
    GROUP_ONLY_MACOLA: ORANGE,
    GROUP_ONLY_SAP: ORANGE,
    EXTRA_LINE: YELLOW,
    findings.EMPTY_PAIR: RED,
    findings.SAP_OBSOLETE: RED,
    findings.SAP_DROPPED: ORANGE,
    findings.KIT_CONTENTS: ORANGE,
    findings.SAP_KIT: ORANGE,
    findings.REPLACEMENT_NOT_IN_SAP: ORANGE,
    findings.OBS_NOT_COMPARED: ORANGE,
    findings.NESTED_IN_MACOLA: ORANGE,
}
SEVERITY_FILL = {"High": RED, "Review": ORANGE, "": GREEN}

LEGEND = [
    (RED, "High", "Missing part, different quantity, units that can't be converted, or an order issue."),
    (ORANGE, "Review", "Converted unit, grouping or type difference: a person should look."),
    (GREEN, "Match", "Same part, same quantity per compressor (EA = PC)."),
    (BLUE, "Group row", "Group, phantom or subassembly header; its parts are compared one by one."),
    (GREY, "Not compared", "Lines of another model's phantom on the SAP order (order issue)."),
]
# Every coloured row also carries its status in words ('Status' or 'Severity' column).

STATUS_MEANING = {
    MATCH: "Same part, same quantity per model.",
    CONVERTED_MATCH: "Same after a Unit map conversion (e.g. GA to L); flagged to check.",
    UNIT_MISMATCH: "Units can't be converted (e.g. KG vs GAL).",
    QTY_DIFFERS: "Same part, different quantity per model.",
    MISSING_IN_SAP: "In Macola only.",
    MISSING_IN_MACOLA: "In SAP only.",
    INACTIVE_IN_MACOLA: "In SAP, but inactive or out of date in Macola.",
    findings.EMPTY_PAIR: "SAP has the part only as a phantom with no components; Macola has the part.",
    findings.SAP_OBSOLETE: "SAP uses a part that's obsolete in Macola; Macola uses its replacement. Verify which "
                           "part BITZER US should use.",
    findings.SAP_DROPPED: "SAP carries a part Macola dropped (no replacement on the Macola BOM). Verify whether "
                          "it's still needed.",
    findings.KIT_CONTENTS: "Part of a Macola group that SAP has as one kit; the kit's contents aren't in the export.",
    findings.SAP_KIT: "SAP kit that Macola has as a group (its parts: 'Inside SAP kit').",
    findings.REPLACEMENT_NOT_IN_SAP: "Macola's replacement part; SAP still uses the old part.",
    findings.OBS_NOT_COMPARED: "Old part replaced by another part on the same Macola BOM; only the new one is compared.",
    findings.NESTED_IN_MACOLA: "In SAP at this level; Macola has it active deeper, inside one of its subassemblies.",
}

NOT_VALIDATED = "Not validated: not for management. The plan 9.4 validation gate has not been passed."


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
    vocab: parttypes.Vocabulary = field(default_factory=parttypes.default)
    kits: list = field(default_factory=list)  # (Macola group, SAP kit, parts inside)
    model_equivalences: list = field(default_factory=list)  # (model on the SAP order, same model as)
    packaging: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=LAYER1_COLUMNS))
    us_specific: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=findings.US_SPECIFIC_COLUMNS))
    rejected: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=REJECTED_COLUMNS))
    sap_findings: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=sap_findings.COLUMNS))
    raw_sheets: list = field(default_factory=list)  # raw_sheets.RawSheet: Macola / SAP / SAP header as read
    notices: list = field(default_factory=list)  # lines shown under the Summary banner (e.g. configurable explosion)

    def raw_for(self, source: str):
        """The raw tab of 'Macola' or 'SAP' input lines, or None."""
        title = {"Macola": MACOLA_RAW, "SAP": SAP_RAW}.get(source)
        return next((r for r in self.raw_sheets if r.title == title), None)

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
        if r.get("Status") == order_issues.OTHER_MODEL_MATCH:
            continue  # the SAP side is an other-model phantom: not this BOM's group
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
    l1_status, l1_note = _layer1_lookup(layer1)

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
                    row[SIDE_COLUMNS.index("Status")] = other[sid].label
                    row[SIDE_COLUMNS.index("Note")] = (
                        f"From {'phantom' if other[sid].kind == order_issues.KIND_PHANTOM else 'group'} "
                        f"{other[sid].number} ({other[sid].model}); not compared.")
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


def _layer1_lookup(layer1: pd.DataFrame) -> tuple:
    """part key -> status / note; a row joining two numbers (empty-phantom pair, replacement) answers for both."""
    status, note = {}, {}
    if layer1.empty:
        return status, note
    for _, r in layer1.iterrows():
        keys = [str(r["Part"])]
        for col in ("Macola number", "SAP number"):
            keys += [normalize_part(x, strip_dashes=True, strip_leading_zeros=True)
                     for x in str(r.get(col, "") or "").split(", ") if x]
        for k in keys:
            status.setdefault(k, r["Status"])
            note.setdefault(k, r["Note"])
    return status, note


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
    if status not in ("", MATCH, CONVERTED_MATCH, QTY_DIFFERS, UNIT_MISMATCH):
        return status, l1_note.get(key, "")
    side = "Macola" if m is not None else "SAP"
    return EXTRA_LINE, (f"{side} has more lines of this part than the other system; "
                        f"overall result for the part: {status or 'see Parts compared'}.")


# ---------------------------------------------------------------- other tables

def _compare_old(frame) -> set:
    """Macola part keys the Overrides sheet says to compare although replaced ('Compare old part' = Y)."""
    if frame is None or getattr(frame, "empty", True) or "Compare old part" not in frame.columns:
        return set()
    out = set()
    for _, r in frame.iterrows():
        if str(r.get("Compare old part", "")).strip().upper() in ("Y", "YES", "X", "TRUE", "1"):
            out.add(normalize_part(r.get("Part", ""), strip_dashes=True, strip_leading_zeros=True))
    return out


def _all_lines(macola: pd.DataFrame, sap: pd.DataFrame, macola_inactive: set,
               other_model: list | None = None, vocab: parttypes.Vocabulary | None = None) -> pd.DataFrame:
    other = {lid: p for p in (other_model or []) for lid in p.line_ids}
    vocab = vocab or parttypes.default()
    rows = []
    for _, r in pd.concat([macola, sap], ignore_index=True).iterrows():
        inactive = r["source"] == "Macola" and int(r["line_id"]) in macola_inactive
        if r["source"] == "SAP" and int(r["line_id"]) in other:
            role = f"{other[int(r['line_id'])].label}: {other[int(r['line_id'])].model}"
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
            r["description"], vocab.part_type(r["description"]),
            ", ".join(parttypes.obsolete_note(r["description"]).replaced_by),
            r["qty_per_parent"], r["qty_extended"], r["unit"],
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
        other = "SAP" if side == "Macola" else "Macola"
        s = [(given.get((other, x), x), t) for x, t in sugg.get((side, part), [])]
        rows.append([
            side, part, given.get((side, part), part), r[f"{side} description"], r[f"{side} qty"],
            r[f"{side} unit"], r["Category"], r["Part type"], "; ".join(x for x, _ in s), "; ".join(t for _, t in s), "",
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


def us_specific_frame(previous: pd.DataFrame | None) -> pd.DataFrame:
    if previous is None:
        return pd.DataFrame(findings.US_SPECIFIC_SEED, columns=findings.US_SPECIFIC_COLUMNS)
    return _editable(previous, findings.US_SPECIFIC_COLUMNS)


def rejected_frame(previous: pd.DataFrame | None) -> pd.DataFrame:
    if previous is None:
        return pd.DataFrame(REJECTED_SEED, columns=REJECTED_COLUMNS)
    return _editable(previous, REJECTED_COLUMNS)


def rejected_pairs(frame: pd.DataFrame | None) -> set:
    """(Macola key, SAP key) pairs from a 'Rejected matches' frame."""
    if frame is None or frame.empty:
        return set()
    return {(match_key(m), match_key(s)) for m, s in zip(frame.get("Macola part", []), frame.get("SAP part", []))
            if str(m or "").strip() and str(s or "").strip()}


def reasons_from(previous_parts: pd.DataFrame | None) -> dict:
    """Part (matching key) -> 'Reason (Jacob)' from the previous report's 'Parts compared'."""
    if previous_parts is None or previous_parts.empty or findings.REASON not in previous_parts:
        return {}
    return {match_key(p): str(r).strip() for p, r in zip(previous_parts["Part"], previous_parts[findings.REASON])
            if str(r or "").strip() and str(p or "").strip()}


# ---------------------------------------------------------------- run

def run_comparison(macola, sap, unit_map: UnitMap | None = None, *, as_of=None,
                   part_matches: pd.DataFrame | None = None, group_map: pd.DataFrame | None = None,
                   previous_sheets: dict | None = None, extra_info: list | None = None,
                   validated_by: str = "", layer2_built: bool | None = None,
                   extra_anomalies: list | None = None, unit_changes: dict | None = None,
                   crossref: pd.DataFrame | None = None, overrides: pd.DataFrame | None = None,
                   other_model: list | None = None, model_equivalences: list | None = None,
                   vocab: parttypes.Vocabulary | None = None, raw_sheets: list | None = None,
                   notices: list | None = None) -> ComparisonRun:
    """Compare one Macola BOM with one SAP export. Stops (NoSilentDropsError) if a line goes missing.

    other_model: SAP phantoms of other models on the order (order_issues); found here when not given.
    Their lines are left out of the part comparison and reported as one High finding per phantom.
    """
    unit_map = unit_map or UnitMap()
    previous_sheets = previous_sheets or {}
    if model_equivalences is None:
        model_equivalences = order_issues.equivalences_from_run_info(previous_sheets.get(RUN_INFO))
    if vocab is None:
        vocab = parttypes.from_frames(previous_sheets.get(PART_TYPES), previous_sheets.get(ABBREVIATIONS))
    if other_model is None:
        other_model = detect_other_model(macola, sap, model_equivalences, vocab)
    other_ids = order_issues.other_model_line_ids(other_model)
    sap_compared = sap.lines[~sap.lines["line_id"].astype(int).isin(other_ids)]
    layer1_table = apply_unit_changes(compare_layer1(macola.lines, sap_compared, unit_map, vocab).table,
                                      unit_changes)
    ov_frame = overrides if overrides is not None else previous_sheets.get(OVERRIDES)
    us_frame = us_specific_frame(previous_sheets.get(US_SPECIFIC))
    rej_frame = rejected_frame(previous_sheets.get(REJECTED))
    us_parts = {match_key(n): str(n) for n in us_frame["Part number"] if str(n or "").strip()}
    refined = findings.refine_layer1(layer1_table, macola.lines, sap_compared, group_map, vocab, unit_map,
                                     compare_old=_compare_old(ov_frame), us_parts=us_parts,
                                     reasons=reasons_from(previous_sheets.get(PARTS)),
                                     rejected=rejected_pairs(rej_frame))
    full_layer1 = refined.table
    full_layer1 = mark_packaging_groups(full_layer1, macola.lines)
    # jacob 2026-12-04: packaging is reviewed on its own sheet, out of the main comparison and the High totals
    is_pkg = full_layer1["Category"] == PACKAGING
    packaging = full_layer1[is_pkg].copy().reset_index(drop=True)
    packaging.loc[packaging["Status"] != MATCH, "Severity"] = "Review"
    layer1_table = full_layer1[~is_pkg].reset_index(drop=True)
    # jacob 2026-12-04: quantity rows explained by groups without selection rule are listed under those findings
    for p in other_model:
        p.explained = []
    layer1_table = order_issues.explain_quantities(layer1_table, sap.lines, other_model, unit_map)
    explained = layer1_table["Status"].map(order_issues.is_explained) if not layer1_table.empty else []
    disc = layer1_table[(layer1_table["Status"] != MATCH) & ~pd.Series(explained, index=layer1_table.index,
                                                                         dtype=bool)].reset_index(drop=True)

    anomalies = find_anomalies(pd.concat([macola.lines, sap.lines], ignore_index=True), other_ids)
    anomalies += sap.anomalies
    anomalies += structure_differences(macola.lines, sap.lines)
    if extra_anomalies:
        # Layer 2 classifies empty phantoms (physical part = High); drop the generic duplicate entry
        if any("empty" in str(a.get("type", "")).lower() for a in extra_anomalies):
            anomalies = [a for a in anomalies if a.get("type") != "Phantom with no components"]
        anomalies += list(extra_anomalies)
    anomalies += order_issues.anomalies(other_model, sap.lines)
    anomalies += order_issues.range_checks(sap.lines, own_models_of(macola, sap, model_equivalences), other_ids)
    anomalies += refined.anomalies
    anom = anomaly_frame(anomalies)

    m_inactive = inactive_line_ids(macola.lines)
    all_lines = _all_lines(macola.lines, sap.lines, m_inactive, other_model, vocab)
    tree = build_side_by_side(macola.lines, sap.lines, pd.concat([layer1_table, packaging]), part_matches, m_inactive, group_map,
                              other_model=other_model)
    inactive = _inactive_table(macola.lines, sap_compared, m_inactive)
    unmatched = _unmatched(layer1_table, macola.lines, sap.lines, part_matches)
    unknown = vocab.unknown_words(pd.concat([macola.lines, sap_compared])["description"])
    gm = group_map if group_map is not None else pd.DataFrame(columns=GROUP_MAP_COLUMNS)

    checks = check_no_drops(macola, sap, all_lines, pd.concat([layer1_table, packaging]), tree=tree, inactive=inactive,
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
    info.append(("Packaging lines for separate review", len(packaging)))
    info.append(("Anomalies", len(anom)))
    info.append(("Inactive Macola lines (not compared)", len(inactive)))
    kinds = [p.kind for p in other_model]
    info.append((f"{order_issues.OTHER_MODEL}s", kinds.count(order_issues.KIND_PHANTOM)))
    info.append((f"{order_issues.OTHER_MODEL_GROUP} (no special procurement 50)", kinds.count(order_issues.KIND_GROUP)))
    info.append((f"{order_issues.VARIANT_GROUP}", kinds.count(order_issues.KIND_VARIANT)))
    for change, valid, n in order_issues.by_change([p for p in other_model if p.without_rule]):
        info.append((f"Groups added by change {change} on {valid or '(no date)'}", n))
    info.append(("Quantity differences explained by groups without rules",
                 int(pd.Series(explained, dtype=bool).sum()) if len(explained) else 0))
    info.append(("Lines moved out of Discrepancies", f"{len(other_ids)} SAP line(s) under other-model phantoms / "
                 "groups and variant groups without selection rule (one High finding per group on 'Anomalies')"
                 if other_ids else "0"))
    info += checks
    raw_tabs = list(raw_sheets) if raw_sheets is not None else default_raw_sheets(macola, sap)
    raw_check = raw_line_check(raw_tabs, macola, sap)
    if raw_check:
        info.append(raw_check)
        if raw_check[1].startswith("FAIL"):
            info.append(("WARNING", raw_check[1]))
    for w in macola.warnings + sap.warnings:
        info.append(("WARNING", w))
    built = layer2_built if layer2_built is not None else group_map is not None
    if not built:
        info.append(("Note", "Layer 2 (group matching) is not built into this version; "
                             "groups are listed on 'Side by side' and 'All lines'."))
    validated = bool(validated_by.strip())
    validation = (f"Validated (plan 9.4 gate signed off by {validated_by.strip()})" if validated
                  else NOT_VALIDATED)
    info.append(("Words not in 'Part types' / 'Abbreviations'",
                 ", ".join(f"{w} ({n})" for w, n in unknown.most_common(40)) or "none"))
    for item in OPEN_HAND_CHECK.get(match_key(model).upper(), []):
        info.append(("Open hand-check items", item))
    info.append(("Validation gate", validation))

    run = ComparisonRun(
        side_by_side=layer1_table, discrepancies=disc, anomalies=anom, all_lines=all_lines,
        unit_map=unit_map, run_info=info, tree=tree, inactive=inactive, group_map=gm,
        unmatched=unmatched,
        crossref=crossref if crossref is not None else _editable(previous_sheets.get(CROSSREF), CROSSREF_COLUMNS),
        overrides=(overrides if overrides is not None
                   else _editable(previous_sheets.get(OVERRIDES), OVERRIDE_COLUMNS)),
        validation=validation, validated=validated, layer2_built=built, other_model=list(other_model),
        model_equivalences=list(model_equivalences), vocab=vocab, kits=refined.kits,
        packaging=packaging, us_specific=us_frame, rejected=rej_frame, raw_sheets=raw_tabs,
        notices=list(notices or []),
    )
    run.summary = _summary_facts(run, macola, sap, as_of)
    run.sap_findings = sap_findings.build(run, previous_sheets.get(FINDINGS_SHEET),
                                          reasons_from(previous_sheets.get(PARTS)))
    return run


def default_raw_sheets(macola, sap) -> list:
    """Raw tabs from what the loaders kept (used when the caller gives none, e.g. tests)."""
    tabs = []
    frame = getattr(macola, "raw_frame", None)
    if frame is not None:
        raw = raw_sheets.from_frame(frame, MACOLA_RAW)
        raw.notes = [f"Source: Macola query result, model {getattr(macola, 'model', '') or '?'}. "
                     "Every row and column, values exactly as returned.", f"{raw.row_count} rows."]
        tabs.append(raw)
    for raw in (getattr(sap, "raw_sheet", None), getattr(sap, "raw_header_sheet", None)):
        if raw is not None:
            if not raw.notes:
                raw.notes = [f"Source: SAP {sap.header.get('source_file', '') or 'export'}, values as read.",
                             f"{raw.row_count} rows."]
            tabs.append(raw)
    return tabs


def raw_line_check(raw_tabs: list, macola, sap) -> tuple | None:
    """Summary line check (jacob 2026-12-04): raw tab row counts equal the input line counts."""
    parts, ok = [], True
    for source, bom, title in (("Macola", macola, MACOLA_RAW), ("SAP", sap, SAP_RAW)):
        raw = next((r for r in raw_tabs if r.title == title), None)
        if raw is None:
            continue
        same = raw.row_count == bom.raw_row_count == len(bom.lines)
        ok &= same
        parts.append(f"'{title}' {raw.row_count} rows {'=' if same else '≠'} {len(bom.lines)} {source} input lines")
    if not parts:
        return None
    return ("Line check raw tabs", ("OK: " if ok else "FAIL: ") + "; ".join(parts))


PACKAGING_GROUP = re.compile(r"^\s*GRP\s*,\s*(PKG|PCKG)\b", re.I)


def packaging_group_lines(lines: pd.DataFrame) -> set:
    """Macola line ids inside a packaging group (description starts 'GRP,PKG' or 'GRP,PCKG', e.g.
    099-0006-00), at any depth (jacob 2026-12-04: bolts, nuts, washers and labels in it are packaging)."""
    if lines is None or lines.empty:
        return set()
    kids: dict = {}
    for lid, p in zip(lines["line_id"].astype(int), lines["parent_line_id"]):
        if p is not None and not pd.isna(p):
            kids.setdefault(int(p), []).append(lid)
    out: set = set()
    for lid, desc in zip(lines["line_id"].astype(int), lines["description"]):
        if PACKAGING_GROUP.match(str(desc or "")):
            stack = list(kids.get(lid, []))
            while stack:
                cur = stack.pop()
                out.add(cur)
                stack.extend(kids.get(cur, []))
    return out


def mark_packaging_groups(layer1: pd.DataFrame, macola_lines: pd.DataFrame) -> pd.DataFrame:
    """Category 'Packaging' for parts whose Macola lines all sit inside a Macola packaging group."""
    inside = packaging_group_lines(macola_lines)
    if not inside or layer1.empty:
        return layer1
    t = layer1.copy()
    for i, r in t.iterrows():
        ids = [int(x) for x in str(r.get("Macola lines", "") or "").split(", ") if x.strip().isdigit()]
        if ids and all(x in inside for x in ids) and r["Category"] != PACKAGING:
            t.at[i, "Category"] = PACKAGING
            note = "Inside a Macola packaging group (GRP,PKG): packaging."
            t.at[i, "Note"] = note + (" " + r["Note"] if r["Note"] else "")
    return t


def own_models_of(macola, sap, equivalences=()) -> set:
    hdr = sap.header
    return order_issues.own_models(getattr(macola, "model", ""), hdr.get("material_description", ""),
                                   hdr.get("file_model", ""), equivalences=equivalences)


def detect_other_model(macola, sap, equivalences=(), vocab: parttypes.Vocabulary | None = None) -> list:
    """Other-model phantoms and groups on the SAP BOM, judged against the Macola model, the SAP header
    text and the user's model equivalences (exact model names only, jacob 2026-12-03). On a master BOM
    (CS12) also this model's variant groups without selection rule (jacob 2026-12-04)."""
    hdr = sap.header
    own = own_models_of(macola, sap, equivalences)
    master = getattr(sap, "format", "") == "CS12" or hdr.get("format", "") == "CS12"
    m_lines = getattr(macola, "lines", None)
    descriptions = list(m_lines["description"]) if m_lines is not None and not m_lines.empty else None
    groups = None
    if m_lines is not None and not m_lines.empty:  # active Macola groups on this BOM (named for their models)
        g = m_lines[m_lines["has_children"].astype(bool) & ~m_lines["is_inactive"].astype(bool)]
        groups = list(g["description"])
    return order_issues.find_other_model_phantoms(
        sap.lines, own, items=getattr(sap, "items", None), macola_descriptions=descriptions,
        macola_group_descriptions=groups,
        master_bom=master, vocab=vocab or parttypes.default(),
        macola_parts=set(m_lines["part"].astype(str)) if m_lines is not None and not m_lines.empty else None)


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
#
# Layout (sheets.py): row 1 title band (sheet title in capitals, logo on the right), row 2 a
# one-line description, row 3 the column headers (row 4 on 'Side by side'). Tahoma, at least
# 10 pt for data and 11 pt bold for headers, headers wrapped instead of shrunk, normal case
# everywhere except sheet titles. Readability wins over the BITZER style guide (decisions.md).

THIN = Side(style="thin", color="BFBFBF")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
BAND_LINE = Side(style="medium", color=TITLE_COLOR)
WIDTHS = {
    "Part": 16, "Status": 24, "Severity": 11, "Category": 14, "Note": 45, "Detail": 60,
    "Path": 45, "Paths": 40, "Macola paths": 40, "SAP paths": 40, "Item": 36, "Value": 80,
    "Lvl": 9, "Lvl ": 9, "Macola number": 17, "SAP number": 21, "Macola description": 32,
    "SAP description": 32, "Description": 34, "Macola type": 14, "SAP type": 14,
    "Macola line": 10, "SAP line": 10, "Line": 9, "Level": 8, "Source": 10, "Input row": 10,
    "Macola lines": 12, "SAP lines": 12, "Phantom evidence": 32, "Suggestion detail": 40,
    "Reason": 26, "Finding": 32, "Role": 30, "Number as given": 17, "Part (matching key)": 16,
    "Type": 32, "Macola group": 30, "SAP group": 30,
    "Issue no.": 8, "Theme": 28, "What's wrong": 50, "Evidence": 62, "Suggested check or fix": 42,
    "Reason (Jacob)": 26, "Notes": 30, "Issue key": 22,
}
TEXT_COLUMNS = {"Part", "Number as given", "Part (matching key)", "Macola number", "SAP number",
                "Macola part", "SAP part", "Macola group", "SAP group", "Suggested match", "From unit",
                "To unit"}
QTY_COLUMNS_HINT = ("qty", "Qty", "Difference", "Factor")
LOGO_FILE = Path(__file__).resolve().parent / "ui" / "assets" / "bitzer_logo.png"  # same file the form uses; the build ships it
LOGO_HEIGHT_PX = 38


def write_check_workbook(run: ComparisonRun, path) -> Path:
    """Only the sheets the line check (validation.check_workbook_lines) reads back, nothing for people to
    read. Used for the temporary workbook behind the Side by side output; far quicker than write_workbook."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)
    guide = dict(SHEET_GUIDE)
    _table(wb, PARTS, run.side_by_side, LAYER1_COLUMNS, guide[PARTS], status_col="Status")
    _table(wb, PACKAGING_SHEET, run.packaging, LAYER1_COLUMNS, guide[PACKAGING_SHEET], status_col="Status",
           empty_note="No packaging lines.")
    _table(wb, INACTIVE, run.inactive, INACTIVE_COLUMNS, guide[INACTIVE], highlight=("Finding", RED),
           empty_note="No inactive Macola lines on the as-of date.")
    _table(wb, ALL_LINES, run.all_lines, ALL_LINES_COLUMNS, guide[ALL_LINES])
    wb.active = 0
    wb.save(path)
    return path


def write_workbook(run: ComparisonRun, path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)
    s = run.summary or {}
    head = f"{s.get('model', '')} vs SAP {s.get('sap_material', '')}".strip()
    banner = "Draft – not validated" if not run.validated else "Validated"
    guide = dict(SHEET_GUIDE)

    _summary_sheet(wb, run)
    _findings_sheet(wb, run, guide[FINDINGS_SHEET])
    _side_sheet(wb, run, guide[SIDE_BY_SIDE])
    moved = ""
    if run.other_model:
        moved = (f" {run.other_model_line_count} SAP line(s) of {len(run.other_model)} other-model phantom(s) / "
                 "group(s) and variant group(s) without selection rule were moved to 'Anomalies' (one High "
                 "finding per group): they don't belong to this BOM as compared.")
        n_expl = int(run.side_by_side["Status"].map(order_issues.is_explained).sum()) \
            if not run.side_by_side.empty else 0
        if n_expl:
            moved += (f" {n_expl} quantity difference(s) fully explained by those groups are on 'Parts compared' "
                      "as 'Qty differs (explained by …)', not listed here.")
    _table(wb, DISCREPANCIES, run.discrepancies, LAYER1_COLUMNS, guide[DISCREPANCIES] + moved, status_col="Status")
    _table(wb, PARTS, run.side_by_side, LAYER1_COLUMNS, guide[PARTS], status_col="Status")
    _reason_choices(wb[PARTS], LAYER1_COLUMNS)
    _table(wb, PACKAGING_SHEET, run.packaging, LAYER1_COLUMNS, guide[PACKAGING_SHEET], status_col="Status",
           empty_note="No packaging lines.")
    _table(wb, GROUP_MAP, run.group_map, list(run.group_map.columns) or GROUP_MAP_COLUMNS, guide[GROUP_MAP],
           status_col="Status" if "Status" in run.group_map.columns else None,
           empty_note=None if run.layer2_built else "Layer 2 (group matching) did not run.")
    _table(wb, UNMATCHED, run.unmatched, UNMATCHED_COLUMNS, guide[UNMATCHED],
           empty_note="Every part has a number match on the other side.")
    _table(wb, ANOMALIES, run.anomalies, list(run.anomalies.columns), guide[ANOMALIES], status_col="Severity",
           empty_note="No anomalies found.")
    _table(wb, INACTIVE, run.inactive, INACTIVE_COLUMNS, guide[INACTIVE], highlight=("Finding", RED),
           empty_note="No inactive Macola lines on the as-of date.")
    _table(wb, ALL_LINES, run.all_lines, ALL_LINES_COLUMNS, guide[ALL_LINES])
    _table(wb, CROSSREF, run.crossref, list(run.crossref.columns), guide[CROSSREF])
    _table(wb, OVERRIDES, run.overrides, list(run.overrides.columns), guide[OVERRIDES])
    _table(wb, UNIT_MAP, run.unit_map.to_frame(), UNIT_MAP_COLUMNS, guide[UNIT_MAP])
    for name in (PART_TYPES, ABBREVIATIONS):
        frame = run.vocab.frames.get(name, pd.DataFrame())
        _table(wb, name, frame, list(frame.columns), guide[name])
    _table(wb, US_SPECIFIC, run.us_specific, list(run.us_specific.columns), guide[US_SPECIFIC])
    _table(wb, REJECTED, run.rejected, list(run.rejected.columns), guide[REJECTED])
    for title in (MACOLA_RAW, SAP_RAW, SAP_HEADER_RAW):
        raw = next((r for r in run.raw_sheets if r.title == title), None)
        if raw is not None:
            raw_sheets.write_sheet(wb, raw, FONT)
    _link_raw_rows(wb, run)
    _table(wb, RUN_INFO, pd.DataFrame(run.run_info, columns=["Item", "Value"]), ["Item", "Value"], guide[RUN_INFO])
    _model_equivalences(wb[RUN_INFO], run.model_equivalences)

    logo = _logo_bytes()
    for ws in wb.worksheets:
        _print_setup(ws, head, banner, portrait=ws.title in (SUMMARY, RUN_INFO))
        _apply_font(ws)
        if logo and ws.title not in raw_sheets.RAW_TITLES:  # raw tabs stay plain
            _place_logo(ws, logo)
    wb.active = 0
    wb.save(path)
    return path


# ---- links to the raw source tabs

LINK_FONT_COLOR = "0563C1"


def _link_raw_rows(wb, run: ComparisonRun) -> None:
    """Line numbers on 'All lines', 'Side by side', 'Discrepancies' and 'Parts compared' link to the
    matching row on the raw source tab (jacob 2026-12-04). A cell listing several lines links to the first."""
    targets = [(ALL_LINES, sheets.HEADER_ROW, "Line", None), (SIDE_BY_SIDE, sheets.HEADER_ROW + 1, "Macola line", "Macola"),
               (SIDE_BY_SIDE, sheets.HEADER_ROW + 1, "SAP line", "SAP")]
    for name in (DISCREPANCIES, PARTS):
        targets += [(name, sheets.HEADER_ROW, "Macola lines", "Macola"), (name, sheets.HEADER_ROW, "SAP lines", "SAP")]
    for sheet, header_row, col_name, source in targets:
        if sheet not in wb.sheetnames:
            continue
        ws = wb[sheet]
        label = sheets.label(sheet, col_name)
        header = [c.value for c in ws[header_row]]
        if label not in header:
            continue
        col = header.index(label) + 1
        src_col = header.index(sheets.label(sheet, "Source")) + 1 if source is None else None
        for r in range(header_row + 1, ws.max_row + 1):
            cell = ws.cell(row=r, column=col)
            first = str(cell.value if cell.value is not None else "").split(",")[0].strip()
            if not first.isdigit():
                continue
            src = source or ws.cell(row=r, column=src_col).value
            raw = run.raw_for(str(src))
            row = raw.tab_row(int(first)) if raw is not None else None
            if row is None:
                continue
            cell.hyperlink = f"#'{raw.title}'!A{row}"
            cell.font = Font(name=FONT, size=10, color=LINK_FONT_COLOR, underline="single")


# ---- shared pieces

def _title_band(ws, description: str, width: int) -> None:
    """Row 1: sheet title in capitals; row 2: one-line description. Band spans `width` columns."""
    c = ws.cell(row=sheets.TITLE_ROW, column=1, value=sheets.title(ws.title))
    c.font = Font(name=FONT, size=14, bold=True, color=TITLE_COLOR)
    c.alignment = Alignment(vertical="center")
    ws.row_dimensions[sheets.TITLE_ROW].height = 34
    for col in range(1, max(width, 1) + 1):
        ws.cell(row=sheets.TITLE_ROW, column=col).border = Border(bottom=BAND_LINE)
    d = ws.cell(row=sheets.DESCRIPTION_ROW, column=1, value=description)
    d.font = Font(name=FONT, size=10, italic=True, color="404040")
    d.alignment = Alignment(vertical="center")
    ws.row_dimensions[sheets.DESCRIPTION_ROW].height = 18


def _header_cell(cell, fill: str = HEADER_FILL) -> None:
    cell.font = Font(name=FONT, size=11, bold=True, color="000000")
    cell.fill = PatternFill("solid", fgColor=fill)
    cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    cell.border = BOX


def _apply_font(ws) -> None:
    """Tahoma everywhere, never below 10 pt; keeps bold / italic / colour / larger sizes already set."""
    for row in ws.iter_rows():
        for c in row:
            f = c.font
            size = max(float(f.sz or 10), 10.0)
            if f.name == FONT and (f.sz or 0) >= 10:
                continue
            c.font = Font(name=FONT, size=size, bold=f.b, italic=f.i, color=f.color, underline=f.u)


def _logo_bytes() -> bytes | None:
    """The BITZER logo scaled for the title band, or None (Pillow or the file missing: no logo, no error)."""
    try:
        from io import BytesIO

        from PIL import Image as PILImage
        with PILImage.open(LOGO_FILE) as im:
            w = round(im.width * LOGO_HEIGHT_PX / im.height)
            small = im.convert("RGB").resize((w, LOGO_HEIGHT_PX), PILImage.LANCZOS)
            out = BytesIO()
            small.save(out, format="PNG", optimize=True)
            return out.getvalue()
    except Exception:  # noqa: BLE001 - the logo is decoration only
        return None


def _place_logo(ws, data: bytes) -> None:
    from io import BytesIO

    from openpyxl.drawing.image import Image as XLImage
    last = max(ws.max_column, 6 if ws.title == SUMMARY else 1)
    img = XLImage(BytesIO(data))
    ws.add_image(img, f"{get_column_letter(last)}{sheets.TITLE_ROW}")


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


def _model_equivalences(ws, pairs: list) -> None:
    """Editable 'Model equivalences' table under the run info (empty unless the user filled it in)."""
    r = ws.max_row + 2
    c = ws.cell(r, 1, order_issues.MODEL_EQUIVALENCES)
    c.font = Font(name=FONT, size=11, bold=True)
    ws.cell(r, 2, "Normally empty. Model names match only exactly (spaces, dashes and the SAP suffix K "
                  "removed). To treat another model name as this model, type it in the left column and "
                  "this model in the right column; the next run that reads this report as the previous "
                  "report uses it.").alignment = Alignment(wrap_text=True, vertical="top")
    for i, text in enumerate(order_issues.EQUIV_HEADER, start=1):
        _header_cell(ws.cell(r + 1, i, text))
    for k, (a, b) in enumerate(pairs, start=r + 2):
        ws.cell(k, 1, a).border = BOX
        ws.cell(k, 2, b).border = BOX


def _width(name: str, label: str) -> float:
    base = WIDTHS.get(name, 12)
    # wide enough that a wrapped header needs at most two lines
    return max(base, min(30, len(label) / 2 + 2))


def _fill_for(status: str, severity: str | None = None):
    color = STATUS_FILL.get(status)
    if color is None and order_issues.is_explained(status):
        color = ORANGE
    if color is None and severity is not None:
        color = SEVERITY_FILL.get(severity)
    return PatternFill("solid", fgColor=color) if color else None


def _table(wb, title: str, frame: pd.DataFrame, columns: list, description: str,
           status_col: str | None = None, empty_note: str | None = None, highlight: tuple | None = None) -> None:
    ws = wb.create_sheet(title)
    if frame.empty and empty_note:
        description = f"{description} {empty_note}"
    _title_band(ws, description, len(columns))
    h = sheets.HEADER_ROW
    labels = [sheets.label(title, c) for c in columns]
    for i, lab in enumerate(labels, start=1):
        _header_cell(ws.cell(row=h, column=i, value=lab))
    ws.row_dimensions[h].height = 32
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
    ws.freeze_panes = f"A{h + 1}"
    if ws.max_row > h:
        ws.auto_filter.ref = f"A{h}:{get_column_letter(len(columns))}{ws.max_row}"
    for i, (name, lab) in enumerate(zip(columns, labels), start=1):
        ws.column_dimensions[get_column_letter(i)].width = _width(name, lab)
    _formats(ws, columns, first_row=h + 1)
    ws.print_title_rows = f"{h}:{h}"


def _reason_choices(ws, columns: list) -> None:
    """Drop-down on 'Reason (Jacob)' (free text still allowed) for the obsolete-part findings."""
    from openpyxl.worksheet.datavalidation import DataValidation
    if findings.REASON not in columns:
        return
    col = get_column_letter(columns.index(findings.REASON) + 1)
    dv = DataValidation(type="list", formula1='"' + ",".join(findings.REASON_CHOICES) + '"', allow_blank=True,
                        showErrorMessage=False)
    ws.add_data_validation(dv)
    dv.add(f"{col}{sheets.HEADER_ROW + 1}:{col}{max(ws.max_row, sheets.HEADER_ROW + 1) + 200}")


def _formats(ws, columns: list, first_row: int) -> None:
    for i, name in enumerate(columns, start=1):
        if name in TEXT_COLUMNS:
            fmt = "@"  # part numbers stay text so Excel can't turn 0700... into a number
        elif any(hint in name for hint in QTY_COLUMNS_HINT):
            fmt = "#,##0.######"
        else:
            continue
        for row in ws.iter_rows(min_row=first_row, min_col=i, max_col=i):
            if fmt != "@" and not isinstance(row[0].value, (int, float)):
                continue
            row[0].number_format = fmt


# ---- Findings for SAP team

def _findings_sheet(wb, run: ComparisonRun, description: str) -> None:
    """One row per issue; Severity colours the row (always written too); Status is a drop-down."""
    from openpyxl.worksheet.datavalidation import DataValidation
    cols = sap_findings.COLUMNS
    _table(wb, FINDINGS_SHEET, run.sap_findings, cols, description,
           empty_note="No issues found.")
    ws = wb[FINDINGS_SHEET]
    h = sheets.HEADER_ROW
    sev = cols.index("Severity") + 1
    wrap = {cols.index(c) + 1 for c in ("Theme", "What's wrong", "Evidence", "Suggested check or fix", "Notes",
                                        findings.REASON)}
    for row in ws.iter_rows(min_row=h + 1, max_row=ws.max_row):
        color = SEVERITY_FILL.get(row[sev - 1].value) if row[sev - 1].value else None
        for c in row:
            if color:
                c.fill = PatternFill("solid", fgColor=color)
            c.alignment = Alignment(vertical="top", wrap_text=c.column in wrap)
    col = get_column_letter(cols.index("Status") + 1)
    dv = DataValidation(type="list", formula1='"' + ",".join(sap_findings.STATUS_CHOICES) + '"',
                        allow_blank=True, showErrorMessage=True, errorTitle="Status",
                        error="Choose Open, Confirmed or Not an issue.")
    ws.add_data_validation(dv)
    dv.add(f"{col}{h + 1}:{col}{max(ws.max_row, h + 1) + 200}")


# ---- Side by side

def _side_sheet(wb, run: ComparisonRun, description: str) -> None:
    ws = wb.create_sheet(SIDE_BY_SIDE)
    cols = SIDE_COLUMNS
    nm, ns = len(SIDE_MACOLA), len(SIDE_SAP)
    _title_band(ws, description, len(cols))
    band, h = sheets.HEADER_ROW, sheets.HEADER_ROW + 1
    for start, end, text in ((1, nm, "Macola"), (nm + 1, nm + ns, "SAP"), (nm + ns + 1, len(cols), "Result")):
        ws.cell(row=band, column=start, value=text)
        ws.merge_cells(start_row=band, start_column=start, end_row=band, end_column=end)
        _header_cell(ws.cell(row=band, column=start), BAND_FILL)
    labels = [sheets.label(SIDE_BY_SIDE, c) for c in cols]
    for i, lab in enumerate(labels, start=1):
        _header_cell(ws.cell(row=h, column=i, value=lab))
    ws.row_dimensions[h].height = 32

    idx = {c: i for i, c in enumerate(cols)}
    divider = Side(style="medium", color="404040")
    for values in run.tree[cols].itertuples(index=False):
        ws.append([_cell(v) for v in values])
        row = ws[ws.max_row]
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
                row[idx[num_col]].font = Font(name=FONT, size=10, bold=True)
                row[idx[desc_col]].font = Font(name=FONT, size=10, bold=True)
        for c in (row[nm - 1], row[nm + ns - 1]):  # thick line between the Macola and SAP blocks
            c.border = Border(left=THIN, right=divider, top=THIN, bottom=THIN)

    ws.freeze_panes = f"B{h + 1}"
    if ws.max_row > h:
        ws.auto_filter.ref = f"A{h}:{get_column_letter(len(cols))}{ws.max_row}"
    for i, (name, lab) in enumerate(zip(cols, labels), start=1):
        ws.column_dimensions[get_column_letter(i)].width = _width(name, lab)
    _formats(ws, cols, first_row=h + 1)
    ws.print_title_rows = f"{band}:{h}"


# ---- Summary

def main_findings(run: ComparisonRun) -> list:
    """(finding, severity, count, examples) grouped by theme for the top of the Summary (jacob, 2026-12-03)."""
    l1, an = run.side_by_side, run.anomalies

    def rows(mask):
        return l1[mask] if not l1.empty else l1

    def nums(frame, col="Macola number", alt="SAP number", k=6):
        vals = [str(a or b) for a, b in zip(frame[col], frame[alt])] if not frame.empty else []
        return ", ".join(vals[:k]) + (f" … (+{len(vals) - k})" if len(vals) > k else "")

    def anoms(*types):
        return an[an["Type"].isin(types)] if not an.empty else an

    def parts(frame, k=6):
        vals = [str(x) for x in frame["Part"]] if not frame.empty else []
        return ", ".join(vals[:k]) + (f" … (+{len(vals) - k})" if len(vals) > k else "")

    st = l1["Status"] if not l1.empty else pd.Series(dtype=str)
    from .groups import EMPTY_ASSEMBLY, EMPTY_OTHER, EMPTY_PHYSICAL, UNIT_CHANGE
    from .matching import DIFFERENT_TYPE
    physical = anoms(EMPTY_PHYSICAL)
    physical_parts = set(physical["Part"].astype(str)) if not physical.empty else set()
    # each empty phantom in one theme only: 'on a physical part' wins (laptop rerun 2026-12-03)
    own_empty = anoms(EMPTY_ASSEMBLY, EMPTY_OTHER)
    if not own_empty.empty:
        own_empty = own_empty[(own_empty["Source"] == "SAP") & ~own_empty["Part"].astype(str).isin(physical_parts)]
        own_empty = own_empty.drop_duplicates("Part")
    sharing = anoms(order_issues.OTHER_MODEL_MATCH)
    pairs = rows(st == findings.EMPTY_PAIR)
    # a pair row is one SAP empty phantom + one Macola part; split by the empty-phantom theme it belongs to
    pair_sap = [match_key(x) for x in pairs["SAP number"]] if not pairs.empty else []
    pairs_physical = sum(1 for k in pair_sap if k in physical_parts)
    own_parts = set(own_empty["Part"].astype(str)) if not own_empty.empty else set()
    pairs_own = sum(1 for k in pair_sap if k in own_parts)

    def paired(n, of):
        if not n:
            return ""
        return (f"; {n} of these {of} paired on 'Parts compared' with a Macola part "
                f"(one row each, status '{findings.EMPTY_PAIR}')")
    kits = rows(st == findings.KIT_CONTENTS)
    no_rule = anoms(sap_findings.OPTIONAL_NO_RULE)
    packaging = run.packaging
    packaging = packaging[packaging["Status"] != MATCH] if not packaging.empty else packaging
    obs_a, obs_b = rows(st == findings.SAP_OBSOLETE), rows(st.isin([findings.SAP_DROPPED, INACTIVE_IN_MACOLA]))
    old_and_new = anoms(findings.OLD_AND_REPLACEMENT)
    diff_type = anoms(DIFFERENT_TYPE)
    qty = rows(st == QTY_DIFFERS)
    units = rows(st == UNIT_MISMATCH)
    unit_change = anoms(UNIT_CHANGE)
    other_missing = rows(st.isin([MISSING_IN_SAP, MISSING_IN_MACOLA])
                         & (l1["Category"] != "Packaging")) if not l1.empty else l1
    # one entry per part: a unit mismatch row and a unit-change anomaly on the same part count once
    unit_examples: dict = {}
    for _, u in (units.iterrows() if not units.empty else []):
        unit_examples.setdefault(str(u["Part"]), str(u["Macola number"] or u["SAP number"]))
    for p in (unit_change["Part"].astype(str) if not unit_change.empty else []):
        unit_examples.setdefault(p, p)
    unit_parts, unit_examples = set(unit_examples), list(unit_examples.values())
    kit_text = "; ".join(f"Macola {m} = SAP kit {s} ({n} part(s))" for m, s, n in run.kits if n)
    groups_other = [p for p in run.other_model if p.kind == order_issues.KIND_GROUP]
    groups_variant = [p for p in run.other_model if p.kind == order_issues.KIND_VARIANT]
    explained = rows(st.map(order_issues.is_explained)) if not l1.empty else l1

    def grp(ps, k=6):
        vals = [f"{p.number} ({p.description})" for p in ps]
        return "; ".join(vals[:k]) + (f" … (+{len(vals) - k})" if len(vals) > k else "")
    by_change = [(f"Groups added by change {c} on {v or '(no date)'}: {n}", "High", n, "")
                 for c, v, n in order_issues.by_change(groups_other + groups_variant)]
    return [
        (f"{order_issues.OTHER_MODEL_GROUP} (no special procurement 50)", "High", len(groups_other),
         grp(groups_other)),
        (f"{order_issues.VARIANT_GROUP} (shown separately)", "High", len(groups_variant), grp(groups_variant)),
        *by_change,
        ("Quantity differences explained by groups without rules", "Review", len(explained), nums(explained)),
        ("This model's own phantoms empty in SAP", "Review", len(own_empty),
         parts(own_empty) + paired(pairs_own, len(own_empty))),
        ("   Shares its parts: other-model housings holding this model's group contents", "Review",
         len(sharing), ", ".join(f"{p} ({d})" for p, d in zip(sharing["Part"], sharing["Description"]))
         if not sharing.empty else ""),
        ("Empty phantoms on physical parts", "High", len(physical),
         parts(physical) + paired(pairs_physical, len(physical))),
        ("Optional items without selection rule (every variant gets them)", "High", len(no_rule), parts(no_rule)),
        ("Kits: Macola group = one SAP kit (contents not in export)", "Review", len(kits), kit_text),
        (f"Packaging lines for separate review: {len(packaging)}", "Review", len(packaging), nums(packaging)),
        (findings.OBSOLETE_THEME, "High" if len(obs_a) else "Review", len(obs_a) + len(obs_b),
         "; ".join(x for x in (
             f"replacement on the Macola BOM (High): {len(obs_a)}: {nums(obs_a)}" if len(obs_a) else "",
             f"no replacement on the Macola BOM (Review): {len(obs_b)}: {nums(obs_b)}" if len(obs_b) else "",
         ) if x)),
        ("Old and replacement part both on the Macola BOM", "High", len(old_and_new), parts(old_and_new)),
        ("Different part type in the same position", "High", len(diff_type), parts(diff_type)),
        ("Quantity differences", "High", len(qty), nums(qty)),
        ("Unit problems (units that can't be converted, unit change across a phantom)", "High",
         len(unit_parts), ", ".join(unit_examples[:6]) + (f" … (+{len(unit_examples) - 6})"
                                                          if len(unit_examples) > 6 else "")),
        ("Other parts in one system only", "High", len(other_missing), nums(other_missing)),
    ]


def _summary_sheet(wb, run: ComparisonRun) -> None:
    ws = wb.create_sheet(SUMMARY)
    s = run.summary or {}
    widths = [40, 22, 14, 18, 18, 40]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ncol = len(widths)
    _title_band(ws, f"BOM comparison of Macola {s.get('model', '')} with SAP {s.get('sap_material', '')}. "
                    "Start here; every number links to a detail sheet listed at the bottom.", ncol)
    r = sheets.HEADER_ROW

    def put(row, col, value, bold=False, fill=None, color=None, size=None, wrap=False, italic=False):
        c = ws.cell(row=row, column=col, value=_cell(value))
        c.font = Font(name=FONT, bold=bold, color=color, size=size or 10, italic=italic)
        if fill:
            c.fill = PatternFill("solid", fgColor=fill)
        c.alignment = Alignment(vertical="top", wrap_text=wrap)
        return c

    def section(title):
        nonlocal r
        r += 1
        c = put(r, 1, title, bold=True, size=11, fill=HEADER_FILL)
        for col in range(2, ncol + 1):
            ws.cell(row=r, column=col).fill = PatternFill("solid", fgColor=HEADER_FILL)
        r += 1
        return c

    def table_header(names, merge_last=False):
        nonlocal r
        for col, text in enumerate(names, start=1):
            if text:
                _header_cell(ws.cell(row=r, column=col, value=text))
        if merge_last:
            ws.merge_cells(start_row=r, start_column=len(names), end_row=r, end_column=ncol)
        r += 1

    banner = put(r, 1, run.validation, bold=True, size=11, color="FFFFFF",
                 fill=BANNER_GREEN if run.validated else BANNER_RED, wrap=True)
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
    banner.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[r].height = 30
    r += 1
    for notice in run.notices:  # e.g. "All options listed; not what a variant gets." (configuration.py)
        put(r, 1, notice, bold=True, fill=ORANGE, wrap=True)
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
        ws.row_dimensions[r].height = 30
        r += 1

    section("Main findings")
    table_header(["Finding", "Severity", "Count", "Examples (part numbers)"], merge_last=True)
    for label, sev, n, examples in main_findings(run):
        fill = SEVERITY_FILL.get(sev) if n else None
        put(r, 1, label, bold=bool(n) and sev == "High", fill=fill, wrap=True)
        put(r, 2, sev if n else "None", fill=fill)
        put(r, 3, n, bold=bool(n) and sev == "High", fill=fill)
        put(r, 4, examples, fill=fill, wrap=True)
        ws.merge_cells(start_row=r, start_column=4, end_row=r, end_column=ncol)
        r += 1

    section("Run")
    info = dict(run.run_info)
    for label, value in [
        ("Macola model", s.get("model", "")),
        ("Macola source", info.get("Macola source", "")),
        ("As-of date (Macola)", s.get("as_of", "")),
        ("SAP material", s.get("sap_material", "")),
        ("SAP material type / family", ", ".join(x for x in (
            info.get("SAP material type", ""),
            f"family {info['Family (rtg_no)']} (rtg_no)" if info.get("Family (rtg_no)", "") not in
            ("", "not on the schedule") else "") if x)),
        ("SAP export date", info.get("SAP export date", "")),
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
    table_header(["What", "Severity", "Count"])
    for label, value, sev in [
        ("Real differences (high-severity parts)", real, "High" if real else "None"),
        ("Other-model phantom lines (order issue)", run.other_model_line_count,
         "High" if run.other_model else "None"),
        ("Other-model phantoms (one High finding each)", len(run.other_model), "High" if run.other_model else "None"),
    ]:
        fill = RED if sev == "High" else None
        put(r, 1, label, bold=True)
        put(r, 2, sev, bold=sev == "High", fill=fill)
        put(r, 3, value, bold=sev == "High", fill=fill)
        r += 1

    section("Parts compared (flattened through groups)")
    table_header(["Status", "Severity", "Parts", "What it means"], merge_last=True)
    l1 = run.side_by_side
    for status in [MISSING_IN_SAP, MISSING_IN_MACOLA, INACTIVE_IN_MACOLA, QTY_DIFFERS, UNIT_MISMATCH,
                   *findings.NEW_STATUSES, CONVERTED_MATCH, MATCH]:
        n = int((l1["Status"] == status).sum()) if not l1.empty else 0
        if not n and status in findings.NEW_STATUSES:
            continue
        fill = STATUS_FILL[status]
        sev_s = findings.NEW_SEVERITY.get(status, SEVERITY.get(status, ""))
        put(r, 1, status, fill=fill)
        put(r, 2, sev_s or "Match", fill=fill)
        put(r, 3, n, bold=bool(n) and sev_s == "High", fill=fill)
        put(r, 4, STATUS_MEANING.get(status, ""), fill=fill)
        ws.merge_cells(start_row=r, start_column=4, end_row=r, end_column=ncol)
        r += 1
    other = l1[~l1["Status"].isin(STATUS_MEANING)] if not l1.empty else l1
    for status, n in (other["Status"].value_counts().items() if not other.empty else []):
        sev = other.loc[other["Status"] == status, "Severity"].iloc[0]
        put(r, 1, status, fill=SEVERITY_FILL.get(sev))
        put(r, 2, sev or "Match", fill=SEVERITY_FILL.get(sev))
        put(r, 3, int(n), fill=SEVERITY_FILL.get(sev))
        r += 1
    put(r, 1, "Total parts", bold=True)
    put(r, 3, len(l1), bold=True)
    r += 1
    put(r, 1, f"Packaging lines for separate review: {len(run.packaging)}", fill=ORANGE if len(run.packaging) else None)
    put(r, 2, "Review" if len(run.packaging) else "None", fill=ORANGE if len(run.packaging) else None)
    put(r, 3, len(run.packaging), fill=ORANGE if len(run.packaging) else None)
    put(r, 4, f"On '{PACKAGING_SHEET}'; not in the totals above.")
    ws.merge_cells(start_row=r, start_column=4, end_row=r, end_column=ncol)
    r += 1
    sev = s.get("severity_counts", {})
    put(r, 1, "By severity", bold=True)
    put(r, 2, ", ".join(f"{k}: {v}" for k, v in sorted(sev.items())) or "none")
    ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=ncol)
    r += 1

    section("Order issues: other-model phantoms and groups, variant groups without selection rule")
    if not run.other_model:
        put(r, 1, "None found.", italic=True)
        r += 1
    else:
        table_header(["SAP group", "Severity", "Lines", "Model", "Finding", "Description / change"])
        for p in run.other_model:
            c = put(r, 1, p.number, fill=RED)
            c.number_format = "@"
            put(r, 2, "High", bold=True, fill=RED)
            put(r, 3, p.line_count, fill=RED)
            put(r, 4, p.model, fill=RED)
            put(r, 5, p.label, fill=RED, wrap=True)
            put(r, 6, "; ".join(x for x in (p.description, p.change_text,
                                            f"explains {len(p.explained)} quantity difference(s)"
                                            if p.explained else "") if x), fill=RED, wrap=True)
            r += 1
        for change, valid, n in order_issues.by_change([p for p in run.other_model if p.without_rule]):
            put(r, 1, f"Groups added by change {change} on {valid or '(no date)'}: {n}", bold=True)
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
            r += 1
        put(r, 1, "Each is one High finding on 'Anomalies'. Their lines are not compared and not counted "
                  "in 'Discrepancies'.", italic=True)
        r += 1

    section("Groups (matched by contents)")
    gm = run.group_map
    if not run.layer2_built:
        put(r, 1, "Group matching did not run. Group rows are shown on 'Side by side'.", italic=True)
        r += 1
    elif gm.empty:
        put(r, 1, "No groups found on either side.", italic=True)
        r += 1
    else:
        table_header(["Status", "Severity", "Groups"])
        for status, n in gm["Status"].value_counts().items():
            sev_g = gm.loc[gm["Status"] == status, "Severity"].iloc[0] if "Severity" in gm else ""
            put(r, 1, status, fill=SEVERITY_FILL.get(sev_g))
            put(r, 2, sev_g or "Match", fill=SEVERITY_FILL.get(sev_g))
            put(r, 3, int(n), fill=SEVERITY_FILL.get(sev_g))
            r += 1

    section("Other checks")
    inactive_in_sap = int((run.inactive["In SAP (active)"] == "Yes").sum()) if not run.inactive.empty else 0
    sev_col = run.anomalies.get("Severity", pd.Series(dtype=str))
    table_header(["Check", "Severity", "Count"])
    for label, value, high in [
        ("Anomalies, high severity", int((sev_col == "High").sum()), True),
        ("Anomalies, review", int((sev_col != "High").sum()), False),
        ("Inactive Macola lines (not compared)", len(run.inactive), False),
        ("SAP parts inactive in Macola", inactive_in_sap, True),
        ("Unmatched parts (see suggestions)", len(run.unmatched), False),
    ]:
        alarm = bool(value) and high
        put(r, 1, label, bold=True)
        put(r, 2, ("High" if alarm else "Review") if value else "None", bold=alarm,
            fill=RED if alarm else (ORANGE if value else None))
        put(r, 3, value, bold=alarm, fill=RED if alarm else (ORANGE if value else None))
        r += 1
    if not run.anomalies.empty:
        counts = run.anomalies.groupby(["Type", "Severity"], sort=False).size()
        for (kind, sev_a), n in counts.items():
            put(r, 1, f"   {kind}")
            put(r, 2, sev_a, fill=RED if sev_a == "High" else None)
            put(r, 3, int(n))
            r += 1

    section("Top findings (high severity, first 20)")
    top = l1[l1["Severity"] == "High"].head(20) if not l1.empty else l1
    if top.empty:
        put(r, 1, "No high-severity part differences.", italic=True)
        r += 1
    else:
        table_header(["Status", "Part number", "Qty – Macola", "Qty – SAP", "Description"], merge_last=True)
        for _, t in top.iterrows():
            fill = _fill_for(t["Status"], t["Severity"]).fgColor.rgb[-6:]
            put(r, 1, t["Status"], fill=fill)
            c = put(r, 2, str(t.get("Macola number", "") or t.get("SAP number", "") or t["Part"]))
            c.number_format = "@"
            put(r, 3, f"{_q(t['Macola qty'])} {t['Macola unit']}".strip())
            put(r, 4, f"{_q(t['SAP qty'])} {t['SAP unit']}".strip())
            put(r, 5, t["Macola description"] or t["SAP description"])
            ws.merge_cells(start_row=r, start_column=5, end_row=r, end_column=ncol)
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

    section("Colour legend (the status is always written next to the colour)")
    for color, name, meaning in LEGEND:
        put(r, 1, name, bold=True, fill=color)
        put(r, 2, meaning)
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=ncol)
        r += 1

    section("Sheets in this workbook")
    have_raw = {r.title for r in run.raw_sheets}
    for name, meaning in SHEET_GUIDE:
        if name in raw_sheets.RAW_TITLES and name not in have_raw:
            continue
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
