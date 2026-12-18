<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-04g: the PSS/E bundle card shows the declared plant and the model set cited

Status: needs-triage
Type: task
Parent: `.scratch/grid-compliance/issues/04e-campus-declares-its-plant.md`
Review: UX
Depends on: GC-04e

## Why

Since GC-04e, `GET /campus-electrical/{name}/psse` returns `plant`, `model_set` and
`model_set_note`. They say which plant the packs model and which frozen model set they
cite, or why none is cited. The frontend (`api/campusElectrical.ts` `PsseBundles`, the
PSS/E card in `CampusElectricalPanel.tsx`) does not show them yet. So the user cannot see
from the app that a refreeze is needed before the packs can cite the data.

## What to build

Show the three fields on the PSS/E bundle card. `model_set_note` links to the Grid
compliance freeze.

## Done when

- The card names the plant and the cited model set, or shows the note, and a vitest
  covers each of the three states (no plant, cited, not cited).
