"""The simple Side by side workbook (jacob 2026-12-14): the default output.

jacob reviews by looking at both BOMs side by side, so the default output is one workbook with a short
Summary and the 'Side by side' sheet: Macola left, SAP right, matched lines on one row, ONE colour and a
plain-words reason per row. The full report (Corrections + details) stays available as an advanced option.

Rules that turn red / orange rows into explained rows (light green, 92D050, jacob's own colour):
1. Obsolete parts: replacement numbers read from Macola descriptions ('OBS-REPLACED BY x', 'REPLACES x')
   pair the old and the new number on one row.
2. Motors: SAP keeps the motor under a motor phantom; the Macola motor is placed under it and the
   phantom is a header, not 'Missing in Macola'.
3. Paint: the Macola '50 GA DRUM' paint part goes under SAP's 'Top Coat' phantom; the other SAP paint
   phantoms (hardener, primer ...) are shown hollowed out (grey, not used in Macola).
4. Packaging renumbered in SAP: a description-similarity match is SUGGESTED only ('Proposed match,
   confirm', orange, with the similarity). Packaging may differ on purpose (e.g. BITZER Germany uses a
   sticker BITZER US does not), so packaging rows are orange, never red.
5. A part in several places gets its totals on each row ('In 3 places: Macola 7, SAP 3'); the same note
   is not repeated on every row.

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

from . import __version__, order_issues, parttypes
from .categories import PACKAGING, categorize
from .compare import CONVERTED_MATCH, MATCH, MISSING_IN_MACOLA, MISSING_IN_SAP, QTY_DIFFERS
from .normalize import match_key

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
    DIFFERENT: "Needs action: missing part or different quantity.",
    CHECK: "A person should look (proposed match, packaging, unit or type difference).",
    EXPLAINED: "Different numbers or layout, explained by a rule (reason given).",
    SAME: "Same part, same quantity.",
    GROUP: "Group / phantom header; its parts are on the rows below it.",
    NOT_USED: "Not used in this comparison (hollowed paint phantom, other model, inactive in Macola).",
}

COLUMNS = ["Lvl", "Macola number", "Macola description", "Macola qty", "Macola unit",
           "Lvl ", "SAP number", "SAP description", "SAP qty", "SAP unit",
           "Result", "Reason", "Macola line", "SAP line"]
NM = 5  # Macola block width

PACKAGING_NOTE = ("Packaging: differences may be expected (e.g. BITZER Germany uses a sticker or label "
                  "BITZER US does not). Review separately, lower priority.")
SIMILARITY_MIN = 0.80

_MOTOR = re.compile(r"\bMOTOR\b|^MTR\b|\bMTR,")
_PAINT_DRUM = re.compile(r"DRUM")
_PAINT = re.compile(r"\bPNT\b|PAINT|TOP ?COAT|HARDENER|PRIMER|THINNER|LACQUER")
_TOP_COAT = re.compile(r"TOP ?COAT")
_STICKER = re.compile(r"STICKER")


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


def _clean(reason: str) -> str:
    """Drop noise and repeated sentences."""
    reason = reason.replace("EA = PC (Unit map).", "")
    reason = reason.replace("Quantities on these two lines differ; the part's total per model is judged on "
                            "'Parts compared'.", "")
    out = []
    for s in re.split(r"(?<=\.)\s+", reason.strip()):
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


def _rule_obsolete(rows: list, macola_all: pd.DataFrame) -> list:
    for old, new, source in _replacements(macola_all):
        old_keys = parttypes.replacement_keys(old)
        new_keys = parttypes.replacement_keys(new)
        text = (f"Replacement: Macola {source} description says "
                + (f"replaced by {new}" if source == old else f"it replaces {old}") + ".")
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
            if m_row.result != EXPLAINED:
                m_row.notes.append(text + " The other number is not on the SAP BOM.")
            continue
        _merge(rows, m_row, s_row)
        if abs(_qty(m_row.m) - _qty(m_row.s)) > 1e-9:
            m_row.result, m_row.reason = DIFFERENT, text + " Quantities differ."
        else:
            m_row.result, m_row.reason = EXPLAINED, text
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
    for ph in [r for r in rows if r.s is not None and r.m is None and _MOTOR.search(_desc(r.s))
               and (bool(r.s["is_phantom"]) or bool(r.s["has_children"]))]:
        num = _given(ph.s)
        kids = _children(rows, ph, "SAP")
        mtr = next((r for r in rows if r.m is not None and r.s is None and not r.is_group()
                    and _MOTOR.search(_desc(r.m))), None)
        ph.result = GROUP
        ph.reason = f"SAP motor phantom; Macola has the motor as one line."
        if mtr is None:
            if any(k.m is not None for k in kids):
                ph.reason = "SAP motor phantom; the motor below is on both BOMs."
            continue
        free = next((k for k in kids if k.m is None and not k.is_group()), None)
        if free is not None:
            _merge(rows, free, mtr)
            free.result = CHECK
            free.reason = (f"Motor: Macola {_given(free.m)} placed on SAP motor phantom {num}; "
                           "confirm the motor numbers are the same motor.")
        else:
            _place_under(rows, ph, mtr, "SAP")
            mtr.result = EXPLAINED
            mtr.reason = (f"Motor: Macola motor placed under SAP motor phantom {num}"
                          + (" (no components in the SAP export)." if not kids else "."))
    return rows


# ---------------------------------------------------------------- rule 3: paint

def _rule_paint(rows: list) -> list:
    drums = [r for r in rows if r.m is not None and r.s is None and not r.is_group()
             and _PAINT_DRUM.search(_desc(r.m)) and ("50 GA" in _desc(r.m) or _PAINT.search(_desc(r.m)))]
    phantoms = [r for r in rows if r.s is not None and r.m is None and r.is_group() and _PAINT.search(_desc(r.s))]
    top = next((p for p in phantoms if _TOP_COAT.search(_desc(p.s)) and "HARDENER" not in _desc(p.s)), None)
    if top is None or not drums:
        return rows
    for drum in drums:
        num = _given(top.s)
        header = next((r for r in rows if r.m is not None and drum.m is not None
                       and int(r.m["line_id"]) == _parent(drum.m)), None)
        kids = _children(rows, top, "SAP")
        free = next((k for k in kids if k.m is None and not k.is_group()), None)
        units = f"Macola {drum.m['qty_extended']:g} {drum.m['unit']}"
        if free is not None:
            _merge(rows, free, drum)
            units += f", SAP {free.s['qty_extended']:g} {free.s['unit']}"
            free.result = EXPLAINED
            free.reason = (f"Paint: Macola 50 GA drum part on SAP Top Coat phantom {num}. "
                           f"Quantities in different units ({units}), not compared.")
        else:
            _place_under(rows, top, drum, "SAP")
            drum.result = EXPLAINED
            drum.reason = f"Paint: Macola 50 GA drum part placed under SAP Top Coat phantom {num}."
        # a Macola paint group holding only the drum: its header goes on the Top Coat row
        if header is not None and header.s is None and header.is_group() and \
                not [r for r in rows if r.m is not None and _parent(r.m) == int(header.m["line_id"])
                     and r.s is None]:
            _merge(rows, top, header)
        top.result, top.reason = GROUP, "SAP Top Coat phantom; Macola paint is one 50 GA drum part."
    for p in phantoms:
        if p is top:
            continue
        p.result, p.reason = NOT_USED, "SAP paint phantom not used in Macola (Macola paint is one drum part)."
        for k in _children(rows, p, "SAP"):
            if k.m is None:
                k.result, k.reason = NOT_USED, "Under a SAP paint phantom that Macola does not use."
    return rows


# ---------------------------------------------------------------- rule 4: packaging

def _is_packaging(r, vocab, pkg_keys: set) -> bool:
    d = str(r["description"] or "")
    return (match_key(_given(r)) in pkg_keys or categorize(d, vocab.part_type(d)) == PACKAGING
            or bool(_STICKER.search(d.upper())))


def _words(text: str) -> str:
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", str(text).upper()).split())


def similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, _words(a), _words(b)).ratio()


def _rule_packaging(rows: list, vocab, pkg_keys: set) -> list:
    pk = [r for r in rows if r.one_sided and not r.is_group() and r.result in (DIFFERENT, CHECK)
          and _is_packaging(r.line, vocab, pkg_keys)]
    sap_only = [r for r in pk if r.s is not None]
    mac_only = [r for r in rows if r.m is not None and r.s is None and not r.is_group()
                and r.result in (DIFFERENT, CHECK)]
    pairs = sorted(((similarity(s.s["description"], m.m["description"]), i, j)
                    for i, s in enumerate(sap_only) for j, m in enumerate(mac_only)), reverse=True)
    used_s, used_m = set(), set()
    for score, i, j in pairs:
        if score < SIMILARITY_MIN:
            break
        if i in used_s or j in used_m:
            continue
        used_s.add(i)
        used_m.add(j)
        m, s = mac_only[j], sap_only[i]
        _merge(rows, m, s)
        m.result = CHECK
        m.reason = (f"Proposed match, confirm: descriptions {score:.0%} alike (Macola {_given(m.m)}, "
                    f"SAP {_given(m.s)}). " + PACKAGING_NOTE)
    for r in rows:
        if r.result in (DIFFERENT, CHECK) and not r.is_group() and r.line is not None and \
                _is_packaging(r.line, vocab, pkg_keys) and "Proposed match" not in r.reason:
            r.result = CHECK
            r.reason = _clean(r.reason + " " + PACKAGING_NOTE)
    return rows


# ---------------------------------------------------------------- rule 5: parts in several places

def _rule_totals(rows: list) -> list:
    places: dict = {}
    for i, r in enumerate(rows):
        if r.is_group() or r.result == NOT_USED:
            continue
        keys = {r.key("Macola"), r.key("SAP")} - {""}
        for k in keys:
            places.setdefault(k, []).append(i)
    for k, idx in places.items():
        idx = sorted(set(idx))
        if len(idx) < 2:
            continue
        mt = sum(_qty(rows[i].m) for i in idx if rows[i].m is not None and rows[i].key("Macola") == k)
        st = sum(_qty(rows[i].s) for i in idx if rows[i].s is not None and rows[i].key("SAP") == k)
        same = abs(mt - st) <= 1e-9
        note = f"In {len(idx)} places: total Macola {mt:g}, SAP {st:g}" + (" (same)." if same else ".")
        for i in idx:
            r = rows[i]
            both = r.m is not None and r.s is not None
            if same and r.result in (DIFFERENT, CHECK) and r.status in (QTY_DIFFERS, "Extra line – review"):
                r.result, r.reason = EXPLAINED, "Split differently, same total."
            elif not same and r.status == "Extra line – review":
                r.result = DIFFERENT
                r.reason = f"Only in {'Macola' if r.m is not None else 'SAP'} on this row."
            elif r.status == QTY_DIFFERS and both and abs(_qty(r.m) - _qty(r.s)) <= 1e-9:
                r.result, r.reason = SAME, "This row agrees."  # the total differs, not this row
            r.notes.insert(0, note)
    return rows


# ---------------------------------------------------------------- build

def build(run, macola, sap) -> pd.DataFrame:
    """The simple Side by side table (COLUMNS + hidden 'Color' result)."""
    m_lines, s_lines = macola.lines, sap.lines
    from .report import inactive_line_ids
    inactive = inactive_line_ids(m_lines)
    rows = _rows_from_tree(run, m_lines, s_lines)
    pkg_keys = {match_key(p) for p in run.packaging.get("Part", [])} if not run.packaging.empty else set()
    rows = _rule_obsolete(rows, m_lines)
    rows = _rule_motor(rows)
    rows = _rule_paint(rows)
    rows = _rule_packaging(rows, run.vocab, pkg_keys)
    rows = _rule_totals(rows)
    for _, r in m_lines[m_lines["line_id"].astype(int).isin(inactive)].iterrows():
        rows.append(Row(m=r, result=NOT_USED, reason="Inactive in Macola on the as-of date; not compared."))

    out = []
    for r in rows:
        if r.result in (SAME, GROUP) and not r.notes and r.reason.startswith("Contents compared"):
            r.reason = ""
        reason = _clean(" ".join([*r.notes, r.reason]))
        rec = {c: "" for c in COLUMNS}
        if r.m is not None:
            rec.update({"Lvl": int(r.m["level"]), "Macola number": _given(r.m), "Macola description": r.m["description"],
                        "Macola qty": float(r.m["qty_extended"]), "Macola unit": r.m["unit"],
                        "Macola line": int(r.m["line_id"])})
        if r.s is not None:
            rec.update({"Lvl ": int(r.s["level"]), "SAP number": _given(r.s), "SAP description": r.s["description"],
                        "SAP qty": float(r.s["qty_extended"]), "SAP unit": r.s["unit"], "SAP line": int(r.s["line_id"])})
        rec["Result"], rec["Reason"] = r.result or CHECK, reason
        out.append(rec)
    table = pd.DataFrame(out, columns=COLUMNS)
    check(table, m_lines, s_lines)
    return table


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


# ---------------------------------------------------------------- write

FONT = "Tahoma"
THIN = Side(style="thin", color="BFBFBF")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WIDTHS = {"Lvl": 4, "Macola number": 15, "Macola description": 36, "Macola qty": 8, "Macola unit": 6,
          "Lvl ": 4, "SAP number": 13, "SAP description": 36, "SAP qty": 8, "SAP unit": 6,
          "Result": 11, "Reason": 70, "Macola line": 7, "SAP line": 7}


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
    r = 5 + len(RESULTS) + 1
    ws.cell(row=r, column=1, value="Read the 'Side by side' sheet: filter column Result on Different and Check.")
    r += 2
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
