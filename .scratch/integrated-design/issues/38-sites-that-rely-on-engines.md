<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 38 Sites that rely on engines: measures on offer, records typed in, and the reason in the result

Status: needs-info (owner: may a second kind be offered); figures by the planning lead, 23 December, checked by GK A2 the same day; its conditions are below
Size: M, two PRs (offer; records and wording)
Review: GK A2, finance gatekeeper, UX
Blocked by: 37, the chosen bad end for engines, code for several engines failing together. Offer: 06

**Goal:** On a site that lives on its own engines the search has something to offer that reaches the goal, and a result that stays open says why and which figure to enter.

**Why:** published records put a diesel or gas engine out of service 0.2 to 12.3 % of the time (`.scratch/assumed-ranges/gensets.md` on `claude/assumed-range-templates`, chosen by GK A2: 12.31 % x 478 h; failed starts are already in it and are not added). At the bad end no design offered today reaches 3 h/yr on the microgrid.

## Microgrid at the bad end

12.31 % out, 478 h per repair, several engines failing together at the 95 % end of INL/EXT-21-62940 (p. 387, emergency diesels, fail to run). Both boards in two sections, two hospital feeders, goal 3 h/yr. Whole site, homes included. Calculated: `../repro/engine_measures.py`, 30,000 years; first check, 5 % and nothing shared: 0.31 for the engines, P0 has 0.29.

"Extra cost" is against today's best design (1 added diesel, both boards split, EUR 1,904,200): library prices, 2025 euros, EUR 1,374,500 per 3 MW diesel plus one bay of 40,300; without a second fuel store, building or fuel.

| Design | Upper end, h/yr | Extra cost, EUR | Reaches 3? |
|---|---|---|---|
| 4 diesels of one kind (today's best) | 16.8 | - | no |
| 5 of one kind | 6.1 | 1.4 million | no |
| 6 of one kind (N+2 per half) | 3.8, first pass | 2.8 million | not decided |
| 7 of one kind | 2.2 | 4.2 million | yes |
| 8 of one kind | 2.0 | 5.7 million | yes |
| **3 existing + 2 of another kind, own fuel store** | **2.3 to 2.5** (two runs) | **1.4 million** + second store | **not decided** (GK A2): too little room for the assumption that the kinds share nothing |
| The same, one fuel store for all | 2.8 | 1.4 million | not decided, the same |
| **3 existing + 3 of another kind, own fuel store** | **0.9** | **2.8 million** + second store | **yes, clearly; offered first** (GK A2) |
| 4 diesels, battery 9 MW / 36 MWh (6 / 24 today) | 9.5 | 2.9 million | no |
| 4 diesels, battery 12 MW / 144 MWh | 3.2 | well over 10 million, not priced | no |
| 4 diesels, sun and wind doubled | 3.8 | 14 million | no |
| The same, battery 9 MW / 36 MWh | 2.6 | 17 million | yes |

- **More of the same engine helps slowly, since they fail together.** With nothing shared, 6 of one kind would give 1.1.
- **"Another kind" must share no cause:** other maker, controls, start batteries, tank and cooling. That the two kinds then share nothing is an assumption; no record across kinds is known. The result reads "Reached, if the two kinds share no cause of failure", with the share it would still bear. Rough, by a straight line between "nothing shared" and "one kind": 3 + 2 holds up to about a fifth of the sharing within one kind, 3 + 3 up to most of it.
- **The sea cable.** The template has one of 20 MW, open by definition. As a standby it would need no new cable: by hand under 3 h/yr with today's 4 diesels as long as cable and mainland together are out less than about 13 % of the time. It changes what the site is meant to be, so it is offered only if the user allows it.
- **Homes cut first.** The hospital alone is at 2.5 with 4 diesels and 0.4 with 3 + 2, if the order of cutting is stated and built. That is a second goal, not a way round the first.
- The engine's repair time matters little: with 48 h instead of 478, 4 diesels give 12.3 and 3 + 2 gives 1.6.

**The site's own records instead.** Upper end for engines of one kind, at 48 h and at 478 h per repair:

| Out of service | 4 diesels | 5 diesels | 6 diesels |
|---|---|---|---|
| 1 % | 1.5 / - | 1.0 / - | - |
| 2 % | 1.9 / - | 1.2 / - | - |
| 3 % | 2.4 / 3.1 | 1.4 / 1.7 | - / 1.4 |
| 5 % | 3.7 / 4.6 | 1.8 / 2.3 | - / 1.6 |
| 7 % | 5.2 / 6.8 | 2.3 / 3.0 | - / 2.2 |

So **no purchase is needed if the records prove about 3 % or less; with one more diesel, about 7 %.** "Prove" means the upper end of the records' own range, not their average. Records of a few engines over a few years have a wide range, so they often will not be enough.

**Checked by GK A2, 23 December.** Its own simulation with the corrected rate of joint failures: 4 diesels, both boards split, 5 % and 48 h 4.2 (here 3.7); 12.31 % and 478 h 19.9 (here 16.8), with the mean shares 13.0 (here 11.5). It used the older 2010 shares; the table of 2020 counts. Its earlier 3.1 and "about 6" are withdrawn: large joint events were counted too rarely.

**How joint failures enter the upper end (GK A2's rule):**

1. First pass: every share at its own 95 % end at once. That is stricter than the 95 % point of all together. A design that holds here, holds.
2. If it misses there and holds at the mean shares: the joint point. One run per share alone gives its effect c_k; failures are rare, so the effects add. Then the 95 % point of R0 + sum(c_k x alpha_k) over random shares from the source's distribution (Dirichlet, total count about 307 for 4 engines). Expect 60 to 75 % of the way from the mean to the first pass.
3. After a joint failure each engine is repaired on its own (NUREG/CR-6890 vol. 2, p. 31). The result names this assumption: with one repair for all, 4 diesels would give 33 instead of 18 h/yr (GK A2).
4. Rate of the events that take k of m engines: m x alpha_k / sum(k x alpha_k) x the failure rate of one engine.

6 of one kind lies between 1.9 (mean) and 3.8 (first pass), so by that rule at about 3.0 to 3.3: not decided until calculated.

## Data centre at the bad end

Gas engines of 10 MW, 4 existing. They only count while the grid is out (0.0362 a year x 509.2 h = 18.4 h/yr) or its board section is. Load less sun 43 to 50 MW, no battery. GK A2 confirms the engine lines by hand and asked for this table: **how the engines are dealt to the two sections.** Both boards in two sections, two feeds for every load, second transformer; `../repro/engine_sections.py`, **sums not checked yet by GK A2**. Goal 3 h/yr:

| Engines in total | none beside the grid connection | 1 | 2 | 3 | Extra cost against 6 |
|---|---|---|---|---|---|
| 6 | 3.7 | 4.0 | 4.7 | 4.8 | - |
| **7** | **1.6** | **1.7** | 2.0 | 2.8 | **EUR 5.8 million** |
| 8 | 0.9 | 1.0 | 1.1 | 1.5 | EUR 11.6 million |

- **7 engines, at most 2 beside the grid connection, reach the goal; one engine added instead of two.** Dealing them evenly (3 and 4) leaves hardly any room. It costs nothing on a new board; moving existing breakers is not priced.
- The sum of 7 with 1 beside the grid: engines while the grid is out 0.96; loss of the grid's section 0.16 (5 connections and a trip, short in 16 % of it); two couplers 0.28; cooling 0.20; faults not cleared 0.09.
- It assumes that the grid with its transformers carries the site alone when the engines' section is lost.
- **Feeder cables:** with two separate feeders for each load a cable outage cuts nothing. A load with one feeder adds that cable's own hours in full (1.95 h/yr per km from the microgrid's published values). A common route of both feeders is named, not counted.
- The grid's 18.4 h/yr is the published average, not a bad end. Twice as much would bring 7 engines to about 2.6.
- Not in it: an engine that runs three weeks on end fails more often than its yearly record says.
- Here the number of engines counts, not the kind. A second grid connection attacks the cause itself and is issue 06's to price.

## Conditions

1. **On offer, for any site with engines, read from the network:** a second kind of engine with its own failure group, with or without its own fuel store. Never "the same unit once more" only. No template names.
2. Up to the number of engines the board and the island rule allow; the search decides between more of one kind and a second kind by cost.
3. Failure group and fuel store are facts of each unit, shown and editable. Two kinds share nothing only if the user or the offer says so; the result names it.
4. **Records typed in:** per group of engines the number of engines, years, failures, hours out and failed starts. The app uses the upper end of the two-sided 95 % range for the rate **and** for the hours per repair, never an average. Without a single failure: rate up to 3.7 / engine-years, hours from the published 478. Example: 4 engines, 5 years, 3 failures of 48 h: up to 0.44 a year and 233 h, so 1.2 %. Joint failures stay the published ones; a site's records can't show them. A record too short to beat the published bad end says so.
5. **The result names the reason and the figure to enter,** when the engines' range alone decides. Draft for UX: "Not decided: published records put engines like these out of service between 0.2 and 12 % of the time. The goal is reached with your records at 3 % or less. Enter: failures and hours out per engine and year." The 3 % is worked out for the design shown, not a fixed text.
6. The result shows both ways side by side: the cheapest design that holds at the bad end, and what the records would have to show for the cheaper one.
7. The second fuel store has a price with a source, or is marked assumed. None was looked for yet.
8. **How the engines are dealt to board sections is part of the design,** tried by the search and shown: few beside the grid connection, the rest on the other section. Issue 37 deals them in turn today.

## Tests, each with a mutant that fails it

- Two kinds with nothing shared against the exact product; the mutant puts them in one group.
- All of a kind out together at the stated rate.
- Engines hit per year equal m x one engine's rate, for groups of 2, 3, 4 and 6; the mutant uses m/k.
- The figure to enter: with it the design is just under the goal, one step above it is not.
- Records of 1 engine and 1 year without a failure do not prove 0 %.
- A site without engines: neither offer nor sentence.

## Templates (ALL-TEMPLATES-1)

| Template | Applies |
|---|---|
| Microgrid | yes, table above |
| Microgrid, staged | yes, per stage; engines of a later stage may be the other kind |
| Data centre | yes, only while the grid is out |
| Data centre, staged | yes, per stage; before the grid connection is there the engines carry the site alone, as on the microgrid: **not calculated** |
| Own site (`eh_site`) with gas or diesel engines | yes |
| Hydrogen, single and staged | fuel cell only if the user counts it as backup; the same rule then |
| Hybrid plant; concentrator, staged; ammonia, staged | does not apply: no engine |
