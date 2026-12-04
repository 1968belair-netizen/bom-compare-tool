"""Part types, abbreviations, specs and obsolete-by-description notes (jacob, 2026-12-03).

Used for MATCHING ONLY. Nothing here changes what the report shows: raw numbers and
descriptions are always written as given; derived values get their own columns
("Part type", "Replaced by (from description)").

Two editable sheets drive it, seeded from `seeds.py` and read back from the previous report
like the Unit map:

Part types      part_type | macola_patterns | sap_patterns | notes
Abbreviations   abbreviation | meaning | confidence | seen_in

Reading a description (`Vocabulary.part_type`):
1. Obsolete / replaced prefixes ("OBS-REPLACED BY 343517-80", "RPLCD BY ...", "OBS- USE ...",
   "OBS,SCRAP") and purchasing notes (VMI, MOQ, ORDER ROLLS ONLY) are stripped.
2. Spec overrides win anywhere in the text ("any text with DIN 7603" = Sealing ring).
3. Macola style (no lower-case letters: Macola, and SAP's US-created 300004xxx / 500006xxx
   items) is read noun-first: the longest comma-token pattern at the start (PLT,VLV = Valve
   plate beats PLT = Plate). SAP English is read by the longest pattern at the start, then
   the first known noun further on ("Gasket valve plate" = Gasket, "Valve plate" = Valve plate);
   a description ending in "parts" is a group. If one style finds nothing the other is tried.
"""

from __future__ import annotations

import io
import re
from collections import Counter
from dataclasses import dataclass, field

import pandas as pd

from . import seeds
from .normalize import match_key

PART_TYPES = "Part types"
ABBREVIATIONS = "Abbreviations"
PART_TYPE_COLUMNS = ["part_type", "macola_patterns", "sap_patterns", "notes"]
ABBREVIATION_COLUMNS = ["abbreviation", "meaning", "confidence", "seen_in"]
PACKAGING = "Packaging"
GROUP_HINT = "skip for suggestions"  # a part type whose name says this is never suggested

_PAREN = re.compile(r"\(([^)]*)\)")
_LOWER = re.compile(r"[a-z]")

# --- obsolete / replaced notes (BITZER US Macola practice) -------------------

_NUM = r"[0-9][0-9A-Z\-./]*"
_NUMS = rf"{_NUM}(?:\s*(?:,|/|&|\bAND\b|\bOR\b)\s*{_NUM})*"
_REPLACED_BY = re.compile(rf"(?:^|[\s,\-])(?:REPLACED|RPLCD|REPL\.?|REP\.?)\s*BY\b[\s:]*({_NUMS})?")
_OBS_USE = re.compile(rf"^\s*OBS(?:OLETE)?\b\.?[\s\-,:]*USE\b[\s:]*({_NUMS})?")
_OBS = re.compile(r"^\s*OBS(?:OLETE)?\b")
_REPLACES = re.compile(rf"\b(?:REPLACES|RPLCS|RPLS)\b[\s:]*({_NUMS})")
_STRIP_REPLACED = re.compile(
    rf"^\s*(?:OBS(?:OLETE)?\b\.?[\s\-,:]*)?(?:(?:REPLACED|RPLCD|REPL\.?|REP\.?)\s*BY|USE)\b[\s:]*(?:{_NUMS})?[\s,;\-]*")
_STRIP_OBS = re.compile(r"^\s*OBS(?:OLETE)?\b\.?[\s\-,:]*(?:SCRAP\b[\s,\-]*)?")
_STRIP_PURCHASING = re.compile(r"\b(?:VMI|MOQ(?:\s*[:=]?\s*\d+)?|ORDER ROLLS ONLY)\b[\s,]*", re.I)


@dataclass
class ObsoleteNote:
    obsolete: bool = False
    reason: str = ""  # the marker found, e.g. "REPLACED BY"
    replaced_by: list = field(default_factory=list)  # numbers as written in the description
    replaces: list = field(default_factory=list)  # "REPLACES xxx": a link only, not obsolete


def _numbers(text: str | None) -> list:
    if not text:
        return []
    parts = re.split(r"\s*(?:,|/|&|\bAND\b|\bOR\b)\s*", text)
    return [p.strip(" .-") for p in parts if sum(ch.isdigit() for ch in p) >= 4]


def obsolete_note(description) -> ObsoleteNote:
    """Obsolete signal and replacement numbers read from a description (the description is not changed)."""
    up = str(description or "").upper()
    out = ObsoleteNote()
    m = _REPLACED_BY.search(up)
    if m:
        out.obsolete, out.reason, out.replaced_by = True, "REPLACED BY", _numbers(m.group(1))
    else:
        m = _OBS_USE.match(up)
        if m:
            out.obsolete, out.reason, out.replaced_by = True, "OBS- USE", _numbers(m.group(1))
        elif _OBS.match(up):
            out.obsolete, out.reason = True, "OBS"
    r = _REPLACES.search(up)
    if r:
        out.replaces = _numbers(r.group(1))
    return out


def replacement_keys(number: str) -> list:
    """Match keys to try for a replacement number: as written, then without trailing '-xx' segments
    ('910011-50-2K' -> 910011502K, 91001150)."""
    keys, text = [], str(number or "").strip()
    while text:
        k = match_key(text)
        if k and k not in keys:
            keys.append(k)
        if "-" not in text:
            break
        text = text.rsplit("-", 1)[0]
        if sum(ch.isdigit() for ch in text) < 7:
            break
    return keys


def strip_notes(description) -> str:
    """Description without obsolete prefixes and purchasing notes, for reading the part type only."""
    text = str(description or "")
    up = text.upper()
    m = _STRIP_REPLACED.match(up) or _STRIP_OBS.match(up)
    if m and m.end():
        text = text[m.end():]
    return _STRIP_PURCHASING.sub("", text).strip(" ,;-")


# --- specs -------------------------------------------------------------------

_SPEC_RULES = [
    ("bore", re.compile(r"(?<![A-Z0-9])D(30|34|38|41)(?![0-9])"), lambda m: f"D{m.group(1)}"),
    ("thread", re.compile(r"(?<![A-Z0-9])M(\d{1,2})(?:\s*[X×]\s*(\d+(?:[.,]\d+)?))?(?![0-9])"),
     lambda m: f"M{m.group(1)}" + (f"X{m.group(2).replace(',', '.')}" if m.group(2) else "")),
    ("thread", re.compile(r"(\d+/\d+)(?:\s*-\s*(\d+))?\s*(?:\"|IN)?\s*(UNF|UNC|NPTF|NPT)\b"),
     lambda m: f"{m.group(1)}{'-' + m.group(2) if m.group(2) else ''} {m.group(3)}"),
    ("standard", re.compile(r"\b(DIN|ISO)\s*-?\s*(\d{2,5})\b"), lambda m: f"{m.group(1)} {m.group(2)}"),
    ("size", re.compile(r"(?<![A-Z0-9])([A-Z]?\d+(?:[.,]\d+)?(?:\s*[X×]\s*\d+(?:[.,]\d+)?){2})(?![0-9])"),
     lambda m: re.sub(r"\s+", "", m.group(1)).replace(",", ".").replace("×", "X")),
    ("CRII", re.compile(r"(\d)\s*X\s*CR\s*II\b"), lambda m: f"{m.group(1)}xCRII"),
    ("CRII", re.compile(r"(?<![0-9X\s])\s*\bCR\s*II\b|\bCR2\b"), lambda m: "CRII"),
    ("HP", re.compile(r"(\d+(?:[.,]\d+)?)\s*HP\b"), lambda m: f"{m.group(1).replace(',', '.')} HP"),
]


def specs(description) -> dict:
    """kind -> set of values: bore (D34), thread (M24X1.5, 3/8-24 UNF), standard (DIN 7603),
    size (A10X16X2), CRII (1xCRII), HP."""
    up = str(description or "").upper()
    out: dict = {}
    for kind, rx, fmt in _SPEC_RULES:
        for m in rx.finditer(up):
            if kind == "CRII" and "CRII" in out and any(v.endswith("xCRII") for v in out["CRII"]):
                continue
            out.setdefault(kind, set()).add(fmt(m))
    return out


def spec_conflicts(a: dict, b: dict) -> list:
    """'bore D34 vs D38' for each kind both have with no value in common."""
    return [f"{k} {', '.join(sorted(a[k]))} vs {', '.join(sorted(b[k]))}"
            for k in sorted(set(a) & set(b)) if not (a[k] & b[k])]


def shared_specs(a: dict, b: dict) -> list:
    return sorted(v for k in set(a) & set(b) for v in a[k] & b[k])


# --- vocabulary --------------------------------------------------------------

def _csv(text: str) -> pd.DataFrame:
    return pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)


def seed_frames() -> dict:
    return {PART_TYPES: _csv(seeds.PART_TYPES_CSV), ABBREVIATIONS: _csv(seeds.ABBREVIATIONS_CSV)}


@dataclass
class Vocabulary:
    macola: list = field(default_factory=list)  # (tokens tuple, type)
    sap: list = field(default_factory=list)  # (lower-case phrase, type)
    sap_end: list = field(default_factory=list)  # (last word(s), type), from "... parts"
    overrides: list = field(default_factory=list)  # (regex, type)
    groups: set = field(default_factory=set)
    abbreviations: dict = field(default_factory=dict)  # lower-case key -> meaning
    known_words: set = field(default_factory=set)
    frames: dict = field(default_factory=dict)  # the sheets as read, written back unchanged
    _cache: dict = field(default_factory=dict, repr=False)
    _abbrev_rx: object = field(default=None, repr=False)

    # -- reading
    def part_type(self, description) -> str:
        key = str(description or "")
        if key not in self._cache:
            self._cache[key] = self._part_type(key)
        return self._cache[key]

    def _part_type(self, description) -> str:
        text = strip_notes(description)
        if not text:
            return ""
        up = text.upper()
        for rx, name in self.overrides:
            if rx.search(up):
                return name
        readers = (self._macola_type, self._sap_type) if not _LOWER.search(text) else (self._sap_type, self._macola_type)
        for read in readers:
            found = read(text)
            if found:
                return found
        return ""

    def is_group(self, part_type: str) -> bool:
        return part_type in self.groups

    def _macola_type(self, text: str) -> str:
        toks = [t.strip() for t in text.upper().split(",") if t.strip()]
        if not toks:
            return ""
        best, best_n = "", 0
        for tokens, name in self.macola:
            n = len(tokens)
            if n > best_n and tuple(toks[:n]) == tokens:
                best, best_n = name, n
        if best:
            return best
        first_word = re.split(r"[\s\-/]+", toks[0])[0]
        return next((name for tokens, name in self.macola if tokens == (first_word,)), "")

    def _sap_type(self, text: str) -> str:
        t = " ".join(text.lower().replace(",", ", ").split())
        words = re.findall(r"[a-z]+", t)
        starts = [0] + [m.end() for m in re.finditer(r"[\s,/(]+", t)]
        first = self._longest_at(t, 0)
        if words and not (first and words[-1] in first[0].split()):
            for end, name in self.sap_end:
                if words[-len(end.split()):] == end.split():
                    return name
        if first:
            return first[1]
        for pos in starts[1:]:
            hit = self._longest_at(t, pos)
            if hit:
                return hit[1]
        return ""

    def _longest_at(self, t: str, pos: int):
        best = None
        for pat, name in self.sap:
            if t.startswith(pat, pos) and _boundary(t, pos + len(pat)) and (best is None or len(pat) > len(best[0])):
                best = (pat, name)
        return best

    # -- similarity
    def expand(self, text) -> str:
        """Lower-case text with abbreviations written out (for letter similarity only)."""
        t = " " + str(text or "").lower().replace(",", " , ") + " "
        if self.abbreviations:
            if self._abbrev_rx is None:
                keys = sorted(self.abbreviations, key=len, reverse=True)
                self._abbrev_rx = re.compile(r"(?<![a-z0-9])(" + "|".join(re.escape(k) for k in keys) + r")(?![a-z0-9])")
            t = self._abbrev_rx.sub(lambda m: self.abbreviations[m.group(1)], t)
        return " ".join(t.replace(" , ", " ").split())

    def unknown_words(self, descriptions) -> Counter:
        """Words matching no part type pattern or abbreviation, counted over the descriptions."""
        out: Counter = Counter()
        for d in descriptions:
            for w in re.findall(r"[A-Za-z]{2,}", strip_notes(d)):
                lw = w.lower()
                if lw not in self.known_words:
                    out[w.upper()] += 1
        return out


def _boundary(t: str, i: int) -> bool:
    if i >= len(t) or not t[i].isalpha():
        return True
    if t[i] == "s" and (i + 1 >= len(t) or not t[i + 1].isalpha()):
        return True  # plural
    return False


_STOP = {"for", "with", "w", "and", "of", "the", "in", "on", "to", "by", "x", "mm", "a", "an", "no", "not",
         "compl", "f", "gr", "acc"}


def _upgrade_seed_rows(ab: pd.DataFrame) -> pd.DataFrame:
    """Unchanged old seed rows -> the current seed rows (edited rows stay as written)."""
    from .seeds import ABBREVIATION_UPGRADES
    rows, changed = [], False
    for r in ab[ABBREVIATION_COLUMNS].itertuples(index=False):
        key = tuple(str(x or "").strip() for x in r)
        changed |= key in ABBREVIATION_UPGRADES
        rows += ABBREVIATION_UPGRADES.get(key, [tuple(r)])
    if not changed or any(c not in ABBREVIATION_COLUMNS for c in ab.columns):
        return ab  # nothing to upgrade (or extra columns to keep as they are)
    return pd.DataFrame(rows, columns=ABBREVIATION_COLUMNS)


def from_frames(part_types: pd.DataFrame | None = None, abbreviations: pd.DataFrame | None = None) -> Vocabulary:
    """Vocabulary from the two sheets (seeds where a sheet is missing or empty)."""
    seed = seed_frames()
    pt = part_types if part_types is not None and not part_types.empty else seed[PART_TYPES]
    ab = abbreviations if abbreviations is not None and not abbreviations.empty else seed[ABBREVIATIONS]
    pt = _with_columns(pt, PART_TYPE_COLUMNS)
    ab = _upgrade_seed_rows(_with_columns(ab, ABBREVIATION_COLUMNS))
    v = Vocabulary(frames={PART_TYPES: pt, ABBREVIATIONS: ab})
    known: set = set(_STOP)
    for r in pt.itertuples(index=False):
        name = str(r.part_type or "").strip()
        if not name:
            continue
        if GROUP_HINT in name.lower():
            v.groups.add(name)
        for pat in str(r.macola_patterns or "").split(";"):
            pat = pat.strip()
            known |= set(re.findall(r"[a-z]{2,}", pat.lower()))
            if not pat:
                continue
            if pat.lower().startswith("any text with "):
                v.overrides.append((_override_rx(pat[len("any text with "):]), name))
                continue
            conds = [c.strip() for c in _PAREN.findall(pat)]
            withs = [c[5:].strip() for c in conds if c.lower().startswith("with ")]
            for w in withs:
                v.overrides.append((_override_rx(w), name))
            if withs:
                continue
            tokens = tuple(t.strip().upper() for t in _PAREN.sub("", pat).split(",") if t.strip())
            if tokens:
                v.macola.append((tokens, name))
        for pat in str(r.sap_patterns or "").split(";"):
            pat = " ".join(_PAREN.sub("", pat).lower().split())
            known |= set(re.findall(r"[a-z]{2,}", pat))
            if not pat:
                continue
            if pat.startswith("..."):
                end = pat.strip(". ")
                if end:
                    v.sap_end.append((end, name))
            elif "..." not in pat:
                v.sap.append((pat, name))
    for r in ab.itertuples(index=False):
        keys = [k.strip().lower() for k in str(r.abbreviation or "").split(" / ") if k.strip()]
        meaning = " ".join(_PAREN.sub("", str(r.meaning or "")).split())
        known |= set(re.findall(r"[a-z]{2,}", " ".join(keys) + " " + str(r.meaning or "").lower()))
        if not keys or not meaning or ":" in meaning or str(r.confidence or "").strip().lower() == "low":
            continue
        parts = [p.strip() for p in meaning.split(" / ")]
        for i, k in enumerate(keys):
            v.abbreviations[k] = parts[i] if len(parts) == len(keys) else " ".join(parts)
    v.known_words = known
    return v


def _override_rx(text: str):
    return re.compile(r"(?<![A-Z0-9])" + r"\s*".join(re.escape(w) for w in text.upper().split()) + r"(?![0-9])")


def _with_columns(frame: pd.DataFrame, columns: list) -> pd.DataFrame:
    frame = frame.copy()
    for c in columns:
        if c not in frame.columns:
            frame[c] = ""
    return frame[columns + [c for c in frame.columns if c not in columns]].fillna("")


_DEFAULT: Vocabulary | None = None


def default() -> Vocabulary:
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = from_frames()
    return _DEFAULT
