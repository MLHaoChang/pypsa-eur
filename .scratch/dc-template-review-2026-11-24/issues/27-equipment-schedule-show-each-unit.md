<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 27 The equipment schedule has no per-unit view of folded deployment units

Status: needs-triage
Review: UX
Size: S
Source: UX (49), from the DC 14 S3/S4 plan reviews

## What

With a campus layout (DC 14 S3), Results › Equipment schedule folds identical DU transformers and feeders into one row ("DU01–DU08 compute transformers · 2 per unit"). The per-unit rows exist only at service level (`expand`); S4 adds no toggle (UX Q3).

## Acceptance

- A "Show each unit" toggle on the schedule tab lists each unit's rows; the xlsx download follows the same choice or says which view it holds.
- Guided and Expert shots, folded and expanded.
