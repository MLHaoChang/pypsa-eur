<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Heading and radius residuals after the cohesion slice

Status: ready-for-agent
Gated: UX
Type: implementation (frontend, no colour)
Owner decisions: UI-COHESION-1, DENSITY-1 (9–11 px body text stays).
Source: `.scratch/ui-cohesion/shots-b1p2/facts.jsonl` (216 screens, PR #2184 head); follow-up of `01-cohesion-slice.md`.

## What to do

Move the leftover headings onto `BlockTitle` (13 px) and the leftover 10 px and 7 px radii onto `--radius-card` / `--radius-control`. Layout and wording stay.

Headings (h3 at 12 or 12.5 px, h2 at 14 px) in `pypsa-gui/frontend/src`:
- `pages/SolverSettings.tsx:436,665,687,731,758,877,924,972` (12.5 px h3, e.g. "What the Run computes")
- `pages/hubDesign/AssumptionsCard.tsx:110`, `pages/hubDesign/ChaptersSection.tsx:120`, `pages/hubDesign/cards/SiteThumbnailCard.tsx:42` (12 px h3)
- `components/ChatMarkdown.tsx:87` (14 px h2; chat prose, leave unless UX asks)
- the "Findings", "Assumptions" (Issues panel), "Scenario tree" and "Capacity mix" headings (12.5 px h2; find with `grep -rn "text-\[12.5px\]"`)

Canvas and map h1 ("Network canvas", "Map") are 16 px against the panel title's 15 px: find the heading in `pages/TopologyCanvas.tsx` / `pages/MapCanvas.tsx`.

Radii (map chrome and chart cards):
- `components/MapLegend.tsx:39`, `components/MapMiniMap.tsx:43`, `components/MapConnectDialog.tsx:92`, `components/charts/chartTheme.tsx:268`, `pages/TopologyCanvas.tsx:1499,1722` (`rounded-[10px]`)
- `components/PageKit.tsx:393` (`rounded-[7px]`)

## Done when

The shot script's `facts.jsonl` shows one h1/h2/h3 size per level and card radii of 4 and 8 px only, across the same 216 screens; the touched components keep their tests.
