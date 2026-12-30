<!--
SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>

SPDX-License-Identifier: CC-BY-4.0
-->

# Outside comparison (OUTSIDE-CHECK-1)

The app's figures against sources that are independent of it. The tests run only the app.

- A figures file holds the outside values, where they come from and the allowed differences. It is committed **before** the app is run on the case, and an allowed difference is never widened.
- `outside/` holds the scripts that made the stored inputs and figures. They are run by hand; the app's environment gets no new dependency.
- A difference that no listed method difference explains is an issue file with both numbers. The app is not corrected here.

| Case | What it shows | What it does not show |
|---|---|---|
| `test_iec60909_4.py`: the IEC TR 60909-4 network | The app's short-circuit entry (`gridspine/static/voltage_factor.calc_sc`) reproduces pandapower's published figures, Ik'' on ten buses and ip on eight | Nothing about the campus network the app drafts. The figures are pandapower's own test values, not read in the report. No minimum, single-phase or breaking currents |
| `test_island.py`: an island on diesel, PV, wind and a battery | Over a year of hours the app and oemof.solph with CBC agree on the yearly cost, on the four build sizes (none at zero or at its ceiling) and on the diesel energy, both when building and at the demonstration's own sizes; in three hours the app's power flow and OpenDSS agree on voltages, cable flows, plant output and losses | Not a validation on a real site. The load is made up, with the measured year's peak, lowest hour and energy. Both sides read the same inputs, so a wrong input or a wrong reading of the source shows on neither. No unserved demand is allowed on either side, so it is not a test of unserved energy. The data sheet's layout is ours; the app's drafting of a campus network is not used |

Not done: the IEEE Gold Book network of TM 5-698-1. Its assumptions include breakers that fail 50% open and 50% shorted and switching by hand in 15 minutes; a block diagram of it would be our own modelling, so a match or a miss would not be about the app's arithmetic. Its one-line drawing was not read.

## The island's inputs and the measured load

`published/island_case.json` says where each figure comes from. The demonstration (Microgrids.py, commit 289da9f) used a measured load from EDF's open data for the island; its licence was not found, so it is not stored. `outside/make_island_inputs.py --measured-load` uses it for a run by hand. Run that way once (30 December 2026), the outside optimum and the app at the demonstration's sizes both burned 401,492 l of diesel a year, the demonstration's published figure, and agreed on the cost and the sizes: totals and sizes of both sides are in `published/island_measured_year.json`. The outside figures were committed before the app's, but the app had already been run once on that year when they were. The tests do not repeat this.
