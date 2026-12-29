# E6-22 and E6-23: state on 25 December 2026, 02:40 UTC (delete this file before the PR)

This head is E6-22 + E6-23 merged onto #3359 @`a8fa85b8` (the diagrams per period of #3080, confirmed by GK A2). No PR yet.

**How the merge was made**
- `rbd_stages.py` is gone. `rbd.period_rbds(n, units=…)` gives each period's diagram, `rbd.one_unit_rbds` the same with every
  generator as one unit, where any is split.
- `ram_exchange.constraints_out_by_period` keeps the need, the cover and the verdict per period. The need shown is that of the
  period furthest from the goal; while some period is out of reach, no period gets a cover.
- `availability.period_metric`: a period that misses the goal decides; one left open (joint failures) keeps the plan open and is named.
- A unit size that cannot be used is refused on its own, not as "no diagram in 2030".

**Changed figures in tests, on purpose**
- Staged data centre 2027: 21.6 -> 20.7 h a year. With three of four engines out (0.95 h) the last one and the connection carry
  the load.
- `test_a_flat_network_keeps_every_figure` compares to 1e-9; at 99.9 % no supply reaches the goal there, so no cover is asked for.
- `test_one_period_that_refuses_the_floor…` uses 99.7 % for the same reason.

**Tests**: the files that belong to the change pass. Of the 133 files that use the code, about 60 ran, with one failure,
`test_chain_feedback_run.py::test_a_long_run_keeps_its_lease…`, which passes alone (busy machine).

**Left to do**
1. The rest of those test files (`grep` for rbd, ram_exchange, fmeca, unit_sizes, bundle_chain, feedback_template, period_metric).
2. #3377 (E4-56) is in the batch: its texts that say a verdict waits for E4-56 have to be adapted, and both ends of the joint
   shares (`joint_unit_failures.py`, `joint_ends.py`) can replace `availability.JOINT_FAILURES`.
3. Planted faults on the merged `rbd.py`, `ram_exchange.py`, `availability.py`.
4. Style and pre-push check, release note, PR; reviews by GK A2, the second pass and UX.

## All test files have run on this base (29 Dec); left to fix

- `test_tool_error_kind_manifest`: `unit_size` (routers/results.py) needs a fragment in `pypsa-gui/tool-error-kinds.d/`.
- `test_integrated_design_inputs`: `rbd` now imports `services.solver.adequacy._link_value`: add it to the engine's rules there.
- `test_scenario_bundle_ram_periods` (13 tests): the stand-ins have no `solver_state` / `config`, which `bundle_chain` and `feedback_template` now read for the unit sizes. Extend the stand-ins, not the code.
- `test_scenario_solve_rules::test_a_rule_about_the_reserve_margin_reaches_a_scenario_with_a_firm_floor`: a scenario reads "stale" right after its own run with a firm floor. Not explained yet; may be a real fault. Look at `stale_because` first, and whether the base fails too.
