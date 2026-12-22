<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-04 — At a low PUE the critical bus is smaller than the IT load

Status: needs-triage
Rank: A
Area: E6

## What is wrong

Without the cooling plant, the load on the critical bus is `critical_share` × facility load. The share is fixed at 0.75 and does not follow the PUE. The IT load with its 3 % losses is (1 + loss)/PUE of the facility load at design, so below a PUE of about 1.37 part of the IT load sits on the bus without backup. No warning is shown.

Known before: the bus is not the IT load. New: it falls below it, at the default PUE too.

## Reproduction

`repro/e6/e6_04_05_load.py` (run from `pypsa-gui/backend` with `PYTHONPATH` = that folder and the repo root).

Default template, IT drawn 33.42 MW at peak, 34.42 MW with losses.

| Design PUE | Critical bus peak, MW | IT with losses, MW | Lowest hourly ratio |
|---|---|---|---|
| 1.3 (default) | 34.49 | 34.42 | 0.975 |
| 1.2 | 31.99 | 34.42 | 0.900 |
| 1.1 | 29.48 | 34.42 | 0.825 |

The hourly facility load itself is right (difference 1.4e-14 MW). Second route: with the cooling plant on, the engine puts IT × 1.03 on the same bus.

## Who sees it

Critical load, and what is sized from it: UPS, batteries, backup, reliability.

## Line at fault

`pypsa-gui/backend/project_templates/eh_templates.py` 1224-1225.

## Fix

Derive the critical load from IT × (1 + loss) plus a stated share of cooling; or refuse a share below (1 + loss)/PUE.

## Test

At PUE 1.1 the critical bus must carry at least IT × 1.03 in every hour. It fails today, so it stays out of the suite.
