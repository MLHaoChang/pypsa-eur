<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Catalogue follow-ups from exp-cat 03b

Status: done
Model: claude-sonnet-5-5
Review: UX
Blocked by: none
Size: M
Type: task
Source: UX 37's review of #2197 (exp-cat 03b), from the 03b builder's hand-off

## What is left

1. `short_help_of` (backend `services/asset_schema/catalogue.py`) cuts sentences at "e.g." (8 entries: max energy, running cost, inflow, harmonic spectrum, R/X min/max, forced-outage rate, line cost). Now also visible in Guided. UX 37's pick for a quick fix.
2. The Guided drawer nests three headers (drawer breadcrumb, then the "● GENERATOR ×" panel head with View results and Connected to, then the asset card), with three close buttons and the Expert-only "Showing for" lens. A Guided drawer should show the card only.
3. A flow item's "Open in Expert" (no ">") sits beside "Open here >"; align it with "Also in Expert >".
4. Readiness wording: "Short-circuit ratio at the PoC" and the source note's "fault level" are backend text.
5. Landing in Expert from the drawer opens the edit form but does not focus Overnight cost (parts table).

## Other gaps named in the #2197 PR body

- `openParameter` does not reveal committable until its Advanced fold opens (pre-existing from 03a).
- The Guided side of readiness "needs" (`panelPlan` `lensNeeds`).
- The collapsed read-out still shows raw enum options.
- "Must-run" (Time Series) vs "Minimum output" (catalogue).
- About 38 `uiCopyGuard.allow.json` rows remain for te 53.

## Done

Items 1-5 are fixed, each with a test. Item 4's "at the PoC" is now "at the connection point" on the SCR row (C#10's sweep drops that row). The source note's "fault level" stays: it is the grid term the user enters.
Item 2: the drawer's panel head, View results and the Expert-only "Showing for" lens are hidden; the in-card "Connected to" sections stay.

Not done, left open (the "Other gaps" list, each its own change): `openParameter` revealing committable under the Advanced fold; the Guided side of readiness "needs" (`lensNeeds`); raw enum options in the collapsed read-out; "Must-run" vs "Minimum output"; the `uiCopyGuard.allow.json` rows (te 53).
