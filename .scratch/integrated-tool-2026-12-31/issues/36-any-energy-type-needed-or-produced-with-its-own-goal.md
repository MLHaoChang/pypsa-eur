# Any energy type, needed or produced, with its own goal

Status: ready-for-agent
Blocked by: 25, 30

Package B4 of `../plan.md`, step 4 of its order. Builder track: **Years and energy**. Led by: planning lead. Reviewed by: GK A2 (engine), SP18 (second pass).

## What

Heat, cooling, hydrogen, ammonia, e-methanol, products. Issue 16 (its concentrator slice is task 80); boilers, heat pumps and heat stores on offer.

## Done when

A site with power and heat goals gets one design that reaches both.

## Takes in

CARRIER-FLEX-1, issue 16

## Functions (11, `../../one-template-2026-12-30/functions.tsv`)

- A07: Add electrolyser
- A08: Add fuel cell
- A09: Add heat source (heat pump, resistive heater, CHP)
- A10: Add thermal store
- A11: Add process unit (product per tonne)
- A12: Add a load (demand)
- A16: Manage energy carriers
- A20: Edit load properties
- A27: Define a process recipe (inputs per unit of product)
- B28: Set must-run floor
- G27: Product results (hydrogen, heat and other buses)

## From the review of all templates (31 December 2026)

- [ ] The product's unit is the trade's: t, kg, t/h of steam at its pressure, litres. Conversions live in one place with heating value or steam enthalpy named; pages and assistant use it. This part needs no page and can go first.
- [ ] Steam: more than one pressure level and a let-down station from high to low.
- [ ] Bought in or not, sales price and penalty for every product, as ammonia has them. The cost of a missed unit itself is task 84.
- [ ] Delivery in lots (size and interval): the store must hold a lot. The builder says first what the engine has today; one reader found a field, a search on master 01dbd662 found none.
- [ ] Heat or cold kept in goods and halls: how long a chamber holds without cooling, as a store with a loss, for cold stores and plants.
- [ ] Late ships cost money (demurrage): only as a cost per day of a late lot, after lots work. No cost per single event (FAILURE-COST-1).

Size: +2 PRs (units; steam and lots).
