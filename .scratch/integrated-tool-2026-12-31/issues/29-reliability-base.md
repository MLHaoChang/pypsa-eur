# Reliability base

Status: ready-for-agent
Blocked by: 03, 07, 08

Package B5 a of `../plan.md`, step 3 of its order. Builder track: **Reliability**. Led by: planning lead. Reviewed by: GK A2 (engine), SP18 (second pass), GridSpine.

## What

In this order, each its own PRs: issues 37, 02 (G3, G4), 04, 30 (points 7 to 9), 34, 49, 47, 51; E4-23 (outages of cables, lines and transformers inside a site, also for sites without must-stay-on loads; GK A2's GO of 31 December for step 1; after #3497, before reliability-network 02, which reuses its sampler); reliability-network 01 to 03; the switch to the new connection and to the original hours. E4-54 (#3344), E4-56 (#3377) and E4-38 (#3368) are on master; E1-42 is there for lines in rings (#3367): check transformers and other lines.

## Done when

The two hours without supply before and after agree with a run by hand; a longer cable changes loading, cost and failures together.

## Takes in

E4-23; issues 37 02 04 30 34 49 47 51

## Functions (30, `../../one-template-2026-12-30/functions.tsv`)

- A26: Set unit size for reliability studies
- B27: Set maintenance windows as availability (generator or link)
- C09: Choose data-centre power architecture and backup candidates
- C33: Edit backup and islanding rules
- C50: Manage reliability goal through assistant goals
- D16: Track where asset health data came from (ledger)
- D24: Define normal and emergency events for dispatch
- D31: Set the reliability goal
- D46: Enter outage data for an asset
- D47: Use assumed outage ranges (good and bad case)
- D48: Define common causes (one event takes out several assets)
- D49: Plan maintenance windows
- D50: Define stress cases (heat, dark calm, profiles)
- D52: Read the reliability verdict and achieved figures
- D53: Quick outage probability screen (capacity outage table)
- D55: Simulate random outages over the year (Monte Carlo)
- D62: Mark a site load as critical from outage results
- D63: Failure-mode table: what fails, how often, yearly cost
- D66: Show single points of failure and availability summary
- F41: Run the island study: islanding, frequency, faults, ride-through
- F42: Feed island findings back as dispatch limits
- F45: Include island limits in the least-cost optimisation
- N05: Draw a line or cable route; use the drawn length for impedance, cost and failures
- N09: Room on the grid import for the loss of one unit
- N11: "Not decided" with its range, and how far the draws went
- N17: A reliability loop that cannot start: feeders alone take more hours than the goal; which feeders, how many hours, what helps
- N18: Progress of the outage draws with the time left; Abort also during the draws
- N19: Result names what the study left out or refused: a load that nothing connects, a supply behind a shut connection, loads apart ("not decided")
- N22: Rare outages: "several units at once" in the list, and the range where few years were short
- N23: Result says when the storage level does not settle or a repair time is too long for the simulation, and names the unit

## Small fault to take along (from Shapes 04, 31 December 2026)

- [ ] `services/adequacy/activity.period_capacities` lists no Store built in vintages: it renames `e_nom_opt` to `p_nom_opt`, and `vintage_breakdown` then looks for `e_nom_opt`. No figure is wrong today: its four callers on master 01dbd662 (`harness/outcomes.py`, `routers/io.py`, `study_chain/load_record.py`, `rbd.py`) ask for no Stores. Leave a Store's column names as they are. Test: a Store of 10 MWh with a vintage of 20 MWh from 2030 reads 10 and 30.
