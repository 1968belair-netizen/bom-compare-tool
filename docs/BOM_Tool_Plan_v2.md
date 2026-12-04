# BOM Comparison Tool — Plan v2 (handoff draft)

_Updated 2026-12-03 after reviewing the first real exports for **4HTE-15-2NU-0K** (Macola) / **100036126** (SAP, plant 6010), Jacob's decisions the same day (section 9), and the Phase 1 Macola discovery results (section 9.6). Updated 2026-12-04 for the expanded purpose: verifying and correcting SAP super BOMs, variants and selection rules (section 10)._

## 1. Goal and principle
Compare BITZER US Macola BOMs with the BOMs set up in BITZER US SAP, focused on phantom (group) part numbers and their breakdowns. Output: an Excel workbook management can read — side-by-side first, discrepancy logic second.

**Expanded 2026-12-04 (section 10):** also verify and correct SAP **super BOMs, variants (configured materials) and selection rules** against Macola, for any compressor family. The tool **never writes to SAP**: it proposes changes, people approve them, test them in QR3, verify, and apply them in PR3.

**Principle:** the tool is an independent check on the SAP implementation. Nothing from the migration (mapping files, SAP data) is trusted by default; every match is earned from BOM evidence or confirmed by a person.

## 2. What the first exports showed

### 2.1 SAP file (`…_BoM_100036126_6010_20261202.xlsx`, sheet **RawData**)
**It is a production order component list, not a master BOM explosion.** Header: order 23534566, type ZP01, plant 6010, material `000000000100036126` (4HTE-15K,230/3/60,BSE85K OIL, CO2), qty 1. 238 component rows, 37 columns.

| Needed for the tool | In RawData? | Column(s) |
|---|---|---|
| Component, description | Yes | Material, Material Description |
| Quantity, unit | Yes | Requirement Quantity, Base Unit of Measure (PC, L, KG, GAL) |
| Phantom flag | **Yes** | Phantom item = `X` (36 rows) |
| Structure | Yes, one level | Order level (blank = direct; `1` = from a phantom), **Order path** (which phantom a row belongs to), Item number of reservation (row order) |
| BOM item number | Yes | BOM Item |
| Change history | Partly | Change Number (2 values) |
| Backflush, storage location | Yes | Backflush, Storage Location (not needed for comparison) |
| Procurement type / special procurement | No | (Phantom item covers the main need) |
| Material type, alt. BOM, BOM usage, valid-from | No | — |
| Deeper levels | No | Production orders only explode phantoms; a real subassembly shows as one line |

**Verdict:** RawData holds what the comparison needs (part, qty, unit, phantom flag, phantom membership). It works as the SAP input format **with two cautions**:

1. **Order ≠ master BOM.** A production order is a snapshot of the BOM on the order date and can be edited by hand. Before trusting conclusions, confirm one model against a **CS12** (or the Fiori multilevel explosion) of the master BOM.
2. **Red flag in this export — needs the SAP team:**
   - It contains **13 housing phantoms**: the expected `30809143 Housing 4HTE…, D34` plus 12 for other models (4JTEU-15L, 4HTEU-20L, 4GTEU-30L, 4FTEU-30L, each in 3 variants), each with qty 1 and **4 pistons each** (48 extra pistons on one compressor order).
   - The expected phantoms `30809143` (Housing 4HTE D34), `30809169` (Piston compl.) and `30809163` (Eccentric shaft) show **no components under them**, while the other-model housings do.
   - Likely causes: a variant ("super") BOM whose selection rules aren't working, phantom materials without a valid BOM, or a manually built order. This is exactly the kind of finding the tool should surface.
3. Other SAP observations: phantom numbers are mostly **3080xxxx** (supports the hint); US-created numbers appear as **300004xxx / 500006xxx**; the top-level material number has **leading zeros**; SAP model text "4HTE-15K…" differs from the Macola model "4HTE-15-2NU-0K".

### 2.2 Macola file (`4HTE-15-2NU-0K.xlsx`)
- **Sheet1** = a printed Macola indented BOM report exported to Excel: level shown by leading spaces in column A, 4 levels deep, 137 lines, ends with report footer rows. Several **columns are unlabeled** (A/blank, Y/N, Y/N, a second item number). Numeric item numbers were converted to numbers by Excel; some items have formats like `3080738612`, `372145016MM`, `099002102X`, and 9-digit `99xxxxxxx`. A second item-number column holds a shorter form (e.g. `3080738612` → `30807312`) — meaning unknown.
- Lines with **qty 0** (`34400603`, `34703501`) and an item described **"REPLACED BY 910254-55-2K"** (`91025455`, qty 0.085 GA) — obsolete or reference lines still on the BOM.
- **Sheet2** = a manual side-by-side attempt with VLOOKUPs. The lookup ranges aren't anchored (`A1:B238` becomes `A2:B239`… on each row), so lookups silently miss rows above — one reason a tool is needed.
- **Conclusion:** use a **direct read-only SQL pull** for Macola (decided 2026-12-02). It gives labelled columns, exact item numbers as text, and item master flags.

### 2.3 First-pass comparison (exact numbers only, this model)
- Macola: 126 distinct items · SAP: 115 distinct (73 excluding the 12 extra housings) · **57 identical numbers** in both.
- **Group/type differences already visible:**
  - Macola `30807235 GRP,HSG,4HTE-15,AIR` (housing + 4× piston/rod assembly) has no number match in SAP; its **contents** match SAP phantom `30807236 Housing 4HTEU-20L` almost exactly — except the screw (`31800002` in Macola vs `38030606` in SAP, both M8×16-10.9).
  - `30227430` piston/rod: a **subassembly** in Macola (piston, rod, thrust washer under it) but a **single part** inside SAP housing phantoms.
  - `30236193` cylinder head and `34341730` electrical connection parts: **GRP with components** in Macola, **single non-phantom line** in SAP.
  - Macola-only areas: packaging, labels, terminal box contents, paint group `99999995`. SAP-only: paint/primer/hardener, oil phantom, nameplate phantom, service valve group `300004985`.
- These confirm the two-level approach (parts vs groups) and the need for group matching by content.

## 3. Inputs (decided)
1. **Macola — direct SQL (read-only, Windows auth, work laptop)**
   - Model search like Macola's BOM screen: type `4NES` → list every BOM parent beginning with it → pick one → the tool explodes the full multi-level BOM.
   - Pull per line: top model, level, path, sequence, parent, component (as text), description 1 + 2, qty per parent, unit, item master flags (purchased/manufactured, stocked, item type, phantom/kit flag if one exists), effective/obsolete dates if present.
   - Rules: trim padding; keep item numbers as text; keep qty-0 and "REPLACED BY" lines but flag them.
2. **SAP — user selects the export file**
   - **Decided 2026-12-03: the production-order component export (RawData layout above) is the SAP input for now.**
   - ~~Later (not now): CS12~~ — **built 2026-12-04:** the CS12 multilevel export of a material (master BOM) is read too, detected automatically (section 10.3).
   - The tool reads the header (material, plant, order) and RawData; the boss's file name pattern `<MacolaModel>_BoM_<SAPmaterial>_<plant>_<date>.xlsx` gives the model pairing.

## 4. Matching and comparison rules
- **Normalize:** trim; item numbers as text; strip SAP leading zeros; units per the unit rules in section 9.2.
- **Two-level comparison:**
  - **Parts (flattened through all phantoms and subassemblies):** missing / extra / qty / unit differences = **high**.
  - **Groups:** matched by **contents**, not numbers → Match · Same contents, different number · Combined in SAP · Split in SAP · Type differs (subassembly or GRP vs phantom vs single part) · Content differs. Grouping-only differences = **review**.
- **Phantom identification (evidence, never one rule):** SAP `Phantom item = X` (strongest); Macola "GRP" in description + has components + item master flags; 3080/3081 prefix = weak hint; user overrides sheet.
- **Part-number matching:** exact → user cross-reference sheet (main source of truth, grows each run) → untrusted migration mapping (claims only; conflicts become findings) → suggestions (same position in a matched group + same qty/unit + similar description), user confirms.
- **Anomaly checks (new from this review):** the same group type appearing multiple times (e.g. 13 housings), phantoms with no components, qty 0 lines, "REPLACED BY" items, duplicate lines within one group (e.g. `37270411` twice in Macola `30800246`).

- **Scope (decided 2026-12-03): every line and part number in either BOM is compared and reported — nothing is excluded or hidden.** Lines like packaging, labels, paint and oil get a category tag so they can be sorted, but they still appear as differences.

## 5. Output (Excel)
Summary · per-model sheet (Macola left, SAP right, indented, aligned on matched parts, colour-coded) · group map · anomalies · unmatched parts + suggestions · cross-reference / overrides / unit map sheets (user-edited, read back next run).

## 6. Form
Python Windows tool (tkinter, like the RMA Tools workbench): model search box + pick list (Macola), file picker (SAP), Compare, Excel out. Folder-style packaging; no `subprocess` (SentinelOne). Read-only SQL.

## 7. Build phases
1. **Discovery (read-only):** run `macola_bom_discovery.sql` on the work laptop; confirm BOM/item master column names, phantom/kit flags, padding, the meaning of the second item number. AI review: compare the SQL explosion of 4HTE-15-2NU-0K line-by-line with the Sheet1 report export.
2. **Macola loader + model search** (SQL → normalized table), tested against the report export.
3. **SAP loader** for RawData (+ CS12, built 2026-12-04).
4. **Layer 1:** side-by-side Excel.
5. **Layer 2:** group matching, part matching, anomalies, cross-reference workflow.
6. **Windows UI** wrapper and packaging.
7. **Validation before any management review (decided 2026-12-03):** see section 9.4.
8. **Configuration (2026-12-04):** phase A built; phases B/C after real exports (section 10.5).

## 8. Open questions
1. ~~SAP team: why 12 other-model housings and empty own phantoms? Is 100036126 a variant?~~ — answered 2026-12-04 (section 10.2): 100036126 is a configured material of 100023199; change 500000037826 added the housings without selection rules and ended the own phantoms' items.
2. ~~Production order or CS12?~~ — both are read (section 10.3). A plain CS12 of a configurable material lists every option, so it is not "what gets built"; a production order is what SAP exploded for that order.
3. ~~Macola phantom flag~~ — answered: none in use (`kit_feat_fg` is empty); rule in 9.6.
4. ~~Unlabeled report columns~~ — answered in 9.6.
5. ~~Unit equivalences~~ — decided, see 9.2.
6. ~~Scope~~ — decided: everything is in scope.
7. Quantity tolerance for converted units (e.g. 0.7 GA vs 2.6 L oil) — proposed ±2 %, flagged either way.

## 9. Decisions 2026-12-03

### 9.1 SAP input
Production-order component export (RawData) for now; master-BOM (CS12) review possibly later.

### 9.2 Units: EA = PC (pieces), with safeguards
**Rule:** `EA` (Macola, "each") and `PC` (SAP, "pieces") are treated as the same unit. Every other unit pair is compared as-is, never assumed equal.

Consequences weighed:
- **Safe for counted parts** (screws, gaskets, housings), which is nearly all lines.
- **Volume/weight units need conversion, not equivalence.** This model already shows it: oil is **0.7 GA** in Macola and **2.6 L** in SAP. 0.7 US gal = 2.65 L, a ~2 % difference: "probably the same, check." Paint is GA in Macola but **KG** (top coat, hardener, primer) and GAL in SAP; volume vs. mass can't be converted without density, so those are always flagged for a person.
- **Hidden-unit risk:** a part can be EA in one system and a pack, set, pair or length (FT, M, BOX) in the other. Equivalence must never apply to those, and any unit other than EA/PC is shown in the report.
- **Kits:** a kit can be 1 EA in Macola and exploded into components in SAP (or the reverse). That's a structure difference handled by group matching, not a unit issue.
- **Future:** SAP stores per-material alternative units with conversion factors (material master). When SAP access allows, the tool should use SAP's own conversions instead of a fixed table.

**Implementation:**
- An editable **Unit map** sheet (EA=PC equivalent; GA→L 3.78541 conversion; KG never auto-converted).
- The report always shows **both original quantities and units**.
- Statuses: `Match` (same unit or EA/PC) · `Converted match` (within tolerance, flagged) · `Unit mismatch – review` (can't convert).

### 9.3 Scope
Every line item and part number in either BOM is considered; nothing is filtered out. Category tags (packaging, labels, paint, oil, electrical, housing group…) are for sorting only.

### 9.4 Validation before management sees results
No management review until the tool's accuracy is proven:
1. **Load accuracy:** for 3–5 models, the SQL explosion matches the Macola printed report line-for-line (differences explained), and the SAP loader reproduces RawData exactly (row count, quantities, phantom paths).
2. **Hand-checked sample:** Jacob manually checks one full model (4HTE-15-2NU-0K) against the tool's output; every tool finding is confirmed or explained.
3. **Known-case tests:** the tool must catch the cases already found by hand (13 housing phantoms, empty expected phantoms, piston subassembly vs part, cylinder head GRP vs single line, M8×16 screw number difference, oil unit conversion).
4. **No silent drops:** every input line appears exactly once in the output (automatic count check on every run).
5. Only then: share the 13-housing finding and the first report with management / the SAP team.

### 9.5 Development setup
- Claude Code project (beta) **BOM Comparison Tool**, using the private repo `1968belair-netizen/bom-compare-tool`.
- **Local session** on the work laptop (`C:\Users\jpopphan\Documents\BOM Comparison Tool`, or `C:\Tools\bom-compare-tool` if Documents is synced by OneDrive) handles SQL discovery, the live Macola query and real-data validation.
- **Cloud sessions** handle scaffolding, the SAP loader, the comparison engine, Excel output and tests, using synthetic fixtures. pytest runs in GitHub Actions on windows-latest.
- Real exports live in `local/` and discovery output in `discovery/` (both gitignored). Macola connection settings are built in (server BITZERSQL, database 010, Windows authentication, read-only); an optional gitignored `config.local.ini` can override them (decision 2026-12-03).

### 9.6 Macola discovery results and rules (decided 2026-12-03)
Phase 1 discovery ran read-only on the work laptop. `sql/macola_bom_explosion.sql` reproduces the printed report for 4HTE-15-2NU-0K line for line (137 of 137 lines, same order, levels, quantities and units). Schema facts are in `docs/macola_discovery_summary.md`.

1. **Item numbers: strip dashes for matching only.** Macola stores numbers with dashes (`308072-35`); SAP and printed reports show them without (`30807235`). The tool strips dashes (Macola) and leading zeros (SAP) only to match. Every sheet always shows the original number from each system.
2. **Phantom rule: strong evidence, not proof.** Macola has no usable phantom flag (`kit_feat_fg` is empty). Manufactured (`pur_or_mfg = M`) + not stocked (`stocked_fg = N`) + has components = group. "GRP" in the description is a second, independent signal. Any item where the two signals disagree is flagged for review. Manufactured + stocked + components = real subassembly or kit.
3. **Inactive lines.** By default only active lines are compared. Inactive lines (obsolete flag, or out of date on the as-of date, or under an inactive parent) are listed on an **"Inactive in Macola"** sheet, so nothing is dropped. A part in SAP that is inactive or obsolete in Macola is a **finding**.
4. **As-of date.** The Macola BOM is pulled for an as-of date (default today) that filters lines by start (`effectivity_dt`) and end (`obsolete_dt`) dates. The same component active twice under one parent on the as-of date (overlapping effective dates, e.g. `37270411` twice under `30800246` with different start dates) is flagged as an **anomaly**. The query returns `active_same_component` for this.
5. **Quantities.** The printed report shows the quantity extended per compressor. The loader reads qty per parent and calculates the extended quantity itself. Validation (9.4.1) compares extended to extended.
6. **Printed reports can be older than live data.** `91025455` now reads "REPLACED BY 910011-50-2K" in Macola, but the printed report says "REPLACED BY 910254-55-2K". Validation against printed reports must allow for description and date-driven differences, and explain each one rather than count it as a load error.
7. **Report columns (answers open question 4):** level, item (dash-less), description 1, extended qty, unit, a constant 0, line activity marker, `stocked_fg`, `bulk_issue_fg`, and a "second item number" that is only a display truncation (first 6 + last 2 characters), not used for matching.

## 10. Expanded purpose: SAP super BOMs, variants and selection rules (decided 2026-12-04)

### 10.1 Goal
Help set up and verify SAP super BOMs and their variants (configured materials) against Macola, including the
class/characteristic mapping and the selection rules, and recommend correct changes.

**The tool never writes to SAP.** Every change goes through people:

1. **Propose** – the tool lists findings and proposed changes with their evidence (Corrections workbook today,
   "Proposed changes" sheet in phase C).
2. **Approve** – Jacob / the SAP team approve each change (Status and Approved-by columns, read back next run).
3. **QR3** – the change is made and tested in the QR3 test system (CU50 per affected variant).
4. **Verify** – the tool compares exports from after the change (two-date or before/after comparison, section 10.4)
   and reruns the Macola comparison for the affected variants.
5. **PR3** – only then is the change applied in production, and verified again with a fresh export.

### 10.2 What SAP looks like (Jacob, 2026-12-04)
- A family is one **configurable material** (e.g. 100023199 "reciprocating comp., semi-hermetic CKHE4") with a
  **super BOM** that lists every option, and a class whose characteristics describe the variants.
- Items carry **selection rules** (object dependencies). An item without one goes to every variant.
- Each sold model is a **configured material** (material variant), e.g. 100036126 (4HTE-15K), allocated to the
  configurable material (plant 6010, usage 1, alternative 1). Its BOM is the super BOM resolved by its
  characteristic values; CS03 on it gives message 29076.
- Change 500000037826 (valid 08/01/2026) added 12 housing phantoms to 100023199 without selection rules and ended
  the items of 4HTE's own phantoms, which explains the 12 housings / 48 pistons on order 23534566 (section 2.1).
- The setup is believed to be the same for all compressor families.

### 10.3 Family-agnostic rules
- No family, material number, characteristic name or value is hard-coded. A family is selected by its configurable
  material number; everything else comes from exports or editable tables.
- Characteristics and values come from the family's class, loaded per family; the resolver and rule recommender work
  with whatever characteristics a family has.
- Per-family **Model mapping** table (Macola model ↔ configured material ↔ configurable material), editable, read back
  from the previous report; the tool proposes mappings (description and part overlap) for Jacob to confirm.
- Part types and abbreviations stay editable, with a per-family section allowed; Run info lists unmatched description
  words per family.
- A material with no allocation to a configurable material falls back to the simple BOM comparison (sections 1–9).
- Tests run a second synthetic family with different characteristics (a screw family with "Volume ratio" and
  "Slide valve") through the same code.

### 10.4 Inputs and comparisons
| Input / comparison | What it answers | Status |
|---|---|---|
| Production order (RawData) vs Macola | What SAP actually builds for one order | built |
| CS12 of a material vs Macola | Master BOM vs Macola; for a configurable material the notice "All options listed; not what a variant gets." | built |
| Two CS12 exports of one material (two dates, or before/after a correction) | Lines ended / added / changed by change number; "Phantom emptied by change <no.> on <date>" | built |
| Object-dependency column in a CS03/CS12 export | "Optional item without selection rule" (High) | built; column name to confirm with a real export |
| Groups without selection rules (other-model, variant, reman) | Groups added without rules, by change number | built (v0.9.5/v0.9.6) |
| Corrections workbook | Root causes, one correction per cause, Status read back | being merged |
| Class, object dependencies, variant values | Resolve each variant's BOM; recommend rules | phase B/C (design: `docs/design_configuration.md`) |

### 10.5 Phases
- **Phase A (built 2026-12-04, PR #37):** CS12 loader; two-date comparison; configured vs configurable fields and
  notice; optional items without selection rule; second synthetic family.
- **Phase B (after real exports):** loaders for class/characteristics, object-dependency text and variant values; a
  resolver that evaluates selection conditions (=, <>, IN, AND, OR, NOT, SPECIFIED) against a variant's values to
  produce its BOM; per-variant comparison with Macola; Model mapping table with proposals.
- **Phase C:** rule recommender (infers each optional item's condition from which Macola models use it, with
  confidence and counter-examples); family-wide impact check for every proposed rule; "Proposed changes" sheet
  (object, current, proposed, evidence, variants affected, QR3 test steps with CU50, approval columns).
- Exports needed and open questions: `docs/design_configuration.md` sections 9–10.

### 10.6 Validation
The plan 9.4 gate applies to every new comparison: synthetic tests first, then a laptop run on real exports checked
against a hand comparison (first: CS12 of 100036126, 07/15/2026 vs 12/04/2026, against
`SAP_100036126_CS12_Jul-vs-Dec_comparison.xlsx`), then before/after exports of a real correction (material
100002305, in progress with the SAP team). The resolver is validated against a production order of the same variant
before any rule proposal is shown as ready.

### 10.7 Releases
Releases stay deliberate and versioned. No release now; the next release comes after the Corrections workbook is
merged.

