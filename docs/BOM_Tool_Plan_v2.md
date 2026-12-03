# BOM Comparison Tool — Plan v2 (handoff draft)

_Updated 2026-12-03 after reviewing the first real exports for **4HTE-15-2NU-0K** (Macola) / **100036126** (SAP, plant 6010), Jacob's decisions the same day (section 9), and the Phase 1 Macola discovery results (section 9.6)._

## 1. Goal and principle
Compare BITZER US Macola BOMs with the BOMs set up in BITZER US SAP, focused on phantom (group) part numbers and their breakdowns. Output: an Excel workbook management can read — side-by-side first, discrepancy logic second.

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
   - Later (not now): a higher-level review against the master BOM via CS12 / Fiori multilevel export (setup guide already written). Keep the SAP loader modular so a CS12 reader can be added.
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
3. **SAP loader** for RawData (+ CS12 format later).
4. **Layer 1:** side-by-side Excel.
5. **Layer 2:** group matching, part matching, anomalies, cross-reference workflow.
6. **Windows UI** wrapper and packaging.
7. **Validation before any management review (decided 2026-12-03):** see section 9.4.

## 8. Open questions
1. SAP team: why does order 23534566 carry 12 other-model housing phantoms, and why do `30809143` / `30809169` / `30809163` have no components? Is 100036126 a variant (super) BOM?
2. SAP team: is the production-order export acceptable as "the SAP BOM", or should comparisons use CS12 of the master BOM?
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
