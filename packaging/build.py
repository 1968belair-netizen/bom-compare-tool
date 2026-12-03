"""Build the one-folder Windows app with PyInstaller.

    python packaging\\build.py

Result: dist\\BOMCompare\\BOMCompare.exe plus its _internal folder.
One-folder (not one-file) on purpose: one-file unpacks into %TEMP% on every start,
which endpoint protection such as SentinelOne tends to block. UPX is off for the
same reason. PyInstaller runs in this Python process; no subprocess is used.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_NAME = "BOMCompare"


def pyinstaller_args() -> list[str]:
    args = [
        str(ROOT / "packaging" / "launcher.py"),
        "--name", APP_NAME,
        "--onedir",
        "--windowed",
        "--noupx",
        "--noconfirm",
        "--clean",
        "--distpath", str(ROOT / "dist"),
        "--workpath", str(ROOT / "build" / "pyinstaller"),
        "--specpath", str(ROOT / "build"),
        "--paths", str(ROOT / "src"),
        "--paths", str(ROOT / "tests" / "fixtures"),
        "--collect-submodules", "bom_compare",
        "--hidden-import", "synthetic_boms",  # synthetic data for --self-test only
        "--exclude-module", "pytest",
        "--hidden-import", "pyodbc",  # macola_sql imports it lazily inside connect()
    ]
    sql_dir = ROOT / "sql"
    if sql_dir.is_dir():  # macola_sql reads its queries from _MEIPASS/sql when frozen
        args += ["--add-data", f"{sql_dir}{os.pathsep}sql"]
    return args


def main() -> int:
    import PyInstaller.__main__

    PyInstaller.__main__.run(pyinstaller_args())
    exe = ROOT / "dist" / APP_NAME / f"{APP_NAME}.exe"
    print(f"Built {exe}" if exe.exists() else f"Build finished; look in {ROOT / 'dist' / APP_NAME}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
