# Design: SAP configuration checks (phase B/C)

Status: **design only** (Jacob, 2026-12-04). Nothing here is built until Jacob sends real exports of a family's
class, object dependencies and variant values. Phase A (CS12 loader, two-date comparison, configured vs
configurable notice, "Optional item without selection rule") is built; see `docs/decisions.md`, "Direction change".

## 1. Goal and limits

Help set up and verify SAP super BOMs and their variants against Macola, and recommend correct changes.

- **The tool never writes to SAP.** Its output is findings and a "Proposed changes" sheet. People approve each
  change, test it in QR3 (CU50), then apply it in PR3 themselves.
- **Family-agnostic.** A family is selected by its configurable material number. Characteristics, values,
  dependencies and variants are read from exports or editable tables, never from code. The same code runs any
  family (tested with a reciprocating and a screw synthetic family).
- **Independent check.** Nothing from the migration is trusted by default, including the SAP variant values
  and any mapping file. Every proposal shows its evidence.
- **Nothing dropped.** Every line, item, dependency and variant read appears in the output exactly once.

## 2. SAP model (as understood; to be confirmed with real exports)

```
Class (type 300)            characteristics, e.g. BORE, MOTOR_VOLTAGE (reciprocating) or VOLUME_RATIO, SLIDE_VALVE (screw)
  └─ allocated to
Configurable material       e.g. 100023199 (CKHE4); KMAT, item category for configurable
  └─ super BOM              all options; items carry selection conditions (object dependencies, OD)
Configured material         e.g. 100036126 (4HTE-15K); material variant with fixed characteristic values
  └─ its BOM                = super BOM filtered by the selection conditions evaluated against its values
```

CS03 on a configured material gives message 29076; its BOM exists only through the configurable material.
A plain CS12 of a configurable material lists every option (phase A notice).

## 3. Loaders (new, one per export; each keeps a raw tab, rule 0)

| Loader | SAP source (to confirm) | Produces |
|---|---|---|
| Class / characteristics | CL03 / CT04 export, or CL24N list of the family's class | `characteristics`: name, description, data type, single/multiple, values (value, description) |
| Object dependencies | CU02/CU03 per dependency, or a CS03 export with dependency text; or table CUKB/CUKN download if IT can provide it | `dependencies`: name, type (selection condition / precondition / procedure), status, text (source code) |
| Item ↔ dependency assignment | CS03 item detail "Object dependencies", or CS12/CS03 export with an OD name column | per super-BOM item: dependency names (none = goes to every variant) |
| Variant values | CU50 / MM03 "Configuration" of each configured material, or CU60 variant table | `variants`: configured material → {characteristic: value(s)} |
| Allocation | MM03 (material variant view) / CU41 | configured material → configurable material, plant, usage, alternative |

Each loader finds its header row by known column names (as the CS12 loader does), accepts the column names in
an editable mapping, and lists unknown columns on Run info. Materials with no allocation to a configurable
material use the simple comparison (phase A behaviour).

## 4. Resolver: selection conditions → a variant's BOM

A small, safe expression evaluator (no `eval`, no external parser): tokenizer + recursive-descent parser for
the subset of SAP dependency syntax used in selection conditions:

```
condition := or
or        := and ( "OR" and )*
and       := not ( "AND" not )*
not       := "NOT" not | atom
atom      := "(" or ")" | comparison | "SPECIFIED" name
comparison:= name ( "=" | "<>" | "<" | ">" | "<=" | ">=" ) value
           | name "IN" "(" value ("," value)* ")"
value     := 'text' | number
```

- Names may be prefixed with `$self.` / `$root.` (stripped). Values compare as text, or as numbers when both
  sides are numeric. Multi-value characteristics: `=` and `IN` are true when any assigned value matches.
- `SPECIFIED X` is true when the variant has any value for X.
- An item with several selection conditions is selected when any one is true (SAP ORs them); no condition =
  always selected.
- Anything the parser does not understand (procedures, tables, functions, `$PARENT`, variant tables) is **not
  guessed**: the item is marked "Condition not evaluated" and listed as a finding, so the resolved BOM is never
  silently wrong.
- Output per variant: the resolved BOM as a SAP line table (same shape as the CS12 loader's), with a
  "Selected by" column (condition name and the values that made it true).
- Validation: the resolver's BOM for a configured material is compared with a production order or CU50 result
  for the same material (independent check of the resolver itself).

## 5. Per-variant comparison with Macola

For each row of the family's Model mapping (Macola model ↔ configured material):
resolve the variant's BOM (section 4), then run the existing comparison (Layer 1 + Layer 2, findings, Findings
for SAP team) with the resolved BOM as the SAP side. One workbook per family with a family Summary
(one row per variant: High counts, main themes) and one detail workbook per variant, or a variant column on
the family sheets (to decide with Jacob, open question Q3).

**Model mapping table** (editable, read back from the previous report): Macola model, configured material,
configurable material, Confirmed (Y/N), Source, Note. Proposals: for each Macola model, the configured material
whose description contains the same model name (exact model-name rule, 4HTEU-15 ≠ 4HTE-15) and whose resolved
BOM shares the most parts with the Macola BOM; score and runner-up shown. Only confirmed rows are compared as
final; proposed rows run as "unconfirmed".

**Per-family vocabulary**: the Part types and Abbreviations sheets get an optional Family column (blank = all
families). Run info lists description words not in the vocabulary, per family.

## 6. Rule recommender

For each optional super-BOM item (phantom, or one of several alternatives, or used by only some Macola models):

1. **Evidence table**: which Macola models (via the mapping) use the item's contents (Layer 2 group match, not
   just the number), and each model's variant values.
2. **Infer a condition**: find the simplest condition over the family's characteristics that is true for every
   variant that uses the item and false for every variant that doesn't:
   single `X = v` → `X IN (v1, v2)` → conjunction of two characteristics → otherwise "no simple rule".
   Characteristics are tried in order of fewest values; all candidates are listed, best first.
3. **Confidence**: High when the rule separates all known variants and covers at least 3 users and 3 non-users;
   Medium when it separates them with fewer examples; Low with any counter-example. **Counter-examples** (variants
   the rule gets wrong) are always listed by name with their values.
4. Compare with the item's current condition (if any): same / different / missing.

The recommender never decides: every rule is a proposal with its evidence.

## 7. Family-wide impact check

Before any proposal is shown as ready, apply it (and all other proposals in the same batch) to **every**
configured material of the family with the resolver and report, per variant: items gained, items lost, and
whether the resolved BOM gets closer to Macola (High count before / after). A proposal that makes any variant
worse, or selects zero or two of a set of alternatives (e.g. no housing, or two housings), is flagged and
cannot be marked "Ready for QR3".

## 8. "Proposed changes" sheet

One row per change, editable, read back from the previous report by Change key (like 'Findings for SAP team'):

| Column | Content |
|---|---|
| Change no. / Change key | stable key: type + configurable material + item + component |
| Object | configurable material, item number, component, or dependency name |
| Type | Add selection condition, Change condition, Remove item, Add item, Change quantity, Replace component |
| Current | what SAP has now (condition text, quantity, component) |
| Proposed | the proposed value / condition text |
| Evidence | Macola models using it, variant values, counter-examples, confidence |
| Variants affected | count and list; link to the impact check |
| QR3 test steps | CU50 on each affected configured material: set the values, check the item is (not) selected; CS12/CU50 result to attach |
| Status | Proposed / Approved / Tested in QR3 / Applied in PR3 / Rejected (drop-down) |
| Approved by, date | filled by people |
| QR3 result, PR3 change number | filled by people |
| Notes | free text |

The tool fills the first eight columns only. It reads Status and the people columns back on the next run and
keeps a rejected proposal from being proposed again (like Rejected matches).

## 9. SAP exports needed (Jacob to send, family CKHE4 first)

1. Class of 100023199: characteristics and allowed values (CL03 / CT04, or CL24N).
2. Object dependencies of the super BOM: names and source text (CU03 per dependency, or a list with text).
3. CS03 (or CS12) of 100023199 **with the object-dependency column** shown, so P4's column mapping can be fixed.
4. Variant values of each configured material of the family (CU50 or MM03 configuration, or a CU60 variant
   table if one exists), at least 100036126 and 3–5 others.
5. A production order (RawData) for 100036126 after a correction, to validate the resolver.
6. The two CS12 exports of 100036126 (07/15/2026, 12/04/2026) and the hand comparison, for the phase A laptop check.
7. Before/after exports of 100002305 when its correction is done.

## 10. Open questions

- **Q1.** Are selection conditions only on super-BOM items of the configurable material, or also inside
  phantom BOMs (e.g. housing phantoms with conditions on their own items)? The resolver handles both if the
  exports carry them.
- **Q2.** Are there preconditions, procedures or variant tables in the family's dependencies? They are not
  evaluated (listed as "Condition not evaluated") until we see them.
- **Q3.** One workbook per family with all variants, or one per variant plus a family summary?
- **Q4.** Which characteristic values does Macola encode in the model name (e.g. bore, motor) so the model
  mapping can be checked from the name too?
- **Q5.** Is the same class used across plants, and is plant 6010 / usage 1 / alternative 1 always the one to
  read?
- **Q6.** Who approves proposals (name list for the Approved-by drop-down), and does the SAP team want the
  sheet in a specific change-request format?

## 11. Build order once exports arrive (one PR each)

1. Class + dependency + variant loaders with synthetic fixtures copying the real layouts.
2. Resolver with a test per operator (=, <>, IN, AND, OR, NOT, SPECIFIED) on both synthetic families; validate
   against a real production order.
3. Model mapping table with proposals; per-variant comparison.
4. Rule recommender + impact check.
5. Proposed changes sheet.
