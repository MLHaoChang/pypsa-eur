# A build limit per stage on an asset the site keeps refuses the whole investment case

Status: needs-triage

**Where:** `pypsa-gui/backend/services/results/baseline.py`, `baseline_network` and `solve_isolated`. Found with E5-21 (#3560), which fixes the same gap for the solve with aged output (`services/results/ageing.py`, `aged_network`).

**What happens.** A limit per stage (`n.meta["vintage_bounds"]`) is expanded into one asset per stage in every solve. The site for comparison ("as it stands today") keeps its existing assets at their size and takes the plan's new ones out. Where an asset it keeps has a limit per stage, the solve opens a new build on it, and the comparison is refused by name.

**Effect.** The user gets no investment case at all, although nothing is wrong with the plan. No figure is wrong.

**To do.** Take the limits out of the site for comparison, as `aged_network` does: with every size fixed there is nothing for them to limit. Needs a test with a limit per stage on an asset that the site keeps.
