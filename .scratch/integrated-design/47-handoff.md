<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: issue 47, PR 0

Nothing is built yet. This is what the builder of #3351 and issue 48 knows about it.

## What to read

- **The issue is the contract:** `git show 9ea8b8bcf0:.scratch/integrated-design/issues/47-failed-grid-check-back-into-the-search.md` (branch `claude/reliability-network-spec`). Part A is on master with #3351. **PR 0 is part B, points 1 to 6.** Its method is decided by GK GridSpine; ask before you deviate.
- Owner decisions IMPORT-AFTER-LOSS-1 and FIXED-RESERVES-1 in `docs/agents/owner-decisions.md`.
- Issue 48: branch `claude/integrated-design-rule-kept`.
- The scripts of step 0 are named in the issue under `repro/`; look for them beside the issue on its branch.

## Where the code is

All paths under `pypsa-gui/backend/services/`.

| Part | Place |
|---|---|
| the dispatch of one set, all sizes fixed | `integrated_design/normal_operation.py`: `dispatch` (with the reserves, then without), `_dispatch` (one solve), `island_of` |
| who asks for it | `integrated_design/engine.py` (two calls: the cost of a set, and the site itself) and `integrated_design/grid_checks.run`. Point 3 of the issue wants one solve for the ranking, the cost shown and the checks: see first which of these solve the same set twice |
| the loss of one unit, in words | `integrated_design/grid_checks.py`: `_n_1`, `_of_one_loss` |
| the reserve rows, refusals | `solver/island.py`: `add_island_rows`, `_row`, `_pcc_links`, `_gfm_share_rows`; `HELD_ATTR` carries the settings on the network, `CannotHold` and `refused_row` say which row can't be held |
| second solve without the rows | `solver/held_reserves.py` (issue 48): the pattern for "no solution with the row: solve without it" |

## Method in short

1. In the solve: a row per hour and per source behind the import: import + output of that source <= what the import carries (the transformer's rating at that hour's reactive power). No solution: solve without it, and the check fails with that reason.
2. After the solve: equal engines share equally over the smallest number that keeps point 1 and each one's minimum load. Equal grid-forming batteries run at the same share of their rating, start charge included. The sum per hour stays. Unequal units keep their dispatch.
3. Then the measurement on the microgrid with 2 new batteries, hours 40 and 136. If one still fails, send GK GridSpine the active and reactive power and the losses of each battery.

## Traps

- **`network.optimize` builds the model again.** Whether rows are held is read while they are built, so set it on the network before the solve and remove it after, also when the solve raises.
- **A second solve must not hide the first one's reason.** A stop raises `search.Stopped`; a time limit or a solver error is not "can't be kept" and gets no second solve.
- **Sharing changes the dispatch after the solve.** Everything derived from it has to follow: reactive power, state of charge of each battery hour by hour, losses, `status`, start-up and ramp limits, and results stored before the sharing. Sharing the power but not the charge gives a battery that is empty on paper.
- **Equal cost, different plan.** HiGHS stops anywhere within its gap, and with 1 or 2 threads elsewhere than with 4. Pin totals and rules, never one plan's figures.
- **Check the solver's version before every measurement:** `python -c "import highspy; print(highspy.Highs().version())"` must say 1.16.1. On my machine it had gone back to 1.14.0 unnoticed, and two microgrid tests failed because of that alone.
- **47.174 million a year in the issue is older.** On master 73d9cac8 the data centre's chosen set costs EUR 46,190,439 a year, with and without the reserves. The UPS stays at 6.59 MWh with them.
- The engines name no template and no data-centre word (`python -m smoke.template_names`).
- A module the design engine newly imports has to be named in `tests/test_integrated_design_inputs.py`; a new rule of the solve in `solver/solve_rules.py` and `tests/test_solve_rules.py`.
- The pages (#3365, #3384, #3397, #3495) are open: stay out of their files. The sentence that the contracted power is exceeded comes from the engine; ask UX for its words.

## Shared with issue 48

Both change `normal_operation.py` and `solver/island.py`. Issue 48 moves `other_frequency` into `island.py`, gives refusals the field that `refused_row` reads, and has `held_reserves.py` mark each dispatch. **Start from its branch or from master once it has landed**, or both PRs write the same lines. Issue 49 also changes `island.py` and comes after PR 0.

## Tests to write, and to run by hand

- From the issue, point 6: rows and sharing together in one run on the data centre's chosen set; unequal engines; 4 MW with a minimum of 3 isn't split; a site where the room costs money shows a higher yearly cost. Mutants: rows skipped; one engine carries all; sharing below the minimum load; the cost from another solve.
- Add: sharing with no number that fits leaves the hour as solved; the charge of shared batteries ends where the sum says; a stop during the second solve ends the run.
- By hand, from `pypsa-gui/backend` with `PYTHONPATH=$PWD:<repo root>`: `tests/test_integrated_design*.py` (long), `tests/test_held_reserves*.py`, `tests/test_campus_island*.py`, `tests/test_microgrid_island_frequency.py`, `tests/test_solve_rules.py`, `tests/test_study_one_engine.py`, `tests/test_hourly_assumption_audit.py`, `tests/test_number_audit.py`, `tests/test_engine_facade_frozen.py`. Backend and root `tests/gridspine` never in one pytest call. Set-ups for the data centre with four generators: `built`, `project` and `FOUR` in `tests/test_integrated_design_grid_checks.py`.

## Reviews

GK GridSpine (method, checks), GK app (stored record, if it changes), UX (the sentence), second pass, Security's word. The plan goes first to session_01G7qCuk7z95TmMCjNFNnQgm, then to GK GridSpine.
