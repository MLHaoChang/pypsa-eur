<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# DC 12b risks: 56 of 211 control_strategy.py mutants never run; settings_known_gaps.txt at its ceiling

Status: needs-triage
Review: GK A
Size: S
Source: DC 12b backlog (coordinator)
Confidentiality: SAGC-1. Generic engineering only.

## What

Two risks left by DC 12b:
- 56 of the 211 mutants of `control_strategy.py` never ran, so its tests are unproven over that part.
- `settings_known_gaps.txt` is at its ceiling: the next gap fails the check.

## Where

`control_strategy.py` (mutation run); `settings_known_gaps.txt`.

## Why it matters

Run the 56 remaining mutants and add tests for survivors. Prune a known gap before adding one.
