<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GRID-04 nits: the EU note says "SAGC/TRGC"; the "missing" note names the stored id

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: GK A
Size: S
Source: GK G4-2 on #2497
Confidentiality: SAGC-1. Generic engineering only.

## What

- The EU grid-code note says "SAGC/TRGC"; reword it to the code's plain name.
- The "missing" note prints the stored code id; say the code is not set instead.

## Where

`pypsa-gui/backend/services/grid_compliance/` and `GridCodeSelect.tsx`.

## Why it matters

Internal ids in user text.
