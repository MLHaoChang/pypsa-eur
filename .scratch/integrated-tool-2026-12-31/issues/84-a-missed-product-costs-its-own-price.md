# A missed product costs its own price

Status: ready-for-agent
Blocked by: #3295 or #3231, whichever changes `eh_staged_hubs.py` first
Size: 1 PR
Can start before the new pages: yes

Package B4 of `../plan.md`, step 2 of its order. Builder track: **Process sites**. Led by: planning lead. Reviewed by: GK A2, Finance, SP18.

## What

Checked on master 01dbd662: in both hydrogen templates a missed MWh of hydrogen costs the price of missing electricity, 5,000 EUR/MWh (`voll` in `solver_config.json`). That is 167 EUR/kg. Grey hydrogen in the same template costs 2.00 EUR/kg plus CO2, 2.80 to 3.20 EUR/kg.

The way to do it right exists: the ammonia template has a shortfall unit with the contract's penalty (`eh_ammonia.py:199`, role `shortfall`, 800 EUR/t beside 661 to 741 EUR/t for bought ammonia). The hydrogen templates get the same, as data.

1. Every product of a template has its own cost of a missed unit, in the product's unit (EUR/kg, EUR/t), marked assumed until the user enters one (FAILURE-COST-1).
2. Delivery stays a duty in the plan. A low price alone would make missing the cheapest choice, so the plan may miss at most what the goal allows in a year. The builder's plan says how that limit is set, and whether ammonia needs it too. The money shown for missed product is the product's own cost.
3. A check over all templates: no product is priced with the electricity figure.
4. Own electricity loads keep 5,000 EUR/MWh.

## Done when

- 1,000 kg missed at 3.5 EUR/kg reads 3,500 EUR, not 167,000 EUR.
- With electricity at 200 EUR/MWh in every hour the plan still delivers all but what the goal allows.
- Before and after for both hydrogen templates: sizes, cost, delivered share. A plan that changes goes to the owner first.

## Takes in

"Missed kg priced as electricity" of the template review; FAILURE-COST-1 for products

## Not in it

Buying hydrogen in as an option of the plan (task 36). A cost per event (owner: not for now).

## Decided by the owner (31 December 2026, MISSED-HYDROGEN-1)

When nothing is entered, a missed kilogram of hydrogen costs the price of bought hydrogen with its CO2, plus a fifth, marked assumed. The plan may still miss only what the goal allows.
