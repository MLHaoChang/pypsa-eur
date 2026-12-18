<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 20 Move the cooling plant's results tiles to a Results tab

Status: needs-triage
Model: claude-opus-5-5
Review: UX
Blocked by: GR 07 and GR 08 (the Results tabs they set up)
Size: S
Source: DC 13 S2b (issue 13), the cooling plant UI
Severity: minor

## Problem

DC 13 S2b shows the cooling plant's results (Annual PUE, Water use (WUE) · L/kWh, Water · m³ and the
hourly PUE chart) under the plant's inputs in section 5, Assets & sizing
(`pypsa-gui/frontend/src/pages/hubDesign/cards/DcCoolingPlant.tsx`, `DcCoolingPlantResults`), because
the Results tabs that would hold them are not built yet. Inputs and results then share one block.

## Acceptance criteria

- [ ] Once GR 07 and GR 08 land, the tiles and the hourly PUE chart move to the Results tab they name,
      with the same words, formats, out-of-date band and before-solve line.
- [ ] Section 5 keeps a one-line pointer to them, or nothing, as UX rules.
- [ ] The tests in `DcCoolingPlant.test.tsx` that pin the before-solve and out-of-date states move with them.
