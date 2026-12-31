<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The LP's CO2 price divides by the static efficiency

Status: done (#3181); merged 2026-12-24, checked against master 2026-12-30
Review: GK A
Blocked by: none
Size: S
Type: task
Found by: AA 23 (GK B plan condition 2), 2026-12-02.

## Problem

`services/solver/assumptions.py` adds the CO2 price to each emitting generator's marginal cost as price × carrier `co2_emissions` / static `efficiency` (× slope for a curve genset), and fills an override generator's empty snapshots with the same static figure (`_ovr_fallback`). Since AA 23 every CO2 reader and the CO2 limit goal's cap row count a time-varying efficiency (`generators_t.efficiency`) per snapshot (`co2_override.intensity_series`). So for such a generator the priced tonnes in the objective differ from the tonnes the Emissions view reports and the cap row constrains.

## Scope

Price each snapshot at `intensity_series` (falling back to the flat figure), and add a test: a generator with efficiency [0.5, 0.25] under a CO2 price has the surcharge price × fuel / efficiency(t) at each snapshot, and the reported CO2 cost equals price × `compute_emissions` tonnes.
