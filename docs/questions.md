# Open decisions

Each entry: question, options, **recommended option**, and the option the thread went with while waiting. jacob decides.
When jacob approves an entry, it moves to `docs/decisions.md`.

## A. Discovery integration

## B. Layer 2

## C. Excel report and pipeline

**C6. Correction # on the Details workbook.** Jacob's note allows the Details lines to reference their correction #.
Options: (a) leave the Details workbook exactly as today; (b) add a "Correction #" column to 'Parts compared' and
'Discrepancies'. **Recommended: (a) for now** (Details unchanged, the validation goldens stay the same); (b) once the
Corrections layout is approved. Went with (a).

**C7. Overriding the "original load" rule.** Groups from the original BOM load are never classified as other-model
or variant "unless Jacob overrides". Options: (a) an editable 'Classify as other-model' list (group number) read back
from the previous report; (b) a Run info setting naming the change numbers to judge. **Recommended: (a)**, same
pattern as 'US-specific parts'. Not built yet; went with no override.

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

**P2. "SAP order vs SAP master BOM" option.** Compare the SAP production order (RawData) with the SAP master BOM
(CS12) for the same material, to tell order-specific changes (e.g. other-model housings put on the order) from
master-data errors. Uses the CS12 loader (P1, built 2026-12-04 in phase A; see decisions.md).
Options when it arrives: (a) a third comparison mode on the form ("SAP order vs SAP master BOM") reusing
Layer 1 / Layer 2 with both sides from SAP; (b) a column on the existing report marking which findings are also
on the master BOM.
**Recommended: (a) first**, then (b) once (a) is validated on a real pair of exports.

## Laptop thread

## F. Bulk folder mode (jacob 2026-12-21)

**F1. When the file name model and the model list disagree.** The file name is typed by hand, the list is a migration
file. Options: (a) the file name wins when Macola has a BOM for it, and the list's model is shown as a note;
(b) the list wins; (c) flag as Not matched. **Recommended: (a)** (built). The ZMAV is the opposite: the export's own
RawHeader wins over the typed name, and a mismatch is noted.

**F2. "Use -0DH model" lines on the schedule sheet.** Options: (a) note only on the Batch summary; (b) compare against
the replacement model automatically. **Recommended: (a)** (built): those lines say which Macola model replaces an
old one; a person should confirm before the swap changes what is compared.

**F3. Folder mode needs live Macola** (the form's Macola choice is ignored in folder mode). A saved Macola file can't
serve many models. Recommended: keep as is.
