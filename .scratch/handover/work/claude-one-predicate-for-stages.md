# claude/one-predicate-for-stages

Goal: task 25 of the one plan, slice 2: one way to ask how many investment periods a project has, read by the studies that refuse periods. No guard is lifted, no figure moves. Reviewer: GK A2.

## Done

- `services/period_utils.stage_count(n)`, with `tests/test_stage_count.py`.
- Guards that read it now: linked representative days (two places), contingency dispatch, island study, applying a point of the cost and reliability curve (which got its own test).
- Release note, pre-push check passed.

## Next step (a second PR)

Move the remaining guards, each with unchanged outcome:

- after #3317 and #3295 have landed: `services/adequacy/sizing_loop_runner.py` (about line 503), `services/adequacy/grid_readiness.py` (through `island.stage_years`), `services/validation_service.py`;
- free now: `services/integrated_design/engine.py` and `reliability.py`; the assistant's calculations (`harness/calculations.py`, `lost_load_calculations.py`, `profile_common.py`, `ac_branch_calculations.py`, `storage_calculations.py`, `branch_calculations.py`); `services/run_gates.py`; `services/adequacy/solve_basis.py`; `services/vintage_service.py`; `services/solver/myopic.py`; `services/solver/envelope_floors.py`.

Then a scanner test that refuses a new guard written the old way without a stated reason. Guards on the setting `multi_investment_periods` stay.

Not yet read to the end (a search named them, nobody opened them): `services/adequacy/energization.py:93`, `demand.py:54`, `eh_report.py:477`, `services/solver/adequacy.py:373`, `capex_budget.py:167`, `sizing_cuts.py:328`, `services/commercial/preflight.py:91`, `services/library/reference_apply.py:100`, `services/chat_tools.py:6362`, `services/run_gates_concentrator.py:153`.

## How to test

From `pypsa-gui/backend`: `python -m pytest tests/test_stage_count.py tests/test_linked_periods.py tests/test_contingency_dispatch.py tests/test_island_not_checked.py tests/test_energization.py tests/test_adequacy_front_http.py -p no:cacheprovider` (398 pass).
