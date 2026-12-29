"""Copy the SAP production-order exports for a pasted list into one folder (jacob 2026-12-29).

Reprinted / re-exported BOMs pile up in a source folder. Give a list of ZMAVs or Macola models (one per line,
same rules as "Limit to list...") and this copies the matching exports into a separate folder that the compare
tool's bulk mode is then pointed at. Sources are only read, never moved or changed.

- Matching uses the file name only (`<ZMAV>_<model>.xlsx`, a trailing "(2)" is fine), exact after
  trimming / case / spaces / dashes (batch.entry_key). K suffixes and dots are kept.
- Version: files in the main source folder are V1. Reprint folders are given with extra --source options (or
  sit inside the source as V2, V3...); a folder whose name ends in V2, V3... (any case) carries that version, and
  a file name ending in _V2 / _V3 carries it too. For one ZMAV the highest version wins; same version twice:
  the newest file wins. The others are listed as not copied.
- Copies are saved under the plain `<ZMAV>_<model>.xlsx` name (the _V2 suffix is dropped) so the compare tool
  reads them. The source folder and version are written to the log.
- OneDrive "online only" files are downloaded by reading them; each copy is checked (same size, opens as an
  Excel file) and a failure is reported, never skipped silently.
- Everything not found is listed. Nothing is guessed.

    python -m bom_compare.copy_listed --source "C:\\orig" --source "C:\\reprint V2" --dest "C:\\to_compare"
    (without --list you paste the list into the window, then press Enter on an empty line)
"""

from __future__ import annotations

import argparse
import csv
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .batch import entry_key, parse_name, parse_only


@dataclass
class CopyResult:
    copied: list = field(default_factory=list)      # (source, dest, entry, [older copies not used])
    not_found: list = field(default_factory=list)   # list entries with no file
    failed: list = field(default_factory=list)      # (source, problem): copy or download did not work
    unreadable: list = field(default_factory=list)  # files whose name has no ZMAV_model form (never matched)


VERSION_DIR = re.compile(r"(?:^|[\s_\-])v(\d+)$", re.IGNORECASE)
NAME_VERSION = re.compile(r"[\s_\-]*v(\d+)$", re.IGNORECASE)


def split_version(path: Path) -> tuple[str, int]:
    """(file name without a trailing _V2 and the extension, version from the name or 0)."""
    stem = path.stem.strip()
    m = NAME_VERSION.search(stem)
    if m and re.match(r"^\d{6,18}[_ ]", stem):
        return stem[:m.start()].rstrip(), int(m.group(1))
    return stem, 0


def source_folders(sources) -> list[tuple[int, Path]]:
    """[(folder version, folder)]: each source, plus V2/V3-named sub-folders of it. No version in the name = 1."""
    out = []
    for src in sources:
        src = Path(src)
        m = VERSION_DIR.search(src.name)
        out.append((int(m.group(1)) if m else 1, src))
        for d in sorted(src.iterdir()):
            m = VERSION_DIR.search(d.name)
            if d.is_dir() and m:
                out.append((int(m.group(1)), d))
    return out


def find_files(sources, recursive: bool = False) -> list[tuple[int, Path]]:
    """[(version, file)]; version = the higher of the folder's and the file name's."""
    out = []
    for ver, folder in source_folders(sources):
        it = folder.rglob("*") if recursive else folder.iterdir()
        for p in it:
            if p.is_file() and not p.name.startswith("~$") and p.suffix.lower() in (".xlsx", ".xlsm"):
                out.append((max(ver, split_version(p)[1]), p))
    return sorted(out, key=lambda t: str(t[1]).lower())


def _plain_name(f: Path) -> str:
    return split_version(f)[0] + f.suffix.lower()


def _copy_checked(src: Path, target: Path) -> str:
    """Copy (this downloads an online-only OneDrive file) and verify. Returns "" or a problem text."""
    try:
        shutil.copyfile(src, target)
        if target.stat().st_size != src.stat().st_size:
            return "copied size differs from the source (incomplete download?)"
        from openpyxl import load_workbook
        load_workbook(target, read_only=True).close()
    except Exception as e:  # noqa: BLE001 - reported, never silent
        target.unlink(missing_ok=True)
        return f"{type(e).__name__}: {e}"[:200]
    return ""


def copy_listed(entries, sources, dest: Path, recursive: bool = False, dry_run: bool = False) -> CopyResult:
    res = CopyResult()
    if isinstance(sources, (str, Path)):
        sources = [sources]
    files = find_files(sources, recursive)
    dest = Path(dest)
    by_zmav: dict[str, list[Path]] = {}
    ver_of = {f: v for v, f in files}
    for _v, f in files:
        zmav, model = parse_name(f.with_name(_plain_name(f)))
        if not zmav:
            res.unreadable.append(f)
            continue
        by_zmav.setdefault(zmav, []).append(f)
    picked: dict[str, tuple[Path, list[Path], str]] = {}
    for entry in entries:
        key = entry_key(entry)
        hits = [z for z, fs in by_zmav.items()
                if entry_key(z) == key
                or any(entry_key(parse_name(g.with_name(_plain_name(g)))[1]) == key for g in fs)]
        if not hits:
            res.not_found.append(entry)
            continue
        for z in hits:
            fs = sorted(by_zmav[z], key=lambda p: (ver_of[p], p.stat().st_mtime, str(p)))
            picked.setdefault(z, (fs[-1], fs[:-1], entry))
    if not dry_run:
        dest.mkdir(parents=True, exist_ok=True)
    for z, (f, older, entry) in picked.items():
        target = dest / _plain_name(f)
        if not dry_run:
            problem = _copy_checked(f, target)
            if problem:
                res.failed.append((f, problem))
                continue
        res.copied.append((f, target, entry, older))
    return res


def _stamp(p: Path) -> str:
    import datetime as dt
    return dt.datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")


def _where(f: Path) -> str:
    return f"{f.parent.name}/{f.name}"


def write_log(res: CopyResult, path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["Result", "List entry", "Copied as", "Source folder", "Source file", "Modified", "Note"])
        for src, tgt, entry, older in res.copied:
            note = ("highest version of %d copies; not used: %s" % (len(older) + 1, ", ".join(_where(o) for o in older))
                    if older else "")
            w.writerow(["Copied", entry, tgt.name, str(src.parent), src.name, _stamp(src), note])
        for src, problem in res.failed:
            w.writerow(["COPY FAILED", "", "", str(src.parent), src.name, _stamp(src), problem])
        for e in res.not_found:
            w.writerow(["NOT FOUND", e, "", "", "", "", "no file with this ZMAV or model in the file name"])
        for f in res.unreadable:
            w.writerow(["Not matchable", "", "", str(f.parent), f.name, _stamp(f), "file name is not <ZMAV>_<model>.xlsx"])


def read_pasted() -> str:
    print("Paste the list (one ZMAV or model per line), then press Enter on an empty line:")
    lines = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        if not line.strip():
            if lines:
                break
            continue
        lines.append(line)
    return "\n".join(lines)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m bom_compare.copy_listed", description=__doc__.split("\n\n")[0])
    p.add_argument("--list", type=Path, metavar="FILE", help="text file, one ZMAV or model per line "
                   "(left out: you paste the list into the window)")
    p.add_argument("--source", type=Path, action="append", required=True,
                   help="folder holding exports; repeat for reprint folders (V2, V3...)")
    p.add_argument("--dest", type=Path, required=True, help="folder to copy into (created if needed)")
    p.add_argument("--recursive", action="store_true", help="also look in sub-folders")
    p.add_argument("--dry-run", action="store_true", help="show what would be copied, copy nothing")
    a = p.parse_args(argv)
    for s in a.source:
        if not s.is_dir():
            p.error(f"source folder not found: {s}")
        if a.dest.resolve() == s.resolve():
            p.error("--dest must be a different folder from every --source")
    try:
        text = a.list.read_text(encoding="utf-8-sig") if a.list else read_pasted()
    except OSError as e:
        p.error(f"can't read --list file: {e}")
    entries = parse_only(text)
    if not entries:
        p.error("the list is empty")
    res = copy_listed(entries, a.source, a.dest, a.recursive, a.dry_run)
    verb = "Would copy" if a.dry_run else "Copied"
    for src, tgt, entry, older in res.copied:
        extra = f"  (highest of {len(older) + 1}; not used: {', '.join(_where(o) for o in older)})" if older else ""
        print(f"{verb}: {_where(src)} -> {tgt.name}  <- list entry {entry}{extra}")
    for src, problem in res.failed:
        print(f"COPY FAILED: {_where(src)}: {problem}")
    for e in res.not_found:
        print(f"NOT FOUND: {e}")
    if res.unreadable:
        print(f"{len(res.unreadable)} file(s) have names that are not <ZMAV>_<model>.xlsx and were not matched")
    print(f"{len(res.copied)} file(s) {'would be ' if a.dry_run else ''}copied, {len(res.failed)} failed, "
          f"{len(res.not_found)} list entries not found")
    if not a.dry_run:
        log = a.dest.parent / f"{a.dest.name}_copy_log.csv"
        write_log(res, log)
        print(f"Log: {log}")
    return 1 if (res.not_found or res.failed) else 0


if __name__ == "__main__":
    sys.exit(main())
