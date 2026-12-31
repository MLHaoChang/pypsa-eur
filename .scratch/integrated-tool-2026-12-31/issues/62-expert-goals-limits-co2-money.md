# Expert: goals, limits, CO2, money

Status: ready-for-agent
Blocked by: 60, 51

Package C5 of `../plan.md`, step 5 of its order. Builder track: **Expert**. Led by: page lead. Reviewed by: GK app, SP17 (second pass), Design check, Finance.

Build order (files, slices, tests): `../orders/62-expert-goals-limits-co2-money.md`; rules for all pages: `../page-orders.md`; tests the pages replace: `../tests-replaced.md`.

## What

The Expert side of steps 9 and 11 to 13.

## Done when

As above.

## Functions (54, `../../one-template-2026-12-30/functions.tsv`)

- A17: Set network-wide limits (global constraints)
- A75: Set inflation rate, or take it out of yearly costs
- B13: Cap capital spending per investment year
- C40: State design goal: what to minimise and targets
- C48: Set the study basis: criteria and boundary
- C50: Manage reliability goal through assistant goals
- D22: Secure the design against line/transformer outages (N-1 SCLOPF)
- D23: Cover the loss of a unit in the optimisation (SCUC)
- D25: Hold operating reserve as share of load, solar, wind
- D30: Set the value of lost load (price of unserved energy)
- D31: Set the reliability goal
- D32: Choose site type (strong grid, weak, off-grid)
- D33: Set a zone-by-zone cap multiple for unserved energy
- D34: Require a planning reserve margin
- D35: Set yearly CO2 limit
- D36: Set carbon-free energy target
- D37: Set minimum renewable share and island limits
- D39: Add your own system-wide limits
- D40: Limit fuel use per carrier per period
- D43: Firm power rule: survive loss of k largest units (no screen)
- D73: Show reserve product commitments
- E27: Set the discount rate the optimisation uses
- E28: Set the default asset lifetime
- E29: Set a CO2 price (one value or per period)
- E30: Let the CO2 price pay for captured or removed CO2
- E31: Set CO2 price by year and grid CO2 intensity (commercial)
- E33: Set project money basis and timeline
- E34: Set commissioning dates, capex phasing, contingency and replacements
- E35: Set price escalation and asset degradation
- E36: Set debt financing tranches
- E37: Choose tax rules and depreciation
- E38: Add subsidies and tax credits
- E39: Set cost of capital and terminal value
- E43: Name the parties: participants, asset owners, payees, hub members
- E44: Split each value stream between participants
- E57: Edit business case revenue and cost lines
- E58: Derate business case volumes per operating year
- F02: Draft the campus electrical file from the solved project
- F06: Set agreement power factor and who owns PCC switchgear and taps
- F07: Enter connection limits: ramp, oscillation, fault level
- F09: Upload measured background harmonics at the connection
- F10: Upload the grid operator contingency list
- F13: Upload or delete a grid code PDF
- F14: Extract grid code limits from the PDF with AI
- F15: Write or edit a draft grid code
- F16: Confirm limits and publish, review or delete a grid code
- F39: Set island study scenarios and requirements
- F40: Apply a control preset to an island unit
- F42: Feed island findings back as dispatch limits
- F43: Recommend and apply grid-forming inverter settings
- F44: Screen and apply a grid-connected control strategy
- F45: Include island limits in the least-cost optimisation
- H15: Backup autonomy hours
- N09: Room on the grid import for the loss of one unit
