# Solve input fingerprint: compare sites (mapped 2026-12-09 on master 51c3a9cb)

Owner decisions FP-OLD-1 (accept old fingerprints through a shared helper with an ordered, versioned recipe list; immutable old-recipe fixture; its own PR first) and FP-COPY-1 (dc/17: skip exact `user_ts` copies under GK B's B1–B5).
Paths are under `pypsa-gui/backend/`.

## Recorded solve fingerprint (network.meta) vs current
- services/provenance_graph/runs.py:315-332 `_current` (`_records` 237-238): plain, then exact; the verdict is `==` in provenance_graph/pins.py:82 (`add_runs`).
- services/assistant_tools.py:892: chart tool, plain `==`.
- services/energy_flows_read.py:35 `_inputs_changed`: plain `!=`.
- services/load_shape_read.py:40 `_inputs_changed`: plain `!=`.
- services/loadflow_summary.py:490-495: exact `!=`.
- services/solver/operational_gap.py:322 `_flag`, with routers/operational_gap.py:23 `_live_fingerprint`: plain `!=`.
- services/run_evidence.py:1003/1011/1017: plain, via `runs.input_fingerprint`.
- services/retained_results.py:284-287: the record fingerprint `!=` current (plain), AND the meta fingerprint `==` the record fingerprint.
- Recorded vs recorded, no live hash: run_gates.py:613 `guarded` (exact); solve_snapshot.py:166 `for_stale_run`.

## Other recorded fingerprints compared with a current one later
- project_summary.py:138 `_latest_run` (run record `==` current, plain)
- run_envelope.py:1818-1821, 2024, 2134 (`identity()`, plain and exact)
- assistant_tasks.py:349 `_stale` (Pin `==` `active_input_fingerprint()`)
- experiments.py:495-497 and 586-587 (plain and exact)
- ic_sensitivity.py:272 and 315
- study_chain/record.py:521, with study_chain/__init__.py:97 and 130
- study/supply_architecture_runner.py:384
- workflow_tools.py:969 (fork)
- assistant_tools.py:980 (re-check after rendering)
- run_gates.py:1868 (before/after within one evaluation; no recipe question)

## Write or display only
workflow_tools.py:1150-1154, solver_service.py:1931, results_workbook/__init__.py:158, assurance_artifacts.py:56, 305, results/headline_kpis.py:176, reports/network_chapters.py:105, reports/chart_snapshots.py:289, routers/chat.py:1557, routers/results.py:2537, 3359, routers/results_displayed.py:85, grid_compliance/tracker.py:127, study_chain/bundle_chain.py:183, 261, assistant_tools.py:787, workflow_tools.py:381, ic_sensitivity.py:253.

## Suggested shape
`workflow_tools.matching_input_fingerprint(ctx, recorded, *, exact)`: the current fingerprint under the first recipe (newest first) whose value equals `recorded`, else the newest recipe's. Each site swaps `_network_input_fingerprint(ctx, exact=…)` for it, passing the value it compares against. The comparisons stay as they are. The recipes are an ordered tuple of versions; v1 is today's (`finance` and `user_ts` as hashed on master).
