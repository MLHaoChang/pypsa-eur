# Guided step 14: check and calculate

Status: ready-for-agent
Blocked by: 50, 81

Package C3 of `../plan.md`, step 5 of its order. Builder track: **Guided steps 9 to 14**. Led by: page lead. Reviewed by: GK app, SP17 (second pass), Design check.

Build order (files, slices, tests): `../orders/52-guided-step-14-check-and-calculate.md`; rules for all pages: `../page-orders.md`; tests the pages replace: `../tests-replaced.md`.

## What

One check page with each step's values; only missing or wrong inputs block; one Calculate for the whole chain, stop, progress, cause of a failure.

## Done when

The same rule for Calculate in both modes; the count of assumed values is the same everywhere.

## Takes in

#3583's wording, "clear way through"

## Functions (41, `../../one-template-2026-12-30/functions.tsv`)

- A33: Check out-of-range and min-above-max values
- A79: Download a data request list for open assumptions
- B15: Reduce the network to fewer buses (spatial clustering)
- C28: Walk the Guided design page (ten sections, step rail)
- C41: Check readiness for the integrated design
- C45: Feed grid study findings back into sizing (chain feedback loop)
- C63: Check the model against map routes and site boundaries (topology check)
- D01: Choose what the run computes (scope cards)
- D02: Run the optimisation (size and dispatch)
- D03: Stop a running solve
- D05: Watch run status and log
- D06: Estimate how long the run will take
- D07: Queue several projects to solve
- D11: Check inputs before solving (preflight findings)
- D12: Apply a one-click fix to a finding
- D13: See why the last run failed, with links to the cause
- D15: Show which values are assumed, typed or confirmed
- D17: Save or revert calculation settings
- D18: Pick solver and its limits
- D19: Solve whole year, rolling windows, or myopic periods
- D21: Run AC power flow after the optimisation
- D26: Unit commitment solve limits
- D29: Include transmission losses
- D44: Engine settings with no screen at all
- D55: Simulate random outages over the year (Monte Carlo)
- D56: Resize until the outage goal is met, by tightening the energy cap
- D57: Resize until the goal is met, by raising reserve margin
- D61: Run the energy-hub reference design study
- E42: Warn that battery cells fail sooner than sizing assumed
- E49: Run or stop the investment case
- F17: Run the grid study: load flow, transformers, outages, short circuit
- F35: Compare power architectures: AC, MV UPS, 800 VDC, SST
- F36: Run load smoothing with a load-side battery
- F38: Compare design intents with one sizing loop each
- F41: Run the island study: islanding, frequency, faults, ride-through
- F48: Upload EMT results and have them judged
- F56: See the project workflow checklist and next steps
- F57: Accept assumed defaults in the checklist
- H52: Follow and control a multi-stage study run
- N16: Study steps "Load and load-side BESS" and "Reliability (RAM)": done, does not apply with its reason, out of date
- N18: Progress of the outage draws with the time left; Abort also during the draws
