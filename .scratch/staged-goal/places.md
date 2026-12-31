<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Where hours are set against the reliability goal (E4-11)

Rule: a goal in h/yr holds in every period of a staged plan. Paths are under `pypsa-gui/`.

| Place | Reads now | Why |
|---|---|---|
| Certification, `eh_study._stage_mc_certify` | each period | gives the verdict |
| Runs check before a study, `eh_study.resolution_weight` | the period hardest to resolve | the verdict judges that period too |
| Rare outages, `rare_outages.with_rare_outages`, `against_goal` | each period | stops simulating again only when every period passes |
| Monte Carlo verdict, `mc_loop_runner._goal_block` | each period | |
| Readiness row, `grid_readiness._lole_row` | each period, on the row's own limit | the limit can differ from the study's |
| Review, `eh_review`; sentence, `verdict_line` | worst period | names it |
| Report table, `reports/evidence._t_certification` | average, then every period | the average is labelled |
| Report headline, `reports/evidence._t_headline` | worst period, the average behind it | first table of the report |
| Guided results, summary, reliability panel, study panel | worst period, and the list | |
| Run gates on the study | the certification's own verdict | no comparison of their own |
| Run gate "Reliability goal" (`run_gates._loop_converged`) | the search loop's verdict, so the average; the gate's note says so | judged per period in the second part |
| CSV of the study panel | average, and the worst period in rows of its own | |
| Stored passes, `engine_revision` | marked "out of date" with more than one period | revision 4 |
| **Unserved-energy loop, reserve-margin loop** (`coupling.py`) | **average**, and the result says so | judged per period in the second part, on the search-loops branch |
| Run gate `goal_mismatch` | the loop's target against the goal | compares two goals, no hours |
| Design front, frontier, redundancy, levers | average or total | they rank plans by hours and set none against the goal |
| Compare view, "Expected loss of load" | worst period, named | stands beside the verdict |
| Screening (`/api/results/copt`) | average | no verdict; E7-02 adds its worst period |
| Assistant tools | the study's own fields | `stages` and `worst_stage` travel with them |

## Other goals in a staged plan

| Goal | In the solve | In the check afterwards |
|---|---|---|
| Unserved energy | each period (`solver/adequacy._wrap_with_ens_cap`) | sum of all periods: `issues/01-*` |
| Reserve margin | each period | each period |
| CO2 limit | each period, per year (`co2_cap`) | each period |
| Carbon-free share | each period (`cfe_constraint`) | each period |
| Grid import energy | each period | not checked again |
