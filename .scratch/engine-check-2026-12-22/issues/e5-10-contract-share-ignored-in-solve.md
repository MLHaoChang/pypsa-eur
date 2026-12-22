

## Plan (for the finance reviewer, 22 December)

**Rule.** The solver pays what the bill settles: `share × price` for each MWh the plant makes. The share is applied before anything else in the settlement (`contracts.py`, `mw * share`). A volume cap is already refused for contracts that change the dispatch, so nothing else stands between the two.

**Changes, all in `services/commercial/`.**

1. `lp_bindings.py`, `_ppa_dispatch_spec`: the added cost per MWh is `share × price`. The cost breakdown multiplies the recorded added cost by the output, so it follows without a change of its own.
2. A new step of the solve recipe: `LP_RECIPE = 7`, `PPA_SHARE_RECIPE = 7`.
3. A solve made before recipe 7, with a share below 100 %, had the wrong price: `billing.py` and `cost_rows.py` report it as `ppa_recipe_changed`, which means "solve again". The contract's own hash does not change, so without this step an old solve would read as current. With a share of 100 % nothing is reported.
4. The investment case and the "out of date" marks must follow. The report's key holds the dispatch, not the recipe, so to verify first: whether the solve's own verdict already turns stale with this flag. If not, the verdict gets the same check, and with it every reader of the run.

**Not changed.** Two contracts on one plant, 50 % each, are refused today (`asset is in two changes_dispatch PPAs`). With shares this would now make sense, but it is a new function and stays out.

**Tests, red first.**

1. The table above, both rows: dispatch, solver's cost equal to the bill.
2. The solver's contract cost equals the settled amount for shares of 25 %, 50 % and 100 %, one year and two investment periods, with indexation.
3. A share of 100 %: the same model terms as before.
4. An old solve (recipe 6): share 50 % reads "solve again", share 100 % reads current.
5. The cost breakdown and the bill agree.

**Shipped templates.** None has a contract that changes the dispatch.

**Size.** With E5-08, about 500 lines including tests: one PR.
