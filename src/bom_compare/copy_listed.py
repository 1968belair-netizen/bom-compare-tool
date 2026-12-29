"""Copy the SAP production-order exports for a pasted list into one folder (jacob 2026-12-29).

Reprinted / re-exported BOMs pile up in a source folder. Give a list of ZMAVs or Macola models (one per line,
same rules as "Limit to list...") and this copies the matching exports into a separate folder that the compare
tool's bulk mode is then pointed at. Sources are only read, never moved or changed.

- Matching uses the file name only (`<ZMAV>_<model>.xlsx`, a trailing "(2)" is fine), exact after
  trimming / case / spaces / dashes (batch.entry_key). K suffixes and dots are kept.
- Several copies of the same ZMAV: the newest (last modified) is copied; the others are listed as not copied.
- Everything not found is listed. Nothing is guessed.

    python -m bom_compare.copy_listed --list list.txt --source "C:\\exports" --dest "C:\\to_compare"
"""

from __future__ import annotations

import argparse
import csv
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .batch import entry_key, parse_name, parse_only


@dataclass
class CopyResult:
    copied: list = field(default_factory=list)      # (source, dest, entry, [older copies not used])
    not_found: list = field(default_factory=list)   # list entries with no file
    unreadable: list = field(default_factory=list)  # files whose name has no ZMAV_model form (never matched)


def find_files(source: Path, recursive: bool = False) -> list[Path]:
    it = source.rglob("*") if recursive else source.iterdir()
    return sorted((p for p in it if p.is_file() and not p.name.startswith("~$")
                   and p.suffix.lower() in (".xlsx", ".xlsm")), key=lambda p: str(p).lower())


def copy_listed(entries, source: Path, dest: Path, recursive: bool = False, dry_run: bool = False) -> CopyResult:
    res = CopyResult()
    files = find_files(Path(source), recursive)
    dest = Path(dest)
    by_zmav: dict[str, list[Path]] = {}
    for f in files:
        zmav, model = parse_name(f)
        if not zmav:
            res.unreadable.append(f)
            continue
        by_zmav.setdefault(zmav, []).append(f)
    # entry -> the ZMAVs it names (a ZMAV entry, or every ZMAV whose file name carries that model)
    picked: dict[str, tuple[Path, list[Path], str]] = {}
    for entry in entries:
        key = entry_key(entry)
        hits = [z for z, fs in by_zmav.items()
                if entry_key(z) == key or any(entry_key(parse_name(f)[1]) == key for f in fs)]
        if not hits:
            res.not_found.append(entry)
            continue
        for z in hits:
            fs = sorted(by_zmav[z], key=lambda p: (p.stat().st_mtime, p.name))
            picked.setdefault(z, (fs[-1], fs[:-1], entry))
    if not dry_run:
        dest.mkdir(parents=True, exist_ok=True)
    for z, (f, older, entry) in picked.items():
        target = dest / f.name
        if not dry_run:
            shutil.copy2(f, target)  # copy only: the source stays as it is
        res.copied.append((f, target, entry, older))
    return res


def write_log(res: CopyResult, path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["Result", "List entry", "File", "Modified", "Note"])
        import datetime as dt

        def stamp(p):
            return dt.datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
        for src, _t, entry, older in res.copied:
            note = ("newest of %d copies; not used: %s" % (len(older) + 1, ", ".join(o.name for o in older))
                    if older else "")
            w.writerow(["Copied", entry, src.name, stamp(src), note])
        for e in res.not_found:
            w.writerow(["NOT FOUND", e, "", "", "no file with this ZMAV or model in the file name"])
        for f in res.unreadable:
            w.writerow(["Not matchable", "", f.name, stamp(f), "file name is not <ZMAV>_<model>.xlsx"])


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m bom_compare.copy_listed", description=__doc__.split("\n\n")[0])
    p.add_argument("--list", type=Path, required=True, metavar="FILE", help="text file, one ZMAV or model per line")
    p.add_argument("--source", type=Path, required=True, help="folder holding the exports")
    p.add_argument("--dest", type=Path, required=True, help="folder to copy into (created if needed)")
    p.add_argument("--recursive", action="store_true", help="also look in sub-folders of --source")
    p.add_argument("--dry-run", action="store_true", help="show what would be copied, copy nothing")
    a = p.parse_args(argv)
    if not a.source.is_dir():
        p.error(f"source folder not found: {a.source}")
    try:
        entries = parse_only(a.list.read_text(encoding="utf-8-sig"))
    except OSError as e:
        p.error(f"can't read --list file: {e}")
    if a.dest.resolve() == a.source.resolve():
        p.error("--dest must be a different folder from --source")
    res = copy_listed(entries, a.source, a.dest, a.recursive, a.dry_run)
    verb = "Would copy" if a.dry_run else "Copied"
    for src, _t, entry, older in res.copied:
        extra = f"  (newest of {len(older) + 1}; skipped {', '.join(o.name for o in older)})" if older else ""
        print(f"{verb}: {src.name}  <- list entry {entry}{extra}")
    for e in res.not_found:
        print(f"NOT FOUND: {e}")
    if res.unreadable:
        print(f"{len(res.unreadable)} file(s) in the source have names that are not <ZMAV>_<model>.xlsx and were not matched")
    print(f"{len(res.copied)} file(s) {'would be ' if a.dry_run else ''}copied, {len(res.not_found)} list entries not found")
    if not a.dry_run:
        log = a.dest.parent / f"{a.dest.name}_copy_log.csv"
        write_log(res, log)
        print(f"Log: {log}")
    return 1 if res.not_found else 0


if __name__ == "__main__":
    sys.exit(main())
