# One calculation path for all templates

Status: ready-for-agent
Blocked by: 04, 05, 10, 02, 03

Package B1 of `../plan.md`, step 3 of its order. Builder track: **Templates engine**. Led by: planning lead. Reviewed by: GK A2 (engine), SP18 (second pass), Finance for the before and after table.

## What

One stage and several stages run the same code. Generator per template first, then the stage path.

## Done when

All templates before and after; no figure moves without the owner's yes. "The long case" starts here.

## Takes in

TEMPLATE-MERGE-1 to -3

## Functions (19, `../../one-template-2026-12-30/functions.tsv`)

- B09: Template time base: one week, chronological year or window
- B15: Reduce the network to fewer buses (spatial clustering)
- C05: Set up your own site (industrial, commercial, hospital, campus, other)
- C08: Data-centre load definition at creation
- C17: Answer decision intake: site, load, connection, goal
- C18: Choose the electricity tariff in a decision study
- C19: Review and edit assumptions of a decision study
- C20: Run a decision study
- C28: Walk the Guided design page (ten sections, step rail)
- D02: Run the optimisation (size and dispatch)
- D19: Solve whole year, rolling windows, or myopic periods
- D21: Run AC power flow after the optimisation
- D26: Unit commitment solve limits
- D38: Allow demand response (shift or shed load)
- D61: Run the energy-hub reference design study
- E49: Run or stop the investment case
- H03: Create project from a template
- H04: Ask "do I need a battery" decision study
- H52: Follow and control a multi-stage study run

## From the review of all templates (31 December 2026)

- [ ] Microgrid (MICROGRID-START-1): one card, first question "Is there a grid supply in normal running?". Campus and island are two starting data sets of one generator, each with its own word list. With "yes" the tie is closed, and tariff, outages and export count. With "no" mainland price, its CO2 and the cable's ramp aren't in the network at all.
- [ ] With a closed tie the island study judges the moment it opens, as for the data centre.
- [ ] "What is on site today?": every unit the template brings can be left out without breaking the network; a test removes each in turn.
- [ ] Battery hours, loop and store that can't grow become values of the template's data (TEMPLATE-MERGE-3), no longer fixed in code.
- [ ] The full year is task 85: this task leaves the hours calculated as one value per template.

Size: +1 PR (the microgrid's two starts).

## Word on slice 3, the generator (planning lead, 31 December 2026)

Plan: `plans/25-one-calculation-path.md` on `claude/task-25-one-path-plan`. **GO, once slice 1 (#3661, the lock) and slice 2 (#3637) are on master.** With:

- [ ] The PR starts by naming the open PRs that change a template builder (#3295, #3416, #3231, #3401 and what `open-changes.md` adds) and which of them it waits for. Each template moves in a commit of its own, so that a late change can be joined.
- [ ] Same network means: every table, time series and `meta`, value by value and in the same row order (the order can pick another plan of equal cost), then the lock of slice 1.
- [ ] The staged data centre's losses (DC-LOSSES-1) land before it or after it as their own PR, never inside it.
- [ ] A stored project is never built anew. The PR lists each place where the app calls a builder for a project that exists.
- [ ] The hours calculated are one value per template (task 85), sizes and hours of battery, loop and store are data (TEMPLATE-MERGE-3).
- [ ] The microgrid's two starts (MICROGRID-START-1) come after it as their own PR.
- [ ] No template id in the generator; a tenth template made of test data only builds and solves.
