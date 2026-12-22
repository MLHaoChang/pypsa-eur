<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 34 The Guided grid-checks tile cuts off "not checked"

Status: ready-for-agent
Size: S
Review: UX
Source: seen in the shots of issue 02, 2026-12-22; UX (66) asked for a PR of its own
Evidence: `../shots-02/tile-guided.small.png`

## What

On the Guided results page, the Grid plan tile shows "4 of 4 checks pass · 2 without a limit · 1 not checked" on one line. The line runs out of the KPI card, so "1 not checked" is cut off: the part the user needs in order not to read "4 of 4" as everything checked.

## Fix and acceptance

- [ ] The line wraps inside the KPI card at the tile's width, in light and dark
- [ ] Other KPI cards look as before

## Files

`pypsa-gui/frontend/src/pages/hubDesign/chapters.ts` (`gridPlan`, the `unit` text) and the `Kpi` component that `ChaptersSection.tsx` renders.
