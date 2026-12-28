<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 Later checks choose their hours only among those with a load flow result

Status: done
Size: S
Review: GK GridSpine
Source: read in the code while fixing the grid-code table (`claude/campus-no-solution`), 22 December 2026; not reproduced

## What

The grid-code table and the transformer sizing now say when a case has no load flow solution. Three later steps in `gridspine/drivers/campus_study.py` still leave such an hour out:

- `_vs_period` (voltage stability): the planned load is the largest import among the hours with a result. An hour with more import and no solution is not named. The rated import, where it is entered and larger, covers it.
- `_gc03_hours` (planning criteria and grid strength): the hours of largest import and export are chosen the same way.
- `_filter_balance` (harmonic filter): the hours without a result are counted; whether the page shows the count is not checked.

The hour that finds no solution is often the one with the most load, so the margin can be read at a smaller load than the study has.

The size of the compensation (`size_compensation`) also comes from the hours with a result only. The reactive power row beside it no longer passes, but the size itself does not say so.

## Wanted

Each step names the hours it could not use, and does not pass when one of them has more import (or export) than the hour it chose. The import of such an hour is known from the hourly table (`campus_pcc.csv`).

## Done

22 December 2026, branch `claude/campus-later-checks`:

- Voltage stability probes the import of an hour without a solution when it is the largest.
- The planning screen also screens such an hour when it imports or exports more than the others. It fails when the base case has no solution there.
- The size of the compensation says that it leaves such an hour out, in the equipment schedule too. When no hour has a solution there is no size, instead of 0 Mvar.
- Grid strength does not choose hours by the load flow, so it needed no change. The harmonic filter already counts the hours it leaves out in its note; the page does not show that balance.
