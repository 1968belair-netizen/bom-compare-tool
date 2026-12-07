"""Compare a Corrections workbook with Diego's manual comparison of the same model (jacob 2026-12-07, item 3).

    python -m bom_compare.diego_check <model>_CORRECTIONS_<date>.xlsx <Diego's model>.xlsx [--md out.md]

Diego's sheet (first sheet): SAP number (A), SAP description (B), BOM level (D, not a quantity), Macola number
(E), Macola description (F), his note (G). Blocks are separated by blank rows; a level-1 row starts a group.
Colours: green = group matched, orange = SAP only, yellow = his note, red = packaging.

Diego's differences, by part number (matching key: no dashes, no leading zeros):
    - "count differs": the part appears a different number of times on his SAP side and his Macola side
      (level-1 group rows of a block with contents are left out: groups are compared by their parts);
    - "SAP only (orange)", "note (yellow)", "packaging (red)": the coloured rows.
The tool's differences are the part numbers on the Corrections workbook's 'Evidence' sheet.
Result: agree / tool only / Diego only, with both SAP export dates. Diego's sheet may come from newer SAP data,
so a difference can be a fix already made in SAP. Only part numbers are written (no file copies).
"""

from __future__ import annotations

import argparse
import datetime as _dt
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .normalize import match_key, to_text

ORANGE, YELLOW, RED, GREEN = "FFC000", "FFFF00", "FF0000", "92D050"
KIND_COUNT, KIND_SAP_ONLY, KIND_NOTE, KIND_PACKAGING = ("count differs", "SAP only (orange)", "note (yellow)",
                                                        "packaging (red)")


@dataclass
class Diego:
    path: Path
    saved: str = ""
    kinds: dict = field(default_factory=dict)  # key -> set of kinds
    notes: dict = field(default_factory=dict)  # key -> note text
    sap_count: Counter = field(default_factory=Counter)
    macola_count: Counter = field(default_factory=Counter)


@dataclass
class Tool:
    path: Path
    export_date: str = ""
    model: str = ""
    parts: dict = field(default_factory=dict)  # key -> set of correction numbers
    titles: dict = field(default_factory=dict)  # correction number -> short text
    confidence: dict = field(default_factory=dict)  # correction number -> Exact / Judgment


def _fill(cell) -> str:
    try:
        if cell.fill is None or not cell.fill.fill_type:
            return ""
        rgb = cell.fill.fgColor.rgb
        return rgb[-6:].upper() if isinstance(rgb, str) else ""
    except Exception:  # noqa: BLE001 - theme colours etc.
        return ""


def _key(value) -> str:
    text = to_text(value)
    if not text or " " in text.strip() or not any(ch.isdigit() for ch in text):
        return ""  # NA, #N/A, notes typed in a number column
    return match_key(text)


def _level(value) -> int | None:
    text = to_text(value).strip()
    return int(text) if text.isdigit() else None


def read_diego(path) -> Diego:
    from openpyxl import load_workbook

    path = Path(path)
    wb = load_workbook(path, data_only=True)
    d = Diego(path=path)
    modified = wb.properties.modified
    d.saved = modified.strftime("%Y-%m-%d %H:%M") if modified else \
        _dt.datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    ws = wb.worksheets[0]
    blocks, cur = [], []
    for row in ws.iter_rows(min_row=1):
        cells = list(row) + [None] * (7 - len(row))
        vals = [c.value if c is not None else None for c in cells[:7]]
        if to_text(vals[0]).upper() == "SAP" and to_text(vals[4]).upper() == "MACOLA":
            continue  # title row
        if not any(to_text(v) for v in vals):
            if cur:
                blocks.append(cur)
            cur = []
            continue
        cur.append({"sap": _key(vals[0]), "level": _level(vals[3]), "macola": _key(vals[4]),
                    "note": to_text(vals[6]),
                    "sap_fill": _fill(cells[0]) if cells[0] is not None else "",
                    "mac_fill": _fill(cells[4]) if cells[4] is not None else ""})
    if cur:
        blocks.append(cur)

    def add(key, kind):
        if key:
            d.kinds.setdefault(key, set()).add(kind)

    for block in blocks:
        packaging = any(r["mac_fill"] == RED for r in block)
        for i, r in enumerate(block):
            group_row = r["level"] == 1 and len(block) > 1 and i == 0
            if r["sap_fill"] == ORANGE:
                add(r["sap"], KIND_SAP_ONLY)
            if YELLOW in (r["sap_fill"], r["mac_fill"]) or r["note"]:
                for k in (r["sap"], r["macola"]):
                    add(k, KIND_NOTE)
                    if k and r["note"]:
                        d.notes.setdefault(k, r["note"])
            if packaging and r["macola"] and not group_row:
                add(r["macola"], KIND_PACKAGING)
            if group_row:
                continue
            if r["sap"]:
                d.sap_count[r["sap"]] += 1
            if r["macola"]:
                d.macola_count[r["macola"]] += 1
    for k in set(d.sap_count) | set(d.macola_count):
        if d.sap_count[k] != d.macola_count[k] and KIND_PACKAGING not in d.kinds.get(k, set()):
            add(k, KIND_COUNT)
    return d


def read_tool(path) -> Tool:
    from openpyxl import load_workbook

    path = Path(path)
    wb = load_workbook(path, read_only=True, data_only=True)
    t = Tool(path=path)
    try:
        rows = list(wb["Corrections"].iter_rows(values_only=True))
        ev = list(wb["Evidence"].iter_rows(values_only=True))
    finally:
        wb.close()
    head = None
    for i, r in enumerate(rows):
        label, value = (to_text(r[0]) if r else ""), (to_text(r[1]) if r and len(r) > 1 else "")
        if label == "SAP export date":
            t.export_date = value
        elif label == "Model":
            t.model = value
        elif label == "#":
            head = [to_text(v) for v in r]
            break
    if head is not None:
        i_what = next((i for i, h in enumerate(head) if h.startswith(("Proposed", "What to change"))), 1)
        i_conf = head.index("Confidence") if "Confidence" in head else None
        for r in rows[rows.index(next(x for x in rows if x and to_text(x[0]) == "#")) + 1:]:
            num = to_text(r[0]) if r else ""
            if num.isdigit():
                t.titles[int(num)] = to_text(r[i_what])[:90]
                if i_conf is not None:
                    t.confidence[int(num)] = to_text(r[i_conf])
    h = next((i for i, r in enumerate(ev) if r and to_text(r[0]) == "Correction #"), None)
    if h is not None:
        cols = [to_text(v) for v in ev[h]]
        i_part = cols.index("Part number")
        for r in ev[h + 1:]:
            if not r or not to_text(r[0]).isdigit():
                continue
            for num in to_text(r[i_part]).split(" / "):
                k = _key(num)
                if k:
                    t.parts.setdefault(k, set()).add(int(to_text(r[0])))
    return t


@dataclass
class Result:
    tool: Tool
    diego: Diego
    agree: list
    tool_only: dict  # correction number -> [keys]
    diego_only: list


def compare(tool: Tool, diego: Diego) -> Result:
    t_keys, d_keys = set(tool.parts), set(diego.kinds)
    tool_only: dict = {}
    for k in sorted(t_keys - d_keys):
        tool_only.setdefault(min(tool.parts[k]), []).append(k)
    return Result(tool, diego, sorted(t_keys & d_keys), dict(sorted(tool_only.items())), sorted(d_keys - t_keys))


def markdown(res: Result, title: str = "") -> str:
    t, d = res.tool, res.diego
    out = [f"### {title or t.model or t.path.stem}", ""]
    out.append(f"- Tool: SAP export of **{t.export_date or 'unknown date'}** ({len(t.parts)} part numbers on "
               f"'Evidence'). Diego's sheet: saved **{d.saved}** ({len(d.kinds)} part numbers he marks or counts "
               "differently); the SAP data behind it may be newer than the tool's, so a Diego-only or tool-only "
               "part can be a fix already made in SAP.")
    out.append(f"- Agree: {len(res.agree)}. Tool only: {sum(len(v) for v in res.tool_only.values())}. "
               f"Diego only: {len(res.diego_only)}.")
    out += ["", "| Result | Part numbers |", "|---|---|"]
    if res.agree:
        out.append("| Agree | " + ", ".join(f"{k} (#{min(t.parts[k])}, {'/'.join(sorted(d.kinds[k]))})"
                                            for k in res.agree) + " |")
    for num, keys in res.tool_only.items():
        conf = t.confidence.get(num, "")
        out.append(f"| Tool only, correction #{num}{' (' + conf + ')' if conf else ''}: "
                   f"{t.titles.get(num, '')[:60]} | {', '.join(keys)} |")
    if res.diego_only:
        out.append("| Diego only | " + ", ".join(f"{k} ({'/'.join(sorted(d.kinds[k]))})" for k in res.diego_only)
                   + " |")
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m bom_compare.diego_check", description=__doc__.split("\n")[0])
    p.add_argument("corrections", type=Path, help="Corrections workbook of the tool")
    p.add_argument("diego", type=Path, help="Diego's manual comparison of the same model")
    p.add_argument("--title", default="")
    p.add_argument("--md", type=Path, help="also write the result to this Markdown file")
    a = p.parse_args(argv)
    text = markdown(compare(read_tool(a.corrections), read_diego(a.diego)), a.title)
    if a.md:
        a.md.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
