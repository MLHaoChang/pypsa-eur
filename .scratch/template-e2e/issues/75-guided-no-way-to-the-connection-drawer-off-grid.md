<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 75 — Guided has no button to the Connection limits drawer on an off-grid site

Status: needs-triage
Review: UX
Blocked by: none
Size: S
Source: te 51 (UX 42 on #2414)
Severity: unreachable control
Area: UI (Guided Site card, `hub-site-connection-limit-edit`)

## What

On the island microgrid (site type off_grid), section 3 "Connection & grid" in Guided renders no `hub-site-connection-limit-edit` button, so the Connection limits drawer (its off-grid note "Grid connection: none, the site runs off the grid." and the tie's rating field) can't be reached from Guided. te 51's screenshot opened it through `flowNavigation.openConnectionLimitEditor()`.

## Expected

Guided offers a way to the drawer wherever the network has a grid import link, off-grid sites included, or the workflow design says why it doesn't.
