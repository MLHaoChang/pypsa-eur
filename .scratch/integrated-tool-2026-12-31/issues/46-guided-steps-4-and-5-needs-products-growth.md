# Guided steps 4 and 5: needs, products, growth

Status: ready-for-agent
Blocked by: 45, 33, 36

Package C2 of `../plan.md`, step 4 of its order. Builder track: **Guided steps 1 to 8**. Led by: page lead. Reviewed by: GK app, SP17 (second pass), Design check.

Build order (files, slices, tests): `../orders/46-guided-steps-4-and-5-needs-products-growth.md`; rules for all pages: `../page-orders.md`; tests the pages replace: `../tests-replaced.md`.

## What

Load size in step 4, growth in step 5; every energy type the template offers. Years, loads and growth are one step (LOAD-SPLIT-1): a total per energy carrier split into loads, parts always equal the total; growth per interval incl. "stays, then jumps" (GROWTH-STEP-1); what must stay on is set per load in MW with its base named (STAY-ON-PER-LOAD-1). Growth examples offered for a data centre: "in a line over 10 years" and "stays, then jumps"; beside them how much of the agreed power is really used (Denmark 60 % in the first year, 80 % by year 15; Netherlands 50 to 60 % in 2030, 75 to 80 % from 2040), as a hint with its source, never filled in silently. Outlooks for whole countries (src-loads) are background, not a site's growth.

## Done when

30 MW today and 100 MW in 2050 with years between can be entered and is what the engine reads.

## Functions (10, `../../one-template-2026-12-30/functions.tsv`)

- A12: Add a load (demand)
- A16: Manage energy carriers
- A20: Edit load properties
- B08: Enter load growth stages for a generic site (no horizon screen)
- B12: Scale load per carrier per year, or grow it %/yr
- C08: Data-centre load definition at creation
- D38: Allow demand response (shift or shed load)
- D62: Mark a site load as critical from outage results
- E16: Add a demand response contract
- N07: Growth of each need between two years (same, even, percent, own values)

## From the review of all templates (31 December 2026)

- [ ] The need may be asked as counts times use: tonnes, trucks, calls (tasks 87 and 36 calculate it).
- [ ] Which parts must stay on, by name and MW, and the order of switching off (task 88 calculates it).
- [ ] Process limits in plain words for units that run today; a default with "Why?" for units still to be built.

Size: no change of size.
