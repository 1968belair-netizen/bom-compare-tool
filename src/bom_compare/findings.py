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
Obsolete in Macola, used by SAP (jacob's hand check, 2026-12-04). Only what the data proves;
                    never why a part was obsoleted.
                    A  SAP has a part obsolete in Macola (flag, end date or description) and its
                       replacement (REPLACED BY / USE on the old line, REPLACES on the new line, or
                       the only Macola-only part with the same 6-digit base number) is active on
                       the Macola BOM: "SAP uses a part obsolete in Macola" (High).
                    B  no replacement on the Macola BOM: "SAP carries a part Macola dropped" (Review).
                    C  SAP has the replacement: counted as a match, note "old part x obsolete in Macola".
                    "BITZER US uses a US-specific part" only when the replacement is on the editable
                    'US-specific parts' sheet. Jacob's reason ('Reason (Jacob)') is read back from the
                    previous report and shown as given.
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
SAP_OBSOLETE = "SAP uses a part obsolete in Macola"  # case A
SAP_DROPPED = "SAP carries a part Macola dropped"  # case B
SAP_SUPERSEDED = SAP_OBSOLETE  # older name
OBSOLETE_THEME = "SAP uses a part obsolete in Macola"
REASON = "Reason (Jacob)"
REASON_CHOICES = ["US-specific part", "Simple supersession", "Design change", "Other"]
US_SPECIFIC = "US-specific parts"
US_SPECIFIC_COLUMNS = ["Part number", "Note"]
US_SPECIFIC_SEED = [("361204-03", "CO2 check valve ('MOD FOR CO2'); confirmed by Jacob 2026-12-03")]
REPLACEMENT_NOT_IN_SAP = "Replacement not in SAP (SAP uses the old part)"
NESTED_IN_MACOLA = "In Macola deeper in the BOM"  # jacob 2026-12-07 (i): active inside a Macola subassembly

NEW_SEVERITY = {
    KIT_CONTENTS: "Review", SAP_KIT: "Review", EMPTY_PAIR: "High", OBS_NOT_COMPARED: "Review",
    SAP_OBSOLETE: "High", SAP_DROPPED: "Review", REPLACEMENT_NOT_IN_SAP: "Review", NESTED_IN_MACOLA: "Review",
}
NEW_STATUSES = [EMPTY_PAIR, SAP_OBSOLETE, SAP_DROPPED, KIT_CONTENTS, SAP_KIT, REPLACEMENT_NOT_IN_SAP,
                OBS_NOT_COMPARED, NESTED_IN_MACOLA]

OBSOLETE_BY_DESCRIPTION = "Obsolete by description only"
OLD_AND_REPLACEMENT = "Old and replacement both on BOM"

from .groups import PISTON_NOTE  # noqa: E402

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
                  unit_map: UnitMap | None = None, compare_old: set | None = None,
                  us_parts: dict | None = None, reasons: dict | None = None,
                  rejected: set | None = None) -> Refined:
    """us_parts: match key -> number (the 'US-specific parts' sheet); reasons: match key -> Jacob's
    reason (previous report); rejected: (Macola key, SAP key) pairs never paired."""
    vocab = vocab or parttypes.default()
    unit_map = unit_map or UnitMap()
    rows = [dict(r) for _, r in table.iterrows()]
    for r in rows:
        r.setdefault(REASON, "")
    out = Refined(table=table)
    _kits(rows, macola, group_map, out)
    _obsolete(rows, macola, vocab, unit_map, set(compare_old or ()), out)
    _sap_obsolete(rows, macola, dict(us_parts or {}), dict(reasons or {}))
    _empty_pairs(rows, sap, vocab, set(rejected or ()))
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

def _empty_pairs(rows: list, sap: pd.DataFrame, vocab: parttypes.Vocabulary, rejected: set = frozenset()) -> None:
    empty_ids = set(sap.loc[sap["is_phantom"].astype(bool) & ~sap["has_children"].astype(bool), "line_id"].astype(int)) \
        if not sap.empty else set()
    sap_rows = [r for r in rows if r["Status"] == MISSING_IN_MACOLA and _ids(r["SAP lines"])
                and set(_ids(r["SAP lines"])) <= empty_ids]
    mac_rows = [r for r in rows if r["Status"] == MISSING_IN_SAP]
    cands = []
    for s in sap_rows:
        s_type = vocab.part_type(s["SAP description"])
        for m in mac_rows:
            if (str(m["Part"]), str(s["Part"])) in rejected:
                continue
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
        if "PISTON" in str(s["SAP description"]).upper():
            _add_note(m, PISTON_NOTE)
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
            if prow["Status"] == INACTIVE_IN_MACOLA:
                continue  # cases A / B: _sap_obsolete
            if repl_key in active_keys:
                prow["_obsolete"] = (f"'{note.reason}' in its Macola description", repl_key, repl_num,
                                     "REPLACED BY in the old part's description")
            continue
        if both_active and p not in compare_old and prow["Status"] == MISSING_IN_SAP:
            _set(prow, OBS_NOT_COMPARED, f"Replaced by {repl_num} (from the description); "
                                         "only the replacement is compared.")
            if sap_has_new:
                _add_note(rrow, f"Old part {line['part_original']} obsolete in Macola (replaced by this part, "
                                "from its description).")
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
    _add_note(prow, f"SAP has the replacement {rrow['SAP number']}: counted as a match; old part "
                    f"{line['part_original']} obsolete in Macola (replaced by {repl_num}, from the description).")


def _units(qty, unit) -> dict:
    try:
        return {str(unit): float(qty)}
    except (TypeError, ValueError):
        return {}


# --- SAP uses a part obsolete in Macola: cases A / B ------------------------------------

def _base(key: str) -> str:
    return key[:6] if len(key) >= 7 and key.isdigit() else ""


def _replacement(p: str, old_lines: pd.DataFrame, active: pd.DataFrame, by_part: dict, replaces: dict) -> tuple:
    """(key, number as given, how the link was found) of the replacement active on the Macola BOM, or ().

    Links, in order: REPLACED BY / USE on the old line; REPLACES on an active line; on the same Macola
    parent, the one active line that starts on the day the old line ended; on the same parent, the one
    Macola-only part with the same 6-digit base number."""
    active_keys = set(active["part"].astype(str))
    for _, line in old_lines.iterrows():
        for num in parttypes.obsolete_note(line["description"]).replaced_by:
            key = next((k for k in parttypes.replacement_keys(num) if k in active_keys), "")
            if key:
                return key, num, "REPLACED BY / USE in the old part's Macola description"
    if p in replaces:
        return replaces[p]

    def siblings(line):
        par = line["parent_line_id"]
        same = active["parent_line_id"].isna() if par is None or pd.isna(par) else active["parent_line_id"] == par
        return active[same & (active["part"].astype(str) != p)]

    for _, line in old_lines.iterrows():
        end = line.get("end_date")
        if end is None or pd.isna(end) or "start_date" not in active:
            continue
        sib = siblings(line)
        if sib.empty:  # an old line alone under its parent (apply() on no rows gives no Series)
            continue
        hit = sib[sib["start_date"].apply(lambda d: d is not None and not pd.isna(d) and d == end)]
        if len(set(hit["part"])) == 1:
            r = hit.iloc[0]
            return (str(r["part"]), str(r["part_original"]),
                    f"same Macola parent, starts {end:%Y-%m-%d} when the old line ended")
    base = _base(p)
    if base:
        for _, line in old_lines.iterrows():
            sib = siblings(line)
            same = {str(k): n for k, n in zip(sib["part"], sib["part_original"])
                    if _base(str(k)) == base and str(k) in by_part and by_part[str(k)]["Status"] == MISSING_IN_SAP}
            if len(same) == 1:
                (k, n), = same.items()
                return k, str(n), f"same Macola parent, same base number {base}"
    return ()


def _sap_obsolete(rows: list, macola: pd.DataFrame, us_parts: dict, reasons: dict) -> None:
    by_part = {str(r["Part"]): r for r in rows}
    inactive_mask = macola["is_inactive"].astype(bool)
    active = macola[~inactive_mask]
    replaces: dict = {}
    for _, line in active.iterrows():
        for num in parttypes.obsolete_note(line["description"]).replaces:
            for k in parttypes.replacement_keys(num):
                replaces.setdefault(k, (str(line["part"]), str(line["part_original"]),
                                        "REPLACES in the replacement's Macola description"))
    for row in list(rows):
        p = str(row["Part"])
        found = row.pop("_obsolete", None)
        if found:
            how, key, num, link = found
        elif row["Status"] == INACTIVE_IN_MACOLA:
            old_lines = macola[(macola["part"] == p) & inactive_mask]
            how = "inactive or ended in Macola"
            rep = _replacement(p, old_lines, active, by_part, replaces)
            key, num, link = rep if rep else ("", "", "")
        else:
            continue
        nested = active[active["part"].astype(str) == p]
        if not key and not nested.empty:
            # jacob 2026-12-07 (i): matched at any depth before saying Macola dropped it
            paths = sorted({str(x) for x in nested["path"]})
            _set(row, NESTED_IN_MACOLA, "Macola has it active deeper in the BOM, inside "
                 + "; ".join(paths) + ", so Macola didn't drop it.")
            continue
        if key:
            text = (f"SAP uses a part that's obsolete in Macola ({how}); Macola uses {num} "
                    f"(link: {link}). Verify which part BITZER US should use.")
            if key in us_parts:
                text += f" BITZER US uses a US-specific part ({num})."
            _set(row, SAP_OBSOLETE, text)
            rrow = by_part.get(key)
            if rrow is not None and rrow["Status"] == MISSING_IN_SAP:
                _set(rrow, REPLACEMENT_NOT_IN_SAP, f"Macola's replacement for {row['SAP number']}; SAP has the "
                                                   "old part instead.")
        else:
            _set(row, SAP_DROPPED, f"SAP carries a part Macola dropped ({how}; no replacement on the Macola "
                                   "BOM). Verify whether it's still needed.")
        reason = str(reasons.get(p, "") or "").strip()
        if reason:
            row[REASON] = reason
            _add_note(row, f"Reason (Jacob): {reason}.")
    # case C for parts ended in Macola: the replacement is compared normally, with a note
    for _, line in macola[inactive_mask].iterrows():
        for num in parttypes.obsolete_note(line["description"]).replaced_by:
            key = next((k for k in parttypes.replacement_keys(num) if k in by_part), "")
            r = by_part.get(key)
            if r is not None and str(r.get("SAP lines") or "") and str(r.get("Macola lines") or ""):
                text = f"Old part {line['part_original']} obsolete in Macola."
                if text not in str(r.get("Note") or ""):
                    _add_note(r, text)
