# 01: Fuel tank size as an input, checked in the island study

Status: ready-for-agent
Blocked by: the "False passes" PR 2a (same files: `solver/island.py`, `grid_readiness.py`, the island report and tables)

Owner decision FUEL-TANK-1 (2026-12-22).

## Problem

A site can ask for `fuel_autonomy_h` (24 h in the shipped data centre and microgrid templates), but the check in `services/solver/island.py` (`_fuel`) only works for gensets that are Links fed from a bus with Stores. The site templates' gensets (`project_templates/eh_site.py`) are Generators, so the check answers "the gensets have no fuel bus" and the requirement is never tested.

## What to build

- A tank size input for gensets modelled as Generators, on the Backup card (Guided) and in Grid study (Expert), next to "Fuel autonomy (h)". Stored with the island config. One unit in storage (MWh of fuel); the field may offer m³ for diesel, showing the conversion used.
- The check: tank (MWh of fuel) x genset efficiency >= critical peak x `fuel_autonomy_h`, the same rule `_fuel` applies to a Store. Reuse it; don't write a second rule. Use the genset's own efficiency; if it has none, use a stated default marked as assumed.
- The "Island ride-through" row passes or fails on it, with a sentence that gives need and have.
- No tank size entered: the fuel reads "Not checked" with the reason and a link to the field. Never a silent pass.
- The shipped templates get a default tank that meets their own requirement, marked "assumed".
- Dispatch, cost and emissions results don't change.

## Settle in the plan (engine gatekeeper)

- Gas gensets on a pipeline have no tank. Proposed: a "Supplied by pipeline" choice, reported as such, not as a tank that passes.
- Several genset groups with different fuels: one tank per fuel.
- Staged projects: the critical peak of each period.
- Projects with a modelled fuel Store keep today's check; the input is hidden there.

## Not in scope

A tank in the energy model (hourly emptying and refilling, sized by the optimiser).

## Reviews

Engine gatekeeper, second pass, UX. Security if a route changes.
