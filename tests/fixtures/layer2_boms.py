"""Synthetic line tables for Layer 2 tests. FAKE part numbers (7xxxxxxx), no real data.

Built directly as normalized line tables (bom_compare.model.LINE_COLUMNS), so
Layer 2 tests do not depend on either loader. Each tree is a list of
(level, part, description, qty per parent, unit, phantom) tuples in BOM order.
qty_extended is qty per ONE top model, rolled through parents (both sides).

Cases (plan section 4, Layer 2 statuses):
- Match:              70000300 terminal box phantom, same number and contents
- Same contents, different number: Macola 70000100 vs SAP 70800100
- Combined in SAP:    Macola 70000500 + 70000510 -> SAP 70800500
- Split in SAP:       Macola 70000600 -> SAP 70800600 + 70800610
- Type differs:       70000110 GRP in Macola, single line in SAP;
                      70000700 subassembly in Macola, phantom in SAP
- Content differs:    70000200 same number, one qty differs;
                      Macola 70000800 vs SAP 70800800 (similar, one screw number differs)
- Only in Macola:     70000900 packaging group
- Only in SAP:        70800950 nameplate phantom; 70800990 empty phantom
"""

from __future__ import annotations

import pandas as pd

from bom_compare.model import finalize

MACOLA_TREE = [
    (1, "70000100", "GRP,HSG,TST", 1, "EA", True),
    (2, "70000101", "HOUSING", 1, "EA", False),
    (2, "70000102", "PISTON", 4, "EA", False),
    (1, "70000110", "GRP,CYL HEAD", 2, "EA", True),
    (2, "70000111", "CYLINDER HEAD", 1, "EA", False),
    (2, "70000112", "GASKET,CYL HEAD", 1, "EA", False),
    (1, "70000200", "GRP,OIL PUMP", 1, "EA", True),
    (2, "70000201", "PUMP BODY", 1, "EA", False),
    (2, "70000202", "SCREW,M6X20", 4, "EA", False),
    (1, "70000300", "GRP,TERMINAL BOX", 1, "EA", True),
    (2, "70000301", "TERMINAL STUD", 6, "EA", False),
    (2, "70000302", "WASHER,TERMINAL", 6, "EA", False),
    (1, "70000500", "GRP,SUCTION VALVE", 1, "EA", True),
    (2, "70000501", "VALVE BODY,SUCTION", 1, "EA", False),
    (2, "70000502", "GASKET,SUCTION", 1, "EA", False),
    (1, "70000510", "GRP,DISCHARGE VALVE", 1, "EA", True),
    (2, "70000511", "VALVE BODY,DISCHARGE", 1, "EA", False),
    (2, "70000512", "GASKET,DISCHARGE", 1, "EA", False),
    (1, "70000600", "GRP,ELECTRICAL", 1, "EA", True),
    (2, "70000601", "CONTACTOR", 1, "EA", False),
    (2, "70000602", "RELAY", 2, "EA", False),
    (2, "70000603", "CABLE,MOTOR", 1, "EA", False),
    (2, "70000604", "CABLE GLAND", 2, "EA", False),
    (1, "70000700", "ASSY,ROD", 4, "EA", False),
    (2, "70000701", "ROD,CONNECTING", 1, "EA", False),
    (2, "70000702", "BEARING SHELL", 2, "EA", False),
    (1, "70000800", "GRP,SIGHT GLASS", 1, "EA", True),
    (2, "70000801", "SIGHT GLASS", 1, "EA", False),
    (2, "70000802", "O-RING 20X2", 1, "EA", False),
    (2, "70000803", "SCREW,M8X16-10.9", 3, "EA", False),
    (1, "70000900", "GRP,PACKAGING", 1, "EA", True),
    (2, "70000901", "BOX,PACKAGING", 1, "EA", False),
    (1, "70000990", "MOTOR", 1, "EA", False),
]

SAP_TREE = [
    (1, "70800100", "Housing TST complete", 1, "PC", True),
    (2, "70000101", "Housing", 1, "PC", False),
    (2, "70000102", "Piston", 4, "PC", False),
    (1, "70000110", "Cylinder head group", 2, "PC", False),
    (1, "70000200", "Oil pump", 1, "PC", True),
    (2, "70000201", "Pump body", 1, "PC", False),
    (2, "70000202", "Screw M6x20", 3, "PC", False),
    (1, "70000300", "Terminal box", 1, "PC", True),
    (2, "70000301", "Terminal stud", 6, "PC", False),
    (2, "70000302", "Washer terminal", 6, "PC", False),
    (1, "70800500", "Valves suction+discharge", 1, "PC", True),
    (2, "70000501", "Valve body suction", 1, "PC", False),
    (2, "70000502", "Gasket suction", 1, "PC", False),
    (2, "70000511", "Valve body discharge", 1, "PC", False),
    (2, "70000512", "Gasket discharge", 1, "PC", False),
    (1, "70800600", "Electrical control", 1, "PC", True),
    (2, "70000601", "Contactor", 1, "PC", False),
    (2, "70000602", "Relay", 2, "PC", False),
    (1, "70800610", "Electrical cables", 1, "PC", True),
    (2, "70000603", "Cable motor", 1, "PC", False),
    (2, "70000604", "Cable gland", 2, "PC", False),
    (1, "70000700", "Rod assy", 4, "PC", True),
    (2, "70000701", "Connecting rod", 1, "PC", False),
    (2, "70000702", "Bearing shell", 2, "PC", False),
    (1, "70800800", "Sight glass group", 1, "PC", True),
    (2, "70000801", "Sight glass", 1, "PC", False),
    (2, "70000802", "O-ring 20x2", 1, "PC", False),
    (2, "70000804", "Screw M8x16-10.9", 3, "PC", False),
    (1, "70800950", "Nameplate group", 1, "PC", True),
    (2, "70000951", "Nameplate", 1, "PC", False),
    (1, "70800990", "Housing TST D34", 1, "PC", True),
    (1, "70000990", "Motor", 1, "PC", False),
]

EXPECTED_GROUP_STATUS = {
    # (Macola number, SAP number) -> status; '' = no group on that side
    ("70000100", "70800100"): "Same contents, different number",
    ("70000110", "70000110"): "Type differs",
    ("70000200", "70000200"): "Content differs",
    ("70000300", "70000300"): "Match",
    ("70000500; 70000510", "70800500"): "Combined in SAP",
    ("70000600", "70800600; 70800610"): "Split in SAP",
    ("70000700", "70000700"): "Type differs",
    ("70000800", "70800800"): "Content differs",
    ("70000900", ""): "Only in Macola",
    ("", "70800950"): "Only in SAP",
    ("", "70800990"): "Only in SAP",
}


def build_lines(tree, source: str, raw=None, inactive=()) -> pd.DataFrame:
    """Turn a tree list into a finalized line table.

    raw: optional {part: number as given}; inactive: parts marked inactive.
    """
    raw = raw or {}
    rows, stack = [], {0: (None, "", 1.0)}
    for i, (lvl, part, desc, qty, unit, phantom) in enumerate(tree, start=1):
        parent_id, parent_path, parent_ext = stack[lvl - 1]
        path = f"{parent_path} > {part}" if parent_path else part
        ext = parent_ext * qty
        rows.append({
            "source": source, "line_id": i, "input_row": i, "level": lvl,
            "parent_line_id": parent_id, "part": part, "part_raw": raw.get(part, part),
            "description": desc, "qty_per_parent": float(qty), "qty_extended": float(ext),
            "unit": unit, "is_phantom": phantom, "phantom_evidence": "test" if phantom else "",
            "path": path, "is_inactive": part in inactive,
        })
        stack[lvl] = (i, path, ext)
    return finalize(pd.DataFrame(rows))


def macola_lines(**kw) -> pd.DataFrame:
    return build_lines(MACOLA_TREE, "Macola", **kw)


def sap_lines(**kw) -> pd.DataFrame:
    return build_lines(SAP_TREE, "SAP", **kw)
