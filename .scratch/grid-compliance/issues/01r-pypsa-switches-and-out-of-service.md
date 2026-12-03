<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-01r PyPSA nodal export: bus-bus switches and out-of-service elements

Status: needs-triage
Review: GK A
Blocked by: none
Type: bug
Parent: `.scratch/grid-compliance/spec.md`
Gated: **yes** (GK A2, gridspine)

## Why

This is a real planning defect, not a cosmetic gap. `producers/pypsa_nodal.to_pypsa` ignores
every bus-bus switch and every `in_service` flag:

- An out-of-service line, transformer, load, generator, static generator or external grid is
  written as if it were in service, so it stays in the LOPF: it carries flow, serves or
  draws power, and sets the dispatch.
- A closed bus-bus switch is not written, so its two buses stay apart in PyPSA while
  pandapower fuses them. Flows, angles and congestion differ from the detailed grid's load
  flow, and a bus that hangs off the grid only through the switch is islanded in the LOPF.
- An open line or transformer switch (`et` `l` / `t`) is not read either, so an open branch
  stays closed.

The UC dispatch then goes into `apply_snapshot` and the AC load flow on the detailed grid,
which does honour both, so the two stages solve different networks with nothing to show it.
This predates GC-01f.

GC-01f slice 6 handled only the series-capacitor part (GK A2 ruling Q-6b): a closed bus-bus
switch across a capacitor's pair merges those two buses, and a capacitor out of service with
its bypass open is left out. Both are named in `n.meta["gridspine_notes"]`, which a cap-free
network does not get, so its output (and the GUI template's netCDF) stayed byte-identical.
`to_pypsa`'s docstring names the rest as a known edge.

## What to build

- Read `net.switch`: merge the buses each closed bus-bus switch joins (as slice 6 does for a
  capacitor's bypass), and drop a line or transformer an open `l` / `t` switch opens.
- Leave out (or zero) every element with `in_service` False. Do not write a PyPSA `Line` or
  `Transformer` with `active=False`: PyPSA 1.1.2's `optimize` keeps an inactive branch in its
  KVL cycles but drops its flow variable, and the LOPF turns infeasible
  (`test_pypsa_series_caps.test_why_an_inactive_line_is_not_written`).
- Remap loads and units off a merged-away bus (GK A2 ruling Q-6d). A merged bus moves the
  elements of the other bus onto it, which breaks the identity map the planning stages key on.
  Since slice 6, `to_loads_table` (run by every planning path before the solve) refuses a load
  or unit on a merged-away bus by name, and `tables_from_network` refuses a unit on a
  different bus. Key loads and units on the element, or map each back to its own bus, so such
  a net plans instead of being refused.
- The app's range check (`pypsa-gui/backend/services/asset_schema/ranges.py`, `INF_OK`)
  accepts an infinite value only where PyPSA's own default is infinite, and a Line's `s_nom`
  is not one. Slice 6 writes a capacitor's `s_nom` as inf (GK A2 Q-6e: no app path reaches
  `to_pypsa` with a capacitor today: the app calls it only for the case39 template, and its
  studies dispatch the fixed case39_res net or a saved network). A network from `to_pypsa`
  with a capacitor that is imported into the app would be flagged, and an edit back to inf
  refused. Before any app path feeds such a net to `to_pypsa`, switch to a named finite
  constant that never binds, or add the capacitor's `s_nom` to `INF_OK`.
- Decide whether these changes may alter case39's export (it has no switch and no dead
  element today, so it should not), and pin cap-free byte identity with a test.
- Prove each case against pandapower `rundcpp` at 1e-9, as slice 6 does.
