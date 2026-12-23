<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Plan for issue 38: engines of a second type as a unit on offer

Status: finance gatekeeper GO with changes, UX GO with changes (23 December, both worked in below); GK A2 still to decide steps 3 and 4. Decision SECOND-ENGINE-1 (23 December, under the night rule, critical reviewer agreed; **the owner can still reverse it**).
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
- **The search may not use "more units are never worse" here.** `search._shortcut` and `certain_miss` rest on it. A larger group has more joint events, and an engine more on a board section adds a breaker: 7 engines of one type with 1 beside the grid give 3.5 h/yr, with 3 beside it 4.3. So for engines every set is run (`_Run.worse_seen` already has that path), or a set is ruled out only by a set with the same number per type.
- Each store fails on its own (0.05 a year, 24 h, library, assumed), the gas line once for all engines on it (0.0014 x 72 h = 0.10 h/yr, library, assumed, no bad end yet).
- A store also has a size. With the grid out for weeks, the design needs deliveries: the result names the days it holds without one.

**4. When it counts as reached.** GK A2 left 3 + 2 on the microgrid undecided, because there is too little room for the assumption. One rule for every site instead of a list of designs, **proposed, GK A2 decides, the coordinator agrees:** each such design is judged twice, with nothing shared between the types (A) and with both types as one failure group (B). It counts only if the point half way, (A + B) / 2, is within the goal. In numbers: the share of common causes between the types is set to 0.5, where 0 is none and 1 is as within one type. **0.5 is assumed and the user can change it** (a setting with that name and note); no record across types is known. It gives these verdicts:

| Design, goal 3 h/yr | A | B | Half way | Verdict |
|---|---|---|---|---|
| Microgrid, 3 + 2 | 2.3 to 2.5 | 6.1 | 4.3 | not decided |
| Microgrid, 3 + 3 | 0.9 | 3.8 | 2.4 | reached, with the condition |
| Data centre, one transformer, no spare, 4 + 4 | 2.3 to 2.4 | 3.8 to 4.0 | 3.1 to 3.2 | not decided |
| Data centre, spare in 192 h, 4 + 3 | 1.5 to 1.6 | 2.5 to 3.0 | 2.0 to 2.3 | reached, with the condition |
| Data centre, two transformers, 4 + 2 | 1.2 to 1.3 | 4.1 to 4.3 | 2.7 to 2.8 | reached, with the condition |
| Data centre staged, 2027, one transformer, 4 + 1 | 1.9 to 2.0 | 4.0 to 4.2 | 3.0 to 3.1 | not decided |
| The same with two transformers | 1.6 to 1.7 | 3.6 to 3.8 | 2.6 to 2.8 | reached, with the condition |

The result shows A and B: "if they shared every cause: ... h/yr".

**5. Prices** (finance gatekeeper, GO with changes; it reviews the PR again).
- **The right engine first.** If the library has a row for the second type's technology, price, yearly upkeep, cost per MWh and fuel use come from there. The row must fit the engine's size and running hours: the diesel row of 458 EUR/kW is for 0.4 to 2 MW and under 500 h a year, so a 10 MW diesel does not take it (633 proposed, marked assumed, finance reviews). Only without a row does the first type stand in, marked assumed, and the result says for which values. Upkeep taken this way does not block the ranking.
- **Four fields without a price,** empty by default:

| Field | How it counts |
|---|---|
| Second fuel store | purchase of an asset: life, upkeep, renewal, depreciation |
| Its building or foundation | the same, with a life of its own |
| First stock of spare parts | purchase once, with the engines; no upkeep, no renewal |
| Extra service contract: **only what a second supplier costs on top** (in the label) | yearly expense from the year the engines come |

- **First filling of the store:** size x fuel price, once, with the store. No field; while size or fuel price is missing, it is named as missing.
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
| Data centre, staged | works, per stage; calculated below, waits for GK A2 |
| Hydrogen, both | fuel cell only if counted as backup, else does not apply |
| Hybrid plant; ammonia; concentrator | does not apply: no engine |

## Staged data centre, calculated 23 December, not checked yet

`repro/staged_data_centre.py`. Every line at its bad end, both boards in two sections, joint engine failures at the 95 % ends, two draws; grid values as in issue 38, 5 km of overhead line. The grid gives **15 MW in 2027** and 55 MW from 2030; load without the solar plant's power up to 18, 35 and 52 MW. Goal 3 h/yr; each cell: one transformer without a spare / with one in 192 h / two transformers.

| Engines | 2027 | 2030 | 2035 |
|---|---|---|---|
| 4, as it stands | 10 / 9 / 9 | 34 / 4.3 / 1.5 | 100 / 12 / 3.3 |
| 5 of one type | 4.1 / 3.8 / 3.7 | 11 / 1.7 / 0.8 | - |
| 6 of one type | 2.8 / 2.7 / 2.7 | 3.5 / 0.9 / 0.6 | 17 / 2.4 / 1.0 |
| 7 of one type | - | - | 5.7 / 1.1 / 0.7 |
| **4 + 1** | 1.9 / 1.7 / **1.6** | 10 / 1.7 / **0.8** | 48 / 5.8 / **1.9** |
| 4 + 2 | 0.9 / 0.8 / 0.8 | 3.2 / 0.9 / 0.6 | 17 / 2.4 / 1.0 |
| 4 + 4 | - | - | 2.0 / 0.7 / 0.6 |

- **One engine of a second type and a second transformer, both bought in 2027, are enough for all stages.** With one type it takes two engines (2.7, little room), about EUR 6.3 million more (633 EUR/kW). With the transformer only from 2030, 2027 is not decided by step 4.
- **With a spare in 192 h instead of a second transformer, 6 engines by 2035 are enough,** 2.4 h/yr, one type or two.
- **2027 is the hard stage for one type:** the grid alone never carries the site, so all engines out at once counts all year. From 2030 the grid connection decides.
- Not in it: feeder cables, the gas line (0.10 h/yr), the battery.

## Open

1. GK A2: step 4 (half way), the search rule in step 3, the staged table, and a bad end for the gas line.
2. Finance: 633 EUR/kW for a 10 MW engine (ENGINE-PRICE-1), 655 for two fuels.
3. Failure data and prices to look for: fuel store and its building, diesel or two-fuel engines of 10 MW.
