<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Harmonic emission screen follow-ups from gc 29 slice B

Status: in-progress (items 1-2 in the PR; item 3 awaits an owner decision)
Model: claude-sonnet-5-5
Review: UX + GK A
Blocked by: none
Size: S
Type: task
Source: gc 29 (#2142) (filed 2026-11-28 from the coordinator's follow-up lists)

## What is left

- `CampusHarmonicScanSection` renders raw scan error text (UX 34).
- `basisText` double-dots a label that already ends in a full stop.
- The route-parity binary-transfer fragment is accurate only for PUT (GK A2). The parity checker needs an owner decision for a better reason string.

## Comments
