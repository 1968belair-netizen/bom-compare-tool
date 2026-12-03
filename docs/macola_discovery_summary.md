# Macola BOM discovery: sanitized summary
_Phase 1, 2026-12-03. Read-only queries. This file holds schema facts and rules only; no part data. The full report with real data stays on the work laptop in `discovery/` (gitignored)._

## Outcome
`sql/macola_bom_explosion.sql`, filtered to `active_path = 1`, reproduced the printed Macola indented BOM report for the reference model exactly: every line, in the same order, with the same level, item, quantity and unit. Runtime about 0.1 s.

## Tables and columns
- **bmprdstr_sql** (BOM lines): `item_no` parent, `comp_item_no` component, `seq_no`, `qty_per_par`, `mfg_uom` line unit, `activity_fg` (A active / O obsolete), `effectivity_dt`, `obsolete_dt`, `backflush_fg`, `bulk_issue_fg`, `scrap_factor`, `alt_item_no` (equal to item_no in the reference model: no alternate BOMs seen), `ID`.
- **imitmidx_sql** (item master): `item_desc_1`, `item_desc_2`, `uom`, `prod_cat`, `pur_or_mfg` (M/P), `stocked_fg`, `controlled_fg`, `activity_cd`, `kit_feat_fg`.

## Rules learned
1. **Padding:** item numbers are CHAR(30), left-justified, trailing spaces. Joins compare `item_no` directly (fast, index-friendly); output columns are trimmed.
2. **Format:** Macola stores item numbers with dashes; reports, Excel and SAP show them without. Matching must strip dashes (Macola) and leading zeros (SAP), and keep the original for display. Keep numbers as text.
3. **Active lines and as-of date:** a line counts when `activity_fg = 'A'` and it is in date on the as-of date (default today), on every level of its path. Obsolete lines and everything under them are returned with `active_path = 0` and go on the "Inactive in Macola" sheet, not dropped. `active_same_component > 1` marks overlapping effective dates (anomaly).
4. **Quantities:** `qty_extended` = quantity per one top model. The printed report shows this extended quantity, not qty per parent.
5. **Phantoms:** `kit_feat_fg` exists but is empty. Phantom evidence = `pur_or_mfg = 'M'` + `stocked_fg = 'N'` + has components; group category `prod_cat = '099'` and "GRP" in the description support it. Manufactured + stocked + has components = real subassembly or kit. Purchased items can also carry a BOM (seen with qty-0 reference lines).
6. **Printed report columns:** level, item (dash-less), description 1, extended qty, unit, a constant 0, a line activity marker (blank on level 1), stocked flag, bulk-issue flag, and a "second item number" that is only a display truncation (first 6 + last 2 characters), not a stored field.
7. **Model search:** `item_no LIKE 'prefix%'` on BOM parents is fast; models have `prod_cat` starting with M.

## Anomaly types confirmed in real data
Quantity-0 lines, "REPLACED BY" descriptions (and a description that changed since a report was printed), the same component entered twice in one group with different effectivity, and date-switched replacement lines.

## Printed reports are older than live data
Item `91025455` now reads "REPLACED BY 910011-50-2K" in Macola, but the printed report says "REPLACED BY 910254-55-2K". The report predates the live data, so validation against printed reports must allow for description and date-driven differences and explain each one. Decisions based on these findings: plan section 9.6.
