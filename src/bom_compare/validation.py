"""Validation harness (plan section 9.4, with 9.6.6).

Independent checks that the tool loads and reports correctly. Nothing here is
used to make the comparison itself; it only checks the comparison.

1. Load accuracy, Macola (9.4.1): the SQL explosion vs a printed-report export,
   extended quantity vs extended quantity, line for line. Differences are
   classed as a load error or explained (description changed, date-driven),
   because printed reports can be older than live data (9.6.6).
2. Load accuracy, SAP (9.4.1): the SAP loader vs the RawData rows it read
   (row count, material, quantity, unit, phantom flag, phantom paths). Phantom
   paths are checked against the RawData rule written out here, separately from
   sap_loader.py.
3. No silent drops (9.4.4): reads the written workbook back and checks that
   every input line is listed exactly once and every part line is compared
   exactly once. It does not reuse report.py's own check.
4. Golden report: a snapshot of every cell of a workbook, for comparing a
   synthetic run with a committed golden file.

Statuses used in the load-accuracy tables:
    Match                          same line, same qty/unit/level
    Explained: description changed same line, only the description differs
    Explained: date-driven         line added or ended between the printed date and the as-of date
    Check: likely date-driven      line is inactive in live Macola, but no dates prove when it changed
    Load error                     qty, unit or level differs, or a line is missing with no explanation
"""

from __future__ import annotations

import datetime as _dt
import difflib
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .normalize import header_key, normalize_part, normalize_unit, to_number, to_text

MATCH = "Match"
EXPLAINED_DESC = "Explained: description changed"
EXPLAINED_DATE = "Explained: date-driven"
CHECK_DATE = "Check: likely date-driven"
LOAD_ERROR = "Load error"
STATUS_ORDER = [LOAD_ERROR, CHECK_DATE, EXPLAINED_DATE, EXPLAINED_DESC, MATCH]

LOAD_COLUMNS = ["Status", "Detail", "SQL line", "SQL level", "SQL item", "SQL description", "SQL qty",
                "SQL unit", "Printed row", "Printed level", "Printed item", "Printed description",
                "Printed qty", "Printed unit"]
SAP_CHECK_COLUMNS = ["Status", "Check", "RawData row", "Material", "Expected", "Loaded"]
CHECK_COLUMNS = ["Check", "Result", "Detail"]

# Absolute qty tolerance for printed reports, which round (e.g. 0.085 shown for 0.0850).
PRINTED_QTY_TOLERANCE = 0.0005

# Macola printed indented BOM report saved to Excel (layout confirmed on the laptop
# 2026-12-03, tests/fixtures/macola_printed_report_headers.txt). The header row is
# shifted against the data, so columns are read BY POSITION, never by header text:
#   A level (leading spaces)  B item, dash-less (Excel may make it a number)
#   C description 1           D extended qty per top model   E unit (BOM line unit)
#   F always 0                G 'A' on level 2+               H stocked_fg
#   I bulk_issue_fg           J 8-char display item           K blank
#   L item again
# Non-data rows (header, blank, model line, 'Item Revision', footers) have no
# whole-number level in column A and are skipped.
PRINTED_POSITIONS = {"level": 0, "item": 1, "description": 2, "qty": 3, "unit": 4, "item_again": 11}

# Run-info rows whose values change on every run; masked in golden snapshots.
VOLATILE_RUN_INFO = {"Run at", "Tool version", "Run at / tool version"}
MASK = "<varies>"


@dataclass
class CheckResult:
    """Result of one validation tool: pass/fail, check lines and a detail table."""
    title: str
    checks: list = field(default_factory=list)  # (check, 'OK' | 'FAIL' | 'INFO', detail)
    table: pd.DataFrame = field(default_factory=pd.DataFrame)

    @property
    def ok(self) -> bool:
        return all(r != "FAIL" for _, r, _ in self.checks)

    def add(self, check: str, ok: bool | None, detail: str) -> None:
        self.checks.append((check, "INFO" if ok is None else ("OK" if ok else "FAIL"), detail))

    def summary(self) -> pd.DataFrame:
        return pd.DataFrame(self.checks, columns=CHECK_COLUMNS)


# ------------------------------------------------------------ helpers

def _date(value):
    if value is None:
        return None
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    text = to_text(value)
    if not text:
        return None
    parsed = pd.to_datetime(text, errors="coerce")
    return None if pd.isna(parsed) else parsed.date()


def _same_qty(a: float, b: float, tol: float) -> bool:
    return abs(a - b) <= max(tol, 1e-9 * max(1.0, abs(a), abs(b)))


def _norm_desc(text) -> str:
    return " ".join(to_text(text).upper().split())


# ------------------------------------------------------------ 1. Macola vs printed report

def read_printed_report(frame: pd.DataFrame) -> pd.DataFrame:
    """Printed-report sheet (read with header=None) -> level, item, description, qty, unit, row.

    `row` is the Excel row number. Item numbers are matched without dashes and,
    when all digits, without leading zeros (Excel drops them).
    """
    if frame.shape[1] < 5:
        raise ValueError(f"Printed report needs at least 5 columns (A-E); found {frame.shape[1]}")
    rows = []
    for i, values in enumerate(frame.itertuples(index=False, name=None)):
        level_text = to_text(values[PRINTED_POSITIONS["level"]])
        item = to_text(values[PRINTED_POSITIONS["item"]])
        if not level_text.isdigit() or int(level_text) < 1 or not item:
            continue  # header, blank, model line, 'Item Revision', footer
        again = to_text(values[PRINTED_POSITIONS["item_again"]]) if frame.shape[1] > 11 else ""
        rows.append({
            "row": i + 1,
            "level": int(level_text),
            "item": normalize_part(item, strip_dashes=True),
            "description": to_text(values[PRINTED_POSITIONS["description"]]),
            "qty": to_number(values[PRINTED_POSITIONS["qty"]]),
            "unit": normalize_unit(values[PRINTED_POSITIONS["unit"]]),
            "item_again": normalize_part(again, strip_dashes=True),
        })
    return pd.DataFrame(rows, columns=["row", "level", "item", "description", "qty", "unit", "item_again"])


def read_printed_file(path) -> pd.DataFrame:
    """Read the first sheet of a printed-report export as text, no header row."""
    path = Path(path)
    if path.suffix.lower() == ".csv":
        frame = pd.read_csv(path, header=None, dtype=str, keep_default_na=False)
    else:
        frame = pd.read_excel(path, sheet_name=0, header=None, dtype=str)
    return read_printed_report(frame)


def compare_macola_to_printed(
    lines: pd.DataFrame,
    printed: pd.DataFrame,
    printed_date=None,
    as_of=None,
    qty_tolerance: float = PRINTED_QTY_TOLERANCE,
) -> CheckResult:
    """SQL explosion (normalized Macola line table) vs a printed report, line for line.

    Active SQL lines are aligned with printed lines in order on (level, item).
    Inactive SQL lines are only used to explain printed lines that the live
    data no longer has. Optional line-table columns start_date / end_date
    (from the as-of work) make date-driven explanations certain.
    """
    printed_date, as_of = _date(printed_date), _date(as_of) or _dt.date.today()
    lines = lines.reset_index(drop=True)
    inactive_col = lines["is_inactive"] if "is_inactive" in lines else pd.Series(False, index=lines.index)
    active = lines[~inactive_col.astype(bool)].reset_index(drop=True)
    inactive = lines[inactive_col.astype(bool)].reset_index(drop=True)
    sql_keys = [(int(r.level), _match_key(r.part)) for r in active.itertuples()]
    pr_keys = [(int(r.level), _match_key(r.item)) for r in printed.itertuples()]

    out = []
    sm = difflib.SequenceMatcher(None, sql_keys, pr_keys, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            for i, j in zip(range(i1, i2), range(j1, j2)):
                out.append(_judge_pair(active.iloc[i], printed.iloc[j], qty_tolerance))
            continue
        sql_rows, pr_rows = list(range(i1, i2)), list(range(j1, j2))
        # same item in the same place but a different level
        while sql_rows and pr_rows and sql_keys[sql_rows[0]][1] == pr_keys[pr_rows[0]][1]:
            out.append(_judge_pair(active.iloc[sql_rows.pop(0)], printed.iloc[pr_rows.pop(0)], qty_tolerance))
        for i in sql_rows:
            out.append(_only_in_sql(active.iloc[i], printed_date))
        for j in pr_rows:
            out.append(_only_in_printed(printed.iloc[j], inactive, printed_date, as_of))

    table = pd.DataFrame(out, columns=LOAD_COLUMNS)
    res = CheckResult("Macola load accuracy (SQL vs printed report)", table=table)
    res.add("SQL active lines", None, str(len(active)))
    res.add("Printed report lines", None, str(len(printed)))
    for status in STATUS_ORDER:
        n = int((table["Status"] == status).sum())
        ok = None if status in (MATCH, EXPLAINED_DESC, EXPLAINED_DATE) else n == 0
        res.add(status, ok, f"{n} line(s)")
    if "item_again" in printed:
        clash = [f"row {r.row}" for r in printed.itertuples()
                 if r.item_again and _match_key(r.item_again) != _match_key(r.item)]
        res.add("Printed item columns B and L agree", not clash,
                f"{len(clash)} row(s) differ" + (": " + ", ".join(clash[:10]) if clash else ""))
    res.add("Every line accounted for", _accounted(table, set(active["line_id"].astype(int)), len(printed)),
            "each SQL and printed line appears exactly once in the table")
    return res


def _match_key(part) -> str:
    return normalize_part(part, strip_dashes=True, strip_leading_zeros=True)


def _sql_cells(r) -> dict:
    return {"SQL line": int(r["line_id"]), "SQL level": int(r["level"]), "SQL item": r["part_raw"],
            "SQL description": r["description"], "SQL qty": float(r["qty_extended"]), "SQL unit": r["unit"]}


def _pr_cells(p) -> dict:
    return {"Printed row": int(p["row"]), "Printed level": int(p["level"]), "Printed item": p["item"],
            "Printed description": p["description"], "Printed qty": float(p["qty"]), "Printed unit": p["unit"]}


def _row(status: str, detail: str, r=None, p=None) -> dict:
    row = {c: "" for c in LOAD_COLUMNS}
    row.update(Status=status, Detail=detail)
    if r is not None:
        row.update(_sql_cells(r))
    if p is not None:
        row.update(_pr_cells(p))
    return row


def _judge_pair(r, p, tol: float) -> dict:
    problems = []
    if int(r["level"]) != int(p["level"]):
        problems.append(f"level {r['level']} vs {p['level']}")
    if not _same_qty(float(r["qty_extended"]), float(p["qty"]), tol):
        problems.append(f"extended qty {float(r['qty_extended']):g} vs {float(p['qty']):g}")
    if normalize_unit(r["unit"]) != p["unit"]:
        problems.append(f"unit {r['unit']} vs {p['unit']}")
    if problems:
        return _row(LOAD_ERROR, "; ".join(problems), r, p)
    sql_desc, pr_desc = _norm_desc(r["description"]), _norm_desc(p["description"])
    if pr_desc and not sql_desc.startswith(pr_desc):  # printed shows description 1 only
        return _row(EXPLAINED_DESC, "description differs; printed report may predate the change (9.6.6)", r, p)
    return _row(MATCH, "", r, p)


def _only_in_sql(r, printed_date) -> dict:
    start = _date(r.get("start_date"))
    if start and printed_date and start > printed_date:
        return _row(EXPLAINED_DATE, f"line starts {start}, after the printed report ({printed_date})", r)
    return _row(LOAD_ERROR, "in SQL, not on the printed report" + _dates_note(r, printed_date), r)


def _only_in_printed(p, inactive: pd.DataFrame, printed_date, as_of) -> dict:
    same = inactive[inactive["part"].map(_match_key) == _match_key(p["item"])] if len(inactive) else inactive
    if len(same):
        r = same.iloc[0]
        end = _date(r.get("end_date"))
        if end and printed_date and printed_date <= end <= as_of:
            return _row(EXPLAINED_DATE, f"line ended {end}, after the printed report ({printed_date})", r, p)
        return _row(CHECK_DATE, "inactive in live Macola" + _dates_note(r, printed_date) +
                    "; confirm it changed after the report was printed", r, p)
    return _row(LOAD_ERROR, "on the printed report, not in SQL", None, p)


def _dates_note(r, printed_date) -> str:
    start, end = _date(r.get("start_date")), _date(r.get("end_date"))
    bits = [f"start {start}" if start else "", f"end {end}" if end else "",
            f"printed {printed_date}" if printed_date else "no printed date given"]
    return " (" + ", ".join(b for b in bits if b) + ")"


def _accounted(table: pd.DataFrame, active_ids: set, n_printed: int) -> bool:
    """Each active SQL line and each printed line once (inactive lines only appear as explanations)."""
    sql = [x for x in table["SQL line"] if x != "" and x in active_ids]
    pr = [x for x in table["Printed row"] if x != ""]
    return len(sql) == len(set(sql)) == len(active_ids) and len(pr) == len(set(pr)) == n_printed


# ------------------------------------------------------------ 2. SAP loader vs RawData

def expected_sap_parents(raw: pd.DataFrame, columns: dict) -> list:
    """Parent row (1-based RawData data-row number) for each row, by the RawData rule.

    Rule confirmed on the real export (laptop check, 2026-12-03): a phantom row
    (Phantom item = X) and its components share the same Order level and Order
    path, and the components follow the phantom. Rows with blank Order level and
    blank Order path hang directly under the order. No nested phantoms were seen.
    """
    by_key = {header_key(c): c for c in raw.columns}
    col = {k: by_key[header_key(v)] for k, v in columns.items() if header_key(v) in by_key}
    open_phantom: dict = {}
    parents = []
    for i, (_, r) in enumerate(raw.iterrows(), start=1):
        level, path = to_text(r[col["order_level"]]), to_text(r[col["order_path"]])
        is_phantom = to_text(r[col["phantom"]]).upper() == "X"
        if is_phantom:
            open_phantom[(level, path)] = i
            parents.append(None)
        elif not level and not path:
            parents.append(None)
        else:
            parents.append(open_phantom.get((level, path), "unresolved"))
    return parents


def check_sap_load(raw: pd.DataFrame, bom, order_qty: float | None = None, columns: dict | None = None) -> CheckResult:
    """SAP loader output (SapBom) vs the RawData frame it was loaded from.

    order_qty defaults to the quantity the loader used (bom.header['order_qty']).
    """
    from .sap_loader import SAP_COLUMNS  # header names only; the rule below is independent

    columns = columns or SAP_COLUMNS
    if order_qty is None:
        order_qty = float(bom.header.get("order_qty") or 1.0)
    res = CheckResult("SAP load accuracy (loader vs RawData)")
    res.add("Order quantity", None, f"{order_qty:g}")
    lines = bom.lines.sort_values("line_id").reset_index(drop=True)
    res.add("Row count", len(raw) == len(lines) == bom.raw_row_count,
            f"RawData {len(raw)} rows, loaded {len(lines)} lines, loader counted {bom.raw_row_count}")
    by_key = {header_key(c): c for c in raw.columns}
    col = {k: by_key.get(header_key(v)) for k, v in columns.items()}
    out = []
    n = min(len(raw), len(lines))
    for i in range(n):
        r, l = raw.iloc[i], lines.iloc[i]
        row_no = i + 2
        material = to_text(r[col["material"]])
        checks = [
            ("Material", normalize_part(material, strip_leading_zeros=True), l["part"]),
            ("Material as given", material, l["part_raw"]),
            ("Quantity", to_number(r[col["qty"]]), float(l["qty_per_parent"])),
            ("Qty per order unit", to_number(r[col["qty"]]) / order_qty, float(l["qty_extended"])),
            ("Unit", normalize_unit(r[col["unit"]]), l["unit"]),
            ("Phantom", to_text(r[col["phantom"]]).upper() == "X", bool(l["is_phantom"])),
        ]
        for name, want, got in checks:
            same = _same_qty(want, got, 1e-9) if isinstance(want, float) else want == got
            if not same:
                out.append(["Load error", name, row_no, material, want, got])

    parents = expected_sap_parents(raw, columns)
    id_to_row = {int(l["line_id"]): int(l["input_row"]) for _, l in lines.iterrows()}
    unresolved = 0
    for i in range(n):
        want = parents[i]
        l = lines.iloc[i]
        got = l["parent_line_id"]
        got_row = id_to_row.get(int(got)) - 1 if got is not None and not pd.isna(got) else None
        material = to_text(raw.iloc[i][col["material"]])
        if want == "unresolved":
            unresolved += 1
            out.append(["Load error", "Phantom path", i + 2, material,
                        "no preceding phantom with the same Order level and Order path", _row_label(got_row)])
        elif want != got_row:
            out.append(["Load error", "Phantom path", i + 2, material, _row_label(want), _row_label(got_row)])
    table = pd.DataFrame(out, columns=SAP_CHECK_COLUMNS)
    res.table = table
    res.add("Material, quantity, unit, phantom flag", not (table["Check"] != "Phantom path").any(),
            f"{int((table['Check'] != 'Phantom path').sum())} difference(s) over {n} rows")
    res.add("Phantom paths", not (table["Check"] == "Phantom path").any(),
            f"{int((table['Check'] == 'Phantom path').sum())} difference(s); {unresolved} row(s) "
            "with no phantom by the RawData rule")
    res.add("Phantoms", None, f"{int(lines['is_phantom'].sum())} phantom rows, "
            f"{sum(1 for p in parents if isinstance(p, int))} rows under a phantom")
    return res


def _row_label(data_row) -> str:
    return "order (top level)" if data_row is None else f"RawData row {data_row + 1}"


# ------------------------------------------------------------ 3. No silent drops (from the workbook)

ALL_LINES_SHEET = "All lines"
LAYER1_SHEETS = ("Parts compared", "Side by side")  # first one with a "Macola lines" column
INACTIVE_SHEET = "Inactive in Macola"
PACKAGING_SHEET = "Packaging (separate review)"


def read_sheet(path, name: str) -> pd.DataFrame | None:
    """A report sheet with internal column names (finds the header row under the title band)."""
    from .sheets import read_report_sheet

    return read_report_sheet(path, name)


def check_workbook_lines(path, macola, sap) -> CheckResult:
    """Plan 9.4.4, read back from the written workbook.

    - 'All lines' lists every input line of each side exactly once, with the
      number exactly as given in the input.
    - Every active part line (active, no active line under it) is compared in
      Layer 1 exactly once (plan 9.6.3).
    - Every inactive line is marked inactive on 'All lines', is not compared, and
      is on the 'Inactive in Macola' sheet once if that sheet exists.
    - Each Layer 1 quantity equals the sum of the listed lines' extended quantities.
    """
    res = CheckResult("No silent drops (workbook read back)")
    all_lines = read_sheet(path, ALL_LINES_SHEET)
    if all_lines is None:
        res.add("'All lines' sheet", False, "sheet not found")
        return res
    layer1 = next((s for s in (read_sheet(path, n) for n in LAYER1_SHEETS)
                   if s is not None and "Macola lines" in s), None)
    if layer1 is None:
        res.add("Layer 1 sheet", False, f"none of {LAYER1_SHEETS} found")
        return res
    packaging = read_sheet(path, PACKAGING_SHEET)  # packaging rows moved out of 'Parts compared' (2026-12-04)
    if packaging is not None and "Macola lines" in packaging and not packaging.empty:
        layer1 = pd.concat([layer1, packaging], ignore_index=True)
    inactive_sheet = read_sheet(path, INACTIVE_SHEET)

    problems = []
    for name, bom, ref_col, qty_col, unit_col in (
        ("Macola", macola, "Macola lines", "Macola qty", "Macola unit"),
        ("SAP", sap, "SAP lines", "SAP qty", "SAP unit"),
    ):
        lines = bom.lines
        listed = all_lines[all_lines["Source"] == name]
        ids = [int(x) for x in listed["Line"]]
        expected = sorted(int(x) for x in lines["line_id"])
        dupes = sorted({x for x in ids if ids.count(x) > 1})
        missing = sorted(set(expected) - set(ids))
        extra = sorted(set(ids) - set(expected))
        ok = not dupes and not missing and not extra and len(expected) == bom.raw_row_count
        res.add(f"{name}: every input line in 'All lines' once", ok,
                f"{bom.raw_row_count} input rows, {len(lines)} loaded, {len(ids)} listed"
                + _ids_note(missing=missing, duplicated=dupes, unexpected=extra))
        raw_by_id = dict(zip(lines["line_id"].astype(int), lines["part_raw"]))
        given_col = next(c for c in ("Number as given", "Part as given") if c in listed)
        wrong = [i for i, given in zip(ids, listed[given_col]) if to_text(given) != to_text(raw_by_id.get(i))]
        res.add(f"{name}: numbers as given", not wrong, f"{len(wrong)} line(s) differ" + _ids_note(lines=wrong))

        # Plan 9.6.3: only active lines are compared. A part line is an active line with
        # no ACTIVE line under it (so a group whose components all ended is compared itself).
        inactive_mask = lines["is_inactive"].astype(bool) if "is_inactive" in lines else pd.Series(False, index=lines.index)
        active = lines[~inactive_mask]
        active_parents = {int(p) for p in active["parent_line_id"] if p is not None and not pd.isna(p)}
        leaves = set(active["line_id"].astype(int)) - active_parents
        inactive_ids = set(lines.loc[inactive_mask, "line_id"].astype(int))
        # Lines under a phantom of another model on the SAP order are reported as one order-issue
        # finding per phantom instead of being compared. 'All lines' must mark whole phantom subtrees.
        other = {int(i) for i, role in zip(listed["Line"], listed.get("Role", [""] * len(listed)))
                 if to_text(role).startswith(("Other-model phantom", "Other-model group",
                                              "Variant group without selection rule"))}
        if other:
            parent = {int(r["line_id"]): (None if r["parent_line_id"] is None or pd.isna(r["parent_line_id"])
                                          else int(r["parent_line_id"])) for _, r in lines.iterrows()}
            partial = sorted(i for i, p in parent.items() if p in other and i not in other)
            res.add(f"{name}: other-model phantom lines marked as whole groups", not partial,
                    f"{len(other)} line(s) not compared (order issue)" + _ids_note(unmarked_children=partial))
            leaves -= other
        refs = [int(x) for cell in layer1[ref_col] if to_text(cell) for x in to_text(cell).split(",")]
        dupes = sorted({x for x in refs if refs.count(x) > 1})
        missing = sorted(leaves - set(refs))
        extra = sorted(set(refs) - leaves)
        res.add(f"{name}: every active part line compared once", not (dupes or missing or extra),
                f"{len(leaves)} active part lines, {len(refs)} references" +
                _ids_note(missing=missing, duplicated=dupes, unexpected=extra))
        if inactive_ids or name == "Macola":
            marked = {int(i) for i, flag in zip(listed["Line"], listed["Inactive"]) if to_text(flag)} \
                if "Inactive" in listed else set()
            on_sheet = []
            if inactive_sheet is not None and "Line" in inactive_sheet:
                sheet = inactive_sheet
                if "Source" in sheet:
                    sheet = sheet[sheet["Source"].fillna(name) == name]
                on_sheet = [int(x) for x in sheet["Line"] if to_text(x)]
            unmarked = sorted(inactive_ids - marked)
            wrong_mark = sorted(marked - inactive_ids)
            off_sheet = sorted(inactive_ids - set(on_sheet)) if inactive_sheet is not None else []
            sheet_dupes = sorted({x for x in on_sheet if on_sheet.count(x) > 1})
            res.add(f"{name}: inactive lines listed, not compared",
                    not (unmarked or wrong_mark or off_sheet or sheet_dupes),
                    f"{len(inactive_ids)} inactive lines" + (f", {len(on_sheet)} on '{INACTIVE_SHEET}'"
                                                              if inactive_sheet is not None else "")
                    + _ids_note(not_marked=unmarked, marked_but_active=wrong_mark,
                                missing_from_sheet=off_sheet, duplicated=sheet_dupes))

        qty_by_id = dict(zip(lines["line_id"].astype(int), lines["qty_extended"].astype(float)))
        bad = []
        for _, row in layer1.iterrows():
            cell, qty = to_text(row[ref_col]), row[qty_col]
            if not cell or not isinstance(qty, (int, float)) or "+" in to_text(row[unit_col]):
                continue
            total = sum(qty_by_id.get(int(x), 0.0) for x in cell.split(","))
            if name == "SAP" and to_text(row.get("Status", "")).startswith("Qty differs (explained by"):
                # SAP qty includes the groups without selection rule (not compared, named in the note);
                # their extra quantity is the Difference, so SAP qty - Difference = sum of the compared lines
                try:
                    total += float(row.get("Difference", 0) or 0)
                except (TypeError, ValueError):
                    pass
            if not _same_qty(float(qty), total, 1e-9):
                bad.append(f"{row['Part']} ({float(qty):g} vs {total:g})")
        res.add(f"{name}: Layer 1 qty = sum of its lines", not bad, f"{len(bad)} difference(s)" +
                (": " + ", ".join(bad[:10]) if bad else ""))
    return res


def _ids_note(**groups) -> str:
    bits = [f"{k} {v[:10]}{' ...' if len(v) > 10 else ''}" for k, v in groups.items() if v]
    return ("; " + "; ".join(bits)) if bits else ""


# ------------------------------------------------------------ 4. Golden snapshot

def workbook_snapshot(path) -> dict:
    """{sheet: [[cell values]]} for every sheet, JSON-ready, volatile run info masked."""
    from openpyxl import load_workbook

    wb = load_workbook(path, data_only=True)
    snap = {}
    for ws in wb.worksheets:
        rows = []
        for row in ws.iter_rows(values_only=True):
            rows.append([_json_cell(v) for v in row])
        if ws.title in ("Run info", "Summary"):
            rows = [[r[0], MASK, *r[2:]] if r and r[0] in VOLATILE_RUN_INFO else r for r in rows]
        if ws.title.endswith("(raw)") and rows:
            rows[0] = [MASK, *rows[0][1:]]  # source note: run time and file date
        snap[ws.title] = rows
    wb.close()
    return snap


def _json_cell(v):
    if isinstance(v, float):
        return round(v, 9)
    if isinstance(v, (_dt.date, _dt.datetime)):
        return v.isoformat()
    return v


def diff_snapshots(actual: dict, golden: dict, limit: int = 40) -> list[str]:
    """Cell-by-cell differences, as 'Sheet!B7: golden ... actual ...' lines."""
    from openpyxl.utils import get_column_letter

    out = []
    if list(actual) != list(golden):
        out.append(f"Sheets: golden {list(golden)}, actual {list(actual)}")
    for sheet in golden:
        if sheet not in actual:
            continue
        g, a = golden[sheet], actual[sheet]
        if len(g) != len(a):
            out.append(f"{sheet}: golden {len(g)} rows, actual {len(a)} rows")
        for r in range(max(len(g), len(a))):
            grow = g[r] if r < len(g) else []
            arow = a[r] if r < len(a) else []
            for c in range(max(len(grow), len(arow))):
                gv = grow[c] if c < len(grow) else None
                av = arow[c] if c < len(arow) else None
                if gv != av:
                    out.append(f"{sheet}!{get_column_letter(c + 1)}{r + 1}: golden {gv!r}, actual {av!r}")
                    if len(out) >= limit:
                        return out + ["(more differences not shown)"]
    return out


# ------------------------------------------------------------ output

def write_result(results: list, path) -> Path:
    """Write validation results: a Summary sheet plus one detail sheet per tool."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append(["Tool", "Check", "Result", "Detail"])
    fills = {"OK": "C6EFCE", "FAIL": "FFC7CE"}
    for res in results:
        for check, result, detail in res.checks:
            ws.append([res.title, check, result, detail])
            if result in fills:
                ws.cell(ws.max_row, 3).fill = PatternFill("solid", fgColor=fills[result])
    for i, w in enumerate([45, 45, 8, 90], start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for n, res in enumerate(results, start=1):
        if res.table is None or res.table.empty:
            continue
        sheet = wb.create_sheet(f"Detail {n}")
        sheet.append(list(res.table.columns))
        for values in res.table.itertuples(index=False):
            sheet.append([None if v == "" else (v.item() if hasattr(v, "item") else v) for v in values])
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(res.table.columns))}{sheet.max_row}"
    for sheet in wb.worksheets:
        for c in sheet[1]:
            c.font = Font(bold=True)
    wb.save(path)
    return path
