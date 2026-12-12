<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 79 "Run the solve" is offered before the site has a location

Status: done
Review: UX
Blocked by: none
Size: S
Type: task
Source: UX (46) on #2635 (te 55), non-blocking.

## What

In Expert, the results' not-run "Run the solve" (`pypsa-gui/frontend/src/pages/results/NotSolved.tsx`) and the Summary's dispatch link (`SummaryTab.tsx`) stay clickable on a project with no site location. The user learns why only from the solve queue's 422 toast.

## Acceptance

- On an unlocated project both controls are disabled and show the reason in the shared `site_location.MESSAGE` words, with a link to the site's Latitude/Longitude drawer, as Guided readiness does (#1257).
- The te 55 journey step in `pypsa-gui/frontend/scripts/template-journeys.mjs` ("Results > Operation: Run the solve without a location ...") changes from "click, then toast" to "disabled, with the reason and the drawer link".

## Comments

- te 62 (2026-12-12): done in this package: see issue 62 (NotSolved and Summary "Run the solve" disabled with the location message and a coordinates link; journey step updated).
