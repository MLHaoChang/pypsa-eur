# FP-OLD-1 compare sites (mapped on master 3a7de539)

Paths under `pypsa-gui/backend/`. "rec" = where the recorded value comes from. Status column: `todo` / `PR-A` / `PR-B`.

## Meta fingerprint vs current
| site | form | compare | rec | status |
|---|---|---|---|---|
| services/provenance_graph/runs.py:330 `_current` | plain+exact | `plain != solved[0]`; pins.py:82 `current == pin.recorded` | meta | PR-A |
| services/assistant_tools.py:892 `create_chart` | plain | meta `== fingerprint` | meta | PR-A |
| services/assistant_tools.py:980 re-check | plain | `_network_input_fingerprint(current) != fingerprint` | l.891 value | PR-A |
| services/energy_flows_read.py:35 `_inputs_changed` | plain | `solved != …` | meta | PR-A |
| services/load_shape_read.py:40 `_inputs_changed` | plain | `solved != …` | meta | PR-A |
| services/loadflow_summary.py:495 | exact | `recorded != input_sha256` | meta | PR-A |
| services/solver/operational_gap.py:322 `_flag` + routers/operational_gap.py:16 | plain | `solved != live_fingerprint` | meta | PR-A |
| services/run_evidence.py:1011, 1017 `_capture_retained` | plain | `live != solved`, `current == fingerprint` | meta | PR-A |
| services/retained_results.py:284 `run_binding` | plain | `recorded != …` | run record | PR-A |
| harness/calculations.py:214 `solve_matches_inputs` | ? | | meta | PR-A |
| harness/continuation.py:124 `settle_from_record` | | `fingerprint != solved` | meta | no change: record `fingerprint` vs meta `solved`, both recorded |
| harness/run_lifecycle.py:57 `_saved_matches_solve` | | | meta | PR-A |
| harness/branch_calculations.py:161 `source` | | | | PR-A |
| harness/storage_calculations.py `_raw` | plain | meta `== current` | meta | PR-A |
| (no hash) run_gates.py:613, solve_snapshot.py:166, assurance_artifacts.py:92: recorded vs recorded, no recipe question |

## Stored copies compared later
Status: PR-B (slice B). ic_sensitivity.py: 272/301 `saved_base` no change (live and saved both read now); 315/344 `evaluate` PR-B.
project_summary.py:139; run_envelope.py:1821, 2035, 2142; assistant_tasks.py:364; experiments.py:495, 541, 586; ic_sensitivity.py:344 (`evaluate`); run_envelope `settle`, `admitted_write` receipt, `answering`, `_grant_setup` precheck; study_chain/record.py:521; study/supply_architecture_runner.py:384; workflow_tools.py:954; results_workbook/scenarios.py:306;
harness/effects.py:141, 229, 301, 320; harness/experiment_execution.py:191, 289, 420; harness/experiment_reconciliation.py:225, 232; harness/experiment_comparison.py:43, 120, 171; harness/experiment_two_case.py:161; harness/navigation.py:434; harness/navigation_join.py:44; harness/run_shipped_engine.py:787; harness/sensitivity_comparison.py:271.
No change, with reason (PR-B):
- harness/effects.py:~324 `actual == after`: `after` is reserve's durable `expected_after_sha256`, read in the same turn as `actual`; a recipe change between reserve and reconcile (an upgrade mid-turn) fails closed to "uncertain", never to a false current.
- harness/experiment_comparison.py:120: run evidence fingerprint vs preflight, both recorded.
- harness/experiment_comparison.py:171/182: two cases' preflights, both recorded. Cases prepared under different recipes read `inputs_differ`; there is no live inputs to re-match against, and that label is a comparison note, not "Out of date".
run_gates.py:1868 (before/after in one evaluation): no recipe question.

## Wrappers
runs.py:54 input_fingerprint, :65 active_input_fingerprint, :171 cached_input_fingerprint, :177 settled_input_fingerprint; run_evidence.py:985 _input_fingerprint; run_envelope.py:180 _fingerprint, :1982 _exact, :1989 identity; run_gates.py:1845 fingerprint; assistant_tasks.py:343 _fingerprint; harness/edit_card.py:271 _fingerprint; routers/operational_gap.py:16 _live_fingerprint; ic_sensitivity.py:241 _saved_key; supply_architecture_runner.py:54 _saved_base; study_chain/__init__.py:120 current_network_fingerprint; assurance_artifacts.py:302 _exact; grid_compliance/tracker.py:111; harness/run_shipped_engine.py:568 _fingerprint.
