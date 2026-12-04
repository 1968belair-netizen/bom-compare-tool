"""Configured vs configurable materials, and optional items without a selection rule.

jacob 2026-12-04 (phase A items 3 and 4). SAP sets up a compressor family as a configurable
material whose super BOM lists every option; selection rules (object dependencies, OD) on
the items decide which options a configured material (variant) gets. A plain CS12 of the
configurable material ignores the configuration and lists every option, so it is not
"what gets built".

Nothing here knows a family, material number or characteristic: the user names the
configurable and configured materials (form / CLI), and everything else is read from the
export.

classify()   what kind of SAP input this is, with the Run info lines and the Summary notice
             "All options listed; not what a variant gets." for a plain explosion of a
             configurable material. A material with no configurable material named and no
             object dependencies in the export is treated as not configurable: the simple
             BOM comparison, unchanged.
optional_without_rule()
             High finding "Optional item without selection rule" for an item on a configurable
             material's BOM that looks optional and has no object dependency, so every variant
             gets it. Only when the export has an object-dependency column (cs12_loader.OD_HEADERS;
             column mapping to be confirmed with a real export, docs/questions.md P4).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .anomalies import _group_word
from .normalize import match_key, normalize_part, to_text

ALL_OPTIONS_NOTICE = "All options listed; not what a variant gets."
OPTIONAL_NO_RULE = "Optional item without selection rule"

KIND_CONFIGURABLE = "Configurable material (super BOM), plain explosion"
KIND_CONFIGURED = "Configured material (variant)"
KIND_ORDER = "Production order (configuration already applied by SAP)"
KIND_PLAIN = "Not configurable (simple BOM comparison)"


@dataclass
class ConfigStatus:
    kind: str
    material: str = ""
    configurable: str = ""
    configured: str = ""
    notices: list = field(default_factory=list)  # Summary lines
    info: list = field(default_factory=list)  # (label, value) for Run info

    @property
    def is_configurable_explosion(self) -> bool:
        return self.kind == KIND_CONFIGURABLE


def _num(text) -> str:
    return normalize_part(to_text(text), strip_leading_zeros=True)


def _has_od_marks(sap) -> bool:
    items = getattr(sap, "items", None)
    return bool(getattr(sap, "has_od_column", False) and items is not None and not items.empty
                and items["has_od"].any())


def classify(sap, configurable: str = "", configured: str = "") -> ConfigStatus:
    """Kind of SAP input from the export's header material and the materials the user named."""
    configurable, configured = _num(configurable), _num(configured)
    material = _num(sap.header.get("material", ""))
    fmt = getattr(sap, "format", "RawData")
    od = _has_od_marks(sap)
    why = ""
    if fmt == "RawData":
        kind = KIND_ORDER if (configurable or configured) else KIND_PLAIN
        why = ("A production order holds what SAP exploded for that order."
               if kind == KIND_ORDER else "No configurable material named.")
    elif configurable and material == configurable:
        kind, why = KIND_CONFIGURABLE, f"The export's material {material} is the configurable material named."
    elif configured and material == configured:
        kind = KIND_CONFIGURED
        why = (f"The export's material {material} is the configured material named. Its BOM is the configurable "
               "material's super BOM resolved by its characteristic values.")
    elif od:
        kind = KIND_CONFIGURABLE
        why = "The export has items with object dependencies, which only a configurable material's super BOM has."
    else:
        kind = KIND_PLAIN
        why = ("No configurable material named and no object dependencies in the export, so it is compared "
               "as a simple BOM.")
    st = ConfigStatus(kind=kind, material=material, configurable=configurable, configured=configured)
    if kind == KIND_CONFIGURABLE:
        st.notices.append(f"SAP input is a plain {fmt} explosion of configurable material {material or '?'}: "
                          f"{ALL_OPTIONS_NOTICE} Items without object dependencies go to every variant.")
    st.info = [
        ("Configurable material (super BOM)", configurable or "not given"),
        ("Configured material (variant)", configured or "not given"),
        ("SAP input", f"{fmt} export of {material or '?'}"),
        ("Configuration", f"{kind}. {why}"),
    ]
    if st.notices:
        st.info.append(("NOTICE", st.notices[0]))
    if fmt != "RawData":
        st.info.append(("Object-dependency column",
                        "found" if getattr(sap, "has_od_column", False)
                        else "not in this export (the 'Optional item without selection rule' check needs it)"))
    return st


def optional_without_rule(sap, status: ConfigStatus, macola_lines: pd.DataFrame | None = None) -> list[dict]:
    """High finding per item on the configurable material's own BOM (level 1) that looks optional
    and has no object dependency.

    Looks optional when it is a phantom, or one of several items of the same type side by side
    (e.g. housings of different bores). With a Macola BOM given, the detail also says whether this
    Macola model uses it. "Used by only some Macola models" needs several models of the family and
    is phase B (docs/design_configuration.md); one model alone is too weak a signal (any part
    missing in Macola would look optional).
    """
    items = getattr(sap, "items", None)
    if not status.is_configurable_explosion or not getattr(sap, "has_od_column", False):
        return []
    if items is None or items.empty:
        return []
    top = items[items["level"] == 1].copy()
    top["_type"] = top["description"].map(_group_word)
    counts = top.groupby("_type")["part"].nunique()
    macola_keys = None
    if macola_lines is not None and not macola_lines.empty:
        macola_keys = {match_key(p) for p in macola_lines["part_original"]}
    out = []
    for _, it in top.iterrows():
        if it["has_od"]:
            continue
        reasons = []
        if it["is_phantom"]:
            reasons.append("phantom")
        if it["_type"] and counts.get(it["_type"], 0) > 1:
            reasons.append(f"one of {counts[it['_type']]} '{it['_type']}' items")
        if not reasons:
            continue
        if macola_keys is not None:
            reasons.append("used by this Macola model" if match_key(it["part_original"]) in macola_keys
                           else "not used by this Macola model")
        added = ""
        if it["change_from"] or it["valid_from"]:
            added = f" Added by change {it['change_from'] or '?'}"
            if it["valid_from"]:
                added += f", valid from {it['valid_from'].strftime('%m/%d/%Y')}"
            added += "."
        out.append({
            "source": "SAP", "type": OPTIONAL_NO_RULE, "severity": "High", "part": it["part"],
            "description": it["description"], "line_id": int(it["line_id"]),
            "detail": (f"Item {it['item']} on configurable material {status.material}: looks optional "
                       f"({', '.join(reasons)}) but has no object dependency, so every variant gets it.{added}"),
        })
    return out
