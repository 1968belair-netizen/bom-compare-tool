"""The simple Side by side workbook (jacob 2026-12-14): the default output.

jacob reviews by looking at both BOMs side by side, so the default output is one workbook with a short
Summary and the 'Side by side' sheet: Macola left, SAP right, matched lines on one row, ONE colour and a
plain-words reason per row. The full report (Corrections + details) stays available as an advanced option.

Rules that turn red / orange rows into explained rows (light green, 92D050, jacob's own colour):
1. Obsolete parts: replacement numbers read from Macola descriptions ('OBS-REPLACED BY x', 'REPLACES x')
   pair the old and the new number on one row. Direction matters (jacob 2026-12-14, 37270401/37270411):
   Macola on the old number and SAP on the new one is explained (green); SAP on the old number while
   Macola uses the replacement is Check (orange: confirm same part, if yes change on master BOM), and the
   two numbers are NOT counted as one part in the totals.
2. Motors: SAP keeps the motor under a motor phantom; the Macola motor is placed under it and the
   phantom is a header, not 'Missing in Macola'.
3. Paint: the Macola '50 GA DRUM' paint part goes under SAP's 'Top Coat' phantom; the other SAP paint
   phantoms (hardener, primer ...) are shown hollowed out (grey, not used in Macola).
4. Packaging renumbered in SAP: a description-similarity match is SUGGESTED only ('Proposed match,
   confirm', orange, with the similarity). Packaging may differ on purpose (e.g. BITZER Germany uses a
   sticker BITZER US does not), so packaging rows are orange, never red.
5. Machining / raw-casting lines (jacob 2026-12-14): Macola sometimes lists a purchased finished part
   (e.g. a housing cover) with child lines for its machining labour and raw casting; SAP correctly buys
   the finished part as ONE part. Such a child is green Explained only when ALL hold (see
   _manufacturing_step): its Macola parent is paired by number with a SAP single part (no contents), and
   either the child number is the parent number + '-X' with MACH in the description, or the child number
   is the parent's with the first digit changed to 5 (any 2-digit suffix) with RAW / CSTG / CASTING in
   the description. Anything else inside a SAP single-part kit stays Check (rule 11 may add a note).
6. A part in several places gets its totals on each row ('In 3 places: Macola 7, SAP 3'); the same note
   is not repeated on every row. Macola lines inside a part that SAP lists as ONE part (kit, packaging
   group without contents in the export) are left out of the totals and judged by rule 11.
7. Same description, different numbers (labels, groups): a Macola-only and a SAP-only line whose
   descriptions are at least DESC_MATCH_MIN alike are proposed as one part (orange, confirm). A pair of
   groups keeps the SAP group's parts directly under the paired row.
8. Macola placeholders ('EMPTY PHANTOM', 'NO SELECTION') and lines marked OBSOLETE / OBS at the start
   (no replacement named) with no SAP counterpart are Explained: not needed in SAP.
9. Every quantity difference says 'Macola 2, SAP 1 (Macola is 2x)'; when all parts of a group differ by the
   same factor the group header says it is likely a selection / configuration difference.
10. SAP-only 'Reman ...' option groups are known (awaiting dependency changes on the master BOM): one
    orange header row at the end, the lines below it, folded in an Excel outline group.
11. Assemblies issued as one part (jacob 2026-12-16, reverses PR 56): a SAP production-order BOM breaks
    down only phantoms; an assembly (non-phantom: Phantom item not X) is issued to production as ONE part
    number, already assembled. So Macola lines inside an assembly that SAP lists as one part with no
    contents, paired by the same number (or an explained replacement), are Explained (light green) with a
    note saying why, and the other places of the same part are judged without them. A SAP phantom without
    contents stays Check (its parts would be issued one by one, but there are none), and so does an
    assembly paired by description only (not confirmed as the same assembly).
12. Plain words (jacob / Miguel 2026-12-16, team new to SAP): notes from the detailed comparison are
    rewritten or dropped by _PLAIN before they are shown; the Summary has a short 'Words used' list.
Every row shows its parent on each BOM ('Macola parent', 'SAP parent'), so no line is an orphan.

Raw numbers, descriptions and quantities are never changed. Every active Macola line, every inactive
Macola line (at the end, grey) and every SAP line appears exactly once; the build stops otherwise.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import __version__, findings, order_issues, parttypes
from .categories import PACKAGING, categorize
from .compare import CONVERTED_MATCH, MATCH, MISSING_IN_MACOLA, MISSING_IN_SAP, QTY_DIFFERS, UNIT_MISMATCH
from .normalize import match_key, normalize_unit
from .units import DEFAULT_TOLERANCE

SHEET = "Side by side"
SUMMARY = "Summary"

# Results: one colour each, always next to the words
DIFFERENT = "Different"
CHECK = "Check"
EXPLAINED = "Explained"
SAME = "Match"
GROUP = "Group"
NOT_USED = "Not used"
RESULTS = [DIFFERENT, CHECK, EXPLAINED, SAME, GROUP, NOT_USED]
FILL = {DIFFERENT: "FF6F6F", CHECK: "FFB347", EXPLAINED: "92D050", SAME: "C6EFCE", GROUP: "DCE6F1",
        NOT_USED: "D9D9D9"}
MEANING = {
    DIFFERENT: "Needs action: a part is on one BOM only, or the quantity is different.",
    CHECK: "A person should look: the tool suggests a match or cannot decide (the reason says what to check).",
    EXPLAINED: "Looks different, but a known reason makes it acceptable (the reason says which). No action.",
    SAME: "Same part, same quantity.",
    GROUP: "Header of a group, phantom or assembly; its parts are on the rows below it.",
    NOT_USED: "Shown for reference, not compared (inactive in Macola, paint phantom Macola does not use, "
              "other model).",
}
GLOSSARY = [
    ("Production-order BOM", "The SAP list of parts issued to production for one build (the SAP export used here)."),
    ("Master BOM", "The SAP BOM that variants are built from. Corrections are made there."),
    ("Phantom", "A SAP group that is never built or stocked. On the production order it is broken down: its "
                "parts are issued one by one (Phantom item = X in the export)."),
    ("Assembly", "A part made of other parts that is not a phantom. SAP issues it to production as one part "
                 "number, already assembled, so its parts are not listed."),
    ("Inactive in Macola", "Obsolete or not yet effective on the run date. Listed at the end in grey, not compared."),
]

COLUMNS = ["Lvl", "Macola number", "Macola description", "Macola qty", "Macola unit", "Macola parent",
           "Lvl ", "SAP number", "SAP description", "SAP qty", "SAP unit", "SAP parent",
           "Result", "Reason", "Macola line", "SAP line"]
NM = 6  # Macola block width
TOP_LEVEL = "(top level)"

PACKAGING_NOTE = ("Packaging: may differ on purpose (for example, BITZER Germany uses a sticker or label that "
                  "BITZER US does not). Lower priority; review separately.")
SIMILARITY_MIN = 0.80

_MOTOR = re.compile(r"\bMOTOR\b|^MTR\b|\bMTR,")
_PAINT_DRUM = re.compile(r"DRUM")
_PAINT = re.compile(r"\bPNT\b|PAINT|TOP ?COAT|HARDENER|PRIMER|THINNER|LACQUER")
_TOP_COAT = re.compile(r"TOP ?COAT")
_STICKER = re.compile(r"STICKER")

# Rule 5 (machining / raw casting): edit these lists to widen or narrow the rule.
MACHINING_SUFFIXES = ("-X",)  # child number = parent number + this
MACHINING_WORDS = re.compile(r"\bMACH\b|\bMACHINING\b|\bMACH LB")
RAW_FIRST_DIGIT = "5"  # raw casting number = parent number with its first digit changed to this
RAW_WORDS = re.compile(r"\bRAW\b|\bCSTG\b|\bCASTING\b")
MACHINING_RAW_TAG = "Macola machining/raw-casting step"
# Rule 11: Macola lines inside an assembly SAP issues to production as one part (non-phantom): Explained
ASSEMBLED_TAG = "Part of assembly"
ASSEMBLED_WHY = ("Part of assembly {mac} (SAP {sap}). SAP issues this assembly to production as one finished "
                 "part (it is not a phantom), so its parts are not listed separately on the SAP production "
                 "BOM. Only phantoms are broken down into their parts. Acceptable.")
EMPTY_PHANTOM_WHY = ("SAP phantom {sap} has no parts under it in the export, so SAP issues nothing for it. "
                     "Affected Macola part: {part}, part of {mac}. Check the phantom's contents on the master BOM.")
DESC_ONLY_WHY = ("Part of {mac} in Macola. SAP lists {sap} as one part; {mac} and {sap} were only matched by "
                 "description, so confirm they are the same and that {sap} includes this part.")
SUPERSEDED_HOST_WHY = ("Part of {mac} in Macola. SAP lists {sap} as one part; see the Check row of {sap} first "
                       "(the numbers may not be the same part).")
_BASE = re.compile(r"^(\d)(\d{5})-(\d{2})$")

# Rule 7: a Macola-only and a SAP-only line with (nearly) the same description are proposed as one part
DESC_MATCH_MIN = 0.95
# Rule 8: Macola placeholders and obsolete lines with no SAP counterpart
PLACEHOLDER_WORDS = re.compile(r"EMPTY PHANTOM|NO SELECTION")
OBSOLETE_START = re.compile(r"^(?:OBSOLETE|OBS)\b")
OBSOLETE_ACTIVE_NOTE = ("Macola's description says obsolete, but the line is still active in Macola for the "
                        "as-of date, so Macola still uses it.")
PLACEHOLDER_REASON = "Macola placeholder or obsolete line (not a real part); SAP does not need it. Acceptable."
# Rule 10: SAP-only Reman option groups (known; awaiting dependency changes on the master BOM)
REMAN_WORDS = re.compile(r"^REMAN\b")
REMAN_LINE = ("Reman option group: only in SAP; known, waiting for the selection rules (dependencies) to be "
              "changed on the master BOM.")
INACTIVE_REASON = "Inactive in Macola on the run date (obsolete or not yet effective); for reference, not compared."
ONLY_SAP = "Only on the SAP BOM: SAP will issue this part to production, Macola does not use it here."
ONLY_MACOLA = "Only on the Macola BOM: production uses it today, but SAP will not issue it here."


class SimpleCheckError(AssertionError):
    """An input line is missing from the simple Side by side, or listed twice."""


@dataclass(eq=False)
class Row:
    m: object = None  # Macola line (Series) or None
    s: object = None  # SAP line (Series) or None
    result: str = ""
    reason: str = ""
    status: str = ""  # the detailed status it came from
    notes: list = field(default_factory=list)
    use_up: bool = False  # Macola group on its old number (use up stock), SAP on the new number as one part
    superseded: bool = False  # SAP uses the old number, Macola the replacement: Check, totals kept apart
    in_sap_part: bool = False  # Macola line inside a part SAP lists as one part: left out of the totals
    title: str = ""  # a header row with no line (the Reman block)

    @property
    def one_sided(self) -> bool:
        return (self.m is None) != (self.s is None)

    @property
    def line(self):
        return self.m if self.m is not None else self.s

    def is_group(self) -> bool:
        return bool(self.line is not None and self.line["has_children"])

    def key(self, side: str) -> str:
        r = self.m if side == "Macola" else self.s
        return match_key(_given(r)) if r is not None else ""


def _given(r) -> str:
    for c in ("part_original", "part_raw", "part"):
        v = r.get(c, "") if hasattr(r, "get") else ""
        if v is not None and not (isinstance(v, float) and pd.isna(v)) and str(v).strip():
            return str(v).strip()
    return ""


def _desc(r) -> str:
    return str(r["description"] or "").upper() if r is not None else ""


def _parent(r):
    p = r["parent_line_id"]
    return None if p is None or pd.isna(p) else int(p)


def _qty(r) -> float:
    return float(r["qty_extended"])


# ---------------------------------------------------------------- starting point: the detailed tree

def _first_result(status: str, note: str, row: Row) -> tuple:
    from . import report
    if order_issues.is_explained(status):
        return EXPLAINED, note
    if status == MATCH:
        return SAME, ""
    if status == report.TYPE_DIFFERS:
        return GROUP, note
    if row.is_group() or status in (report.GROUP_SAME, report.GROUP_ONLY_MACOLA, report.GROUP_ONLY_SAP) \
            or str(status).startswith("Group:"):
        return GROUP, ""
    if status in (order_issues.OTHER_MODEL, order_issues.OTHER_MODEL_GROUP, order_issues.VARIANT_GROUP):
        return NOT_USED, note
    if status == CONVERTED_MATCH:
        return CHECK, note or report.STATUS_MEANING.get(status, "")
    if status == findings.SAP_OBSOLETE:  # row 28: orange like row 29 (jacob 2026-12-16)
        return CHECK, note or report.STATUS_MEANING.get(status, "")
    fill = report.STATUS_FILL.get(status)
    words = note or report.STATUS_MEANING.get(status, "") or status
    if fill == report.RED:
        return DIFFERENT, words
    return CHECK, words


def _rows_from_tree(run, macola: pd.DataFrame, sap: pd.DataFrame) -> list:
    m_by = {int(r["line_id"]): r for _, r in macola.iterrows()}
    s_by = {int(r["line_id"]): r for _, r in sap.iterrows()}
    rows = []
    for _, t in run.tree.iterrows():
        ml, sl = t.get("Macola line", ""), t.get("SAP line", "")
        row = Row(m=m_by.get(int(ml)) if str(ml).strip() else None, s=s_by.get(int(sl)) if str(sl).strip() else None,
                  status=str(t["Status"] or ""))
        row.result, row.reason = _first_result(row.status, str(t["Note"] or ""), row)
        rows.append(row)
    return rows


# Rule 12: notes from the detailed comparison in plain words (jacob / Miguel 2026-12-16: the team is new to
# SAP, so a note must not assume SAP knowledge, and noise that explains nothing is dropped). Applied in order.
OBSOLETE_LEAD = "Obsolete number:"  # rows 28 and 29 share this lead and the Check colour (jacob 2026-12-16)
_PLAIN = [(re.compile(a), b) for a, b in (
    (r"EA = PC \(Unit map\)\.", ""),
    (r"Quantities on these two lines differ; the part's total per model is judged on 'Parts compared'\.", ""),
    # inactive lines are listed at the end (grey) and never compared, so counting them here explains nothing
    (r"\d+ more Macola line\(s\) inactive, not compared\.", ""),
    # the per-part totals note ('In 3 places: total Macola 7, SAP 3') says this in numbers
    (r"(?:Macola|SAP) has more lines of this part than the other system; overall result for the part: [^.]*\.", ""),
    (r"Old part \S+ obsolete in Macola(?: \(replaced by this part, from its description\))?\.", ""),
    (r"Inside a Macola packaging group \(GRP,PKG\): packaging\.", ""),
    (r"\bIn SAP only\.", ONLY_SAP),
    (r"\bIn Macola only\.", ONLY_MACOLA),
    (r"SAP phantom with no components\.",
     "SAP phantom {SAPNUM} has no parts under it in the export, so SAP issues nothing for it."),
    (r"Has components in Macola; single line in SAP\.",
     "Macola lists the parts of this group or assembly; SAP has it as one line."),
    (r"Has components in SAP; single line in Macola\.",
     "SAP lists parts under this line; Macola has it as one part."),
    (r"Obsolete by description \('([^']*)'(?:, replaced by ([^)]*))?\)\.",
     lambda m: f"{OBSOLETE_LEAD} Macola's description marks this part obsolete ('{m.group(1)}')"
               + (f" and replaced by {m.group(2)}" if m.group(2) else "") + ", but Macola still uses it."),
    (r"Macola's description says (\S+) was replaced by (\S+); SAP has neither number here\.",
     rf"{OBSOLETE_LEAD} Macola still uses \1, but its description says it was replaced by \2; SAP has "
     r"neither number. Confirm which part to use."),
    (r"SAP uses a part that's obsolete in Macola \(",
     f"{OBSOLETE_LEAD} SAP uses a part that Macola has marked obsolete ("),
    (r"only as a phantom with no components", "only as an empty phantom (no parts under it in the export)"),
    (r"The part will not be issued from SAP\.", "SAP will not issue this part to production."),
    (r"SAP has the replacement (\S+): counted as a match; old part (\S+) obsolete in Macola "
     r"\(replaced by ([^,]+), from the description\)\.",
     r"Number change: Macola uses the old part \2, its description says replaced by \3; SAP already uses the "
     r"new number \1. Acceptable."),
    (r"the SAP export lists the kit as one part, not its contents\.",
     "SAP lists the kit as one part; its parts are not listed separately."),
    (r"Same after a Unit map conversion \(e\.g\. GA to L\); flagged to check\.",
     "Same quantity after converting the unit (Unit map, for example GA to L); check the conversion."),
    (r"Units can't be converted \(e\.g\. KG vs GAL\)\.",
     "The units cannot be converted (for example KG and GAL); compare the quantity by hand."),
)]
_REPLACES = re.compile(r"Replaces ([^()]+?) \(from the description\)\.")


def _clean(reason: str) -> str:
    """Plain words (rule 12), then drop repeated sentences."""
    if "SAP has neither number here" in reason:  # says the same as the 'Obsolete by description' sentence
        reason = re.sub(r"Obsolete by description \('[^']*'(?:, replaced by [^)]*)?\)\.\s*", "", reason)
    for rx, new in _PLAIN:
        reason = rx.sub(new, reason)
    # 'Replaces x (from the description).' repeats a replacement note when there is one
    for m in list(_REPLACES.finditer(reason)):
        old = m.group(1)
        keep = "" if f"replaces {old}" in reason else f"Macola's description says this part replaces {old}."
        reason = reason.replace(m.group(0), keep)
    out = []
    for s in re.split(r"(?<=\.)\s+(?=[A-Z(])", reason.strip()):
        s = s.strip()
        if s and s not in out:
            out.append(s)
    return " ".join(out)


# ---------------------------------------------------------------- rule 1: obsolete parts

def _replacements(macola_all: pd.DataFrame) -> list:
    """(old number, new number as written, Macola number with the description) from Macola descriptions."""
    pairs = []
    for _, r in macola_all.iterrows():
        note = parttypes.obsolete_note(r["description"])
        own = _given(r)
        for new in note.replaced_by:
            pairs.append((own, new, own))
        for old in note.replaces:
            pairs.append((old, own, own))
    return pairs


def _set_replacement_result(rows: list, r: Row, text: str, old_keys: list, new_keys: list,
                            old_given: str) -> None:
    """Result of a row pairing a part with its replacement. SAP on the old (superseded) number while
    Macola uses the replacement is orange Check (jacob: the two SAP numbers may still be the same part),
    never green, and the totals keep the two numbers apart; the other direction is explained."""
    mk, sk = r.key("Macola"), r.key("SAP")
    if sk in old_keys and mk in new_keys and mk not in old_keys:
        sap_new = next((_given(x.s) for x in rows if x.s is not None and x.key("SAP") in new_keys), "")
        target = sap_new or f"the SAP number of {_given(r.m)}"
        r.superseded = True
        r.result = CHECK
        r.reason = (f"Different numbers: SAP uses {_given(r.s)}; Macola uses {_given(r.m)}, which its description "
                    f"says replaces {old_given}. Confirm they are the same part; if yes, change {_given(r.s)} "
                    f"to {target} on the master BOM.")
        if abs(_qty(r.m) - _qty(r.s)) > 1e-9:
            r.reason += " Quantities differ too."
    elif abs(_qty(r.m) - _qty(r.s)) > 1e-9:
        r.superseded = False
        r.result, r.reason = DIFFERENT, text + " Quantities differ."
    else:
        r.superseded = False
        r.result, r.reason = EXPLAINED, text + " Same part, new number. Acceptable."


def _number_change(source: str, old: str, new: str) -> str:
    """'Number change: ...' read from a Macola description (old part 'replaced by', or new part 'replaces')."""
    if source == old:
        return f"Number change: Macola's description of {old} says replaced by {new}."
    return f"Number change: Macola's description of {new} says it replaces {old}."


def _rule_use_up_stock(rows: list, macola_all: pd.DataFrame) -> list:
    """Macola still uses an old number (a group: it holds its machining / raw casting lines) whose description
    says 'RPLCD BY x'; x is typically inactive in Macola and SAP already buys x as one part. Pair them: green
    (jacob 2026-12-16). Rule 5 then explains the lines under the old number."""
    for old, new, source in _replacements(macola_all):
        if source != old:
            continue
        old_keys, new_keys = parttypes.replacement_keys(old), parttypes.replacement_keys(new)
        m_row = next((r for r in rows if r.m is not None and r.s is None and r.is_group()
                      and r.key("Macola") in old_keys and _given(r.m) == old), None)
        if m_row is None:
            continue
        s_row = next((r for r in rows if r.s is not None and r.m is None and not r.is_group()
                      and r.key("SAP") in new_keys), None)
        if s_row is None:
            continue
        old_given, new_sap = _given(m_row.m), _given(s_row.s)
        _merge(rows, m_row, s_row)
        m_row.use_up = True
        if abs(_qty(m_row.m) - _qty(m_row.s)) > 1e-9:
            m_row.result = DIFFERENT
            m_row.reason = (f"Number change: Macola still uses the old number {old_given} (use up stock); SAP "
                            f"already uses {new}. Quantities differ.")
        else:
            m_row.result = EXPLAINED
            m_row.reason = (f"Number change: Macola still uses the old number {old_given} (use up stock); SAP "
                            f"already uses {new}. SAP is correct; Macola is out of date. Acceptable.")
        m_row.notes = []
    return rows


def _rule_inactive_replacement(rows: list, macola_all: pd.DataFrame) -> list:
    """SAP uses a number that Macola still lists, but inactive, and whose description says it REPLACES an older
    number that Macola lists too (jacob 2026-12-16: lock washer 38215001 / 382150-01 replaces 382201-03). SAP is on
    the newer number; Macola's whole chain is inactive/obsolete. Green when the Macola line sat in the same
    place (parent paired with SAP's parent) with the same quantity; otherwise it stays orange Check."""
    by_key: dict = {}
    for _, m in macola_all.iterrows():
        by_key.setdefault(match_key(_given(m)), []).append(m)
    s_row = {int(r.s["line_id"]): r for r in rows if r.s is not None}
    m_row = {int(r.m["line_id"]): r for r in rows if r.m is not None}
    for r in rows:
        if r.s is None or r.m is not None or r.result != CHECK or r.is_group():
            continue
        if r.status not in (findings.SAP_DROPPED, findings.SAP_OBSOLETE):
            continue
        sparent = s_row.get(_parent(r.s)) if _parent(r.s) is not None else None
        for m in by_key.get(r.key("SAP"), []):
            if not bool(m["is_inactive"]) or abs(_qty(m) - _qty(r.s)) > 1e-9:
                continue
            old = [o for o in parttypes.obsolete_note(m["description"]).replaces
                   if any(k in by_key for k in parttypes.replacement_keys(o))]
            if not old:
                continue
            mp = m_row.get(_parent(m)) if _parent(m) is not None else None
            if sparent is None or mp is None or mp is not sparent:
                continue
            r.result = EXPLAINED
            r.reason = (f"Number change: Macola's description of {_given(m)} says it replaces {old[0]}, and Macola "
                        f"has both numbers marked inactive (obsolete). SAP already uses the newer number "
                        f"{_given(r.s)}. SAP is correct. Acceptable.")
            r.notes = []
            break
    return rows


def _rule_inactive_replaced_by_sap(rows: list, macola_all: pd.DataFrame) -> list:
    """SAP already uses the number that inactive Macola lines say replaced them ('RPLCD BY', 'REPLACED BY',
    'OBS-REPLACED BY'), and the new number is not on the Macola BOM at all (jacob 2026-12-18: gasket 37241503 =
    372415-03, old lines 372415-01 and -02 under the same plate). SAP is correct. Green when the old lines sit under
    the parent that is paired with SAP's parent and the quantity equals one old line or the sum of them."""
    s_row = {int(r.s["line_id"]): r for r in rows if r.s is not None}
    m_row = {int(r.m["line_id"]): r for r in rows if r.m is not None}
    olds = []
    for _, m in macola_all.iterrows():
        if bool(m["is_inactive"]):
            for new in parttypes.obsolete_note(m["description"]).replaced_by:
                olds.append((m, new))
    for r in rows:
        if r.s is None or r.m is not None or r.is_group() or r.result not in (DIFFERENT, CHECK):
            continue
        sparent = s_row.get(_parent(r.s)) if _parent(r.s) is not None else None
        if sparent is None:
            continue
        hits = {}
        for m, new in olds:
            if r.key("SAP") not in parttypes.replacement_keys(new):
                continue
            mp = m_row.get(_parent(m)) if _parent(m) is not None else None
            if mp is sparent:
                hits[_given(m)] = (m, new)
        if not hits:
            continue
        qtys = [_qty(m) for m, _ in hits.values()]
        if not any(abs(q - _qty(r.s)) <= 1e-9 for q in qtys + [sum(qtys)]):
            continue
        names = sorted(hits)
        new = next(iter(hits.values()))[1]
        listed = f"{names[0]}" if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
        r.result = EXPLAINED
        r.reason = (f"Number change: Macola's obsolete {listed} {'is' if len(names) == 1 else 'are'} replaced by "
                    f"{new}; SAP already uses it ({_given(r.s)}). SAP is correct. Acceptable.")
        r.notes = []
    return rows


def _rule_obsolete(rows: list, macola_all: pd.DataFrame) -> list:
    for old, new, source in _replacements(macola_all):
        old_keys = parttypes.replacement_keys(old)
        new_keys = parttypes.replacement_keys(new)
        text = _number_change(source, old, new)
        m_row = next((r for r in rows if r.m is not None and r.s is None and not r.is_group()
                      and r.key("Macola") in old_keys + new_keys), None)
        if m_row is None:
            continue
        other = new_keys if m_row.key("Macola") in old_keys else old_keys
        s_row = next((r for r in rows if r.s is not None and r.m is None and not r.is_group()
                      and r.key("SAP") in other + ([m_row.key("Macola")] if source == new else [])), None)
        if s_row is None:
            s_row = next((r for r in rows if r.s is not None and r.m is None and not r.is_group()
                          and r.key("SAP") in old_keys + new_keys), None)
        if s_row is None:
            # only useful when Macola still uses the old number; on the new number it is history
            if m_row.result != EXPLAINED and m_row.key("Macola") in old_keys and source == old:
                m_row.notes.append(f"Macola's description says {old} was replaced by {new}; SAP has neither "
                                   "number here.")
            continue
        _merge(rows, m_row, s_row)
        _set_replacement_result(rows, m_row, text, old_keys, new_keys, old)
    return rows


def _merge(rows: list, keep: Row, other: Row) -> None:
    """Put `other`'s line on `keep`'s row (both one-sided, opposite sides) and drop `other`."""
    if keep.m is None:
        keep.m = other.m
    else:
        keep.s = other.s
    rows.remove(other)


# ---------------------------------------------------------------- rule 2: motors

def _children(rows: list, header: Row, side: str) -> list:
    hid = int((header.s if side == "SAP" else header.m)["line_id"])
    return [r for r in rows if (r.s if side == "SAP" else r.m) is not None
            and _parent(r.s if side == "SAP" else r.m) == hid]


def _place_under(rows: list, header: Row, row: Row, side: str) -> None:
    """Move `row` to just after `header` and its existing children."""
    rows.remove(row)
    kids = _children(rows, header, side)
    pos = max([rows.index(header)] + [rows.index(k) for k in kids]) + 1
    rows.insert(pos, row)


def _rule_motor(rows: list) -> list:
    used: set = set()
    for ph in [r for r in rows if r.s is not None and r.m is None and _MOTOR.search(_desc(r.s))
               and (bool(r.s["is_phantom"]) or bool(r.s["has_children"]))]:
        num = _given(ph.s)
        kids = _children(rows, ph, "SAP")
        ph.result = GROUP
        if any(k.m is not None for k in kids):
            ph.reason = "SAP motor phantom; the motor is on the row below, on both BOMs."
            continue
        mtr = next((r for r in rows if r.m is not None and r.s is None and not r.is_group()
                    and id(r) not in used and _MOTOR.search(_desc(r.m))), None)
        ph.reason = "SAP motor phantom; Macola lists the motor as one line, placed below."
        if mtr is None:
            continue
        used.add(id(mtr))
        free = next((k for k in kids if k.m is None and not k.is_group()), None)
        if free is not None:
            _merge(rows, free, mtr)
            free.result = CHECK
            free.reason = (f"Motor: Macola motor {_given(free.m)} is shown next to the motor in SAP motor phantom "
                           f"{num}; the numbers differ, confirm it is the same motor.")
        else:
            _place_under(rows, ph, mtr, "SAP")
            mtr.result = EXPLAINED
            mtr.reason = (f"Motor: Macola motor shown under SAP motor phantom {num}"
                          + (" (SAP shows no parts under the phantom)." if not kids else ".") + " Acceptable.")
    return rows


def _rule_headers(rows: list) -> list:
    """A SAP-only phantom header goes directly above its parts that are on both BOMs (e.g. the motor
    phantom above the motor row), with its SAP-only parts right after it."""
    for h in [r for r in rows if r.s is not None and r.m is None and r.is_group()]:
        kids = _children(rows, h, "SAP")
        paired = [k for k in kids if k.m is not None]
        if not paired:
            continue
        first = min(paired, key=rows.index)
        alone = [k for k in kids if k.m is None and not k.is_group()]
        for r in [h, *alone]:
            rows.remove(r)
        pos = rows.index(first)
        rows[pos:pos] = [h, *alone]
    return rows


# ---------------------------------------------------------------- rule 3: paint

def _paint_amounts(m, s_, phantom) -> str:
    """Paint drum note (jacob 2026-12-16): both original quantities, no unit conversion. Macola GA and SAP GAL
    are the same gallon (Unit map GA = GAL); any other unit pair (KG is never converted) is not compared.
    A difference stays light green but is flagged as a possible costing issue."""
    mu, su = normalize_unit(m["unit"]), normalize_unit(s_["unit"])
    mq, sq = float(m["qty_extended"]), float(s_["qty_extended"])
    head = f"Macola {mq:g} {m['unit']}; SAP {sq:g} {s_['unit']}."
    if {mu, su} - {"GA", "GAL"}:
        return (f"{head} The units differ, so the amount is not compared (KG is never converted). "
                "Possible costing issue: check the paint amount by hand.")
    if mq > 0 and sq > 0 and abs(mq - sq) <= DEFAULT_TOLERANCE * max(mq, sq):
        return f"{head} Same amount."
    ratio = f" (SAP {sq / mq:.1f}x Macola)" if sq > mq else f" (Macola {mq / sq:.1f}x SAP)"
    basis = ""
    if normalize_unit(phantom["unit"]) == "KG":
        basis = (f" SAP's line sits under a phantom counted in KG ({phantom['qty_extended']:g} KG), so the SAP "
                 "figure on the production order is per phantom unit, not the amount used per compressor.")
    return (f"{head} The amounts differ{ratio}.{basis} Possible costing issue: the paint amount may be wrong in "
            "SAP. Confirm with a paint person; if so, fix the drum line under the Top Coat phantom on the master "
            "BOM and test in QR3. Not red because the paint is the right part.")


def _rule_paint(rows: list) -> list:
    drums = [r for r in rows if r.m is not None and r.s is None and not r.is_group()
             and _PAINT_DRUM.search(_desc(r.m)) and ("50 GA" in _desc(r.m) or _PAINT.search(_desc(r.m)))]
    phantoms = [r for r in rows if r.s is not None and r.m is None and (r.is_group() or bool(r.s["is_phantom"]))
                and _PAINT.search(_desc(r.s))]
    tops = [p for p in phantoms if _TOP_COAT.search(_desc(p.s)) and "HARDENER" not in _desc(p.s)]
    top = next((p for p in tops if p.is_group()), tops[0] if tops else None)
    if top is None or not drums:
        return rows
    for drum in drums:
        num = _given(top.s)
        header = next((r for r in rows if r.m is not None and drum.m is not None
                       and int(r.m["line_id"]) == _parent(drum.m)), None)
        kids = _children(rows, top, "SAP")
        free = next((k for k in kids if k.m is None and not k.is_group()), None)
        if free is not None:
            _merge(rows, free, drum)
            free.result = EXPLAINED
            free.reason = (f"Paint: Macola's 50 GA drum part is matched to SAP Top Coat phantom {num}. "
                           + _paint_amounts(free.m, free.s, top.s))
        else:
            _place_under(rows, top, drum, "SAP")
            drum.result = EXPLAINED
            drum.reason = f"Paint: Macola's 50 GA drum part is shown under SAP Top Coat phantom {num}. Acceptable."
        # a Macola paint group holding only the drum: its header goes on the Top Coat row
        if header is not None and header.s is None and header.is_group() and \
                not [r for r in rows if r.m is not None and _parent(r.m) == int(header.m["line_id"])
                     and r.s is None]:
            _merge(rows, top, header)
        top.result, top.reason = GROUP, "SAP Top Coat phantom; Macola lists paint as one 50 GA drum part."
    for p in phantoms:
        if p is top:
            continue
        p.result, p.reason = NOT_USED, ("SAP paint phantom; Macola lists paint as one drum part, so this is not "
                                        "compared" + ("." if p.is_group() else " (SAP shows no parts under it)."))
        for k in _children(rows, p, "SAP"):
            if k.m is None:
                k.result, k.reason = NOT_USED, "Under a SAP paint phantom that Macola does not use; not compared."
    return rows


# ---------------------------------------------------------------- rule 4: packaging

def _is_packaging(r, vocab, pkg_keys: set) -> bool:
    d = str(r["description"] or "")
    return (match_key(_given(r)) in pkg_keys or categorize(d, vocab.part_type(d)) == PACKAGING
            or bool(_STICKER.search(d.upper())))


# Supplier / ordering noise in Macola packaging descriptions: '#S-3120', 'S-947', 'VM S-943', '** 1 box = 1000 **',
# '1000/PK', '1000 PER/PK', 'VMI'. Removed before descriptions are compared (never from what is shown).
_NOISE = [re.compile(x) for x in (
    r"\*\*.*?\*\*", r"\*+", r"#\s*S-?\s*\d+", r"\bVM\s+S-?\d+", r"\bS-\d{3,}\b", r"\b1\s*BOX\s*=\s*[\d,]+",
    r"\b[\d,]+\s*(?:PER\s*)?/\s*PK\b", r"\b[\d,]+\s*PER\s*PK\b", r"\bVMI\b", r"\bMOQ\s*\d+\b")]
_SIZE = re.compile(r"^\d+(?:\.\d+)?X\d+(?:\.\d+)?$|^\d+(?:\.\d+)?MIL$")


def _words(text: str) -> str:
    return " ".join(re.sub(r"[^A-Z0-9.]+", " ", str(text).upper()).replace(" .", " ").split()).strip(" .")


def _clean_desc(text: str) -> str:
    t = str(text or "").upper()
    for rx in _NOISE:
        t = rx.sub(" ", t)
    return _words(t)


def similarity(a: str, b: str) -> float:
    """How alike two descriptions are (0..1), after removing supplier noise. Sizes (4X6, 2MIL) must agree;
    SAP cuts descriptions at 40 characters, so a description that starts the other one counts as alike."""
    x, y = _clean_desc(a), _clean_desc(b)
    if not x or not y:
        return 0.0
    sx, sy = {w for w in x.split() if _SIZE.match(w)}, {w for w in y.split() if _SIZE.match(w)}
    if sx and sy and not (sx <= sy or sy <= sx):
        return 0.0
    score = difflib.SequenceMatcher(None, x, y).ratio()
    short, long_ = sorted((x, y), key=len)
    if len(short) >= 12 and long_.startswith(short):
        score = max(score, 0.95)
    return score


def _parent_counterpart(rows: list, line, side: str):
    """Where `line`'s parent sits on the other BOM: 'top', the other side's line id, or None."""
    pid = _parent(line)
    if pid is None:
        return "top"
    for r in rows:
        own = r.m if side == "Macola" else r.s
        if own is not None and int(own["line_id"]) == pid:
            other = r.s if side == "Macola" else r.m
            return int(other["line_id"]) if other is not None else None
    return None


def _same_place(rows: list, m_line, s_line) -> bool:
    cp = _parent_counterpart(rows, m_line, "Macola")
    sp = "top" if _parent(s_line) is None else _parent(s_line)
    return cp is not None and cp == sp


def _rule_packaging(rows: list, vocab, pkg_keys: set, links: list) -> list:
    """Suggest SAP packaging renumbers by description, per part (all its places together)."""
    sap_only = [r for r in rows if r.s is not None and r.m is None and not r.is_group()
                and r.result in (DIFFERENT, CHECK) and _is_packaging(r.s, vocab, pkg_keys)]
    mac_only = [r for r in rows if r.m is not None and r.s is None and not r.is_group()
                and r.result in (DIFFERENT, CHECK)]
    s_parts, m_parts = {}, {}
    for r in sap_only:
        s_parts.setdefault(r.key("SAP"), []).append(r)
    for r in mac_only:
        m_parts.setdefault(r.key("Macola"), []).append(r)
    cands = []
    for sk, srs in s_parts.items():
        for mk, mrs in m_parts.items():
            if sk == mk:
                continue
            score = similarity(srs[0].s["description"], mrs[0].m["description"])
            if score < SIMILARITY_MIN:
                continue
            same_total = abs(sum(_qty(r.s) for r in srs) - sum(_qty(r.m) for r in mrs)) <= 1e-9
            cands.append((round(score, 3), same_total, len(srs) == len(mrs), sk, mk))
    cands.sort(key=lambda c: (c[0], c[1], c[2]), reverse=True)
    used_s, used_m = set(), set()
    for score, _, _, sk, mk in cands:
        if sk in used_s or mk in used_m:
            continue
        used_s.add(sk)
        used_m.add(mk)
        links.append((mk, sk))
        srs, mrs = list(s_parts[sk]), list(m_parts[mk])
        words = (f"Proposed match, confirm: different numbers, descriptions {score:.0%} alike (Macola "
                 f"{_given(mrs[0].m)}, SAP {_given(srs[0].s)}). ")
        # row by row: same place on both BOMs first, then the same quantity, then in order
        for test in (lambda m, s: _same_place(rows, m.m, s.s) and abs(_qty(m.m) - _qty(s.s)) <= 1e-9,
                     lambda m, s: _same_place(rows, m.m, s.s),
                     lambda m, s: abs(_qty(m.m) - _qty(s.s)) <= 1e-9,
                     lambda m, s: True):
            for m in list(mrs):
                s_row = next((x for x in srs if test(m, x)), None)
                if s_row is None:
                    continue
                srs.remove(s_row)
                mrs.remove(m)
                _merge(rows, m, s_row)
                m.status = ""
                m.result = CHECK
                m.reason = words + PACKAGING_NOTE
        for r in [*mrs, *srs]:
            r.status = ""
            r.result = CHECK
            r.reason = (words + "Not paired on this row (the part is in a different number of places on each "
                                "BOM). " + PACKAGING_NOTE)
    for r in rows:
        if r.result in (DIFFERENT, CHECK) and not r.is_group() and r.line is not None and \
                _is_packaging(r.line, vocab, pkg_keys) and "Proposed match" not in r.reason:
            r.result = CHECK
            r.reason = _clean(r.reason + " " + PACKAGING_NOTE)
    return rows


# ---------------------------------------------------------------- parts in several places: re-pair

class _Families:
    """Part numbers that count as one part: the same number, a replacement named in a Macola description,
    or a proposed packaging match."""

    def __init__(self, links=()):
        self.up: dict = {}
        for a, b in links:
            self.join(a, b)

    def find(self, k: str) -> str:
        while self.up.get(k, k) != k:
            k = self.up[k]
        return k

    def join(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.up[max(ra, rb)] = min(ra, rb)

    def members(self, root: str) -> list:
        return sorted({k for k in self.up if self.find(k) == root} | {root})


def _replacement_links(macola_all: pd.DataFrame) -> list:
    out = []
    for old, new, source in _replacements(macola_all):
        o, n = parttypes.replacement_keys(old), parttypes.replacement_keys(new)
        if o and n:
            out.append((o[0], n[0], old, new, source))
    return out


def _rule_repair(rows: list, reps: list) -> list:
    """A part (or a part and its replacement) in several places is paired place by place: same parent on
    both BOMs first, then the same quantity. Different numbers are never paired by position alone; only a
    replacement named in a Macola description pairs them, and only in the same place or with the same
    quantity."""
    fam = _Families((o, n) for o, n, *_ in reps)
    rep_by = {frozenset((o, n)): (o, n, old, new, src) for o, n, old, new, src in reps}
    groups: dict = {}
    for r in rows:
        if r.is_group() or r.result == NOT_USED:
            continue
        mk, sk = r.key("Macola"), r.key("SAP")
        if mk and sk and fam.find(mk) != fam.find(sk):
            continue  # paired with a number outside the family (another rule did it): leave it
        root = fam.find(mk or sk)
        groups.setdefault(root, []).append(r)
    for root, frows in groups.items():
        ms = [r.m for r in frows if r.m is not None]
        ss = [r.s for r in frows if r.s is not None]
        if not ms or not ss or (len(ms) < 2 and len(ss) < 2):
            continue
        before = {(int(r.m["line_id"]) if r.m is not None else None, int(r.s["line_id"]) if r.s is not None else None)
                  for r in frows}
        cand = []
        for i, m in enumerate(ms):
            for j, s_ in enumerate(ss):
                mk, sk = match_key(_given(m)), match_key(_given(s_))
                same_num = mk == sk
                place = _same_place(rows, m, s_)
                eq = abs(_qty(m) - _qty(s_)) <= 1e-9
                if not same_num and not (frozenset((mk, sk)) in rep_by and (place or eq)):
                    continue
                cand.append((4 * place + 2 * eq + same_num, -i, -j, i, j))
        cand.sort(reverse=True)
        pair_m, pair_s = {}, {}
        for _, _, _, i, j in cand:
            if i in pair_m or j in pair_s:
                continue
            pair_m[i], pair_s[j] = j, i
        after = {(int(ms[i]["line_id"]), int(ss[pair_m[i]]["line_id"]) if i in pair_m else None)
                 for i in range(len(ms))} | {(None, int(ss[j]["line_id"])) for j in range(len(ss)) if j not in pair_s}
        if after == before:
            continue
        # rebuild the rows of this part
        m_slot = {int(r.m["line_id"]): r for r in frows if r.m is not None}
        s_slot = {int(r.s["line_id"]): r for r in frows if r.s is not None and r.m is None}
        home = {int(r.s["line_id"]): r for r in frows if r.s is not None}
        old_pair = {id(r): (r.m, r.s) for r in frows}
        for r in m_slot.values():
            r.s = None
        changed = []
        for i, m in enumerate(ms):
            r = m_slot[int(m["line_id"])]
            r.s = ss[pair_m[i]] if i in pair_m else None
            changed.append(r)
        for j, s_ in enumerate(ss):
            sid = int(s_["line_id"])
            if j in pair_s:
                if sid in s_slot:
                    rows.remove(s_slot[sid])
                continue
            if sid in s_slot:
                changed.append(s_slot[sid])
                continue
            new = Row(s=s_)
            rows.insert(rows.index(home[sid]) + 1, new)
            changed.append(new)
        for r in changed:
            if old_pair.get(id(r)) is not None and old_pair[id(r)][0] is r.m and old_pair[id(r)][1] is r.s:
                continue
            r.status, r.notes, r.superseded = "", [], False
            if r.m is None:
                r.result, r.reason = DIFFERENT, ONLY_SAP
            elif r.s is None:
                r.result, r.reason = DIFFERENT, ONLY_MACOLA
                if _host(rows, r) is not None:
                    r.reason = _missing_in(rows, r)
            elif r.key("Macola") == r.key("SAP"):
                eq = abs(_qty(r.m) - _qty(r.s)) <= 1e-9
                r.result, r.reason = (SAME, "") if eq else (DIFFERENT, "Quantities differ.")
            else:
                o, n, old, new_, src = rep_by[frozenset((r.key("Macola"), r.key("SAP")))]
                text = _number_change(src, old, new_)
                _set_replacement_result(rows, r, text, parttypes.replacement_keys(old),
                                        parttypes.replacement_keys(new_), old)
    return rows


# ---------------------------------------------------------------- rule 5: machining / raw casting

def _manufacturing_step(parent_num: str, child_num: str, child_desc: str) -> str:
    """Which pattern ties a Macola child line to its purchased-finished parent, or ''."""
    p, c, d = parent_num.strip().upper(), child_num.strip().upper(), " " + child_desc.upper() + " "
    for suf in MACHINING_SUFFIXES:
        if c == p + suf and MACHINING_WORDS.search(d):
            word = MACHINING_WORDS.search(d).group(0)
            return f"machining labour: number {c} = parent {p} + '{suf}', description has '{word}'"
    pm, cm = _BASE.match(p), _BASE.match(c)
    if pm and cm and pm.group(1) != RAW_FIRST_DIGIT and cm.group(1) == RAW_FIRST_DIGIT \
            and cm.group(2) == pm.group(2) and RAW_WORDS.search(d):
        word = RAW_WORDS.search(d).group(0)
        return (f"raw casting: number {c} = parent {p} with first digit {RAW_FIRST_DIGIT}, "
                f"description has '{word}'")
    return ""


def _rule_machining_raw(rows: list) -> list:
    by_mline = {int(r.m["line_id"]): r for r in rows if r.m is not None}
    for r in rows:
        if r.m is None or r.s is not None or r.result not in (CHECK, DIFFERENT) or _parent(r.m) is None:
            continue  # only a Macola-only line still open
        host = by_mline.get(_parent(r.m))
        if host is None or host.s is None or bool(host.s["has_children"]) \
                or (host.key("Macola") != host.key("SAP") and not host.use_up):
            continue  # parent must be one SAP part, paired by the same number (or the use-up-stock number change)
        why = _manufacturing_step(_given(host.m), _given(r.m), str(r.m["description"] or ""))
        if why:
            r.result = EXPLAINED
            r.reason = (f"{MACHINING_RAW_TAG} of purchased part {_given(host.m)} ({why}); SAP buys the "
                        f"finished part {_given(host.s)} as one part. Acceptable.")
    return rows


# ---------------------------------------------------------------- placement: a SAP-only line sits under its parent

def _rule_place_sap_only(rows: list) -> list:
    """A SAP-only line goes directly under its own SAP parent's row (jacob 2026-12-16: 'never orphan a child'),
    not wherever the SAP line order dropped it (it may be next to the children of another group). Moved to
    just after the last row that belongs to that parent; rows already inside the parent's block stay."""
    m_par = {int(r.m["line_id"]): _parent(r.m) for r in rows if r.m is not None}
    s_par = {int(r.s["line_id"]): _parent(r.s) for r in rows if r.s is not None}
    s_row = {int(r.s["line_id"]): r for r in rows if r.s is not None}

    def inside(r: Row, parent: Row) -> bool:
        for line, par, pid in ((r.m, m_par, parent.m), (r.s, s_par, parent.s)):
            if line is None or pid is None:
                continue
            cur, seen = par.get(int(line["line_id"])), set()
            while cur is not None and cur not in seen:
                if cur == int(pid["line_id"]):
                    return True
                seen.add(cur)
                cur = par.get(cur)
        return False

    for r in [x for x in rows if x.s is not None and x.m is None and not x.title]:
        pid = _parent(r.s)
        parent = s_row.get(pid) if pid is not None else None
        if parent is None or parent is r or r not in rows:
            continue
        pi, ri = rows.index(parent), rows.index(r)
        if pi < ri and all(inside(x, parent) for x in rows[pi + 1:ri]):
            continue  # already in its parent's block
        rows.remove(r)
        pi = rows.index(parent)
        end = pi
        for i in range(pi + 1, len(rows)):
            if not inside(rows[i], parent):
                break
            end = i
        rows.insert(end + 1, r)
    return rows


# ---------------------------------------------------------------- guards: bad pairings, quantity 0

def _rule_split_incompatible(rows: list, vocab, links: list) -> list:
    """A Macola line and a SAP line with different numbers are never one row when both part types are known and
    differ (jacob 2026-12-16: a ground cable was paired with a paint phantom). They are shown as two rows.
    A replacement named in a Macola description keeps its pairing."""
    fam = _Families(links)
    out = []
    for r in rows:
        out.append(r)
        if r.m is None or r.s is None or r.key("Macola") == r.key("SAP") or r.title:
            continue
        if fam.find(r.key("Macola")) == fam.find(r.key("SAP")):
            continue
        tm, ts = vocab.part_type(str(r.m["description"] or "")), vocab.part_type(str(r.s["description"] or ""))
        if not tm or not ts or tm == ts:
            continue
        sap_row = Row(s=r.s)
        r.s = None
        r.result, r.reason, r.status, r.notes = (GROUP if r.is_group() else DIFFERENT), "", "", []
        if not r.is_group():
            r.reason = ONLY_MACOLA
        sap_row.result = GROUP if sap_row.is_group() or bool(sap_row.s["is_phantom"]) else DIFFERENT
        sap_row.reason = "" if sap_row.result == GROUP else ONLY_SAP
        out.append(sap_row)
    rows[:] = out
    return rows


ZERO_QTY_REASON = "Macola quantity is 0, so this part is not used in Macola. SAP does not need it. Acceptable."


def _rule_zero_qty(rows: list) -> list:
    """A Macola line with quantity 0 is not used (jacob 2026-12-16): grey, plain note, and left out of the
    totals. Groups (lines with parts under them) and lines paired with a SAP line are left alone."""
    for r in rows:
        if r.m is None or r.s is not None or r.is_group() or r.result == NOT_USED:
            continue
        if abs(_qty(r.m)) <= 1e-12:
            r.result, r.reason, r.notes = NOT_USED, ZERO_QTY_REASON, []
    return rows


# ---------------------------------------------------------------- rule 6: parts in several places

def _host(rows: list, r: Row):
    """The row of a Macola-only line's parent when that parent is a SAP group too (kit with components)."""
    if r.m is None or r.s is not None or _parent(r.m) is None:
        return None
    pid = _parent(r.m)
    host = next((x for x in rows if x.m is not None and int(x.m["line_id"]) == pid), None)
    if host is None or host.s is None or not bool(host.s["has_children"]):
        return None
    return host


def _missing_in(rows: list, r: Row) -> str:
    return (f"Missing in SAP group {_given(_host(rows, r).s)}: Macola has {_qty(r.m):g} of {_given(r.m)} here, "
            "SAP has none.")


def _rule_totals(rows: list, links: list) -> list:
    fam = _Families(links)
    places: dict = {}
    for i, r in enumerate(rows):
        if r.is_group() or r.result == NOT_USED or r.reason.startswith(MACHINING_RAW_TAG) or r.in_sap_part:
            continue
        for k in {r.key("Macola"), r.key("SAP")} - {""}:
            places.setdefault(fam.find(k), set()).add(i)
    inside: dict = {}  # part -> assemblies SAP issues as one part that hold it in Macola (rule 11)
    for r in rows:
        if r.in_sap_part and r.result == EXPLAINED and r.reason.startswith(ASSEMBLED_TAG):
            host = _sap_part_host(rows, r)
            inside.setdefault(fam.find(r.key("Macola")), []).append(_given(host.m))
    for root, idx in places.items():
        idx = sorted(idx)
        also = sorted(set(inside.get(root, [])))
        if also:
            rows[idx[0]].notes.append(f"Macola also has this part inside assembly {', '.join(also)}, which SAP "
                                      "issues as one part; not counted here (see that row).")
        if len(idx) < 2:
            r = idx and rows[idx[0]]
            # the detailed comparison judges the part's total over all places; with the lines inside an assembly
            # SAP issues as one part left out, a single row with the same part and quantity is a match
            # units that cannot be compared (e.g. KG vs GAL) are never a match, whatever the numbers say
            if r and r.m is not None and r.s is not None and r.result == DIFFERENT and not r.superseded \
                    and r.status != UNIT_MISMATCH and r.key("Macola") == r.key("SAP") and abs(_qty(r.m) - _qty(r.s)) <= 1e-9:
                r.result, r.reason, r.status = SAME, "", ""
            continue
        keys = {k for i in idx for k in (rows[i].key("Macola"), rows[i].key("SAP")) if k and fam.find(k) == root}
        mt = sum(_qty(rows[i].m) for i in idx if rows[i].m is not None and rows[i].key("Macola") in keys)
        st = sum(_qty(rows[i].s) for i in idx if rows[i].s is not None and rows[i].key("SAP") in keys)
        same = abs(mt - st) <= 1e-9
        names: dict = {}
        for i in idx:
            for x in (rows[i].m, rows[i].s):  # Macola's way of writing a number first
                if x is not None:
                    names.setdefault(match_key(_given(x)), _given(x))
        nums = [names[k] for k in sorted(names)]
        together = f"; {', '.join(nums)} counted as one part" if len(keys) > 1 else ""
        note = (f"In {len(idx)} places: total Macola {mt:g}, SAP {st:g}" + (" (same)" if same else "")
                + together + ".")
        for i in idx:
            r = rows[i]
            both = r.m is not None and r.s is not None
            if r.superseded:
                pass  # a correction; only the totals note is added
            elif same and r.result in (DIFFERENT, CHECK) and r.status in (QTY_DIFFERS, "Extra line – review"):
                r.result, r.reason = EXPLAINED, ("Quantities are split differently over the places, but the "
                                                 "total is the same. Acceptable.")
            elif not same and r.status == "Extra line – review" and not both:
                r.result = DIFFERENT
                r.reason = f"Only on the {'Macola' if r.m is not None else 'SAP'} BOM in this place."
                if _host(rows, r) is not None:
                    r.reason = _missing_in(rows, r)
            elif r.status == QTY_DIFFERS and both and abs(_qty(r.m) - _qty(r.s)) <= 1e-9:
                r.result, r.reason = SAME, ""
            if not same and r.result == SAME and not r.superseded:
                flagged = "Check" if any(rows[j].superseded for j in idx) else "Different"
                r.reason = f"This row matches, but the part's total differs (see the {flagged} row)."
            r.notes.insert(0, note)
    return rows


# ---------------------------------------------------------------- rule 7: same description, different numbers

def _level(line) -> int:
    return int(line["level"])


def _sap_part_host(rows: list, r: Row):
    """For a Macola-only row: the row of its nearest Macola ancestor that is on both BOMs, when SAP has that
    ancestor as ONE part (no contents in the export). None otherwise."""
    if r.m is None or r.s is not None:
        return None
    by_m = {int(x.m["line_id"]): x for x in rows if x.m is not None}
    pid, seen = _parent(r.m), set()
    while pid is not None and pid not in seen:
        seen.add(pid)
        host = by_m.get(pid)
        if host is None:
            return None
        if host.s is not None:
            return None if bool(host.s["has_children"]) else host
        pid = _parent(host.m)
    return None


def _block_end(rows: list, row: Row) -> int:
    """Index just after `row` and the Macola rows nested below it."""
    i = rows.index(row) + 1
    if row.m is None:
        return i
    lvl = _level(row.m)
    while i < len(rows) and rows[i].m is not None and _level(rows[i].m) > lvl:
        i += 1
    return i


def _sap_descendants(rows: list, s_line) -> list:
    ids, out = {int(s_line["line_id"])}, []
    for r in rows:
        if r.s is not None and r.m is None and _parent(r.s) in ids:
            ids.add(int(r.s["line_id"]))
            out.append(r)
    return out


def _model_set(text) -> frozenset:
    return frozenset(k for k, _ in order_issues.model_keys(str(text or ""), True))


def _rule_same_description(rows: list, vocab, pkg_keys: set, links: list) -> list:
    """Pair a Macola-only and a SAP-only line (labels, groups ...) whose descriptions are the same, e.g.
    Macola 996-0001-01 and SAP 500070639 'LBL,TORQUE,TERM,...', or the Macola group 099-0021-02 and SAP
    300004887 'GRP,PCKG,BAGS,POLY,3" X 5"'. Suggest only (orange 'Proposed match, confirm'). A pair of
    groups keeps the SAP group's parts directly under the paired row."""
    open_ = (DIFFERENT, CHECK, GROUP)
    ms = [r for r in rows if r.m is not None and r.s is None and r.result in open_ and _desc(r.m).strip()
          and _sap_part_host(rows, r) is None]
    ss = [r for r in rows if r.s is not None and r.m is None and r.result in open_ and _desc(r.s).strip()]
    cand = []
    for i, m in enumerate(ms):
        for j, s_ in enumerate(ss):
            if m.key("Macola") == s_.key("SAP"):
                continue
            score = similarity(m.m["description"], s_.s["description"])
            if score < DESC_MATCH_MIN:
                # two groups named for the same models (jacob 2026-12-18: 'GRP,HSG,CE3,4DE-5/4DE-7' and 'Housing
                # 4DE-5 / 4DE-7') are proposed as one, at the lowest accepted score
                same_models = _model_set(m.m["description"])
                if not (same_models and same_models == _model_set(s_.s["description"])
                        and (m.is_group() or s_.is_group() or bool(s_.s["is_phantom"]))):
                    continue
                score = DESC_MATCH_MIN
            eq = abs(_qty(m.m) - _qty(s_.s)) <= 1e-9
            cand.append((round(score, 3), eq, _same_place(rows, m.m, s_.s), -i, -j, i, j))
    cand.sort(reverse=True)
    used_m, used_s = set(), set()
    for score, eq, _, _, _, i, j in cand:
        if i in used_m or j in used_s:
            continue
        used_m.add(i)
        used_s.add(j)
        m, s_ = ms[i], ss[j]
        kids = _sap_descendants(rows, s_.s)
        _merge(rows, m, s_)
        for k in kids:  # the SAP group's own parts go under the paired row
            rows.remove(k)
        end = _block_end(rows, m)
        rows[end:end] = kids
        links.append((m.key("Macola"), m.key("SAP")))
        alike = "identical descriptions" if score >= 0.999 else f"descriptions {score:.0%} alike"
        if _model_set(m.m["description"]) == _model_set(m.s["description"]) and similarity(
                m.m["description"], m.s["description"]) < DESC_MATCH_MIN:
            alike = "both are named for the same models (" + ", ".join(sorted(_model_set(m.m["description"]))) + ")"
        what = "Groups" if m.is_group() or bool(m.s["has_children"]) else "Parts"
        m.status, m.result = "", CHECK
        m.reason = (f"Proposed match, confirm: {alike} (Macola {_given(m.m)}, SAP {_given(m.s)}). "
                    f"{what} paired by description; the numbers differ.")
        if not eq:
            m.reason += f" Quantities differ (Macola {_qty(m.m):g}, SAP {_qty(m.s):g})."
        if not kids and bool(m.s.get("is_phantom", False)):  # jacob 2026-12-18: housing phantom exported empty
            m.reason += (f" SAP phantom {_given(m.s)} has no parts on this production order, so SAP issues none of "
                         f"the Macola group's parts; check the phantom's contents and selection rule on the master BOM.")
        if _is_packaging(m.m, vocab, pkg_keys) or _is_packaging(m.s, vocab, pkg_keys):
            m.reason += " " + PACKAGING_NOTE
    return rows


def _delivered_assembled(host: Row) -> bool:
    """Rule 11: the SAP line is a real (non-phantom) single part, paired with the Macola assembly by the same
    number (or by an explained replacement). A phantom is broken down on the production order, so a phantom
    without contents is NOT this case; nor is a pair proposed by description only."""
    if host.s is None or bool(host.s["has_children"]) or bool(host.s.get("is_phantom", False)):
        return False
    return host.key("Macola") == host.key("SAP") or (host.result == EXPLAINED and not host.superseded)


ASSEMBLY_HEADER = ("Macola lists the parts of this assembly; SAP issues it to production as one part (not a "
                   "phantom). Its parts are on the rows below.")


def _rule_inside_sap_part(rows: list) -> list:
    """Macola lines (at any depth) inside a part that SAP lists as ONE part, left out of the per-part totals
    (no 'SAP 0'). Rule 11: an assembly SAP issues as one part (non-phantom, paired by number) explains them
    (light green). Otherwise they are Check with the reason in words."""
    for r in rows:
        host = _sap_part_host(rows, r)
        if host is None:
            continue
        r.in_sap_part = True
        if r.result in (NOT_USED, GROUP) or (r.result == EXPLAINED and r.reason.startswith(MACHINING_RAW_TAG)):
            continue
        names = {"mac": _given(host.m), "sap": _given(host.s), "part": _given(r.m)}
        r.status, r.notes = "", []
        if _delivered_assembled(host):
            r.result, r.reason = EXPLAINED, ASSEMBLED_WHY.format(**names)
            if host.result == GROUP:
                host.reason = ASSEMBLY_HEADER
            continue
        r.result = CHECK
        if bool(host.s.get("is_phantom", False)):
            r.result, r.reason = DIFFERENT, EMPTY_PHANTOM_WHY.format(**names)  # same colour as an empty SAP phantom
        elif host.superseded:
            r.reason = SUPERSEDED_HOST_WHY.format(**names)
        else:
            r.reason = DESC_ONLY_WHY.format(**names)
    return rows


# ---------------------------------------------------------------- rule 8: Macola placeholders / obsolete lines

def _rule_own_phantom(rows: list) -> list:
    """A part listed alone under a SAP phantom with the same description (the SE-B control modules have a dedicated
    SAP phantom, 30809416) AND directly in another SAP parent (jacob 2026-12-18): the dedicated phantom stays as is,
    its copy is green and counts as the module; the copy in the other parent (the terminal box) is orange Check:
    remove it from that parent on the master BOM. The phantom copy is left out of the part's totals."""
    s_row = {int(r.s["line_id"]): r for r in rows if r.s is not None}
    wrapped: dict = {}  # SAP part key -> the phantom that wraps it
    for r in rows:
        if r.s is None or r.m is not None or r.is_group() or r.result not in (CHECK, DIFFERENT):
            continue
        pid = _parent(r.s)
        ph = s_row.get(pid) if pid is not None else None
        if ph is None or ph.m is not None or not (bool(ph.s["is_phantom"]) or ph.is_group()):
            continue
        if similarity(_desc(r.s), _desc(ph.s)) < DESC_MATCH_MIN:
            continue
        others = [x for x in rows if x is not r and x.s is not None and x.m is not None
                  and x.key("SAP") == r.key("SAP") and _parent(x.s) != pid]
        if not others:
            continue
        r.result = EXPLAINED
        r.in_sap_part = True
        r.reason = (f"SAP lists this module in its own phantom {_given(ph.s)} (same description). That phantom stays "
                    "as it is and counts as the module. Acceptable.")
        r.notes = []
        for x in others:
            host = s_row.get(_parent(x.s))
            where = f" {_given(host.s)}" if host is not None else " parent"
            x.result = CHECK
            x.reason = (f"SAP also has this module in its own phantom {_given(ph.s)}; remove it from{where} on the "
                        "master BOM.")
            x.notes = []
    return rows


# Rule 13: oils with different part numbers in SAP and Macola pair on the oil grade (jacob 2026-12-18)
OIL_TYPE = "Oil"
OIL_GRADE = re.compile(r"(?<![A-Z0-9])([A-Z]{2,4})\s?(\d{2,3})(?![0-9])")
OIL_GAL_TO_L = 3.78541
OIL_QTY_TOLERANCE = 0.15  # the two amounts are shown either way; within 15 % is green, otherwise orange Check


def _oil_grade(text) -> str:
    """Grade token such as 'BSE32' from 'OIL,SOLEST 31HE,55GAL,BSE32' or 'Refrigerator oil BSE 32 Tank'."""
    up = str(text or "").upper()
    grades = [a + b for a, b in OIL_GRADE.findall(up) if a not in ("GAL", "DIN", "NPT", "UNF", "ISO")]
    return grades[-1] if grades else ""


def _rule_oil(rows: list, vocab, unit_map) -> list:
    """A Macola-only and a SAP-only oil line with the same grade are the same oil under different part numbers.
    One oil per grade on each side: paired. Several on a side: only a note (a person decides). Amounts are
    compared only through the Unit map (GA = GAL, GAL to L); both original quantities stay in the note."""
    def oils(side, is_m):
        out = []
        for r in rows:
            line = r.m if is_m else r.s
            if line is None or (r.s is not None if is_m else r.m is not None) or r.is_group() \
                    or r.result not in (DIFFERENT, CHECK):
                continue
            if vocab.part_type(str(line["description"] or "")) == OIL_TYPE and _oil_grade(line["description"]):
                out.append(r)
        return out
    ms, ss = oils("m", True), oils("s", False)
    for grade in sorted({_oil_grade(r.m["description"]) for r in ms} & {_oil_grade(r.s["description"]) for r in ss}):
        gm = [r for r in ms if _oil_grade(r.m["description"]) == grade]
        gs = [r for r in ss if _oil_grade(r.s["description"]) == grade]
        if len(gm) != 1 or len(gs) != 1:
            for r in gm + gs:
                r.notes.append(f"Possible oil match: several oils of grade {grade} on the two BOMs; pair them by hand.")
            continue
        m, s_ = gm[0], gs[0]
        mq, su, sq, mu = _qty(m.m), s_.s["unit"], _qty(s_.s), m.m["unit"]
        _merge(rows, m, s_)
        both = f"Macola {mq:g} {mu}; SAP {sq:g} {su}."
        head = f"Same oil ({grade}), different part numbers in SAP ({_given(m.s)}) and Macola ({_given(m.m)})."
        conv = unit_map.lookup(mu, su)
        m.status = ""
        if conv is None and {normalize_unit(mu), normalize_unit(su)} == {"GAL", "L"}:
            # the default Unit map has no litre row (decided earlier); for oil amounts only, a US gallon is
            # 3.78541 L, and the note says so
            from .units import Conversion, KIND_CONVERT
            conv = Conversion(OIL_GAL_TO_L if normalize_unit(mu) == "GAL" else 1 / OIL_GAL_TO_L, KIND_CONVERT)
        if conv is None:
            m.result = CHECK
            m.reason = f"{head} {both} The units differ and the Unit map has no conversion, so the amounts are not compared."
            continue
        mq_in_s = mq * conv.factor
        gap = abs(mq_in_s - sq) / max(mq_in_s, sq) if max(mq_in_s, sq) else 0.0
        flag = "" if conv.factor == 1.0 else (f" ({mq:g} {mu} = {mq_in_s:.2f} {su}; 1 US gallon = 3.785 L, used for "
                                              "this oil check only)")
        if gap <= OIL_QTY_TOLERANCE:
            m.result = EXPLAINED
            m.reason = f"{head} {both}{flag} The amounts are {gap:.0%} apart. Acceptable."
        else:
            m.result = CHECK
            m.reason = (f"{head} {both}{flag} The amounts are {gap:.0%} apart: check the quantity "
                        "(more than 15% difference).")
    return rows


def _rule_placeholder(rows: list) -> list:
    """A Macola-only line that is a placeholder ('EMPTY PHANTOM', 'NO SELECTION') or marked obsolete at the
    start of its description (OBSOLETE / OBS, no replacement named) is explained: not needed in SAP."""
    for r in rows:
        if r.m is None or r.s is not None or r.result not in (DIFFERENT, CHECK) or r.in_sap_part:
            continue
        d = _desc(r.m).strip()
        obsolete = OBSOLETE_START.match(d) and not parttypes.obsolete_note(r.m["description"]).replaced_by
        if obsolete and not bool(r.m.get("is_inactive", False)):
            # 2026-12-22: the description alone is not proof. An obsolete-looking line that is still active in
            # Macola is still pulled for production today, so it stays a difference; say why.
            if OBSOLETE_ACTIVE_NOTE not in r.reason:
                r.reason = (r.reason + " " + OBSOLETE_ACTIVE_NOTE).strip()
            continue
        if not (PLACEHOLDER_WORDS.search(d) or obsolete):
            continue
        if any(x.m is not None and _parent(x.m) == int(r.m["line_id"]) and x.result != NOT_USED for x in rows):
            continue  # a group with parts: its parts are judged on their own rows
        r.status, r.result, r.reason = "", EXPLAINED, PLACEHOLDER_REASON
    return rows


# ---------------------------------------------------------------- rule 9: quantity differences in words

def _ratio_words(m: float, s: float) -> str:
    if m <= 0 or s <= 0:
        return ""
    big, who = (m / s, "Macola") if m > s else (s / m, "SAP")
    return f" ({who} is {round(big, 2):g}x)"


def _rule_qty_words(rows: list) -> list:
    """Every quantity difference on a row says 'Macola 2, SAP 1 (Macola is 2x)'. When all parts of a group
    differ by the same factor, the group header says so: likely a selection / configuration difference."""
    for r in rows:
        if r.m is None or r.s is None or r.result != DIFFERENT or r.is_group():
            continue
        m, s = _qty(r.m), _qty(r.s)
        if abs(m - s) <= 1e-9:
            continue
        words = f"Macola {m:g}, SAP {s:g}{_ratio_words(m, s)}."
        if words not in r.reason:
            r.reason = words + " " + r.reason.replace("Quantities differ.", "").strip()
    for h in rows:
        if h.m is None or h.s is None or not h.is_group():
            continue
        kids = [x for x in rows if x.m is not None and _parent(x.m) == int(h.m["line_id"]) and x.result != NOT_USED]
        if len(kids) < 2 or any(x.s is None or _qty(x.s) <= 0 for x in kids):
            continue
        ratios = {round(_qty(x.m) / _qty(x.s), 6) for x in kids}
        if len(ratios) != 1 or abs(next(iter(ratios)) - 1) <= 1e-9:
            continue
        k = next(iter(ratios))
        factor = f"Macola {round(k, 2):g}x SAP" if k > 1 else f"SAP {round(1 / k, 2):g}x Macola"
        h.notes.append(f"All lines in this group differ by the same factor ({factor}): likely the SAP "
                       "configuration picks this group a different number of times, e.g. a second phantom "
                       "that should be selected on the variant.")
    return rows


# ---------------------------------------------------------------- rule 10: Reman option groups

def _rule_reman(rows: list) -> list:
    """SAP-only 'Reman ...' option groups (jacob 2026-12-14: added without dependencies; known, awaiting
    dependency changes on the master BOM). One orange header row, the lines kept below it, at the end."""
    heads = [r for r in rows if r.s is not None and r.m is None and r.result != NOT_USED
             and REMAN_WORDS.match(_desc(r.s).strip())]
    if not heads:
        return rows
    block = []
    for h in heads:
        if h in block:
            continue
        block.append(h)
        block.extend(k for k in _sap_descendants(rows, h.s) if k not in block)
    for r in block:
        rows.remove(r)
        r.status, r.result, r.reason = "", CHECK, REMAN_LINE
    n = len(heads)
    header = Row(result=CHECK, title=f"Reman option groups ({n})",
                 reason=f"Reman option groups ({n}): only in SAP; known, waiting for the selection rules "
                        "(dependencies) to be changed on the master BOM. The lines are below (use the + / - at "
                        "the left to show or hide them).")
    rows.extend([header, *block])
    return rows


# ---------------------------------------------------------------- build

def build(run, macola, sap) -> pd.DataFrame:
    """The simple Side by side table (COLUMNS + hidden 'Color' result)."""
    m_lines, s_lines = macola.lines, sap.lines
    from .report import inactive_line_ids
    inactive = inactive_line_ids(m_lines)
    rows = _rows_from_tree(run, m_lines, s_lines)
    pkg_keys = {match_key(p) for p in run.packaging.get("Part", [])} if not run.packaging.empty else set()
    reps = _replacement_links(m_lines)
    links = [(o, n) for o, n, *_ in reps]
    rows = _rule_split_incompatible(rows, run.vocab, links)
    rows = _rule_use_up_stock(rows, m_lines)
    rows = _rule_obsolete(rows, m_lines)
    rows = _rule_inactive_replacement(rows, m_lines)
    rows = _rule_inactive_replaced_by_sap(rows, m_lines)
    rows = _rule_repair(rows, reps)
    rows = _rule_motor(rows)
    rows = _rule_headers(rows)
    rows = _rule_paint(rows)
    rows = _rule_packaging(rows, run.vocab, pkg_keys, links)
    rows = _rule_same_description(rows, run.vocab, pkg_keys, links)
    rows = _rule_oil(rows, run.vocab, run.unit_map)
    rows = _rule_machining_raw(rows)
    rows = _rule_inside_sap_part(rows)
    rows = _rule_own_phantom(rows)
    rows = _rule_placeholder(rows)
    rows = _rule_zero_qty(rows)
    # a part SAP still has on its superseded number is NOT the same part for the totals
    apart = {frozenset((r.key("Macola"), r.key("SAP"))) for r in rows if r.superseded}
    rows = _rule_totals(rows, [(o, n) for o, n in links if frozenset((o, n)) not in apart])
    rows = _rule_qty_words(rows)
    rows = _rule_place_sap_only(rows)
    rows = _rule_reman(rows)
    for _, r in m_lines[m_lines["line_id"].astype(int).isin(inactive)].iterrows():
        rows.append(Row(m=r, result=NOT_USED, reason=INACTIVE_REASON))

    m_by = {int(x["line_id"]): x for _, x in m_lines.iterrows()}
    s_by = {int(x["line_id"]): x for _, x in s_lines.iterrows()}
    out = []
    for r in rows:
        if r.result in (SAME, GROUP) and not r.notes and r.reason.startswith("Contents compared"):
            r.reason = ""
        reason = _clean(" ".join([*r.notes, r.reason]))
        if r.s is not None:
            reason = reason.replace("{SAPNUM}", _given(r.s))
        if OBSOLETE_LEAD in reason and r.result == DIFFERENT and r.s is None:
            r.result = CHECK  # a Macola line that is obsolete by its own description: confirm, not an error
        if not reason and r.result in (DIFFERENT, CHECK) and r.one_sided and not r.is_group():
            reason = ONLY_MACOLA if r.m is not None else ONLY_SAP
        rec = {c: "" for c in COLUMNS}
        if r.m is not None:
            rec.update({"Lvl": int(r.m["level"]), "Macola number": _given(r.m), "Macola description": r.m["description"],
                        "Macola qty": float(r.m["qty_extended"]), "Macola unit": r.m["unit"],
                        "Macola line": int(r.m["line_id"]), "Macola parent": _parent_text(r.m, m_by)})
        if r.s is not None:
            rec.update({"Lvl ": int(r.s["level"]), "SAP number": _given(r.s), "SAP description": r.s["description"],
                        "SAP qty": float(r.s["qty_extended"]), "SAP unit": r.s["unit"], "SAP line": int(r.s["line_id"]),
                        "SAP parent": _parent_text(r.s, s_by)})
        if r.title:
            rec["SAP description"] = r.title
        rec["Result"], rec["Reason"] = r.result or CHECK, reason
        out.append(rec)
    table = pd.DataFrame(out, columns=COLUMNS)
    check(table, m_lines, s_lines)
    return table


def _parent_text(line, by_id: dict) -> str:
    """The line's parent as 'number description' (cut short), or '(top level)'."""
    pid = _parent(line)
    p = by_id.get(pid) if pid is not None else None
    if p is None:
        return TOP_LEVEL
    text = f"{_given(p)} {str(p['description'] or '').strip()}".strip()
    return text if len(text) <= PARENT_CHARS else text[:PARENT_CHARS - 1].rstrip() + "…"


PARENT_CHARS = 40


def check(table: pd.DataFrame, m_lines: pd.DataFrame, s_lines: pd.DataFrame) -> None:
    for name, col, lines in (("Macola", "Macola line", m_lines), ("SAP", "SAP line", s_lines)):
        got = [int(v) for v in table[col] if str(v).strip()]
        want = sorted(int(v) for v in lines["line_id"])
        if sorted(got) != want:
            missing = sorted(set(want) - set(got))
            twice = sorted({v for v in got if got.count(v) > 1})
            raise SimpleCheckError(f"{name}: missing lines {missing[:10]}, listed twice {twice[:10]}")


def counts(table: pd.DataFrame) -> dict:
    return {k: int((table["Result"] == k).sum()) for k in RESULTS}


def assembled_count(table: pd.DataFrame) -> int:
    return int(((table["Result"] == EXPLAINED) & table["Reason"].astype(str).str.startswith(ASSEMBLED_TAG)).sum())


def machining_raw_count(table: pd.DataFrame) -> int:
    return int(((table["Result"] == EXPLAINED) & table["Reason"].astype(str).str.contains(MACHINING_RAW_TAG,
                                                                                         regex=False)).sum())


# ---------------------------------------------------------------- write

FONT = "Tahoma"
THIN = Side(style="thin", color="BFBFBF")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HIDDEN_BY_DEFAULT = ("Macola parent",)
WIDTHS = {"Lvl": 4, "Macola number": 15, "Macola description": 36, "Macola qty": 8, "Macola unit": 6,
          "Macola parent": 24, "Lvl ": 4, "SAP number": 13, "SAP description": 36, "SAP qty": 8, "SAP unit": 6,
          "SAP parent": 24,
          "Result": 11, "Reason": 70, "Macola line": 7, "SAP line": 7}


def add_name_warning(path, text: str) -> None:
    """Batch mode: a red line at the top of the Summary sheet of a result workbook whose file name does not
    agree with its contents (typed ZMAV differs, the model list disagrees, the export is used twice)."""
    from openpyxl import load_workbook
    wb = load_workbook(path)
    ws = wb[SUMMARY]
    ws["A3"] = "NAME WARNING - " + text
    ws["A3"].font = Font(name=FONT, bold=True, color="FFFFFF")
    ws["A3"].fill = PatternFill("solid", fgColor="C00000")
    wb.save(path)


def write_workbook(table: pd.DataFrame, path, *, model: str = "", sap_material: str = "", info: list | None = None,
                   validated: bool = False) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = SUMMARY
    bold = Font(name=FONT, bold=True, size=14)
    ws["A1"] = f"{model} vs SAP {sap_material}".strip()
    ws["A1"].font = bold
    ws["A2"] = "Validated" if validated else "Draft – not validated (plan 9.4); check before it goes to management."
    ws["A2"].font = Font(name=FONT, bold=True, color="375623" if validated else "C00000")
    ws["A4"], ws["B4"], ws["C4"] = "Result", "Rows", "Meaning"
    for c in ("A4", "B4", "C4"):
        ws[c].font = Font(name=FONT, bold=True)
    n = counts(table)
    for i, k in enumerate(RESULTS, start=5):
        ws.cell(row=i, column=1, value=k).fill = PatternFill("solid", fgColor=FILL[k])
        ws.cell(row=i, column=2, value=n[k])
        ws.cell(row=i, column=3, value=MEANING[k])
    r = 5 + len(RESULTS)
    ws.cell(row=r, column=1, value="Explained: machining/raw lines")
    ws.cell(row=r, column=2, value=machining_raw_count(table))
    ws.cell(row=r, column=3, value="Part of Explained: Macola machining labour / raw casting lines of a purchased "
                                   "finished part that SAP lists as one part (acceptable).")
    r += 1
    ws.cell(row=r, column=1, value="Explained: assembly parts")
    ws.cell(row=r, column=2, value=assembled_count(table))
    ws.cell(row=r, column=3, value="Part of Explained: Macola lines inside an assembly that SAP issues to production "
                                   "as one part (not a phantom), so SAP does not list its parts.")
    r += 1
    ws.cell(row=r, column=1, value="Check: Reman option lines")
    ws.cell(row=r, column=2, value=int((table["Reason"] == REMAN_LINE).sum()))
    ws.cell(row=r, column=3, value="Part of Check: SAP-only Reman option groups, waiting for selection rules "
                                   "(dependencies) on the master BOM (grouped at the end of 'Side by side').")
    r += 2
    ws.cell(row=r, column=1, value="Read the 'Side by side' sheet: filter column Result on Different and Check.")
    r += 2
    ws.cell(row=r, column=1, value="Words used").font = Font(name=FONT, bold=True)
    r += 1
    for word, meaning in GLOSSARY:
        ws.cell(row=r, column=1, value=word)
        ws.cell(row=r, column=3, value=meaning)
        r += 1
    r += 1
    for label, value in [("Tool version", __version__), *(info or [])]:
        ws.cell(row=r, column=1, value=label)
        ws.cell(row=r, column=2, value=str(value))
        r += 1
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 14
    ws.column_dimensions["C"].width = 90

    ws = wb.create_sheet(SHEET)
    band, head = 1, 2
    for start, end, text in ((1, NM, "Macola"), (NM + 1, 2 * NM, "SAP"), (2 * NM + 1, len(COLUMNS), "Result")):
        ws.cell(row=band, column=start, value=text)
        ws.merge_cells(start_row=band, start_column=start, end_row=band, end_column=end)
        ws.cell(row=band, column=start).fill = PatternFill("solid", fgColor="A6A6A6")
        ws.cell(row=band, column=start).font = Font(name=FONT, bold=True)
        ws.cell(row=band, column=start).alignment = Alignment(horizontal="center")
    for i, c in enumerate(COLUMNS, start=1):
        cell = ws.cell(row=head, column=i, value=c.strip())
        cell.font = Font(name=FONT, bold=True)
        cell.fill = PatternFill("solid", fgColor="D9D9D9")
        cell.border = BOX
        ws.column_dimensions[get_column_letter(i)].width = WIDTHS[c]
        if c in HIDDEN_BY_DEFAULT:  # still present; the user can unhide it in Excel
            ws.column_dimensions[get_column_letter(i)].hidden = True
    divider = Side(style="medium", color="404040")
    for rec in table.itertuples(index=False):
        values = ["" if (isinstance(v, float) and pd.isna(v)) else v for v in rec]
        ws.append(values)
        row = ws[ws.max_row]
        res = values[COLUMNS.index("Result")]
        fill = PatternFill("solid", fgColor=FILL.get(res, FILL[CHECK]))
        for c in row:
            c.fill = fill
            c.border = BOX
            c.font = Font(name=FONT, size=10, bold=(res == GROUP), italic=(res == NOT_USED),
                          color="7F7F7F" if res == NOT_USED else None)
            c.alignment = Alignment(vertical="top")
        for lvl_i, num_i in ((0, 1), (NM, NM + 1)):
            lvl = row[lvl_i].value
            if lvl:
                ind = min(int(lvl) - 1, 10) * 2
                row[num_i].alignment = Alignment(indent=ind, vertical="top")
                row[num_i + 1].alignment = Alignment(indent=ind, vertical="top")
        row[NM - 1].border = Border(left=THIN, right=divider, top=THIN, bottom=THIN)
        row[2 * NM - 1].border = Border(left=THIN, right=divider, top=THIN, bottom=THIN)
        row[COLUMNS.index("Reason")].alignment = Alignment(vertical="top", wrap_text=True)
        if values[COLUMNS.index("Reason")] == REMAN_LINE:  # the Reman lines fold under their header row
            ws.row_dimensions[ws.max_row].outline_level = 1
    ws.sheet_properties.outlinePr.summaryBelow = False  # the + / - sits on the Reman header row
    ws.freeze_panes = f"A{head + 1}"
    ws.auto_filter.ref = f"A{head}:{get_column_letter(len(COLUMNS))}{max(ws.max_row, head)}"
    ws.print_title_rows = f"{band}:{head}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    wb.active = 1
    wb.save(path)
    return path
