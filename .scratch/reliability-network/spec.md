<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Reliability with the internal network

**Part of `../integrated-design/spec.md` since 22 December 2026; where they differ, that one holds.** Out of date here: section 1 and section 6 (branch outages now run inside the simulation, `../integrated-design/branch-outages.md`), S7 (replaced by the search, issue 08), the times under Measured.

Status: plan, in review (GK A2, GK GridSpine, UX, second pass). No engine code before the verdicts and before E4-01 to E4-04 are on master.
Decision: RELIABILITY-NETWORK-1, 22 December 2026, with the owner's correction of the same day.

## What the owner asked for

A load flow for each simulated outage state that matters, and a clear result for each:

- **acceptable**: all load carried, no element over its limit, voltages in band;
- **not acceptable**: which limit, which element, where, by how much, and the load at risk;
- **not judged**: the load flow gave no answer. Never a pass.

A state that does not hold is a legitimate result. It counts in LOLE and EENS and forces nothing. Remedial actions and reinforcement are options with effect and cost, shown when the user asks. Nothing is added automatically.

## Today (master 05ac647b)

| Part | Network in it |
|---|---|
| Monte Carlo (`mc.py`) | none: one copper plate; the import Link is a sampled unit |
| `mc_zonal.py` | the grid behind the import Link, as a second area |
| `critical_feeders.py` | feeders to must-stay-on buses, in closed form or sampled |
| COPT | none |
| Class B and C sweeps | LP with Link limits, one element out; no voltage or reactive power |
| Campus study (gridspine) | AC load flow and N-1, at selected hours, with all units available; feeds the grid checks only |

## Measured

Scripts in `repro/`. One core, 500 draws of one week.

| Template | Draw-hours | Distinct (outage state, hour) pairs | AC load flow | Worst loading | Lowest voltage |
|---|---|---|---|---|---|
| Data centre | 84,000 | 1,260 | 1,093 pairs in 45 s, 99.68 % of draw-hours | 87 % | 0.951 pu |
| Hydrogen hub | 84,000 | 246 | 168 pairs in 6 s, 99.90 % of draw-hours | 42 % | 0.987 pu |

- No solved state of these two breaks a limit. Their drafted transformers are rounded up to the next standard size, so that is expected.
- Corrected after GK GridSpine's review: an earlier version counted pairs with the grid connection out as solved. They were not (130 and 78 pairs): they need the island load flow.
- The pairs hold unit states only: no branch outages and no battery power. S4 will have more, and measures again. The prototype sets inverter reactive power to 0 and leaves out the island settings.
- The microgrid is not measured: its import Link has no outage data, so the simulation never takes it out.
- **Consequence 1:** on a campus, AC for every distinct state is affordable. A linear flow is not needed as a filter.
- **Consequence 2:** a transformer fails about 0.0062 times a year (`bop.BOP_LIBRARY`). 500 one-week draws hold 9.6 years, so they would see 0.06 failures. Drawing branches would show nothing most of the time and would repeat E4-04.

## Design

### 1. States: units from the simulation, branches by exact probability

- Unit states, hours and battery power come from the simulation's own paths (`sample_unit_states`, same seed, no new draws).
- Branches are **not drawn**. Each branch state `b` (none out, one out, two out) gets its closed-form probability `P_b` from the unavailabilities, and is judged on the simulation's unit states.
- Per draw: `LOLE = Σ_h w_h Σ_b P_b · [short or cut in (h, b)]`. EENS likewise. The per-draw values go through the existing range code.
- This is unbiased for LOLE and EENS, and adds no sampling noise. It says nothing about how often or how long; those are not reported for network causes.
- An outage that only cuts off a radial part needs no load flow: the graph gives the load lost.

### 2. Which states are checked

- Equal (unit state, branch state, hour) pairs are solved once. Order: probability × hours × load.
- Checking stops when the hours left unchecked are at most 5 % of the goal (1 % of the year's result without a goal), or at a time limit.
- Unchecked and not-judged hours are added to the **upper** end of the range, never dropped. The result states the share covered. Three or more branches out always belong to this rest.

### 3. One state

1. Put the hour on the campus net (`campus_flow.apply_hour`), with failed units and branches out.
2. **Dispatch:** the solved dispatch. The missing power comes first from the grid up to the connection limit, then from running units up to their rating, then from units that can start in time, then from the battery at the power the simulation gave it. Shortfall the simulation already counts is taken off the load first, non-critical load first.
3. Load flow: `campus_flow` with the grid connected, `island_flow` with it out. An island without a grid-forming source is not acceptable; an island without island data is not judged.
4. Judge: 100 % of rating, and the voltage band the campus study uses (`campus_taps.voltage_bands`).
5. Not acceptable: the smallest cut that makes it acceptable. `campus_milp.sensitivities` gives the linear model and HiGHS solves it, non-critical load first. The AC load flow then confirms the cut, up to 5 rounds. No confirmation: not judged.

The linear step only proposes a cut. The AC load flow always decides.

### 4. No double counting

Each physical branch is in exactly one place:

| Branch | Counted by |
|---|---|
| Import Link and the transformer it stands for | the simulation (a unit); never enumerated |
| Feeder to a must-stay-on bus with units of its own | the simulation (`sampled`) |
| Any other feeder in the campus file | the enumeration; `compose` skips it |
| Feeder without a counterpart in the campus file | `compose`, as today |

An hour that is short for both reasons counts once. The deterministic N-1 check stays a separate check and adds no hours. When one Link stands for several campus transformers, each transformer uses its own data, and the result says that the Link's rate was not used.

### 5. Outage data for branches

- First the user's own value on the element, then the library row, marked **assumed** (SOURCE-FLAG-1).
- The library is `bop.BOP_LIBRARY`: it has the transformer and the switchgear. A cable row (per km) and a cable termination row are new, with a public source.
- No value: the branch is named as "without outage data", and is not silently taken as perfect.

### 6. Battery and chronology

- The state of charge comes from the simulation. A cut leaves more energy in the battery than the simulation assumed, so later hours are on the safe side.
- The unsafe case is a branch that limits **charging**. The first version detects it and moves the hours that depend on it to not judged. A later slice feeds the limit back and simulates once more.

### 7. Network data

- One source: the campus file, the only place with impedances and ratings. It must match the current solve; GridSpine 02 builds that check, and this work uses it.
- No campus file, or an out-of-date one: no load flow. The figure stays as today, with the step 1 sentence.
- After reinforcement, the invested campus is used (GridSpine 17).

### 8. Staged projects

Judged per period, with that period's units, branches and ratings. The dispatch, the hours and the verdict stay per period (STAGED-OUTAGE-1).

### 9. Readers

| Reader | From which slice |
|---|---|
| Study certificate and verdict, report, chat, workbook | S4 |
| Finance (cost of lost load) | S4, through the study figure |
| Monte Carlo panel | S4, when the project has a current campus file |
| Search loops, capacity credit, COPT | not in this plan; they keep the step 1 sentence |

The result stores the campus file, library, outage data and voltage profile it used. A change to any of them marks it out of date.

## Slices

Each is one PR, about 1,500 lines or fewer.

| # | What | Review |
|---|---|---|
| S1 | The sentence: every reliability result says that no load flow is run | GK A2, UX |
| S2 | gridspine: judge one state (sections 3.1 to 3.4), with the island case | GK GridSpine |
| S3 | gridspine: the smallest cut, AC-confirmed (3.5). Benchmark test | GK GridSpine, GK A2 |
| S4 | Backend: states, probabilities, bound, no double counting, study and readers. Then the UI as its own PR | GK A2, UX |
| S5 | Limits on charging fed back into the simulation | GK A2 |
| S6 | Remedial actions, on request, with before and after. Each action is an input with a source label; an unconfirmed one never counts silently | GK GridSpine, UX |
| S7 | Smallest reinforcement, on request, from the existing search (`campus_invest`), with cost and the re-checked reliability | both, UX |

## Validation

1. **Brute force.** A 4-bus net with 3 units and 4 branches: every state enumerated in the test, by code that does not import the module. LOLE and EENS equal to 1e-9 with full coverage; inside the bound when stopped early.
2. **Published benchmark, RBTS composite, constant 185 MW peak.**

| | Probability of load loss | Expected MW lost |
|---|---|---|
| Published, full enumeration of 2^20 states ([arXiv 2510.09420](https://arxiv.org/abs/2510.09420)) | 0.94752 % | |
| Published, same system ([arXiv 2506.23649](https://arxiv.org/abs/2506.23649)) | 0.94739 % | 0.11676 (unit not stated there; read as MW) |
| Prototype, linear flow, smallest cut | 0.97634 % | 0.12005 |
| Prototype without line limits | 0.94731 % | 0.11672 |
| Generation only | 0.83416 % | |

   The prototype's branch data were typed from memory. The gap of 3 % comes from states with one line 1-3 out, so it hangs on that line's rating. The data must come from the original 1989 paper before the test is written. If the gap stays, the test does not get a wider tolerance; the cause is found first.
3. **By hand:** two parallel transformers at 60 % each, one out, gives 120 % and a cut the test computes on paper; the same pair at 45 % is acceptable.
4. **Unchanged:** a project without a campus file gives byte-identical figures.
5. **Run time:** data-centre template at most 60 s on top of the study, the staged one at most 180 s, measured in the PR.

## Open questions

Answered by the owner on 22 December, relayed by the coordinator:

1. **Assumed outage data for cables and transformers** count in the certified figure, marked assumed, with the network's share shown separately.
2. **States the load flow cannot judge** widen the upper end of the range. They can hold back "Certified" and never cause a fail alone.
3. **A site without a current campus file** keeps its verdict, plus the sentence that no load flow was run. It is never called validated by all engines.

For the gatekeepers:

4. AC for every state instead of linear first (section 3): agreed?
5. Branches by exact probability instead of draws (section 1): agreed?
6. Reactive power and taps in an outage state: held as before the outage, as `solve_cases` does for N-1? Or may on-load tap changers and inverters act?
7. The dispatch order in 3.2. Is "grid first, then running units" right for a site that self-supplies?
8. An island without a grid-forming source counts all its load as lost. The simulation today counts that hour as supplied when enough units run, so this will raise LOLE on such sites.

## Risks

- **Results get worse for some sites.** That is the purpose, but certificates can change; S4 lists each template's figure before and after.
- **E4-04 and this work use the same upper end of the range.** One function must own it.
- **Common causes between branches** (two cables in one trench) are not modelled; the result says so.
