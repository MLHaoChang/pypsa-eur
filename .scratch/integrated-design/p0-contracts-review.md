<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Review of P0's contracts, planning lead, 22 December 2026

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
