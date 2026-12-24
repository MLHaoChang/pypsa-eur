## Changes proposed in this Pull Request

E1-05 of the engine check; owner decision CO2-TOTAL-1 of 23 December: "inside the total; the penalty for unserved energy stands beside it."

**This branch contains #3181, which merges first.**

With a CO2 price, the solve paid for CO2 but the total cost on the screen left it out, so the total was lower than what the solve had minimised. Now:
- the total cost and the operating cost contain the cost of the CO2 price, as its own row "CO₂ price";
- the results screen shows it as its own step in the cost chart, and beside the total it shows "Cost of the CO₂ price" and "Penalty for unserved energy", each only when there is one;
- the workbook has the line "of which CO2 price";
- the value ledger's check takes the CO2 price out again and flags it (`co2_price_not_a_cash_flow`), because no party in the ledger is paid it.

One function works out the amount (`co2_override.co2_cost_items`), from the price per snapshot that the solve itself uses. The solve now keeps its CO2 price with the network, so editing the setting afterwards does not change the total of a run already on the screen. A network solved before this change has no such record and reads the setting, as every reader did.

### Left out

- The capital cost still follows edited settings after a solve, as before.
- On the Summary tab the penalty for unserved energy shows for the whole horizon only, as before.
- The LCOE per asset and per carrier, and the economics per carrier, are still without the CO2 price.
- A generator for unserved energy that the user's own network holds stays in the total: the app cannot tell it from a plant.
- Mix comparisons that are already stored keep the lifecycle cost they were stored with.
- The investment case does not have the solve's CO2 price yet (E1-15, another session).

## The nine templates

No shipped template sets a CO2 price, so none of the nine totals moves. This was read from their solver settings; the nine were not solved again for this change.

## Tests

New: `test_co2_in_the_total.py` ties the total to the solve's own objective for every way the price is applied. It also covers a price edited after the solve, per-period prices, the lifecycle cost and the workbook. The ledger closes in `test_value_flow_reconciliation.py`, and the screen has new vitest cases. Thirteen faults were put in on purpose: eleven were caught at first, and a test was added for the other two. The 244 backend test files that touch costs ran locally; the one that failed, a stored reference without the new field, is updated. Two QA scripts beside them stop at the sign-in here, so they tested nothing.

## Checklist

- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/`.
- [x] AI-generated content is marked.

Session: session_01G7qCuk1cuLb7ZqLowbYGKD

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCuk1cuLb7ZqLowbYGKD
