<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-18: The grid model rates loads without the load growth of the plan

Status: ready-for-agent
Rank: B

With load growth, the campus study gets the right hourly power and a load rating from before the growth.

**Reproduction.** `eh_microgrid_staged` with growth 1.0, 1.2 and 1.5. `bash .scratch/engine-check-2026-12-22/repro/e1b/run.sh scaled_loads <folder>`, then `handoff_physical.py <folder>/v_scaled_loads.pkl.nc`.

| Load | Rating in the grid model | Highest solved load |
|---|---|---|
| Larger load | 10.50 MW | 15.75 MW |
| Smaller load | 2.04 MW | 3.06 MW |

Second route: 10.50 x 1.5 = 15.75 and 2.04 x 1.5 = 3.06. The hourly table that is passed on beside it has the grown load (gap 0).

**Who sees it.** The rating sets the load current of the current-distortion screen (`campus_tdd.csv`) and the drafted base case. A load current that is too small raises the distortion in percent and also loosens the limit it is held against, so the verdict can err either way (not run); the load of the base case is too small. Hourly load flows are right.

**Line at fault.** `gridspine/producers/campus.py` `draft_campus` and `_expand`: the highest value of `loads_t.p_set`, while `campus_hourly` reads the solved `loads_t.p`. Read in `gridspine/drivers/campus_study.py` `_rated_load_mva`.

**Fix and test.** Take the highest solved load when there is one. Test: the case above, and unchanged ratings without growth.
