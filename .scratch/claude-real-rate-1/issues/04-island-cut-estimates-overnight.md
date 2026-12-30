# 04: Island cut estimates rank assets priced by upfront cost as free

Status: done (#3227); merged 2026-12-25, checked against master 2026-12-30

`cut_estimates` (`pypsa-gui/backend/services/solver/island.py`) meets a shortfall with the cheapest extendable candidate and ranks by the `capital_cost` column. An asset priced by `overnight_cost` has 0 there until a solve fills it, so it always ranks cheapest and its estimate is 0. Read in the code, not reproduced in the app.

Independent of the rate: it happens at any discount rate, before and after REAL-RATE-1.

Fix direction: read the annual cost from `periodized_cost_view`, as the other readers do, and rank an asset without a known cost last, with its reason. Test: two candidates, one with an annual cost and one dearer with an upfront cost; today the dearer one wins at 0.
