"""Order issues: phantoms on the SAP order that belong to a different model.

The real 4HTE-15 order carried 12 housing phantoms for other models (4JTEU-15L,
4HTEU-20L, ...), each with 4 pistons. Those lines are an order problem, not a
BOM difference, so the report groups them as one High finding per phantom and
keeps them out of the part comparison (they stay on 'All lines' and 'Side by side').

Rule (jacob, 2026-12-03, revised the same afternoon): an SAP phantom whose
description names a model, and none of the models it names is the model being
compared, is an "other-model phantom". A model name is a family of 2-5 letters
(optionally a leading digit), a dash and a size, plus an optional letter suffix:
4HTE-15, 4HTEU-20L, 4JTEU-15LK, TST-200. Names match only EXACTLY, after removing
spaces, dashes and the SAP suffix "K" (4HTE-15K = 4HTE-15). 4HTEU-15 is NOT
4HTE-15, and 4HTE-15L is not 4HTE-15. Exceptions are listed by the user in the
"Model equivalences" table on the Run info sheet (empty by default, read back
from the previous report). A phantom whose description names no model is never
flagged.

Groups without special procurement 50 (jacob 2026-12-04, real 4PE-12-2NU-0D vs SAP
100035061): change 500000037826 added eight "Reman Housing <model>" groups to the family
BOM with Assembly = X but no special procurement 50 and no selection rule. So the check
no longer depends on procurement 50: ANY group or assembly (a phantom, or a line with
components under it) whose description names a model is judged the same way.

- Names only other models: "Other-model group on the SAP BOM" (one High finding per
  group; a procurement-50 phantom keeps its old name "Other-model phantom (order issue)").
- Names this model but is a different kind of group: "Variant group without selection
  rule: <description>" (High). Only on a master / family BOM (CS12), where selection rules
  exist; on a production order the order already picked the variant. "A different kind" =
  all three of: (1) a group of the same kind (description without the model name, e.g.
  "REMAN HOUSING") exists for another model on the BOM, so it is one of a per-model set;
  (2) the description has a word that no Macola line of this model has (abbreviations
  written out, e.g. HSG = housing), e.g. "Reman"; (3) the line has no object dependency
  when the export shows one.
Contents of both kinds stay out of the part comparison (line counts kept), and Layer 1
quantity rows that match only because the groups were left out are relabelled
"Qty differs (explained by <n> groups without rules)" (explain_quantities).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pandas as pd

OTHER_MODEL = "Other-model phantom (order issue)"
OTHER_MODEL_MATCH = "Other-model phantom with contents matching this model's group"  # Layer 2, groups.py
OTHER_MODEL_GROUP = "Other-model group on the SAP BOM"
VARIANT_GROUP = "Variant group without selection rule"
EXPLAINED_PREFIX = "Qty differs (explained by"
KIND_PHANTOM, KIND_GROUP, KIND_VARIANT = "phantom", "group", "variant"
# words that say nothing about the kind of group
_KIND_STOP = {"GROUP", "GRP", "ASSY", "ASSEMBLY", "KIT", "SET", "FOR", "AND", "WITH", "THE", "PARTS", "PART"}

MODEL_TOKEN = re.compile(r"(?<![A-Z0-9])(\d?\s?[A-Z]{2,5})\s*-\s*(\d{1,3})([A-Z]{0,3})(?![A-Z0-9])")

# A model range in a description, e.g. "4VC-…to 4NC-12.2", "4VC..4NC-12", "4VE-7 TO 4NE-20" (jacob 2026-12-04)
RANGE_TOKEN = re.compile(
    r"(?<![A-Z0-9])(\d)([A-Z]{1,5})(?:\s*-\s*(\d{1,3}(?:\.\d)?)[A-Z]{0,3})?\s*-?\s*"
    r"(?:(?:…|\.{2,3})\s*(?:TO\s+)?|TO\s+)(\d)([A-Z]{1,5})\s*-\s*(\d{1,3}(?:\.\d)?)[A-Z]{0,3}(?![A-Z0-9])")
OWN_KEY = re.compile(r"^(\d)([A-Z]+?)(\d{1,3})")
MODEL_RANGE_CHECK = "Model range – check"
RANGE_INSIDE, RANGE_OUTSIDE, RANGE_UNKNOWN = "inside", "outside", "unknown"

MODEL_EQUIVALENCES = "Model equivalences"  # section on the Run info sheet
EQUIV_HEADER = ("Model on the SAP order", "Same model as")


@dataclass
class OtherModelPhantom:
    line_id: int
    part: str
    number: str
    description: str
    model: str  # the model name(s) found in the description
    line_ids: set = field(default_factory=set)  # the phantom and every line under it
    kind: str = KIND_PHANTOM  # phantom (procurement 50), group (other model, not 50), variant (this model)
    change: str = ""  # CS12 change number that added the line ('' when the export has none)
    valid_from: str = ""  # CS12 valid-from date as text
    explained: list = field(default_factory=list)  # parts whose quantity difference this group explains

    @property
    def line_count(self) -> int:
        return len(self.line_ids)

    @property
    def label(self) -> str:
        """Finding type on 'Anomalies' / role on 'All lines'."""
        return {KIND_GROUP: OTHER_MODEL_GROUP, KIND_VARIANT: VARIANT_GROUP}.get(self.kind, OTHER_MODEL)

    @property
    def finding(self) -> str:
        """Finding text, e.g. 'Variant group without selection rule: Reman Housing 4PE-12'."""
        if self.kind == KIND_VARIANT:
            return f"{VARIANT_GROUP}: {self.description}"
        return self.label

    @property
    def without_rule(self) -> bool:
        """Group found without procurement 50 (other-model group or variant group)."""
        return self.kind in (KIND_GROUP, KIND_VARIANT)

    @property
    def change_text(self) -> str:
        if not self.change and not self.valid_from:
            return ""
        return f"added by change {self.change or '(no number)'} valid from {self.valid_from or '(no date)'}"


def requires_digit(own: set) -> bool:
    """The family's model pattern (jacob 2026-12-04): when the compared model starts with a digit
    (4PE-12, 4HTEU-20L), only tokens that start with a digit are models; 'VGA-110A' is a terminal type."""
    return any(k[:1].isdigit() for k in own)


def model_ranges(text: str) -> list[tuple]:
    """Model ranges in text: (as written, start digit, start letters, start size or None, end digit,
    end letters, end size)."""
    out = []
    for m in RANGE_TOKEN.finditer(str(text or "").upper()):
        out.append((m.group(0).strip(), m.group(1), m.group(2), float(m.group(3)) if m.group(3) else None,
                    m.group(4), m.group(5), float(m.group(6))))
    return out


def _without_ranges(text: str) -> str:
    return RANGE_TOKEN.sub(" ", str(text or "").upper())


def range_position(rng: tuple, own: set) -> str:
    """Is a compared model inside the range? 'inside', 'outside' or 'unknown'.

    The models of a range are ordered by cylinder count (the leading digit) and the first letter of
    the family, between the two end letters (V…N covers V, T, P, N); at an end letter the size decides.
    When the two ends have a different cylinder count, or no compared model can be read, the order
    can't be determined: 'unknown' (finding 'Model range – check', contents compared normally).
    """
    _w, d1, l1, s1, d2, l2, s2 = rng
    parsed = [m for m in (OWN_KEY.match(k) for k in own) if m]
    if d1 != d2 or not parsed:
        return RANGE_UNKNOWN
    a, b = l1[0], l2[0]
    lo, hi = sorted((a, b))
    for m in parsed:
        digit, letter, size = m.group(1), m.group(2)[0], float(m.group(3))
        if digit != d1:
            continue
        if a == b == letter:
            if (s1 is None or size >= s1) and size <= s2:
                return RANGE_INSIDE
        elif lo < letter < hi:
            return RANGE_INSIDE
        elif letter == a and (s1 is None or size >= s1):
            return RANGE_INSIDE
        elif letter == b and size <= s2:
            return RANGE_INSIDE
    return RANGE_OUTSIDE


def model_keys(text: str, digit: bool = False) -> list[tuple[str, str]]:
    """(match key, as written) for each model name in text. Key: no spaces or dashes, SAP suffix K removed.
    digit: only tokens starting with a digit count (requires_digit). Model ranges are left out (model_ranges)."""
    out = []
    for m in MODEL_TOKEN.finditer(_without_ranges(text)):
        if digit and not m.group(1).strip()[:1].isdigit():
            continue
        family, size, suffix = re.sub(r"\s", "", m.group(1)), m.group(2), m.group(3)
        if suffix.endswith("K"):
            suffix = suffix[:-1]
        out.append((f"{family}{size}{suffix}", re.sub(r"\s", "", m.group(0))))
    return out


def model_key(text: str) -> str:
    """Key of one model name typed by the user (first model in the text, else the text without spaces/dashes)."""
    keys = model_keys(text)
    if keys:
        return keys[0][0]
    return re.sub(r"[\s-]", "", str(text or "").upper())


def own_models(*names, equivalences=()) -> set:
    """Match keys of the model being compared (Macola model, SAP header texts) plus the user's equivalences."""
    own = {k for name in names for k, _ in model_keys(name)}
    pairs = [(model_key(a), model_key(b)) for a, b in equivalences or () if str(a or "").strip()
             and str(b or "").strip()]
    changed = True
    while changed:  # an equivalence can chain (A = B, B = own model)
        changed = False
        for a, b in pairs:
            if (a in own) != (b in own):
                own |= {a, b}
                changed = True
    return own


def equivalences_from_run_info(frame) -> list[tuple[str, str]]:
    """Pairs typed under 'Model equivalences' on a previous report's Run info sheet (Item / Value columns)."""
    if frame is None or frame.empty or "Item" not in frame.columns:
        return []
    items = [str(v or "").strip() for v in frame["Item"]]
    values = [str(v or "").strip() for v in frame.get("Value", [""] * len(items))]
    if MODEL_EQUIVALENCES not in items:
        return []
    out = []
    for a, b in list(zip(items, values))[items.index(MODEL_EQUIVALENCES) + 1:]:
        if (a, b) == EQUIV_HEADER:
            continue
        if a and b:
            out.append((a, b))
    return out


def kind_text(description: str) -> str:
    """The description without its model names, upper case, single spaces: 'REMAN HOUSING R1'."""
    t = MODEL_TOKEN.sub(" ", _without_ranges(description))
    return " ".join(re.sub(r"[^A-Z0-9 ]", " ", t).split())


def kind_words(description: str) -> set:
    """Words of 3+ letters that describe the kind of group (no model names, no generic words)."""
    return {w for w in re.findall(r"[A-Z]{3,}", kind_text(description)) if w not in _KIND_STOP}


def macola_words(descriptions, vocab=None) -> set:
    """Every word of 3+ letters in the Macola descriptions, also with abbreviations written out."""
    out: set = set()
    for d in descriptions:
        out |= set(re.findall(r"[A-Z]{3,}", str(d or "").upper()))
        if vocab is not None:
            out |= set(re.findall(r"[A-Z]{3,}", vocab.expand(d).upper()))
    return out


def _item_info(items) -> dict:
    """line_id -> (change number, valid-from text, has object dependency) from a CS12 item table."""
    if items is None or getattr(items, "empty", True):
        return {}
    out = {}
    for r in items.itertuples(index=False):
        vf = getattr(r, "valid_from", None)
        vf_text = "" if vf is None or (isinstance(vf, float) and pd.isna(vf)) else (
            vf.strftime("%m/%d/%Y") if hasattr(vf, "strftime") else str(vf))
        out[int(r.line_id)] = (str(getattr(r, "change_from", "") or ""), vf_text, bool(getattr(r, "has_od", False)))
    return out


def base_load_change(info: dict) -> str:
    """The change number of the BOM's original load: the one with the earliest valid-from date, when the BOM
    has at least two change numbers with dates ('' otherwise). E.g. 500000037576 (07/01/2026) on the 4PE-12
    family BOM, before 500000037826 (08/01/2026) added the reman groups."""
    import datetime as _dt
    dated = {}
    for change, valid, _od in info.values():
        if not change or not valid:
            continue
        try:
            d = _dt.datetime.strptime(valid, "%m/%d/%Y").date()
        except ValueError:
            continue
        dated[change] = min(d, dated.get(change, d))
    if len(dated) < 2:
        return ""
    return min(dated, key=lambda c: (dated[c], c))


def find_other_model_phantoms(sap_lines: pd.DataFrame, own: set, *, items=None, macola_descriptions=None,
                              master_bom: bool = False, vocab=None, macola_parts=None,
                              macola_group_descriptions=None) -> list[OtherModelPhantom]:
    """Top-most SAP groups naming only other models (and, on a master BOM, this model's variant
    groups), with every line under them.

    A group is a phantom or any line with components under it (jacob 2026-12-04: special
    procurement 50 is not needed). items: CS12 item table (change number, valid-from, object
    dependency). macola_descriptions: this model's Macola descriptions (variant check, rule 2).

    Never flagged (jacob 2026-12-04, 4PE-12 rerun: 34362021 'Motor fixing 4VC-10.2,4PC-10.2,4NC-20.' is
    Macola group 343620-21 on this model):
    - a group whose number (matching key) is on this model's Macola BOM (macola_parts): compared normally;
    - on a master BOM, a group from the original load (base_load_change): only groups added later without
      selection rules are flagged.
    """
    if not own or sap_lines.empty:
        return []
    kids: dict = {}
    for _, r in sap_lines.iterrows():
        p = r["parent_line_id"]
        if p is not None and not pd.isna(p):
            kids.setdefault(int(p), []).append(int(r["line_id"]))
    info = _item_info(items)
    own_first = sorted(own)[0]
    on_macola = {str(k) for k in (macola_parts or ())}
    # jacob 2026-12-18 (4DES-7): a SAP group named 'Housing 4DE-5 / 4DE-7' is this model's housing when a Macola
    # line on this BOM is named for the same models ('GRP,HSG,CE3,4DE-5/4DE-7'): never classified as another model
    macola_model_sets = {frozenset(k for k, _ in model_keys(d, requires_digit(own)))
                         for d in (macola_group_descriptions or ())} - {frozenset()}
    base = base_load_change(info) if master_bom else ""

    def kept(r) -> bool:
        """True when this group is never classified (same group on Macola, or from the original load)."""
        if str(r["part"]) in on_macola:
            return True
        keys = frozenset(k for k, _ in model_keys(r["description"], requires_digit(own)))
        if keys and keys in macola_model_sets and not (keys & own) and not model_ranges(r["description"]):
            return True
        return bool(base) and info.get(int(r["line_id"]), ("", "", False))[0] == base

    def subtree_of(lid):
        out, stack = set(), [lid]
        while stack:
            cur = stack.pop()
            out.add(cur)
            stack.extend(kids.get(cur, []))
        return out

    def make(r, keys, kind, ids):
        lid = int(r["line_id"])
        change, valid, _od = info.get(lid, ("", "", False))
        return OtherModelPhantom(
            line_id=lid, part=str(r["part"]),
            number=str(r.get("part_original", "") or r.get("part_raw", "") or r["part"]),
            description=str(r["description"]),
            model=", ".join(dict.fromkeys(w for _, w in keys)), line_ids=ids, kind=kind,
            change=change, valid_from=valid)

    digit = requires_digit(own)
    rows = list(sap_lines.sort_values("line_id").iterrows())
    is_group = {int(r["line_id"]): bool(r["is_phantom"]) or int(r["line_id"]) in kids for _, r in rows}
    found, covered = [], set()
    own_candidates = []
    for _, r in rows:
        lid = int(r["line_id"])
        if not is_group[lid] or lid in covered or kept(r):
            continue
        keys = model_keys(r["description"], digit)
        ranges = model_ranges(r["description"])
        if not keys and not ranges:
            continue
        where = [range_position(g, own) for g in ranges]
        if any(k in own for k, _ in keys) or RANGE_INSIDE in where:
            own_candidates.append((r, keys or [(own_first, g[0]) for g in ranges[:1]]))
            continue
        if RANGE_UNKNOWN in where:
            continue  # 'Model range – check' (range_checks); compared normally
        keys = keys + [("", g[0]) for g in ranges]
        ids = subtree_of(lid)
        covered |= ids
        found.append(make(r, keys, KIND_PHANTOM if bool(r["is_phantom"]) else KIND_GROUP, ids))

    if master_bom and macola_descriptions is not None and own_candidates:
        other_kinds = {kind_text(p.description) for p in found}
        known = macola_words(macola_descriptions, vocab)
        for r, keys in own_candidates:
            lid = int(r["line_id"])
            if lid in covered or info.get(lid, ("", "", False))[2] or kept(r):
                continue
            if kind_text(r["description"]) not in other_kinds:
                continue
            if not (kind_words(r["description"]) - known):
                continue
            ids = subtree_of(lid) - covered
            covered |= ids
            found.append(make(r, keys, KIND_VARIANT, ids))

    # jacob 2026-12-04 (4PE-12 rerun): the same change also added reman heads, housing covers and valves.
    # Any other line added by the same change (number and valid-from) whose description carries a word
    # that marked those groups and that Macola doesn't have (e.g. REMAN) is one of them, with or
    # without a model name, unless it has an object dependency.
    if master_bom and macola_descriptions is not None and found:
        known = macola_words(macola_descriptions, vocab)
        signature: dict = {}
        for p in found:
            if p.without_rule and p.change:
                signature.setdefault((p.change, p.valid_from), set()).update(kind_words(p.description) - known)
        for _, r in rows if signature else []:
            lid = int(r["line_id"])
            change, valid, od = info.get(lid, ("", "", False))
            words = signature.get((change, valid))
            if lid in covered or od or not words or not (kind_words(r["description"]) & words) or kept(r):
                continue
            keys = model_keys(r["description"], digit)
            ranges = model_ranges(r["description"])
            where = [range_position(g, own) for g in ranges]
            other = (keys or ranges) and not any(k in own for k, _ in keys) and not (set(where) - {RANGE_OUTSIDE})
            ids = subtree_of(lid) - covered
            covered |= ids
            found.append(make(r, keys + [("", g[0]) for g in ranges], KIND_GROUP if other else KIND_VARIANT, ids))
    found.sort(key=lambda p: p.line_id)
    return found


def range_checks(sap_lines: pd.DataFrame, own: set, skip=()) -> list[dict]:
    """Review findings 'Model range – check' for SAP groups whose description names a model range
    whose order can't be determined. Their contents are compared normally (jacob 2026-12-04)."""
    if not own or sap_lines.empty:
        return []
    skip = set(skip)
    out = []
    for _, r in sap_lines.sort_values("line_id").iterrows():
        lid = int(r["line_id"])
        if lid in skip:
            continue
        unknown = [g[0] for g in model_ranges(r["description"]) if range_position(g, own) == RANGE_UNKNOWN]
        if unknown:
            out.append({"source": "SAP", "type": MODEL_RANGE_CHECK, "severity": "Review", "part": str(r["part"]),
                        "description": str(r["description"]), "line_id": lid,
                        "detail": (f"Model range {', '.join(unknown)}: can't tell whether the compared model is "
                                   "inside it, so it is compared normally. Check it belongs to this model.")})
    return out


def other_model_line_ids(phantoms: list[OtherModelPhantom]) -> set:
    return set().union(*(p.line_ids for p in phantoms)) if phantoms else set()


def anomalies(phantoms: list[OtherModelPhantom], sap_lines: pd.DataFrame) -> list[dict]:
    """One High anomaly per other-model phantom / group and per variant group without selection rule."""
    path = dict(zip(sap_lines["line_id"].astype(int), sap_lines["path"])) if not sap_lines.empty else {}
    out = []
    for p in phantoms:
        if p.kind == KIND_PHANTOM:
            detail = (f"Model {p.model} on this order: {p.line_count} line(s) (the phantom and everything under "
                      f"it). Not compared; listed on 'All lines' and 'Side by side'.")
        elif p.kind == KIND_GROUP:
            detail = (f"Group for model {p.model} on this SAP BOM (no special procurement 50, no selection rule): "
                      f"{p.line_count} line(s) (the group and everything under it). Not compared; listed on "
                      "'All lines' and 'Side by side'.")
        else:
            detail = (f"Group for this model ({p.model}) but a different kind, with no selection rule, so every "
                      f"variant gets it: {p.line_count} line(s) (the group and everything under it). Not "
                      "compared; listed on 'All lines' and 'Side by side'.")
        if p.change_text:
            detail += f" {p.change_text[0].upper()}{p.change_text[1:]}."
        if p.explained:
            detail += (f" Explains the quantity difference of {len(p.explained)} part(s): "
                       f"{', '.join(p.explained[:12])}{' …' if len(p.explained) > 12 else ''}.")
        out.append({"source": "SAP", "type": p.finding, "severity": "High", "part": p.part,
                    "description": p.description, "line_id": p.line_id,
                    "detail": f"{detail} Path {path.get(p.line_id, '')}"})
    return out


def by_change(phantoms: list[OtherModelPhantom]) -> list[tuple[str, str, int]]:
    """(change number, valid from, number of groups) for groups that carry a change number."""
    counts: dict = {}
    for p in phantoms:
        if p.change:
            counts[(p.change, p.valid_from)] = counts.get((p.change, p.valid_from), 0) + 1
    return [(c, v, n) for (c, v), n in counts.items()]


def explained_status(n: int) -> str:
    return f"{EXPLAINED_PREFIX} {n} group{'s' if n != 1 else ''} without rules)"


def is_explained(status) -> bool:
    return str(status or "").startswith(EXPLAINED_PREFIX)


def explain_quantities(layer1: pd.DataFrame, sap_lines: pd.DataFrame, phantoms: list[OtherModelPhantom],
                       unit_map=None) -> pd.DataFrame:
    """Relabel quantity rows fully explained by groups without rules (jacob 2026-12-04, item 4).

    The groups' lines are left out of Layer 1, so a part they add to reads 'Match' there. With the
    groups counted, SAP has more: Macola qty + the sum from the groups. Such a row becomes
    "Qty differs (explained by <n> groups without rules)", SAP qty and Difference include the
    groups, the note names them, and it is listed under the group findings instead of one by one
    on 'Discrepancies'. Only same-unit rows (EA = PC) that matched without the groups qualify.
    Fills p.explained. Procurement-50 phantoms (order issue) are not used here.
    """
    groups = [p for p in phantoms if p.without_rule]
    if not groups or layer1.empty or sap_lines.empty:
        return layer1
    from .compare import MATCH
    lines = sap_lines.set_index(sap_lines["line_id"].astype(int))
    parents = set(sap_lines["parent_line_id"].dropna().astype(int))
    per_part: dict = {}  # part -> {group index: (qty, unit, [line ids])}
    for gi, p in enumerate(groups):
        for lid in sorted(p.line_ids):
            if lid in parents or lid not in lines.index:
                continue
            r = lines.loc[lid]
            if bool(r.get("is_inactive", False)):
                continue
            q, u, ids = per_part.setdefault(str(r["part"]), {}).get(gi, (0.0, r["unit"], []))
            per_part[str(r["part"])][gi] = (q + float(r["qty_extended"]), u, ids + [lid])
    t = layer1.copy()

    def same_unit(a, b):
        a, b = str(a or "").upper(), str(b or "").upper()
        return a == b or {a, b} <= {"EA", "PC", "PCS"}

    for i, r in t.iterrows():
        hit = per_part.get(str(r["Part"]))
        if not hit or r["Status"] != MATCH:
            continue
        if not all(same_unit(u, r["SAP unit"]) for _q, u, _ids in hit.values()):
            continue
        extra = sum(q for q, _u, _ids in hit.values())
        try:
            sap_q = float(r["SAP qty"])
            mac_q = float(r["Macola qty"])
        except (TypeError, ValueError):
            continue
        t.at[i, "Status"] = explained_status(len(hit))
        t.at[i, "Severity"] = "Review"
        t.at[i, "SAP qty"] = round(sap_q + extra, 6)
        t.at[i, "SAP qty in Macola unit"] = round(sap_q + extra, 6)
        t.at[i, "Difference"] = round(sap_q + extra - mac_q, 6)
        names = "; ".join(f"{groups[gi].number} '{groups[gi].description}' {q:g} (SAP line(s) "
                          f"{', '.join(map(str, ids))})" for gi, (q, _u, ids) in hit.items())
        note = (f"SAP has {extra:g} more in group(s) without selection rule: {names}. Without them SAP = "
                f"{sap_q:g} = Macola.")
        t.at[i, "Note"] = note + (" " + r["Note"] if r["Note"] else "")
        for gi in hit:
            groups[gi].explained.append(str(r["Macola number"] or r["SAP number"] or r["Part"]))
    return t
