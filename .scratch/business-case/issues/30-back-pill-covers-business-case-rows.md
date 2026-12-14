<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 30 The floating "Back to Results" pill covers business-case rows in Guided

Status: needs-triage
Review: UX
Size: S
Source: UX (49), seen in DC COH 19b (2)'s shots (.scratch/dc-template-coherence-2026-12-10/19b/shots/)

## What

`components/BackToHubResults.tsx` floats over the business-case table in Guided and covers row content (seen on the volume-factor and SG&A rows).

## Acceptance

- The pill never covers content: the panel reserves space for it or it docks outside the scroll area.
- Guided shot of the bottom of the table.
