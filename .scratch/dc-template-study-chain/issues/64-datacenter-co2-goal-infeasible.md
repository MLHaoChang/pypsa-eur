<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 64 eh_datacenter with no candidate is infeasible under the CO2 limit goal

Status: needs-triage; partly done (#1987), checked 2026-12-30; left: The app now explains the refusal with the least emissions reachable, but the cause (which constraint binds) is not named anywhere.
Review: GK A
Size: S
Source: follow-up from issue 03 (fuel-cell candidate), pre-existing on master 95c83b2d
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

On master, `eh_datacenter` with no candidate technology turned on is infeasible under the CO2-limit goal at every cap from 0.90 to 0.99 of its uncapped CO2. A cap a few percent below the uncapped emissions should be reachable (by buying more grid or running less genset), so either the template has no lower-carbon path or the cap is applied to a quantity the model cannot move. Seen while testing issue 03's CO2 goal (F7); not caused by it.

## Acceptance

- The cause is named (which constraint binds).
- Either the template solves at a 0.95 cap, or the goal reports why the cap is out of reach instead of an infeasible solve.
