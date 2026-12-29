import os

from openpyxl import Workbook

from bom_compare.copy_listed import copy_listed, main


def _mk(d, name, mtime):
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    Workbook().save(p)
    os.utime(p, (mtime, mtime))
    return p


def test_newest_in_same_version_and_missing(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "out"
    _mk(src, "100000001_TST-10-2DU-0D.xlsx", 1000)
    _mk(src, "100000001_TST-10-2DU-0D (2).xlsx", 2000)
    _mk(src, "100000002_TST-20-2DU-0D.xlsx", 1000)
    _mk(src, "notes.xlsx", 1000)
    res = copy_listed(["tst 10-2du-0d", "000000000100000002", "TST-99"], src, dst)
    assert sorted(p.name for p in dst.iterdir()) == [
        "100000001_TST-10-2DU-0D (2).xlsx", "100000002_TST-20-2DU-0D.xlsx"]
    assert res.not_found == ["TST-99"] and [p.name for p in res.unreadable] == ["notes.xlsx"]


def test_version_folders_and_suffix(tmp_path):
    orig, v2, v3 = tmp_path / "Check", tmp_path / "Check REPRINT V2", tmp_path / "Check REPRINT v3"
    _mk(orig, "100000001_TST-10.xlsx", 9000)
    _mk(v2, "100000001_TST-10.xlsx", 1000)
    _mk(v3, "100000001_TST-10_V3.xlsx", 500)
    _mk(orig, "100000002_TST-20.xlsx", 1000)
    _mk(v2, "100000002_TST-20_V2.xlsx", 100)
    _mk(orig, "100000003_TST-30.xlsx", 1000)
    dst = tmp_path / "out"
    res = copy_listed(["TST-10", "TST-20", "TST-30"], [orig, v2, v3], dst)
    assert sorted(p.name for p in dst.iterdir()) == [
        "100000001_TST-10.xlsx", "100000002_TST-20.xlsx", "100000003_TST-30.xlsx"]
    got = {t.name[:9]: s.parent.name for s, t, _e, _o in res.copied}
    assert got == {"100000001": "Check REPRINT v3", "100000002": "Check REPRINT V2", "100000003": "Check"}


def test_v_subfolder_and_k_suffix_cli(tmp_path, capsys):
    src, dst = tmp_path / "s", tmp_path / "d"
    _mk(src / "V2", "100000009_TST-5-4SU-0K.xlsx", 1)
    lst = tmp_path / "l.txt"
    lst.write_text("TST-5-4SU-00\nTST-5-4SU-0K\n", encoding="utf-8")
    assert main(["--list", str(lst), "--source", str(src), "--dest", str(dst)]) == 1
    out = capsys.readouterr().out
    assert "NOT FOUND: TST-5-4SU-00" in out and "100000009_TST-5-4SU-0K.xlsx" in out
    assert (tmp_path / "d_copy_log.csv").exists()


def test_bad_copy_reported(tmp_path):
    src = tmp_path / "s"
    src.mkdir()
    (src / "100000001_TST-1.xlsx").write_bytes(b"not excel")
    res = copy_listed(["TST-1"], src, tmp_path / "d")
    assert len(res.failed) == 1 and not res.copied and not list((tmp_path / "d").iterdir())
