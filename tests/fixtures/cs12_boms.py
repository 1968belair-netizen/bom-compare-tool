"""Synthetic SAP CS12 exports (FAKE data), in the exact layout of the real export (jacob 2026-12-04).

Rows 1-5 header block (label in A, value in B, unit in C), rows 6-7 empty, row 8 column headers,
data from row 9. Two synthetic families with different characteristics run through the same code:

    RECIP  configurable 900000300, a reciprocating family (bores D30 / D34 / D38 housings)
    SCREW  configurable 900000400, a screw family ("Volume ratio", "Slide valve")

Material and change numbers are invented. Nothing here is real BITZER data.
"""

from __future__ import annotations

import datetime as dt

from openpyxl import Workbook

CS12_HEADERS = [
    "Explosion level", "Item Number", "Object", "Component number", "Object description",
    "Component quantity", "Component UoM", "Item category", "Assembly indicator", "MRP Type",
    "Special Procurement Type (Material Maste", "Change Number", "Valid from", "Change Number To",
    "Valid to", "Cross-Plant Material Status", "Plant-Specific Material Status",
    "Q-Info Record Status Text", "Sort String",
]
OD_HEADER = "Object dependency"
HEADER_ROW = 8

D = dt.date


def item(level, no, part, desc, qty=1, uom="PC", phantom=False, chg="500000000001", vfrom=D(2026, 7, 1),
         chg_to="", vto=None, od=""):
    return dict(level=level, no=no, part=part, desc=desc, qty=qty, uom=uom, phantom=phantom, chg=chg,
                vfrom=vfrom, chg_to=chg_to, vto=vto, od=od)


def rows(material, description, items, base=1, reqd=1, with_od=False, plant="6010 / 1 / 01"):
    """All sheet rows (list of lists), header block included."""
    out = [
        ["Material", material],
        ["Plant/Usage/Alt.", plant],
        ["Description", description],
        ["Base Qty", base, "PC"],
        ["Reqd Qty", reqd, "PC"],
        [],
        [],
        CS12_HEADERS + ([OD_HEADER] if with_od else []),
    ]
    for it in items:
        row = ["." * it["level"] + str(it["level"]), it["no"], "Material", it["part"], it["desc"], it["qty"],
               it["uom"], "L", "X" if it.get("assembly") else "", "PD", "50" if it["phantom"] else "",
               it["chg"], it["vfrom"], it["chg_to"], it["vto"], "", "", "", ""]
        if with_od:
            row.append(it["od"])
        out.append(row)
    return out


def write(path, sheet_rows, sheet="Sheet1"):
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    for r in sheet_rows:
        ws.append(r)
    for row in ws.iter_rows(min_row=HEADER_ROW + 1):
        for c in row:
            if isinstance(c.value, (dt.date, dt.datetime)):
                c.number_format = "mm/dd/yyyy"
    wb.save(path)
    return path


def split(sheet_rows):
    """(header block rows, column headers, data rows) as the loader receives them."""
    return sheet_rows[:HEADER_ROW - 1], sheet_rows[HEADER_ROW - 1], sheet_rows[HEADER_ROW:]


# ------------------------------------------------------------------ family 1: reciprocating
RECIP = "900000300"
RECIP_DESC = "SYN RECIP COMPRESSOR CONFIGURABLE"
RECIP_VARIANT = "900000301"
CHG_LOAD = "500000000001"   # first load, 07/01/2026, items with OD
CHG_UPDATE = "500000000002"  # update, 08/01/2026: empties the own phantom, adds housings without OD
UPDATE_DATE = D(2026, 8, 1)


def recip_before():
    """Explosion on 07/15/2026."""
    return [
        item(1, "0010", "80001000", "MOTOR SYN 400V", od="SEL_MOTOR"),
        item(1, "0020", "80002000", "PISTON GROUP SYN-15", phantom=True, od="SEL_15"),
        item(2, "0010", "80002001", "PISTON D30", qty=4, chg_to=CHG_UPDATE, vto=UPDATE_DATE),
        item(2, "0020", "80002002", "CONNECTING ROD", qty=4, chg_to=CHG_UPDATE, vto=UPDATE_DATE),
        item(2, "0030", "80002003", "PISTON PIN", qty=4, chg_to=CHG_UPDATE, vto=UPDATE_DATE),
        item(1, "0030", "80003000", "CHECK VALVE OLD", chg_to=CHG_UPDATE, vto=UPDATE_DATE),
        item(1, "0040", "80004000", "SCREW M10X30", qty=10, chg_to=CHG_UPDATE, vto=UPDATE_DATE),
        item(1, "0050", "80005000", "GASKET SET"),
        item(1, "2090", "80007000", "HOUSING D26", phantom=True, od="SEL_D26"),
        item(2, "0010", "80007001", "CRANKCASE D26"),
    ]


def recip_after():
    """Explosion on 12/04/2026."""
    upd = dict(chg=CHG_UPDATE, vfrom=UPDATE_DATE)
    return [
        item(1, "0010", "80001000", "MOTOR SYN 400V", od="SEL_MOTOR"),
        item(1, "0020", "80002000", "PISTON GROUP SYN-15", phantom=True, od="SEL_15"),
        item(1, "0030", "80003001", "CHECK VALVE NEW", **upd),
        item(1, "0040", "80004000", "SCREW M10X30", qty=12, **upd),
        item(1, "0050", "80005000", "GASKET SET"),
        item(1, "2090", "80007000", "HOUSING D26", phantom=True, od="SEL_D26"),
        item(2, "0010", "80007001", "CRANKCASE D26"),
        item(1, "2120", "80006100", "HOUSING D30", phantom=True, **upd),
        item(2, "0010", "80006101", "PISTON D30", qty=4, **upd),
        item(1, "2130", "80006200", "HOUSING D34", phantom=True, **upd),
        item(2, "0010", "80006201", "PISTON D34", qty=4, **upd),
        item(1, "2140", "80006300", "HOUSING D38", phantom=True, **upd),
        item(2, "0010", "80006301", "PISTON D38", qty=4, **upd),
    ]


def recip_rows(when="after", with_od=False):
    its = recip_after() if when == "after" else recip_before()
    return rows(RECIP, RECIP_DESC, its, with_od=with_od)


# ------------------------------------------------------------------ family 2: screw
SCREW = "900000400"
SCREW_DESC = "SYN SCREW COMPRESSOR CONFIGURABLE"
SCREW_CHG = "500000000010"
SCREW_DATE = D(2026, 9, 15)


def screw_before():
    return [
        item(1, "0010", "81001000", "ROTOR SET SYN", phantom=True, od="VOLUME_RATIO_ANY"),
        item(2, "0010", "81001001", "MALE ROTOR", chg_to=SCREW_CHG, vto=SCREW_DATE),
        item(2, "0020", "81001002", "FEMALE ROTOR", chg_to=SCREW_CHG, vto=SCREW_DATE),
        item(1, "0020", "81002200", "SLIDE VALVE VI 2.2", phantom=True, od="VOLUME_RATIO_EQ_2_2"),
        item(2, "0010", "81002201", "SLIDE 2.2"),
        item(1, "0030", "81003000", "OIL SEPARATOR", qty=1),
    ]


def screw_after():
    upd = dict(chg=SCREW_CHG, vfrom=SCREW_DATE)
    return [
        item(1, "0010", "81001000", "ROTOR SET SYN", phantom=True, od="VOLUME_RATIO_ANY"),
        item(1, "0020", "81002200", "SLIDE VALVE VI 2.2", phantom=True, od="VOLUME_RATIO_EQ_2_2"),
        item(2, "0010", "81002201", "SLIDE 2.2"),
        item(1, "0030", "81003000", "OIL SEPARATOR", qty=1),
        item(1, "0040", "81002300", "SLIDE VALVE VI 3.0", phantom=True, **upd),
        item(2, "0010", "81002301", "SLIDE 3.0", **upd),
        item(1, "0050", "81002400", "SLIDE VALVE VI 4.0", phantom=True, **upd),
        item(2, "0010", "81002401", "SLIDE 4.0", **upd),
    ]


def screw_rows(when="after", with_od=False):
    its = screw_after() if when == "after" else screw_before()
    return rows(SCREW, SCREW_DESC, its, with_od=with_od)
