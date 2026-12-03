"""The normalized BOM line table both loaders produce.

One row per input line, nothing dropped. Columns:

    source          'Macola' or 'SAP'
    line_id         unique id within the source (int, input order)
    input_row       row number in the input (1-based, for tracing back)
    level           1 = directly under the top model / order
    parent_line_id  line_id of the parent line, or None for level 1
    part            match key (normalize.match_key): dashes and, for all-digit
                    numbers, leading zeros removed. Used for matching only.
    part_raw        the number exactly as it appeared in the input
    part_original   the number as the system shows it (trimmed text); every
                    report sheet shows this next to the match key (plan 9.6.1)
    description     description text
    qty_per_parent  quantity on the line (as given)
    qty_extended    quantity per ONE top model (rolled through parents)
    unit            normalized unit code (Macola: BOM line unit mfg_uom, as the printed report)
    item_unit       Macola item master unit (imitmidx_sql.uom), shown for reference; '' for SAP
    is_phantom      True if the line is a phantom / group by evidence
    phantom_evidence short text: why it is (or might be) a phantom
    path            ' > '-joined part numbers from level 1 down to this line
    is_inactive     True if the line is not active on the as-of date (kept, never dropped)
    inactive_reason why: 'obsolete (activity_fg O)', 'not yet effective (starts …)',
                    'ended …', 'under inactive parent …' ('' when active)
    start_date      Macola effectivity_dt (Timestamp or None)
    end_date        Macola obsolete_dt (Timestamp or None)
    seq_no          sequence number of the line under its parent (Macola), or None
    phantom_signals Macola group evidence, plan 9.6.2:
                      ''                     neither signal
                      'both'                 rule and 'GRP' agree it is a group
                      'rule only (disagree)' M + N + components, no 'GRP' in text
                      'GRP only (disagree)'  'GRP' in text, rule does not fire
    active_same_component  number of ACTIVE lines under the same parent line with
                    the same part (0 for an inactive line); > 1 is an anomaly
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
    "part_original",
    "description",
    "qty_per_parent",
    "qty_extended",
    "unit",
    "item_unit",
    "is_phantom",
    "phantom_evidence",
    "path",
    "is_inactive",
    "inactive_reason",
    "start_date",
    "end_date",
    "seq_no",
    "phantom_signals",
    "active_same_component",
    "has_children",
]

# Values PHANTOM_SIGNALS can take (plan 9.6.2)
SIGNALS_BOTH = "both"
SIGNALS_RULE_ONLY = "rule only (disagree)"
SIGNALS_GRP_ONLY = "GRP only (disagree)"
SIGNALS_DISAGREE = (SIGNALS_RULE_ONLY, SIGNALS_GRP_ONLY)

_DEFAULTS = {
    "inactive_reason": "",
    "item_unit": "",
    "start_date": None,
    "end_date": None,
    "seq_no": None,
    "phantom_signals": "",
}


def finalize(lines: pd.DataFrame) -> pd.DataFrame:
    """Fill defaults for columns a loader doesn't know, has_children, and order the columns.

    Loaders that predate a column (e.g. the SAP loader) get safe defaults:
    part_original = part_raw, active, no dates, no Macola phantom signals, and
    active_same_component counted here.
    """
    lines = lines.copy()
    if "is_inactive" not in lines:
        lines["is_inactive"] = False
    lines["is_inactive"] = lines["is_inactive"].fillna(False).astype(bool)
    if "part_original" not in lines:
        lines["part_original"] = lines["part_raw"].map(lambda v: "" if v is None else str(v).strip())
    for col, default in _DEFAULTS.items():
        if col not in lines:
            lines[col] = default
        lines[col] = lines[col].astype("object")
    lines["inactive_reason"] = lines["inactive_reason"].fillna("")
    lines["item_unit"] = lines["item_unit"].fillna("")
    lines["phantom_signals"] = lines["phantom_signals"].fillna("")
    if "active_same_component" not in lines:
        lines["active_same_component"] = count_active_same_component(lines)
    parents = set(lines["parent_line_id"].dropna().astype(int))
    lines["has_children"] = lines["line_id"].isin(parents)
    lines["parent_line_id"] = lines["parent_line_id"].astype("object")
    lines.loc[lines["parent_line_id"].isna(), "parent_line_id"] = None
    return lines[LINE_COLUMNS].reset_index(drop=True)


def count_active_same_component(lines: pd.DataFrame) -> pd.Series:
    """Active lines under the same parent line with the same part; 0 for inactive lines."""
    parent = lines["parent_line_id"].map(lambda v: -1 if v is None or pd.isna(v) else int(v))
    active = (~lines["is_inactive"].astype(bool)).astype(int)
    counts = active.groupby([lines["source"], parent, lines["part"]]).transform("sum")
    return (counts * active).astype(int)
