<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Plan for issue 38: engines of a second type as a unit on offer

Status: **all three reviews say GO with changes (GK A2, finance gatekeeper, UX; 23 December), worked in below.** Ready for a builder after issue 37. Decision SECOND-ENGINE-1 (23 December, under the night rule, critical reviewer agreed; **the owner can still reverse it**).
Written by the planning lead, 23 December. Code after issue 37.

The search may add engines of a second type, with their own fuel store, on every site that has engines. Such a design never reads a plain "Reached". Which failures it survives, what it costs and what is missing stand beside it, and so does the best design of one type.

## What is there already

| Part | Where | Use |
|---|---|---|
| Units on offer | `services/integrated_design/candidates.py` (`offer`, `_add`) on `claude/integrated-design-p0` | one more candidate per engine row; `Candidate.common_cause_group` exists and is never set |
| Which rows burn fuel, and how it arrives | `services/adequacy/bop.py`: `fuel_kind`, `gas_supply_line`, `fuel_storage_onsite` | finds the engines; the store's failure row |
| Failures that take k of m engines | E4-40, by group size (not built) | the groups of both types |
| Dealing units to board sections | `services/adequacy/board_split.py` (issue 37), already "per kind" | the second type is one more kind |
| Words, tables, curve, store of the result | `integrated_design/words.py`, `tables.py`, `curve.py`, `store.py` | one new condition, passed through all |

## Added 24 December: the start is the app's own plan

1. **The search starts from the solved plan with the project's settings,** rounded up to whole units, never from the units that stand today.
2. **Every design keeps the project's own rules.** With the off-grid rules on, a set of engines that breaks one is not offered, and the result says which rule. On the one-year data centre that is every set under 8 engines.
3. **Batteries bought by the plan can fail,** as the standing ones.
4. **An engine's own switchgear bay is not added to its price** (finance, 24 December): the catalogue's price holds it. The bays of transformers, boards and second feeders are added.
5. The figures of the designs and what they cost are at the top of issue 38. The hours of the tables here stay right for the designs named.

## Steps

**1. Type and fuel store are facts of each unit.** Two fields per engine, shown and editable: `engine_type` and `fuel_store`. Empty means: engines of one fuel are one type and share what `fuel_kind` gives. Nothing is asked of a user who does not care. If the user has already entered two types, both are on offer and no third.

**2. The offer** (`candidates.offer`). For every engine row that the project allows to grow (`fuel_kind` is not None):
- one more candidate, "(second type)", same unit size, same purchase years, own `engine_type`, **own fuel store**;
- the limits on size and number hold for both types together, not for each;
- engines that nobody may add: not offered, named in `left_out`;
- fuel cells: only if the user counts them as backup.

**A site on a gas line** (both data centres): a second type on the same line does not have its own fuel. The offer there is a type with its own store, for example diesel or two fuels. If the user enters a second type on the same line, the line counts in full for both.

**3. The hours.**
- Each type is one failure group. The shares depend on the group's size, so they are set for each set of units, not once.
- **The search may not use "more units are never worse" on the calculated hours** (GK A2). `search._shortcut` and `certain_miss` rest on it. A larger group has more joint events, and **every unit with its own breaker adds trips to its section, a battery too.** Two rules that do hold:
    - a set that misses even **without joint failures and without the added breakers** rules out every smaller set for certain;
    - beside it, a set may be ruled out by one with the same number per type.
    - All others are run (`_Run.worse_seen` already has that path).
- Each store fails on its own (0.05 a year, 24 h, library, assumed), the gas supply once for all engines on it, by the site's country (GK A2: bad end 0.78 h/yr for Germany, 9.3 if no country is stated; E4-42 draws it). Until E4-42 is in, a design that loses all its engines with the gas supply reads "not decided: the gas supply line isn't in this figure". A second type with its own store does not wait for it, but its own hours count the gas supply while its engines are down. **If the supplier may cut the gas by contract, the gas engines are no backup:** a yes-or-no question. Until it is answered, every result of a site with gas engines says "assumes a gas supply that can't be cut by contract". Without a country: "with the gas supply of the worst country counted; enter the site's country"; that may still read "reached" (GK A2).
- A store also has a size. With the grid out for weeks, the design needs deliveries: the result names the days it holds without one.

**4. When it counts as reached.** GK A2 left 3 + 2 on the microgrid undecided, because there is too little room for the assumption. One rule for every site instead of a list of designs, **agreed by GK A2 and the coordinator:** each such design is judged twice, with nothing shared between the types (A) and with both types as one failure group (B). It counts only if the point half way, (A + B) / 2, is within the goal. In numbers: the share of common causes between the types is set to 0.5, where 0 is none and 1 is as within one type. **0.5 is assumed and the user can change it** (a setting with that name and note); no record across types is known. It gives these verdicts:

| Design, goal 3 h/yr | A | B | Half way | Verdict |
|---|---|---|---|---|
| Microgrid, 3 + 2 | 2.3 to 2.5 | 6.1 | 4.3 | not decided |
| Microgrid, 3 + 3 | 0.9 | 3.8 | 2.4 | reached, with the condition |
| Data centre, one transformer, no spare, 4 + 4 | 2.37 | 3.95 | 3.16 | not decided |
| Data centre, spare in 192 h, 4 + 3 | 1.5 to 1.6 | 2.5 to 3.0 | 2.0 to 2.3 | reached, with the condition |
| Data centre, two transformers, 4 + 2 | 1.28 | 4.00 | 2.64 | reached, with the condition |
| Data centre, two transformers, 4 + 3 | 0.76 | 1.87 | 1.32 | reached, with the condition |
| Data centre staged, 2027, one transformer, no spare, 4 + 1 | 1.93 | 4.18 | 3.06 | not decided |
| The same with two transformers | 1.65 | 3.84 | 2.75 | reached, with the condition, 0.25 to spare |

- **What is judged is the upper end of (A + B) / 2 from the same draws,** not the middle of two rounded figures (GK A2). If that range crosses the goal: "not decided", and the text says that more runs may settle it. That is a different case from the one where the assumption decides.
- A share the user sets below 0.5 is named in the condition with its number.

The result shows A and B: "if they shared every cause: ... h/yr".

**5. Prices** (finance gatekeeper, GO with changes; it reviews the PR again).
- **The right engine first.** If the library has a row for the second type's technology **within its size**, price, yearly upkeep, cost per MWh and fuel use come from there. The diesel row (458 EUR/kW) covers 0.4 to 2 MW. **From 5 MW** (ENGINE-PRICE-1, finance gatekeeper, all marked assumed): diesel 633 EUR/kW, two fuels 655, fixed upkeep 8,349 EUR/MW a year, 8.01 EUR/MWh, efficiency 0.46. **Between 2 and 5 MW:** a diesel keeps 458, marked assumed, with the note "larger than the engines behind this price (0.4 to 2 MW)" and a range up to 633; if the answer changes at 633, the result says so. Gas (633) and two fuels (655) hold from 2 to 10 MW. Only without a row does the first type stand in, marked assumed, and the result says for which values. Upkeep taken this way does not block the ranking.
- **Four fields.** The store has an assumed price, 1,210 EUR/m3 without fuel, that the user can change. The other three are empty by default and block "cheapest":

| Field | How it counts |
|---|---|
| Second fuel store: 1,210 EUR/m3, assumed | purchase of an asset: life, upkeep, renewal, depreciation |
| Its building or foundation | the same, with a life of its own |
| First stock of spare parts | purchase once, with the engines; no upkeep, no renewal |
| Extra service contract: **only what a second supplier costs on top** (in the label) | yearly expense from the year the engines come |

- **The run does not empty the store yet** (E4-43): today an engine with a tank for 24 h runs through an outage of any length, so hours short can be too low, for the second type most of all. Until E4-43 is in, every result that rests on a store says "This assumes the fuel lasts through every outage." The exact chain and the tables below assume it too. After E4-43 the store's size is judged by the run, not only by the rule here; several engines on one store share its level.
- **Size of the store:** what the engines of the second type that are **needed for the load** burn at full load until the next delivery; that is a cautious start and the text says so. A spare engine adds nothing. The delivery time is the site's own value, without a default; missing, it blocks "cheapest". The first type's store does not count. By hand, two engines of 10 MW, efficiency 0.46, 9.96 MWh/m3: 105 m3 a day; 7 days 734 m3, EUR 0.89 million. Note at the price: it comes from tanks of about 76 m3, so a large store probably costs less per m3.
- **First filling:** size x fuel price, once, with the store, on a line of its own. The example: 7,300 MWh at 88.2 EUR/MWh (the microgrid's 260 EUR/MWh of power without its 8.01 of variable upkeep, efficiency as there), EUR 0.64 million. While size or fuel price is missing, it is named as missing.
- **Fuel price:** the project's for that fuel; missing, it blocks the ranking like the four fields.
- While one is empty: "At least EUR ..., without: ...", each named, purchase and yearly parts on lines of their own. **The design is never called the cheapest.** An entered 0 counts as filled in. With all filled in it is ranked like any other.
- Each field exists once, at the unit in "Assets & sizing", marked "not set", with "Enter 0 if it costs nothing". The result links to it and has no second set. The sum changes at once, since the hours stay the same.

**6. The result** (UX, GO with changes).
- **The condition is a field of the record, not a text on a page:** `Evaluated.condition`. The contract refuses a design with two types whose goal is reached and whose condition is empty, also when an old file is read. **It hangs on the units in the design, not on the offer:** a user's own second type and a site that needs no upgrade carry it too.
- One function in `words.py` makes the sentence "Reached, if the two types share no cause of failure"; every output takes it from there. **The assistant's tool returns a state of its own,** `reached_with_condition`, with the finished sentence, never `reached` plus a remark.
- **One design leads:** it alone has the headline, the mark (amber, not green) and the list of upgrades. Below it one table with two columns, "This answer" and "For comparison": units, shortfall with range, goal, upgrades, per year, prices missing, days the fuel store lasts without a delivery. Both from the same draws.
- **Which one leads** (SECOND-ENGINE-LEAD, 23 December, night rule): (a) no design of one type reaches the goal: two types, beside the closest of one type. (b) Both reach it and every price is there: the cheaper one. (c) Both reach it and prices are missing: **the design of one type.** The sentence below it in case (c):
    - while the known part of the two-type sum is below the one-type sum: "Two engine types may cost less: at least EUR ..., if the two types share no cause of failure. Missing: ... They cost less as long as the missing parts stay under EUR ...";
    - otherwise: "Two engine types already cost more: at least EUR ..., if the two types share no cause of failure." No "may cost less".
    - If the leading design splits a board that already stands, its own note stays on it: "at least EUR ..., the rebuild and its outage are not in it".
- Headline: "At least EUR ... of upgrades reach the goal, if the two types share no cause of failure". A failing grid check is a sentence of its own.
- The check behind it: "Shortfall ...: A h a year if the two types share no cause of failure, B if they shared every cause. The goal is at most 3. It counts as reached because the middle of the two is within the goal. Taking the middle is an assumption." A and B are both upper ends, and the text says so. If B holds too: "Even if they shared every cause: ...".
- Undecided by step 4: "Not decided: the goal is reached only if the two types share hardly any cause of failure. If they shared every cause: ... h a year." Plus "One more engine can settle it" only if the search found that design. Never "the simulation cannot decide yet".
- **Short form "Reached, with a condition"** (SECOND-ENGINE-SHORT, 23 December, night rule) for tables, the curve's legend and the project list:
    - the full sentence stands visibly in the same view, once, never only on hover; in the project list the row leads to the result;
    - **not** in the headline, the report's summary, the assistant's answers, or alone in an exported file;
    - never "Reached" alone, no tick, no green; filters and counts keep it apart from "Reached";
    - both forms come from the one function in `words.py`.
- The curve gets a mark of its own, not hollow; a design with missing prices is not drawn at its partial sum.
- "What is not covered" no longer says that units fail independently: "One cause that takes out both engine types at the same time".
- An empty type reads "not set: counts as the same type as the other engines with this fuel".

**7. The switch.** One setting, `OFFER_SECOND_ENGINE_TYPE`, read in `candidates.offer` only. Off: no candidate and no fields; the condition stays wherever a design holds two types. Results stored before keep their condition and stay readable.

**8. Stages.** A type is per unit, so a later stage may bring the other type. Every stage is judged on its own; a unit keeps its board section.

## PRs

| PR | Holds | After |
|---|---|---|
| 1 | steps 1 and 3: type, store, groups in the reliability run | #3111, #3136, E4-40, issue 37 |
| 2 | steps 2, 5, 7 and the search rule; for finance: microgrid 3 + 3 and data centre 4 + 2, each part with amount, source and whether assumed | 1 |
| 3 | steps 4 and 6 in every output; pictures for UX: cases (a) and (c) in light and dark, one "not decided", the curve with the new mark | 2, and the pages' PRs of P0 |

Records typed in (issue 38, conditions 4 to 6) are a plan of their own; they do not need the second type.

## Tests, each with a mutant that fails it

- A made-up network with engines under odd names gets the offer; one without engines gets neither offer nor word. Mutant: the offer hangs on a template's name.
- Two types, nothing shared, against the exact product; both as one group against the group's own figure. Mutant: one group in both.
- 3 + 2 on the microgrid is not decided, 3 + 3 is reached with the condition. Mutant: judged on A alone.
- **Reference for the hours: the exact chain** (`repro/engine_chain.py`), not drawn figures: data centre with two transformers 4 + 2 1.28 and 6 of one type 4.00; staged 2027 4 + 1 1.65 and 5 of one type 3.84.
- Fuel store: the sentence "This assumes the fuel lasts through every outage." stands at every design that rests on a store, until E4-43. After it: a store too small for the delivery time raises the hours; a very large one gives today's figures.
- Gas supply, data centre, grid there: one type is short in all of its hours, 4 + 2 in 1.95 % of them, 4 + 1 in 12.8 %. Mutant: it takes one engine only. Changing the country changes the figure; with a contract that lets the supplier cut the gas, gas engines count as absent. Question not answered, country not entered: each sentence is there.
- A battery that makes a set worse through its breaker is not ruled out wrongly. A set that misses without joint failures and added breakers rules out its smaller sets.
- One-year data centre: 4 + 2 is not offered (off-grid rule, 76.67 MW). Mutant: rule left out. With the rules off it is offered.
- One-year microgrid: 5 diesels 2.07 with batteries that never fail, 3.05 with them. Mutant: the new battery never fails.
- **No plain "Reached":** the finished result goes through every output (page data, tables, curve, report, export, project list, assistant's tool) and each occurrence of the word is one of exactly two texts, the full sentence or the short form, and the short form never stands where it is not allowed. A filter for "Reached" does not return such a design. Mutant: one output writes the word itself.
- A record without the condition is refused, also when read from a file.
- Two types on one gas line: the line's outage takes both. Mutant: the line counted per type, by the product.
- A set of more engines that is worse than a smaller one is still found. Mutant: `certain_miss` by `covers`.
- Case (c), known part of two types just below and just above the one-type sum: "may cost less", then "already cost more". Mutant: always "may cost less". With the last price entered, the cheaper design leads.
- One price field empty: "at least", named, never the cheapest. All filled in, 0 included: ranked. Mutant: 0 counts as empty.
- The limit on the number of engines holds for both types together.
- Switch off, one type entered: the output equals, byte for byte, the one of a build without the offer. Switch off, two types entered by the user: the condition is still there. Mutant: the switch removes it.
- The row of the right technology and size is used, not the gas engine's and not that of a small standby diesel. The service field is not added to a full upkeep twice. Spare parts have no upkeep and no renewal. The first filling counts once.
- Share of common causes 0, 0.5 and 1 give A, the middle and B.

## Templates (ALL-TEMPLATES-1)

| Template | Expected |
|---|---|
| Microgrid | works: 3 + 3 offered first, 3 + 2 not decided |
| Microgrid, staged | works, per stage; not calculated yet |
| Data centre | works, second type with its own store; 4 + 2 with two transformers, checked by GK A2 |
| Data centre, staged | works, per stage; calculated below, confirmed by GK A2 |
| Hydrogen, both | fuel cell only if counted as backup, else does not apply |
| Hybrid plant; ammonia; concentrator | does not apply: no engine |

## Staged data centre, calculated 23 December, confirmed by GK A2

`repro/engine_chain.py`, exact, without drawing: the number of engines down follows a small chain (own failures, own repairs, joint events on k of m), the split over the sections is counting. GK A2's own version agrees within 0.02 h/yr. Every line at its bad end, both boards in two sections, grid values as in issue 38, 5 km of line. The grid gives **15 MW in 2027** and 55 MW from 2030; load without the solar plant's power up to 18, 35 and 52 MW. Goal 3 h/yr; each cell A / B / half way.

| Engines | 2027 | 2030 | 2035 |
|---|---|---|---|
| **4 + 1, two transformers** | 1.65 / 3.84 / **2.75** | 0.84 / 0.85 / 0.84 | 1.87 / 1.87 / 1.87 |
| **4 + 2, two transformers** | 0.73 / 2.71 / **1.72** | 0.64 / 0.65 / 0.65 | 1.02 / 1.02 / 1.02 |
| 6 of one type, two transformers | 2.71 | 0.65 | 1.02 |
| 7 of one type, two transformers | 1.40 | 0.60 | 0.71 |
| 4 + 1, one transformer, no spare | 1.93 / 4.18 / 3.06 | 10.4 | 47 |
| 4 + 4, one transformer, no spare | 0.59 / 1.53 / 1.06 | 0.8 / 1.1 / 0.9 | 2.06 / 2.43 / 2.25 |

- **One engine of a second type and a second transformer, both in 2027, count by the rule, with 0.25 h/yr to spare and no feeder cable in it.** So the design on offer is 4 + 1 with those cables counted, or 4 + 2 (GK A2).
- The gas hours below are checked by GK A2. In B they take the share of A, close enough for the plan; the engine run counts it properly.
- **The gas supply changes 2027** (0.03 for the circuits included): 4 + 1 half way 2.85 in Germany, 3.6 without a country, so not decided there; 4 + 2 1.8 and 1.9. With one type 6 engines give 3.3 in Germany, over the goal, and 7 give 2.0; without a country none is decided. From 2030 the grid carries the site alone and the gas supply no longer matters.
- **So 4 + 2 is the design that holds in every country,** and one type needs 7 engines. Over the least-cost plan 4 + 2 costs EUR 6.8 million more, 7 gas engines 13.5 (discounted, before transformer, boards, store).
- **2027 is the hard stage:** the grid alone never carries the site, so all engines out at once counts all year. From 2030 the grid connection decides, and the type of engine no longer matters.
- Not in the table: feeder cables, the gas supply, the battery, and 0.03 h/yr for one circuit down while the other's section is lost (issue 38).

## Open

1. E4-42: the reliability run draws the gas supply. E4-43: it follows the level of a fuel tank through each outage, with refilling at the stated delivery time (built after E4-35 and E4-36/34; rank A proposed). Both use the store of the second type.
2. Data: a source for diesel engines of 2 to 5 MW; until then 458, assumed.
3. Prices to look for: the store's building, spare parts, the extra service.
