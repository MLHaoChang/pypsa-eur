<!--
SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>

SPDX-License-Identifier: CC-BY-4.0
-->

# Outside comparison (OUTSIDE-CHECK-1)

The app's figures against figures from outside it: independent sources where there are any, and each case says where it is not. The tests run only the app.

- A figures file holds the outside values, where they come from and the allowed differences. It is committed **before** the app is run on the case, and an allowed difference is never widened. Exception: for the IEC TR 60909-4 case, the app's call had already been run on the network in a scratch copy before the figures file was committed. The same holds for the island's measured year, run by hand (below).
- `outside/` holds the scripts that made the stored inputs and figures. They are run by hand; the app's environment gets no new dependency.
- A difference that no listed method difference explains is an issue file with both numbers. The app is not corrected here.

| Case | What it shows | What it does not show |
|---|---|---|
| `test_iec60909_4.py`: the IEC TR 60909-4 network | The app's short-circuit entry (`gridspine/static/voltage_factor.calc_sc`) reproduces pandapower's published figures, Ik'' on ten buses and ip on eight. ip depends on the kappa method (method B is up to 1.1 % off), so a change of pandapower's default would fail the test | Not an independent method: the app computes with pandapower and the figures are pandapower's own, so it shows only that the installed pandapower 3.1.2 still gives the figures of commit 9860f08 through the app's call. The app's own voltage factors do not act here (they change only buses of exactly 1 kV and minimum cases at low voltage; this network is 10 to 380 kV, maximum case). Nothing about the campus network the app drafts. The figures are pandapower's own test values, not read in the report. No minimum, single-phase or breaking currents |
| `test_island.py`: an island on diesel, PV, wind and a battery | Over a year of hours the app and oemof.solph with CBC agree on the yearly cost, on the four build sizes (none at zero or at its ceiling) and on the diesel energy, both when building and at the demonstration's own sizes; in three hours the app's power flow and OpenDSS agree on voltages, cable flows, plant output and losses | Not a validation on a real site. The load is made up, with the measured year's peak, lowest hour and energy. Both sides read the same inputs, so a wrong input or a wrong reading of the source shows on neither. No unserved demand is allowed on either side, so it is not a test of unserved energy. The data sheet's layout is ours; the app's drafting of a campus network is not used |

Not done: the IEEE Gold Book network of TM 5-698-1. Its assumptions include breakers that fail 50% open and 50% shorted and switching by hand in 15 minutes; a block diagram of it would be our own modelling, so a match or a miss would not be about the app's arithmetic. Its one-line drawing was not read.

## The island's inputs and the measured load

`published/island_case.json` says where each figure comes from. The demonstration (Microgrids.py, commit 289da9f) used a measured load from EDF's open data for the island; its licence was not found, so it is not stored. `outside/make_island_inputs.py --measured-load` uses it for a run by hand. Run that way once (30 December 2026), the outside optimum and the app at the demonstration's sizes both burned 401,492 l of diesel a year, the demonstration's published figure, and agreed on the cost and the sizes: totals and sizes of both sides are in `published/island_measured_year.json`. The outside figures were committed before the app's, but the app had already been run once on that year when they were. The tests do not repeat this.

### Why the optimum burns what the rule burns

At the demonstration's sizes, its own rule (charge from every surplus, discharge into every deficit, diesel for the rest), the outside optimum and the app give the same diesel over the measured year. Nothing is taken from the demonstration's result: the three share its sizes and series only. Here no schedule can beat the rule:

- the fuel is proportional to the output, with nothing for running, no minimum load and no start cost;
- the diesel (1.8 MW) covers the peak load (1.707 MW), so it never has to fill the battery ahead of time, and filling it from diesel only loses energy;
- there is one store, without self-discharge, so covering a deficit at once is never worse than holding the energy, and storing a surplus at once is never worse than spilling it.

| Diesel, litres | The rule | oemof.solph, CBC | The app |
|---|---|---|---|
| Measured year | 401492.2627908574 | 401492.26279661333 | 401492.2627908571 |
| Three days from 1 April | 4210.824567999999 | 4210.824568079999 | 4210.824568 |
| The same, with 36 l for each hour running | 5722.824568 | 4833.785952 | 4833.7859406314965 |

The last row is the check that the rows above are not tied together: a no-load part (0.02 l per hour per kW rated, ours) on all three. The rule, which takes no notice of it, runs 42 hours; both optima run 11 and agree. The demonstration publishes 401,492 l a year; the rule's figure here is its own code on our stored series (six decimals).

Three days, not the year, because CBC did not prove the optimum for the year, four weeks or one week in 15 minutes each. The app is run here with a MIP gap of 1e-4; at its default of 1 % it gave 4834.3446 l. Scripts: `outside/run_island_no_load.py` and `outside/run_island_app.py`; totals in `published/island_no_load.json`.
