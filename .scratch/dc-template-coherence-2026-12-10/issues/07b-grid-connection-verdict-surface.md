<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# One "Grid connection" verdict surface

Status: ready-for-agent
Blocked by: 07
Type: enhancement
Model: Sonnet. Review: UX.
Size: M
Confidentiality: SAGC-1. Public SAGC (May 2026) and generic engineering only.
Parent: `../README.md` § Overlapping panels; owner decision DC-COH-D3 (a), 2026-12-10.

## Problem

Grid readiness, the PCC grid checks and grid compliance answer one question from three panels and three counts (Guided §3, Expert Issues, Results Summary, Guided §10 grid checks). 07 builds the one count; this issue gives it one surface.

## Acceptance criteria

- [ ] Guided and Expert §3 show one "Grid connection" card: connection type, the limit per period, fault level, grid code, and the one verdict line with the one count and "Open the scorecard ›".
- [ ] The scorecard is the deep view, with the PCC grid checks as its "after the run" rows. Guided §10 and Results Summary show the same count and link to it; no other count remains.
- [ ] Grid compliance (TRGC) is a tab of the scorecard, shown only when the grid code is SAGC; otherwise it is absent, not empty.
- [ ] Links follow the navigation rules: mode-aware opener, request-then-scroll to a row, Back pill naming the origin.
- [ ] One word map for the card and the scorecard, with a parity test.
- [ ] Shots of §3, the scorecard (EU RfG and SAGC), §10 and Summary, Guided and Expert, light and dark.

## Likely files

`frontend/src/pages/hubDesign/cards/SiteCard.tsx`, `frontend/src/components/gridReadiness/`, `frontend/src/pages/IssuesPanel.tsx`, `frontend/src/components/GridComplianceSection.tsx`, `frontend/src/pages/results/SummaryTab.tsx`, `frontend/src/pages/hubDesign/cards/ResultsCard.tsx`.

## Comments

- Status sweep 2026-12-12: Partial: backend count and study-basis links landed (#2565, #2572). Left: single Grid connection card, scorecard link, word-map parity test.
