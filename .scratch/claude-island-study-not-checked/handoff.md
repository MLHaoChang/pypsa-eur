# Hand-off: False passes PR 2a (session 2 of the package)

Branch `claude/island-study-not-checked`, WIP, no PR. The code compiles; it is NOT finished and mostly NOT tested.

## Built
- `solver/island.py`: `not_checked_reason` (the M1 rule), `settled_study` (producer and stored-study reader; idempotent), `fuel_shortfall`, `stage_years`, `multi_period_reason`, `IslandMultiPeriodRefusal` (`error_kind`, `years`), `INFEASIBLE`, `NO_GENSETS`; a skip now also records `facts["fixed"]` (the fixed units' names). Refused and infeasible variants keep their own verdict. The skip reason is UX sentence 1 verbatim plus " Fixed: <units>." because M1 asks for the names: point this out to UX.
- `island_survival.py` calls the rule.
- `grid_readiness.py`: `_Inputs` reads through `settled_study`; `_island_rows`, `_no_island_study` (staged sentence), `_fuel_row` (id `fuel_on_site`). Choice to put to GK A: an unchecked study with a known fuel shortfall reads `unknown`, with both reasons in the note (M1/M3 over M2).
- `campus_island_report.py`: `_outcome`, Reason column in `_costs`, a "not checked" row in `_binding`, no facts row for a skipped variant.
- `views_grid.py`: the key figure says "not checked". Not checked: that the workbook writer and the bar chart take a text value there.

## Tests so far
`tests/test_island_survival.py`: 2 failures seen, run cut off before the end. I expect them to be the pins of "the island rows were not added to the solve" (lines 406 and 689), not confirmed. Nothing else has been run on the new code.

## To do for 2a
1. `campus_electrical_service.py`: `get_island` returns `settled_study(...)` and a new field for the staged refusal (kind, sentence, years; my name was `study_refusal`), read cheaply from the saved file: variable `investment_periods` when attr `network__multi_invest` is set (34 ms with xarray for one template), under `_netcdf_lock`, cached by path+mtime+size, `_network` errors -> None. `run_island_study` turns `IslandMultiPeriodRefusal` into a 422 `{"error_kind", "message"}`. `formatApiDetail` already takes a dict detail. New fragment in `pypsa-gui/tool-error-kinds.d/`.
2. `fuel_on_site` in `run_profiles.DC_SCORECARD` (warn), `gate_words`, `CATEGORICAL` in `harness/grid_readiness_calculations.py` and in `test_grid_readiness_rules.py`; the row-set tests.
3. Catalogue texts of `campus_run_island_study`, `campus_island_config`, `campus_grid_readiness`: say `not_checked`.
4. Frontend: `controlFindings` (count only rows whose "sum of duals" is a number; null when none counted and any scenario is unread; status and reasons; not done when no scenario was checked), `ControlChapter`, `stageChain.tsx:218`, `CampusIslandSection` (Reason column of the costs table wraps in full, "Not checked", disabled run button with the sentence beside it), `campusElectrical.ts` types.
5. Tests: the four cases and a time-limited solve through the real `island_study`; each M1 clause; `settled_study` twice; fuel row states; report cell pinned; workbook; staged row and 422; frontend. Update `test_energization.py:176`, `test_island_presets.py:126`, `test_campus_island_service.py` (key set), `test_ride_through_reads_the_stored_island_study` (real facts), `island_report_golden.json` (`ISLAND_REPORT_GOLDEN=write`).
6. Follow-up issue file (M6), release note `doc/release-notes.d/claude-island-study-not-checked.md`, shots, mutants, `mp-code-review`, prepush, PR.

## Facts
- linopy gives status `ok` for time_limit, iteration_limit, suboptimal and imprecise, so the condition clause is needed.
- Reactive: the shortfall that reads `unknown` is the solved-size-0 case, which M7 moves to its own PR. UX condition 6 and its shot go with that PR. A known shortfall already reads `warn` on master.
- `tables/before-*.json`: master (e8d47f36). Fixed sizes: all three single-stage templates read pass at cost 0. Shipped: DC 2,208,643; H2 5,647,556; microgrid 184,125 EUR/a, all pass; DC and microgrid fuel "not checked". Staged: no study. For the "after": `bash tables/tables.sh <backend dir> after` (edit the scratch path `S` first).
- pytest-xdist is not installed in `/root/.venv-pypsa-gui`; run files in parallel in the background.

## 2b
Asked session_01G7qCumJqnAwfJ1q8rcANjW whether their issue 06 records what the study ran on; no answer yet, and their reply comes to the old session. Nothing built.
