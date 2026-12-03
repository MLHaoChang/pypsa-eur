<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-01j The lightsim2grid copy must solve what runpp solves (shunt step, off-nominal transformers)

Status: ready-for-agent
Review: GK A
Blocked by: none
Type: bug
Parent: `.scratch/grid-compliance/spec.md`
Gated: **yes** (GK A2, gridspine)

## Why

Found while building GC-01f slice 2b. lightsim2grid 0.10.1's `init_from_pandapower` ignores two
pandapower inputs, so every AC contingency, capacity, connection and voltage-stability screen
solved its outages on a different grid from the pandapower base case:

- the shunt `step`: pandapower 3 injects `step x (p_mw + j q_mvar)`, lightsim2grid one full step.
  Campus shunts are built at step 0 (7.9e-3 pu |V| on the planning-criteria net);
- a transformer's off-nominal rating: campus transformers are 110/21 kV onto 20 kV buses, and
  lightsim2grid solves them at the nominal ratio (0.05 pu |V| on the test campus).

## What to build

- `contingency._lightsim_copy`: shunts at their present step carried at step 1; an untapped
  off-nominal LV rating carried as an equal LV ratio tap (exact: pandapower diff 0.0). An off-nominal
  HV rating, or an off-nominal rating with a tap, is refused by name (no exact mapping).
- lightsim vs runpp at 1e-6, whole vm and loading arrays, at shunt step 0/1/2, on the planning and
  a campus net; N-1 and unit rows; refusals; LEDGER lines; release note naming the changed outputs.
- GK R3/R6/R7: N-1 beside a tapped transformer; a phase shift (exact, no refusal); trafo3w refused
  by name. R6: only `build_campus` can make the refused shapes, and no production caller sends a
  campus transformer net to the screen today; refuse-vs-map is an owner question (sent).

## Not in scope (filed separately)

- The PSS/E RAW writer lists FIXED SHUNT but writes no record, and the PyPSA nodal export reads no
  shunt: a campus shunt is dropped silently from both.
