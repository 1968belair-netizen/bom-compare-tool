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
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pandas as pd

OTHER_MODEL = "Other-model phantom (order issue)"
OTHER_MODEL_MATCH = "Other-model phantom with contents matching this model's group"  # Layer 2, groups.py

MODEL_TOKEN = re.compile(r"(?<![A-Z0-9])(\d?\s?[A-Z]{2,5})\s*-\s*(\d{1,3})([A-Z]{0,3})(?![A-Z0-9])")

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

    @property
    def line_count(self) -> int:
        return len(self.line_ids)


def model_keys(text: str) -> list[tuple[str, str]]:
    """(match key, as written) for each model name in text. Key: no spaces or dashes, SAP suffix K removed."""
    out = []
    for m in MODEL_TOKEN.finditer(str(text or "").upper()):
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


def find_other_model_phantoms(sap_lines: pd.DataFrame, own: set) -> list[OtherModelPhantom]:
    """Top-most SAP phantoms naming only other models, with every line under them."""
    if not own or sap_lines.empty:
        return []
    kids: dict = {}
    for _, r in sap_lines.iterrows():
        p = r["parent_line_id"]
        if p is not None and not pd.isna(p):
            kids.setdefault(int(p), []).append(int(r["line_id"]))
    found, covered = [], set()
    for _, r in sap_lines.sort_values("line_id").iterrows():
        lid = int(r["line_id"])
        if not bool(r["is_phantom"]) or lid in covered:
            continue
        keys = model_keys(r["description"])
        if not keys or any(k in own for k, _ in keys):
            continue
        subtree, stack = set(), [lid]
        while stack:
            cur = stack.pop()
            subtree.add(cur)
            stack.extend(kids.get(cur, []))
        covered |= subtree
        found.append(OtherModelPhantom(
            line_id=lid, part=str(r["part"]),
            number=str(r.get("part_original", "") or r.get("part_raw", "") or r["part"]),
            description=str(r["description"]),
            model=", ".join(dict.fromkeys(w for _, w in keys)), line_ids=subtree,
        ))
    return found


def other_model_line_ids(phantoms: list[OtherModelPhantom]) -> set:
    return set().union(*(p.line_ids for p in phantoms)) if phantoms else set()


def anomalies(phantoms: list[OtherModelPhantom], sap_lines: pd.DataFrame) -> list[dict]:
    """One High anomaly per other-model phantom."""
    path = dict(zip(sap_lines["line_id"].astype(int), sap_lines["path"])) if not sap_lines.empty else {}
    return [{
        "source": "SAP", "type": OTHER_MODEL, "severity": "High", "part": p.part,
        "description": p.description, "line_id": p.line_id,
        "detail": (f"Model {p.model} on this order: {p.line_count} line(s) (the phantom and everything under it). "
                   f"Not compared; listed on 'All lines' and 'Side by side'. Path {path.get(p.line_id, '')}"),
    } for p in phantoms]
