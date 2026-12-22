<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Integrated design: split into packages

Approved by the coordinator on 22 December 2026, changed the same day for ALL-TEMPLATES-1. What exists: `state.md`. No engine package starts before its plan has the gatekeeper's GO.

## The design in five decisions

1. **The study chain becomes the integrated run.** `study_chain` is opened to every template and gets the stages *baseline* and *compliance*. `feedback.run_feedback` stays the outer loop: plan, checks, limits, plan again. No second chain.
2. **The plan step becomes a search over real units.** A cost solve proposes the cheapest set of units; the outage simulation judges it; a miss rules out that set and every smaller one; repeat. The first set that passes is the cheapest, proven for the offered units.
3. **One set of outage draws for all candidates.** Every offered unit gets its own outage history once; a design uses its part of it (`mc.simulate(exclude=…)` does this already). Differences between designs then come from the design.
4. **Cheap check first, full check for the result.** The search without load flow only sorts candidates. Every candidate that could still be the cheapest gets the full outage simulation with load flow of every state it reaches. It runs from the cheapest upwards until one passes: time allows one design on every site type, about two on a staged island (`branch-outages.md`, calculated). Without batteries the network can only add shortfall, so a miss without load flow is final. With batteries that is **not proven** (an earlier cut leaves more energy for later), so a miss within a calculated margin also gets the full check (rule in issue 08, condition 8).
   Candidates are compared on the same draws, the same branch states and the same checked set, never on the upper end of the range (second pass P5). The upper end decides only whether a design is certified.
5. **A failed grid check never rules out larger sets.** Fault level or voltage can get worse with more assets, so it rules out that one design, or sets the limit the check names.

**Tried** (`repro/joint_search.py`, generators and batteries, no load flow, 4,000 draws): on the data-centre and the microgrid template the search found the same design as trying all 49 combinations, for goals of 10, 3, 1 and 0.3 h/yr, with 1 to 14 simulations. All 49 took 7 to 8 s.

| Data centre | Upgrade | Cost per year | Shortfall |
|---|---|---|---|
| Today | none | 0 | 16.4 h/yr |
| Goal 3 h/yr | 2 generators of 5 MW | EUR 0.60 million | 2.6 ± 1.8 h/yr |
| Goal 1 h/yr | 4 generators of 5 MW | EUR 1.20 million | 0.6 ± 0.6 h/yr |

**These leave out the site transformer** in front of the critical load. With it, generators and batteries alone never get below 44 h/yr (P0's finding, `state.md`). These are method figures, not results: the unit size of 5 MW is mine, and the ranges show that 4,000 draws do not yet settle either goal.

**Limits of this test:** two kinds of units, one week of hours, no network. More units never made the shortfall worse in these 98 cases. That is a test, not a proof: the search checks it as it runs and tries every set if it fails.

## Owner decisions that came in after the first draft

- **ACCURACY-FIRST-1:** a simplification needs missing data or a measured run time above the limit. The spec carries a table of all of them. The final run uses a full year and AC load flow.
- **RUNTIME-24H-1:** up to 24 h for the whole chain. A long run is its own job, resumes after a restart and never changes a result by a time limit. A quick estimate is offered and labelled as one.
- **SWITCHING-1 and SWITCHING-2:** switches that exist in the electrical model count in the base figure, within interlocks and fault level. A remote switch that works causes no outage (its time is shown, not counted); a manual one interrupts for its minutes unless a UPS or battery bridges it; a failed one gives no relief. Shifting output between running units is shown separately. The campus file has no such switches today.
- **SWITCHING-3** changes that for load without a UPS or a battery that takes over without a gap: there the time of a remote switch counts too, as hours, energy and one event, above the load's ride-through limit. Short and long interruptions are shown apart.
- **BASELINE-1:** "without upgrades" means as first dimensioned: what the site has, plus what it needs to serve the load when nothing fails. "Exactly as it is today" and "bare site" stay selectable.
- **ALL-TEMPLATES-1:** every site type gets the whole chain, not only the data centre. See the next section.
- **GOAL-REACHED-1:** the result has two separate words. "Reliability goal reached" is the answer of the outage simulation; "validated" is only for the full run, load flow of the outage states and grid checks included. "Certified" is no longer used.
- **OUTAGE-DATA-1:** the data centre's site transformer and the microgrid's hospital feeder get published failure data with their source. Own builder, "Sourced failure data in the templates". Every earlier figure that counts one of them is out of date once it merges.
- **PRODUCT-GOAL-1:** hydrogen, ammonia and concentrate: deliver 99 % of the contracted yearly amount, from own production, marked assumed, changeable. It holds in every period.
- **HYBRID-GOAL-1:** hybrid plant, 97 % of the energy it would deliver with no failures, assumed, changeable. The reference is fixed on the baseline as first dimensioned.
- **ISLAND-DATA-2:** electrical model there, no island data: hours with the grid out raise the upper end of the range; the page offers to enter the data.
- **OUTAGE-DATA-2 and -3:** transformer 18.1 h/yr, no spare; hospital feeder 1 km, 1.9 h/yr; the grid connection's 0.2 % gets published data in seven templates in the next PR.
- **BATTERY-RELIEF-1:** a battery relieves an overloaded branch only with a stated automatic control; else it is held and its help is shown beside the result.
- **BATTERY-RELIEF-2:** the same rule at the grid connection. The owner sees a before and after list of existing figures, all templates, before anything of it merges (issue 31).
- **REAL-RATE-1:** sizing and finance use the same rate; fixed first, own PR, before and after for all nine templates to the owner (issues 06, 15).
- **REAL-RATE-2:** old projects get the corrected rate when opened; old results stay visible, marked out of date. A design result of the integrated design is marked the same way.
- **MONEY-YEAR-2 and -3:** all 2025 costs (purchase, yearly fixed upkeep, grid equipment) converted to the project's money year at the case's 2 % escalation, assumed. Issue 29.
- **GENERIC-1:** the engine takes facts, never a template name. Package G, inventory and split in `generic.md`.

## Every site type

| Site type (template) | What the goal counts | Grid | What it lacks today | Slice |
|---|---|---|---|---|
| Data centre, single and staged | hours and energy of load not served; outages of the critical load | connected | see `state.md` | P0, then staged in P10 |
| Microgrid, single and staged | the same; the hospital by itself | island; the sea cable is taken as not delivering | chain, island load flow, a second hospital feeder on offer | **T1** |
| Hybrid plant | export delivered, 97 % of what the baseline would deliver without failures (MWh lost beside it) | connected, exports | goal, chain; no transformer in the draft, no island data, no cable in the library for its connection | **T2** |
| Hydrogen, single and staged | hydrogen delivered, share of the contracted yearly amount (t lost and hours below the contract beside it) | connected, seamless island | goal, lost hydrogen in the simulation, chain | **T3** |
| Ammonia, staged | ammonia not delivered, as hydrogen | connected | as hydrogen, with electrolyser, store and tank; no island data | **T4** |
| Concentrator, staged | load not served; concentrate not produced through the ore stockpile | connected | plain solve not finished in 85 s here; no island data | **T5** |
| Heat | heat not served | - | the template itself | **T6**, after the template |

**Done rule for every package.** Its PR and its issue carry one table with these templates as rows: *works* (with the test), *does not apply* (with the reason) or *missing* (with the issue). A package that works only on the data centre is not done.

**What `contracts.py` must be able to say before its GO,** although P0 fills it for the data centre only:

1. A goal has a **subject** (all load, critical load, a product, export), an index (hours, energy or amount, events per year), a unit, a value and a source. Several goals at once. An index that has no meaning for a subject is refused, not 0.
2. A product goal names its product, unit and contract, and whether a store may bridge it.
3. The grid is connected, connected with export, or absent. "Absent" is not "failed".
4. Every figure is per investment period, with one period as the normal case, plus the weight of the period. A goal holds in every period; no average over periods.
5. The campus may have no transformer, no campus file or no island data. Each is a reason in the result, never an empty table.
6. The baseline names which of the three meanings was used.
7. A figure has a mean, a range, the covered share, causes kept apart (N14) and "assumed" inputs. "Not judged" and "not run" are states of their own.
8. An offered unit can be energy, electrical, conversion or storage equipment, with size step, cost per purchase year, failure data and common-cause group.

## Packages

One issue per package in `issues/`, spec in `spec.md`. Where a row below differs from its issue, the issue holds.

| # | Package | Main files (new files in **bold**) | Needs | Review |
|---|---|---|---|---|
| **P0** | **First slice**, below. Fixes the shared records, for all site types | **`services/integrated_design/`** `contracts.py`, `flow.py`; `study_chain/record.py` | - | GK A, GK B, UX |
| **G** | One engine for every site type: site description, guard test, refactors G0 to G7 | `generic.md`; **`services/site_facts.py`** | G0, G1: - | GK A, GK app, UX |
| P1 | Goal: what is minimised, several reliability goals, sustainability, limits, proposed defaults with source | `reliability_goal.py`, `study_chain/basis.py`, `SolverConfig` fields | P0 | GK A, GK B |
| **P2a** | Outage frequency and outage hours of the critical load from the drawn paths, with a rate per outage state | **`adequacy/outage_frequency.py`**, small changes in `mc.py` | E4 fixes | GK A |
| P2 | Reliability of a design: share per outage type, common cause and maintenance inside, batteries that fail | **`adequacy/design_reliability.py`**, small changes in `mc.py` | P0, P2a, G4 | GK A |
| P3 | Judge one outage state by load flow, and the smallest cut (network plan S2, S3) | **`gridspine/static/outage_state.py`** | - | GK GridSpine |
| P3b | Switching in the outage state: every allowed position, before and after | `gridspine/static/outage_state.py` | P3, **switch data** | GK GridSpine |
| P4 | Load flow of outage states in the reliability figure (network plan S4) | **`adequacy/network_states.py`** | P2, P3, GS 02; P3b for sites with switches | GK A |
| P5 | Offered units: size, cost per purchase year, failure rate, common-cause share, fade, each with source | **`integrated_design/candidates.py`**, defaults pack, campus library, `bop.py` rows | P0, G4 | GK A, finance |
| P6 | Joint search, curve and knee, value of each asset and goal, blocking goal and nearest reachable value | **`integrated_design/search.py`**, **`solver/unit_choice.py`** | P2, P5; P4 for the certified figure | GK A |
| P7 | Compliance on the final design with its control strategy; failed check to limit or remedy | **`integrated_design/compliance.py`**, `control_strategy.py`, `campus_island_cuts.py` | P0, GS 02, 03, 17 | GK GridSpine |
| P8 | Chain for every template; background job; the "validated" rule | `study_chain/*`, `run_profiles.py` | P0, G3, #3059 merged | GK B |
| P8b | Long run: own process, progress and time estimate, saved steps, resume, cancel, memory limit | `solve_queue.py`, `solve_job_store.py`, **`integrated_design/run_job.py`** | P0, #3059 merged | GK B, Security |
| P9a | Goal setup, Guided and Expert | `hubDesign/cards/GoalCard.tsx`, `components/reliabilityGoal/` | P1; UX first | UX |
| P9b | Result page: baseline beside upgrade, curve, compliance | **`pages/results/integrated/`** | P0; UX first | UX |
| P9c | Report, workbook, chat, finance | `reports/chapters.py`, `results_workbook/`, chat fragments | P6, P7 | GK B, UX |
| P10 | Staged projects: purchase years and fade in the search and the simulation | **`integrated_design/stages.py`**, called by `search.py` and `design_reliability.py` | P2, P5; built beside P6 | GK A |
| P11 | Goals without an electric load: lost product and lost export in the simulation, with stores and tanks | **`adequacy/product_reliability.py`** | plan now; code after P1 and P2 | GK A |
| T1 | Second slice: microgrid, the same page and record as P0 | templates' run profile, tests, **`integrated_design/sites/microgrid.py`** if it needs one | P0 | GK A, UX |
| T2 to T5 | One slice per site type: hybrid plant, hydrogen, ammonia, concentrator; single, then staged | as T1 | T1, P11 (not T5's load goal), P8 | GK A, UX |
| T6 | Heat, once a template exists | - | template | - |
| P12 | Independent tests: small network by brute force, RBTS with sourced line data | tests only | P0 | GK A |

**Outside this split:** "Switches in the electrical model" (campus fields, checks, editor, library values, import and export) has its own builder. On it depend P3b, P4 for sites with switches, P5 (a new tie or transfer switch as a candidate) and P7 (fault level with the coupler closed). It needs from this plan: per switch a name, both ends, normal position, control `remote` or `manual`, minutes if manual, failure rate per year, repair time, ratings and interlocks, each with a source label. Definitions: `handoff.md`, changed condition 16.

## Order

- **Now:** P0, G0, G1, P12, the switch data (outside the split), the design of P9a and P9b, the island load flow fix, the sourced failure data, and the **plans** of P11 (written, `site-types.md` on `claude/integrated-site-types`, with GK A2 and GK GridSpine) and T1. The gaps of `state.md` that need no new engine: proposed goals for the three site types without one, falling cost per purchase year (P5's data), the concentrator's run.
- **Once E4-01 to E4-04 are on master:** P2a and P3. P3 includes the island load flow from the start.
- **After P0 merges:** P1, P7 and **T1**. G4 before P2 and P5; P2 also after P2a.
- **After #3059 merges:** G3, then P8 for every template, then P8b.
- **After P1 and P2:** P11's code, then T2, T3, T4, T5 in that order.
- **Now, beside the packages:** 23 to 28 (one builder), 29 after #3066, 30 after the sourced failure data.
- **In parallel, once P2 and P5 are in:** P4, P6, P10, then P9a and P9b. P3b after the switch data.
- **Last:** P9c, and T6.

At most six builders at once. Only P0 changes `contracts.py` before it merges; after that a change to it goes through me. `mc.py` belongs to the E4 session until its PR merges, then to P2. `search.py` belongs to P6; P10 works in `stages.py`. `study_chain/` belongs to #3059, then P8.

## P0, the first slice

**Template:** data centre, single period. It is the only one with a chain, a goal, a control strategy and a campus with transformers. The microgrid follows at once (T1).

What the user sees, on one page in Results:

1. **Goal:** lowest capex, at most 3 h/yr (the template's proposed value, marked assumed).
2. **Baseline:** shortfall without upgrades.
3. **Upgrade:** the cheapest units of the two kinds the template offers (generator, battery), and the curve from the search.
4. **Compliance:** the campus study on exactly that design, with its checks listed.
5. **Verdict:** in this slice always "not validated", with the reason: no load flow of the outage states yet. On this template every hour short of power has the grid connection out (second pass P1), so the island load flow decides the later verdict.

It uses existing engines only and changes none of them. Three PRs (GK app's 4a and 4b, confirmed):

1. Contracts, records, store and readers. May edit `study_chain/record.py` and `basis.py`, which #3059 does not touch (checked @07778f1f54984163bd466c029e4314a16ac23822). No file that #3059 changes: not `solve_queue.py`, `solve_job_store.py`, `feedback_*.py`, `routers/study_chain.py`.
2. Flow, job and routes, after #3059 is on master or on top of it. Security reviews it.
3. The page, after UX.

**Search:** every offered set is simulated, no pruning (D1). A second site transformer is on offer, price assumed. The island rule limits the search from the start; sets that break it stay on the curve, marked, and the cheapest set without the rule is shown beside the answer.
**Done when:** the result names one design version for steps 2 to 4; changing the load marks all of them out of date; the test finds the brute-force optimum; run time is measured.

## Interfaces with running fixes

| Session | What P-packages need from it |
|---|---|
| Reliability E4 | `step_h`, float64 capacity, one function for the upper end of the range |
| Search loops, stopped solves | a stopped solve is never a result; status words `search_version`, `proof` |
| Sizing loop | the rounded-up transformer stays in the cost |
| Campus file follows the solve | campus rebuilt from the final design; needed by P4 and P7 |
| Microgrid | none for P0; T1 |
| Integrated design, all other site types | plans P11 and T1 with the planning lead |
| Source labels | the label format for every row in `contracts.py` |
