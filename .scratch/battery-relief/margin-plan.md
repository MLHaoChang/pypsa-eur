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

## Decided by GK A2

1. A battery without a stated control counts as 0 MW. A credit for the planned peak it shaves lifts the sum to the peak at most, so with any margin above 0 the rest must bring (1 + margin) x peak either way. With a margin of 0 or below the app asks for no reserve, so the question does not come up.
2. Each controlled battery takes its own 1 - failure on demand; the credit is an expected value.
3. A `Store` with its own links gets no margin credit, as before.

## Figures

Firm capacity with a margin of 10 %, at the sizes the templates start with (before any new asset):

| Template | Needed | Before | After |
|---|---|---|---|
| Hydrogen hub, and staged | 48.0 | 54.0 | 44.2 |
| Ammonia plant, staged | 48.0 | 87.1 | 77.3 |
| Data centre, data centre staged, ore concentrator, hybrid plant | | unchanged: their batteries are candidates, which now count as 0 MW | |
| Microgrid, and staged | | unchanged: off the grid | |

Data centre with its connection cut to 20 MW, a battery of 20 MW and 80 MWh added and a margin of 40 % (73.5 MW needed), one week solved:

| | Firm at the start | New gensets | Cost |
|---|---|---|---|
| Before | 80.6 MW | none | 52.59 M |
| After, no control stated | 61.0 MW | 13.0 MW | 53.37 M |
| After, a control that fails in 10 % of its starts | 78.6 MW | none | 52.59 M |
