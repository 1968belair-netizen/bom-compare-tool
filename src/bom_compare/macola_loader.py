"""Macola loader interface (Phase 2).

Takes a DataFrame shaped like the multilevel SQL explosion (STEP 6 of
macola_bom_discovery.sql) and returns the normalized line table. The laptop
session only has to run the confirmed SQL query and hand the result here.

!! PLACEHOLDERS !!
The Macola column names below come from the DRAFT discovery query and are
NOT confirmed yet. Discovery (Phase 1) runs on the work laptop. When it
reports the real names, update MACOLA_COLUMNS and set
MACOLA_COLUMNS_CONFIRMED = True. Until then every run lists a warning.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pandas as pd

from .model import finalize
from .normalize import header_key, normalize_part, normalize_unit, to_number, to_text

MACOLA_COLUMNS_CONFIRMED = False

# internal name -> column name in the query result. None = not available yet.
MACOLA_COLUMNS = {
    "level": "lvl",  # PLACEHOLDER (draft STEP 6 alias)
    "path": "path",  # PLACEHOLDER (draft STEP 6 alias, ' > ' joined)
    "parent": "parent",  # PLACEHOLDER (draft alias of bmprdstr_sql.item_no)
    "component": "component",  # PLACEHOLDER (draft alias of bmprdstr_sql.comp_item_no)
    "desc_1": "desc_1",  # PLACEHOLDER (imitmidx_sql.item_desc_1)
    "desc_2": "desc_2",  # PLACEHOLDER (imitmidx_sql.item_desc_2)
    "qty_per_parent": "qty_per_parent",  # PLACEHOLDER (bmprdstr_sql.qty_per_par)
    "qty_extended": "qty_extended",  # PLACEHOLDER (computed in STEP 6)
    "unit": "uom",  # PLACEHOLDER: real unit column unknown until discovery
    "phantom_flag": None,  # PLACEHOLDER: no confirmed phantom/kit flag yet (plan Q3)
}
REQUIRED = ["level", "component", "qty_per_parent"]

# Values of the (future) phantom flag column that mean "phantom/kit".
PHANTOM_FLAG_TRUE = {"Y", "YES", "1", "TRUE", "P", "K"}

# 'GRP' as its own token in the description, e.g. 'GRP,HSG,4HTE-15,AIR'.
GRP_PATTERN = re.compile(r"(^|[^A-Z])GRP([^A-Z]|$)")


@dataclass
class MacolaBom:
    lines: pd.DataFrame
    model: str = ""
    warnings: list = field(default_factory=list)
    raw_row_count: int = 0


def _resolve(frame: pd.DataFrame, column_map: dict) -> tuple[dict, list]:
    by_key = {header_key(c): c for c in frame.columns}
    resolved, missing = {}, []
    for internal, name in column_map.items():
        if name is None:
            continue
        col = by_key.get(header_key(name))
        if col is not None:
            resolved[internal] = col
        elif internal in REQUIRED:
            missing.append(name)
    return resolved, missing


def load_macola_frame(frame: pd.DataFrame, model: str = "", column_map: dict | None = None) -> MacolaBom:
    """Build the normalized Macola line table from a query-result DataFrame.

    Parent links come from the path column when present; otherwise from the
    level order (each line's parent is the nearest preceding line one level
    up), which also fits an indented report.
    """
    column_map = column_map or MACOLA_COLUMNS
    cols, missing = _resolve(frame, column_map)
    if missing:
        raise ValueError(f"Macola data is missing required columns: {missing}")

    result = MacolaBom(lines=pd.DataFrame(), model=model, raw_row_count=len(frame))
    if not MACOLA_COLUMNS_CONFIRMED and column_map is MACOLA_COLUMNS:
        result.warnings.append(
            "Macola column names are PLACEHOLDERS from the draft discovery query; "
            "not yet confirmed by Phase 1 discovery."
        )
    if "unit" not in cols:
        result.warnings.append("No Macola unit column found; units treated as blank.")
    if "phantom_flag" not in cols:
        result.warnings.append(
            "No Macola phantom/kit flag column; phantoms identified by 'GRP' in description only."
        )

    records = []
    for i, (_, row) in enumerate(frame.iterrows()):
        raw = to_text(row[cols["component"]])
        d1 = to_text(row[cols["desc_1"]]) if "desc_1" in cols else ""
        d2 = to_text(row[cols["desc_2"]]) if "desc_2" in cols else ""
        records.append(
            {
                "source": "Macola",
                "line_id": i + 1,
                "input_row": i + 2,
                "level": int(to_number(row[cols["level"]])),
                "part": normalize_part(raw),
                "part_raw": raw,
                "description": " ".join(x for x in (d1, d2) if x),
                "qty_per_parent": to_number(row[cols["qty_per_parent"]]),
                "qty_extended_in": to_number(row[cols["qty_extended"]]) if "qty_extended" in cols else None,
                "unit": normalize_unit(row[cols["unit"]]) if "unit" in cols else "",
                "path_in": to_text(row[cols["path"]]) if "path" in cols else "",
                "flag": to_text(row[cols["phantom_flag"]]).upper() if "phantom_flag" in cols else "",
            }
        )

    _link_parents(records, use_path="path" in cols)

    by_id = {r["line_id"]: r for r in records}
    for r in records:
        chain, cur = [], r
        qty = 1.0
        while cur is not None:
            chain.append(cur["part"])
            qty *= cur["qty_per_parent"]
            cur = by_id.get(cur["parent_line_id"]) if cur["parent_line_id"] else None
        r["path"] = " > ".join(reversed(chain))
        r["qty_extended"] = r["qty_extended_in"] if r["qty_extended_in"] is not None else qty

    child_parents = {r["parent_line_id"] for r in records if r["parent_line_id"]}
    for r in records:
        evidence = []
        if r["flag"] in PHANTOM_FLAG_TRUE:
            evidence.append("Macola phantom/kit flag")
        if GRP_PATTERN.search(r["description"].upper()):
            evidence.append("'GRP' in description")
        r["is_phantom"] = bool(evidence)
        if r["line_id"] in child_parents and not evidence:
            evidence.append("has components (subassembly)")
        r["phantom_evidence"] = "; ".join(evidence)

    result.lines = finalize(pd.DataFrame(records))
    return result


def _link_parents(records: list, use_path: bool) -> None:
    if use_path and all(r["path_in"] for r in records):
        first_by_path = {}
        for r in records:
            key = _path_key(r["path_in"])
            first_by_path.setdefault(key, r["line_id"])
        for r in records:
            parts = _path_key(r["path_in"])
            r["parent_line_id"] = first_by_path.get(parts[:-1]) if len(parts) > 1 else None
        return
    stack: dict[int, int] = {}
    for r in records:
        lvl = r["level"]
        r["parent_line_id"] = stack.get(lvl - 1) if lvl > 1 else None
        stack[lvl] = r["line_id"]
        for deeper in [k for k in stack if k > lvl]:
            del stack[deeper]


def _path_key(path: str) -> tuple:
    return tuple(normalize_part(p) for p in path.split(">"))
