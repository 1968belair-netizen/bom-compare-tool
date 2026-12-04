"""Part-number matching cascade (plan section 4) and the Layer 2 run.

Order, each step only looks at parts the earlier steps left unmatched:

1. Exact        same matching key on both sides (dashes / SAP leading zeros
                already stripped by the loaders; numbers as given are shown).
2. Cross-reference  confirmed rows of the user's Cross-reference sheet
                (overrides.py). The main source of truth; grows each run.
3. Migration mapping  claims only, never trusted. A claim backed by BOM
                evidence (same qty/unit, and in a matched group pair when the
                parts sit in groups) becomes "Proposed – confirm". Any other
                claim is a "Mapping conflict" finding. Never applied silently.
4. Suggestions  parts left over inside a matched group pair (jacob, 2026-12-03):
                by PART TYPE (parttypes.py), not by letters alone. Same type:
                suggested, confidence from qty/unit and shared specs; a
                conflicting spec (D34 vs D38) blocks it. Different known types:
                never suggested; a High finding "Different part type in the
                same position" when they share qty/unit or a spec. Unknown
                type: the old letter-similarity rule (abbreviations written
                out first), Low at best. Groups are never suggested.
                Never auto-accepted.

Only Status "Matched" (exact or confirmed cross-reference) is used by group
matching. Proposals and suggestions go to the user, who confirms them in the
Cross-reference sheet; they count from the next run.

Every part number of either BOM appears in the result: each Macola part
exactly once; an SAP part once, plus any mapping-conflict rows naming it.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher

import pandas as pd

from . import parttypes
from .groups import GroupResult, _shown, canonical_unit, match_groups_detailed
from .normalize import normalize_part
from .units import UnitMap

PART_MATCH_COLUMNS = [
    "Macola part", "SAP part", "Method", "Confidence", "Status", "Detail",
    "Macola number as given", "SAP number as given",
]

EXACT = "Exact"
CROSSREF = "Cross-reference"
MAPPING = "Migration mapping"
SUGGESTION = "Suggestion"

MATCHED = "Matched"
PROPOSED = "Proposed – confirm"
SUGGESTED = "Suggested – confirm"
MAPPING_CONFLICT = "Mapping conflict"
CROSSREF_CONFLICT = "Cross-reference conflict"
ONLY_MACOLA = "Only in Macola"
ONLY_SAP = "Only in SAP"

STATUS_ORDER = [MAPPING_CONFLICT, CROSSREF_CONFLICT, PROPOSED, SUGGESTED,
                ONLY_MACOLA, ONLY_SAP, MATCHED]

DESC_SIMILAR = 0.6  # description ratio that counts as "similar"
DESC_MIN_WITH_QTY = 0.3  # lowest ratio suggested when qty and unit agree


@dataclass
class Layer2Result:
    parts: pd.DataFrame  # PART_MATCH_COLUMNS
    groups: pd.DataFrame  # groups.GROUP_MAP_COLUMNS
    group_detail: GroupResult
    findings: list = None  # anomaly dicts: Different part type in the same position


def run_layer2(macola: pd.DataFrame, sap: pd.DataFrame, crossref=None, mapping=None,
               unit_map: UnitMap | None = None, sap_all_lines: pd.DataFrame | None = None,
               vocab: parttypes.Vocabulary | None = None, rejected: set | None = None) -> Layer2Result:
    """Confirmed matches -> group map -> mapping claims and suggestions.

    crossref: an overrides.Overrides (confirmed rows only are used), or a frame /
    list of (macola, sap) pairs already confirmed. mapping: frame or pair list
    from overrides.read_mapping (claims only). sap_all_lines: every SAP line (sap may leave out
    other-model phantoms), searched for physical twins of empty phantoms.
    """
    unit_map = unit_map or UnitMap()
    confirmed = match_parts(macola, sap, crossref=crossref, unit_map=unit_map)
    gres = match_groups_detailed(macola, sap, confirmed, unit_map, sap_all_lines=sap_all_lines)
    parts = match_parts(macola, sap, crossref=crossref, mapping=mapping,
                        group_result=gres, unit_map=unit_map, vocab=vocab, rejected=rejected)
    return Layer2Result(parts=parts, groups=gres.table, group_detail=gres,
                        findings=list(parts.attrs.get("findings", [])))


DIFFERENT_TYPE = "Different part type in the same position"


def match_parts(macola: pd.DataFrame, sap: pd.DataFrame, crossref=None, mapping=None,
                group_result: GroupResult | None = None,
                unit_map: UnitMap | None = None, vocab: parttypes.Vocabulary | None = None,
                rejected: set | None = None) -> pd.DataFrame:
    """Part match table; findings (Different part type in the same position) in table.attrs['findings'].
    rejected: (Macola key, SAP key) pairs from the 'Rejected matches' sheet; never proposed or suggested."""
    unit_map = unit_map or UnitMap()
    rejected = set(rejected or ())
    vocab = vocab or parttypes.default()
    findings: list = []
    m_info, s_info = _part_info(macola, unit_map), _part_info(sap, unit_map)
    m_left, s_left = set(m_info), set(s_info)
    rows: list = []

    def add(mk, sk, method, conf, status, detail):
        rows.append({
            "Macola part": mk or "", "SAP part": sk or "", "Method": method,
            "Confidence": conf, "Status": status, "Detail": detail,
            "Macola number as given": m_info[mk]["raw"] if mk in m_info else (mk or ""),
            "SAP number as given": s_info[sk]["raw"] if sk in s_info else (sk or ""),
        })

    # 1. Exact.
    for k in sorted(m_left & s_left):
        raw_m, raw_s = m_info[k]["raw"], s_info[k]["raw"]
        note = "" if raw_m == raw_s == k else f"Same after removing dashes / leading zeros ({raw_m} = {raw_s})."
        add(k, k, EXACT, "High", MATCHED, note)
    m_left -= set(s_info)
    s_left -= set(m_info)

    # 2. Cross-reference (user confirmed).
    for mk, sk in _pairs(crossref):
        mk, sk = _find(mk, m_info), _find(sk, s_info)
        if not mk or not sk:
            continue  # rows for other models
        if mk in m_left and sk in s_left:
            add(mk, sk, CROSSREF, "Confirmed by user", MATCHED, "")
            m_left.discard(mk)
            s_left.discard(sk)
        elif (mk, sk) not in {(r["Macola part"], r["SAP part"]) for r in rows}:
            taken = mk if mk not in m_left else sk
            add(mk if mk in m_left else "", sk if sk in s_left else "", CROSSREF, "",
                CROSSREF_CONFLICT,
                f"Cross-reference says {mk} = {sk}, but {taken} is already matched; not used.")
            m_left.discard(mk)  # the conflict row accounts for the unmatched side
            s_left.discard(sk)

    matched_m = {r["Macola part"]: r["SAP part"] for r in rows if r["Status"] == MATCHED}
    matched_s = {v: k for k, v in matched_m.items()}

    # Group membership, for mapping evidence and suggestions.
    pair_of_m, pair_of_s, pair_list = {}, {}, []
    if group_result is not None:
        m_parent = _group_parents(macola, set(group_result.macola_groups))
        s_parent = _group_parents(sap, set(group_result.sap_groups))
        for i, (mkeys, skeys) in enumerate(group_result.pairs):
            pair_list.append((mkeys, skeys))
            for p, gs in m_parent.items():
                if gs & set(mkeys):
                    pair_of_m.setdefault(p, set()).add(i)
            for p, gs in s_parent.items():
                if gs & set(skeys):
                    pair_of_s.setdefault(p, set()).add(i)
    else:
        m_parent, s_parent = {}, {}

    # 3. Migration mapping claims.
    for mk_raw, sk_raw in _pairs(mapping):
        mk, sk = _find(mk_raw, m_info), _find(sk_raw, s_info)
        if not mk:
            continue  # claim about a part not on this Macola BOM
        claim = f"Mapping says {m_info[mk]['raw']} → {sk_raw}."
        if mk in matched_m:
            if matched_m[mk] != sk:
                add(mk, sk or str(sk_raw), MAPPING, "", MAPPING_CONFLICT,
                    f"{claim} But {mk} is matched to {matched_m[mk]} "
                    f"({'exact number' if matched_m[mk] == mk else 'cross-reference'}).")
            continue
        if not sk:
            add(mk, str(sk_raw), MAPPING, "", MAPPING_CONFLICT, f"{claim} That part is not on this SAP BOM.")
            m_left.discard(mk)
            continue
        if sk in matched_s:
            add(mk, sk, MAPPING, "", MAPPING_CONFLICT, f"{claim} But {sk} is already matched to {matched_s[sk]}.")
            m_left.discard(mk)
            continue
        if (mk, sk) in rejected:
            continue  # Jacob rejected this pair ('Rejected matches')
        if mk not in m_left or sk not in s_left:
            add(mk, sk, MAPPING, "", MAPPING_CONFLICT, f"{claim} One of the parts is already claimed.")
            continue
        problems = []
        if not _same_qty_unit(m_info[mk], s_info[sk], unit_map):
            problems.append(f"quantity/unit differ ({_qty_text(m_info[mk])} vs {_qty_text(s_info[sk])})")
        in_m, in_s = mk in m_parent, sk in s_parent
        if group_result is not None and (in_m or in_s):
            if not (pair_of_m.get(mk, set()) & pair_of_s.get(sk, set())):
                problems.append("they are not in matching groups")
        if problems:
            add(mk, sk, MAPPING, "", MAPPING_CONFLICT, f"{claim} Conflicts with the BOMs: " + "; ".join(problems) + ".")
        else:
            add(mk, sk, MAPPING, "Medium", PROPOSED,
                f"{claim} Same quantity and unit; confirm in the Cross-reference sheet.")
        m_left.discard(mk)
        s_left.discard(sk)

    # 3b. Label suggestions (jacob 2026-12-04): pairs Jacob named, and SAP 5000xxxxx items whose
    # description is word for word a Macola description (spacing and case ignored). High, never accepted.
    for mk_raw, sk_raw, why in [(m, s_, "pair named by Jacob (labels)") for m, s_ in KNOWN_LABEL_PAIRS]:
        mk, sk = _find(mk_raw, m_info), _find(sk_raw, s_info)
        if mk and sk and mk in m_left and sk in s_left and (mk, sk) not in rejected:
            add(mk, sk, SUGGESTION, "High", SUGGESTED, f"Suggested: {why}; confirm in the Cross-reference sheet.")
            m_left.discard(mk)
            s_left.discard(sk)
    by_desc: dict = {}
    for mk in sorted(m_left):
        by_desc.setdefault(_same_text(m_info[mk]["desc"]), []).append(mk)
    for sk in sorted(s_left):
        if not SAP_LABEL_NUMBER.match(sk.lstrip("0")):
            continue
        key = _same_text(s_info[sk]["desc"])
        cands = [mk for mk in by_desc.get(key, []) if mk in m_left and (mk, sk) not in rejected] if key else []
        if len(cands) == 1:
            mk = cands[0]
            add(mk, sk, SUGGESTION, "High", SUGGESTED,
                f"Same description word for word ('{m_info[mk]['desc']}'); confirm in the Cross-reference sheet.")
            m_left.discard(mk)
            s_left.discard(sk)

    # 4. Suggestions inside matched group pairs.
    if group_result is not None:
        cands = []
        for i, (mkeys, skeys) in enumerate(pair_list):
            ms = [p for p in m_left if i in pair_of_m.get(p, ())]
            ss = [p for p in s_left if i in pair_of_s.get(p, ())]
            for mk in ms:
                for sk in ss:
                    if (mk, sk) in rejected:
                        continue
                    score = _suggest_score(m_info[mk], s_info[sk], unit_map, vocab)
                    if score:
                        cands.append((-score[0], mk, sk, score[1], score[2], mkeys, skeys))
        for _neg, mk, sk, conf, why, mkeys, skeys in sorted(cands):
            if mk in m_left and sk in s_left:
                where = f"group {'; '.join(mkeys)} ↔ {'; '.join(skeys)}"
                add(mk, sk, SUGGESTION, conf, SUGGESTED, f"Same position in {where}; {why}.")
                m_left.discard(mk)
                s_left.discard(sk)
        # 4b. Different known part types left in the same group pair (never suggested).
        diff = []
        for i, (mkeys, skeys) in enumerate(pair_list):
            for mk in [p for p in m_left if i in pair_of_m.get(p, ())]:
                for sk in [p for p in s_left if i in pair_of_s.get(p, ())]:
                    hit = _different_type(m_info[mk], s_info[sk], unit_map, vocab)
                    if hit:
                        diff.append((hit[0], mk, sk, hit[1], mkeys, skeys))
        used_m, used_s = set(), set()
        for _rank, mk, sk, why, mkeys, skeys in sorted(diff):
            if mk in used_m or sk in used_s:
                continue
            used_m.add(mk)
            used_s.add(sk)
            m, s = m_info[mk], s_info[sk]
            findings.append({
                "source": "Macola", "type": DIFFERENT_TYPE, "severity": "High", "part": mk,
                "description": m["desc"], "line_id": m["line_id"],
                "detail": (f"Macola {m['raw']} '{m['desc']}' ({m['type']}) and SAP {s['raw']} '{s['desc']}' "
                           f"({s['type']}) are left over in the same position (group {'; '.join(mkeys)} ↔ "
                           f"{'; '.join(skeys)}); {why}. Not suggested as a match."),
            })

    # 5. Leftovers.
    for mk in sorted(m_left):
        add(mk, "", "", "", ONLY_MACOLA, "")
    for sk in sorted(s_left):
        add("", sk, "", "", ONLY_SAP, "")

    table = pd.DataFrame(rows, columns=PART_MATCH_COLUMNS)
    table["_o"] = table["Status"].map(STATUS_ORDER.index)
    table = (table.sort_values(["_o", "Macola part", "SAP part"], kind="stable")
             .drop(columns="_o").reset_index(drop=True))
    table.attrs["findings"] = findings
    return table


# --- helpers ---------------------------------------------------------------

def _part_info(lines: pd.DataFrame, unit_map: UnitMap) -> dict:
    """key -> raw number, description, total extended qty per canonical unit."""
    out: dict = {}
    for r in lines.itertuples(index=False):
        d = out.setdefault(r.part, {"raw": str(_shown(r)), "desc": "", "qty": Counter(), "line_id": int(r.line_id)})
        if not d["desc"] and r.description:
            d["desc"] = str(r.description)
        if not bool(getattr(r, "is_inactive", False)):
            d["qty"][canonical_unit(r.unit, unit_map)] += float(r.qty_extended or 0.0)
    return out


def _group_parents(lines: pd.DataFrame, group_keys: set) -> dict:
    """part -> set of group keys of every group ancestor of any of its lines."""
    by_id = {int(r.line_id): r for r in lines.itertuples(index=False)}
    out: dict = {}
    for r in lines.itertuples(index=False):
        pid = r.parent_line_id
        while pid is not None and not pd.isna(pid):
            parent = by_id[int(pid)]
            if parent.part in group_keys:
                out.setdefault(r.part, set()).add(parent.part)
            pid = parent.parent_line_id
    return out


def _pairs(source) -> list:
    """(macola, sap) pairs from None, a list of pairs, or a frame (first two columns)."""
    if source is None:
        return []
    if hasattr(source, "confirmed_crossref"):  # overrides.Overrides: confirmed rows only
        source = source.confirmed_crossref()
    if isinstance(source, pd.DataFrame):
        if source.empty:
            return []
        source = list(zip(source.iloc[:, 0], source.iloc[:, 1]))
    out = []
    for m, s in source:
        m, s = _text(m), _text(s)
        if m and s:
            out.append((m, s))
    return out


def _text(v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    return normalize_part(v)


def _find(value: str, info: dict) -> str:
    """Matching key in info for a user-typed number (dashes / leading zeros tolerated)."""
    for cand in (normalize_part(value),
                 normalize_part(value, strip_dashes=True),
                 normalize_part(value, strip_dashes=True, strip_leading_zeros=True)):
        if cand in info:
            return cand
    return ""


# jacob 2026-12-04 (4PE-12 review): label pairs to suggest (Macola number, SAP number)
KNOWN_LABEL_PAIRS = [("963-7000-03", "500070631"), ("996-0023-01", "500070646"), ("996-0001-01", "500070639")]
SAP_LABEL_NUMBER = re.compile(r"^5000\d{5}$")


def _same_text(desc) -> str:
    """Description for a word-for-word comparison: case and all spacing ignored."""
    return re.sub(r"\s+", "", str(desc or "")).upper()


def _same_qty_unit(a: dict, b: dict, unit_map: UnitMap) -> bool:
    qa, qb = a["qty"], b["qty"]
    if set(qa) != set(qb):
        return False
    return all(abs(qa[u] - qb[u]) <= 1e-9 * max(1.0, abs(qa[u])) for u in qa)


def _qty_text(info: dict) -> str:
    return " + ".join(f"{q:g} {u}" for u, q in info["qty"].items()) or "0"


_WORDS = re.compile(r"[A-Z0-9]+")


def desc_similarity(a: str, b: str) -> float:
    """0..1, case/punctuation-insensitive, word order ignored."""
    wa = " ".join(sorted(_WORDS.findall(str(a or "").upper())))
    wb = " ".join(sorted(_WORDS.findall(str(b or "").upper())))
    if not wa or not wb:
        return 0.0
    return SequenceMatcher(None, wa, wb).ratio()


def _typed(info: dict, vocab) -> None:
    if "type" not in info:
        info["type"] = vocab.part_type(info["desc"])
        info["specs"] = parttypes.specs(info["desc"])


def _suggest_score(m: dict, s: dict, unit_map: UnitMap, vocab: parttypes.Vocabulary | None = None):
    """(score, confidence, reason) or None. Part type first; letters only when a type is unknown."""
    vocab = vocab or parttypes.default()
    _typed(m, vocab)
    _typed(s, vocab)
    tm, ts = m["type"], s["type"]
    if vocab.is_group(tm) or vocab.is_group(ts):
        return None  # groups are matched by contents on the Group map
    if parttypes.spec_conflicts(m["specs"], s["specs"]):
        return None  # e.g. bore D34 vs D38: never the same part
    same = _same_qty_unit(m, s, unit_map)
    shared = parttypes.shared_specs(m["specs"], s["specs"])
    sim = desc_similarity(vocab.expand(m["desc"]), vocab.expand(s["desc"]))
    desc = f"'{m['desc']}' / '{s['desc']}'"
    if tm and ts:
        if tm != ts:
            return None
        conf = "High" if same and shared else "Medium" if same or shared else "Low"
        bits = [f"same part type ({tm})"] + (["same quantity and unit"] if same else
                                             [f"quantity/unit differ ({_qty_text(m)} vs {_qty_text(s)})"])
        if shared:
            bits.append("shared spec " + ", ".join(shared))
        return 3 + same + 0.5 * bool(shared) + 0.1 * sim, conf, "; ".join(bits) + f"; {desc}"
    # a part type is unknown: letters (abbreviations written out), Low at best
    why = f"part type unknown; description {sim:.0%} similar after writing out abbreviations ({desc})"
    if same and sim >= DESC_MIN_WITH_QTY:
        return 1 + sim, "Low", "same quantity and unit; " + why
    if sim >= DESC_SIMILAR:
        return sim, "Low", f"quantity/unit differ ({_qty_text(m)} vs {_qty_text(s)}); " + why
    return None


def _different_type(m: dict, s: dict, unit_map: UnitMap, vocab) -> tuple | None:
    """(rank, reason) when both types are known, differ, and the parts share qty/unit or a spec."""
    _typed(m, vocab)
    _typed(s, vocab)
    tm, ts = m["type"], s["type"]
    if not tm or not ts or tm == ts or vocab.is_group(tm) or vocab.is_group(ts):
        return None
    shared = parttypes.shared_specs(m["specs"], s["specs"])
    same = _same_qty_unit(m, s, unit_map)
    if not shared and not same:
        return None
    bits = (["shared spec " + ", ".join(shared)] if shared else []) + (["same quantity and unit"] if same else [])
    return (0 if shared else 1, "; ".join(bits))
