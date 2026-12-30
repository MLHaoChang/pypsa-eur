<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 40 Commercial terms in the integrated run

Status: done by a test, #3577 on master (30 December); PR 1 and PR 2 withdrawn on 28 December
Size: PR 1 S, PR 2 M
Review: GK finance, GK A2
Blocked by: PR 1: nothing. PR 2: PR 1, before 41

**One run (planning lead, 28 December).** "The integrated run" here is the run users start: #3351, `services/integrated_design/engine.py`. This issue was first written for the sizing in rounds (`/chain-feedback`, `adequacy/sizing_loop_runner.py`), which plans with free sizes and gets no page of its own. Nothing here is built into that loop any more; PR 1 and PR 2 below would only open the loop's own list of settings.

**What is left (S, after #3351):** #3351 solves through the project's own solve, which applies the commercial terms. Read, not run. So a test on every template that the run accepts: the yearly cost of the set without upgrades equals the project's own solve with the same fixed sizes, to 1e-6, once with and once without its contracts and price series. Mutant: the terms are left out. If a template fails it, that is a finding of its own.

**Goal:** The integrated run accepts the commercial terms of every template, with the same cost as the project's own solve.

## Found (master 616a088a, read, not run)

- `sizing_loop_runner.refusals` accepts a short list of settings and refuses every other one. It refuses **the hydrogen hub, its staged form and ammonia** only for two entries: `co2_price` and `reference_purchases`.
- **Both are read only after the solve,** by the finance case and the comparison with buying the product (`results/finance_case.py`, `results/baseline.py`). They do not enter the optimisation. So they belong in `COMMERCIAL_NO_LP_KEYS`.
- `_prepare` already calls `apply_commercial_for_solve`, the same function as the project's solve. For the hybrid plant, its two power purchase contracts and the import and export price series are refused by the list, not by missing code.

## PR 1: the hydrogen hubs and ammonia

1. The two entries join the list of settings without effect on the solve.
2. A test holds the claim, not a comment: with and without each entry, the project's solve gives the same objective and sizes. A later change that brings them into the solve makes it fail.

## PR 2: contracts and prices (hybrid plant)

1. Contracts whose `changes_dispatch` is false: accepted, same test as above.
2. Contracts that change the dispatch, import and export price series: applied per solve. On a reduced year each kept hour keeps its own price; the full-year solve decides.
3. What a reduced year cannot carry stays refused with its reason: yearly volume limits of a contract, a baseload obligation. Then the run uses the full year in every round if the project is small enough; the hybrid plant has 8,760 steps.
4. Terms measured over a month or a year (demand charge, volume steps) stay refused as today.

## Values that must come out

- Every template: round 1 at full hours equals the project's own solve, objective to 1e-6.
- Made-up site: one contract that changes the dispatch, two hours, by hand. Mutant: the contract is ignored.

## Templates (ALL-TEMPLATES-1)

| Template | Expected here |
|---|---|
| Data centre, microgrid, both forms; concentrator | does not apply: accepted already; unchanged |
| Hydrogen | accepted after PR 1 |
| Hydrogen, staged; ammonia, staged | accepted after PR 1, run with 39 |
| Hybrid plant | accepted after PR 2, run with 41 |
