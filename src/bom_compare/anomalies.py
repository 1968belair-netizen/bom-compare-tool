"""Anomaly checks (plan section 4).

Each check returns dicts: source, type, part, line_id, detail.
"""

from __future__ import annotations

import re

import pandas as pd

from .model import SIGNALS_DISAGREE, match_key_collisions

ANOMALY_COLUMNS = ["Source", "Type", "Part", "Description", "Line", "Detail"]


def find_anomalies(lines: pd.DataFrame, other_model_ids=()) -> list[dict]:
    """other_model_ids: SAP line ids under other-model phantoms (order issue), left out of the
    'Same group type repeated' count."""
    out: list[dict] = []
    out += empty_phantoms(lines)
    out += zero_qty(lines)
    out += inactive(lines)
    # 'REPLACED BY' descriptions: findings.py ("Obsolete by description only", with the replacement)
    out += duplicate_lines(lines)
    out += phantom_signals_disagree(lines)
    out += repeated_group_types(lines, other_model_ids)
    out += mixed_units(lines)
    out += line_unit_differs(lines)
    out += key_collisions(lines)
    return out


def _a(row, kind: str, detail: str) -> dict:
    return {
        "source": row["source"],
        "type": kind,
        "part": row["part"],
        "description": row["description"],
        "line_id": int(row["line_id"]),
        "detail": detail,
    }


def empty_phantoms(lines: pd.DataFrame) -> list[dict]:
    rows = lines[lines["is_phantom"] & ~lines["has_children"]]
    return [_a(r, "Phantom with no components", f"path {r['path']}") for _, r in rows.iterrows()]


def _active(lines: pd.DataFrame) -> pd.DataFrame:
    """Lines not inactive in Macola: inactive lines are listed on their own, not flagged again
    (laptop rerun 2026-12-03: Quantity 0 etc. fired on inactive lines)."""
    if "is_inactive" not in lines.columns:
        return lines
    return lines[~lines["is_inactive"].fillna(False).astype(bool)]


def zero_qty(lines: pd.DataFrame) -> list[dict]:
    lines = _active(lines)
    rows = lines[lines["qty_per_parent"] == 0]
    return [_a(r, "Quantity 0", f"path {r['path']}") for _, r in rows.iterrows()]


def inactive(lines: pd.DataFrame) -> list[dict]:
    """One entry per line that is inactive for its own reason.

    Lines that are only inactive because their parent is are not repeated
    here; they are on the line table / "Inactive in Macola" sheet with that reason.
    """
    rows = lines[lines["is_inactive"] & ~lines["inactive_reason"].str.startswith("under inactive parent")]
    return [_a(r, "Obsolete / inactive line (kept)", f"{r['inactive_reason'] or 'inactive'}; path {r['path']}")
            for _, r in rows.iterrows()]


def replaced_by(lines: pd.DataFrame) -> list[dict]:
    rows = lines[lines["description"].str.upper().str.contains("REPLACED BY", regex=False)]
    return [_a(r, "'REPLACED BY' item", r["description"]) for _, r in rows.iterrows()]


OVERLAPPING_DATES = "Same component active twice (overlapping dates)"
DUPLICATE_LINE = "Duplicate line in one group"


def duplicate_lines(lines: pd.DataFrame) -> list[dict]:
    """The same part on more than one ACTIVE line under one parent (plan 9.6.4).

    Uses active_same_component. With Macola start dates this is the
    overlapping-effective-dates anomaly; without dates (SAP) a plain duplicate.
    One entry per parent and part.
    """
    out = []
    dup = lines[lines["active_same_component"].fillna(0).astype(int) > 1]
    key = dup["parent_line_id"].map(lambda v: -1 if v is None or pd.isna(v) else int(v))
    for (_, _, part), g in dup.assign(_p=key).groupby(["source", "_p", "part"], sort=False):
        first = g.iloc[0]
        parent = " > ".join(first["path"].split(" > ")[:-1]) or "(top level)"
        detail = f"{part} active on {len(g)} lines under {parent}"
        starts = [d for d in g["start_date"] if d is not None and not pd.isna(d)]
        if starts:
            detail += "; start dates " + ", ".join(f"{d:%Y-%m-%d}" for d in g["start_date"]
                                                    if d is not None and not pd.isna(d))
        out.append(_a(first, OVERLAPPING_DATES if starts else DUPLICATE_LINE, detail))
    return out


def phantom_signals_disagree(lines: pd.DataFrame) -> list[dict]:
    """Macola rule (M + N + components) and 'GRP' in the description disagree (plan 9.6.2)."""
    lines = _active(lines)
    rows = lines[lines["phantom_signals"].isin(SIGNALS_DISAGREE)]
    return [_a(r, "Phantom signals disagree", f"{r['phantom_signals']}: {r['phantom_evidence']}")
            for _, r in rows.iterrows()]


def repeated_group_types(lines: pd.DataFrame, other_model_ids=()) -> list[dict]:
    """Same group type more than once, e.g. 13 housing phantoms on one order.

    Heuristic: active phantoms at the same level whose descriptions start with the
    same words (up to the first word holding a digit, so 'Housing 4HTE-15' and
    'Housing TST-100 D34' are both HOUSING, while 'Housing parts' and 'Housing cover'
    are their own types). Inactive lines and lines under other-model phantoms are
    left out. Review only.
    """
    out = []
    lines = _active(lines)
    if other_model_ids:
        other = lines["source"].eq("SAP") & lines["line_id"].astype(int).isin(set(other_model_ids))
        lines = lines[~other]
    ph = lines[lines["is_phantom"]].copy()
    if ph.empty:
        return out
    ph["_word"] = ph["description"].map(_group_word)
    for (source, level, word), g in ph.groupby(["source", "level", "_word"]):
        if word and len(g) > 1:
            parts = ", ".join(g["part"])
            out.append(
                _a(g.iloc[0], "Same group type repeated",
                   f"{len(g)} phantoms starting '{word}' at level {level}: {parts}")
            )
    return out


def _group_word(description: str) -> str:
    """Group type: leading words up to the first one holding a digit.

    'Housing 4HTEU-20L' -> HOUSING, 'GRP,HSG,4HTE-15' -> HSG, 'Housing parts' -> HOUSING PARTS.
    """
    words = [w for w in re.split(r"[\s,]+", (description or "").upper()) if w]
    if words and words[0] == "GRP":
        words = words[1:]
    out = []
    for w in words:
        if any(ch.isdigit() for ch in w):
            break
        out.append(w)
    return " ".join(out)


def mixed_units(lines: pd.DataFrame) -> list[dict]:
    out = []
    for (source, part), g in lines.groupby(["source", "part"]):
        units = sorted(set(g["unit"]))
        if len(units) > 1:
            out.append(_a(g.iloc[0], "Same part in different units", ", ".join(units)))
    return out


def structure_differences(macola: pd.DataFrame, sap: pd.DataFrame) -> list[dict]:
    """A part that has components in one system and is a single line in the other.

    A preview of Level 2 (review severity): e.g. a piston/rod subassembly in
    Macola that is one part in SAP, or a GRP in Macola that is one line in SAP.
    """
    out = []
    m_struct = macola.groupby("part")["has_children"].any()
    s_struct = sap.groupby("part")["has_children"].any()
    common = m_struct.index.intersection(s_struct.index)
    for part in sorted(common):
        m, s = bool(m_struct[part]), bool(s_struct[part])
        if m != s:
            row = (macola if m else sap)[lambda d: d["part"] == part].iloc[0]
            where = "Macola" if m else "SAP"
            other = "SAP" if m else "Macola"
            out.append(
                {
                    "source": "Both",
                    "type": "Group in one system, single part in the other",
                    "part": part,
                    "description": row["description"],
                    "line_id": int(row["line_id"]),
                    "detail": f"Has components in {where}; single line in {other}",
                }
            )
    return out


def line_unit_differs(lines: pd.DataFrame) -> list[dict]:
    """Macola BOM line unit (compared) differs from the item master unit (docs/decisions.md A3)."""
    rows = lines[(lines["item_unit"] != "") & (lines["unit"] != "") & (lines["item_unit"] != lines["unit"])]
    return [_a(r, "Line unit differs from item unit",
               f"BOM line unit {r['unit']} (compared), item master unit {r['item_unit']}")
            for _, r in rows.iterrows()]


def key_collisions(lines: pd.DataFrame) -> list[dict]:
    """Two different original numbers in one system give the same match key (decision A1).

    They are NOT merged: each is compared under its own original number. One
    entry per system and key.
    """
    out = []
    hit = match_key_collisions(lines)
    for (_, key), g in hit.groupby(["source", "_key"], sort=False):
        numbers = ", ".join(dict.fromkeys(g["part_original"]))
        out.append(_a(g.iloc[0], "Match key collision",
                      f"{numbers} all match as {key}; kept apart, each compared under its own number"))
    return out
