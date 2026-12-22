<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# P0, integrated design: state at the second hand-off (22 December 2026)

Read this section first. The sections after it are older; where they differ, this one and `p0-conditions.md` hold.

**Built, no PR, not reviewed on this head**

| File | What | Tests |
|---|---|---|
| `contracts.py` | shared records for all nine templates | 57 pass. GK A2: not yet, K1 to K15. Lead: GO with R1 to R12 |
| `reliability.py` | shortfall of one set of units, common draws | in `test_integrated_design_reliability.py` |
| `candidates.py` | units on offer, second transformer included | same file |
| `search.py` | cheapest set that reaches the goal | `test_integrated_design_search.py` |

Mutation checks were stopped early and are to be run again after the rebuild. Not started: compliance, flow, stage records, store, route, job, page, release note, `prepush.sh`, mp-code-review.

**Next, in this order**
1. PR 1: K1 to K15 and R1 to R12 in `contracts.py`, one failing test each first; then `DESIGN_STAGES` in `study_chain/record.py`, store and readers (`p0-verdict-app.md`). Then ask GK A2 (8), GK app (7) and the lead (3).
2. PR 2: `reliability.py`, `candidates.py`, `search.py`, flow, compliance, job, routes.
3. PR 3: the page.

**To change in what is built (D1, D3)**
- `search.py` uses a shortcut (a miss rules out smaller sets). GK A2 and the lead both want every set simulated. Remove `_shortcut` and `worse_seen`, and simulate all sets.
- It doubles the draws until the range decides. D3 wants a fixed number of looks that share the 5 %, then the chosen set again on fresh draws, tested over 300 seeds.
- The island rule becomes a limit of the search, with the cheapest set without it shown beside.
- `candidates.py`: capex source says "the project's own cost inputs" with kind `user`; a template's value should carry the template's own provenance.
- `annual_cost_eur` and the outage figures: name the rate as unavailability (K14).

**Exact feeder part (for D3 and the lead's question on draws).** The transformer's outages are still drawn, but the hours the draws cut the bus off are replaced by their exact expectation (a control variate, `reliability.py` module text). Same draws, 20,000, template's old transformer value: 62.2 (60.2 to 64.2) h/yr with no upgrade, where the plain simulation gave 62.3 ± 6.4; 43.9 (43.8 to 44.4) with two generators, where it gave 44.0 ± 6.1. So a rare long transformer outage no longer widens the range, and 20 times the draws may not be needed. Not yet shown to GK A2.

**First run of offer and search** (`repro/p0_search.py`, goal 3 h/yr, old transformer value; do not quote in a PR, the value is being replaced): second transformer and one 10 MW generator, 2.1 (1.7 to 2.5) h/yr, 40,000 draws. The microgrid runs too: its hospital feeder alone gives 87.6 h/yr and has no transformer to double, so the goal is not reachable with what is offered (C19: feeders as offered units). The hydrogen hub was stopped after 115 s: up to 40 battery units of 5 MW make many slow sets, so "every set" needs a measured limit there.

**Traps**
- PyPSA's own upfront cost of a battery is 1.11 m EUR/MW, worked back with one lifetime; the inputs give 0.97 m. `upfront_per_mw` uses the inputs.
- `mc.simulate` advances the seed object it is given: make a new one per call.
- `loop_scope`'s note says feeders are not drawn; in `reliability.py` they are, so that note is dropped.
- The study's certificate also draws the grid behind the connection (`mc_zonal`); this one takes the connection as one unit. Name it as left out.

**Contacts:** page design head `claude/integrated-design-pages` @e094418a; shared "no load flow" wording session_01G7qCumEWL6uxoewXbGNF6E; UX conditions are in `p0-conditions.md`; lead (3) session_01G7qCujLQEB3Fe12NXfvBLA; GK A2 (9) session_01G7qCukdbN2Nh6x9EkoRnRp (K1 to K15 stand); GK app (7) session_01G7qCuje3dK4SLk9ZUMaGsH; UX (64) session_01G7qCuiSTqehPvM8WzCxDBb; transformer data session_01G7qCunWEucwtLnig6wjHCt (asked for the value and the date, no answer yet); package G session_01G7qCunkMUNMvovjRWvqegJ (its field names wait for our answer); #3059 session_01G7qCumLuZ17r3wJXkyysNH; source labels session_01G7qCujyeqDQWKBnjSUoCcv (told, no answer).

---

## Older: P0, first slice: proposal and hand-off

22 December 2026, on master 05ac647b. Branch `claude/integrated-design-p0`. No PR yet.
Status: `contracts.py` and its tests are written (27 pass). Nobody has reviewed them. `flow.py`, the stage records, the route and the page are not started.

## Two findings that change the slice

**1. With the site transformer counted, generators and batteries cannot reach 3 h/yr.** The spec's table left it out ("no feeders"). The reliability study's certificate counts it: one transformer feeds the critical load, unavailability 0.005, repair 72 h. Same engine, 20,000 draws, units of 10 MW and 5 MW (`repro/p0_feeder.py`):

| Upgrade | Without the transformer | With it |
|---|---|---|
| none | 18.5 ± 2.0 h/yr | 62.3 ± 6.4 h/yr |
| 1 generator | 3.0 ± 0.7 | 46.8 ± 6.2 |
| 2 generators | 0.18 ± 0.12 | 44.0 ± 6.1 |
| 4 generators, 6 batteries (all offered) | 0.00 | 43.9 ± 6.1 |

**2. The template's own settings demand far more generators than the goal does.** `solver_config.json` has `island_constraints: true` (critical load for 24 h with one generator out). With it the cost solve builds 36.7 MW of `genset_new`. "Builds nothing" in `state.md` holds only with default settings. A design of 20 MW is infeasible under that rule (`repro/p0_island_rule.py`).

## Open questions (sent to the lead)

1. **Transformer.** (a) Offer a second site transformer as a third kind of unit in P0 (recommended: otherwise the goal can never be reached on this template). The simulation already takes two feeders for one pocket. Price: the campus library stops at 40 MVA for 33/11 kV, so an 80 MVA price is assumed. (b) Generators and batteries only: the result says "goal not reached", names the transformer, and shows the supply-only figure beside it.
2. **Island rule.** (a) A row in the compliance step, "the project's own island rule: fail" (recommended; P7 turns it into a limit). (b) A limit inside the search: least 4 generators of 10 MW.

## Contracts (`services/integrated_design/contracts.py`)

- `Result`: design, goal, candidates, baseline, upgrade, compliance, steps, verdict, left out. It cannot be built when two steps name different design versions, or when compliance is not of the chosen units.
- `DesignVersion.id` is made from the fingerprint of every site input plus the units added, and is checked on reading.
- Room for later: indices by name, scope and counted outage types; several targets; `stage` per candidate; `KINDS` with transformer, cable, switchgear, reactive, switch. A test builds such a result.
- Source label: `Source(kind, text)`; kind is one of the study chain's five provenances or `calculated`. The source-label session was not running; tell it.

## Plan for PR 1 (needs GO from GK A2 and GK app)

- **Stage records.** `record.py` gets `DESIGN_STAGES = (baseline, upgrade, compliance)` with their own upstream map. `validate`, `build_record`, `evaluate` take them; the eight stages, their gates, chat enums and Guided rows stay as they are. Same store, same writer (`record_stage`), so no second chain. The result is stored under the same `study_chain` key in the same write (`record_stage(also=...)`), so Save-As carries it.
- **Pins.** The network fingerprint covers network and solver settings, not the goal, not `island_config.json`. The goal is pinned as the `availability` criterion (add the design stages to `basis.STAGE_CRITERIA`); the island file and the campus library as file digests (`front_runner.study_basis` has them), a new optional `inputs.files`.
- **Baseline.** Dispatch solve with all candidates removed and the island rule off. Infeasible: least-cost solve, rounded up to whole units. Then the outage simulation with feeders.
- **Unit sizes.** Generator 10 MW, from `island_config.json` `genset_new.unit_mw`, assumed. Battery 5 MW, assumed. Not offered and named: the smoothing battery (no hourly discharge credited).
- **Cost.** Goal is lowest capex, so rank by capex and show yearly cost beside it. `genset_new` has `overnight_cost`; `bess_new` has only a yearly `capital_cost` (95,627 EUR/MW), so its capex must come from the app's own finance function. Not looked up yet.
- **Search.** One maximal fleet; every offered unit is its own unit with its own outage history (`mc.simulate(exclude=, exclude_storage=)`). Cost order; a miss rules out every smaller set; if a larger set comes out worse, try every set. Compare on the mean of the same draws. Add draws in batches (another seed per batch, the same for all sets) until the range decides the goal, else say "not settled". 20,000 draws take 0.2 s without batteries, up to 1.6 s with all units and the feeder.
- **Compliance.** A private folder with the design's network, the project's settings and its island file without the units that are not built; then `campus_electrical_service.draft` and `run` on it, unchanged. The user's own campus study is not touched, and a hand-edited campus file is not used: say so. Drop `ride_through_storage` when empty; a candidate of size 0 must be removed (validation refuses size 0). Rows: `results.compliance`, plus the island events (`campus_freq_summary.json`), which fail in the listed hours with 20 MW and with 0 MW.
- **Run time measured:** dispatch solve 1.3 to 2.7 s, campus study 25 to 28 s (two side by side, 4 cores), one set 0.2 to 1.6 s at 20,000 draws, so all 35 sets take at most about a minute (calculated, not run). The whole chain has not been run in one go; a full year is not measured.
- **Job.** Its own queue kind touches `solve_queue.py` and `solve_job_store.py`, which #3059 changes too. Agree with session_01G7qCumLuZ17r3wJXkyysNH first. A stopped or failed step stores an attempt, never a result.
- **Named as not counted:** load flow of outage states; stored common causes and maintenance windows (`PrivateStudy.common_cause_note`, `maintenance_note`); known wrong figures until the reliability fixes are on master.

## Not checked

Whether the campus draft and the dispatch solve accept a second site transformer. A full-year run. The page.

## Arrived after the hand-off (22 December), not built yet

**Owner decisions, relayed by the coordinator**
- ALL-TEMPLATES-1: `contracts.py` and `flow.py` take the site type from data; no code path asks for a template by name. Test that the records hold one example of every shipped template. PR body: a table per template (works, does not apply, missing with its issue). The microgrid follows in its own session.
- GENERIC-1: where P0 touches data-centre-only code (`study_chain`, `run_profiles.DC_CHAIN_TEMPLATES`), use facts of the site instead of a template name; no figure changes on any shipped template. Send other finds to the planning lead.
- RESULT-PAGE-1: arrangement A. Short and long interruptions are separate fields, the baseline kind is a field (default "as first dimensioned"), causes include combinations.

**Page design:** `claude/integrated-design-pages` @6d916ac074e2a3bc38b63f756f0a03a3fc445cb7, `.scratch/integrated-design/pages/design.md`. UX (63) gave GO for the first slice with 22 conditions. They are in UX's two messages to session_01G7qCuk6HC2jucaKraRdhgu, not copied here: ask UX (session_01G7qCunPtuR2hUjVecTMxPV) for them before PR 2. The design is now with session_01G7qCunEAGPzG36azKgutp7.

**What `contracts.py` still lacks for this**
- Goal state with three values: reached (whole range at or under the limit), not reached (whole range over it), not decided. Today only `settled` plus `proof`. Also "no goal set" (`Goal` refuses an empty target list) and "no upgrade needed".
- Baseline kind, with its heading and note from the result.
- Energy not supplied and CO2 per simulated set: the first fits as an `Index`, CO2 has no field.
- Every simulated set, not only the undominated ones in `curve`; "one fewer" is shown only from a simulated set.
- Hours covered and whether they are scaled to a year; times per step; the engine of each check.
- What changed since the run, as data the page can word: input, old and new value. The fingerprints alone only say that something changed.
- Site facts and product goals (hydrogen, ammonia, exported energy). `Target.rule` allows only `<=`; a delivered amount needs `>=`.
- An earlier result stays readable while a new run is running, cancelled or failed.

**Checked for the page session:** the template models one week (168 h, each hour weighted 52.14), so the shortfall is one week scaled to a year. P0 has no resume: a new run starts from the beginning.

**From the page session (session_01G7qCunEAGPzG36azKgutp7), not yet approved by UX; do not build the page from it.** What it asks of the records:
- Baseline kinds: as first dimensioned (default), exactly as it is today, bare site. Asked of the lead: hold all three or one. One that cannot be calculated carries a reason. What first dimensioning buys has its own amount.
- Two rows, interruptions longer than 3 min and up to 3 min, each with hours and number per year. The short ones are "not judged" with a reason, never 0: `Index` needs that state, and the boundary with its source.
- Shortfall by cause for the closest design, at least the transformer's part.
- Asked of the lead: may the first slice say "reached" at all without load flow of the outage states? The page draws "not decided yet".
