<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Integrated design: split into packages

Draft for the coordinator, 22 December 2026, before the spec. What exists: `state.md`. No engine package starts before its plan has the gatekeeper's GO.

## The design in five decisions

1. **The study chain becomes the integrated run.** `study_chain` is opened to every template and gets the stages *baseline* and *compliance*. `feedback.run_feedback` stays the outer loop: plan, checks, limits, plan again. No second chain.
2. **The plan step becomes a search over real units.** A cost solve proposes the cheapest set of units; the outage simulation judges it; a miss rules out that set and every smaller one; repeat. The first set that passes is the cheapest, proven for the offered units.
3. **One set of outage draws for all candidates.** Every offered unit gets its own outage history once; a design uses its part of it (`mc.simulate(exclude=…)` does this already). Differences between designs then come from the design.
4. **Cheap check first.** The network can only add shortfall. A set that misses without load flow is out; only a set that passes gets the load flow of its outage states.
5. **A failed grid check never rules out larger sets.** Fault level or voltage can get worse with more assets, so it rules out that one design, or sets the limit the check names.

**Tried** (`repro/joint_search.py`, generators and batteries, no load flow, 4,000 draws): on the data-centre and the microgrid template the search found the same design as trying all 49 combinations, for goals of 10, 3, 1 and 0.3 h/yr, with 1 to 14 simulations. All 49 took 7 to 8 s.

| Data centre | Upgrade | Cost per year | Shortfall |
|---|---|---|---|
| Today | none | 0 | 16.4 h/yr |
| Goal 3 h/yr | 2 generators of 5 MW | EUR 0.60 million | 2.6 ± 1.8 h/yr |
| Goal 1 h/yr | 4 generators of 5 MW | EUR 1.20 million | 0.6 ± 0.6 h/yr |

These are method figures, not results: the unit size of 5 MW is mine, and the ranges show that 4,000 draws do not yet settle either goal.

## Packages

| # | Package | Main files (new files in **bold**) | Needs | Review |
|---|---|---|---|---|
| **P0** | **First slice**, below. Fixes the shared records | **`services/integrated_design/`** `contracts.py`, `flow.py`; `study_chain/record.py` | - | GK A, GK B, UX |
| P1 | Goal: what is minimised, several reliability goals, sustainability, limits, proposed defaults with source | `reliability_goal.py`, `study_chain/basis.py`, `SolverConfig` fields | P0 | GK A, GK B |
| P2 | Reliability of a design: outage frequency, outage hours of the critical load, share per outage type, common cause and maintenance inside, batteries that fail | **`adequacy/design_reliability.py`**, small changes in `mc.py` | P0, E4 fixes | GK A |
| P3 | Judge one outage state by load flow, and the smallest cut (network plan S2, S3) | **`gridspine/static/outage_state.py`** | - | GK GridSpine |
| P4 | Load flow of outage states in the reliability figure (network plan S4) | **`adequacy/network_states.py`** | P2, P3, GS 02 | GK A |
| P5 | Offered units: size, cost per purchase year, failure rate, common-cause share, fade, each with source | **`integrated_design/candidates.py`**, defaults pack, campus library, `bop.py` rows | P0 | GK A, finance |
| P6 | Joint search, curve and knee, value of each asset and goal, blocking goal and nearest reachable value | **`integrated_design/search.py`**, **`solver/unit_choice.py`** | P2, P5; P4 for the certified figure | GK A |
| P7 | Compliance on the final design with its control strategy; failed check to limit or remedy | **`integrated_design/compliance.py`**, `control_strategy.py`, `campus_island_cuts.py` | P0, GS 02, 03, 17 | GK GridSpine |
| P8 | Chain for every template; background job; the "validated" rule | `study_chain/*`, `run_profiles.py` | P0, #3059 merged | GK B |
| P9a | Goal setup, Guided and Expert | `hubDesign/cards/GoalCard.tsx`, `components/reliabilityGoal/` | P1; UX first | UX |
| P9b | Result page: baseline beside upgrade, curve, compliance | **`pages/results/integrated/`** | P0; UX first | UX |
| P9c | Report, workbook, chat, finance | `reports/chapters.py`, `results_workbook/`, chat fragments | P6, P7 | GK B, UX |
| P10 | Staged projects: purchase years and fade in the search and the simulation | `search.py`, `design_reliability.py` | P6 | GK A |
| P11 | Site types without an electric load goal: hybrid plant, hydrogen, ammonia; then a heat template | **`adequacy/product_reliability.py`**, templates | P2 | GK A |
| P12 | Independent tests: small network by brute force, RBTS with sourced line data | tests only | P0 | GK A |

## Order

- **Now, in parallel:** P0, P3, P12 (starts with sourcing the 1989 line data), and the UX design for P9a and P9b.
- **After P0 merges:** P1, P5, P7, and P2 once the E4 fixes are on master. P8 once #3059 is merged.
- **Then:** P4 and P6 in parallel, P9a and P9b.
- **Last:** P9c, P10, P11.

At most six builders at once. Only P0 changes `contracts.py` before it merges; after that a change to it goes through me. `mc.py` belongs to the E4 session until its PR merges, then to P2. `search.py` belongs to P6, then P10. `study_chain/` belongs to #3059, then P8.

## P0, the first slice

**Template:** data centre, single period. It is the only one with a chain, a goal, a control strategy and a campus with transformers. The microgrid comes second, because it needs the island load flow.

What the user sees, on one page in Results:

1. **Goal:** lowest capex, at most 3 h/yr (the template's proposed value, marked assumed).
2. **Baseline:** shortfall without upgrades.
3. **Upgrade:** the cheapest units of the two kinds the template offers (generator, battery), and the curve from the search.
4. **Compliance:** the campus study on exactly that design, with its checks listed.
5. **Verdict:** in this slice always "not validated", with the reason: no load flow of the outage states yet.

It uses existing engines only and changes none of them. Two PRs: backend with stored result and route, then the page after UX.
**Done when:** the result names one design version for steps 2 to 4; changing the load marks all of them out of date; the test finds the brute-force optimum; run time is measured.

## Interfaces with running fixes

| Session | What P-packages need from it |
|---|---|
| Reliability E4 | `step_h`, float64 capacity, one function for the upper end of the range |
| Search loops, stopped solves | a stopped solve is never a result; status words `search_version`, `proof` |
| Sizing loop | the rounded-up transformer stays in the cost |
| Campus file follows the solve | campus rebuilt from the final design; needed by P4 and P7 |
| Microgrid | none for P0; P11 and the second template |
| Source labels | the label format for every row in `contracts.py` |

## For the owner

**What does "without upgrades" mean for the baseline?** The data-centre template already contains four generators and a UPS; the microgrid's normal cost solve adds a battery only because it saves fuel.

1. **As first dimensioned (recommended).** What the site has, plus what it needs to serve the load when nothing fails. Shows what reliability costs on its own.
2. **Exactly as it is today.** Only existing assets. Fits an existing site; a new site may not even serve its load.
3. **Bare site.** Grid connection and load only, existing generators, batteries and UPS taken out. Shows the largest effect, but describes a site nobody has.

The choice can stay a setting; the answer sets the default.
