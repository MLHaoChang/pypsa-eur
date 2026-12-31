# Guided steps 11 to 13: technical limits, CO2, money

Status: ready-for-agent
Blocked by: 50, 39

Package C3 of `../plan.md`, step 5 of its order. Builder track: **Guided steps 9 to 14**. Led by: page lead. Reviewed by: GK app, SP17 (second pass), Design check, Finance.

Build order (files, slices, tests): `../orders/51-guided-steps-11-to-13-technical-limits-co2-money.md`; rules for all pages: `../page-orders.md`; tests the pages replace: `../tests-replaced.md`.

## What

Grid rules, control strategy, CO2 and sustainability limits, budget, money settings.

## Done when

Each limit is shown again in the result with "kept" or "missed".

## Functions (40, `../../one-template-2026-12-30/functions.tsv`)

- A17: Set network-wide limits (global constraints)
- A75: Set inflation rate, or take it out of yearly costs
- B13: Cap capital spending per investment year
- C48: Set the study basis: criteria and boundary
- D22: Secure the design against line/transformer outages (N-1 SCLOPF)
- D35: Set yearly CO2 limit
- D36: Set carbon-free energy target
- D39: Add your own system-wide limits
- D40: Limit fuel use per carrier per period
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

## From the review of all templates (31 December 2026)

- [ ] Kind of changeover per group of loads: no break, UPS bridge, x seconds (task 88). The microgrid's is fixed to "no break" today.
- [ ] "Must the product be certified green?" The tool has no rule for it (matching by the hour, origin of the CO2). Until it has one, the result says "not checked". The hourly carbon-free share that exists isn't called a certificate.
- [ ] Budget per stage, loan, grant; who owns the site.

Size: no change of size.
