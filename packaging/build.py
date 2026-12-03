"""Build the one-folder Windows app with PyInstaller.

    python packaging\\build.py

Result: dist\\BOMCompare\\ with BOMCompare.exe, _internal\\, README_BOMCompare.txt,
SOP_BOMCompare.html and images\\ (same layout as RMA Tools). No config.local.ini:
the app uses built-in Macola settings (an optional config.local.ini next to the exe overrides them). Releases are built ONLY in GitHub Actions
(build.yml, artifact BOMCompare-windows); never build or launch the exe on the laptop.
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
LOGO = ROOT / "src" / "bom_compare" / "ui" / "assets" / "bitzer_logo.png"
ICON = ROOT / "build" / "bomcompare.ico"
VERSION_FILE = ROOT / "build" / "version_info.txt"
COMPANY = "BITZER US"
PRODUCT = "BOM Comparison Tool"


def app_version() -> str:
    sys.path.insert(0, str(ROOT / "src"))
    from bom_compare import __version__

    return __version__


def version_tuple(v: str) -> tuple:
    parts = [int(p) for p in v.split(".")[:4] if p.isdigit()]
    return tuple((parts + [0, 0, 0, 0])[:4])


def make_version_file(path: Path = VERSION_FILE, version: str | None = None) -> Path:
    """Windows version resource (Properties > Details): company, product, file version."""
    version = version or app_version()
    t = version_tuple(version)
    dotted = ".".join(str(x) for x in t)
    text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={t}, prodvers={t}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', '{COMPANY}'),
      StringStruct('FileDescription', '{PRODUCT} (Macola vs SAP, read-only)'),
      StringStruct('FileVersion', '{dotted}'),
      StringStruct('InternalName', '{APP_NAME}'),
      StringStruct('OriginalFilename', '{APP_NAME}.exe'),
      StringStruct('ProductName', '{PRODUCT}'),
      StringStruct('ProductVersion', '{version}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def make_icon(logo: Path = LOGO, icon: Path = ICON) -> Path:
    """Exe icon from the BITZER logo: centred on a square of the logo's own background colour."""
    from PIL import Image

    img = Image.open(logo).convert("RGBA")
    side = max(img.size)
    square = Image.new("RGBA", (side, side), img.getpixel((0, 0)))
    square.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
    icon.parent.mkdir(parents=True, exist_ok=True)
    square.save(icon, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return icon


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
    assets = ROOT / "src" / "bom_compare" / "ui" / "assets"  # BITZER logo for the header band
    args += ["--add-data", f"{assets}{os.pathsep}bom_compare/ui/assets", "--icon", str(ICON),
             "--version-file", str(VERSION_FILE)]
    sql_dir = ROOT / "sql"
    if sql_dir.is_dir():  # macola_sql reads its queries from _MEIPASS/sql when frozen
        args += ["--add-data", f"{sql_dir}{os.pathsep}sql"]
    return args


DIST = ROOT / "dist" / APP_NAME
SHIP_FILES = [  # (source, name in the app folder)
    (ROOT / "packaging" / f"README_{APP_NAME}.txt", f"README_{APP_NAME}.txt"),
    (ROOT / "packaging" / "sop" / f"SOP_{APP_NAME}.html", f"SOP_{APP_NAME}.html"),
]


def assemble(folder: Path = DIST, images: Path | None = None) -> None:
    """Put the README, the SOP and its screenshots next to the exe (RMA Tools layout)."""
    import shutil

    for src, name in SHIP_FILES:
        shutil.copy2(src, folder / name)
    target = folder / "images"
    if target.exists():
        shutil.rmtree(target)
    target.mkdir()
    for png in sorted(Path(images or ROOT / "build" / "sop_images").glob("*.png")):
        shutil.copy2(png, target / png.name)


def build() -> Path:
    """Screenshots, PyInstaller one-folder build, then README/SOP/images. Returns dist\\BOMCompare."""
    import PyInstaller.__main__

    sys.path.insert(0, str(ROOT / "packaging"))
    import make_screenshots

    shots = ROOT / "build" / "sop_images"
    make_screenshots.make(shots)
    make_icon()
    make_version_file()
    PyInstaller.__main__.run(pyinstaller_args())
    assemble(DIST, shots)
    return DIST


def main() -> int:
    folder = build()
    print(f"Built {folder / (APP_NAME + '.exe')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
