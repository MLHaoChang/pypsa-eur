<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 31 The Start year placeholder reads "COD"

Status: needs-triage
Review: UX
Size: S
Source: UX (49), seen in DC COH 19b (2)'s shots (.scratch/dc-template-coherence-2026-12-10/19b/shots/)

## What

In `pages/results/investment/BusinessCaseLines.tsx`:652 a line's Start year input shows the placeholder "COD" when no horizon is known. "COD" is jargon (DC COH 19b replaced "COD phase" with "build phase" in preset notes).

## Acceptance

- The placeholder is a plain word (e.g. "first year") or the input states where the year comes from.
- Test of the placeholder.
