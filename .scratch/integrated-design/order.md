<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Order of the packages

24 December 2026, 20:30Z, master d9a21851, states read from GitHub. Kept by the planning lead. Where an issue's status line differs, this file holds.

**The one thing most work waits for is P0's PR 2, #3351** (the run itself, issue 01; draft). #3059, #3119 and the records are on master; it stands on #3298.

**Building packages go to sessions without this background** (owner's coordinator, 24 December): every order names files, conditions, values that must come out, and what is not in it.

## 1. On the way to master

| PRs | What | Waits for |
|---|---|---|
| #3298, then #3351 | equal second transformer; **the run** | - |
| #3345 | the goal page reads the facts. #3144, #3322 and #3313 are on master | - |
| #3211, #3295 | assumed ranges; sourced data with a good and a bad case | - |
| #3120, then #3126 | one connection drawn as two; battery help needs a control (issue 31) | - |
| #3277 | storage between repeated weeks (E4-35) | - |
| #3164 | every period of a staged plan reaches the goal | - |
| #3319, #3341, #3346, #3360 | power flow: shut lines, parts, the user's slack bus, staged flow refused. #3330 is on master | - |
| #3219 and #3261, then #3290 with #3352 | microgrid (7). #3318 (shared fuel store, function only) and #3329 (issue 33) are on master | the island chain |

## 2. Packages

| Order | Package | State | Waits for |
|---|---|---|---|
| 1 | **01, P0's PR 2:** the run on the data centre | #3351, draft | #3298 |
| 1, right after #3351 is live | **43, AC power flow for each stage** (STAGED-AC-1, owner) | order written, two PRs | #3360, #3319, #3341, #3346 |
| 1, with the Run page | **45, take the design into the project** | plan written, no issue had it | #3351, PR 6 |
| 2 | **37, board in two sections** (BOARD-SPLIT-1, owner) | plan has all three GOs | code: 01's PR 2 |
| beside | 16 part 1, lost product | plan has its GO, code drafted | #3111, #3136, #3211; hybrid plant also #3120 |
| beside | 34, rare outages as groups | ready | #3136, the grid connection's PR |
| beside | 04, number of outages | builder session_01G7qCumu8HVeYLgwxhyGRNU, stacked on #3277; waits for a machine | code: #3277 (E4-35; follows #3270, #3190) |
| beside | 30 point 7, bad ends of the other assumed lines | values chosen; code open | P0's PR 2 |
| beside | 30 point 8, outage data for engines | bad end chosen; code open | - |
| beside, now | **40 PR 1:** hydrogen hubs and ammonia accepted by the integrated run | session_01G7qCujS1pzRwQcdFrePppF | E6-18's PRs, same file |
| after E6-18's PRs | **39, staged plans in the integrated run** (E6-18) | GO; three PRs | PR 1: E6-18's PRs (#3059 is on master). PR 2: nothing. PR 3: PR 1, #3164, #3295, E4-49, E4-38, E4-51 |
| after 39 PR 1 | 40 PR 2, contracts and prices | plan written | 40 PR 1 |
| after 37 | **42, the search for every site** (E4-47; assistant and Guided) | plan written | 01, 37, 02 (G1, G3); full use with 06, 08 |
| after 16 part 1 | 41, delivery goals in the integrated run (hybrid plant, products) | GO | 16 part 1, 02, 03, 40 PR 2, #3120 |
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
| last | review of the parameters per node (PARAM-REVIEW-1, owner): `.scratch/parameter-review/spec.md` on the coordinator's branch | draft | #3351, goal page and Run page live |

**What moved back for the board:** 17 part 2 and with it the first full run on the microgrid. Its result would read "not decided" without the board.

## Findings of others that the packages wait for (24 December)

- **E1-42** (a sized line or transformer keeps today's impedance): before a second transformer beside the first is judged by a load flow or sized by the solve (37, 38, 09). The hours don't depend on it.
- **E1-39** (HiGHS can report a wrong optimum with on/off units, #3311): before any baseline with on/off units is compared by cost (15, 39).
- **E4-42, E4-43** (gas supply, fuel tank): 38.
- **E4-56** (a new unit of 36.67 MW counts as one unit in the reliability study): before hours of a solved plan are judged (01, 37, 38).
- **E4-54** (critical load of the data centres without its cooling): before any goal on critical load or number of outages is judged there (01, 04, 18, 38).

**None of the nine templates completes the integrated run as shipped** (E6-18). In order: one-year data centre and microgrid with E6-18's two PRs; one-year hydrogen with 40 PR 1, its product goal with 41; the staged ones with 39; the hybrid plant last, with 40 PR 2 and 41.
