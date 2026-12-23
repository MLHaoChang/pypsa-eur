<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Building the pages: small PRs

Draft of 23 December 2026, for UX (68), the planning lead (6) and P0 (6). About 1,500 lines each with tests. Nothing is built before UX's GO on the report part and an agreed order.

| PR | What | Needs | Lines |
|---|---|---|---|
| **1 Words** | Backend, `services/integrated_design/words.py`: from a stored result to every sentence, the two marks, the four lists and the added effects as rows; one read route with the state (`store.read`) and the words | #3098, #3119 | 1,300 |
| **2 Answer** | The result tab with the answer block and every state (not run, running, out of date, failed, no goal, not covered); the line on Summary | 1 | 1,400 |
| **3 Tables and curve** | Before and after with the choice of baseline, what to add, cost against reliability with its table, grid checks | 2 | 1,500 |
| **4 Report** | The chapter in the evidence report: tables, picture, "Not established" | 1 | 900 |
| **5a Goal, stored** | The goal's new fields in the study basis: several goals, share of a product, make-up days, limit for a part of the load; read into `Goal` | #3119 | 900 |
| **5b Goal, page** | The five parts in Guided and Expert on one stored goal; what is still needed; the sentence | 5a | 1,500 |
| **6 Run** | Readiness and run: start, steps, cancel, quick estimate | P0's PR 2, 5a | 1,000 |
| **Later** | Each with the package that brings its data: periods (P6), causes (P2), the campus in an outage (slice 8 of the switches builder) | | |

2, 3 and 4 can run side by side after 1, and 5a beside 1. The result tab stays hidden until a design can be run (P0's PR 2), so no user meets an empty page.

## Rules for every PR

- **Generic.** No site type in code or words. A test reads the new files for the names in the template list. Tests run on P0's examples of all nine templates.
- **Nothing decides twice.** The state of a goal comes from `Evaluated.goal_state` and `target_states`, "validated" from `Verdict`, the outcome of the search from `Upgrade.outcome`. The page never compares a figure with a limit.
- **Ready for "reached".** All nine templates read "not decided" today, because `Index.held_back` names units without failure data. Once ranges for such units exist (owner's missing-data rule), `held_back` is empty and the same code shows "reached". Tests cover both, and no text says that a template cannot reach the goal.
- **One set of sentences** for page, report and assistant, made in PR 1.

## Fields

| On the page | Record | State |
|---|---|---|
| Lifetime cost with range | `Evaluated.lifetime_cost_low`, `lifetime_cost_high` | #3098; no engine fills it in P0 |
| Added effects | `Index.sized`: `Sized(id, text, adds, source)` | #3098 |
| Left out by the run | `Result.left_out`, `Index.held_back`: `LeftOut(id, text, effect)`; `Index.unjudged` | #3098 |
| Not covered by any run | `Result.not_modelled`, words in `NOT_MODELLED` | #3098 |
| Hours of the model | `TimeBasis.hours`, `scaled_to_year`, `same_all_year` | #3098 |
| Hours repeated | `TimeBasis.repeated_series` | #3155, open |
| The switchgear line by a fixed id | constant | P0's PR 2; without it the page shows the row and no sentence beside the answer |
| Source of every input ("Assumed") | `InputValue.source` | P0's PR 2; without it only candidates, goals and effects can read "assumed", and the page says that the list is not complete |
| The three lines for some studies only | ids in `not_modelled` | P0's PR 2, #3179, #3190; without them not shown |

## Open

- Order and owner of PR 1: P0 planned "PR 3: the page". This plan replaces it, if P0 agrees.
- The words for an assumed value have to be the same as in the other work on assumed values.
