# FP-OLD-1 compare sites (mapped on master 3a7de539)

Paths under `pypsa-gui/backend/`. "rec" = where the recorded value comes from. Status column: `todo` / `PR-A` / `PR-B`.

## Meta fingerprint vs current
| site | form | compare | rec |
|---|---|---|---|
| services/provenance_graph/runs.py:330 `_current` | plain+exact | `plain != solved[0]`; pins.py:82 `current == pin.recorded` | meta |
| services/assistant_tools.py:892 `create_chart` | plain | meta `== fingerprint` | meta |
| services/assistant_tools.py:980 re-check | plain | `_network_input_fingerprint(current) != fingerprint` | l.891 value |
| services/energy_flows_read.py:35 `_inputs_changed` | plain | `solved != …` | meta |
| services/load_shape_read.py:40 `_inputs_changed` | plain | `solved != …` | meta |
| services/loadflow_summary.py:495 | exact | `recorded != input_sha256` | meta |
| services/solver/operational_gap.py:322 `_flag` + routers/operational_gap.py:16 | plain | `solved != live_fingerprint` | meta |
| services/run_evidence.py:1011, 1017 `_capture_retained` | plain | `live != solved`, `current == fingerprint` | meta |
| services/retained_results.py:284 `run_binding` | plain | `recorded != …` | run record |
| harness/calculations.py:214 `solve_matches_inputs` | ? | | meta |
| harness/continuation.py:124 `settle_from_record` | | `fingerprint != solved` | meta |
| harness/run_lifecycle.py:57 `_saved_matches_solve` | | | meta |
| harness/branch_calculations.py:161 `source` | | | |
| (no hash) run_gates.py:613, solve_snapshot.py:166, assurance_artifacts.py:92: recorded vs recorded, no recipe question |

## Stored copies compared later
project_summary.py:139; run_envelope.py:1821, 2035, 2142; assistant_tasks.py:364; experiments.py:495, 541, 586; ic_sensitivity.py:272, 315 (finance-2 04's file: wait); study_chain/record.py:521; study/supply_architecture_runner.py:384; workflow_tools.py:954; results_workbook/scenarios.py:306;
harness/effects.py:141, 229, 301, 320; harness/experiment_execution.py:191, 289, 420; harness/experiment_reconciliation.py:225, 232; harness/experiment_comparison.py:43, 120, 171; harness/experiment_two_case.py:161; harness/navigation.py:434; harness/navigation_join.py:44; harness/run_shipped_engine.py:787; harness/sensitivity_comparison.py:271.
run_gates.py:1868 (before/after in one evaluation): no recipe question.

## Wrappers
runs.py:54 input_fingerprint, :65 active_input_fingerprint, :171 cached_input_fingerprint, :177 settled_input_fingerprint; run_evidence.py:985 _input_fingerprint; run_envelope.py:180 _fingerprint, :1982 _exact, :1989 identity; run_gates.py:1845 fingerprint; assistant_tasks.py:343 _fingerprint; harness/edit_card.py:271 _fingerprint; routers/operational_gap.py:16 _live_fingerprint; ic_sensitivity.py:241 _saved_key; supply_architecture_runner.py:54 _saved_base; study_chain/__init__.py:120 current_network_fingerprint; assurance_artifacts.py:302 _exact; grid_compliance/tracker.py:111; harness/run_shipped_engine.py:568 _fingerprint.
