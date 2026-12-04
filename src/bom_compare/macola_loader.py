"""Macola loader (Phase 2): SQL explosion result -> normalized line table.

Input: a DataFrame shaped like `sql/macola_bom_explosion.sql` (live, through
`macola_sql.load_model`) or the same result saved as .csv/.xlsx.

Rules from Phase 1 discovery (plan section 9.6, docs/macola_discovery_summary.md):
1. Item numbers are matched on `normalize.match_key` (dashes and, for all-digit
   numbers, leading zeros removed). The number as Macola stores it is kept in
   `part_original` and shown on every sheet.
2. Phantom evidence: rule (pur_or_mfg = M + stocked_fg = N + has components)
   and 'GRP' in the description are two independent signals; when they
   disagree the line is flagged (`phantom_signals`).
3. Active lines: activity_fg = 'A' and in date on the as-of date, on every
   level of the path. The tool checks this itself and compares with the
   query's `active_path`; inactive lines are kept and marked, never dropped.
4. Quantities: the loader reads qty per parent and computes the extended
   quantity itself. The query's `qty_extended` is only used as a cross-check.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field

import pandas as pd

from .model import (
    LINE_COLUMNS,
    SIGNALS_BOTH,
    SIGNALS_GRP_ONLY,
    SIGNALS_RULE_ONLY,
    count_active_same_component,
    finalize,
)
from .normalize import header_key, match_key, normalize_unit, original_number, to_number, to_text

MACOLA_COLUMNS_CONFIRMED = True  # Phase 1 discovery, 2026-12-03 (plan 9.6)

# internal name -> column alias in sql/macola_bom_explosion.sql. None = not used.
MACOLA_COLUMNS = {
    "level": "lvl",
    "sort_key": "sort_key",
    "path": "path",
    "parent": "parent",
    "seq_no": "seq_no",
    "component": "component",  # bmprdstr_sql.comp_item_no, trimmed, WITH dashes
    "desc_1": "desc_1",
    "desc_2": "desc_2",
    "qty_per_parent": "qty_per_parent",  # bmprdstr_sql.qty_per_par
    "qty_extended": "qty_extended",  # cross-check only; the loader computes its own
    "line_uom": "line_uom",  # bmprdstr_sql.mfg_uom: the unit the printed report shows (laptop, 137/137)
    "item_uom": "item_uom",  # imitmidx_sql.uom (fallback when the line unit is blank)
    "activity_fg": "activity_fg",  # A active / O obsolete
    "effectivity_dt": "effectivity_dt",
    "obsolete_dt": "obsolete_dt",
    "active_path": "active_path",  # cross-check only
    "active_same_component": "active_same_component",  # cross-check only
    "as_of": "as_of",
    "prod_cat": "prod_cat",
    "pur_or_mfg": "pur_or_mfg",
    "stocked_fg": "stocked_fg",
    "has_children": "has_children",  # item has a BOM in Macola (any lines)
    "missing_item_master": "missing_item_master",
}
REQUIRED = ["level", "component", "qty_per_parent"]

ACTIVE_FLAG = "A"
MANUFACTURED = "M"
PURCHASED = "P"
NOT_STOCKED = "N"
GROUP_PROD_CAT = "099"

# 'GRP' as its own token in the description, e.g. 'GRP,HSG,4HTE-15,AIR'.
GRP_PATTERN = re.compile(r"(^|[^A-Z])GRP([^A-Z]|$)")


@dataclass
class MacolaBom:
    lines: pd.DataFrame
    model: str = ""
    warnings: list = field(default_factory=list)
    raw_row_count: int = 0
    as_of: _dt.date | None = None
    raw_frame: pd.DataFrame | None = None  # the query result exactly as received ('Macola export (raw)')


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


def to_date(value) -> _dt.date | None:
    """Parse a Macola date cell (datetime, date, or text); None when empty."""
    if value is None or to_text(value) == "":
        return None
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    ts = pd.to_datetime(to_text(value), errors="coerce")
    return None if pd.isna(ts) else ts.date()


def _flag(value) -> bool:
    text = to_text(value).upper()
    return text in {"1", "Y", "YES", "TRUE"}


def load_macola_frame(
    frame: pd.DataFrame,
    model: str = "",
    as_of: _dt.date | str | None = None,
    column_map: dict | None = None,
) -> MacolaBom:
    """Build the normalized Macola line table from the explosion query result.

    as_of: the date lines are judged active on. Default: the query's own as_of
    column when present, otherwise today.
    """
    column_map = column_map or MACOLA_COLUMNS
    cols, missing = _resolve(frame, column_map)
    if missing:
        raise ValueError(f"Macola data is missing required columns: {missing}")

    query_as_of = to_date(frame[cols["as_of"]].iloc[0]) if "as_of" in cols and len(frame) else None
    as_of = to_date(as_of) if as_of is not None else (query_as_of or _dt.date.today())
    result = MacolaBom(lines=pd.DataFrame(), model=model, raw_row_count=len(frame), as_of=as_of, raw_frame=frame)
    w = result.warnings
    if "line_uom" not in cols and "item_uom" not in cols:
        w.append("No Macola unit column found; units treated as blank.")
    has_rule_cols = "pur_or_mfg" in cols and "stocked_fg" in cols
    if not has_rule_cols:
        w.append("No pur_or_mfg / stocked_fg columns: the phantom rule (9.6.2) can't be checked; "
                 "groups found by 'GRP' in the description only.")
    has_dates = "effectivity_dt" in cols or "obsolete_dt" in cols
    if "activity_fg" not in cols and not has_dates:
        w.append("No activity_fg / date columns: every Macola line treated as active.")

    def get(row, name, conv=to_text, default=""):
        return conv(row[cols[name]]) if name in cols else default

    records = []
    for i, (_, row) in enumerate(frame.iterrows()):
        raw = row[cols["component"]]
        d1, d2 = get(row, "desc_1"), get(row, "desc_2")
        line_unit = normalize_unit(get(row, "line_uom"))
        item_unit = normalize_unit(get(row, "item_uom"))
        seq = get(row, "seq_no")
        records.append({
            "source": "Macola",
            "line_id": i + 1,
            "input_row": i + 2,
            "level": int(to_number(row[cols["level"]])),
            "part": match_key(raw),
            "part_raw": raw,
            "part_original": original_number(raw),
            "description": " ".join(x for x in (d1, d2) if x),
            "qty_per_parent": to_number(row[cols["qty_per_parent"]]),
            "qty_extended_in": to_number(row[cols["qty_extended"]]) if "qty_extended" in cols else None,
            "unit": line_unit or item_unit,
            "item_unit": item_unit,
            "unit_differs": bool(line_unit and item_unit and line_unit != item_unit),
            "sort_key_in": get(row, "sort_key"),
            "path_in": get(row, "path"),
            "seq_no": int(to_number(seq)) if seq else None,
            "activity_fg": get(row, "activity_fg").upper() if "activity_fg" in cols else ACTIVE_FLAG,
            "start_date": get(row, "effectivity_dt", to_date, None),
            "end_date": get(row, "obsolete_dt", to_date, None),
            "active_path_in": get(row, "active_path") if "active_path" in cols else "",
            "same_in": get(row, "active_same_component") if "active_same_component" in cols else "",
            "prod_cat": get(row, "prod_cat"),
            "pur_or_mfg": get(row, "pur_or_mfg").upper(),
            "stocked_fg": get(row, "stocked_fg").upper(),
            "item_has_bom": _flag(row[cols["has_children"]]) if "has_children" in cols else False,
            "missing_item_master": _flag(row[cols["missing_item_master"]]) if "missing_item_master" in cols else False,
        })

    if not records:
        result.lines = pd.DataFrame(columns=LINE_COLUMNS)
        return result
    _link_parents(records)
    by_id = {r["line_id"]: r for r in records}
    _paths_and_quantities(records, by_id)
    _activity(records, by_id, as_of)
    _phantom_evidence(records, has_rule_cols)

    lines = pd.DataFrame(records)
    lines["active_same_component"] = count_active_same_component(
        lines.assign(parent_line_id=lines["parent_line_id"].astype("object"))
    )
    _cross_checks(records, lines, w, as_of, query_as_of)
    result.lines = finalize(lines)
    return result


# ---------------------------------------------------------------- structure

def _link_parents(records: list) -> None:
    """Parent = nearest line one level up, by sort_key when given, else by level order.

    sort_key (seq numbers joined with '.') is unique per line even when the
    same component appears twice under one parent; the path is not, so the
    path is only used to report, never to link.
    """
    if records and all(r["sort_key_in"] for r in records):
        by_key = {}
        for r in records:
            by_key.setdefault(r["sort_key_in"], r["line_id"])
        for r in records:
            key = r["sort_key_in"]
            r["parent_line_id"] = by_key.get(key.rsplit(".", 1)[0]) if "." in key else None
        if all(r["parent_line_id"] is not None or r["level"] == 1 for r in records):
            return
    stack: dict[int, int] = {}
    for r in records:
        lvl = r["level"]
        r["parent_line_id"] = stack.get(lvl - 1) if lvl > 1 else None
        stack[lvl] = r["line_id"]
        for deeper in [k for k in stack if k > lvl]:
            del stack[deeper]


def _chain(r: dict, by_id: dict) -> list:
    chain, cur = [], r
    while cur is not None:
        chain.append(cur)
        cur = by_id.get(cur["parent_line_id"]) if cur["parent_line_id"] else None
    return list(reversed(chain))


def _paths_and_quantities(records: list, by_id: dict) -> None:
    """path (match keys from level 1 down) and qty_extended = product of qty per parent."""
    for r in records:
        chain = _chain(r, by_id)
        r["path"] = " > ".join(c["part"] for c in chain)
        qty = 1.0
        for c in chain:
            qty *= c["qty_per_parent"]
        r["qty_extended"] = qty


# ---------------------------------------------------------------- activity (9.6.3, 9.6.4)

def _own_reason(r: dict, as_of: _dt.date) -> str:
    """Why this line itself is inactive on as_of ('' if active)."""
    if r["activity_fg"] != ACTIVE_FLAG:
        return f"obsolete (activity_fg {r['activity_fg'] or 'blank'})"
    if r["start_date"] and r["start_date"] > as_of:
        return f"not yet effective (starts {r['start_date']:%Y-%m-%d})"
    if r["end_date"] and r["end_date"] <= as_of:
        return f"ended {r['end_date']:%Y-%m-%d} (obsolete_dt)"
    return ""


def _activity(records: list, by_id: dict, as_of: _dt.date) -> None:
    for r in records:  # parents come before children in the explosion order
        own = _own_reason(r, as_of)
        parent = by_id.get(r["parent_line_id"]) if r["parent_line_id"] else None
        if own:
            r["inactive_reason"] = own
        elif parent is not None and parent.get("is_inactive"):
            r["inactive_reason"] = f"under inactive parent {parent['part_original']}"
        else:
            r["inactive_reason"] = ""
        r["is_inactive"] = bool(r["inactive_reason"])


# ---------------------------------------------------------------- phantom evidence (9.6.2)

def _phantom_evidence(records: list, has_rule_cols: bool) -> None:
    child_parents = {r["parent_line_id"] for r in records if r["parent_line_id"]}
    for r in records:
        has_components = r["line_id"] in child_parents or r["item_has_bom"]
        rule = has_rule_cols and has_components and r["pur_or_mfg"] == MANUFACTURED \
            and r["stocked_fg"] == NOT_STOCKED
        grp = bool(GRP_PATTERN.search(r["description"].upper()))
        evidence = []
        if rule:
            evidence.append("rule: manufactured, not stocked, has components")
        if grp:
            evidence.append("'GRP' in description")
        if r["prod_cat"] == GROUP_PROD_CAT:
            evidence.append(f"prod_cat {GROUP_PROD_CAT}")
        if has_components and not rule:
            if r["pur_or_mfg"] == PURCHASED:
                evidence.append("purchased item with a BOM")
            elif r["pur_or_mfg"] == MANUFACTURED:
                evidence.append("manufactured, stocked, has components (subassembly or kit)")
            else:
                evidence.append("has components (subassembly)")
        r["phantom_signals"] = (
            SIGNALS_BOTH if rule and grp else SIGNALS_RULE_ONLY if rule else SIGNALS_GRP_ONLY if grp else ""
        )
        r["is_phantom"] = rule or grp
        r["phantom_evidence"] = "; ".join(evidence)


# ---------------------------------------------------------------- cross-checks against the query

def _cross_checks(records, lines, warnings, as_of, query_as_of) -> None:
    n = sum(r["qty_extended_in"] is not None and abs(r["qty_extended_in"] - r["qty_extended"]) > 1e-6
            for r in records)
    if n:
        warnings.append(f"{n} Macola line(s): the query's qty_extended differs from qty per parent "
                        "multiplied through the parents; the tool's own value is used.")
    if query_as_of and query_as_of != as_of:
        warnings.append(f"Macola query ran for as-of {query_as_of}; lines re-judged for as-of {as_of}.")
    else:
        given = [(r, to_text(r["active_path_in"])) for r in records if to_text(r["active_path_in"]) != ""]
        n = sum((int(to_number(v)) == 1) == r["is_inactive"] for r, v in given)
        if n:
            warnings.append(f"{n} Macola line(s): the query's active_path differs from the tool's own "
                            "activity check; the tool's value is used.")
        same = [(int(to_number(r["same_in"])), int(c)) for r, c in zip(records, lines["active_same_component"])
                if to_text(r["same_in"]) != ""]
        n = sum(a != b for a, b in same)
        if n:
            warnings.append(f"{n} Macola line(s): the query's active_same_component differs from the "
                            "tool's own count; the tool's value is used.")
    n = sum(r["unit_differs"] for r in records)
    if n:
        warnings.append(f"{n} Macola line(s): BOM line unit differs from the item master unit; "
                        "the line unit is compared (see Anomalies).")
    n = sum(r["missing_item_master"] for r in records)
    if n:
        warnings.append(f"{n} Macola line(s) have no item master record.")
