"""Corrections workbook (jacob, 2026-12-04): what to change in SAP, grouped by root cause.

The Details workbook (report.py) lists symptoms: one row per part. This file lists causes: one row
per correction, sorted by how many differences it clears, with the lines each one explains on an
'Evidence' sheet.

Difference lines
    - every row of 'Parts compared' and 'Packaging (separate review)' that is not a Match or a
      Converted match;
    - every part line (a line with no components) under an SAP group that is left out of the
      comparison because it has no selection rule or names another model (order_issues).

Each difference line is given to exactly one cause, in this order (first that fits wins):
    a. groups without selection rules (variant, other-model and reman groups): every part line under
       them, and the quantity rows they explain. One correction per change number that added them
       (one per group when there is no change number).
    b. emptied phantoms: an SAP phantom with no components where Macola has the parts under the same
       group (same number, or paired on the Group map): the missing parts and the empty phantom.
    c. kits: SAP single part, Macola group: the group's contents and the kit row.
    d. renumbered parts: confirmed cross-reference or High-confidence suggestion pairs (both rows).
    e. packaging (everything inside a Macola GRP,PKG group included): one correction.
    f. superseded / obsolete parts (cases A and B, and Macola's old-and-replacement rows).
    g. unit problems: one correction per part.
    h. everything left: one row per part difference, listed as "remaining" for review.

`build()` checks that every difference line is explained exactly once (CorrectionsError if not).
Status (Open / Done / Not an issue) and Notes are read back from the previous Corrections file by Key.
Nothing here changes the comparison: everything is read from the finished run.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from . import __version__, findings, order_issues, parttypes
from .compare import (CONVERTED_MATCH, INACTIVE_IN_MACOLA, MATCH, MISSING_IN_MACOLA, MISSING_IN_SAP, QTY_DIFFERS,
                      UNIT_MISMATCH)
from .normalize import match_key

SHEET = "Corrections"
EVIDENCE = "Evidence"
WHAT = "Proposed correction (fix on master BOM)"
OLD_WHAT = "What to change in SAP"  # header of files written before v0.9.8 (read back)
SINCE = "Since previous export"  # only when a previous Corrections file is given
COLUMNS = ["#", WHAT, "Why", "Clears", "Severity", "Confidence", "Status", "Checked by", "Notes", "Key"]
EXACT, JUDGMENT = "Exact", "Judgment"
NEW, STILL_OPEN = "New", "Still open"
FRESHNESS = "SAP is being corrected daily: re-export and rerun before acting on any row."
PROPOSAL = "Every row is a proposal for the SAP team to confirm, never an instruction."
EVIDENCE_COLUMNS = ["Correction #", "Part number", "Description", "Macola qty", "Macola unit", "SAP qty",
                    "SAP unit", "SAP path", "Change number", "Difference"]
STATUS_CHOICES = ["Open", "Done", "Not an issue"]
OPEN, DONE = "Open", "Done"
EXPORT_LABEL = "SAP export date"
FAMILY_LABEL = "Family (rtg_no)"
FIXED_PREFIX = "Fixed since "
NO_LONGER_FOUND = "No longer found in this run."
REMAINING_TITLE = "Remaining differences, one by one (review each)"

# causes; ORDER is the assignment order (jacob's a-h, plus paint, group quantities and Macola leftovers,
# from his review of the first Corrections file, 2026-12-04)
NO_RULE, EMPTIED, KIT, RENUMBERED, PACKAGING, OBSOLETE, UNITS, REMAINING = "abcdefgh"
PAINT, GROUP_QTY, NO_ACTION, DUPLICATE, LEVEL, WRONG_VARIANT, SAP_GROUP = "p", "q", "n", "u", "l", "w", "s"
ORDER = [NO_RULE, PAINT, DUPLICATE, WRONG_VARIANT, PACKAGING, NO_ACTION, EMPTIED, KIT, LEVEL, RENUMBERED, OBSOLETE,
         UNITS, GROUP_QTY, SAP_GROUP, REMAINING]
CAUSE_NAMES = {
    NO_RULE: "Group without selection rule", PAINT: "Paint", EMPTIED: "Emptied phantom", KIT: "Kit",
    RENUMBERED: "Renumbered part", PACKAGING: "Packaging", OBSOLETE: "Superseded / obsolete part",
    UNITS: "Unit problem", GROUP_QTY: "Quantities of one group", NO_ACTION: "No action (Macola leftover)",
    REMAINING: "Individual difference", DUPLICATE: "Duplicate in SAP", LEVEL: "Same part, other level",
    WRONG_VARIANT: "Part for another variant", SAP_GROUP: "SAP-only group",
}
# Exact: follows from the part numbers and quantities of the two exports alone.
# Judgment: the tool read descriptions or decided which rows belong together (jacob 2026-12-07, item e).
CONFIDENCE = {
    NO_RULE: JUDGMENT, PAINT: JUDGMENT, DUPLICATE: EXACT, EMPTIED: EXACT, KIT: JUDGMENT, RENUMBERED: JUDGMENT,
    PACKAGING: JUDGMENT, OBSOLETE: EXACT, UNITS: EXACT, GROUP_QTY: EXACT, NO_ACTION: JUDGMENT, REMAINING: EXACT,
    LEVEL: EXACT, WRONG_VARIANT: JUDGMENT, SAP_GROUP: EXACT,
}
MACOLA_PACKAGING_GROUP = re.compile(r"^\s*099-\d{4}-\d{2}")  # any line under a 099-xxxx-xx group (jacob, o)
CO2 = re.compile(r"\bCO2\b", re.IGNORECASE)
# Macola's in-house manufacturing steps are not BOM parts (jacob 2026-12-07, h): raw castings (RAW / RAW CSTG
# in the description, or a number 5xxxxx-00) and machining labour (number ending -X, or MACH LBR)
RAW_WORD = re.compile(r"\bRAW\b")
RAW_NUMBER = re.compile(r"^5\d{5}-00$")
MACHINING_WORDS = ("MACH LBR", "MACH LB ")
NO_ACTION_TITLE = "No action needed (Macola leftovers)"
INFO = "Info"
COUNT_UNITS = {"EA", "PC", "PCS", "ST"}
GALLON_UNITS = {"GA", "GAL", "GLL"}
LEFTOVER_WORDS = ("EMPTY PHANTOM", "NO SELECTION")

OUTPUT_CORRECTIONS = "corrections"  # "Corrections only" (form default)
OUTPUT_BOTH = "both"  # "Corrections + details"
OUTPUT_SIDE = "side"  # jacob 2026-12-14: the simple Side by side workbook (form and command-line default)
OUTPUT_LABELS = {OUTPUT_SIDE: "Side by side", OUTPUT_CORRECTIONS: "Corrections only",
                 OUTPUT_BOTH: "Corrections + details"}


class CorrectionsError(AssertionError):
    """A difference line is not explained exactly once (should never happen; the file is not written)."""


@dataclass
class Correction:
    cause: str
    key: str
    what: str
    why: str
    severity: str
    lines: list = field(default_factory=list)  # evidence dicts (EVIDENCE_COLUMNS without 'Correction #')
    ids: list = field(default_factory=list)  # difference ids it explains
    number: int = 0
    status: str = OPEN
    notes: str = ""
    confidence: str = ""
    checked_by: str = ""
    since: str = ""  # New / Still open / Fixed since <date>, when a previous Corrections file is given
    aliases: list = field(default_factory=list)  # keys this row had before a rule changed (read back by them too)

    def __post_init__(self):
        if not self.confidence and self.cause:
            self.confidence = CONFIDENCE.get(self.cause, JUDGMENT)

    @property
    def clears(self) -> int:
        return len(self.ids)


@dataclass
class Corrections:
    corrections: list  # every cause except h and n, sorted, numbered first
    remaining: list  # cause h, numbered after the corrections
    no_action: list  # cause n: Macola leftovers, severity Info, listed last
    gone: list  # answered corrections from the previous file that are not found any more
    total: int  # difference lines
    matched: int  # parts that match (Match + Converted match)
    converted: int  # of which after a unit conversion
    info: list  # (label, value) shown at the top
    sentence: str
    export_date: str = ""  # SAP export date, bold at the top
    previous: str = ""  # previous Corrections file compared with ("" = none: no 'Since previous export' column)
    fixed_title: str = ""  # section title of the rows the newer export no longer shows
    family_rows: list = field(default_factory=list)  # family.FamilyRow, for the 'Family findings' sheet
    family_note: str = ""  # where the other models were read from ("" = no family view)

    @property
    def explained(self) -> int:
        return sum(c.clears for c in self.corrections)

    @property
    def rows(self) -> list:
        return self.corrections + self.remaining + self.no_action + self.gone


# ---------------------------------------------------------------- helpers

def _s(v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    if isinstance(v, float):
        return f"{v:g}"
    return str(v).strip()


def _ids(cell) -> list:
    return [int(x) for x in str(cell or "").replace(" ", "").split(",") if x.strip().isdigit()]


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _plural(n: int, word: str, many: str | None = None) -> str:
    return f"{n} {word if n == 1 else (many or word + 's')}"


def _range(items: list) -> str:
    items = [i for i in items if i]
    if not items:
        return ""
    if len(items) == 1:
        return f"item {items[0]}"
    return f"items {items[0]}–{items[-1]}" if len(items) > 3 else "items " + ", ".join(items)


class _Sap:
    """SAP line facts: item numbers, change numbers and paths (CS12 items when the export has them)."""

    def __init__(self, sap, context: dict | None = None):
        context = context or {}
        self.family = _s(context.get("family"))
        self.variant = _s(context.get("variant_type"))
        self.lines = sap.lines.set_index(sap.lines["line_id"].astype(int)) if not sap.lines.empty else sap.lines
        items = getattr(sap, "items", None)
        self.items = {}
        if items is not None and not items.empty:
            for r in items.to_dict("records"):
                self.items[int(r["line_id"])] = r
        self.cs12 = getattr(sap, "format", "") == "CS12" or bool(self.items)
        hdr = sap.header
        self.material = _s(hdr.get("material", "")) or _s(hdr.get("file_material", ""))
        self.order = _s(hdr.get("order", ""))

    def item(self, lid) -> str:
        r = self.items.get(int(lid)) if lid is not None else None
        return _s(r.get("item_path") or r.get("item")) if r else ""

    def top_item(self, lid) -> str:
        r = self.items.get(int(lid)) if lid is not None else None
        return _s(r.get("item")) if r else ""

    def change(self, lid) -> str:
        r = self.items.get(int(lid)) if lid is not None else None
        return _s(r.get("change_from")) if r else ""

    def valid_from(self, lid) -> str:
        r = self.items.get(int(lid)) if lid is not None else None
        v = r.get("valid_from") if r else None
        if v is None or (isinstance(v, float) and pd.isna(v)):
            return ""
        return v.strftime("%m/%d/%Y") if hasattr(v, "strftime") else _s(v)

    def parent(self, lid):
        """The parent line (a Series) of an SAP line, or None."""
        try:
            p = self.lines.loc[int(lid), "parent_line_id"]
            return None if p is None or pd.isna(p) else self.lines.loc[int(p)]
        except (KeyError, TypeError, ValueError):
            return None

    def top(self, lid):
        """The level-1 line above an SAP line (the line itself at level 1)."""
        cur = self.lines.loc[int(lid)]
        while True:
            par = self.parent(cur.name)
            if par is None:
                return cur
            cur = par

    def path(self, lid) -> str:
        try:
            return _s(self.lines.loc[int(lid), "path"])
        except (KeyError, TypeError, ValueError):
            return ""

    def bom(self) -> str:
        """Where the fix goes: the master BOM (jacob 2026-12-07: dependencies are fixed, so every correction is
        "fix on master BOM"), with the family and the material it was seen on."""
        text = "Fix on master BOM" + (f" of family {self.family}" if self.family else "")
        seen = []
        if self.material:
            seen.append(f"{self.variant + ' ' if self.variant else ''}{self.material}")
        if self.order and not self.cs12:
            seen.append(f"production order {self.order}")
        return text + (f" (seen on {', '.join(seen)})" if seen else "")

    def where(self, lid) -> str:
        """'item 0030' on a CS12 BOM, else the path on the order."""
        item = self.item(lid)
        if item:
            return f"item {item}"
        path = self.path(lid)
        return f"path {path}" if path else ""


def _qty_text(r, side: str) -> str:
    if not _s(r.get(f"{side} number")):
        return "not on the BOM"
    return f"{_s(r.get(f'{side} qty'))} {_s(r.get(f'{side} unit'))}".strip() or "no quantity"


def _same_unit(a, b) -> bool:
    a, b = _s(a).upper(), _s(b).upper()
    return a == b or {a, b} <= COUNT_UNITS or {a, b} <= GALLON_UNITS


def _from_to(q_from, u_from, q_to, u_to) -> str:
    """'from 3 to 4'; with the units only when they really differ (PC = EA)."""
    if _same_unit(u_from, u_to):
        return f"from {_s(q_from)} to {_s(q_to)}"
    return f"from {_s(q_from)} {_s(u_from)} to {_s(q_to)} {_s(u_to)}"


def manufacturing_step(number, description) -> str:
    """'raw casting' / 'machining labour' when a Macola line is an in-house manufacturing step, else ''."""
    num, desc = _s(number).upper(), " " + _s(description).upper() + " "
    if desc.strip().endswith(" MACH LB") or any(w in desc for w in MACHINING_WORDS) or num.endswith("-X"):
        return "machining labour"
    if RAW_WORD.search(desc) or RAW_NUMBER.match(num):
        return "raw casting"
    return ""


def _same_amount(q1, u1, q2, u2) -> bool:
    """Same quantity, converting through the default Unit map (EA = PC, GA = GAL; no litre conversion; KG never)."""
    from .units import DEFAULT_TOLERANCE, UnitMap
    a, b = _num(q1), _num(q2)
    if a is None or b is None:
        return False
    if _same_unit(u1, u2):
        return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))
    conv = UnitMap().lookup(_s(u1), _s(u2))
    if conv is None or not conv.factor:
        return False
    return abs(a * conv.factor - b) <= DEFAULT_TOLERANCE * max(abs(b), 1e-9)


def _is_paint(r) -> bool:
    return "paint" in _s(r.get("Part type")).lower() or _s(r.get("Category")) == "Paint"


def _short_type(text: str) -> str:
    return _s(text).split(" (")[0].split(" / ")[0].lower()


def _both(r, what: str) -> str:
    """Macola's and SAP's value, 'Macola / SAP' when they differ (e.g. a renumbered part)."""
    m, s_ = _s(r.get(f"Macola {what}")), _s(r.get(f"SAP {what}"))
    if what == "number" and m and s_ and match_key(m) == match_key(s_):
        return m
    return f"{m} / {s_}" if m and s_ and m != s_ else (m or s_)


def _row_evidence(r, sap: _Sap) -> dict:
    sap_ids = _ids(r.get("SAP lines"))
    change = next((c for c in (sap.change(x) for x in sap_ids) if c), "")
    return {
        "Part number": _both(r, "number") or _s(r.get("Part")),
        "Description": _both(r, "description"),
        "Macola qty": _num(r.get("Macola qty")) if _s(r.get("Macola qty")) else "",
        "Macola unit": _s(r.get("Macola unit")),
        "SAP qty": _num(r.get("SAP qty")) if _s(r.get("SAP qty")) else "",
        "SAP unit": _s(r.get("SAP unit")),
        "SAP path": _s(r.get("SAP paths")),
        "Change number": change,
        "Difference": _s(r.get("Status")),
    }


def _line_evidence(lid: int, sap: _Sap, group) -> dict:
    line = sap.lines.loc[lid]
    return {
        "Part number": _s(line.get("part_original")) or _s(line.get("part")),
        "Description": _s(line.get("description")),
        "Macola qty": "", "Macola unit": "",
        "SAP qty": _num(line.get("qty_extended")), "SAP unit": _s(line.get("unit")),
        "SAP path": _s(line.get("path")),
        "Change number": sap.change(lid) or group.change,
        "Difference": f"In SAP only, under {group.number} '{group.description}' (no selection rule)"
        if group.without_rule else f"In SAP only, under other-model phantom {group.number}",
    }


def _descendants(lines: pd.DataFrame, roots: set) -> set:
    """Every line below the roots, at any depth."""
    kids: dict = {}
    for lid, p in zip(lines["line_id"].astype(int), lines["parent_line_id"]):
        if p is not None and not pd.isna(p):
            kids.setdefault(int(p), []).append(lid)
    out, stack = set(), list(roots)
    while stack:
        for k in kids.get(stack.pop(), []):
            if k not in out:
                out.add(k)
                stack.append(k)
    return out


def _descendant_leaves(lines: pd.DataFrame, roots: set) -> set:
    kids: dict = {}
    for lid, p in zip(lines["line_id"].astype(int), lines["parent_line_id"]):
        if p is not None and not pd.isna(p):
            kids.setdefault(int(p), []).append(lid)
    out, stack = set(), list(roots)
    while stack:
        cur = stack.pop()
        for k in kids.get(cur, []):
            stack.append(k)
            if k not in kids:
                out.add(k)
    return out


# ---------------------------------------------------------------- build

def build(run, macola, sap, previous: pd.DataFrame | None = None, part_matches: pd.DataFrame | None = None,
          today: _dt.date | None = None, context: dict | None = None) -> Corrections:
    """Corrections for a finished report.ComparisonRun. previous: the Corrections sheet of the previous file
    (read_sheet; its top block is in previous.attrs["info"]). context: sap_export_date, family, variant_type,
    previous_name (all optional)."""
    context = context or {}
    s = _Sap(sap, context)
    l1 = pd.concat([run.side_by_side, run.packaging], ignore_index=True) \
        if not run.packaging.empty else run.side_by_side.reset_index(drop=True)
    statuses = l1["Status"] if not l1.empty else pd.Series(dtype=str)
    matched = int(statuses.isin([MATCH, CONVERTED_MATCH]).sum())
    converted = int((statuses == CONVERTED_MATCH).sum())
    rows = {i: r for i, r in l1.iterrows() if r["Status"] not in (MATCH, CONVERTED_MATCH)}
    sap_parents = set(sap.lines["parent_line_id"].dropna().astype(int)) if not sap.lines.empty else set()
    diff_lines: dict = {}  # SAP line id -> group (part lines under groups left out of the comparison)
    for p in run.other_model:
        for lid in sorted(p.line_ids):
            if lid not in sap_parents and lid in s.lines.index:
                diff_lines.setdefault(int(lid), p)
    universe = {("L1", i) for i in rows} | {("SAP", lid) for lid in diff_lines}
    free = set(universe)
    out: list = []

    def take(c: Correction, ident, evidence: dict) -> None:
        if ident in free:
            free.discard(ident)
            c.ids.append(ident)
            c.lines.append(evidence)

    def free_rows(pred) -> list:
        return [i for i, r in rows.items() if ("L1", i) in free and pred(r)]

    # a0. master (KMAT) export with Assignment number: level-1 items without a rule, one row per change
    # number; instruction kits go to every variant (Info) (jacob 2026-12-07, v0.9.9)
    covered: set = set()
    master_export = context.get("master_export")
    if master_export is not None and not s.lines.empty:
        from . import master as master_mod
        by_change: dict = {}
        for m in master_mod.no_rule_top(master_export):
            key = f"NO-RULE-ALL:{match_key(m.part)}" if m.applies_to_all else f"NO-RULE:CHANGE:{m.change or m.part}"
            by_change.setdefault(key, []).append(m)
        for key, ms in by_change.items():
            sub = _descendants(sap.lines, {m.line_id for m in ms}) | {m.line_id for m in ms}
            covered |= sub
            c = _master_no_rule(key, ms, s)
            for lid in sorted(sub):
                if lid in diff_lines:
                    take(c, ("SAP", lid), _line_evidence(lid, s, diff_lines[lid]))
            for i in free_rows(lambda r: bool(set(_ids(r.get("SAP lines"))) & sub) and not _s(r.get("Macola number"))):
                take(c, ("L1", i), _row_evidence(rows[i], s))
            out.append(c)

    # a. groups without selection rules
    by_key: dict = {}
    for p in run.other_model:
        if covered and p.line_id is not None and int(p.line_id) in covered:
            continue  # already in a master row above
        if p.kind == order_issues.KIND_PHANTOM:
            key = f"OTHER-MODEL:{match_key(p.part)}"
        elif p.change:
            key = f"NO-RULE:CHANGE:{p.change}"
        else:
            key = f"NO-RULE:{match_key(p.part)}"
        by_key.setdefault(key, []).append(p)
    for key, groups in by_key.items():
        c = _no_rule(key, groups, s)
        for p in groups:
            for lid, g in diff_lines.items():
                if g is p:
                    take(c, ("SAP", lid), _line_evidence(lid, s, p))
            names = set(p.explained)
            for i in free_rows(lambda r: order_issues.is_explained(r["Status"])):
                r = rows[i]
                if {_s(r["Macola number"]), _s(r["SAP number"]), _s(r["Part"])} & names:
                    take(c, ("L1", i), _row_evidence(r, s))
        if c.ids:
            c.why += f" {_explains(c)}"
            out.append(c)

    # p. paint: one decision for all paint lines (jacob 2026-12-04)
    paint = free_rows(_is_paint)
    if paint:
        c = _paint([rows[i] for i in paint], s)
        for i in paint:
            take(c, ("L1", i), _row_evidence(rows[i], s))
        out.append(c)

    m_lines = macola.lines

    no_action_early: list = []

    # u. duplicates: the same SAP part under two different level-1 groups, more in total than Macola has
    # (jacob 2026-12-07, item c; replaces the part's kit row)
    other_ids = order_issues.other_model_line_ids(run.other_model)
    for key, lids in _duplicates(sap, s, other_ids).items():
        m_qty = _macola_qty(m_lines, key)
        s_qty = sum(_num(s.lines.loc[x, "qty_extended"]) or 0.0 for x in lids)
        if not m_qty or s_qty <= m_qty + 1e-9:
            continue
        per_group: dict = {}
        for x in lids:
            top = int(s.top(x).name)
            per_group[top] = per_group.get(top, 0.0) + (_num(s.lines.loc[x, "qty_extended"]) or 0.0)
        if not any(abs(s_qty - q - m_qty) < 1e-9 for q in per_group.values()):
            continue  # not a copy: no one group's quantity is the surplus (e.g. a screw 16 + 2 vs 17)
        c = _duplicate(key, lids, m_qty, s_qty, s, run.kits)
        c.aliases = [f"KIT:{match_key(m)}:{key}" for m, sn, _n in run.kits if match_key(sn) == key]
        for i in free_rows(lambda r: str(r["Part"]) == key):
            take(c, ("L1", i), _row_evidence(rows[i], s))
        for m_num, s_num, _n in run.kits:
            if match_key(s_num) == key:
                for i in free_rows(lambda r: r["Status"] == findings.KIT_CONTENTS
                                   and f"SAP kit {s_num} " in _s(r.get("Note")) + " "):
                    take(c, ("L1", i), _row_evidence(rows[i], s))
        if c.ids:
            out.append(c)

    # w. a part for another variant: a CO2 part (e.g. the CO2 instruction 500006994 in a bag group) on a
    # compressor that isn't CO2 (jacob 2026-12-07, p). Before packaging, so it stays a real finding.
    co2_model = bool(CO2.search(" ".join(_s(x) for x in (
        sap.header.get("material_description", ""), run.summary.get("model", ""), context.get("description", "")))))
    if not co2_model and not m_lines.empty:
        co2_model = bool(m_lines["description"].astype(str).str.contains(r"\bMOD FOR CO2\b", regex=True).any())
    if not co2_model:
        for i in free_rows(lambda r: r["Status"] == MISSING_IN_MACOLA and CO2.search(_s(r.get("SAP description")))):
            r = rows[i]
            sap_ids = _ids(r.get("SAP lines"))
            what_kind = "instruction" if "INSTR" in _s(r["SAP description"]).upper() else "part"
            par = s.parent(sap_ids[0]) if sap_ids else None
            c = Correction(
                WRONG_VARIANT, f"CO2:{r['Part']}",
                f"{s.bom()} → {s.where(sap_ids[0]) if sap_ids else _s(r['SAP number'])}: CO2 {what_kind} on a non-CO2 "
                f"compressor: {_s(r['SAP number'])} '{_s(r['SAP description'])}'"
                + (f" in group {_s(par['part_original']) or _s(par['part'])}" if par is not None else "")
                + ". Proposal: give it a selection rule for CO2 models only, or remove it.",
                "This compressor is not a CO2 model, so it should not get a CO2 part.", "High")
            take(c, ("L1", i), _row_evidence(r, s))
            out.append(c)

    # e. packaging: packaging part types, everything under a Macola packaging group (GRP,PKG or any 099-xxxx-xx
    # group, at any depth) and SAP groups holding the same parts (jacob 2026-12-07, o)
    m_pkg_ids: set = set()
    pkg_roots: set = set()
    m_by_id_all = m_lines.set_index(m_lines["line_id"].astype(int)) if not m_lines.empty else m_lines
    if not m_lines.empty:
        desc = m_lines["description"].astype(str)
        pkg_roots = set(m_lines.loc[m_lines["has_children"].astype(bool) & (
            (m_lines["part_original"].astype(str).str.match(MACOLA_PACKAGING_GROUP)
             & ~desc.str.contains(r"\b(?:PNT|PAINT)\b", case=False, regex=True))  # 099-9999-84 is the paint group
            | desc.str.match(r"^\s*GRP\s*,\s*(PKG|PCKG)\b", case=False)),
            "line_id"].astype(int))
        m_pkg_ids = _descendants(m_lines, pkg_roots)

    def in_m_pkg(r) -> bool:
        ids = _ids(r.get("Macola lines"))
        return bool(ids) and set(ids) <= m_pkg_ids

    s_pkg_groups = set()
    for r in rows.values():
        if in_m_pkg(r):
            for x in _ids(r.get("SAP lines")):
                par = s.parent(x)
                if par is not None:
                    s_pkg_groups.add(int(par.name))

    def in_s_pkg(r) -> bool:
        ids = _ids(r.get("SAP lines"))
        return bool(ids) and all(s.parent(x) is not None and int(s.parent(x).name) in s_pkg_groups for x in ids)

    pkg = free_rows(lambda r: _s(r.get("Category")) == "Packaging" or in_m_pkg(r)
                    or (not _ids(r.get("Macola lines")) and in_s_pkg(r)))
    # the SAP partner of a packaging part (confirmed cross-reference or High suggestion) is packaging too,
    # e.g. labels 963-7000-03 / 996-0023-01 in poly-bag group 099-0021-02 and SAP 500070631 / 500070646
    pkg_aliases = []
    if pkg and part_matches is not None and not part_matches.empty:
        pkg_parts = {str(rows[i]["Part"]) for i in pkg}
        for _, pm in part_matches.iterrows():
            mk, sk = _s(pm.get("Macola part")), _s(pm.get("SAP part"))
            confirmed = _s(pm.get("Method")).lower().startswith("cross") and _s(pm.get("Status")) == "Matched"
            suggested = _s(pm.get("Confidence")) == "High" and any(
                w in _s(pm.get("Status")).lower() for w in ("suggest", "propos"))
            if mk in pkg_parts and sk and sk != mk and (confirmed or suggested):
                partner = free_rows(lambda r: r["Status"] == MISSING_IN_MACOLA and str(r["Part"]) == sk)
                pkg += [i for i in partner if i not in pkg]
                if partner:
                    pkg_aliases.append(f"RENUM:{mk}:{sk}")
                    for x in partner:
                        for y in _ids(rows[x].get("SAP lines")):
                            if s.parent(y) is not None:
                                s_pkg_groups.add(int(s.parent(y).name))
    if pkg:
        used = set()
        for i in pkg:
            for x in _ids(rows[i].get("Macola lines")):
                cur = x
                while cur is not None and cur in m_by_id_all.index:
                    if cur in pkg_roots:
                        used.add(cur)
                    par = m_by_id_all.loc[cur, "parent_line_id"]
                    cur = None if par is None or pd.isna(par) else int(par)
        groups = sorted({_s(x) for x in m_lines.loc[m_lines["line_id"].astype(int).isin(used),
                                                    "part_original"]}) if not m_lines.empty else []
        s_groups = sorted({_s(s.lines.loc[g, "part_original"]) or _s(s.lines.loc[g, "part"]) for g in s_pkg_groups})
        c = Correction(
            PACKAGING, "PACKAGING",
            f"Review packaging separately: {_plural(len(pkg), 'packaging line')} differ"
            + (f" (Macola packaging group {', '.join(groups)})" if groups else "")
            + (f" (SAP group {', '.join(s_groups)})" if s_groups else "")
            + ". Check the SAP packaging BOM, not this BOM.",
            "SAP usually keeps packaging on its own BOM, so these parts are expected to differ here.", "Review",
            aliases=pkg_aliases)
        for i in pkg:
            take(c, ("L1", i), _row_evidence(rows[i], s))
        out.append(c)

    # replacement already in SAP: Macola still has the old number ("REPLACED BY", "USE UP STCK, RPLCD BY",
    # "OBS REPLACED BY"), SAP has the new one (jacob 2026-12-07, n). Before leftovers, which would take the old part.
    for i in free_rows(lambda r: r["Status"] in (MISSING_IN_SAP, findings.OBS_NOT_COMPARED)
                       and not _s(r.get("SAP number"))):
        r = rows[i]
        note = parttypes.obsolete_note(_s(r["Macola description"]))
        news = [k for num in note.replaced_by for k in parttypes.replacement_keys(num)]
        hit = free_rows(lambda x: x["Status"] == MISSING_IN_MACOLA and str(x["Part"]) in news)
        if not news or not hit or ("L1", i) not in free:
            continue
        o = rows[hit[0]]
        same = _same_amount(r["Macola qty"], r["Macola unit"], o["SAP qty"], o["SAP unit"])
        if same:
            c = Correction(
                NO_ACTION, f"REPLACED-IN-SAP:{r['Part']}:{o['Part']}",
                f"No action in SAP: SAP already uses {_s(o['SAP number'])}, the replacement Macola's description names "
                f"for {_s(r['Macola number'])} ('{_s(r['Macola description'])}'), with the same quantity.",
                "The same part under its new number; only Macola still lists the old one.", INFO)
            no_action_early.append(c)
        else:
            sap_ids = _ids(o.get("SAP lines"))
            c = Correction(
                RENUMBERED, f"REPLACED-IN-SAP:{r['Part']}:{o['Part']}",
                f"{s.bom()} → {s.where(sap_ids[0]) if sap_ids else _s(o['SAP number'])}: SAP already uses "
                f"{_s(o['SAP number'])}, the replacement of Macola {_s(r['Macola number'])}; change its quantity "
                f"{_from_to(o['SAP qty'], o['SAP unit'], r['Macola qty'], r['Macola unit'])}, or confirm SAP is right.",
                "The same part under its new number (from Macola's description); the quantities differ.", "High")
            out.append(c)
        take(c, ("L1", i), _row_evidence(r, s))
        take(c, ("L1", hit[0]), _row_evidence(o, s))

    # n. Macola leftovers (Info, own section): obsolete by description, placeholder groups (EMPTY PHANTOM /
    # NO SELECTION) and in-house manufacturing steps (raw castings, machining labour). Before kits, renumbered
    # parts and obsolete parts, so a leftover is never paired with an SAP part (jacob 2026-12-07, h and j).
    no_action = no_action_early
    for m_num, s_num, _n in run.kits:  # a kit whose only Macola contents are manufacturing steps: closed
        inside = free_rows(lambda r: r["Status"] == findings.KIT_CONTENTS
                           and f"SAP kit {s_num} " in _s(r.get("Note")) + " ")
        steps = [manufacturing_step(rows[i]["Macola number"], rows[i]["Macola description"]) for i in inside]
        if not inside or not all(steps):
            continue
        c = Correction(
            NO_ACTION, f"MFG-KIT:{match_key(s_num)}",
            f"No action in SAP: Macola group {m_num} only holds Macola's own manufacturing steps ("
            + ", ".join(f"{_s(rows[i]['Macola number'])} {st}" for i, st in zip(inside, steps))
            + f"); SAP has the finished part {s_num}.",
            "Macola builds this part in house (casting + machining); those steps are not BOM parts in SAP.", INFO,
            aliases=[f"KIT:{match_key(m_num)}:{match_key(s_num)}"])
        for i in inside + free_rows(lambda r: r["Status"] == findings.SAP_KIT and str(r["Part"]) == match_key(s_num)):
            take(c, ("L1", i), _row_evidence(rows[i], s))
        no_action.append(c)
    for i in free_rows(lambda r: not _s(r.get("SAP number")) and _s(r.get("Macola number"))
                       and r["Status"] in (MISSING_IN_SAP, findings.KIT_CONTENTS)):
        r = rows[i]
        desc = _s(r["Macola description"]).upper()
        step = manufacturing_step(r["Macola number"], desc)
        if step:
            reason = f"Macola's in-house manufacturing step ({step}), not a BOM part"
        elif r["Status"] != MISSING_IN_SAP:
            continue
        elif any(w in desc for w in LEFTOVER_WORDS):
            reason = "a placeholder group: its description says " + \
                     " / ".join(w for w in LEFTOVER_WORDS if w in desc)
        elif parttypes.obsolete_note(desc).obsolete:
            reason = "its description says it is obsolete"
        else:
            continue
        c = Correction(
            NO_ACTION, f"LEFTOVER:{r['Part']}",
            f"No action in SAP: Macola {_s(r['Macola number'])} '{_s(r['Macola description'])}' is a leftover "
            f"on the Macola BOM ({reason}).",
            "Macola still lists it, but it isn't a part SAP needs.", INFO)
        take(c, ("L1", i), _row_evidence(r, s))
        no_action.append(c)

    # b. emptied phantoms
    pairs_by_sap: dict = {}
    gm = run.group_map
    if gm is not None and not gm.empty and {"Macola number", "SAP number"} <= set(gm.columns):
        for m_num, s_num in zip(gm["Macola number"], gm["SAP number"]):
            m_num, s_num = _s(m_num), _s(s_num)
            if m_num and s_num and ";" not in m_num and ";" not in s_num:
                pairs_by_sap.setdefault(match_key(s_num), set()).add(match_key(m_num))
    empty = sap.lines[sap.lines["is_phantom"].astype(bool) & ~sap.lines["has_children"].astype(bool)] \
        if not sap.lines.empty else sap.lines
    m_lines = macola.lines
    for _, ph in empty.iterrows():
        lid, k = int(ph["line_id"]), str(ph["part"])
        if lid in other_ids:
            continue
        group_keys = {k} | pairs_by_sap.get(k, set())
        roots = set(m_lines.loc[m_lines["part"].astype(str).isin(group_keys) & m_lines["has_children"].astype(bool),
                                "line_id"].astype(int)) if not m_lines.empty else set()
        inside = _descendant_leaves(m_lines, roots) if roots else set()
        missing = free_rows(lambda r: r["Status"] == MISSING_IN_SAP and _ids(r["Macola lines"])
                            and set(_ids(r["Macola lines"])) <= inside)
        paired = free_rows(lambda r: r["Status"] == findings.EMPTY_PAIR and lid in _ids(r["SAP lines"]))
        if not missing and not paired:
            continue
        m_group = m_lines[m_lines["line_id"].astype(int).isin(roots)] if roots else m_lines.iloc[0:0]
        m_num = _s(m_group["part_original"].iloc[0]) if not m_group.empty else ""
        n = len(missing) + len(paired)
        c = Correction(
            EMPTIED, f"EMPTY:{k}",
            f"{s.bom()} → {s.where(lid) or 'phantom'}: phantom {_s(ph['part_original'])} "
            f"'{_s(ph['description'])}' has no components. Add the {_plural(n, 'part')} Macola has"
            + (f" under group {m_num}" if m_num else "") + " (see Evidence).",
            "This group is empty in SAP, so its parts are never issued; Macola has them.", "High")
        for i in paired + missing:
            take(c, ("L1", i), _row_evidence(rows[i], s))
        for i in free_rows(lambda r: r["Status"] == MISSING_IN_MACOLA and _ids(r["SAP lines"]) == [lid]):
            take(c, ("L1", i), _row_evidence(rows[i], s))
        out.append(c)

    # c. kits
    for m_num, s_num, n in run.kits:
        c = Correction(
            KIT, f"KIT:{match_key(m_num)}:{match_key(s_num)}",
            f"Check on the master BOM of kit {s_num} (CS03): it should hold the {_plural(n, 'part')} of Macola group {m_num} with the "
            "same quantities (see Evidence).",
            f"SAP lists {s_num} as one part, so what is inside it can't be compared from this export.", "Review")
        for i in free_rows(lambda r: r["Status"] == findings.KIT_CONTENTS
                           and f"SAP kit {s_num} " in _s(r.get("Note")) + " "):
            take(c, ("L1", i), _row_evidence(rows[i], s))
        for i in free_rows(lambda r: r["Status"] == findings.SAP_KIT and str(r["Part"]) == match_key(s_num)):
            take(c, ("L1", i), _row_evidence(rows[i], s))
        if c.ids:
            out.append(c)

    # l. same part at another level: Macola has it active inside one of its subassemblies (jacob 2026-12-07, i)
    for i in free_rows(lambda r: r["Status"] == findings.NESTED_IN_MACOLA):
        r = rows[i]
        sap_ids = _ids(r.get("SAP lines"))
        inside = _s(r.get("Note")).split("inside ", 1)[-1].split(", so", 1)[0]
        c = Correction(
            LEVEL, f"LEVEL:{r['Part']}",
            f"{s.bom()} → {s.where(sap_ids[0]) if sap_ids else _s(r['SAP number'])}: {_s(r['SAP number'])} "
            f"'{_s(r['SAP description'])}' is on both BOMs at different levels (Macola: inside {inside}). "
            "Probably no change: confirm SAP's structure gives the same quantity.",
            "Macola keeps this part inside one of its subassemblies; SAP lists it at this level.", "Review",
            aliases=[f"OBS:{r['Part']}"])
        take(c, ("L1", i), _row_evidence(r, s))
        out.append(c)

    # d. renumbered parts. First replacement pairs: Macola has the new number, SAP the old one (and maybe
    # some of the new), and SAP's quantities add up to Macola's (jacob 2026-12-04)
    links: list = []  # (new key, [old keys], how)
    for _, line in m_lines.iterrows() if not m_lines.empty else []:
        note = parttypes.obsolete_note(line["description"])
        for num in note.replaces:
            links.append((str(line["part"]), parttypes.replacement_keys(num),
                          f"Macola's description of {_s(line['part_original'])} says it replaces {num}"))
        for num in note.replaced_by:
            for k in parttypes.replacement_keys(num):
                links.append((k, [str(line["part"])], f"Macola's description of {_s(line['part_original'])} says "
                                                      f"it is replaced by {num}"))
    if part_matches is not None and not part_matches.empty:
        for _, pm in part_matches.iterrows():
            if _s(pm.get("Method")).lower().startswith("cross") and _s(pm.get("Status")) == "Matched":
                links.append((_s(pm.get("Macola part")), [_s(pm.get("SAP part"))], "you confirmed the match"))
    for new, olds, how in links:
        n_row = free_rows(lambda r: str(r["Part"]) == new and r["Status"] in (QTY_DIFFERS, MISSING_IN_SAP))
        o_row = free_rows(lambda r: str(r["Part"]) in olds and r["Part"] != new and r["Status"] == MISSING_IN_MACOLA)
        if not n_row or not o_row:
            continue
        c = _replacement_pair(rows[n_row[0]], rows[o_row[0]], how, s)
        if c is None:
            continue
        c.confidence = EXACT if how == "you confirmed the match" else JUDGMENT
        take(c, ("L1", n_row[0]), _row_evidence(rows[n_row[0]], s))
        take(c, ("L1", o_row[0]), _row_evidence(rows[o_row[0]], s))
        out.append(c)
    if part_matches is not None and not part_matches.empty:
        for _, pm in part_matches.iterrows():
            method, status, conf = _s(pm.get("Method")), _s(pm.get("Status")), _s(pm.get("Confidence"))
            confirmed = method.lower().startswith("cross") and status == "Matched"
            suggested = conf == "High" and any(w in status.lower() for w in ("suggest", "propos"))
            mk, sk = _s(pm.get("Macola part")), _s(pm.get("SAP part"))
            if not (confirmed or suggested) or not mk or not sk or mk == sk:
                continue
            m_row = free_rows(lambda r: r["Status"] == MISSING_IN_SAP and str(r["Part"]) == mk)
            s_row = free_rows(lambda r: r["Status"] == MISSING_IN_MACOLA and str(r["Part"]) == sk)
            if not m_row or not s_row:
                continue
            c = _renumbered(rows[m_row[0]], rows[s_row[0]], confirmed, s)
            c.confidence = EXACT if confirmed else JUDGMENT
            take(c, ("L1", m_row[0]), _row_evidence(rows[m_row[0]], s))
            take(c, ("L1", s_row[0]), _row_evidence(rows[s_row[0]], s))
            out.append(c)

    # f. superseded / obsolete parts
    obs = (findings.SAP_OBSOLETE, findings.SAP_DROPPED, INACTIVE_IN_MACOLA, findings.OBS_NOT_COMPARED)
    for i in free_rows(lambda r: r["Status"] in obs):
        r = rows[i]
        c = _obsolete(r, s)
        if "description" in _s(r.get("Note")).lower() or _s(r.get("Replaced by (from description)")):
            c.confidence = JUDGMENT  # obsolete read from Macola's description, not its flags
        take(c, ("L1", i), _row_evidence(r, s))
        if r["Status"] == findings.SAP_OBSOLETE:
            for j in free_rows(lambda x: x["Status"] == findings.REPLACEMENT_NOT_IN_SAP
                               and f"replacement for {_s(r['SAP number'])};" in _s(x.get("Note"))):
                take(c, ("L1", j), _row_evidence(rows[j], s))
        out.append(c)

    # g. unit problems
    for i in free_rows(lambda r: r["Status"] == UNIT_MISMATCH):
        r = rows[i]
        num = _s(r["SAP number"]) or _s(r["Macola number"])
        sap_ids = _ids(r.get("SAP lines"))
        c = Correction(
            UNITS, f"UNIT:{r['Part']}",
            f"{s.bom()} → {s.where(sap_ids[0]) if sap_ids else 'the part'}: {num} "
            f"'{_s(r['Macola description']) or _s(r['SAP description'])}': check the unit and quantity "
            f"(Macola {_qty_text(r, 'Macola')}, SAP {_qty_text(r, 'SAP')}).",
            "The two systems count this part in different units, so the quantities can't be compared "
            "(KG is never converted).", "High")
        take(c, ("L1", i), _row_evidence(r, s))
        out.append(c)

    # q. quantity differences under the same SAP group and the same Macola group: one row for the group
    by_pair: dict = {}
    m_by_id = m_lines.set_index(m_lines["line_id"].astype(int)) if not m_lines.empty else m_lines
    for i in free_rows(lambda r: r["Status"] == QTY_DIFFERS):
        r = rows[i]
        m_par = {m_by_id.loc[x, "parent_line_id"] for x in _ids(r["Macola lines"]) if x in m_by_id.index}
        s_par = {int(s.parent(x).name) if s.parent(x) is not None else None for x in _ids(r["SAP lines"])}
        if len(m_par) != 1 or len(s_par) != 1 or None in s_par:
            continue
        mp = next(iter(m_par))
        if mp is None or pd.isna(mp):
            continue
        by_pair.setdefault((int(mp), next(iter(s_par))), []).append(i)
    for (mp, sp), idx in by_pair.items():
        if len(idx) < 2:
            continue
        c = _group_quantities([rows[i] for i in idx], m_by_id.loc[mp], s.lines.loc[sp], s, run.vocab)
        for i in idx:
            take(c, ("L1", i), _row_evidence(rows[i], s))
        out.append(c)

    # s. one row per SAP group whose every part line is missing in Macola (jacob 2026-12-07, m)
    by_group: dict = {}
    for i in free_rows(lambda r: r["Status"] == MISSING_IN_MACOLA):
        sap_ids = _ids(rows[i].get("SAP lines"))
        pars = {int(s.parent(x).name) if s.parent(x) is not None else None for x in sap_ids}
        if len(pars) == 1 and None not in pars:
            by_group.setdefault(next(iter(pars)), []).append(i)
    for g, idx in by_group.items():
        leaves = _descendant_leaves(sap.lines, {g})
        covered = {x for i in idx for x in _ids(rows[i].get("SAP lines"))}
        if len(idx) < 2 or not leaves or not leaves <= covered:
            continue
        grp = s.lines.loc[g]
        names = ", ".join(f"{_s(rows[i]['SAP number'])} '{_s(rows[i]['SAP description'])}'" for i in idx)
        stamp = ", ".join(x for x in (s.change(g), s.valid_from(g)) if x)
        c = Correction(
            SAP_GROUP, f"SAP-GROUP:{grp['part']}",
            f"{s.bom()} → {s.where(g) or 'group'}: group {_s(grp['part_original']) or _s(grp['part'])} "
            f"'{_s(grp['description'])}'" + (f" ({stamp})" if stamp else "")
            + f": group without selection rule or not used in US; add a rule or remove it. Its {len(idx)} parts: "
            + names + ".",
            "Macola has none of this group's parts, so the whole group is extra in SAP.", "High")
        for i in idx:
            take(c, ("L1", i), _row_evidence(rows[i], s))
        out.append(c)

    # h. everything left
    remaining = []
    for i in sorted(free_rows(lambda r: True), key=lambda i: (_s(rows[i]["Status"]), str(rows[i]["Part"]))):
        c = _remaining(rows[i], s)
        take(c, ("L1", i), _row_evidence(rows[i], s))
        remaining.append(c)

    # every difference line explained exactly once
    seen = [x for c in out + remaining + no_action for x in c.ids]
    if len(seen) != len(set(seen)) or set(seen) != universe or free:
        raise CorrectionsError(f"{len(universe)} difference lines, {len(set(seen))} explained, "
                               f"{len(seen) - len(set(seen))} twice, {len(free)} left over")

    # master trace (v0.9.9): a duplicate or extra SAP line that a master item added without a rule says so
    if context.get("master") is not None:
        _add_master_trace(out + remaining, rows, s, context["master"])

    order = {c: n for n, c in enumerate(ORDER)}
    out.sort(key=lambda c: (-c.clears, order[c.cause], c.key))
    sev = {"High": 0, "Review": 1}
    remaining.sort(key=lambda c: (sev.get(c.severity, 2), c.key))
    no_action.sort(key=lambda c: c.key)
    listed = out + remaining + no_action
    for n, c in enumerate(listed, start=1):
        c.number = n
    export_date = _s(context.get("sap_export_date"))
    prev_info = dict(previous.attrs.get("info", {})) if previous is not None else {}
    compared = previous is not None and not previous.empty and "Key" in previous
    gone = _read_back(listed, previous, export_date if compared else None)
    for n, c in enumerate(gone, start=len(listed) + 1):
        c.number = n

    total = len(universe)
    explained = sum(c.clears for c in out)
    info = [
        ("Model", _s(run.summary.get("model", ""))),
        ("SAP material", _s(run.summary.get("sap_material", "")) or s.material),
    ]
    if s.variant:
        info.append(("SAP material type", s.variant))
    if s.family:
        info.append((FAMILY_LABEL, s.family))
    info += [
        ("Run date", (today or _dt.date.today()).strftime("%Y-%m-%d")),
        ("Tool version", __version__),
        ("Validation", run.validation),
    ]
    previous_text = ""
    if compared:
        prev_date = _s(prev_info.get(EXPORT_LABEL)) or "unknown date"
        previous_text = f"{_s(context.get('previous_name')) or 'previous Corrections file'} (SAP export {prev_date})"
        info.append(("Compared with", previous_text))
    n_none = sum(c.clears for c in no_action)
    return Corrections(corrections=out, remaining=remaining, no_action=no_action, gone=gone, total=total,
                       matched=matched, converted=converted, info=info,
                       sentence=sentence(len(out), explained, total, matched, n_none),
                       export_date=export_date, previous=previous_text,
                       fixed_title=f"{FIXED_PREFIX}{export_date or 'this export'} (not in this SAP export)")


def sentence(n: int, explained: int, total: int, matched: int = 0, no_action: int = 0) -> str:
    if total == 0:
        return f"No differences: all {_plural(matched, 'part')} match."
    left = total - explained - no_action
    text = (f"{_plural(n, 'correction')} explain{'s' if n == 1 else ''} {explained} of "
            f"{_plural(total, 'difference')}")
    if no_action:
        text += f"; {no_action} need{'s' if no_action == 1 else ''} no action (Macola leftovers)"
    if left:
        return text + f"; {_plural(left, 'difference')} remain{'s' if left == 1 else ''} for review."
    return text + "; none remain."


def _explains(c: Correction) -> str:
    n_lines = sum(1 for x in c.ids if x[0] == "SAP")
    n_qty = sum(1 for x in c.ids if x[0] == "L1")
    parts = []
    if n_lines:
        parts.append(f"adds {_plural(n_lines, 'part line')} that this compressor doesn't have")
    if n_qty:
        parts.append(f"explains {_plural(n_qty, 'quantity difference')}")
    return ("This " + " and ".join(parts) + ".") if parts else ""


def _add_master_trace(corrs: list, rows: dict, s: _Sap, master) -> None:
    """Append 'Master: <part> added to <group> item <n> by <change>, no rule …' to duplicate rows and rows where
    SAP has more than Macola (extra lines)."""
    from . import master as master_mod
    if s.lines.empty:
        return
    for c in corrs:
        if c.cause in (NO_RULE, NO_ACTION, PACKAGING, PAINT):
            continue
        lids = [x[1] for x in c.ids if x[0] == "SAP"]
        for kind, i in c.ids:
            if kind != "L1" or i not in rows:
                continue
            r = rows[i]
            mq, sq = _num(r.get("Macola qty")), _num(r.get("SAP qty"))
            if c.cause == DUPLICATE or not _s(r.get("Macola number")) or (sq is not None and sq > (mq or 0) + 1e-9):
                lids += _ids(r.get("SAP lines"))
        by_part: dict = {}
        for lid in lids:
            if lid not in s.lines.index:
                continue
            par = s.parent(lid)
            by_part.setdefault(_s(s.lines.loc[lid, "part_original"]) or _s(s.lines.loc[lid, "part"]), []).append(
                _s(par.get("part_original")) or _s(par.get("part")) if par is not None else "")
        texts = []
        for part, groups in by_part.items():
            for g in dict.fromkeys(groups):
                x = master_mod.trace_text(master, part, g, [o for o in dict.fromkeys(groups) if o])
                if x and x not in texts:
                    texts.append(x)
        if texts:
            c.what += " Master " + (master.material or "BOM") + ": " + " ".join(texts)


def _master_no_rule(key: str, ms: list, s: _Sap) -> Correction:
    names = "; ".join(f"item {m.item} {m.part} '{m.description}'" for m in ms[:6]) + (" …" if len(ms) > 6 else "")
    first = ms[0]
    if key.startswith("NO-RULE-ALL:"):
        return Correction(
            NO_RULE, key,
            f"No action expected: master {s.material} → {names} has no selection rule; an instruction kit "
            "applies to every variant. Confirm it is meant for all.",
            "Items without a rule go to every variant; for an instruction kit that is normally intended.", INFO)
    added = (f", added by change {first.change}" + (f" valid from {first.valid_from}" if first.valid_from else "")
             if first.change else "")
    what = (f"Fix on master BOM {s.material} (CS12 'Assignment number' 0 or blank) → {_range([m.item for m in ms])}: "
            f"{_plural(len(ms), 'level-1 item')} without selection rule{added} ({names}). Give each a selection "
            "rule (object dependency) so only its own model or variant gets it, or remove it.")
    return Correction(NO_RULE, key, what, "Items without a rule go to every variant built from this master.", "High")


def _no_rule(key: str, groups: list, s: _Sap) -> Correction:
    first = groups[0]
    if first.kind == order_issues.KIND_PHANTOM:
        return Correction(
            NO_RULE, key,
            f"{s.bom()} → {s.where(first.line_id) or 'phantom'}: phantom {first.number} '{first.description}' "
            f"is for model {first.model}. "
            + ("Give it a selection rule so only that model gets it, or remove it." if s.cs12
               else "Remove it from this order, and check why it was put on it."),
            f"This group is for another model ({first.model}); its parts don't belong to this compressor.", "High")
    items = sorted({s.top_item(p.line_id) for p in groups} - {""})
    where = _range(items) or "; ".join(s.where(p.line_id) for p in groups if s.where(p.line_id))
    names = "; ".join(f"{p.number} '{p.description}'" for p in groups[:6]) + (" …" if len(groups) > 6 else "")
    added = (f", added by change {first.change}" + (f" valid from {first.valid_from}" if first.valid_from else "")
             if first.change else "")
    look = "look in CS03 → item → OD column" if s.cs12 else "look in CS03"
    what = (f"{s.bom()} ({look}) → {where}: {_plural(len(groups), 'group')}{added} ({names}). "
            "Give each a selection rule (object dependency) so only its own model or variant gets it, or remove it.")
    kinds = {p.kind for p in groups}
    if kinds == {order_issues.KIND_VARIANT}:
        why = "These groups are for this model but a different kind (e.g. reman), and have no rule, so every " \
              "compressor built from this BOM gets them."
    elif order_issues.KIND_VARIANT in kinds:
        why = "These groups are for other models or a different kind (e.g. reman), and have no rule, so every " \
              "compressor built from this BOM gets them."
    else:
        why = "These groups are for other models and have no rule, so every compressor built from this BOM gets them."
    return Correction(NO_RULE, key, what, why, "High")


def _duplicates(sap, s: _Sap, other_ids: set) -> dict:
    """{part key: [SAP line ids]} for parts (lines with no components) that sit under two or more different
    level-1 groups. Lines under groups left out of the comparison don't count."""
    if sap.lines.empty:
        return {}
    by_part: dict = {}
    for r in sap.lines.itertuples():
        lid = int(r.line_id)
        if lid in other_ids or bool(r.has_children) or r.parent_line_id is None or pd.isna(r.parent_line_id):
            continue
        by_part.setdefault(str(r.part), []).append(lid)
    out = {}
    for key, lids in by_part.items():
        tops = {int(s.top(x).name) for x in lids}
        if len(tops) >= 2:
            out[key] = lids
    return out


def _macola_qty(m_lines: pd.DataFrame, key: str) -> float:
    """Macola's quantity per compressor of a part: its active lines with no components."""
    if m_lines.empty:
        return 0.0
    hit = m_lines[(m_lines["part"].astype(str) == key) & ~m_lines["is_inactive"].fillna(False).astype(bool)]
    return float(sum(_num(v) or 0.0 for v in hit["qty_extended"]))


def _duplicate(key: str, lids: list, m_qty: float, s_qty: float, s: _Sap, kits) -> Correction:
    first = s.lines.loc[lids[0]]
    num = _s(first.get("part_original")) or key
    desc = _s(first.get("description"))
    places = []
    for lid in lids:
        top = s.top(lid)
        stamp = ", ".join(x for x in (s.change(lid) or s.change(top.name), s.valid_from(lid) or s.valid_from(top.name))
                          if x)
        text = f"{_s(top['part_original']) or _s(top['part'])}" + (f" ({stamp})" if stamp else "")
        if text not in places:
            places.append(text)
    under = " and ".join(places) if len(places) <= 2 else ", ".join(places[:-1]) + " and " + places[-1]
    kit = next((m for m, sn, _n in kits if match_key(sn) == key), "")
    what = (f"{s.bom()}: Duplicate in SAP: {num} '{desc}' under {under}; Macola has {m_qty:g}. "
            f"Proposal: keep it in one group only, so SAP has {m_qty:g} instead of {s_qty:g}.")
    if kit:
        what += f" (SAP lists it as one part; Macola group {kit} holds its contents, see Evidence.)"
    why = (f"The same part is in two different groups in SAP, so {s_qty:g} are issued per compressor where "
           f"Macola has {m_qty:g}.")
    return Correction(DUPLICATE, f"DUP:{key}", what, why, "High")


def _paint(prs: list, s: _Sap) -> Correction:
    """One row for all paint lines: gallons compared when both sides have them, 2-part vs 1-part system."""
    mac = [r for r in prs if _s(r.get("Macola number"))]
    sap = [r for r in prs if _s(r.get("SAP number"))]

    def qty(r, side):
        return f"{_s(r[side + ' qty'])} {_s(r[side + ' unit'])}".strip()

    def gal(rs, side):
        hits = [r for r in rs if _s(r[side + " unit"]).upper() in GALLON_UNITS and _num(r[side + " qty"]) is not None]
        return sum(_num(r[side + " qty"]) for r in hits), hits

    m_gal, m_hits = gal(mac, "Macola")
    s_gal, s_hits = gal(sap, "SAP")
    parts = []
    if m_hits and s_hits:
        parts.append(
            f"Compared in gallons: Macola {m_gal:g} gal ("
            + ", ".join(f"{_s(r['Macola number'])} '{_s(r['Macola description'])}'" for r in m_hits)
            + f") vs SAP {s_gal:g} gal ("
            + ", ".join(f"{_s(r['SAP number'])} '{_s(r['SAP description'])}'" for r in s_hits) + ").")
    elif mac:
        parts.append("Macola paint: " + "; ".join(f"{_s(r['Macola number'])} '{_s(r['Macola description'])}' "
                                                   f"{qty(r, 'Macola')}" for r in mac) + ".")
    hit_ids = {id(r) for r in s_hits}
    others = [r for r in sap if id(r) not in hit_ids]

    def sap_text(r):
        ids = _ids(r.get("SAP lines"))
        line = s.lines.loc[ids[0]] if ids and ids[0] in s.lines.index else None
        empty = line is not None and bool(line["is_phantom"]) and not bool(line["has_children"])
        return f"{_s(r['SAP number'])} '{_s(r['SAP description'])}' {qty(r, 'SAP')}" + \
            (" (empty phantom)" if empty else "")
    m_text = " ".join(_s(r["Macola description"]).upper() for r in mac)
    s_text = " ".join(_s(r["SAP description"]).upper() for r in sap)
    two_part = "HARDENER" in s_text and "HARDENER" not in m_text
    if others:
        lead = (f"SAP 2-part system; Macola 1-part{' DTM' if 'DTM' in m_text else ''} paint. SAP also has "
                if two_part else "Other paint lines in SAP: ")
        parts.append(lead + "; ".join(sap_text(r) for r in others) + ".")
    items = sorted({s.where(x) for r in sap for x in _ids(r.get("SAP lines"))} - {""})
    if two_part:  # BITZER US uses 1-part paint only (jacob, 2026-12-07)
        def desc(r):
            return _s(r["SAP description"]).upper()
        remove = [r for r in sap if "HARDENER" in desc(r)]
        primer = [r for r in sap if "PRIMER" in desc(r) and "HARDENER" not in desc(r)]
        taken = {id(r) for r in remove + primer}
        top = [r for r in sap if id(r) not in taken]
        us = "; ".join(f"{_s(r['Macola number'])} {qty(r, 'Macola')}" for r in mac)
        action = (" BITZER US uses 1-part paint only: remove the hardener(s) "
                  + ", ".join(_s(r["SAP number"]) for r in remove)
                  + (" and the primer " + ", ".join(sap_text(r).split(" '")[0] + (" (empty phantom)" if "empty phantom"
                     in sap_text(r) else "") for r in primer) if primer else "")
                  + (", and set the top coat " + ", ".join(_s(r["SAP number"]) for r in top) if top
                     else ", and add the top coat")
                  + f" to the US paint and quantity{' (Macola ' + us + ')' if us else ''}"
                  + (f" ({', '.join(items)})" if items else "") + ".")
    else:
        action = (" Decide which paint system BITZER US uses, then set the paint lines and quantities"
                  + (f" ({', '.join(items)})" if items else "") + " to match.")
    what = f"{s.bom()}, paint (one decision for all paint lines): " + " ".join(parts) + action
    why = ("The paint is set up differently in the two systems, so its lines can't be compared one by one; "
           "it is one decision, not several missing parts.")
    return Correction(PAINT, "PAINT", what, why, "High")


def _replacement_pair(n, o, how: str, s: _Sap):
    """One row for a new number in Macola and the old number in SAP whose quantities add up; None if they don't."""
    mq, sq_new, sq_old = _num(n["Macola qty"]), _num(n["SAP qty"]) or 0.0, _num(o["SAP qty"])
    if mq is None or sq_old is None:
        return None
    if not _same_unit(n["Macola unit"], o["SAP unit"]) or (sq_new and not _same_unit(n["Macola unit"], n["SAP unit"])):
        return None
    if abs(mq - (sq_new + sq_old)) > 1e-6:
        return None
    new_num = _s(n["SAP number"]) or _s(n["Macola number"])
    old_num = _s(o["SAP number"])
    o_ids = _ids(o.get("SAP lines"))
    parents = []
    for x in o_ids:
        par = s.parent(x)
        if par is not None:
            kind = "kit" if not bool(par["is_phantom"]) else "group"
            text = f"{kind} {_s(par['part_original']) or _s(par['part'])}"
            if text not in parents:
                parents.append(text)
    where_old = " and ".join(parents)
    sums = (f"SAP {sq_new:g} × {new_num} + {sq_old:g} × {old_num}" if sq_new else f"SAP {sq_old:g} × {old_num}")
    what = (f"{s.bom()}{' → ' + s.where(o_ids[0]) if o_ids else ''}: Part-number change, quantity matches "
            f"(Macola {mq:g} = {sums}{' in ' + where_old if where_old else ''}). Replace {old_num} with {new_num}"
            f"{' in ' + where_old.split(' ', 1)[1] if where_old else ''}, or accept the old number.")
    why = f"The same part has a new number ({how}); SAP still uses the old number in places, and the total is the same."
    return Correction(RENUMBERED, f"REPL:{n['Part']}:{o['Part']}", what, why, "Review")


def _group_quantities(grs: list, m_group, s_group, s: _Sap, vocab) -> Correction:
    """One row for quantity differences that all sit in the same SAP group and the same Macola group."""
    ratios = []
    items = []
    for r in grs:
        mq, sq = _num(r["Macola qty"]), _num(r["SAP qty"])
        ratios.append(sq / mq if mq else None)
        name = _short_type(r.get("Part type")) or _s(r["SAP description"]) or "part"
        items.append(f"{name} {_s(r['SAP number']) or _s(r['Macola number'])} {_s(r['SAP qty'])} vs "
                     f"{_s(r['Macola qty'])}")
    s_num, s_desc = _s(s_group["part_original"]) or _s(s_group["part"]), _s(s_group["description"])
    m_num, m_desc = _s(m_group["part_original"]) or _s(m_group["part"]), _s(m_group["description"])
    kind = _short_type(vocab.part_type(s_desc) if vocab is not None else "") or "group"
    same = ratios and None not in ratios and max(ratios) - min(ratios) < 1e-9
    r0 = ratios[0] if same else None
    if same and abs(r0 - 0.5) < 1e-9:
        summary = f"SAP group has half of Macola's quantities: one {kind} set missing in SAP, or one extra in Macola."
    elif same and abs(r0 - 2) < 1e-9:
        summary = f"SAP group has twice Macola's quantities: one {kind} set extra in SAP, or one missing in Macola."
    elif same:
        summary = f"Every quantity in SAP is {r0:g} × Macola's: check the quantity of the group itself."
    else:
        summary = "Several quantities in this group differ: check the group as a whole."
    what = (f"{s.bom()} → {s.where(s_group.name) or 'group'}: SAP group {s_num} '{s_desc}' vs Macola group {m_num} "
            f"'{m_desc}': " + ", ".join(items) + " (SAP vs Macola). " + summary)
    why = (f"These {len(grs)} parts sit in the same group in both systems and differ together, so it is one problem "
           "with the group, not separate ones.")
    return Correction(GROUP_QTY, f"GROUP-QTY:{s_group['part']}:{m_group['part']}", what, why, "High")


def _renumbered(m, sp, confirmed: bool, s: _Sap) -> Correction:
    m_num, s_num = _s(m["Macola number"]), _s(sp["SAP number"])
    mq, sq = _num(m["Macola qty"]), _num(sp["SAP qty"])
    mu, su = _s(m["Macola unit"]).upper(), _s(sp["SAP unit"]).upper()
    qty_differs = mq is not None and sq is not None and not _same_amount(mq, mu, sq, su)
    sap_ids = _ids(sp.get("SAP lines"))
    first = ("Nothing to change if they are the same part: " if not qty_differs else "") + \
        f"confirm SAP {s_num} is Macola {m_num} ('Cross-reference' sheet of the Details report)"
    if qty_differs:
        bom = s.bom()
        first += (f"; then {bom[0].lower() + bom[1:]} → {s.where(sap_ids[0]) if sap_ids else s_num}: change the quantity of {s_num} "
                  f"{_from_to(f'{sq:g}', su, f'{mq:g}', mu)}, or confirm SAP is right")
    why = ("The same part has a different number in each system"
           + (" (you confirmed the match)" if confirmed else " (suggested: same description)")
           + (", and the quantities differ." if qty_differs else "."))
    if not qty_differs and not _same_unit(mu, su) and mq is not None and sq is not None:
        why += f" The quantities are the same amount: Macola {mq:g} {mu} = SAP {sq:g} {su} (converted, L = GAL × 3.785)."
    if qty_differs and len(sap_ids) > 1:
        parents = sorted({_s(s.parent(x)["part_original"]) for x in sap_ids if s.parent(x) is not None})
        tops = []
        for x in sap_ids:
            top = s.top(x)
            text = f"{_s(top['part_original']) or _s(top['part'])} '{_s(top['description'])}'"
            if text not in tops:
                tops.append(text)
        what_kind = "label" if "label" in _s(sp.get("Part type")).lower() else "part"
        why += (f" SAP has it under {', '.join(parents) or 'the BOM'} in {len(sap_ids)} places (inside "
                + " and inside ".join(tops) + f"), so the {sq:g} vs {mq:g} may be a misplaced {what_kind} rather "
                "than a count.")
    return Correction(RENUMBERED, f"RENUM:{m['Part']}:{sp['Part']}", first + ".", why,
                      "High" if qty_differs else "Review")


def _obsolete(r, s: _Sap) -> Correction:
    status = r["Status"]
    sap_ids = _ids(r.get("SAP lines"))
    where = f"{s.bom()} → {s.where(sap_ids[0])}" if sap_ids else s.bom()
    old = _s(r["SAP number"]) or _s(r["Macola number"])
    note = _s(r.get("Note"))
    if status == findings.SAP_OBSOLETE:
        new = ""
        if "Macola uses " in note:
            new = note.split("Macola uses ", 1)[1].split(" ", 1)[0]
        return Correction(
            OBSOLETE, f"OBS:{r['Part']}",
            f"{where}: replace {old} with {new or 'the Macola replacement'}, or confirm BITZER US keeps {old}.",
            f"SAP uses a part Macola has made obsolete; Macola uses {new or 'a replacement'} instead.", "High")
    if status == findings.OBS_NOT_COMPARED:
        return Correction(
            OBSOLETE, f"OBS-MACOLA:{r['Part']}",
            f"Nothing to change in SAP: Macola still lists old part {old} next to its replacement "
            f"({_s(r.get('Replaced by (from description)')) or 'see Evidence'}); only the replacement is compared.",
            "The old part is marked replaced in Macola, so it is not expected in SAP.", "Review")
    return Correction(
        OBSOLETE, f"OBS:{r['Part']}",
        f"{where}: check whether {old} is still needed; remove it if not.",
        "Macola dropped this part and has no replacement for it on this BOM.", "Review")


def _remaining(r, s: _Sap) -> Correction:
    status = r["Status"]
    m_num, s_num = _s(r["Macola number"]), _s(r["SAP number"])
    desc = _s(r["Macola description"]) or _s(r["SAP description"])
    sap_ids = _ids(r.get("SAP lines"))
    where = s.where(sap_ids[0]) if sap_ids else ""
    if status == MISSING_IN_SAP:
        return Correction(
            REMAINING, f"ONLY-MACOLA:{r['Part']}",
            f"{s.bom()}: add {m_num} '{desc}', {_s(r['Macola qty'])} {_s(r['Macola unit'])} per compressor "
            f"(Macola: {_s(r['Macola paths'])}), or confirm it isn't needed.",
            "Macola has this part and SAP doesn't.", "High")
    if status == MISSING_IN_MACOLA:
        return Correction(
            REMAINING, f"ONLY-SAP:{r['Part']}",
            f"{s.bom()} → {where or s_num}: check why {s_num} '{desc}' is there; remove it or confirm it belongs.",
            "SAP has this part and Macola doesn't.", "High")
    if status == QTY_DIFFERS:
        return Correction(
            REMAINING, f"QTY:{r['Part']}",
            f"{s.bom()} → {where or s_num}: change the quantity of {s_num or m_num} '{desc}' "
            f"{_from_to(r['SAP qty'], r['SAP unit'], r['Macola qty'], r['Macola unit'])} per compressor, "
            "or confirm SAP is right.",
            "The two systems have a different quantity of this part.", "High")
    return Correction(
        REMAINING, f"DIFF:{r['Part']}",
        f"{s.bom()}{' → ' + where if where else ''}: check {m_num or s_num} '{desc}' ({status}).",
        _s(r.get("Note")) or "The two systems differ on this part.", _s(r.get("Severity")) or "Review")


def _read_back(current: list, previous: pd.DataFrame | None, export_date: str | None = None) -> list:
    """Status, Checked by and Notes from the previous Corrections sheet, by Key.

    export_date given (a previous Corrections file is compared, jacob 2026-12-07 item f): every current row gets
    'Since previous export' = New or Still open, and every row the previous file still had open that this run
    no longer finds is returned as "Fixed since <export_date>" and closed (Status Done when it was Open).
    Without export_date only answered rows not found any more are returned, so no answer is lost."""
    if previous is None or previous.empty or "Key" not in previous:
        return []
    answers = {}
    for _, p in previous.iterrows():
        key = _s(p.get("Key"))
        if key:
            answers[key] = p
    compare = export_date is not None
    keys = set()
    for c in current:
        keys.update([c.key] + list(c.aliases))
        a = answers.get(c.key)
        if a is None:
            a = next((answers[k] for k in c.aliases if k in answers), None)
        if compare:
            c.since = STILL_OPEN if a is not None and not _was_fixed(a) else NEW
        if a is not None:
            c.status = _s(a.get("Status")) or OPEN
            c.notes = _s(a.get("Notes"))
            c.checked_by = _s(a.get("Checked by"))
    gone = []
    fixed_text = f"Fixed since {export_date}" if export_date else "Fixed since this export"
    for key, a in answers.items():
        status, notes = _s(a.get("Status")), _s(a.get("Notes"))
        if key in keys:
            continue
        what = _s(a.get(WHAT)) or _s(a.get(OLD_WHAT))
        answered = bool(notes or (status and status != OPEN))
        if compare and not _was_fixed(a) and not what.startswith(NO_LONGER_FOUND):
            closed = f"Closed automatically: not in the SAP export of {export_date or 'this run'}."
            gone.append(Correction("", key, what, _s(a.get("Why")), _s(a.get("Severity")),
                                   status=DONE if status in ("", OPEN) else status,
                                   notes=f"{notes} {closed}".strip(), confidence=_s(a.get("Confidence")),
                                   checked_by=_s(a.get("Checked by")), since=fixed_text))
            continue
        if not answered:
            continue
        if not what.startswith(NO_LONGER_FOUND) and not _was_fixed(a):
            what = f"{NO_LONGER_FOUND} Was: {what}"
        gone.append(Correction("", key, what, _s(a.get("Why")), "", status=status or OPEN, notes=notes,
                               confidence=_s(a.get("Confidence")), checked_by=_s(a.get("Checked by")),
                               since=_s(a.get(SINCE))))
    return gone


def _was_fixed(a) -> bool:
    return _s(a.get(SINCE)).startswith("Fixed since")


# ---------------------------------------------------------------- read back

def read_sheet(path) -> pd.DataFrame | None:
    """The Corrections sheet of a previous Corrections file as text (None when the file has none)."""
    from openpyxl import load_workbook

    wb = load_workbook(Path(path), read_only=True, data_only=True)
    try:
        if SHEET not in wb.sheetnames:
            return None
        rows = list(wb[SHEET].iter_rows(values_only=True))
    finally:
        wb.close()
    h = next((i for i, r in enumerate(rows) if r and _s(r[0]) == "#" and "Key" in [_s(v) for v in r]), None)
    if h is None:
        return None
    header = [_s(v) for v in rows[h]]
    body = [[_s(v) for v in r[:len(header)]] + [""] * (len(header) - len(r)) for r in rows[h + 1:]]
    frame = pd.DataFrame([b for b in body if any(b)], columns=header)
    info = {}
    for r in rows[:h]:
        if r and len(r) > 1 and _s(r[0]) and _s(r[1]):
            info[_s(r[0])] = _s(r[1])
    frame.attrs["info"] = info
    return frame


def previous_model(previous: pd.DataFrame | None) -> str:
    """The model a previous Corrections sheet was made for ("" when not known)."""
    return _s(dict(previous.attrs.get("info", {})).get("Model")) if previous is not None else ""


# ---------------------------------------------------------------- Excel

WIDTHS = {"#": 6, WHAT: 70, "Why": 46, "Clears": 9, "Severity": 11, "Confidence": 12, "Status": 14,
          "Checked by": 14, SINCE: 16, "Notes": 30, "Key": 24}


def columns(corr: Corrections) -> list:
    """The Corrections sheet's columns; 'Since previous export' only when a previous file was compared."""
    if not corr.previous:
        return list(COLUMNS)
    cols = list(COLUMNS)
    cols.insert(cols.index("Status"), SINCE)
    return cols
EVIDENCE_WIDTHS = {"Correction #": 11, "Part number": 16, "Description": 34, "Macola qty": 11, "Macola unit": 9,
                   "SAP qty": 11, "SAP unit": 9, "SAP path": 50, "Change number": 16, "Difference": 40}


def file_name(model: str, today: _dt.date | None = None, material: str = "NOZMAV") -> str:
    import re
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", str(model or "")).strip("-") or "BOM"
    mat = re.sub(r"[^A-Za-z0-9._-]+", "-", str(material or "")).strip("-") or "NOZMAV"
    return f"{safe}_{mat}_CORRECTIONS_{(today or _dt.date.today()).strftime('%Y-%m-%d')}.xlsx"


def write_workbook(corr: Corrections, path) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    from . import report as rp

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = columns(corr)
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET
    rp._title_band(ws, "One row per proposed fix on the master BOM, the one that clears the most differences first. "
                       "The 'Evidence' sheet lists the lines each correction explains.", len(cols))
    # freshness first (jacob 2026-12-07, item f): the SAP export date in bold, and the daily-correction warning
    ws.cell(3, 1, EXPORT_LABEL).font = Font(name=rp.FONT, size=12, bold=True)
    ws.cell(3, 2, corr.export_date or "unknown").font = Font(name=rp.FONT, size=12, bold=True)
    ws.cell(4, 1, FRESHNESS).font = Font(name=rp.FONT, size=11, bold=True, color=rp.BANNER_RED)
    ws.cell(5, 1, PROPOSAL).font = Font(name=rp.FONT, size=10, bold=True)
    r = 6
    for label, value in corr.info:
        ws.cell(r, 1, label).font = Font(name=rp.FONT, size=10, bold=True)
        ws.cell(r, 2, value)
        r += 1
    c = ws.cell(r, 1, corr.sentence)
    c.font = Font(name=rp.FONT, size=12, bold=True, color=rp.TITLE_COLOR)
    r += 2
    header_row = r
    for i, name in enumerate(cols, start=1):
        rp._header_cell(ws.cell(header_row, i, name))
    ws.row_dimensions[header_row].height = 30

    ev = wb.create_sheet(EVIDENCE)
    rp._title_band(ev, "For each correction #, the difference lines it explains. Quantities are per compressor.",
                   len(EVIDENCE_COLUMNS))
    eh = 3
    for i, name in enumerate(EVIDENCE_COLUMNS, start=1):
        rp._header_cell(ev.cell(eh, i, name))
    ev.row_dimensions[eh].height = 30
    first_ev: dict = {}
    for c in corr.rows:
        for line in c.lines:
            ev.append([c.number] + [line.get(k, "") for k in EVIDENCE_COLUMNS[1:]])
            first_ev.setdefault(c.number, ev.max_row)
            for cell in ev[ev.max_row]:
                cell.border = rp.BOX
                cell.alignment = Alignment(vertical="top", wrap_text=False)

    wrap = {cols.index(x) + 1 for x in (WHAT, "Why", "Notes")}

    def put(c: Correction) -> None:
        values = {"#": c.number, WHAT: c.what, "Why": c.why, "Clears": c.clears if c.cause else "",
                  "Severity": c.severity, "Confidence": c.confidence, "Status": c.status, "Checked by": c.checked_by,
                  SINCE: c.since, "Notes": c.notes, "Key": c.key}
        ws.append([values[k] for k in cols])
        row = ws[ws.max_row]
        for cell in row:
            cell.border = rp.BOX
            cell.alignment = Alignment(vertical="top", wrap_text=cell.column in wrap)
        color = (rp.BLUE if c.severity == INFO else rp.SEVERITY_FILL.get(c.severity)) if c.severity else None
        if color:
            row[cols.index("Severity")].fill = PatternFill("solid", fgColor=color)
        row[cols.index("Key")].font = Font(name=rp.FONT, size=10, color="808080")
        if c.number in first_ev:
            link = row[cols.index("Clears")]
            link.hyperlink = f"#'{EVIDENCE}'!A{first_ev[c.number]}"
            link.font = Font(name=rp.FONT, size=10, color=rp.LINK_FONT_COLOR, underline="single")

    def section(text: str) -> None:
        ws.append([text])
        ws.cell(ws.max_row, 1).font = Font(name=rp.FONT, size=11, bold=True)

    for c in corr.corrections:
        put(c)
    if corr.remaining:
        section(REMAINING_TITLE)
        for c in corr.remaining:
            put(c)
    if corr.no_action:
        section(NO_ACTION_TITLE)
        for c in corr.no_action:
            put(c)
    fixed = [c for c in corr.gone if c.since.startswith("Fixed since") and corr.previous
             and c.notes.endswith("not in the SAP export of " + (corr.export_date or "this run") + ".")]
    older = [c for c in corr.gone if c not in fixed]
    if fixed:
        section(corr.fixed_title)
        for c in fixed:
            put(c)
    if older:
        section("Answered earlier, not found in this run")
        for c in older:
            put(c)
    ws.append([])
    ws.append(["", f"{_plural(corr.matched, 'part')} match"
               + (f" ({corr.converted} after a unit conversion from the Unit map)" if corr.converted else "") + "."])
    ws.cell(ws.max_row, 2).font = Font(name=rp.FONT, size=11, bold=True, color=rp.BANNER_GREEN)
    last = ws.max_row

    col = get_column_letter(cols.index("Status") + 1)
    dv = DataValidation(type="list", formula1='"' + ",".join(STATUS_CHOICES) + '"', allow_blank=True,
                        showErrorMessage=True, errorTitle="Status", error="Choose Open, Done or Not an issue.")
    ws.add_data_validation(dv)
    dv.add(f"{col}{header_row + 1}:{col}{last + 100}")
    for i, name in enumerate(cols, start=1):
        ws.column_dimensions[get_column_letter(i)].width = WIDTHS[name]
    for i, name in enumerate(EVIDENCE_COLUMNS, start=1):
        ev.column_dimensions[get_column_letter(i)].width = EVIDENCE_WIDTHS[name]
        if name in ("Part number", "Change number"):
            for row in ev.iter_rows(min_row=eh + 1, min_col=i, max_col=i):
                row[0].number_format = "@"
    ws.freeze_panes = f"A{header_row + 1}"
    ws.print_title_rows = f"{header_row}:{header_row}"
    ev.freeze_panes = f"A{eh + 1}"
    if ev.max_row > eh:
        ev.auto_filter.ref = f"A{eh}:{get_column_letter(len(EVIDENCE_COLUMNS))}{ev.max_row}"
    ev.print_title_rows = f"{eh}:{eh}"

    if corr.family_note:
        from . import family
        family.write_sheet(wb, corr)
    info = dict(corr.info)
    head = f"{info.get('Model', '')} vs SAP {info.get('SAP material', '')}".strip()
    logo = rp._logo_bytes()
    for sheet in (ws, ev):
        rp._print_setup(sheet, head, "Corrections", portrait=False)
        rp._apply_font(sheet)
        if logo:
            rp._place_logo(sheet, logo)
    wb.active = 0
    wb.save(path)
    return path
