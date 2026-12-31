# Result page: answer, site and need

Status: ready-for-agent
Blocked by: 20, 81, 12

Package C4 of `../plan.md`, step 5 of its order. Builder track: **Results**. Led by: page lead. Reviewed by: GK app, SP17 (second pass), Design check.

Build order (files, slices, tests): `../orders/53-result-page-answer-site-and-need.md`; rules for all pages: `../page-orders.md`; tests the pages replace: `../tests-replaced.md`.

## What

Headline with the worst year, site picture with the slider, before and after against the goal, three figures, energy flow, closed rows.

## Done when

The page equals the result record; goal missed, not decided and area exceeded have their own text.

## Takes in

RESULT-REDESIGN-1, issue 13

## Functions (21, `../../one-template-2026-12-30/functions.tsv`)

- C21: Read verdict and why
- C30: See inputs that are Expert-only
- C32: Explain why a headline number
- C37: Improve the design after results
- C43: Read integrated design results, curve and tables
- C44: Use this design (write it into the project)
- C49: See per-stage goal status list
- D52: Read the reliability verdict and achieved figures
- G01: Open Results and move between result groups
- G02: Filter result views by time window
- G03: Choose investment period or aggregated (multi-year projects)
- G05: See that results are out of date or edited since study
- G06: Read why a result is missing or was not calculated
- G07: Results summary with headline cards
- G08: Guided results card: verdict, sized design table, headlines, four tiles
- G09: Results on the network diagram and 3D site view
- G10: View retained earlier run, including from the assistant
- G11: Download evidence of one run as JSON
- G14: Aggregated overview of the whole horizon
- N11: "Not decided" with its range, and how far the draws went
- N24: One set of four reliability marks on every page, report and assistant text: reached, not reached, not decided, no goal set

## From the review of all templates (31 December 2026)

- [ ] Beside the verdict: which hours were calculated, which units can't fail for lack of data, which stops don't count yet (tasks 82, 83, 85 give the facts).

Size: no change of size.
- [ ] A button takes a used design back after the project was closed (task 09 stores it and gives the route). With it the sentence "One undo still takes all of it back, until you save again or close the project" (`integrated_design/take.py`) changes, not before. The assistant's card for it comes in the same PR.
