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
| missed | missed also if generators don't charge batteries, and (if a value is assumed) with endless fuel | missed |
| missed | one of those reruns meets it | not decided, and which one |

- The reruns use the same draws and as many of them.
- "No size: not decided" waits for the owner's answer.
- The coupling and margin loops do no rerun. A loop that met its goal without a followed tank is no evidence for the run's gate (`fuel_not_checked`). One that found no plan says that a larger tank or faster deliveries may help.

## Limits

- With two pockets behind lossy feeders the generators may burn up to 5.6 MW more fuel than the least possible, so the tank is empty too early, never too late.
- One tank per site. A tank on a gas site (LNG) is DC-GAS-SOURCE-2.
- Assumed failure data as a range (#3295): "met" and "missed" need both ends. Whoever lands second joins the two.
