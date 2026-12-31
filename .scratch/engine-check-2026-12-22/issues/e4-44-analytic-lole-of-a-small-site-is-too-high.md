<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-44 (A): the analytic loss of load of a small site is up to 14 times too high

Status: ready-for-human

**What was wrong.** The outage table (`services/adequacy/copt.py`) always had steps of 1 MW. A unit that is not a whole number of MW was split between two steps. The smaller the site, the larger that error. The study's import metric (`mc_zonal.exact_import_metrics`) had the same step and rounded the import down, so an import below 1 MW counted as none.

**Numbers.** Four equal units, the first out 30 % of the time, the others 10 %. Everything scales with the unit, so each row must be the same. The reference is every outage state, enumerated.

| Unit | App | Exact |
|---|---|---|
| 5 and 50 MW | 8.60 h | 8.60 h |
| 1.5 MW | 18.7 h | 8.60 h |
| 0.5 MW | 43.1 h | 8.60 h |
| 0.1 MW | 117.7 h | 8.60 h |

**Reach.** The analytic loss of load, unserved energy and criticality table on the results page, and the same table in the energy hub study. No verdict reads them: the study's verdict uses the Monte Carlo, which has no such step.

**Fix.** The table is exact wherever it can be: on the first step of 1, 0.1, 0.01 or 0.001 MW that fits every unit, else with every capacity the fleet can have as a state of its own. Only a fleet with more than 50,000 such states gets a step that does not fit. The page then says between which values the loss of load and the unserved energy lie.

Test: `pypsa-gui/backend/tests/test_adequacy_small_sites.py`.

## Comments

2026-12-31, the engine gatekeeper's conditions for the rebuild on master's outage table (plan B):

- B1. Both ends of a rough table are true bounds, tested against a full enumeration with odd sizes, a plant of several units and a unit with an hourly output.
- B2. A verdict reads the bad end and says "not decided" where the goal lies between the ends. The method is named with its step. A firm credit comes from the lower end.
- B3. Every state is kept whenever a run inside RUNTIME-24H-1 can do it. Both limits are stated where they bite.
- B4. The text says which end "upper" is. A credit is at or below the exact one. A hand case tests it. The import's step states its error.
- B5. A load exactly on a state, and one 0.000001 MW off it, reads as in the Monte Carlo.
- B6. A fleet of whole MW without a Link reads as before, pinned by a hash computed on master. Every other stored table reads out of date, under one engine revision.
- B7. The callers of `build_copt` with a step of their own and of `mixture_hourly` are listed.
- B8. The nine templates before and after are in the PR text. A figure that moves goes to the owner first.
- B9. One PR near 1,500 changed lines without fixtures, else the import's step is split off.

Found on the way: nothing takes a verdict or a firm credit from this table (it feeds the failure-mode rows and the outage panel), so B2 comes down to the sentence that names the step and both ends. None of the nine templates is spared by the rule of B6: each has a Link.
