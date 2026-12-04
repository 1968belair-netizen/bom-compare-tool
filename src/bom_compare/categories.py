"""Category tags (plan 9.3). For sorting only: nothing is ever filtered out."""

from __future__ import annotations

import re

PACKAGING = "Packaging"
# Boxes, skids, bags and packaging / shipping labels (jacob, 2026-12-03). Product labels, terminal boxes
# and gaskets for boxes are not packaging (laptop rerun 2026-12-03: 372145-01 gaskets, 378017-01 label).
_PACKAGING_WORDS = re.compile(r"PACKAG|PCKG|\bPKG\b|CRATE|PALLET|CARTON|\bSKIDS?\b|\bBAGS?\b")
_SHIPPING_LABEL = re.compile(r"SHIP|PACKAG|PCKG|\bPKG\b|CARTON|CRATE|PALLET|\bSKID|\bFIELD\b")  # + field labels (2026-12-04)

# First matching rule wins. Keywords are matched against the upper-cased description.
CATEGORY_RULES = [
    ("Label", ("LABEL", "NAMEPLATE", "DECAL")),
    ("Paint", ("PAINT", "PRIMER", "HARDENER", "TOP COAT", "TOPCOAT")),
    ("Oil", ("OIL",)),
    ("Electrical", ("TERMINAL", "ELECTR", "WIRE", "CABLE", "MOTOR")),
    ("Housing group", ("HOUSING", "HSG")),
]


def categorize(description: str, part_type: str = "") -> str:
    """Category from the description, helped by the part type (parttypes.Vocabulary.part_type)."""
    text = (description or "").upper()
    if part_type == PACKAGING:
        return PACKAGING
    if part_type.startswith("Label") or (not part_type and "LABEL" in text):
        return PACKAGING if _SHIPPING_LABEL.search(text) else "Label"
    if part_type in ("Terminal box", "Terminal / lug", "Cable", "Electrical kit", "Connector / bridge"):
        return "Electrical"
    if not part_type and _PACKAGING_WORDS.search(text):
        return PACKAGING  # type unknown: packaging words only (a bare 'BOX' is read by the part type)
    for name, words in CATEGORY_RULES:
        if name == PACKAGING:
            continue
        if any(w in text for w in words):
            return name
    return ""
