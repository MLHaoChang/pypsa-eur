<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Control strategy goes stale after a grid-code PUT (G4-3)

Status: needs-triage; partly done (#2477, #2479), checked 2026-12-30; left: The strategy now reads out of date after a grid-code change, but no test proves it end to end.
Review: GK A
Size: S
Source: DC 12b, GK G4-3
Confidentiality: SAGC-1. Generic engineering only.

## What

After the grid code changes (PUT), the stored control strategy is not marked stale. Now assertable, since #2477 and #2497 are merged.

## Where

Grid-code route and `control_strategy.py` staleness check.

## Why it matters

A strategy computed for one grid code is shown as current under another.

Done when a test PUTs a grid code and asserts the strategy reads stale.
