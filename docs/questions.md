# Open decisions

Each entry: question, options, **recommended option**, and the option the thread went with while waiting. jacob decides.

## A. Discovery integration

## B. Layer 2

## C. Excel report and pipeline

**C1. How does a report stop saying "NOT VALIDATED"?**
Options: (a) `--validated-by "<name> <date>"` on the command line / `RunOptions.validated_by`, printed on the Summary; (b) a setting in `config.local.ini`, so every run on the laptop is marked validated; (c) never automatic: you remove the banner by hand.
**Recommended: (a)**, because it is a deliberate act per run and records who signed off. Went with (a).

**C2. SAP numbers on the sheets: as given (`000000000070000101`) or without leading zeros?**
Plan 9.6.1 says every sheet shows the original number from each system. Options: (a) original as given; (b) zeros stripped for readability, original kept on 'All lines'.
**Recommended: (a)**, per 9.6.1. 'Parts compared' uses the matching key (no zeros, no dashes). Went with (a).

**C3. Inactive Macola lines on 'Side by side'?**
Options: (a) left off 'Side by side', listed on 'Inactive in Macola' and 'All lines'; (b) shown greyed out on 'Side by side'.
**Recommended: (a)**, keeps the management view to what is compared (9.6.3). Went with (a).

**C4. Per-model sheet name.** The plan says "per-model sheet". The sheet is named 'Side by side' (one model per run), with the model in the title and page header, so it can be found and read back the same way every time. Recommended and went with this.

**C5. Sample report in the repo.** `docs/samples/sample_report_synthetic.xlsx` (fake data only) is force-added although `*.xlsx` is gitignored. Recommended: keep it as the one allowed workbook, so you can open the layout without running anything.

## D. Windows form and packaging

## E. Validation harness

## Laptop thread
