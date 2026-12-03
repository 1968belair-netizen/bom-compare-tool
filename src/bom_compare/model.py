"""The normalized BOM line table both loaders produce.

One row per input line, nothing dropped. Columns:

    source          'Macola' or 'SAP'
    line_id         unique id within the source (int, input order)
    input_row       row number in the input (1-based, for tracing back)
    level           1 = directly under the top model / order
    parent_line_id  line_id of the parent line, or None for level 1
    part            normalized item / material number (text)
    part_raw        the number exactly as it appeared in the input
    description     description text
    qty_per_parent  quantity on the line (as given)
    qty_extended    quantity per ONE top model (rolled through parents)
    unit            normalized unit code
    is_phantom      True if the line is a phantom / group by evidence
    phantom_evidence short text: why it is (or might be) a phantom
    path            ' > '-joined part numbers from level 1 down to this line
    is_inactive     True if the source marks the line obsolete/inactive (kept, never dropped)
    has_children    filled by finalize(): True if any line points to it
"""

from __future__ import annotations

import pandas as pd

LINE_COLUMNS = [
    "source",
    "line_id",
    "input_row",
    "level",
    "parent_line_id",
    "part",
    "part_raw",
    "description",
    "qty_per_parent",
    "qty_extended",
    "unit",
    "is_phantom",
    "phantom_evidence",
    "path",
    "is_inactive",
    "has_children",
]


def finalize(lines: pd.DataFrame) -> pd.DataFrame:
    """Fill has_children and order the columns."""
    lines = lines.copy()
    if "is_inactive" not in lines:
        lines["is_inactive"] = False
    lines["is_inactive"] = lines["is_inactive"].fillna(False).astype(bool)
    parents = set(lines["parent_line_id"].dropna().astype(int))
    lines["has_children"] = lines["line_id"].isin(parents)
    lines["parent_line_id"] = lines["parent_line_id"].astype("object")
    lines.loc[lines["parent_line_id"].isna(), "parent_line_id"] = None
    return lines[LINE_COLUMNS].reset_index(drop=True)
