<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Reach the TSO contingency list from Guided

Status: done
Review: UX
Blocked by: GC-35 (the row)
Size: S
Type: task
Source: GC-35 UX review, ask 5

## What is left

GC-35 put the TSO contingency list row under Connection limits, which Expert shows. Guided has no field-drawer
target for it: `ConnectionLimits` renders the row when `only` includes `contingency_list`, but no Guided flow item
opens that drawer (compare `background_harmonics`: `App.tsx` field map and `flowNavigation.ts`).

- Add the Guided entry: a read-only summary line on the Site card with Edit › into the drawer, as the background
  harmonics row has.

## Done when

- A Guided user reaches the list upload from the Site card and sees the same report and out-of-date sentence.

## Follow-up

- The background harmonics Site line (`BackgroundHarmonicsSummary`) disables Edit › during a live study without a visible reason; show `LIVE_STUDY_EDIT` as GC-37 does for the contingency line (UX 41, PR #2385).
