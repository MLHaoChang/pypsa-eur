<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Results workbook, Energy flow: the "horizon" row adds one year of each period

Status: ready-for-agent
Severity: major
Area: E2E 1, data centre, Guided (2026-12-22)

## What happened

`eh_datacenter_staged` results workbook, Energy flow sheet: Generation 2027 132,011, 2030 257,224, 2035 382,455, horizon 771,690 MWh. The sheet says each value is per modelled year, so the sum is neither annual nor horizon. The Overview sheet of the same file gives Energy served 5,506.5 GWh over the horizon.

## Cause

`tot()` in `_flows`, `services/results_workbook/views_network.py`. "Delivered to destinations" and the residual are built the same way.

## Suggested fix

Weight each period by its years, or leave the horizon cell out on a multi-period run.
