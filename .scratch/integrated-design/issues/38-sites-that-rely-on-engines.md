<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 38 Sites that rely on engines: measures on offer, records typed in, and the reason in the result

Status: ready-for-agent after issue 37; SECOND-ENGINE-1 decided on 23 December under the night rule (the owner can still reverse it). Plan: `../issue-38-plan.md`, in review. Figures by the planning lead, checked by GK A2 where the text says so
Size: M, two PRs (offer; records and wording)
Review: GK A2, finance gatekeeper, UX
Blocked by: 37, the chosen bad end for engines, code for several engines failing together. Offer: 06

**Goal:** On a site that lives on its own engines the search has something to offer that reaches the goal, and a result that stays open says why and which figure to enter.

**Why:** published records put a diesel or gas engine out of service 0.2 to 12.3 % of the time (`.scratch/assumed-ranges/gensets.md` on `claude/assumed-range-templates`, chosen by GK A2: 12.31 % x 478 h; failed starts are already in it and are not added). At the bad end no design offered today reaches 3 h/yr on the microgrid.

## Microgrid at the bad end

12.31 % out, 478 h per repair, several engines failing together at the 95 % end of INL/EXT-21-62940 (p. 387, emergency diesels, fail to run). Both boards in two sections, two hospital feeders, goal 3 h/yr. Whole site, homes included. Calculated: `../repro/engine_measures.py`, 30,000 years; first check, 5 % and nothing shared: 0.31 for the engines, P0 has 0.29.

"Extra cost" is against today's best design (1 added diesel, both boards split, EUR 1,979,400): library prices, 2025 euros, EUR 1,374,500 per 3 MW diesel plus one bay of 40,300; without a second fuel store, building or fuel.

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

Gas engines of 10 MW, 4 existing. Load less sun 43 to 50 MW, no battery. **The grid connection gives 40 MW, so at least one engine must always run.** Engines count in four cases: the grid is out (18.4 h/yr, published average); all of them are out while the grid is there; the grid's board section is lost; the engines' section is lost. Both boards in two sections, two feeds for every load, second transformer; `../repro/engine_sections.py`. **Confirmed by GK A2, 23 December,** who found the same two missing lines on its own and gets 3.0 for 7 of one kind, 1.9 for 4 + 3, 2.3 for 8. This table replaces the first table of 23 December, which let the grid carry the whole site and so was too low.

Upper end, h/yr, goal 3, joint failures at the 95 % ends (first pass; in brackets at the mean shares):

| Engines | none beside the grid connection | 1 | 2 | 3 |
|---|---|---|---|---|
| 6 of one kind | 8.4 | 7.4 (5.1) | 7.8 | 7.8 |
| 7 of one kind | 4.8 | 3.5 (2.3) | 3.7 | 4.3 |
| 8 of one kind | 3.9 | 2.3 (1.4) | 2.3 | 2.6 |
| 4 + 2 of another kind | 5.6 | 4.7 | 5.0 | 5.1 |
| **4 + 3 of another kind** | 3.3 | **2.0** (1.9) | 2.2 | 2.8 |
| 4 + 4 of another kind | 2.7 | 1.2 | 1.2 | 1.5 |

**The solar plant is lost with the section it hangs on** (P0's finding, 23 December): without sun the load reaches 52.5 MW, and in 27 % of the hours five engines are not enough. The table takes the better section for the plant in each cell: the grid's with none or 1 engine beside it, mostly the engines' with 2 or 3. The hours of both main sections agree with P0's own code within 0.01 (6 engines, coupler included: 1.92, 1.00, 1.35, 1.40). **GK A2 has recalculated it with the sun and with the grid's proposed bad end** (34.6 instead of 18.4 h/yr, still open upwards); `../repro/grid_transformer.py` gives the same:

| One transformer, best number beside the grid | 18.4: GK A2 / here | 34.6: GK A2 / here |
|---|---|---|
| 7 of one kind | 3.1 to 3.2 / 3.3 to 3.5 | 4.0 / 4.1 to 4.3 |
| 8 of one kind | 2.4 to 2.9 / 2.3 to 2.4 | 2.7 to 3.2 / 2.7, **not decided** |
| 4 + 3 | 2.0 to 2.1 / 2.0 | 2.8 to 2.9 / 2.8 |
| 4 + 4 (GK A2: or 5 + 3) | 1.2 / 1.2 | 1.4 to 1.5 / 1.5 |

**With one transformer 4 + 3 only just reaches the goal at 34.6; 4 + 4 carries it** (GK A2). A single feeder cable of any length (0.40 per termination, 5.0 per km) makes 4 + 3 undecided. With 8 of one kind two draws of 6,000 sites differ by 0.5: too rare an event for that many draws.

- **Cheapest that holds with today's one transformer at the grid connection (a second one is cheaper, see below): 4 + 3 of another kind, 1 beside it, 2.0,** if the two kinds share no cause of failure. About EUR 5.8 million more than with 6 engines. 8 of one kind (2.3, at 34.6 not decided) needs no such assumption and costs about 11.6 million more, as does 4 + 4 (1.2). 7 of one kind is not decided (GK A2).
- **So the kind matters here too,** not only the number: all engines of one kind out at once is 1.5 of the 3.5 h/yr with 7.
- **Never none beside the grid:** if the engines' section is lost, the 40 MW alone do not carry the site.
- All engines out at once is rare: more years are drawn before 7 of one kind is ever called reached.
- 4 + 3 with 1 beside the grid: grid out 0.92; all out while the grid is there 0.07; grid's section lost 0.29; engines' section lost 0.19; two couplers 0.28; cooling 0.20; faults not cleared 0.09.
- **Little room on the grid's side:** 18.4 h/yr is the published average. The proposed bad end of 34.6 brings 4 + 3 to 2.8 to 2.9 and 4 + 4 to 1.5 (table above). **No "reached" on this site before the shared table has a bad end for the grid connection.**
- **Feeder cables' outage not counted yet.** Bad end 5.0 h/yr per km plus 0.40 per termination (GK A2, 23 December; normal value 1.95 per km). With two separate feeders per load it is almost nothing.
- Moving breakers of engines that already stand is not priced.
- Not in it: an engine that runs three weeks on end fails more often than its yearly record says; the four cases are added, overlaps left out.
- **A larger grid connection is one more measure,** offered only when the user has typed its cost and the size the operator allows (issue 06, condition 10). Sized for the load without sun and with its losses (52.5 MW, so **53 MW**), and with both transformers or feeders on the grid's section able to carry it, both lines that need an engine beside the grid fall away. By hand, 1 engine beside the grid, solar plant lost with the grid's section: 7 of one kind 0.95 + 0.29 + 0.57 = 1.8, and 2.6 at 34.6 h/yr (1.78 + 0.29 + 0.57); 6 of one kind 2.97 + 0.67 + 0.57 = 4.2, so 6 do not reach the goal even then (GK A2 confirmed 1.7, 2.6 and 4.0 before the sun was taken out).

### A second transformer at the grid connection

**Not checked yet by GK A2.** `../repro/grid_transformer.py`. Nearly all of the grid connection's hours are one 132/33 kV transformer without a spare: 18.1 h/yr on average, 30.7 at the proposed bad end, 1,178 h per repair. **It was not on offer until now;** the "second transformer" of issue 01 is the site's 33/11 kV one.

Taken here: each transformer has its own 132 kV breaker, hangs on its own section of the main board and carries the whole 40 MW. The rest as in the table above. Goal 3 h/yr, joint failures at the 95 % ends, in brackets at the mean shares:

| Engines | One, grid out 18.4 h/yr | One, 34.6 h/yr | **Two,** 34.6 h/yr each, never one cause for both | **Two, with 3.6 % shared failures (waits for GK A2)** | Cost against 6 engines and one transformer, EUR million |
|---|---|---|---|---|---|
| 4 + 1 of another kind | 11.7 | 19.4 | 1.9 (1.3) | 2.5 to 3.0 | 3.9 less |
| 6 of one kind | 7.4 (5.4) | 9.9 (8.0) | 3.4 to 3.7 (1.6), not decided | 3.6 to 4.0 | 2.0 more |
| **4 + 2 of another kind** | 4.7 | 7.3 | **0.9** (0.7) | **1.1 to 1.3** | **2.0 more** |
| 4 + 3 of another kind | 2.0 | 2.8 | 0.6 | 0.6 to 0.7 | 7.8 more; 5.8 with one transformer |
| 7 of one kind | 3.5 (2.4) | 4.1 to 4.3 (3.2) | 1.9 to 2.1 (1.1) | 1.9 to 2.2 | 7.8 more |

- **4 + 2 with two transformers beats 4 + 3 with one:** about EUR 3.9 million cheaper and a third of the hours. Losing one section no longer takes the grid away, so the main board's part falls from 0.85 to 0.02.
- **Both transformers out from one cause:** 3.6 % of the failures, upper value 4.5 %. It is the share for pairs of any component in US nuclear plants, not of transformers (`grid-connection.md` on `claude/assumed-range-templates`), so marked assumed. With 0.0260 failures a year that is 0.0018 joint ones: **1.1 h/yr if each is repaired on its own** (the first is back after half the time), **2.1 if both come back together.** For transformers the second is nearer: the time is mostly the wait for a new one, and both are ordered on the same day. The column shows both. The 0.14 h/yr of independent failures comes on top.
- **4 + 1 is therefore not called reached:** 2.5 to 3.0 before the line from the grid is counted. 4 + 2 has room.
- **Each transformer has its own breaker, and the price holds it:** the added one brings a 132 kV and a 33 kV bay, the standing one keeps its own. So the breaker's 4.0 h/yr is inside each 34.6, not on top. Two transformers behind one breaker would add 4.0 in full.
- **No spare within reach: a new transformer takes 12 to 24 months** (Australian planners' assumption, not counted): 88 h/yr at 12 months and 1 % a year. With one transformer 4 + 3 then gives 5.7 and only 4 + 4 holds, 2.3, for EUR 11.6 million; 4 + 2 with two still gives 1.5 to 2.0. The result shows this beside the range.
- **The line from the grid is not counted** (OUTAGE-DATA-4); two transformers on one line share it. Each hour a year without it adds 0.47 h with 5 engines, 0.16 with 6, 0.05 with 7. With two transformers it is the largest thing missing: the result names it.
- **Price, library, 2025 euros:** 132/33 kV 50 MVA 1,548,000 (40 MVA: 1,453,600; the row goes up to 100 MVA, only 33/11 kV ends at 40), plus bays 343,600 and 69,000: **EUR 1.96 million.** 50 MVA because 40 MW need more than 40 MVA at a power factor below 1. Plus or minus 30 %. Missing: what the operator charges, a second line, the work on the standing 132 kV side. Another published price for a 110 kV transformer bay is 2.0 million (`../cost-path.md`): then about 3.6 million, still below one engine.
- **A spare transformer on site** instead: 192 h to put it in, an IEEE estimate of 1979 for work around the clock; a US utility group says 1 week. That is 5.0 h/yr plus the breaker's 4.0: 4 + 3 gives 1.5, 7 of one kind 2.8 to 3.0, 4 + 2 about 3.2. A spare fetched within a month: 19 h/yr. It costs at most the 1.55 million of the unit. The second one in service is better: it also covers a lost section and has a breaker of its own.
- The connection stays at 40 MW. Whether two transformers allow more is the operator's to say.

## Conditions of SECOND-ENGINE-1 (coordinator, 23 December). They hold over the text below.

1. The result never reads a plain "Reached", also not in the report, the export or the assistant, but "Reached, if the two types share no cause of failure".
2. 3 + 2 on the microgrid stays "not decided".
3. The best design of one type stands beside it, with cost and hours.
4. Every missing price is named, not only the store's. A price taken from the first type is marked assumed. The sum reads "at least EUR ..." and the design is not called the cheapest.
5. The data centre's 4 + 2 counts only once GK A2 has checked it; the staged data centre is calculated in the plan and needs the same check.
6. Offered from the network, never by template name; no sentence about it where there are no engines.
7. One switch turns the offer off.
8. The second type has its **own fuel store.** On a site with a gas line, a second type on that line does not meet this: the table for the data centre holds for a type with its own store.
9. The sea cable as a standby stays out until the owner allows it.

## Conditions

1. **On offer, for any site with engines, read from the network:** a second kind of engine with its own failure group, with or without its own fuel store. Never "the same unit once more" only. No template names.
2. Up to the number of engines the board and the island rule allow; the search decides between more of one kind and a second kind by cost.
3. Failure group and fuel store are facts of each unit, shown and editable. Two kinds share nothing only if the user or the offer says so; the result names it.
4. **Records typed in:** per group of engines the number of engines, years, failures, hours out and failed starts. The app uses the upper end of the two-sided 95 % range for the rate **and** for the hours per repair, never an average. Without a single failure: rate up to 3.7 / engine-years, hours from the published 478. Example: 4 engines, 5 years, 3 failures of 48 h: up to 0.44 a year and 233 h, so 1.2 %. Joint failures stay the published ones; a site's records can't show them. A record too short to beat the published bad end says so.
5. **The result names the reason and the figure to enter,** when the engines' range alone decides. Draft for UX: "Not decided: published records put engines like these out of service between 0.2 and 12 % of the time. The goal is reached with your records at 3 % or less. Enter: failures and hours out per engine and year." The 3 % is worked out for the design shown, not a fixed text.
6. The result shows both ways side by side: the cheapest design that holds at the bad end, and what the records would have to show for the cheaper one.
7. Designs that split a board that already stands carry the price note of issue 37, "at least EUR ..., the rebuild and its outage are not in it", and follow its order in the answer. On both example sites every design that reaches the goal is one of these.
8. The second fuel store has a price with a source, or is marked assumed. None was looked for yet.
9. **How the engines and the sun are dealt to board sections is part of the design,** tried by the search and shown: few beside the grid connection, the rest on the other section. Issue 37 deals them in turn today.
10. **Grid and engine outages are counted together, with the connection's real size.** The search never assumes that one of them carries the site (GK A2).
11. **A second transformer at the grid connection, and a spare, are tried beside the engines** (issue 06, condition 11). Its section of the board is part of the design.

## Tests, each with a mutant that fails it

- Two kinds with nothing shared against the exact product; the mutant puts them in one group.
- All of a kind out together at the stated rate.
- Engines hit per year equal m x one engine's rate, for groups of 2, 3, 4 and 6; the mutant uses m/k.
- The figure to enter: with it the design is just under the goal, one step above it is not.
- Records of 1 engine and 1 year without a failure do not prove 0 %.
- What hangs on a lost section is gone, sun and wind included; the mutant leaves the solar plant in.
- **Two transformers:** by hand, each out 34.6 h/yr, independent, each able to carry the load, no engines: 34.6 x 34.6 / 8,760 = **0.137 h/yr**; with 3.6 % shared failures of a transformer that fails 0.0260 times a year for 1,178.5 h, 2 x 0.036 / 1.036 x 0.0260 x 1,178.5 = **2.13 h/yr** more if both come back together, 1.06 if each is repaired on its own. The mutant that adds the two gives 69.2.
- **The grid connection never carries more than its rating.** By hand: grid 40 MW, out 18.4 h/yr (0.21 %); load 45 MW; two engines of 10 MW, each out 10 % of the time, independent, no battery. Short whenever the grid is out, or both engines are: 0.0021 + 0.9979 x 0.01 = 1.208 %, **105.8 h/yr**. The mutant without the limit gives 18.4. A second case with the engines' board section lost and one engine beside the grid: short 10 % of that time; the mutant gives 0.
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
