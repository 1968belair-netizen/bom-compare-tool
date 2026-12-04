# Open decisions

Each entry: question, options, **recommended option**, and the option the thread went with while waiting. jacob decides.
When jacob approves an entry, it moves to `docs/decisions.md`.

## A. Discovery integration

## B. Layer 2

## C. Excel report and pipeline

## D. Windows form and packaging

**D6. Form style details from RMA Tools that this thread could not see.**
The form now has a dark header band (the logo's own background, #14231E) with the BITZER logo, tool name,
subtitle and version; Tahoma 10 (sections 11 bold, title 16 bold); bold Compare button; green/red Macola
banner; exe and window icon made from the logo. Not known from here: RMA Tools' exact band colour, button
style, window size, icon file, and whether it shows the Windows user in the title bar too.
Options: (a) keep the current look and adjust once jacob shares an RMA Tools screenshot or its style file;
(b) copy RMA Tools' style module into this repo.
**Recommended: (b) if the RMA Tools code can be shared (exact match, one source of truth), else (a).**
Went with (a).

## E. Validation harness

## Planned, deferred until jacob sends a real SAP export (jacob, 2026-12-04; not built)

**P1. CS12 loader.** Read an SAP CS12 multilevel BOM export (material master BOM) as a second SAP input,
alongside the production-order RawData export the tool reads today. Columns, level markers, units and
phantom/kit flags are only known once a real CS12 export arrives, so nothing is built yet.
Options when it arrives: (a) a separate loader that produces the same line table as the RawData loader;
(b) extend the RawData loader with a CS12 layout.
**Recommended: (a)**, keeps each export's quirks in one place and the comparison unchanged.

**P2. "SAP order vs SAP master BOM" option.** Compare the SAP production order (RawData) with the SAP master BOM
(CS12) for the same material, to tell order-specific changes (e.g. other-model housings put on the order) from
master-data errors. Depends on P1.
Options when it arrives: (a) a third comparison mode on the form ("SAP order vs SAP master BOM") reusing
Layer 1 / Layer 2 with both sides from SAP; (b) a column on the existing report marking which findings are also
on the master BOM.
**Recommended: (a) first**, then (b) once (a) is validated on a real pair of exports.

## Laptop thread
