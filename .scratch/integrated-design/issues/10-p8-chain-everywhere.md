<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 10 P8: the chain for every template

Status: needs-info; waits for 01, 02, #3059
Size: M
Review: GK app
Blocked by: 01, 02 (G3), #3059

**Goal:** Goal, baseline, upgrade, compliance and result run as one chain on every template.

**Files:** `services/study_chain/*`, `run_profiles.py`.

## Conditions

1. "Validated" needs all four steps done on one design, a reached goal and passed checks, and nothing left out by the run. The three kinds of what is left out: `../spec.md`, Verdict (VALIDATED-1).
   - The eight stages of the study chain are marked by their own studies on the project (chain issue 78), never by the design's run. The design has three steps of its own (`record.DESIGN`: baseline, upgrade, compliance).
2. A stage a site does not have reads "does not apply", with the reason.
3. A result stored by P0 stays readable.

4. **Acceptance cases from the chain check** (same source as issue 08, condition 10), on every template where the row applies: sizes, connection and yearly cost equal between plan and study; first investment equal between plan and investment case; every built unit and the battery's energy equal between plan and campus file; grid equipment's cost equal between grid run and case, also in a copy of the project (E7-05); after one change and all steps again, every figure equals a new project's and no mark stays "out of date" (E7-03).

## Tests, each with a mutant that fails it

- Every template runs the chain, or stops with a named reason.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | works today for the old stages |
| Data centre, staged | works today for the old stages |
| Microgrid | opens |
| Microgrid, staged | opens |
| Hybrid plant | opens |
| Hydrogen | opens |
| Hydrogen, staged | opens |
| Ammonia, staged | opens |
| Concentrator, staged | opens |
