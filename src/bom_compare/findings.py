"""Layer 1 refinements from the review of the first real report (jacob, 2026-12-03).

They turn noise into findings without hiding anything: every line stays listed exactly
once on 'Parts compared' (the no-drop checks still hold), only statuses, severities and
notes change, and two one-sided rows may be joined into one row that lists both sides.

Kits                A Macola group/kit that is a single part in SAP: its Macola contents
                    are "Inside SAP kit (contents not in export)" (Review), the SAP kit row is
                    "Kit in SAP, group in Macola" (Review), not Missing (High).
Empty-phantom pair  An empty SAP phantom whose description or part type matches a part that
                    is only in Macola: ONE row "In SAP only as an empty phantom" (High).
Obsolete by description (BITZER US Macola practice)
                    Active lines whose description says OBS / REPLACED BY / RPLCD BY / OBS- USE:
                    "Obsolete by description only" (Review). With the replacement also active
                    on the BOM: "Old and replacement both on BOM" (High) and only the replacement
                    is compared, unless the Overrides sheet says "Compare old part" = Y.
                    SAP carrying the old part instead of the replacement: "SAP uses a superseded
                    part" (High). SAP carrying the replacement: counted as a match, with a note.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pandas as pd

from . import parttypes
from .compare import (INACTIVE_IN_MACOLA, MISSING_IN_MACOLA, MISSING_IN_SAP, SEVERITY, _judge)
from .normalize import match_key
from .units import UnitMap

KIT_CONTENTS = "Inside SAP kit (contents not in export)"
SAP_KIT = "Kit in SAP, group in Macola"
EMPTY_PAIR = "In SAP only as an empty phantom"
OBS_NOT_COMPARED = "Replaced in Macola (old part, not compared)"
SAP_SUPERSEDED = "SAP uses a superseded part"
REPLACEMENT_NOT_IN_SAP = "Replacement not in SAP (SAP uses the old part)"

NEW_SEVERITY = {
    KIT_CONTENTS: "Review", SAP_KIT: "Review", EMPTY_PAIR: "High", OBS_NOT_COMPARED: "Review",
    SAP_SUPERSEDED: "High", REPLACEMENT_NOT_IN_SAP: "Review",
}
NEW_STATUSES = [EMPTY_PAIR, SAP_SUPERSEDED, KIT_CONTENTS, SAP_KIT, REPLACEMENT_NOT_IN_SAP, OBS_NOT_COMPARED]

OBSOLETE_BY_DESCRIPTION = "Obsolete by description only"
OLD_AND_REPLACEMENT = "Old and replacement both on BOM"

# Part types an empty SAP phantom may stand in for (not groups, housings or packaging).
_NOT_PAIRED_TYPES = {"Housing", parttypes.PACKAGING}

_SIDE = {
    "Macola": ["Macola number", "Macola description", "Macola qty", "Macola unit", "Macola paths", "Macola lines"],
    "SAP": ["SAP number", "SAP description", "SAP qty", "SAP unit", "SAP paths", "SAP lines"],
}


@dataclass
class Refined:
    table: pd.DataFrame
    anomalies: list = field(default_factory=list)
    kits: list = field(default_factory=list)  # (Macola group number, SAP kit number, parts inside)


def _ids(cell) -> list:
    return [int(x) for x in str(cell or "").replace(" ", "").split(",") if x]


def _desc_key(text) -> str:
    return " ".join(sorted(re.findall(r"[A-Z0-9]+", str(text or "").upper())))


def _add_note(row, text: str) -> None:
    row["Note"] = f"{row['Note']} {text}".strip() if row.get("Note") else text


def _set(row, status: str, note: str = "") -> None:
    row["Status"] = status
    row["Severity"] = NEW_SEVERITY.get(status, SEVERITY.get(status, ""))
    if note:
        _add_note(row, note)


def refine_layer1(table: pd.DataFrame, macola: pd.DataFrame, sap: pd.DataFrame,
                  group_map: pd.DataFrame | None = None, vocab: parttypes.Vocabulary | None = None,
                  unit_map: UnitMap | None = None, compare_old: set | None = None) -> Refined:
    vocab = vocab or parttypes.default()
    unit_map = unit_map or UnitMap()
    rows = [dict(r) for _, r in table.iterrows()]
    out = Refined(table=table)
    _kits(rows, macola, group_map, out)
    _obsolete(rows, macola, vocab, unit_map, set(compare_old or ()), out)
    _empty_pairs(rows, sap, vocab)
    out.table = pd.DataFrame(rows, columns=table.columns)
    return out


# --- kits ----------------------------------------------------------------------

def _descendants(lines: pd.DataFrame, roots: set) -> set:
    kids: dict = {}
    for r in lines.itertuples(index=False):
        if r.parent_line_id is not None and not pd.isna(r.parent_line_id):
            kids.setdefault(int(r.parent_line_id), []).append(int(r.line_id))
    out, stack = set(), list(roots)
    while stack:
        cur = stack.pop()
        for k in kids.get(cur, []):
            if k not in out:
                out.add(k)
                stack.append(k)
    return out


def _kits(rows: list, macola: pd.DataFrame, group_map: pd.DataFrame | None, out: Refined) -> None:
    if group_map is None or group_map.empty or "SAP type" not in group_map:
        return
    kit_rows = group_map[(group_map["Status"] == "Type differs") & (group_map["SAP type"] == "Single part")]
    for _, g in kit_rows.iterrows():
        m_num, s_num = str(g["Macola number"] or ""), str(g["SAP number"] or "")
        if not m_num or not s_num or ";" in m_num:
            continue
        mkey = match_key(m_num)
        roots = set(macola.loc[(macola["part"] == mkey) & macola["has_children"], "line_id"].astype(int))
        inside = _descendants(macola, roots)
        n = 0
        for row in rows:
            if row["Status"] == MISSING_IN_SAP and _ids(row["Macola lines"]) and set(_ids(row["Macola lines"])) <= inside:
                _set(row, KIT_CONTENTS, f"Inside SAP kit {s_num} (Macola {m_num}); the SAP export lists the kit "
                                        "as one part, not its contents.")
                n += 1
        for row in rows:
            if row["Status"] == MISSING_IN_MACOLA and str(row["Part"]) == match_key(s_num):
                _set(row, SAP_KIT, f"Macola has {m_num} as a group/kit; its {n} part(s) are marked "
                                   f"'{KIT_CONTENTS}'.")
        out.kits.append((m_num, s_num, n))


# --- empty-phantom pairs ----------------------------------------------------------

def _empty_pairs(rows: list, sap: pd.DataFrame, vocab: parttypes.Vocabulary) -> None:
    empty_ids = set(sap.loc[sap["is_phantom"].astype(bool) & ~sap["has_children"].astype(bool), "line_id"].astype(int)) \
        if not sap.empty else set()
    sap_rows = [r for r in rows if r["Status"] == MISSING_IN_MACOLA and _ids(r["SAP lines"])
                and set(_ids(r["SAP lines"])) <= empty_ids]
    mac_rows = [r for r in rows if r["Status"] == MISSING_IN_SAP]
    cands = []
    for s in sap_rows:
        s_type = vocab.part_type(s["SAP description"])
        for m in mac_rows:
            m_type = vocab.part_type(m["Macola description"])
            if _desc_key(s["SAP description"]) == _desc_key(m["Macola description"]):
                cands.append((0, -1.0, id(s), id(m), s, m, "same description"))
            elif s_type and s_type == m_type and s_type not in _NOT_PAIRED_TYPES and not vocab.is_group(s_type):
                sim = _similar(vocab.expand(s["SAP description"]), vocab.expand(m["Macola description"]))
                cands.append((1, -sim, id(s), id(m), s, m, f"same part type: {s_type}"))
    used_s, used_m, drop = set(), set(), []
    for _o, _sim, sid, mid, s, m, why in sorted(cands, key=lambda c: c[:2]):
        if sid in used_s or mid in used_m:
            continue
        used_s.add(sid)
        used_m.add(mid)
        for c in _SIDE["SAP"]:
            m[c] = s[c]
        _set(m, EMPTY_PAIR)
        m["Note"] = (f"SAP has {s['SAP number']} '{s['SAP description']}' only as a phantom with no components; "
                     f"Macola has the part {m['Macola number']} '{m['Macola description']}' ({why}). "
                     "The part will not be issued from SAP.")
        drop.append(sid)
    rows[:] = [r for r in rows if id(r) not in set(drop)]


def _similar(a: str, b: str) -> float:
    from difflib import SequenceMatcher
    wa, wb = " ".join(sorted(a.split())), " ".join(sorted(b.split()))
    return SequenceMatcher(None, wa, wb).ratio() if wa and wb else 0.0


# --- obsolete by description --------------------------------------------------------

def _obsolete(rows: list, macola: pd.DataFrame, vocab, unit_map: UnitMap, compare_old: set, out: Refined) -> None:
    by_part = {str(r["Part"]): r for r in rows}
    active = macola[~macola["is_inactive"].astype(bool)]
    active_keys = set(active["part"])
    seen: set = set()
    for _, line in macola.iterrows():
        note = parttypes.obsolete_note(line["description"])
        p = str(line["part"])
        if note.replaces and p in by_part:
            _add_note(by_part[p], f"Replaces {', '.join(note.replaces)} (from the description).")
        if not note.obsolete or p in seen:
            continue
        seen.add(p)
        flag_inactive = bool(line["is_inactive"])
        repl_key, repl_num = "", ""
        for num in note.replaced_by:
            key = next((k for k in parttypes.replacement_keys(num) if k in by_part or k in active_keys), "")
            if key:
                repl_key, repl_num = key, num
                break
        new_text = ", ".join(note.replaced_by)
        if not flag_inactive:
            out.anomalies.append({
                "source": "Macola", "type": OBSOLETE_BY_DESCRIPTION, "severity": "Review", "part": p,
                "description": line["description"], "line_id": int(line["line_id"]),
                "detail": (f"The description marks it obsolete ('{note.reason}'"
                           + (f", replaced by {new_text}" if new_text else "")
                           + "), but Macola's flags and dates say active. Path " + str(line["path"])),
            })
        prow, rrow = by_part.get(p), by_part.get(repl_key)
        if prow is None:
            continue
        both_active = not flag_inactive and repl_key in active_keys
        if both_active:
            r_line = active[active["part"] == repl_key].iloc[0]
            out.anomalies.append({
                "source": "Macola", "type": OLD_AND_REPLACEMENT, "severity": "High", "part": p,
                "description": line["description"], "line_id": int(line["line_id"]),
                "detail": (f"Old part {line['part_original']} and its replacement {r_line['part_original']} "
                           f"('{r_line['description']}') are both active on this BOM. "
                           + ("Both compared (Overrides: compare old part)." if p in compare_old
                              else "Only the replacement is compared.")),
            })
        sap_has_old = bool(str(prow.get("SAP lines") or ""))
        sap_has_new = rrow is not None and bool(str(rrow.get("SAP lines") or ""))
        if sap_has_old and not sap_has_new and (both_active or flag_inactive or prow["Status"] == INACTIVE_IN_MACOLA):
            if prow["Status"] != INACTIVE_IN_MACOLA:
                _set(prow, SAP_SUPERSEDED, f"SAP uses {prow['SAP number']}, which Macola replaced by "
                                           f"{repl_num or new_text} (from the description).")
            if rrow is not None and rrow["Status"] == MISSING_IN_SAP:
                _set(rrow, REPLACEMENT_NOT_IN_SAP, f"Replacement for {line['part_original']}; SAP has the old "
                                                   f"part {prow['SAP number']} instead.")
            continue
        if both_active and p not in compare_old and prow["Status"] == MISSING_IN_SAP:
            _set(prow, OBS_NOT_COMPARED, f"Replaced by {repl_num} (from the description); "
                                         "only the replacement is compared.")
            if sap_has_new:
                _add_note(rrow, f"Replaces {line['part_original']} (from its description).")
            continue
        if (not both_active and rrow is not None and prow["Status"] == MISSING_IN_SAP
                and rrow["Status"] == MISSING_IN_MACOLA):
            _merge_replacement(prow, rrow, line, repl_num, unit_map)
            rows.remove(rrow)
            by_part.pop(repl_key, None)
            continue
        if not flag_inactive:
            _add_note(prow, f"Obsolete by description ('{note.reason}'"
                            + (f", replaced by {new_text}" if new_text else "") + ").")


def _merge_replacement(prow: dict, rrow: dict, line, repl_num: str, unit_map: UnitMap) -> None:
    """SAP carries the replacement: one row, Macola side = old part, SAP side = replacement."""
    for c in _SIDE["SAP"]:
        prow[c] = rrow[c]
    m_units = _units(prow["Macola qty"], prow["Macola unit"])
    s_units = _units(prow["SAP qty"], prow["SAP unit"])
    prow["Note"] = ""
    if m_units and s_units:
        _judge(prow, m_units, s_units, unit_map)
    prow["Severity"] = SEVERITY.get(prow["Status"], "")
    _add_note(prow, f"SAP has the replacement {rrow['SAP number']} for Macola {line['part_original']} "
                    f"(replaced by {repl_num}, from the description): counted as a match of the two.")


def _units(qty, unit) -> dict:
    try:
        return {str(unit): float(qty)}
    except (TypeError, ValueError):
        return {}
