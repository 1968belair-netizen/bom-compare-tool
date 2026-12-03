"""Category tags (plan 9.3). For sorting only: nothing is ever filtered out."""

from __future__ import annotations

# First matching rule wins. Keywords are matched against the upper-cased description.
CATEGORY_RULES = [
    ("Packaging", ("PACKAG", "BOX,", "BOX ", "CRATE", "PALLET", "CARTON")),
    ("Label", ("LABEL", "NAMEPLATE", "DECAL")),
    ("Paint", ("PAINT", "PRIMER", "HARDENER", "TOP COAT", "TOPCOAT")),
    ("Oil", ("OIL",)),
    ("Electrical", ("TERMINAL", "ELECTR", "WIRE", "CABLE", "MOTOR")),
    ("Housing group", ("HOUSING", "HSG")),
]


def categorize(description: str) -> str:
    text = (description or "").upper()
    for name, words in CATEGORY_RULES:
        if any(w in text for w in words):
            return name
    return ""
