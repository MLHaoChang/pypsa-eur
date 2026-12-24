<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-26 On a staged plan the flicker limit counts converters of any period

Status: ready-for-agent (session_01G7qCuibeE8fGJAGEy2ywdu with the staged converter rows, else session_01G7qCujS1pzRwQcdFrePppF after E6-25)
Rank: A (GK A2)
Found by: GK A2 and the builder of E6-25, on master, 2026-12-24

`services/solver/sizing_cuts.py`, row `Sizing-pst_q_res`: the dynamic reactive power `Statcom-q_dyn` counts for the whole plan. So 2027 can pass the flicker limit on a converter built in 2035.

**Do:** hold the row in each period with the converters in service then (the in-service rule of E1-47/E1-49); leave out periods in which the load with the swing takes no power; a period that can't meet the limit is named. Stored plans this can reach read out of date, no others; engine revision number from the merge lead.

**Tests:** two converters, 2027 and 2035: 2027 needs its own; a converter that retires between periods; a plan without periods unchanged; the staged templates before and after.
