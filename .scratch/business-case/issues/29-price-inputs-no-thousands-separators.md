<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 29 Price inputs show large numbers without thousands separators

Status: needs-triage
Review: UX
Size: S
Source: UX (49), seen in DC COH 19b (2)'s shots (.scratch/dc-template-coherence-2026-12-10/19b/shots/)

## What

In `pages/results/investment/BusinessCaseLines.tsx` price inputs show "9469000" and "35402" with no grouping, so seven-digit prices are hard to read beside formatted amounts elsewhere.

## Acceptance

- Price inputs group thousands while not focused (and accept the plain number while typing), or a formatted read-out sits beside the input.
- Test of parse and display; shot.
