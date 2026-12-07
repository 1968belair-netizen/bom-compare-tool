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
    blocks: list = field(default_factory=list)  # blocks of row dicts (with the Excel row number)
    sap_count: Counter = field(default_factory=Counter)
    macola_count: Counter = field(default_factory=Counter)


@dataclass
class Tool:
    path: Path
    export_date: str = ""
    model: str = ""
    parts: dict = field(default_factory=dict)  # key -> set of correction numbers
    titles: dict = field(default_factory=dict)  # correction number -> short text
    keys: dict = field(default_factory=dict)  # correction number -> Key
    texts: dict = field(default_factory=dict)  # correction number -> full proposed correction
    diffs: dict = field(default_factory=dict)  # (part key, correction number) -> Difference on 'Evidence'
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
        cur.append({"row": cells[0].row if cells[0] is not None else 0, "sap": _key(vals[0]), "level": _level(vals[3]), "macola": _key(vals[4]),
                    "note": to_text(vals[6]),
                    "sap_fill": _fill(cells[0]) if cells[0] is not None else "",
                    "mac_fill": _fill(cells[4]) if cells[4] is not None else ""})
    if cur:
        blocks.append(cur)
    d.blocks = blocks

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
        i_key = head.index("Key") if "Key" in head else None
        for r in rows[rows.index(next(x for x in rows if x and to_text(x[0]) == "#")) + 1:]:
            num = to_text(r[0]) if r else ""
            if num.isdigit():
                t.titles[int(num)] = to_text(r[i_what])[:90]
                t.texts[int(num)] = to_text(r[i_what])
                if i_key is not None:
                    t.keys[int(num)] = to_text(r[i_key])
                if i_conf is not None:
                    t.confidence[int(num)] = to_text(r[i_conf])
    h = next((i for i, r in enumerate(ev) if r and to_text(r[0]) == "Correction #"), None)
    if h is not None:
        cols = [to_text(v) for v in ev[h]]
        i_part = cols.index("Part number")
        i_diff = cols.index("Difference") if "Difference" in cols else None
        for r in ev[h + 1:]:
            if not r or not to_text(r[0]).isdigit():
                continue
            for num in to_text(r[i_part]).split(" / "):
                k = _key(num)
                if k:
                    t.parts.setdefault(k, set()).add(int(to_text(r[0])))
                    if i_diff is not None:
                        t.diffs[(k, int(to_text(r[0])))] = to_text(r[i_diff])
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
                   f"{t.keys.get(num, '')} | {', '.join(keys)} |")  # Key only: part numbers, no descriptions
    if res.diego_only:
        out.append("| Diego only | " + ", ".join(f"{k} ({'/'.join(sorted(d.kinds[k]))})" for k in res.diego_only)
                   + " |")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- findings measure (jacob 2026-12-07)

NO_ACTION_PREFIXES = ("LEFTOVER:", "MFG-KIT:", "REPLACED-IN-SAP:")
MISLABEL_PREFIXES = ("KIT:", "OBS:", "OBS-MACOLA:")  # e.g. the SE-B5 duplicate shown as a kit or "Macola dropped"
QTY_WORDS = ("qty differs", "quantity")
NO_DIFFERENCE = "no BOM difference (note on matched parts)"


@dataclass
class Flag:
    row: int
    kind: str  # SAP only (orange) / note (yellow) / packaging (red) / note text
    keys: list
    note: str = ""
    result: str = ""  # caught / mislabelled / missed
    corrections: list = field(default_factory=list)


@dataclass
class Measure:
    flags: list
    contradictions: list  # (Diego row, part key, correction number, key, difference)
    to_confirm: list  # (correction number, key, title)


def _corrections_for(tool: Tool, keys: list) -> list:
    hits = set()
    for k in keys:
        hits |= tool.parts.get(k, set())
        hits |= {n for n, text in tool.texts.items() if k and k in text.replace("-", "")}
    return sorted(hits)


def measure(tool: Tool, diego: Diego) -> Measure:
    flags = []
    for block in diego.blocks:
        red = any(r["mac_fill"] == RED or r["sap_fill"] == RED for r in block)
        if red:
            keys = [r["macola"] or r["sap"] for r in block if r["macola"] or r["sap"]]
            flags.append(Flag(block[0]["row"], KIND_PACKAGING, keys))
        others_matched = all(r["sap"] and r["sap"] == r["macola"] for r in block
                             if not (r["sap_fill"] == ORANGE or r["mac_fill"] == ORANGE))
        for r in block:
            keys = [k for k in (r["sap"], r["macola"]) if k]
            if r["sap_fill"] == ORANGE or r["mac_fill"] == ORANGE:
                f = Flag(r["row"], KIND_SAP_ONLY, keys, r["note"])
                f.structure_only = others_matched and len(block) > 1  # an SAP group around parts that match
                flags.append(f)
            elif YELLOW in (r["sap_fill"], r["mac_fill"]):
                flags.append(Flag(r["row"], KIND_NOTE, keys, r["note"]))
            elif r["note"]:
                flags.append(Flag(r["row"], "note text", keys, r["note"]))
    matched_pairs = {r["sap"] for b in diego.blocks for r in b if r["sap"] and r["sap"] == r["macola"]}
    for f in flags:
        f.corrections = _corrections_for(tool, f.keys)
        kinds = [tool.keys.get(n, "") for n in f.corrections]
        if not f.corrections:
            # a note on parts both sides have, or an SAP group whose contents match: no BOM difference to catch
            no_diff = getattr(f, "structure_only", False) or (f.kind != KIND_SAP_ONLY and f.keys
                                                              and set(f.keys) <= matched_pairs)
            f.result = NO_DIFFERENCE if no_diff else "missed"
        elif f.kind == KIND_PACKAGING:
            f.result = "caught" if any(k == "PACKAGING" or k.startswith(NO_ACTION_PREFIXES) for k in kinds) \
                else "mislabelled"
        elif all(k.startswith(MISLABEL_PREFIXES) for k in kinds):
            f.result = "mislabelled"
        else:
            f.result = "caught"
    flagged = {k for f in flags for k in f.keys}
    contradictions, used = [], set()
    for block in diego.blocks:
        for r in block:
            if not r["sap"] or r["sap"] != r["macola"] or r["note"] or r["sap_fill"] or r["mac_fill"]:
                continue
            if r["sap"] in flagged:
                continue
            for n in sorted(tool.parts.get(r["sap"], set())):
                key = tool.keys.get(n, "")
                diff = tool.diffs.get((r["sap"], n), "")
                if key.startswith(("NO-RULE:", "OTHER-MODEL:")) or key.startswith(NO_ACTION_PREFIXES):
                    continue  # reman/variant groups: a person confirms (3); no-action rows aren't findings
                if any(w in diff.lower() for w in QTY_WORDS) or key.startswith(("QTY:", "GROUP-QTY:", "DUP:")):
                    continue  # Diego's sheet has no quantities
                if (r["sap"], n) not in used:
                    used.add((r["sap"], n))
                    contradictions.append((r["row"], r["sap"], n, key, diff))
    contra_n = {c[2] for c in contradictions}
    caught_n = {n for f in flags for n in f.corrections}
    to_confirm = [(n, tool.keys.get(n, ""), tool.titles.get(n, "")) for n in sorted(tool.keys)
                  if n not in caught_n and n not in contra_n and not tool.keys.get(n, "").startswith(NO_ACTION_PREFIXES)]
    return Measure(flags, contradictions, to_confirm)


def measure_markdown(m: Measure, tool: Tool, diego: Diego, title: str = "") -> str:
    out = [f"### {title or tool.model or tool.path.stem}", ""]
    caught = sum(1 for f in m.flags if f.result == "caught")
    mis = sum(1 for f in m.flags if f.result == "mislabelled")
    missed = sum(1 for f in m.flags if f.result == "missed")
    notes = sum(1 for f in m.flags if f.result == NO_DIFFERENCE)
    out.append(f"- Tool: SAP export of **{tool.export_date or 'unknown date'}**. Diego's sheet saved **{diego.saved}** "
               "(its SAP data may be newer: a difference can be a fix already made).")
    out.append(f"- **Diego's flags caught: {caught} of {len(m.flags) - notes}** ({mis} mislabelled, {missed} missed); "
               f"{notes} more flag(s) are notes on parts both sides have (no BOM difference to catch). "
               f"**Contradictions: {len(m.contradictions)}.** Tool-only findings for a person to confirm: "
               f"{len(m.to_confirm)}.")
    out += ["", "1. Diego's flags", "", "| Row | Flag | Part numbers | Result | Tool correction(s) |", "|---|---|---|---|---|"]
    for f in m.flags:
        corr = "; ".join(f"#{n} {tool.keys.get(n, '')}" for n in f.corrections) or "-"
        keys = ", ".join(f.keys[:6]) + (" …" if len(f.keys) > 6 else "")
        out.append(f"| {f.row} | {f.kind} | {keys} | {f.result} | {corr} |")
    out += ["", "2. Contradictions (tool correction on a part Diego shows as a matched pair, not a quantity)", ""]
    if m.contradictions:
        out += ["| Diego row | Part | Tool correction | Difference |", "|---|---|---|---|"]
        out += [f"| {row} | {k} | #{n} {key} | {diff} |" for row, k, n, key, diff in m.contradictions]
    else:
        out.append("None.")
    out += ["", "3. Tool-only findings Diego's method can't show (needs a person to confirm, not a disagreement)", ""]
    out += [f"- #{n} {key}" for n, key, _title in m.to_confirm] or ["None."]
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m bom_compare.diego_check", description=__doc__.split("\n")[0])
    p.add_argument("corrections", type=Path, help="Corrections workbook of the tool")
    p.add_argument("diego", type=Path, help="Diego's manual comparison of the same model")
    p.add_argument("--title", default="")
    p.add_argument("--md", type=Path, help="also write the result to this Markdown file")
    a = p.parse_args(argv)
    tool, diego = read_tool(a.corrections), read_diego(a.diego)
    text = measure_markdown(measure(tool, diego), tool, diego, a.title)
    text += ("\n<details><summary>Appendix: part-number count (how each side lists groups)</summary>\n\n"
             + markdown(compare(tool, diego), "Part numbers").replace("### ", "#### ") + "\n</details>\n")
    if a.md:
        a.md.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
