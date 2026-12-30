<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 19 `GET /results/lcoh` has no test that it prices with the run's own config

Status: needs-triage; partly done (#2611), checked 2026-12-30; left: The requested end-to-end test (solve at a non-default discount rate and show the figure differs from the default-settings figure) is not written as described.
Model: claude-sonnet-5-5
Review: GK B
Blocked by: none
Size: S
Source: #2487 review (GK B 86): the `run.cfg or SolverConfig()` mutant on `get_lcoa` was not equivalent; `get_lcoh` has the same shape.

## Problem

`routers/results.py:get_lcoh` passes `run.cfg or SolverConfig()` to `compute_lcoh`. An asset with an overnight cost is annuitised at the config's discount rate (`periodized_cost_view` fills it on a private copy), so a route reading the defaults or the live config would serve another figure. No test pins it: the route mutated to `SolverConfig()` passes today. (`tests/test_gr18_headline_hydrogen_run.py` pins the headline's read, not `get_lcoh`'s, since both use the same call.)

## Acceptance criteria

- [ ] A route test, as `tests/test_gr10_lcoa_route.py::test_an_out_of_date_run_serves_its_solve_time_cost_labelled` does for `/lcoa`: solve at a non-default rate with an overnight-cost electrolyser, move the live rate; `/lcoh` serves the figure at the run's rate, and the figure under `SolverConfig()` differs. The `SolverConfig()` mutant of `get_lcoh` fails it.
