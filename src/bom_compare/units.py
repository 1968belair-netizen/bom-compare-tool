"""Unit rules (plan section 9.2).

- EA and PC are the same unit (plain Match).
- Every other pair is only converted through the editable Unit map, and a
  converted result is always flagged ('Converted match').
- KG is never converted (mass vs volume needs density).
- The report always shows both original quantities and units.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .normalize import normalize_unit, to_number, header_key

KIND_EQUIVALENT = "equivalent"  # same unit, plain Match
KIND_CONVERT = "convert"  # multiply by factor, flagged
NEVER_CONVERT = {"KG"}

DEFAULT_TOLERANCE = 0.02  # +/- 2 %, plan open question 7 (proposed)

UNIT_MAP_COLUMNS = ["From unit", "To unit", "Factor", "Kind", "Note"]

DEFAULT_UNIT_MAP_ROWS = [
    ("EA", "PC", 1.0, KIND_EQUIVALENT, "Each = pieces (decided 2026-12-03)"),
    ("GA", "L", 3.78541, KIND_CONVERT, "US gallon to litre, flagged"),
    ("GAL", "L", 3.78541, KIND_CONVERT, "US gallon to litre, flagged"),
    ("GA", "GAL", 1.0, KIND_CONVERT, "Macola GA vs SAP GAL, flagged until confirmed"),
]


@dataclass
class Conversion:
    factor: float  # qty_in_from_unit * factor = qty_in_to_unit
    kind: str
    note: str = ""


@dataclass
class UnitMap:
    rows: list = field(default_factory=lambda: list(DEFAULT_UNIT_MAP_ROWS))
    tolerance: float = DEFAULT_TOLERANCE

    def to_frame(self) -> pd.DataFrame:
        return pd.DataFrame(self.rows, columns=UNIT_MAP_COLUMNS)

    @classmethod
    def from_frame(cls, frame: pd.DataFrame, tolerance: float = DEFAULT_TOLERANCE) -> "UnitMap":
        """Read a user-edited Unit map sheet back in."""
        cols = {header_key(c): c for c in frame.columns}
        needed = [header_key(c) for c in UNIT_MAP_COLUMNS[:4]]
        missing = [c for c in needed if c not in cols]
        if missing:
            raise ValueError(f"Unit map sheet is missing columns: {missing}")
        rows = []
        for _, r in frame.iterrows():
            frm = normalize_unit(r[cols["from unit"]])
            to = normalize_unit(r[cols["to unit"]])
            if not frm or not to:
                continue
            kind = str(r[cols["kind"]]).strip().lower() or KIND_CONVERT
            if kind not in (KIND_EQUIVALENT, KIND_CONVERT):
                raise ValueError(f"Unit map: unknown kind '{kind}' for {frm}->{to}")
            note = r[cols["note"]] if "note" in cols else ""
            rows.append((frm, to, to_number(r[cols["factor"]]), kind, "" if pd.isna(note) else str(note)))
        return cls(rows=rows, tolerance=tolerance)

    def lookup(self, from_unit: str, to_unit: str) -> Conversion | None:
        """Conversion from one unit to another, or None if not allowed."""
        a, b = normalize_unit(from_unit), normalize_unit(to_unit)
        if a == b:
            return Conversion(1.0, KIND_EQUIVALENT, "same unit")
        if a in NEVER_CONVERT or b in NEVER_CONVERT:
            return None
        for frm, to, factor, kind, note in self.rows:
            if frm == a and to == b:
                return Conversion(factor, kind, note)
            if frm == b and to == a and factor:
                return Conversion(1.0 / factor, kind, note)
        return None


def same_qty(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))
