<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 24 The island card mixes "(assumed)" brackets with Assumed chips

Status: needs-triage
Review: UX
Size: S
Source: UX (49) follow-up from the review of #2704 (DC COH 10)

## What

In `pages/hubDesign/cards/IslandRequirementsCard.tsx`, #2704 shows the "Also set" sources as the Assumed chip, but the card's older lines (Dispatch limits: "Operating reserve: off (assumed)"; Backup requirements: "… generators N+1 (assumed)") still append "(assumed)" in brackets. Rule (bk): Assumed is the chip, with words from ISLAND_SOURCE_WORDS.

## Acceptance

- Every source on the card shows as the chip (Assumed) or its ISLAND_SOURCE_WORDS word, with no bracketed source.
- Test and a Guided + Expert shot of the card.
