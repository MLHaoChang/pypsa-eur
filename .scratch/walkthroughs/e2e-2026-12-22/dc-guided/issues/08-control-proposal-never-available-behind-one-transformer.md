<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Grid-connected control can never be proposed on the data-centre template

Status: needs-triage
Severity: major
Area: E2E 1, data centre, Guided (2026-12-22)

## What happened

After grid checks, staged template: Guided Results > Control says "Not yet available: the grid-strength study gave no fault level at bus IT_BUS, so their control cannot be proposed." The route answers `incomplete`, missing IT_BUS. The strength study did judge IT_BUS: intact fault level 144.4 MVA, SCR 3.61. What is missing is the N-1 worst case, because the single site transformer (or the grid connection) islands the bus. The template always has one site transformer, so no run can clear it. The single-period template was not read before its results went stale.

## Cause

`_strength` in `services/control_strategy.py` needs a finite worst-case level and has none where every outage of the bus is an islanding one.

## Suggested fix

Engine decision (GK A): use the weakest state in which the bus stays connected (here the intact one, said so), or keep the refusal and state the true reason (one connection path; add a second or see the island study). The sentence is wrong either way, and says "their" for one bus.
