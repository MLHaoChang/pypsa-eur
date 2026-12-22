<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Review of P0's contracts, planning lead, 22 December 2026

**The second round at the end is the current verdict.** Where it differs from the text above it, it holds.

Read: `contracts.py` and `p0-plan.md` on `claude/integrated-design-p0` @40b6d1d1fc149cb6d2613f2eafcd039e1734f488. I ran nothing.

**Verdict: the structure is right, NOT YET GO.** One frozen result, sources on figures, costs per unit and the strict reader stay. The changes below are needed because every site type and later package writes into these records. Checked against the eight points in `packages.md`.

## Must change before GO

| # | Today | Needed |
|---|---|---|
| C1 | One design id for all rows: the baseline and every curve point carry the id of the **chosen** design, although their units differ | Two ids. `site_id` from the input fingerprints, equal in every row. `design_id` from site plus that row's own units. Compliance must name the chosen row's `design_id`. A curve point then says by itself that no grid check ran on it |
| C2 | `Target.rule` is `<=` only | `<=` and `>=`: delivered product, renewable share, hourly matching |
| C3 | `index` and `scope` are free text; `minimise` too | Known names. Subject: all load, critical load, product, export, heat, site. An index that has no meaning for its subject is refused. `minimise`: capex or lifetime cost |
| C4 | No product | A product subject names product, unit, contract, and whether a store may bridge it |
| C5 | No period on `Target`, `Index`, cost or `Check` | `period`, None for a single period. A goal holds in every period |
| C6 | `Index` needs a value and draws above 0 | A figure can be "not run" or "not judged" with a reason and no value. Draws are optional: CO2 and costs have none |
| C7 | A range only | Also: covered share, not-judged and unchecked hours, causes with their hours (each hour once, combinations on their own line), the inputs that are assumed. Short and long interruptions as two figures |
| C8 | `settled` is a yes or no | Per target: reached, not reached, not decided (UX). "No upgrade needed" is a reached goal with no added units |
| C9 | The baseline does not say which it is | `baseline_kind`: as first dimensioned (default), exactly as it is today, bare site. A baseline row may lack units that the site has, so "units added" cannot describe it alone |
| C10 | `KINDS` | Add conversion (electrolyser, fuel cell, synthesis), UPS, and storage of a product |
| C11 | `outage_rate` without a unit | `failures_per_year` and `repair_h`, or `unavailability`; plus `common_cause_group` and the share of failures in it |
| C12 | `capex_eur`, `annual_cost_eur`, at least 0 | One currency and money year on the result. A row's yearly cost may be negative: sites with sales |
| C13 | Check states pass, fail, unknown, not run | Add "does not apply" with a reason (no grid, no transformer). The engine's own `not_rated` and `not_rechecked` need a fixed translation, never to pass |
| C14 | Compliance names no strategy and no code | The grid code and the control strategy it ran with, each with a fingerprint |
| C15 | Nothing about the site | Grid: connected, connected with export, absent. No campus file, no transformer, no island data: each a reason |

Tests to add: one hand-made result each for a microgrid, a staged hydrogen site and the hybrid plant, stored and read back. First version: P0 fills only what the data centre needs; the other fields are optional, not invented.

## P0's two questions

1. **Site transformer: (a), offer a second one as a third kind of unit,** price marked assumed. The owner named transformers among the upgrades. If the solve or the campus draft refuses a second one, tell me before you build around it. Until then the result says "goal not reached" and names the transformer.
   **First settle its failure data** (`state.md`): the template's 0.005 and 72 h have no source I could find; the library's 0.0062 a year and 336 h have one, and give 21 times less. The choice is with the coordinator. Build so that the value is an input.
2. **Island rule: (b), it limits the search.** The project itself asks for it, and the owner's concept is the least-cost upgrade "within all limits". A proposal that breaks a rule we know beforehand is not a proposal. Sets that break it stay on the curve, marked, so the user sees what the reliability goal alone would cost. The result names the limit that sets the size. The baseline is judged without the rule. Compliance still checks it on the chosen design.

## Answer to the pages session

Yes: the baseline's kind (C9) and short and long interruptions (C7) are in the record from the start. P0 may leave the short ones "not run".

## Later questions of the pages session, answered

- **C16, "reached" in P0.** Without a load flow of the outage states the first slice never says "reached". It says "not decided yet", names the range of the outage simulation, and says that the load flow is missing. "Not reached" only where it is proven: no battery on the site, and the whole range above the goal.
- **C17, up to three baselines,** each with its meaning (this extends C9). The default is required. One that was not calculated is there with its reason; P0 may fill the default only. The choice changes the "before" column, never the proposed design.
- **C18, cost of first dimensioning.** What the default baseline itself has to buy is its own line with units and cost, apart from the upgrades.
- **C7, short and long interruptions:** hours and number per year for each, plus the boundary and its source. In P0 the short row is "not judged" with the reason, never 0.

## Points on the plan

- `DESIGN_STAGES` beside the eight stages: agreed. Final say with GK app.
- Compliance in a private folder: agreed, with the sentence that a hand-edited campus file is not used.
- Drawing more batches until the range decides the goal: agreed. The rule for stopping goes to GK A2.
- Capex of the battery from the app's own finance function: agreed; the finance gatekeeper sees it.

**GK A2 (8) gave @7a8949e3 a NOT YET with 15 asks, sent to P0. They stand beside R1 to R12; where the two differ, GK A2 decides on what a figure means.**

## Second round: `contracts.py` @7a8949e3aff9c97ef670b7ff727cd2b1a9a8c3a6

Read in full; its tests pass; 27 probes run against it. **GO WITH CONDITIONS R1 to R12**, each with a test that fails without it. Build the store on it now. No further round with me unless a field here cannot be built; GK A2 and GK app check it at the PR.

**In place:** C2, C5 for figures, C6, C8, C9, C17, C18, and most of C3, C4, C7 and C15. Goal states and `validated` are checked against the figures.

| # | Accepted today (probed) | Needed |
|---|---|---|
| R1 | The baseline and every curve row carry the chosen design's id (C1) | Each row's id is made from the site, the baseline it starts from and **its own** units. The result checks each row's id against its content; compliance names the chosen row's |
| R2 | "Proven" while a cheaper set is undecided or reaches the goal; "unreachable" while another set reaches it (D2, D11) | Work the outcome out from the simulated rows and refuse one that differs. Proven: every cheaper offered set was simulated and does not reach the goal. Equal cost: a fixed rule |
| R3 | A range of 0 to 0 from draws counts as reached (D4) | Refuse a range without width when `draws` is set. A value proven exactly has no draws and says so |
| R4 | Two figures for one index and period; two limits for one target; a row without a figure for a target | One of each. A result has a figure, possibly "not judged" with its reason, for every target in every period |
| R5 | A result with no steps, or with a stopped one; "validated" with none, and with the load flow of the outage states left out | Known step names: `baseline`, `upgrade`, `outage_load_flow`, `compliance`. The first, second and last are done in every stored result. "Validated" needs all four done |
| R6 | - | `held_back`: reasons on a figure that keep a goal from reading "reached", for stored common causes and maintenance windows that are not counted (D6) |
| R7 | - | Island rule: each row names the project limits it breaks. The chosen set breaks none. `without_limits` holds the cheapest set that reaches the goal when they are ignored (D8), itself a simulated row |
| R8 | A check that passes above its limit; a check value that is a text or NaN; "does not apply" without a reason; 10^400 crashes | Every scalar is checked for type and range, every failure is a `ContractError`. A check says whether its limit is a highest or a lowest value |
| R9 | A candidate with no sources; a failure rate without a repair time | A source for each figure that is set. `failures_per_year` with `repair_h`, or `unavailability`; plus the share of failures in the common-cause group (C11) |
| R10 | A feeder and a UPS are refused as kinds | Kinds: add `feeder`, `grid_connection`, `ups`, `product_storage` (C10, C19). Subject: add heat. `minimise`: `capex` or `lifetime_cost` only |
| R11 | A negative yearly cost is refused | Allowed for a row: sites with sales. One currency and money year on the result (C12). Capex stays at least 0 |
| R12 | Causes that exceed their figure; the same pair of causes twice; a share above 1 | Refused. Each cause says whether it is sampled or from a formula (D5). A figure from draws names its confidence level; the result holds seed and engine version. Compliance names the grid code and the control strategy it ran with, each with its fingerprint (C14) |

**C16 is withdrawn.** It said the first slice never says "reached". The owner has since decided GOAL-REACHED-1 for exactly this case, and REL-NET-NOMODEL-1 keeps today's verdict with a note where no load flow exists. So: "Reliability goal reached" when the whole range is within the goal and nothing is held back; beside it "Not validated", first reason: no load flow of the outage states. The text beside "reached" says that the network inside the site can still add shortfall.

**C19 (new).** A feeder or a grid connection can be an offered unit. The microgrid's hospital has one feeder, so generation alone never reaches its goal. Every figure and verdict uses the scope of today's certificate, feeders included. The "met" of the energy-cap search is never the verdict.

**A second site transformer or feeder** counts as relief only if one alone carries the critical load. Common cause between the two is named as not counted, unless entered.

**Fingerprints (D10, GK app 3a):** the site map names at least network, settings, goal, outage inputs, baseline sizes, island file, grid code and the stamp of the reliability rule. A missing one is refused.

**Failure data:** build so that a changed template value needs no change in P0. The sourced transformer value comes from its own PR.

## Added after the second round

- **Share of a fixed reference (HYBRID-GOAL-1):** may exceed 100 %. "A share is at most 1" (R12, K11) holds only for a share of a contract (GK A2 (9)).
- **`Index.beside`, agreed with P0's new builder:** figures shown beside, never used for a target, a curve or the verdict: a battery's help against an overload (BATTERY-RELIEF-1), re-dispatch, and issue 31 (BATTERY-RELIEF-2). No rule on their direction. A stated control is a project input.
- **Units without a price, agreed:** no `capex_eur`, every sum names them. Sets with the same unpriced units compare by their known part; otherwise the known part is the least a set costs. Nothing is "proven" while a set that may cost less is open. Test: the data centre, where every set that reaches the goal has the unpriced transformer.
- **R13 (LATE-DELIVERY-1):** a product goal carries its make-up period: days, default 30, with its source.
- **Battery cost:** 973,371.9 EUR/MW from its parts, issue 06, point 2. Not calculated back.
- **UX (64):** GO for the two marks. Mark "Not validated" is never green; the reason stands below: "No load flow was run for the outages. Overloads and voltage problems inside the site's network are not counted, so the real shortfall can be higher." When something is held back, the page says what. The answer names the cost of first dimensioning when there is one.
- **UX, sets that break a project rule: no GO on the page yet.** The backend sends the rule, the set, its cost and the reason as data. States: such a set exists; none is cheaper; only sets that break the rule reach the goal.
- PR 3 needs the 22 conditions of UX (63); they are in `p0-conditions.md` on `claude/integrated-design-p0`.

## PR #3098, records @fc8bf6b284ab556fd1c6876be754adc66c7a2cd3: planning lead (5)

`contracts.py` read in full; ten probes run. **Fits the spec; no change asked before the fields are fixed,** except what GK A2 says to its point 19. `Index.beside` stays in (answer A).

Probed: hours with the grid out widen the bad side only, 2.0 (1.8 to 42.3) against 3 reads "not decided"; a range that does not hold them is refused; a figure beside changes no state; a share of 1.02 of a fixed reference is accepted.

Open, none blocks this PR:

1. **Point 19** (each figure says how the battery was treated) has no field that I found. GK A2 decides whether `beside` and `assumed` are enough.
2. **"Validated" can never appear as the spec stands.** K5 blocks it when anything left out can make the figure worse. The spec's full run still names such things: a breaker that fails to open (0.015 h/yr), voltage dips, independent outages. Probed: one such line and "validated" is refused. The first slice always says "Not validated", so nothing changes there. Question below. A looser rule later leaves stored results readable.
3. **Staged projects (issue 15)** rank by the discounted investment with base year, rate and money year named (issue 06, point 4). The records rank by the plain sum. For one period both are the same. Issue 15 adds optional fields.
4. **Renewable share and hourly matching** are not in `INDICES`. A new index is a new row there, when an engine can judge it (issue 03, condition 5).

### GK A2 (12), 22 December

- **Point 19:** `beside` and `assumed` are not enough. Each figure gets its own field for how the battery was treated; a missing statement is refused. P0 adds it; "fields fixed" follows after a check of the new head.
- **"Validated":** option A below, on four conditions.
  - a. A sized effect is added to the upper end, with its own upper value, as a line apart from the draws. The goal is judged on the raised end: 2.99 + 0.015 against 3 is not reached. Separately for hours, energy and number of outages; a size for hours only is no size for the others.
  - b. The list of effects without a size is fixed in code, the same for every project: limits of the method, such as voltage dips. A run cannot add to it.
  - c. Anything this run left out still refuses the word: a missing input, a unit without outage data, a capped search, states not judged, a step not run, a stated common cause not counted. "Outages are independent" is on the fixed list only where no common-cause group is stated.
  - d. The list stands in the same place as the word on every page, report and export.
- **One week repeated for a year refuses the word** (c), unless nothing in the model changes over the year; the code checks that on the inputs, the user cannot declare it.
- **An overload without data on schemes and relays** refuses it only when an outage state really overloads a branch with load behind it that the goal counts.
- **Library and assumed rates and prices** do not refuse it; "assumed" stands beside the word. A missing rate refuses it.
- **Either way:** no refusal when on the fixed list; with a size, its bad side goes to the upper end; left out by this run, it is c.
- **Breaker that fails to open:** sized. A size made of library values marked "assumed" counts for condition a when the chance and the hours both have a library row, with "assumed" at that line. So 0.0152 h/yr (19 branches) goes to the upper end. Only an effect without any library value stands on the fixed list.
- **Example for the owner:** yes, checked by hand by GK A2 (12), with "made-up" at the 0.1 and the sentence about the one modelled week.
- **Options:** A accepted. B correct but not reachable. C correct and never appears. D refused: a known gap that breaks the goal would still read "Validated".

**What A means for the shipped templates** (built and counted on 22 December): seven have one modelled week, with loads that change by the hour, the concentrator 1,030 time steps a period, only the hybrid plant all 8,760 hours; that one lacks failure data for wind and solar (issue 30). So none gets the word as shipped. The data centre needs a year of load and weather, and a failure rate for its rooftop solar. The concentrator's steps are one window of 1,030 hours in a row, scaled to the year, so it refuses the word like a repeated week (issue 32).

### Question for the owner: DECIDED for A, VALIDATED-1, 22 December. The rule is in `spec.md`, Verdict

When may the page say "Validated"? As the records are built, everything left out must be able to make the figure only better. The full run still leaves out things that can make it worse, or move it either way (one week repeated for a year).

**The first draft's example was wrong.** It took one added generator, 2.6 h/yr. The full run counts switchgear faults (issue 07, condition 4), and with two shared switchgears that design has 3.2 (3.0 to 3.4) and does not reach 3 h/yr.

**Hand case:** data centre, goal 3 h/yr, second transformer and two generators, two shared switchgears counted: 0.8 (0.7 to 0.9) h/yr. Assume that the load flow of the outages is run and every grid check passes.

| Left out | Size | Checked by hand |
|---|---|---|
| Breaker that fails to open | about 0.015 h/yr for 19 branches; this site has fewer | 19 x 0.02 = 0.38 faults a year, so about 0.04 h per fault. That is the library's 1 % chance and 4 h, both assumed; the chance has a published check (issue 07, condition 4) |
| One event that takes both transformers | unknown | if 5 % of the failures did (made-up share): 0.05 x 18.1 = 0.9 h/yr |
| Voltage dips | unknown | - |

| Option | This case | Consequence |
|---|---|---|
| **A. Add the known sizes, list the rest (recommended)** | 0.9 + 0.015 = 0.915, within 3: "Validated", with the two unknown gaps listed and the room left, about 2.1 h/yr | The word can be reached. A gap larger than the room left would make it wrong |
| **B. Every gap needs a size first,** from a source or entered by the user | "Not validated" until shared causes and dips have a number; with 0.9 and, say, 0.1 for dips 1.9, "Validated" | Safer word. The user has to enter numbers that are often unknown |
| **C. As built** | "Not validated" | No project gets the word until all of it is modelled |
| **D. Four conditions only,** gaps listed without adding them | "Validated" | Simplest. A design at 2.99 would pass with a known gap of 0.015 |

For A: what can move the figure either way (library values, one week repeated) is listed the same way and does not block.
