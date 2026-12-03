"""User-edited sheets read back from a previous report (plan sections 4 and 5).

Two sheets, both written into every report and read back on the next run:

Cross-reference   Macola part | SAP part | Confirmed | Source | Note
    The tool adds new proposals and suggestions with Confirmed blank. A person
    types Y in Confirmed to accept a row; only confirmed rows are used as
    matches. Unconfirmed rows are carried forward so nothing typed is lost.

Overrides         Source | Part | Phantom | Note | Compare old part
    Phantom = Yes / No overrides the phantom evidence for that part on that
    side (Macola or SAP). Compare old part = Y (Macola rows): a part replaced by
    another part on the same BOM (by its description) is still compared
    (findings.py). Phantom may be blank on such a row. Blank rows are ignored.

The untrusted migration mapping file is read with read_mapping(); its rows are
claims only (matching.py decides what they are worth).

Problems in a sheet (bad values, missing columns) never stop a run: they are
collected in Overrides.problems for the report.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .normalize import header_key, normalize_part, to_text

CROSSREF_SHEET = "Cross-reference"
OVERRIDES_SHEET = "Overrides"

CROSSREF_COLUMNS = ["Macola part", "SAP part", "Confirmed", "Source", "Note"]
OVERRIDE_COLUMNS = ["Source", "Part", "Phantom", "Note", "Compare old part"]

_YES = {"Y", "YES", "X", "TRUE", "1", "JA"}
_NO = {"N", "NO", "FALSE", "0", "NEIN"}


@dataclass
class Overrides:
    crossref: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=CROSSREF_COLUMNS))
    phantom: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=OVERRIDE_COLUMNS))
    problems: list = field(default_factory=list)

    def confirmed_crossref(self) -> list:
        """(Macola part, SAP part) pairs a person confirmed."""
        c = self.crossref
        if c.empty:
            return []
        ok = c[c["Confirmed"].map(lambda v: to_text(v).upper() in _YES).astype(bool)]
        return [(m, s) for m, s in zip(ok["Macola part"], ok["SAP part"]) if m and s]

    def frames(self) -> dict:
        """Sheet name -> frame, for the report writer."""
        return {CROSSREF_SHEET: self.crossref[CROSSREF_COLUMNS],
                OVERRIDES_SHEET: self.phantom[OVERRIDE_COLUMNS]}


def read_previous(path) -> Overrides:
    """Read Cross-reference and Overrides sheets from a previous report.

    A missing file or sheet gives empty sheets plus a note in problems.
    """
    ov = Overrides()
    path = Path(path)
    try:
        from .sheets import read_report_sheets  # title rows above the header in current reports
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True)
        names = list(wb.sheetnames)
        wb.close()
        sheets = read_report_sheets(path, names, as_text=True)
    except Exception as exc:  # unreadable / not Excel: report, don't crash
        ov.problems.append(f"Could not read previous report {path.name}: {exc}")
        return ov
    sheets = {header_key(k): v for k, v in sheets.items()}
    if header_key(CROSSREF_SHEET) in sheets:
        ov.crossref = _read_crossref(sheets[header_key(CROSSREF_SHEET)], ov.problems)
    else:
        ov.problems.append(f"No '{CROSSREF_SHEET}' sheet in {path.name}.")
    if header_key(OVERRIDES_SHEET) in sheets:
        ov.phantom = _read_phantom(sheets[header_key(OVERRIDES_SHEET)], ov.problems)
    else:
        ov.problems.append(f"No '{OVERRIDES_SHEET}' sheet in {path.name}.")
    return ov


def write_overrides(path, ov: Overrides) -> Path:
    """Write just the two sheets (a template, and used by the round-trip test)."""
    path = Path(path)
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        for name, frame in ov.frames().items():
            frame.to_excel(xw, sheet_name=name, index=False)
    return path


def _columns(frame: pd.DataFrame, wanted: list, sheet: str, problems: list, required: int):
    cols = {header_key(c): c for c in frame.columns}
    missing = [c for c in wanted[:required] if header_key(c) not in cols]
    if missing:
        problems.append(f"'{sheet}' sheet is missing columns {missing}; sheet ignored.")
        return None
    out = pd.DataFrame({c: frame[cols[header_key(c)]] if header_key(c) in cols else "" for c in wanted})
    return out.map(to_text) if hasattr(out, "map") else out.applymap(to_text)


def _read_crossref(frame, problems) -> pd.DataFrame:
    c = _columns(frame, CROSSREF_COLUMNS, CROSSREF_SHEET, problems, required=3)
    if c is None:
        return Overrides().crossref
    c = c[(c["Macola part"] != "") | (c["SAP part"] != "")].copy()
    for i, r in c.iterrows():
        conf = r["Confirmed"].upper()
        if conf and conf not in _YES | _NO:
            problems.append(f"Cross-reference row {i + 2}: Confirmed '{r['Confirmed']}' is not Y or N; "
                            "row not used.")
            c.at[i, "Confirmed"] = ""
        if conf in _YES and (not r["Macola part"] or not r["SAP part"]):
            problems.append(f"Cross-reference row {i + 2}: confirmed but a part number is blank; row not used.")
            c.at[i, "Confirmed"] = ""
    dup = c[c["Confirmed"].str.upper().isin(_YES).astype(bool)] if not c.empty else c
    for col in ("Macola part", "SAP part"):
        keys = dup[col].map(lambda v: normalize_part(v, strip_dashes=True))
        for k in sorted(set(keys[keys.duplicated()])):
            problems.append(f"Cross-reference: {col} {k} is confirmed on more than one row; first row wins.")
    return c.reset_index(drop=True)


def _read_phantom(frame, problems) -> pd.DataFrame:
    p = _columns(frame, OVERRIDE_COLUMNS, OVERRIDES_SHEET, problems, required=3)
    if p is None:
        return Overrides().phantom
    p = p[p["Part"] != ""].copy()
    keep = []
    for i, r in p.iterrows():
        src = r["Source"].strip().upper()
        val = r["Phantom"].strip().upper()
        compare = r["Compare old part"].strip().upper()
        if src not in ("MACOLA", "SAP"):
            problems.append(f"Overrides row {i + 2}: Source '{r['Source']}' must be Macola or SAP; row not used.")
        elif not val and compare in _YES:
            p.at[i, "Source"] = "Macola" if src == "MACOLA" else "SAP"
            p.at[i, "Compare old part"] = "Y"
            keep.append(i)
        elif val not in _YES | _NO:
            problems.append(f"Overrides row {i + 2}: Phantom '{r['Phantom']}' must be Yes or No; row not used.")
        else:
            p.at[i, "Source"] = "Macola" if src == "MACOLA" else "SAP"
            p.at[i, "Phantom"] = "Yes" if val in _YES else "No"
            keep.append(i)
    return p.loc[keep].reset_index(drop=True)


def apply_phantom_overrides(lines: pd.DataFrame, ov: Overrides) -> pd.DataFrame:
    """Copy of lines with is_phantom set from the Overrides sheet (evidence noted)."""
    lines = lines.copy()
    if ov.phantom.empty or lines.empty:
        return lines
    source = str(lines["source"].iloc[0])
    rules = {}
    for r in ov.phantom.itertuples(index=False):
        if r.Source == source and r.Phantom in ("Yes", "No"):
            rules[normalize_part(r.Part, strip_dashes=True, strip_leading_zeros=(source == "SAP"))] = r.Phantom == "Yes"
    for i, r in lines.iterrows():
        key = normalize_part(r["part"], strip_dashes=True, strip_leading_zeros=(source == "SAP"))
        if key in rules:
            lines.at[i, "is_phantom"] = rules[key]
            ev = f"User override: phantom {'yes' if rules[key] else 'no'}"
            lines.at[i, "phantom_evidence"] = f"{r['phantom_evidence']}; {ev}" if r["phantom_evidence"] else ev
    return lines


def crossref_for_report(ov: Overrides, part_matches: pd.DataFrame) -> pd.DataFrame:
    """Previous Cross-reference rows plus new proposals/suggestions to confirm.

    Existing rows are kept as typed. New rows (Confirmed blank) are added for
    each 'Proposed – confirm' and 'Suggested – confirm' part match not already listed.
    """
    rows = ov.crossref[CROSSREF_COLUMNS].copy()
    seen = {(normalize_part(m, strip_dashes=True), normalize_part(s, strip_dashes=True, strip_leading_zeros=True))
            for m, s in zip(rows["Macola part"], rows["SAP part"])}
    new = []
    todo = part_matches[part_matches["Status"].str.endswith("confirm")]
    for r in todo.itertuples(index=False):
        mraw, sraw = r[6], r[7]  # numbers as given
        key = (normalize_part(mraw, strip_dashes=True), normalize_part(sraw, strip_dashes=True, strip_leading_zeros=True))
        if key in seen:
            continue
        seen.add(key)
        new.append({"Macola part": mraw, "SAP part": sraw, "Confirmed": "",
                    "Source": f"{r.Method} ({r.Confidence})", "Note": r.Detail})
    if new:
        rows = pd.concat([rows, pd.DataFrame(new, columns=CROSSREF_COLUMNS)], ignore_index=True)
    return rows


def read_mapping(path) -> tuple:
    """Migration mapping file (csv or xlsx) -> (frame [Macola part, SAP part], problems).

    Columns are found by header: one containing 'macola' (or 'old'/'legacy'),
    one containing 'sap' (or 'new'/'material'). Otherwise the first two columns
    are used and that is noted in problems.
    """
    path = Path(path)
    problems: list = []
    if path.suffix.lower() == ".csv":
        frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    else:
        frame = pd.read_excel(path, dtype=str).fillna("")
    keys = [header_key(c) for c in frame.columns]

    def pick(words):
        return next((frame.columns[i] for i, k in enumerate(keys) if any(w in k for w in words)), None)

    mcol, scol = pick(["macola", "old", "legacy"]), pick(["sap", "new", "material"])
    if mcol is None or scol is None or mcol == scol:
        if len(frame.columns) < 2:
            return pd.DataFrame(columns=["Macola part", "SAP part"]), [f"{path.name}: needs two columns."]
        mcol, scol = frame.columns[0], frame.columns[1]
        problems.append(f"{path.name}: Macola/SAP columns not recognised; used '{mcol}' and '{scol}'.")
    out = pd.DataFrame({"Macola part": frame[mcol].map(to_text), "SAP part": frame[scol].map(to_text)})
    return out[(out["Macola part"] != "") & (out["SAP part"] != "")].reset_index(drop=True), problems
