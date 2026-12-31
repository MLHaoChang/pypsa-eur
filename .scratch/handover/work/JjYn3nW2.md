# State note: builder of task 83

- Role: builder, task 83 (planned stops and restart times of process units count). Session session_01G7qCujKpGGBbNnJjYn3nW2.
- Order: .scratch/integrated-tool-2026-12-31/issues/83-*.md. Gatekeeper GK A2, second reader SP18.

## Tasks and PRs
- PR 1 (not opened yet): branch claude/process-planned-stops, head 21875ba9866e1e739390f3b657ae485764c35ffb. Planned stops in the product simulation, names, one placing rule.
- PR 1b (not started): planned stops in the plan (optimisation), all solve paths at once, one place inside run_simulation (GK A2 (14), answer to Q1).
- PR 2 (not started): restart time after a failure and after a supply trip.

## Done
- Plan sent; GK A2 (14) answered GO with changes on 2026-12-31 06:50Z; SP18 read it 06:46Z (messages, not on GitHub; their points are listed below).
- PR 1 code and tests on the branch: ram_inputs.on_steps (one placing rule), product_system.read_system(windows=) with ProductSystem.planned / not_counted, product_reliability(windows=) with period keys planned_stops / not_counted, ram_inputs.process_units / without_process_units / process_windows_note, GET and PUT /fmeca/maintenance accept process units, FMECA and the reliability simulation name such a stop and count none.
- An independent review and a mutant run of PR 1 (helper agent); its eight findings are fixed in the head above.

## Unpublished
- Nothing. The helper's clones under the scratchpad are throwaway.

## Next step, waiting for
- scripts/coord/prepush.sh is running on the head; then open PR 1, ask GK A2, SP18 and Security (routers/results.py changed) for verdicts, send the coordinator the before/after statement.
- Then PR 1b, then PR 2.

## Rulings not on GitHub (GK A2 (14))
- A week that stands for the year gets the stop on its hours of the year, counted on from the first modelled hour. Hand test: one week, weight 52, stop of 240 h, 24,000 t.
- A stop that is not counted (unknown name, plan on repeated weeks) must not read as a pass.
- A unit with on/off states is forced off by the stop whatever its minimum running time or ramp.
- A changed window marks every result that counts it out of date (fingerprint and SOLVE_RULES), the plan included (PR 1b).
- Plan mask: undo also after a failed solve, never overwrite a series that is already lower; an unsolvable plan names the window and the unit.
- Until PR 1b the plan says beside its cost that planned stops of process units are not in it. NOT done in PR 1: no generic place found yet.
- No restart time after a planned stop; the help text says the window includes the restart.
- PR 2: overlapping extended outages join; an outage over the year's end keeps its restart; say beside the assumed ranges that surveyed downtime may include the restart; only a stop forced by missing supply waits max(min_down_time, restart); a supply trip on a unit whose entered restart is not counted is named and the result is not "reached".
- SP18: windows in the solve fingerprint; infeasible masks refused by name, one test per kind; every solve path gets the mask or says it does not; undo after error, stop and time-out, no save sees the masked series; sizes, import and cost of the plan move with a mill stop; restart counted in hours, not steps, and the hours used are shown.

## Facts found on master 01dbd662
- No route or worker calls the product simulation; no page shows its figures.
- No template stores a maintenance window. Only the concentrator sets restart_time_h (mills, 4 h).

## Limits of PR 1, to state in the PR text
- A stop of a store, a battery, a line or an unknown name is named as not counted.
- The new result keys are shown on no page yet.
- GET and PUT of the windows still need a reliability diagram.
- A repeated week with a stop runs slower (8,760 distinct hours).

## Local test results
- From pypsa-gui/backend: python -m pytest tests/test_product_planned_stops.py tests/test_process_unit_windows.py tests/test_adequacy_maintenance_store.py tests/test_adequacy_maintenance_share.py tests/test_dc72_2d_maintenance_note.py -q -p no:cacheprovider : all pass.
- First prepush (commit 07c9f8817): contract steps pass, ruff failed (fixed), mapped backend tests cut at 600 s without a failure.

## Files only this session should change now
- pypsa-gui/backend/services/adequacy/product_system.py, product_reliability.py, ram_inputs.py (window part), tests/test_product_planned_stops.py, tests/test_process_unit_windows.py.
