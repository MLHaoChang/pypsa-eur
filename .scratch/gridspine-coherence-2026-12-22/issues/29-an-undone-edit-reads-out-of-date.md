<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 29 Undoing an edit still reads out of date when the asset has others in its class

Status: done (#3151); merged 2026-12-24, checked against master 2026-12-30
Size: S
Review: GK B
Source: found while building issue 01 (2026-12-22)
Evidence: found by the issue 01 build; tests there undo edits on the only asset of its class

## What

The edit route removes and re-adds the row, so an edited asset moves to the end of its table. The frozen input fingerprint includes the row order. Changing an asset's value and changing it back therefore leaves another fingerprint when its class holds more than one asset.

- The app's own "out of date" label already does this.
- Since issue 01, the planning study and the campus study refuse such a project until it is solved again. That may touch condition C9 of issue 01, "No false refusals", which names an edit undone as accepted.

- It is wider than an undone edit: with three loads in the project, sending `dc_load` its unchanged value through the edit route and saving already reads out of date (app gatekeeper, 2026-12-22, on #3081).

## Fix

Keep the row's place in the edit route. No fingerprint recipe changes (chosen by the app gatekeeper over a recipe that ignores row order).

## Acceptance

- [ ] With several assets in the class, edit, undo, save: the solve reads current and both studies accept it (red on master)
- [ ] With three loads, an unchanged value sent through the edit route, then a save: the solve reads current (red on master)
