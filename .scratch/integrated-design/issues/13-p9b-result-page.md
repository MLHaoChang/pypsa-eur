<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 13 P9b: the result page

Status: needs-info; waits for 01
Size: M
Review: UX
Blocked by: 01; 05, 08, 11 for the later blocks

**Goal:** The answer first (RESULT-PAGE-1): answer, before and after, what to add, cost curve, grid checks.

**Files:** `frontend/src/pages/results/integrated/`.

## Conditions

1. P0's third PR builds the first version; this package adds causes, frequency, quick estimate, resume and "Use this design".
2. Two separate marks: the reliability goal, and validated or not. Beside "Validated", without a click: the fixed list of effects without a size, and what is assumed. Effects with a size are lines of the range (VALIDATED-1). UX agrees the words.
3. The unit follows the goal: hours, share of the contract, MWh.
4. Sets that break a project rule are marked on the curve; the cheapest set without the rule stands beside the answer.
5. P6's curve replaces today's front on this page; the front stays in Expert until the curve carries CO₂.
6. "Reliability goal reached" with "Not validated: no load flow of the outage states" beside it is right (coordinator, 22 December).
7. Hours with the grid out that nobody could judge (ISLAND-DATA-2): one line says how much they add to the upper end, with a link to the island data.
8. Product goals: the make-up period (30 days, input) stands beside the goal. The sentence that a delivery from the store during an outage counts as delivered stays: it is a delivery in time, and the 30 days are only for what was really missed.
9. Hybrid plant: the reference is named, "of what the plant as first dimensioned would deliver without failures", with the MWh.
10. The page needs no campus diagram: units and causes are lists. The shared diagram for switches and outage states is built once, in the switch builder's slice 8. If UX asks for it here earlier, that builder takes the drawing out of slice 8 as a PR of its own; nobody builds a second one.
11. Several goals: one line per goal with its own figure; a goal that the site's goal already contains says so (`../spec.md`, Goal).

## Tests, each with a mutant that fails it

- Every state of the design has a picture that UX has seen.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | hours |
| Data centre, staged | hours, per period |
| Microgrid | hours, hospital by itself |
| Microgrid, staged | hours per period, hospital by itself |
| Hybrid plant | share of the failure-free export |
| Hydrogen | share of the contract |
| Hydrogen, staged | share of the contract, per period |
| Ammonia, staged | share of the contract, per period |
| Concentrator, staged | hours, and share of the contract |

## UX (64) on sets that break a project rule: direction yes, GO after seeing it

- Curve: a mark of its own shape, with a visible key "breaks a project rule"; the rule's name in the point's text and the table view.
- Beside the answer one muted line, only when that set is cheaper: "Without the project's rule “<rule in plain words>”, € <amount> would reach the goal: <units>.", then a link to where the rule is set. Never "proposed", no second headline.
- The rule in the words of its field.
- Only sets that break the rule reach the goal: the answer reads "Not reached", and that line shows the way out.

## UX (68): words for VALIDATED-1, 22 December

One shared constant for page, report and export. Order under the word: what is assumed, what was added to the range, the fixed list of #3098.

**a. Assumed,** visible without a click: the chip "Assumed", then the inputs by kind, in this order: failure rates and repair times, prices, lengths and ratings, load, weather, limits, goal. Kinds without one are left out. Up to five names each, then "and N more"; "Show all" opens the rest; report and export name all. Assumed means that the source is assumed or a library value; a default the user keeps stays assumed. From the source field, never from a text. None: "No input is assumed."

**b. Known size:** heading "Added to the upper end of the range", for a share delivered "Taken off the lower end of the range"; never "bad end" on screen.
- A row per effect: name, amount, source, for example "Breaker that fails to open (19 branches) · 0.015 h/yr · Assumed, library value".
- Last row "Upper end with these effects · 0.92 h/yr", one digit more than the headline, which already contains them.
- The goal is judged on the unrounded value; as many digits as it takes to tell 3.004 from 3.
- Sized in hours only: in the other views the line "Size known for hours only: <effect>", never 0.

**c. New reason for "Not validated":** "The model covers one week and repeats it for the whole year. Other weeks can have more load or less wind and sun, so the real shortfall can be higher or lower." Several weeks: "covers 4 weeks and repeats them". A share: "so the real delivery can be higher or lower". Only when the check finds something that changes over the year. A next step only if the app can take it.

**Pictures** with the PR: "Validated" with a, b and the fixed list, Guided and Expert, one dark; "Not validated" with c; the same part of the report.
