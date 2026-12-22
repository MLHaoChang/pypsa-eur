<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-03 — Harmonic sources entered on loads and generators are dropped, and the check passes

Status: needs-triage
Rank: A
Area: E6

## What is wrong

`harmonic_units` reads Links only. Loads and Generators have the same harmonic source and spectrum fields, and the PowerFactory import fills them on loads. A source entered there is left out with no message, and if any Link has a source the rows still read "pass".

## Reproduction

`repro/e6/e6_01_03_card.py` (run from `pypsa-gui/backend` with `PYTHONPATH` = that folder and the repo root).

Data-centre template, 250 MVA at the PoC, plus a 1 MVA linear pump. By hand: h·S/S_sc per order, summation law, demand current 40 MVA. In %.

| Case | Row | Engine | By hand | Limit |
|---|---|---|---|---|
| 40 MVA six-pulse IT load | voltage THD | 0.0 pass | 35.9 | 3 |
| | current TDD | 0.0 pass | 33.8 | 2.5 |
| plus 20 MVA six-pulse generator | voltage THD | 0.0 pass | 43.2 | 3 |
| | current TDD | 0.0 pass | 42.2 | 2.5 |

Second route: `harmonic_units` returns the pump alone.

## Who sees it

Readiness card (two rows), campus harmonic and current screens, resonance scan, filter design, schedule.

## Line at fault

`gridspine/drivers/campus_study.py` 1103-1121 (`harmonic_units`).

## Fix

Read Loads, Generators and StorageUnits too. Until then, name each source left out and read `unknown`.

## Test

The template with a six-pulse IT load must not read pass. It fails today, so it stays out of the suite.
