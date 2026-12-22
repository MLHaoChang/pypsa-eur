<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6 — Site engines

Checked at origin/master, 2026-12-22. Report only; nothing in the product was changed.

## Inventory

| Figure | Unit | Formula | File:line | Recomputed how | Result |
|---|---|---|---|---|---|
| Reactive range row | Mvar | Σ P·tan(acos pf) ≥ 0.48·P | `pypsa-gui/backend/services/adequacy/grid_readiness.py:2250` | hand, clause text | WRONG E6-01 |
| Compliance: reactive, voltage, transformer | - | worst solved hour | `gridspine/static/campus_compliance.py:302` | demo run, extreme load | WRONG E6-07 |
| Harmonic voltage, per order and THD | % | h·S_h/S_sc, summation law | `gridspine/static/harmonics.py` | hand | formula right; sources WRONG E6-03 |
| Current distortion (TDD), no filter | % | √ΣI²/I_L | `gridspine/static/current_tdd.py` | hand | formula right; sources WRONG E6-03 |
| Resonance order | - | √(S/(c·Q)) | `gridspine/static/harmonic_scan.py` | hand: 9.53/8.94, 6.74/6.32 | right (9.6/9.0, 6.8/6.3; 0.1 step) |
| Filter TDD at minimum fault level | % | nodal divider | `gridspine/static/harmonic_filter.py:832` | hand nodal solve, 5 sites | right |
| Filter TDD at maximum fault level | % | not computed | `gridspine/static/harmonic_filter.py:832` | hand nodal solve | WRONG E6-02 |
| Filter verdict | - | TDD and resonance | `gridspine/static/harmonic_filter.py:598` | voltage screen, hand | WRONG E6-06 |
| Facility load, hourly | MW | IT·u·PUE(T) | `pypsa-gui/backend/project_templates/eh_templates.py` | hand, 8760 h | right (1.4e-14 MW) |
| Critical bus load | MW | 0.75 × facility | `pypsa-gui/backend/project_templates/eh_templates.py:1224` | hand | WRONG E6-04 |
| Period PUE, cooling plant on | - | (IT + losses + cooling)/IT | `pypsa-gui/backend/services/dc_cooling_plant.py` | hand | right (1.14085) |
| Water, cost, WUE | m³, EUR, L/kWh | factor × heat | `pypsa-gui/backend/services/dc_cooling_plant.py:617` | first law | WRONG E6-05 |
| Flicker Pst with GPU envelope | - | (Σt_f/T)^(1/3.2) | `pypsa-gui/backend/services/adequacy/grid_readiness.py:1184` | hand | formula right; battery credit WRONG E6-08 |
| Grid-code limits: EU, IEEE, NERC | - | table | `gridspine/templates/data/grid_codes.yaml` | compared from knowledge; only DCC Art. 15 fetched | no difference seen |

## Read only, no numbers recomputed

Nothing wrong seen, which is not a check.

- Unbalance, motor start, rapid voltage change
- Switchgear peak and thermal factors, cable voltage drop
- Ramp, oscillation and loss-of-load rows
- Architecture (redundancy) sizing formula

## Smaller points (D), not filed

- The converter-pack harmonic check always uses one fixed profile for its limits, not the project's grid code. The source text says so.
- With the cooling plant on, PUE counts cooling and UPS losses but no lighting or other auxiliaries.

## Not checked

- Equipment schedule: no quantity, rating or price recomputed (formulas read only; bays look doubtful: one per parallel cable run, none for the grid incomer, compensation or filter)
- Readiness overall count
- SSTI / unit interaction factor, sub-synchronous and torsional rows, voltage-stability rows
- Smoothing-battery size and the "after battery" values, beyond the flicker case
- Short-circuit ratio and energization peak, numerically
- Architecture and deployment costs, data-centre layout
- Grid-code texts other than DCC Article 15; the 500 kV voltage exceptions; the SAGC project profile
- Exchange with other areas and stale marking of these results
- The app in a browser: "who sees it" is read from code

## Owner choices

1. Reactive row (E6-01): judge the site's own Q against the band (recommended), or keep the capability test and rename the row.
2. Filter (E6-02, E6-06): design for current and voltage limits at both fault levels (recommended; filters get larger), or keep the design and state what was not judged.
3. Critical load (E6-04): derive it from the IT load (recommended; changes sizes in existing templates), or warn when the share is too low.
