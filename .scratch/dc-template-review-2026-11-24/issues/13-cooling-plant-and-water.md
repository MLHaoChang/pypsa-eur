<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 13 Cooling as a plant (chillers, free cooling, thermal storage, water), not a load share

Status: done (#2511, #2563, #2574, #2599; water cost 13b, edit marker 13c (issue 21), results tab issue 20)
Model: claude-opus-5-5
Review: GK A + UX
Blocked by: none
Size: L
Source: DC template review 2026-11-24 (`../README.md`). Stage 9.
Severity: major

## Problem

Cooling is a load: `cooling = (1 − critical_share) × facility` on the MV bus (`project_templates/eh_templates.py` `_apply_dc_profile`), or a fixed day shape in the default single-year build (`eh_templates.py:179-184`). PUE is the only cooling parameter. So the model cannot:

- shift cooling with chilled-water thermal storage (a cheap flexibility lever against a capped connection);
- trade water for electricity (evaporative vs dry coolers; no WUE, no water carrier or cost);
- use waste heat (`waste_heat_export` is read nowhere, see 05);
- size the chiller plant, whose MVA and motor starts also feed stage 5 (motor-start screen, transformer loading).

## Acceptance criteria

- [ ] An optional cooling block per phase: chiller capacity and COP(T), free-cooling threshold, optional chilled-water storage (MWh_th, losses), cooling type (dry/evaporative with litres per MWh_th); defaults marked assumed.
- [ ] When on, the cooling load comes from IT heat ÷ COP(T) instead of the PUE share, and PUE becomes an output reported per hour and per year next to WUE.
- [ ] Thermal storage dispatch is co-optimised; a test shows it moves cooling energy out of import-capped hours.
- [ ] Guided DC card shows cooling type and storage on/off; Expert edits all fields.

## Likely files

`project_templates/eh_templates.py`, `services/dc_load_profile.py`, `models/flex_archetypes.py`, `frontend/src/pages/hubDesign/cards/DcLoadForm.tsx`.

## Comments

- 2026-12-10, S1 (engine): `CoolingPlantSpec` on `DataCentreLoadSpec.cooling` with per-phase overrides, `services/dc_cooling_plant.py` (network writer, outputs, ledger rows) and `tests/test_dc_cooling_plant.py`. Plan GO from GK A (49) with conditions C13-1..12; UX plan GO for S2 (section 5 block, Guided type + storage, Expert all fields, results tiles and hourly PUE chart). S2 adds the read route and the UI.
- 2026-12-10, UX (43) plan GO for S2, option (a): one "Cooling plant" block in section 5, Assets & sizing, beside DcBackupArchFields (SectionView `id === 'assets'`). Guided shows plant off / dry / evaporative and chilled-water storage off / on, with MWh shown when on. Expert is a superset. Conditions:
  1. Expert home: name the Expert panel and section the block sits in; Guided's "Open in Expert" lands on it.
  2. PUE in section 4: with the plant on, the field keeps the label "PUE at design" and is disabled, with a visible line under it (not a parenthetical in the label): "Set by the cooling plant in Assets & sizing >", linking to the block, with Back to the load.
  3. Words: Guided options "Off / Dry coolers / Evaporative (uses water)", storage "Off / On"; no subscript-style units ("MW (thermal)", "MWh (thermal)", "fan power, MW per MW of cooling", "% per hour"); spell out once "Chiller efficiency (COP)" and "Water use (WUE)"; labels come from the catalogue (fieldWord) with new entries, not inline strings; a blank chiller size reads "Auto-sized", never 0.
  4. Assumed and currency: defaults carry the AssumedChip in both modes; water price uses the project currency via unitPrice, with its unit (€/m³).
  5. Results: tiles "Annual PUE" (2 decimals), "Water use (WUE) · L/kWh" (2 decimals), "Water · m³" (whole, thousands separators). With the plant off or dry, no water or WUE tiles, or a not-modelled line; never a 0 that reads as measured. The hourly PUE chart has a labelled y-axis and a time x-axis and follows the chart theme in dark.
  6. Errors: refusals name the field label, next to the field.
  7. Shots and tests: light and dark .small shots of Guided off, dry, and evaporative with storage; Expert with every field; the section-4 PUE disabled with its link; the results block and chart. Tests pin the disabled PUE plus its reason, the off-state results without water tiles, and the Guided and Expert field sets.
- 2026-12-10, GK A (49) on #2511 @3e23d4e2: the water cost goes with option (a). `outputs()` notes that the base water is not in the objective, opex, LCOE or NPV, and follow-up 13b names GK B. S2 shows no dry-against-evaporative cost until 13b lands. Carried to S2:
  - rollback of a plant-only patch (`update_dc_load` keeps a copy only when the series change);
  - `pq_check:121` and `grid_readiness:444`, which still read `pue_at_design`.
- 2026-12-11, S2b (#2599): the UI. Guided block in section 5 (type, storage), Expert "Cooling plant" section in Campus electrical › Inputs (every field), labels from the new `dc_cooling` catalogue scope, results under the block (tiles, hourly PUE chart, before-solve / withheld / out-of-date states), section-4 PUE read only with its link, and the plant note under the architecture range note. A plant-only edit clears the solve, so the flow reads not run, not stale: follow-up 13c is issue 21. Moving the tiles to a Results tab after GR 07+08 is issue 20.
