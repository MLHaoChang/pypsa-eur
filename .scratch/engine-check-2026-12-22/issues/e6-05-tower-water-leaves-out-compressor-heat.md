<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-05 — Cooling-tower water leaves out the compressor's heat

Status: needs-triage
Rank: A
Area: E6

## What is wrong

Water use is the factor "per MWh of heat rejected" times the IT heat. A tower also rejects the chiller's electricity (heat out = heat in + work in).

## Reproduction

`repro/e6/e6_04_05_load.py` (run from `pypsa-gui/backend` with `PYTHONPATH` = that folder and the repo root).

Default template, evaporative plant, COP 5.

| Figure | Engine | Right |
|---|---|---|
| Water, m³/a | 527,468 | 572,054 |
| Water cost, EUR/a | 1,054,937 | 1,144,108 |
| Water use, L/kWh IT | 1.854 | 2.011 |

The right value is 8.5 % higher here, and up to 1/COP (20 %) higher at a hot site with no free cooling. Second route: using IT heat alone reproduces the engine's 527,468 exactly.

## Who sees it

Cooling-plant results: water, water cost, WUE.

## Line at fault

`pypsa-gui/backend/services/dc_cooling_plant.py` 617 (`flows`), and the water cost where the plant is applied.

## Fix

Add the compressor electricity to `heat_rejected`. If the factor is meant per MWh of IT heat, rename it instead.

## Test

Water = factor × (IT heat + chiller electricity). It fails today, so it stays out of the suite.
