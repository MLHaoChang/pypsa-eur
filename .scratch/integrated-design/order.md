<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Order of the packages

30 December 2026, 14:50Z, master 1111b389, states read from GitHub. Kept by the planning lead. Where an issue's status line differs, this file holds.

**From 31 December the order across all work is in `.scratch/integrated-tool-2026-12-31/plan.md` (ONE-PLAN-1, docs PR #3597).** This file keeps the state of the issues here; where the two orders differ, that plan holds. The issues' content stays as written.

**The run itself, #3351, is on master** since 29 December, 22:48Z. What waited for it can start, in the order below. The Run page, "Use this design" and the menu entries are on master since 30 December (#3365, #3384, #3397, #3495): a user can run the whole chain.

**Building packages go to sessions without this background** (owner's coordinator, 24 December): every order names files, conditions, values that must come out, and what is not in it.

**New library prices are coming (task 76 of the one plan: battery, electrolyser, gas engine, own-site solar, wind).** They move the results of all templates. Costs and sizes named in the issues here (37 slices 2 and 3, 47, 49) were measured with the prices before that. Whoever builds after the new prices are on master measures the "before" again first and compares with that, not with the figure in the issue. Hand cases with their own prices stay as they are.

## 1. Until a user can run the whole chain once (one-year data centre)

| Step | PR | State | Who |
|---|---|---|---|
| Goal page and site facts | #3313, #3345 | on master | pages (5) |
| Baseline, search, grid checks, one result | #3351 | on master | P0 (6) |
| Run page | #3365 | on master | pages (5) |
| Use this design (not needed for the first run) | #3384, #3397, #3541 | on master | pages (5), P0 (6) |
| All pages in the menu | #3495 | on master | pages (5) |

The first answer will read "not decided" and "Not validated". For "reached": 37 (board in two sections), #3295 (sourced data), 34 (rare outages), E4-40. For "Validated": 07 (load flow of the outage states).

**Also on the way:** #3295, #3439 (section loss; #3219 and #3261, which it stands on, are on master since 28 December). On master since 24 December: #3277 (30 December), #3298, #3211, #3120, #3126, #3164, #3319, #3341, #3346, #3360, #3275, #3213.

## 2. Packages

| Order | Package | State | Waits for |
|---|---|---|---|
| done | 01, P0's PR 2: the run on the data centre | #3351 on master | - |
| 1 | **43, AC power flow for each stage** (STAGED-AC-1, owner) | order written, two PRs; a fresh builder has it (30 December) | - |
| done | **45, take the design into the project** | #3384, #3397 on master | - |
| 2 | **37, board in two sections** (BOARD-SPLIT-1, owner) | being built in three slices; slice 1 is #3547 | - |
| beside | 16 part 1, lost product | #3294, #3310, #3312, #3320, #3422, #3500 on master; concentrator: plan for a fresh builder (link in 16) | concentrator: GK A2's agreement to its rule, a builder (#3277 is on master); hybrid plant: nothing (#3120 on master) |
| beside | 34, rare outages as groups | ready | #3136, the grid connection's PR |
| beside | 04, number of outages | builder session_01G7qCumu8HVeYLgwxhyGRNU, #3314, #3328, #3331, #3343 open; waits for a machine | #3277 is on master |
| beside | 30 point 7, bad ends of the other assumed lines | values chosen; code open | a builder (#3277 is on master) |
| beside | 30 point 8, outage data for engines | bad end chosen; code open | - |
| done | **48, a solve with fixed sizes keeps the off-grid reserves** (FIXED-RESERVES-1) | #3541, P0 (6): on master since 30 December; UX's three small word changes follow in a PR of their own | - |
| 1 | **49, the plan without the grid keeps the frequency after a loss** | order written, GO from GK GridSpine; being built by the microgrid session (7) since 30 December; #3493 and #3290 are on master | -; comes before PR 1 of 47 |
| 1 | **50, the campus study checks that the site lasts the outage asked** | built on claude/issue50-outage-check, joined with #3352 next; no example fails on time or power, fuel reads open until a tank or pipeline is stated | #3352 |
| beside, not urgent | 51, a campus study of a moved project reads as current | order written (30 December), small | #3374, a builder |
| after the time-step PR and #3583 | **52, no "reached" on averaged time steps** | order written; small; first PR of B5 a's track | time-step PR, #3583 |
| after #3317 | **53, the resize loops judge the goal in every stage** (STAGE-GOAL-1) | order written (31 December); a wrong plan can be kept, a sentence beside it says so | #3317, a builder |
| PR 0 done (#3561, on master 31 December); PR 1 after 49 | **47, a failed grid check leads back into the search** (08, condition 12) | plan with GK A2 and GK GridSpine; both measurements done; PR 2 waits | PR 0: #3561 open, builder session_01G7qCunoftmTtM1dH9Vtz54; PR 1: PR 0 and 49 |
| beside | **46, the start check names everything missing** | #3583 open, in review; touches the same files as #3561 and #3564, whichever lands second merges master | reviews |
| done | 40, a test of the commercial terms in the run | #3577 on master (30 December): same cost as the project's own optimisation, to 1e-6 | - |
| next for staged sites | **39, staged plans in the run** | three PRs, GK A2's GO (30 December); PR 1 can start, GK A2 reviews from 4 January, 17:00Z; none may be built into the sizing loop | PR 1: a builder. PR 2 on: #3295, E4-49, E4-38, E4-51 |
| after 37 | **42, the search for every site** (E4-47; assistant and Guided) | plan written | 01, 37, 02 (G1, G3); full use with 06, 08 |
| after 16 part 1 | 41, delivery goals in the run (hybrid plant, products) | four slices; the first builder's plan goes to GK A2 | 16 part 1 |
| 2, after 37 | **38, sites that rely on engines:** second kind of engine, records typed in, the reason in the result | SECOND-ENGINE-1 confirmed by the owner, 24 December; plan has all three GOs | 37, 30 point 8 |
| after 38 PR 1 | 44, sea cable as second supply, off at first (SEA-CABLE-1, owner) | order written, small | 37, 38 PR 1 |
| after G3 | study-chain 78: the studies mark their stages done | session_01G7qCujKhJyNruVNoRFeUQT | G3; before 10, which builds on it |
| beside | 30 point 9, bad end for the grid connection | with failure data (5); decides the data centre | - |
| beside | 03, goal: stored, then page | pages (5), PRs 5a and 5b | #3119 |
| beside | 02, G3 and G4 | G1 is #3144 | G3: #3059 |
| beside | 32, full year | reader is #3155 | GK A2 for the next slices |
| 3 | 17 part 2, microgrid on P0's run | | 01's PR 2, 37 |
| 4 | 05, one function for the reliability of a design | | 01, 02 (G4), 04 |
| 4 | 06, units on offer | price PR (33/11 kV) next | 01, 02 (G4), 30 |
| 5 | 08, the search | | 05, 06, E6-15 |
| 5 | 07, load flow in the outage states | | 05, 37, network issue 02 |
| 5 | 09, grid checks on the chosen design | | 01, the joint choice of electrical assets |
| 6 | 10 chain everywhere, 11 long run, 14 report | | 10: 01, G3. 11: 01, #3059. 14: 08, 09 |
| 7 | 15 staged, 16 part 2, then 18 to 21 | | 05, 06; 03; 10 |
| last | review of the parameters per node (PARAM-REVIEW-1, owner): `.scratch/parameter-review/spec.md` on the coordinator's branch | draft | Run page live |

**What moved back for the board:** 17 part 2 and with it the first full run on the microgrid. Its result would read "not decided" without the board.

## Findings of others that the packages wait for (24 December)

- **E1-42** (a sized line or transformer keeps today's impedance): before a second transformer beside the first is judged by a load flow or sized by the solve (37, 38, 09). The hours don't depend on it.
- **E1-39** (HiGHS can report a wrong optimum with on/off units, #3311): before any baseline with on/off units is compared by cost (15, 39).
- **E4-42, E4-43** (gas supply, fuel tank): 38.
- **E4-56** (a new unit of 36.67 MW counts as one unit in the reliability study): before hours of a solved plan are judged (01, 37, 38).
- **E4-54** (critical load of the data centres without its cooling): before any goal on critical load or number of outages is judged there (01, 04, 18, 38).

**One run for the user: #3351** (28 December). The sizing in rounds (`/chain-feedback`) gets no page of its own; slice 3 of study-chain issue 32 is closed. Through #3351 the one-year data centre and microgrid run today; staged sites follow with 39, products and export with 41.
