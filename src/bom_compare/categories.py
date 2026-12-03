"""Category tags (plan 9.3). For sorting only: nothing is ever filtered out."""

from __future__ import annotations

import re

PACKAGING = "Packaging"
# Boxes, skids, bags and packaging / shipping labels (jacob, 2026-12-03). A terminal box is not packaging.
_PACKAGING = re.compile(r"PACKAG|PCKG|\bPKG\b|CRATE|PALLET|CARTON|\bSKID|\bBAGS?\b|\bBOX\b(?!\s*,?\s*TERM)")
_SHIPPING_LABEL = re.compile(r"SHIP|PACKAG|\bBOX\b|\bSKID|CARTON|CRATE")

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
    if part_type.startswith("Label") and _SHIPPING_LABEL.search(text):
        return PACKAGING
    if part_type in ("Terminal box", "Terminal / lug", "Cable", "Electrical kit", "Connector / bridge"):
        return "Electrical"
    if part_type.startswith("Label"):
        return "Label"
    if "TERMINAL" not in text and "ELECTR" not in text and _PACKAGING.search(text):
        return PACKAGING
    for name, words in CATEGORY_RULES:
        if any(w in text for w in words):
            return name
    return ""
