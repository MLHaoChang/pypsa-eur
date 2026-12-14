<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 27 The Guided Island requirements card cannot create or fix the island requirements

Status: needs-triage
Review: UX
Size: M
Source: UX (49), from DC COH 11 (rest) plan review

## What

`pages/hubDesign/cards/IslandRequirementsCard.tsx` (section 8) renders nothing for a grid-connected project with no `island_config.json`, shows only Dispatch limits for an off-grid one, edits only the reserve shares and the minimum renewable fraction, and holds no island cuts. So every Guided island refusal on the Cost, reliability and CO₂ front (not saved, saved but not valid, cuts not valid, catch-all) sends the user to the Island block of Grid study in Expert.

## Acceptance

- The Guided card can create the island requirements, fix any field a validation names, and apply or take back cuts, so the front's Guided island lines can point to it.
- The front's Guided lines then name the card, pinned by tests; Guided + Expert shots of the card in each state.
