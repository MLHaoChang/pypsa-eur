<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# A sensitivity step accepts a stopped unit-commitment plan

Status: ready-for-agent

Found with E8-10 (`.scratch/time-limited-solves/handoff.md`, T7). A linear problem stopped by a limit already fails here, because `run_simulation` returns "warning" for it. Open is a unit-commitment problem that a limit stopped with a feasible plan: status "ok", condition `time_limit`, `iteration_limit` or `terminated_by_limit`, cost above the optimum by an unknown gap.

## Where

`pypsa-gui/backend/services/ic_sensitivity.py`, the check after `solve(...)` (line 427): the condition is only used for the text of a refusal.

## Wrong figure

The step's operating cost is too high by the gap, so its NPV and IRR are too low. The difference is read as the effect of the changed input.

## Fix

Call `services.adequacy.sweep.refuse_stopped(n, status, condition, sink)` right after the solve, as the reliability studies do. Test with a unit-commitment network and `solver_options={"mip_max_improving_sols": 1, "mip_rel_gap": 0.0, "presolve": "off"}` (`tests/test_time_limited_solves.py::_many_units`).
