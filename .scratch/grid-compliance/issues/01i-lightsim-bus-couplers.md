<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-01i Bus couplers in the lightsim2grid screens

Status: needs-triage
Review: GK A
Blocked by: GC-01f
Type: task
Parent: `.scratch/grid-compliance/spec.md`
Gated: **yes** (GK A, gridspine)

## Why

lightsim2grid 0.10.1's `init_from_pandapower` drops every bus-bus switch, so a closed coupler leaves
its buses unjoined (probed: 0.07 pu |V| error on a four-bus ring). GC-01f slice 2b makes
`contingency.gridmodel_for` refuse a net with a closed bus-bus switch, naming it. No importer or
template produces one today (DGS merges closed ElmCoup at import, RAW maps jumpers to branches);
a bypassed series capacitor is the one producer, and its N-1 runs in pandapower.

## What to build

- Fuse switch-joined buses in the lightsim2grid copy before `init_from_pandapower`, mapping bus
  ids and `v0` back through the screen, and lift the refusal.
- Test: a coupler net's screen equals pandapower's per-outage `runpp`.
