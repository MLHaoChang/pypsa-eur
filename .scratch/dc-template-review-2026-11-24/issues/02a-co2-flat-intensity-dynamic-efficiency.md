<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02a The flat CO₂ intensity divides by the static efficiency

Status: done
Model: claude-sonnet-5-5
Review: GK A
Blocked by: none
Size: S
Source: GK A (37) on #1987 @bf7783c3, a follow-up that did not block the OK.
Severity: minor

## Problem

`services/co2_override.flat_t_per_mwh` is the one NaN fallback for a generator's CO₂ per MWh out, shared by the Emissions view and the CO₂ limit goal's cap row. It divides the carrier's intensity by the generator's static `efficiency`. PyPSA's own `primary_energy` row, and the cap's fallback before #1987, use the time-varying `efficiency` (`generators_t.efficiency`) where one is set.

## User-visible impact

For a genset whose efficiency varies over time, the Emissions figure and the cap row's fallback count its CO₂ at the static efficiency, so they can differ from what the LP constrains.

## Acceptance criteria

- [x] `flat_t_per_mwh` (or its callers) uses the dynamic efficiency per snapshot when one is set, for both readers (Emissions and the cap row).
- [x] Test: a genset whose efficiency varies over time; Emissions' tonnes equal the cap row's left-hand side at the solution.

## Likely files

`services/co2_override.py`, `services/results/emissions.py`, `services/solver/co2_cap.py`, `tests/test_dc_co2_cap.py`.

## Comments

- 2026-12-02 (AA 23 PR): fixed with AA 23. `co2_override.intensity_series` is the one per-snapshot rule (override, else carrier fuel figure over efficiency(t), else flat); Emissions, Compare, solve diagnostics, asset results and `co2_cap.target_coefficients` all read it. Test: `test_dc_co2_cap.py::test_a_binding_cap_on_a_time_varying_efficiency_counts_what_the_lp_enforced`.
