"""CS12 loader, two-date comparison, configured vs configurable, optional items without rules (phase A).

Synthetic data only (tests/fixtures/cs12_boms.py). Two families with different characteristics
run through the same code.
"""

import datetime as dt
import re
from pathlib import Path

import pytest
from openpyxl import load_workbook

import cs12_boms as c
import synthetic_boms as syn
from bom_compare import configuration, cs12_compare
from bom_compare.__main__ import main
from bom_compare.cs12_loader import (date_from_name, is_cs12_file, load_cs12_file, load_cs12_rows, parse_level)
from bom_compare.pipeline import RunOptions, TwoDateOptions, run_full, run_two_dates

SRC = Path(__file__).resolve().parents[1] / "src" / "bom_compare"


def _load(sheet_rows, name="x.xlsx"):
    return load_cs12_rows(*c.split(sheet_rows), source_name=name)


def _line(bom, part):
    rows = bom.lines[bom.lines["part"] == part]
    assert len(rows) == 1, part
    return rows.iloc[0]


@pytest.fixture
def recip_files(tmp_path):
    b = c.write(tmp_path / "RECIP_CS12_2026-07-15.xlsx", c.recip_rows("before", with_od=True))
    a = c.write(tmp_path / "RECIP_CS12_2026-12-04.xlsx", c.recip_rows("after", with_od=True))
    return b, a


# ------------------------------------------------------------------ loader

def test_parse_level():
    assert [parse_level(x) for x in (".1", "..2", "...3", "3", "", "....")] == [1, 2, 3, 3, 0, 4]


def test_header_block():
    bom = _load(c.recip_rows())
    h = bom.header
    assert h["material"] == c.RECIP
    assert h["material_description"] == c.RECIP_DESC
    assert (h["plant"], h["usage"], h["alternative"]) == ("6010", "1", "01")
    assert h["base_qty"] == 1 and h["reqd_qty"] == 1 and h["base_qty_unit"] == "PC"


def test_tree_from_level_order():
    bom = _load(c.recip_rows())
    assert len(bom.lines) == bom.raw_row_count == len(c.recip_after())
    piston = _line(bom, "80006101")
    assert piston["path"] == "80006100 > 80006101" and piston["level"] == 2
    assert _line(bom, "80006100")["has_children"]
    assert not _line(bom, "80002000")["has_children"]  # emptied phantom
    it = bom.items.set_index("part").loc["80006101"]
    assert it["item_path"] == "2120 > 0010" and it["parent_path"] == "80006100"


def test_special_procurement_50_is_phantom():
    bom = _load(c.recip_rows())
    phantoms = set(bom.lines.loc[bom.lines["is_phantom"], "part"])
    assert phantoms == {"80002000", "80007000", "80006100", "80006200", "80006300"}
    assert _line(bom, "80006100")["phantom_evidence"] == "SAP special procurement 50"


def test_quantities_divided_by_base_qty():
    its = c.recip_after()
    bom = _load(c.rows(c.RECIP, c.RECIP_DESC, its, base=2, reqd=2))
    screw = _line(bom, "80004000")
    assert screw["qty_per_parent"] == 12 and screw["qty_extended"] == 6
    assert not bom.warnings


def test_reqd_qty_differs_warns():
    bom = _load(c.rows(c.RECIP, c.RECIP_DESC, c.recip_after(), base=1, reqd=10))
    assert any("Reqd Qty 10 differs from Base Qty 1" in w for w in bom.warnings)


def test_change_numbers_and_dates_kept():
    bom = _load(c.recip_rows("before"))
    it = bom.items.set_index("part").loc["80002001"]
    assert it["change_from"] == c.CHG_LOAD and it["valid_from"] == dt.date(2026, 7, 1)
    assert it["change_to"] == c.CHG_UPDATE and it["valid_to"] == c.UPDATE_DATE


def test_level_skip_flagged_not_dropped():
    its = [c.item(1, "0010", "1", "A", phantom=True), c.item(3, "0010", "2", "B")]
    bom = _load(c.rows("9", "X", its))
    assert len(bom.lines) == 2
    assert bom.anomalies and bom.anomalies[0]["type"] == "Explosion level skips a level"


def test_missing_required_column():
    rows = c.recip_rows()
    rows[c.HEADER_ROW - 1] = [h if h != "Component number" else "Something" for h in rows[c.HEADER_ROW - 1]]
    with pytest.raises(ValueError, match="component number"):
        _load(rows)


def test_od_column_optional():
    assert not _load(c.recip_rows()).has_od_column
    bom = _load(c.recip_rows(with_od=True))
    assert bom.has_od_column
    od = bom.items.set_index("part")["has_od"]
    assert od["80001000"] and not od["80006100"]


def test_file_detection_and_raw_tabs(tmp_path):
    path = c.write(tmp_path / "CS12_900000300_20261204.xlsx", c.recip_rows())
    assert is_cs12_file(path)
    rawdata = tmp_path / "rawdata.xlsx"
    syn.sap_rawdata().to_excel(rawdata, sheet_name="RawData", index=False)
    assert not is_cs12_file(rawdata)
    bom = load_cs12_file(path)
    assert bom.header["explosion_date"] == "12/04/2026"
    raw = bom.raw_sheet
    assert raw.columns == c.CS12_HEADERS and raw.row_count == len(bom.lines)
    assert raw.rows[0][0] == ".1" and raw.rows[0][3] == "80001000"  # values as read
    assert bom.raw_header_sheet.rows[0][:2] == ["Material", c.RECIP]


def test_header_row_found_when_shifted(tmp_path):
    rows = c.recip_rows()
    rows.insert(5, ["Extra line"])
    bom = load_cs12_file(c.write(tmp_path / "shifted.xlsx", rows))
    assert len(bom.lines) == len(c.recip_after())
    assert bom.header["material"] == c.RECIP


def test_date_from_name():
    assert date_from_name("SAP_100_CS12_07152026.xlsx") == dt.date(2026, 7, 15)
    assert date_from_name("x_2026-12-04.xlsx") == dt.date(2026, 12, 4)
    assert date_from_name("no date.xlsx") is None


# ------------------------------------------------------------------ two-date comparison

def _compare(before_rows, after_rows, **kw):
    b, a = _load(before_rows, "b.xlsx"), _load(after_rows, "a.xlsx")
    return cs12_compare.compare_dates(b, a, **kw)


def test_two_dates_ended_added_changed():
    cmp = _compare(c.recip_rows("before"), c.recip_rows("after"))
    ch = cmp.changes
    by = {k: set(g["Part before"].where(g["Part before"] != "", g["Part after"])) for k, g in ch.groupby("Change type")}
    assert by["Ended"] == {"80002001", "80002002", "80002003"}
    assert by["Added"] == {"80006100", "80006101", "80006200", "80006201", "80006300", "80006301"}
    assert by["Changed"] == {"80003000", "80004000"}
    valve = ch[ch["Part before"] == "80003000"].iloc[0]
    assert valve["Part after"] == "80003001" and "component" in valve["What changed"]
    assert valve["Change no. (from)"] == c.CHG_UPDATE and valve["Change no. (to)"] == c.CHG_UPDATE
    screw = ch[ch["Part before"] == "80004000"].iloc[0]
    assert screw["What changed"] == "quantity 10 -> 12"
    ended = ch[ch["Change type"] == "Ended"].iloc[0]
    assert ended["Change no. (to)"] == c.CHG_UPDATE and ended["Valid to"] == "08/01/2026"


def test_every_line_once():
    cmp = _compare(c.recip_rows("before"), c.recip_rows("after"))
    before = sorted(int(x) for x in cmp.changes["Line before"] if x != "")
    after = sorted(int(x) for x in cmp.changes["Line after"] if x != "")
    assert before == list(range(1, len(c.recip_before()) + 1))
    assert after == list(range(1, len(c.recip_after()) + 1))
    assert any(label == "Line check after" and v.startswith("OK") for label, v in cmp.notes)


def test_phantom_emptied_by_change():
    cmp = _compare(c.recip_rows("before"), c.recip_rows("after"))
    f = cmp.findings[cmp.findings["Finding"].str.startswith(cs12_compare.PHANTOM_EMPTIED)]
    assert list(f["Finding"]) == [f"Phantom emptied by change {c.CHG_UPDATE} on 08/01/2026"]
    assert f.iloc[0]["Part"] == "80002000" and f.iloc[0]["Severity"] == "High"
    assert "still on the later BOM, now with no components" in f.iloc[0]["Detail"]


def test_not_emptied_when_ended_by_different_changes():
    its = c.recip_before()
    its[3] = dict(its[3], chg_to="500000000099")
    cmp = _compare(c.rows(c.RECIP, c.RECIP_DESC, its), c.recip_rows("after"))
    assert not cmp.findings["Finding"].str.startswith(cs12_compare.PHANTOM_EMPTIED).any()


def test_summary_groups_by_change_number():
    cmp = _compare(c.recip_rows("before"), c.recip_rows("after"))
    row = cmp.by_change.set_index("Change number").loc[c.CHG_UPDATE]
    assert (row["Ended"], row["Added"], row["Changed"]) == (3, 6, 2)
    assert row["First date"] == "08/01/2026" and row["Phantoms emptied"] == "80002000"


def test_reissued_same_content():
    its = c.recip_before()
    after = [dict(i, chg="500000000077") if i["part"] == "80005000" else i for i in its]
    cmp = _compare(c.rows(c.RECIP, c.RECIP_DESC, its), c.rows(c.RECIP, c.RECIP_DESC, after))
    r = cmp.changes[cmp.changes["Part after"] == "80005000"].iloc[0]
    assert r["Change type"] == "Re-issued"


def test_before_after_correction_no_differences():
    cmp = _compare(c.recip_rows("after"), c.recip_rows("after"))
    assert cmp.differences.empty and cmp.by_change.empty


def test_two_date_pipeline_orders_by_date_and_writes(recip_files, tmp_path):
    b, a = recip_files
    path, cmp = run_two_dates(TwoDateOptions(before_file=a, after_file=b, configurable_material=c.RECIP,
                                             out=tmp_path))
    assert cmp.swapped and cmp.before.header["explosion_date"] == "07/15/2026"
    wb = load_workbook(path)
    assert wb.sheetnames == ["Summary", "Findings", "Changes", "All lines", "CS12 before (raw)",
                             "CS12 before header (raw)", "CS12 after (raw)", "CS12 after header (raw)", "Run info"]
    text = " ".join(str(v) for row in wb["Summary"].iter_rows(values_only=True) for v in row if v)
    assert configuration.ALL_OPTIONS_NOTICE in text
    assert f"Phantom emptied by change {c.CHG_UPDATE} on 08/01/2026" in text
    changes = wb["Changes"]
    assert changes.max_row - 3 == len(cmp.differences)
    link = next(cell for cell in changes[4] if cell.hyperlink)
    assert "CS12" in str(link.hyperlink.target or "") + str(link.hyperlink.location or "")


def test_two_date_cli(recip_files, tmp_path, capsys):
    b, a = recip_files
    out = tmp_path / "cmp.xlsx"
    assert main(["--cs12-before", str(b), "--cs12-after", str(a), "--out", str(out)]) == 0
    assert out.is_file()
    assert "Line check after: OK" in capsys.readouterr().out


# ------------------------------------------------------------------ configured vs configurable

def test_classify_kinds():
    plain = _load(c.recip_rows())
    with_od = _load(c.recip_rows(with_od=True))
    assert configuration.classify(plain).kind == configuration.KIND_PLAIN
    assert configuration.classify(plain, configurable=c.RECIP).kind == configuration.KIND_CONFIGURABLE
    assert configuration.classify(with_od).kind == configuration.KIND_CONFIGURABLE  # OD marks only
    assert configuration.classify(plain, configured=c.RECIP).kind == configuration.KIND_CONFIGURED
    st = configuration.classify(plain, configurable="000000000" + c.RECIP)
    assert st.notices and configuration.ALL_OPTIONS_NOTICE in st.notices[0]
    assert ("Configurable material (super BOM)", c.RECIP) in st.info


def test_rawdata_order_not_flagged(sap):
    st = configuration.classify(sap, configurable="900000300")
    assert st.kind == configuration.KIND_ORDER and not st.notices


# ------------------------------------------------------------------ optional items without rules

def test_optional_without_rule_needs_od_column():
    bom = _load(c.recip_rows())
    st = configuration.classify(bom, configurable=c.RECIP)
    assert configuration.optional_without_rule(bom, st) == []


def test_optional_without_rule():
    bom = _load(c.recip_rows(with_od=True))
    st = configuration.classify(bom, configurable=c.RECIP)
    found = configuration.optional_without_rule(bom, st)
    assert {f["part"] for f in found} == {"80006100", "80006200", "80006300"}
    assert all(f["severity"] == "High" and f["type"] == configuration.OPTIONAL_NO_RULE for f in found)
    assert "Added by change 500000000002, valid from 08/01/2026" in found[0]["detail"]


def test_pipeline_with_cs12_sap_input(tmp_path):
    sap = c.write(tmp_path / "RECIP_2026-12-04.xlsx", c.recip_rows(with_od=True))
    mac = tmp_path / "mac.csv"
    syn.macola_query_result().to_csv(mac, index=False)
    res = run_full(RunOptions(sap_file=sap, macola_file=mac, model=syn.MACOLA_MODEL, out=tmp_path / "r.xlsx",
                              configurable_material=c.RECIP))
    info = dict(res.run.run_info)
    assert info["Configurable material (super BOM)"] == c.RECIP
    assert info["Line check raw tabs"].startswith("OK")
    assert res.run.notices and configuration.ALL_OPTIONS_NOTICE in res.run.notices[0]
    an = res.run.anomalies
    assert set(an.loc[an["Type"] == configuration.OPTIONAL_NO_RULE, "Part"]) == {"80006100", "80006200", "80006300"}
    themes = set(res.run.sap_findings["Theme"])
    assert "Optional item without selection rule" in themes
    wb = load_workbook(res.path, read_only=True)
    summary = " ".join(str(v) for row in wb["Summary"].iter_rows(values_only=True) for v in row if v)
    assert configuration.ALL_OPTIONS_NOTICE in summary


def test_pipeline_plain_material_simple_comparison(tmp_path):
    sap = c.write(tmp_path / "plain.xlsx", c.recip_rows())
    mac = tmp_path / "mac.csv"
    syn.macola_query_result().to_csv(mac, index=False)
    res = run_full(RunOptions(sap_file=sap, macola_file=mac, model=syn.MACOLA_MODEL, out=tmp_path / "r.xlsx"))
    assert dict(res.run.run_info)["Configuration"].startswith(configuration.KIND_PLAIN)
    assert not res.run.notices


# ------------------------------------------------------------------ second family, same code

def test_screw_family_runs_through_same_code(tmp_path):
    b = c.write(tmp_path / "SCREW_2026-09-01.xlsx", c.screw_rows("before", with_od=True))
    a = c.write(tmp_path / "SCREW_2026-12-04.xlsx", c.screw_rows("after", with_od=True))
    path, cmp = run_two_dates(TwoDateOptions(before_file=b, after_file=a, configurable_material=c.SCREW,
                                             out=tmp_path))
    f = cmp.findings
    emptied = f[f["Finding"].str.startswith(cs12_compare.PHANTOM_EMPTIED)]
    assert list(emptied["Part"]) == ["81001000"]
    assert emptied.iloc[0]["Change number"] == c.SCREW_CHG
    no_rule = set(f.loc[f["Finding"] == configuration.OPTIONAL_NO_RULE, "Part"])
    assert no_rule == {"81002300", "81002400"}  # slide valves VI 3.0 and 4.0 without a rule
    assert cmp.status.kind == configuration.KIND_CONFIGURABLE
    assert path.is_file()


def test_no_family_hard_coded_in_new_modules():
    """Family-agnostic rule (jacob 2026-12-04): no family, material, characteristic name or value in code."""
    banned = re.compile(r"100023199|100036126|100002305|CKHE|4HTE|volume ratio|slide valve|9000003|9000004",
                        re.IGNORECASE)
    for name in ("cs12_loader.py", "cs12_compare.py", "configuration.py", "change_report.py"):
        text = (SRC / name).read_text(encoding="utf-8")
        assert not banned.search(text), name


def test_header_label_and_value_in_one_cell():
    rows = c.recip_rows()
    rows[0] = [f"Material: {c.RECIP}"]
    assert _load(rows).header["material"] == c.RECIP


def test_same_item_twice_told_apart_by_valid_from():
    """P5 (jacob 2026-12-04): an ended line and its replacement under the same parent + item number."""
    old = c.item(1, "0040", "80004000", "SCREW M10X30", qty=10, chg_to=c.CHG_UPDATE, vto=c.UPDATE_DATE)
    new = c.item(1, "0040", "80004000", "SCREW M10X30", qty=12, chg=c.CHG_UPDATE, vfrom=c.UPDATE_DATE)
    gasket = c.item(1, "0050", "80005000", "GASKET SET")
    cmp = _compare(c.rows(c.RECIP, c.RECIP_DESC, [old, new, gasket]),
                   c.rows(c.RECIP, c.RECIP_DESC, [gasket, new, old]))
    assert cmp.differences.empty
    assert (cmp.changes["Change type"] == "Unchanged").sum() == 3
