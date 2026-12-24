<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# E4-53 The joint optimisation doesn't look for connections that are open one way only

Status: ready-for-agent
Rank: B (GK A2)
Found by: the builder of E4-38 (session_01G7qCumALoLRn49Kis2Nu95), 2026-12-24; older than E4-38

The joint optimisation of normal and emergency operation refuses a scenario whose critical loads lie apart, but not one where a load can only be reached against the direction of a one-way Link. The simulation has the rule since E4-38 (services/adequacy/surplus.py).

**Do:** the same rule, or a named limit in the result.

GK A2: refuse such a scenario by name, as for loads that lie apart; the simulation's rule need not be rebuilt here.
