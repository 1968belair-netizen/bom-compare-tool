"""Macola model -> SAP material cross-reference (jacob 2026-12-07, item a).

The list is an Excel file kept in local\\ (never in the repository), e.g. "January 2027 SFs as of 120126 upd
SAP.xlsx". Nothing about it is hard-coded; every name below is a default a setting can change:

    [model_list]                     (config.local.ini, optional)
    file = local\\my list.xlsx        path; relative paths are read from the config file's folder
    sheet = Tabelle1                 Macola model -> SAP material sheet
    schedule_sheet = Sheet1          production schedule with the family (rtg_no)

Without a `file` setting the newest .xlsx in a `local` folder (next to the exe, or the repository folder) that
has the model sheet is used. The command line takes `--model-list FILE`.

Model sheet (Tabelle1): 'Old material no.' = the Macola model, 'Material' = SAP material, 'MTyp' = material
type (ZMAV = configured variant). Schedule sheet (Sheet1): 'item_no' = Macola model, 'ZMAV 6010' = SAP material
(#N/A = none yet), 'rtg_no' = family (CE4, CKHE4, BE5 ...).

This is a migration list, so it is not trusted: it only fills in the SAP material when the user gave none, and
Run info says where the value came from.
"""

from __future__ import annotations

import configparser
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .normalize import header_key, normalize_part, to_text

DEFAULT_SHEET = "Tabelle1"
DEFAULT_SCHEDULE_SHEET = "Sheet1"
SECTION = "model_list"
TYPE_NAMES = {"ZMAV": "ZMAV variant", "KMAT": "KMAT configurable material"}

MODEL_HEADERS = ("old material no.", "old material number", "macola model", "item_no")
MATERIAL_HEADERS = ("material", "sap material", "zmav 6010")
TYPE_HEADERS = ("mtyp", "material type")
DESC_HEADERS = ("material description", "description")
FAMILY_HEADERS = ("rtg_no", "family")


@dataclass
class Entry:
    model: str
    material: str = ""  # SAP material without leading zeros ("" = none yet, e.g. #N/A)
    material_type: str = ""  # ZMAV ...
    description: str = ""
    family: str = ""  # rtg_no from the schedule

    @property
    def type_text(self) -> str:
        return TYPE_NAMES.get(self.material_type.upper(), self.material_type)


@dataclass
class ModelList:
    path: Path | None = None
    entries: dict = field(default_factory=dict)  # model key -> Entry
    by_material: dict = field(default_factory=dict)  # material -> Entry
    problems: list = field(default_factory=list)

    def find(self, model: str) -> Entry | None:
        return self.entries.get(model_key(model)) if model else None

    def find_material(self, material: str) -> Entry | None:
        return self.by_material.get(normalize_part(material, strip_leading_zeros=True)) if material else None


def model_key(model: str) -> str:
    return str(model or "").strip().upper()


def _material(value) -> str:
    text = to_text(value)
    if not text or text.upper() in ("#N/A", "N/A", "NA", "#NV"):
        return ""
    return normalize_part(text, strip_leading_zeros=True)


def _col(header: list, names: tuple, skip: set = frozenset()) -> int | None:
    keys = [header_key(h) for h in header]
    for name in names:
        k = header_key(name)
        for i, h in enumerate(keys):
            if h == k and i not in skip:
                return i
    return None


# ---------------------------------------------------------------- settings

def _places() -> list[Path]:
    places = []
    if getattr(sys, "frozen", False):
        places.append(Path(sys.executable).parent)
    places.append(Path(__file__).resolve().parents[2])
    return places


def settings(config_path: Path | None = None) -> dict:
    """The [model_list] section of config.local.ini (optional)."""
    out = {"sheet": DEFAULT_SHEET, "schedule_sheet": DEFAULT_SCHEDULE_SHEET}
    found = config_path
    if found is None:
        for p in _places():
            if (p / "config.local.ini").is_file():
                found = p / "config.local.ini"
                break
    if found is None or not Path(found).is_file():
        return out
    parser = configparser.ConfigParser()
    try:
        parser.read(found, encoding="utf-8")
    except configparser.Error:
        return out
    if SECTION in parser:
        for k, v in parser[SECTION].items():
            if v.strip():
                out[k] = v.strip()
        if out.get("file") and not Path(out["file"]).is_absolute():
            out["file"] = str(Path(found).parent / out["file"])
    return out


def _has_sheet(path: Path, sheet: str) -> bool:
    from openpyxl import load_workbook
    try:
        wb = load_workbook(path, read_only=True)
    except Exception:  # noqa: BLE001 - not a readable workbook
        return False
    try:
        return sheet in wb.sheetnames
    finally:
        wb.close()


def find_file(given=None, cfg: dict | None = None) -> Path | None:
    """The model list to read: given, else the setting, else the newest .xlsx in local\\ with the model sheet."""
    cfg = cfg or settings()
    if given:
        return Path(given)
    if cfg.get("file"):
        return Path(cfg["file"])
    for place in _places():
        folder = place / "local"
        if not folder.is_dir():
            continue
        files = sorted((f for f in folder.glob("*.xlsx") if not f.name.startswith("~$")),
                       key=lambda f: f.stat().st_mtime, reverse=True)
        for f in files:
            if _has_sheet(f, cfg.get("sheet", DEFAULT_SHEET)):
                return f
    return None


# ---------------------------------------------------------------- reading

def read(path, sheet: str = DEFAULT_SHEET, schedule_sheet: str = DEFAULT_SCHEDULE_SHEET) -> ModelList:
    from openpyxl import load_workbook

    path = Path(path)
    out = ModelList(path=path)
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet not in wb.sheetnames:
            raise ValueError(f"{path.name} has no sheet '{sheet}' (the Macola model -> SAP material list).")
        rows = [list(r) for r in wb[sheet].iter_rows(values_only=True)]
        sched = [list(r) for r in wb[schedule_sheet].iter_rows(values_only=True)] \
            if schedule_sheet in wb.sheetnames else []
    finally:
        wb.close()
    if not rows:
        return out
    header = [to_text(h) for h in rows[0]]
    i_model, i_mat = _col(header, MODEL_HEADERS), None
    i_mat = _col(header, MATERIAL_HEADERS, skip={i_model} if i_model is not None else set())
    i_type, i_desc = _col(header, TYPE_HEADERS), _col(header, DESC_HEADERS)
    if i_model is None or i_mat is None:
        raise ValueError(f"Sheet '{sheet}' of {path.name} needs the columns 'Old material no.' and 'Material'.")
    for r in rows[1:]:
        cell = lambda i: to_text(r[i]) if i is not None and i < len(r) else ""  # noqa: E731
        model = cell(i_model)
        if not model:
            continue
        e = Entry(model=model, material=_material(r[i_mat] if i_mat < len(r) else ""),
                  material_type=cell(i_type), description=cell(i_desc))
        key = model_key(model)
        if key in out.entries and out.entries[key].material != e.material:
            out.problems.append(f"{model} is listed twice with different SAP materials "
                                f"({out.entries[key].material}, {e.material}); the first is used.")
            continue
        out.entries.setdefault(key, e)
        if e.material:
            out.by_material.setdefault(e.material, e)
    if sched:
        h = [to_text(x) for x in sched[0]]
        s_model, s_fam = _col(h, ("item_no",) + MODEL_HEADERS), _col(h, FAMILY_HEADERS)
        s_mat = _col(h, ("zmav 6010",) + MATERIAL_HEADERS, skip={s_model} if s_model is not None else set())
        if s_model is not None and s_fam is not None:
            for r in sched[1:]:
                model = to_text(r[s_model]) if s_model < len(r) else ""
                fam = to_text(r[s_fam]) if s_fam < len(r) else ""
                if not model:
                    continue
                e = out.entries.get(model_key(model))
                if e is None:
                    mat = _material(r[s_mat]) if s_mat is not None and s_mat < len(r) else ""
                    e = out.entries.setdefault(model_key(model), Entry(model=model, material=mat))
                    if mat:
                        out.by_material.setdefault(mat, e)
                if fam and not e.family:
                    e.family = fam
    return out


def load(given=None, config_path: Path | None = None) -> ModelList | None:
    """The model list, or None when there is none. Raises ValueError when a file exists but can't be read."""
    cfg = settings(config_path)
    path = find_file(given, cfg)
    if path is None:
        return None
    if not path.is_file():
        raise ValueError(f"Model list not found: {path}")
    return read(path, cfg.get("sheet", DEFAULT_SHEET), cfg.get("schedule_sheet", DEFAULT_SCHEDULE_SHEET))
