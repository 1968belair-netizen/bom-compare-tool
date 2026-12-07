"""Master (KMAT) super BOM facts from a CS12 export with "Assignment number" (jacob 2026-12-07, v0.9.9).

The last CS12 column "Assignment number" links an item to its object dependency (selection rule);
0 or blank = no rule, so every variant built from the master gets the item.

- no_rule_top(): level-1 items of a master export without a rule, for one High row per change number.
  Instruction kits (description says instruction) apply to every variant: Info.
- Master.trace(): where a variant's line comes from on the master (group, item, change, rule), so a
  duplicate or extra line can say "added to <group> item <n> by <change>, no rule".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .normalize import match_key, to_text

ALL_VARIANTS = re.compile(r"\bINSTR|\bINSTRUCTION|\bOP\.? ?INSTRUCTION", re.IGNORECASE)


@dataclass
class MasterLine:
    part: str
    description: str
    item: str
    level: int
    group: str  # parent part ("" at level 1)
    change: str
    valid_from: str
    has_rule: bool
    line_id: int
    group_change: str = ""  # change number of the parent group's own line

    @property
    def added_without_rule(self) -> bool:
        """No rule of its own, and not just part of its group: a level-1 item, or a line put into an existing
        group by a later change than the group's (e.g. 34703503 added to 30800671 by another change)."""
        if self.has_rule:
            return False
        return self.level == 1 or bool(self.change and self.group_change and self.change != self.group_change)

    @property
    def applies_to_all(self) -> bool:
        return bool(ALL_VARIANTS.search(self.description))


@dataclass
class Master:
    material: str = ""
    path: Path | None = None
    lines: list = field(default_factory=list)

    def trace(self, part: str, group: str = "") -> list:
        """Master lines of part (under group when given)."""
        k, g = match_key(part), match_key(group) if group else ""
        return [m for m in self.lines if match_key(m.part) == k and (not g or match_key(m.group) == g)]


def _date(v) -> str:
    return v.strftime("%m/%d/%Y") if hasattr(v, "strftime") else to_text(v)


def from_cs12(bom, path=None) -> Master | None:
    """Master facts from a loaded CS12 export; None when it has no Assignment number column."""
    items = getattr(bom, "items", None)
    if not getattr(bom, "has_od_column", False) or items is None or items.empty:
        return None
    out = Master(material=to_text(bom.header.get("material", "")).lstrip("0"), path=Path(path) if path else None)
    records = items.to_dict("records")
    change_of = {int(r["line_id"]): to_text(r.get("change_from")) for r in records}
    for r in records:
        par = r.get("parent_line_id")
        par = int(par) if par is not None and par == par else None
        out.lines.append(MasterLine(
            part=to_text(r.get("part_original")) or to_text(r.get("part")), description=to_text(r.get("description")),
            item=to_text(r.get("item")), level=int(r.get("level") or 0), group=to_text(r.get("parent_part")),
            change=to_text(r.get("change_from")), valid_from=_date(r.get("valid_from")) if r.get("valid_from") else "",
            has_rule=bool(r.get("has_od")), line_id=int(r["line_id"]),
            group_change=change_of.get(par, "") if par else ""))
    return out


def load(path) -> Master:
    from .cs12_loader import load_cs12_file
    m = from_cs12(load_cs12_file(path), path)
    if m is None:
        raise ValueError(f"{Path(path).name} has no 'Assignment number' column, so its selection rules can't be read.")
    return m


def no_rule_top(master: Master) -> list:
    """Level-1 master items without a selection rule."""
    return [m for m in master.lines if m.level == 1 and not m.has_rule]


def trace_text(master: Master | None, part: str, group: str, other_groups=()) -> str:
    """'34703503 added to 30800671 item 0160 by 500000037826, no rule; 30809416 already supplies it → remove
    item 0160', or "" when no master line of the part under group was added without a rule."""
    if master is None:
        return ""
    hits = [m for m in master.trace(part, group) if m.added_without_rule]
    if not hits:
        return ""
    m = hits[0]
    text = f"{m.part} added to {m.group or 'the master'} item {m.item}" + (f" by {m.change}" if m.change else "") \
        + ", no rule"
    others = [g for g in other_groups if match_key(g) != match_key(group)]
    if others:
        text += f"; {', '.join(others)} already supplies it → remove item {m.item}"
    return text + "."
