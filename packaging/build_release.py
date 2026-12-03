"""Release build, run on Jacob's work laptop only. Never commit or upload what it makes.

    python packaging\\build_release.py

1. Builds dist\\BOMCompare\\ (same as the Actions test build).
2. Copies config.local.ini from the repository folder into it (checked first: real values, no placeholders).
3. Checks the folder (packaging\\check_folder.py, expecting the config).
4. Zips it as output\\BOMCompare_<yyyymmdd>.zip. output\\ is gitignored.

Then: copy the zip to Documents, Unblock, Extract All, run BOMCompare.exe (docs/INSTALL.md).
"""

from __future__ import annotations

import datetime as _dt
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "packaging"))
sys.path.insert(0, str(ROOT / "src"))

import build  # noqa: E402
import check_folder  # noqa: E402

CONFIG = ROOT / "config.local.ini"
OUTPUT = ROOT / "output"


def check_config(path: Path = CONFIG) -> None:
    if not path.is_file():
        raise SystemExit(f"STOP: {path} not found. Copy config.example.ini to config.local.ini and fill it in.")
    from bom_compare.macola_sql import read_config

    read_config(path)  # raises with a plain message on placeholders or a missing [macola] section


def check_ignored() -> None:
    """Refuse to write anywhere git could pick up: output\\ and config.local.* must be gitignored."""
    rules = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    for needed in ("output/", "config.local.*"):
        if needed not in rules:
            raise SystemExit(f"STOP: .gitignore no longer contains '{needed}'. Fix that before a release build.")


def zip_folder(folder: Path, out_dir: Path = OUTPUT, today: _dt.date | None = None) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    base = out_dir / f"BOMCompare_{(today or _dt.date.today()):%Y%m%d}"
    if base.with_suffix(".zip").exists():
        base.with_suffix(".zip").unlink()
    return Path(shutil.make_archive(str(base), "zip", root_dir=folder.parent, base_dir=folder.name))


def main() -> int:
    check_ignored()
    check_config()
    folder = build.build()
    shutil.copy2(CONFIG, folder / "config.local.ini")
    problems = check_folder.check(folder, expect_config=True)
    if problems:
        for p in problems:
            print(f"PROBLEM: {p}")
        return 1
    z = zip_folder(folder)
    print(f"Release zip: {z}")
    print("It contains config.local.ini: keep it on the work network. Do not upload it or commit it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
