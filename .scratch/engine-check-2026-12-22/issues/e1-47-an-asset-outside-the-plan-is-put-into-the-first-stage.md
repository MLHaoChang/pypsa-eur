<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-47 A staged solve puts an asset that is in service in no stage into the first one

Status: ready-for-agent (session_01G7qCunhfVJssgNSWeBDojd), after E3-13 and E3-14
Rank: A proposed (power from an asset that isn't there); GK A confirms
Found by: its builder, 2026-12-24

`services/solver/assumptions.py`, "Multi-period activity guard": a line planned for 2050 in a 2030/2040 plan carried power from 2030 (run). By reading, a unit that retired before the plan starts comes back with a longer lifetime. Only the solve log says so. The guard is meant for assets without a build year.

**Decided (coordinator):** only an asset WITHOUT an entered build year moves to the first stage, marked as assumed. One with a year stays out, and a warning before the solve names it. First: does any of the five staged templates rely on the guard today, and what do they show before and after? If leaving it out makes the plan infeasible, the message names the asset as the likely reason. Solve rule for older results. The same guard in the reliability, campus and investment-case paths?

**First answer (2026-12-24, run on all five):** the guard moves nothing in any staged template, with their own settings. It stays for assets without a year.
