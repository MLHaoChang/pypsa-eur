<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 17 Other Results panels still show raw solver output names

Status: done
Type: task
Model: claude-sonnet-5-5
Review: UX + GK B
Blocked by: none
Size: S
Source: follow-up note of [06](06-output-names-not-in-model-names.md); GK B ask.

## What

EC 06 added scope `Output` to the generated model names and put `CompareView` and `SiteOverlay` under the copy guard (`OUTPUT_SURFACES`). The Results panels BranchLoading, Curtailment, Dispatch, Economics, ReserveMarginPanel, StorageCycling and the TimeSeriesManager page still showed `p_nom_opt` / `s_nom_opt` in tooltips and hints. Also: a catalogue scope named `Output` would be silently overwritten by the generator.

## Acceptance

- Those files are in `OUTPUT_SURFACES` and the copy guard passes: no raw output name in user-facing text.
- `catalogue.model_names()` refuses a catalogue entry whose scope is `Output` (test).

## Comments

**2026-12-10** Done: eight strings reworded to "optimised capacity" / "optimised rating"; seven files added to `OUTPUT_SURFACES`; `model_names()` raises on a reserved scope. Text in code comments is not user-facing and is unchanged.
