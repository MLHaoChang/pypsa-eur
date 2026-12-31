# Search: goal, prices and least cost for every site

Status: ready-for-agent
Blocked by: 29, 25

Package B5 b of `../plan.md`, step 4 of its order. Builder track: **Search**. Led by: planning lead. Reviewed by: GK A2 (engine), SP18 (second pass), GridSpine for the campus.

## What

In this order: issues 39, 29 (money year, before the prices the search ranks by), 05, 06, 38, 44; lifetime cost as an option. Stop rule as in the plan. The first PR of issue 39 needs neither B1 nor the rest of B5 a and starts before them (it opens the staged sites). "Validated" stays unreachable until task 81.

## Done when

Every template: goal, search and the best passing design in one run.

## Takes in

issues 39 29 05 06 38 44

## Functions (17, `../../one-template-2026-12-30/functions.tsv`)

- C37: Improve the design after results
- C41: Check readiness for the integrated design
- C43: Read integrated design results, curve and tables
- C45: Feed grid study findings back into sizing (chain feedback loop)
- C49: See per-stage goal status list
- D22: Secure the design against line/transformer outages (N-1 SCLOPF)
- D30: Set the value of lost load (price of unserved energy)
- D43: Firm power rule: survive loss of k largest units (no screen)
- D56: Resize until the outage goal is met, by tightening the energy cap
- D57: Resize until the goal is met, by raising reserve margin
- D58: Cost against reliability curve (frontier)
- F05: Choose the grid code for the project
- F17: Run the grid study: load flow, transformers, outages, short circuit
- F18: Jointly optimise electrical assets with the dispatch (MILP)
- F19: See the grid readiness scorecard
- G08: Guided results card: verdict, sized design table, headlines, four tiles
- G36: Reference design verdict, redundancy, levers, backup plan view
