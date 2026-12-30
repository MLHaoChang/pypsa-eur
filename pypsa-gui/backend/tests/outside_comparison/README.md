<!--
SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>

SPDX-License-Identifier: CC-BY-4.0
-->

# Outside comparison (OUTSIDE-CHECK-1)

The app's figures against figures from outside it: independent sources where there are any, and each case says where it is not. The tests run only the app.

- A figures file holds the outside values, where they come from and the allowed differences. It is committed **before** the app is run on the case, and an allowed difference is never widened. Exception: for the IEC TR 60909-4 case, the app's call had already been run on the network in a scratch copy before the figures file was committed.
- `outside/` holds the scripts that made the stored inputs and figures. They are run by hand; the app's environment gets no new dependency.
- A difference that no listed method difference explains is an issue file with both numbers. The app is not corrected here.

| Case | What it shows | What it does not show |
|---|---|---|
| `test_iec60909_4.py`: the IEC TR 60909-4 network | The app's short-circuit entry (`gridspine/static/voltage_factor.calc_sc`) reproduces pandapower's published figures, Ik'' on ten buses and ip on eight. ip depends on the kappa method (method B is up to 1.1 % off), so a change of pandapower's default would fail the test | Not an independent method: the app computes with pandapower and the figures are pandapower's own, so it shows only that the installed pandapower 3.1.2 still gives the figures of commit 9860f08 through the app's call. The app's own voltage factors do not act here (they change only buses of exactly 1 kV and minimum cases at low voltage; this network is 10 to 380 kV, maximum case). Nothing about the campus network the app drafts. The figures are pandapower's own test values, not read in the report. No minimum, single-phase or breaking currents |

Not done: the IEEE Gold Book network of TM 5-698-1. Its assumptions include breakers that fail 50% open and 50% shorted and switching by hand in 15 minutes; a block diagram of it would be our own modelling, so a match or a miss would not be about the app's arithmetic. Its one-line drawing was not read.
