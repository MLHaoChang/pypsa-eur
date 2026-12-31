# Grid study on an off-grid island shows data-centre UPS intents and a 25-item TSO compliance chain

Status: needs-triage (TRGC half done: #2479, #2491, #2497; rechecked 2026-12-22: the UPS-intent half is still there); partly done (#2479, #2491, #2497), checked 2026-12-30; left: The grid-code section is now hidden where not in force, but data-centre UPS comparisons still show on an island project.
Severity: major
Area: microgrid (e2e walkthrough 2026-12-09)

## What I saw

Expert > Grid study on `eh_microgrid`. Below the Island card the page lists 'Compare intents A. Replace diesel ... E. MV UPS (series)', 'The project has no DC load envelope', 'No point of connection with a short-circuit power is set', and 'Grid compliance (TRGC) 0 of 25 accepted' with PSS/E / PSCAD deliverables.

## Why it matters

An island with no grid connection is asked for grid-code deliverables and data-centre inputs it cannot have; the island checks the user came for are mixed in.

## Suggested fix

Hide the UPS-intent and TRGC blocks when the site type is Off grid, or collapse them with a one-line 'not used for an island'. For Grid studies; may be part of the DC12 control design.
