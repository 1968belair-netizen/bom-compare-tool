"""Anomaly checks (plan section 4).

Each check returns dicts: source, type, part, line_id, detail.
"""

from __future__ import annotations

import re

import pandas as pd

ANOMALY_COLUMNS = ["Source", "Type", "Part", "Description", "Line", "Detail"]


def find_anomalies(lines: pd.DataFrame) -> list[dict]:
    out: list[dict] = []
    out += empty_phantoms(lines)
    out += zero_qty(lines)
    out += inactive(lines)
    out += replaced_by(lines)
    out += duplicate_lines(lines)
    out += repeated_group_types(lines)
    out += mixed_units(lines)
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


def zero_qty(lines: pd.DataFrame) -> list[dict]:
    rows = lines[lines["qty_per_parent"] == 0]
    return [_a(r, "Quantity 0", f"path {r['path']}") for _, r in rows.iterrows()]


def inactive(lines: pd.DataFrame) -> list[dict]:
    rows = lines[lines["is_inactive"]]
    return [_a(r, "Obsolete / inactive line (kept)", f"path {r['path']}") for _, r in rows.iterrows()]


def replaced_by(lines: pd.DataFrame) -> list[dict]:
    rows = lines[lines["description"].str.upper().str.contains("REPLACED BY", regex=False)]
    return [_a(r, "'REPLACED BY' item", r["description"]) for _, r in rows.iterrows()]


def duplicate_lines(lines: pd.DataFrame) -> list[dict]:
    out = []
    key = lines["parent_line_id"].map(lambda v: -1 if v is None else int(v))
    grouped = lines.assign(_p=key).groupby(["source", "_p", "part"])
    for (_, _, part), g in grouped:
        if len(g) > 1:
            first = g.iloc[0]
            parent = " > ".join(first["path"].split(" > ")[:-1]) or "(top level)"
            out.append(
                _a(first, "Duplicate line in one group", f"{part} appears {len(g)} times under {parent}")
            )
    return out


def repeated_group_types(lines: pd.DataFrame) -> list[dict]:
    """Same group type more than once, e.g. 13 housing phantoms on one order.

    Heuristic: phantoms at the same level whose description starts with the
    same word. Review only.
    """
    out = []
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
    """First meaningful word: 'Housing 4HTEU-20L' -> HOUSING, 'GRP,HSG,...' -> HSG."""
    words = [w for w in re.split(r"[\s,]+", (description or "").upper()) if w]
    if words and words[0] == "GRP":
        words = words[1:]
    return words[0] if words else ""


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
