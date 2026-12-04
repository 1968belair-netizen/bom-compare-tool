"""Layer 2 group matching (plan sections 4 and 7, phase 5).

A *group* is any line with components under it (phantom/GRP or real
subassembly) plus any phantom with no components (an empty phantom is still a
group; 12 of 36 phantoms in the first real SAP export are empty).

Groups are matched by their **contents**, not their numbers. A group's
contents are the leaf parts under it, flattened through nested groups, with
quantity per ONE of the group (leaf qty_extended / group qty_extended), keyed
by SAP part number (through confirmed part matches) and unit (EA = PC through
the Unit map). Inactive lines are left out of contents and mentioned in Detail.

Statuses, in the order they are tried:

    Match                           same number, same type, same contents
    Type differs                    same number, but group in one system and single
                                    part in the other, or phantom vs subassembly
    Content differs                 same number, different contents; or different
                                    numbers with similar contents (closest match)
    Same contents, different number different numbers, identical contents
    Combined in SAP                 2+ Macola groups together = one SAP group
    Split in SAP                    one Macola group = 2+ SAP groups together
    Only in Macola / Only in SAP    no counterpart found

Every group from both sides appears in the Group map exactly once.
Severity: Match is blank; everything else is Review (grouping-only differences;
missing or extra parts are caught at high severity by Layer 1), except a row
holding an empty phantom on a physical part, which is High (see below).

Empty phantoms (group_anomalies) are split three ways by description
(jacob, 2026-12-03):
    Empty phantom on a physical part  High: nameplate, valve, label, paint...
        flagged as phantom in SAP, so the physical part never gets issued.
        Also any empty phantom whose description equals a physical part's
        elsewhere in the same BOM (a wrapper; that part is missing).
    Empty housing / assembly phantom  Review: e.g. the expected housing
        phantoms with no components (variant BOM selection problem).
    Empty phantom, not classified     Review: description fits neither list.

Unit change across a phantom (High, jacob 2026-12-03): a phantom whose unit
differs from a component's unit (top coat phantom 0.328 KG, paint 1 GAL).
Both are shown, nothing is converted; see unit_change_lines.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from itertools import combinations

import pandas as pd

from . import order_issues
from .units import KIND_EQUIVALENT, UnitMap

MATCH = "Match"
SAME_CONTENTS = "Same contents, different number"
COMBINED = "Combined in SAP"
SPLIT = "Split in SAP"
TYPE_DIFFERS = "Type differs"
CONTENT_DIFFERS = "Content differs"
ONLY_MACOLA = "Only in Macola"
ONLY_SAP = "Only in SAP"

GROUP_STATUSES = [CONTENT_DIFFERS, TYPE_DIFFERS, COMBINED, SPLIT, SAME_CONTENTS,
                  ONLY_MACOLA, ONLY_SAP, MATCH]
REVIEW = "Review"

GROUP_MAP_COLUMNS = [
    "Macola group", "Macola number", "SAP group", "SAP number",
    "Status", "Severity", "Macola type", "SAP type", "Detail",
]

TYPE_PHANTOM = "Phantom"
TYPE_EMPTY_PHANTOM = "Phantom, no components"
TYPE_SUBASSEMBLY = "Subassembly"
TYPE_SINGLE = "Single part"

SIMILAR_MIN = 0.5  # share of the larger group's parts that must be shared
MAX_COMBINE = 5  # largest number of groups tried in a combined/split set
MAX_CANDIDATES = 15  # cap on candidate groups per combined/split search
_JOIN = "; "


@dataclass
class Group:
    side: str
    key: str  # matching key (line table 'part')
    number: str  # number as the system shows it (part_original, plan 9.6.1)
    description: str
    type: str
    contents: Counter  # (sap-space part key, canonical unit) -> qty per one group
    instances: int = 1
    inactive_skipped: int = 0
    notes: list = field(default_factory=list)
    empty_kind: str = ""  # for an empty phantom: EMPTY_PHYSICAL / EMPTY_ASSEMBLY / EMPTY_OTHER


@dataclass
class GroupResult:
    table: pd.DataFrame
    pairs: list  # (macola keys tuple, sap keys tuple) for every row that has both sides
    macola_groups: dict
    sap_groups: dict


# Empty phantom classification (description keywords, upper case, first list wins).
EMPTY_PHYSICAL = "Empty phantom on a physical part"
EMPTY_ASSEMBLY = "Empty housing / assembly phantom"
EMPTY_OTHER = "Empty phantom, not classified"
HIGH = "High"
# jacob's hand check 2026-12-04: an empty SAP piston phantom means no piston, rod or wrist pin for the model
PISTON_NOTE = ("A complete piston phantom would normally hold the piston, the connecting rod and the "
               "wrist (piston) pin.")
EMPTY_SEVERITY = {EMPTY_PHYSICAL: HIGH, EMPTY_ASSEMBLY: REVIEW, EMPTY_OTHER: REVIEW}
HOUSING_WORDS = ("HOUSING", "HSG")
PHYSICAL_WORDS = (
    "NAMEPLATE", "NAME PLATE", "LABEL", "DECAL", "PLATE", "VALVE", "PAINT", "PRIMER",
    "HARDENER", "TOP COAT", "TOPCOAT", "OIL", "SCREW", "BOLT", "NUT", "WASHER", "RIVET",
    "GASKET", "SEAL", "O-RING", "ORING", "PLUG", "CAP", "SIGHT GLASS", "FILTER", "BRACKET",
)
ASSEMBLY_WORDS = ("GRP", "GROUP", "COMPL", "COMPLETE", "ASSY", "ASSEMBLY", "KIT", "SET", "MODULE")


def classify_empty_phantom(description: str) -> str:
    """Which kind of empty phantom a description points to (see module doc)."""
    text = str(description or "").upper()
    if any(w in text for w in HOUSING_WORDS):
        return EMPTY_ASSEMBLY
    if any(w in text for w in PHYSICAL_WORDS):
        return EMPTY_PHYSICAL
    if any(w in text for w in ASSEMBLY_WORDS):
        return EMPTY_ASSEMBLY
    return EMPTY_OTHER


UNIT_CHANGE = "Unit change across a phantom"
UNIT_MISMATCH_REVIEW = "Unit mismatch – review"  # same text as compare.UNIT_MISMATCH
COUNT_UNITS = {"PC", "EA", "ST", "PCE"}


def unit_change_lines(lines: pd.DataFrame, unit_map: UnitMap | None = None) -> dict:
    """line_id of each component whose phantom parent has a different unit -> detail.

    Example (jacob, 2026-12-03): top coat phantom 0.328 KG with green paint
    1 GAL under it; multiplying through gives a meaningless quantity. EA = PC
    (Unit map equivalents) is not a change. A phantom counted in pieces (EA/PC)
    holding a part in another unit (1 PC oil phantom with 2.6 L oil) is normal
    and not flagged (decision B6). Nothing is ever converted here; KG never is.
    Layer 1 should show the flattened quantity of these lines as
    'Unit mismatch – review' (wired by the compare/report owner).
    """
    unit_map = unit_map or UnitMap()
    by_id = {int(r.line_id): r for r in lines.itertuples(index=False)}
    out = {}
    for r in lines.itertuples(index=False):
        if r.parent_line_id is None or pd.isna(r.parent_line_id):
            continue
        p = by_id[int(r.parent_line_id)]
        if not p.is_phantom:
            continue
        pu, cu = canonical_unit(p.unit, unit_map), canonical_unit(r.unit, unit_map)
        if pu == cu or pu in COUNT_UNITS:
            continue
        out[int(r.line_id)] = (
            f"Phantom {_shown(p)} is {p.qty_per_parent:g} {p.unit or '(blank)'}; component "
            f"{_shown(r)} is {r.qty_per_parent:g} {r.unit or '(blank)'}. Not converted; "
            f"flattened quantity is '{UNIT_MISMATCH_REVIEW}'."
        )
    return out


_WORDS = re.compile(r"[A-Z0-9]+")


def _desc_key(description) -> str:
    return " ".join(sorted(_WORDS.findall(str(description or "").upper())))


def physical_parts_by_description(lines: pd.DataFrame) -> dict:
    """Normalized description -> occurrences of non-phantom lines with it.

    Each occurrence: (number as shown, where-text). where-text says where the
    line sits on the order (jacob, 2026-12-03), so validation can tell whether
    the physical twin belongs to this model or to another model's housing:
    parent phantom (number and description) or 'direct on the order',
    the line path, the input row and, when the loader keeps it, the SAP Order path.
    """
    by_id = {int(r.line_id): r for r in lines.itertuples(index=False)}
    out: dict = {}
    for r in lines[~lines["is_phantom"]].itertuples(index=False):
        k = _desc_key(r.description)
        if k:
            out.setdefault(k, []).append((_shown(r), _where(r, by_id)))
    return out


def _where(r, by_id: dict) -> str:
    pid = r.parent_line_id
    if pid is None or pd.isna(pid):
        parent = "direct on the order"
    else:
        p = by_id[int(pid)]
        kind = "phantom" if p.is_phantom else "parent"
        parent = f"under {kind} {_shown(p)} '{p.description}'"
    bits = [parent, f"path {r.path}", f"input row {r.input_row}"]
    order_path = getattr(r, "order_path", None)
    if order_path is not None and str(order_path).strip() and not (isinstance(order_path, float) and pd.isna(order_path)):
        bits.append(f"Order path {order_path}")
    return ", ".join(bits)


def empty_phantom_kind(description: str, part: str, index: dict) -> tuple:
    """(kind, twin text or '') for an empty phantom.

    Wrapper rule (laptop check, 2026-12-03): an empty phantom whose description
    is the same as a physical (non-phantom) part's elsewhere in the same BOM is a
    wrapper around that part, so the part is missing: High. Example: Eccentric
    shaft phantom 30809163, empty, while shaft 30111860 with the same description
    sits only in other-model housing phantoms. The twin text lists each place the
    twin sits (parent phantom, path, input row, Order path). Otherwise keywords
    decide (classify_empty_phantom).
    """
    twins = [(n, w) for n, w in index.get(_desc_key(description), []) if n != part]
    if twins:
        return EMPTY_PHYSICAL, "; ".join(f"{n} ({w})" for n, w in twins)
    return classify_empty_phantom(description), ""


def group_anomalies(macola_lines: pd.DataFrame, sap_lines: pd.DataFrame,
                    unit_map: UnitMap | None = None, sap_all_lines: pd.DataFrame | None = None) -> list[dict]:
    """Layer 2 anomalies, same keys as anomalies.find_anomalies plus 'severity'.

    - one entry per empty phantom line (a phantom with no components), classified
      by classify_empty_phantom;
    - one High entry per component whose phantom has a different unit
      (unit_change_lines).
    sap_all_lines: every SAP line, including those under other-model phantoms that sap_lines leaves
    out. Physical twins of an empty phantom are looked up there (laptop rerun 2026-12-03: shaft
    30111860, twin of empty phantom 30809163, sits only under other-model housings).
    """
    out = []
    for lines in (macola_lines, sap_lines):
        by_id = lines.set_index("line_id")
        for lid, detail in unit_change_lines(lines, unit_map).items():
            r = by_id.loc[lid]
            out.append({
                "source": r["source"], "type": UNIT_CHANGE, "severity": HIGH,
                "part": r["part"], "description": r["description"], "line_id": int(lid),
                "detail": f"{detail} Path {r['path']}",
            })
    for lines, look_in in ((macola_lines, macola_lines),
                           (sap_lines, sap_all_lines if sap_all_lines is not None else sap_lines)):
        rows = lines[lines["is_phantom"] & ~lines["has_children"]]
        index = physical_parts_by_description(look_in)
        for _, r in rows.iterrows():
            kind, wrapped = empty_phantom_kind(r["description"], r["part"], index)
            if wrapped:
                out.append({
                    "source": r["source"], "type": kind, "severity": EMPTY_SEVERITY[kind],
                    "part": r["part"], "description": r["description"], "line_id": int(r["line_id"]),
                    "detail": (f"Phantom wraps a physical part with the same description but has no "
                               f"components: that part is missing for this model. Phantom path {r['path']}. "
                               f"Physical twin on the order: {wrapped}. Check whether the twin belongs to "
                               f"this model or to another model's group."
                               + (f" {PISTON_NOTE}" if "PISTON" in str(r["description"]).upper() else "")),
                })
                continue
            detail = {
                EMPTY_PHYSICAL: "Physical part set up as a phantom with no components: it will not be "
                                "issued or built. Check the phantom flag / BOM.",
                EMPTY_ASSEMBLY: "Housing / assembly phantom with no components (BOM selection?).",
                EMPTY_OTHER: "Phantom with no components; description fits neither list, please classify.",
            }[kind]
            if "PISTON" in str(r["description"]).upper():
                detail += f" {PISTON_NOTE}"
            out.append({
                "source": r["source"], "type": kind, "severity": EMPTY_SEVERITY[kind],
                "part": r["part"], "description": r["description"], "line_id": int(r["line_id"]),
                "detail": f"{detail} Path {r['path']}",
            })
    return out


def match_groups(macola_lines: pd.DataFrame, sap_lines: pd.DataFrame,
                 part_matches: pd.DataFrame | None = None,
                 unit_map: UnitMap | None = None) -> pd.DataFrame:
    """Group map frame (contract columns GROUP_MAP_COLUMNS)."""
    return match_groups_detailed(macola_lines, sap_lines, part_matches, unit_map).table


def match_groups_detailed(macola_lines: pd.DataFrame, sap_lines: pd.DataFrame,
                          part_matches: pd.DataFrame | None = None,
                          unit_map: UnitMap | None = None,
                          sap_all_lines: pd.DataFrame | None = None) -> GroupResult:
    unit_map = unit_map or UnitMap()
    to_sap = confirmed_part_map(part_matches, macola_lines, sap_lines)
    m_groups = build_groups(macola_lines, unit_map, to_sap)
    s_groups = build_groups(sap_lines, unit_map, None, twin_lines=sap_all_lines)
    m_left, s_left = dict(m_groups), dict(s_groups)
    rows, pairs = [], []

    def emit(m_keys, s_keys, status, detail):
        mg = [m_groups[k] for k in m_keys]
        sg = [s_groups[k] for k in s_keys]
        for k in m_keys:
            m_left.pop(k, None)
        for k in s_keys:
            s_left.pop(k, None)
        rows.append(_row(mg, sg, status, detail))
        if m_keys and s_keys:
            pairs.append((tuple(m_keys), tuple(s_keys)))

    # 1. Same number (after part matching) on both sides.
    for mk in sorted(m_groups):
        sk = to_sap.get(mk, mk)
        if sk not in s_groups:
            continue
        m, s = m_groups[mk], s_groups[sk]
        same = m.contents == s.contents
        if _kind(m.type) != _kind(s.type):
            emit([mk], [sk], TYPE_DIFFERS,
                 f"{m.type} in Macola, {s.type} in SAP. "
                 + ("Contents are the same." if same else "Contents differ: " + _diff(m, s)))
        elif same:
            emit([mk], [sk], MATCH, "")
        else:
            emit([mk], [sk], CONTENT_DIFFERS, _diff(m, s))

    # 2. Group in one system, single line (no components) in the other.
    sap_singles = _singles(sap_lines)
    mac_singles = _singles(macola_lines)
    from_sap = {v: k for k, v in to_sap.items()}
    for mk in sorted(m_left):
        sk = to_sap.get(mk, mk)
        if sk in sap_singles:
            m = m_groups[mk]
            emit([mk], [], TYPE_DIFFERS,
                 f"{m.type} with {_n_parts(m)} in Macola; single line in SAP "
                 f"({sap_singles[sk]}).")
            rows[-1]["SAP number"] = sap_singles[sk]
            rows[-1]["SAP type"] = TYPE_SINGLE
    for sk in sorted(s_left):
        mk = from_sap.get(sk, sk)
        if mk in mac_singles:
            s = s_groups[sk]
            emit([], [sk], TYPE_DIFFERS,
                 f"{s.type} with {_n_parts(s)} in SAP; single line in Macola "
                 f"({mac_singles[mk]}).")
            rows[-1]["Macola number"] = mac_singles[mk]
            rows[-1]["Macola type"] = TYPE_SINGLE

    # 3. Different numbers, identical (non-empty) contents.
    for mk in sorted(m_left):
        m = m_groups[mk]
        if not m.contents:
            continue
        hit = next((sk for sk in sorted(s_left) if s_groups[sk].contents == m.contents), None)
        if hit:
            s = s_groups[hit]
            note = "" if _kind(m.type) == _kind(s.type) else f" Type also differs: {m.type} vs {s.type}."
            emit([mk], [hit], SAME_CONTENTS, f"Contents identical ({_n_parts(m)}).{note}")

    # 4. Combined in SAP / split in SAP.
    for sk in sorted(s_left):
        found = _combo(s_groups[sk].contents, {k: m_groups[k] for k in m_left})
        if found:
            emit(list(found), [sk], COMBINED,
                 f"{len(found)} Macola groups together have the same contents as this SAP group.")
    for mk in sorted(m_left):
        found = _combo(m_groups[mk].contents, {k: s_groups[k] for k in s_left})
        if found:
            emit([mk], list(found), SPLIT,
                 f"This Macola group's contents are split over {len(found)} SAP groups.")

    # 5. Different numbers, similar contents: closest pairs first.
    cands = []
    for mk in m_left:
        for sk in s_left:
            sim = similarity(m_groups[mk].contents, s_groups[sk].contents)
            if sim >= SIMILAR_MIN:
                cands.append((-sim, mk, sk))
    for neg, mk, sk in sorted(cands):
        if mk in m_left and sk in s_left:
            m, s = m_groups[mk], s_groups[sk]
            emit([mk], [sk], CONTENT_DIFFERS,
                 f"Different numbers; closest by contents ({-neg:.0%} of parts shared). " + _diff(m, s))

    # 6. Leftovers.
    for mk in sorted(m_left):
        m = m_groups[mk]
        emit([mk], [], ONLY_MACOLA,
             "No SAP group with this number or similar contents."
             + (" Empty group." if not m.contents else ""))
    for sk in sorted(s_left):
        s = s_groups[sk]
        emit([], [sk], ONLY_SAP,
             (f"{s.empty_kind or classify_empty_phantom(s.description)}." if not s.contents
              else "No Macola group with this number or similar contents."))

    table = pd.DataFrame(rows, columns=GROUP_MAP_COLUMNS)
    table["_o"] = table["Status"].map(GROUP_STATUSES.index)
    table = (table.sort_values(["_o", "Macola number", "SAP number"], kind="stable")
             .drop(columns="_o").reset_index(drop=True))
    return GroupResult(table=table, pairs=pairs, macola_groups=m_groups, sap_groups=s_groups)


# --- other-model phantoms (order issue) -------------------------------------

OTHER_MODEL_MATCH = order_issues.OTHER_MODEL_MATCH


def other_model_group_matches(macola_lines: pd.DataFrame, sap_lines: pd.DataFrame, phantoms: list,
                              part_matches: pd.DataFrame | None = None,
                              unit_map: UnitMap | None = None) -> tuple[list, list]:
    """Group map rows and findings for other-model phantoms whose contents match a Macola group.

    jacob 2026-12-03: other-model phantoms are not compared, but Layer 2 still matches their
    contents. E.g. SAP "Housing 4HTEU-20L" holding everything of Macola GRP,HSG,4HTE-15 except
    the screw. The closest Macola group sharing at least SIMILAR_MIN of the parts is reported.
    phantoms: order_issues.OtherModelPhantom (line_id, number, description, model).
    """
    if not phantoms or macola_lines.empty or sap_lines.empty:
        return [], []
    unit_map = unit_map or UnitMap()
    # Exact numbers on both sides count too: the phantom's parts were kept out of part matching.
    to_sap = {p: p for p in set(macola_lines["part"]) & set(sap_lines["part"])}
    to_sap.update(confirmed_part_map(part_matches, macola_lines, sap_lines) if part_matches is not None else {})
    m_groups = {k: g for k, g in build_groups(macola_lines, unit_map, to_sap).items() if g.contents}
    s_all = sap_lines.reset_index(drop=True)
    by_id = {int(r.line_id): r for r in s_all.itertuples(index=False)}
    children: dict = {}
    for r in s_all.itertuples(index=False):
        if r.parent_line_id is not None and not pd.isna(r.parent_line_id):
            children.setdefault(int(r.parent_line_id), []).append(int(r.line_id))
    rows, found = [], []
    for p in phantoms:
        if p.line_id not in by_id:
            continue
        contents, skipped = _contents(p.line_id, by_id, children, unit_map, None)
        if not contents:
            continue
        s = Group("SAP", p.part, p.number, p.description, _type(by_id[p.line_id]), contents, 1, skipped)
        ranked = sorted((-similarity(g.contents, contents), k) for k, g in m_groups.items())
        if not ranked or -ranked[0][0] < SIMILAR_MIN:
            continue
        sim, mk = -ranked[0][0], ranked[0][1]
        if sim < SIMILAR_MIN:
            continue
        m = m_groups[mk]
        same = m.contents == contents
        what = "phantom" if getattr(p, "kind", "phantom") == "phantom" else "group"
        detail = (f"SAP {what} for model {p.model} (order issue, not compared). "
                  + (f"Contents identical to Macola group {m.number} ({_n_parts(m)})." if same
                     else f"{sim:.0%} of parts shared with Macola group {m.number}. " + _diff(m, s)))
        row = _row([m], [s], OTHER_MODEL_MATCH, detail)
        row["Severity"] = REVIEW
        rows.append(row)
        found.append({
            "source": "SAP", "type": OTHER_MODEL_MATCH, "severity": REVIEW, "part": p.part,
            "description": p.description, "line_id": p.line_id,
            "detail": f"Matches Macola group {m.number} '{m.description}'. {detail}",
        })
    return rows, found


# --- building groups -------------------------------------------------------

def confirmed_part_map(part_matches: pd.DataFrame | None, macola_lines: pd.DataFrame,
                       sap_lines: pd.DataFrame) -> dict:
    """Macola part key -> SAP part key for confirmed matches only.

    Without a part-match frame, exact numbers present on both sides are used.
    Suggestions and migration-mapping claims are never used here.
    """
    if part_matches is None:
        both = set(macola_lines["part"]) & set(sap_lines["part"])
        return {p: p for p in both}
    ok = part_matches[part_matches["Status"] == "Matched"]
    return {str(m): str(s) for m, s in zip(ok["Macola part"], ok["SAP part"]) if m and s}


def build_groups(lines: pd.DataFrame, unit_map: UnitMap, to_sap: dict | None,
                 twin_lines: pd.DataFrame | None = None) -> dict:
    """key -> Group for every line with components and every phantom.
    twin_lines: where to look for physical twins of empty phantoms (default: lines)."""
    lines = lines.reset_index(drop=True)
    by_id = {int(r.line_id): r for r in lines.itertuples(index=False)}
    children: dict = {}
    for r in lines.itertuples(index=False):
        if r.parent_line_id is not None and not pd.isna(r.parent_line_id):
            children.setdefault(int(r.parent_line_id), []).append(int(r.line_id))
    side = str(lines["source"].iloc[0]) if len(lines) else ""
    index = physical_parts_by_description(twin_lines if twin_lines is not None else lines)
    groups: dict = {}
    for r in lines.itertuples(index=False):
        if not (r.has_children or r.is_phantom):
            continue
        contents, skipped = _contents(int(r.line_id), by_id, children, unit_map, to_sap)
        gtype = _type(r)
        g = groups.get(r.part)
        if g is None:
            groups[r.part] = Group(side, r.part, str(_shown(r)), str(r.description or ""),
                                   gtype, contents, 1, skipped)
            if gtype == TYPE_EMPTY_PHANTOM:
                kind, wrapped = empty_phantom_kind(r.description, r.part, index)
                groups[r.part].empty_kind = kind
                if wrapped:
                    groups[r.part].notes.append(f"empty phantom wrapping physical part {wrapped}: part missing")
        else:
            g.instances += 1
            g.inactive_skipped += skipped
            if contents != g.contents and "different contents" not in " ".join(g.notes):
                g.notes.append("appears more than once with different contents; first one used")
    for g in groups.values():
        if g.instances > 1:
            g.notes.insert(0, f"appears {g.instances} times")
        if g.inactive_skipped:
            g.notes.append(f"{g.inactive_skipped} inactive line(s) left out of contents")
    return groups


def _contents(gid, by_id, children, unit_map, to_sap):
    group_ext = float(by_id[gid].qty_extended or 0.0)
    out: Counter = Counter()
    skipped = 0
    stack = list(children.get(gid, []))
    while stack:
        lid = stack.pop()
        r = by_id[lid]
        if bool(getattr(r, "is_inactive", False)):
            skipped += 1
            continue
        if lid in children:
            stack.extend(children[lid])
            continue
        qty = float(r.qty_extended or 0.0)
        qty = qty / group_ext if group_ext else qty
        key = to_sap.get(r.part, "M:" + r.part) if to_sap is not None else r.part
        out[(key, canonical_unit(r.unit, unit_map))] += qty
    return Counter({k: round(v, 9) for k, v in out.items()}), skipped


def canonical_unit(unit: str, unit_map: UnitMap) -> str:
    """Units the Unit map calls equivalent (EA = PC) collapse to one code."""
    u = str(unit or "").upper()
    for frm, to, _factor, kind, _note in unit_map.rows:
        if kind == KIND_EQUIVALENT and frm == u:
            return to
    return u


def _type(r) -> str:
    if r.is_phantom:
        return TYPE_PHANTOM if r.has_children else TYPE_EMPTY_PHANTOM
    return TYPE_SUBASSEMBLY


def _kind(gtype: str) -> str:
    return TYPE_PHANTOM if gtype in (TYPE_PHANTOM, TYPE_EMPTY_PHANTOM) else gtype


def _singles(lines: pd.DataFrame) -> dict:
    """key -> number as given, for lines that are neither groups nor phantoms."""
    s = lines[~lines["has_children"] & ~lines["is_phantom"]]
    return {r.part: _shown(r) for r in s.itertuples(index=False)}


# --- comparing contents ----------------------------------------------------

def similarity(a: Counter, b: Counter) -> float:
    """Share of parts (by part number + unit) found in both, over the larger group."""
    if not a or not b:
        return 0.0
    return len(set(a) & set(b)) / max(len(a), len(b))


def _combo(target: Counter, pool: dict):
    """Keys of 2..MAX_COMBINE pool groups whose contents add up exactly to target."""
    if not target:
        return None
    cands = [k for k in sorted(pool) if pool[k].contents and _within(pool[k].contents, target)]
    cands = cands[:MAX_CANDIDATES]
    for n in range(2, min(MAX_COMBINE, len(cands)) + 1):
        for combo in combinations(cands, n):
            total: Counter = Counter()
            for k in combo:
                total.update(pool[k].contents)
            if _same(total, target):
                return combo
    return None


def _within(part: Counter, whole: Counter) -> bool:
    return all(k in whole and v <= whole[k] + 1e-9 for k, v in part.items())


def _same(a: Counter, b: Counter) -> bool:
    return set(a) == set(b) and all(abs(a[k] - b[k]) <= 1e-9 * max(1.0, abs(b[k])) for k in a)


def _label(key) -> str:
    part, unit = key
    return f"{part[2:] if part.startswith('M:') else part} {unit}".strip()


def _diff(m: Group, s: Group, limit: int = 6) -> str:
    items = []
    for k in sorted(set(m.contents) | set(s.contents), key=_label):
        mq, sq = m.contents.get(k), s.contents.get(k)
        if mq is None:
            items.append(f"{_label(k)} only in SAP ({sq:g})")
        elif sq is None:
            items.append(f"{_label(k)} only in Macola ({mq:g})")
        elif abs(mq - sq) > 1e-9 * max(1.0, abs(mq)):
            items.append(f"{_label(k)} qty {mq:g} vs {sq:g}")
    if not items:
        return "Contents are the same."
    more = f"; +{len(items) - limit} more" if len(items) > limit else ""
    return "; ".join(items[:limit]) + more + " (qty per one group)."


def _n_parts(g: Group) -> str:
    n = len(g.contents)
    return "no components" if n == 0 else f"{n} part" + ("s" if n != 1 else "")


def _severity(gs: list, status: str) -> str:
    if any(g.type == TYPE_EMPTY_PHANTOM and g.empty_kind == EMPTY_PHYSICAL for g in gs):
        return HIGH
    return "" if status == MATCH else REVIEW


def _row(mg: list, sg: list, status: str, detail: str) -> dict:
    notes = [f"Macola {g.number}: {n}" for g in mg for n in g.notes]
    notes += [f"SAP {g.number}: {n}" for g in sg for n in g.notes]
    if notes:
        detail = (detail + " " if detail else "") + "; ".join(notes) + "."
    return {
        "Macola group": _JOIN.join(g.description for g in mg),
        "Macola number": _JOIN.join(g.number for g in mg),
        "SAP group": _JOIN.join(g.description for g in sg),
        "SAP number": _JOIN.join(g.number for g in sg),
        "Status": status,
        "Severity": _severity(mg + sg, status),
        "Macola type": _JOIN.join(dict.fromkeys(g.type for g in mg)),
        "SAP type": _JOIN.join(dict.fromkeys(g.type for g in sg)),
        "Detail": detail.strip(),
    }


def _shown(r) -> str:
    """Number to display (plan 9.6.1): part_original, else part_raw, else the key."""
    for name in ("part_original", "part_raw", "part"):
        v = getattr(r, name, None)
        if v is not None and not (isinstance(v, float) and pd.isna(v)) and str(v).strip():
            return str(v).strip()
    return ""
