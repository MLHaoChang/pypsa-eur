<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 28 A line's source note clips in its one-line input

Status: needs-triage
Review: UX
Size: S
Source: UX (49), seen in DC COH 19b (2)'s shots (.scratch/dc-template-coherence-2026-12-10/19b/shots/)

## What

In `pages/results/investment/BusinessCaseLines.tsx` the Source note is a one-line input, so a long preset note (e.g. the IT hardware note) is cut at the input edge ("…to replace it at e"). Rule (ar): a note is never truncated.

## Acceptance

- The source note wraps (e.g. an auto-growing textarea) so the full note shows.
- Shot of the open IT hardware line.
