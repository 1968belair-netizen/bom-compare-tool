import synthetic_boms as syn
from bom_compare import pipeline
from bom_compare.__main__ import EXIT_DROPPED, EXIT_ERROR, main
from bom_compare.report import NoSilentDropsError


def _files(tmp_path):
    sap_path = tmp_path / syn.SAP_FILE_NAME
    syn.sap_rawdata().to_excel(sap_path, sheet_name="RawData", index=False)
    mac_path = tmp_path / "macola.csv"
    syn.macola_query_result().to_csv(mac_path, index=False)
    return sap_path, mac_path


def test_cli_end_to_end(tmp_path, capsys):
    sap_path, mac_path = _files(tmp_path)
    out = tmp_path / "report.xlsx"
    assert main(["--sap", str(sap_path), "--macola", str(mac_path), "--model", syn.MACOLA_MODEL,
                 "--as-of", "2026-12-03", "--out", str(out), "--output", "both"]) == 0
    printed = capsys.readouterr().out
    assert out.exists() and "Line check SAP: OK" in printed and "Not validated" in printed
    # second run reads the edited sheets back; the old option names still work
    for flag in ("--previous", "--crossref", "--unit-map"):
        assert main(["--sap", str(sap_path), "--macola", str(mac_path), flag, str(out),
                     "--out", str(tmp_path / f"r{flag}.xlsx"), "--output", "both"]) == 0


def test_cli_default_writes_side_by_side_only(tmp_path, capsys):
    sap_path, mac_path = _files(tmp_path)
    folder = tmp_path / "s"
    assert main(["--sap", str(sap_path), "--macola", str(mac_path), "--model", syn.MACOLA_MODEL,
                 "--out", str(folder)]) == 0
    printed = capsys.readouterr().out
    written = sorted(x.name for x in folder.iterdir())
    assert len(written) == 1 and written[0].startswith("BOM_compare_") and "_900000100_" in written[0] and "Line check SAP: OK" in printed
    from openpyxl import load_workbook
    assert load_workbook(folder / written[0]).sheetnames == ["Summary", "Side by side"]


def test_cli_corrections_only_is_still_available(tmp_path, capsys):
    sap_path, mac_path = _files(tmp_path)
    folder = tmp_path / "o"
    assert main(["--sap", str(sap_path), "--macola", str(mac_path), "--model", syn.MACOLA_MODEL,
                 "--out", str(folder), "--output", "corrections"]) == 0
    printed = capsys.readouterr().out
    written = sorted(x.name for x in folder.iterdir())
    assert len(written) == 1 and "_CORRECTIONS_" in written[0]
    assert "Summary: " in printed and "Line check SAP: OK" in printed


def test_cli_plain_errors(tmp_path, capsys):
    sap_path, mac_path = _files(tmp_path)
    assert main(["--sap", str(tmp_path / "missing.xlsx"), "--macola", str(mac_path)]) == EXIT_ERROR
    assert "ERROR:" in capsys.readouterr().out


def test_cli_stops_on_dropped_line(tmp_path, capsys, monkeypatch):
    sap_path, mac_path = _files(tmp_path)

    def boom(*a, **k):
        raise NoSilentDropsError("SAP: 24 lines in output, 25 in input")

    monkeypatch.setattr("bom_compare.__main__.run_full", boom)
    assert main(["--sap", str(sap_path), "--macola", str(mac_path)]) == EXIT_DROPPED
    assert "STOPPED" in capsys.readouterr().out


def test_cli_search(monkeypatch, capsys):
    class FakeSql:
        @staticmethod
        def search_models(prefix):
            return [(f"{prefix}-1", "first"), (f"{prefix}-2", "second")]

    monkeypatch.setattr(pipeline, "_optional", lambda name: FakeSql if name == "macola_sql" else None)
    assert main(["--search", "TST"]) == 0
    assert "TST-1\tfirst" in capsys.readouterr().out


def test_cli_needs_inputs(capsys):
    import pytest
    with pytest.raises(SystemExit):
        main(["--sap", "x.xlsx"])
