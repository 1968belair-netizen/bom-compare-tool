"""Check a built BOMCompare folder before it is zipped. No subprocess: reads files only.

    python packaging\\check_folder.py dist\\BOMCompare --expect-config no    (the Actions build)

The app needs no config.local.ini (built-in Macola settings), so the shipped
folder never contains one.

Checks: exe and _internal present; README, SOP and every image the SOP uses;
the exe's manifest asks for asInvoker (no admin prompt); no UPX-packed sections;
no config.local.ini (built-in settings); no real-data folders inside.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

APP = "BOMCompare"
REQUIRED = [f"{APP}.exe", "_internal", f"README_{APP}.txt", f"SOP_{APP}.html", "images"]


def manifest_text(exe: Path) -> str:
    import pefile  # installed with PyInstaller on Windows

    pe = pefile.PE(str(exe), fast_load=True)
    pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]])
    resources = getattr(pe, "DIRECTORY_ENTRY_RESOURCE", None)
    for rtype in resources.entries if resources else []:
        if rtype.id == 24:  # RT_MANIFEST
            for rid in rtype.directory.entries:
                for lang in rid.directory.entries:
                    d = lang.data.struct
                    return pe.get_data(d.OffsetToData, d.Size).decode("utf-8", errors="replace")
    return ""


def version_strings(exe: Path) -> dict:
    import pefile

    pe = pefile.PE(str(exe))
    out = {}
    for info in getattr(pe, "FileInfo", []) or []:
        for entry in info:
            for table in getattr(entry, "StringTable", []) or []:
                out.update({k.decode(errors="replace"): v.decode(errors="replace") for k, v in table.entries.items()})
    return out


def upx_sections(exe: Path) -> list[str]:
    import pefile

    pe = pefile.PE(str(exe), fast_load=True)
    names = [s.Name.rstrip(b"\0").decode(errors="replace") for s in pe.sections]
    return [n for n in names if n.upper().startswith("UPX")]


def check(folder: Path, expect_config: bool) -> list[str]:
    problems = []
    for name in REQUIRED:
        if not (folder / name).exists():
            problems.append(f"missing {name}")
    sop = folder / f"SOP_{APP}.html"
    if sop.is_file():
        for src in re.findall(r'src="([^"]+)"', sop.read_text(encoding="utf-8")):
            if not (folder / src).is_file():
                problems.append(f"SOP image missing: {src}")
    exe = folder / f"{APP}.exe"
    if exe.is_file():
        man = manifest_text(exe)
        if 'level="asInvoker"' not in man:
            problems.append("exe manifest does not request asInvoker")
        if 'requireAdministrator' in man or 'highestAvailable' in man:
            problems.append("exe manifest asks for admin rights")
        info = version_strings(exe)
        for key, want in (("CompanyName", "BITZER US"), ("ProductName", "BOM Comparison Tool")):
            if info.get(key) != want:
                problems.append(f"version info {key} is {info.get(key)!r}, expected {want!r}")
        if not info.get("FileVersion"):
            problems.append("version info FileVersion missing")
        bad = upx_sections(exe)
        if bad:
            problems.append(f"UPX-packed sections in exe: {bad}")
    if (folder / "_internal").is_dir() and not (folder / "_internal" / "bom_compare" / "ui" / "assets" / "bitzer_logo.png").is_file():
        problems.append("BITZER logo missing from _internal/bom_compare/ui/assets")
    has_config = (folder / "config.local.ini").is_file()
    if expect_config and not has_config:
        problems.append("config.local.ini missing (asked for with --expect-config yes)")
    if not expect_config and has_config:
        problems.append("config.local.ini must not be in the zip (the app uses built-in settings)")
    for forbidden in ("local", "output"):
        if (folder / forbidden).exists():
            problems.append(f"folder '{forbidden}' must not be shipped")
    return problems


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("--expect-config", choices=["yes", "no"], required=True)
    a = p.parse_args(argv)
    problems = check(a.folder, a.expect_config == "yes")
    for line in problems:
        print(f"PROBLEM: {line}")
    print("Folder check PASSED" if not problems else "Folder check FAILED")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
