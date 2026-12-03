# Package B: Layer 2, where I left off (2026-12-03)

## Done
- `src/bom_compare/groups.py`: `match_groups(macola, sap, part_matches=None, unit_map=None)` returns the Group map frame (contract columns). Statuses: Match, Type differs, Content differs, Same contents different number, Combined in SAP, Split in SAP, plus Only in Macola / Only in SAP. Every group from both sides appears exactly once. `match_groups_detailed` also returns group pairs for suggestions.
- Contents are leaf parts flattened through nested groups, qty per ONE group (leaf qty_extended / group qty_extended, so SAP order totals and Macola rolled quantities both work), EA = PC through the Unit map, inactive lines left out and noted.
- "Unit change across a phantom" (High): `group_anomalies` flags it; `unit_change_lines(lines)` gives line_id -> detail so Layer 1 (compare.py, not mine) can set those flattened quantities to "Unit mismatch – review".
- Empty phantoms are groups. `group_anomalies(macola, sap)` lists each empty phantom as "Empty phantom on a physical part" (High), "Empty housing / assembly phantom" (Review) or "Empty phantom, not classified" (Review). A Group map row holding a physical-part empty phantom is High.
- `src/bom_compare/matching.py`: `match_parts(...)` cascade exact → cross-reference → migration mapping (claims; conflicts are findings) → suggestions (same group pair + qty/unit + description). `run_layer2(macola, sap, crossref=Overrides|pairs, mapping=pairs)` runs everything and returns parts, groups.
- `src/bom_compare/overrides.py`: `read_previous(path) -> Overrides` (Cross-reference with a Confirmed column, Overrides phantom yes/no), `apply_phantom_overrides`, `crossref_for_report` (adds new suggestions unconfirmed), `read_mapping` (csv/xlsx), `write_overrides`. Bad rows are collected in `problems`, never crash.
- Tests: `tests/test_groups.py`, `test_matching.py`, `test_overrides.py`, fixture `tests/fixtures/layer2_boms.py` (builds line tables directly, so no loader dependency).

## For Package C (wiring)
- Call `overrides.read_previous(previous_report)` if given, `apply_phantom_overrides` on both line tables, then `matching.run_layer2(macola, sap, crossref=ov, mapping=frame_from_read_mapping)`.
- Sheets: Group map = `result.groups`; Unmatched + suggestions = `result.parts` rows whose Status is not "Matched"; Cross-reference = `overrides.crossref_for_report(ov, result.parts)`; Overrides = `ov.phantom`; Anomalies += `groups.group_anomalies(...)` (has a `severity` key).
- Part match frame has two extra columns after the contract six: "Macola number as given", "SAP number as given" (9.6.1).

## Open
- Decisions B1–B5 in `docs/questions.md`.
- Check the empty-phantom keyword lists against the 36 real SAP phantoms on the laptop (12 empty).

## 2026-12-03 follow-up
- jacob approved B1–B6. B3 addition done: the empty-physical-phantom finding lists every place the physical twin sits (parent phantom number and description, or "direct on the order", line path, input row, and SAP Order path when the line table carries an `order_path` column). The SAP loader does not put Order path in the line table today; input row points back to the RawData row.
