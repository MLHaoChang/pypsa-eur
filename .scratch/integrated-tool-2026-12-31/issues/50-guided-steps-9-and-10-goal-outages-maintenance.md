# Guided steps 9 and 10: goal, outages, maintenance

Status: ready-for-agent
Blocked by: 14, 29

Package C3 of `../plan.md`, step 4 of its order. Builder track: **Guided steps 9 to 14**. Led by: page lead. Reviewed by: GK app, SP17 (second pass), Design check.

Build order (files, slices, tests): `../orders/50-guided-steps-9-and-10-goal-outages-maintenance.md`; rules for all pages: `../page-orders.md`; tests the pages replace: `../tests-replaced.md`.

## What

Goal per need, how long the site must last, failures, maintenance, grid outages.

## Done when

Plain words in Guided; the engineers' term in brackets in Expert.

## Takes in

EXPERT-TERMS-1, issue 12

## Functions (24, `../../one-template-2026-12-30/functions.tsv`)

- B27: Set maintenance windows as availability (generator or link)
- C40: State design goal: what to minimise and targets
- C50: Manage reliability goal through assistant goals
- D16: Track where asset health data came from (ledger)
- D23: Cover the loss of a unit in the optimisation (SCUC)
- D24: Define normal and emergency events for dispatch
- D25: Hold operating reserve as share of load, solar, wind
- D30: Set the value of lost load (price of unserved energy)
- D31: Set the reliability goal
- D32: Choose site type (strong grid, weak, off-grid)
- D33: Set a zone-by-zone cap multiple for unserved energy
- D34: Require a planning reserve margin
- D37: Set minimum renewable share and island limits
- D43: Firm power rule: survive loss of k largest units (no screen)
- D46: Enter outage data for an asset
- D47: Use assumed outage ranges (good and bad case)
- D48: Define common causes (one event takes out several assets)
- D49: Plan maintenance windows
- D50: Define stress cases (heat, dark calm, profiles)
- D65: Add your own risk rows and export the table as CSV
- D73: Show reserve product commitments
- E41: Set expected grid outage hours for island backup value
- H15: Backup autonomy hours
- N09: Room on the grid import for the loss of one unit

## From the review of all templates (31 December 2026)

- [ ] The cost of a missed unit is asked in the user's unit and converted in view. Beside it: "A very short stop is valued by its missing energy only." (FAILURE-COST-1)
- [ ] Make-up period per product: today the engine takes 720 h without asking.
- [ ] How long the site must run alone and how long a delivery takes (task 82).
- [ ] Default for grid outages names source and region; the port's is checked against the Dutch value.
- [ ] Heat and electricity: two lines of one question.

Size: no change of size.
