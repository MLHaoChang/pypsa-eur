<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-46 A load on a bus named DC, LV, MV or HV is left out of the electric load

Status: ready-for-agent (session_01G7qCuk1cuLb7ZqLowbYGKD, after E1-35's first PR)
Rank: A proposed, once shown in a full study; GK A confirms
Found by: the builder of E1-35, from reading, 2026-12-24

Eight lists of carrier names in the code agree only in part. A bus with the carrier "DC", "LV", "MV", "HV" or "low voltage" doesn't count as electricity where the app decides what is electric load for the hours of unserved energy, the limit on unserved energy and the reserve margin. A load there without a carrier of its own seems to be left out, so a site could pass although that load has no supply. No template seems affected (AC, H2, NH3; one name still to be checked).

**Do:** 1. Show it in a full study first. 2. Use the one list of E1-35 also in the places that change the solve, with a solve rule, so only the plans it reaches read out of date. 3. All nine templates before and after. See E4-52 (a load without any connection drops out) for the same kind of gap.

Shown with the functions themselves (2026-12-24): a 5 MW load on such a bus is missing from `metrics.electrical_columns` and its bus from the electric buses of the outage dispatch; with "AC" both are right. The full study is still to come.

Wider than bus names (2026-12-24, shown with the functions): a load on an ordinary AC bus also drops out of the hours of unserved energy when its own carrier names a use ("data centre", "load", "industry"), while the site peak counts it. Proposal before GK A2: the bus decides, the load's own carrier only where the bus says nothing. First result owed: does any load of the nine templates drop out today, by bus or by carrier?
