"""jacob's hand check of 4HTE-15-2NU-0K (2026-12-04): obsolete cases A/B/C, Reason (Jacob),
US-specific parts, packaging sheet, rejected matches, piston phantom note. Synthetic data only."""
import datetime as dt
import sys
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))

import layer2_boms as l2  # noqa: E402
import synthetic_boms as syn  # noqa: E402
from bom_compare import findings as F  # noqa: E402
from bom_compare import groups as G  # noqa: E402
from bom_compare import matching as M  # noqa: E402
from bom_compare import report as rp  # noqa: E402
from bom_compare import sheets  # noqa: E402
from bom_compare.pipeline import RunOptions, run_full  # noqa: E402
from bom_compare.report import run_comparison  # noqa: E402


def _l1(run):
    return run.side_by_side.set_index("Part")


def _texts(run):
    out = [str(x) for x in run.side_by_side["Note"]] + [str(x) for x in run.packaging["Note"]]
    out += [str(x) for x in run.anomalies.get("Detail", [])]
    out += [str(x[3]) for x in rp.main_findings(run)]
    return out


# ---- obsolete cases


def test_case_a_replacement_on_macola_bom(run):
    l1 = _l1(run)
    for old, new in (("70000185", "700001-86"), ("70000195", "70000196")):
        r = l1.loc[old]
        assert r["Status"] == F.SAP_OBSOLETE and r["Severity"] == "High"
        assert f"SAP uses a part that's obsolete in Macola" in r["Note"]
        assert f"Macola uses {new}" in r["Note"] and "Verify which part BITZER US should use." in r["Note"]


def test_case_b_no_replacement_on_macola_bom(macola, sap):
    lines = macola.lines
    lines.loc[lines["part"] == "70000196", "start_date"] = dt.date(2026, 5, 1)  # no date switch any more
    r = _l1(run_comparison(macola, sap)).loc["70000195"]
    assert r["Status"] == F.SAP_DROPPED and r["Severity"] == "Review"
    assert "SAP carries a part Macola dropped (" in r["Note"] and "no replacement on the Macola BOM" in r["Note"]
    assert "Verify whether it's still needed." in r["Note"]


def test_case_c_sap_has_the_replacement(run):
    r = _l1(run).loc["70000161"]
    assert r["Status"] == "Match"  # counted as a match (GA = GAL)
    assert "old part 70000161 obsolete in Macola" in r["Note"]


def test_main_findings_neutral_theme_with_a_and_b_counts(run):
    found = {x[0]: x for x in rp.main_findings(run)}
    _label, sev, n, ex = found[F.OBSOLETE_THEME]
    assert (sev, n) == ("High", 2) and "replacement on the Macola BOM (High): 2" in ex
    assert not any("German" in x[0] or "upersed" in x[0] for x in rp.main_findings(run))


def test_no_german_or_us_specific_text_unless_list_or_reason_says_so(run):
    assert not [t for t in _texts(run) if "German" in t or "US-specific" in t]


def test_us_specific_only_from_the_list(macola, sap):
    prev = {rp.US_SPECIFIC: pd.DataFrame([("700001-86", "test")], columns=F.US_SPECIFIC_COLUMNS)}
    run = run_comparison(macola, sap, previous_sheets=prev)
    assert "BITZER US uses a US-specific part (700001-86)." in _l1(run).loc["70000185", "Note"]
    assert "US-specific" not in _l1(run).loc["70000195", "Note"]  # its replacement is not on the list


def test_us_specific_seed():
    seed = rp.us_specific_frame(None)
    assert list(seed["Part number"]) == ["361204-03"]


# ---- read back from the previous report


@pytest.fixture
def files(tmp_path):
    sap_path = tmp_path / syn.SAP_FILE_NAME
    syn.sap_rawdata().to_excel(sap_path, sheet_name="RawData", index=False)
    mac_path = tmp_path / "macola.csv"
    syn.macola_query_result().to_csv(mac_path, index=False)
    return sap_path, mac_path


def _edit(path, sheet, fn):
    wb = load_workbook(path)
    fn(wb[sheet])
    wb.save(path)


def test_reason_and_us_specific_list_read_back(files, tmp_path):
    first = run_full(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "1.xlsx")).path
    h = sheets.HEADER_ROW

    def set_reason(ws):
        head = [c.value for c in ws[h]]
        part_col, reason_col = head.index(sheets.label(rp.PARTS, "Part")) + 1, head.index(F.REASON) + 1
        for row in range(h + 1, ws.max_row + 1):
            if str(ws.cell(row=row, column=part_col).value) == "70000195":
                ws.cell(row=row, column=reason_col, value="Simple supersession")

    def add_us(ws):
        ws.append(["70000196", "test entry"])

    _edit(first, rp.PARTS, set_reason)
    _edit(first, rp.US_SPECIFIC, add_us)
    second = run_full(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "2.xlsx",
                                 previous_report=first))
    r = _l1(second.run).loc["70000195"]
    assert r[F.REASON] == "Simple supersession" and "Reason (Jacob): Simple supersession." in r["Note"]
    assert "BITZER US uses a US-specific part (70000196)." in r["Note"]
    assert list(second.run.us_specific["Part number"].astype(str)) == ["361204-03", "70000196"]
    assert list(second.run.rejected["Macola part"].astype(str)) == ["36200101", "36111408"]


def test_reason_column_has_choices(files, tmp_path):
    path = run_full(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "1.xlsx")).path
    dv = load_workbook(path)[rp.PARTS].data_validations.dataValidation
    assert any("US-specific part" in str(d.formula1) and "Design change" in str(d.formula1) for d in dv)


# ---- packaging


def test_packaging_on_its_own_sheet_not_in_high_totals(files, tmp_path):
    res = run_full(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "1.xlsx"))
    wb = load_workbook(res.path)
    assert rp.PACKAGING_SHEET in wb.sheetnames
    parts = [str(r[2]) for r in wb[rp.PARTS].iter_rows(min_row=sheets.HEADER_ROW + 1, values_only=True)]
    pk = [str(r[2]) for r in wb[rp.PACKAGING_SHEET].iter_rows(min_row=sheets.HEADER_ROW + 1, values_only=True)]
    assert sorted(pk) == sorted(syn.EXPECTED_PACKAGING) and not set(pk) & set(parts)
    assert "High" not in set(res.run.packaging["Severity"])
    col_a = [c.value for c in wb["Summary"]["A"]]
    assert "Packaging lines for separate review: 2" in col_a


def test_field_label_is_packaging():
    from bom_compare.categories import categorize
    assert categorize("LABEL,FIELD WIRING") == "Packaging"
    assert categorize("LABEL,CAUTION") == "Label"


# ---- rejected matches


def test_rejected_pair_never_suggested():
    res = M.run_layer2(l2.macola_lines(), l2.sap_lines(), rejected={("70000803", "70000804")})
    hit = res.parts[(res.parts["Macola part"] == "70000803") & (res.parts["SAP part"] == "70000804")]
    assert hit.empty


def test_rejected_seed_and_pairs():
    pairs = rp.rejected_pairs(rp.rejected_frame(None))
    assert pairs == {("36200101", "36201003"), ("36111408", "36611421")}
    assert rp.rejected_frame(pd.DataFrame(columns=rp.REJECTED_COLUMNS)).empty  # Jacob emptied it: stays empty


# ---- piston phantom, abbreviations, open items


def test_empty_piston_phantom_mentions_rod_and_wrist_pin():
    mac = l2.build_lines([(1, "71", "GRP", 1, "EA", True), (2, "72", "X", 1, "EA", False)], "Macola")
    sap = l2.build_lines([(1, "30809169", "Piston complete", 1, "PC", True)], "SAP")
    a = G.group_anomalies(mac, sap)[0]
    assert "piston, the connecting rod and the wrist (piston) pin" in a["detail"]


def test_abbreviations_updated_and_old_seed_rows_upgraded():
    from bom_compare import parttypes
    ab = parttypes.default().frames[parttypes.ABBREVIATIONS].set_index("abbreviation")
    assert ab.loc["INT", "confidence"] == "high" and "Kriwan SE-B" in ab.loc["INT", "meaning"]
    assert "2T.2 / 2N.2" in ab.loc["2T.2N", "meaning"]
    old = pd.DataFrame([("INT", "motor protection module (Kriwan / SE-B)", "medium", "Macola"),
                        ("OCR / 2T.2N / T/P/N", "unknown: Jacob to fill in", "low", "both"),
                        ("XYZ", "my own row", "low", "both")], columns=parttypes.ABBREVIATION_COLUMNS)
    v = parttypes.from_frames(None, old).frames[parttypes.ABBREVIATIONS].set_index("abbreviation")
    assert v.loc["INT", "confidence"] == "high" and "2T.2N" in v.index and "XYZ" in v.index


def test_open_hand_check_items_on_run_info_for_that_model(macola, sap):
    macola.model = "4HTE-15-2NU-0K"
    info = [v for k, v in run_comparison(macola, sap).run_info if k == "Open hand-check items"]
    assert len(info) == 5 and any("380306-32" in x for x in info)
    macola.model = "TST-100"
    assert not [v for k, v in run_comparison(macola, sap).run_info if k == "Open hand-check items"]
