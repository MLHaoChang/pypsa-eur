# 01: The sizing solve and the finance step use the same rate

Status: claimed; both plan verdicts are GO WITH CONDITIONS, first code is WIP on `claude/real-rate-1`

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

## Conditions of GK finance (2): GO WITH CONDITIONS, 22 December

A. Terminal value stays out of this PR. Pin that it still uses the nominal rate and does not move for a fixed design; correct the wording "the LP's annuity" in `remaining_life_terms`. File the change as its own issue for an owner decision.
B. `redundancy.py` leaves the asset's rate blank, so the project's applies; the annual cost it reports is the one the LP charges. The pack keeps its "real" label. Release note: redundancy figures change where the project's rate is not 7 %.
C. A dispatch PPA is deflated from the case's base year: indexed price(P) / (1 + inflation)^(P - base year); a one-period model gets factor 1, state that limit. Only the LP coefficient is deflated; settlement and the finance step stay nominal. Check `commercial/cost_rows.py`.

1. Guard the battery loop and the overnight fill against converting twice; test a nested fill and a report view inside a solve, with a battery and an asset with its own rate.
2. The converted rate never reaches a project file. Show whether a save, export or fingerprint can read the network during the fill; pin it.
3. `annuity_rate_basis` stays out of the solve's and the finance step's key (`assumptions_digest`) unless it is "real" with an inflation. Stored cases of all nine templates keep their keys.
4. `wacc_gate` keeps separate legs for rate and inflation; inflation is checked with `auto_discount_periods` off too. The old "nominal" basis with an inflation never reads as consistent.
5. A project on the old basis keeps its figures and its results name the mixed basis (a 25-year asset is charged 22 % too much at 7 % and 2 %).
6. The converted rate is checked for the project and each asset and refused by name with both inputs; inflation above the rate is decided explicitly; setting the rate and setting the inflation refuse alike.
7. After an edit, import or reference apply, a battery's stored annual cost equals what the LP charges.
8. File an issue for the CO2 path in 2020 money (about 13 % too low for base year 2027) and name it beside the table.
9. For each of the nine: template rules pass, limits and island rows hold, the grid study is compared before and after, every measured note and ledger figure is updated.
10. Whoever merges second of this and MONEY-YEAR takes the other's result as "before".

Owner's table also: sizes per purchase year, undiscounted investment, project NPV, IRR, equity NPV, the extra cost of keeping the old sizes at the real rate, and the solver tolerance beside each cost difference. Each new test of conditions 1 to 4 and 6 gets a mutant.

GK finance's figures to compare with (EUR m undiscounted, shipped -> real): hydrogen staged 74.45 -> 131.45, extra cost 8.2; concentrator 60.0 -> 74.9; ammonia 56.0 -> 63.8; microgrid staged 29.49 -> 29.49; data centre staged 12.62 -> 12.71; hydrogen hub wind 28.3 -> 34.5 MW, solar 55.9 -> 44.8 MW; single-year microgrid and data centre unchanged; hybrid plant not run.

## State of the code at hand-off (WIP, not reviewable)

Design: `Rates(nominal, inflation).real(own)` in `periodized_costs.py`; `rates_in_force(cfg)` gives inflation 0 on the "nominal" basis; `rates_on(n, cfg)` is for code that may run inside a fill. `effective_discount_rate(own, Rates | float)`: `Rates` converts, a float is used as it is. A real rate below 0 is refused.

Written: the fill (converts every stored rate once, under the existing scaling marker), PV factor, period weights, budget coefficient, diagnostics, `upfront_parts`, the config field, its loading rule and its fingerprint rule. `inflation` is passed as far as `materialise_poc_prices`, which does not use it yet.

Not written: PPA deflation (`constant_money` in the test; keep the committed price frame nominal, because billing reads it, and store the deflator in `n.meta["ic_ppa"]` for `cost_rows.py`), `rate_legs` / `wacc_gate` / `LpBasis.annuity_rate_basis`, `redundancy.py`, the templates' `inflation_rate` and stored battery costs, and the callers that still pass a plain nominal float: `network_crud`, `ic_sensitivity`, `excel_workbook`, bundle import, `finance_case._assets`, asset-costs route, `campus_electrical_service._project_rate`, `statcom_cost`, `harness/edit_card.py`, `harness/system_cost_calculations.py`. Typed refusal of an unusable real rate on PUT and project load. Screen texts, release note, table.

## Planning lead (5)'s answer, 22 December

- Overlaps they found (they checked #3060, #3066, #3068, #3072, #3090 and the P0 branch, not every open PR): #3060 (`claude/study-cost-lcoe-1222`) changes `services/solver/assumptions.py`; issue 24 changes `project_templates/eh_ipp.py`; `claude/sourced-outage-data` may change template files (not checked).
- P0 of the integrated design (`services/integrated_design/candidates.py`, branch `claude/integrated-design-p0`) reads `overnight_cost` from `periodized_capital_costs`. An asset that states it must return it unchanged by the rate: pin this with a test. For an asset with only a yearly cost it is worked back with the real rate, so it moves when the project has an inflation.
- The integrated design stores no template sizes in product code. Its hydrogen example is run again after this PR, and its staged baseline (issue 15) waits for it. Tell planning lead (5) when this is merged.

## Owner decision REAL-RATE-2, 22 December (relayed by the coordinator): correct when opened

The rate of a project made from a template is corrected when the project is opened. The old results stay visible, marked out of date; no saved figure changes until a new solve. This replaces the notice with a button. Points for the plan, which needs a GO from GK finance (2) and GK app (8), session_01G7qCumeGq5EUDx2y9Hu3m8:

- Correct only a rate the template set (7 % with inflation 0, unchanged by the user), never one a user typed. If the two cannot be told apart, that is a question to the coordinator.
- Say in the project what was changed, once, with the old and the new value.
- Opening with read access only must not write. A second open changes nothing.
- A project where a user set an inflation is not such a project: it keeps `annuity_rate_basis` "nominal".

Merge lead is now (6), session_01G7qCukWLJoRyh4nHLDzqTs. The successor of the money-year session makes contact.
