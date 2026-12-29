import os

from bom_compare.copy_listed import copy_listed, main


def _mk(d, name, mtime):
    p = d / name
    p.write_bytes(name.encode())
    os.utime(p, (mtime, mtime))
    return p


def test_copies_newest_and_reports_missing(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "out"
    src.mkdir()
    _mk(src, "100000001_TST-10-2DU-0D.xlsx", 1000)
    _mk(src, "100000001_TST-10-2DU-0D (2).xlsx", 2000)
    _mk(src, "100000002_TST-20-2DU-0D.xlsx", 1000)
    _mk(src, "100000003_TST-30.xlsx", 1000)
    _mk(src, "notes.xlsx", 1000)
    res = copy_listed(["tst 10-2du-0d", "000000000100000002", "TST-99", "100000003"], src, dst)
    assert sorted(p.name for p in dst.iterdir()) == [
        "100000001_TST-10-2DU-0D (2).xlsx", "100000002_TST-20-2DU-0D.xlsx", "100000003_TST-30.xlsx"]
    assert res.not_found == ["TST-99"]
    assert [p.name for p in res.unreadable] == ["notes.xlsx"]
    assert len(os.listdir(src)) == 5  # sources untouched


def test_k_suffix_not_stripped_and_cli(tmp_path, capsys):
    src, dst = tmp_path / "s", tmp_path / "d"
    src.mkdir()
    _mk(src, "100000009_TST-5-4SU-0K.xlsx", 1)
    lst = tmp_path / "l.txt"
    lst.write_text("TST-5-4SU-00\n", encoding="utf-8")
    assert main(["--list", str(lst), "--source", str(src), "--dest", str(dst)]) == 1
    assert not dst.exists() or not list(dst.glob("*.xlsx"))
    assert "NOT FOUND: TST-5-4SU-00" in capsys.readouterr().out
