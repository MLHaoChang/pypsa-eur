<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Building the pages: small PRs

Order agreed with UX (68), P0 (6) and the planning lead (6) on 23 December 2026. About 1,500 lines each with tests, stacked on #3098 and #3119. Reviews: UX, GK app, second pass; Security for PR 1.

| PR | What | Needs | Lines |
|---|---|---|---|
| **1 Words** | Backend, `services/integrated_design/words.py`: from a stored result to every sentence, the two marks, the four lists and the added effects as rows; one read route in the new `routers/integrated_design.py` with the state (`store.read`) and the words. P0's PR 2 adds start, stop and progress there | #3098, #3119 | 1,300 |
| **2 Answer** | The result tab with the answer block and every state (not run, running, out of date, unknown, failed, no goal, not covered, cannot be read, stored by another version of the app); the line on Summary | 1 | 1,400 |
| **3 Tables and curve** | Before and after with the choice of baseline, what to add, cost against reliability with its table, grid checks | 2 | 1,500 |
| **4 Report** | The chapter in the evidence report: tables, picture, "Not established" | 1 | 900 |
| **5a Goal, stored** | The goal's new fields in the study basis: several goals, share of a product, make-up days, limit for a part of the load; read into `Goal` | #3119 | 900 |
| **5b Goal, page** | The five parts in Guided and Expert on one stored goal; what is still needed; the sentence | 5a | 1,500 |
| **6 Run** | Readiness and run: start, steps, cancel, quick estimate | P0's PR 2, 5a | 1,000 |
| **Later** | Each with the package that brings its data: periods (P6), causes (P2), the campus in an outage (slice 8 of the switches builder) | | |

2, 3 and 4 can run side by side after 1, and 5a beside 1. **Hidden until a design can be run:** the result tab, the line on Summary, the report chapter and the new goal fields of 5b. PR 6 shows all of it at once.

## Rules for every PR

- **Generic.** No site type in code or words. A test reads the new files for the names in the template list. Tests run on P0's examples of all nine templates.
- **Nothing decides twice.** The state of a goal comes from `Evaluated.goal_state` and `target_states`, "validated" from `Verdict`, the outcome of the search from `Upgrade.outcome`. The page never compares a figure with a limit.
- **Ready for "reached".** All nine templates read "not decided" today, because `Index.held_back` names units without failure data. Once ranges for such units exist (owner's missing-data rule), `held_back` is empty and the same code shows "reached". Tests cover both, and no text says that a template cannot reach the goal.
- **One set of sentences** for page, report and assistant, made in PR 1.

- **Pictures** with 2, 3, 4 and 5b, one of them dark (not the report); long ones cut in two or three. UX reads every sentence in PR 1.
- **Assumed values** as agreed with the source flags (`.scratch/value-sources/spec.md` on `claude/value-sources`, last section): a confirmed default still counts; "Assumed, library value" in sentences; the plain word or the library's name in a "Source" column. Imported from `services/value_sources.py` once it is on master.
- **Before each push** also `test_packaging_requirements.py` and `test_hourly_assumption_audit.py`.

## The read route (PR 1)

From GK app (`p0-verdict-app.md`, 4 and 5) and Security (15):

1. `ProjectAccessDep`; viewers read, others get the same answer as on the other project routes. Tested with `world` and `as_user`.
2. The open network is recognised by the project's registry key, not its name. The route writes nothing, activates nothing, takes no lock, and answers "unknown" when the network is not open.
3. A damaged file never gives a server error: a fixed sentence, without exception text, path, file name or id. Details go to the log, without file content.
4. State words come from a fixed list; anything else reads "cannot be read".
5. Strict JSON in UTF-8. Tests: every field with a wrong type, None, a very large number, an empty list, very deep nesting.
6. The size is checked before reading. Names and reasons are cut at 100 characters, lists have a limit and say how many are left out, the answer stays under 1 MB.
7. The comparison with today's inputs is kept per network revision, not repeated on each poll.
8. Names are React text only. In Word they pass the report's text helpers, which remove characters XML does not allow.
9. The assistant's tool reads this same answer, never the file, through the access check of the other read tools.
10. The route tests of `review-gk.md`: chat disposition, project access, lock policy, golden coverage, parity.

## Fields

| On the page | Record | State |
|---|---|---|
| Lifetime cost with range | `Evaluated.lifetime_cost_low`, `lifetime_cost_high` | #3098; no engine fills it in P0 |
| Added effects | `Index.sized`: `Sized(id, text, adds, source)` | #3098 |
| Left out by the run | `Result.left_out`, `Index.held_back`: `LeftOut(id, text, effect)`; `Index.unjudged` | #3098 |
| Not covered by any run | `Result.not_modelled`, words in `NOT_MODELLED` | #3098 |
| Hours of the model | `TimeBasis.hours`, `scaled_to_year`, `same_all_year` | #3098 |
| Hours repeated | `TimeBasis.repeated_series` | #3155 |
| The switchgear line | `Sized.id` = `SWITCHGEAR`, at most one per figure. It decides alone when `high` is above the limit and `high - adds` is not (at least: `low + adds`). No line, no sentence | #3200 |
| Source of every input ("Assumed") | `InputValue.source`; None: "Other inputs can be assumed too; their source is not recorded." | #3200 |
| Lines for some studies only | ids in `not_modelled`. The page prints what is there, with the constant's text, and never relies on a full list; a fourth line comes with P0's PR 2 | #3200 |

## Owner decisions of 23 December, by PR

- **1:** a result names the units whose failure data are assumed (ASSUMED-RANGE-1). Which one decides, and the machines the site already has: `Index.assumed_range` (#3217), one sentence per `cause`, and "may be too good" where `good_only` is not empty. This comes with PR 2.
- **3:** a grid check reads "Pass, on 2 assumed values", totals "8 passes, 5 on assumed values" (INPUT-ASSUMED-1). `Check.assumed` (#3217); where an engine gives None: "Pass, assumed values not known", counted apart. The price of electrical equipment can be "preliminary" or "incomplete" (MILP-FRESH-2). The lifetime cost has no end value beside it (END-VALUE-1).
- **6:** a design run has its own lane, one at a time; other calculations go on beside it (DESIGN-QUEUE-1).

5a and 5b are the builder's PRs of issue 03 in `claude/reliability-network-spec`.
