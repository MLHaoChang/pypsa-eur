<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-30: a repair time typed without an outage rate is ignored

Status: done in the PR of branch claude/typed-repair-time
Rank: A proposed (makes a result too good, and no result names it)
Review: GK A2

`services/adequacy/occurrence.resolve_outage_params` reads the asset's own `mttr_hours` only when the asset also has its own `outage_rate_value`. Without one it takes the library's rate, basis and repair time together. A typed 500 h then runs at the library's 50 h.

Reproduced with three 10 MW gas units, a 20 MW load and a battery of 12 MW and 48 MWh (Monte Carlo, 400 draws, seed 1):

| Typed on the units | Shortfall hours | Energy not served |
|---|---|---|
| nothing (library: 5 %, 50 h) | 55.6 | 559 MWh |
| repair time 500 h | **55.6** | **559 MWh** |
| rate 5 % and repair time 500 h | 67.3 | 678 MWh |

The study assumptions row for the library rate says "repair 50 h". It does not say that a typed repair time was left out. The outage record says it since E4-21.

## What to build

A decision first, because it moves figures: use the typed repair time with the library's rate, or refuse to take it silently (a row on every result that opens the field). Then the same rule for the basis: one typed without a rate is ignored in the same way.
