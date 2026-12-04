"""'Findings for SAP team' sheet (jacob, 2026-12-04): one row per issue, not per part.

Each row is one thing the SAP team checks or fixes: an empty phantom, a kit, an obsolete
part, one part with a different quantity, and so on. A row carries the evidence (part
numbers, both quantities and units, the SAP order path) and a suggested check or fix.

Jacob fills in Status (Open / Confirmed / Not an issue), Reason (Jacob) and Notes. Like the
Cross-reference sheet, those three columns are read back from the previous report: rows are
matched on 'Issue key', which is built from the theme and the part numbers only, so it stays
the same from run to run. An answered issue that isn't found any more is kept at the bottom
("No longer found in this run") so no answer is lost.

Packaging stays on its own sheet and appears here as one "Packaging for separate review" row.
Nothing here changes the comparison: the rows are read from the finished run.
"""

from __future__ import annotations

import pandas as pd

from . import findings, order_issues
from .compare import INACTIVE_IN_MACOLA, MATCH, MISSING_IN_MACOLA, MISSING_IN_SAP, QTY_DIFFERS, UNIT_MISMATCH
from .normalize import match_key

SHEET = "Findings for SAP team"
REASON = findings.REASON
COLUMNS = ["Issue no.", "Theme", "What's wrong", "Evidence", "Suggested check or fix", "Severity",
           "Status", REASON, "Notes", "Issue key"]
ANSWER_COLUMNS = ["Status", REASON, "Notes"]
STATUS_CHOICES = ["Open", "Confirmed", "Not an issue"]
OPEN = "Open"
NO_LONGER_FOUND = "No longer found in this run."

# Themes, in the order they appear on the sheet
OWN_EMPTY = "This model's own phantoms empty while other-model housings carry its parts"
OTHER_MODEL = "Other-model phantom on the SAP order"
OTHER_MODEL_GROUP = "Other-model group on the SAP BOM"  # order_issues.OTHER_MODEL_GROUP
VARIANT_GROUP = "Variant group without selection rule"  # order_issues.VARIANT_GROUP
EMPTY_PHYSICAL = "Empty phantoms on physical parts"
KITS = "Kits single-part in SAP"
OBSOLETE = findings.OBSOLETE_THEME
DIFFERENT_TYPE = "Different part type in the same position"
OPTIONAL_NO_RULE = "Optional item without selection rule"  # configuration.OPTIONAL_NO_RULE
QUANTITY = "Quantity differences"
UNITS = "Unit problems"
ONE_SYSTEM = "Parts in one system only"
PACKAGING = "Packaging for separate review"
THEMES = [OWN_EMPTY, OTHER_MODEL, OTHER_MODEL_GROUP, VARIANT_GROUP, EMPTY_PHYSICAL, OPTIONAL_NO_RULE, KITS, OBSOLETE, DIFFERENT_TYPE, QUANTITY, UNITS, ONE_SYSTEM,
          PACKAGING]


def _s(v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    if isinstance(v, float):
        return f"{v:g}"
    return str(v).strip()


class _Paths:
    """(System, line number) -> path from the top level, from the run's 'All lines'."""

    def __init__(self, all_lines: pd.DataFrame):
        self.by_line = {}
        if all_lines is not None and not all_lines.empty:
            for src, line, path in zip(all_lines["Source"], all_lines["Line"], all_lines["Path"]):
                try:
                    self.by_line[(str(src), int(line))] = _s(path)
                except (TypeError, ValueError):
                    continue

    def get(self, source: str, line) -> str:
        try:
            return self.by_line.get((source, int(line)), "")
        except (TypeError, ValueError):
            return ""


def _qty(row, side: str) -> str:
    num, qty, unit = _s(row.get(f"{side} number")), _s(row.get(f"{side} qty")), _s(row.get(f"{side} unit"))
    if not num:
        return f"{side}: not on the BOM"
    if not qty:
        return f"{side} {num}: no active quantity ('{_s(row.get(f'{side} description'))}')"
    return f"{side} {num}: {qty} {unit}".rstrip() + f" ('{_s(row.get(f'{side} description'))}')"


def _part_evidence(row) -> str:
    lines = [_qty(row, "Macola"), _qty(row, "SAP")]
    if _s(row.get("SAP paths")):
        lines.append(f"SAP order path: {_s(row.get('SAP paths'))}")
    if _s(row.get("Macola paths")):
        lines.append(f"Macola path: {_s(row.get('Macola paths'))}")
    return "\n".join(lines)


def _issue(theme, key, wrong, evidence, fix, severity) -> dict:
    return {"Theme": theme, "Issue key": key, "What's wrong": wrong, "Evidence": evidence,
            "Suggested check or fix": fix, "Severity": severity}


def issues(run) -> list:
    """One dict per issue, in theme order. `run` is a report.ComparisonRun."""
    from .groups import EMPTY_ASSEMBLY, EMPTY_OTHER
    from .groups import EMPTY_PHYSICAL as G_EMPTY_PHYSICAL
    from .groups import UNIT_CHANGE
    from .matching import DIFFERENT_TYPE as M_DIFFERENT_TYPE

    l1, an = run.side_by_side, run.anomalies
    paths = _Paths(run.all_lines)
    out: list = []

    def anoms(*types):
        return an[an["Type"].isin(types)] if not an.empty else an

    def l1_rows(*statuses):
        return l1[l1["Status"].isin(statuses)] if not l1.empty else l1

    pairs = {match_key(r["SAP number"]): r for _, r in l1_rows(findings.EMPTY_PAIR).iterrows()}

    def pair_text(part) -> str:
        r = pairs.get(match_key(part))
        if r is None:
            return ""
        return (f"Macola has the part: {_s(r['Macola number'])} '{_s(r['Macola description'])}' "
                f"{_s(r['Macola qty'])} {_s(r['Macola unit'])}".rstrip())

    # 1. this model's own phantoms empty, while other-model housings carry its parts
    physical = anoms(G_EMPTY_PHYSICAL)
    physical_parts = set(physical["Part"].astype(str)) if not physical.empty else set()
    sharing = anoms(order_issues.OTHER_MODEL_MATCH)
    sharing_text = "; ".join(f"{_s(p)} '{_s(d)}'" for p, d in zip(sharing["Part"], sharing["Description"])) \
        if not sharing.empty else ""
    own = anoms(EMPTY_ASSEMBLY, EMPTY_OTHER)
    if not own.empty:
        own = own[(own["Source"] == "SAP") & ~own["Part"].astype(str).isin(physical_parts)].drop_duplicates("Part")
    for _, a in own.iterrows():
        ev = [f"SAP phantom {_s(a['Part'])} '{_s(a['Description'])}': no components on the order",
              f"SAP order path: {paths.get('SAP', a['Line'])}"]
        if pair_text(a["Part"]):
            ev.append(pair_text(a["Part"]))
        if sharing_text:
            ev.append(f"Other-model housings on this order holding this model's parts: {sharing_text}")
        out.append(_issue(
            OWN_EMPTY, f"OWN-EMPTY:{match_key(a['Part'])}",
            f"This model's phantom {_s(a['Part'])} '{_s(a['Description'])}' is empty in SAP"
            + ("; the parts sit under another model's housing phantom instead." if sharing_text else "."),
            "\n".join(ev),
            "Check the SAP BOM of this phantom: add its components, or confirm the order is built from the "
            "other model's housing on purpose.", "Review"))
    for _, a in sharing.iterrows() if not sharing.empty else []:
        out.append(_issue(
            OWN_EMPTY, f"SHARED:{match_key(a['Part'])}",
            f"Another model's housing phantom {_s(a['Part'])} '{_s(a['Description'])}' on this order holds "
            "this model's group contents.",
            f"{_s(a['Detail'])}\nSAP order path: {paths.get('SAP', a['Line'])}",
            "Check whether the order should use this model's own phantom instead of the other model's housing.",
            "Review"))

    # other-model phantoms on the order (order issue) not already listed above
    shared_parts = set(sharing["Part"].astype(str)) if not sharing.empty else set()
    for p in run.other_model:
        if p.without_rule:
            continue
        if str(p.part) in shared_parts:
            continue
        out.append(_issue(
            OTHER_MODEL, f"OTHER-MODEL:{match_key(p.part)}",
            f"Phantom {p.number} '{p.description}' belongs to model {p.model}, not to this model.",
            f"SAP phantom {p.number} with {p.line_count} line(s), not compared\n"
            f"SAP order path: {paths.get('SAP', p.line_id)}",
            "Check why the other model's phantom is on this order; remove it from this BOM if it doesn't belong.",
            "High"))

    # other-model groups and variant groups without selection rule (jacob 2026-12-04, no procurement 50)
    for p in run.other_model:
        if not p.without_rule:
            continue
        ev = [f"SAP group {p.number} '{p.description}' with {p.line_count} line(s), not compared",
              f"SAP path: {paths.get('SAP', p.line_id)}"]
        if p.change_text:
            ev.append(p.change_text[0].upper() + p.change_text[1:])
        if p.explained:
            ev.append(f"Explains the quantity difference of {len(p.explained)} part(s): {', '.join(p.explained)}")
        if p.kind == order_issues.KIND_VARIANT:
            out.append(_issue(
                VARIANT_GROUP, f"VARIANT:{match_key(p.part)}",
                f"{order_issues.VARIANT_GROUP}: {p.description}. It is for this model but a different kind, and "
                "has no selection rule, so every variant of this BOM gets it.",
                "\n".join(ev),
                "Add a selection condition (object dependency) so only the variants that need it get it, or "
                "remove it from this BOM; test in QR3 with CU50 before PR3.", "High"))
        else:
            out.append(_issue(
                OTHER_MODEL_GROUP, f"OTHER-GROUP:{match_key(p.part)}",
                f"Group {p.number} '{p.description}' belongs to model {p.model}, not to this model, and has no "
                "selection rule.",
                "\n".join(ev),
                "Add a selection condition so only that model gets it, or remove it from this BOM.", "High"))

    # 2. empty phantoms on physical parts
    for _, a in physical.drop_duplicates("Part").iterrows() if not physical.empty else []:
        ev = [f"SAP phantom {_s(a['Part'])} '{_s(a['Description'])}': no components on the order",
              f"SAP order path: {paths.get('SAP', a['Line'])}"]
        if pair_text(a["Part"]):
            ev.append(pair_text(a["Part"]))
        if _s(a["Detail"]):
            ev.append(_s(a["Detail"]))
        out.append(_issue(
            EMPTY_PHYSICAL, f"EMPTY-PHYS:{match_key(a['Part'])}",
            f"SAP has the physical part '{_s(a['Description'])}' only as an empty phantom {_s(a['Part'])}; "
            "the part won't be issued.",
            "\n".join(ev),
            "Add the physical part under the phantom in SAP (or put the part on the BOM instead of the phantom).",
            "High"))

    # 2b. optional items on a configurable material's super BOM with no selection rule (jacob 2026-12-04)
    for _, a in anoms(OPTIONAL_NO_RULE).iterrows() if not an.empty else []:
        out.append(_issue(
            OPTIONAL_NO_RULE, f"NORULE:{match_key(a['Part'])}",
            f"{_s(a['Part'])} '{_s(a['Description'])}' looks optional but has no object dependency, so every "
            "variant of the configurable material gets it.",
            _s(a["Detail"]),
            "Add a selection condition (object dependency) so only the variants that need it get it; "
            "test in QR3 with CU50 before PR3.", "High"))

    # 3. kits: a Macola group is one part in SAP
    kit_rows = l1_rows(findings.KIT_CONTENTS)
    for m_num, s_num, n in run.kits:
        inside = kit_rows[kit_rows["Note"].astype(str).str.contains(f"SAP kit {s_num} ", regex=False)] \
            if not kit_rows.empty else kit_rows
        parts = ", ".join(f"{_s(r['Macola number'])} {_s(r['Macola qty'])} {_s(r['Macola unit'])}".rstrip()
                          for _, r in inside.iterrows())
        kit = l1[l1["Part"].astype(str) == match_key(s_num)] if not l1.empty else l1
        sap_path = _s(kit["SAP paths"].iloc[0]) if not kit.empty else ""
        ev = [f"Macola group {m_num} with {n} part(s): {parts}" if parts else f"Macola group {m_num}",
              f"SAP kit {s_num}: one part, contents not in the export"]
        if sap_path:
            ev.append(f"SAP order path: {sap_path}")
        out.append(_issue(
            KITS, f"KIT:{match_key(m_num)}:{match_key(s_num)}",
            f"Macola builds {m_num} from {n} part(s); SAP has it as one kit part {s_num}.",
            "\n".join(ev),
            "Check that the SAP kit contains the same parts and quantities as the Macola group.", "Review"))

    # 4. SAP uses a part obsolete in Macola (case A High, case B Review)
    for _, r in l1_rows(findings.SAP_OBSOLETE, findings.SAP_DROPPED, INACTIVE_IN_MACOLA).iterrows():
        case_a = r["Status"] == findings.SAP_OBSOLETE
        wrong = (f"Case A: SAP uses {_s(r['SAP number'])}, obsolete in Macola; Macola uses its replacement."
                 if case_a else
                 f"Case B: SAP uses {_s(r['SAP number'])}, which Macola dropped (no replacement on the Macola BOM).")
        out.append(_issue(
            OBSOLETE, f"OBS:{match_key(r['Part'])}", wrong,
            _part_evidence(r) + (f"\n{_s(r['Note'])}" if _s(r["Note"]) else ""),
            "Verify which part BITZER US should use, and update the SAP BOM if it's the replacement."
            if case_a else "Verify whether the part is still needed on the SAP BOM.",
            "High" if case_a else "Review"))

    # 5. different part type in the same position
    for _, a in anoms(M_DIFFERENT_TYPE).iterrows() if not an.empty else []:
        out.append(_issue(
            DIFFERENT_TYPE, f"TYPE:{match_key(a['Part'])}",
            f"Macola {_s(a['Part'])} '{_s(a['Description'])}' and the SAP part in the same position are "
            "different kinds of part.",
            _s(a["Detail"]) + (f"\nMacola path: {paths.get('Macola', a['Line'])}"
                               if paths.get("Macola", a["Line"]) else ""),
            "Check which part is right for this position.", "High"))

    # 6. quantity differences
    for _, r in l1_rows(QTY_DIFFERS).iterrows():
        out.append(_issue(
            QUANTITY, f"QTY:{match_key(r['Part'])}",
            f"{_s(r['Macola number']) or _s(r['SAP number'])} '{_s(r['Macola description'])}': "
            f"Macola {_s(r['Macola qty'])} {_s(r['Macola unit'])}, SAP {_s(r['SAP qty'])} {_s(r['SAP unit'])} "
            "per compressor.",
            _part_evidence(r), "Check the quantity per compressor in SAP.", "High"))

    # 7. unit problems: one row per part
    seen_units = set()
    for _, r in l1_rows(UNIT_MISMATCH).iterrows():
        seen_units.add(str(r["Part"]))
        out.append(_issue(
            UNITS, f"UNIT:{match_key(r['Part'])}",
            f"{_s(r['Macola number']) or _s(r['SAP number'])}: Macola counts it in {_s(r['Macola unit'])}, SAP in "
            f"{_s(r['SAP unit'])}; the quantities can't be compared.",
            _part_evidence(r) + (f"\n{_s(r['Note'])}" if _s(r["Note"]) else ""),
            "Check the unit and quantity in SAP (KG is never converted).", "High"))
    for _, a in anoms(UNIT_CHANGE).iterrows() if not an.empty else []:
        if str(a["Part"]) in seen_units:
            continue
        seen_units.add(str(a["Part"]))
        out.append(_issue(
            UNITS, f"UNIT:{match_key(a['Part'])}",
            f"{_s(a['Part'])} '{_s(a['Description'])}': the unit changes across a phantom.",
            _s(a["Detail"]) + (f"\nPath: {paths.get(_s(a['Source']), a['Line'])}"
                               if paths.get(_s(a["Source"]), a["Line"]) else ""),
            "Check the unit and quantity in SAP (KG is never converted).", "High"))

    # other parts in one system only
    # (an empty SAP phantom listed above is not listed again as a part in SAP only)
    listed = {match_key(a) for a in list(physical_parts) + (list(own["Part"].astype(str)) if not own.empty else [])}
    only = l1_rows(MISSING_IN_SAP, MISSING_IN_MACOLA)
    only = only[~only["Part"].astype(str).isin(listed)] if not only.empty else only
    for _, r in only.iterrows() if not only.empty else []:
        in_macola = r["Status"] == MISSING_IN_SAP
        num = _s(r["Macola number"] if in_macola else r["SAP number"])
        desc = _s(r["Macola description"] if in_macola else r["SAP description"])
        out.append(_issue(
            ONE_SYSTEM, f"{'ONLY-MACOLA' if in_macola else 'ONLY-SAP'}:{match_key(r['Part'])}",
            f"{num} '{desc}' is {'in Macola only (missing in SAP)' if in_macola else 'in SAP only'}.",
            _part_evidence(r),
            "Add the part to the SAP BOM, or confirm it isn't needed." if in_macola
            else "Check why SAP has the part; remove it or confirm it belongs.", "High"))

    # packaging: one row
    pk = run.packaging
    pk = pk[pk["Status"] != MATCH] if not pk.empty else pk
    if not pk.empty:
        nums = [_s(a) or _s(b) for a, b in zip(pk["Macola number"], pk["SAP number"])]
        out.append(_issue(
            PACKAGING, "PACKAGING",
            f"{len(pk)} packaging line(s) differ; packaging is reviewed separately.",
            f"Part numbers: {', '.join(nums)}\nDetails on the 'Packaging (separate review)' sheet.",
            "Review packaging separately (SAP likely keeps it on separate BOMs).", "Review"))
    return out


def build(run, previous: pd.DataFrame | None = None, part_reasons: dict | None = None) -> pd.DataFrame:
    """The sheet's rows. previous: this sheet from the previous report (answers carried forward by Issue key).
    part_reasons: match key -> 'Reason (Jacob)' on 'Parts compared', used when this sheet has none yet."""
    rows = issues(run)
    answers: dict = {}
    if previous is not None and not previous.empty and "Issue key" in previous:
        for _, p in previous.iterrows():
            key = _s(p.get("Issue key"))
            if key:
                answers[key] = {c: _s(p.get(c)) for c in ANSWER_COLUMNS + ["Theme", "What's wrong", "Evidence",
                                                                           "Suggested check or fix"]}
    part_reasons = part_reasons or {}
    keys = set()
    for r in rows:
        keys.add(r["Issue key"])
        a = answers.get(r["Issue key"], {})
        r["Status"] = a.get("Status") or OPEN
        r[REASON] = a.get(REASON, "")
        r["Notes"] = a.get("Notes", "")
        if not r[REASON] and r["Issue key"].startswith("OBS:"):
            r[REASON] = part_reasons.get(r["Issue key"][4:], "")
    # answered issues not found any more stay listed, so no answer is lost
    for key, a in answers.items():
        if key in keys or not (a[REASON] or a["Notes"] or (a["Status"] and a["Status"] != OPEN)):
            continue
        wrong = a["What's wrong"]
        if not wrong.startswith(NO_LONGER_FOUND):
            wrong = f"{NO_LONGER_FOUND} Was: {wrong}"
        rows.append({"Theme": a["Theme"], "Issue key": key, "What's wrong": wrong, "Evidence": a["Evidence"],
                     "Suggested check or fix": a["Suggested check or fix"], "Severity": "",
                     "Status": a["Status"] or OPEN, REASON: a[REASON], "Notes": a["Notes"]})
    for i, r in enumerate(rows, start=1):
        r["Issue no."] = i
    return pd.DataFrame(rows, columns=COLUMNS)
