"""Family and global findings across models (jacob 2026-12-07, items k and q).

Until the exact variant -> configurable material (KMAT) link is known, models are grouped by family (rtg_no, from
the model list). The tool reads the other models' Corrections workbooks in a folder (by default the output folder,
and the folders below it), newest workbook per model, and compares Keys (a Key is the part number(s) plus the kind
of difference, the same on every model):

- a finding on two or more families: "Probable global fix";
- a finding on two or more models of this model's family: "Probable fix on the <family> master BOM".

Only this model's findings are listed, once each, with every model they appear on. Read-only: the other
workbooks are never changed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

SHEET = "Family findings"
COLUMNS = ["Scope", "Probable fix", "Models", "Families", "Severity", "Key"]
GLOBAL = "Global"
MAX_FILES = 2000
_LEAD = re.compile(r"^Fix on master BOM(?: of family \S+)?(?: \(seen on [^)]*\))?\s*")


@dataclass
class OtherRun:
    model: str
    family: str
    path: Path
    run_date: str
    keys: dict = field(default_factory=dict)  # key -> proposed correction text


@dataclass
class FamilyRow:
    scope: str
    text: str
    models: list
    families: list
    severity: str
    key: str


def _family_of(info: dict) -> str:
    from . import corrections
    fam = info.get(corrections.FAMILY_LABEL, "")
    if fam:
        return fam
    m = re.search(r"family (\S+)", info.get("SAP material type", ""))
    return m.group(1) if m else ""


def read_runs(folder, exclude_model: str = "", exclude_paths=()) -> list:
    """The newest Corrections workbook per model under folder (other models only)."""
    from . import corrections

    folder = Path(folder)
    if not folder.is_dir():
        return []
    skip = {Path(p).resolve() for p in exclude_paths}
    best: dict = {}
    for n, path in enumerate(folder.rglob("*_CORRECTIONS_*.xlsx")):
        if n >= MAX_FILES:
            break
        if path.name.startswith("~$") or path.resolve() in skip:
            continue
        try:
            sheet = corrections.read_sheet(path)
        except Exception:  # noqa: BLE001 - not a Corrections workbook we can read
            continue
        if sheet is None or "Key" not in sheet:
            continue
        info = dict(sheet.attrs.get("info", {}))
        model = info.get("Model", "")
        if not model or model.upper() == exclude_model.upper():
            continue
        run_date = info.get("Run date") or info.get("Date") or ""
        stamp = (run_date, path.stat().st_mtime)
        if model in best and best[model][0] >= stamp:
            continue
        what_col = corrections.WHAT if corrections.WHAT in sheet else corrections.OLD_WHAT
        keys = {}
        for _, r in sheet.iterrows():
            key = str(r.get("Key", "") or "").strip()
            what = str(r.get(what_col, "") or "")
            since = str(r.get(corrections.SINCE, "") or "")
            if key and not what.startswith(corrections.NO_LONGER_FOUND) and not since.startswith("Fixed since"):
                keys[key] = what
        best[model] = (stamp, OtherRun(model=model, family=_family_of(info), path=path, run_date=run_date,
                                       keys=keys))
    return [v[1] for v in best.values()]


def build(corr, model: str, family: str, others: list) -> list:
    rows = []
    for c in corr.corrections + corr.remaining + corr.no_action:
        keys = [c.key] + list(c.aliases)
        seen = [o for o in others if any(k in o.keys for k in keys)]
        if not seen:
            continue
        families = sorted({f for f in [family] + [o.family for o in seen] if f})
        same_family = [o for o in seen if family and o.family == family]
        models = sorted({model} | {o.model for o in seen})
        body = _LEAD.sub("", c.what).lstrip(":,→ ").strip()
        if len(families) >= 2:
            scope, text = GLOBAL, f"Probable global fix: {body}"
        elif same_family:
            scope, text = f"Family {family}", f"Probable fix on the {family} master BOM: {body}"
        else:
            continue  # seen on another model whose family isn't known: not grouped
        rows.append(FamilyRow(scope, text, models, families, c.severity, c.key))
    rows.sort(key=lambda r: (r.scope != GLOBAL, -len(r.models), r.key))
    return rows


def write_sheet(wb, corr) -> None:
    from openpyxl.styles import Alignment, Font

    from . import report as rp

    ws = wb.create_sheet(SHEET)
    rp._title_band(ws, "Findings this model shares with other models: across families first (probable global fix), "
                       "then within its family (probable fix on the family's master BOM).", len(COLUMNS))
    ws.cell(3, 1, corr.family_note or "").font = Font(name=rp.FONT, size=10, italic=True)
    head = 5
    for i, name in enumerate(COLUMNS, start=1):
        rp._header_cell(ws.cell(head, i, name))
    for r in corr.family_rows:
        ws.append([r.scope, r.text, ", ".join(r.models), ", ".join(r.families), r.severity, r.key])
        for cell in ws[ws.max_row]:
            cell.border = rp.BOX
            cell.alignment = Alignment(vertical="top", wrap_text=cell.column in (2, 3))
    for i, w in enumerate([14, 80, 30, 14, 10, 24], start=1):
        ws.column_dimensions[chr(64 + i)].width = w
    ws.freeze_panes = f"A{head + 1}"
    rp._apply_font(ws)
