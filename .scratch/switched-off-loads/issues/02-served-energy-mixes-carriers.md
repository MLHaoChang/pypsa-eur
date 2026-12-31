<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02 The hub report's cost per served MWh counts hydrogen and tonnes as electricity

Status: done (#3249); merged 2026-12-24, checked against master 2026-12-30
Size: S
Review: GK A2

`eh_report.served_energy_mwh_from_network` is documented as electrical demand. It adds up the hourly series of every load, whatever its carrier, and leaves out a constant load as soon as one load has a series. Measured on the solved templates (per horizon, before unserved energy is taken off):

| Template | Counted today | Electrical demand |
|---|---|---|
| Hydrogen hub, staged | 1,511,065 | 1,046,785 MWh |
| Ammonia hub, staged | 1,612,462 | 1,046,785 MWh |
| Concentrator, staged | 495,849 (tonnes shipped) | 78,840 MWh |
| Hydrogen hub | 348,928 | 348,928 MWh |

The cost per MWh is too low on the first three.

## What to build

Take the loads from `site_peak.electric_loads`, each with its series or its constant value. Decide with the gatekeeper what a site whose process load is a decision, such as the concentrator, divides its cost by. Before and after of the nine templates.
