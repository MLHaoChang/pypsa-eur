# 01: The sizing solve and the finance step use the same rate

Status: needs-info; waiting for GK finance (2)'s plan verdict, no product code before it

Owner decision REAL-RATE-1 (22 December 2026). Read on master `05ac647b`; nothing solved yet.

## Problem

LP costs are constant money. The LP annuitises them at the nominal 7 %, and discounts between periods at a "real" 7 %, because no template sets `inflation_rate`. The finance step escalates at 2 % and discounts at 7 %, which is 4.902 % real.

## Plan

1. `real_rate(nominal, inflation)` in `services/solver/periodized_costs.py`; the annuity and `auto_discount_factors` both use it.
2. An asset's stored `discount_rate` stays nominal, like the project's. `fill_periodized_cost_defaults` converts it for the length of a solve or report and restores it.
3. All nine templates write `inflation_rate` from their own finance block.
4. Stored annual battery costs are recalculated at the real rate.
5. A PPA with `changes_dispatch` true is deflated by the LP inflation (no template has one). The base year to use is a question to GK finance.
6. New config field `annuity_rate_basis`. A stored config without it and with inflation not 0 loads as "nominal", the old calculation.
7. Every other reader of the rate gets the real one (list below).

## Prices in the nine templates

- Fixed in nominal money: the hybrid plant's two PPAs only (65 and 50 EUR/MWh, indexation 0). `changes_dispatch` is false, so the LP never sees them.
- Constant money: energy price profiles, network tariffs, fuel and mainland energy costs, battery wear, value of lost load, lost production, reference H2 and ammonia prices, investment, fixed O&M.
- The CO2 path (80 and 120 EUR/t) is stated in 2020 money. `eh_ammonia.py` adds it unconverted to the ammonia purchase price. Not part of this package.

## Conditions of GK A2 (10): GO WITH CONDITIONS, 22 December

A. Agreed: the asset's rate stays nominal and the fill converts it.
B. Agreed: the reliability investment uses the project's rate. Say for each writer of a rate which one it leaves; a pack rate labelled real is never written as nominal beside another project rate. The label is GK finance's.
C. Places outside the fill: `diagnostics.py` (own annuity), `objective.budget_coefficient`, `split_storage.pack_capital_costs`, `island.cut_estimates`, gridspine's campus assets.

1. Every priced asset is converted, once. Inside an active fill nothing converts again; a blank rate filled by a nested fill gets the real rate. The marker goes by object, so a plain `network.copy()` loses it: list every copy made while a fill is active, test a copy of a filled network. Batteries in a nested fill get their own test.
2. The revert also runs when a solve fails or is stopped. A save during a solve must not store the real rate.
3. An annual cost typed directly stays as typed; the PR body says so.
4. An unknown `annuity_rate_basis` is refused by name. Every way to a config has the rule and a test, including the `SolverConfig(**merged)` merges and `study/compile.py`. A partial save never turns "nominal" into "real" silently.
5. Saved template projects keep their sizes, and the mismatch is named beside the result. Check that `wacc_gate` does that today.
6. Owner's table, all nine templates through the app's own chain, before and after: sizes, total cost, NPV, hours of shortfall, unserved energy, goal reached or not. State the master sha; make it again on the master that is merged into; show other causes (OUTAGE-DATA-1, money year, battery rule) apart.
7. Equality test of the annual cost per MW between the plain solve, the sizing loop and the reliability investment, each through its real entry point, also with a frozen transformer.
8. Inflation 0: costs, objective, fingerprint and stored files byte-equal. A negative or unusable real rate is refused by name before the solve, not clamped.
9. Mutants: skip the conversion for overnight assets, for batteries, for the period weights; convert twice; drop the basis from the fingerprint.

GK A2 (10) handed over; the PR goes to its successor.

## Read so far on these points (code reading, no test yet)

- `library/reference_apply.py` writes no rate: its module text says `discount_rate` is left as it is. The only place that writes a pack rate to an asset is `pricing.price_from_pack`, called by the templates and by `adequacy/redundancy.py`.
- `diagnostics.py` annuitises at the asset's or project's nominal rate, so it needs the real one.
- `split_storage.pack_capital_costs` has no caller outside `tests/test_split_storage.py`.
- `island.cut_estimates` ranks candidates by the `capital_cost` column. For an asset priced by `overnight_cost` that column is 0, so it always ranks cheapest. This exists today at any rate.
- Configs built without `_solver_config_from_dict`: `routers/projects.py:2738`, `routers/simulation.py:821`, `1160`, `1249`, `services/study/compile.py:1129`.

## Order with other work

- Money year (branch `claude/money-year-2`): this PR goes first unless theirs is in review earlier. Overlap: `eh_ipp.py`, different rows. Their case figures for the hybrid plant are re-measured on top of this one.
- Projects already created from a template: the owner's choice (notice with a button, correct on opening, or release note only) is with the coordinator.
