<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 06 P5: units on offer

Status: needs-info; waits for 01, 02
Size: M
Review: GK A2, finance gatekeeper
Blocked by: 01, 02 (G4), sourced failure data

**Goal:** A list of units per site: size, cost per purchase year, failure data, common-cause group, fade, each with a source the user can change.

**Files:** `services/integrated_design/candidates.py` (new), defaults pack, campus library, `services/adequacy/bop.py`.

## Conditions

1. Costs per purchase year from technology-data v0.14.0, the pack's own source (`../cost-path.md`). A user's cost is never overwritten.
2. 2027 is interpolated and marked. Transformers, cables, switchgear and UPS have no path yet and are marked.
3. One money year for everything (MONEY-YEAR-1). Today the hybrid plant's finance is refused because the library is in 2025 and the plant in 2030 money.
4. Batteries get an investment cost, calculated with interest and lifetime named.
5. Whole units only: five electrolysers of 15 MW are not one of 75.
6. Feeders, transformers and grid connections are units. A cable's failure rate is per km plus two terminations.

## Tests, each with a mutant that fails it

- Every offered unit has a source for each figure that is set.
- The 2030 candidate costs what the 2030 file says.
- A changed cost reaches the ranking.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | generators, batteries, second transformer |
| Data centre, staged | the same, per purchase year |
| Microgrid | diesels, batteries, second hospital feeder |
| Microgrid, staged | the same with solar and wind, per purchase year |
| Hybrid plant | battery, second connection circuit or transformer; cable class missing in the library |
| Hydrogen | wind, solar, battery, fuel cell; add electrolyser, store, second connection |
| Hydrogen, staged | the same, per purchase year |
| Ammonia, staged | wind, solar, battery, electrolyser, store, tank; add second connection |
| Concentrator, staged | solar, battery, stockpile; add generator, second connection, spare mill; transformer class for the connection missing in the library |
