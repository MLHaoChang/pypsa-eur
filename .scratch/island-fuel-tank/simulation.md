# E4-43 part 2: the outage simulation follows the entered tank

Builds on #3324 (the engine can follow a tank) and FUEL-TANK-1 (the tank's size is an input). GK A2 agreed on the points below on 2026-12-24.

## What is simulated

- One tank for the site: the entered size, all generators on oil or diesel (`fuel_source`), each at its own efficiency, at part load too.
- It starts full. The first burn from a full tank orders a delivery; that delivery fills the tank, whatever its size.
- No delivery time entered: 72 h, marked assumed, if the grid can supply the site in every period at the solved size (owner, FUEL-DELIVERY-1). Otherwise the tank is not followed.
- A generator without failure data counts as never failing. On the tank it is simulated with an outage rate of 0, so its fuel can still run out.
- Where a week stands for a year, the run-up is longer by two delivery times.
- Generators on gas: a pipeline, endless, as before (owner, DC-GAS-SOURCE-1).

## The verdict (`fuel_tank.undecided`, the one place)

| Goal | Fuel | Verdict |
|---|---|---|
| met | size and delivery entered | met |
| met | either assumed | met, "if the tank holds 570 MWh (assumed)" |
| met | no size, or no delivery time off the grid | not decided |
| missed | missed also if generators don't charge batteries | missed; if a value is assumed and endless fuel would meet it, it says so. "if the tank holds 210 MWh (assumed)" stands beside every verdict on an assumed tank (owner, FUEL-TANK-3) |
| missed | met if generators don't charge batteries | not decided |

- The reruns use the same draws and as many of them.
- No size: not decided. A guided run finishes all the same, and its report names the two fields (owner, FUEL-TANK-2): the gate row counts as a warning (`run_gates.OPEN_WITHOUT_A_STOP`).
- The site template's diesel sites get an assumed tank: 72 h at the rating of the standing generators, or at the last stage's critical load where that is more (commercial 210, hospital 1,210, other 810 MWh), and a delivery in 72 h. It is usable fuel; 2.8 MWh of diesel per MWh is the app's default. 72 h: BBK, Praxis im Bevölkerungsschutz 13, 2nd ed. 2019, p. 17; Kohler G6-141 lists 72 h at full load. At full power where the use is unknown: Schedel, Brandwacht 3/2024, pp. 100-104.
- While a size is assumed at a site with a grid connection, the simulation counts at least 72 h at full power of every generator on the tank, those the plan adds included (GK A2), and says so. Off the grid the stored size counts: there the load decides, not the rating. The cost has no tank in it.
- With 72 h at full power and a delivery 72 h after the first burn the tank cannot run empty, also not in a second outage. `fuel_tank.lasts` says so to the upper bound for rare outages, which gave an empty tank a chance there: 2,000 draws read "Not decided" for the commercial and hospital sites although no hour changed.
- The coupling and margin loops do no rerun. A loop that met its goal without a followed tank is no evidence for the run's gate (`fuel_not_checked`). One that found no plan says that a larger tank or faster deliveries may help.

## Limits

- With two pockets behind lossy feeders the generators may burn up to 5.6 MW more fuel than the least possible, so the tank is empty too early, never too late.
- One tank per site. A tank on a gas site (LNG) is DC-GAS-SOURCE-2.
- Assumed failure data as a range (#3295): "met" and "missed" need both ends. Whoever lands second joins the two.
