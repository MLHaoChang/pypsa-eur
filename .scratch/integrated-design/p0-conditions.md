<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# P0: conditions that arrived only as messages, 22 December 2026

Shortened from the messages. Also binding: `p0-verdict-engine.md` (D1 to D13), `p0-verdict-app.md` (1 to 6; settle 3a, 6a, 4a first), both beside this file, and R1 to R12 at the end of `p0-contracts-review.md` on `claude/reliability-network-spec` @04715f89.

## GK A2 (8) on contracts.py @7a8949e3: NOT YET, K1 to K15

Each needs a refusal or a derived field, and a killing test.

**Search and outcome**
- K1. Derive `outcome` from the simulated sets, the baseline and `of`. "Proven" needs every cheaper set simulated and missed. Today it is accepted with 2 of 5 sets simulated (the test's own default result), with a cheaper set that reaches the goal, and with a cheaper undecided one. Leaving sets out only above a limit that was measured, and the record names it; `full_search` goes or is tied to it.
- K2. Refuse "unreachable" when a simulated set reaches it, and "not needed" when the baseline misses.
- K3. `simulated` in the order of what the goal minimises, equal cost by D13's rule; the record checks the order. A set's capex equals the sum of its units'.
- K4. Baseline, upgrade and compliance steps are always there. An outcome other than undecided needs the first two done.
- K5. Validated needs the three steps done, every outage state judged, nothing left out that can worsen the figure. `LeftOut` states its direction as a known value.

**Figures**
- K6. A figure from draws has an upper value above 0, or is not judged. 0 to 0 only with a named proof.
- K7. `Index` gets confidence level, number of looks, draws of the confirmation. The confirmation of the chosen set on fresh draws (D3) is a figure of its own; the answer's goal state comes from it; both are kept.
- K8. A covered share below 1 needs an upper end that contains the rest, or the target reads "not decided". Covered None is named in `left_out`.
- K9. One figure per index, subject, product, duration and period in a row.
- K10. Causes add up to the figure, and their types are in `counted`.
- K11. Each index in `INDICES` has its direction; a share is at most 1.

**Inputs**
- K12. A design version needs by name: network, settings, goal, outage data, the baseline's sizes, the rule stamps of the reliability engine, the island file or "none".
- K13. One site id, equal everywhere, and a design id per row from its own units (same as R1).
- K14. A source for every cost, size and failure figure of a candidate. The rate says what it is: unavailability, or failures a year, plus repair hours; and the share of failures in a common-cause group.
- K15. Long or short interruptions need `short_interruption`. A yearly cost may be negative (sites with sales). `from_dict` checks plain types too ("no" is not a yes/no).

**On the engine plan: GO with D1 to D13.** Changes to the plan: simulate every set, no shortcut (D1); number of looks fixed beforehand, the 5 % shared between them, the chosen set confirmed on fresh draws, at most 5 % wrong over 300 seeds (D3); both transformers from the same source, read as an input; stored common causes and maintenance windows are counted, or the goal is not called reached and they are named (D6); both answers of D8 on the island rule.

## Planning lead (3): GO with R1 to R12

- R1 = K13. R2 = K1, K2. R5: known step names, `outage_load_flow` among them; validated needs all of them done. R7: each row names the project limits it breaks; `without_limits` holds the cheapest set without the island rule.
- C16 is withdrawn. Settled with the coordinator: "Reliability goal reached" may stand beside "Not validated: no load flow of the outage states".
- The island rule limits the search from the start. Sets that break it stay on the curve, marked, with the cheapest set without the rule beside the answer. This replaces "failed check only". Simulate every set.
- Order. PR 1: contracts, records, store, readers; `study_chain/record.py` and `basis.py` may be edited; leave `solve_queue.py`, `solve_job_store.py`, `feedback_*.py`, `routers/study_chain.py` alone. PR 2: flow, job, routes, after or on top of #3059, with Security. PR 3: the page.
- More draws near the goal, about 20 times, because a rare long outage of one transformer is seldom drawn; agree the way with GK A2 (8). See "Exact feeder part" in `p0-plan.md`: it may make this unnecessary.
- Quote no figure from the transformer's old value in the PR. Issue: `.scratch/integrated-design/issues/01-p0-first-slice.md` on the lead's branch.

## #3059 on the job

No table to plug into. Keep the job body in an own module and add last: a `KIND_` constant and its place in `KINDS`; its place in the chained-kinds tuple (then no run evidence is recorded); one `elif` before `KIND_SOLVE`; a small `_run_..._job` (`_claim`, own module, `_finish`). Copy `_run_chain_feedback_job` and `run_queued(job, stop_event)` (`study_chain/feedback_run.py`, the later version at c48bbc5c on `claude/dc32-feedback-frozen-cost-test`). `solve_job_store.py` probably needs no change. #3055 renames `_CHAINED_KINDS` to `CHAINED_KINDS` and refuses "Run again" for those kinds. No merge date; #3055 and the sizing-loop cost fix come first.

## Package G on site facts

`SiteFacts(site_type | None, grid, loads: LoadFact(component, name, kind, critical), products: ProductFact(name, unit, contract, stores, store_may_bridge), has_transformer, has_campus_file, has_island_data, goals)`. Grid words are the same as ours. It follows our names if we object now. Ours differ in: `Site.type`, `Site.absent` with reasons instead of three yes/no fields, `Product.id/label`. Not answered yet.

## UX (63), now UX (64): GO on the result page, arrangement A, 22 points

List them in the body of the page's PR with where each is met. 5 to 9, 18 and 20 to 22 need fields in the stored result.

1. Own tab "Integrated design" right after Summary, both modes. Summary gets one line with a link and no figures: "Integrated design: reliability goal reached, not validated >". Hidden only where the study never makes sense.
2. Arrangement A.
3. Money: one decimal from € 1 m up, below that `money()`'s notation; an option in `utils/money.ts`, no local `eur()`. Report and export print the same figure.
4. Two separate marks: reliability goal, validated. First slice always "Not validated".
5. Not decided: reached only when the whole 95 % range is within the goal. Third state everywhere, neutral. Headline "The simulation cannot decide yet whether € 8.2 m of upgrades reach the goal"; below "Expected shortfall is 2.8 h a year, likely between 2.5 and 3.2. The goal is at most 3." A next step only if the user can do it today. Never "Proposed". Guided too: "The goal counts as reached when the whole likely range is within it."
6. "The site reaches the reliability goal without upgrades"; What to add: "Nothing: the site as first dimensioned reaches the goal."
7. "No reliability goal set. Set the goal >".
8. An earlier result stays under the progress block while a new run runs, is cancelled or failed: "The figures below are from the run of <date and time>."
9. Out of date: no green or red; the line names the real cause from data (value changed, goal changed, app update corrected the calculation).
10. The first bullet under "Missing for validated" is the shared text of RELIABILITY-NETWORK-1 (session "Say that no load flow is in the reliability figures"). Bullets come from the stored result.
11. Cancelled, failed: no bar. Button "Go to Readiness and run >"; "A new run starts from the beginning." The cause in plain words, never solver or exception text.
12. "Certified" never appears.
13. Goal line "Goal 3 h/yr". Hollow point: "a set that costs no more is more reliable".
14. "Yearly cost of the upgrades". Not reached: column "Closest design", not "With upgrades".
15. Voltage in Guided "97 to 103 % of nominal"; "pu" in Expert. "1 fails", "2 fail".
16. Looking at another set keeps the headline on the proposed design. "Back to the proposed design" beside the role="status" text, not in it. The table with "Show" buttons is the keyboard way in; keep its button in Guided.
17. "Load data >", "Switchgear ratings >", "Offer more units >" open the field itself, mode-aware, with Back. No ">" where no field can fix it.
18. "With one fewer" only from a simulated set. "For € 0.5 m more …" only when that set was simulated and its range lies below the proposed one's estimate.
19. No jump when a run finishes; the existing toast offers the link.
20. The baseline's heading and note come from the result, and the headline refers to that same baseline.
21. The rows of before and after come from a list in the result. No empty or greyed row.
22. A project the slice cannot serve gets one sentence: "The integrated design does not cover projects with investment periods yet." No run offered, no Summary line.

Shots (small, real API or mocked route): reached (Guided light, Expert dark), not decided, not reached, no upgrade needed, one check fails, running with an earlier result, cancelled, failed, out of date, not run, not covered, Summary line; 1024 px once. Tests: one per state; 5 at the exact edge (equal to the goal is reached); one that page, report and Summary line give the same words. For the backend PRs: send UX every text a user can read before asking for an OK.

## GK app (7), arrived after the hand-off

**Records @7a8949e3: NOT YET.** Six asks, one killing test per rule. Send it the new sha; it checks only the difference.

- a. Reading fails only with `ContractError`. Today a very large whole number gives OverflowError in 27 fields (through `_number`); a list or object as `index`, and a text, list or object as `upgrade.of`, give TypeError.
- b. Check every scalar's type, best once in `_build` from the type hints. Accepted today: "no" for `scaled_to_year` and `full_search`; text, NaN or list for a check's `value` and `limit`; NaN or list for an input's `value`; a number or list for `reason`, `detail`, `remedy`, `unit`, `period`, `stage`, `common_cause_group`, `contributed`, `counted`, `critical_loads`, the verdict's `reasons`.
- c. A source for each figure a candidate has set (unit size, both costs, outage rate, repair time).
- d. "Validated" needs the steps; today it passes with none.
- e. Refuse: `proven` while a cheaper simulated set reaches the goal; `unreachable` while one reaches it; `not_needed` while the baseline misses; the same set twice with different figures; `simulated` not cheapest first; a curve out of order or with a place twice.
- f. Refuse two candidates with one id, and two figures for the same index, subject, product, length and period in one set.

**Store, route, job: GO with points 1 to 5 of `p0-verdict-app.md`.** Where the plan differed from them:

- Pin also the outage inputs the simulation reads (rate, basis, repair time; not in the network fingerprint) and the grid code profile; store seed, draws and engine version (3a, 3b).
- Take all inputs once at the start, under the lock, and hash the bytes that are parsed. An edit during the run leaves the result out of date (3c).
- A project with only a design run looks to the eight stages as if nothing were stored (1a). The result pins the fingerprints of its three records (2a). Cap the stored size, keep the true count (2c).
- The old value comes from the stored `inputs`; when either cannot be read say "unknown", not "changed".
- Start and stop need the write role and respect the edit lock (5). The role is read again when the job runs and before it writes (4c). A restart turns a running attempt into failed (4e).
- It asks for the conditions in the issue file.

## Finance gatekeeper, arrived after the hand-off

The battery's investment is the sum of its parts, never worked back from the yearly cost: 213,927.9 EUR/MW + 4 h x 189,861.0 EUR/MWh = 973,371.9 EUR/MW, 4.867 m EUR for 5 MW, 2025 money. `candidates.upfront_per_mw` already gives this figure, but it adds the parts itself: read them through `finance_case._parts` instead, and pin 973,371.9 in a test. The yearly cost is 95,626.8 plus 722 fixed O&M; the row's `discount_rate` is not the rate behind it.

## Planning lead (3), last message (spec branch @1365fa52)

- Where K1 to K15 and R1 to R12 differ, GK A2 decides on what a figure means; send the lead a line on a real conflict. Until GK A2 clears them, build the store's reading, freshness and refusal rules, and keep the record's fields in one place.
- P0 fills one main baseline; the other two stay empty with a reason.
- "Reliability goal reached" needs a settled range whose upper end includes the hours not judged.
- Island rule: the proposed design keeps it; sets that break it stay on the curve, marked with the number needed.
- Agreed: one candidate per purchase year, CO2 as an index of the site, common causes as a group name. The share of failures in the group is still missing (R9).
- Use the shortfall figures in `spec.md`, not the ones with the old transformer value.
- Tell the lead when the record's fields no longer change: the microgrid slice (T1) waits for that.

## Planning lead (3), final message before its successor (spec branch @17a1268f)

- R13 (owner, LATE-DELIVERY-1): a product goal carries a make-up period in days, default 30, with its source.
- UX (64): GO for the two marks "Reliability goal reached" and "Not validated". No GO yet for showing sets that break a project rule; the backend sends the rule, the set, its cost and the reason as data.
- The lead's session changes: ask the coordinator for the new id.

## Transformer failure data (session_01G7qCunWEucwtLnig6wjHCt), nothing on master yet

- The template's value will change; the figure waits for an owner decision. For the transformer alone: above 10 MVA, repaired, no spare (its recommendation), one failure in 65 years, 1178.5 h, about 18.1 h/yr; with a spare on site, 192 h, about 2.95 h/yr; library row as it is, about 2.1 h/yr. Do not build on any of them.
- `BOP_LIBRARY["step_up_transformer"]` stays. A new row for transformers above 10 MVA is planned. If the owner picks one of the first two options, `candidates.py` must use that row for the second transformer, so both units have the same data.
- Row name and accepted figures follow once the gatekeeper has them. No date.
