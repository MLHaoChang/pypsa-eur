# All results: reliability and failures

Status: ready-for-agent
Blocked by: 53

Package C4 of `../plan.md`, step 5 of its order. Builder track: **Results**. Led by: page lead. Reviewed by: GK app, SP17 (second pass), Design check, GK A2.

Build order (files, slices, tests): `../orders/55-all-results-reliability-and-failures.md`; rules for all pages: `../page-orders.md`; tests the pages replace: `../tests-replaced.md`.

## What

Outages, failure modes, single points of failure, ranges and "not decided".

## Done when

Figures and ranges equal the engine's.

## Functions (20, `../../one-template-2026-12-30/functions.tsv`)

- C61: Compare candidate equipment mixes (availability, CO2, hourly CFE)
- D51: Get template facts for the energy hub project
- D53: Quick outage probability screen (capacity outage table)
- D54: Read the reserve margin result
- D58: Cost against reliability curve (frontier)
- D63: Failure-mode table: what fails, how often, yearly cost
- D64: Test each link outage and stress case (sweep)
- D66: Show single points of failure and availability summary
- D67: Show reliability block diagram table
- D68: Show unserved energy in the solve (lost load)
- D69: Show loss-of-unit coverage results (SCUC)
- D70: Show emergency event results
- D71: Show firm power results
- D72: Show gap between planned and operational run
- D74: Show operating reserve results
- N17: A reliability loop that cannot start: feeders alone take more hours than the goal; which feeders, how many hours, what helps
- N19: Result names what the study left out or refused: a load that nothing connects, a supply behind a shut connection, loads apart ("not decided")
- N20: Result says when a plan with all sizes fixed runs without its reserves for running without the grid; the island check is then no pass
- N22: Rare outages: "several units at once" in the list, and the range where few years were short
- N23: Result says when the storage level does not settle or a repair time is too long for the simulation, and names the unit
