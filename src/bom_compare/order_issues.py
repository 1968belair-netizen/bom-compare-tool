"""Order issues: phantoms on the SAP order that belong to a different model.

The real 4HTE-15 order carried 12 housing phantoms for other models (4JTEU-15L,
4HTEU-20L, ...), each with 4 pistons. Those lines are an order problem, not a
BOM difference, so the report groups them as one High finding per phantom and
keeps them out of the part comparison (they stay on 'All lines' and 'Side by side').

Rule (jacob, 2026-12-03): an SAP phantom whose description names a model, and
none of the models it names is the model being compared, is an "other-model
phantom". A model name is a family of 2-5 letters (optionally a leading digit)
plus a dash and a size: 4HTE-15, 4HTEU-20L, 4JTEU-15L, TST-200. A trailing 'U'
on the family is ignored, so 4HTEU-15 counts as 4HTE-15. A phantom whose
description names no model is never flagged.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pandas as pd

OTHER_MODEL = "Other-model phantom (order issue)"

MODEL_TOKEN = re.compile(r"(?<![A-Z0-9])(\d?[A-Z]{2,5})-(\d{1,3})(?![0-9])")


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


def model_keys(text: str) -> list[tuple[str, str, str]]:
    """(family, size, as written) for each model name in text."""
    out = []
    for m in MODEL_TOKEN.finditer(str(text or "").upper()):
        family, size = m.group(1), m.group(2)
        if family.endswith("U") and len(family) > 2:
            family = family[:-1]
        out.append((family, size.lstrip("0") or "0", m.group(0)))
    return out


def own_models(*names) -> set:
    """(family, size) of the model being compared, from the Macola model and SAP header texts."""
    return {(f, s) for name in names for f, s, _ in model_keys(name)}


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
        if not keys or any((f, s) in own for f, s, _ in keys):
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
            model=", ".join(dict.fromkeys(w for _, _, w in keys)), line_ids=subtree,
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
