<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LCOH VOM is charged on |p0|; the LP charges signed p0

Status: needs-triage (rechecked 2026-12-22: still present (read in code))
Severity: minor
Area: reports / LCOH (results and Compare per-asset)
Source: Reports 18 builder, from GK B (88) OK note on #2539

## What

`services/results/lcoh.py` and the Compare per-asset LCOH (`services/compare/economics.py`) both book a link's VOM as `vom_t(|p0|, ...)`. PyPSA's objective charges `marginal_cost x p0` with its sign. On a link with reverse-flow hours, the LCOH VOM therefore differs from what `n.objective` books. The lcoh.py comment calls |p0| "PyPSA's convention", which is not what the LP does. The Compare dispatch walk books signed flow, so for such a link the per-asset opex and the per-carrier opex also disagree.

## Repro

`tests/test_lcoh_time_varying_vom.py::_network()` with one hour set to `p0 = -2` after the solve (as in `test_a_reverse_flow_hour_is_not_output_in_either_figure`): the LCOH `vom_cost_eur` counts that hour at +2 x price.
