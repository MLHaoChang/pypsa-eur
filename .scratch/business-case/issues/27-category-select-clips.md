<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 27 The business-case Category select clips its option

Status: needs-triage
Review: UX
Size: S
Source: UX (49), seen in DC COH 19b (2)'s shots (.scratch/dc-template-coherence-2026-12-10/19b/shots/)

## What

In `pages/results/investment/BusinessCaseLines.tsx` the Category select is narrower than its longest options, so it shows "Facility (shell and M…".

## Acceptance

- Category options read in full (wider cell, wrap, or a shorter option word), in both modes.
- Shot of the Facility line.
