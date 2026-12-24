# Reserve margin: a battery counts only with a stated control

Follows #3376. Plan for GK A2, before any code.

## Today

`reserve_margin_facts` (`services/solver/adequacy.py`) credits every hourly battery with

    (1 - outage rate) x min(1, hours of storage / reference duration) x MW

whether or not a control is stated. The reliability simulation counts the same battery after a failure only when a grid connection is out of use or an automatic control starts it (#3126). So a plan can meet its margin with a battery that the simulation does not count, and `MARGIN_NOTE` says so.

## The rule

The battery's use comes from `grid_connection.battery_uses`, the same function as in the simulation. Its credit is multiplied by

| Use | Factor | Why |
|---|---|---|
| `controlled` | 1 - failure on demand | it starts, except when its control fails |
| `held` (no control, not complete, a connection not watched) | 0 | the margin is the reserve for failures, and then this battery does not start |
| `connection_unknown` | 0 | as in the simulation (B5) |
| `off_grid` | 1 | nothing limits it |

- Per period: a connection counts as in use when it is active in the period and can carry power in one of its hours. A connection whose size the solve chooses counts as in use. With none in use the battery counts in full in that period.
- One place: the factor goes into `avail_static` of the member in `reserve_margin_facts`, so the solve, the preflight and the result keep one figure.
- The row stays in the table with derate 0 and the reason; the battery is not "unpriceable", because its data are not missing.
- Not touched: the firm-power rule (`firm_power.py`). It covers the peak from the site's own units without the grid, so the battery is off the grid there and counts.

## Old results

- New solve rule `margin_battery_control` (1): a plan solved with a margin is out of date when a battery's factor is not 1. A plan without a margin, a battery or a connection is not touched.
- `ENGINE_REVISION` does not move: no figure of the simulation changes. The margin loop solves with the margin, so its record goes out of date through the solve rule.
- `MARGIN_NOTE` goes; the result carries the same `batteries` block as the simulation, without `beside`.

## Counted

None of the nine templates sets a reserve margin, so no shipped size moves. In the PR: the hub template with a margin and an added battery, solved before and after, sizes and cost.

## Tests first

1. The four uses, exact credits by hand; failure on demand 0, 10 and 100 %.
2. The solve builds the missing MW when the battery is held, and does not when it is controlled.
3. Two periods, the connection arrives in the second: factor 1, then 0.
4. No battery, no connection, or no margin: payload and equations byte-identical.
5. The preflight's "can't be reached" names the battery and its field.
6. Solve and result agree on the credit, also with limited branches (`margin_flow`) and with a candidate battery.
7. Old plan marked, touched and untouched.
8. The factor is the simulation's use on random networks: `held` and `connection_unknown` never get a credit.

## In the page

The reserve margin's table shows 0 MW with the reason and the link to the field, in the block of #3376. UX's three wishes on #3376 go in here too.

## Questions, my proposal first

1. **`held`:** (a) 0 MW. Clear, and on the safe side. It also drops planned peak shaving: with 60 MW from the grid, a peak of 80 MW and 25 MW of battery, a margin then asks for more supply although the battery covers the peak while everything works. (b) Credit it up to the part of the peak that the other supply does not cover while everything works. Closer, but this part depends on the sizes that the solve chooses, so it needs whole-number decisions. Proposal (a), and the page says it.
2. **Two or more controlled batteries:** each with its own 1 - failure on demand, as the simulation assumes that they fail independently.
3. **Known limit:** a `Store` with its own links gets no margin credit today; unchanged and named. Agreed?
