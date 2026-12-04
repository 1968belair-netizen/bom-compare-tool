"""Two-date comparison of two CS12 exports of the same material (jacob 2026-12-04, phase A item 2).

Two explosions of one material on different dates (e.g. 07/15/2026 and 12/04/2026), or before
and after a correction of a master BOM. Every line of both exports ends up in exactly one row:

    Ended      in the earlier export only. Change number and date: its 'Change Number To' and
               'Valid to' in the earlier export.
    Added      in the later export only. Change number and date: its 'Change Number' and
               'Valid from' in the later export.
    Changed    same position, different component, quantity or unit. Both change numbers.
    Re-issued  same position and content, but a new item record (different change number or
               valid-from): Review.
    Unchanged  same position, same content, same record.

Lines are matched by path + item number: the parent chain of part numbers plus the item number.
Lines with the same component at the same path + item are paired first, then the rest of the
same path + item; valid-from tells apart two lines with the same parent + item (P5).

Finding "Phantom emptied by change <no.> on <date>" (High): every item of a phantom in the
earlier export ended on the same date by the same change. The summary groups everything by
change number. Nothing in here knows a family or material number.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field

import pandas as pd

from . import configuration
from .cs12_loader import Cs12Bom, date_text

ENDED, ADDED, CHANGED, REISSUED, UNCHANGED = "Ended", "Added", "Changed", "Re-issued", "Unchanged"
CHANGE_TYPES = [ENDED, ADDED, CHANGED, REISSUED]
PHANTOM_EMPTIED = "Phantom emptied by change"
NO_CHANGE_NO = "(no change number in export)"

CHANGE_COLUMNS = [
    "Change type", "Severity", "Parent path", "Item", "Part before", "Part after", "Description before",
    "Description after", "Qty before", "Qty after", "Unit before", "Unit after", "Phantom", "What changed",
    "Change no. (from)", "Valid from", "Change no. (to)", "Valid to", "Object dependency", "Line before",
    "Line after",
]
SUMMARY_COLUMNS = ["Change number", "First date", "Ended", "Added", "Changed", "Re-issued", "Phantoms emptied",
                   "Lines", "Examples"]
FINDING_COLUMNS = ["Finding", "Severity", "Part", "Description", "Change number", "Date", "Detail", "Line before",
                   "Line after"]


@dataclass
class DateComparison:
    before: Cs12Bom
    after: Cs12Bom
    changes: pd.DataFrame  # one row per line, CHANGE_COLUMNS, Unchanged rows included
    findings: pd.DataFrame  # FINDING_COLUMNS
    by_change: pd.DataFrame  # SUMMARY_COLUMNS
    notes: list = field(default_factory=list)  # (label, value) for Run info
    status: configuration.ConfigStatus | None = None
    swapped: bool = False

    @property
    def unchanged(self) -> pd.DataFrame:
        return self.changes[self.changes["Change type"] == UNCHANGED]

    @property
    def differences(self) -> pd.DataFrame:
        return self.changes[self.changes["Change type"] != UNCHANGED]


def _key(it) -> tuple:
    return (it["parent_path"], it["item"])


def match_items(before: pd.DataFrame, after: pd.DataFrame) -> list:
    """[(before row or None, after row or None)], every row of both exactly once.

    Passes, most specific first (P5, jacob 2026-12-04): path + item + component + valid-from (the same item
    record), path + item + component, path + item + valid-from, path + item. Valid-from tells apart an
    ended line and its replacement when the same parent + item number appears twice. Within a key, records
    pair in valid-from order.
    """
    b_rows = [r for _, r in before.iterrows()]
    a_rows = [r for _, r in after.iterrows()]

    def vf(r):
        return r["valid_from"] or _dt.date.min

    used_a, paired_b = set(), {}
    passes = (lambda r: (r["part"], vf(r)), lambda r: (r["part"],), lambda r: (vf(r),), lambda r: ())
    for extra in passes:
        by_key: dict = {}
        for i in sorted(range(len(a_rows)), key=lambda i: vf(a_rows[i])):
            if i not in used_a:
                by_key.setdefault(_key(a_rows[i]) + extra(a_rows[i]), []).append(i)
        for j in sorted(range(len(b_rows)), key=lambda j: vf(b_rows[j])):
            if j in paired_b:
                continue
            cands = by_key.get(_key(b_rows[j]) + extra(b_rows[j]))
            if cands:
                i = cands.pop(0)
                used_a.add(i)
                paired_b[j] = i
    pairs = [(b, a_rows[paired_b[j]] if j in paired_b else None) for j, b in enumerate(b_rows)]
    pairs += [(None, a) for i, a in enumerate(a_rows) if i not in used_a]
    return pairs


def _num(v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    return f"{float(v):g}"


def _row(b, a) -> dict:
    def g(r, k, default=""):
        return default if r is None else r[k]

    what = []
    if b is not None and a is not None:
        if b["part"] != a["part"]:
            what.append(f"component {b['part_original']} -> {a['part_original']}")
        if abs(float(b["qty"]) - float(a["qty"])) > 1e-9:
            what.append(f"quantity {_num(b['qty'])} -> {_num(a['qty'])}")
        if b["unit"] != a["unit"]:
            what.append(f"unit {b['unit']} -> {a['unit']}")
        if what:
            kind = CHANGED
        elif (b["change_from"], b["valid_from"]) != (a["change_from"], a["valid_from"]):
            kind = REISSUED
            what.append("new item record, same content")
        else:
            kind = UNCHANGED
    else:
        kind = ENDED if a is None else ADDED
    ref = a if a is not None else b
    show_from = a is not None and kind != UNCHANGED
    show_to = b is not None and kind != UNCHANGED
    return {
        "Change type": kind,
        "Severity": {CHANGED: "Review", ENDED: "Review", ADDED: "Review", REISSUED: "Review"}.get(kind, ""),
        "Parent path": ref["parent_path"],
        "Item": ref["item"],
        "Part before": g(b, "part_original"),
        "Part after": g(a, "part_original"),
        "Description before": g(b, "description"),
        "Description after": g(a, "description"),
        "Qty before": None if b is None else float(b["qty"]),
        "Qty after": None if a is None else float(a["qty"]),
        "Unit before": g(b, "unit"),
        "Unit after": g(a, "unit"),
        "Phantom": "Yes" if bool(ref["is_phantom"]) else "",
        "What changed": "; ".join(what),
        "Change no. (from)": a["change_from"] if show_from else "",
        "Valid from": date_text(a["valid_from"]) if show_from else "",
        "Change no. (to)": b["change_to"] if show_to else "",
        "Valid to": date_text(b["valid_to"]) if show_to else "",
        "Object dependency": ref["od"] if ref["od"] else ("none" if ref.get("_has_od_col") else ""),
        "Line before": "" if b is None else int(b["line_id"]),
        "Line after": "" if a is None else int(a["line_id"]),
    }


def _change_numbers(row: dict) -> list:
    """Change numbers a row belongs to (an Ended line by its 'to', an Added line by its 'from')."""
    kind = row["Change type"]
    if kind == ENDED:
        return [row["Change no. (to)"] or NO_CHANGE_NO]
    if kind in (ADDED, REISSUED):
        return [row["Change no. (from)"] or NO_CHANGE_NO]
    if kind == CHANGED:
        nos = [n for n in (row["Change no. (from)"], row["Change no. (to)"]) if n]
        return list(dict.fromkeys(nos)) or [NO_CHANGE_NO]
    return []


def phantoms_emptied(before: Cs12Bom, after: Cs12Bom, ended_ids: set) -> list:
    """Phantoms of the earlier export whose items all ended on the same date by the same change."""
    items = before.items
    out = []
    after_paths = set(after.items["parent_path"] + "|" + after.items["item"] + "|" + after.items["part"])
    after_parents = set(after.items["parent_line_id"].dropna().astype(int))
    for _, ph in items[items["is_phantom"] & items["has_children"]].iterrows():
        kids = items[items["parent_line_id"] == ph["line_id"]]
        if kids.empty or not set(kids["line_id"].astype(int)) <= ended_ids:
            continue
        stamps = {(k["change_to"], k["valid_to"]) for _, k in kids.iterrows()}
        if len(stamps) != 1:
            continue
        change, date = stamps.pop()
        key = f"{ph['parent_path']}|{ph['item']}|{ph['part']}"
        still = key in after_paths
        still_empty = still and not any(
            int(lid) in after_parents
            for lid in after.items.loc[(after.items["parent_path"] == ph["parent_path"])
                                       & (after.items["item"] == ph["item"])
                                       & (after.items["part"] == ph["part"]), "line_id"])
        state = ("It is still on the later BOM, now with no components." if still_empty
                 else "It is no longer on the later BOM." if not still else "")
        out.append({
            "Finding": f"{PHANTOM_EMPTIED} {change or '?'} on {date_text(date) or '?'}",
            "Severity": "High",
            "Part": ph["part_original"],
            "Description": ph["description"],
            "Change number": change or NO_CHANGE_NO,
            "Date": date_text(date),
            "Detail": (f"All {len(kids)} item(s) of phantom {ph['part_original']} (item {ph['item']}) ended by change "
                       f"{change or '?'} on {date_text(date) or '?'}: "
                       + ", ".join(kids["part_original"].astype(str).tolist()[:8])
                       + (" ..." if len(kids) > 8 else "") + f". {state}").strip(),
            "Line before": int(ph["line_id"]),
            "Line after": "",
        })
    return out


def _order(before: Cs12Bom, after: Cs12Bom) -> tuple:
    b, a = before.explosion_date, after.explosion_date
    if b and a and b > a:
        return after, before, True
    return before, after, False


def compare_dates(first: Cs12Bom, second: Cs12Bom, configurable: str = "", configured: str = "",
                  macola_lines: pd.DataFrame | None = None) -> DateComparison:
    """Compare two explosions; the earlier one (by explosion date, else the first given) is 'before'."""
    before, after, swapped = _order(first, second)
    notes = []
    if swapped:
        notes.append(("Order", "The exports were given latest first; the earlier explosion date is used as 'before'."))
    if before.material and after.material and before.material != after.material:
        notes.append(("WARNING", f"The two exports are of different materials ({before.material} and "
                                 f"{after.material}). Lines are still matched by path and item number."))
    has_od_col = before.has_od_column or after.has_od_column
    rows = []
    for b, a in match_items(before.items, after.items):
        for r in (b, a):
            if r is not None:
                r["_has_od_col"] = has_od_col
        rows.append(_row(b, a))
    changes = pd.DataFrame(rows, columns=CHANGE_COLUMNS)
    kind_order = {k: i for i, k in enumerate(CHANGE_TYPES + [UNCHANGED])}
    changes = changes.assign(_k=changes["Change type"].map(kind_order)).sort_values(
        ["_k"], kind="stable").drop(columns="_k").reset_index(drop=True)

    ended_ids = {int(x) for x in changes.loc[changes["Change type"] == ENDED, "Line before"]}
    found = phantoms_emptied(before, after, ended_ids)
    status = configuration.classify(after, configurable, configured)
    for f in configuration.optional_without_rule(after, status, macola_lines):
        found.append({
            "Finding": configuration.OPTIONAL_NO_RULE, "Severity": "High", "Part": f["part"],
            "Description": f["description"], "Change number": "", "Date": "", "Detail": f["detail"],
            "Line before": "", "Line after": f["line_id"],
        })
    findings = pd.DataFrame(found, columns=FINDING_COLUMNS)
    by_change = _by_change(changes, findings)
    notes += [
        ("Before", f"{before.header.get('source_file', '')}, explosion date "
                   f"{before.header.get('explosion_date') or 'not known'}, {before.raw_row_count} lines"),
        ("After", f"{after.header.get('source_file', '')}, explosion date "
                  f"{after.header.get('explosion_date') or 'not known'}, {after.raw_row_count} lines"),
    ]
    notes += line_check(changes, before, after)
    return DateComparison(before=before, after=after, changes=changes, findings=findings, by_change=by_change,
                          notes=notes, status=status, swapped=swapped)


def _first_date(texts) -> str:
    ds = []
    for t in texts:
        try:
            ds.append(_dt.datetime.strptime(t, "%m/%d/%Y").date())
        except (TypeError, ValueError):
            continue
    return min(ds).strftime("%m/%d/%Y") if ds else ""


def _by_change(changes: pd.DataFrame, findings: pd.DataFrame) -> pd.DataFrame:
    groups: dict = {}
    for _, r in changes.iterrows():
        for no in _change_numbers(r):
            g = groups.setdefault(no, {k: 0 for k in CHANGE_TYPES} | {"dates": [], "examples": []})
            g[r["Change type"]] += 1
            g["dates"] += [r["Valid from"], r["Valid to"]]
            part = r["Part after"] or r["Part before"]
            if part and len(g["examples"]) < 6:
                g["examples"].append(str(part))
    emptied = {}
    for _, f in findings.iterrows():
        if str(f["Finding"]).startswith(PHANTOM_EMPTIED):
            emptied.setdefault(f["Change number"], []).append(str(f["Part"]))
    rows = []
    for no, g in groups.items():
        rows.append({
            "Change number": no, "First date": _first_date(g["dates"]),
            ENDED: g[ENDED], ADDED: g[ADDED], CHANGED: g[CHANGED], REISSUED: g[REISSUED],
            "Phantoms emptied": ", ".join(emptied.get(no, [])),
            "Lines": sum(g[k] for k in CHANGE_TYPES), "Examples": ", ".join(g["examples"]),
        })
    frame = pd.DataFrame(rows, columns=SUMMARY_COLUMNS)
    return frame.sort_values(["Lines"], ascending=False, kind="stable").reset_index(drop=True)


def line_check(changes: pd.DataFrame, before: Cs12Bom, after: Cs12Bom) -> list:
    """Every line of both exports in exactly one row (nothing dropped)."""
    out = []
    for name, col, bom in (("before", "Line before", before), ("after", "Line after", after)):
        listed = sorted(int(x) for x in changes[col] if x != "" and not pd.isna(x))
        want = list(range(1, bom.raw_row_count + 1))
        ok = listed == want
        out.append((f"Line check {name}", f"{'OK' if ok else 'FAIL'}: {bom.raw_row_count} lines in the export, "
                                          f"{len(listed)} on 'All lines'"))
        if not ok:
            raise AssertionError(f"Two-date comparison dropped or repeated a line of the {name} export")
    return out
