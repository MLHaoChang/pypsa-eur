<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 37 The Guided grid-checks tile cuts off "not checked"

Status: done
Size: S
Review: UX
Source: seen in the shots of issue 02, 2026-12-22; UX (66) asked for a PR of its own
Evidence: `../shots-37/tile-before.small.png`

## What

On the Guided results page, the Grid plan tile shows "4 of 4 checks pass · 2 without a limit · 1 not checked" on one line. The line runs out of the KPI card, so "1 not checked" is cut off: the part the user needs in order not to read "4 of 4" as everything checked.

## Fix and acceptance

- [x] The counts are readable inside the KPI card at the tile's width, in light and dark
- [x] Other KPI cards look as before

## Files

`pypsa-gui/frontend/src/pages/hubDesign/chapters.ts` (`gridPlan`, the `unit` text) and the `Kpi` component that `ChaptersSection.tsx` renders.

## Comments

Built, 2026-12-22: the figure keeps "checks pass", and "2 without a limit · 1 not checked" is the card's muted line under it (`caveat` of `Kpi`), which wraps. `Kpi` itself is not changed. Shots: `../shots-37/`.
