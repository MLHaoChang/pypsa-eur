<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 P0: first slice, data centre

Status: ready-for-agent; in work, GO WITH CONDITIONS
Size: M, three PRs
Review: PR 1: GK A2, GK app, second pass. PR 2: also Security, GK GridSpine. PR 3: UX
Blocked by: PR 2: #3059. PR 3: PR 2 and UX

**Goal:** One page shows goal, baseline, cheapest upgrade, grid checks and verdict for one design of the data centre, from existing engines.

**Files:** `services/integrated_design/contracts.py`, `store.py`, `flow.py` (new); PR 1 also `study_chain/record.py`, `basis.py`; no file that #3059 changes; PR 3: `frontend/src/pages/results/integrated/` (new).

## Conditions

1. Records: R1 to R12 in `../p0-contracts-review.md`.
2. Engine: GK A2's D1 to D13. App: GK app's points 1 to 6. Both in `p0-plan.md` on the package's branch.
3. Order: contracts, records, store, readers; then flow, job, routes; then the page.
4. Every offered set is simulated. Offered: generators, batteries, a second site transformer (price assumed).
5. Draws: the transformer's share is taken at its exact value, so "20 times the draws" is withdrawn. Looks of 20,000 draws, at most five by default, fixed beforehand and sharing the 5 %. On the data centre 100,000 draws decide every set (`../spec.md`), 45 s for 12 sets on one core. A set still open then is "not decided". GK A2 has to accept the method (control variate) and the test that shows it unbiased.
6. The island rule limits the search; the cheapest set without it is shown.
7. Always "Not validated": no load flow of the outage states.
8. Both transformers use the same sourced row for units above 10 MVA (OUTAGE-DATA-2).

## Tests, each with a mutant that fails it

- The search equals brute force.
- At most 5 % of 300 seeds decide wrongly on a small fleet with a known answer.
- Changing any input marks the result out of date, failure rate and repair time included.
- A project with only a design run looks to the eight study stages as if nothing were stored.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | **works end to end** |
| Data centre, staged | refused by name; 15 |
| Microgrid | Records hold an example; 17 |
| Microgrid, staged | Records hold an example; run later, see 17 to 21 |
| Hybrid plant | Records hold an example; run later, see 17 to 21 |
| Hydrogen | Records hold an example; run later, see 17 to 21 |
| Hydrogen, staged | Records hold an example; run later, see 17 to 21 |
| Ammonia, staged | Records hold an example; run later, see 17 to 21 |
| Concentrator, staged | Records hold an example; run later, see 17 to 21 |
